"""Strict reference graph. Trusted local host only, not a security boundary."""
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import re
import unicodedata
from meaning_graph import MeaningGraph, ident, short, packed


class StrictGraph(MeaningGraph):
    def __init__(self, path, instance, controller, reviewer):
        self._connection = ContextVar('graph_connection', default=None)
        super().__init__(path, instance, controller, reviewer)
        with self.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS evidence_v2(owner TEXT,id TEXT,sha TEXT,data BLOB,PRIMARY KEY(owner,id))')
            db.execute('CREATE TABLE IF NOT EXISTS bindings_v2(owner TEXT,rid TEXT,eid TEXT,sha TEXT,PRIMARY KEY(owner,rid))')

    @contextmanager
    def tx(self):
        current = self._connection.get()
        if current is not None:
            yield current
        else:
            with super().tx() as db:
                yield db

    @contextmanager
    def bind(self, db):
        # Only the trusted runtime may bind its transaction.
        token = self._connection.set(db)
        try:
            yield
        finally:
            self._connection.reset(token)

    def register_evidence(self, actor, eid, data):
        actor, eid = ident(actor), ident(eid)
        if type(data) is not bytes or not 1 <= len(data) <= 65536:
            raise ValueError('invalid evidence bytes')
        sha = hashlib.sha256(data).hexdigest()
        with self.tx() as db:
            row = db.execute('SELECT sha,data FROM evidence_v2 WHERE owner=? AND id=?',(actor,eid)).fetchone()
            if row is not None and row != (sha,data):
                raise ValueError('immutable evidence conflict')
            db.execute('INSERT OR IGNORE INTO evidence_v2 VALUES(?,?,?,?)',(actor,eid,sha,data))
        return sha

    def _evidence(self, db, actor, owner, eid, *, source=False):
        if not self._access(db, actor, owner, source):
            raise PermissionError('evidence unavailable')
        row = db.execute('SELECT sha,data FROM evidence_v2 WHERE owner=? AND id=?',(owner,eid)).fetchone()
        if row is None or hashlib.sha256(row[1]).hexdigest() != row[0]:
            raise ValueError('missing or corrupt evidence')
        return row

    def read_evidence(self, actor, owner, eid):
        with self.tx() as db:
            return self._evidence(db,ident(actor),ident(owner),ident(eid),source=True)[1]

    def propose(self, actor, rid, refs, *, kind, rationale, conditions, evidence):
        actor, rid, evidence = map(ident,(actor,rid,evidence))
        with self.tx() as db, self.bind(db):
            sha,_ = self._evidence(db,actor,actor,evidence,source=True)
            super().propose(actor,rid,refs,kind=kind,rationale=rationale,conditions=conditions,evidence=evidence)
            db.execute('INSERT INTO bindings_v2 VALUES(?,?,?,?)',(actor,rid,evidence,sha))

    def _bound_evidence(self, db, actor, owner, rid, *, source=False):
        bound = db.execute('SELECT eid,sha FROM bindings_v2 WHERE owner=? AND rid=?',(owner,rid)).fetchone()
        if not bound:
            raise ValueError('unbound legacy relation')
        sha,_ = self._evidence(db,actor,owner,bound[0],source=source)
        if sha != bound[1] or db.execute('SELECT evidence FROM relations WHERE owner=? AND id=?',(owner,rid)).fetchone() != (bound[0],):
            raise ValueError('evidence version mismatch')
        return bound

    def _check_sources(self, db, actor, owner, rid):
        rel, refs = self._relation(db,actor,owner,rid)
        if not rel:
            raise ValueError('relation unavailable')
        for ref in refs:
            self.read_source(actor,ref)

    def relation_details(self, actor, owner, rid):
        actor,owner,rid=map(ident,(actor,owner,rid))
        with self.tx() as db:
            rel,refs=self._relation(db,actor,owner,rid)
            if not rel or rel[4]!='ACCEPTED':
                raise ValueError('relation unavailable')
            eid,sha=self._bound_evidence(db,actor,owner,rid)
            return dict(ref=[owner,rid],kind=rel[0],endpoints=[list(r) for r in refs],rationale=rel[1],conditions=rel[2],evidence=[eid,sha],review_status='accepted-workflow')

    def review(self, actor, owner, rid, *, passed, note):
        actor,owner,rid = map(ident,(actor,owner,rid))
        with self.tx() as db, self.bind(db):
            if actor != self.reviewer or actor == owner:
                raise PermissionError('independent reviewer required')
            self._bound_evidence(db,actor,owner,rid,source=True)
            self._check_sources(db,actor,owner,rid)
            super().review(actor,owner,rid,passed=passed,note=note)

    def accept(self, actor, owner, rid):
        actor,owner,rid = map(ident,(actor,owner,rid))
        with self.tx() as db, self.bind(db):
            if actor != self.controller:
                raise PermissionError('controller only')
            self._bound_evidence(db,actor,owner,rid,source=True)
            self._check_sources(db,actor,owner,rid)
            super().accept(actor,owner,rid)

    def _visible_edges(self, db, actor, ref, limit):
        return db.execute('''SELECT e.ro,e.rid FROM endpoints e JOIN relations r ON r.owner=e.ro AND r.id=e.rid
            WHERE e.uo=? AND e.uid=? AND e.v=? AND r.state='ACCEPTED'
            AND (e.ro=? OR EXISTS(SELECT 1 FROM grants g WHERE g.owner=e.ro AND g.reader=?))
            AND NOT EXISTS(SELECT 1 FROM endpoints x WHERE x.ro=e.ro AND x.rid=e.rid AND
            (NOT EXISTS(SELECT 1 FROM heads h WHERE h.owner=x.uo AND h.id=x.uid AND h.v=x.v)
            OR (x.uo<>? AND NOT EXISTS(SELECT 1 FROM grants g WHERE g.owner=x.uo AND g.reader=?))))
            ORDER BY CASE r.kind WHEN 'contradiction' THEN 0 ELSE 1 END,e.ro,e.rid LIMIT ?''',
            (*ref,actor,actor,actor,actor,limit)).fetchall()

    @staticmethod
    def _terms(value):
        # Deliberately simple multilingual lexical adapter, not semantic discovery.
        s = unicodedata.normalize('NFKC',value).casefold()
        return set(re.findall(r'[^\W_]+',s)) | {s}

    def event_recall(self, actor, text, *, budget=2048, depth=1, fanout=4):
        actor = ident(actor)
        text = short(text,4096)
        if type(budget) is not int or not 160<=budget<=16384 or type(depth) is not int or not 0<=depth<=2 or type(fanout) is not int or not 1<=fanout<=8:
            raise ValueError('invalid bounds')
        out = {'schema':'RB-MEANING/2','items':[],'relations':[],'more':False,'mode':'lexical-event'}
        query = unicodedata.normalize('NFKC',text).casefold()
        tokens = self._terms(text)
        # A bounded scan of authorized current summaries/features only; explicitly signal overflow.
        with self.tx() as db:
            rows = db.execute('''SELECT u.owner,u.id,u.v,u.domain,u.summary,u.status,u.locator,u.sha
                FROM units u JOIN heads h USING(owner,id,v) WHERE u.owner=? OR EXISTS
                (SELECT 1 FROM grants g WHERE g.owner=u.owner AND g.reader=?) ORDER BY u.owner,u.id LIMIT 513''',(actor,actor)).fetchall()
            out['more'] = len(rows)>512
            candidates = []
            for row in rows[:512]:
                ref = row[:3]
                fs = [r[0] for r in db.execute('SELECT tag FROM features WHERE owner=? AND id=? AND v=?',ref)]
                words = self._terms(row[3]+' '+row[4]+' '+' '.join(fs))
                normalized = unicodedata.normalize('NFKC',row[4]).casefold()
                score = len(tokens & words) + sum(3 for t in fs if t in tokens)
                # Contiguous CJK phrase lookup; avoids claiming a language model is used.
                chunks = re.findall(r'[\u3400-\u9fff]{2,}',query)
                score += sum(2 for c in chunks if c in normalized or any(c[i:i+2] in normalized for i in range(len(c)-1)))
                if score:
                    candidates.append((-score,ref))
            candidates.sort()
            out['more'] |= len(candidates)>8
            queue = deque((ref,0) for _,ref in candidates[:8]); seen=set(ref for _,ref in candidates[:8]); edges={}
            while queue:
                ref,level=queue.popleft()
                row=db.execute('SELECT domain,summary,status,locator,sha FROM units WHERE owner=? AND id=? AND v=?',ref).fetchone()
                if not row:
                    out['more']=True;continue
                item=dict(ref=list(ref),domain=row[0],meaning=row[1],reported_status=row[2],source=[row[3],row[4]])
                out['items'].append(item)
                if len(packed(dict(out,more=False)))>budget:
                    out['items'].pop();out['more']=True;continue
                if depth==0:
                    continue
                ids=self._visible_edges(db,actor,ref,fanout+1)
                out['more'] |= len(ids)>fanout
                for owner,rid in ids[:fanout]:
                    if (owner,rid) in edges:
                        continue
                    rel,refs=self._relation(db,actor,owner,rid)
                    if not rel:
                        continue
                    try:
                        eid,sha=self._bound_evidence(db,actor,owner,rid)
                    except (ValueError,PermissionError):
                        out['more']=True;continue
                    edges[owner,rid]=dict(ref=[owner,rid],kind=rel[0],endpoints=[list(r) for r in refs],rationale=rel[1],conditions=rel[2],evidence=[eid,sha],review_status='accepted-workflow')
                    for target in refs:
                        if target not in seen:
                            if level<depth:
                                seen.add(target);queue.append((target,level+1))
                            else:
                                out['more']=True
            # Reserve relation space; don't silently discard contradictory edges.
            for edge in sorted(edges.values(),key=lambda e:(e['kind']!='contradiction',e['ref'])):
                out['relations'].append(edge)
                while len(packed(dict(out,more=False)))>budget and len(out['items'])>1:
                    out['items'].pop();out['more']=True
                if len(packed(dict(out,more=False)))>budget:
                    out['relations'].pop();out['more']=True
            present={tuple(i['ref']) for i in out['items']}
            if any(tuple(r) not in present for edge in out['relations'] for r in edge['endpoints']):
                out['more']=True
        return out

    def recall(self, actor, features, **bounds):
        if not isinstance(features,(list,tuple)) or not 1<=len(features)<=12:
            raise ValueError('invalid query features')
        return self.event_recall(actor,' '.join(short(x,100) for x in features),**bounds)

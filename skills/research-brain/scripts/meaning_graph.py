"""RB-MEANING/1: bounded, source-linked local graph reference.
Trusted host supplies actor identity and controls SQLite access. No automatic
semantic extraction, scheduler, authentication, or root-goal write interface.
"""
import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager


KINDS = {'analogy', 'correspondence', 'equivalence', 'dependency', 'contradiction', 'invariant'}
STATUSES = {'unknown', 'hypothesis', 'observed', 'validated', 'refuted'}


def ident(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', value):
        raise ValueError('invalid identifier')
    return value


def short(value, limit=480):
    if not isinstance(value, str) or not value.strip() or len(value.encode('utf-8')) > limit:
        raise ValueError('invalid bounded text')
    return value


def tags(values):
    if not isinstance(values, (tuple, list)) or not 1 <= len(values) <= 12:
        raise ValueError('invalid features')
    return sorted({ident(v).lower() for v in values})


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')


class MeaningGraph:
    def __init__(self, path, instance, controller, reviewer):
        self.path = path
        self.instance, self.controller, self.reviewer = map(ident, (instance, controller, reviewer))
        if controller == reviewer: raise ValueError('independent reviewer required')
        with self.tx() as db:
            db.execute('CREATE TABLE IF NOT EXISTS config(instance TEXT PRIMARY KEY, controller TEXT, reviewer TEXT)')
            row = db.execute('SELECT * FROM config').fetchall()
            if not row: db.execute('INSERT INTO config VALUES(?,?,?)', (instance, controller, reviewer))
            elif row != [(instance, controller, reviewer)]: raise ValueError('instance mismatch')
            db.execute('CREATE TABLE IF NOT EXISTS grants(owner TEXT, reader TEXT, source INTEGER, PRIMARY KEY(owner,reader))')
            db.execute('CREATE TABLE IF NOT EXISTS units(owner TEXT,id TEXT,v INTEGER,domain TEXT,summary TEXT,status TEXT,locator TEXT,sha TEXT,source BLOB,PRIMARY KEY(owner,id,v))')
            db.execute('CREATE TABLE IF NOT EXISTS heads(owner TEXT,id TEXT,v INTEGER,PRIMARY KEY(owner,id))')
            db.execute('CREATE TABLE IF NOT EXISTS features(owner TEXT,id TEXT,v INTEGER,tag TEXT,PRIMARY KEY(owner,id,v,tag))')
            db.execute('CREATE INDEX IF NOT EXISTS feature_lookup ON features(tag,owner,id,v)')
            db.execute('CREATE TABLE IF NOT EXISTS relations(owner TEXT,id TEXT,kind TEXT,rationale TEXT,conditions TEXT,evidence TEXT,state TEXT,review_note TEXT,PRIMARY KEY(owner,id))')
            db.execute('CREATE TABLE IF NOT EXISTS endpoints(ro TEXT,rid TEXT,uo TEXT,uid TEXT,v INTEGER,PRIMARY KEY(ro,rid,uo,uid))')
            db.execute('CREATE INDEX IF NOT EXISTS adjacency ON endpoints(uo,uid,v,ro,rid)')

    @contextmanager
    def tx(self):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally: db.close()

    def grant(self, actor, reader, *, source=False):
        actor, reader = map(ident, (actor, reader))
        if type(source) is not bool: raise ValueError('invalid source flag')
        with self.tx() as db:
            db.execute('INSERT OR REPLACE INTO grants VALUES(?,?,?)', (actor, reader, int(source)))

    def revoke(self, actor, reader):
        with self.tx() as db:
            db.execute('DELETE FROM grants WHERE owner=? AND reader=?', (ident(actor), ident(reader)))

    def _access(self, db, actor, owner, source=False):
        return actor == owner or db.execute('SELECT 1 FROM grants WHERE owner=? AND reader=? AND source>=?', (owner, actor, int(source))).fetchone() is not None

    def put(self, actor, uid, *, expected, domain, summary, status, features, locator, source):
        actor, uid, domain = map(ident, (actor, uid, domain))
        summary, locator, features = short(summary), short(locator, 240), tags(features)
        if status not in STATUSES or type(expected) is not int or expected < 0: raise ValueError('invalid status/version')
        if type(source) is not bytes or not 1 <= len(source) <= 1024*1024: raise ValueError('invalid source bytes')
        sha = hashlib.sha256(source).hexdigest()
        with self.tx() as db:
            old = db.execute('SELECT v FROM heads WHERE owner=? AND id=?', (actor, uid)).fetchone()
            if (old[0] if old else 0) != expected: raise ValueError('stale version')
            v = expected + 1
            db.execute('INSERT INTO units VALUES(?,?,?,?,?,?,?,?,?)', (actor,uid,v,domain,summary,status,locator,sha,source))
            db.execute('INSERT OR REPLACE INTO heads VALUES(?,?,?)', (actor,uid,v))
            db.executemany('INSERT INTO features VALUES(?,?,?,?)', [(actor,uid,v,t) for t in features])
            return (actor,uid,v)

    def read_source(self, actor, ref):
        actor = ident(actor)
        owner, uid, v = self._ref(ref)
        with self.tx() as db:
            if not self._access(db, actor, owner, True): raise PermissionError('source unavailable')
            row = db.execute('SELECT sha,source FROM units WHERE owner=? AND id=? AND v=?', (owner,uid,v)).fetchone()
            if not row or hashlib.sha256(row[1]).hexdigest() != row[0]: raise ValueError('missing or corrupt source')
            return row[1]

    @staticmethod
    def _ref(ref):
        owner, uid, v = ref
        if type(v) is not int or v < 1: raise ValueError('invalid version')
        return ident(owner), ident(uid), v

    def _current(self, db, actor, ref):
        return self._access(db, actor, ref[0]) and db.execute('SELECT 1 FROM heads WHERE owner=? AND id=? AND v=?', ref).fetchone() is not None

    def propose(self, actor, rid, refs, *, kind, rationale, conditions, evidence):
        actor, rid = map(ident, (actor, rid))
        if kind not in KINDS or not 2 <= len(refs) <= 5: raise ValueError('invalid relation')
        refs = [self._ref(r) for r in refs]
        if len({r[:2] for r in refs}) != len(refs): raise ValueError('duplicate endpoints')
        rationale, conditions, evidence = short(rationale), short(conditions), short(evidence, 240)
        with self.tx() as db:
            if not all(self._current(db,actor,r) for r in refs): raise PermissionError('endpoint unavailable')
            db.execute('INSERT INTO relations VALUES(?,?,?,?,?,?,?,?)', (actor,rid,kind,rationale,conditions,evidence,'CANDIDATE',''))
            db.executemany('INSERT INTO endpoints VALUES(?,?,?,?,?)', [(actor,rid,*r) for r in refs])

    def _relation(self, db, actor, owner, rid):
        if not self._access(db, actor, owner): return None, []
        row = db.execute('SELECT kind,rationale,conditions,evidence,state,review_note FROM relations WHERE owner=? AND id=?', (owner,rid)).fetchone()
        refs = db.execute('SELECT uo,uid,v FROM endpoints WHERE ro=? AND rid=? ORDER BY uo,uid', (owner,rid)).fetchall()
        if not row or not refs or not all(self._current(db,actor,r) for r in refs): return None, []
        return row, refs

    def review(self, actor, owner, rid, *, passed, note):
        actor, owner, rid = map(ident, (actor,owner,rid))
        note = short(note)
        if actor != self.reviewer or actor == owner or type(passed) is not bool: raise PermissionError('independent review required')
        with self.tx() as db:
            row, _ = self._relation(db,actor,owner,rid)
            if not row or row[4] != 'CANDIDATE': raise ValueError('not reviewable')
            db.execute('UPDATE relations SET state=?,review_note=? WHERE owner=? AND id=?', ('REVIEWED' if passed else 'REJECTED',note,owner,rid))

    def accept(self, actor, owner, rid):
        actor, owner, rid = map(ident, (actor,owner,rid))
        if actor != self.controller: raise PermissionError('controller only')
        with self.tx() as db:
            row, _ = self._relation(db,actor,owner,rid)
            if not row or row[4] != 'REVIEWED': raise ValueError('not independently reviewed')
            db.execute("UPDATE relations SET state='ACCEPTED' WHERE owner=? AND id=?", (owner,rid))

    def recall(self, actor, features, *, budget=2048, depth=1, fanout=4):
        actor, features = ident(actor), tags(features)
        if type(budget) is not int or not 128 <= budget <= 16384 or type(depth) is not int or not 0 <= depth <= 2 or type(fanout) is not int or not 1 <= fanout <= 8:
            raise ValueError('invalid retrieval bounds')
        out = {'schema':'RB-MEANING/1','items':[],'more':False}
        with self.tx() as db:
            marks = ','.join('?' for _ in features)
            seeds = db.execute(f'''SELECT f.owner,f.id,f.v,COUNT(*) AS score FROM features f JOIN heads h USING(owner,id,v)
                WHERE f.tag IN ({marks}) AND (f.owner=? OR EXISTS(SELECT 1 FROM grants g WHERE g.owner=f.owner AND g.reader=?))
                GROUP BY f.owner,f.id,f.v ORDER BY score DESC,f.owner,f.id LIMIT 9''', (*features,actor,actor)).fetchall()
            out['more'] = len(seeds)>8
            queue = [(tuple(s[:3]),0,{'match':s[3]}) for s in seeds[:8]]
            seen = {x[0] for x in queue}
            while queue:
                ref, level, why = queue.pop(0)
                row = db.execute('SELECT domain,summary,status,locator,sha FROM units WHERE owner=? AND id=? AND v=?',ref).fetchone()
                item = dict(ref=list(ref),domain=row[0],meaning=row[1],reported_status=row[2],source=[row[3],row[4]],why=why)
                out['items'].append(item)
                # Reserve the longer boolean representation so the final envelope fits.
                if len(packed(dict(out,more=False))) > budget:
                    out['items'].pop(); out['more']=True; continue
                if level == depth: continue
                edges = db.execute('''SELECT e.ro,e.rid FROM endpoints e JOIN relations r ON r.owner=e.ro AND r.id=e.rid
                    WHERE e.uo=? AND e.uid=? AND e.v=? AND r.state='ACCEPTED'
                    AND (e.ro=? OR EXISTS(SELECT 1 FROM grants g WHERE g.owner=e.ro AND g.reader=?))
                    AND NOT EXISTS(SELECT 1 FROM endpoints x WHERE x.ro=e.ro AND x.rid=e.rid AND
                    (NOT EXISTS(SELECT 1 FROM heads h WHERE h.owner=x.uo AND h.id=x.uid AND h.v=x.v)
                    OR (x.uo<>? AND NOT EXISTS(SELECT 1 FROM grants g WHERE g.owner=x.uo AND g.reader=?))))
                    ORDER BY e.ro,e.rid LIMIT ?''',(*ref,actor,actor,actor,actor,fanout+1)).fetchall()
                if len(edges)>fanout: out['more']=True
                for owner,rid in edges[:fanout]:
                    rel, refs = self._relation(db,actor,owner,rid)
                    if not rel: continue
                    for target in refs:
                        if target not in seen:
                            seen.add(target)
                            queue.append((target,level+1,{'relation':[owner,rid,rel[0]],'from':list(ref),'rationale':rel[1],'conditions':rel[2],'evidence':rel[3]}))
        return out

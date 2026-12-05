"""Model-neutral, bounded semantic advisory bridge. No model/network client.
Only a trusted host supplies authenticated actors and invokes a provider.
All provider output is untrusted; suggestions never authorize or certify facts.
"""
from contextvars import ContextVar
import json
from meaning_graph import ident, short, packed
from language_recall import StructuralGraph

CANDIDATE_KINDS = frozenset(('analogy','correspondence','contradiction','dependency','invariant'))


def object_exact(value, keys):
    if type(value) is not dict or set(value) != set(keys):
        raise ValueError('invalid response object')
    return value


def parse_response(raw):
    if type(raw) is not str or len(raw.encode('utf-8')) > 8192:
        raise ValueError('invalid model response size')
    def pairs(items):
        out={}
        for k,v in items:
            if k in out: raise ValueError('duplicate JSON key')
            out[k]=v
        return out
    try:
        return json.loads(raw, object_pairs_hook=pairs,
                          parse_constant=lambda x: (_ for _ in ()).throw(ValueError('invalid constant')))
    except (RecursionError, UnicodeError) as e:
        raise ValueError('invalid JSON') from e


class SemanticGraph(StructuralGraph):
    """Dynamic catalog + selected-feature retrieval, without mutating V4 aliases.
    Catalog entries contain only authorized current summaries, never source bytes.
    The model may suggest arbitrary new feature names only as unverified captures.
    """
    def __init__(self,*args,**kwargs):
        self._selection=ContextVar('rb5_feature_selection',default=None)
        super().__init__(*args,**kwargs)

    @property
    def aliases(self):
        selected=self._selection.get()
        return self._aliases if selected is None else selected

    @aliases.setter
    def aliases(self,value): self._aliases=value

    def prepare(self,actor,text,*,budget=8192):
        actor=ident(actor);short(text,4096)
        if type(budget) is not int or not 1024<=budget<=16384:raise ValueError('invalid catalog budget')
        out=dict(schema='RB-SEMANTIC/1',query=text,catalog=[],more=False,budget=budget)
        if len(packed(dict(out,more=False)))>budget:raise ValueError('query exceeds catalog budget')
        with self.tx() as db:
            tags=db.execute('''SELECT DISTINCT f.tag FROM features f JOIN heads h USING(owner,id,v)
                WHERE f.owner=? OR EXISTS(SELECT 1 FROM grants g WHERE g.owner=f.owner AND g.reader=?)
                ORDER BY f.tag LIMIT 65''',(actor,actor)).fetchall()
            out['more']=len(tags)>64
            for (tag,) in tags[:64]:
                row=db.execute('''SELECT u.owner,u.id,u.v,u.domain,u.summary,u.status,u.sha
                    FROM features f JOIN heads h USING(owner,id,v) JOIN units u USING(owner,id,v)
                    WHERE f.tag=? AND (f.owner=? OR EXISTS(SELECT 1 FROM grants g WHERE g.owner=f.owner AND g.reader=?))
                    ORDER BY u.owner,u.id LIMIT 1''',(tag,actor,actor)).fetchone()
                if row is None:continue
                item=dict(tag=tag,ref=list(row[:3]),domain=row[3],meaning=row[4],reported_status=row[5],source_sha=row[6])
                out['catalog'].append(item)
                if len(packed(dict(out,more=False)))>budget:
                    out['catalog'].pop();out['more']=True
        return out

    def _selected_recall(self,actor,features,*,budget):
        if not features:
            return dict(schema='RB-MEANING/3',mode='abstain-model',items=[],relations=[],more=False,features=[])
        token=self._selection.set({f:() for f in features})
        try:return super().event_recall(actor,' '.join(features),budget=budget)
        finally:self._selection.reset(token)

    def advise(self,actor,packet,raw,*,budget=8192):
        """Recompute the authorized catalog under the same transaction before use.
        Result is advisory; no unit, relation, grant or goal is written here.
        """
        actor=ident(actor)
        if type(budget) is not int or not 1024<=budget<=16384:raise ValueError('invalid output budget')
        object_exact(packet,('schema','query','catalog','more','budget'))
        value=object_exact(parse_response(raw),('features','hypotheses','captures','abstain'))
        if type(value['abstain']) is not bool:raise ValueError('invalid abstention')
        fs=value['features'];hs=value['hypotheses'];cs=value['captures']
        if type(fs)is not list or len(fs)>12 or any(type(f)is not str for f in fs) or len(set(fs))!=len(fs):raise ValueError('invalid features')
        if type(hs)is not list or len(hs)>4 or type(cs)is not list or len(cs)>4:raise ValueError('invalid candidate count')
        if value['abstain'] and (fs or hs or cs):raise ValueError('inconsistent abstention')
        with self.tx() as db,self.bind(db):
            if packet != self.prepare(actor,packet['query'],budget=packet['budget']):raise ValueError('stale or unauthorized catalog')
            allowed={c['tag'] for c in packet['catalog']};refs={tuple(c['ref']) for c in packet['catalog']}
            if not set(fs)<=allowed:raise ValueError('feature not in authorized catalog')
            recall=self._selected_recall(actor,fs,budget=min(4096,budget//2))
            # New relation hypotheses only refer to versioned records that the
            # model actually received. Accepted graph edges remain separate.
            hypotheses=[]
            for h in hs:
                object_exact(h,('endpoints','kind','rationale','conditions','test'))
                if type(h['kind'])is not str or h['kind'] not in CANDIDATE_KINDS:raise ValueError('invalid candidate relation type')
                if type(h['endpoints']) is not list or not 2<=len(h['endpoints'])<=5:raise ValueError('invalid endpoint count')
                rr=[]
                for ref in h['endpoints']:
                    if type(ref)is not list or len(ref)!=3:raise ValueError('invalid endpoint')
                    ref=self._ref(ref)
                    if ref not in refs or not self._current(db,actor,ref):raise ValueError('unavailable candidate endpoint')
                    rr.append(ref)
                if len(set(rr))!=len(rr):raise ValueError('duplicate candidate endpoints')
                hypotheses.append(dict(endpoints=[list(r) for r in rr],kind=h['kind'],rationale=short(h['rationale']),conditions=short(h['conditions']),test=short(h['test']),status='UNVERIFIED'))
            captures=[]
            for c in cs:
                object_exact(c,('quote','meaning','features'))
                quote=short(c['quote'],480);meaning=short(c['meaning'])
                if quote not in packet['query']:raise ValueError('capture quote not in original task text')
                tags=c['features']
                if type(tags)is not list or not 1<=len(tags)<=6:raise ValueError('invalid capture features')
                tags=sorted(set(ident(t).lower() for t in tags))
                captures.append(dict(quote=quote,meaning=meaning,features=tags,status='UNVERIFIED'))
            out=dict(schema='RB-SEMANTIC/1',memory=recall,hypotheses=[],captures=[],more=bool(recall['more'] or packet['more']),status='ADVISORY_ONLY')
            if len(packed(dict(out,more=False)))>budget:raise ValueError('advisory envelope exceeds budget')
            for key,entries in (('hypotheses',hypotheses),('captures',captures)):
                for item in entries:
                    out[key].append(item)
                    if len(packed(dict(out,more=False)))>budget:out[key].pop();out['more']=True
            return out

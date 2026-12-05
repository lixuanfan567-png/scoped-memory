"""Bounded multilingual structural query adapter. No general language model.
A trusted optional extractor may suggest vocabulary features, never permissions.
The indexed path searches all authorized current feature rows, not a prefix scan.
"""
from collections import deque
import re
import unicodedata
from meaning_graph import ident, short, packed
from meaning_graph_v2 import StrictGraph


# Generic configurable vocabulary; not a learned embedding or open-world ontology.
ALIASES={
 'invariant': ('invariant','unchanged','stays the same','remains constant','preserved quantity','does not change','保持不变','不随','不改变','守恒','不变量','permanece igual','nao muda','conservado','invariante'),
 'hidden-state': ('hidden state','latent state','unseen internal','same appearance','unobserved state','内部差异','表面一样','看起来一样','隐藏状态','隐状态','estado oculto','mesma aparencia','interno invisivel'),
 'causal-intervention': ('intervention','intervene','manipulate','counterfactual','change one variable','干预','改变条件','主动施加','反事实','intervencao','manipular','contrafactual'),
 'composition': ('composition','combine operations','order of operations','successive operations','作用次序','组合操作','操作顺序','复合','composicao','ordem das operacoes','combinar operacoes'),
 'feedback': ('feedback','feeds back','affects its own input','self reinforcing','反馈','反作用','反过来影响','retroalimentacao','realimentacao','afeta a propria entrada'),
 'identifiability': ('identifiability','uniquely determine','cannot distinguish','indistinguishable','无法区分','唯一确定','无法辨别','nao distinguir','identificacao unica','indistinguivel'),
 'counterexample': ('counterexample','disprove','falsify','fails under','反例','证伪','推翻','不成立','contraexemplo','refutar','falsificar'),
 'concurrency': ('concurrency','simultaneous','race condition','parallel tasks','并发','同时执行','竞争条件','concorrencia','simultaneo','tarefas paralelas'),
 'state-transition': ('state transition','next state','change of state','状态转移','下一状态','状态变化','transicao de estado','proximo estado'),
 'goal-alignment': ('goal alignment','scope drift','original objective','目标对齐','跑偏','原始目标','alinhamento de objetivo','desvio de escopo'),
}


def normalize(value):
    return ''.join(c for c in unicodedata.normalize('NFKD',value).casefold() if not unicodedata.combining(c))


def structural_features(text, aliases=ALIASES, extractor=None):
    text=short(text,4096);q=normalize(text);matched=set()
    for feature, phrases in aliases.items():
        ident(feature)
        for p in (feature,*phrases):
            p=normalize(p)
            if (p in q if re.search(r'[\u3400-\u9fff]',p) else re.search(r'(?<!\w)'+re.escape(p)+r'(?!\w)',q)):
                matched.add(feature);break
    if extractor is not None:
        suggestion=extractor(text)
        if type(suggestion) not in (list,tuple) or len(suggestion)>12 or any(type(t)is not str or t not in aliases for t in suggestion):
            raise ValueError('untrusted extractor output outside vocabulary')
        matched.update(suggestion)
    return sorted(matched)


class StructuralGraph(StrictGraph):
    def __init__(self,*a,aliases=None,extractor=None,**kw):
        self.aliases=ALIASES if aliases is None else dict(aliases)
        self.extractor=extractor
        super().__init__(*a,**kw)

    def event_recall(self,actor,text,*,budget=4096,depth=1,fanout=4):
        actor=ident(actor)
        if type(budget)is not int or not 256<=budget<=16384 or type(depth)is not int or not 0<=depth<=2 or type(fanout)is not int or not 1<=fanout<=8:
            raise ValueError('invalid retrieval bounds')
        features=structural_features(text,self.aliases,self.extractor)
        # No inferred features: explicitly abstain rather than invent relations.
        out=dict(schema='RB-MEANING/3',mode='structural-candidate',items=[],relations=[],more=False,features=[])
        for f in features:
            out['features'].append(f)
            if len(packed(dict(out,more=False)))>budget:
                out['features'].pop();out['more']=True;break
        if not features:
            out['mode']='abstain-no-structure';return out
        with self.tx() as db:
            marks=','.join('?' for _ in features)
            rows=db.execute(f'''SELECT f.owner,f.id,f.v,COUNT(DISTINCT f.tag) AS score
                FROM features f JOIN heads h USING(owner,id,v)
                WHERE f.tag IN ({marks}) AND (f.owner=? OR EXISTS
                (SELECT 1 FROM grants g WHERE g.owner=f.owner AND g.reader=?))
                GROUP BY f.owner,f.id,f.v ORDER BY score DESC,f.owner,f.id LIMIT 9''',(*features,actor,actor)).fetchall()
            if not rows:out['mode']='abstain-no-authorized-match';return out
            out['more'] |= len(rows)>8
            queue=deque((r[:3],0) for r in rows[:8]);seen={r[:3] for r in rows[:8]};edges={}
            while queue:
                ref,level=queue.popleft()
                row=db.execute('SELECT domain,summary,status,locator,sha FROM units WHERE owner=? AND id=? AND v=?',ref).fetchone()
                if not row:out['more']=True;continue
                item=dict(ref=list(ref),domain=row[0],meaning=row[1],reported_status=row[2],source=[row[3],row[4]])
                out['items'].append(item)
                if len(packed(dict(out,more=False)))>budget:
                    out['items'].pop();out['more']=True
                if depth==0:continue
                ids=self._visible_edges(db,actor,ref,fanout+1);out['more'] |= len(ids)>fanout
                for owner,rid in ids[:fanout]:
                    if (owner,rid) in edges:continue
                    rel,refs=self._relation(db,actor,owner,rid)
                    if not rel:continue
                    try:eid,sha=self._bound_evidence(db,actor,owner,rid)
                    except (ValueError,PermissionError):out['more']=True;continue
                    edges[owner,rid]=dict(ref=[owner,rid],kind=rel[0],endpoints=[list(r) for r in refs],rationale=rel[1],conditions=rel[2],evidence=[eid,sha],review_status='accepted-workflow')
                    for target in refs:
                        if target not in seen:
                            if level<depth and len(seen)<64:
                                seen.add(target);queue.append((target,level+1))
                            else:out['more']=True
            for edge in sorted(edges.values(),key=lambda e:(e['kind']!='contradiction',e['ref'])):
                out['relations'].append(edge)
                while len(packed(dict(out,more=False)))>budget and len(out['items'])>1:
                    out['items'].pop();out['more']=True
                if len(packed(dict(out,more=False)))>budget:
                    out['relations'].pop();out['more']=True
            present={tuple(i['ref']) for i in out['items']}
            if any(tuple(r) not in present for e in out['relations'] for r in e['endpoints']):out['more']=True
        return out

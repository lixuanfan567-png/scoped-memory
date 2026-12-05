"""Negative-control probe: DB write contention delays the current stop path.
Success of this probe means the defect is reproduced, not production PASS.
Only synthetic child and temporary database are used.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
import json,sqlite3,tempfile,threading,time
from process_runtime import ProcessRuntime
from supervisor import launch,collect


def probe():
    with tempfile.TemporaryDirectory() as d, ProcessRuntime(Path(d)/'r.db','fixture','owner','root','reviewer') as r:
        l=r.claim('w','t',r.dispatch('root','t','w',['hash']))
        entered=threading.Event()
        def started(p,*a,**kw):entered.set();return collect(p,*a,**kw)
        with patch.object(r,'_spawn',lambda:launch('hang')),patch('process_runtime.collect',started),ThreadPoolExecutor(max_workers=2) as ex:
            run=ex.submit(r.execute,'w','t',l,'job','hash','fixture')
            assert entered.wait(3)
            p=next(iter(r._active.values()))[1]
            db=sqlite3.connect(r.path if hasattr(r,'path') else Path(d)/'r.db',isolation_level=None)
            db.execute('BEGIN IMMEDIATE')
            try:
                t=time.monotonic();stop=ex.submit(r.interrupt,'owner','EMERGENCY_STOP')
                time.sleep(.25)
                observed=dict(stop_waiting=not stop.done(),child_alive=p.poll() is None,observed_ms=round((time.monotonic()-t)*1000,3))
            finally:db.rollback();db.close()
            receipt=stop.result(timeout=5);out=run.result(timeout=5)
            observed.update(recovered=receipt['quiescent'] and out['status']=='CANCELLED',exit_code=p.returncode,
                            limitation='DB-dependent stop is not an independent emergency control plane')
            assert observed['stop_waiting'] and observed['child_alive'] and observed['recovered'],observed
            return observed

if __name__=='__main__':print(json.dumps(probe(),sort_keys=True,indent=2))

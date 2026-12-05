"""Trusted host launcher for fixed, bounded workloads. No shell or worker-supplied code.
Separate from actual agent scheduling, general filesystem sandboxes and cgroups.
"""
from dataclasses import dataclass
from pathlib import Path
import os
import selectors
import subprocess
import sys
import time

READY = b'RB-SBX-READY\n'
WORKER = Path(__file__).resolve().with_name('process_worker.py')


@dataclass(frozen=True)
class Outcome:
    status: str
    data: bytes
    returncode: int
    ready: bool


def launch(mode='hash'):
    if sys.platform != 'linux' or mode not in ('hash','probe','hang','flood','allocate','exit'):
        raise ValueError('unsupported fixed workload')
    return subprocess.Popen([sys.executable,'-I','-S','-B',str(WORKER),mode,str(os.getpid())],
                            stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                            close_fds=True,start_new_session=True,env={'LC_ALL':'C'},cwd='/')


def terminate(p):
    if p.poll() is None:
        p.kill()
    p.wait(timeout=3)


def collect(p, data, *, timeout=3.0, output_cap=8192):
    """Bound wall time and output, feed only after the confinement handshake.
    The supervisor kills and reaps on any failure. Never echo failed output.
    """
    if type(data) is not bytes or len(data)>4096 or not 0 < timeout <= 10 or not 128 <= output_cap <= 65536:
        terminate(p);p.stdin.close();p.stdout.close();raise ValueError('invalid limits')
    deadline=time.monotonic()+timeout;raw=bytearray();ready=False;status='ERROR'
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(p.stdout,selectors.EVENT_READ)
            while True:
                remaining=deadline-time.monotonic()
                if remaining<=0 or not sel.select(remaining):
                    status='TIMEOUT';break
                chunk=os.read(p.stdout.fileno(),min(4096,output_cap+1-len(raw)))
                if not chunk:
                    status='EXIT';break
                raw.extend(chunk)
                if len(raw)>output_cap:
                    status='OUTPUT_LIMIT';break
                if not ready and len(raw)>=len(READY):
                    if not raw.startswith(READY):
                        status='STARTUP_DENIED';break
                    ready=True
                    # 4096 bytes max fits an empty Linux pipe; trusted child reads after handshake.
                    try:
                        p.stdin.write(data);p.stdin.flush();p.stdin.close()
                    except (BrokenPipeError,OSError):
                        status='CANCELLED';break
            if status=='EXIT':
                try: p.wait(timeout=max(.001,deadline-time.monotonic()))
                except subprocess.TimeoutExpired:status='TIMEOUT'
        if status=='EXIT' and ready and p.returncode==0:
            return Outcome('OK',bytes(raw[len(READY):]),p.returncode,True)
        if status=='EXIT':status='FAILED' if ready else 'STARTUP_DENIED'
        terminate(p)
        return Outcome(status,b'',p.returncode,ready)
    finally:
        terminate(p)
        if not p.stdin.closed:p.stdin.close()
        p.stdout.close()

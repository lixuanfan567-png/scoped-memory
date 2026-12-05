"""Independent emergency latch for a trusted Linux host and fixed workers.
The owner socket does not depend on the task database or runtime lock.
Only the trusted launcher registers its own child pidfds; not an arbitrary PID API.
"""
import array
import fcntl
import hmac
import json
import os
from pathlib import Path
import select
import signal
import socket
import stat
import time
import threading


class SafetyDenied(RuntimeError):
    pass


def _pack(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':')).encode('utf-8')


def _persist(path, state):
    tmp = path.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'wb') as f:
        f.write(_pack(state)); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try: os.fsync(fd)
    finally: os.close(fd)


def _dead(fd):
    poller = select.poll(); poller.register(fd, select.POLLIN)
    return bool(poller.poll(0))


def _prune(tracked):
    for fd in list(tracked):
        if _dead(fd):
            os.close(fd); tracked.remove(fd)


def _kill(tracked):
    for fd in tracked:
        try: signal.pidfd_send_signal(fd, signal.SIGKILL)
        except ProcessLookupError: pass
    deadline = time.monotonic() + .75
    while tracked and time.monotonic() < deadline:
        _prune(tracked)
        if tracked: time.sleep(.005)
    return not tracked  # exit observed via pidfd, not parent reaping


def serve(directory, owner_token, host_token, *, capacity=8):
    """Run in a separate process. Directory must be private, dedicated, trusted.
    Startup always STOP, including crash recovery. Explicit owner arm required.
    A lost sidecar cannot attest previous untracked children; owner must reconcile.
    """
    d = Path(directory)
    st = d.stat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise ValueError('private control directory required')
    if not (isinstance(owner_token,str) and isinstance(host_token,str) and
            len(owner_token)>=32 and len(host_token)>=32 and owner_token!=host_token):
        raise ValueError('separate control credentials required')
    if type(capacity) is not int or not 1<=capacity<=8: raise ValueError('invalid capacity')
    lock = os.open(d/'sidecar.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    paths={role:d/(role+'.sock') for role in ('owner','host')}; statepath=d/'intent.json'
    tracked=[];state=None;servers={};bound=[];worker=None
    mutex=threading.Lock();ending=threading.Event();stop_requested=threading.Event();stop_requested.set()

    def request(conn,role):
        nonlocal state
        received=[];retained=None
        with conn:
            conn.settimeout(.25)
            try:
                raw,anc,flags,_=conn.recvmsg(4096,socket.CMSG_SPACE(array.array('i').itemsize),socket.MSG_CMSG_CLOEXEC)
                for level,kind,data in anc:
                    if (level,kind)==(socket.SOL_SOCKET,socket.SCM_RIGHTS):
                        fds=array.array('i');fds.frombytes(data[:len(data)//fds.itemsize*fds.itemsize]);received.extend(fds)
                if flags & (socket.MSG_TRUNC|socket.MSG_CTRUNC):raise SafetyDenied('oversized control message')
                q=json.loads(raw);token=q.get('token');cmd=q.get('cmd')
                expected=owner_token if role=='owner' else host_token
                if not isinstance(token,str) or not hmac.compare_digest(token,expected):raise SafetyDenied('authentication')
                if role=='owner' and cmd in ('stop','shutdown') and not received:
                    stop_requested.set()  # reject new host admissions before contending for mutex
                with mutex:
                    _prune(tracked)
                    if cmd=='status' and not received:
                        reply=dict(state,live=len(tracked))
                        if stop_requested.is_set() and state['intent']=='RUN':reply['intent']='STOPPING'
                    elif cmd=='register' and role=='host' and len(received)==1:
                        if stop_requested.is_set() or state['intent']!='RUN' or q.get('epoch')!=state['epoch'] or len(tracked)>=capacity:
                            raise SafetyDenied('registration denied')
                        fd=received[0];signal.pidfd_send_signal(fd,0)
                        if _dead(fd):raise SafetyDenied('child already exited')
                        tracked.append(fd);retained=fd;reply=dict(state,registered=True)
                    elif cmd in ('stop','shutdown') and role=='owner' and not received:
                        state=dict(intent='STOP',epoch=state['epoch']+1)
                        quiet=_kill(tracked);_persist(statepath,state)
                        reply=dict(state,exit_observed=quiet,live=len(tracked),durable=True)
                        if cmd=='shutdown':ending.set()
                    elif cmd=='arm' and role=='owner' and not received:
                        if state['intent']!='STOP' or tracked or q.get('epoch')!=state['epoch']:
                            raise SafetyDenied('explicit reconcile/epoch required')
                        nxt=dict(intent='RUN',epoch=state['epoch']+1)
                        _persist(statepath,nxt);state=nxt;stop_requested.clear();reply=dict(state)
                    else:raise SafetyDenied('command denied')
                conn.send(_pack(dict(ok=True,**reply)))
            except Exception as e:
                try:conn.send(_pack(dict(ok=False,error=type(e).__name__)))
                except OSError:pass
            finally:
                for fd in received:
                    if fd!=retained:os.close(fd)

    def listen(role):
        server=servers[role]
        while not ending.is_set():
            try:conn,_=server.accept()
            except TimeoutError:continue
            except OSError:
                if ending.is_set():return
                raise
            request(conn,role)

    try:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        epoch=0
        if statepath.exists():
            old=json.loads(statepath.read_text());epoch=old['epoch']
            if type(epoch) is not int or epoch<1:raise ValueError('corrupt latch')
        state=dict(intent='STOP',epoch=epoch+1);_persist(statepath,state)
        for role,path in paths.items():
            if path.exists():path.unlink()
            server=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET);servers[role]=server
            server.bind(str(path));bound.append(path);os.chmod(path,0o600);server.listen(16);server.settimeout(.1)
        # A slow host request cannot occupy the separate owner listener.
        worker=threading.Thread(target=listen,args=('host',),daemon=True);worker.start()
        listen('owner')
    finally:
        ending.set();stop_requested.set()
        for server in servers.values():server.close()
        if worker is not None:worker.join(1)
        if state is not None:
            with mutex:
                _kill(tracked)
                try:_persist(statepath,dict(intent='STOP',epoch=state['epoch']+1))
                except OSError:pass
                for fd in tracked:os.close(fd)
                tracked.clear()
        for path in bound:
            try:path.unlink()
            except FileNotFoundError:pass
        os.close(lock)


class SafetyClient:
    def __init__(self,directory,token,*,role='host'):
        if role not in ('owner','host'):raise ValueError('invalid control role')
        self.socket=str(Path(directory)/(role+'.sock'));self._token=token

    def call(self,cmd,*,epoch=None,pidfd=None):
        msg=_pack(dict(cmd=cmd,token=self._token,epoch=epoch))
        try:
            with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as sock:
                sock.settimeout(2);sock.connect(self.socket)
                if pidfd is None:sock.send(msg)
                else:sock.sendmsg([msg],[(socket.SOL_SOCKET,socket.SCM_RIGHTS,array.array('i',[pidfd]))])
                reply=json.loads(sock.recv(4096))
        except (OSError,ValueError) as e:raise SafetyDenied('control unavailable: fail closed') from e
        if not reply.get('ok'):raise SafetyDenied('control denied')
        return reply

    def status(self):return self.call('status')
    def require_run(self):
        s=self.status()
        if s['intent']!='RUN':raise SafetyDenied('owner stop latch')
        return s['epoch']

    def register(self,process,epoch):
        fd=os.pidfd_open(process.pid)
        try:return self.call('register',epoch=epoch,pidfd=fd)
        finally:os.close(fd)

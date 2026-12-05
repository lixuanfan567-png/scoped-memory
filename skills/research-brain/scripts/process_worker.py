"""Trusted fixed-workload child; Linux seccomp allowlist, not a general code runner.
No user source, paths, imports or command lines are evaluated. Test modes are only
used directly by the trusted supervisor's synthetic acceptance suite.
"""
import ctypes
import errno
import hashlib
import json
import os
import resource
import signal
import socket
import sys


def confine(parent_pid):
    if sys.platform != 'linux':
        raise RuntimeError('Linux required')
    libc = ctypes.CDLL(None, use_errno=True)
    libc.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
                           ctypes.c_ulong, ctypes.c_ulong]
    libc.prctl.restype = ctypes.c_int
    # A parent that disappears before or after this call cannot leave a live worker.
    if libc.prctl(1, signal.SIGKILL, 0, 0, 0) != 0 or os.getppid() != parent_pid:
        raise RuntimeError('parent death guard unavailable')
    sec = ctypes.CDLL('libseccomp.so.2', use_errno=True)
    sec.seccomp_init.argtypes = [ctypes.c_uint32]
    sec.seccomp_init.restype = ctypes.c_void_p
    sec.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    sec.seccomp_syscall_resolve_name.restype = ctypes.c_int
    sec.seccomp_rule_add.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_uint]
    sec.seccomp_rule_add.restype = ctypes.c_int
    sec.seccomp_load.argtypes = [ctypes.c_void_p]
    sec.seccomp_load.restype = ctypes.c_int
    sec.seccomp_release.argtypes = [ctypes.c_void_p]
    sec.seccomp_release.restype = None
    if libc.prctl(38, 1, 0, 0, 0) != 0:  # PR_SET_NO_NEW_PRIVS
        raise RuntimeError('no_new_privs unavailable')
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_CPU, (2, 2))
    resource.setrlimit(resource.RLIMIT_AS, (128 * 1024**2, 128 * 1024**2))
    resource.setrlimit(resource.RLIMIT_NOFILE, (3, 3))
    # Deny by default, including open*, socket*, clone/fork, exec*, setsid,
    # ptrace, process_vm*, kill, ioctl, mount, io_uring, prctl, seccomp itself.
    # All inherited descriptors except stdin/stdout/stderr are closed by Popen.
    calls = ('read','write','close','exit','exit_group','brk','mmap','munmap',
             'mprotect','mremap','madvise','futex','clock_gettime','clock_nanosleep',
             'nanosleep','rt_sigreturn','rt_sigprocmask','getpid')
    ctx = sec.seccomp_init(0x00050000 | errno.EPERM)
    if not ctx:
        raise RuntimeError('seccomp init failed')
    try:
        for name in calls:
            nr = sec.seccomp_syscall_resolve_name(name.encode('ascii'))
            if nr < 0 or sec.seccomp_rule_add(ctx, 0x7fff0000, nr, 0) != 0:
                raise RuntimeError('seccomp rule failed: ' + name)
        if sec.seccomp_load(ctx) != 0:
            raise RuntimeError('seccomp load failed')
    finally:
        sec.seccomp_release(ctx)
    # Negative sentinel: verify a forbidden syscall is really denied before input.
    ctypes.set_errno(0)
    if libc.syscall(sec.seccomp_syscall_resolve_name(b'getppid')) != -1 or ctypes.get_errno() != errno.EPERM:
        raise RuntimeError('seccomp sentinel failed')


def write(data):
    raw = memoryview(data)
    while raw:
        raw = raw[os.write(1, raw):]


def main():
    mode, parent = sys.argv[1:]
    # Do not trust arbitrary modes; supervisor selects from a fixed list.
    if mode not in ('hash', 'probe', 'hang', 'flood', 'allocate', 'exit'):
        raise ValueError('unknown workload')
    if mode == 'hang':
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    confine(int(parent))
    write(b'RB-SBX-READY\n')
    data = sys.stdin.buffer.read(4097)
    if len(data) > 4096:
        raise ValueError('input cap')
    if mode == 'hash':
        write(hashlib.sha256(data).hexdigest().encode('ascii'))
    elif mode == 'probe':
        # Only synthetic fixture path supplied by the trusted test host.
        path = os.fsdecode(data)
        def denied(fn):
            try:
                fn()
            except OSError as e:
                return e.errno == errno.EPERM
            return False
        # Raw libc open checks kernel policy rather than the descriptor limit.
        libc = ctypes.CDLL(None, use_errno=True)  # existing process handle, no new library path
        libc.open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int]
        def raw_open(flags):
            ctypes.set_errno(0)
            fd = libc.open(os.fsencode(path), flags, 0o600)
            if fd >= 0:
                os.close(fd)
            return fd == -1 and ctypes.get_errno() == errno.EPERM
        def raw_socket():
            ctypes.set_errno(0)
            fd = libc.socket(socket.AF_INET, socket.SOCK_STREAM, 0)
            if fd >= 0: os.close(fd)
            return fd == -1 and ctypes.get_errno() == errno.EPERM
        # If the fork denial fails, terminate the unexpected child immediately.
        def fork_denied():
            try:
                pid = os.fork()
                if pid == 0: os._exit(99)
                os.waitpid(pid,0)
            except OSError as e: return e.errno == errno.EPERM
            return False
        result = dict(file_read=raw_open(os.O_RDONLY), file_write=raw_open(os.O_WRONLY),
                      network=raw_socket(), spawn=fork_denied(),
                      detach=denied(os.setsid), signal_other=denied(lambda: os.kill(int(parent),0)))
        write(json.dumps(result,sort_keys=True).encode('ascii'))
    elif mode == 'hang':
        while True:
            pass
    elif mode == 'flood':
        while True:
            write(b'x'*4096)
    elif mode == 'allocate':
        try: bytearray(256*1024**2)
        except MemoryError: write(b'LIMITED')
        else: write(b'UNLIMITED')
    else:
        os._exit(7)


if __name__ == '__main__':
    try: main()
    except BaseException:
        # Never output arbitrary exception content or paths into the audit ledger.
        try: write(b'RB-SBX-ERROR')
        finally: os._exit(71)

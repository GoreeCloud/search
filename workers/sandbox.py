"""Give up privileges in the current process (Linux x86_64).

``limit_resources`` bounds what the process may consume. ``lock_down`` then
installs a kernel system call filter that leaves only memory management, the
already open standard streams and exit. Files, sockets, new processes and
signals are refused afterwards, and neither step can be undone.
"""
from __future__ import annotations

import ctypes
import os
import platform
import resource

_PR_SET_NO_NEW_PRIVS = 38
_PR_SET_SECCOMP = 22
_SECCOMP_MODE_FILTER = 2
_AUDIT_ARCH_X86_64 = 0xC000003E
_FIRST_X32_CALL = 0x40000000
_ALLOW = 0x7FFF0000
_REFUSE = 0x00050000 | 1  # fail the call with EPERM
_KILL = 0x80000000
_LOAD, _EQUALS, _AT_LEAST, _RETURN = 0x20, 0x15, 0x35, 0x06

# System call numbers of the x86_64 Linux interface, which never change.
_PERMITTED = {
    "read": 0, "write": 1, "close": 3, "fstat": 5, "lseek": 8, "mmap": 9,
    "mprotect": 10, "munmap": 11, "brk": 12, "rt_sigaction": 13,
    "rt_sigprocmask": 14, "rt_sigreturn": 15, "mremap": 25, "madvise": 28,
    "getpid": 39, "exit": 60, "gettimeofday": 96, "sigaltstack": 131,
    "futex": 202, "restart_syscall": 219, "clock_gettime": 228,
    "exit_group": 231, "getrandom": 318,
}


class _Instruction(ctypes.Structure):
    _fields_ = (("code", ctypes.c_uint16), ("if_true", ctypes.c_uint8),
                ("if_false", ctypes.c_uint8), ("value", ctypes.c_uint32))


class _Program(ctypes.Structure):
    _fields_ = (("length", ctypes.c_uint16),
                ("instructions", ctypes.POINTER(_Instruction)))


def limit_resources(cpu_seconds: int, memory_bytes: int) -> None:
    """Bound CPU time and address space; forbid file growth and core dumps."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))


def _filter() -> list[tuple[int, int, int, int]]:
    program = [
        (_LOAD, 0, 0, 4),  # the calling convention
        (_EQUALS, 1, 0, _AUDIT_ARCH_X86_64),
        (_RETURN, 0, 0, _KILL),
        (_LOAD, 0, 0, 0),  # the system call number
        (_AT_LEAST, 0, 1, _FIRST_X32_CALL),
        (_RETURN, 0, 0, _KILL),
    ]
    for number in _PERMITTED.values():
        program += [(_EQUALS, 0, 1, number), (_RETURN, 0, 0, _ALLOW)]
    return [*program, (_RETURN, 0, 0, _REFUSE)]


def lock_down() -> None:
    """Install the filter and prove that it works, or raise."""
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("the document sandbox needs Linux on x86_64")
    if len(os.listdir("/proc/self/task")) != 1:
        raise RuntimeError("the document sandbox needs a single thread")
    steps = _filter()
    instructions = (_Instruction * len(steps))(*(_Instruction(*step) for step in steps))
    program = _Program(len(steps), instructions)
    libc = ctypes.CDLL(None, use_errno=True)
    unsigned = ctypes.c_ulong
    if libc.prctl(_PR_SET_NO_NEW_PRIVS, unsigned(1), unsigned(0), unsigned(0),
                  unsigned(0)) or libc.prctl(
                      _PR_SET_SECCOMP, unsigned(_SECCOMP_MODE_FILTER),
                      ctypes.byref(program), unsigned(0), unsigned(0)):
        raise RuntimeError("the kernel refused the document sandbox")
    try:
        os.close(os.open("/", os.O_RDONLY))
    except PermissionError:
        return
    raise RuntimeError("the document sandbox is not effective")

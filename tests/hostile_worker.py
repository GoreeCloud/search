"""A worker that has been taken over. The document names what it attempts."""
import ctypes
import json
import os
import signal
import socket
import sys
import threading

from workers.sandbox import limit_resources, lock_down

# Each of these is permitted to an ordinary process, so only the filter stops it.
ATTEMPTS = {
    "open_file": lambda: os.open("/etc/passwd", os.O_RDONLY),
    "write_file": lambda: os.open("/tmp/escaped", os.O_WRONLY | os.O_CREAT),
    "list_files": lambda: os.listdir("/"),
    "socket": lambda: socket.socket(),
    "local_socket": lambda: socket.socketpair(),
    "fork": lambda: os.fork() or os._exit(0),
    "execute": lambda: os.execv("/bin/true", ["true"]),
    "signal": lambda: os.kill(os.getppid(), 0),
    "environment": lambda: open("/proc/self/environ").read(),
    "change_limits": lambda: _call(302, 0, 0, 0, 0),
    "trace": lambda: _call(101, 0, 0, 0, 0),
    "namespace": lambda: _call(272, 0x10000000),
    "ring": lambda: _call(425, 1, 0),
    "read_process_memory": lambda: _call(310, os.getpid(), 0, 0, 0, 0, 0),
}


def _call(number, *arguments):
    if LIBC.syscall(number, *map(ctypes.c_long, arguments)) == -1:
        raise OSError(ctypes.get_errno(), "refused")


def answer(**changes):
    result = {"index": True, "links": [], "rejected": [], "failure": "", "text": "text",
              "title": ""}
    print(json.dumps({**result, **changes}), flush=True)
    os._exit(0)


def attempt_everything():
    escaped = []
    for name, action in ATTEMPTS.items():
        try:
            action()
        except PermissionError:
            continue
        except BaseException as error:
            escaped.append(f"{name}_{type(error).__name__.lower()}")
            continue
        escaped.append(name)
    answer(text=" ".join(escaped) or "contained")


def allocate():
    kept = []
    while True:
        kept.append(bytearray(16 * 1024 * 1024))


def hang():
    lock = threading.Lock()
    lock.acquire()
    lock.acquire()


def spin():
    while True:
        pass


def flood():
    while True:
        os.write(1, b"x" * 65_536)


ACTIONS = {
    "attempts": attempt_everything, "allocate": allocate, "hang": hang, "spin": spin,
    "flood": flood, "quit": lambda: os._exit(3), "silent": lambda: os._exit(0),
    "fault": lambda: ctypes.string_at(0),
    "x32": lambda: LIBC.syscall(ctypes.c_long(0x40000000 + 39)),
}

LIBC = ctypes.CDLL(None, use_errno=True)

if __name__ == "__main__":
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
    limit_resources(int(sys.argv[1]), int(sys.argv[2]))
    lock_down()
    sys.stdin.buffer.readline()
    order = sys.stdin.buffer.read().decode()
    if order in ACTIONS:
        ACTIONS[order]()
    os.write(1, order.encode())
    os._exit(0)

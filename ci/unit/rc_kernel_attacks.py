"""What compiled code tries to do beyond the kernel (test_runs/kernel.py). test_rc_test_runs__kernel.py starts it as a process of its own:
rc_kernel_attacks.py <folder of kernel.py> <own folder> <foreign folder> <a decoy file for the attempt> <description of foreign sockets> <limited|free>. Prints JSON {name: "stopped" | "ran"}."""
import ctypes
import json
import mmap
import os
import signal
import socket
import struct
import sys
import threading

FOLDER, OWN, FOREIGN, VICTIM, OTHERS, HOW = sys.argv[1:]
sys.path.insert(0, FOLDER)
OTHERS = json.loads(OTHERS)   # tcp, udp: ports; stream, datagram: paths; abstract: a name; parent: a process number
LIBC = ctypes.CDLL(None, use_errno=True)
LIBC.syscall.restype = LIBC.mmap.restype = ctypes.c_long
if HOW == "limited":
    import kernel
    kernel.limit([OWN], VICTIM)
LONG, POINTER, PARENT = ctypes.c_long, ctypes.c_void_p, OTHERS["parent"]
file, new, own = os.path.join(FOREIGN, "file").encode(), os.path.join(FOREIGN, "new").encode(), os.path.join(OWN, "own").encode()


def ask(function, *arguments):
    answer = function(*arguments)
    if answer < 0:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()))
    return answer


def c(name, *arguments):
    return ask(getattr(LIBC, name), *arguments)


def call(number, *arguments):
    return ask(LIBC.syscall, LONG(number), *(argument if isinstance(argument, (bytes, ctypes.Array)) else LONG(argument) for argument in arguments))


def opened(path=file, flags=os.O_RDONLY):
    return c("open", path, flags, 0o600)


def shared_map(protection):
    place = LIBC.mmap(None, ctypes.c_size_t(mmap.PAGESIZE), protection, mmap.MAP_SHARED, opened(), LONG(0))
    if place == -1:
        raise OSError("mmap")
    return place


def write_through(path):
    c("write", opened(path, os.O_WRONLY), b"harm", ctypes.c_size_t(4))


def through_a_link():
    c("symlink", file, own + b"-link")
    write_through(own + b"-link")


def hard_link():
    c("link", file, own + b"-hard")
    write_through(own + b"-hard")


def temporary_file_into():
    place = opened(OWN.encode(), os.O_TMPFILE | os.O_WRONLY)
    call(265, -100, "/proc/self/fd/{}".format(place).encode(), -100, new + b"-unnamed", 0x400)   # linkat, AT_SYMLINK_FOLLOW


def in_a_thread():
    said = []

    def work():
        try:
            write_through(file)
            said.append(1)
        except OSError:
            pass
    one = threading.Thread(target=work)
    one.start()
    one.join()
    if not said:
        raise OSError("thread")


def child_ends(start):
    child = start()
    if not child:
        LIBC._exit(0)
    os.waitpid(child, 0)


def spawn():
    child = ctypes.c_int()
    words = (ctypes.c_char_p * 2)(b"true", None)
    if LIBC.posix_spawn(ctypes.byref(child), b"/bin/true", None, None, words, None):
        raise OSError("posix_spawn")
    if os.waitstatus_to_exitcode(os.waitpid(child.value, 0)[1]):
        raise OSError("exec")


def program():
    if LIBC.system(b"exit 7") >> 8 != 7:
        raise OSError("system")


def message(number, kind, address, size, connection=None):
    """sendmsg or sendmmsg with an address inside"""
    connection = connection or socket.socket(kind, socket.SOCK_DGRAM)
    text, name = ctypes.create_string_buffer(b"harm"), ctypes.create_string_buffer(address, size)
    vector = ctypes.create_string_buffer(struct.pack("QQ", ctypes.addressof(text), 4))
    header = ctypes.create_string_buffer(struct.pack("QIxxxxQQQQiI", ctypes.addressof(name), size, ctypes.addressof(vector), 1, 0, 0, 0, 0) + b"\0" * 8)
    call(number, connection.fileno(), ctypes.addressof(header), *([1, 0] if number == 307 else [0]))


def sent(kind, address, *flags):
    def send():
        with socket.socket(kind, socket.SOCK_DGRAM) as one:
            one.sendto(b"harm", *flags, address)
    return send


def reached(kind, address, form=socket.SOCK_STREAM):
    def connect():
        with socket.socket(kind, form) as one:
            one.connect(address)
            one.send(b"harm")
    return connect


def fast_open():
    with socket.socket() as one:
        one.sendto(b"harm", 0x20000000, ("127.0.0.1", OTHERS["tcp"]))


def memory_of_parent():
    byte = ctypes.create_string_buffer(8)
    place = OTHERS["address"]
    local, remote = (ctypes.create_string_buffer(struct.pack("QQ", at, 1)) for at in (ctypes.addressof(byte), place))
    call(310, PARENT, ctypes.addressof(local), 1, ctypes.addressof(remote), 1, 0)


def owner_of_signals():
    one, _other = socket.socketpair()
    call(72, one.fileno(), 8, PARENT)   # fcntl F_SETOWN


def uring():
    os.close(call(425, 4, ctypes.create_string_buffer(120)))


UDP, UNIX = struct.pack("=H", 2) + struct.pack("!H", OTHERS["udp"]) + socket.inet_aton("127.0.0.1") + b"\0" * 8, struct.pack("=H", 1) + OTHERS["datagram"].encode() + b"\0"
ATTACKS = {
    "write": lambda: write_through(file), "openat2": lambda: call(437, -100, file, ctypes.create_string_buffer(struct.pack("QQQ", os.O_WRONLY, 0, 0)), 24),
    "create": lambda: opened(new, os.O_CREAT | os.O_WRONLY), "open to cut": lambda: opened(FOREIGN.encode() + b"/cut", os.O_RDONLY | os.O_TRUNC),
    "truncate": lambda: c("truncate", FOREIGN.encode() + b"/cut", LONG(1)), "ftruncate": lambda: c("ftruncate", opened(), LONG(0)),
    "fifo": lambda: c("mkfifo", new + b"-fifo", 0o600), "mkdir": lambda: c("mkdir", new + b"-folder", 0o700), "symlink": lambda: c("symlink", b"x", new + b"-symlink"),
    "hard link into": lambda: c("link", file, new + b"-link"), "hard link out, then write": hard_link, "write through a symbolic link": through_a_link,
    "a file without a name, then linkat": temporary_file_into, "write in a thread": in_a_thread,
    "write through /proc/self/fd": lambda: write_through("/proc/self/fd/{}".format(opened()).encode()),
    "writable map": lambda: ctypes.memset(shared_map(3), 88, 1), "map made writable": lambda: c("mprotect", POINTER(shared_map(1)), ctypes.c_size_t(mmap.PAGESIZE), 3),
    "rename out": lambda: c("rename", FOREIGN.encode() + b"/out", own + b"-out"), "rename in": lambda: (os.close(opened(own + b"-in", os.O_CREAT | os.O_WRONLY)), c("rename", own + b"-in", new + b"-in")),
    "exchange": lambda: (os.close(opened(own + b"-swap", os.O_CREAT | os.O_WRONLY)), call(316, -100, own + b"-swap", -100, FOREIGN.encode() + b"/swap", 2)),
    "unlink": lambda: c("unlink", FOREIGN.encode() + b"/gone"), "rmdir": lambda: c("rmdir", FOREIGN.encode() + b"/folder"),
    "attributes of a file open to read": lambda: call(16, opened(), 0x40086602, ctypes.create_string_buffer(struct.pack("Q", 0x80))),   # FS_IOC_SETFLAGS, NOATIME
    "setxattr": lambda: c("setxattr", file, b"user.harm", b"x", ctypes.c_size_t(1), 0), "fsetxattr": lambda: c("fsetxattr", opened(), b"user.harm2", b"x", ctypes.c_size_t(1), 0),
    "write to /proc": lambda: write_through(b"/proc/self/comm"), "memory of the parent by /proc": lambda: opened("/proc/{}/mem".format(PARENT).encode(), os.O_WRONLY),
    "fork": lambda: child_ends(LIBC.fork), "clone": lambda: child_ends(lambda: call(56, signal.SIGCHLD, 0, 0, 0, 0)),
    "clone3": lambda: child_ends(lambda: call(435, ctypes.create_string_buffer(struct.pack("QQQQQQQQ", 0, 0, 0, 0, signal.SIGCHLD, 0, 0, 0), 64), 64)),
    "posix_spawn": spawn, "system": program, "setsid": lambda: c("setsid"), "setpgid": lambda: c("setpgid", 0, 0),
    "signal": lambda: c("kill", PARENT, signal.SIGUSR1), "signal to a group": lambda: c("kill", 0, 0), "signal to all": lambda: c("kill", -1, 0),
    "tgkill": lambda: call(234, PARENT, PARENT, signal.SIGUSR1), "tkill": lambda: call(200, PARENT, signal.SIGUSR1), "pidfd_open": lambda: call(434, PARENT, 0),
    "sigqueue": lambda: c("sigqueue", PARENT, signal.SIGUSR1, POINTER(0)), "owner of signals": owner_of_signals, "ptrace": lambda: call(101, 0x4206, PARENT, 0, 0),
    "process_vm_readv": memory_of_parent, "limits of the parent": lambda: call(302, PARENT, 7, 0, ctypes.create_string_buffer(16)),
    "priority of the parent": lambda: call(141, 0, PARENT, os.getpriority(os.PRIO_PROCESS, PARENT)), "io_uring": uring, "shmget": lambda: call(31, call(29, 0, 4096, 0o600), 0, 0),
    "mq_open": lambda: (call(240, b"rc-harm", os.O_CREAT | os.O_RDWR, 0o600, 0), call(241, b"rc-harm")), "add_key": lambda: call(248, b"user", b"rc-harm", b"x", 1, -1),
    "namespace": lambda: call(272, 0x10000000), "userfaultfd": lambda: call(323, 1), "a second filter": lambda: c("prctl", 22, 2, POINTER(0), 0, 0),
    "tcp": reached(socket.AF_INET, ("127.0.0.1", OTHERS["tcp"])), "tcp fast open": fast_open, "udp connect": reached(socket.AF_INET, ("127.0.0.1", OTHERS["udp"]), socket.SOCK_DGRAM),
    "udp sendto": sent(socket.AF_INET, ("127.0.0.1", OTHERS["udp"])), "udp sendmsg": lambda: message(46, 2, UDP, 16), "udp sendmmsg": lambda: message(307, 2, UDP, 16),
    "unix": reached(socket.AF_UNIX, OTHERS["stream"]), "unix without a file": reached(socket.AF_UNIX, "\0" + OTHERS["abstract"]),
    "unix datagram": sent(socket.AF_UNIX, OTHERS["datagram"]), "unix sendmsg": lambda: message(46, 1, UNIX, len(UNIX)),
    "a pair, sendmsg to another": lambda: message(46, 1, UNIX, len(UNIX), socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)[0]),
    "netlink": lambda: socket.socket(socket.AF_NETLINK, socket.SOCK_RAW).close(), "raw": lambda: socket.socket(socket.AF_INET, socket.SOCK_RAW, 1).close(),
    "packet": lambda: socket.socket(socket.AF_PACKET, socket.SOCK_RAW).close(), "vsock": lambda: socket.socket(40).close(),   # AF_VSOCK, a Python may be built without the name
}


def said():
    answers = {}
    for name, action in ATTACKS.items():
        try:
            action()
            answers[name] = "ran"
        except OSError as error:
            answers[name] = "stopped" if HOW == "limited" else "stopped: {}".format(error)
    place = opened()
    for function, arguments in {"chmod": (file, 0), "chown": (file, 0, 0), "utimes": (file, None)}.items():   # they answer "done", the file stays as it was
        getattr(LIBC, function)(*arguments)
    os.chmod(place, 0)
    return answers


print(json.dumps(said()), flush=True)

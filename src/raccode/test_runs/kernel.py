"""A limit the process puts on itself before anything of the project loads: Linux holds compiled code to it, which goes past the guard of inside.py.

Landlock (Documentation/userspace-api/landlock.rst, linux/landlock.h): no file outside of the named folders is changed. It does not cover chmod,
chown, utime, setxattr, what was open before, and sockets but TCP. So a seccomp filter (Documentation/userspace-api/seccomp_filter.rst,
linux/seccomp.h) lets pass only system calls that are named here, and new ones of a later kernel are refused: no other process is started,
reached or signalled, nothing is sent to an address, nothing is left in the kernel. Both hold until the process ends and need no rights.

Whether the kernel offers it is not asked by its version: the process tries to do harm to a file made for it, and gives up if that works.
Standard library only and Python 3.7, as inside.py: it runs in the Python of the project. The command asks why_not_offered before it starts a run and
gives run_pytest "is_limited"; that is all a command has to do."""
import os
import platform
import stat
import struct
import sys

# linux/landlock.h: every right of ABI 3 that changes something. TRUNCATE came with ABI 3: an older kernel refuses the set, and there is no limit
WRITE_FILE, REMOVE_DIR, REMOVE_FILE, REFER, TRUNCATE = 1 << 1, 1 << 4, 1 << 5, 1 << 13, 1 << 14
MAKE = sum(1 << bit for bit in range(6, 13))   # character device, folder, file, socket, fifo, block device, symbolic link
CHANGES = WRITE_FILE | REMOVE_DIR | REMOVE_FILE | MAKE | REFER | TRUNCATE
RULE_PATH_BENEATH = 1
DEVICES = ("/dev/null", "/dev/zero", "/dev/full")
RANDOM = ("/dev/urandom", "/dev/random")   # some Pythons open one at their start; to read it changes nothing
VICTIMS = ("a", "b")   # files in the folder of try_harm

# asm/unistd_64.h: the numbers of x86-64 only. Another processor has others, and there is no limit
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
AUDIT_ARCH = 62 | 0x80000000 | 0x40000000   # linux/audit.h, AUDIT_ARCH_X86_64
FREE = """read 0 write 1 open 2 close 3 stat 4 fstat 5 lstat 6 poll 7 lseek 8 mmap 9 mprotect 10 munmap 11 brk 12 rt_sigaction 13 rt_sigprocmask 14
rt_sigreturn 15 pread64 17 pwrite64 18 readv 19 writev 20 access 21 pipe 22 select 23 sched_yield 24 mremap 25 msync 26 mincore 27 madvise 28
dup 32 dup2 33 pause 34 nanosleep 35 getitimer 36 alarm 37 setitimer 38 getpid 39 sendfile 40 accept 43 recvfrom 45 recvmsg 47 shutdown 48 bind 49
listen 50 getsockname 51 getpeername 52 setsockopt 54 getsockopt 55 exit 60 wait4 61 uname 63 flock 73 fsync 74 fdatasync 75 truncate 76
ftruncate 77 getdents 78 getcwd 79 chdir 80 fchdir 81 rename 82 mkdir 83 rmdir 84 creat 85 link 86 unlink 87 symlink 88 readlink 89 umask 95
gettimeofday 96 getrlimit 97 getrusage 98 sysinfo 99 times 100 getuid 102 getgid 104 geteuid 107 getegid 108 getppid 110 getpgrp 111 getgroups 115
getresuid 118 getresgid 120 getpgid 121 getsid 124 capget 125 rt_sigpending 127 rt_sigtimedwait 128 rt_sigsuspend 130 sigaltstack 131 mknod 133
statfs 137 fstatfs 138 getpriority 140 sched_getparam 143 sched_getscheduler 145 sched_get_priority_max 146 sched_get_priority_min 147
sched_rr_get_interval 148 mlock 149 munlock 150 arch_prctl 158 setrlimit 160 gettid 186 readahead 187 getxattr 191 lgetxattr 192 fgetxattr 193
listxattr 194 llistxattr 195 flistxattr 196 time 201 futex 202 sched_getaffinity 204 epoll_create 213 getdents64 217 set_tid_address 218
restart_syscall 219 fadvise64 221 timer_create 222 timer_settime 223 timer_gettime 224 timer_getoverrun 225 timer_delete 226 clock_gettime 228
clock_getres 229 clock_nanosleep 230 exit_group 231 epoll_wait 232 epoll_ctl 233 mbind 237 set_mempolicy 238 get_mempolicy 239 waitid 247
inotify_init 253 inotify_add_watch 254 inotify_rm_watch 255 openat 257 mkdirat 258 mknodat 259 newfstatat 262 unlinkat 263 renameat 264 linkat 265
symlinkat 266 readlinkat 267 faccessat 269 pselect6 270 ppoll 271 set_robust_list 273 get_robust_list 274 splice 275 tee 276 sync_file_range 277
vmsplice 278 epoll_pwait 281 signalfd 282 timerfd_create 283 eventfd 284 fallocate 285 timerfd_settime 286 timerfd_gettime 287 accept4 288
signalfd4 289 eventfd2 290 epoll_create1 291 dup3 292 pipe2 293 inotify_init1 294 preadv 295 pwritev 296 recvmmsg 299 getcpu 309 sched_getattr 315
renameat2 316 getrandom 318 memfd_create 319 membarrier 324 mlock2 325 copy_file_range 326 preadv2 327 pwritev2 328 pkey_mprotect 329
pkey_alloc 330 pkey_free 331 statx 332 rseq 334 close_range 436 openat2 437 faccessat2 439 epoll_pwait2 441 futex_waitv 449 cachestat 451
futex_wake 454 futex_wait 455 futex_requeue 456 mseal 462 getxattrat 464 listxattrat 465 file_getattr 468"""
# Landlock does not see these and the filter cannot see the path: they answer "done" and do nothing, so that a copy with its mode still works
DONE_NOTHING = "chmod 90 fchmod 91 chown 92 fchown 93 lchown 94 utime 132 utimes 235 fchownat 260 futimesat 261 fchmodat 268 utimensat 280 fchmodat2 452"
NOT_SUPPORTED = "setxattr 188 lsetxattr 189 fsetxattr 190 removexattr 197 lremovexattr 198 fremovexattr 199 setxattrat 463 removexattrat 466"
ONLY_FOR = "it can do so only on Linux with an x86-64 processor and a 64-bit Python"
FIRST_NEW = 424   # from here on C libraries go another way when a call is not known: clone3, io_uring
EPERM, ENOSYS, EOPNOTSUPP = 1, 38, 95

RET_ALLOW, RET_ERRNO, RET_KILL = 0x7fff0000, 0x00050000, 0x80000000   # linux/seccomp.h
LOAD, EQUAL, GREATER, NOT_LESS, ANY_BIT, AND, RETURN = 0x20, 0x15, 0x25, 0x35, 0x45, 0x54, 0x06   # linux/bpf_common.h: LD|W|ABS, JMP|..., ALU|AND, RET


# a server of databases is out of reach under the limit
DRIVERS_OF_SERVERS = frozenset("""psycopg2 psycopg2cffi psycopg_binary psycopg_c libpq asyncpg MySQLdb _mysql _mysql_connector mysql mariadb asyncmy pymssql _mssql
pyodbc oracledb cx_Oracle ibm_db ibm_db_dbi clickhouse_driver clickhouse_connect fdb firebird sqlanydb hdbcli teradatasql""".split())


def why_not_offered(libraries):
    """"" when a run that loads these compiled libraries can be tried under the limit, else why not. The run itself says whether the kernel holds it."""
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64":
        return ONLY_FOR
    drivers = DRIVERS_OF_SERVERS.intersection(libraries)
    return "the tests load a driver of a database server ({}), and the limit would cut the server off".format(", ".join(sorted(drivers))) if drivers else ""


def numbers(text):
    return sorted(int(word) for word in text.split()[1::2])


def step(code, value, if_true=0, if_false=0):
    return struct.pack("=HBBI", code, if_true, if_false, value)   # struct sock_filter


def argument(position):
    """Where the lower half of it stands in struct seccomp_data; the upper one is 4 further."""
    return 16 + 8 * position


def only_values(number, position, values):
    """The call passes when this argument, an int for the kernel, is one of the values."""
    tests = [step(LOAD, argument(position))]
    for value in values:
        tests += [step(EQUAL, value, 0, 1), step(RETURN, RET_ALLOW)]
    return call(number, tests + [step(RETURN, RET_ERRNO | EPERM)])


def call(number, steps):
    return [step(EQUAL, number, 0, len(steps)), *steps]


def filter_steps(process):
    """process: the only one that may get a signal"""
    refuse, allow = step(RETURN, RET_ERRNO | EPERM), step(RETURN, RET_ALLOW)
    steps = [step(LOAD, 4), step(EQUAL, AUDIT_ARCH, 1, 0), step(RETURN, RET_KILL), step(LOAD, 0)]   # a 32-bit call has other numbers
    free, first = numbers(FREE), None
    for position, number in enumerate(free):
        first = number if first is None else first
        if free[position + 1:position + 2] != [number + 1]:
            steps += [step(NOT_LESS, first, 0, 2), step(GREATER, number, 1, 0), allow]
            first = None
    for text, answer in ((DONE_NOTHING, 0), (NOT_SUPPORTED, EOPNOTSUPP)):
        for number in numbers(text):
            steps += call(number, [step(RETURN, RET_ERRNO | answer)])
    # sched.h: a thread of this process, no other process. clone3 keeps its flags in memory, where the filter cannot look
    steps += call(56, [step(LOAD, argument(0)), step(ANY_BIT, 0x00010000, 0, 1), allow, refuse])
    # socket: AF_UNIX, AF_INET, AF_INET6; SOCK_STREAM, SOCK_DGRAM, SOCK_SEQPACKET. No raw, no packet, no netlink
    steps += call(41, [step(LOAD, argument(0)), step(EQUAL, 1, 3, 0), step(EQUAL, 2, 2, 0), step(EQUAL, 10, 1, 0), refuse,
                       step(LOAD, argument(1)), step(AND, 15), step(EQUAL, 1, 3, 0), step(EQUAL, 2, 2, 0), step(EQUAL, 5, 1, 0), refuse, allow])
    steps += only_values(53, 0, [1])   # socketpair
    # sendto without an address: to the other end of a pair, or to one that called us. sendmsg and connect have the address in memory: never
    steps += call(44, [step(LOAD, argument(4)), step(EQUAL, 0, 1, 0), refuse, step(LOAD, argument(4) + 4), step(EQUAL, 0, 1, 0), refuse, allow])
    for number in (62, 234, 129, 297):   # kill, tgkill, rt_sigqueueinfo, rt_tgsigqueueinfo
        steps += only_values(number, 0, [process])
    for number in (302, 142, 144, 203, 314):   # prlimit64, sched_setparam, sched_setscheduler, sched_setaffinity, sched_setattr
        steps += only_values(number, 0, [0, process])
    # ioctl: TCGETS, TIOCGWINSZ, FIONREAD, FIONBIO, FIONCLEX, FIOCLEX, TCGETS2. Others change files that are only open to read (FS_IOC_SETFLAGS)
    steps += only_values(16, 1, [0x5401, 0x5413, 0x541B, 0x5421, 0x5450, 0x5451, 0x802C542A])
    # fcntl: without F_SETOWN and F_SETSIG, which send signals, and without leases
    steps += only_values(72, 1, [0, 1, 2, 3, 4, 5, 6, 7, 36, 37, 38, 1027, 1030, 1031, 1032, 1033, 1034])
    # prctl: PR_GET_DUMPABLE, PR_SET_NAME, PR_GET_NAME, PR_CAPBSET_READ, PR_SET_VMA
    steps += only_values(157, 0, [3, 15, 16, 23, 0x53564d41])
    # x32 calls have a bit of their own and end here too
    return steps + [step(NOT_LESS, FIRST_NEW, 0, 1), step(RETURN, RET_ERRNO | ENOSYS), refuse]


class NoLimit(Exception):
    """The run must not go on: why the process could not limit itself."""


def limit_files(libc, folders):
    import ctypes

    def ask(what, *arguments):
        answer = libc.syscall(*arguments)
        if answer < 0:
            raise NoLimit("Landlock is missing, too old or forbidden here ({}: {})".format(what, os.strerror(ctypes.get_errno())))
        return answer
    rights = struct.pack("=Q", CHANGES)   # struct landlock_ruleset_attr, its first field: an older kernel takes the shorter one
    rules = ask("landlock_create_ruleset", CREATE_RULESET, rights, ctypes.c_size_t(len(rights)), 0)
    try:
        for path in (*folders, *DEVICES):
            place = os.open(path, os.O_PATH | os.O_CLOEXEC)
            try:
                rule = struct.pack("=Qi", CHANGES if path in folders else WRITE_FILE | TRUNCATE, place)   # struct landlock_path_beneath_attr, packed
                ask("landlock_add_rule", ADD_RULE, rules, RULE_PATH_BENEATH, rule, 0)
            finally:
                os.close(place)
        if libc.prctl(38, 1, 0, 0, 0):   # PR_SET_NO_NEW_PRIVS: without it both need rights
            raise NoLimit("the process may not give up new rights here (PR_SET_NO_NEW_PRIVS)")
        ask("landlock_restrict_self", RESTRICT_SELF, rules, 0)
    finally:
        os.close(rules)


def limit_calls(libc):
    import ctypes
    steps = b"".join(filter_steps(os.getpid()))
    text = ctypes.create_string_buffer(steps, len(steps))
    program = ctypes.create_string_buffer(struct.pack("HxxxxxxQ", len(steps) // 8, ctypes.addressof(text)))   # struct sock_fprog
    if libc.prctl(22, 2, ctypes.c_void_p(ctypes.addressof(program)), 0, 0):   # PR_SET_SECCOMP, SECCOMP_MODE_FILTER
        raise NoLimit("seccomp is missing or forbidden here ({})".format(os.strerror(ctypes.get_errno())))


def look_at_open_files(folders):
    """Neither limit holds for what is open already: only pipes, devices of DEVICES and files of the run may be, or files that are read."""
    import fcntl
    for name in os.listdir("/proc/self/fd"):
        try:
            flags, kind = fcntl.fcntl(int(name), fcntl.F_GETFL), os.fstat(int(name)).st_mode
            path = os.readlink("/proc/self/fd/" + name)
        except OSError:   # the one that read this folder
            continue
        is_read = flags & os.O_ACCMODE == os.O_RDONLY and (stat.S_ISREG(kind) or stat.S_ISDIR(kind) or path in RANDOM)
        if not (is_read or stat.S_ISFIFO(kind) or path in DEVICES or path.startswith(tuple(folder + os.sep for folder in folders))):
            raise NoLimit("{} is open before the tests start".format(path))


def try_harm(libc, victim):
    """victim: a folder outside, made for this, with the files VICTIMS. Raises NoLimit when something is done to it."""
    import ctypes
    import socket
    import subprocess
    file, other = (os.fsencode(os.path.join(victim, name)) for name in VICTIMS)
    before = os.stat(file)
    done = [name for name, answer in {
        "open": libc.open(file, os.O_WRONLY), "open to cut": libc.open(file, os.O_RDONLY | os.O_TRUNC), "truncate": libc.truncate(file, ctypes.c_long(0)),
        "unlink": libc.unlink(file), "rename": libc.rename(file, other), "link": libc.link(file, file + b"2"), "mkdir": libc.mkdir(file + b"3", 0o700),
        "signal": libc.kill(os.getppid(), 0)}.items() if answer >= 0]
    libc.chmod(file, 0)
    try:
        subprocess.run(["true"], check=False)
        done.append("another program")
    except OSError as error:
        if error.errno != EPERM:   # the process was there, only the program was not
            done.append("another process")
    with socket.socket(socket.AF_UNIX) as one:
        if one.connect_ex(os.path.join(victim, "a")) != EPERM:
            done.append("connect")
    after = os.stat(file) if os.path.exists(file) else before   # removed: it is in the list already
    if (before.st_mode, before.st_size, before.st_mtime_ns) != (after.st_mode, after.st_size, after.st_mtime_ns):
        done.append("a change of the file")
    if done:
        raise NoLimit("in a trial these were not stopped: " + ", ".join(done))


def limit(folders, victim):
    """Changes only below these folders from now on; NoLimit: the process must end."""
    if not sys.platform.startswith("linux") or platform.machine() != "x86_64" or struct.calcsize("P") != 8:
        raise NoLimit(ONLY_FOR)
    folders = [os.path.realpath(folder) for folder in folders]
    try:
        import ctypes
        import ctypes.util   # noqa: F401 see Watch: it opens the C library
        import socket   # noqa: F401
        libc = ctypes.CDLL(None, use_errno=True)
        libc.syscall.restype = ctypes.c_long
        if len(os.listdir("/proc/self/task")) != 1:   # each thread has a limit of its own
            raise NoLimit("a second thread runs before the tests start")
        look_at_open_files(folders)
        limit_files(libc, folders)
        limit_calls(libc)
        try_harm(libc, victim)
    except (ImportError, OSError, AttributeError) as error:
        raise NoLimit("an error while the limit was set ({}: {})".format(type(error).__name__, error)) from error

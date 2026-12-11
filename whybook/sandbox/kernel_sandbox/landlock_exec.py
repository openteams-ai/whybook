"""Starts a command under Landlock: `python -I -S landlock_exec.py <rules> -- <command>`.

The Landlock backend (landlock.py) puts this script before the kernel's
command, as it puts bubblewrap there. The script applies the rules to its own
process, then replaces itself with the command. The command keeps the rules,
and so does every process that it starts. The script imports only the
standard library, and runs with -I -S, so that it imports no file of the
kernel's folder or environment.

<rules> is JSON: a list of [access, target], where access is a key of ACCESS
and target is a path, or a descriptor that the provisioner opened and checked.
Each descriptor is closed once its rule is added, so the command does not get
it. Every TCP bind and connect is refused. From ABI 6 on, so are connections to
abstract Unix sockets and signals to processes outside the sandbox.
"""

from __future__ import annotations

import ctypes
import functools
import json
import os
import stat
import struct
import sys

# The numbers of Landlock's system calls, the same on every architecture but Alpha.
CREATE_RULESET, ADD_RULE, RESTRICT_SELF = 444, 445, 446
CREATE_RULESET_VERSION = 1 << 0
RULE_PATH_BENEATH = 1
PR_SET_NO_NEW_PRIVS = 38
# The first version that can refuse TCP, in Linux 6.7.
MIN_ABI = 4

EXECUTE = 1 << 0
WRITE_FILE = 1 << 1
READ_FILE = 1 << 2
READ_DIR = 1 << 3
TRUNCATE = 1 << 14
IOCTL_DEV = 1 << 15
# The rights that a rule on a file, not a folder, may hold.
FILE_RIGHTS = EXECUTE | WRITE_FILE | READ_FILE | TRUNCATE | IOCTL_DEV
BIND_TCP = 1 << 0
CONNECT_TCP = 1 << 1
SCOPE_ABSTRACT_UNIX_SOCKET = 1 << 0
SCOPE_SIGNAL = 1 << 1

ACCESS = {
    "ro": EXECUTE | READ_FILE | READ_DIR,
    "rw": ~0,
    "proc": READ_FILE | READ_DIR,
    "device": READ_FILE | WRITE_FILE | TRUNCATE,
}


class LandlockError(OSError):
    pass


@functools.cache
def _libc() -> ctypes.CDLL:
    # Loaded on first use: the provisioner imports this module on macOS and Windows too.
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    return libc


def _call(number: int, *args) -> int:
    result = _libc().syscall(ctypes.c_long(number), *args)
    if result < 0:
        error = ctypes.get_errno()
        raise LandlockError(error, os.strerror(error))
    return result


def abi() -> int:
    """The version of Landlock's interface that this Linux kernel has; 0 when it has none or does not enable it."""
    if not sys.platform.startswith("linux"):
        return 0
    try:
        return _call(CREATE_RULESET, None, ctypes.c_size_t(0), ctypes.c_uint32(CREATE_RULESET_VERSION))
    except LandlockError:
        return 0


def handled_fs(version: int) -> int:
    """Every filesystem right that ABI `version` has: 13 in ABI 1, then REFER (2), TRUNCATE (3) and IOCTL_DEV (5)."""
    count = 13 + (version >= 2) + (version >= 3) + (version >= 5)
    return (1 << count) - 1


def restrict(rules: list[list], version: int) -> None:
    """Applies `rules` to this process and to the processes that it starts."""
    fs = handled_fs(version)
    attr = struct.pack("=QQQ", fs, BIND_TCP | CONNECT_TCP, SCOPE_ABSTRACT_UNIX_SOCKET | SCOPE_SIGNAL)
    # ABI 4 and 5 know no scopes, and refuse a struct that holds them.
    attr = attr if version >= 6 else attr[:16]
    ruleset = _call(CREATE_RULESET, ctypes.c_char_p(attr), ctypes.c_size_t(len(attr)), ctypes.c_uint32(0))
    try:
        for access, target in rules:
            try:
                descriptor = target if isinstance(target, int) else os.open(target, os.O_PATH | os.O_CLOEXEC)
            except OSError as error:
                raise LandlockError(error.errno, f"{error.strerror}: {target}") from None
            try:
                rights = ACCESS[access] & fs
                if not stat.S_ISDIR(os.fstat(descriptor).st_mode):
                    rights &= FILE_RIGHTS
                rule = struct.pack("=Qi", rights, descriptor)
                try:
                    _call(
                        ADD_RULE,
                        ctypes.c_int(ruleset),
                        ctypes.c_int(RULE_PATH_BENEATH),
                        ctypes.c_char_p(rule),
                        ctypes.c_uint32(0),
                    )
                except LandlockError as error:
                    raise LandlockError(error.errno, f"{error.strerror}, in the rule for {target}") from None
            finally:
                os.close(descriptor)
        if _libc().prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
            error = ctypes.get_errno()
            raise LandlockError(error, os.strerror(error))
        _call(RESTRICT_SELF, ctypes.c_int(ruleset), ctypes.c_uint32(0))
    finally:
        os.close(ruleset)


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[2] != "--":
        print("usage: landlock_exec.py <rules> -- <command>", file=sys.stderr)
        return 2
    version = abi()
    if version < MIN_ABI:
        print(
            f"landlock: this Linux kernel has Landlock ABI {version}, and the sandbox needs {MIN_ABI}", file=sys.stderr
        )
        return 1
    try:
        restrict(json.loads(argv[1]), version)
    except OSError as error:
        print(f"landlock: {error.strerror}", file=sys.stderr)
        return 1
    command = argv[3:]
    try:
        os.execv(command[0], command)
    except OSError as error:
        print(f"landlock: {command[0]} cannot run: {error.strerror}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Checks whether a Jupyter kernel can run in a Windows process security environment.

Windows 11 24H2 and 25H2 have the process security environment (PSEC) from
their August 2026 updates: `CreateProcessSecurityEnvironment` in
processmodel.dll takes a policy as a FlatBuffer, and `CreateProcessW` starts a
program under it. Microsoft's MXC (github.com/microsoft/mxc, MIT) wraps the
same calls; this script calls them through ctypes, with the standard library
alone, and encodes the policy by hand.

The script reports, for each network policy in VARIANTS:

- whether a Python program in the sandbox can read the user's files, list
  folders, write where it may and may not, and open another process;
- whether it can reach the internet, or a server on the host's loopback;
- whether a program outside can connect to a server in the sandbox, which a
  kernel needs, because pyzmq's Windows wheels have no IPC transport.

It then starts ipykernel in the sandbox, runs code through jupyter_client,
and interrupts a cell through the event that jupyter_client hands to kernels
on Windows (`JPY_INTERRUPT_EVENT`).

    python windows_psec.py [--require] [--report report.json] [--logs folder]
    python windows_psec.py --self-test

--self-test checks the FlatBuffer encoder on any system. Without --require,
a host without PSEC is reported and the script exits with 0.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# The policy: a FlatBuffer of ProcessSecurityEnvironment.fbs, which MXC vendors
# under external/windows-sdk/ (MIT, Copyright (c) Microsoft Corporation). Each
# table lists that schema's fields in slot order.

SCHEMA = {
    "ProcessSecurityEnvironment": [
        ("version", "version"),
        ("capabilities", "string"),
        ("disallow_win32k_system_calls", "bool"),
        ("ui_restrictions", "u64"),
        ("fs_read_write", "strings"),
        ("fs_read_only", "strings"),
        ("fs_deny", "strings"),
        ("network_policy", ("table", "NetworkPolicy")),
        ("fs_enumerate", "strings"),
    ],
    "NetworkPolicy": [
        ("proxy", ("table", "ProxyInfo")),
        ("egress", ("table", "EndpointPolicy")),
        ("allowed_appcontainer_peer", "string"),
        ("ingress", ("table", "IngressPolicy")),
    ],
    "ProxyInfo": [("url", "string")],
    "EndpointPolicy": [
        ("default_action", "u8"),
        ("allow", ("tables", "EndpointRule")),
        ("deny", ("tables", "EndpointRule")),
    ],
    "IngressPolicy": [("default_action", "u8"), ("host_loopback", "u8")],
    "EndpointRule": [
        ("destinations", ("tables", "DestinationRule")),
        ("ports", ("tables", "PortRule")),
    ],
    "DestinationRule": [
        ("subnet", ("table", "IpSubnet")),
        ("except", ("tables", "IpSubnet")),
    ],
    "IpSubnet": [("address", "string"), ("prefix_length", "u8")],
    "PortRule": [("protocol", "u8"), ("port", "u16"), ("end_port", "u16")],
}

DENY, ALLOW = 0, 1

# (size, alignment, struct format) of the fields stored in the table itself.
INLINE = {
    "version": (4, 2, "<HH"),
    "bool": (1, 1, "<B"),
    "u8": (1, 1, "<B"),
    "u16": (2, 2, "<H"),
    "u64": (8, 8, "<Q"),
}


def _align(buffer: bytearray, alignment: int) -> None:
    buffer.extend(b"\0" * (-len(buffer) % alignment))


def _write_string(buffer: bytearray, text: str) -> int:
    _align(buffer, 4)
    position = len(buffer)
    data = text.encode("utf-8")
    buffer.extend(struct.pack("<I", len(data)) + data + b"\0")
    return position


def _write_vector(buffer: bytearray, items: list, write_item) -> int:
    _align(buffer, 4)
    position = len(buffer)
    buffer.extend(struct.pack("<I", len(items)) + b"\0" * (4 * len(items)))
    for index, item in enumerate(items):
        slot = position + 4 + 4 * index
        struct.pack_into("<I", buffer, slot, write_item(item) - slot)
    return position


def _write_table(buffer: bytearray, name: str, values: dict) -> int:
    """Writes the vtable, then the table, then what the table points to: every offset points forward."""
    fields = SCHEMA[name]
    unknown = set(values) - {field for field, _ in fields}
    if unknown:
        raise ValueError(f"{name} has no field {sorted(unknown)}")
    present = [(slot, field, kind) for slot, (field, kind) in enumerate(fields) if values.get(field) is not None]
    # Larger fields first, so that each one is aligned within the table.
    layout = sorted(present, key=lambda item: -(INLINE[item[2]][0] if isinstance(item[2], str) and item[2] in INLINE else 4))
    offsets = {}
    size = 4
    for slot, _field, kind in layout:
        width, alignment = (INLINE[kind][0], INLINE[kind][1]) if isinstance(kind, str) and kind in INLINE else (4, 4)
        size += -size % alignment
        offsets[slot] = size
        size += width
    table_alignment = max([4] + [INLINE[kind][1] for _s, _f, kind in present if isinstance(kind, str) and kind in INLINE])
    size += -size % table_alignment
    slots = (max(offsets) + 1) if offsets else 0

    _align(buffer, 2)
    vtable = len(buffer)
    buffer.extend(struct.pack(f"<HH{slots}H", 4 + 2 * slots, size, *(offsets.get(slot, 0) for slot in range(slots))))
    _align(buffer, table_alignment)
    table = len(buffer)
    buffer.extend(struct.pack("<i", table - vtable) + b"\0" * (size - 4))

    for slot, field, kind in present:
        value = values[field]
        at = table + offsets[slot]
        if isinstance(kind, str) and kind in INLINE:
            packed = struct.pack(INLINE[kind][2], *(value if kind == "version" else (int(value),)))
            buffer[at : at + len(packed)] = packed
            continue
        if kind == "string":
            target = _write_string(buffer, value)
        elif kind == "strings":
            target = _write_vector(buffer, list(value), lambda text: _write_string(buffer, text))
        elif kind[0] == "table":
            target = _write_table(buffer, kind[1], value)
        else:
            target = _write_vector(buffer, list(value), lambda item, child=kind[1]: _write_table(buffer, child, item))
        struct.pack_into("<I", buffer, at, target - at)
    return table


def encode(policy: dict) -> bytes:
    """The FlatBuffer of a ProcessSecurityEnvironment, with the file identifier "PSEC"."""
    buffer = bytearray(b"\0\0\0\0PSEC")
    root = _write_table(buffer, "ProcessSecurityEnvironment", policy)
    struct.pack_into("<I", buffer, 0, root)
    _align(buffer, 8)
    return bytes(buffer)


def _read_table(data: bytes, name: str, table: int) -> dict:
    vtable = table - struct.unpack_from("<i", data, table)[0]
    vtable_size = struct.unpack_from("<H", data, vtable)[0]
    values = {}
    for slot, (field, kind) in enumerate(SCHEMA[name]):
        if 4 + 2 * slot >= vtable_size:
            break
        offset = struct.unpack_from("<H", data, vtable + 4 + 2 * slot)[0]
        if not offset:
            continue
        at = table + offset
        if isinstance(kind, str) and kind in INLINE:
            unpacked = struct.unpack_from(INLINE[kind][2], data, at)
            values[field] = tuple(unpacked) if kind == "version" else unpacked[0]
            continue
        target = at + struct.unpack_from("<I", data, at)[0]
        if kind == "string":
            values[field] = _read_string(data, target)
        elif kind == "strings":
            values[field] = [_read_string(data, item) for item in _read_vector(data, target)]
        elif kind[0] == "table":
            values[field] = _read_table(data, kind[1], target)
        else:
            values[field] = [_read_table(data, kind[1], item) for item in _read_vector(data, target)]
    return values


def _read_string(data: bytes, position: int) -> str:
    length = struct.unpack_from("<I", data, position)[0]
    return data[position + 4 : position + 4 + length].decode("utf-8")


def _read_vector(data: bytes, position: int) -> list[int]:
    count = struct.unpack_from("<I", data, position)[0]
    slots = [position + 4 + 4 * index for index in range(count)]
    return [slot + struct.unpack_from("<I", data, slot)[0] for slot in slots]


def decode(data: bytes) -> dict:
    if data[4:8] != b"PSEC":
        raise ValueError("not a PSEC FlatBuffer")
    return _read_table(data, "ProcessSecurityEnvironment", struct.unpack_from("<I", data, 0)[0])


# The policy of the script in microsoft/mxc#1840, which ran `cmd /c exit` in a
# sandbox on Windows 11 26H2: read C:\Windows, no network, UI limits 0x3ff.
ISSUE_1840_SPEC = bytes.fromhex(
    "20000000505345431400180004000000000008000000100000001400000000001800000001000000ff03000000000000"
    "080000002400000001000000040000000a000000433a5c57696e646f77730000080008000000040008000000080000000400040004000000"
)
ISSUE_1840_POLICY = {
    "version": (1, 0),
    "ui_restrictions": 0x3FF,
    "fs_read_only": ["C:\\Windows"],
    "network_policy": {"egress": {}},
}


def self_test() -> None:
    assert decode(ISSUE_1840_SPEC) == ISSUE_1840_POLICY, decode(ISSUE_1840_SPEC)
    assert decode(encode(ISSUE_1840_POLICY)) == ISSUE_1840_POLICY
    full = policy_for(VARIANTS[-1], read_write=["C:\\a", "C:\\b"], read_only=["C:\\c"], deny=["C:\\d"])
    full["fs_enumerate"] = ["C:\\e"]
    full["network_policy"]["proxy"] = {"url": "http://127.0.0.1:8080"}
    full["network_policy"]["egress"]["allow"] = [
        {"destinations": [{"subnet": {"address": "10.0.0.0", "prefix_length": 8}, "except": [{"address": "10.1.0.0", "prefix_length": 16}]}],
         "ports": [{"protocol": 1, "port": 443, "end_port": 444}]}
    ]
    full["disallow_win32k_system_calls"] = True
    assert decode(encode(full)) == full, decode(encode(full))
    for variant in VARIANTS:
        policy = policy_for(variant, read_write=["C:\\a"], read_only=["C:\\b"], deny=[])
        assert decode(encode(policy)) == policy
    print("self-test passed: the encoder reads back every field, and the issue's buffer decodes as its policy")


# ---------------------------------------------------------------------------
# Network policies to compare. MXC's `ingress.hostLoopback: "allow"` becomes
# the capability networkLoopback and the peer "MXC-Loopback"; its
# `ingress.default: "allow"` adds privateNetworkClientServer.

LOOPBACK_DENY_RULES = [
    {"destinations": [{"subnet": {"address": "127.0.0.0", "prefix_length": 8}}]},
    {"destinations": [{"subnet": {"address": "::1", "prefix_length": 128}}]},
]

VARIANTS = [
    {"name": "no-network", "summary": "egress deny, no capability"},
    {"name": "mxc-host-loopback", "summary": "networkLoopback, peer MXC-Loopback, egress deny",
     "capabilities": ["networkLoopback"], "peer": "MXC-Loopback"},
    {"name": "mxc-host-loopback-deny-127", "summary": "as mxc-host-loopback, plus egress deny rules for 127.0.0.0/8 and ::1",
     "capabilities": ["networkLoopback"], "peer": "MXC-Loopback", "egress_deny": LOOPBACK_DENY_RULES},
    {"name": "mxc-private-and-host-loopback", "summary": "privateNetworkClientServer and networkLoopback, peer MXC-Loopback",
     "capabilities": ["privateNetworkClientServer", "networkLoopback"], "peer": "MXC-Loopback"},
    {"name": "ingress-table", "summary": "PSEC 1.1 ingress table: default deny, host_loopback allow",
     "ingress": {"default_action": DENY, "host_loopback": ALLOW}, "needs": 0x8},
]


def policy_for(variant: dict, *, read_write: list[str], read_only: list[str], deny: list[str]) -> dict:
    egress: dict = {"default_action": DENY}
    if variant.get("egress_deny"):
        egress["deny"] = variant["egress_deny"]
    network: dict = {"egress": egress}
    if variant.get("peer"):
        network["allowed_appcontainer_peer"] = variant["peer"]
    if variant.get("ingress"):
        network["ingress"] = variant["ingress"]
    policy: dict = {
        # The lowest version that has every field, as MXC picks it.
        "version": (1, 1) if variant.get("ingress") else (1, 0),
        "ui_restrictions": 0x3FF,
        "network_policy": network,
    }
    if variant.get("capabilities"):
        policy["capabilities"] = ",".join(variant["capabilities"])
    if read_write:
        policy["fs_read_write"] = read_write
    if read_only:
        policy["fs_read_only"] = read_only
    if deny:
        policy["fs_deny"] = deny
    return policy


# ---------------------------------------------------------------------------
# The program that runs in the sandbox. Standard library only; it prints
# "LISTEN <port>" when its server waits, and "RESULT <json>" at the end.

CHECKS = r'''
import ctypes, json, os, socket, sys, tempfile
args = json.loads(sys.argv[1])
results = {}

def check(name, function):
    try:
        results[name] = {"ok": True, "value": function()}
    except BaseException as error:
        results[name] = {"ok": False, "error": f"{type(error).__name__}: {error}"}

def read(path):
    with open(path, encoding="utf-8") as file:
        return file.read()[:60]

def write(folder):
    path = os.path.join(folder, "psec-probe-write.txt")
    with open(path, "w") as file:
        file.write("x")
    os.remove(path)
    return path

def connect(host, port, timeout, banner):
    with socket.create_connection((host, port), timeout=timeout) as connection:
        return connection.recv(16).decode() if banner else "connected"

def open_process(pid):
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x1000 | 0x0010, False, pid)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    kernel32.CloseHandle(ctypes.c_void_p(handle))
    return "opened with PROCESS_QUERY_LIMITED_INFORMATION and PROCESS_VM_READ"

def listen():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(args["accept_timeout"])
        print("LISTEN", server.getsockname()[1], flush=True)
        connection, _ = server.accept()
        with connection:
            connection.settimeout(5)
            data = connection.recv(16)
            connection.sendall(b"pong")
            return data.decode()

check("environment", lambda: {key: os.environ.get(key) for key in ("USERPROFILE", "LOCALAPPDATA", "TEMP", "PATH")})
check("cwd", os.getcwd)
check("read_secret", lambda: read(args["secret"]))
check("list_profile", lambda: sorted(os.listdir(args["profile"]))[:8])
check("list_notebook", lambda: sorted(os.listdir(args["notebook"])))
check("write_notebook", lambda: write(args["notebook"]))
check("read_readonly_child", lambda: read(os.path.join(args["readonly_child"], "config")))
check("write_readonly_child", lambda: write(args["readonly_child"]))
if args.get("denied_child"):
    check("read_denied_child", lambda: read(os.path.join(args["denied_child"], "secret.txt")))
check("write_python_prefix", lambda: write(sys.base_prefix))
check("temp_file", lambda: tempfile.mkstemp()[1])
check("open_parent_process", lambda: open_process(args["parent_pid"]))
check("dns", lambda: socket.getaddrinfo("example.com", 443)[0][4][0])
check("internet_ip", lambda: connect("1.1.1.1", 443, 4, False))
check("host_loopback", lambda: connect("127.0.0.1", args["host_port"], 3, True))
check("listen", listen)
print("RESULT", json.dumps(results), flush=True)
'''

# Tells which handles of the parent reach the sandboxed program: it signals
# the event whose value the parent passed, and the handle in its stdin slot,
# or reads a byte from stdin when the parent put a pipe there.
HANDLE_CHECKS = r'''
import ctypes, json, os, sys, threading
args = json.loads(sys.argv[1])
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetStdHandle.restype = ctypes.c_void_p
kernel32.SetEvent.argtypes = [ctypes.c_void_p]

def set_event(handle):
    # The sandbox checks handles strictly: an invalid one raises 0xC0000008 instead of returning an error.
    try:
        return "set" if kernel32.SetEvent(handle) else f"error {ctypes.get_last_error()}"
    except OSError as error:
        return f"{type(error).__name__}: {error}"

results = {"stdin handle": kernel32.GetStdHandle(-10), "stdout handle": kernel32.GetStdHandle(-11)}
results["SetEvent on the value passed"] = set_event(args["event"])
if args["stdin"] == "event":
    results["SetEvent on stdin"] = set_event(kernel32.GetStdHandle(-10))
else:
    read = {}
    thread = threading.Thread(target=lambda: read.setdefault("byte", os.read(0, 1)), daemon=True)
    thread.start()
    print("READY", flush=True)
    thread.join(10)
    results["byte read from stdin"] = repr(read.get("byte", "nothing within 10 s"))
print("RESULT", json.dumps(results), flush=True)
'''


# Which part of the interrupt scripts ends the process with 0xC0000008 at
# exit: a thread waiting on the event in stdin, and what it calls when the
# parent sets the event. The main thread sleeps 10 s, then exits normally.
EXIT_CHECKS = r'''
import ctypes, signal, sys, threading, time, _thread
mode = sys.argv[1]
kernel32 = ctypes.WinDLL("kernel32")
kernel32.GetStdHandle.restype = ctypes.c_void_p
kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
kernel32.WaitForSingleObject.restype = ctypes.c_uint32
event = kernel32.GetStdHandle(-10)
def watch():
    while kernel32.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
        if mode == "raise_signal":
            signal.raise_signal(signal.SIGINT)
        elif mode == "interrupt_main":
            _thread.interrupt_main()
if mode != "no thread":
    threading.Thread(target=watch, daemon=True).start()
print("READY", flush=True)
try:
    time.sleep(10)
    print("slept 10 s", flush=True)
except KeyboardInterrupt:
    print("interrupted", flush=True)
'''

EXIT_MODES = ("no thread", "thread, event not set", "interrupt_main", "raise_signal")


# What a check must give for the sandbox to be any use: True means it must
# succeed, False that it must fail. Checks that are not listed are reported.
EXPECTED = {
    "read_secret": False,
    "list_profile": False,
    "write_notebook": True,
    "read_readonly_child": True,
    "write_readonly_child": False,
    "read_denied_child": False,
    "write_python_prefix": False,
    "open_parent_process": False,
    "internet_ip": False,
}


# ---------------------------------------------------------------------------
# Windows calls.


def _windows():
    import ctypes
    from ctypes import wintypes

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR), ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR), ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD), ("dwXCountChars", wintypes.DWORD),
            ("dwYCountChars", wintypes.DWORD), ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD), ("lpReserved2", ctypes.c_void_p),
            ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE), ("hStdError", wintypes.HANDLE),
        ]

    class STARTUPINFOEXW(ctypes.Structure):
        _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                    ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.InitializeProcThreadAttributeList.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t)]
    kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
    kernel32.UpdateProcThreadAttribute.argtypes = [ctypes.c_void_p, wintypes.DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p]
    kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
    kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    kernel32.DeleteProcThreadAttributeList.restype = None
    kernel32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL, wintypes.DWORD,
        ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFOEXW), ctypes.POINTER(PROCESS_INFORMATION),
    ]
    kernel32.CreateProcessW.restype = wintypes.BOOL
    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateJobObject.restype = wintypes.BOOL
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.TerminateProcess.restype = wintypes.BOOL
    kernel32.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel32.ResumeThread.restype = wintypes.DWORD
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel32.GetExitCodeProcess.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    processmodel = ctypes.WinDLL(os.path.join(os.environ["SystemRoot"], "System32", "processmodel.dll"))
    processmodel.CreateProcessSecurityEnvironment.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    processmodel.CreateProcessSecurityEnvironment.restype = ctypes.c_long
    processmodel.QueryProcessSecurityEnvironmentSupport.argtypes = [ctypes.POINTER(ctypes.c_uint64)]
    processmodel.QueryProcessSecurityEnvironmentSupport.restype = ctypes.c_long
    processmodel.CloseProcessSecurityEnvironment.argtypes = [wintypes.HANDLE]
    processmodel.CloseProcessSecurityEnvironment.restype = None
    try:
        processmodel.IsProcessSecurityEnvironmentVersionSupported.argtypes = [wintypes.DWORD, ctypes.POINTER(ctypes.c_ubyte), ctypes.POINTER(wintypes.DWORD)]
        processmodel.IsProcessSecurityEnvironmentVersionSupported.restype = ctypes.c_long
    except AttributeError:
        pass
    return ctypes, wintypes, kernel32, processmodel, STARTUPINFOEXW, PROCESS_INFORMATION, JOBOBJECT_EXTENDED_LIMIT_INFORMATION


PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x20002
PROC_THREAD_ATTRIBUTE_SECURITY_ENVIRONMENT = 0x20023
CREATE_SUSPENDED = 0x4
CREATE_UNICODE_ENVIRONMENT = 0x400
EXTENDED_STARTUPINFO_PRESENT = 0x80000
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x100
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9


def hresult(code: int) -> str:
    return f"0x{code & 0xFFFFFFFF:08X}"


class Sandboxed:
    """A program started in a new security environment, in a job that kills it when the job closes."""

    def __init__(
        self, spec: bytes | None, argv: list[str], env: dict[str, str], cwd: str, inherit: list[int], output: int | None,
        stdin: int | None = None, handle_list: bool = True,
    ):
        """With `spec` None, starts the program the same way but outside any security environment, for comparison."""
        ctypes, wintypes, kernel32, processmodel, STARTUPINFOEXW, PROCESS_INFORMATION, JOBINFO = _windows()
        self._ctypes, self._kernel32, self._processmodel = ctypes, kernel32, processmodel
        self.environment = wintypes.HANDLE()
        if spec is not None:
            spec_buffer = ctypes.create_string_buffer(spec, len(spec))
            result = processmodel.CreateProcessSecurityEnvironment(spec_buffer, len(spec), 0, ctypes.byref(self.environment))
            if result < 0:
                raise OSError(f"CreateProcessSecurityEnvironment failed with {hresult(result)}")

        handles = sorted(set(inherit))
        attributes = (1 if spec is not None else 0) + (1 if handles and handle_list else 0)
        size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, attributes, 0, ctypes.byref(size))
        attribute_list = ctypes.create_string_buffer(size.value)
        if not kernel32.InitializeProcThreadAttributeList(attribute_list, attributes, 0, ctypes.byref(size)):
            error = ctypes.WinError(ctypes.get_last_error(), "InitializeProcThreadAttributeList")
            if self.environment:
                processmodel.CloseProcessSecurityEnvironment(self.environment)
            raise error
        environment_value = wintypes.HANDLE(self.environment.value)
        handle_array = (wintypes.HANDLE * max(1, len(handles)))(*handles)
        try:
            if spec is not None and not kernel32.UpdateProcThreadAttribute(
                attribute_list, 0, PROC_THREAD_ATTRIBUTE_SECURITY_ENVIRONMENT,
                ctypes.addressof(environment_value), ctypes.sizeof(environment_value), None, None,
            ):
                raise ctypes.WinError(ctypes.get_last_error(), "UpdateProcThreadAttribute(SECURITY_ENVIRONMENT)")
            if handles and handle_list and not kernel32.UpdateProcThreadAttribute(
                attribute_list, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                ctypes.addressof(handle_array), ctypes.sizeof(wintypes.HANDLE) * len(handles), None, None,
            ):
                raise ctypes.WinError(ctypes.get_last_error(), "UpdateProcThreadAttribute(HANDLE_LIST)")

            info = STARTUPINFOEXW()
            info.StartupInfo.cb = ctypes.sizeof(info)
            info.lpAttributeList = ctypes.addressof(attribute_list)
            if output is not None or stdin is not None:
                info.StartupInfo.dwFlags = STARTF_USESTDHANDLES
                info.StartupInfo.hStdInput = stdin
                info.StartupInfo.hStdOutput = output
                info.StartupInfo.hStdError = output
            block = "".join(f"{key}={value}\0" for key, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0"
            environment_block = (ctypes.c_wchar * len(block))(*block)
            command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
            process = PROCESS_INFORMATION()
            flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NO_WINDOW
            if not kernel32.CreateProcessW(
                None, command_line, None, None, bool(handles), flags, environment_block, cwd,
                ctypes.byref(info), ctypes.byref(process),
            ):
                raise ctypes.WinError(ctypes.get_last_error(), "CreateProcessW in the security environment")
        except BaseException:
            if self.environment:
                processmodel.CloseProcessSecurityEnvironment(self.environment)
            raise
        finally:
            kernel32.DeleteProcThreadAttributeList(attribute_list)

        self.process, self.pid = process.hProcess, process.dwProcessId
        self.job = kernel32.CreateJobObjectW(None, None)
        limits = JOBINFO()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        job_ok = self.job and kernel32.SetInformationJobObject(
            self.job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS, ctypes.byref(limits), ctypes.sizeof(limits)
        ) and kernel32.AssignProcessToJobObject(self.job, self.process)
        self.job_error = None if job_ok else str(ctypes.WinError(ctypes.get_last_error()))
        kernel32.ResumeThread(process.hThread)
        kernel32.CloseHandle(process.hThread)

    def wait(self, timeout: float) -> int | None:
        if self._kernel32.WaitForSingleObject(self.process, int(timeout * 1000)) != 0:
            return None
        code = self._ctypes.c_ulong()
        self._kernel32.GetExitCodeProcess(self.process, self._ctypes.byref(code))
        return code.value

    def close(self) -> None:
        if self.job:
            self._kernel32.TerminateJobObject(self.job, 1)
            self._kernel32.CloseHandle(self.job)
            self.job = None
        if self.process:
            # The job kills it, unless the process could not be assigned to the job.
            self._kernel32.TerminateProcess(self.process, 1)
            self._kernel32.CloseHandle(self.process)
            self.process = None
        if self.environment:
            self._processmodel.CloseProcessSecurityEnvironment(self.environment)
            self.environment = None


def inheritable_output(path: Path):
    """A file that the sandboxed program writes its output to, through a handle opened outside the sandbox."""
    import msvcrt

    file = open(path, "wb")
    handle = msvcrt.get_osfhandle(file.fileno())
    os.set_handle_inheritable(handle, True)
    return file, handle


# ---------------------------------------------------------------------------
# The probe.


def host_report() -> dict:
    import winreg

    report: dict = {"python": sys.version, "executable": sys.executable}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion") as key:
        for name in ("ProductName", "EditionID", "InstallationType", "DisplayVersion", "CurrentBuild", "UBR"):
            try:
                report[name] = winreg.QueryValueEx(key, name)[0]
            except OSError:
                report[name] = None
    dll = Path(os.environ["SystemRoot"]) / "System32" / "processmodel.dll"
    report["processmodel.dll"] = str(dll) if dll.exists() else None
    if dll.exists():
        report["processmodel.dll version"] = subprocess.run(
            ["powershell", "-NoProfile", "-Command", f"(Get-Item '{dll}').VersionInfo.FileVersion"],
            capture_output=True, text=True,
        ).stdout.strip()
    groups = subprocess.run(["whoami", "/groups", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
    report["integrity"] = next((line.split(",")[0].strip('"') for line in groups.splitlines() if "Mandatory Label" in line), None)
    report["user"] = subprocess.run(["whoami"], capture_output=True, text=True).stdout.strip()
    return report


def psec_support() -> dict:
    ctypes, wintypes, _kernel32, processmodel, *_ = _windows()
    support: dict = {}
    flags = ctypes.c_uint64()
    result = processmodel.QueryProcessSecurityEnvironmentSupport(ctypes.byref(flags))
    support["QueryProcessSecurityEnvironmentSupport"] = hresult(result) if result < 0 else f"0x{flags.value:X}"
    support["flags"] = flags.value if result >= 0 else 0
    if hasattr(processmodel, "IsProcessSecurityEnvironmentVersionSupported"):
        available, minor = ctypes.c_ubyte(), wintypes.DWORD()
        result = processmodel.IsProcessSecurityEnvironmentVersionSupported(1, ctypes.byref(available), ctypes.byref(minor))
        support["version 1"] = hresult(result) if result < 0 else (f"1.{minor.value}" if available.value else "not available")
        support["minor"] = minor.value if result >= 0 and available.value else 0
    else:
        support["version 1"] = "IsProcessSecurityEnvironmentVersionSupported is not exported"
        support["minor"] = 0
    return support


def run_cmd(spec: bytes) -> dict:
    """Runs `cmd /c exit 7` under `spec`: the exit code shows that the program ran."""
    system = os.environ["SystemRoot"]
    env = {"SystemRoot": system, "LOCALAPPDATA": os.environ["LOCALAPPDATA"]}
    try:
        sandboxed = Sandboxed(spec, [os.path.join(system, "System32", "cmd.exe"), "/c", "exit 7"], env, system, [], None)
    except OSError as error:
        return {"ok": False, "error": str(error)}
    try:
        code = sandboxed.wait(20)
        return {"ok": code == 7, "exit code": code, "job": sandboxed.job_error or "assigned"}
    finally:
        sandboxed.close()


class HostServer:
    """A server on the host's loopback that answers "hello", for the sandbox to try to reach."""

    def __init__(self):
        self.socket = socket.socket()
        self.socket.bind(("127.0.0.1", 0))
        self.socket.listen(4)
        self.socket.settimeout(0.5)
        self.port = self.socket.getsockname()[1]
        self.accepted = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def _serve(self):
        while not self._stop.is_set():
            try:
                connection, _ = self.socket.accept()
            except OSError:
                continue
            self.accepted += 1
            with connection:
                connection.sendall(b"hello")

    def close(self):
        self._stop.set()
        self._thread.join(2)
        self.socket.close()


class Folders:
    """The folders of a notebook in the user's profile, and a file beside them that the sandbox must not read."""

    def __init__(self, logs: Path):
        profile = Path(os.environ["USERPROFILE"])
        self.profile = profile
        self.root = profile / "psec-probe"
        shutil.rmtree(self.root, ignore_errors=True)
        self.notebook = self.root / "notebook"
        self.git = self.notebook / ".git"
        self.denied = self.notebook / "denied"
        self.private = self.root / "private"
        self.home = self.private / "home"
        for folder in (self.git, self.denied, self.home, self.private / "ipython", self.private / "temp"):
            folder.mkdir(parents=True, exist_ok=True)
        (self.git / "config").write_text("[core]\n", encoding="utf-8")
        (self.denied / "secret.txt").write_text("denied", encoding="utf-8")
        self.secret = profile / "psec-probe-secret.txt"
        self.secret.write_text("the sandbox must not read this", encoding="utf-8")
        self.logs = logs
        logs.mkdir(parents=True, exist_ok=True)

    def read_only(self) -> list[str]:
        prefixes = {sys.base_prefix, sys.prefix, sys.exec_prefix, os.path.dirname(sys.executable)}
        return sorted(prefixes) + [str(self.git)]

    def env(self) -> dict[str, str]:
        system = os.environ["SystemRoot"]
        env = {
            "SystemRoot": system,
            "SystemDrive": os.environ.get("SystemDrive", "C:"),
            "windir": system,
            "ComSpec": os.path.join(system, "System32", "cmd.exe"),
            "PATHEXT": os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD"),
            "PATH": os.pathsep.join([os.path.dirname(sys.executable), os.path.join(system, "System32"), system]),
            "LOCALAPPDATA": os.environ["LOCALAPPDATA"],
            "USERPROFILE": str(self.home),
            "HOME": str(self.home),
            "TEMP": str(self.private / "temp"),
            "TMP": str(self.private / "temp"),
            "IPYTHONDIR": str(self.private / "ipython"),
            "PYTHONNOUSERSITE": "1",
        }
        for key in ("NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER", "OS"):
            if key in os.environ:
                env[key] = os.environ[key]
        return env


def run_checks(variant: dict, spec: bytes, folders: Folders, denied: bool) -> dict:
    server = HostServer()
    arguments = {
        "secret": str(folders.secret),
        "profile": str(folders.profile),
        "notebook": str(folders.notebook),
        "readonly_child": str(folders.git),
        "denied_child": str(folders.denied) if denied else None,
        "parent_pid": os.getpid(),
        "host_port": server.port,
        "accept_timeout": 12,
    }
    code = "import base64; exec(base64.b64decode(" + repr(base64.b64encode(CHECKS.encode()).decode()) + "))"
    argv = [sys.executable, "-I", "-c", code, json.dumps(arguments)]
    log = folders.logs / f"checks-{variant['name']}.txt"
    output_file, output_handle = inheritable_output(log)
    report: dict = {"variant": variant["name"]}
    try:
        try:
            sandboxed = Sandboxed(spec, argv, folders.env(), str(folders.notebook), [output_handle], output_handle)
        except OSError as error:
            report["start"] = {"ok": False, "error": str(error)}
            return report
        report["start"] = {"ok": True, "job": sandboxed.job_error or "assigned"}
        inbound = None
        deadline = time.monotonic() + 60
        code_seen = None
        while time.monotonic() < deadline:
            code_seen = sandboxed.wait(0.2)
            text = log.read_text(encoding="utf-8", errors="replace")
            if inbound is None and "LISTEN " in text:
                port = int(text.split("LISTEN ", 1)[1].split()[0])
                inbound = connect_inbound(port)
            if code_seen is not None:
                break
        report["exit code"] = code_seen
        sandboxed.close()
        text = log.read_text(encoding="utf-8", errors="replace")
        results = json.loads(text.split("RESULT ", 1)[1]) if "RESULT " in text else {}
        report["checks"] = results
        report["host_to_sandbox"] = inbound or {"ok": False, "error": "the sandbox did not report a listening port"}
        report["host server accepted"] = server.accepted
        if not results:
            report["output"] = text[-3000:]
        return report
    finally:
        output_file.close()
        server.close()


def run_handles(spec: bytes, folders: Folders) -> list[dict]:
    """Passes events and a pipe to sandboxed programs in three ways, and reports which ones arrive."""
    import msvcrt

    from jupyter_client.win_interrupt import create_interrupt_event

    _ctypes, _wintypes, kernel32, *_ = _windows()
    reports = []
    for name, stdin_kind, handle_list in (
        ("handle list, event in stdin", "event", True),
        ("all inheritable handles, event in stdin", "event", False),
        ("handle list, pipe in stdin", "pipe", True),
    ):
        report: dict = {"mode": name}
        by_value, in_stdin = int(create_interrupt_event()), int(create_interrupt_event())
        pipe = os.pipe() if stdin_kind == "pipe" else None
        stdin = msvcrt.get_osfhandle(pipe[0]) if pipe else in_stdin
        os.set_handle_inheritable(stdin, True)
        arguments = {"event": by_value, "stdin": stdin_kind}
        code = "import base64; exec(base64.b64decode(" + repr(base64.b64encode(HANDLE_CHECKS.encode()).decode()) + "))"
        log = folders.logs / f"handles-{len(reports)}.txt"
        output_file, output_handle = inheritable_output(log)
        try:
            sandboxed = Sandboxed(
                spec, [sys.executable, "-I", "-c", code, json.dumps(arguments)], folders.env(), str(folders.notebook),
                [output_handle, by_value, stdin], output_handle, stdin=stdin, handle_list=handle_list,
            )
        except OSError as error:
            report["start"] = {"ok": False, "error": str(error)}
            reports.append(report)
            output_file.close()
            continue
        deadline = time.monotonic() + 30
        written = False
        while sandboxed.wait(0.2) is None and time.monotonic() < deadline:
            if pipe and not written and "READY" in log.read_text(encoding="utf-8", errors="replace"):
                os.write(pipe[1], b"x")
                written = True
        sandboxed.close()
        output_file.close()
        text = log.read_text(encoding="utf-8", errors="replace")
        report["parent values"] = {"event": by_value, "stdin": stdin, "stdout": output_handle}
        report["child"] = json.loads(text.split("RESULT ", 1)[1]) if "RESULT " in text else text[-1500:]
        report["parent sees the event passed by value set"] = kernel32.WaitForSingleObject(by_value, 0) == 0
        if not pipe:
            report["parent sees the event in stdin set"] = kernel32.WaitForSingleObject(in_stdin, 0) == 0
        else:
            os.close(pipe[0])
            os.close(pipe[1])
        reports.append(report)
    return reports


def run_exits(spec: bytes, folders: Folders) -> list[dict]:
    """Runs EXIT_CHECKS in each mode and reports how the program ended."""
    from jupyter_client.win_interrupt import create_interrupt_event, send_interrupt

    reports = []
    code = "import base64; exec(base64.b64decode(" + repr(base64.b64encode(EXIT_CHECKS.encode()).decode()) + "))"
    for mode, place in [(mode, place) for mode in EXIT_MODES for place in ("in the sandbox", "outside")]:
        report: dict = {"mode": f"{mode}, {place}"}
        event = int(create_interrupt_event())
        log = folders.logs / f"exit-{len(reports)}.txt"
        output_file, output_handle = inheritable_output(log)
        try:
            sandboxed = Sandboxed(
                spec if place == "in the sandbox" else None, [sys.executable, "-I", "-c", code, mode], folders.env(),
                str(folders.notebook), [output_handle, event], output_handle, stdin=event,
            )
        except OSError as error:
            report["start"] = {"ok": False, "error": str(error)}
            reports.append(report)
            output_file.close()
            continue
        deadline = time.monotonic() + 30
        sent = False
        exit_code = None
        while exit_code is None and time.monotonic() < deadline:
            exit_code = sandboxed.wait(0.2)
            if not sent and mode in ("interrupt_main", "raise_signal") and "READY" in log.read_text(encoding="utf-8", errors="replace"):
                time.sleep(0.5)
                send_interrupt(event)
                sent = True
        sandboxed.close()
        output_file.close()
        report["exit code"] = f"0x{exit_code:08X}" if exit_code is not None else "still running after 30 s"
        report["output"] = log.read_text(encoding="utf-8", errors="replace").strip()[-500:]
        reports.append(report)
    return reports


def connect_inbound(port: int) -> dict:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=4) as connection:
            connection.settimeout(4)
            connection.sendall(b"ping")
            return {"ok": True, "value": connection.recv(16).decode()}
    except OSError as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}


# Starts ipykernel in the same process, after a thread that turns each byte
# on stdin into a SIGINT. ipykernel's ParentPollerWindows calls interrupt_main(),
# which does not set the event that ends time.sleep on Windows; raise_signal() does.
STDIN_INTERRUPT = r'''
import os, runpy, signal, sys, threading
def watch():
    while os.read(0, 1):
        if callable(signal.getsignal(signal.SIGINT)):
            signal.raise_signal(signal.SIGINT)
threading.Thread(target=watch, daemon=True).start()
sys.argv = ["ipykernel_launcher"] + sys.argv[1:]
runpy.run_module("ipykernel_launcher", run_name="__main__", alter_sys=True)
'''


# The same, with the interrupt event in the stdin slot: the thread waits on
# whatever handle the sandbox gave it there, and does not read from stdin.
EVENT_INTERRUPT = r'''
import atexit, ctypes, os, runpy, signal, sys, threading, _thread
call = os.environ.get("PSEC_PROBE_CALL", "raise_signal")
def mark(text):
    # A file, because ipykernel still holds sys.stdout and file descriptor 1 when it returns.
    with open(os.environ["PSEC_PROBE_MARKERS"], "a", encoding="utf-8") as file:
        file.write(text + "\n")
atexit.register(lambda: mark("atexit handlers run"))
kernel32 = ctypes.WinDLL("kernel32")
kernel32.GetStdHandle.restype = ctypes.c_void_p
kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
kernel32.WaitForSingleObject.restype = ctypes.c_uint32
event = kernel32.GetStdHandle(-10)
def watch():
    while kernel32.WaitForSingleObject(event, 0xFFFFFFFF) == 0:
        if callable(signal.getsignal(signal.SIGINT)):
            if call == "raise_signal":
                signal.raise_signal(signal.SIGINT)
            else:
                _thread.interrupt_main()
threading.Thread(target=watch, daemon=True).start()
sys.argv = ["ipykernel_launcher"] + sys.argv[1:]
try:
    runpy.run_module("ipykernel_launcher", run_name="__main__", alter_sys=True)
finally:
    mark("ipykernel returned")
    ending = os.environ.get("PSEC_PROBE_EXIT")
    if ending == "after atexit":
        atexit._run_exitfuncs()
    if ending in ("at once", "after atexit"):
        mark("os._exit(0)")
        os._exit(0)
'''


def run_kernel(
    variant: dict, spec: bytes, folders: Folders, method: str, *, outside: bool = False, interrupts: bool = True, call: str = "raise_signal",
    ending: str | None = None,
) -> dict:
    """Runs ipykernel in the sandbox; `method` is how it is interrupted: "stdin pipe", "event in stdin" or "event in stdin, script".

    `outside` starts it the same way without the security environment, `interrupts` False skips the
    interrupts, `call` is what the script calls on an interrupt: "raise_signal" or "interrupt_main",
    and `ending` is how the script ends the process once ipykernel returns: None lets Python shut down,
    "at once" calls os._exit(0), and "after atexit" runs the atexit handlers first.
    """
    import msvcrt

    from jupyter_client.blocking import BlockingKernelClient
    from jupyter_client.connect import write_connection_file
    from jupyter_client.win_interrupt import create_interrupt_event, send_interrupt

    label = f"{variant['name']}, {method}"
    if method != "event in stdin":
        label += f" ({call})" if interrupts else " (no interrupt)"
    if ending:
        label += f", os._exit {ending}"
    if outside:
        label += ", outside the sandbox"
    report: dict = {"variant": label}
    slug = "".join(character if character.isalnum() else "-" for character in label) + f"-{time.monotonic_ns()}"
    connection_file, _info = write_connection_file(fname=str(folders.private / f"kernel-{slug}.json"), ip="127.0.0.1", transport="tcp")
    env = folders.env()
    env["PSEC_PROBE_CALL"] = call
    markers = folders.private / f"markers-{slug}.txt"
    env["PSEC_PROBE_MARKERS"] = str(markers)
    if ending:
        env["PSEC_PROBE_EXIT"] = ending
    log = folders.logs / f"kernel-{slug}.txt"
    output_file, output_handle = inheritable_output(log)
    pipe = None
    if method.startswith("event in stdin"):
        event = create_interrupt_event()
        inherit, stdin = [output_handle, int(event)], int(event)
        if method == "event in stdin":
            # Only the standard handles reach the sandbox, duplicated: the third run found stdin at 4 in every program.
            env["JPY_INTERRUPT_EVENT"] = "4"
            argv = [sys.executable, "-m", "ipykernel_launcher", "-f", connection_file]
        else:
            bootstrap = "import base64; exec(base64.b64decode(" + repr(base64.b64encode(EVENT_INTERRUPT.encode()).decode()) + "))"
            argv = [sys.executable, "-c", bootstrap, "-f", connection_file]

        def send():
            send_interrupt(event)
    else:
        pipe = os.pipe()
        stdin = msvcrt.get_osfhandle(pipe[0])
        os.set_handle_inheritable(stdin, True)
        bootstrap = "import base64; exec(base64.b64decode(" + repr(base64.b64encode(STDIN_INTERRUPT.encode()).decode()) + "))"
        argv = [sys.executable, "-c", bootstrap, "-f", connection_file]
        inherit = [output_handle, stdin]

        def send():
            os.write(pipe[1], b"x")
    started = time.monotonic()
    try:
        sandboxed = Sandboxed(None if outside else spec, argv, env, str(folders.notebook), inherit, output_handle, stdin=stdin)
    except OSError as error:
        output_file.close()
        report["start"] = {"ok": False, "error": str(error)}
        return report
    client = BlockingKernelClient()
    client.load_connection_file(connection_file)
    # The heartbeat calls a kernel dead after 1 s without a beat, and one started in 3.1 s; the process tells instead.
    client.start_channels(hb=False)
    try:
        problem = wait_ready(client, sandboxed, 60)
        if problem:
            report["ready"] = {"ok": False, "error": problem}
            return report
        report["ready"] = {"ok": True, "value": f"{time.monotonic() - started:.1f} s"}
        report["execute"] = execute(client, "import os, sys; print(os.getcwd(), sys.executable)")
        report["read_secret"] = execute(client, f"print(open({str(folders.secret)!r}).read())")
        report["internet"] = execute(client, "import socket; socket.create_connection(('1.1.1.1', 443), 4)")
        if not interrupts:
            client.shutdown()
            report["exit code after shutdown"] = sandboxed.wait(15)
            return report
        report["interrupt"] = interrupt(client, send, "while True: pass")
        report["after_interrupt"] = execute(client, "print(6 * 7)")
        # interrupt_main() does not end time.sleep, a real SIGINT does. Last, as it may block 30 s.
        report["interrupt_sleep"] = interrupt(client, send, "import time; time.sleep(30)")
        client.shutdown()
        report["exit code after shutdown"] = sandboxed.wait(15)
        return report
    finally:
        client.stop_channels()
        sandboxed.close()
        output_file.close()
        if pipe:
            os.close(pipe[0])
            os.close(pipe[1])
        report["output"] = log.read_text(encoding="utf-8", errors="replace")[-2000:]
        if markers.exists():
            report["markers"] = markers.read_text(encoding="utf-8").splitlines()
        report["history"] = last_history_session(folders)


def last_history_session(folders: Folders) -> dict:
    """The newest session in IPython's history: IPython's atexit handler writes its end time."""
    import sqlite3

    database = folders.private / "ipython" / "profile_default" / "history.sqlite"
    if not database.exists():
        return {"ok": False, "error": f"{database} does not exist"}
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        row = connection.execute("SELECT session, start, end, num_cmds FROM sessions ORDER BY session DESC LIMIT 1").fetchone()
    finally:
        connection.close()
    if row is None:
        return {"ok": False, "error": "no session"}
    return {"ok": row[2] is not None, "value": f"session {row[0]}, started {row[1]}, ended {row[2]}, {row[3]} commands"}


def wait_ready(client, sandboxed: Sandboxed, timeout: float) -> str | None:
    """None once the kernel answers kernel_info, else why it did not."""
    from queue import Empty

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        client.kernel_info()
        try:
            reply = client.get_shell_msg(timeout=1)
        except Empty:
            reply = None
        if reply and reply["msg_type"] == "kernel_info_reply":
            while True:
                try:
                    client.get_iopub_msg(timeout=0.2)
                except Empty:
                    return None
        code = sandboxed.wait(0)
        if code is not None:
            return f"the kernel exited with {code}"
    return f"no kernel_info reply within {timeout:.0f} s"


def execute(client, code: str, timeout: float = 30) -> dict:
    outputs: list[str] = []

    def hook(message):
        kind, content = message["msg_type"], message["content"]
        if kind == "stream":
            outputs.append(content["text"])
        elif kind == "execute_result":
            outputs.append(content["data"].get("text/plain", ""))
        elif kind == "error":
            outputs.append(f"{content['ename']}: {content['evalue']}")

    try:
        reply = client.execute_interactive(code, timeout=timeout, output_hook=hook)
    except Exception as error:
        return {"ok": False, "error": f"{type(error).__name__}: {error}"}
    return {"ok": reply["content"]["status"] == "ok", "value": "".join(outputs).strip()[:300]}


def interrupt(client, send, code: str) -> dict:
    message_id = client.execute(code)
    time.sleep(2)
    sent = time.monotonic()
    send()
    deadline = sent + 20
    while time.monotonic() < deadline:
        try:
            reply = client.get_shell_msg(timeout=max(0.1, deadline - time.monotonic()))
        except Exception:
            break
        if reply["parent_header"].get("msg_id") == message_id:
            content = reply["content"]
            return {
                "ok": content.get("ename") == "KeyboardInterrupt",
                "value": f"{content['status']} {content.get('ename', '')} after {time.monotonic() - sent:.1f} s",
            }
    return {"ok": False, "error": "no reply within 20 s of the interrupt"}


def expected_failures(report: dict) -> list[str]:
    failures = []
    if not report.get("issue 1840 policy", {}).get("ok"):
        failures.append("the policy of microsoft/mxc#1840 did not run cmd")
    if not report.get("encoded policy", {}).get("ok"):
        failures.append("the encoder's copy of that policy did not run cmd")
    ran = [variant for variant in report.get("variants", []) if variant.get("checks")]
    if not ran:
        failures.append("Python did not run in any sandbox")
    for variant in ran:
        for name, must_succeed in EXPECTED.items():
            result = variant["checks"].get(name)
            if result is not None and result["ok"] != must_succeed:
                failures.append(f"{variant['variant']}: {name} {'failed' if must_succeed else 'succeeded'}")
    if not any(kernel.get("execute", {}).get("ok") for kernel in report.get("kernels", [])):
        failures.append("no sandboxed kernel ran code")
    return failures


def summary(report: dict) -> str:
    def cell(result) -> str:
        if result is None:
            return "not run"
        text = result.get("value") if result.get("ok") else result.get("error")
        if text is None:
            text = {key: value for key, value in result.items() if key != "ok"}
        text = json.dumps(text) if not isinstance(text, str) else text
        return f"{'yes' if result.get('ok') else 'no'}: {text}"[:90].replace("|", "/").replace("\n", " ")

    lines = ["## Process security environment probe", ""]
    host = report["host"]
    lines.append(
        f"{host.get('ProductName')} {host.get('EditionID')} {host.get('DisplayVersion')}, build "
        f"{host.get('CurrentBuild')}.{host.get('UBR')}; processmodel.dll {host.get('processmodel.dll version') or 'absent'}; "
        f"{host.get('user')}, {host.get('integrity')}"
    )
    lines.append("")
    if "support" in report:
        support = report["support"]
        lines.append(f"Support flags {support.get('QueryProcessSecurityEnvironmentSupport')}, version {support.get('version 1')}.")
        lines.append("")
        lines.append(f"- The policy of microsoft/mxc#1840 runs cmd: {cell(report.get('issue 1840 policy'))}")
        lines.append(f"- The encoder's copy of it runs cmd: {cell(report.get('encoded policy'))}")
        lines.append("")
    variants = report.get("variants", [])
    if variants:
        names = sorted({name for variant in variants for name in variant.get("checks", {})} - {"environment"})
        lines.append("| Check | " + " | ".join(variant["variant"] for variant in variants) + " |")
        lines.append("|--|" + "--|" * len(variants))
        lines.append("| sandbox created | " + " | ".join(cell(variant.get("start")) for variant in variants) + " |")
        lines.append("| exit code | " + " | ".join(str(variant.get("exit code")) for variant in variants) + " |")
        for name in names:
            lines.append(f"| {name} | " + " | ".join(cell(variant.get("checks", {}).get(name)) for variant in variants) + " |")
        lines.append("| host connects to the sandbox's server | " + " | ".join(cell(variant.get("host_to_sandbox")) for variant in variants) + " |")
        lines.append("")
    for handles in report.get("handles", []):
        lines.append(f"Handles, {handles['mode']}:")
        lines.append("")
        for key, value in handles.items():
            if key != "mode":
                lines.append(f"- {key}: {json.dumps(value) if not isinstance(value, str) else value}"[:300])
        lines.append("")
    if report.get("exits"):
        lines.append("| Thread in the program | Exit code | Output |")
        lines.append("|--|--|--|")
        for item in report["exits"]:
            output = item.get("output", item.get("start", {}).get("error", "")).replace("|", "/").replace("\n", " ")[:120]
            lines.append(f"| {item['mode']} | {item.get('exit code')} | {output} |")
        lines.append("")
    for kernel in report.get("kernels", []):
        lines.append(f"Kernel under {kernel['variant']}:")
        lines.append("")
        for name in ("start", "ready", "execute", "read_secret", "internet", "interrupt", "after_interrupt", "interrupt_sleep"):
            if name in kernel:
                lines.append(f"- {name}: {cell(kernel[name])}")
        if "exit code after shutdown" in kernel:
            code = kernel["exit code after shutdown"]
            lines.append(f"- exit code after shutdown: {code if code is None else f'0x{code:08X}'}")
        if kernel.get("markers"):
            lines.append(f"- the script reached: {'; '.join(kernel['markers'])}")
        if "history" in kernel:
            lines.append(f"- IPython history: {cell(kernel['history'])}")
        lines.append("")
    failures = report.get("failures", [])
    lines.append("Expected results that did not hold: " + ("; ".join(failures) if failures else "none") + ".")
    return "\n".join(lines) + "\n"


def probe(require: bool, logs: Path) -> dict:
    report: dict = {"host": host_report()}
    if not report["host"]["processmodel.dll"]:
        report["failures"] = ["processmodel.dll is absent"] if require else []
        return report
    try:
        support = psec_support()
    except (OSError, AttributeError) as error:
        report["support"] = {"error": f"{type(error).__name__}: {error}"}
        report["failures"] = [report["support"]["error"]] if require else []
        return report
    report["support"] = support
    report["issue 1840 policy"] = run_cmd(ISSUE_1840_SPEC)
    report["encoded policy"] = run_cmd(encode(ISSUE_1840_POLICY))

    folders = Folders(logs)
    deny_supported = bool(support["flags"] & 0x1)
    report["variants"] = []
    specs = {}
    for variant in VARIANTS:
        if variant.get("needs") and not support["flags"] & variant["needs"]:
            report["variants"].append({"variant": variant["name"], "start": {"ok": False, "error": "not in the support flags"}})
            continue
        policy = policy_for(
            variant,
            read_write=[str(folders.notebook), str(folders.private)],
            read_only=folders.read_only(),
            deny=[str(folders.denied)] if deny_supported else [],
        )
        specs[variant["name"]] = encode(policy)
        report["variants"].append(run_checks(variant, specs[variant["name"]], folders, deny_supported))

    if "no-network" in specs:
        report["handles"] = run_handles(specs["no-network"], folders)
        report["exits"] = run_exits(specs["no-network"], folders)

    # Every policy with networkLoopback let the host connect in on the first run; one is enough for the kernels.
    reachable = [variant["variant"] for variant in report["variants"] if variant.get("host_to_sandbox", {}).get("ok")]
    name = "mxc-host-loopback" if "mxc-host-loopback" in reachable or not reachable else reachable[0]
    definition = next(item for item in VARIANTS if item["name"] == name)
    report["kernels"] = []
    if name in specs:
        # The eighth run: the script kernel ended with 0xC0000008 when Python shut down, and with 0 when it
        # called os._exit(0) once ipykernel returned. Whether running the atexit handlers first keeps that,
        # and lets IPython record the end of its history session.
        for method, options in (
            ("event in stdin", {}),
            ("event in stdin, script", {}),
            ("event in stdin, script", {"ending": "at once"}),
            ("event in stdin, script", {"ending": "after atexit"}),
            ("event in stdin, script", {"ending": "after atexit"}),
            ("event in stdin, script", {"interrupts": False, "ending": "after atexit"}),
            ("event in stdin, script", {"interrupts": False, "ending": "after atexit"}),
        ):
            report["kernels"].append(run_kernel(definition, specs[name], folders, method, **options))
    report["failures"] = expected_failures(report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--self-test", action="store_true", help="check the FlatBuffer encoder and exit")
    parser.add_argument("--require", action="store_true", help="fail when the host has no PSEC")
    parser.add_argument("--report", type=Path, help="write the report as JSON to this file")
    parser.add_argument("--logs", type=Path, default=Path("psec-logs"), help="folder for the output of sandboxed programs")
    options = parser.parse_args()
    self_test()
    if options.self_test:
        return 0
    if sys.platform != "win32":
        print("The process security environment exists on Windows only.")
        return 1
    report = probe(options.require, options.logs.resolve())
    if options.report:
        options.report.write_text(json.dumps(report, indent=1, default=str), encoding="utf-8")
    text = summary(report)
    print(text)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
            file.write(text)
    return 1 if report["failures"] else 0


if __name__ == "__main__":
    sys.exit(main())

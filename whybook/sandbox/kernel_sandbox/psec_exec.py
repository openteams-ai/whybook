"""Starts a command in a process security environment of Windows: `python -I -S psec_exec.py <rules> -- <command>`.

The Windows backend (psec.py) puts this script before the kernel's command,
as it puts bubblewrap there on Linux. The script stays outside the sandbox.
It asks Windows for a process security environment with the rules
(CreateProcessSecurityEnvironment, in processmodel.dll), starts the command
in it, and waits for the command. The command runs in a job that kills it
when this script exits, as when jupyter_client kills the kernel, and the
script kills the command when the Jupyter server's process exits. When the
provisioner sets the event that KERNEL_SANDBOX_STOP names, the script kills
the command and waits for it to exit before it closes the environment.

Only the standard handles of the script reach the command: Windows gives the
command copies of them, under other numbers, and no other handle. So the
event that jupyter_client sets to interrupt the kernel (JPY_INTERRUPT_EVENT)
goes in the command's stdin, and KERNEL_SANDBOX_INTERRUPT=stdin tells the
startup script of a Python kernel (psec.py) to wait on it. The handles that
jupyter_client names in the environment are dropped from the command's: under
the sandbox's strict handle checks, a kernel that used one would crash.

<rules> is JSON: {"read_write": [paths], "read_only": [paths]}. Besides them,
the command reads what Windows lets every app container read, such as
C:\\Windows. It reaches no network but the host's loopback, where the Jupyter
server connects to the kernel's ports: Windows opens loopback both ways.

The policy is a FlatBuffer of ProcessSecurityEnvironment.fbs, the schema that
Microsoft's MXC vendors under external/windows-sdk/ (MIT, Copyright (c)
Microsoft Corporation, in mxc/LICENSE). The script imports only the standard
library, and runs with -I -S, so that it imports no file of the kernel's folder
or environment.
"""

from __future__ import annotations

import functools
import json
import os
import struct
import subprocess
import sys

# The environment variable that tells the kernel's startup script that its stdin is the interrupt event.
INTERRUPT_VARIABLE = "KERNEL_SANDBOX_INTERRUPT"
# The environment variable that names the event on which the script kills the command, then closes its environment.
STOP_VARIABLE = "KERNEL_SANDBOX_STOP"
# Handles of the script's process, which name nothing in the command's.
DROPPED = ("JPY_INTERRUPT_EVENT", "IPY_INTERRUPT_EVENT", "JPY_PARENT_PID", STOP_VARIABLE)

# QueryProcessSecurityEnvironmentSupport's flag for the ingress policy. Windows
# has it from the builds that let a program in the environment serve on
# loopback (26100.9550 and 26200.9550, September 2026), which the kernel does.
SUPPORT_NETWORK_INGRESS = 0x8
# How MXC asks for loopback in both directions: the capability, and this peer.
LOOPBACK_CAPABILITY = "networkLoopback"
LOOPBACK_PEER = "MXC-Loopback"
# JOB_OBJECT_UILIMIT_* up to 0x200: no clipboard, no desktop or system settings, no other process's windows.
UI_RESTRICTIONS = 0x3FF

# The fields of each table of ProcessSecurityEnvironment.fbs, in slot order.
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
DENY = 0

# (size, alignment, struct format) of the fields stored in a table itself.
INLINE = {
    "version": (4, 2, "<HH"),
    "bool": (1, 1, "<B"),
    "u8": (1, 1, "<B"),
    "u16": (2, 2, "<H"),
    "u64": (8, 8, "<Q"),
}


class PsecError(OSError):
    pass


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


def _width(kind) -> tuple[int, int]:
    """The size and alignment of a field in its table: an offset for anything that is not inline."""
    return INLINE[kind][:2] if isinstance(kind, str) and kind in INLINE else (4, 4)


def _write_table(buffer: bytearray, name: str, values: dict) -> int:
    """Writes the vtable, then the table, then what the table points to, so that every offset points forward."""
    fields = SCHEMA[name]
    unknown = set(values) - {field for field, _ in fields}
    if unknown:
        raise ValueError(f"{name} has no field {sorted(unknown)}")
    present = [(slot, field, kind) for slot, (field, kind) in enumerate(fields) if values.get(field) is not None]
    # Wider fields first, so that each one is aligned within the table.
    offsets: dict[int, int] = {}
    size = 4
    for slot, _field, kind in sorted(present, key=lambda item: -_width(item[2])[0]):
        width, alignment = _width(kind)
        size += -size % alignment
        offsets[slot] = size
        size += width
    table_alignment = max([4] + [_width(kind)[1] for _slot, _field, kind in present])
    size += -size % table_alignment
    slots = max(offsets) + 1 if offsets else 0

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
    """The FlatBuffer of a ProcessSecurityEnvironment table, with its file identifier "PSEC"."""
    buffer = bytearray(b"\0\0\0\0PSEC")
    root = _write_table(buffer, "ProcessSecurityEnvironment", policy)
    struct.pack_into("<I", buffer, 0, root)
    _align(buffer, 8)
    return bytes(buffer)


def policy(rules: dict) -> dict:
    """The ProcessSecurityEnvironment of the kernel, from the rules that psec.py passes."""
    result: dict = {
        "version": (1, 0),
        "capabilities": LOOPBACK_CAPABILITY,
        "ui_restrictions": UI_RESTRICTIONS,
        "network_policy": {"egress": {"default_action": DENY}, "allowed_appcontainer_peer": LOOPBACK_PEER},
    }
    if rules.get("read_write"):
        result["fs_read_write"] = list(rules["read_write"])
    if rules.get("read_only"):
        result["fs_read_only"] = list(rules["read_only"])
    return result


# ---------------------------------------------------------------------------
# Windows.

PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x20002
PROC_THREAD_ATTRIBUTE_SECURITY_ENVIRONMENT = 0x20023
CREATE_SUSPENDED = 0x4
CREATE_UNICODE_ENVIRONMENT = 0x400
EXTENDED_STARTUPINFO_PRESENT = 0x80000
CREATE_NO_WINDOW = 0x08000000
STARTF_USESTDHANDLES = 0x100
HANDLE_FLAG_INHERIT = 0x1
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
WAIT_OBJECT_0 = 0
INFINITE = 0xFFFFFFFF


def hresult(code: int) -> str:
    return f"0x{code & 0xFFFFFFFF:08X}"


@functools.cache
def _api():
    """ctypes' structures and the functions of kernel32 and processmodel; PsecError when processmodel has no PSEC."""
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
        _fields_ = [
            ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
        ]

    class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD),
        ]

    class IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            (name, ctypes.c_uint64)
            for name in (
                "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
            )
        ]

    class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    HANDLE, DWORD, BOOL = wintypes.HANDLE, wintypes.DWORD, wintypes.BOOL
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "GetStdHandle": ([DWORD], HANDLE),
        "GetHandleInformation": ([HANDLE, ctypes.POINTER(DWORD)], BOOL),
        "SetHandleInformation": ([HANDLE, DWORD, DWORD], BOOL),
        "InitializeProcThreadAttributeList": ([ctypes.c_void_p, DWORD, DWORD, ctypes.POINTER(ctypes.c_size_t)], BOOL),
        "UpdateProcThreadAttribute": (
            [ctypes.c_void_p, DWORD, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p],
            BOOL,
        ),
        "DeleteProcThreadAttributeList": ([ctypes.c_void_p], None),
        "CreateProcessW": (
            [
                wintypes.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, BOOL, DWORD, ctypes.c_void_p,
                wintypes.LPCWSTR, ctypes.POINTER(STARTUPINFOEXW), ctypes.POINTER(PROCESS_INFORMATION),
            ],
            BOOL,
        ),
        "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], HANDLE),
        "SetInformationJobObject": ([HANDLE, ctypes.c_int, ctypes.c_void_p, DWORD], BOOL),
        "AssignProcessToJobObject": ([HANDLE, HANDLE], BOOL),
        "TerminateJobObject": ([HANDLE, wintypes.UINT], BOOL),
        "TerminateProcess": ([HANDLE, wintypes.UINT], BOOL),
        "ResumeThread": ([HANDLE], DWORD),
        "WaitForSingleObject": ([HANDLE, DWORD], DWORD),
        "WaitForMultipleObjects": ([DWORD, ctypes.POINTER(HANDLE), BOOL, DWORD], DWORD),
        "GetExitCodeProcess": ([HANDLE, ctypes.POINTER(DWORD)], BOOL),
        "CloseHandle": ([HANDLE], BOOL),
    }
    for name, (argtypes, restype) in signatures.items():
        function = getattr(kernel32, name)
        function.argtypes, function.restype = argtypes, restype

    path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "processmodel.dll")
    try:
        processmodel = ctypes.WinDLL(path)
        processmodel.CreateProcessSecurityEnvironment.argtypes = [ctypes.c_void_p, DWORD, DWORD, ctypes.POINTER(HANDLE)]
        processmodel.CreateProcessSecurityEnvironment.restype = ctypes.c_long
        processmodel.QueryProcessSecurityEnvironmentSupport.argtypes = [ctypes.POINTER(ctypes.c_uint64)]
        processmodel.QueryProcessSecurityEnvironmentSupport.restype = ctypes.c_long
        processmodel.CloseProcessSecurityEnvironment.argtypes = [HANDLE]
        processmodel.CloseProcessSecurityEnvironment.restype = None
    except (OSError, AttributeError):
        processmodel = None
    return ctypes, wintypes, kernel32, processmodel, STARTUPINFOEXW, PROCESS_INFORMATION, JOBOBJECT_EXTENDED_LIMIT_INFORMATION


def support() -> int | None:
    """The flags of QueryProcessSecurityEnvironmentSupport, or None when this Windows has no process security environment."""
    if sys.platform != "win32":
        return None
    ctypes, _wintypes, _kernel32, processmodel, *_ = _api()
    if processmodel is None:
        return None
    flags = ctypes.c_uint64()
    if processmodel.QueryProcessSecurityEnvironmentSupport(ctypes.byref(flags)) < 0:
        return None
    return flags.value


def _handle_from(name: str) -> int | None:
    """The handle whose number the variable `name` holds, when this process has it."""
    _ctypes, wintypes, kernel32, *_ = _api()
    try:
        handle = int(os.environ.get(name, ""))
    except ValueError:
        return None
    flags = wintypes.DWORD()
    if not handle or not kernel32.GetHandleInformation(handle, _ctypes.byref(flags)):
        return None
    return handle


def _standard(number: int) -> int:
    """This process's standard handle `number`, made inheritable, or 0 when it has none."""
    _ctypes, _wintypes, kernel32, *_ = _api()
    handle = kernel32.GetStdHandle(number) or 0
    if handle in (0, 2**64 - 1, 2**32 - 1, -1) or not kernel32.SetHandleInformation(handle, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT):
        return 0
    return handle


def run(spec: bytes, command: list[str]) -> int:
    """Runs `command` in a new process security environment with the policy `spec`, and returns its exit code."""
    ctypes, wintypes, kernel32, processmodel, STARTUPINFOEXW, PROCESS_INFORMATION, JOBINFO = _api()
    environment = wintypes.HANDLE()
    buffer = ctypes.create_string_buffer(spec, len(spec))
    result = processmodel.CreateProcessSecurityEnvironment(buffer, len(spec), 0, ctypes.byref(environment))
    if result < 0:
        raise PsecError(f"CreateProcessSecurityEnvironment failed with {hresult(result)}")
    job = process = None
    try:
        event = _handle_from("JPY_INTERRUPT_EVENT")
        if event and not kernel32.SetHandleInformation(event, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT):
            event = None
        parent = _handle_from("JPY_PARENT_PID")
        stop = _handle_from(STOP_VARIABLE)
        stdin, stdout, stderr = event or 0, _standard(-11), _standard(-12)
        handles = sorted({handle for handle in (stdin, stdout, stderr) if handle})
        env = {key: value for key, value in os.environ.items() if key.upper() not in DROPPED}
        if event:
            env[INTERRUPT_VARIABLE] = "stdin"

        count = 2 if handles else 1
        size = ctypes.c_size_t()
        kernel32.InitializeProcThreadAttributeList(None, count, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        if not kernel32.InitializeProcThreadAttributeList(attributes, count, 0, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error(), "InitializeProcThreadAttributeList")
        try:
            value = wintypes.HANDLE(environment.value)
            if not kernel32.UpdateProcThreadAttribute(
                attributes, 0, PROC_THREAD_ATTRIBUTE_SECURITY_ENVIRONMENT, ctypes.addressof(value), ctypes.sizeof(value), None, None
            ):
                raise ctypes.WinError(ctypes.get_last_error(), "UpdateProcThreadAttribute")
            listed = (wintypes.HANDLE * max(1, len(handles)))(*handles)
            if handles and not kernel32.UpdateProcThreadAttribute(
                attributes, 0, PROC_THREAD_ATTRIBUTE_HANDLE_LIST, ctypes.addressof(listed), ctypes.sizeof(wintypes.HANDLE) * len(handles), None, None
            ):
                raise ctypes.WinError(ctypes.get_last_error(), "UpdateProcThreadAttribute")
            info = STARTUPINFOEXW()
            info.StartupInfo.cb = ctypes.sizeof(info)
            info.lpAttributeList = ctypes.addressof(attributes)
            info.StartupInfo.dwFlags = STARTF_USESTDHANDLES
            info.StartupInfo.hStdInput, info.StartupInfo.hStdOutput, info.StartupInfo.hStdError = stdin, stdout, stderr
            block = "".join(f"{key}={value}\0" for key, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0"
            started = PROCESS_INFORMATION()
            flags = EXTENDED_STARTUPINFO_PRESENT | CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NO_WINDOW
            if not kernel32.CreateProcessW(
                None, ctypes.create_unicode_buffer(subprocess.list2cmdline(command)), None, None, bool(handles), flags,
                # A character beyond U+FFFF, such as an emoji in a notebook's name, takes two UTF-16 units.
                ctypes.create_unicode_buffer(block), os.getcwd(), ctypes.byref(info), ctypes.byref(started),
            ):
                raise ctypes.WinError(ctypes.get_last_error(), f"{command[0]} cannot run")
        finally:
            kernel32.DeleteProcThreadAttributeList(attributes)
        process = started.hProcess

        # The job ends the command when this script ends, however it ends: fail closed when it cannot.
        job = kernel32.CreateJobObjectW(None, None)
        limits = JOBINFO()
        limits.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not (
            job
            and kernel32.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel32.AssignProcessToJobObject(job, process)
        ):
            error = ctypes.WinError(ctypes.get_last_error(), "the job that ends the kernel with this script")
            kernel32.TerminateProcess(process, 1)
            raise error
        kernel32.ResumeThread(started.hThread)
        kernel32.CloseHandle(started.hThread)

        waited = [process] + [handle for handle in (parent, stop) if handle]
        array = (wintypes.HANDLE * len(waited))(*waited)
        if kernel32.WaitForMultipleObjects(len(waited), array, False, INFINITE) != WAIT_OBJECT_0:
            # The Jupyter server exited, the provisioner asked, or the wait failed: kill the kernel, then close the environment.
            kernel32.TerminateJobObject(job, 1)
            kernel32.WaitForSingleObject(process, 5000)
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(process, ctypes.byref(code))
        return code.value
    finally:
        for handle in (process, job):
            if handle:
                kernel32.CloseHandle(handle)
        processmodel.CloseProcessSecurityEnvironment(environment)


def main(argv: list[str]) -> int:
    if len(argv) < 4 or argv[2] != "--":
        print("usage: psec_exec.py <rules> -- <command>", file=sys.stderr)
        return 2
    flags = support()
    if flags is None:
        print("psec: this Windows has no process security environment", file=sys.stderr)
        return 1
    if not flags & SUPPORT_NETWORK_INGRESS:
        print("psec: this Windows cannot let a program in a process security environment serve on loopback", file=sys.stderr)
        return 1
    try:
        code = run(encode(policy(json.loads(argv[1]))), argv[3:])
    except OSError as error:
        print(f"psec: {error}", file=sys.stderr)
        return 1
    # An exit code such as 0xC0000005 exits through Python's signed int.
    return code - 2**32 if code >= 2**31 else code


if __name__ == "__main__":
    sys.exit(main(sys.argv))

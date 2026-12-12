"""The kernel in a process security environment of Windows 11.

Windows 11 24H2 and 25H2 can start a program in a process security
environment: a container of the program's own that reaches the files that a
policy lists, and no network but what the policy allows. Microsoft's MXC
(Microsoft Execution Containers) builds on it, and OpenAI's Codex and
Anthropic's sandbox-runtime can use it. It changes no permissions on the
user's files.

The provisioner starts the kernel through psec_exec.py, which runs outside the
sandbox, starts the kernel's command in the environment and waits for it. The
kernel may read the Python environment and what Windows lets every app
container read, such as C:\\Windows; it may read and write the notebook's
folder, the cache folder and the private folder; and a .git or a Python
environment inside the notebook's folder stays read-only. It cannot read the
rest of the user's profile or open another process.

The kernel listens on TCP ports of 127.0.0.1, because pyzmq's Windows wheels
have no IPC transport, and Windows lets the Jupyter server connect to them only
when it opens loopback both ways. So the kernel can also connect to any
server on the host's loopback. It reaches no other address.

A Python kernel that runs a module, as ipykernel's `-m ipykernel_launcher`
does, starts through STARTUP, which makes jupyter_client's interrupts work and
ends the process when the kernel ends.
"""

from __future__ import annotations

import functools
import json
from pathlib import Path

from . import psec_exec
from .policy import OTHER_KERNEL, Policy, SandboxUnavailable, plan_binds

NAME = "a process security environment of Windows"
# The sandbox mounts nothing: the kernel sees the private folder at its own path.
PRIVATE_INSIDE = None
LAUNCHER = Path(__file__).with_name("psec_exec.py")

UPDATE = (
    "The sandboxed kernel runs in a process security environment of Windows, which Windows 11 24H2 and 25H2 have "
    "from their update of September 2026 (build 26100.9550 or 26200.9550). {what} Install the latest updates of "
    f"Windows, or run JupyterLab inside WSL2, where the Linux sandbox applies. {OTHER_KERNEL}"
)

# Runs a Python kernel's module: `python -c STARTUP <module> <arguments>`. The
# interrupt event comes in stdin; raise_signal(), unlike ipykernel's
# interrupt_main(), also ends a time.sleep(). Python's own shutdown crashes
# with 0xC0000008 under the sandbox's strict handle checks, so the process ends
# with os._exit() after the atexit handlers.
STARTUP = r"""
import atexit, os, runpy, signal, sys, threading, traceback

def watch(event):
    import ctypes
    wait = ctypes.WinDLL("kernel32").WaitForSingleObject
    wait.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    wait.restype = ctypes.c_uint32
    while wait(event, 0xFFFFFFFF) == 0:
        if callable(signal.getsignal(signal.SIGINT)):
            signal.raise_signal(signal.SIGINT)

def main():
    if os.environ.pop("KERNEL_SANDBOX_INTERRUPT", None) == "stdin":
        import ctypes
        stdin = ctypes.WinDLL("kernel32").GetStdHandle
        stdin.restype = ctypes.c_void_p
        threading.Thread(target=watch, args=(stdin(-10),), daemon=True, name="kernel-sandbox interrupts").start()
    module = sys.argv[1]
    sys.argv = [module, *sys.argv[2:]]
    try:
        runpy.run_module(module, run_name="__main__", alter_sys=True)
    except SystemExit as stop:
        if stop.code is None or isinstance(stop.code, int):
            return stop.code or 0
        print(stop.code, file=sys.stderr)
        return 1
    except BaseException:
        traceback.print_exc()
        return 1
    return 0

code = main()
atexit._run_exitfuncs()
for stream in (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
    try:
        stream.flush()
    except Exception:
        pass
os._exit(code)
"""


@functools.cache
def _support() -> int | None:
    return psec_exec.support()


def find(python: str) -> str:
    """The Python that runs psec_exec.py; SandboxUnavailable when Windows has no process security environment that serves the kernel."""
    flags = _support()
    if flags is None:
        raise SandboxUnavailable(UPDATE.format(what="This Windows does not have it."))
    if not flags & psec_exec.SUPPORT_NETWORK_INGRESS:
        raise SandboxUnavailable(
            UPDATE.format(
                what="This Windows has an older one, in which the Jupyter server cannot connect to the kernel."
            )
        )
    return python


def rules(policy: Policy) -> dict[str, list[str]]:
    """The rules for psec_exec.py: the folders that the kernel writes and those it reads.

    Windows applies the most specific path, so a .git or an environment inside
    the notebook's folder stays read-only there. The notebook's folder and its
    .git keep the paths that the provisioner checked.
    """
    binds = plan_binds(policy.read_write, policy.read_only, opened=policy.checked)
    return {
        "read_write": [str(path) for path, mode in binds if mode == "rw"],
        "read_only": [str(path) for path, mode in binds if mode == "ro"],
    }


def command(python: str, policy: Policy) -> list[str]:
    """The arguments that go before the kernel's own command."""
    return [python, "-I", "-S", str(LAUNCHER), json.dumps(rules(policy)), "--"]


# Options of python that may come before -m: those that take no value, and those whose value is the next argument.
FLAGS = {f"-{letter}" for letter in "bBdEiIOPqsSuvx"}
VALUE_NEXT = {"-W", "-X", "--check-hash-based-pycs"}


def python_command(cmd: list[str]) -> list[str] | None:
    """The command of a Python kernel that runs a module, through STARTUP; None for another form of command.

    `python -Xfrozen_modules=off -m ipykernel_launcher -f k.json` gives
    `python -Xfrozen_modules=off -c STARTUP ipykernel_launcher -f k.json`.
    A script, -c, or an option not listed here, such as -Im, gives None.
    """
    index = 1
    while index < len(cmd):
        option = cmd[index]
        if option == "-m":
            if index + 1 == len(cmd):
                return None
            return [*cmd[:index], "-c", STARTUP, *cmd[index + 1 :]]
        if option in VALUE_NEXT:
            index += 2
        elif option in FLAGS or option.startswith(("-W", "-X")):
            index += 1
        else:
            return None
    return None


def diagnose(stderr: str, python: str) -> str:
    """Why psec_exec.py or the check after it failed, from its error."""
    error = next((line.strip() for line in stderr.splitlines() if line.strip()), "no message")
    if "no process security environment" in error:
        return UPDATE.format(what="This Windows does not have it.")
    return f"Windows could not start the sandboxed kernel: {error}. {OTHER_KERNEL}"

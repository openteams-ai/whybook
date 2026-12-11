"""The kernel under Landlock, on Linux, when `c.SandboxProvisioner.linux_sandbox` is "landlock".

Landlock is a security module of the Linux kernel that a process applies to
itself, with no privileges and no mounts. It works in containers whose
security profile refuses the mounts that bubblewrap makes, as on mybinder.org.
The provisioner starts the kernel through landlock_exec.py, which applies the
rules and then runs the kernel's command. The kernel may read and execute the
system and the Python environment, read and write the notebook's folder, the
cache folder and the private folder, read /proc and use a few devices. It can
make no TCP connection and accept none.

Landlock confines less than bubblewrap. It takes away rights on files and on
TCP, and shares the rest of the system with the kernel: the kernel sees the
other processes in /proc and the metadata of files that it cannot read, has
no /tmp or home folder of its own, and can send UDP and reach Unix sockets by
their path. Up to ABI 5 it can also reach abstract Unix sockets and signal
other processes of the user. A rule only adds rights, so a read-only folder
inside a writable one, such as a .git or a .venv in the notebook's folder,
cannot be kept read-only, and the start is refused.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import landlock_exec
from .bwrap import MERGED_USR, OPTIONAL_SYSTEM, SYSTEM
from .policy import OTHER_KERNEL, Policy, SandboxUnavailable, is_within, plan_binds

NAME = "Landlock"
# The sandbox mounts nothing: the kernel sees the private folder at its own path.
PRIVATE_INSIDE = None
LAUNCHER = Path(__file__).with_name("landlock_exec.py")
DEVICES = ("/dev/null", "/dev/zero", "/dev/full", "/dev/random", "/dev/urandom")
BUBBLEWRAP = 'set c.SandboxProvisioner.linux_sandbox to "bubblewrap"'


def find(python: str) -> str:
    """The Python that runs landlock_exec.py; SandboxUnavailable when Landlock is missing or cannot refuse TCP."""
    version = landlock_exec.abi()
    if version == 0:
        raise SandboxUnavailable(
            "The sandboxed kernel is set to run under Landlock, and this Linux kernel has no Landlock or does not "
            f"enable it. Use bubblewrap: {BUBBLEWRAP}. {OTHER_KERNEL}"
        )
    if version < landlock_exec.MIN_ABI:
        raise SandboxUnavailable(
            f"The sandboxed kernel is set to run under Landlock, and this Linux kernel has Landlock ABI {version}, "
            f"which cannot refuse network connections. It needs ABI {landlock_exec.MIN_ABI}, in Linux 6.7 or later. "
            f"Use bubblewrap: {BUBBLEWRAP}. {OTHER_KERNEL}"
        )
    return python


def system_folders() -> list[Path]:
    """The folders of the system that the kernel reads, as under bubblewrap; a merged-/usr link is covered by /usr."""
    optional = [Path("/") / name for name in MERGED_USR] + list(OPTIONAL_SYSTEM)
    return [*SYSTEM, *(path for path in optional if path.is_dir() and not path.is_symlink())]


def rules(policy: Policy) -> list[list]:
    """The rules for landlock_exec.py: [access, path or descriptor]."""
    system = system_folders()
    binds = plan_binds(policy.read_write, policy.read_only, tuple(system), policy.descriptors)
    writable = [path for path, mode in binds if mode == "rw"]
    for path, mode in binds:
        holder = next((root for root in writable if mode == "ro" and is_within(path, root)), None)
        if holder is not None:
            raise SandboxUnavailable(
                f"The sandboxed kernel cannot keep {path} read-only under Landlock, because it lies inside {holder}, "
                "where the kernel writes, and a Landlock rule only adds rights. Move the notebook into a folder that "
                f"holds neither a .git nor the kernel's environment, or {BUBBLEWRAP}. {OTHER_KERNEL}"
            )
    found: list[list] = [["ro", str(path)] for path in system]
    found.append(["proc", "/proc"])
    found += [["device", device] for device in DEVICES if os.path.exists(device)]
    found += [[mode, policy.descriptors.get(path, str(path))] for path, mode in binds]
    return found


def command(python: str, policy: Policy) -> list[str]:
    """The arguments that go before the kernel's own command."""
    return [python, "-I", "-S", str(LAUNCHER), json.dumps(rules(policy)), "--"]


def passed_descriptors(argv: list[str], descriptors: dict[Path, int]) -> list[int]:
    """The descriptors of `descriptors` that the rules in `argv` name: landlock_exec.py closes each after its rule."""
    named = {target for _, target in json.loads(argv[argv.index("--") - 1]) if isinstance(target, int)}
    return [descriptor for descriptor in descriptors.values() if descriptor in named]


def diagnose(stderr: str, python: str) -> str:
    """Why landlock_exec.py or the check after it failed, from its error."""
    error = next((line.strip() for line in stderr.splitlines() if line.strip()), "no message")
    return f"Landlock could not start the sandboxed kernel: {error}"

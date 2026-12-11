"""The kernel under bubblewrap, on Linux.

bubblewrap starts from an empty root and shows only what its arguments bind
("the level of protection between the sandboxed processes and the host system
is entirely determined by the arguments passed to bubblewrap", its README).
Here that is the system (`/usr`, `/etc`), the Python environment read-only, and
the notebook's folder, the cache folder and the private folder read-write. The
home folder and `/tmp` are empty, in memory. The kernel gets new user, PID,
network, IPC, UTS and cgroup namespaces: its network is its own loopback, so it
reaches the Jupyter server only through the Unix sockets in the private folder.

A bubblewrap with --bind-fd (0.10.0 or later) mounts the notebook's folder,
and each path that the sandbox shows inside it, by an open descriptor. A
sandboxed kernel whose folder holds this one can put a link in the place of
such a path between the provisioner's checks and bubblewrap's start, and a
mount by path would follow the link.
"""

from __future__ import annotations

import errno
import functools
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from . import landlock_exec
from .policy import OTHER_KERNEL, Policy, SandboxUnavailable, is_within, plan_binds, resolved, symlink_chain

NAME = "bubblewrap"

# Folders of the system, read-only in every sandbox; the ones after /usr and
# /etc only when they exist. The top-level folders that merged-/usr systems make
# symbolic links into /usr are recreated as links.
SYSTEM = (Path("/usr"), Path("/etc"))
OPTIONAL_SYSTEM = (Path("/nix/store"),)
MERGED_USR = ("bin", "sbin", "lib", "lib32", "lib64", "libx32")

# Ubuntu's profile for bubblewrap, which 24.04 ships disabled; it covers /usr/bin/bwrap only.
UBUNTU_PROFILE = "/usr/share/apparmor/extra-profiles/bwrap-userns-restrict"
UBUNTU_BWRAP = "/usr/bin/bwrap"

INSTALL = (
    "sudo apt install bubblewrap on Debian and Ubuntu, sudo dnf install bubblewrap on Fedora, "
    "sudo pacman -S bubblewrap on Arch"
)

# bubblewrap's errors when the system refuses its mounts, as many containers do.
MOUNT_REFUSED = ("Failed to make / slave", "Failed to mount", "Can't mount")

# Where the kernel sees its private folder. A kernel of the xeus family
# (xeus-zmq 4.0.0: xeus-r, xeus-python, xeus-cpp) reads each socket's address
# back into 32 bytes, so it stops with "Invalid argument" when "ipc://" and
# the socket's path take more: a path of at most 25 characters works, such as
# /run/kernel/k-1, where Jupyter's runtime folder gives 60 or more.
PRIVATE_INSIDE = Path("/run/kernel")


def landlock_instead() -> str:
    """A sentence that names the setting for Landlock; empty where this Linux kernel's Landlock cannot refuse TCP."""
    if landlock_exec.abi() < landlock_exec.MIN_ABI:
        return ""
    return (
        "Where bubblewrap cannot be installed or run, the kernel can run under Landlock instead, which confines it "
        'less: set c.SandboxProvisioner.linux_sandbox to "landlock" in the configuration of the Jupyter server. '
    )


def find(configured: str) -> str:
    """The bubblewrap executable, or SandboxUnavailable with the commands that install it."""
    found = shutil.which(configured)
    if found is None:
        raise SandboxUnavailable(
            f"The sandboxed kernel needs bubblewrap, and {configured} is not installed. "
            f"Install the package bubblewrap ({INSTALL}), then start the kernel again. "
            f"{landlock_instead()}{OTHER_KERNEL}"
        )
    return found


# bubblewrap has --bind-fd and --ro-bind-fd from this version on.
BIND_FD_SINCE = (0, 10, 0)
VERSION = re.compile(r"\b\d+(?:\.\d+)+")


def _printed(executable: str, option: str) -> str:
    """What the bubblewrap at `executable` prints for --version or --help; nothing when it does not run."""
    try:
        result = subprocess.run([executable, option], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout + result.stderr


def version(executable: str) -> tuple[int, ...] | None:
    """The version of the bubblewrap at `executable`, as (0, 11, 1); None when it prints none."""
    found = VERSION.search(_printed(executable, "--version"))
    if found is None:
        return None
    numbers = tuple(int(part) for part in found.group().split("."))
    return numbers + (0,) * (len(BIND_FD_SINCE) - len(numbers))


@functools.cache
def has_bind_fd(executable: str) -> bool:
    """Whether the bubblewrap at `executable` has --bind-fd and --ro-bind-fd; asked once for each path.

    From 0.10.0 on its version says so, whatever its help looks like. An older
    one has them when its help lists them: distributions add the options to
    older packages.
    """
    found = version(executable)
    if found is not None and found >= BIND_FD_SINCE:
        return True
    words = _printed(executable, "--help").split()
    return "--bind-fd" in words and "--ro-bind-fd" in words


def open_folder(path: Path) -> tuple[int, Path]:
    """A descriptor of the notebook's folder, opened once through the links on the way, and the real path that it has.

    The provisioner checks that path, and bubblewrap mounts the folder by the
    descriptor, which keeps the folder that was checked.
    """
    descriptor = None
    try:
        descriptor = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
        return descriptor, Path(os.readlink(f"/proc/self/fd/{descriptor}"))
    except OSError as error:
        if descriptor is not None:
            os.close(descriptor)
        raise SandboxUnavailable(
            f"The sandboxed kernel cannot start: the notebook's folder {path} cannot be opened ({error.strerror})."
        ) from error


def open_beneath(folder: int, parts: tuple[str, ...]) -> int:
    """A descriptor of the path `parts` inside the folder whose descriptor is `folder`, opened one part at a time.

    OSError when a part is a link: a sandboxed kernel can put one in the place
    of a folder after the provisioner resolved the path.
    """
    current = folder
    try:
        for index, part in enumerate(parts):
            flags = os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC
            if index < len(parts) - 1:
                flags |= os.O_DIRECTORY
            opened = os.open(part, flags, dir_fd=current)
            if current != folder:
                os.close(current)
            current = opened
        # With O_PATH, O_NOFOLLOW opens a link itself.
        if stat.S_ISLNK(os.fstat(current).st_mode):
            raise OSError(errno.ELOOP, os.strerror(errno.ELOOP))
    except BaseException:
        if current != folder:
            os.close(current)
        raise
    return current


def mounted_descriptors(argv: list[str], descriptors: dict[Path, int]) -> list[int]:
    """The descriptors of `descriptors` that bubblewrap's arguments mount, each at its own path.

    They are the only ones to pass to bubblewrap: it closes each descriptor
    that it mounts, and passes any other one on to the kernel, where a
    descriptor of a folder outside the sandbox leads out of it.
    """
    triples = zip(argv, argv[1:], argv[2:])
    named = {(descriptor, place) for option, descriptor, place in triples if option in ("--bind-fd", "--ro-bind-fd")}
    return [descriptor for path, descriptor in descriptors.items() if (str(descriptor), str(path)) in named]


def _bind(path: Path, mode: str, descriptors: dict[Path, int]) -> list[str]:
    """The arguments that bind `path` onto itself: by descriptor when it is or lies in a path of `descriptors`, else by its path.

    A path inside one is opened through the descriptor of the deepest path
    that holds it, and its own descriptor is added to `descriptors`.
    """
    holders = [folder for folder in descriptors if is_within(path, folder)]
    if not holders:
        return ["--bind" if mode == "rw" else "--ro-bind", str(path), str(path)]
    if path not in descriptors:
        holder = max(holders, key=lambda folder: len(folder.parts))
        try:
            descriptors[path] = open_beneath(descriptors[holder], path.relative_to(holder).parts)
        except OSError as error:
            raise SandboxUnavailable(
                f"The sandboxed kernel cannot start: {path} changed while its sandbox was prepared ({error.strerror})."
            ) from error
    return ["--bind-fd" if mode == "rw" else "--ro-bind-fd", str(descriptors[path]), str(path)]


def folders_between(path: Path, writable: list[Path]) -> list[Path]:
    """The folders strictly between `path` and the nearest writable folder that holds it, parents first.

    Each is bound onto itself before `path`'s read-only bind: a mount point
    cannot be renamed, so the kernel cannot move `path` away and put files of
    its own where the provisioner, outside the sandbox, runs the kernelspec's
    command. pixi keeps an environment two folders deep in a project's folder,
    in .pixi/envs/default.
    """
    roots = [root for root in writable if root != path and is_within(path, root)]
    if not roots:
        return []
    root = max(roots, key=lambda item: len(item.parts))
    return [folder for folder in reversed(path.parents) if root in folder.parents]


def command(bwrap: str, policy: Policy) -> list[str]:
    """The bubblewrap arguments that go before the kernel's own command."""
    argv = [bwrap, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL"]
    system = list(SYSTEM)
    made: set[Path] = set()
    argv += ["--ro-bind", "/usr", "/usr"]
    for name in MERGED_USR:
        path = Path("/") / name
        if path.is_symlink():
            argv += ["--symlink", os.readlink(path), str(path)]
            made.add(path)
        elif path.is_dir():
            argv += ["--ro-bind", str(path), str(path)]
            system.append(path)
    argv += ["--ro-bind", "/etc", "/etc"]
    for path in OPTIONAL_SYSTEM:
        if path.is_dir():
            argv += ["--ro-bind", str(path), str(path)]
            system.append(path)
    argv += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
    if policy.home != Path("/"):
        argv += ["--tmpfs", str(policy.home)]

    read_write = policy.read_write
    if policy.private_inside is not None:
        read_write = [path for path in read_write if resolved(path) != resolved(policy.private)]
    binds = plan_binds(read_write, policy.read_only, tuple(system), policy.descriptors)
    writable = [path for path, mode in binds if mode == "rw"]
    pinned: set[Path] = set()
    for path, mode in binds:
        if mode == "ro":
            for folder in folders_between(path, writable):
                if folder not in pinned:
                    argv += _bind(folder, "rw", policy.descriptors)
                    pinned.add(folder)
        argv += _bind(path, mode, policy.descriptors)
    if policy.private_inside is not None:
        argv += ["--bind", str(policy.private), str(policy.private_inside)]

    # The links on the way to each path, where no bind shows them: the path of
    # a virtual environment is often a link, and so is the notebook's folder.
    shown = system + [path for path, _ in binds]
    for path in [*policy.read_only, *read_write, policy.workdir, Path(policy.executable)]:
        for target, location in symlink_chain(path)[0]:
            if location in made or any(is_within(location, root) and location != root for root in shown):
                continue
            # A link where a path was mounted by descriptor is one that a kernel put there after the check.
            if location in policy.descriptors:
                continue
            argv += ["--symlink", target, str(location)]
            made.add(location)

    argv += ["--chdir", str(policy.workdir), "--clearenv"]
    for key, value in policy.env.items():
        argv += ["--setenv", key, value]
    argv.append("--")
    return argv


def sandbox_group(pid: int) -> int | None:
    """The process group in which the kernel runs, inside the sandbox that bubblewrap `pid` started; None before it runs.

    With --unshare-pid, bubblewrap forks a child that is process 1 of the new
    PID namespace, and --new-session makes that child lead a session and a
    process group of its own. The kernel runs in that group, and so do the
    processes it starts. Process 1 of a namespace takes no signal from outside
    it without a handler, which bubblewrap's does not install: a SIGINT to the
    group reaches the kernel alone.
    """
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            stat = Path(entry.path, "stat").read_text()
        except OSError:
            continue
        # The command's name may hold spaces and parentheses: the fields follow the last ")".
        fields = stat[stat.rindex(")") + 2 :].split()
        if int(fields[1]) == pid:
            return int(fields[2])
    return None


def _sysctl(name: str) -> str | None:
    try:
        return Path("/proc/sys", *name.split(".")).read_text().strip()
    except OSError:
        return None


def diagnose(stderr: str, bwrap: str) -> str:
    """Why bubblewrap failed, and what to install or set, from its error and the kernel's settings."""
    sysctl = _sysctl
    error = next((line.strip() for line in stderr.splitlines() if line.strip()), "no message")
    denied = any(word in stderr for word in ("Permission denied", "Operation not permitted", "namespace"))
    # Checked first: mybinder.org's pods refuse mounts and also set the sysctl of Ubuntu's restriction.
    if denied and any(refused in stderr for refused in MOUNT_REFUSED):
        return (
            "The sandboxed kernel cannot start: this system refuses the mounts that bubblewrap makes, as many "
            f"containers do. {landlock_instead()}bubblewrap's error: {error}. {OTHER_KERNEL}"
        )
    if denied and sysctl("kernel.unprivileged_userns_clone") == "0":
        return (
            "The sandboxed kernel cannot start: this system turns off unprivileged user namespaces "
            "(kernel.unprivileged_userns_clone = 0), which bubblewrap needs. An administrator can turn them on: "
            f"sudo sysctl -w kernel.unprivileged_userns_clone=1. {landlock_instead()}"
            f"bubblewrap's error: {error}. {OTHER_KERNEL}"
        )
    if denied and sysctl("user.max_user_namespaces") == "0":
        return (
            "The sandboxed kernel cannot start: this system allows no user namespaces "
            "(user.max_user_namespaces = 0), which bubblewrap needs. An administrator can allow them: "
            f"sudo sysctl -w user.max_user_namespaces=15000. {landlock_instead()}"
            f"bubblewrap's error: {error}. {OTHER_KERNEL}"
        )
    if denied and sysctl("kernel.apparmor_restrict_unprivileged_userns") == "1":
        real = os.path.realpath(bwrap)
        message = (
            "The sandboxed kernel cannot start: this system restricts unprivileged user namespaces with AppArmor "
            "(kernel.apparmor_restrict_unprivileged_userns = 1), as Ubuntu 24.04 does, so bubblewrap cannot set up "
            "the sandbox. An administrator can enable Ubuntu's profile for bubblewrap, once: "
            f"sudo apt install apparmor-profiles && sudo cp {UBUNTU_PROFILE} /etc/apparmor.d/ "
            "&& sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict. "
        )
        if real != UBUNTU_BWRAP:
            message += (
                f"The profile covers {UBUNTU_BWRAP}, while the sandbox runs {real}: "
                f"set c.SandboxProvisioner.bwrap_path to {UBUNTU_BWRAP}. "
            )
        return message + f"{landlock_instead()}bubblewrap's error: {error}. {OTHER_KERNEL}"
    return f"bubblewrap could not start the sandboxed kernel: {error}"

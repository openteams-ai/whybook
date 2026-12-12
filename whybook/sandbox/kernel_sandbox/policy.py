"""What the sandbox lets the kernel reach, whichever system sandbox enforces it.

The provisioner fills a `Policy`; `bwrap.py` turns it into bubblewrap's
arguments on Linux, `landlock.py` into Landlock's rules when the provisioner is
set to use Landlock there, `seatbelt.py` into a Seatbelt profile on macOS, and
`psec.py` into the rules of a process security environment on Windows.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Collection
from dataclasses import dataclass, field
from pathlib import Path

# The last sentence of every message about a sandbox that cannot run here.
OTHER_KERNEL = "Pick another kernel to run without a sandbox."


class SandboxUnavailable(RuntimeError):
    """The sandbox cannot start the kernel here; the message gives the cause and what to install or set.

    Each message is one paragraph without line breaks: the Jupyter server shows
    it in the "Error Starting Kernel" dialog, and when a notebook changes its
    kernel it shows the message through repr(), where a line break would read
    as a literal backslash and n.
    """


@dataclass
class Policy:
    """What the kernel reaches. Any other path is out of its sight, or read-only as part of the system."""

    # The notebook's folder, as the Jupyter server gives it: the kernel starts there.
    workdir: Path
    # Read-write: the notebook's folder, the cache folder and the private folder.
    read_write: list[Path]
    # Read-only: the Python environment (its prefixes and its import path), and a .git of the notebook's folder.
    read_only: list[Path]
    # The connection file and the kernel's Unix sockets.
    private: Path
    home: Path
    env: dict[str, str]
    # The kernel's command, argv[0].
    executable: str
    # Where the kernel sees the private folder, when the sandbox mounts it at
    # another path than its own; None mounts it at its own path.
    private_inside: Path | None = None
    # Open descriptors, by the real path that each had when the provisioner
    # checked it: the notebook's folder and its .git, under a bubblewrap with
    # --bind-fd. bubblewrap mounts these paths, and the paths inside them, by
    # descriptor, and its command adds the descriptors of the paths inside.
    descriptors: dict[Path, int] = field(default_factory=dict)
    # The real paths that the provisioner checked, where no descriptor keeps
    # them: the notebook's folder and its .git, under Seatbelt and on Windows.
    # The profile and the rules name them as they are: resolved again, a path
    # would follow a link that a kernel put there since.
    checked: tuple[Path, ...] = ()


def is_within(path: Path, root: Path) -> bool:
    """Whether `path` is `root` or lies inside it (both absolute and resolved)."""
    return path == root or root in path.parents


def symlink_chain(path: str | os.PathLike[str]) -> tuple[list[tuple[str, Path]], Path]:
    """The symbolic links met on the way to `path`, and the path they lead to.

    Each link is (its target as written, its location). A location is itself
    resolved: a link inside a folder that is reached through another link is
    named by its real place. `/home/me/.pyenv/versions/env/bin/python` gives
    the link `versions/env`, then `bin/python` inside the real folder of the
    environment, and so on to the interpreter.
    """
    links: list[tuple[str, Path]] = []
    current = Path("/")
    pending = list(Path(os.path.abspath(path)).parts[1:])
    hops = 0
    while pending:
        part = pending.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            current = current.parent
            continue
        candidate = current / part
        if not candidate.is_symlink():
            current = candidate
            continue
        hops += 1
        if hops > 40:
            raise OSError(f"Too many symbolic links on the way to {path}")
        target = os.readlink(candidate)
        links.append((target, candidate))
        # The target starts from the folder of the link, which is resolved.
        pending = list((current / target).parts[1:]) + pending
        current = Path("/")
    return links, current


def resolved(path: str | os.PathLike[str]) -> Path:
    if os.name == "nt":
        # symlink_chain walks POSIX paths; Windows resolves links and junctions itself.
        return Path(without_extended_prefix(os.path.realpath(path)))
    return symlink_chain(path)[1]


# The prefix of an extended path on Windows, and its form for a network share.
EXTENDED = "\\\\?\\"
EXTENDED_UNC = "\\\\?\\UNC\\"


def without_extended_prefix(path: str) -> str:
    r"""`path` without \\?\ or \\?\UNC\, when the path without it names the same folder or file.

    realpath keeps the prefix that the caller wrote, and pathlib reads \\?\C:
    as another drive than C:, so the checks would not see the home folder in
    \\?\C:\Users\me. Without the prefix, Windows drops a trailing dot or
    space, so \\?\C:\data. keeps its prefix: C:\data. names C:\data.
    """
    if path.startswith(EXTENDED_UNC):
        plain = "\\\\" + path[len(EXTENDED_UNC) :]
    elif path.startswith(EXTENDED):
        plain = path[len(EXTENDED) :]
    else:
        return path
    if os.path.exists(plain) and os.path.samefile(plain, path):
        return plain
    return path


def plan_binds(
    read_write: list[Path],
    read_only: list[Path],
    system: tuple[Path, ...] = (),
    opened: Collection[Path] = (),
) -> list[tuple[Path, str]]:
    """The folders to bind, as (resolved path, "rw" or "ro"), parents before children.

    A path that an earlier bind already shows with the same mode is left out,
    and so is one inside a read-only folder of the system. The Python
    environment stays read-only where it lies inside a writable folder, such as
    a `.venv` inside the notebook's folder, and where it is the same folder:
    a kernel that could write there could change code that the Jupyter server
    imports at its next start.

    A path in `opened` is the real path of an open descriptor, and is taken as
    it is: resolved again, it would follow a link that a kernel put there since.
    """

    def real(path: Path) -> Path:
        return path if path in opened else resolved(path)

    wanted: dict[Path, str] = {}
    for path in read_write:
        wanted.setdefault(real(path), "rw")
    for path in read_only:
        wanted[real(path)] = "ro"
    plan: list[tuple[Path, str]] = []
    for path, mode in sorted(wanted.items(), key=lambda item: (len(item[0].parts), item[0].as_posix())):
        covering = [(root, "ro") for root in system if is_within(path, root)]
        covering += [(root, kind) for root, kind in plan if is_within(path, root)]
        if covering and max(covering, key=lambda item: len(item[0].parts))[1] == mode:
            continue
        plan.append((path, mode))
    return plan


def shared_folders(home: Path) -> list[Path]:
    """Folders that must never be the notebook's folder: the home folder and those that other programs share.

    Mounting one of them would show the kernel the whole home folder, or the
    sockets of other programs, such as an SSH agent's under /tmp.
    """
    folders = [Path("/"), Path("/tmp"), Path("/var/tmp"), Path(tempfile.gettempdir())]
    folders += [home, *home.parents]
    # The user's runtime folder, and on Windows the folders of programs' data.
    for name in ("XDG_RUNTIME_DIR", "APPDATA", "LOCALAPPDATA"):
        if os.environ.get(name):
            folders.append(Path(os.environ[name]))
    return sorted({resolved(folder) for folder in folders})

"""The kernel provisioner `kernel-sandbox`: the kernelspec's command, run under the system's own sandbox.

jupyter_client finds it by its entry point in the group
`jupyter_client.kernel_provisioners` (pyproject.toml), and starts it for a
kernelspec whose `metadata.kernel_provisioner.provisioner_name` names it, as
the copies of kernelspecs that `python -m kernel_sandbox` writes do
(kernelspec.py).

Before each start, and each restart, it:

1. finds the system's sandbox: bubblewrap on Linux, or Landlock when the
   setting `linux_sandbox` asks for it, sandbox-exec on macOS, and a process
   security environment on Windows 11 (psec.py). With a
   bubblewrap that has --bind-fd, and with Landlock, it opens the notebook's
   folder once, checks the real path of that descriptor, and the sandbox
   mounts the folder by it, or gives the kernel its rights by it, so that a
   link put in the folder's place after the check is not followed;
2. moves the connection file and the kernel's sockets into a private folder of
   its own, with the IPC transport, so that the kernel needs no network and
   cannot read other kernels' connection files or the server's token. On
   Windows the kernel listens on TCP ports of 127.0.0.1, and only the
   connection file goes there;
3. finds where the kernel lives, which becomes the read-only part of the
   sandbox. A kernel that runs Python gives its prefixes and its import path,
   editable installs included. Any other kernel gives the environment around
   its executable, the folder above its `bin` folder, where conda and pixi
   keep the libraries, and an R kernel also gives the folders that R names as
   its home and its libraries. The absolute paths in the kernel's argv and in
   the kernelspec's `env`, and the provisioner's `read_only` setting, add to
   them, and so does a `.git` of the notebook's folder, since git outside the
   sandbox runs the programs that it names;
4. clears the environment down to a short list, which drops every key or
   token of the server. jupyter_client then adds JPY_PARENT_PID. Under
   bubblewrap, --clearenv drops it too: in a new PID namespace the kernel's
   parent is process 1, and ipykernel would take the server for gone and
   exit. Under Landlock and on macOS there is no PID namespace, and the
   variable lets the kernel exit with the server, as --die-with-parent does
   under bubblewrap;
5. runs the kernel's Python once in the sandbox, or for another kernel checks
   that its executable is there, so that a sandbox that cannot start raises
   an error with the cause and the fix, where the kernel would otherwise die
   at once.

A kernelspec's argv may start with "python": jupyter_client replaces that word
with the Jupyter server's own interpreter (KernelManager.format_kernel_cmd), as
it does for ipykernel's own kernelspec, so the kernel runs in the environment
of the Jupyter server.

An interrupt by signal reaches the kernel inside the sandbox: under bubblewrap
the provisioner sends it to the sandbox's own process group, since a SIGINT to
bubblewrap would end bubblewrap and the kernel with it. On Windows a Python
kernel is interrupted by jupyter_client's event, which psec_exec.py hands on,
since ipykernel there answers an interrupt message without interrupting.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from jupyter_client.provisioning import LocalProvisioner
from jupyter_client.win_interrupt import create_interrupt_event, send_interrupt
from traitlets import Enum, List, Unicode, default

from . import bwrap, landlock, psec, seatbelt
from .policy import OTHER_KERNEL, Policy, SandboxUnavailable, is_within, resolved, shared_folders
from .psec_exec import STOP_VARIABLE

# The environment the kernel keeps from the server's, besides what the
# kernelspec's own "env" sets: the language, the time zone, the user's name,
# and the notebook's path, which the Jupyter server passes.
PASSED = ("LANG", "LANGUAGE", "TZ", "USER", "LOGNAME", "JPY_SESSION_NAME")
PASSED_PREFIXES = ("LC_",)

# A Unix socket's path holds at most 107 bytes on Linux and 103 on macOS.
SOCKET_PATH_LIMIT = 103 if sys.platform == "darwin" else 107

# Asks the kernel's Python where it lives. It runs outside the sandbox, in "/",
# so that no file that a kernel wrote can take the place of a module it imports.
PROBE = (
    "import importlib.util, json, sys\n"
    "print(json.dumps({'prefixes': [sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix],"
    " 'path': sys.path, 'ipykernel': importlib.util.find_spec('ipykernel') is not None}))"
)

OTHER_SYSTEMS = (
    "The sandboxed kernel runs on Linux, with bubblewrap, on macOS, with sandbox-exec, and on Windows 11, in a "
    f"process security environment. {OTHER_KERNEL}"
)

# What a kernel on Windows keeps from the server's environment: the user's
# name, what describes the machine, and where Windows and programs live.
PASSED_WINDOWS = (
    "USERNAME", "USERDOMAIN", "COMPUTERNAME", "OS", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER", "PROCESSOR_LEVEL", "PROCESSOR_REVISION", "SYSTEMDRIVE", "SYSTEMROOT", "WINDIR",
    "COMSPEC", "PATHEXT", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432",
    # A process security environment needs it, and gives the kernel a folder of its own there.
    "LOCALAPPDATA",
)

# A kernel whose command starts with one of these runs Python, and the probe
# above can ask it where it lives: python, python3, python3.12.
PYTHON_NAME = re.compile(r"python(\d+(\.\d+)?)?")

# Asks R where it lives: its home and its libraries, the user's own library
# in the home folder among them when it exists. Rscript runs outside the
# sandbox, in "/", and reads neither ~/.Rprofile nor ~/.Renviron, which the
# kernel does not see in the sandbox either.
R_PROBE = 'cat(R.home(), .libPaths(), sep = "\\n")'

# The kernel's own connection file, in the private folder, where the sandbox
# mounts that folder at another path (bwrap.PRIVATE_INSIDE).
INSIDE_CONNECTION_FILE = "kernel-in-sandbox.json"

# What checks, in the sandbox, that the kernel's executable is there and can run.
CHECK_EXECUTABLE = 'test -x "$0" || { echo "$0 is not in the sandbox, or cannot run there" >&2; exit 1; }'

# The server's log says once in each server process that bubblewrap lacks --bind-fd.
_warned_without_bind_fd = False


def runs_python(executable: str) -> bool:
    """Whether the kernel's command starts with a Python interpreter: python.exe on Windows."""
    name = os.path.basename(executable)
    if sys.platform == "win32":
        name = name.lower().removesuffix(".exe")
    return PYTHON_NAME.fullmatch(name) is not None


def environment_of(executable: str) -> list[str]:
    """The kernel's executable and the environment around it: the folder above its bin folder.

    A conda or pixi environment keeps a kernel's libraries there, and R keeps
    R_HOME there: `<env>/bin/xr` gives `<env>`. The executable's real place
    counts too, when it is a link into another environment.
    """
    found = [executable]
    for path in (Path(executable), resolved(executable)):
        if path.parent.name == "bin" and str(path.parent.parent) not in found:
            found.append(str(path.parent.parent))
    return found


def repository_of(workdir: Path) -> list[Path]:
    """The `.git` of the notebook's folder, which the sandbox shows read-only; none when there is none or it is a link.

    git runs the programs that `.git` names, such as core.fsmonitor and the
    hooks, when it runs in the folder outside the sandbox. A repository has a
    folder there, and a submodule or a worktree a file. A link is left out:
    mounting it would show the kernel the folder where it leads.
    """
    path = workdir / ".git"
    try:
        mode = os.lstat(path).st_mode
    except OSError:
        return []
    if stat.S_ISDIR(mode) or stat.S_ISREG(mode):
        return [path]
    return []


def open_repository(folder: int, real: Path) -> dict[Path, int]:
    """The `.git` that `repository_of` finds, opened through the descriptor of the notebook's folder at `real`: {its path: its descriptor}.

    It is opened without following a link, so that the `.git` that bubblewrap
    mounts is the one found here.
    """
    try:
        descriptor = bwrap.open_beneath(folder, (".git",))
    except OSError:
        return {}
    mode = os.fstat(descriptor).st_mode
    if stat.S_ISDIR(mode) or stat.S_ISREG(mode):
        return {real / ".git": descriptor}
    os.close(descriptor)
    return {}


def _default_cache_dir() -> Path:
    if sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "kernel-sandbox"


def _private_roots() -> list[Path]:
    """Where the private folders go: Jupyter's runtime folder, else a folder of this user's in the temporary folder."""
    from jupyter_core.paths import jupyter_runtime_dir

    # On Windows the temporary folder is in the user's profile, and no one else can open it.
    user = "" if sys.platform == "win32" else f"-{os.getuid()}"
    return [
        Path(jupyter_runtime_dir()) / "kernel-sandbox",
        Path(tempfile.gettempdir()) / f"kernel-sandbox{user}",
    ]


def make_private_folder() -> Path:
    """A new folder, readable by this user alone, for one kernel's connection file and sockets."""
    if sys.platform == "win32":
        # The profile's permissions keep it to the user, and the kernel has no Unix sockets.
        root = _private_roots()[0]
        root.mkdir(parents=True, exist_ok=True)
        folder = resolved(tempfile.mkdtemp(prefix="k", dir=root))
        for name in ("ipython", "tmp", "appdata"):
            (folder / name).mkdir()
        return folder
    for root in _private_roots():
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = root.stat()
        if info.st_uid != os.getuid() or info.st_mode & 0o077:
            continue  # a folder that someone else owns or can write
        folder = resolved(tempfile.mkdtemp(prefix="k", dir=root))
        # The sockets are named <folder>/k-1 to k-5, or higher while old ones are left.
        if len(os.fsencode(str(folder / "k-99"))) <= SOCKET_PATH_LIMIT:
            for name in ("ipython", "tmp"):
                (folder / name).mkdir(mode=0o700)
            return folder
        folder.rmdir()
    raise SandboxUnavailable(
        f"The sandboxed kernel cannot start: the path of its sockets would be longer than {SOCKET_PATH_LIMIT} "
        f"bytes in {_private_roots()[0]}. Set JUPYTER_RUNTIME_DIR to a shorter folder."
    )


def clear_connection_file(path: Path) -> None:
    """Removes the connection file at `path` in a private folder, or a link or a FIFO that the kernel left there.

    os.unlink removes a link without following it. At a restart jupyter_client
    puts the target of a link there into the kernel's command, and opens a
    FIFO there on the server's event loop.
    """
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError as error:
        raise SandboxUnavailable(
            f"The sandboxed kernel cannot start: {path} cannot be removed to write its connection file again "
            f"({error.strerror})."
        ) from error


class SandboxProvisioner(LocalProvisioner):
    """Runs the kernelspec's command under bubblewrap or Landlock on Linux, under Seatbelt on macOS, and in a process security environment on Windows.

    The kernel reads and writes the notebook's folder at its own path, reads
    its own environment (Python's, or R's), and writes a cache folder of its
    own, where matplotlib keeps its font cache. It cannot read any other part
    of the home folder, has no network, and gets a short environment. The
    connection file and the kernel's Unix sockets live in a private folder,
    kept across a restart and removed when the kernel stops. On Windows the
    kernel can also reach the host's loopback (psec.py).
    """

    cache_dir = Unicode(
        config=True,
        help="A folder that sandboxed kernels read and write, kept between kernels: matplotlib's font cache.",
    )
    bwrap_path = Unicode("bwrap", config=True, help="The bubblewrap executable, a name on the PATH or a path.")
    linux_sandbox = Enum(
        ["bubblewrap", "landlock"],
        default_value="bubblewrap",
        config=True,
        help=(
            "The sandbox on Linux. Landlock needs no mounts, so it runs in containers where bubblewrap cannot, "
            "such as on mybinder.org, and it confines the kernel less: see the README of kernel-sandbox."
        ),
    )
    sandbox_exec_path = Unicode(seatbelt.SANDBOX_EXEC, config=True, help="macOS's sandbox-exec.")
    read_only = List(
        Unicode(),
        config=True,
        help=(
            "More paths that the kernel reads, besides the environment that the provisioner finds, such as a "
            "Julia depot. A kernelspec sets them in metadata.kernel_provisioner.config.read_only; ~ is the home folder."
        ),
    )

    @default("cache_dir")
    def _cache_dir_default(self) -> str:
        return str(_default_cache_dir())

    _private: Path | None = None
    # The module of the sandbox that the last start used.
    _sandbox: Any = None
    # On Windows, the event on which psec_exec.py kills the kernel, then closes its sandbox.
    _stop: int | None = None
    # The descriptors that bubblewrap mounts, or that Landlock's rules name, by path, until it runs.
    _descriptors: dict[Path, int]

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._descriptors = {}

    def _server_folder(self) -> str | None:
        """The Jupyter server's folder, which the manager of its kernels holds; None under plain jupyter_client."""
        root = getattr(getattr(self.parent, "parent", None), "root_dir", None)
        return root if isinstance(root, str) and root else None

    def _backend(self):
        """The module of this system's sandbox and its executable."""
        if sys.platform.startswith("linux") and self.linux_sandbox == "landlock":
            return landlock, landlock.find(sys.executable)
        if sys.platform.startswith("linux"):
            return bwrap, bwrap.find(self.bwrap_path)
        if sys.platform == "darwin":
            return seatbelt, seatbelt.find(self.sandbox_exec_path)
        if sys.platform == "win32":
            return psec, psec.find(sys.executable)
        raise SandboxUnavailable(OTHER_SYSTEMS)

    async def pre_launch(self, **kwargs: Any) -> dict[str, Any]:
        backend, tool = self._backend()
        self._sandbox = backend
        home = Path.home()
        workdir = Path(os.path.abspath(kwargs.get("cwd") or os.getcwd()))
        self._close_descriptors()
        real = await self._open_folder(backend, tool, workdir)
        try:
            # A folder that is its own parent is the root of a drive or a network share, such as D:\ on Windows.
            if real in shared_folders(home) or real.parent == real:
                raise SandboxUnavailable(
                    f"The sandboxed kernel mounts the notebook's folder, and this notebook is directly in {workdir}, "
                    "which holds the home folder or files of other programs. Move the notebook into a folder of its own."
                )
            runtime = _private_roots()[0].parent
            if is_within(resolved(runtime), real):
                raise SandboxUnavailable(
                    f"The sandboxed kernel mounts the notebook's folder, and {workdir} holds Jupyter's runtime folder "
                    f"{runtime}, with the server's token and the connection files of other kernels. "
                    "Move the notebook into a folder of its own."
                )
            # The private folders of the other sandboxed kernels, with their keys, lie in these folders.
            for holder in (runtime, *_private_roots()):
                if is_within(real, resolved(holder)):
                    raise SandboxUnavailable(
                        f"The sandboxed kernel mounts the notebook's folder, and {workdir} is inside {holder}, "
                        "which holds the connection files of other kernels. Move the notebook into a folder of its own."
                    )
            # Every sandboxed kernel writes the cache folder, so a kernel whose folder holds it can put a link in its place.
            cache = Path(self.cache_dir).expanduser()
            if is_within(resolved(cache), real):
                raise SandboxUnavailable(
                    f"The sandboxed kernel mounts the notebook's folder, and {workdir} holds the cache folder of the "
                    f"sandboxed kernels {cache}. Move the notebook into a folder of its own."
                )
            # A sandboxed kernel can put a link in place of a subfolder of its own folder.
            root = self._server_folder()
            if root is not None and not is_within(real, resolved(root)):
                raise SandboxUnavailable(
                    f"The sandboxed kernel mounts the notebook's folder, and {workdir} leads to {real}, "
                    f"outside the Jupyter server's folder {root}. Move the notebook into a folder of its own."
                )
            created = self._private is None
            if self._private is None:
                self._private = make_private_folder()
            try:
                return await self._prepare(backend, tool, home, workdir, real, kwargs)
            except BaseException:
                if created:
                    self._remove_private()
                raise
        except BaseException:
            self._close_descriptors()
            raise

    async def _open_folder(self, backend, tool: str, workdir: Path) -> Path:
        """The real path of the notebook's folder: under a bubblewrap with --bind-fd and under Landlock, that of a descriptor that the sandbox uses."""
        if backend in (seatbelt, psec):
            return resolved(workdir)
        if backend is bwrap and not await asyncio.to_thread(bwrap.has_bind_fd, tool):
            self._warn_without_bind_fd(tool)
            return resolved(workdir)
        descriptor, real = bwrap.open_folder(workdir)
        self._descriptors = {real: descriptor}
        return real

    def _warn_without_bind_fd(self, tool: str) -> None:
        global _warned_without_bind_fd
        if _warned_without_bind_fd:
            return
        _warned_without_bind_fd = True
        found = bwrap.version(tool)
        self.log.warning(
            "bubblewrap %s, version %s, is older than 0.10.0 and its help lists no --bind-fd, so the sandbox mounts "
            "each notebook's folder by its path: a sandboxed kernel whose folder holds another notebook's folder can "
            "put a link in its place while that notebook's kernel starts, and so get a folder outside mounted "
            "read-write in that kernel's sandbox. bubblewrap 0.10.0 or later closes this.",
            tool,
            ".".join(map(str, found)) if found else "unknown",
        )

    def _close_descriptors(self) -> None:
        descriptors, self._descriptors = self._descriptors, {}
        for descriptor in descriptors.values():
            os.close(descriptor)

    async def _prepare(
        self, backend, tool: str, home: Path, workdir: Path, real: Path, kwargs: dict[str, Any]
    ) -> dict[str, Any]:
        private = self._private
        assert private is not None
        km = self.parent
        if km is not None:
            # pyzmq's Windows wheels have no IPC transport.
            km.transport = "tcp" if backend is psec else "ipc"
            km.cache_ports = False
            km.connection_file = str(private / "kernel.json")
            km.ip = "127.0.0.1" if backend is psec else str(private / "k")
        # The kernel can replace kernel.json under either sandbox: jupyter_client then writes it again from what it holds.
        clear_connection_file(private / "kernel.json")
        kwargs = await super().pre_launch(**kwargs)
        cmd: list[str] = kwargs["cmd"]
        server_env: dict[str, str] = kwargs.get("env") or {}
        # The sandbox has a PATH of its own, so the command starts from its full path.
        executable = cmd[0] = self._executable(cmd[0], server_env)
        # Where the kernel sees the private folder: at a short path under bubblewrap.
        inside = backend.PRIVATE_INSIDE or private

        cache = Path(self.cache_dir).expanduser()
        (cache / "matplotlib").mkdir(mode=0o700, parents=True, exist_ok=True)
        if backend is psec:
            env = self._windows_env(server_env, home, executable, private, cache)
        else:
            env = self._kernel_env(server_env, home, executable, inside, cache, own_tmp=backend is bwrap)

        python = runs_python(executable)
        if python:
            runs_ipykernel = any(arg in ("ipykernel", "ipykernel_launcher") for arg in cmd)
            where = await self._probe(executable, env, runs_ipykernel)
            found = [*where["prefixes"], *where["path"], executable]
        else:
            found = environment_of(executable)
            if (self.kernel_spec.language or "").lower() == "r":
                found += await self._probe_r(executable, env)
        found += self._named_paths(cmd[1:], env, private)
        found += [os.path.expanduser(path) for path in self.read_only]
        folder = self._descriptors.get(real)
        read_only = self._readable(found, home)
        if real in {resolved(path) for path in read_only}:
            self.log.warning(
                "The notebook's folder %s is on the kernel's import path, so the sandbox mounts it read-only: "
                "a kernel that could write there could change code that the Jupyter server imports.",
                workdir,
            )
        checked: tuple[Path, ...] = ()
        if folder is not None:
            repository = open_repository(folder, real)
            self._descriptors.update(repository)
            read_only += list(repository)
        else:
            # No descriptor keeps these paths: the rules name them as they were checked.
            kept = repository_of(real)
            read_only += kept
            checked = (real, *kept)

        if inside != private:
            cmd = self._connect_inside(cmd, private, inside)
        if backend is psec and python:
            started = psec.python_command(cmd)
            if started is not None:
                cmd = started
                # ipykernel on Windows answers an interrupt message without interrupting; STARTUP takes the event.
                if self.kernel_spec.interrupt_mode != "signal":
                    self.log.info("The sandboxed kernel on Windows is interrupted by jupyter_client's event")
                    self.kernel_spec.interrupt_mode = "signal"

        policy = Policy(
            workdir=workdir,
            read_write=[real, cache, private],
            read_only=read_only,
            private=private,
            home=home,
            env=env,
            executable=executable,
            private_inside=None if inside == private else inside,
            descriptors=self._descriptors,
            checked=checked,
        )
        prefix = backend.command(tool, policy)
        passed: list[int] = []
        if backend is bwrap and self._descriptors:
            passed = bwrap.mounted_descriptors(prefix, self._descriptors)
        elif backend is landlock and self._descriptors:
            passed = landlock.passed_descriptors(prefix, self._descriptors)
        if python:
            check = [executable, "-I", "-S", "-c", ""]
        elif backend is psec:
            # No shell to look for the executable in the sandbox: the check is that a program starts there.
            check = [os.path.join(env["SYSTEMROOT"], "System32", "cmd.exe"), "/d", "/c", "exit 0"]
        else:
            check = ["/bin/sh", "-c", CHECK_EXECUTABLE, executable]
        await self._check(backend, tool, prefix, check, env, workdir, passed)
        self.log.info(
            "Starting the kernel in a sandbox (%s), with the notebook's folder %s read-write",
            backend.NAME,
            workdir,
        )
        kwargs["cmd"] = prefix + cmd
        if backend is psec:
            # After the check: the variable names a handle that only the kernel's launcher inherits.
            self._close_stop()
            self._stop = create_interrupt_event()
            env[STOP_VARIABLE] = str(self._stop)
        kwargs["env"] = env
        if passed:
            kwargs["pass_fds"] = (*kwargs.get("pass_fds", ()), *passed)
        return kwargs

    def _connect_inside(self, cmd: list[str], private: Path, inside: Path) -> list[str]:
        """The kernel's command with a connection file of its own, which names the sockets where the kernel sees them.

        jupyter_client's connection file, kernel.json, keeps the paths of the
        host, for the Jupyter server and any other client outside the sandbox.
        A Unix socket is found by its file, so the kernel's socket at
        /run/kernel/k-1 is the server's at <private folder>/k-1.

        The kernel can write any file in the private folder. So its own file
        comes from the connection information that the kernel manager holds,
        and is written in the folder above, which the sandbox does not mount,
        then renamed into place: a rename replaces a link or a FIFO that the
        kernel left there, and does not follow or open it.
        """
        info = dict(self.connection_info)
        key = info.get("key", b"")
        info["key"] = key.decode() if isinstance(key, bytes) else key
        info["ip"] = str(inside / Path(info["ip"]).name)
        own = private / INSIDE_CONNECTION_FILE
        descriptor, written = tempfile.mkstemp(prefix=f".{private.name}-", suffix=".json", dir=private.parent)
        try:
            with os.fdopen(descriptor, "w") as file:
                json.dump(info, file, indent=2)
            os.replace(written, own)
        except OSError as error:
            raise SandboxUnavailable(
                f"The sandboxed kernel cannot start: its connection file cannot be written at {own} ({error.strerror})."
            ) from error
        finally:
            Path(written).unlink(missing_ok=True)
        host = str(private / "kernel.json")
        seen = str(inside / INSIDE_CONNECTION_FILE)
        return [arg.replace(host, seen) for arg in cmd]

    def _executable(self, command: str, server_env: dict[str, str]) -> str:
        """The full path of the kernel's command, found on the server's PATH when the kernelspec names it alone."""
        if os.path.isabs(command):
            return command
        found = shutil.which(command, path=server_env.get("PATH"))
        if found is None:
            raise SandboxUnavailable(
                f'The sandboxed kernel runs "{command}", which is not on the PATH of the Jupyter server. '
                f"Give its full path in the kernelspec's argv. {OTHER_KERNEL}"
            )
        return os.path.abspath(found)

    def _named_paths(self, argv: list[str], env: dict[str, str], private: Path) -> list[str]:
        """The absolute paths in the kernel's arguments and in what the kernelspec's env sets, R_HOME among them.

        The connection file, in the private folder, is left out: that folder is read-write.
        """
        paths = [arg for arg in argv if os.path.isabs(arg)]
        for key in self.kernel_spec.env:
            # _windows_env gives every key in capitals.
            value = env.get(key.upper() if self._sandbox is psec else key, "")
            paths += [part for part in value.split(os.pathsep) if os.path.isabs(part)]
        return [path for path in paths if not is_within(resolved(path), resolved(private))]

    def _readable(self, found: list[str], home: Path) -> list[Path]:
        """The paths that exist, less those that would show the home folder, Jupyter's runtime folder or other programs' files."""
        shared = shared_folders(home)
        runtime = resolved(_private_roots()[0].parent)
        read_only: list[Path] = []
        for entry in found:
            if not entry or not os.path.isabs(entry) or not os.path.exists(entry):
                continue
            real = resolved(entry)
            if real in shared or is_within(runtime, real):
                self.log.warning(
                    "The sandboxed kernel does not mount %s: it holds the home folder, Jupyter's runtime folder "
                    "or files of other programs.",
                    entry,
                )
                continue
            read_only.append(Path(entry))
        return read_only

    def _kernel_env(
        self, server_env: dict[str, str], home: Path, executable: str, private: Path, cache: Path, own_tmp: bool
    ) -> dict[str, str]:
        """The kernel's environment: a short list, and no other variable of the server's.

        `private` is the private folder where the kernel sees it; `own_tmp`
        says whether the sandbox gives the kernel a /tmp of its own.
        """
        env = {
            key: value
            for key, value in server_env.items()
            if key in PASSED or key.startswith(PASSED_PREFIXES)
        }
        # What the kernelspec itself sets, after jupyter_client filled it in.
        env.update({key: server_env[key] for key in self.kernel_spec.env if key in server_env})
        system_path = "/usr/bin:/bin:/usr/sbin:/sbin" if sys.platform == "darwin" else "/usr/local/bin:/usr/bin:/bin"
        env.update(
            {
                "HOME": str(home),
                "PATH": f"{os.path.dirname(executable)}:{system_path}",
                "IPYTHONDIR": str(private / "ipython"),
                "MPLCONFIGDIR": str(cache / "matplotlib"),
                # fontconfig keeps its cache there, which R's first plot and
                # matplotlib's text need: 1.0 to 1.6 s at each start without it.
                "XDG_CACHE_HOME": str(cache),
            }
        )
        if not own_tmp:
            # Only bubblewrap gives the kernel a /tmp of its own: temporary files go to the private folder.
            env["TMPDIR"] = str(private / "tmp")
        if sys.platform != "darwin":
            env.setdefault("LANG", "C.UTF-8")
        return env

    def _windows_env(self, server_env: dict[str, str], home: Path, executable: str, private: Path, cache: Path) -> dict[str, str]:
        """The kernel's environment on Windows: a short list, and no other variable of the server's.

        Keys of a Windows environment ignore case, and Python gives them in capitals.
        """
        env = {
            key.upper(): value
            for key, value in server_env.items()
            if key in PASSED or key.startswith(PASSED_PREFIXES) or key.upper() in PASSED_WINDOWS
        }
        env.update({key.upper(): server_env[key] for key in self.kernel_spec.env if key in server_env})
        system = env.setdefault("SYSTEMROOT", os.environ.get("SystemRoot", r"C:\Windows"))
        folder = Path(executable).parent
        # A conda environment keeps its DLLs in Library\bin, which its activation puts on the PATH.
        path = [folder, folder / "Scripts", folder / "Library" / "bin", Path(system) / "System32", Path(system)]
        env.setdefault("LOCALAPPDATA", str(home / "AppData" / "Local"))
        # Python finds the packages of pip install --user through APPDATA, and the kernel's APPDATA is in its private folder.
        env.setdefault("PYTHONUSERBASE", str(Path(server_env.get("APPDATA") or home) / "Python"))
        env.update(
            {
                "USERPROFILE": str(home),
                "PATH": os.pathsep.join(str(part) for part in path if part.is_dir()),
                "IPYTHONDIR": str(private / "ipython"),
                "MPLCONFIGDIR": str(cache / "matplotlib"),
                "XDG_CACHE_HOME": str(cache),
                # For the probe outside the sandbox: inside it, Windows gives the kernel a temporary folder of its own.
                "TEMP": str(private / "tmp"),
                "TMP": str(private / "tmp"),
                "APPDATA": str(private / "appdata"),
            }
        )
        return env

    async def _probe(self, python: str, env: dict[str, str], needs_ipykernel: bool = True) -> dict[str, Any]:
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [python, "-c", PROBE],
                env=env,
                cwd="/",
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SandboxUnavailable(f"The sandboxed kernel runs Python kernels, and {python} did not run: {error}") from error
        try:
            where = json.loads(result.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            error = (result.stderr.strip().splitlines() or ["no output"])[-1]
            raise SandboxUnavailable(
                f"The sandboxed kernel runs Python kernels, and {python} did not run as Python: {error}"
            ) from None
        if needs_ipykernel and not where["ipykernel"]:
            raise SandboxUnavailable(
                f"The sandboxed kernel runs ipykernel, which is not installed for {python}: "
                f"install it with {python} -m pip install ipykernel."
            )
        return where

    async def _probe_r(self, executable: str, env: dict[str, str]) -> list[str]:
        """R's home and libraries, as the Rscript next to the kernel gives them; none when no Rscript answers.

        The user's own library, such as ~/R/x86_64-pc-linux-gnu-library/4.4,
        is where install.packages() puts IRkernel on a system R, and R lists
        it only when it exists. The kernel still starts without the probe
        when its environment holds everything, as a pixi or conda one does.
        """
        candidates = [Path(env["R_HOME"]) / "bin" / "Rscript"] if env.get("R_HOME") else []
        candidates.append(Path(executable).parent / "Rscript")
        on_path = shutil.which("Rscript", path=env.get("PATH"))
        if on_path:
            candidates.append(Path(on_path))
        rscript = next((path for path in candidates if os.access(path, os.X_OK)), None)
        if rscript is None:
            self.log.warning("The sandboxed kernel found no Rscript beside %s to ask R for its libraries.", executable)
            return []
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [str(rscript), "--no-init-file", "--no-environ", "-e", R_PROBE],
                env=env,
                cwd="/",
                capture_output=True,
                text=True,
                timeout=60,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            self.log.warning("The sandboxed kernel could not ask %s for R's libraries: %s", rscript, error)
            return []
        if result.returncode != 0:
            self.log.warning("The sandboxed kernel could not ask %s for R's libraries: %s", rscript, result.stderr.strip())
            return []
        return [line for line in result.stdout.splitlines() if os.path.isabs(line)]

    async def _check(
        self,
        backend,
        tool: str,
        prefix: list[str],
        check: list[str],
        env: dict[str, str],
        workdir: Path,
        passed: list[int],
    ) -> None:
        """Run the check in the sandbox once, and turn a failure into a message with what to install or set.

        `passed` are the descriptors that the sandbox mounts.
        """
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [*prefix, *check],
                env=env,
                cwd=workdir,
                capture_output=True,
                text=True,
                timeout=60,
                pass_fds=passed,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise SandboxUnavailable(f"{backend.NAME} could not start the sandboxed kernel: {error}") from error
        if result.returncode != 0:
            raise SandboxUnavailable(backend.diagnose(result.stderr, tool))

    async def send_signal(self, signum: int) -> None:
        """Send a signal to the kernel inside the sandbox; SIGTERM and SIGKILL end the sandbox itself.

        jupyter_client signals the process group of the process it started,
        which under bubblewrap is bubblewrap. bubblewrap handles no SIGINT, so
        an interrupt would end it, and --die-with-parent would end the kernel.
        So a signal other than those two goes to the sandbox's own process
        group, where the kernel runs. landlock_exec.py and macOS's
        sandbox-exec become the kernel's own process, and a signal goes as for
        any kernel.
        """
        group = None
        # bubblewrap first: Windows has no signal.SIGKILL.
        if self._sandbox is bwrap and self.pid and signum not in (signal.SIGTERM, signal.SIGKILL):
            group = bwrap.sandbox_group(self.pid)
        if group is None:
            await super().send_signal(signum)
            return
        os.killpg(group, signum)

    async def launch_kernel(self, cmd: list[str], **kwargs: Any) -> dict[str, Any]:
        try:
            return await super().launch_kernel(cmd, **kwargs)
        finally:
            # bubblewrap has its own copies of the descriptors once it runs.
            self._close_descriptors()

    async def kill(self, restart: bool = False) -> None:
        if not await self._kill_kernel_first():
            await super().kill(restart=restart)

    async def terminate(self, restart: bool = False) -> None:
        if not await self._kill_kernel_first():
            await super().terminate(restart=restart)

    async def _kill_kernel_first(self) -> bool:
        """Whether psec_exec.py killed the kernel and then closed its sandbox, when the provisioner asked it to.

        When jupyter_client kills psec_exec.py instead, a client often keeps
        its iopub, stdin and control connections to the old kernel with no
        other end, and ZeroMQ does not reconnect them to the new kernel.
        """
        if self._stop is None or self.process is None or self.process.poll() is not None:
            return False
        send_interrupt(self._stop)
        try:
            await asyncio.to_thread(self.process.wait, 10)
        except subprocess.TimeoutExpired:
            return False
        return True

    def _close_stop(self) -> None:
        if self._stop is not None:
            import ctypes

            ctypes.windll.kernel32.CloseHandle(self._stop)
            self._stop = None

    async def cleanup(self, restart: bool = False) -> None:
        await super().cleanup(restart=restart)
        self._close_descriptors()
        self._close_stop()
        if restart:
            return
        # On Windows the kernel ends just after the launcher, and its files stay locked until it has.
        for _ in range(20 if sys.platform == "win32" and self._private is not None else 0):
            shutil.rmtree(self._private, ignore_errors=True)
            if not self._private.exists():
                break
            await asyncio.sleep(0.1)
        self._remove_private()

    def _remove_private(self) -> None:
        if self._private is not None:
            shutil.rmtree(self._private, ignore_errors=True)
            self._private = None

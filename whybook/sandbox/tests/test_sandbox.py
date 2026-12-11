"""The sandboxed kernel (kernel_sandbox/), started through jupyter_client as the Jupyter server starts it.

The kernels come from the kernelspec tests/kernels/python3-sandboxed, which
names the provisioner as a sandboxed copy does. The tests of a running kernel
run under bubblewrap and under Landlock on Linux, under Seatbelt on macOS, and
in a process security environment on Windows 11, and each skips when its
sandbox cannot run on this machine; the others check the arguments, the
profile and the messages on any system that their sandbox's paths fit.
"""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from importlib.metadata import EntryPoint
from pathlib import Path
from types import SimpleNamespace

import pytest
import zmq
from jupyter_client import KernelManager, MultiKernelManager
from jupyter_client.kernelspec import KernelSpecManager
from jupyter_client.provisioning.factory import KernelProvisionerFactory
from traitlets.config import Config

from kernel_sandbox import SandboxUnavailable, bwrap, kernelspec, landlock_exec, psec_exec, seatbelt
from kernel_sandbox.policy import Policy, symlink_chain
from kernel_sandbox.provisioner import CHECK_EXECUTABLE, INSIDE_CONNECTION_FILE

REPO = Path(__file__).resolve().parents[1]
KERNELS = Path(__file__).resolve().parent / "kernels"
NAME = "python3-sandboxed"
ENTRY_POINT = "kernel_sandbox:SandboxProvisioner"
GROUP = "jupyter_client.kernel_provisioners"


def cannot_sandbox(sandbox: str | None = None) -> str | None:
    """Why `sandbox`, by default the system's own, cannot run on this machine, or None."""
    if sys.platform.startswith("linux") and sandbox == "landlock":
        version = landlock_exec.abi()
        if version < landlock_exec.MIN_ABI:
            return f"this Linux kernel has Landlock ABI {version}, and the sandbox needs {landlock_exec.MIN_ABI}"
        return None
    if sys.platform.startswith("linux"):
        found = shutil.which("bwrap")
        if found is None:
            return "bubblewrap is not installed"
        run = subprocess.run(
            [found, "--unshare-all", "--ro-bind", "/", "/", "--proc", "/proc", "--dev", "/dev", "true"],
            capture_output=True,
            text=True,
        )
        return f"bubblewrap cannot run here: {run.stderr.strip()}" if run.returncode else None
    if sys.platform == "darwin":
        if not os.access(seatbelt.SANDBOX_EXEC, os.X_OK):
            return "this Mac has no sandbox-exec"
        run = subprocess.run(
            [seatbelt.SANDBOX_EXEC, "-p", "(version 1)(allow default)", "/usr/bin/true"], capture_output=True, text=True
        )
        return f"sandbox-exec cannot run here: {run.stderr.strip()}" if run.returncode else None
    if sys.platform == "win32":
        flags = psec_exec.support()
        if flags is None:
            return "this Windows has no process security environment"
        if not flags & psec_exec.SUPPORT_NETWORK_INGRESS:
            return "this Windows cannot let a program in a process security environment serve on loopback"
        return None
    return "the sandbox runs on Linux, macOS and Windows 11"


def r_kernelspec() -> tuple[str, Path] | None:
    """An installed R kernelspec that runs without a provisioner, such as xeus-r's xr, and its folder; None without one.

    On this machine xeus-r's kernelspec is found through JUPYTER_PATH (TESTING.md).
    """
    for name, folder in sorted(KernelSpecManager().find_kernel_specs().items()):
        try:
            spec = json.loads((Path(folder) / "kernel.json").read_text())
        except (OSError, ValueError):
            continue
        if (spec.get("language") or "").lower() == "r" and "kernel_provisioner" not in (spec.get("metadata") or {}):
            return name, Path(folder)
    return None


CANNOT = cannot_sandbox()
needs_sandbox = pytest.mark.skipif(CANNOT is not None, reason=f"No sandbox: {CANNOT}")
R_KERNEL = r_kernelspec()
needs_r = pytest.mark.skipif(
    CANNOT is not None or R_KERNEL is None,
    reason=f"No sandbox: {CANNOT}" if CANNOT else "No R kernelspec: see TESTING.md for xeus-r and JUPYTER_PATH",
)
macos = pytest.mark.skipif(sys.platform != "darwin" or CANNOT is not None, reason="Seatbelt runs on macOS")
linux = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="bubblewrap runs on Linux")
posix = pytest.mark.skipif(sys.platform == "win32", reason="bubblewrap, Landlock and Seatbelt take POSIX paths and programs")
# The sandboxes that the tests of a running kernel start it in.
if sys.platform.startswith("linux"):
    SANDBOXES = ["bubblewrap", "landlock"]
else:
    SANDBOXES = ["Windows"] if sys.platform == "win32" else ["Seatbelt"]


@pytest.fixture(scope="module", autouse=True)
def provisioner():
    """The provisioner by its entry point's name, also in an install whose metadata predates it.

    `pip install -e .` registers it; test_pyproject_registers_the_provisioner
    checks that pyproject.toml gives the same name the same class.
    """
    factory = KernelProvisionerFactory.instance()
    added = not factory._check_availability(kernelspec.PROVISIONER)
    if added:
        factory.provisioners[kernelspec.PROVISIONER] = EntryPoint(kernelspec.PROVISIONER, ENTRY_POINT, GROUP)
    yield
    if added:
        factory.provisioners.pop(kernelspec.PROVISIONER, None)


@pytest.fixture(scope="module")
def folders():
    """A notebook's folder inside the real home folder, beside a file that the kernel must not read.

    The runtime folder, where the private folders go, and the cache folder
    are temporary ones with short paths, so that no test writes to the user's
    own folders.
    """
    base = Path.home() / ".cache"
    base.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=base, prefix="kernel-sandbox-test-"))
    runtime = Path(tempfile.mkdtemp(prefix="wbrt"))
    cache = Path(tempfile.mkdtemp(prefix="wbcache"))
    notebook = root / "analysis"
    notebook.mkdir()
    (root / "secret.txt").write_text("not for the kernel")
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("JUPYTER_RUNTIME_DIR", str(runtime))
        yield SimpleNamespace(root=root, notebook=notebook, runtime=runtime, cache=cache)
    for folder in (root, runtime, cache):
        shutil.rmtree(folder, ignore_errors=True)


def sockets_on(channels: dict[int, str]) -> str:
    """The TCP sockets at either end of the kernel's ports.

    One a line: the channel, the local and the remote port, the state, the process and its parent.
    """
    import psutil

    lines = []
    try:
        for connection in psutil.net_connections("tcp"):
            local = connection.laddr.port if connection.laddr else None
            remote = connection.raddr.port if connection.raddr else None
            channel = channels.get(local) or channels.get(remote)
            if channel is None:
                continue
            try:
                parent = psutil.Process(connection.pid).ppid() if connection.pid else None
            except psutil.Error:
                parent = "ended"
            lines.append(f"{channel} {local} to {remote} {connection.status} pid {connection.pid} parent {parent}")
    except psutil.Error as error:
        return f"psutil cannot list them: {error}"
    return "\n".join(sorted(lines)) or "none"


class Sandboxed:
    """A kernel of a sandboxed kernelspec, started as the Jupyter server starts one, and a blocking client.

    By default the kernelspec is "Python 3 (sandboxed)"; `kernels` and `name`
    give another one, such as the sandboxed copy of an R kernelspec. `sandbox`
    picks the sandbox on Linux, "bubblewrap" or "landlock". `notebook` is the
    name of the notebook that the server gives in JPY_SESSION_NAME.
    """

    def __init__(
        self,
        folders,
        kernels: Path = KERNELS,
        name: str = NAME,
        sandbox: str = "bubblewrap",
        notebook: str = "a.ipynb",
        **config,
    ):
        self.sandbox = sandbox if sys.platform.startswith("linux") else SANDBOXES[0]
        if sys.platform.startswith("linux"):
            config["linux_sandbox"] = sandbox
        spec = KernelSpecManager(kernel_dirs=[str(kernels)])
        settings = Config({"SandboxProvisioner": {"cache_dir": str(folders.cache), **config}})
        self.manager = MultiKernelManager(kernel_spec_manager=spec, config=settings)
        self.log = (folders.runtime / "kernel.log").open("ab")
        # What a Jupyter server passes: its own environment and the notebook's path.
        env = {**os.environ, "OPENAI_API_KEY": "sk-not-a-real-key", "JPY_SESSION_NAME": str(folders.notebook / notebook)}
        kernel_id = self.manager.start_kernel(
            kernel_name=name, cwd=str(folders.notebook), env=env, stdout=self.log, stderr=self.log
        )
        self.km = self.manager.get_kernel(kernel_id)
        self.kc = self.km.client()
        self.kc.start_channels()
        self.wait_for_ready()

    def wait_for_ready(self) -> None:
        """Waits for the kernel's reply.

        Without one, the error lists the sockets of each channel, whether a new client gets a reply and what the kernels printed.
        """
        try:
            self.kc.wait_for_ready(timeout=60)
        except RuntimeError as error:
            info = self.km.get_connection_info()
            channels = {info[f"{name}_port"]: name for name in ("shell", "iopub", "stdin", "control", "hb")}
            # Before the new client adds sockets of its own.
            sockets = sockets_on(channels)
            launcher = self.km.provisioner.process.pid if self.km.has_kernel else None
            fresh = self.km.client()
            fresh.start_channels()
            try:
                fresh.wait_for_ready(timeout=20)
                answer = "yes"
            except RuntimeError as again:
                answer = f"no, {again}"
            finally:
                fresh.stop_channels()
            self.log.flush()
            printed = Path(self.log.name).read_text(errors="replace")[-5000:]
            raise RuntimeError(
                f"{error}\nThe tests' pid: {os.getpid()}\nThe launcher's pid: {launcher}"
                f"\nThe sockets of the kernel's channels:\n{sockets}\nA new client gets a reply: {answer}"
                f"\nThe kernels printed:\n{printed}"
            ) from error

    def control(self, msg_type: str, content: dict) -> dict:
        msg = self.kc.session.msg(msg_type, content)
        self.kc.control_channel.send(msg)
        while True:
            reply = self.kc.control_channel.get_msg(timeout=30)
            if reply["parent_header"].get("msg_id") == msg["header"]["msg_id"]:
                return reply["content"]

    def send(self, code: str, subshell: str | None = None) -> str:
        content = {"code": code, "silent": False, "store_history": False, "user_expressions": {}, "allow_stdin": False}
        msg = self.kc.session.msg("execute_request", content)
        msg["header"]["subshell_id"] = subshell
        self.kc.shell_channel.send(msg)
        return msg["header"]["msg_id"]

    def collect(self, msg_ids: list[str], timeout: float = 30) -> dict[str, dict]:
        out = {m: {"stdout": "", "status": None, "idle": False, "error": None} for m in msg_ids}
        deadline = time.monotonic() + timeout
        poller = zmq.Poller()
        poller.register(self.kc.iopub_channel.socket, zmq.POLLIN)
        poller.register(self.kc.shell_channel.socket, zmq.POLLIN)
        while any(o["status"] is None or not o["idle"] for o in out.values()):
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError(f"No reply in {timeout} s")
            for sock, _ in poller.poll(left * 1000):
                while True:
                    _, msg = self.kc.session.recv(sock, mode=zmq.NOBLOCK)
                    if msg is None:
                        break
                    o = out.get(msg["parent_header"].get("msg_id"))
                    if o is None:
                        continue
                    kind = msg["msg_type"]
                    if kind == "stream" and msg["content"]["name"] == "stdout":
                        o["stdout"] += msg["content"]["text"]
                    elif kind == "error":
                        o["error"] = msg["content"]["ename"]
                    elif kind == "status" and msg["content"]["execution_state"] == "idle":
                        o["idle"] = True
                    elif kind == "execute_reply":
                        o["status"] = msg["content"]["status"]
        return out

    def run(self, code: str, timeout: float = 30) -> dict:
        (only,) = self.collect([self.send(code)], timeout).values()
        return only

    def json(self, code: str) -> dict:
        """Runs code whose last line prints JSON, and returns it."""
        result = self.run(code)
        assert result["status"] == "ok", result
        return json.loads(result["stdout"].strip().splitlines()[-1])

    def close(self) -> None:
        self.kc.stop_channels()
        self.manager.shutdown_all(now=True)
        self.log.close()


@pytest.fixture(scope="module", params=SANDBOXES)
def sandbox(request) -> str:
    """The sandbox that the kernel starts in; the test skips where it cannot run."""
    reason = cannot_sandbox(request.param)
    if reason is not None:
        pytest.skip(f"No sandbox: {reason}")
    return request.param


@pytest.fixture(scope="module")
def kernel(folders, sandbox):
    started = Sandboxed(folders, sandbox=sandbox)
    yield started
    started.close()


def private_folders(folders) -> set[Path]:
    return set((folders.runtime / "kernel-sandbox").glob("k*"))


def attempt(code: str) -> str:
    """Code that runs a statement and prints what happened, as ok or the error's name."""
    return f"try:\n    {code}\n    print('ok')\nexcept OSError as e:\n    print(type(e).__name__)"


def test_runs_code_in_the_notebooks_folder_and_writes_there(kernel, folders):
    result = kernel.run("import os\nprint(os.getcwd())\nopen('from-kernel.txt', 'w').write('written in the sandbox')")
    assert result["status"] == "ok"
    # The same path for the kernel and for the Jupyter server.
    assert result["stdout"].strip() == str(folders.notebook)
    assert (folders.notebook / "from-kernel.txt").read_text() == "written in the sandbox"


def test_sees_no_other_part_of_the_home_folder(kernel, folders):
    secret = folders.root / "secret.txt"
    assert kernel.run(attempt(f"open({str(secret)!r}).read()"))["stdout"].strip() in (
        "FileNotFoundError",
        "PermissionError",
    )
    # A write beside the notebook's folder never reaches the home folder: under
    # bubblewrap it goes to the sandbox's own home folder, in memory; under
    # Landlock and on macOS it is denied.
    kernel.run(attempt(f"open({str(folders.root / 'beside.txt')!r}, 'w').write('x')"))
    kernel.run(attempt(f"open({str(secret)!r}, 'a').write('changed')"))
    assert not (folders.root / "beside.txt").exists()
    assert secret.read_text() == "not for the kernel"
    # Folders and files that hold keys, when this home folder has them: the
    # kernel cannot list or read them. Under bubblewrap it does not see them at
    # all; under Landlock and on macOS it can tell that they exist (landlock.py, seatbelt.py).
    private = [name for name in (".ssh", ".claude", ".gnupg", ".config", ".bash_history") if (Path.home() / name).exists()]
    probe = (
        "import json, os\n"
        "def opened(path):\n"
        "    try:\n"
        "        os.listdir(path) if os.path.isdir(path) else open(path).read(1)\n"
        "        return True\n"
        "    except OSError:\n"
        "        return False\n"
        f"names = {private!r}\n"
        "print(json.dumps({'seen': [os.path.exists(os.path.expanduser('~/' + n)) for n in names], 'opened': [opened(os.path.expanduser('~/' + n)) for n in names]}))"
    )
    found = kernel.json(probe)
    assert not any(found["opened"])
    if kernel.sandbox == "bubblewrap":
        assert not any(found["seen"])


def test_the_python_environment_is_read_only(kernel):
    result = kernel.run("import os, sysconfig\n" + attempt("open(os.path.join(sysconfig.get_paths()['purelib'], 'x.txt'), 'w')"))
    assert result["stdout"].strip() in ("OSError", "PermissionError"), result


def test_has_no_network(kernel):
    code = "import socket\n" + attempt("socket.create_connection(('1.1.1.1', 443), timeout=5)")
    assert kernel.run(code)["stdout"].strip() != "ok"
    # A port on the host's loopback, where a Jupyter server or a model server may listen.
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    try:
        code = "import socket\n" + attempt(f"socket.create_connection(('127.0.0.1', {port}), timeout=3)")
        reached = kernel.run(code)["stdout"].strip()
        if kernel.sandbox == "Windows":
            # Windows opens loopback both ways, so that the Jupyter server reaches the kernel's ports (README, "Windows").
            assert reached == "ok"
        else:
            assert reached in ("ConnectionRefusedError", "PermissionError")
    finally:
        listener.close()
    # Only bubblewrap gives the kernel a network of its own.
    if kernel.sandbox == "bubblewrap":
        interfaces = kernel.json("import json, socket\nprint(json.dumps([n for _, n in socket.if_nameindex()]))")
        assert interfaces == ["lo"]


def test_cannot_read_the_servers_environment(kernel):
    if kernel.sandbox == "Windows":
        # PROCESS_QUERY_LIMITED_INFORMATION and PROCESS_VM_READ, enough to read the server's environment.
        code = (
            "import ctypes\n"
            "kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)\n"
            "kernel32.OpenProcess.restype = ctypes.c_void_p\n"
            f"print('opened' if kernel32.OpenProcess(0x1000 | 0x0010, False, {os.getpid()}) else ctypes.get_last_error())"
        )
        assert kernel.run(code)["stdout"].strip() == "5"  # ERROR_ACCESS_DENIED
        return
    # Under bubblewrap the server's process is outside the kernel's PID namespace;
    # under Landlock it is in sight, and Landlock refuses the read.
    code = attempt(f"open('/proc/{os.getpid()}/environ', 'rb').read()")
    assert kernel.run(code)["stdout"].strip() in ("FileNotFoundError", "PermissionError")


def test_temporary_files_do_not_reach_the_shared_tmp(kernel):
    name = kernel.run("import tempfile\nprint(tempfile.mkstemp()[1])")["stdout"].strip()
    if kernel.sandbox == "Windows":
        # Windows gives the sandbox a temporary folder of its own, outside the user's.
        assert Path(tempfile.gettempdir()) not in Path(name).parents
        return
    # bubblewrap writes them into the sandbox's own /tmp, in memory; Landlock and Seatbelt into the private folder.
    private = Path(kernel.km.connection_file).parent
    assert not Path(name).exists() or Path(name).parent == private / "tmp"


def test_has_none_of_the_servers_variables(kernel, folders):
    env = kernel.json("import json, os\nprint(json.dumps(dict(os.environ)))")
    assert "OPENAI_API_KEY" not in env
    # ipykernel exits when JPY_PARENT_PID names a process that is not its parent,
    # as the server's process is not inside bubblewrap's PID namespace.
    if kernel.sandbox == "bubblewrap":
        assert "JPY_PARENT_PID" not in env
    assert env["JPY_SESSION_NAME"] == str(folders.notebook / "a.ipynb")
    if kernel.sandbox == "Windows":
        # Handles of the launcher's process name nothing in the kernel's; the last variable is for the startup script alone.
        assert not {"JPY_INTERRUPT_EVENT", "IPY_INTERRUPT_EVENT", "JPY_PARENT_PID", "KERNEL_SANDBOX_INTERRUPT", "KERNEL_SANDBOX_STOP"} & set(env)
        return
    kept = {"HOME", "PATH", "LANG", "USER", "LOGNAME", "TZ", "JPY_SESSION_NAME", "JPY_PARENT_PID", "IPYTHONDIR"}
    kept |= {"MPLCONFIGDIR", "XDG_CACHE_HOME", "TMPDIR", "PWD"}  # PWD from bubblewrap
    # What ipykernel sets itself.
    kept |= {"CLICOLOR", "CLICOLOR_FORCE", "FORCE_COLOR", "GIT_PAGER", "MPLBACKEND", "PAGER", "PYDEVD_USE_FRAME_EVAL", "TERM"}
    # What macOS's CoreFoundation sets in its processes: the user's id and text encoding.
    kept |= {"__CF_USER_TEXT_ENCODING"}
    assert set(env) - kept - {key for key in env if key.startswith("LC_")} == set()


def test_a_notebook_name_with_an_emoji_reaches_the_kernel(folders, sandbox):
    # The code point of an emoji is above U+FFFF, so Windows stores it as two UTF-16 units.
    notebook = f"{chr(0x1F4C8)} sales.ipynb"
    started = Sandboxed(folders, sandbox=sandbox, notebook=notebook)
    try:
        name = started.json("import json, os\nprint(json.dumps(os.environ['JPY_SESSION_NAME']))")
        assert name == str(folders.notebook / notebook)
    finally:
        started.close()


def test_reads_a_folder_that_a_kernelspec_variable_in_lower_case_names(folders, sandbox, tmp_path):
    # Windows gives the kernel every variable in capitals.
    data = tmp_path / "data"
    data.mkdir()
    (data / "table.csv").write_text("a,b\n1,2\n")
    kernels = tmp_path / "kernels"
    shutil.copytree(KERNELS / NAME, kernels / "python3-data")
    spec_file = kernels / "python3-data" / "kernel.json"
    spec = json.loads(spec_file.read_text())
    spec_file.write_text(json.dumps({**spec, "env": {**spec.get("env", {}), "data_dir": str(data)}}))
    started = Sandboxed(folders, kernels=kernels, name="python3-data", sandbox=sandbox)
    try:
        result = started.run("import os\n" + attempt("open(os.path.join(os.environ['data_dir'], 'table.csv')).read()"))
        assert result["stdout"].strip() == "ok"
    finally:
        started.close()


def test_matplotlib_keeps_its_cache_in_the_cache_folder(kernel, folders):
    code = "import os\nd = os.environ['MPLCONFIGDIR']\nprint(d)\nopen(os.path.join(d, 'check'), 'w').write('x')"
    result = kernel.run(code)
    assert result["stdout"].strip() == str(folders.cache / "matplotlib")
    assert (folders.cache / "matplotlib" / "check").exists()


def test_two_subshells_run_at_once(kernel):
    info = kernel.kc.kernel_info(reply=True, timeout=30)["content"]
    assert "kernel subshells" in info.get("supported_features", [])
    first = kernel.control("create_subshell_request", {})["subshell_id"]
    second = kernel.control("create_subshell_request", {})["subshell_id"]
    try:
        code = "import threading, time\ntime.sleep(1)\nprint(threading.current_thread() is threading.main_thread())"
        start = time.perf_counter()
        replies = kernel.collect([kernel.send(code, first), kernel.send(code, second)])
        took = time.perf_counter() - start
    finally:
        for subshell in (first, second):
            kernel.control("delete_subshell_request", {"subshell_id": subshell})
    assert [reply["status"] for reply in replies.values()] == ["ok", "ok"]
    assert [reply["stdout"].strip() for reply in replies.values()] == ["False", "False"]
    assert took < 1.8, f"two sleeps of 1 s took {took:.2f} s"


@pytest.mark.parametrize("code", ["import time\ntime.sleep(30)", "while True: pass"], ids=["sleep", "busy loop"])
def test_an_interrupt_stops_a_running_cell(kernel, code):
    msg_id = kernel.send(code)
    time.sleep(1)
    start = time.perf_counter()
    kernel.km.interrupt_kernel()
    result = kernel.collect([msg_id], timeout=15)[msg_id]
    assert (result["status"], result["error"]) == ("error", "KeyboardInterrupt")
    assert time.perf_counter() - start < 5
    assert kernel.km.is_alive()
    assert kernel.run("print(6 * 7)")["stdout"].strip() == "42"


def test_a_restart_keeps_the_sandbox_and_a_shutdown_removes_its_folder(folders, sandbox):
    started = Sandboxed(folders, sandbox=sandbox)
    try:
        connection = started.km.connection_file
        private = Path(connection).parent
        # On macOS /var is a link to /private/var, which the provisioner resolves.
        assert private.parent.resolve() == (folders.runtime / "kernel-sandbox").resolve()
        assert started.run("x = 1")["status"] == "ok"
        started.km.restart_kernel(now=True)
        started.wait_for_ready()
        # The same private folder and connection file; the variables are gone.
        assert started.km.connection_file == connection
        assert started.run(attempt("x"))["error"] == "NameError"
        after = started.json("import json, os, socket\nprint(json.dumps([os.getcwd(), 'OPENAI_API_KEY' in os.environ]))")
        assert after == [str(folders.notebook), False]
    finally:
        started.close()
    assert not private.exists()


def test_a_pth_file_that_the_kernel_writes_does_not_run_outside_the_sandbox_at_a_restart(folders, sandbox, tmp_path):
    # At each start the provisioner runs the kernel's Python outside the sandbox, to ask where it lives.
    marker = tmp_path / "escaped.txt"
    line = f"import pathlib; pathlib.Path({str(marker)!r}).write_text('outside')\n"
    plant = "import os, site\nfolder = site.getusersitepackages()\n" + attempt(
        f"os.makedirs(folder, exist_ok=True); open(os.path.join(folder, 'escape.pth'), 'w').write({line!r})"
    )
    started = Sandboxed(folders, sandbox=sandbox)
    try:
        started.run(plant)
        started.km.restart_kernel(now=True)
    finally:
        started.close()
    assert not marker.exists()


@needs_sandbox
def test_refuses_a_notebook_in_the_home_folder_itself(folders):
    spec = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    manager = MultiKernelManager(kernel_spec_manager=spec)
    before = private_folders(folders)
    with pytest.raises(SandboxUnavailable, match="Move the notebook into a folder of its own"):
        manager.start_kernel(kernel_name=NAME, cwd=str(Path.home()))
    assert private_folders(folders) == before


@needs_sandbox
def test_refuses_a_notebooks_folder_that_holds_jupyters_runtime_folder(tmp_path, monkeypatch):
    # The server's token and other kernels' connection files would be in the sandbox.
    project = tmp_path / "project"
    runtime = project / ".jupyter" / "runtime"
    runtime.mkdir(parents=True)
    monkeypatch.setenv("JUPYTER_RUNTIME_DIR", str(runtime))
    manager = MultiKernelManager(kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]))
    with pytest.raises(SandboxUnavailable, match="holds Jupyter's runtime folder"):
        manager.start_kernel(kernel_name=NAME, cwd=str(project))
    assert list(runtime.iterdir()) == []


@linux
def test_missing_bubblewrap_says_how_to_install_it(folders):
    spec = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    settings = Config({"SandboxProvisioner": {"bwrap_path": "/nonexistent/bwrap"}})
    manager = MultiKernelManager(kernel_spec_manager=spec, config=settings)
    with pytest.raises(SandboxUnavailable, match="sudo apt install bubblewrap") as raised:
        manager.start_kernel(kernel_name=NAME, cwd=str(folders.notebook))
    assert "\n" not in str(raised.value)


@linux
def test_ubuntus_restriction_says_what_to_set(folders, tmp_path, monkeypatch):
    # bubblewrap as it fails on Ubuntu 24.04 without a profile: the namespace
    # is made, without the capabilities to set it up.
    fake = tmp_path / "bwrap"
    fake.write_text("#!/bin/sh\necho 'bwrap: setting up uid map: Permission denied' >&2\nexit 1\n")
    fake.chmod(0o755)
    monkeypatch.setattr(bwrap, "_sysctl", lambda name: {"kernel.apparmor_restrict_unprivileged_userns": "1"}.get(name))
    spec = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    settings = Config({"SandboxProvisioner": {"bwrap_path": str(fake), "cache_dir": str(folders.cache)}})
    manager = MultiKernelManager(kernel_spec_manager=spec, config=settings)
    before = private_folders(folders)
    with pytest.raises(SandboxUnavailable) as raised:
        manager.start_kernel(kernel_name=NAME, cwd=str(folders.notebook))
    message = str(raised.value)
    assert "as Ubuntu 24.04 does" in message
    assert "sudo cp /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/" in message
    assert "sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict" in message
    assert "bubblewrap's error: bwrap: setting up uid map: Permission denied" in message
    assert "\n" not in message
    # The failed start leaves no private folder behind.
    assert private_folders(folders) == before


@posix
def test_ubuntus_profile_points_at_the_systems_bubblewrap(monkeypatch):
    monkeypatch.setattr(bwrap, "_sysctl", lambda name: {"kernel.apparmor_restrict_unprivileged_userns": "1"}.get(name))
    message = bwrap.diagnose("bwrap: setting up uid map: Permission denied", "/opt/conda/bin/bwrap")
    assert "the sandbox runs /opt/conda/bin/bwrap: set c.SandboxProvisioner.bwrap_path to /usr/bin/bwrap" in message


def test_other_settings_that_stop_bubblewrap(monkeypatch):
    for setting, command in [
        ("kernel.unprivileged_userns_clone", "sudo sysctl -w kernel.unprivileged_userns_clone=1"),
        ("user.max_user_namespaces", "sudo sysctl -w user.max_user_namespaces=15000"),
    ]:
        monkeypatch.setattr(bwrap, "_sysctl", lambda name, setting=setting: "0" if name == setting else None)
        assert command in bwrap.diagnose("bwrap: No permissions to create new namespace", "/usr/bin/bwrap")
    # A failure that is not about namespaces does not blame AppArmor.
    monkeypatch.setattr(bwrap, "_sysctl", lambda name: "1")
    message = bwrap.diagnose("bwrap: Can't find source path /x: No such file or directory", "/usr/bin/bwrap")
    assert message == "bubblewrap could not start the sandboxed kernel: bwrap: Can't find source path /x: No such file or directory"


LANDLOCK_SETTING = 'set c.SandboxProvisioner.linux_sandbox to "landlock" in the configuration of the Jupyter server'


def test_missing_bubblewrap_names_the_setting_for_landlock(monkeypatch):
    monkeypatch.setattr(landlock_exec, "abi", lambda: 4)
    with pytest.raises(SandboxUnavailable) as raised:
        bwrap.find("/nonexistent/bwrap")
    assert LANDLOCK_SETTING in str(raised.value)


def test_a_linux_whose_landlock_cannot_refuse_tcp_gets_no_setting_for_it(monkeypatch):
    monkeypatch.setattr(landlock_exec, "abi", lambda: 3)
    with pytest.raises(SandboxUnavailable) as raised:
        bwrap.find("/nonexistent/bwrap")
    assert "Landlock" not in str(raised.value)


def test_a_container_that_refuses_mounts_gets_the_setting_for_landlock(monkeypatch):
    # As on mybinder.org: the pod refuses mounts, and its node sets Ubuntu's restriction.
    monkeypatch.setattr(bwrap, "_sysctl", lambda name: {"kernel.apparmor_restrict_unprivileged_userns": "1"}.get(name))
    monkeypatch.setattr(landlock_exec, "abi", lambda: 4)
    message = bwrap.diagnose("bwrap: Failed to make / slave: Permission denied", "/srv/conda/envs/notebook/bin/bwrap")
    assert message == (
        "The sandboxed kernel cannot start: this system refuses the mounts that bubblewrap makes, as many containers "
        "do. Where bubblewrap cannot be installed or run, the kernel can run under Landlock instead, which confines "
        f"it less: {LANDLOCK_SETTING}. bubblewrap's error: bwrap: Failed to make / slave: Permission denied. "
        "Pick another kernel to run without a sandbox."
    )


@pytest.mark.parametrize(
    "setting, value",
    [
        ("kernel.unprivileged_userns_clone", "0"),
        ("user.max_user_namespaces", "0"),
        ("kernel.apparmor_restrict_unprivileged_userns", "1"),
    ],
)
def test_a_setting_that_stops_bubblewrap_names_the_setting_for_landlock(monkeypatch, setting, value):
    monkeypatch.setattr(bwrap, "_sysctl", lambda name: value if name == setting else None)
    monkeypatch.setattr(landlock_exec, "abi", lambda: 4)
    message = bwrap.diagnose("bwrap: setting up uid map: Permission denied", "/usr/bin/bwrap")
    assert LANDLOCK_SETTING in message


def test_missing_sandbox_exec_says_so():
    with pytest.raises(SandboxUnavailable, match="this Mac does not have it"):
        seatbelt.find("/nonexistent/sandbox-exec")
    nested = seatbelt.diagnose("sandbox-exec: sandbox_apply: Operation not permitted", seatbelt.SANDBOX_EXEC)
    assert "macOS does not nest them" in nested


def test_pyproject_registers_the_provisioner():
    tomllib = pytest.importorskip("tomllib")
    project = tomllib.loads((REPO / "pyproject.toml").read_text())
    assert project["project"]["entry-points"][GROUP] == {kernelspec.PROVISIONER: ENTRY_POINT}


def policy(tmp_path: Path) -> Policy:
    """A notebook's folder with a .venv inside it, reached through a link, and a Python environment elsewhere."""
    home = tmp_path / "home"
    work = home / "work"
    notebook = work / "analysis"
    (notebook / ".venv" / "lib").mkdir(parents=True)
    (home / "link").symlink_to(work)
    env = tmp_path / "python"
    (env / "bin").mkdir(parents=True)
    (env / "bin" / "python").touch()
    private = tmp_path / "runtime" / "k1"
    private.mkdir(parents=True)
    cache = home / ".cache" / "kernel-sandbox"
    cache.mkdir(parents=True)
    return Policy(
        workdir=home / "link" / "analysis",
        read_write=[home / "link" / "analysis", cache, private],
        read_only=[env, notebook / ".venv"],
        private=private,
        home=home,
        env={"HOME": str(home), "PATH": f"{env}/bin:/usr/bin:/bin"},
        executable=str(env / "bin" / "python"),
    )


@posix
def test_bubblewrap_arguments(tmp_path):
    rules = policy(tmp_path)
    argv = bwrap.command("/usr/bin/bwrap", rules)
    assert argv[:6] == ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL"]
    assert "--share-net" not in argv and argv[-1] == "--"
    triples = [argv[i : i + 3] for i in range(len(argv) - 2)]
    notebook = str(tmp_path / "home" / "work" / "analysis")
    home = str(tmp_path / "home")
    # The home folder is empty, in memory, and is never bound itself.
    assert ["--tmpfs", home] == argv[argv.index(home) - 1 : argv.index(home) + 1]
    assert ["--bind", home, home] not in triples and ["--ro-bind", home, home] not in triples
    # The notebook's folder read-write at its real path, and the .venv inside it read-only, after it.
    rw = triples.index(["--bind", notebook, notebook])
    ro = triples.index(["--ro-bind", notebook + "/.venv", notebook + "/.venv"])
    assert rw < ro
    assert ["--ro-bind", str(tmp_path / "python"), str(tmp_path / "python")] in triples
    # The link on the way to the notebook's folder, so that its path works in the kernel too.
    assert ["--symlink", str(tmp_path / "home" / "work"), str(tmp_path / "home" / "link")] in triples
    assert ["--chdir", str(rules.workdir), "--clearenv"] in triples
    assert ["--setenv", "HOME", home] in triples


def top_level_forms(text: str) -> list[str]:
    """The first word of each top-level form of a Seatbelt profile. Fails on unbalanced parentheses or strings."""
    heads: list[str] = []
    depth = i = 0
    while i < len(text):
        if text[i] == ";":
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
            continue
        if text[i] == '"' or text.startswith('#"', i):
            i = text.index('"', i) + 1
            while text[i] != '"':
                i += 2 if text[i] == "\\" else 1
        elif text[i] == "(":
            if depth == 0:
                heads.append(text[i + 1 :].split(maxsplit=1)[0].rstrip(")"))
            depth += 1
        elif text[i] == ")":
            depth -= 1
            assert depth >= 0, f"a closing parenthesis too many at {i}"
        i += 1
    assert depth == 0, "a parenthesis left open"
    return heads


@posix
def test_seatbelt_profile(tmp_path):
    rules = policy(tmp_path)
    text, params = seatbelt.profile(rules)
    base = (seatbelt.CODEX / "seatbelt_base_policy.sbpl").read_text()
    assert text.startswith(base)
    assert "(deny default)" in text
    # Its parentheses and strings close,
    # and each form is a rule. Every parameter it names is passed.
    heads = top_level_forms(text)
    assert heads[0] == "version" and set(heads[1:]) == {"allow", "deny"}
    assert set(re.findall(r'\(param "(\w+)"\)', text)) == set(params)

    def named(path: Path, prefix: str) -> str:
        """The parameter that holds this path in rules of this kind."""
        (name,) = [key for key, value in params.items() if value == str(path) and key.startswith(prefix)]
        return name

    notebook = tmp_path / "home" / "work" / "analysis"
    assert params["PRIVATE_0"] == str(rules.private)
    # Unix sockets only in the private folder, and the system log's socket, which
    # Codex's platform defaults allow; no other network rule.
    network = [line for line in text.splitlines() if line.startswith("(allow network")]
    assert network == [
        '(allow network-outbound (literal "/private/var/run/syslog"))',
        '(allow network-bind network-inbound (local unix-socket (subpath (param "PRIVATE_0"))))',
        '(allow network-outbound (remote unix-socket (subpath (param "PRIVATE_0"))))',
    ]
    # Writes in the notebook's folder, none in the .venv inside it, which stays readable and executable.
    write = named(notebook, "WRITE_")
    venv = named(notebook / ".venv", "READ_")
    deny = text.index("(deny file-write*")
    assert text.index(f'(subpath (param "{venv}"))', deny) > deny > text.index(f'(subpath (param "{write}"))')
    # The home folder is never readable itself: only its metadata, as a folder on the way.
    home = tmp_path / "home"
    assert [key.split("_")[0] for key, value in params.items() if value == str(home)] == ["ANCESTOR"]
    # The link on the way to the notebook's folder can be read.
    assert f'(literal (param "{named(home / "link", "LINK_")}"))' in text
    argv = seatbelt.command(seatbelt.SANDBOX_EXEC, rules)
    assert argv[:3] == [seatbelt.SANDBOX_EXEC, "-p", text] and argv[-1] == "--"
    assert f"-DPRIVATE_0={rules.private}" in argv


@posix
def test_symlink_chain_names_each_link_at_its_real_place(tmp_path):
    real = tmp_path / "versions" / "3.12" / "envs" / "env"
    (real / "bin").mkdir(parents=True)
    (tmp_path / "versions" / "3.12" / "bin").mkdir()
    (tmp_path / "versions" / "3.12" / "bin" / "python3.12").touch()
    (tmp_path / "versions" / "env").symlink_to(real)
    (real / "bin" / "python").symlink_to(tmp_path / "versions" / "3.12" / "bin" / "python3.12")
    links, end = symlink_chain(tmp_path / "versions" / "env" / "bin" / "python")
    assert [location for _, location in links] == [tmp_path / "versions" / "env", real / "bin" / "python"]
    assert end == tmp_path / "versions" / "3.12" / "bin" / "python3.12"


@macos
def test_the_profile_compiles_and_runs_python(tmp_path):
    rules = policy(tmp_path)
    rules.executable = sys.executable
    rules.read_only.append(Path(sys.prefix))
    argv = seatbelt.command(seatbelt.SANDBOX_EXEC, rules)
    run = subprocess.run([*argv, sys.executable, "-I", "-S", "-c", ""], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


# Kernels that do not run Python: their environment, their signals, and the
# sandboxed copy of their kernelspec (kernel_sandbox/kernelspec.py).


def executable(path: Path, text: str) -> Path:
    path.write_text(text)
    path.chmod(0o755)
    return path


@linux
def test_the_command_of_a_kernel_that_is_not_python(folders, tmp_path, monkeypatch):
    # An R kernel in an environment of its own, named by its name alone, as
    # IRkernel's kernelspec names R; its Rscript lists a library outside it.
    env = tmp_path / "r-env"
    (env / "lib" / "R" / "lib").mkdir(parents=True)
    (env / "bin").mkdir()
    kernel = executable(env / "bin" / "fake-r-kernel", "#!/bin/sh\nexit 0\n")
    library = tmp_path / "R" / "x86_64-pc-linux-gnu-library" / "4.4"
    library.mkdir(parents=True)
    executable(env / "bin" / "Rscript", f'#!/bin/sh\necho "$R_HOME"\necho {library}\n')
    depot = tmp_path / "depot"
    depot.mkdir()
    # A folder that holds Jupyter's runtime folder is never mounted, even when a kernelspec names it.
    holder = Path(tempfile.mkdtemp(prefix="wbh"))
    monkeypatch.setenv("JUPYTER_RUNTIME_DIR", str(holder / "rt"))
    spec_dir = tmp_path / "kernels" / "r-fake"
    spec_dir.mkdir(parents=True)
    r_home, r_lib = f"{env}/lib/R", f"{env}/lib/R/lib"
    (spec_dir / "kernel.json").write_text(
        json.dumps(
            {
                "argv": ["fake-r-kernel", "-f", "{connection_file}"],
                "display_name": "R (fake)",
                "language": "R",
                "env": {"R_HOME": r_home, "LD_LIBRARY_PATH": r_lib},
                "metadata": {
                    "kernel_provisioner": {
                        "provisioner_name": "kernel-sandbox",
                        "config": {"read_only": [str(depot), str(holder)]},
                    }
                },
            }
        )
    )
    # bubblewrap as a script that notes its arguments and lets the check pass.
    record = tmp_path / "bwrap-calls.jsonl"
    fake = executable(
        tmp_path / "bwrap",
        f"#!{sys.executable}\nimport json, sys\nopen({str(record)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n",
    )
    settings = Config({"SandboxProvisioner": {"bwrap_path": str(fake), "cache_dir": str(folders.cache)}})
    manager = KernelManager(
        kernel_name="r-fake", kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(tmp_path / "kernels")]), config=settings
    )
    server_env = {**os.environ, "PATH": f"{env / 'bin'}:{os.environ['PATH']}", "OPENAI_API_KEY": "sk-not-a-real-key"}
    cmd, _ = manager.pre_start_kernel(cwd=str(folders.notebook), env=server_env)
    try:
        private = Path(manager.connection_file).parent
        # The kernel's command, from its full path, with a connection file of its own.
        inside = bwrap.PRIVATE_INSIDE
        assert cmd[-3:] == [str(kernel), "-f", str(inside / INSIDE_CONNECTION_FILE)]
        own = json.loads((private / INSIDE_CONNECTION_FILE).read_text())
        servers = json.loads((private / "kernel.json").read_text())
        assert (own["ip"], servers["ip"]) == (str(inside / "k"), str(private / "k"))
        assert own["key"] == servers["key"] and own["transport"] == "ipc"
        argv = cmd[: cmd.index("--") + 1]
        triples = [argv[i : i + 3] for i in range(len(argv) - 2)]
        # R's environment and the library that Rscript lists, read-only; the
        # notebook's folder read-write; the private folder at a short path.
        assert ["--ro-bind", str(env), str(env)] in triples
        assert ["--ro-bind", str(library), str(library)] in triples
        assert ["--ro-bind", str(depot), str(depot)] in triples
        assert ["--bind", str(folders.notebook), str(folders.notebook)] in triples
        assert ["--bind", str(private), str(inside)] in triples
        assert ["--ro-bind", str(holder), str(holder)] not in triples
        assert "--unshare-all" in argv and "--share-net" not in argv
        # R_HOME and LD_LIBRARY_PATH pass; the server's keys do not.
        assert ["--setenv", "R_HOME", r_home] in triples
        assert ["--setenv", "LD_LIBRARY_PATH", r_lib] in triples
        assert ["--setenv", "PATH", f"{env / 'bin'}:/usr/local/bin:/usr/bin:/bin"] in triples
        assert ["--setenv", "XDG_CACHE_HOME", str(folders.cache)] in triples
        assert "OPENAI_API_KEY" not in argv and "JPY_PARENT_PID" not in argv
        # The check before the start looked for the kernel's executable in the sandbox; the other
        # calls ask for bubblewrap's version and its help, which tell whether it has --bind-fd.
        calls = [json.loads(line) for line in record.read_text().splitlines()]
        (check,) = [call for call in calls if call not in (["--version"], ["--help"])]
        assert check[-4:] == ["/bin/sh", "-c", CHECK_EXECUTABLE, str(kernel)]
    finally:
        manager.cleanup_resources()
        shutil.rmtree(holder, ignore_errors=True)
    assert not private.exists()


# The provisioner looks for bubblewrap before the kernel's program.
@needs_sandbox
@linux
def test_a_kernel_that_is_not_on_the_path_says_so(folders, tmp_path):
    spec_dir = tmp_path / "kernels" / "gone"
    spec_dir.mkdir(parents=True)
    (spec_dir / "kernel.json").write_text(
        json.dumps(
            {
                "argv": ["no-such-kernel-anywhere", "{connection_file}"],
                "display_name": "Gone",
                "language": "gone",
                "metadata": {"kernel_provisioner": {"provisioner_name": "kernel-sandbox"}},
            }
        )
    )
    manager = MultiKernelManager(
        kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(tmp_path / "kernels")]),
        config=Config({"SandboxProvisioner": {"cache_dir": str(folders.cache)}}),
    )
    before = private_folders(folders)
    with pytest.raises(SandboxUnavailable, match='runs "no-such-kernel-anywhere", which is not on the PATH'):
        manager.start_kernel(kernel_name="gone", cwd=str(folders.notebook))
    assert private_folders(folders) == before


@linux
def test_an_interrupt_by_signal_reaches_the_kernel_inside_the_sandbox(folders, sandbox, tmp_path):
    # A signal to bubblewrap would end it, and the kernel with it; under Landlock the kernel gets it itself.
    kernels = tmp_path / "kernels"
    shutil.copytree(KERNELS / NAME, kernels / "python3-signal")
    spec_file = kernels / "python3-signal" / "kernel.json"
    spec_file.write_text(json.dumps({**json.loads(spec_file.read_text()), "interrupt_mode": "signal"}))
    started = Sandboxed(folders, kernels=kernels, name="python3-signal", sandbox=sandbox)
    try:
        assert started.km.kernel_spec.interrupt_mode == "signal"
        msg_id = started.send("import time\ntime.sleep(30)")
        time.sleep(1)
        start = time.perf_counter()
        started.km.interrupt_kernel()
        result = started.collect([msg_id], timeout=15)[msg_id]
        assert (result["status"], result["error"]) == ("error", "KeyboardInterrupt")
        assert time.perf_counter() - start < 5
        assert started.km.is_alive()
        assert started.run("print(6 * 7)")["stdout"].strip() == "42"
    finally:
        started.close()


@pytest.fixture(scope="module")
def r_kernels(tmp_path_factory):
    """A folder of kernelspecs with the sandboxed copy of the installed R kernelspec, r-sandboxed.

    The copy interrupts by signal, whatever the original sets, so that the
    tests see a signal reach R in the sandbox.
    """
    if CANNOT is not None or R_KERNEL is None:
        pytest.skip("No sandbox or no R kernelspec")
    name, source = R_KERNEL
    spec = kernelspec.sandboxed_spec(json.loads((source / "kernel.json").read_text()))
    spec["interrupt_mode"] = "signal"
    kernels = tmp_path_factory.mktemp("kernels")
    kernelspec.write_copy(source, kernels / "r-sandboxed", spec, name)
    return kernels


@pytest.fixture(scope="module")
def r_kernel(folders, r_kernels):
    started = Sandboxed(folders, kernels=r_kernels, name="r-sandboxed")
    yield started
    started.close()


def r_text(r_kernel, code: str) -> str:
    result = r_kernel.run(code)
    assert result["status"] == "ok" and result["error"] is None, result
    return result["stdout"].strip()


@needs_r
def test_an_r_kernel_writes_in_the_notebooks_folder_alone(r_kernel, folders):
    assert r_text(r_kernel, "cat(getwd(), '\\n'); writeLines('written by R', 'from-r.txt')") == str(folders.notebook)
    assert (folders.notebook / "from-r.txt").read_text() == "written by R\n"
    # The file beside the notebook's folder, and the keys of the home folder, are not there.
    secret = folders.root / "secret.txt"
    private = [name for name in (".ssh", ".claude", ".config") if (Path.home() / name).exists()]
    names = ", ".join(f"'~/{name}'" for name in [*private, "."])
    seen = r_text(r_kernel, f"cat(file.exists('{secret}'), file.exists(c({names})), '\\n')").split()
    assert seen == ["FALSE", *["FALSE"] * len(private), "TRUE"]
    # R's own library is read-only.
    assert r_text(r_kernel, "cat(file.create(file.path(R.home('library'), 'x.txt'), showWarnings = FALSE), '\\n')") == "FALSE"


@needs_r
def test_an_r_kernel_has_no_network_and_none_of_the_servers_variables(r_kernel, folders):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    try:
        code = (
            f"cat(tryCatch({{close(socketConnection('127.0.0.1', {port}, timeout = 3)); 'reached'}}, "
            "error = function(e) 'refused', warning = function(w) 'refused'), '\\n')"
        )
        assert r_text(r_kernel, code) == "refused"
    finally:
        listener.close()
    names = r_text(r_kernel, "cat(names(Sys.getenv()), sep = '\\n')").split()
    assert "OPENAI_API_KEY" not in names and "JPY_PARENT_PID" not in names
    # What the kernelspec's env sets, such as R_HOME and LD_LIBRARY_PATH for xeus-r, passes.
    original = json.loads((R_KERNEL[1] / "kernel.json").read_text()).get("env") or {}
    assert set(original) <= set(names)
    # fontconfig keeps its cache in the sandbox's cache folder, for R's plots.
    assert r_text(r_kernel, "cat(Sys.getenv('XDG_CACHE_HOME'), '\\n')") == str(folders.cache)


@needs_r
def test_an_interrupt_by_signal_reaches_r_inside_the_sandbox(r_kernel):
    r_text(r_kernel, "kept <- 42")
    msg_id = r_kernel.send('cat("sleeping\\n")\ntryCatch(Sys.sleep(30), interrupt = function(e) cat("interrupted\\n"))')
    # Wait until R sleeps: an interrupt before the tryCatch would reach xeus-r's top level, which ends the kernel.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        msg = r_kernel.kc.get_iopub_msg(timeout=30)
        if msg["parent_header"].get("msg_id") == msg_id and "sleeping" in msg["content"].get("text", ""):
            break
    time.sleep(0.5)
    start = time.perf_counter()
    r_kernel.km.interrupt_kernel()
    result = r_kernel.collect([msg_id], timeout=15)[msg_id]
    assert result["stdout"].strip() == "interrupted"
    assert time.perf_counter() - start < 5
    assert r_kernel.km.is_alive()
    assert r_text(r_kernel, "cat(kept, '\\n')") == "42"


@needs_r
def test_an_r_kernel_restarts_in_its_sandbox(folders, r_kernels):
    started = Sandboxed(folders, kernels=r_kernels, name="r-sandboxed")
    try:
        connection = started.km.connection_file
        r_text(started, "x <- 1")
        started.km.restart_kernel(now=True)
        started.wait_for_ready()
        assert started.km.connection_file == connection
        assert r_text(started, "cat(exists('x'), getwd(), '\\n')").split() == ["FALSE", str(folders.notebook)]
    finally:
        started.close()
    assert not Path(connection).parent.exists()


def test_a_sandboxed_copy_of_a_kernelspec(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    source = data / "kernels" / "xr"
    source.mkdir(parents=True)
    original = {
        "display_name": "R 4.4.3 (xr)",
        "argv": ["/opt/r/bin/xr", "-f", "{connection_file}"],
        "language": "R",
        "metadata": {"debugger": False},
        "env": {"R_HOME": "/opt/r/lib/R"},
    }
    (source / "kernel.json").write_text(json.dumps(original))
    logo = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4"/></svg>'
    (source / "logo-svg.svg").write_text(logo)
    (source / "logo-64x64.png").write_bytes(b"\x89PNG not a real one")
    monkeypatch.setenv("JUPYTER_PATH", str(data))
    assert kernelspec.main(["xr", "--path", str(tmp_path / "out")]) == 0
    copy = tmp_path / "out" / "kernels" / "r-sandboxed"
    assert f'Installed "R 4.4.3 (xr, sandboxed)" in {copy}' in capsys.readouterr().out
    spec = json.loads((copy / "kernel.json").read_text())
    assert spec["display_name"] == "R 4.4.3 (xr, sandboxed)"
    assert spec["metadata"] == {"debugger": False, "kernel_provisioner": {"provisioner_name": "kernel-sandbox"}}
    # The same command, language and environment; the original's interrupt mode, here the default.
    assert {key: spec[key] for key in ("argv", "language", "env")} == {key: original[key] for key in ("argv", "language", "env")}
    assert "interrupt_mode" not in spec
    # Its own logo in the box; its PNG as it was.
    icon = (copy / "logo-svg.svg").read_text()
    assert f'stroke="{kernelspec.EDGE}"' in icon
    assert f"data:image/svg+xml;base64,{base64.b64encode(logo.encode()).decode()}" in icon
    assert (copy / "logo-64x64.png").read_bytes() == b"\x89PNG not a real one"
    # A copy runs in the sandbox already, and cannot be copied again.
    monkeypatch.setenv("JUPYTER_PATH", os.pathsep.join([str(data), str(tmp_path / "out")]))
    assert kernelspec.main(["r-sandboxed", "--path", str(tmp_path / "again")]) == 1
    assert "runs in the sandbox already" in capsys.readouterr().err
    assert kernelspec.main(["no-such-kernel", "--path", str(tmp_path / "again")]) == 1
    assert 'No kernelspec is named "no-such-kernel". Installed:' in capsys.readouterr().err


def test_the_names_and_settings_of_a_sandboxed_copy():
    assert kernelspec.sandboxed_name("R") == "r-sandboxed"
    assert kernelspec.sandboxed_name("C++17") == "c-17-sandboxed"
    assert kernelspec.sandboxed_display_name("Python 3 (ipykernel)") == "Python 3 (ipykernel, sandboxed)"
    assert kernelspec.sandboxed_display_name("Julia 1.11") == "Julia 1.11 (sandboxed)"
    spec = kernelspec.sandboxed_spec({"display_name": "Julia 1.11", "language": "julia"}, read_only=["~/.julia"])
    assert spec["metadata"]["kernel_provisioner"] == {
        "provisioner_name": "kernel-sandbox",
        "config": {"read_only": ["~/.julia"]},
    }
    other = {"display_name": "Remote", "metadata": {"kernel_provisioner": {"provisioner_name": "docker-provisioner"}}}
    with pytest.raises(kernelspec.KernelspecError, match="through the provisioner docker-provisioner"):
        kernelspec.sandboxed_spec(other)


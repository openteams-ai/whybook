"""Ways out of the sandbox that a kernel can set up for the Jupyter server, on Linux, under bubblewrap.

The kernel can write any file into its private folder, which bubblewrap
mounts read-write at /run/kernel: jupyter_client's connection file,
kernel.json, and the kernel's own, kernel-in-sandbox.json. At a restart the
provisioner neither follows nor opens a link or a FIFO that the kernel left
there, and a folder there stops the restart with a message. An environment
two folders deep in the notebook's folder, as pixi keeps one in
.pixi/envs/default, stays where the kernelspec's command points: the folders
above it cannot be renamed.

The kernels start as in test_sandbox.py, whose fixtures these tests share, and
the tests that run bubblewrap skip where it cannot run.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import threading
from pathlib import Path

from kernel_sandbox import bwrap
from kernel_sandbox.policy import Policy, is_within
from kernel_sandbox.provisioner import INSIDE_CONNECTION_FILE

from .test_sandbox import Sandboxed, attempt, folders, linux, needs_sandbox, posix, provisioner


def release(fifo: Path) -> None:
    """Writes "{}" into a FIFO from the host, so that a reader that waits there reads it and goes on."""
    try:
        if not stat.S_ISFIFO(os.lstat(fifo).st_mode):
            return
        descriptor = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        return  # no FIFO there, or no reader waits on it
    os.write(descriptor, b"{}")
    os.close(descriptor)


def restart_within(km, seconds: float) -> str | None:
    """Restarts the kernel: None when the restart returned in time, else what went wrong.

    A restart that still waits after the time limit, as a read of a FIFO
    does, gets a writer from the host, so that the test ends. The restart
    runs in this thread: bubblewrap's --die-with-parent ends the sandbox when
    the thread that started it ends.
    """
    returned = threading.Event()
    late = threading.Event()

    def watch() -> None:
        if not returned.wait(seconds):
            late.set()
            release(Path(km.connection_file))

    threading.Thread(target=watch, daemon=True).start()
    failed = None
    try:
        km.restart_kernel(now=True)
    except Exception as error:  # noqa: BLE001  the test reports it
        failed = f"{type(error).__name__}: {error}"
    finally:
        returned.set()
    if late.is_set():
        return f"the restart did not return in {seconds} s"
    return failed


@needs_sandbox
@linux
def test_a_restart_does_not_write_through_a_link_that_the_kernel_left(folders):
    # Beside the notebook's folder, where the sandbox shows no file.
    target = folders.root / "written-by-the-server.json"
    started = Sandboxed(folders)
    try:
        plant = (
            "import json, os\n"
            "info = json.load(open('/run/kernel/kernel.json'))\n"
            "os.remove('/run/kernel/kernel.json')\n"
            "with open('/run/kernel/kernel.json', 'w') as file:\n"
            "    json.dump({**info, 'chosen': 'by the kernel'}, file)\n"
            f"os.remove('/run/kernel/{INSIDE_CONNECTION_FILE}')\n"
            f"os.symlink({str(target)!r}, '/run/kernel/{INSIDE_CONNECTION_FILE}')"
        )
        assert started.run(plant)["status"] == "ok"
        started.km.restart_kernel(now=True)
        assert not target.exists()
        started.kc.wait_for_ready(timeout=60)
        assert started.run("print(6 * 7)")["stdout"].strip() == "42"
    finally:
        started.close()


@needs_sandbox
@linux
def test_a_restart_returns_when_the_kernel_left_a_fifo_at_the_servers_connection_file(folders):
    started = Sandboxed(folders)
    try:
        plant = "import os\nos.remove('/run/kernel/kernel.json')\nos.mkfifo('/run/kernel/kernel.json')"
        assert started.run(plant)["status"] == "ok"
        assert restart_within(started.km, 20) is None
        started.kc.wait_for_ready(timeout=60)
        assert started.run("print(6 * 7)")["stdout"].strip() == "42"
    finally:
        started.close()


@needs_sandbox
@linux
def test_a_folder_at_the_kernels_own_connection_file_stops_the_restart_with_a_message(folders):
    started = Sandboxed(folders)
    try:
        own = Path(started.km.connection_file).parent / INSIDE_CONNECTION_FILE
        plant = f"import os\nos.remove('/run/kernel/{INSIDE_CONNECTION_FILE}')\nos.mkdir('/run/kernel/{INSIDE_CONNECTION_FILE}')"
        assert started.run(plant)["status"] == "ok"
        assert restart_within(started.km, 20) == (
            f"SandboxUnavailable: The sandboxed kernel cannot start: its connection file cannot be written at {own} "
            "(Is a directory)."
        )
    finally:
        started.close()


@needs_sandbox
@linux
def test_a_folder_at_the_servers_connection_file_stops_the_restart_with_a_message(folders):
    started = Sandboxed(folders)
    try:
        host = started.km.connection_file
        plant = "import os\nos.remove('/run/kernel/kernel.json')\nos.mkdir('/run/kernel/kernel.json')"
        assert started.run(plant)["status"] == "ok"
        assert restart_within(started.km, 20) == (
            f"SandboxUnavailable: The sandboxed kernel cannot start: {host} cannot be removed to write its connection "
            "file again (Is a directory)."
        )
    finally:
        started.close()


@needs_sandbox
@linux
def test_the_next_kernel_cannot_read_the_target_of_a_link_at_the_servers_connection_file(folders):
    # jupyter_client puts the connection file's real path into the kernel's command at a restart.
    secret = folders.root / "secret.txt"
    started = Sandboxed(folders)
    try:
        plant = f"import os\nos.remove('/run/kernel/kernel.json')\nos.symlink({str(secret)!r}, '/run/kernel/kernel.json')"
        assert started.run(plant)["status"] == "ok"
        assert restart_within(started.km, 20) is None
        started.kc.wait_for_ready(timeout=60)
        assert started.run(attempt(f"open({str(secret)!r}).read()"))["stdout"].strip() in (
            "FileNotFoundError",
            "PermissionError",
        )
    finally:
        started.close()


def pixi_policy(tmp_path: Path) -> Policy:
    """A notebook's folder that holds its environment two folders deep, where pixi keeps one."""
    notebook = tmp_path / "project"
    env = notebook / ".pixi" / "envs" / "default"
    (env / "bin").mkdir(parents=True)
    (env / "bin" / "python").touch()
    cache = tmp_path / "cache"
    cache.mkdir()
    private = tmp_path / "runtime" / "k1"
    private.mkdir(parents=True)
    return Policy(
        workdir=notebook,
        read_write=[notebook, cache, private],
        read_only=[env],
        private=private,
        home=Path.home(),
        env={"HOME": str(Path.home()), "PATH": "/usr/bin:/bin"},
        executable=str(env / "bin" / "python"),
        private_inside=bwrap.PRIVATE_INSIDE,
    )


@posix
def test_the_folders_above_an_environment_in_the_notebooks_folder_are_bound_onto_themselves(tmp_path):
    rules = pixi_policy(tmp_path)
    argv = bwrap.command("/usr/bin/bwrap", rules)
    notebook = rules.workdir
    binds = [argv[i : i + 3] for i, arg in enumerate(argv) if arg in ("--bind", "--ro-bind")]
    pixi = notebook / ".pixi"
    # A mount point cannot be renamed; each comes after the folder that holds it.
    assert [bind for bind in binds if is_within(Path(bind[2]), notebook)] == [
        ["--bind", str(notebook), str(notebook)],
        ["--bind", str(pixi), str(pixi)],
        ["--bind", str(pixi / "envs"), str(pixi / "envs")],
        ["--ro-bind", str(pixi / "envs" / "default"), str(pixi / "envs" / "default")],
    ]


@needs_sandbox
@linux
def test_the_folders_above_an_environment_in_the_notebooks_folder_cannot_be_renamed(tmp_path):
    rules = pixi_policy(tmp_path)
    prefix = bwrap.command(shutil.which("bwrap"), rules)
    script = "touch .pixi/beside.txt\nmv .pixi/envs .pixi/envs-moved\nmv .pixi .pixi-moved\n"
    result = subprocess.run([*prefix, "/bin/sh", "-c", script], capture_output=True, text=True, cwd=rules.workdir)
    notebook = rules.workdir
    # Both renames fail, and the write beside the environment goes through.
    assert sorted(str(path.relative_to(notebook)) for path in notebook.rglob("*")) == [
        ".pixi",
        ".pixi/beside.txt",
        ".pixi/envs",
        ".pixi/envs/default",
        ".pixi/envs/default/bin",
        ".pixi/envs/default/bin/python",
    ], result.stderr

"""bubblewrap mounts the notebook's folder by an open descriptor, so that a link put in its place after the checks is not followed.

A sandboxed kernel whose folder holds another notebook's folder can swap that
folder for a link while the other kernel starts. So the provisioner opens the
notebook's folder once, checks the real path of that descriptor, and
bubblewrap mounts the folder with --bind-fd: the descriptor keeps the folder
that was checked. The paths that bubblewrap mounts inside the folder, its .git
and an environment there, are opened through that descriptor one part at a
time, and a link on the way stops the start. A bubblewrap without --bind-fd,
such as 0.9.0 of Ubuntu 24.04, mounts by path as before, and the server's log
gets one warning.

The tests of the command run the provisioner with a script in place of
bubblewrap, whose help has the option or lacks it, and start no kernel. The
tests that run bubblewrap skip where it cannot run or lacks the option.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from jupyter_client import KernelManager
from jupyter_client.kernelspec import KernelSpecManager
from jupyter_client.provisioning import LocalProvisioner
from traitlets.config import Config

from kernel_sandbox import SandboxUnavailable, bwrap
from kernel_sandbox import provisioner as provisioner_module
from kernel_sandbox.policy import is_within

from .test_sandbox import CANNOT, KERNELS, NAME, Sandboxed, executable, folders, linux, posix, provisioner
from .test_sandbox_folder import ServerKernels, repository

# The lines of bubblewrap 0.11.1's help that bind; 0.9.0, as Ubuntu 24.04 ships it, has the first four alone.
BINDS_BY_PATH = """\
    --bind SRC DEST              Bind mount the host path SRC on DEST
    --bind-try SRC DEST          Equal to --bind but ignores non-existent SRC
    --ro-bind SRC DEST           Bind mount the host path SRC readonly on DEST
    --ro-bind-try SRC DEST       Equal to --ro-bind but ignores non-existent SRC
"""
BINDS_BY_DESCRIPTOR = """\
    --bind-fd FD DEST            Bind open directory or path fd on DEST
    --ro-bind-fd FD DEST         Bind open directory or path fd read-only on DEST
"""
HELP_WITH_FD = f"usage: bwrap [OPTIONS...] [--] COMMAND [ARGS...]\n\n{BINDS_BY_PATH}{BINDS_BY_DESCRIPTOR}"
HELP_WITHOUT_FD = f"usage: bwrap [OPTIONS...] [--] COMMAND [ARGS...]\n\n{BINDS_BY_PATH}"

WARNING = (
    "bubblewrap {}, version {}, is older than 0.10.0 and its help lists no --bind-fd, so the sandbox mounts each "
    "notebook's folder by its path: a sandboxed kernel whose folder holds another notebook's folder can put a link "
    "in its place while that notebook's kernel starts, and so get a folder outside mounted read-write in that "
    "kernel's sandbox. bubblewrap 0.10.0 or later closes this."
)


def cannot_bind_by_descriptor() -> str | None:
    """Why the real bubblewrap cannot mount by descriptor here, or None."""
    if not sys.platform.startswith("linux"):
        return "bubblewrap runs on Linux"
    if CANNOT is not None:
        return f"No sandbox: {CANNOT}"
    return None if bwrap.has_bind_fd(shutil.which("bwrap")) else "this bubblewrap has no --bind-fd, which came with 0.10.0"


# Every test here is about bubblewrap, and the others run a shell script in its place.
pytestmark = posix

BY_DESCRIPTOR = cannot_bind_by_descriptor()
needs_bind_fd = pytest.mark.skipif(BY_DESCRIPTOR is not None, reason=str(BY_DESCRIPTOR))
# The provisioner reads the real path of an open descriptor in /proc.
needs_proc = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not Path("/proc/self/fd").is_dir(),
    reason="descriptors are mounted on Linux, with /proc",
)


def fake_bwrap(folder: Path, help_text: str, run: str = "exit 0", version: str = "") -> Path:
    """A script in place of bubblewrap: it prints `help_text` for --help and `version` for --version, notes the first argument of each call, and otherwise runs `run`."""
    folder.mkdir(parents=True, exist_ok=True)
    calls = folder / "bwrap-calls.txt"
    return executable(
        folder / "bwrap",
        f'#!/bin/sh\necho "$1" >> "{calls}"\n'
        f'if [ "$1" = "--help" ]; then\ncat <<\'EOF\'\n{help_text}EOF\nexit 0\nfi\n'
        f'if [ "$1" = "--version" ]; then\necho "{version}"\nexit 0\nfi\n'
        f"{run}\n",
    )


def calls_of(fake: Path, option: str) -> int:
    return (fake.parent / "bwrap-calls.txt").read_text().split().count(option)


@contextmanager
def prepared(folders, bubblewrap: Path | str, notebook: Path, root: Path | None = None, log=None, **config):
    """The command and the keywords that the provisioner gives jupyter_client for a kernel in `notebook`; no kernel starts.

    Under a manager that holds the server's folder `root`, when one is given.
    The provisioner's descriptors and its private folder are released after.
    """
    settings = Config({"SandboxProvisioner": {"bwrap_path": str(bubblewrap), "cache_dir": str(folders.cache), **config}})
    specs = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    logged = {} if log is None else {"log": log}
    if root is None:
        km = KernelManager(kernel_name=NAME, kernel_spec_manager=specs, config=settings, **logged)
    else:
        server = ServerKernels(root_dir=str(root), kernel_spec_manager=specs, config=settings, **logged)
        km, _, _ = server.pre_start_kernel(NAME, {})
    try:
        yield km.pre_start_kernel(cwd=str(notebook), env=dict(os.environ))
    finally:
        km.cleanup_resources()


def fd_binds(cmd: list[str]) -> list[list[str]]:
    """bubblewrap's binds by descriptor, in their order: the option, the descriptor and the place in the sandbox."""
    argv = cmd[: cmd.index("--") + 1]
    return [argv[i : i + 3] for i, arg in enumerate(argv) if arg in ("--bind-fd", "--ro-bind-fd")]


def is_descriptor_of(descriptor: str, checked: os.stat_result) -> bool:
    return os.path.samestat(os.fstat(int(descriptor)), checked)


def open_in(folder: Path) -> list[str]:
    """The real paths of this process's open descriptors that are `folder` or lie inside it."""
    found = []
    for name in os.listdir("/proc/self/fd"):
        try:
            target = os.readlink(f"/proc/self/fd/{name}")
        except OSError:
            continue  # the descriptor of the listing itself, closed by now
        if target.startswith("/") and is_within(Path(target), folder):
            found.append(target)
    return found


# The function that tells whether a bubblewrap has the option.


def test_a_bubblewrap_whose_help_lists_bind_fd_has_the_option(tmp_path):
    assert bwrap.has_bind_fd(str(fake_bwrap(tmp_path, HELP_WITH_FD))) is True


def test_a_bubblewrap_whose_help_lacks_bind_fd_has_no_option(tmp_path):
    assert bwrap.has_bind_fd(str(fake_bwrap(tmp_path, HELP_WITHOUT_FD))) is False


@pytest.mark.parametrize("version", ["bubblewrap 0.10.0", "bubblewrap 0.11.1", "bubblewrap 1.0.0"])
def test_a_bubblewrap_of_0_10_or_later_has_the_option_whatever_its_help_says(tmp_path, version):
    # A help whose format changed must not turn the mount by descriptor off.
    assert bwrap.has_bind_fd(str(fake_bwrap(tmp_path, HELP_WITHOUT_FD, version=version))) is True


def test_an_older_bubblewrap_whose_help_lists_bind_fd_has_the_option(tmp_path):
    # A distribution added the options to its older package.
    assert bwrap.has_bind_fd(str(fake_bwrap(tmp_path, HELP_WITH_FD, version="bubblewrap 0.9.0"))) is True


def test_an_older_bubblewrap_whose_help_lacks_bind_fd_has_no_option(tmp_path):
    assert bwrap.has_bind_fd(str(fake_bwrap(tmp_path, HELP_WITHOUT_FD, version="bubblewrap 0.9.0"))) is False


def test_a_newer_bubblewrap_is_asked_for_its_version_once_and_not_for_its_help(tmp_path):
    fake = fake_bwrap(tmp_path, HELP_WITH_FD, version="bubblewrap 0.11.1")
    bwrap.has_bind_fd(str(fake))
    bwrap.has_bind_fd(str(fake))
    assert (calls_of(fake, "--version"), calls_of(fake, "--help")) == (1, 0)


def test_an_older_bubblewrap_is_asked_for_its_version_and_its_help_once(tmp_path):
    fake = fake_bwrap(tmp_path, HELP_WITH_FD, version="bubblewrap 0.9.0")
    bwrap.has_bind_fd(str(fake))
    bwrap.has_bind_fd(str(fake))
    assert (calls_of(fake, "--version"), calls_of(fake, "--help")) == (1, 1)


# The command, with a script in place of a bubblewrap that has the option.


@needs_proc
def test_the_notebooks_folder_is_mounted_by_the_descriptor_that_was_checked(folders, tmp_path):
    notebook = tmp_path / "project"
    notebook.mkdir()
    checked = os.stat(notebook)
    with prepared(folders, fake_bwrap(tmp_path / "fake", HELP_WITH_FD), notebook) as (cmd, _):
        mounts = [bind for bind in fd_binds(cmd) if bind[2] == str(notebook)]
        assert [[option, place] for option, _, place in mounts] == [["--bind-fd", str(notebook)]]
        assert is_descriptor_of(mounts[0][1], checked)


@needs_proc
def test_a_notebooks_folder_reached_through_a_link_is_mounted_by_descriptor_at_its_real_path(folders, tmp_path):
    real = tmp_path / "server-real"
    (real / "project").mkdir(parents=True)
    link = tmp_path / "server"
    link.symlink_to(real)
    notebook = link / "project"
    with prepared(folders, fake_bwrap(tmp_path / "fake", HELP_WITH_FD), notebook, root=link) as (cmd, _):
        argv = cmd[: cmd.index("--") + 1]
        triples = [argv[i : i + 3] for i in range(len(argv) - 2)]
        assert [[option, place] for option, _, place in fd_binds(cmd)] == [["--bind-fd", str(real / "project")]]
        # The kernel starts at the path that the server gives, through the link made again in the sandbox.
        assert ["--symlink", str(real), str(link)] in triples
        assert ["--chdir", str(notebook), "--clearenv"] in triples


@needs_proc
def test_the_git_folder_is_mounted_read_only_by_its_descriptor(folders, tmp_path):
    notebook = repository(tmp_path / "project")
    git = notebook / ".git"
    checked = os.stat(git)
    with prepared(folders, fake_bwrap(tmp_path / "fake", HELP_WITH_FD), notebook) as (cmd, _):
        mounts = [bind for bind in fd_binds(cmd) if bind[2] == str(git)]
        assert [[option, place] for option, _, place in mounts] == [["--ro-bind-fd", str(git)]]
        assert is_descriptor_of(mounts[0][1], checked)


@needs_proc
def test_bubblewrap_gets_the_descriptors_that_its_binds_name(folders, tmp_path):
    notebook = repository(tmp_path / "project")
    with prepared(folders, fake_bwrap(tmp_path / "fake", HELP_WITH_FD), notebook) as (cmd, kw):
        named = sorted(int(descriptor) for _, descriptor, _ in fd_binds(cmd))
        assert len(named) == 2
        assert sorted(kw.get("pass_fds", ())) == named


@needs_proc
def test_a_descriptor_that_no_bind_names_does_not_reach_bubblewrap(folders, tmp_path):
    # bubblewrap closes the descriptors that its binds name and passes any other on to the kernel.
    notebook = repository(tmp_path / "project")
    # A notebook's folder on the kernel's import path is mounted read-only, so its .git needs no bind of its own.
    fake = fake_bwrap(tmp_path / "fake", HELP_WITH_FD)
    with prepared(folders, fake, notebook, read_only=[str(notebook)]) as (cmd, kw):
        assert [[option, place] for option, _, place in fd_binds(cmd)] == [["--ro-bind-fd", str(notebook)]]
        assert sorted(kw.get("pass_fds", ())) == [int(fd_binds(cmd)[0][1])]


@needs_proc
def test_an_environment_in_the_notebooks_folder_is_mounted_by_descriptors(folders, tmp_path):
    notebook = tmp_path / "project"
    env = notebook / ".pixi" / "envs" / "default"
    env.mkdir(parents=True)
    pixi = notebook / ".pixi"
    checked = {path: os.stat(path) for path in (pixi, pixi / "envs", env)}
    fake = fake_bwrap(tmp_path / "fake", HELP_WITH_FD)
    with prepared(folders, fake, notebook, read_only=[str(env)]) as (cmd, _):
        inside = [bind for bind in fd_binds(cmd) if bind[2] != str(notebook)]
        # The folders between are bound onto themselves first, as by path.
        assert [[option, place] for option, _, place in inside] == [
            ["--bind-fd", str(pixi)],
            ["--bind-fd", str(pixi / "envs")],
            ["--ro-bind-fd", str(env)],
        ]
        assert all(is_descriptor_of(descriptor, checked[Path(place)]) for _, descriptor, place in inside)


@needs_proc
def test_a_folder_in_the_notebooks_folder_that_becomes_a_link_before_its_mount_stops_the_start(
    folders, tmp_path, monkeypatch
):
    notebook = tmp_path / "project"
    env = notebook / ".pixi" / "envs" / "default"
    env.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    planned = bwrap.plan_binds

    def swapped_after_the_plan(*args, **kwargs):
        binds = planned(*args, **kwargs)
        # Where a sandboxed kernel in a folder above would make the swap: after the paths were resolved.
        (notebook / ".pixi" / "envs").rename(notebook / ".pixi" / "envs-planned")
        (notebook / ".pixi" / "envs").symlink_to(outside)
        return binds

    monkeypatch.setattr(bwrap, "plan_binds", swapped_after_the_plan)
    fake = fake_bwrap(tmp_path / "fake", HELP_WITH_FD)
    with pytest.raises(SandboxUnavailable) as raised:
        with prepared(folders, fake, notebook, read_only=[str(env)]):
            pass
    assert str(raised.value) == (
        f"The sandboxed kernel cannot start: {notebook / '.pixi' / 'envs'} changed while its sandbox was prepared "
        "(Too many levels of symbolic links)."
    )


@needs_proc
def test_a_notebooks_folder_that_is_already_a_link_out_of_the_servers_folder_is_refused(folders, tmp_path):
    root = tmp_path / "server"
    (root / "project").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    sub = root / "project" / "sub"
    sub.symlink_to(outside)
    fake = fake_bwrap(tmp_path / "fake", HELP_WITH_FD)
    with pytest.raises(SandboxUnavailable) as raised:
        with prepared(folders, fake, sub, root=root):
            pass
    assert str(raised.value) == (
        f"The sandboxed kernel mounts the notebook's folder, and {sub} leads to {outside.resolve()}, outside the "
        f"Jupyter server's folder {root}. Move the notebook into a folder of its own."
    )


@needs_proc
def test_no_descriptor_of_the_notebooks_folder_stays_open_after_a_failed_check(folders, tmp_path):
    notebook = repository(tmp_path / "project")
    fake = fake_bwrap(
        tmp_path / "fake", HELP_WITH_FD, "echo \"bwrap: Can't find source path /x: No such file or directory\" >&2\nexit 1"
    )
    with pytest.raises(SandboxUnavailable, match="bubblewrap could not start the sandboxed kernel"):
        with prepared(folders, fake, notebook):
            pass
    assert open_in(notebook) == []


@needs_proc
def test_no_descriptor_of_the_notebooks_folder_stays_open_after_a_failed_launch(folders, tmp_path, monkeypatch):
    notebook = repository(tmp_path / "project")

    async def failed_launch(self, cmd, **kwargs):
        raise OSError("the launch failed")

    monkeypatch.setattr(LocalProvisioner, "launch_kernel", failed_launch)
    fake = fake_bwrap(tmp_path / "fake", HELP_WITH_FD)
    settings = Config({"SandboxProvisioner": {"bwrap_path": str(fake), "cache_dir": str(folders.cache)}})
    km = KernelManager(kernel_name=NAME, kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]), config=settings)
    try:
        with pytest.raises(OSError, match="the launch failed"):
            km.start_kernel(cwd=str(notebook), env=dict(os.environ))
        assert open_in(notebook) == []
    finally:
        km.cleanup_resources()


# Without the option.


@linux
def test_without_bind_fd_the_notebooks_folder_is_mounted_by_its_path(folders, tmp_path):
    notebook = tmp_path / "project"
    notebook.mkdir()
    with prepared(folders, fake_bwrap(tmp_path / "fake", HELP_WITHOUT_FD), notebook) as (cmd, kw):
        argv = cmd[: cmd.index("--") + 1]
        assert ["--bind", str(notebook), str(notebook)] in [argv[i : i + 3] for i in range(len(argv) - 2)]
        assert fd_binds(cmd) == []
        assert "pass_fds" not in kw


@linux
def test_without_bind_fd_the_server_logs_one_warning(folders, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(provisioner_module, "_warned_without_bind_fd", False, raising=False)
    fake = fake_bwrap(tmp_path / "fake", HELP_WITHOUT_FD, version="bubblewrap 0.9.0")
    log = logging.getLogger("kernel_sandbox.tests.fd_binds")
    notebook = tmp_path / "project"
    notebook.mkdir()
    with caplog.at_level(logging.WARNING, logger=log.name):
        for _ in range(2):
            with prepared(folders, fake, notebook, log=log):
                pass
    assert [record.getMessage() for record in caplog.records if "--bind-fd" in record.getMessage()] == [
        WARNING.format(fake, "0.9.0")
    ]


# A real bubblewrap that has the option.


@needs_bind_fd
def test_a_notebooks_folder_swapped_for_a_link_after_the_checks_still_shows_the_checked_folder(folders, monkeypatch):
    root = folders.root / "swap-server"
    sub = root / "project" / "sub"
    sub.mkdir(parents=True)
    (sub / "checked.txt").write_text("the folder that was checked")
    outside = folders.root / "swap-outside"
    outside.mkdir()
    (outside / "id_key").write_text("a private key of the analyst")
    made = provisioner_module.make_private_folder

    def swapped_then_made() -> Path:
        # Where a sandboxed kernel in project/ would make the swap: right after the checks.
        sub.rename(root / "project" / "sub-checked")
        sub.symlink_to(outside)
        return made()

    monkeypatch.setattr(provisioner_module, "make_private_folder", swapped_then_made)
    settings = Config({"SandboxProvisioner": {"cache_dir": str(folders.cache)}})
    specs = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    km, _, _ = ServerKernels(root_dir=str(root), kernel_spec_manager=specs, config=settings).pre_start_kernel(NAME, {})
    try:
        cmd, kw = km.pre_start_kernel(cwd=str(sub), env=dict(os.environ))
        prefix = cmd[: cmd.index("--") + 1]
        script = "pwd; ls; echo x > written-in-the-sandbox"
        seen = subprocess.run(
            [*prefix, "/bin/sh", "-c", script], pass_fds=kw.get("pass_fds", ()), capture_output=True, text=True
        )
    finally:
        km.cleanup_resources()
    assert seen.stdout.split() == [str(sub), "checked.txt"], seen.stderr
    assert sorted(os.listdir(outside)) == ["id_key"]


@needs_bind_fd
def test_a_git_folder_swapped_for_a_link_after_its_open_stops_the_start(folders, monkeypatch):
    # A .git that leads to .. would show the files beside the notebook's folder.
    notebook = repository(folders.root / "swap-git" / "project")
    (notebook.parent / "secret.txt").write_text("beside the notebook's folder")
    command = bwrap.command

    def swapped_then_built(tool, policy):
        (notebook / ".git").rename(notebook / ".git-checked")
        (notebook / ".git").symlink_to("..")
        return command(tool, policy)

    monkeypatch.setattr(bwrap, "command", swapped_then_built)
    settings = Config({"SandboxProvisioner": {"cache_dir": str(folders.cache)}})
    km = KernelManager(kernel_name=NAME, kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]), config=settings)
    try:
        with pytest.raises(SandboxUnavailable, match="bubblewrap could not start the sandboxed kernel"):
            km.pre_start_kernel(cwd=str(notebook), env=dict(os.environ))
    finally:
        km.cleanup_resources()


@needs_bind_fd
def test_the_folders_above_an_environment_mounted_by_descriptor_cannot_be_renamed(folders, tmp_path):
    # A rename would carry the environment away, and the provisioner runs the kernelspec's command outside the sandbox.
    notebook = tmp_path / "project"
    env = notebook / ".pixi" / "envs" / "default"
    (env / "bin").mkdir(parents=True)
    script = "touch .pixi/beside.txt\nmv .pixi/envs .pixi/envs-moved\nmv .pixi .pixi-moved\n"
    with prepared(folders, "bwrap", notebook, read_only=[str(env)]) as (cmd, kw):
        pixi = notebook / ".pixi"
        assert [place for _, _, place in fd_binds(cmd)] == [str(path) for path in (notebook, pixi, pixi / "envs", env)]
        prefix = cmd[: cmd.index("--") + 1]
        result = subprocess.run(
            [*prefix, "/bin/sh", "-c", script], pass_fds=kw.get("pass_fds", ()), capture_output=True, text=True
        )
    # Both renames fail, and the write beside the environment goes through.
    assert sorted(str(path.relative_to(notebook)) for path in notebook.rglob("*")) == [
        ".pixi",
        ".pixi/beside.txt",
        ".pixi/envs",
        ".pixi/envs/default",
        ".pixi/envs/default/bin",
    ], result.stderr


@pytest.fixture(scope="module")
def mounted(folders):
    """A sandboxed kernel whose notebook's folder, a git repository, is mounted by descriptor."""
    if BY_DESCRIPTOR is not None:
        pytest.skip(BY_DESCRIPTOR)
    repository(folders.notebook)
    started = Sandboxed(folders)
    yield started
    started.close()


@needs_bind_fd
def test_no_descriptor_of_the_notebooks_folder_stays_open_after_a_start(mounted, folders):
    assert open_in(folders.notebook) == []


@needs_bind_fd
def test_the_kernel_holds_no_descriptor_of_its_folder_from_the_server(mounted, folders):
    # bubblewrap closes each descriptor that it mounts; one left open would lead out of the sandbox through "..".
    checked = [[info.st_dev, info.st_ino] for info in (os.stat(folders.notebook), os.stat(folders.notebook / ".git"))]
    code = (
        "import json, os\n"
        "found = []\n"
        "for name in os.listdir('/proc/self/fd'):\n"
        "    try:\n"
        "        info = os.fstat(int(name))\n"
        "    except OSError:\n"
        "        continue\n"
        "    found.append([info.st_dev, info.st_ino])\n"
        "print(json.dumps(found))"
    )
    assert [pair for pair in mounted.json(code) if pair in checked] == []


@needs_bind_fd
def test_no_descriptor_of_the_notebooks_folder_stays_open_after_a_restart(mounted, folders):
    mounted.km.restart_kernel(now=True)
    mounted.kc.wait_for_ready(timeout=60)
    assert open_in(folders.notebook) == []


@needs_bind_fd
def test_a_kernel_mounted_by_descriptor_runs_code_again_after_a_restart(folders):
    notebook = folders.root / "restart"
    notebook.mkdir()
    started = Sandboxed(SimpleNamespace(notebook=notebook, runtime=folders.runtime, cache=folders.cache))
    try:
        assert "--bind-fd" in started.km.provisioner.process.args
        assert started.run("print(1 + 1)")["stdout"].strip() == "2"
        started.km.restart_kernel(now=True)
        started.kc.wait_for_ready(timeout=60)
        assert "--bind-fd" in started.km.provisioner.process.args
        assert started.run("print(1 + 1)")["stdout"].strip() == "2"
    finally:
        started.close()

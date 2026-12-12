"""What the sandbox does with the notebook's folder: its .git, a link out of the Jupyter server's folder, and the server's connection file.

git runs programs that .git names, such as core.fsmonitor and the hooks, when
it runs in the notebook's folder outside the sandbox. So an existing .git of
the folder, a folder or the file of a submodule or a worktree, is read-only in
the sandbox, and a .git that is a link is not mounted. Under Jupyter Server,
whose kernel manager holds the server's folder, a notebook's folder whose real
path is outside that folder is refused: a sandboxed kernel can put a link in
place of a subfolder of its own folder. Before each start the provisioner
removes the server's connection file from the private folder, under
bubblewrap and under Seatbelt, so that jupyter_client writes it again.

The kernels start as in test_sandbox.py, whose fixtures these tests share. The
tests of bubblewrap's arguments and of the Seatbelt profile run the
provisioner with a script in place of the sandbox, which lets its check pass,
and start no kernel.
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from jupyter_client import KernelManager, MultiKernelManager
from jupyter_client.kernelspec import KernelSpecManager
from jupyter_client.provisioning import LocalProvisioner
from traitlets import Unicode
from traitlets.config import Config

from kernel_sandbox import SandboxUnavailable, bwrap, seatbelt
from kernel_sandbox.policy import is_within
from kernel_sandbox.provisioner import SandboxProvisioner

from .test_sandbox import (
    CANNOT,
    KERNELS,
    NAME,
    Sandboxed,
    attempt,
    executable,
    folders,
    linux,
    needs_sandbox,
    posix,
    private_folders,
    provisioner,
)


class ServerKernels(MultiKernelManager):
    """A stand-in for jupyter_server's MappingKernelManager: the parent of each kernel's manager, with the server's folder."""

    root_dir = Unicode()


class ServerSandboxed(Sandboxed):
    """A sandboxed kernel started as Jupyter Server starts one, through a manager that holds the server's folder."""

    def __init__(self, folders, root: Path, notebook: Path):
        self.manager = server_kernels(folders, root)
        self.log = (folders.runtime / "kernel.log").open("ab")
        kernel_id = self.manager.start_kernel(kernel_name=NAME, cwd=str(notebook), stdout=self.log, stderr=self.log)
        self.km = self.manager.get_kernel(kernel_id)
        self.kc = self.km.client()
        self.kc.start_channels()
        self.kc.wait_for_ready(timeout=60)


class Stopped(Exception):
    """Ends a start where jupyter_client's own pre_launch begins."""


def server_kernels(folders, root: Path) -> ServerKernels:
    return ServerKernels(
        root_dir=str(root),
        kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]),
        config=Config({"SandboxProvisioner": {"cache_dir": str(folders.cache)}}),
    )


def repository(folder: Path) -> Path:
    """A folder that is a git repository, with the files that git init makes outside the sandbox."""
    git = folder / ".git"
    for name in ("hooks", "objects", "refs/heads", "refs/tags"):
        (git / name).mkdir(parents=True)
    (git / "HEAD").write_text("ref: refs/heads/main\n")
    (git / "config").write_text("[core]\n\trepositoryformatversion = 0\n\tfilemode = true\n\tbare = false\n")
    return folder


def prepared(folders, tmp_path: Path, notebook: Path) -> list[str]:
    """The command that the provisioner gives jupyter_client for a kernel in `notebook`; no kernel starts.

    A script in place of bubblewrap lets the provisioner's check pass. The
    private folder is removed after.
    """
    fake = executable(tmp_path / "bwrap", "#!/bin/sh\nexit 0\n")
    settings = Config({"SandboxProvisioner": {"bwrap_path": str(fake), "cache_dir": str(folders.cache)}})
    manager = KernelManager(
        kernel_name=NAME, kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]), config=settings
    )
    try:
        cmd, _ = manager.pre_start_kernel(cwd=str(notebook), env=dict(os.environ))
    finally:
        manager.cleanup_resources()
    return cmd


def binds_in(cmd: list[str], folder: Path) -> list[list[str]]:
    """bubblewrap's binds whose place in the sandbox is `folder` or lies inside it, in their order."""
    argv = cmd[: cmd.index("--") + 1]
    return [
        argv[i : i + 3]
        for i, arg in enumerate(argv)
        if arg in ("--bind", "--ro-bind") and is_within(Path(argv[i + 2]), folder)
    ]


@linux
def test_bubblewrap_binds_the_git_folder_read_only_after_the_notebooks_folder(folders, tmp_path):
    notebook = repository(tmp_path / "project")
    git = notebook / ".git"
    assert binds_in(prepared(folders, tmp_path, notebook), notebook) == [
        ["--bind", str(notebook), str(notebook)],
        ["--ro-bind", str(git), str(git)],
    ]


@linux
def test_bubblewrap_binds_the_git_file_of_a_submodule_read_only(folders, tmp_path):
    # A submodule and a worktree have a file at .git, which names the folder of the repository.
    notebook = tmp_path / "project" / "module"
    notebook.mkdir(parents=True)
    (notebook / ".git").write_text("gitdir: ../.git/modules/module\n")
    git = str(notebook / ".git")
    assert ["--ro-bind", git, git] in binds_in(prepared(folders, tmp_path, notebook), notebook)


@linux
def test_a_git_link_in_the_notebooks_folder_is_not_mounted(folders, tmp_path):
    # Mounting the link's target would show the kernel the folder where it leads.
    notebook = tmp_path / "project"
    notebook.mkdir()
    elsewhere = repository(tmp_path / "elsewhere")
    (notebook / ".git").symlink_to(elsewhere / ".git")
    cmd = prepared(folders, tmp_path, notebook)
    assert binds_in(cmd, notebook) == [["--bind", str(notebook), str(notebook)]]
    assert not any(str(elsewhere) in arg for arg in cmd)


@linux
def test_a_notebooks_folder_without_git_gets_no_bind_for_it(folders, tmp_path):
    notebook = tmp_path / "project"
    notebook.mkdir()
    assert binds_in(prepared(folders, tmp_path, notebook), notebook) == [["--bind", str(notebook), str(notebook)]]


@posix
def test_the_seatbelt_profile_denies_writes_under_the_git_folder(folders, tmp_path, monkeypatch):
    notebook = repository(tmp_path / "project")
    # The provisioner as on macOS, with a script in place of sandbox-exec.
    sandbox_exec = executable(tmp_path / "sandbox-exec", "#!/bin/sh\nexit 0\n")
    monkeypatch.setattr(SandboxProvisioner, "_backend", lambda self: (seatbelt, str(sandbox_exec)))
    cmd = prepared(folders, tmp_path, notebook)
    text = cmd[2]
    params = dict(arg[2:].split("=", 1) for arg in cmd[3 : cmd.index("--")])
    git = [name for name, value in params.items() if value == str(notebook / ".git")]
    assert [name.split("_")[0] for name in git] == ["READ"]
    (write,) = [name for name, value in params.items() if value == str(notebook) and name.startswith("WRITE_")]
    # Seatbelt applies the last rule that matches: the deny comes after the allow of the notebook's folder.
    deny = text.index("(deny file-write*")
    assert text.index(f'(subpath (param "{git[0]}"))', deny) > deny > text.index(f'(subpath (param "{write}"))')


@pytest.fixture(scope="module")
def in_repository(folders):
    """A sandboxed kernel whose notebook's folder is a git repository made outside the sandbox."""
    if CANNOT is not None:
        pytest.skip(f"No sandbox: {CANNOT}")
    notebook = repository(folders.root / "repository")
    started = Sandboxed(SimpleNamespace(notebook=notebook, runtime=folders.runtime, cache=folders.cache))
    yield SimpleNamespace(kernel=started, folder=notebook)
    started.close()


@needs_sandbox
def test_a_cell_cannot_append_to_the_git_config_of_the_notebooks_folder(in_repository):
    config = in_repository.folder / ".git" / "config"
    before = config.read_text()
    result = in_repository.kernel.run(attempt("open('.git/config', 'a').write('# from the sandbox\\n')"))
    assert result["stdout"].strip() in ("OSError", "PermissionError")
    assert config.read_text() == before


@needs_sandbox
def test_a_cell_cannot_make_a_git_hook_in_the_notebooks_folder(in_repository):
    result = in_repository.kernel.run(attempt("open('.git/hooks/pre-commit', 'w').write('#!/bin/sh\\n')"))
    assert result["stdout"].strip() in ("OSError", "PermissionError")
    assert not (in_repository.folder / ".git" / "hooks" / "pre-commit").exists()


@needs_sandbox
def test_a_cell_still_writes_a_file_beside_git(in_repository):
    result = in_repository.kernel.run(attempt("open('beside-git.txt', 'w').write('written in the sandbox')"))
    assert result["stdout"].strip() == "ok"
    assert (in_repository.folder / "beside-git.txt").read_text() == "written in the sandbox"


@needs_sandbox
def test_git_status_still_reads_the_repository_in_the_sandbox(in_repository):
    code = (
        "import json, shutil, subprocess\n"
        "def git(*words):\n"
        "    done = subprocess.run([shutil.which('git'), *words], capture_output=True, text=True)\n"
        "    return [done.returncode, done.stderr]\n"
        "found = shutil.which('git') and {'version': git('--version')}\n"
        "if found and found['version'][0] == 0:\n"
        "    found['status'] = git('status', '--porcelain')\n"
        "print(json.dumps(found))"
    )
    found = in_repository.kernel.json(code)
    if found is None:
        pytest.skip("git is not in the sandbox")
    if "status" not in found:
        # Apple's /usr/bin/git reads the developer tools, which are outside the folders that the macOS profile allows.
        pytest.skip(f"git does not start in the sandbox: {found['version'][1].strip()}")
    assert found["status"] == [0, ""]


# Last of the tests that share the kernel: without a read-only .git, the rename would take it away from them.
@needs_sandbox
def test_a_cell_cannot_move_the_git_folder_of_the_notebooks_folder_away(in_repository):
    # With .git moved away, the kernel could write a new one.
    result = in_repository.kernel.run("import os\n" + attempt("os.rename('.git', '.git-moved')"))
    assert result["stdout"].strip() in ("OSError", "PermissionError")
    assert (in_repository.folder / ".git" / "config").exists()


@needs_sandbox
def test_refuses_a_notebooks_folder_that_leads_out_of_the_servers_folder(folders):
    root = folders.root / "server"
    (root / "project").mkdir(parents=True)
    outside = folders.root / "outside"
    outside.mkdir()
    # As a sandboxed kernel in project/ can make it.
    sub = root / "project" / "sub"
    sub.symlink_to(outside, target_is_directory=True)
    manager = server_kernels(folders, root)
    before = private_folders(folders)
    try:
        with pytest.raises(SandboxUnavailable) as raised:
            manager.start_kernel(kernel_name=NAME, cwd=str(sub))
    finally:
        manager.shutdown_all(now=True)
    assert str(raised.value) == (
        f"The sandboxed kernel mounts the notebook's folder, and {sub} leads to {outside.resolve()}, outside the "
        f"Jupyter server's folder {root}. Move the notebook into a folder of its own."
    )
    assert private_folders(folders) == before


@needs_sandbox
def test_a_notebooks_folder_that_leads_to_another_folder_inside_the_servers_folder_starts(folders):
    root = folders.root / "server-with-data"
    (root / "project").mkdir(parents=True)
    (root / "data").mkdir()
    sub = root / "project" / "sub"
    sub.symlink_to(root / "data", target_is_directory=True)
    started = ServerSandboxed(folders, root, sub)
    try:
        assert started.run("open('from-kernel.txt', 'w').write('x')")["status"] == "ok"
    finally:
        started.close()
    assert (root / "data" / "from-kernel.txt").read_text() == "x"


@needs_sandbox
def test_a_servers_folder_reached_through_a_link_starts_its_notebooks(folders):
    real = folders.root / "server-real"
    (real / "project").mkdir(parents=True)
    root = folders.root / "server-link"
    root.symlink_to(real, target_is_directory=True)
    started = ServerSandboxed(folders, root, root / "project")
    try:
        assert started.run("print(6 * 7)")["stdout"].strip() == "42"
    finally:
        started.close()


@needs_sandbox
def test_a_kernel_manager_that_holds_no_servers_folder_starts_the_kernel_as_before(folders):
    # Plain jupyter_client gives no server's folder, so a folder that leads out of its project starts.
    project = folders.root / "plain"
    project.mkdir()
    outside = folders.root / "plain-outside"
    outside.mkdir()
    sub = project / "sub"
    sub.symlink_to(outside, target_is_directory=True)
    started = Sandboxed(SimpleNamespace(notebook=sub, runtime=folders.runtime, cache=folders.cache))
    try:
        assert started.run("print(6 * 7)")["stdout"].strip() == "42"
    finally:
        started.close()


# With bubblewrap the provisioner runs "/usr/bin/true --help", a program that Windows does not have.
@pytest.mark.parametrize("system", [pytest.param(bwrap, marks=posix), seatbelt], ids=["bubblewrap", "Seatbelt"])
def test_a_link_at_the_servers_connection_file_is_removed_before_jupyter_client_writes_it(
    system, tmp_path, monkeypatch
):
    # At a restart jupyter_client puts the real path of kernel.json into the kernel's command, which the sandbox reads.
    private = tmp_path / "private"
    private.mkdir()
    (tmp_path / "secret.txt").write_text("not for the kernel")
    (private / "kernel.json").symlink_to(tmp_path / "secret.txt")
    notebook = tmp_path / "project"
    notebook.mkdir()
    left = []

    async def jupyter_clients_pre_launch(self, **kwargs):
        left.append(os.path.lexists(private / "kernel.json"))
        raise Stopped

    monkeypatch.setattr(LocalProvisioner, "pre_launch", jupyter_clients_pre_launch)
    monkeypatch.setattr(SandboxProvisioner, "_backend", lambda self: (system, "/usr/bin/true"))
    spec = KernelSpecManager(kernel_dirs=[str(KERNELS)]).get_kernel_spec(NAME)
    sandbox = SandboxProvisioner(kernel_id="k", kernel_spec=spec)
    # The private folder of a kernel that started once, as at a restart.
    sandbox._private = private
    # No plugin for async tests: the Sandbox workflow installs pytest, ipykernel and jupyter_client alone.
    with pytest.raises(Stopped):
        asyncio.run(sandbox.pre_launch(cwd=str(notebook)))
    assert left == [False]

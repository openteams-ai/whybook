"""The Landlock backend (kernel_sandbox/landlock.py) and the script that applies its rules (landlock_exec.py).

The tests of the rules run on any system. The tests that run landlock_exec.py
skip where this Linux kernel has no Landlock that can refuse TCP. Kernels
under Landlock run the tests of a running kernel in test_sandbox.py.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from jupyter_client import MultiKernelManager
from jupyter_client.kernelspec import KernelSpecManager
from traitlets.config import Config

from kernel_sandbox import SandboxUnavailable, landlock, landlock_exec
from kernel_sandbox import provisioner as provisioner_module
from kernel_sandbox.policy import Policy

from .test_sandbox import KERNELS, NAME, cannot_sandbox, folders, policy, posix, private_folders, provisioner
from .test_sandbox_folder import ServerKernels

CANNOT_LANDLOCK = cannot_sandbox("landlock") if sys.platform.startswith("linux") else "Landlock runs on Linux"
needs_landlock = pytest.mark.skipif(CANNOT_LANDLOCK is not None, reason=f"No Landlock: {CANNOT_LANDLOCK}")


def outside_policy(tmp_path: Path) -> Policy:
    """The policy of test_sandbox.py, with the Python environment outside the notebook's folder only."""
    rules = policy(tmp_path)
    rules.read_only = [tmp_path / "python"]
    return rules


@posix
def test_landlock_rules(tmp_path):
    rules = outside_policy(tmp_path)
    found = landlock.rules(rules)
    notebook = str(tmp_path / "home" / "work" / "analysis")
    # The notebook's folder at its real path, the cache folder and the private folder, read-write.
    assert ["rw", notebook] in found
    assert ["rw", str(tmp_path / "home" / ".cache" / "kernel-sandbox")] in found
    assert ["rw", str(rules.private)] in found
    # The system and the Python environment, read-only; /proc, readable.
    assert ["ro", "/usr"] in found and ["ro", "/etc"] in found
    assert ["ro", str(tmp_path / "python")] in found
    assert ["proc", "/proc"] in found
    # No right on the home folder itself.
    assert not [rule for rule in found if rule[1] == str(tmp_path / "home")]
    argv = landlock.command("/usr/bin/python3", rules)
    assert argv[:4] == ["/usr/bin/python3", "-I", "-S", str(landlock.LAUNCHER)] and argv[-1] == "--"


@posix
def test_landlock_refuses_an_environment_inside_the_notebooks_folder(tmp_path):
    # A rule only adds rights: the .venv inside the writable folder would be writable.
    with pytest.raises(SandboxUnavailable, match=r"cannot keep .*\.venv read-only under Landlock"):
        landlock.rules(policy(tmp_path))


def test_a_landlock_that_cannot_refuse_tcp_is_refused(monkeypatch):
    monkeypatch.setattr(landlock_exec, "abi", lambda: 3)
    with pytest.raises(SandboxUnavailable, match="Landlock ABI 3, which cannot refuse network connections"):
        landlock.find(sys.executable)


def test_a_system_without_landlock_says_how_to_use_bubblewrap(monkeypatch):
    monkeypatch.setattr(landlock_exec, "abi", lambda: 0)
    with pytest.raises(SandboxUnavailable, match='set c.SandboxProvisioner.linux_sandbox to "bubblewrap"'):
        landlock.find(sys.executable)


@needs_landlock
def test_landlock_names_the_checked_folder_by_its_descriptor(tmp_path):
    rules = outside_policy(tmp_path)
    notebook = tmp_path / "home" / "work" / "analysis"
    descriptor = os.open(notebook, os.O_PATH | os.O_DIRECTORY)
    try:
        rules.descriptors = {notebook: descriptor}
        argv = landlock.command(sys.executable, rules)
        assert ["rw", descriptor] in landlock.rules(rules)
        assert landlock.passed_descriptors(argv, rules.descriptors) == [descriptor]
    finally:
        os.close(descriptor)


@needs_landlock
def test_the_launcher_lets_the_command_write_the_notebooks_folder_alone(tmp_path):
    rules = outside_policy(tmp_path)
    notebook = tmp_path / "home" / "work" / "analysis"
    script = f"echo x > {notebook}/inside.txt; echo x > {tmp_path}/home/beside.txt"
    run = subprocess.run(
        [*landlock.command(sys.executable, rules), "/bin/sh", "-c", script], capture_output=True, text=True
    )
    assert (notebook / "inside.txt").exists()
    assert not (tmp_path / "home" / "beside.txt").exists()
    assert "Permission denied" in run.stderr


@needs_landlock
def test_the_launcher_closes_the_descriptors_that_its_rules_name(tmp_path):
    rules = outside_policy(tmp_path)
    notebook = tmp_path / "home" / "work" / "analysis"
    descriptor = os.open(notebook, os.O_PATH | os.O_DIRECTORY)
    try:
        rules.descriptors = {notebook: descriptor}
        argv = landlock.command(sys.executable, rules)
        # Where each descriptor of the command leads.
        script = 'for fd in /proc/self/fd/*; do readlink "$fd"; done; true'
        run = subprocess.run(
            [*argv, "/bin/sh", "-c", script], capture_output=True, text=True, pass_fds=[descriptor], check=True
        )
    finally:
        os.close(descriptor)
    assert run.stdout.strip()
    assert str(notebook) not in run.stdout.splitlines()


@needs_landlock
def test_a_launcher_that_cannot_apply_a_rule_says_which(tmp_path):
    argv = [sys.executable, "-I", "-S", str(landlock.LAUNCHER), '[["ro", "/no/such/folder"]]', "--", "/bin/true"]
    run = subprocess.run(argv, capture_output=True, text=True)
    assert run.returncode == 1
    message = landlock.diagnose(run.stderr, sys.executable)
    assert (
        message == "Landlock could not start the sandboxed kernel: landlock: No such file or directory: /no/such/folder"
    )


@needs_landlock
def test_a_git_folder_in_the_notebooks_folder_stops_a_start_under_landlock(folders):
    git = folders.notebook / "repository" / ".git"
    (git / "hooks").mkdir(parents=True)
    spec = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    settings = Config({"SandboxProvisioner": {"linux_sandbox": "landlock", "cache_dir": str(folders.cache)}})
    manager = MultiKernelManager(kernel_spec_manager=spec, config=settings)
    before = private_folders(folders)
    with pytest.raises(SandboxUnavailable, match=r"cannot keep .*/repository/\.git read-only under Landlock"):
        manager.start_kernel(kernel_name=NAME, cwd=str(git.parent))
    assert private_folders(folders) == before


@needs_landlock
def test_a_notebooks_folder_swapped_for_a_link_after_the_checks_gives_no_rights_where_the_link_leads(
    folders, monkeypatch
):
    root = folders.root / "swap-server"
    sub = root / "project" / "sub"
    sub.mkdir(parents=True)
    checked = root / "project" / "sub-checked"
    outside = folders.root / "swap-outside"
    outside.mkdir()
    (outside / "id_key").write_text("a private key of the analyst")
    made = provisioner_module.make_private_folder

    def swapped_then_made() -> Path:
        # Where a sandboxed kernel in project/ would make the swap: right after the checks.
        sub.rename(checked)
        sub.symlink_to(outside)
        return made()

    monkeypatch.setattr(provisioner_module, "make_private_folder", swapped_then_made)
    settings = Config({"SandboxProvisioner": {"linux_sandbox": "landlock", "cache_dir": str(folders.cache)}})
    specs = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    km, _, _ = ServerKernels(root_dir=str(root), kernel_spec_manager=specs, config=settings).pre_start_kernel(NAME, {})
    try:
        cmd, kw = km.pre_start_kernel(cwd=str(sub), env=dict(os.environ))
        prefix = cmd[: cmd.index("--") + 1]
        script = f"cat {outside}/id_key; echo x > {sub}/through-the-link; echo x > {checked}/in-the-checked-folder"
        seen = subprocess.run(
            [*prefix, "/bin/sh", "-c", script], pass_fds=kw.get("pass_fds", ()), capture_output=True, text=True
        )
    finally:
        km.cleanup_resources()
    assert "a private key" not in seen.stdout
    assert sorted(os.listdir(outside)) == ["id_key"]
    # The rights stay with the folder that was checked, wherever it moved.
    assert (checked / "in-the-checked-folder").exists(), seen.stderr

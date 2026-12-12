"""Folders that a sandboxed kernel must not get, and the paths that the macOS profile names.

A notebook's folder is mounted read-write as a whole. A folder that holds the cache folder of the
sandboxed kernels, or that lies inside Jupyter's runtime folder, would give its kernel a folder that
other kernels write or read their keys from: the provisioner refuses both, as it refuses a folder that
holds the runtime folder. On macOS the profile names paths, and no descriptor keeps a folder: it names
the paths as the provisioner checked them, so that a link put in a folder's place after the check
gives the kernel nothing.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from jupyter_client import MultiKernelManager
from jupyter_client.kernelspec import KernelSpecManager
from traitlets.config import Config

from kernel_sandbox import SandboxUnavailable, seatbelt
from kernel_sandbox.policy import Policy
from kernel_sandbox.provisioner import repository_of

from .test_sandbox import KERNELS, NAME, posix, provisioner


def manager(**settings):
    spec = KernelSpecManager(kernel_dirs=[str(KERNELS)])
    return MultiKernelManager(kernel_spec_manager=spec, config=Config({"SandboxProvisioner": settings}))


def test_refuses_a_notebooks_folder_that_holds_the_cache_folder_of_sandboxed_kernels(tmp_path, monkeypatch):
    # Every sandboxed kernel writes the cache folder: a kernel whose folder holds it can put a link in its place.
    monkeypatch.setenv("JUPYTER_RUNTIME_DIR", str(tmp_path / "runtime"))
    project = tmp_path / "project"
    cache = project / ".cache" / "kernel-sandbox"
    cache.mkdir(parents=True)
    with pytest.raises(SandboxUnavailable, match="holds the cache folder of the sandboxed kernels"):
        manager(cache_dir=str(cache)).start_kernel(kernel_name=NAME, cwd=str(project))


def test_refuses_a_notebooks_folder_inside_jupyters_runtime_folder(tmp_path, monkeypatch):
    # The private folders of the other sandboxed kernels, with their keys, are in the runtime folder.
    runtime = tmp_path / "runtime"
    project = runtime / "kernel-sandbox" / "notebooks"
    project.mkdir(parents=True)
    monkeypatch.setenv("JUPYTER_RUNTIME_DIR", str(runtime))
    with pytest.raises(SandboxUnavailable, match="is inside"):
        manager(cache_dir=str(tmp_path / "cache")).start_kernel(kernel_name=NAME, cwd=str(project))
    assert [path.name for path in (runtime / "kernel-sandbox").iterdir()] == ["notebooks"]


def checked_policy(tmp_path: Path) -> tuple[Policy, Path, Path]:
    """The rules of a kernel in project/sub with a .git, as the provisioner makes them after its checks, and the folder outside."""
    real = tmp_path / "project" / "sub"
    (real / ".git").mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    repository = repository_of(real)
    policy = Policy(
        workdir=real,
        read_write=[real, tmp_path / "cache", tmp_path / "private"],
        read_only=[*repository],
        private=tmp_path / "private",
        home=tmp_path / "home",
        env={},
        executable="/usr/bin/python3",
        checked=(real, *repository),
    )
    return policy, real, outside


@posix
def test_the_profile_names_the_notebooks_folder_that_was_checked_after_a_link_takes_its_place(tmp_path):
    policy, real, outside = checked_policy(tmp_path)
    os.rename(real, tmp_path / "moved")
    real.symlink_to(outside)
    _, parameters = seatbelt.profile(policy)
    assert str(real) in parameters.values()
    assert str(outside) not in parameters.values()


@posix
def test_the_profile_names_the_git_folder_that_was_checked_after_a_link_takes_its_place(tmp_path):
    policy, real, _ = checked_policy(tmp_path)
    os.rename(real / ".git", real / "git-moved")
    (real / ".git").symlink_to("..")
    text, parameters = seatbelt.profile(policy)
    read_only = {name: path for name, path in parameters.items() if name.startswith("READ")}
    # The rule that denies writes names .git itself, and the folder above, where the link leads, is not readable as a whole.
    assert list(read_only.values()) == [str(real / ".git")]
    assert all(f'(subpath (param "{name}"))' in text for name in read_only)

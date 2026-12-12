"""What only the Windows sandbox has: the policy that psec_exec.py encodes, its rules, the command of a Python kernel, how the kernel ends, the user's own packages, and the folders that it refuses.

The other tests of a running kernel on Windows are the shared ones of
test_sandbox.py. The tests here marked `windows` skip where Windows has no
process security environment that serves a kernel. The others run on any system.
"""

from __future__ import annotations

import json
import os
import site
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from jupyter_client import KernelManager, MultiKernelManager
from jupyter_client.kernelspec import KernelSpecManager
from traitlets.config import Config

from kernel_sandbox import SandboxUnavailable, psec, psec_exec
from kernel_sandbox.policy import Policy, resolved

from .test_sandbox import CANNOT, KERNELS, NAME, Sandboxed, folders, provisioner
from .test_sandbox_layouts import checked_policy

# A Windows whose process security environment serves a kernel.
SERVES = sys.platform == "win32" and CANNOT is None
windows = pytest.mark.skipif(
    not SERVES, reason=f"No process security environment: {CANNOT}" if sys.platform == "win32" else "the process security environment is part of Windows 11"
)

# The slots of ProcessSecurityEnvironment.fbs, written out again from the schema, so that a wrong slot in psec_exec.py shows.
ROOT = {"version": 0, "capabilities": 1, "disallow_win32k_system_calls": 2, "ui_restrictions": 3, "fs_read_write": 4, "fs_read_only": 5, "fs_deny": 6, "network_policy": 7}
NETWORK = {"proxy": 0, "egress": 1, "allowed_appcontainer_peer": 2, "ingress": 3}
EGRESS = {"default_action": 0, "allow": 1, "deny": 2}


def field(data: bytes, table: int, slot: int) -> int | None:
    """Where the field in `slot` of the table at `table` lies, or None when the buffer leaves it out."""
    vtable = table - struct.unpack_from("<i", data, table)[0]
    size = struct.unpack_from("<H", data, vtable)[0]
    if 4 + 2 * slot >= size:
        return None
    offset = struct.unpack_from("<H", data, vtable + 4 + 2 * slot)[0]
    return table + offset if offset else None


def follow(data: bytes, at: int) -> int:
    return at + struct.unpack_from("<I", data, at)[0]


def string(data: bytes, at: int) -> str:
    start = follow(data, at)
    length = struct.unpack_from("<I", data, start)[0]
    assert data[start + 4 + length] == 0, "a string ends with a zero byte"
    return data[start + 4 : start + 4 + length].decode()


def strings(data: bytes, at: int) -> list[str]:
    start = follow(data, at)
    count = struct.unpack_from("<I", data, start)[0]
    return [string(data, start + 4 + 4 * index) for index in range(count)]


def test_the_policy_is_a_flatbuffer_of_the_schema():
    rules = {"read_write": [r"C:\Users\me\work\analysis", r"C:\Users\me\AppData\Local\kernel-sandbox"], "read_only": [r"C:\Python312"]}
    data = psec_exec.encode(psec_exec.policy(rules))
    assert data[4:8] == b"PSEC"
    root = struct.unpack_from("<I", data, 0)[0]
    assert root % 8 == 0, "the table that holds a 64-bit field is aligned for it"
    assert struct.unpack_from("<HH", data, field(data, root, ROOT["version"])) == (1, 0)
    assert string(data, field(data, root, ROOT["capabilities"])) == "networkLoopback"
    ui = field(data, root, ROOT["ui_restrictions"])
    assert ui % 8 == 0
    assert struct.unpack_from("<Q", data, ui)[0] == 0x3FF
    # Absent fields take the schema's defaults: win32k allowed, nothing denied.
    assert field(data, root, ROOT["disallow_win32k_system_calls"]) is None
    assert field(data, root, ROOT["fs_deny"]) is None
    assert strings(data, field(data, root, ROOT["fs_read_write"])) == rules["read_write"]
    assert strings(data, field(data, root, ROOT["fs_read_only"])) == rules["read_only"]
    network = follow(data, field(data, root, ROOT["network_policy"]))
    assert string(data, field(data, network, NETWORK["allowed_appcontainer_peer"])) == "MXC-Loopback"
    assert field(data, network, NETWORK["proxy"]) is None
    assert field(data, network, NETWORK["ingress"]) is None
    egress = follow(data, field(data, network, NETWORK["egress"]))
    action = field(data, egress, EGRESS["default_action"])
    assert action is None or data[action] == 0, "egress is denied by default"
    assert field(data, egress, EGRESS["allow"]) is None


def test_the_rules_keep_a_git_read_only_inside_the_notebooks_folder(tmp_path):
    notebook = tmp_path / "work" / "analysis"
    (notebook / ".git").mkdir(parents=True)
    environment = tmp_path / "python"
    environment.mkdir()
    cache = tmp_path / "cache"
    private = tmp_path / "runtime" / "k1"
    for folder in (cache, private):
        folder.mkdir(parents=True)
    policy = Policy(
        workdir=notebook,
        read_write=[notebook, cache, private],
        read_only=[environment, notebook / ".git"],
        private=private,
        home=tmp_path,
        env={},
        executable=str(environment / "python.exe"),
    )
    rules = psec.rules(policy)
    assert set(rules["read_write"]) == {str(resolved(path)) for path in (notebook, cache, private)}
    assert set(rules["read_only"]) == {str(resolved(path)) for path in (environment, notebook / ".git")}
    launcher = psec.command(sys.executable, policy)
    assert launcher[1:4] == ["-I", "-S", str(psec.LAUNCHER)]
    assert json.loads(launcher[4]) == rules
    assert launcher[-1] == "--"


def test_the_rules_name_the_notebooks_folder_that_was_checked_after_a_link_takes_its_place(tmp_path):
    policy, real, outside = checked_policy(tmp_path)
    os.rename(real, tmp_path / "moved")
    real.symlink_to(outside, target_is_directory=True)
    rules = psec.rules(policy)
    assert str(real) in rules["read_write"]
    assert str(resolved(outside)) not in rules["read_write"]


def test_the_rules_name_the_git_folder_that_was_checked_after_a_link_takes_its_place(tmp_path):
    policy, real, _ = checked_policy(tmp_path)
    os.rename(real / ".git", real / "git-moved")
    (real / ".git").symlink_to("..", target_is_directory=True)
    # Resolved again, .git would make the folder above the notebook's folder readable.
    assert psec.rules(policy)["read_only"] == [str(real / ".git")]


def test_a_python_kernel_runs_its_module_through_the_startup_script():
    command = [r"C:\Python312\python.exe", "-Xfrozen_modules=off", "-m", "ipykernel_launcher", "-f", r"C:\rt\k1\kernel.json"]
    assert psec.python_command(command) == [
        r"C:\Python312\python.exe", "-Xfrozen_modules=off", "-c", psec.STARTUP, "ipykernel_launcher", "-f", r"C:\rt\k1\kernel.json"
    ]
    assert psec.python_command([r"C:\Python312\python.exe", "-X", "frozen_modules=off", "-m", "ipykernel_launcher"]) == [
        r"C:\Python312\python.exe", "-X", "frozen_modules=off", "-c", psec.STARTUP, "ipykernel_launcher"
    ]
    compile(psec.STARTUP, "STARTUP", "exec")


@pytest.mark.parametrize(
    "arguments",
    [["kernel.py", "-m", "model"], ["-c", "import kernel", "-m", "model"], ["-Im", "ipykernel_launcher"]],
    ids=["script", "-c", "options together"],
)
def test_a_command_without_a_module_after_known_options_is_left_as_it_is(arguments):
    assert psec.python_command([r"C:\Python312\python.exe", *arguments]) is None


@pytest.mark.skipif(psec_exec.support() is not None, reason="this Windows has a process security environment")
def test_the_launcher_says_when_windows_has_no_process_security_environment():
    run = subprocess.run(
        [sys.executable, "-I", "-S", str(psec.LAUNCHER), "{}", "--", sys.executable, "-c", ""], capture_output=True, text=True
    )
    assert run.returncode == 1
    message = psec.diagnose(run.stderr, sys.executable)
    assert "build 26100.9550 or 26200.9550" in message
    assert "run JupyterLab inside WSL2" in message
    assert "\n" not in message


@windows
def test_a_kernel_that_shuts_down_exits_with_zero(folders):
    manager = KernelManager(
        kernel_name=NAME,
        kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]),
        config=Config({"SandboxProvisioner": {"cache_dir": str(folders.cache)}}),
    )
    manager.start_kernel(cwd=str(folders.notebook))
    client = manager.client()
    client.start_channels()
    try:
        client.wait_for_ready(timeout=60)
        client.execute_interactive("x = 1", timeout=30)
        process = manager.provisioner.process
    finally:
        client.stop_channels()
        manager.shutdown_kernel(now=False)
    # The launcher exits with the kernel's code; Python's own shutdown would give 0xC0000008 in the sandbox.
    assert process.returncode == 0


@windows
@pytest.mark.skipif(not site.ENABLE_USER_SITE, reason="this Python reads no user site, as in a virtual environment")
def test_imports_a_package_that_pip_installed_for_the_user(folders, tmp_path, monkeypatch):
    # pip installs for the user when it cannot write to the environment, as with a Python installed for all users.
    monkeypatch.setenv("APPDATA", str(tmp_path / "Roaming"))
    found = subprocess.run(
        [sys.executable, "-c", "import site; print(site.getusersitepackages())"], capture_output=True, text=True, check=True
    )
    user_site = Path(found.stdout.strip())
    user_site.mkdir(parents=True)
    (user_site / "installed_for_the_user.py").write_text("print('imported')\n")
    started = Sandboxed(folders)
    try:
        assert started.run("import installed_for_the_user")["stdout"].strip() == "imported"
    finally:
        started.close()


@windows
def test_refuses_a_notebook_at_the_root_of_a_drive_without_the_home_folder(folders):
    root = Path(Path(__file__).anchor)
    if root == Path(Path.home().anchor):
        pytest.skip("needs the tests on a drive without the home folder")
    manager = MultiKernelManager(kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]))
    try:
        with pytest.raises(SandboxUnavailable, match="Move the notebook into a folder of its own"):
            manager.start_kernel(kernel_name=NAME, cwd=str(root))
    finally:
        manager.shutdown_all(now=True)


@windows
def test_refuses_the_home_folder_written_as_an_extended_path(folders):
    manager = MultiKernelManager(kernel_spec_manager=KernelSpecManager(kernel_dirs=[str(KERNELS)]))
    try:
        with pytest.raises(SandboxUnavailable, match="Move the notebook into a folder of its own"):
            manager.start_kernel(kernel_name=NAME, cwd="\\\\?\\" + str(Path.home()))
    finally:
        manager.shutdown_all(now=True)


@windows
def test_a_folder_that_only_an_extended_path_can_name_keeps_its_prefix(tmp_path):
    # Without the prefix, Windows drops the trailing dot and names the folder "data".
    (tmp_path / "data").mkdir()
    extended = "\\\\?\\" + str(tmp_path / "data.")
    os.mkdir(extended)
    assert os.path.samefile(resolved(extended), extended)

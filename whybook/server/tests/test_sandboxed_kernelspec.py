"""The kernelspec "Python 3 (sandboxed)" that Whybook installs, and the earlier name of its provisioner.

The sandbox itself is the package kernel-sandbox, with its own repository and
tests.
"""

from __future__ import annotations

import importlib.util
import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from kernel_sandbox import guard, kernelspec

REPO = Path(__file__).resolve().parents[3]
KERNEL = REPO / "jupyter-config" / "kernels" / "python3-sandboxed"
GROUP = "jupyter_client.kernel_provisioners"


def pyproject() -> dict:
    tomllib = pytest.importorskip("tomllib")
    return tomllib.loads((REPO / "pyproject.toml").read_text())


def test_the_kernelspec_names_the_provisioner_and_interrupts_by_message():
    spec = json.loads((KERNEL / "kernel.json").read_text())
    assert spec["display_name"] == "Python 3 (sandboxed)"
    # The provisioner removes the guard, then jupyter_client replaces "python"
    # with the Jupyter server's interpreter.
    assert kernelspec.unguarded(spec["argv"]) == ["python", "-m", "ipykernel_launcher", "-f", "{connection_file}"]
    # The provisioner passes a signal into the sandbox too; the shipped spec
    # keeps message interrupts, and a copy keeps the original's mode.
    assert spec["interrupt_mode"] == "message"
    assert spec["metadata"]["kernel_provisioner"] == {"provisioner_name": "kernel-sandbox"}


def test_a_client_that_ignores_kernel_provisioners_gets_an_error_in_place_of_the_kernel(tmp_path):
    spec = json.loads((KERNEL / "kernel.json").read_text())
    # The command as jupyter_client formats it, with no provisioner to remove the guard.
    argv = [sys.executable, *spec["argv"][1:]]
    argv = [part.replace("{connection_file}", str(tmp_path / "kernel.json")) for part in argv]
    process = subprocess.Popen(argv, cwd=tmp_path, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        process.wait(timeout=20)
    except subprocess.TimeoutExpired:
        process.kill()
    error = process.communicate()[1]
    assert process.returncode == 1
    assert guard.MESSAGE in error


def test_pyproject_installs_the_kernelspec():
    shared = pyproject()["tool"]["hatch"]["build"]["targets"]["wheel"]["shared-data"]
    assert shared["jupyter-config/kernels/python3-sandboxed"] == "share/jupyter/kernels/python3-sandboxed"


def test_copies_written_by_whybook_0_9_still_find_the_provisioner():
    # Their kernel.json names the provisioner "whybook-sandbox".
    assert pyproject()["project"]["entry-points"][GROUP] == {"whybook-sandbox": "kernel_sandbox:SandboxProvisioner"}


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_the_python_icon_is_ipykernels_logo_in_the_box():
    icon = (KERNEL / "logo-svg.svg").read_text()
    assert f'stroke="{kernelspec.EDGE}"' in icon and "python.org/psf/trademarks" in icon
    found = importlib.util.find_spec("ipykernel")
    logo = Path(found.origin).parent / "resources" / "logo-svg.svg" if found else None
    if logo is not None and logo.exists():
        # The logo unaltered, as ipykernel ships it.
        assert kernelspec.logo_href(logo) in icon
    for size in (32, 64):
        assert png_size(KERNEL / f"logo-{size}x{size}.png") == (size, size)

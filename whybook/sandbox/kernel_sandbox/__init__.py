"""Jupyter kernels in the operating system's own sandbox, with the notebook's folder mounted.

`SandboxProvisioner` is a kernel provisioner, registered as `kernel-sandbox`.
The copies of kernelspecs that `python -m kernel_sandbox <kernel name>`
writes (`kernelspec.py`) name it, such as "R 4.4.3 (xr, sandboxed)". It runs
the kernel under bubblewrap on Linux (`bwrap.py`), or under Landlock when it is
set to (`landlock.py`), and under Seatbelt on macOS (`seatbelt.py`).
`policy.py` holds what they enforce.
"""

from .policy import SandboxUnavailable
from .provisioner import SandboxProvisioner

__all__ = ["SandboxProvisioner", "SandboxUnavailable"]

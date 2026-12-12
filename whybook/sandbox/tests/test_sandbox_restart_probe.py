"""Debug probe for the restart failure on Windows: remove before merging."""

from __future__ import annotations

import os

import pytest

from .test_sandbox import Sandboxed, folders, provisioner
from .test_sandbox_windows import windows

ATTEMPTS = range(20)
CHANNELS = ("shell", "iopub", "stdin", "control", "hb")


def kill(started, client) -> None:
    started.km.restart_kernel(now=True)


def shutdown_request(started, client) -> None:
    started.km.restart_kernel(now=False)


def kernel_ends_first(started, client) -> None:
    client.execute("import ctypes\nctypes.WinDLL('kernel32').TerminateProcess(ctypes.c_void_p(-1), 9)")
    started.km.provisioner.process.wait(timeout=30)
    started.km.restart_kernel(now=True)


@pytest.fixture(scope="module", params=[kill, shutdown_request, kernel_ends_first], ids=lambda how: how.__name__)
def restarted(request, folders):
    started = Sandboxed(folders)
    started.kc.stop_channels()
    yield started, request.param
    started.close()


def without_other_end(channels: dict[int, str]) -> list[str]:
    import psutil

    connections = [c for c in psutil.net_connections("tcp") if c.laddr and c.raddr]
    ends = {(c.laddr.port, c.raddr.port) for c in connections}
    return sorted(
        f"{channels[c.raddr.port]} from {c.laddr.port}"
        for c in connections
        if c.pid == os.getpid()
        and c.raddr.port in channels
        and c.status == psutil.CONN_ESTABLISHED
        and (c.raddr.port, c.laddr.port) not in ends
    )


@windows
@pytest.mark.parametrize("attempt", ATTEMPTS)
def test_a_client_gets_a_reply_after_a_restart(restarted, attempt):
    started, how = restarted
    client = started.km.client()
    client.start_channels()
    try:
        client.wait_for_ready(timeout=30)
        how(started, client)
        try:
            client.wait_for_ready(timeout=20)
        except RuntimeError:
            info = started.km.get_connection_info()
            lonely = without_other_end({info[f"{name}_port"]: name for name in CHANNELS})
            fresh = started.km.client()
            fresh.start_channels()
            try:
                fresh.wait_for_ready(timeout=10)
                answer = "yes"
            except RuntimeError:
                answer = "no"
            finally:
                fresh.stop_channels()
            pytest.fail(f"no reply in 20 s; without another end: {lonely}; a new client gets a reply: {answer}")
    finally:
        client.stop_channels()

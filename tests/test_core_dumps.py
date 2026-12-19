"""Core dumps are disabled inside the server process, before anything else runs.

`run-hardened.sh` used to do this with `ulimit -c 0` before exec'ing the venv. A
server started from its console script, with no wrapper, has to do it itself.
"""

import argparse
import subprocess
import sys

import pytest

from homelab_ops_mcp import server

_CHILD = """
import resource, subprocess
from homelab_ops_mcp.server import _disable_core_dumps
_disable_core_dumps()
print(resource.getrlimit(resource.RLIMIT_CORE))
shell = subprocess.run(["bash", "-c", "ulimit -c; ulimit -Hc"], capture_output=True, text=True)
print(shell.stdout)
"""


def test_limit_is_zero_soft_and_hard_and_inherited():
    """Run in a child: setting the hard limit to 0 can't be undone in this process."""
    out = subprocess.run(
        [sys.executable, "-I", "-c", _CHILD], capture_output=True, text=True, check=True
    ).stdout.split()
    assert out[:2] == ["(0,", "0)"]
    # a run_command child sees 0, and its hard limit stops it raising the soft one
    assert out[2:] == ["0", "0"]


def test_main_disables_core_dumps_before_parsing_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(server, "_disable_core_dumps", lambda: calls.append("core"))

    def parse_args(self, *a, **k):
        calls.append("argparse")
        raise SystemExit(2)

    monkeypatch.setattr(argparse.ArgumentParser, "parse_args", parse_args)
    with pytest.raises(SystemExit):
        server.main()
    assert calls == ["core", "argparse"]


@pytest.mark.parametrize("exc", [OSError("not permitted"), ValueError("bad limit")])
def test_a_limit_that_cannot_be_set_warns_and_carries_on(monkeypatch, recorder, exc):
    def refuse(*a):
        raise exc

    monkeypatch.setattr(server.resource, "setrlimit", refuse)
    server._disable_core_dumps()
    (warned,) = recorder.of("server.core_limit_failed")
    assert str(exc) in warned["error"]

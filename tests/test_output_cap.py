"""Tests for the per-stream output cap on run_command."""

import contextlib
import os
import time

import psutil
import pytest

from homelab_ops_mcp.server import (
    _DEFAULT_OUTPUT_LIMIT,
    _OUTPUT_LIMIT_ENV_VAR,
    _output_limit,
    run_command,
)


@pytest.fixture()
def small_cap(monkeypatch):
    """A cap small enough to breach quickly, but larger than a chunk boundary."""
    monkeypatch.setenv(_OUTPUT_LIMIT_ENV_VAR, "1000")
    return 1000


# --- _output_limit ------------------------------------------------------------
def test_limit_defaults_to_one_mib(monkeypatch):
    monkeypatch.delenv(_OUTPUT_LIMIT_ENV_VAR, raising=False)
    assert _output_limit() == _DEFAULT_OUTPUT_LIMIT == 1024 * 1024


def test_limit_read_from_env(monkeypatch):
    monkeypatch.setenv(_OUTPUT_LIMIT_ENV_VAR, "4096")
    assert _output_limit() == 4096


@pytest.mark.parametrize("bad", ["nonsense", "1.5", "0", "-1", "  "])
def test_limit_falls_back_on_bad_values(monkeypatch, bad):
    monkeypatch.setenv(_OUTPUT_LIMIT_ENV_VAR, bad)
    assert _output_limit() == _DEFAULT_OUTPUT_LIMIT


# --- under the cap: unchanged behaviour ---------------------------------------
def test_short_output_is_passed_through_untouched(small_cap):
    r = run_command("echo hello")
    assert r["stdout"] == "hello\n"
    assert r["truncated"] is False
    assert "[truncated" not in r["stdout"]


def test_output_just_under_the_cap_is_not_flagged(small_cap):
    r = run_command(f"printf 'x%.0s' $(seq 1 {small_cap - 1})")
    assert len(r["stdout"]) == small_cap - 1
    assert r["truncated"] is False


def test_truncated_field_present_on_every_success(small_cap):
    """Absence of the field is not the same as false — an agent must be able to read it."""
    assert run_command("true")["truncated"] is False


# --- over the cap -------------------------------------------------------------
def test_stdout_over_cap_is_truncated_and_flagged(small_cap):
    r = run_command("yes | head -c 5000000")
    assert r["truncated"] is True
    assert "[truncated" in r["stdout"]
    assert str(small_cap) in r["stdout"]
    # the captured payload itself stops at the cap; the marker is appended after
    payload = r["stdout"].split("\n[truncated")[0]
    assert len(payload.encode()) == small_cap


def test_stderr_capped_independently_of_stdout(small_cap):
    r = run_command("yes | head -c 5000000 1>&2")
    assert r["truncated"] is True
    assert "[truncated" in r["stderr"]
    assert "[truncated" not in r["stdout"]


def test_stdout_capped_independently_of_stderr(small_cap):
    r = run_command("yes | head -c 5000000")
    assert "[truncated" in r["stdout"]
    assert "[truncated" not in r["stderr"]


def test_cap_bounds_what_the_server_holds(small_cap):
    """The point of the cap: a huge command does not land whole in memory."""
    r = run_command("yes | head -c 20000000")
    assert len(r["stdout"].encode()) < small_cap + 200


def test_truncation_is_logged(recorder, small_cap):
    run_command("yes | head -c 5000000")
    (kw,) = recorder.of("run_command.truncated")
    assert kw["limit_bytes"] == small_cap


def test_no_truncation_event_when_under_the_cap(recorder, small_cap):
    run_command("echo hi")
    assert recorder.of("run_command.truncated") == []


# --- the process is reaped ----------------------------------------------------
def _gone_soon(pid: int, within: float = 2.0) -> bool:
    """True once ``pid`` no longer exists or is a zombie, polling up to ``within`` s.

    Looked up by pid, not as a descendant of this process: once bash is killed its
    children are reparented away from pytest, so a descendant scan cannot see a
    survivor and passes whether or not the group kill happened.
    """
    end = time.monotonic() + within
    while time.monotonic() < end:
        try:
            if psutil.Process(pid).status() == psutil.STATUS_ZOMBIE:
                return True
        except psutil.NoSuchProcess:
            return True
        time.sleep(0.05)
    return False


@pytest.fixture()
def leftover():
    """Pids a test started in the background; any still running are killed after it."""
    pids: list[int] = []
    yield pids
    for pid in pids:
        with contextlib.suppress(psutil.NoSuchProcess):
            psutil.Process(pid).kill()


def _first_pid(text: str) -> int:
    return int(text.split()[0])


def test_breaching_process_is_reaped(small_cap, leftover):
    """No orphan is left behind — the whole group goes, not just bash."""
    r = run_command("sleep 30 & echo $! >&2; yes")
    assert r["truncated"] is True
    pid = _first_pid(r["stderr"])
    leftover.append(pid)
    assert _gone_soon(pid), f"background job {pid} survived the cap breach"


def test_unbounded_writer_is_killed_not_waited_on(small_cap):
    """A command that would never finish on its own still returns at the cap."""
    started = time.monotonic()
    r = run_command("yes", timeout=25)
    assert r["truncated"] is True
    assert time.monotonic() - started < 20, "did not stop at the cap"


def test_no_zombie_left_behind(small_cap):
    run_command("yes | head -c 5000000")
    me = psutil.Process(os.getpid())
    zombies = [c for c in me.children(recursive=True) if c.status() == psutil.STATUS_ZOMBIE]
    assert zombies == []


# --- timeout still works, and now reaps the whole group ----------------------
def test_timeout_still_reported(small_cap):
    r = run_command("sleep 5", timeout=1)
    assert r["exit_code"] == -1
    assert "timed out" in r["stderr"]


def test_timeout_reaps_grandchildren(small_cap, leftover):
    """bash's own children used to survive the timeout kill."""
    r = run_command("sleep 30 & echo $!; sleep 30", timeout=1)
    assert r["exit_code"] == -1
    pid = _first_pid(r["stdout"])
    leftover.append(pid)
    assert _gone_soon(pid), f"background job {pid} survived the timeout"


def test_timeout_returns_partial_output(small_cap):
    r = run_command("echo partial; sleep 5", timeout=1)
    assert r["exit_code"] == -1
    assert r["stdout"] == "partial\n"


# --- bash has exited, a job it backgrounded has not -----------------------------
def test_background_job_does_not_hold_the_call_to_the_deadline(small_cap, leftover):
    """bash prints and exits at once, but the job it started holds the pipes open.
    The call used to wait for pipe EOF, report a timeout and kill the job."""
    started = time.monotonic()
    r = run_command("sleep 30 & echo $!; echo started", timeout=10)
    elapsed = time.monotonic() - started
    pid = _first_pid(r["stdout"])
    leftover.append(pid)
    assert elapsed < 2, f"returned after {elapsed:.1f}s"
    assert r["exit_code"] == 0
    assert "started" in r["stdout"]
    assert "timed out" not in r["stderr"]
    assert r["error"] is None


def test_background_job_is_left_running(small_cap, leftover):
    """The command finished from the caller's view; the job it started is not killed."""
    r = run_command("sleep 30 & echo $!", timeout=10)
    pid = _first_pid(r["stdout"])
    leftover.append(pid)
    assert psutil.Process(pid).status() != psutil.STATUS_ZOMBIE


def test_background_job_left_running_is_logged(recorder, small_cap, leftover):
    """Leaving a job is recorded per call: by group and class, never command text."""
    r = run_command("sleep 30 & echo $!", timeout=10)
    pid = _first_pid(r["stdout"])
    leftover.append(pid)
    [event] = recorder.of("run_command.background_left")
    assert event["pgid"] == os.getpgid(pid)
    assert event["verb_class"] == "other"
    assert "command" not in event
    assert "sleep" not in repr(event)


def test_nothing_left_nothing_logged(recorder, small_cap):
    run_command("echo hi")
    assert recorder.of("run_command.background_left") == []


def test_cap_breach_after_bash_exits_kills_the_group(small_cap, leftover):
    """bash has been reaped when the job breaches the cap during the drain. The group
    used to be looked up from bash's pid, which no longer resolves, so the job lived.
    It ignores SIGPIPE, so closing the pipes does not end it either."""
    r = run_command(
        "(trap '' PIPE; sleep 0.3; while :; do echo xxxxxxxxxxxxxxxx 2>/dev/null; done) & echo $!",
        timeout=10,
    )
    pid = _first_pid(r["stdout"])
    leftover.append(pid)
    assert r["truncated"] is True
    assert _gone_soon(pid), f"background job {pid} survived a cap breach after bash exited"


def test_background_job_keeps_bash_exit_code(small_cap, leftover):
    r = run_command("sleep 30 & echo $!; exit 3", timeout=10)
    leftover.append(_first_pid(r["stdout"]))
    assert r["exit_code"] == 3


def test_output_bash_wrote_last_is_still_collected(small_cap, leftover):
    r = run_command("sleep 30 & echo $!; sleep 0.3; echo late", timeout=10)
    leftover.append(_first_pid(r["stdout"]))
    assert r["stdout"].endswith("late\n")


def test_timeout_logged_when_bash_itself_is_still_running(recorder, small_cap, leftover):
    r = run_command("sleep 30 & echo $!; sleep 30", timeout=1)
    leftover.append(_first_pid(r["stdout"]))
    assert len(recorder.of("run_command.timeout")) == 1


# --- interaction with the default cap ----------------------------------------
def test_default_cap_allows_a_normal_sized_read(monkeypatch, tmp_path):
    monkeypatch.delenv(_OUTPUT_LIMIT_ENV_VAR, raising=False)
    target = tmp_path / "big.txt"
    target.write_text("line\n" * 20000)  # 100 KB, well under 1 MiB
    r = run_command(f"cat {target}", cwd=str(tmp_path))
    assert r["truncated"] is False
    assert len(r["stdout"]) == 100000

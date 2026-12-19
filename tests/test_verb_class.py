"""`verb_class` on run_command: the classifier, and the text that must not leak.

The command string is captured at DEBUG only, deliberately. This build adds a
bounded classification at INFO so a repo write through `run_command` is visible
without publishing what was typed. The negative assertion is the point of the
file — a test that only checks the class is present would pass happily while the
command text leaked alongside it.
"""

import json

import pytest

from homelab_ops_mcp import logging as hlog
from homelab_ops_mcp import server
from homelab_ops_mcp.verbclass import (
    _WRAPPER_COMMAND_FLAGS,
    _WRAPPER_POSITIONAL_ARGS,
    _WRAPPER_VALUE_FLAGS,
    GH_READ,
    GH_WRITE,
    GIT_READ,
    GIT_WRITE,
    OTHER,
    VCS_OTHER,
    VERB_CLASSES,
    classify_verb,
)

# ---------------------------------------------------------------------------
# The classifier
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # writes — the class this exists to catch
        ("git push origin main", GIT_WRITE),
        ("git commit -m 'wip'", GIT_WRITE),
        ("git merge feature", GIT_WRITE),
        ("git rebase main", GIT_WRITE),
        ("git reset --hard HEAD~1", GIT_WRITE),
        ("git tag v1.0.0", GIT_WRITE),
        ("git branch -d stale", GIT_WRITE),
        ("git branch -D stale", GIT_WRITE),
        ("git remote add origin git@host:o/r.git", GIT_WRITE),
        ("git config user.email a@b.c", GIT_WRITE),
        ("git stash pop", GIT_WRITE),
        # reads
        ("git status", GIT_READ),
        ("git log --oneline -5", GIT_READ),
        ("git diff HEAD", GIT_READ),
        ("git branch", GIT_READ),
        ("git tag", GIT_READ),
        ("git remote -v", GIT_READ),
        ("git config --get user.email", GIT_READ),
        ("git stash list", GIT_READ),
        ("git remote show origin", GIT_READ),
        ("git branch --contains HEAD", GIT_READ),
        ("git tag -l 'v*'", GIT_READ),
        ("git config --get-regexp ^user", GIT_READ),
        ("git submodule status", GIT_READ),
        ("git submodule update --init", GIT_WRITE),
        ("git branch --edit-description x", GIT_WRITE),
        ("git worktree add /tmp/wt main", GIT_WRITE),
        # gh
        ("gh pr merge 12 --squash", GH_WRITE),
        ("gh pr create --title x", GH_WRITE),
        ("gh release delete v1", GH_WRITE),
        ("gh run rerun 55", GH_WRITE),
        ("gh pr list", GH_READ),
        ("gh pr view 12", GH_READ),
        ("gh run list", GH_READ),
        # gh api defaults to GET
        ("gh api /repos/o/r", GH_READ),
        ("gh api -X DELETE /repos/o/r/git/refs/heads/x", GH_WRITE),
        ("gh api --method PATCH /repos/o/r", GH_WRITE),
        ("gh api -f title=x /repos/o/r/issues", GH_WRITE),
        # not version control at all
        ("ls -la /tmp", OTHER),
        ("docker ps", OTHER),
        ("", OTHER),
        # git, but a subcommand the classifier does not know
        ("git frobnicate --wat", VCS_OTHER),
    ],
)
def test_classify(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("cd /srv/repo && git push", GIT_WRITE),
        ("git status && git push", GIT_WRITE),
        ("git fetch; git status", GIT_WRITE),
        ("echo $(git push origin main)", GIT_WRITE),
        ("out=`git push`", GIT_WRITE),
        ("(cd /r && git push)", GIT_WRITE),
        ("echo x | xargs git push", GIT_WRITE),
        ("sudo git reset --hard", GIT_WRITE),
        ("GIT_DIR=/a git -C /b push", GIT_WRITE),
        ("/usr/bin/git push", GIT_WRITE),
        ("env GIT_SSH_COMMAND='ssh -i k' git push", GIT_WRITE),
        # a read and a write together take the write
        ("git log && gh pr list", GIT_READ),
        ("gh pr list && git push", GIT_WRITE),
    ],
)
def test_classify_finds_the_command_wherever_it_hides(command, expected):
    """A compound command takes the class of its most significant segment.

    Each of these is a way an agent can perform a repo write that a naive
    `command.startswith("git ")` check would miss entirely.
    """
    assert classify_verb(command) == expected


def test_classification_is_always_a_vocabulary_member():
    """verb_class goes on a log line and is a candidate metric label; it must be
    bounded by construction, not by convention."""
    for command in ["", "git", "gh", "git push", "!!!", "'unbalanced", "a=b", "|||", "git -C"]:
        assert classify_verb(command) in VERB_CLASSES


def test_unbalanced_quotes_still_classify():
    """shlex raises on these. Falling back to `other` would make a malformed
    `git push` indistinguishable from `ls`."""
    assert classify_verb("git push 'unbalanced") == GIT_WRITE


# ---------------------------------------------------------------------------
# The log event
# ---------------------------------------------------------------------------


def test_run_command_done_carries_verb_class(recorder):
    server.run_command("git status", cwd="/tmp")
    (done,) = recorder.of("run_command.done")
    assert done["verb_class"] == GIT_READ


def test_run_command_done_reports_a_write(recorder, tmp_path):
    # `git push` with no remote fails, but the classification is of the command,
    # not of its outcome — a failed workaround attempt is still a workaround attempt.
    server.run_command("git push nonexistent-remote", cwd=str(tmp_path))
    (done,) = recorder.of("run_command.done")
    assert done["verb_class"] == GIT_WRITE


def test_non_vcs_command_is_other(recorder):
    server.run_command("echo hello", cwd="/tmp")
    (done,) = recorder.of("run_command.done")
    assert done["verb_class"] == OTHER


def test_timeout_path_carries_verb_class(recorder):
    """A `git push` that hung is exactly the case worth seeing. The timeout path
    returns before run_command.done, so carrying the class only on `done` would
    drop it."""
    server.run_command("sleep 5 && git push", cwd="/tmp", timeout=1)
    (timeout,) = recorder.of("run_command.timeout")
    assert timeout["verb_class"] == GIT_WRITE


# ---------------------------------------------------------------------------
# The negative: the command text must not follow the class up to INFO
# ---------------------------------------------------------------------------


@pytest.fixture()
def logfile(monkeypatch, tmp_path):
    path = tmp_path / "server.log"
    hlog._configured = False
    monkeypatch.setenv("LOG_FILE", str(path))
    monkeypatch.setenv("LOG_LEVEL", "INFO")
    hlog.configure_logging()
    monkeypatch.setattr(server, "log", hlog.configure_logging())
    yield path
    hlog._configured = False
    monkeypatch.delenv("LOG_FILE", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    hlog.configure_logging()


MARKER = "s3cret-marker-do-not-log"


def test_command_text_does_not_appear_at_info(logfile):
    server.run_command(f"git push origin {MARKER}", cwd="/tmp")
    body = logfile.read_text()

    records = [json.loads(ln) for ln in body.splitlines() if ln.strip()]
    done = [r for r in records if r["event"] == "run_command.done"]
    assert done, "expected a run_command.done record — otherwise this test proves nothing"
    assert done[0]["verb_class"] == GIT_WRITE

    assert MARKER not in body
    assert not any("command" in r for r in records)


def test_the_marker_would_have_been_visible_at_debug(monkeypatch, tmp_path):
    """Proves the test above is not vacuous.

    If the command text were never written anywhere, `MARKER not in body` would
    pass no matter what the code did. At DEBUG the same command *does* appear, so
    the INFO-level absence is a real filter and not an artefact of the fixture.
    """
    path = tmp_path / "debug.log"
    hlog._configured = False
    monkeypatch.setenv("LOG_FILE", str(path))
    monkeypatch.setenv("LOG_LEVEL", "DEBUG")
    hlog.configure_logging()
    monkeypatch.setattr(server, "log", hlog.configure_logging())
    try:
        server.run_command(f"git push origin {MARKER}", cwd="/tmp")
        assert MARKER in path.read_text()
    finally:
        hlog._configured = False
        monkeypatch.delenv("LOG_FILE", raising=False)
        monkeypatch.delenv("LOG_LEVEL", raising=False)
        hlog.configure_logging()


# ---------------------------------------------------------------------------
# Review round 2 — commands carried inside another command's arguments
#
# All of these classified as `other` or `git_read` on the first pass. They share one
# root cause: the classifier only looked at the head of each segment, so anything
# nested in a quoted payload, behind a positional wrapper argument, or on a second
# line escaped it entirely. That matters more than a missed log line — the programme's
# later part plans to *block* on this signal, and `bash -c` is three characters.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # `run_command` itself executes via `bash -c`, so this is the most ordinary
        # wrapper on the system, not an exotic evasion.
        ('bash -c "git push"', GIT_WRITE),
        ("sh -c 'git push origin main'", GIT_WRITE),
        ('bash -lc "git commit -m x"', GIT_WRITE),
        ('bash -c "ls -la"', OTHER),
        ('bash -c "git status"', GIT_READ),
        # newline-separated commands: `\n` was in _SEPARATORS but shlex's
        # whitespace_split ate it, so the clause could never fire
        ("git status\ngit push", GIT_WRITE),
        ("cd /r\ngit push", GIT_WRITE),
        ("git status\ngit log", GIT_READ),
        ("git status\r\ngit push", GIT_WRITE),
        # positional wrapper arguments
        ("timeout 30 git push", GIT_WRITE),
        ("timeout 30 ls", OTHER),
        ("flock /tmp/lock git push", GIT_WRITE),
        ("ssh host git push", GIT_WRITE),
        # a command behind a command-bearing flag
        ("find . -exec git push {} ;", GIT_WRITE),
        ("find . -name '*.py'", OTHER),
    ],
)
def test_a_command_nested_in_another_command_is_still_found(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # `git submodule foreach` runs an arbitrary shell command in every submodule —
        # a write wearing a read's name (CodeRabbit, PR #7)
        ('git submodule foreach "git push"', GIT_WRITE),
        ("git submodule status", GIT_READ),
        ("git submodule update --init", GIT_WRITE),
        # bare `git stash` IS `git stash push` and changes local state
        ("git stash", GIT_WRITE),
        ("git stash list", GIT_READ),
        ("git stash show", GIT_READ),
        ("git stash pop", GIT_WRITE),
        # reflog/bisect were flat reads; several of their actions destroy state
        ("git reflog", GIT_READ),
        ("git reflog show", GIT_READ),
        ("git reflog expire --expire=now --all", GIT_WRITE),
        ("git reflog delete HEAD@{0}", GIT_WRITE),
        ("git bisect log", GIT_READ),
        ("git bisect start", GIT_WRITE),
        ("git bisect reset", GIT_WRITE),
        # bare `git remote` still lists — the bare-is-write rule must not over-apply
        ("git remote", GIT_READ),
        ("git notes", GIT_READ),
    ],
)
def test_subcommands_that_write_despite_a_read_shaped_name(command, expected):
    assert classify_verb(command) == expected


def test_oversized_command_is_unclassified_not_other(monkeypatch):
    """`other` is a positive claim that this was not a repo operation. A parse that was
    declined cannot support it, and anything gating on this must be able to tell
    "we looked and it was fine" from "we did not look"."""
    from homelab_ops_mcp.verbclass import MAX_CLASSIFY_BYTES, UNCLASSIFIED

    assert classify_verb("echo " + "a" * (MAX_CLASSIFY_BYTES + 10)) == UNCLASSIFIED
    # a write in the parsed head is still a positive finding
    assert classify_verb("git push " + "a" * (MAX_CLASSIFY_BYTES + 10)) == GIT_WRITE
    # and a normal-length non-git command is still a confident `other`
    assert classify_verb("echo hello") == OTHER


def test_classification_is_bounded_in_time():
    """The tokenizer is quadratic on one long unbroken token, and classification runs
    before run_command's own timeout can apply — so an oversized command would hang the
    call at the classification step regardless of `timeout`. Measured pre-fix:
    2M chars took 30.5s."""
    import time

    from homelab_ops_mcp.verbclass import MAX_CLASSIFY_BYTES

    start = time.perf_counter()
    classify_verb("echo " + "a" * (MAX_CLASSIFY_BYTES * 40))
    elapsed = time.perf_counter() - start
    assert elapsed < 2.0, f"classification took {elapsed:.1f}s — the cap is not holding"


def test_recursion_is_depth_bounded():
    nested = 'bash -c "' * 12 + "git push" + '"' * 12
    assert classify_verb(nested) in VERB_CLASSES  # terminates, whatever it decides


# ---------------------------------------------------------------------------
# Code review 2026-12 — ordinary git writes that still read as `other`
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # git's own `-c` sets a config value, and `commit -c` reuses a message. Neither
        # carries a command, but the generic `-c` scan ran first and read the config
        # key as the command name.
        ("git -c user.name=bot commit -m wip", GIT_WRITE),
        ("git -c a.b=c -c d.e=f push", GIT_WRITE),
        ("git commit -c ORIG_HEAD", GIT_WRITE),
        ("git -c core.sshCommand=x push", GIT_WRITE),
        ("git -c core.pager=cat log", GIT_READ),
    ],
)
def test_git_own_c_flag_is_not_a_nested_command(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # reserved words that open a command list
        ("for r in a; do git push; done", GIT_WRITE),
        ("if true; then git push origin main; fi", GIT_WRITE),
        ("if x; then :; else git push; fi", GIT_WRITE),
        ("if x; then :; elif git push; then :; fi", GIT_WRITE),
        ("while true; do git push; done", GIT_WRITE),
        ("until git push; do sleep 1; done", GIT_WRITE),
        ("case x in a) git push;; esac", GIT_WRITE),
        # operators shlex merges into one punctuation token
        ("git status |& git push", GIT_WRITE),
        ("cat <(git push)", GIT_WRITE),
        ("tee >(git push)", GIT_WRITE),
        ("true&&(git push)", GIT_WRITE),
        # controls: unchanged
        ("(git push)", GIT_WRITE),
        ("{ git push; }", GIT_WRITE),
        ("git status && git push", GIT_WRITE),
        ("git status 2>&1 | cat", GIT_READ),
        ("if true; then git status; fi", GIT_READ),
    ],
)
def test_compound_syntax_does_not_hide_a_write(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # a quoted payload is re-parsed by the shell eval/ssh hand it to
        ('eval "git push"', GIT_WRITE),
        ("ssh host 'cd /srv/r && git push'", GIT_WRITE),
        ("ssh host 'git status'", GIT_READ),
        ("eval git log", GIT_READ),
        # wrapper options that take a value, per wrapper
        ("xargs -I {} git push origin {}", GIT_WRITE),
        ("timeout -s KILL 30 git push", GIT_WRITE),
        ("timeout -k 5 30 git push", GIT_WRITE),
        ("env -C /tmp git push", GIT_WRITE),
        ("env -u HOME git push", GIT_WRITE),
        ("ssh -p 22 -o BatchMode=yes host git push", GIT_WRITE),
        ("sudo -i git push", GIT_WRITE),
        ("sudo -u bot -- git push", GIT_WRITE),
        # options whose value is the command line itself
        ("su -c 'git push' bot", GIT_WRITE),
        ("su bot -c 'git push'", GIT_WRITE),
        ("env -S 'git push'", GIT_WRITE),
        ("flock /tmp/l -c 'git push'", GIT_WRITE),
        # controls
        ("ssh host git push", GIT_WRITE),
        ("ssh host bash -c 'git push'", GIT_WRITE),
        ("timeout 30 ls", OTHER),
        # a quoted argument to an ordinary command is still not a command
        ("grep -c 'git push' log.txt", OTHER),
        ("echo 'git push'", OTHER),
    ],
)
def test_wrapper_payloads_and_option_values(command, expected):
    assert classify_verb(command) == expected


# Every command-bearing wrapper option, in every spelling getopt accepts: one
# spelling left out hides the command it carries. Generated from the table, so
# a flag added there is covered here without a new row.
_COMMAND_FLAG_PLACES = {
    "su": ["su {opt} bot", "su bot {opt}"],
    "env": ["env {opt}"],
    "flock": ["flock {opt} /tmp/l", "flock /tmp/l {opt}"],
}


def _spellings(flag: str, payload: str) -> list[str]:
    if flag.startswith("--"):
        # getopt_long also takes an abbreviation: one character short is still
        # a prefix of this option only, in every table this is generated from.
        return [f"{opt}{sep}'{payload}'" for opt in (flag, flag[:-1]) for sep in (" ", "=")]
    return [f"{flag} '{payload}'", f"{flag}'{payload}'"]


def _command_flag_rows():
    for name, flags in sorted(_WRAPPER_COMMAND_FLAGS.items()):
        for flag in sorted(flags):
            for place in _COMMAND_FLAG_PLACES[name]:
                for payload, expected in (("git push", GIT_WRITE), ("git status", GIT_READ)):
                    for opt in _spellings(flag, payload):
                        yield place.format(opt=opt), expected


def test_every_command_flag_has_a_place():
    assert set(_COMMAND_FLAG_PLACES) == set(_WRAPPER_COMMAND_FLAGS)


@pytest.mark.parametrize(("command", "expected"), list(_command_flag_rows()))
def test_command_flag_every_spelling(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # a cluster of short options: the last one carries the command
        ("su -lc 'git push' bot", GIT_WRITE),
        ("env -iS 'git push'", GIT_WRITE),
        ("flock -xc 'git push' /tmp/l", GIT_WRITE),
        # value options, spelled with = or attached, and in a cluster
        ("sudo -R / git push", GIT_WRITE),
        ("sudo -R/ git push", GIT_WRITE),
        ("sudo --chroot=/ git push", GIT_WRITE),
        ("sudo -c default git push", GIT_WRITE),
        ("sudo --login-class=default git push", GIT_WRITE),
        ("timeout --signal=KILL 30 git push", GIT_WRITE),
        ("timeout -sKILL 30 git push", GIT_WRITE),
        ("env -uHOME git push", GIT_WRITE),
        ("env --unset=HOME git push", GIT_WRITE),
        ("xargs -0n 1 git push", GIT_WRITE),
        ("ssh -oBatchMode=yes host git push", GIT_WRITE),
        # controls
        ("sudo -R / ls", OTHER),
        ("su -c 'ls' bot", OTHER),
    ],
)
def test_option_spellings(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # `env -S` splices its value in ahead of the arguments after it; it does
        # not replace them. These were writes before -S was read as a command.
        ("env -S 'A=1' git push", GIT_WRITE),
        ("env -S 'A=1 B=2' git push", GIT_WRITE),
        ("env -S 'env' git push", GIT_WRITE),
        ("env -S 'git' push", GIT_WRITE),
        ("env -S'A=1' git push", GIT_WRITE),
        ("env --split-string='A=1' git push", GIT_WRITE),
        ("env -S 'A=1' git status", GIT_READ),
        # su and flock do not splice: what follows the value is a user or a lock
        ("su -c 'ls' git", OTHER),
        ("flock -c 'ls' git", OTHER),
    ],
)
def test_split_string_keeps_the_arguments_after_it(command, expected):
    assert classify_verb(command) == expected


# Every long value option, full and abbreviated, with its value in the next
# token or after `=`: read as a plain flag, the value would be taken for the
# command. Generated from the table, like the command flags above.
def _value_flag_rows():
    for name, flags in sorted(_WRAPPER_VALUE_FLAGS.items()):
        positional = " x" * _WRAPPER_POSITIONAL_ARGS.get(name, 0)
        for flag in sorted(f for f in flags if f.startswith("--")):
            for opt in (flag, flag[:-1]):
                for sep in (" ", "="):
                    yield f"{name} {opt}{sep}v{positional} git push", GIT_WRITE


@pytest.mark.parametrize(("command", "expected"), list(_value_flag_rows()))
def test_long_value_flag_every_spelling(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # an abbreviated command option, before and after the positional
        ("su --comm 'git push' bot", GIT_WRITE),
        ("su bot --comm 'git push'", GIT_WRITE),
        ("flock /tmp/l --comm 'git push'", GIT_WRITE),
        ("env --split 'git push'", GIT_WRITE),
        # an exact plain name wins over a longer value option it prefixes
        ("sudo --login git push", GIT_WRITE),
        # value options that had a short spelling only, or none
        ("env -a name git push", GIT_WRITE),
        # controls: a plain long option, and `--` alone, take nothing
        ("timeout --verbose 30 git push", GIT_WRITE),
        ("sudo -- git push", GIT_WRITE),
        ("su bot -- 'git push'", OTHER),
    ],
)
def test_long_option_abbreviations(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # su reads its options anywhere, so they can sit between the user and -c
        ("su bot -l -c 'git push'", GIT_WRITE),
        ("su bot --login -c 'git push'", GIT_WRITE),
        ("su bot -s /bin/sh -c 'git push'", GIT_WRITE),
        ("su bot -s/bin/sh -c 'git push'", GIT_WRITE),
        ("su bot --shell=/bin/sh -c 'git push'", GIT_WRITE),
        ("su bot -m -c 'git push'", GIT_WRITE),
        ("su bot -lm -c 'git push'", GIT_WRITE),
        ("su bot -lc 'git push'", GIT_WRITE),
        ("su bot -l -s /bin/sh --command='git push'", GIT_WRITE),
        ("su -l bot -m -c 'git push'", GIT_WRITE),
        ("su bot -l -c 'git status'", GIT_READ),
        # after `--` the arguments go to the user's shell: `sh -c 'git push'`
        ("su bot -- -c 'git push'", GIT_WRITE),
        ("su bot -l -- -c 'git push'", GIT_WRITE),
        # a later -c replaces an earlier one in su, so a decoy can't hide it
        ("su bot -c 'ls' -c 'git push'", GIT_WRITE),
        ("su -c 'ls' bot -c 'git push'", GIT_WRITE),
        ("su -c 'ls' -c 'git push' bot", GIT_WRITE),
        ("su bot -c 'ls' --session-command='git push'", GIT_WRITE),
        ("su bot -c 'git push' -c 'ls'", GIT_WRITE),
        ("su bot -c 'ls' -- -c 'git push'", GIT_WRITE),
        # each command option is its own line for the shell: shell syntax in a
        # decoy (a comment, an open quote) doesn't reach the real one after it
        ("su bot -c 'ls #' -c 'git push'", GIT_WRITE),
        ("su -c 'ls #' bot -c 'git push'", GIT_WRITE),
        ("su bot --command='ls #' --command='git push'", GIT_WRITE),
        ("su bot -lc 'ls #' -lc 'git push'", GIT_WRITE),
        ("su bot -c 'ls #' -- -c 'git push'", GIT_WRITE),
        # an open quote in the decoy that the real command's comment closes
        ('su bot -c "ls \'" -c "git push # \'"', GIT_WRITE),
        ('su -c "ls \'" bot -c "git push # \'"', GIT_WRITE),
        ("su bot -c 'ls \"' -c 'git push # \"'", GIT_WRITE),
        # a comment inside the real command still hides only what follows it
        ("su bot -c 'ls # git push'", OTHER),
        ("su bot -c 'ls #' -c 'ls'", OTHER),
        # `--` before the user: the next word is the user, the rest the shell's
        ("su -- bot -c 'git push'", GIT_WRITE),
        ("su -- -c 'git push'", OTHER),
        # a value option's value is not read as the command flag
        ("su bot -s -c 'git push'", OTHER),
        # controls: no command option anywhere
        ("su bot -l", OTHER),
        ("su bot -l -s /bin/sh", OTHER),
        ("su bot --", OTHER),
        ("su bot -l -c 'ls'", OTHER),
    ],
)
def test_su_options_after_the_user(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # OpenSSH reads its options again after the host (`ssh -G host -p 2222`
        # reports port 2222), so they can sit between the host and the command
        ("ssh host -p 22 git push", GIT_WRITE),
        ("ssh host -p22 git push", GIT_WRITE),
        ("ssh host -o BatchMode=yes git push", GIT_WRITE),
        ("ssh host -t 'git push'", GIT_WRITE),
        ("ssh host -tt -p 22 'cd /r && git push'", GIT_WRITE),
        ("ssh host -- git push", GIT_WRITE),
        ("ssh -p 22 host -o BatchMode=yes git push", GIT_WRITE),
        ("ssh host -t git status", GIT_READ),
        # controls
        ("ssh host -p 22 ls", OTHER),
        ("ssh host -t", OTHER),
    ],
)
def test_ssh_options_after_the_host(command, expected):
    assert classify_verb(command) == expected


# Expected values from the tools themselves, not from the option tables, so a
# wrong table entry fails here (_value_flag_rows derives its rows from them).
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # xargs --max-lines takes an optional argument: only `=N` binds it
        ("xargs --max-lines git push", GIT_WRITE),
        ("xargs --max-line git push", GIT_WRITE),
        ("xargs --max-lines=1 git push", GIT_WRITE),
        # flock --wait is --timeout's alias, so it takes a value
        ("flock --wait 5 /tmp/l git push", GIT_WRITE),
        ("flock --wa 5 /tmp/l git push", GIT_WRITE),
        ("flock --wait=5 /tmp/l git push", GIT_WRITE),
        ("flock -w 5 /tmp/l git push", GIT_WRITE),
        # ssh -P takes a tag, before or after the host (`ssh -G -P t host` and
        # `ssh -G host -P t` both report `tag t`)
        ("ssh -P t host git push", GIT_WRITE),
        ("ssh host -P t git push", GIT_WRITE),
        ("ssh -Pt host git push", GIT_WRITE),
        ("ssh host -P t ls", OTHER),
    ],
)
def test_wrapper_options_as_the_tools_read_them(command, expected):
    assert classify_verb(command) == expected


@pytest.mark.parametrize(
    ("command", "expected"),
    [
        # `ssh` and `eval` hand their words to a shell, which parses them before an
        # inner wrapper runs: quoting meant for that shell is removed, and a `;`
        # carried as a word starts a second command
        ("ssh host su - bot -c \"'cd /r && git push'\"", GIT_WRITE),
        ("ssh host su bot -c \"'git push'\"", GIT_WRITE),
        ("eval su bot -c ls '; git push'", GIT_WRITE),
        ("ssh host flock /l -c \"'git push'\"", GIT_WRITE),
        ("eval flock /l -c ls '; git push'", GIT_WRITE),
        ("eval env -S \"'git push'\"", GIT_WRITE),
        ("ssh host -p 22 su bot -c \"'git push'\"", GIT_WRITE),
        ("eval su bot -c \"'git status'\"", GIT_READ),
        # controls: the outer shell's parse leaves one word, or no write
        ("ssh host sudo -u bot \"'git push'\"", OTHER),
        ("ssh host su bot -c ls", OTHER),
        ("eval su bot -c ls '; echo hi'", OTHER),
    ],
)
def test_inner_wrapper_behind_ssh_or_eval(command, expected):
    assert classify_verb(command) == expected

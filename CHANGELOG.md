# Changelog

## [Unreleased]

### Security

- **CodeQL** (`codeql.yml`, `python` and `actions`, `security-and-quality`) and **OSSF
  Scorecard** (`scorecard.yml`, results published) run on push, PR and weekly, and
  `.github/CODEOWNERS` names the owner (repo standard F2, F3, F4;
  gh-repo-security-baseline-2026-12 part 5). Dependabot's github-actions entry groups
  `codeql-action` for version and security updates, and its limit is re-counted to 6.

### Changed

- **`ecosystem.config.js` runs an installed release.** PM2 starts
  `/opt/venvs/system-ops/current/bin/homelab-ops-mcp` with cwd `/opt/venvs/system-ops` and
  absolute paths throughout, instead of the checkout's interpreter through a wrapper. The
  checkout's `.venv` is now the development environment only. `tests/test_ecosystem.py` pins the
  release script and cwd, and that no path is relative or goes through a wrapper.

### Removed

- **`run-hardened.sh`.** 0.5.2 sets `RLIMIT_CORE` to `(0, 0)` in `main()`, which replaces the
  wrapper's `ulimit -c 0`.

## [0.5.2] — 2026-12-19

Fixes six findings from a code review of 0.5.1 (`0cb121a8`) and the further findings from
the review of those fixes, and disables core dumps inside the server process.

**`verb_class` counts will move.** Commands that are ordinary git writes used to classify as
`other` (or `git_read`); they now classify as `git_write`. A rise in `git_write` on the
`run_command.done` line and metric after upgrading is this fix, not new behaviour.

### Fixed

- **git's own `-c` is not a nested command** (`a13939088c4167db`). `-c` is a command-bearing
  flag for `su` and `find`, and the generic scan for it ran before the `git` dispatch, so
  `git -c user.name=x commit`, `git -c core.sshCommand=… push` and `git commit -c ORIG_HEAD`
  all read the config key or commit as the command name and classified `other`. `git` and
  `gh` are now dispatched before that scan.
- **Compound shell syntax no longer hides a write** (`fee3c874a3eb0fbf`). `then`, `do`,
  `else`, `elif`, `if`, `while` and `until` at the head of a segment are stripped like a
  prefix, `|&`, `<(`, `>(` and `;;` end a segment, and a punctuation run shlex merges into one
  token (`&&(`) is split back into its operators. `if …; then git push; fi`,
  `for …; do git push; done`, `git status |& git push` and `cat <(git push)` are writes.
- **Wrapper payloads and option values** (`2b1175b772be5faf`). After `eval` and `ssh`, which
  join their arguments and hand them to a shell, the payload is parsed again as a command line,
  so `eval "git push"` and `ssh host 'cd /r && git push'` are writes. The more significant of
  that and the words as they stand wins. Options that take a value are now per wrapper
  (`xargs -I`, `timeout -s`/`-k`, `env -C`, `ssh -o`, …), where one shared set skipped the
  wrong tokens, and an option whose value is itself the command (`su -c`, `env -S`,
  `flock -c`) is classified as one. A quoted argument to an ordinary command
  (`grep -c 'git push' log`) is still not a command.
- **A background job no longer turns a finished command into a timeout** (`d22ed785e1833750`).
  `run_command` waited for pipe EOF, and a job started with `&` inherits the pipes, so
  `daemon & echo started` blocked to the deadline, returned exit -1 "timed out", and the
  process-group kill took the job with it. It now watches for `bash` itself to exit, reads
  the pipes for 0.5 s more, and returns `bash`'s own exit code. The job is left running, as
  one that redirects its own stdio already was; its pipes are closed, so a job that keeps
  writing to them gets `SIGPIPE`. The deadline and the output cap still kill the group while
  `bash` is running.
- **Every spelling of a wrapper's command and value options is read alike.** Long options
  written with `=`, short options with the value attached, and short-option clusters are
  parsed the way getopt parses them, long options abbreviated to a unique prefix
  included, and the option tables gained the remaining command-bearing and value-taking
  options of `su`, `sudo`, `env` and `xargs`.
- **`env -S` keeps the arguments after its value.** Its value is spliced in ahead of them,
  not in place of them, so a command that follows a split string is classified again, as it
  was in 0.5.1.
- **A cap breach after `bash` has exited kills the job's group.** The group is the one saved
  at spawn; it used to be looked up from `bash`'s pid, which no longer resolves once `bash`
  is reaped.
- **`su`'s options are read wherever they sit.** su parses options anywhere on its command
  line, so options between the user and `-c` (`su bot -l -c …`, `su bot -s /bin/sh -c …`) are
  now read with su's own option tables, and every command option is read, since a later
  `-c` replaces an earlier one. Each is classified as a command line of its own, so shell
  syntax in one (a comment, an open quote) doesn't change how another is read. After `--`
  the arguments go to the user's shell, and are read as that shell reads them. OpenSSH
  likewise reads its options again after the host, so `ssh host -p 22 …` reaches the remote
  command, and ssh's `-P` takes its value in either place.
- **A wrapper behind `ssh` or `eval` is read after that shell's parse.** `ssh` and `eval` hand
  their words to a shell, which removes quoting meant for it and splits on `;` before an inner
  `su -c`, `flock -c` or `env -S` runs. The line they hand over is now classified as that
  shell reads it too, and the more significant class wins, so a command quoted for the remote
  shell is no longer read with its quotes intact.
- **`xargs --max-lines` and `flock --wait` are read as the tools read them.** `--max-lines`
  takes an optional argument, which binds only as `--max-lines=N`, so it no longer swallows
  the command after it. `--wait` is flock's alias of `--timeout` and takes a value.
- **A background job left holding the output pipes is logged** when the drain ends, as
  `run_command.background_left` with its process group and `verb_class`. A job that
  redirected its own stdio is left running as before, with no record.
- README: starting the console script directly is equivalent to `run-hardened.sh` only from
  `main()` on; the wrapper also covers interpreter start-up and imports.

### Tests

- The timeout and cap-breach reaping tests find the background job by pid. They looked for
  leftover descendants of pytest, but a killed `bash`'s children are reparented away, so
  replacing the group kill with a kill of `bash` alone passed (`b766b9542e461d0d`).
- The test for a link planted at a missing name after the check now asserts the new file is
  `0600`. Dropping the regular-file check on the copied mode gave a `0777` file and passed
  (`db48bea47c448255`).

### Security

- **Core dumps are disabled in-process.** `main()` sets `RLIMIT_CORE` to 0, soft and hard,
  before it parses arguments, so neither the server nor an unprivileged `run_command` child
  can write a core or raise the limit. If the limit can't be set it logs
  `server.core_limit_failed` and starts.
  `run-hardened.sh` did this with `ulimit -c 0`; it is redundant from `main()` on, still
  covers interpreter start-up and imports, and is kept for one release.
- `filelock` 4.2.4 → 4.7.0 in the lock (dev dependency only, via `cachecontrol`), for four
  advisories that had the scheduled dependency audit failing.

### Changed

- Dependency updates: fastmcp 3.4.12, nats-py 2.17.0, python-multipart 0.0.34,
  opentelemetry 1.45.3 / 0.66b3, pytest 9.2.0, ruff 0.17.5; `actions/setup-python` 7.1.0,
  `astral-sh/setup-uv` 10.4.2.

## [0.5.1] — 2026-11-15

### Fixed

- **`read_directory` is bounded and does not follow symlinks** (vikunja#1249). It had no entry
  cap and no depth cap, so `read_directory("/", recursive=True, max_depth=50)` walked the whole
  filesystem into one response. One call now returns at most 10,000 entries across all levels,
  then stops with `truncated: true` and `truncated_at`. `max_depth` is clamped to 1-10 and
  echoed back. `total_entries` counts every level. Entries are read with `lstat`: `type` is
  `dir`, `file`, `symlink` (with `target`) or `other`, where symlinks, sockets and FIFOs all
  used to read as `file`, and a symlink to a directory is no longer recursed into. Each
  directory is read only up to the remaining budget, so a directory with millions of entries
  costs no more than the cap; entries are sorted within what was read. A subdirectory reached
  once the budget is spent has `truncated: true` and no `children`, instead of an empty list.
  A subdirectory that vanishes or cannot be listed mid-walk gets an `error` entry; before, any
  error other than permission replaced the whole listing with one error.
- **`list_processes` samples CPU over a known interval** (vikunja#1250). psutil's first reading
  for a process is always 0.0, so the first call after a restart sorted on all zeros, and later
  calls averaged over the time since the previous call. Each call now primes every process,
  waits 0.5 s and reads, and returns `cpu_sample_interval_s`. The call takes 0.5 s longer.

### Changed

- The release workflow's `actions/checkout` moves from v4.3.1 to the v7.0.1 SHA the other
  workflows use, with `persist-credentials: false` (vikunja#1252).
- `ecosystem.config.js` derives `script`, `cwd` and the log path instead of naming one host's
  paths, and its comments no longer describe one host's logrotate rule and ports. The resolved
  values are unchanged for a checkout that was already where the old literal paths pointed. The
  `server.py` shim's docstring no longer says it needs an editable install (vikunja#1259).

### Security

- Dependency floors for two advisories: `dnspython>=2.9.2` (CVE-2026-128089) and
  `opentelemetry-api>=1.45.2` (CVE-2026-126360), both transitive and both in base
  dependencies, since fastmcp installs opentelemetry-api with or without `[telemetry]`. The
  lock moves dnspython 2.9.0 → 2.9.2 and opentelemetry-api 1.45.1 → 1.45.2.

## [0.5.0] — 2026-10-25

Behaviour changes worth reading before upgrading:

1. **Requests whose `Host` is not a loopback name are refused** (`421`), as are requests
   carrying any `Origin` header (`403`), which only browsers send. Clients connecting to `localhost`,
   `127.0.0.1` or `[::1]`, on any port, are unaffected. A `--host 0.0.0.0` deployment
   reached under another name must list it in `SYSTEM_OPS_ALLOWED_HOSTS`.
2. **`write_file` and `edit_file` write through symlinks** instead of replacing the link
   with a regular file, and **refuse a hard-linked file** instead of splitting it. A path
   through a symlink another user planted in a shared sticky directory (`/tmp`) is refused.
   `edit_file` reads only regular files up to 16 MiB.
3. **`edit_file` refuses a file that is not valid UTF-8**, and no longer rewrites line
   endings or bytes outside the matched span.
4. **`read_file` returns content as it is on disk**, CRLF included (it used to translate
   line endings), counts lines at LF only, and is capped at
   `SYSTEM_OPS_OUTPUT_LIMIT_BYTES` (default 1 MiB, counted as UTF-8) with a `truncated`
   flag. Reading stops once the range or cap is done, and `total_lines` is then `null`.
5. **`read_file` refuses `end_line` below 1 or before `start_line`.** `end_line=0` used to
   return the whole file and a negative value used to drop lines from the end.
6. **Dependency floors raised:** `fastmcp>=3.4.10,<4`, `mcp>=1.30,<2`,
   `starlette>=1.3.1`, `python-multipart>=0.0.31`.

### Security

- **DNS-rebinding protection.** The server is unauthenticated and relies on loopback
  reach, which a browser on the same host does not respect: a page whose hostname is
  re-pointed at `127.0.0.1` is same-origin with the port. mcp's own
  `TransportSecurityMiddleware` check now runs in front of the app with loopback names
  allowed on any port (so clients behind a port forward keep working). FastMCP builds
  the transport with that check switched off, and its own guard is also off by default.
- **Dependencies moved off published advisories.** fastmcp 3.4.10 fixes
  GHSA-7xgj-8392-5q4r; mcp 1.30.0 fixes CVE-2026-59951 (StreamableHTTP session
  accumulation, the transport this server runs) and PYSEC-2026-3481/3482/3483. CI never
  saw them: `pip-audit .` re-resolved the declared ranges to the newest releases rather
  than auditing what was installed. The audit now runs against the lock.
- **Bounded work on the shared process.** `edit_file`'s closest-match hint could run for
  minutes on an ordinary stale `old_str` (168 s measured for 2 KiB against an 80 KiB
  file), holding the GIL and slowing every other client. It is now skipped for an
  `old_str` over 2 KiB and gives up after one second. `read_file` and
  `read_multiple_files` had no size bound; they now stream the file and share the
  `run_command` byte cap. `edit_file` no longer reads a FIFO (which blocked a worker
  forever) or an unbounded file.
- **Writes are not steered by another user's links.** Resolving a symlink in Python
  bypasses the kernel's `protected_symlinks` rule. `write_file` and `edit_file` apply
  that rule to every link in the path, then do the write relative to a directory the
  kernel opened, so a link planted in `/tmp` cannot redirect a write elsewhere.

### Fixed

- **`run_command`'s timeout now bounds the command's exit, not just its output.** A
  command that redirected its own stdio (`exec >>"$LOG" 2>&1; …`) closed both pipes at
  once; the deadline then stopped applying, `wait()` blocked without limit and nothing
  was killed. The process group is now killed at the deadline either way, and the reap
  after the kill is itself bounded.
- **`write_file` / `edit_file` on a symlink** replaced the link with a regular copy and
  left its target untouched, while reporting success. Writes now resolve the link and
  report the file written in `written_to`. A file with more than one hard link is
  refused, since the atomic rename would detach it from its other names.
- **`edit_file` round-trip was lossy across the whole file:** CRLF became LF and every
  non-UTF-8 byte became U+FFFD, for a one-line edit. Only the matched span changes now.
  In a CRLF file an `old_str` written with LF breaks is matched against its CRLF form,
  and `new_str` follows (`line_endings: "crlf"` in the result).
- **`run_command` failures counted as successes in telemetry.** A refused `cwd` or a
  command that could not be started set no `error`, and the refused-`cwd` response also
  lacked `execution_time` and `truncated`. Every response now has the same six keys, and
  `error` is set exactly when the tool itself failed.
- **`read_file` ranges:** a range starting past the end reports `returned_lines: "none"`
  instead of an inverted label, and a budget that runs out on a line boundary no longer
  claims the next line.
- **Telemetry sinks are drained on shutdown.** `main()` never called
  `telemetry.shutdown()`, so InfluxDB/NATS records queued at exit were dropped.

### Changed

- **`uv.lock` committed**, and CI installs from it (`uv sync --frozen`), so a green run is
  about the versions that ship. New CI jobs: the suite with the `[telemetry]` extra
  installed, a gating run against the newest versions the ranges allow (plus a weekly
  schedule so it meets new releases without a PR), `uv lock --check`, a pip-audit of the
  locked runtime and dev sets, and a wheel build-and-import check.
- **Secret scanning:** `secret-scan.yml` runs gitleaks (version and artefact digest
  pinned) on pushes to main and PRs, and weekly over full history. It first proves the
  gate fires on a planted secret (`tests/check_gitleaks_gate.py`).
- **Dependabot** maintains `uv.lock` and the action pins.
- **Coverage floor raised from 80% to 94%**, against a measured 98.58%.
- README badges; `*.key` / `*.pem` ignored; SECURITY.md scope rewritten for what this
  server is; ARCHITECTURE.md, AGENTS.md and CONTRIBUTING.md brought up to date.

### Tests

- The telemetry missing-dependency tests now simulate the missing extra
  (`sys.modules[...] = None`) instead of relying on it being absent. They used to pass
  only where `[telemetry]` was not installed, proving nothing in CI and failing in any
  venv that had it. They also assert the import-failure warning, so they can only pass
  through the branch they are named for.
- `read_file`'s start-line clamp is pinned by a case where an unclamped slice gives a
  different answer; `list_processes` tests no longer pass on an empty result.

## [0.4.0] — 2026-09-19

### Added

- **`verb_class` on every `run_command` outcome record.** `run_command.done`,
  `.timeout` and `.error` now carry one of `git_write`, `gh_write`, `git_read`,
  `gh_read`, `vcs_other` or `other`.

  The command text itself stays at `DEBUG`, unchanged and deliberately — it can carry
  a token someone pasted onto a command line. What was missing is any `INFO`-level
  signal that a call *was* a repo write, which is what makes an agent shelling out
  around githost-mcp visible at all. A class is bounded cardinality, is safe on a log
  line and a metric label, and answers the only question the detector asks.

  The classifier sees through `sudo`, absolute paths, leading `VAR=value` assignments,
  pipelines, `&&`/`;` chains and `$(...)`/backtick substitution; a compound command
  takes the class of its most significant segment. Ambiguous subcommands resolve
  toward `write` — `git branch` lists and is a read, `git branch -d x` deletes and is
  a write, and where the two cannot be told apart confidently the answer is `write`,
  because under-reporting hides the thing being looked for.

  Commands over `MAX_CLASSIFY_BYTES` (64 KiB) report `unclassified` rather than `other`.
  `shlex` is quadratic on one long unbroken token (2M chars measured at 30.5s) and
  classification runs before `run_command`'s own `timeout` applies, so an oversized
  command would hang the call at the classification step irrespective of `timeout`. The
  head is still parsed, so a write there is still reported; but `other` is a positive
  claim that this was not a repo operation, and a declined parse cannot support it.

  **Review round 2** closed a set of gaps that shared one root cause — a command carried
  inside another command's arguments escaped classification entirely:

  - `bash -c "git push"` / `sh -c ...` read as `other`. `run_command` itself executes via
    `bash -c`, so this is the most ordinary wrapper on the system, not an exotic evasion.
  - Newline-separated commands took the class of the first line only, so
    `git status`⏎`git push` read as `git_read`. `"\n"` was in the separator set but
    `shlex`'s `whitespace_split` consumed it, so that clause could never fire.
  - `timeout 30 git push` read as `other` — prefix-stripping stopped at the positional
    `30`. Same for `flock <file>`, `ssh <host>`, `su <user>`.
  - `find . -exec git push {} \;` read as `other`.
  - `git submodule foreach 'git push'` read as `git_read` — `foreach` runs an arbitrary
    shell command in every submodule.
  - bare `git stash` read as `git_read`; it is `git stash push` and changes local state.
  - `git reflog expire`/`delete` and `git bisect start`/`reset` read as `git_read`;
    they destroy history and move `HEAD` respectively.

## [0.3.0] — 2026-08-31

Two behaviour changes worth reading before upgrading:

1. **Paths must be absolute.** `read_file`, `read_multiple_files`, `write_file`,
   `edit_file`, `read_directory` and `run_command`'s `cwd` now reject anything else. A
   caller passing `~/notes/x.md` previously got a success response and a file written
   somewhere else entirely.
2. **`run_command` output is capped** at 1 MiB per stream by default, and responses carry a
   new `truncated` field.

The child-environment allowlist is *not* a behaviour change on upgrade — it ships off, in
shadow mode. See below.


### Fixed

- **File tools silently mis-wrote tilde paths.** `read_file`, `write_file`,
  `edit_file` and `read_directory` passed their `path` argument straight to
  `Path()`, which does no tilde expansion. A path like `~/notes/x.md` is therefore
  not absolute, so it resolved against the server's working directory: the tool
  created a literal `~` directory tree there and returned success. All four tools
  now validate that `path` is absolute and reject it otherwise, with the offending
  path echoed in the error. A separate backstop refuses any path whose components
  include a literal `~`, even when the path as a whole is absolute.

  Rejecting rather than expanding is deliberate — every one of these tools already
  documented its argument as "Absolute path to the file", so this enforces the
  stated contract instead of quietly widening it.

  `run_command`'s `cwd` argument gets the same validation, and now fails before
  spawning a shell rather than surfacing a bare `ENOENT`. Tilde paths *inside* the
  command string are untouched; those go through bash, which expands them correctly.

### Added

- **Child process environment allowlist for `run_command`.** The environment handed to
  a shelled-out child can now be restricted to an explicit allowlist —
  `PATH`, `HOME`, `USER`, `LOGNAME`, `SHELL`, `TERM`, `LANG`, `TZ` and the POSIX `LC_*`
  variables — extended with exact names via `SYSTEM_OPS_CHILD_ENV_ALLOWLIST`. Previously
  the child inherited the server's whole environment apart from three PM2 IPC variables,
  which meant anything the server was started with reached every command it ran, whether
  or not that command had any use for it.

  It ships **off by default**, in shadow mode: behaviour is unchanged, but
  `run_command`'s `.done`, `.timeout` and `.error` log records now carry
  `env_withheld_count` (how many variables enforcement would remove) and `env_enforced`.
  Of the environment itself only the count is logged — never a variable name, never a
  value.

  Because that count describes the server's environment rather than any one command, it
  is identical on every call and so cannot tell you which callers enforcement would break.
  A second record, `run_command.env_referenced_withheld`, does: it is emitted only when a
  command reads a variable the allowlist would remove, and it names them. Those names come
  from the command text the caller wrote, not from the environment. Collecting them over a
  representative workload gives you the `SYSTEM_OPS_CHILD_ENV_ALLOWLIST` to set before
  turning enforcement on.

  `SYSTEM_OPS_CHILD_ENV_ALLOWLIST` accepts exact names only. Glob patterns are refused
  and logged rather than matched, since a prefix silently admits every future variable
  sharing it. The PM2 IPC variables stay excluded in both modes and cannot be re-added
  through the allowlist.

- **`read_multiple_files(paths)`** — read several files in one call. Each path gets its own
  result, so one bad path does not fail the rest, and the response carries `ok`/`failed`
  counts. `read_file` was the second most-called tool here and agents were paying a round
  trip per file.

- **`dry_run` on `edit_file`** — reports what the edit would do, including the size change,
  and writes nothing. `dry_run` is on every `edit_file` response so its absence and its
  falsity are not the same thing.

- **Closest-match feedback on a failed `edit_file`.** A failed match returned only a count,
  which says something is wrong but not what — and an agent faced with that tends to
  abandon the edit and rewrite the whole file, a far larger and riskier write than the one
  it was attempting. The response now carries the most similar passage in the file, its line
  number, a similarity score, and an `ndiff` whose `?` lines mark the differing *characters*.
  Nothing is reported when the file is over 2 MiB or when nothing resembles the request
  closely enough to be worth quoting — a confident wrong guess is worse than none.

- **`execution_time`** on every `run_command` response — wall-clock seconds, on the success,
  timeout and error paths alike.

- **Optional telemetry** (`telemetry.py`, `[telemetry]` extra). OTLP traces and metrics,
  plus InfluxDB 3 and NATS sinks, each gated on its own environment variable and all off by
  default. No telemetry library is in the base dependencies and every backend import is
  lazy and guarded, so the base install is unaffected. Per tool: call count, error count
  and latency.

  A tool returning `{"error": ...}` counts as an error — these tools report failure by
  returning rather than raising, so counting exceptions alone would report a 0% error rate
  for a tool failing every call. A non-zero `exit_code` from `run_command` is not an error.
  The error label is a fixed `tool_error` rather than the message, which would be unbounded
  cardinality and would carry paths and command text off the host.

  The tools are synchronous, so the two network sinks run on a background event loop the
  module owns, started lazily and only when one of them is configured.

- **Tool annotations on all six tools.** `list_tools` now returns `readOnlyHint`,
  `destructiveHint`, `idempotentHint` and `openWorldHint`, so a client can distinguish a
  read from a write without matching on tool names. `read_file`, `read_directory` and
  `list_processes` are read-only; `write_file`, `edit_file` and `run_command` are
  destructive. `write_file` is idempotent and `edit_file` is not — a second identical edit
  finds no match and fails.

  `run_command` is the only tool with `openWorldHint: true`: it executes arbitrary shell,
  so the network is inside its envelope. The read-only tools omit `destructiveHint` and
  `idempotentHint` entirely, which the spec treats as meaningless when `readOnlyHint` is
  true.

- **Per-stream output cap on `run_command`.** stdout and stderr are each captured up to
  `SYSTEM_OPS_OUTPUT_LIMIT_BYTES` (default 1 MiB). Output is now read incrementally
  instead of buffered to EOF, so a command producing far more than that is stopped rather
  than held in memory and then handed to the caller in full. On a breach the response sets
  `truncated: true` and the captured text carries an explicit `[truncated: …]` marker —
  `truncated` is present on every response so a capped result can be told apart from a
  short one.

- Release workflow (`.github/workflows/release.yml`): a tag push cuts a GitHub
  Release. (Was added in `72232a6` and not recorded here at the time.)

### Changed

- **The log stream is now JSON end to end.** Records from uvicorn, fastmcp and the MCP SDK
  go through the same structlog processor chain as this server's own events instead of
  being written as plain text beside them, and every record carries a `logger` field
  naming its source. fastmcp sets `propagate = False` on its logger and attaches Rich
  handlers, which also meant its exception tracebacks — the records that matter most when
  something is wrong — never reached the JSON stream at all; that logger is now reclaimed.

- **uvicorn's per-request access log is off.** One line per request, on a server whose
  request volume is entirely MCP tool traffic, saying nothing the per-tool events do not
  already record. Measured on one rotated day-file: 154,109 access lines against 15,089
  structured events, so 91% of the file was untyped noise. uvicorn *errors* still log.

- The FastMCP startup banner is suppressed — 18 lines of ASCII art per start, on a
  headless service whose log is read with `grep`.

- `run_command` now kills the child by process group rather than killing `bash` alone.
  A timeout previously reaped the shell but left the commands it had spawned running.

- `ecosystem.config.js` now declares its `env` block explicitly rather than omitting
  it, so "no environment" reads as an assertion instead of an accident. (Was changed
  in `acc8c35` and not recorded here at the time.)

## [0.2.1] — 2026-07-20

### Security

- **[Low]** `ecosystem.config.js` now runs the server through `run-hardened.sh`, a
  wrapper that sets `ulimit -c 0` before exec'ing the venv python3 process. PM2
  fork_mode has no native ulimit option, so a crash could previously leave a core
  dump on disk (a stray 37MB dump was found and removed during HLOPS-1 remediation).
  Remainder of the `homelab-ops-mcp-v02` audit LOW deferred from the v0.2.0 deploy.

## [0.2.0] — 2026-07-16

Repo brought up to the current forge MCP repo standard. No tool behavior changes —
same six tools, same streamable-http transport, same wire contract.

### Added

- `pyproject.toml` — packaged with setuptools (`src/` layout), a `homelab-ops-mcp`
  console entry point, and a `dev` extra (pytest, pytest-cov, ruff, pip-audit).
- Test suite under `tests/` with 48 tests at ~96% coverage, including a regression
  test for the HLOPS-1 PM2 IPC env leak.
- GitHub Actions CI (`.github/workflows/ci.yml`): Python 3.11/3.12/3.13 matrix,
  SHA-pinned actions, `ruff check`, `ruff format --check`, `pytest --cov`, and
  `pip-audit --strict`.
- Structured JSON logging via `structlog` (on by default; `LOG_LEVEL` and `LOG_FILE`
  env vars). Command text and file contents are logged at DEBUG only.
- `ARCHITECTURE.md` and `CONTRIBUTING.md`.

### Changed

- Server code moved from a flat `server.py` into the `homelab_ops_mcp` package under
  `src/`. A thin root `server.py` shim is retained so the existing
  `python server.py --host … --port …` PM2 invocation keeps working after an editable
  install (`pip install -e .`).
- Expanded `.gitignore` to the standard set.

### Security

Remediates the `homelab-ops-mcp-v02` audit (1 Medium, 2 Low; no blockers):

- **[Medium]** `--host` now defaults to `127.0.0.1` instead of `0.0.0.0`. This server
  offers unauthenticated shell execution and filesystem access, so loopback is the safe
  default; pass `--host 0.0.0.0` explicitly to expose it (e.g. container reachability).
  The PM2 deploy already passed `127.0.0.1` explicitly, so there is no deploy-behavior change.
- **[Low]** `write_file` and `edit_file` now write atomically (temp file + `os.replace`),
  so a crash mid-write can no longer leave a truncated file. Existing file modes are preserved;
  newly created files keep a private `0600` mode.
- **[Low]** Removed a stray pre-fix core dump from the working tree and documented
  `ulimit -c 0` guidance for the deploy.

### Deploy note

- Deploying this version requires `pip install -e .` in the server's venv (installs the
  `homelab_ops_mcp` package) before restarting the PM2 process. Supersedes v0.1.1.

## [0.1.1] — 2026-07-16

### Fixed

- `run_command` now strips PM2's IPC environment variables (`NODE_CHANNEL_FD`,
  `NODE_CHANNEL_SERIALIZATION_MODE`, `NODE_UNIQUE_ID`) before spawning children.
  Under PM2 these leaked into shelled-out processes, causing any Node.js child
  (node, pnpm, tsc, etc.) to inherit a stray file descriptor and SIGABRT during
  teardown — 100% reproducible via `run_command`, 0% via a direct shell. (HLOPS-1)

## [0.1.0] — 2026-03-10

### Added

- Initial release of `homelab-ops-mcp` — shell and file access MCP server for the homelab ops agent
- `run_command(command, cwd, timeout)` — Execute shell commands via `bash -c`; returns stdout, stderr, exit_code
- `read_file(path)` — Read a file from the local filesystem
- `write_file(path, content)` — Write a file to the local filesystem
- `list_directory(path)` — List directory contents
- `get_processes(name_filter)` — Inspect running processes via psutil
- FastMCP streamable-http transport on configurable port
- Structured logging via structlog; optional InfluxDB and NATS telemetry (off by default)
- PM2 ecosystem config for forge deployment

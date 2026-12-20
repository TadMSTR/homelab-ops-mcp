"""ecosystem.config.js runs the release, never the checkout.

The PM2 app runs the console script from /opt/venvs/system-ops/current, a venv built outside
this checkout, with no wrapper (0.5.2 disables core dumps in main()). This pins it, so a revert
to a checkout path, a __dirname-relative one or run-hardened.sh fails here. The values are read
from the file's text: no node in the test environment, and each must be a plain string literal.
"""

import re
from pathlib import Path

ECOSYSTEM = Path(__file__).resolve().parent.parent / "ecosystem.config.js"
RELEASE = "/opt/venvs/system-ops/"


def _field(text: str, name: str) -> str:
    found = re.findall(rf'^\s*{name}:\s*"([^"]*)",\s*$', text, flags=re.M)
    assert len(found) == 1, f"expected one literal `{name}:` in ecosystem.config.js, found {found}"
    return found[0]


def _code(text: str) -> str:
    return re.sub(r"//[^\n]*", "", text)


def test_script_is_the_release_console_script():
    script = _field(ECOSYSTEM.read_text(), "script")
    assert script == RELEASE + "current/bin/homelab-ops-mcp", script


def test_cwd_is_outside_the_checkout():
    cwd = _field(ECOSYSTEM.read_text(), "cwd")
    checkout = str(ECOSYSTEM.parent)
    # exactly the release root or under it: a sibling such as /opt/venvs/system-ops-old is not it
    assert cwd == RELEASE.rstrip("/") or cwd.startswith(RELEASE), cwd
    assert not (cwd == checkout or cwd.startswith(checkout + "/")), cwd


def test_no_dirname_paths_and_no_wrapper():
    code = _code(ECOSYSTEM.read_text())
    assert "__dirname" not in code
    assert "run-hardened" not in code

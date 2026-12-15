"""Finds and starts Codex, OpenAI's coding agent, for runs paid through a ChatGPT sign-in.

No API key is involved: Codex signs in to your ChatGPT account, and a run uses your plan's
allowance. Codex keeps the sign-in, and a log of every conversation, in a folder of its own. Here
that is settings.CODEX_HOME rather than your personal ~/.codex, so your own Codex settings,
instructions and plugins do not reach the robot runs. Sign in once:

    .venv/bin/python scripts/codex_sign_in.py

The program is the version in settings.CODEX_VERSION, fetched by scripts/setup_codex.py.
"""

import os
import subprocess

from franka_rua import settings

# Environment variables that would make Codex use an API key, or another address, instead of the
# sign-in. They are never passed on to it.
NOT_PASSED_ON = ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL")
SIGN_IN_COMMAND = ".venv/bin/python scripts/codex_sign_in.py"
SETUP_COMMAND = ".venv/bin/python scripts/setup_codex.py"


def program():
    """The path of the Codex program kept in this project."""
    found = settings.CODEX_PROGRAM_HOME / "codex_cli_bin" / "bin" / "codex"
    if not found.exists():
        raise RuntimeError(f"Codex {settings.CODEX_VERSION} is not in the project yet; run  {SETUP_COMMAND}  once")
    return found


def surroundings(base=None):
    """The environment for Codex: the current one, minus API keys, plus this project's Codex folder."""
    kept = {name: value for name, value in (os.environ if base is None else base).items() if name not in NOT_PASSED_ON}
    kept["CODEX_HOME"] = str(settings.CODEX_HOME)
    return kept


def signed_in():
    """Whether Codex is signed in for this project: (True or False, what Codex says about it)."""
    if not settings.CODEX_HOME.exists():
        return False, "Not logged in"
    try:
        reply = subprocess.run([str(program()), "login", "status"], capture_output=True, text=True,
                               env=surroundings(), timeout=60)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as problem:
        return False, str(problem)
    said = [line for line in (reply.stdout + reply.stderr).splitlines() if line.strip() and not line.startswith("WARNING")]
    return reply.returncode == 0, (said[-1] if said else "no answer")

"""Fetches the Codex program that GPT runs use (about 400 MB). Needed once, and only for GPT.

    .venv/bin/python scripts/setup_codex.py

OpenRUA installs Codex 0.147.0, which OpenAI no longer offers its newer models to. This fetches the
version named in franka_rua/settings.py from the Python Package Index into .codex_program/. The one
OpenRUA installed is left alone. Run again, it does nothing if the right version is there.
"""

import json
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from franka_rua import codex, settings  # noqa: E402

PACKAGE = "openai-codex-cli-bin"


def version_there():
    """The version of the Codex in the project, from its own package file, or None."""
    try:
        label = json.loads((settings.CODEX_PROGRAM_HOME / "codex_cli_bin" / "codex-package.json").read_text())
        return label.get("version") if codex.program().exists() else None
    except (OSError, ValueError, RuntimeError):
        return None


def fetch():
    """Download into a folder beside the real one, and swap it in once complete. Returns a problem, or ""."""
    being_fetched = settings.CODEX_PROGRAM_HOME.with_name(settings.CODEX_PROGRAM_HOME.name + ".fetching")
    shutil.rmtree(being_fetched, ignore_errors=True)
    fetched = subprocess.run([sys.executable, "-m", "pip", "install", "--no-deps", "--disable-pip-version-check",
                              "--target", str(being_fetched), f"{PACKAGE}=={settings.CODEX_VERSION}"],
                             capture_output=True, text=True)
    if fetched.returncode != 0:
        shutil.rmtree(being_fetched, ignore_errors=True)
        return " ".join((fetched.stderr or fetched.stdout).split())[-400:]
    shutil.rmtree(settings.CODEX_PROGRAM_HOME, ignore_errors=True)
    being_fetched.rename(settings.CODEX_PROGRAM_HOME)
    return ""


def main():
    wanted = settings.CODEX_VERSION
    if version_there() != wanted:
        print(f"fetching Codex {wanted} (about 400 MB); this can take a few minutes", flush=True)
        problem = fetch()
        if problem:
            print(f"FAIL  Codex {wanted} could not be fetched: {problem}")
            return 1
    said = subprocess.run([str(codex.program()), "--version"], capture_output=True, text=True, input="", timeout=60)
    answer = ((said.stdout or said.stderr).strip().splitlines() or ["nothing"])[-1]
    if said.returncode != 0 or wanted not in answer:
        print(f"FAIL  Codex was fetched but does not start properly; it says: {answer}")
        return 1
    print(f"OK    {answer} is ready in {settings.CODEX_PROGRAM_HOME.name}")
    ready, said = codex.signed_in()
    print(f"NOTE  sign-in for this project: {said}" + ("" if ready else f"; next, run  {codex.SIGN_IN_COMMAND}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())

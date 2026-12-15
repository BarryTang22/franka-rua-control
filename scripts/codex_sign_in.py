"""Signs Codex in to your ChatGPT account, for this project only. Needed once, before GPT runs.

    .venv/bin/python scripts/codex_sign_in.py                 # opens a sign-in page in your browser
    .venv/bin/python scripts/codex_sign_in.py --device-auth   # without a browser: gives you a code

The sign-in is kept in .codex_home/, apart from your personal ~/.codex. That folder gives access to
your ChatGPT account: do not share or commit it (git ignores it). Signing in again replaces it.
"""

import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from franka_rua import codex, codex_models, settings  # noqa: E402


def main():
    try:
        program = codex.program()
    except RuntimeError as problem:
        print(f"FAIL  {problem}")
        return 1
    settings.CODEX_HOME.mkdir(mode=0o700, exist_ok=True)
    extra = ["--device-auth"] if "--device-auth" in sys.argv[1:] else []
    subprocess.run([str(program), "login", *extra], env=codex.surroundings())
    ready, said = codex.signed_in()
    print(f"\n{'OK   ' if ready else 'FAIL '} sign-in for this project: {said}")
    if ready:
        codex_models.refresh()
        print("NOTE  " + (codex_models.in_words() or "Codex kept no list of models"))
        print("NOTE  " + codex_models.standing(settings.GPT)[1])
    return 0 if ready else 1


if __name__ == "__main__":
    sys.exit(main())

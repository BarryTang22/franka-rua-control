#!/bin/bash
# Sets everything up inside this folder:
#
#     bash setup.sh
#
#   1. Fetches OpenRUA from its makers into third_party/, at the version this project was built on.
#   2. Makes a private Python in .venv/ and has OpenRUA's own installer fill it: OpenRUA, the
#      RoboUse tasks, and the simulator (MuJoCo and robosuite).
#
# Needs git and Python 3.11 or 3.12. To choose the Python:  PYTHON=/path/to/python bash setup.sh
# Safe to run again: steps that are already done are skipped.

set -u
cd "$(dirname "$0")" || exit 1

# The fence (franka_rua/fence.py) relies on internals of this exact version. After changing it, run
# checks/check_fence.py before letting an AI drive.
OPENRUA_URL="https://github.com/Open-RUA/uni-robot-agent.git"
OPENRUA_COMMIT="53510a3b6ce9e2c442d29a1ece912801032e3d95"   # 0.2.0
OPENRUA_DIR="third_party/uni-robot-agent"
ENV_DIR=".venv"

export PYTHONNOUSERSITE=1
export PIP_DISABLE_PIP_VERSION_CHECK=1

stop() {
  echo "FAIL  $1" >&2
  exit 1
}

# --- What is needed ---
command -v git >/dev/null || stop "git was not found"
base=""
for python in "${PYTHON:-}" python3.12 python3.11 python3; do
  if [ -n "$python" ] && "$python" -c 'import sys; sys.exit(sys.version_info[:2] not in ((3, 11), (3, 12)))' 2>/dev/null; then
    base=$(command -v "$python")
    break
  fi
done
[ -n "$base" ] || stop "Python 3.11 or 3.12 was not found; install one, or name it:  PYTHON=/path/to/python bash setup.sh"

# --- 1. OpenRUA ---
if [ ! -d "$OPENRUA_DIR/.git" ]; then
  echo "Fetching OpenRUA"
  mkdir -p third_party
  git clone --no-checkout "$OPENRUA_URL" "$OPENRUA_DIR" || stop "OpenRUA could not be fetched from $OPENRUA_URL"
fi
if [ "$(git -C "$OPENRUA_DIR" rev-parse HEAD)" != "$OPENRUA_COMMIT" ] || [ ! -f "$OPENRUA_DIR/pyproject.toml" ]; then
  git -C "$OPENRUA_DIR" checkout --quiet --detach "$OPENRUA_COMMIT" || stop "OpenRUA's version $OPENRUA_COMMIT could not be put in place"
fi
echo "OK    OpenRUA is in $OPENRUA_DIR"

# --- 2. The private Python ---
# OpenRUA's installer writes installed.txt as its last step, so that file marks a complete install.
if [ ! -f "$ENV_DIR/installed.txt" ]; then
  if [ -e "$ENV_DIR" ]; then
    aside="$ENV_DIR.incomplete-$(date +%Y%m%d-%H%M%S)"
    mv "$ENV_DIR" "$aside" || stop "the unfinished $ENV_DIR could not be moved aside"
    echo "NOTE  an unfinished install was moved to $aside; you can delete it"
  fi
  echo "Installing OpenRUA and the simulator (about 2 GB on disk), with $base"
  bash "$OPENRUA_DIR/scripts/robouse/setup.sh" mujoco "$PWD/$ENV_DIR" "$base" || stop "OpenRUA's installer did not finish; see above"
fi
"$ENV_DIR/bin/python" - <<'CHECK' || stop "the install is incomplete; delete .venv and run this again"
from importlib.metadata import version

print("OK    " + ", ".join(f"{name} {version(name)}" for name in ("uni-robot-agent", "robouse", "mujoco", "robosuite")))
CHECK

echo
echo "Ready. Next:"
echo "  $ENV_DIR/bin/python checks/check_table.py     # checks the table and its judge, a few minutes"
echo "  $ENV_DIR/bin/python scripts/demo.py --watch   # the arm tidies the table, without an AI"

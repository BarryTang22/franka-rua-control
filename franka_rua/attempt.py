"""One run: start the robot, let the AI work until it is done or a limit is reached, stop everything.

The AI is always started through franka_rua/fence.py, so it gets the robot's moves and nothing else.
How the run went is read afterwards from what OpenRUA wrote down (franka_rua/records.py).

API keys are only read from the environment. They are never written to a file or put on a command line.
"""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from franka_rua import codex, records, robot, settings

BACKSTOP_S = 60   # the AI is stopped this long after the time limit, if OpenRUA has not done so itself
# Environment variables that would quietly change a run. The last two would send the key in a form
# Anthropic's service refuses, or to another address.
OPENRUA_OWN = "UNI_ROBOT_AGENT_"
LEFT_OUT = ("ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL")


def ai_command(ai, folder, *, run_id, task, check_only=False):
    """The command that lets the AI drive the simulated robot, with all limits set."""
    command = [
        sys.executable, "-m", "franka_rua.fence", "run",
        "--integration", "robouse",
        "--env-url", robot.address(),
        "--agent", ai.route,
        "--model", ai.model,
        "--no-sam3",
        "--max-turns", str(task.max_decisions),
        "--episode-timeout-s", str(settings.TIME_LIMIT_S),
        "--output-dir", str(Path(folder) / "ai"),
        "--run-id", run_id,
    ]
    if ai.service:
        command += ["--provider-url", ai.service]
    if ai.money_limit:
        command += ["--claude-max-budget-usd", str(settings.SPEND_LIMIT_USD)]
    if ai.effort:
        command += ["--reasoning-effort", ai.effort]
    if ai.route == "codex":
        command += ["--codex-web-search", "disabled"]   # the fence switches it off too
    return command + ["--validate-config"] if check_only else command


def surroundings(ai):
    """The environment for the AI's program: only the key or sign-in of the AI in use is handed over."""
    not_passed_on = {*LEFT_OUT, *codex.NOT_PASSED_ON,
                     *(other.key_name for other in settings.AIS.values() if other.key_name != ai.key_name)}
    kept = {name: value for name, value in os.environ.items()
            if not name.startswith(OPENRUA_OWN) and name not in not_passed_on}
    if ai.sign_in:
        kept = codex.surroundings(kept)
    # The AI's program starts in an empty folder, and must find this project from there.
    kept["PYTHONPATH"] = os.pathsep.join(filter(None, [str(settings.PROJECT), os.environ.get("PYTHONPATH")]))
    return kept


def settings_accepted(ai, task):
    """Have OpenRUA check the settings: (True or False, what it said). Starts nothing and costs nothing."""
    command = ai_command(ai, settings.OUTPUTS / "settings-check", run_id="check", task=task, check_only=True)
    reply = subprocess.run(command, capture_output=True, text=True, env=surroundings(ai), cwd=settings.PROJECT)
    said = (reply.stderr + reply.stdout).strip()
    if reply.returncode == 0 and "Configuration valid" in reply.stdout:
        return True, said
    return False, (said.splitlines() or ["no reason given"])[-1]


def not_ready(ai):
    """What stands in the way of a run, as a list of sentences; empty when all is well."""
    problems = []
    if ai.sign_in:
        ready, said = codex.signed_in()
        if not ready:
            problems.append(f"Codex is not signed in for this project ({said}); run  {codex.SIGN_IN_COMMAND}  once")
    elif not os.environ.get(ai.key_name, "").strip():
        problems.append(
            f"no API key for {ai.name}: it is read from the environment variable {ai.key_name}. To set it without showing "
            f"it, type  read -s {ai.key_name}  then paste the key and press Enter, then type  export {ai.key_name}")
    if robot.port_open():
        problems.append(f"something is already listening on port {robot.PORT}; stop it first")
    return problems


def stop_group(program, patience_s=30):
    """Ask a program and everything it started to stop; insist if they do not."""
    for how in (signal.SIGINT, signal.SIGKILL):
        if program.poll() is not None:
            return
        try:
            os.killpg(program.pid, how)
        except ProcessLookupError:
            return
        try:
            program.wait(timeout=patience_s)
        except subprocess.TimeoutExpired:
            pass


def let_ai_work(command, folder, *, ai, quiet=False):
    """Let the AI work until it is done, saving what its program prints.

    Returns how the run ended: 'finished', 'out of time' or 'stopped by you'.
    """
    folder = Path(folder)
    workplace = folder / records.WORKPLACE   # an empty folder for the AI's program to start in
    workplace.mkdir()
    stop_at = time.time() + settings.TIME_LIMIT_S + BACKSTOP_S
    with open(folder / "ai_log.txt", "w") as log:
        program = subprocess.Popen(
            command, env=surroundings(ai), cwd=workplace, start_new_session=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
        )

        def copy():
            for line in program.stdout:
                if not quiet:
                    print("      | " + line.rstrip(), flush=True)
                log.write(line)
                log.flush()

        copier = threading.Thread(target=copy, daemon=True)
        copier.start()
        ending = "finished"
        try:
            program.wait(timeout=max(1.0, stop_at - time.time()))
        except subprocess.TimeoutExpired:
            ending = "out of time"
        except KeyboardInterrupt:
            ending = "stopped by you"
        finally:
            stop_group(program)
            copier.join(timeout=10)
    return ending


def run(task, layout, folder, *, ai, run_id, window=None, quiet=False):
    """One run on one table layout. `folder` must not exist yet; everything is written into it.

    `window` is an open franka_rua/window.py window to show the robot in; `quiet` keeps what the AI's
    program prints off the screen. Returns what let_ai_work does, or 'the robot did not start'.
    """
    folder = Path(folder)
    folder.mkdir(parents=True)
    with open(folder / "simulator_log.txt", "w") as log:
        service = robot.start(task, layout, folder / "environment", log, run_id=run_id,
                              watched=window.for_robot(run_id) if window else None)
        try:
            if not robot.wait_until_ready(service):
                return "the robot did not start"
            return let_ai_work(ai_command(ai, folder, run_id=run_id, task=task), folder, ai=ai, quiet=quiet)
        finally:
            robot.stop(service)

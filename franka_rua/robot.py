"""Starts and stops OpenRUA's simulated robot for one task and one layout number.

OpenRUA runs the simulator as a small local web service that the AI's moves are sent to. Its own
start script (scripts/robouse/run_robosuite.sh) fails under the bash 3.2 that macOS ships, so the
program behind it is started here directly.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

from franka_rua import settings

SERVICE = "uni_robot_agent.integrations.robouse.environment.server"
JUDGED_SERVICE = "franka_rua.judge"      # the same service, with our own table and its judge added
WATCHED_SERVICE = "franka_rua.watched"   # the same again, slowed down to be watched
PORT = 18780   # OpenRUA's default
WAIT_FOR_ROBOT_S = 240


def task_folder(task):
    """Where the task's description lives: in this project, or in the installed RoboUse collection."""
    if task.ours:
        return Path(task.folder)
    from robouse.tasks import bundled_tasks_root

    return Path(bundled_tasks_root()) / task.folder


def address(port=PORT):
    return f"http://127.0.0.1:{port}"


def port_open(port=PORT):
    with socket.socket() as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def wait_for_free_port(patience_s=30):
    """True once nothing is listening; the robot of the run before may still be closing."""
    give_up_at = time.time() + patience_s
    while port_open() and time.time() < give_up_at:
        time.sleep(0.5)
    return not port_open()


def start_command(task, layout, records, *, port=PORT, run_id="run", check_only=False, service=None):
    """The command that starts the service. `records` must be a folder that does not exist yet."""
    command = [
        sys.executable, "-m", service or (JUDGED_SERVICE if task.ours else SERVICE),
        "--backend", "robosuite",
        "--cameras", *task.cameras,
        "--no-depth",
        "--task-dir", str(task_folder(task)),
        "--output-dir", str(records),
        "--run-id", run_id,
        "--seed", str(int(layout)),
        "--port", str(port),
    ]
    return command + ["--check-only"] if check_only else command


def start(task, layout, records, log, *, watched=None, run_id="run"):
    """Start the robot with the task's table laid out for this layout number.

    `watched` is what franka_rua/window.py says the service must be told to be shown in a window.
    """
    command = start_command(task, layout, records, run_id=run_id, service=WATCHED_SERVICE if watched else None)
    return subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, cwd=settings.PROJECT,
                            env={**os.environ, **(watched or {})})


def wait_until_ready(service, port=PORT, patience_s=WAIT_FOR_ROBOT_S):
    """True once the service answers; False if it stopped by itself or took too long."""
    give_up_at = time.time() + patience_s
    while time.time() < give_up_at:
        if service.poll() is not None:
            return False
        if port_open(port):
            return True
        time.sleep(1)
    return False


def stop(service):
    if service.poll() is None:
        service.terminate()
        try:
            service.wait(timeout=20)
        except subprocess.TimeoutExpired:
            service.kill()
            service.wait(timeout=10)

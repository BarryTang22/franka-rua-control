"""MuJoCo's own window, showing the robot while it moves.

The window is a separate process. It opens a copy of the scene that the robot service saved and
follows the robot step by step (franka_rua/watched.py), filling in the positions in between. Being
a copy, it can be lit and coloured for a person without changing what the robot's cameras see.
One window stays open for a whole series of tables, and afterwards until you close it.

In the window: drag to turn, right-drag to move, scroll to zoom. Tab opens MuJoCo's panels.

Scripts use `RobotWindow`. The window process itself is started with `mjpython`, the interpreter
that MuJoCo needs for windows on macOS, where there is one.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from franka_rua import settings
from franka_rua.watched import FOLDER_NAME, HALF_SPEED, SCENE, SPEED_NAME, STANDS

NOW = "now.json"          # which table is on, and whether the series is over
LATEST = settings.OUTPUTS / "latest-window"   # which series opened a window last
PICTURES_A_SECOND = 60
# The first view: looks at, distance, azimuth, elevation.
CUBE_VIEW = (-0.17, 0.0, 1.04), 1.45, 140, -20
TIDY_VIEW = (-0.12, 0.0, 0.98), 1.75, 140, -28   # further off and higher, to see into the trays


class RobotWindow:
    """The script's side: starts the window and tells it which table is on."""

    def __init__(self, folder, say=print, seconds_a_step=HALF_SPEED):
        self.folder, self.say, self.seconds_a_step = Path(folder), say, seconds_a_step
        self.folder.mkdir(parents=True, exist_ok=True)
        self.window = self.table = None

    def open(self):
        self._write(done=False)
        LATEST.parent.mkdir(parents=True, exist_ok=True)
        LATEST.write_text(str(self.folder))
        starter = Path(sys.executable).with_name("mjpython")
        with open(self.folder / "window_log.txt", "w") as log:
            self.window = subprocess.Popen(
                [str(starter if starter.exists() else sys.executable), "-m", "franka_rua.window",
                 str(self.folder), str(os.getpid())],
                cwd=settings.PROJECT, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.say("the robot is shown in a window: drag to turn the view, scroll to zoom")

    def _write(self, done):
        draft = self.folder / f"new-{NOW}"
        draft.write_text(json.dumps({"table": self.table, "done": done, "seconds_a_step": self.seconds_a_step}))
        os.replace(draft, self.folder / NOW)

    def for_robot(self, table):
        """Turn to a table; returns what the robot service must be told, to be watched there."""
        self.table = str(table)
        self._write(done=False)
        return {FOLDER_NAME: str(self.folder / self.table), SPEED_NAME: str(self.seconds_a_step)}

    def close(self):
        self._write(done=True)
        if self.window.poll():   # ended by itself, with a problem
            self.say(f"the window did not work; see {self.folder / 'window_log.txt'}")
        elif self.window.poll() is None:
            self.say("the window stays open to look around in; close it when you are done")
        if self.window.poll() is not None:
            _clear(self.folder)


def is_our_table(scene):
    """Whether this is the table to tidy, not the one with the cube."""
    import mujoco

    return mujoco.mj_name2id(scene, mujoco.mjtObj.mjOBJ_BODY, "green_coaster") >= 0


def dress(scene):
    """Make the copy pleasant to look at: plain room, wooden table, soft light and shadows."""
    looks = {   # colour, and how much it glows by itself: the room glows, so its corners hardly show
        "walls_mat": ((0.150, 0.156, 0.165), 4.6), "floorplane": ((0.36, 0.37, 0.385), 1.35),
        "table_ceramic": ((0.70, 0.60, 0.48), 0), "table_legs_metal": ((0.35, 0.37, 0.40), 0),
        "cube_redwood_mat": ((0.90, 0.16, 0.12), 0),
    }
    for number in range(scene.nmat):
        if scene.material(number).name in looks:
            colour, glow = looks[scene.material(number).name]
            scene.mat_texid[number] = -1
            scene.mat_rgba[number] = (*colour, 1)
            scene.mat_emission[number] = glow
            scene.mat_specular[number] = scene.mat_reflectance[number] = 0
    if scene.nlight:
        lamp = np.array([0.9, -0.9, 2.6])
        towards = np.array([0, 0, 0.8]) - lamp
        scene.light_pos[0], scene.light_dir[0] = lamp, towards / np.linalg.norm(towards)
        scene.light_castshadow[0], scene.light_cutoff[0] = 1, 60
        scene.light_diffuse[0], scene.light_specular[0], scene.light_ambient[0] = 0.55, 0.2, 0
    scene.vis.headlight.ambient[:], scene.vis.headlight.diffuse[:], scene.vis.headlight.specular[:] = 0.38, 0.28, 0.05
    scene.vis.quality.offsamples, scene.vis.quality.shadowsize = 8, 8192


def set_view(scene, camera, options):
    """The first view, without collision shapes and markers."""
    looks_at, camera.distance, camera.azimuth, camera.elevation = TIDY_VIEW if is_our_table(scene) else CUBE_VIEW
    camera.lookat[:] = looks_at
    options.geomgroup[:] = 0
    options.geomgroup[1] = 1
    options.sitegroup[:] = 0


def in_between(scene, stands, at):
    """The state at a moment between two steps; `at` counts steps, so 2.5 is halfway from 2 to 3."""
    import mujoco

    before = min(int(at), len(stands) - 1)
    stand = stands[before].copy()
    if before + 1 < len(stands) and at > before:
        change = np.zeros(scene.nv)
        mujoco.mj_differentiatePos(scene, change, 1.0, stands[before], stands[before + 1])
        mujoco.mj_integratePos(scene, stand, change, at - before)
    return stand


def read_stands(place, size):
    numbers = np.fromfile(place, dtype="<f8") if place.exists() else np.zeros(0)
    return numbers[:len(numbers) // size * size].reshape(-1, size)


def _clear(folder):
    """Remove scenes nobody opened (70 MB each), such as those of tables after the window was closed."""
    for left in Path(folder).glob(f"*/{SCENE}"):
        left.unlink(missing_ok=True)


def _running(program):
    try:
        os.kill(program, 0)
    except ProcessLookupError:
        return False
    return True


def show(folder, started_by):
    """The window's side: follow the robot from table to table until the window is closed."""
    import mujoco
    import mujoco.viewer

    folder, window, scene, table = Path(folder), None, None, None
    at, stands, last_look = 0.0, np.zeros((0, 1)), time.monotonic()
    try:
        while window is None or window.is_running():
            now = json.loads((folder / NOW).read_text())
            if not now["done"] and not _running(started_by):
                return   # the script was stopped half-way
            if now["done"] and (window is None or LATEST.read_text() != str(folder)):
                return   # nothing was ever shown, or a newer series has its own window
            shown_to_the_end = at >= len(stands) - 1
            if now["table"] != table and shown_to_the_end and (folder / str(now["table"]) / SCENE).exists():
                table, at = now["table"], 0.0
                saved = folder / table / SCENE
                fresh = mujoco.MjModel.from_binary_path(str(saved))
                saved.unlink()   # large, and not needed again
                if window is None:
                    scene = fresh
                    dress(scene)
                    state = mujoco.MjData(scene)
                    stands = read_stands(folder / table / STANDS, scene.nq)
                    if len(stands):
                        state.qpos[:] = stands[0]
                    mujoco.mj_forward(scene, state)
                    window = mujoco.viewer.launch_passive(scene, state, show_left_ui=False, show_right_ui=False)
                    with window.lock():
                        set_view(scene, window.cam, window.opt)
                else:   # the same scene, but for the size of the cube
                    with window.lock():
                        scene.geom_size[:] = fresh.geom_size
                last_look = time.monotonic()
            passed, last_look = time.monotonic() - last_look, time.monotonic()
            if window is not None:
                stands = read_stands(folder / table / STANDS, scene.nq)
                behind = len(stands) - 1 - at
                at = min(len(stands) - 1, at + passed / now["seconds_a_step"] * (1.2 if behind > 3 else 1.0))
                if len(stands):
                    with window.lock():
                        state.qpos[:] = in_between(scene, stands, max(0.0, at))
                        mujoco.mj_kinematics(scene, state)
                        mujoco.mj_camlight(scene, state)
                window.sync()
            time.sleep(1 / PICTURES_A_SECOND)
    finally:
        if window is not None:
            window.close()
        _clear(folder)


if __name__ == "__main__":
    show(sys.argv[1], int(sys.argv[2]))

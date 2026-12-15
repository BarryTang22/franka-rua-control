"""OpenRUA's simulator service, slowed down and reporting every step, so that a person can watch.

After each robot step the state of every joint and object is written to a file, and the service
waits a moment. franka_rua/window.py follows that file. The moves themselves are the same, made in
the same steps as when nobody watches.
"""

import os
import time
from pathlib import Path

FOLDER_NAME = "FRANKA_RUA_LIVE_FOLDER"            # environment variable: where to write
SPEED_NAME = "FRANKA_RUA_LIVE_SECONDS_A_STEP"     # environment variable: how long each step should take
SCENE = "scene.mjb"      # the whole scene as MuJoCo holds it, written once per table
STANDS = "stands.bin"    # joint and object positions, one row added per robot step
HALF_SPEED = 0.1         # a robot step is 0.05 s of simulated time


def show_steps(folder, seconds_a_step=HALF_SPEED):
    """Have every robot step written into `folder`, and take long enough to be seen."""
    import mujoco
    from robouse.core.session import Episode

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    record_as_usual = Episode._record_frame
    shown_at = [0.0]

    def record_and_show(episode, force=False):
        record_as_usual(episode, force)
        scene, state = episode.backend.mj_model_data()
        if not (folder / STANDS).exists():
            being_written = folder / f"new-{SCENE}"   # swapped in whole, so a half-written file is never read
            mujoco.mj_saveModel(scene, str(being_written), None)
            os.replace(being_written, folder / SCENE)
        with open(folder / STANDS, "ab") as stands:
            stands.write(state.qpos.astype("<f8").tobytes())
        time.sleep(max(0.0, shown_at[0] + seconds_a_step - time.monotonic()))
        shown_at[0] = time.monotonic()

    Episode._record_frame = record_and_show


def main():
    from uni_robot_agent.integrations.robouse.environment import server

    from franka_rua import judge

    judge.install()   # makes no difference to environments other than our own table
    show_steps(os.environ[FOLDER_NAME], seconds_a_step=float(os.environ.get(SPEED_NAME, HALF_SPEED)))
    server.main()


if __name__ == "__main__":
    main()

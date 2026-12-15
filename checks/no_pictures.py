"""The robot service with blank pictures, for the checks: it needs no graphics and starts quickly.

The table, the arm, the physics and the judge stay the real ones. Run as a program, this is
OpenRUA's robot service as franka_rua/judge.py starts it, except that nothing is drawn.
"""

from contextlib import contextmanager
from types import SimpleNamespace

import numpy as np

from franka_rua import judge


@contextmanager
def no_pictures():
    """Leave out the film and the cameras, and add our table and its judge as the robot service does."""
    from robouse.core.session import Episode
    from uni_robot_agent.integrations.robouse.environment import adapter
    from uni_robot_agent.services.environment.snapshots import CameraFrame

    kept = Episode._record_frame, adapter.CameraCapture
    Episode._record_frame = lambda episode, force=False: None
    adapter.CameraCapture = lambda model, data, cameras, **how: SimpleNamespace(
        cameras=dict(cameras), close=lambda: None,
        capture=lambda names: {name: CameraFrame(np.zeros((8, 8, 3), dtype=np.uint8)) for name in names})
    judge.install()
    try:
        yield
    finally:
        Episode._record_frame, adapter.CameraCapture = kept


if __name__ == "__main__":
    with no_pictures():
        judge.main()

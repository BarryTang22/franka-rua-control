"""The table to tidy, with a Franka Panda standing at it, as a robosuite environment.

The arm, its controller and the physics are robosuite's; only what stands on the table is defined
here. Which objects there are and where they stand comes from the task's description
(franka_rua/tasks/tidy_table/task.md).

robosuite finds an environment by name once its class has been defined, so the program that runs
the robot must import this module first (franka_rua/judge.py does). Neither OpenRUA nor robosuite
is modified.

A layout number fixes where the blocks and the glass start. The trays and the coaster never move.
"""

import xml.etree.ElementTree as ET

import numpy as np
from robouse.backends.robosuite.backend import RobosuiteBackend, _import_robosuite

_import_robosuite()   # loads robosuite the way RoboUse does, macOS settings included

from robosuite.environments.manipulation.manipulation_env import ManipulationEnv  # noqa: E402
from robosuite.models.arenas import TableArena  # noqa: E402
from robosuite.models.tasks import ManipulationTask  # noqa: E402

TABLE_SIZE = (0.8, 0.8, 0.05)   # metres, as on robosuite's own tables
TABLE_TOP = 0.8                 # height of the table's surface
# robosuite's geom groups: 0 for collision shapes, 1 for visual ones; 3 is shown by no camera.
WEIGHED, SEEN, HIDDEN = 0, 1, 3
WALL = 0.004                    # half the thickness of a tray's wall
FLOOR = 0.002                   # half the thickness of a tray's floor
COASTER = 0.0015                # half the thickness of the coaster
COLOURS = {
    "red": (0.80, 0.10, 0.10), "blue": (0.10, 0.25, 0.80), "light blue": (0.45, 0.80, 0.90),
    "white": (0.96, 0.96, 0.96), "black": (0.07, 0.07, 0.08), "green": (0.15, 0.60, 0.25),
    "wood": (0.58, 0.46, 0.34),
}


def _numbers(values):
    return " ".join(f"{value:.6g}" for value in values)


def _shape(body, kind, size, colour, at=(0, 0, 0), group=SEEN, **more):
    """One solid shape, used for both collision and display."""
    ET.SubElement(body, "geom", type=kind, size=_numbers(size), pos=_numbers(at), group=str(group),
                  rgba=_numbers((*COLOURS[colour], 1)), friction="1 0.005 0.0001", **more)


class FrankaTable(ManipulationEnv):
    """robosuite's table and Franka Panda, with the objects of a task's scenario on it."""

    top, coaster_height = TABLE_TOP, 2 * COASTER   # for the judge

    def __init__(self, robots, scenario, seed=None, use_object_obs=None, reward_shaping=None, **how):
        # RoboUse passes the last two to every robosuite environment; this one has no use for them.
        self.scenario, self.layout = scenario, seed
        self.things = {thing["name"]: thing for thing in scenario["things"]}
        self.places = {place["name"]: place for place in scenario["places"]}
        self._start_watching()
        super().__init__(robots=robots, seed=seed, **how)

    # --- Setting the table ---

    def _load_model(self):
        super()._load_model()
        robot = self.robots[0].robot_model
        robot.set_base_xpos(robot.base_xpos_offset["table"](TABLE_SIZE[0]))
        arena = TableArena(table_full_size=TABLE_SIZE, table_offset=(0, 0, TABLE_TOP))
        arena.set_origin([0, 0, 0])
        arena.table_visual.attrib.pop("material")   # nearly white, so a white tray would be lost on it
        arena.table_visual.set("rgba", _numbers((*COLOURS["wood"], 1)))
        for name, view in self.scenario["cameras"].items():
            towards = np.subtract(view["looks_at"], view["stands_at"])
            right = np.cross(towards, view.get("up", (0, 0, 1)))
            arena.worldbody.append(ET.Element(
                "camera", name=name, mode="fixed", pos=_numbers(view["stands_at"]), fovy=str(view["degrees"]),
                xyaxes=_numbers((*right, *np.cross(right, towards)))))
        for name, place in self.places.items():
            self._build_place(ET.SubElement(arena.worldbody, "body", name=name, pos=_numbers((*place["at"], TABLE_TOP))), place)
        for name, thing in self.things.items():
            half = thing["height"] / 2
            body = ET.SubElement(arena.worldbody, "body", name=name, pos=_numbers((*thing["around"], TABLE_TOP + half)))
            ET.SubElement(body, "freejoint", name=name)
            if thing["kind"] == "block":
                _shape(body, "box", (half, half, half), thing["colour"], group=WEIGHED, density="500")
            else:
                _shape(body, "cylinder", (thing["width"] / 2, half), thing["colour"], group=WEIGHED, density="1000")
        self.model = ManipulationTask(mujoco_arena=arena, mujoco_robots=[robot])

    @staticmethod
    def _build_place(body, place):
        half = place["width"] / 2
        if place["kind"] == "coaster":
            _shape(body, "cylinder", (half, COASTER), place["colour"], (0, 0, COASTER))
            return
        wall = place["wall"] / 2
        _shape(body, "box", (half, half, FLOOR), place["colour"], (0, 0, FLOOR))
        for side in (-1, 1):
            _shape(body, "box", (WALL, half, wall), place["colour"], (side * (half - WALL), 0, wall))
            _shape(body, "box", (half, WALL, wall), place["colour"], (0, side * (half - WALL), wall))

    def _reset_internal(self):
        super()._reset_internal()
        scene = self.sim.model._model
        # Hide the arm's collision shapes, which would cover the arm itself in the AI's pictures.
        scene.geom_group[scene.geom_group == WEIGHED] = HIDDEN
        scene.geom_group[list(self._shapes)] = SEEN
        luck = np.random.default_rng(self.layout)   # its own generator, so a layout is the same table every time
        for name, thing in self.things.items():
            spot = np.add(thing["around"], luck.uniform(-1, 1, 2) * self.scenario["starts_within"])
            self.sim.data.set_joint_qpos(name, np.array([*spot, TABLE_TOP + thing["height"] / 2, 1, 0, 0, 0]))
        self._start_watching()

    def _setup_references(self):
        super()._setup_references()
        scene = self.sim.model._model
        self._joints = {name: scene.joint(name) for name in self.things}
        self._robot_shapes = {number for number in range(scene.ngeom)
                              if scene.body(scene.geom_bodyid[number]).name.startswith(("robot0_", "gripper0_"))}
        self._shapes = {scene.body(name).geomadr[0]: name for name in self.things}

    # --- How things stand ---

    def position(self, name):
        """The centre of an object, in metres."""
        return self.sim.data._data.body(name).xpos.copy()

    def tilt(self, name):
        """How far an object leans over, in degrees."""
        return float(np.degrees(np.arccos(np.clip(self.sim.data._data.body(name).xmat[8], -1, 1))))

    def touched(self):
        """The objects that any part of the robot is touching."""
        state = self.sim.data._data
        pairs = [(int(one), int(other)) for one, other in state.contact.geom[:state.ncon]]
        return {self._shapes[one] for pair in pairs for one, other in (pair, pair[::-1])
                if one in self._shapes and other in self._robot_shapes}

    # --- Watching how things are handled ---

    def _start_watching(self):
        self.fastest_down = dict.fromkeys(self.things, 0.0)    # metres a second
        self.furthest_over = dict.fromkeys(self.things, 0.0)   # degrees

    def _pre_action(self, action, policy_step=False):
        """Called by robosuite before each of the 25 physics steps that make up one robot step."""
        super()._pre_action(action, policy_step)
        for name, joint in self._joints.items():
            self.fastest_down[name] = max(self.fastest_down[name], -float(self.sim.data._data.qvel[joint.dofadr[0] + 2]))
            self.furthest_over[name] = max(self.furthest_over[name], self.tilt(name))

    # --- What robosuite asks of an environment ---

    def reward(self, action=None):
        return 0.0

    def _check_success(self):
        return False   # not used: franka_rua/judge.py judges the table at the end of a run


def set_table(task_folder, layout):
    """The same table in this process, built the way the robot service builds it. Draws nothing.

    Returns RoboUse's wrapper; the environment is its `.env`. Call `.close()` when done.
    """
    from uni_robot_agent.integrations.robouse.tasks import load

    world = RobosuiteBackend(load(task_folder)[0].spec)
    world.reset(int(layout))
    return world

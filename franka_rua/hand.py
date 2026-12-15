"""The robot's hand, driven from Python through the same moves OpenRUA offers an AI."""

import numpy as np

OPEN, ARM = 1.0, "arm"


class Hand:
    """Wraps an OpenRUA session; every move goes through `session.tools.call`, as an AI's would."""

    def __init__(self, session):
        self.session = session
        self.asked = []          # every move asked for, and what came back
        self.position = None
        self.turn = None         # the hand's orientation, kept as it is at the start
        self.ended = False

    def ask(self, move, details=None):
        reply = self.session.tools.call(move, details or {})
        answer = reply.to_dict()
        state = answer.get("state") or {}
        arm = (state.get("arms") or {}).get(ARM) or {}
        if arm.get("control_pose"):
            self.position = np.array(arm["control_pose"]["position"], dtype=float)
        self.ended = bool(state.get("ended", self.ended))
        self.asked.append({
            "move": move, "asked": details, "worked": reply.success, "problem": reply.error,
            "hand": None if self.position is None else self.position.round(4).tolist(),
            "opening": arm.get("gripper"), "feedback": answer.get("feedback"),
            "steps_left": answer.get("remaining_steps"), "ended": self.ended,
        })
        return reply, answer

    def look(self):
        """Read where the hand is and how it is turned, without moving anything."""
        from uni_robot_agent.tools.gripper.pose import quaternion_to_rpy

        reply, answer = self.ask("capture_scene")
        if not reply.success:
            raise RuntimeError(f"could not look at the table: {reply.error}")
        pose = answer["state"]["arms"][ARM]["control_pose"]
        self.turn = [float(angle) for angle in quaternion_to_rpy(pose["quaternion"])]

    def go_to(self, spot, *, opening=None, care="standard", near_enough=0.02, tries=6):
        """Ask for moves towards a spot until the hand is there; returns how far off it ended, in metres."""
        spot = np.asarray(spot, dtype=float)
        target = {"arm": ARM, "pose": [*spot.tolist(), *self.turn]}
        if opening is not None:
            target["gripper"] = opening
        for _ in range(tries):
            reply, _ = self.ask("move", {"profile": care, "targets": [target]})
            off = float(np.linalg.norm(spot - self.position))
            if self.ended or not reply.success or off < near_enough:
                break
        return off

    def close(self):
        self.ask("grasp", {"targets": [{"arm": ARM}], "steps": 12})

    def let_go(self):
        self.ask("release", {"targets": [{"arm": ARM}], "steps": 12})

---
schema_version: '1.3'
task:
  name: franka-rua/tidy-table
  description: Put two blocks in their trays and a glass on its coaster
metadata:
  suite: franka-rua
agent:
  timeout_sec: 1200
verifier:
  timeout_sec: 120
robouse:
  id: franka-tidy-table
  backend: robosuite
  env: FrankaTable          # defined in franka_rua/table.py, on robosuite's Franka Panda
  robots: Panda
  controller: BASIC
  seed: 0
  max_steps: 2000
  camera: front
  cameras: [front, top]
  image_size: 320
  skills: true
  success_mode: final
  env_kwargs:
    scenario:               # metres; x away from the arm, y to the arm's left, both from the middle of the table
      starts_within: 0.04   # each layout number starts every object up to this far from its spot below, both ways
      things:
      - {name: red_block, kind: block, colour: red, height: 0.04, around: [0.10, -0.18]}
      - {name: blue_block, kind: block, colour: blue, height: 0.04, around: [0.10, 0.0]}
      - {name: glass, kind: glass, colour: light blue, height: 0.08, width: 0.04, around: [0.10, 0.18]}
      places:
      - {name: white_tray, kind: tray, colour: white, width: 0.16, wall: 0.03, at: [-0.14, -0.20]}
      - {name: black_tray, kind: tray, colour: black, width: 0.16, wall: 0.03, at: [-0.14, 0.20]}
      - {name: green_coaster, kind: coaster, colour: green, width: 0.09, at: [-0.14, 0.0]}
      cameras:
        front: {stands_at: [0.62, 0.0, 1.50], looks_at: [-0.03, 0.0, 0.80], degrees: 38}
        top: {stands_at: [0.0, 0.0, 1.80], looks_at: [0.0, 0.0, 0.80], up: [-1, 0, 0], degrees: 38}
      # What franka_rua/judge.py goes by. If you change it, change the wording for the AI below to match;
      # checks/check_table.py compares the two.
      goals:
      - {put: red_block, into: white_tray}
      - {put: blue_block, into: black_tray}
      - {put: glass, onto: green_coaster, leans_at_most: 10}
      # Metres a second and degrees. Lowered by the arm, the glass comes down at 0.06 to 0.22; let go of
      # 1 cm too high it lands at about 0.39, 2 cm too high at about 0.6.
      care:
      - {handle: glass, falls_at_most: 0.45, leans_at_most: 45}
---

# Tidy the table

Put away the three things on this table.

A Franka robot arm stands at the table. On the side of the table away from the arm lie a red block, a blue block and a glass (the small light-blue cylinder, standing upright). On the side near the arm are a white tray and a black tray, with a flat green coaster between them.

**Goal:**

- The red block goes into the white tray.
- The blue block goes into the black tray.
- The glass goes on the green coaster, standing upright. It is fragile: set it down gently. If it is dropped or knocked over at any moment, it is broken and the whole job has failed.

Everything must be let go of at the end. When you believe all three things are where they belong, finish.

## The robot and the table

- The arm is a Franka Emika Panda with a two-finger gripper. It starts with the gripper pointing down, which is right for all of this: keep the orientation it starts with. The fingers close along the y axis.
- Positions are in metres: x points away from the arm's base, y to the arm's left, z up. The arm's base stands at x = -0.56, y = 0. The table top is at z = 0.80 and reaches from -0.40 to 0.40 in both x and y. Everything you need is within the arm's reach.
- The measured hand position is the point between the fingertips. Fully open, the fingers are 8 cm apart.
- The blocks are cubes of 4 cm. The glass is 8 cm tall and 4 cm wide. The trays have walls 3 cm high, so carry things well above them.
- Two cameras look at the table. `front` stands across the table and looks back at the arm: in its picture, right is +y and down, towards the camera, is +x. `top` looks straight down, with the arm at the top of its picture: right is +y and down is +x there too. The arm hides part of the table from `top`, more so at the start; `front` sees past it. A camera's calibration, where given, turns a spot in its picture into a position on the table.
- You are not told where the blocks and the glass are: find them in the pictures. They start somewhere else every time; the trays and the coaster never move.

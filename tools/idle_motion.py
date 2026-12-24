"""Generate a portable Spine 4.2 idle from one cutout, without a game install.

The image is one continuous weighted surface: joints cannot expose holes.
All pivots and falloffs are relative to the visible bounds, not PNG padding.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from spine_static_preview import _bone_worlds, _mesh_vertices

COLS, ROWS = 18, 26
STEPS = 32
PRESETS = {"自然呼吸": (4.0, 1.0), "轻风": (4.8, 1.45), "安静": (5.6, 0.55)}


@dataclass(frozen=True)
class Joint:
    name: str
    pivot: tuple[float, float]
    center: tuple[float, float]
    radius: tuple[float, float]
    turn: float
    dx: float
    dy: float
    phase: float

    def influence(self, x, y):
        d = sum(((v - c) / r) ** 2 for v, c, r in zip((x, y), self.center, self.radius))
        k = min(1.0, max(0.0, (1 - d) / 0.8))
        return k * k * (3 - 2 * k)


DEFAULT_JOINTS = (
    Joint("head", (.50, .32), (.50, .12), (.52, .30), -.68, .0005, .0006, .55),
    Joint("left", (.24, .28), (.08, .44), (.30, .42), 1.0, -.002, .0008, -1.0),
    Joint("right", (.76, .28), (.92, .44), (.30, .42), .92, -.002, -.0008, -1.35),
)


def _grid():
    # Spine stores the perimeter first; the other vertices are interior.
    points = [(x, y) for y in range(ROWS + 1) for x in range(COLS + 1)]
    hull = ([(x, 0) for x in range(COLS)] + [(COLS, y) for y in range(ROWS)]
            + [(x, ROWS) for x in range(COLS, 0, -1)]
            + [(0, y) for y in range(ROWS, 0, -1)])
    perimeter = set(hull)
    return hull + [p for p in points if p not in perimeter]


GRID = _grid()
INDEX = {p: i for i, p in enumerate(GRID)}
CELLS = [(INDEX[x, y], INDEX[x, y+1], INDEX[x+1, y+1], INDEX[x+1, y])
         for y in range(ROWS) for x in range(COLS)]


def visible_bounds(image):
    alpha = image.getchannel("A")
    box = alpha.point(lambda a: 255 if a >= 32 else 0).getbbox()
    if not box or min(box[2] - box[0], box[3] - box[1]) < 8:
        raise ValueError("没有足够的可见人物，请换一张立绘。")
    return box


def make_rig(image: Image.Image, preset="自然呼吸", *, joints=DEFAULT_JOINTS, strength=1.0):
    seconds, amplitude = PRESETS[preset]
    if not 0.1 <= strength <= 2.0:
        raise ValueError("动作强度应在 0.1–2.0 之间。")
    amplitude *= strength
    left, top, right, bottom = visible_bounds(image)
    width, height = right - left, bottom - top
    cx = (left + right) / 2
    body = Joint("breath", (.5, .86), (.5, .25), (1, 1), .26, .0009, .0046, 0)
    bones = [{"name": "root"}]
    tracks = {}
    pivots = [(0, 0)]
    for i, joint in enumerate((body, *joints)):
        if joint.name in tracks or joint.name == "root":
            raise ValueError(f"Duplicate joint: {joint.name}")
        px, py = (joint.pivot[0] - .5) * width, (1 - joint.pivot[1]) * height
        parent = 1 if i else 0
        bones.append({"name": joint.name, "parent": bones[parent]["name"],
                      "x": px - pivots[parent][0], "y": py - pivots[parent][1]})
        pivots.append((px, py))
        tracks[joint.name] = {"rotate": [], "translate": []}
        for n in range(STEPS + 1):
            angle = math.tau * (n % STEPS) / STEPS + joint.phase
            t = round(n * seconds / STEPS, 6)
            sway = math.sin(angle + .65) * amplitude
            rise = (math.sin(angle) + .12 * math.sin(2 * angle)) * amplitude
            tracks[joint.name]["rotate"].append({"time": t, "value": round(sway * joint.turn, 5)})
            tracks[joint.name]["translate"].append({
                "time": t, "x": round(sway * joint.dx * height, 5),
                "y": round(rise * joint.dy * height, 5),
            })

    vertices, uvs, triangles = [], [], []
    for col, row in GRID:
        u, v = col / COLS, row / ROWS
        x, y = image.width * u, image.height * v
        tx, ty = (x - left) / width, (y - top) / height
        k = min(1.0, max(0.0, (1 - ty) / .62))
        movable = k * k * (3 - 2 * k)
        weights = [(0, 1 - movable)]
        remaining = movable
        for index, joint in enumerate(joints, 2):
            amount = remaining * joint.influence(tx, ty)
            weights.append((index, amount))
            remaining -= amount
        weights.append((1, remaining))
        active = [(idx, w) for idx, w in weights if w > 1.e-6]
        total = sum(w for _, w in active)
        vertices.append(len(active))
        for idx, weight in active:
            px, py = pivots[idx]
            vertices.extend((idx, round(x - cx - px, 5), round(bottom - y - py, 5),
                             round(weight / total, 8)))
        uvs.extend((round(u, 8), round(v, 8)))
    for a, b, c, d in CELLS:
        triangles.extend((a, d, b, b, d, c))
    surface = {"type": "mesh", "uvs": uvs, "triangles": triangles, "vertices": vertices,
               "hull": 2 * (COLS + ROWS), "width": image.width, "height": image.height}
    digest = hashlib.sha256(json.dumps([bones, tracks, surface]).encode()).hexdigest()
    return {
        "bsm": {"generator": "weighted-idle-v1"},
        "skeleton": {"hash": digest[:16], "spine": "4.2.43", "x": -width / 2, "y": 0,
                     "width": width, "height": height, "fps": 30},
        "bones": bones, "slots": [{"name": "body", "bone": "root", "attachment": "figure"}],
        "skins": [{"name": "default", "attachments": {"body": {"figure": surface}}}],
        "animations": {"idle": {"bones": tracks}},
    }


def write_package(image, rig, destination: Path):
    destination.mkdir(parents=True, exist_ok=False)
    (destination / "skeleton.json").write_text(
        json.dumps(rig, separators=(",", ":"), allow_nan=False), encoding="utf-8")
    size = f"{image.width},{image.height}"
    (destination / "skeleton.atlas").write_text(
        f"skeleton.png\nsize:{size}\nfilter:Linear,Linear\npma:false\nfigure\nbounds:0,0,{size}\n",
        encoding="utf-8")
    image.save(destination / "skeleton.png")
    return sorted(destination.iterdir())


def pose_vertices(rig, phase):
    """Evaluate just the linear keys emitted above, in Spine world coordinates."""
    tracks = rig["animations"]["idle"]["bones"]
    frame = phase % 1 * STEPS
    n = int(frame)
    t = frame - n

    def sample(keys, field):
        return keys[n][field] * (1 - t) + keys[n + 1][field] * t

    bones = [dict(bone) for bone in rig["bones"]]
    for bone in bones[1:]:
        track = tracks[bone["name"]]
        bone["rotation"] = sample(track["rotate"], "value")
        for axis in ("x", "y"):
            bone[axis] += sample(track["translate"], axis)
    worlds, _ = _bone_worlds({"bones": bones})
    mesh = rig["skins"][0]["attachments"]["body"]["figure"]
    return _mesh_vertices(mesh, worlds[0], worlds)


class LoopPreview:
    """Low-cost inverse warp of the same weighted grid for interactive playback."""
    def __init__(self, image, rig, size):
        self.rig = rig
        self.seconds = rig["animations"]["idle"]["bones"]["breath"]["rotate"][-1]["time"]
        l, t, r, b = visible_bounds(image)
        self.scale = min(size[0] / (r - l), size[1] / (b - t)) * .91
        self.cx = (l + r) / 2
        self.bottom = b
        self.original_size = image.size
        w, h = max(1, round(image.width * self.scale)), max(1, round(image.height * self.scale))
        self.texture = image.resize((w, h), Image.Resampling.LANCZOS).convert("RGBa")
        self.size = size
        self.origin = (round(size[0] / 2 - self.cx * self.scale),
                       round((size[1] - (b - t) * self.scale) / 2 - t * self.scale))
        self.points = [(round(w * x / COLS), round(h * y / ROWS)) for x, y in GRID]

    def frame(self, phase):
        positions = pose_vertices(self.rig, phase)
        samples = []
        for (col, row), (x, y), (px, py) in zip(GRID, positions, self.points):
            dx = x + self.cx - col * self.original_size[0] / COLS
            dy = self.bottom - y - row * self.original_size[1] / ROWS
            samples.append((px - dx * self.scale, py - dy * self.scale))
        mesh = [((*self.points[a], *self.points[c]),
                 (*samples[a], *samples[b], *samples[c], *samples[d]))
                for a, b, c, d in CELLS if self.points[a][0] < self.points[c][0]
                and self.points[a][1] < self.points[c][1]]
        texture = self.texture.transform(self.texture.size, Image.Transform.MESH, mesh,
                                         resample=Image.Resampling.BILINEAR)
        result = Image.new("RGBA", self.size)
        result.paste(texture.convert("RGBA"), self.origin)
        return result

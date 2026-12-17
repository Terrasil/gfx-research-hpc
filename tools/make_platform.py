"""Generate the original Platform scene in metres with Y up and tracks along Z."""

from collections import defaultdict
from math import cos, pi, sin
from pathlib import Path

DESTINATION = Path(__file__).resolve().parents[1] / "scenes"
MATERIALS = {
    "slate": (0.12, 0.175, 0.205),
    "black": (0.024, 0.043, 0.068),
    "steel": (0.38, 0.46, 0.55),
    "plaster": (0.80, 0.82, 0.80),
    "ivory": (0.91, 0.885, 0.75),
    "concrete": (0.54, 0.52, 0.48),
    "tile": (0.345, 0.39, 0.43),
    "pine": (0.025, 0.36, 0.38),
    "lagoon": (0.045, 0.605, 0.71),
    "terracotta": (0.88, 0.18, 0.058),
    "saffron": (0.99, 0.57, 0.024),
    "timber": (0.62, 0.295, 0.112),
    "lamp": (0.1, 0.1, 0.1),
    "glass": (0.034, 0.065, 0.102),
    "window": (0.14, 0.14, 0.14),
    "panel": (0.8, 0.8, 0.8),
}
EMISSION = {
    "lamp": (2.55, 2.45, 2.3),
    "glass": (0.011, 0.026, 0.049),
    "window": (0.90, 0.75, 0.54),
    "panel": (1.0, 0.39, 0.021),
}
FACES = defaultdict(list)


def face(material, *vertices):
    FACES[material].append(vertices)


def box(material, x0, x1, y0, y1, z0, z1):
    """Vertex winding is immaterial for the two-sided diffuse shader."""
    for x in (x0, x1):
        face(material, (x, y0, z0), (x, y1, z0), (x, y1, z1), (x, y0, z1))
    for y in (y0, y1):
        face(material, (x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1))
    for z in (z0, z1):
        face(material, (x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z))


def column(x, z):
    # Modular shafts with bevelled edges and a high-contrast waist.
    for y0, y1, radius, material in (
        (0.0, 0.17, 0.44, "black"),
        (0.17, 0.97, 0.39, "slate"),
        (0.97, 1.23, 0.39, "pine"),
        (1.23, 1.29, 0.39, "lagoon"),
        (1.29, 3.75, 0.39, "plaster"),
        (3.75, 4.32, 0.46, "concrete"),
    ):
        outline = [
            (x + a * radius, z + b * radius)
            for a, b in (
                (1, 0.77),
                (0.77, 1),
                (-0.77, 1),
                (-1, 0.77),
                (-1, -0.77),
                (-0.77, -1),
                (0.77, -1),
                (1, -0.77),
            )
        ]
        for (u, v), (s, t) in zip(outline, outline[1:] + outline[:1], strict=True):
            face(material, (u, y0, v), (s, y0, t), (s, y1, t), (u, y1, v))
        for y in [y0, y1]:
            face(material, *((u, y, v) for u, v in outline))

    box("black", x - 0.26, x + 0.26, 1.73, 2.33, z + 0.39, z + 0.43)
    disk("pine", x, 2.03, z + 0.432, 0.212)
    box("ivory", x - 0.05, x + 0.05, 1.89, 2.17, z + 0.433, z + 0.437)


def disk(material, x, y, z, radius):
    perimeter = []
    for index in range(20):
        angle = pi * index / 10
        perimeter.append((x + radius * cos(angle), y + radius * sin(angle), z))
    face(material, *perimeter)


def bench(x, z):
    for k in range(6):
        offset = 0.093 * k
        box("timber", x + offset, x + offset + 0.082, 0.40, 0.46, z, z + 2.6)
        height = 0.49 + offset
        box("timber", x - 0.04, x + 0.02, height, height + 0.081, z, z + 2.6)
    for post in (z + 0.24, z + 2.36):
        box("black", x, x + 0.52, 0.32, 0.4, post, post + 0.1)
        for leg in (x, x + 0.44):
            box("slate", leg, leg + 0.08, 0.006, 0.32, post, post + 0.1)
        box("slate", x - 0.12, x - 0.04, 0.32, 1.03, post, post + 0.1)


def platform():
    box("slate", -6.0, 0.58, -1.25, 0, -42, 6)
    # Large tiles with 6 mm joints and alternating warning marks.
    for index in range(-35, 5):
        z = 1.2 * index
        for line in range(5):
            x = -6.0 + line * 1.2
            face(
                "tile",
                (x, 0.006, z),
                (x + 1.194, 0.006, z),
                (x + 1.194, 0.006, z + 1.194),
                (x, 0.006, z + 1.194),
            )
        box("saffron", 0.0, 0.34, 0, 0.011, z, z + 1.19)
        box("concrete", 0.35, 0.58, 0, 0.009, z, z + 1.19)
        for stripe in range(6):
            start = z + 0.2 * stripe
            face(
                "black",
                (0.39, 0.011, start),
                (0.54, 0.011, start + 0.08),
                (0.54, 0.011, start + 0.16),
                (0.39, 0.011, start + 0.08),
            )

    for x in (0.07, 0.17, 0.27):
        box("saffron", x, x + 0.024, 0.011, 0.026, -42, 6)
    box("black", 0.58, 4.8, -1.38, -1.2, -42, 6)
    for sleeper in range(-70, 10):
        z = 0.6 * sleeper
        box("slate", 1.2, 3.7, -1.20, -1.06, z, z + 0.2)
    for x in (1.73, 3.17):
        box("steel", x - 0.05, x + 0.05, -1.06, -0.92, -42, 6)
        box("plaster", x - 0.064, x + 0.064, -0.92, -0.895, -42, 6)


def hall():
    box("black", -6, 4.9, 4.3, 4.6, -42, 6)
    for x0, x1 in [(-5.65, -3.4), (-2.35, 0.24), (1.16, 3.82)]:
        box("lamp", x0, x1, 4.17, 4.24, -42, 6)
        for x in [x0, x1]:
            box("steel", x - 0.05, x + 0.05, 4.08, 4.28, -42, 6)
    for z in range(-42, 6, 2):
        box("slate", -6, 4.88, 4.01, 4.163, z, z + 0.09)
    for x in (-5.99, 4.64):
        box("slate", x, x + 0.05, -1.25, 4.32, -42, 6)
        front = x - 0.01 if x > 0 else x + 0.05
        for index in range(-21, 3):
            z = index * 2
            for y0, y1, material in (
                (0.15, 1.08, "plaster"),
                (1.09, 1.52, "pine"),
                (1.53, 1.62, "lagoon"),
                (1.63, 3.86, "plaster"),
            ):
                box(material, front, front + 0.01, y0, y1, z, z + 1.984)
    for z in range(-41, 4, 6):
        column(-3.05, z)
        if z > -41:
            bench(-3.08, z - 4.65)
        box("black", -2.35, -0.45, 2.77, 3.25, z, z + 0.12)
        for x in [-2.25, -0.58]:
            box("steel", x, x + 0.041, 3.25, 4.16, z + 0.04, z + 0.08)
        disk("terracotta", -2.08, 3.005, z + 0.125, 0.162)
        box("window", -1.79, -0.96, 2.98, 3.035, z + 0.121, z + 0.126)
        face("window", (-0.96, 2.9, z + 0.126), (-0.70, 3.01, z + 0.126), (-0.96, 3.12, z + 0.126))
        box("ivory", -2.104, -2.056, 2.90, 3.11, z + 0.126, z + 0.127)


def car(front, cab):
    rear = front - 16.9
    box("black", 1.22, 3.68, -0.58, -0.23, rear, front)
    for axle in [rear + 1.3, front - 1.7]:
        box("slate", 1.41, 3.49, -0.89, -0.58, axle, axle + 0.8)
    profile = [
        (1.03, -0.23),
        (3.87, -0.23),
        (3.94, 0.14),
        (3.94, 2.15),
        (3.84, 2.52),
        (3.63, 2.71),
        (3.29, 2.78),
        (1.61, 2.78),
        (1.27, 2.71),
        (1.06, 2.52),
        (0.96, 2.15),
        (0.96, 0.14),
    ]
    for a, b in zip(profile, profile[1:] + profile[:1], strict=True):
        face("ivory", (*a, front), (*b, front), (*b, rear), (*a, rear))
    for z in (rear, front):
        face("ivory", *((x, y, z) for x, y in profile))
    for y0, y1, mat in [(0.15, 0.51, "pine"), (0.56, 0.66, "lagoon"), (0.8, 2.08, "black")]:
        box(mat, 0.94, 0.96, y0, y1, rear, front)
    for index in range(4):
        z = front - 0.88 - index * 4.1
        for panel in [z - 0.65, z - 1.35]:
            box("pine", 0.90, 0.937, 0.03, 2.19, panel, panel + 0.676)
            box("glass", 0.89, 0.90, 1.0, 1.96, panel + 0.08, panel + 0.58)
        box("window", 0.932, 0.94, 0.91, 1.97, z - 3.7, z - 1.55)
        box("slate", 0.92, 0.93, 0.91, 1.97, z - 2.67, z - 2.63)
    if not cab:
        return

    def trim(material, x0, x1, y0, y1, depth):
        box(material, x0, x1, y0, y1, front + depth, front + depth + 0.01)

    trim("black", 1.10, 3.80, 0.75, 2.46, 0.001)
    trim("glass", 1.19, 3.71, 0.86, 2.01, 0.011)
    trim("slate", 2.43, 2.47, 0.85, 2.04, 0.023)
    trim("panel", 1.72, 3.18, 2.13, 2.34, 0.011)
    for k in range(8):
        x = 1.79 + k * 0.18
        trim("black", x, x + 0.04, 2.15, 2.32, 0.021)
    trim("pine", 1.02, 3.88, 0.14, 0.51, 0.001)
    trim("lagoon", 1.02, 3.88, 0.56, 0.66, 0.001)
    trim("slate", 1.32, 3.58, -0.27, -0.12, 0.021)
    for x in [1.39, 3.51]:
        disk("black", x, 0.34, front + 0.02, 0.165)
        disk("lamp", x, 0.34, front + 0.025, 0.122)
    disk("terracotta", 2.45, 0.42, front + 0.02, 0.225)
    disk("ivory", 2.45, 0.42, front + 0.021, 0.155)


def export():
    directory = DESTINATION / "platform"
    directory.mkdir(exist_ok=True, parents=True)
    description = """# Platform. Original static test station. Units are metres.
[camera]
eye = [-1.45, 1.44, -0.45]
target = [1.26, 1.55, -12]
fov = 59

[environment]
horizon = [0.15, 0.20, 0.26]
zenith = [0.19, 0.28, 0.35]
"""
    for name, polygons in sorted(FACES.items()):
        vertices = {}
        faces = []
        for polygon in polygons:
            indices = [vertices.setdefault(vertex, len(vertices) + 1) for vertex in polygon]
            faces.append("f " + " ".join(map(str, indices)))
        lines = ["v {:.6f} {:.6f} {:.6f}".format(*vertex) for vertex in vertices]
        (directory / (name + ".obj")).write_text("\n".join(lines + faces) + "\n", encoding="ascii")
        description += f'\n[[meshes]]\nfile = "platform/{name}.obj"\n'
        description += f"albedo = {list(MATERIALS[name])}\n"
        if name in EMISSION:
            description += f"emission = {list(EMISSION[name])}\n"
    (DESTINATION / "platform.toml").write_text(description, encoding="ascii")


if __name__ == "__main__":
    platform()
    hall()
    car(-5.4, True)
    car(-22.8, False)
    export()

"""Build the two F-20 loading docks using the surveyed world poses and terrain."""

import argparse
import json
import math
from pathlib import Path
import struct
from zipfile import ZipFile

import numpy as np


# Local X points from the tracks into the yard. Local Z follows the car.
# The railway side starts outside every car's mesh envelope.
INNER_EDGE = 1.72
PAD_END = 6.0
PAD_HALF_LENGTH = 5.4
DECK_LIP_STEP = 0.045
FLATBED_PLANK_HALF_WIDTH = 1.186
FLATBED_PLANK_TOP = 1.29
FIRST_MARKER = 73
MATERIALS = {
    "stone": (0.245, 0.244, 0.203),
    "mortar": (0.111, 0.110, 0.083),
    "timber": (0.238, 0.145, 0.077),
    "timber-end": (0.172, 0.112, 0.053),
    "steel": (0.085, 0.093, 0.081),
    "steel-edge": (0.181, 0.175, 0.138),
    "concrete": (0.254, 0.245, 0.202),
    "gravel": (0.220, 0.191, 0.145),
    "tread": (0.163, 0.139, 0.102),
    "cream": (0.78, 0.64, 0.386),
    "yellow": (0.56, 0.37, 0.066),
    "green": (0.039, 0.145, 0.089),
    "rust": (0.29, 0.12, 0.059),
}

# Small block face designed for cast placards. Each pattern is 5x7 pixels.
LETTERS = {
    "A": [14, 17, 17, 31, 17, 17, 17], "D": [30, 17, 17, 17, 17, 17, 30],
    "E": [31, 16, 16, 30, 16, 16, 31], "F": [31, 16, 16, 30, 16, 16, 16],
    "G": [14, 17, 16, 23, 17, 17, 14], "I": [31, 4, 4, 4, 4, 4, 31],
    "L": [16, 16, 16, 16, 16, 16, 31], "N": [17, 25, 25, 21, 19, 19, 17],
    "O": [14, 17, 17, 17, 17, 17, 14], "P": [30, 17, 17, 30, 16, 16, 16],
    "R": [30, 17, 17, 30, 20, 18, 17], "S": [15, 16, 16, 14, 1, 1, 30],
    "T": [31, 4, 4, 4, 4, 4, 4], "U": [17, 17, 17, 17, 17, 17, 14],
    "W": [17, 17, 17, 21, 21, 27, 17], "Y": [17, 17, 10, 4, 4, 4, 4],
    "0": [14, 17, 19, 21, 25, 17, 14], "1": [4, 12, 4, 4, 4, 4, 14],
    "2": [14, 17, 1, 2, 4, 8, 31], "7": [31, 1, 2, 4, 8, 8, 8],
    "-": [0, 0, 0, 31, 0, 0, 0], " ": [0, 0, 0, 0, 0, 0, 0],
}


class Mesh:
    def __init__(self, seed):
        self.random = np.random.default_rng(seed)
        self.positions = []
        self.normals = []
        self.colors = []
        self.indices = []

    def face(self, corners, material, variation=0.07, grain=0.035):
        corners = np.asarray(corners, dtype=float)
        normal = np.cross(corners[1] - corners[0], corners[2] - corners[0])
        length = np.linalg.norm(normal)
        if length < 1e-10:
            raise ValueError("Degenerate dock face")
        index = len(self.positions)
        tint = self.random.uniform(1 - variation, 1 + variation)
        rgb = np.array(MATERIALS[material]) * tint
        colors = [(*np.clip(rgb * self.random.uniform(1 - grain, 1 + grain), 0, 1), 1.0)
                  for _ in corners]
        self.positions.extend(corners)
        self.normals.extend([normal / length] * len(corners))
        self.colors.extend(colors)
        self.indices.extend((index, index + i, index + i + 1) for i in range(1, len(corners) - 1))

    def prism(self, x0, x1, z0, z1, bottom, top, material, accent=None, variation=0.1):
        if not callable(top):
            top_level = top
            top = lambda x, z: top_level
        if not callable(bottom):
            bottom_level = bottom
            bottom = lambda x, z: bottom_level
        coords = [(x0, z0), (x0, z1), (x1, z1), (x1, z0)]
        low = [(x, bottom(x, z), z) for x, z in coords]
        high = [(x, top(x, z), z) for x, z in coords]
        self.face(high, material, variation)
        self.face(low[::-1], material, variation)
        for index in range(4):
            nxt = (index + 1) % 4
            self.face([low[index], low[nxt], high[nxt], high[index]], accent or material, variation)

    def quad_on_height(self, x0, x1, z0, z1, height, material, variation=0.025):
        coords = [(x0, z0), (x0, z1), (x1, z1), (x1, z0)]
        self.face([(x, height(x, z), z) for x, z in coords], material, variation)

    def sign_letters(self, x, y_top, z_center, word, step):
        z_start = z_center - (6 * len(word) - 1) * step * 0.5
        for index, letter in enumerate(word):
            z_left = z_start + 6 * index * step
            for row, bits in enumerate(LETTERS[letter]):
                y1 = y_top - row * step
                for col in range(5):
                    if bits & (1 << (4 - col)):
                        z0 = z_left + step * col
                        corners = [(x, y1 - step, z0), (x, y1 - step, z0 + step),
                                   (x, y1, z0 + step), (x, y1, z0)]
                        self.face(corners, "cream", variation=0.0, grain=0.0)


def sampled_ground(runtime, dimensions):
    shape = dimensions["pointsZ"], dimensions["pointsX"]
    grid = np.frombuffer(runtime.read_bytes(), "<f4").reshape(shape)

    def sample(x, z):
        column = (x - dimensions["originX"]) / dimensions["cellSizeM"]
        row = (z - dimensions["originZ"]) / dimensions["cellSizeM"]
        x0, z0 = math.floor(column), math.floor(row)
        if not (0 <= x0 < grid.shape[1] - 1 and 0 <= z0 < grid.shape[0] - 1):
            raise ValueError(f"Dock outside map: {x:.3f}, {z:.3f}")
        dx, dz = column - x0, row - z0
        a, b = grid[z0, x0:x0 + 2]
        c, d = grid[z0 + 1, x0:x0 + 2]
        return float((a * (1 - dx) + b * dx) * (1 - dz) + (c * (1 - dx) + d * dx) * dz)

    return sample


def frame(pose, side):
    origin = np.array(pose["xyz"], dtype=float)
    qx, qy, qz, qw = pose["rotation"]
    forward = np.array([2 * (qx * qz + qw * qy), 2 * (qy * qz - qw * qx),
                        1 - 2 * (qx * qx + qy * qy)])
    along = forward[[0, 2]] / np.linalg.norm(forward[[0, 2]])
    out = np.array([along[1], -along[0]])
    if side == "left":
        out *= -1
    elif side != "right":
        raise ValueError(f"Unknown platform side: {side}")
    # Project the model's deck up-vector, including the slight pitch. This
    # accounts for longitudinal translation of the plank's local top.
    up = np.array([2 * (qx * qy - qw * qz), 1 - 2 * (qx * qx + qz * qz),
                   2 * (qy * qz + qw * qx)])
    scale = pose["scale"]
    horizontal_shift = FLATBED_PLANK_TOP * scale * np.dot(up[[0, 2]], along)
    grade = forward[1] / np.linalg.norm(forward[[0, 2]])
    deck_top = FLATBED_PLANK_TOP * scale * up[1] - horizontal_shift * grade
    return origin, along, out, deck_top, grade


def add_yard_surfaces(mesh, dock, approach, ground_height):
    """Lay visual gravel and wheel tracks onto the actual graded route."""
    _, platform_back, platform_min, platform_max = dock["native_pad_bounds_local"]
    for start in np.arange(PAD_END, platform_back, .55):
        end = min(start + .55, platform_back)
        for row in range(24):
            z0 = -PAD_HALF_LENGTH + .45 * row
            mesh.quad_on_height(start, end, z0, z0 + .45, ground_height,
                                "gravel", variation=.085)

    # The connector begins inside the yard and follows the survey's shaped
    # approach all the way out until the surface meets the natural grade.
    start = np.array(approach["start_local_xz"], dtype=float)
    end = np.array(approach["end_local_xz"], dtype=float)
    heading = end - start
    length = np.linalg.norm(heading)
    heading /= length
    side = np.array([heading[1], -heading[0]])
    if abs(heading[1]) > .4 and not -PAD_HALF_LENGTH <= start[1] <= PAD_HALF_LENGTH:
        apron_edge = math.copysign(PAD_HALF_LENGTH, start[1])
        extend = (start[1] - apron_edge) / heading[1] + .24
        if extend > 0:
            start -= extend * heading
            length += extend
    stops = np.linspace(0, length, math.ceil(length / .50) + 1)
    offsets = np.array([-2.53, -1.35, -0.88, -.33, .33, .88, 1.35, 2.53])
    if approach["travel_width_m"] != 5.8:
        offsets *= approach["travel_width_m"] / 5.8
    widths = np.column_stack((offsets[:-1], offsets[1:]))
    for distance0, distance1 in zip(stops, stops[1:]):
        for lane, (side0, side1) in enumerate(widths):
            quad = [start + heading * travelled + lateral * side
                    for travelled, lateral in ((distance0, side0), (distance1, side0),
                                               (distance1, side1), (distance0, side1))]
            if np.any(np.asarray(quad)[:, 0] < 2.62):
                raise ValueError("Loading ramp geometry enters the boarding lip")
            # A thin visual surface follows the engine's terrain collider.
            # Give the connector visible tyre paths through packed gravel.
            mesh.face([(x, ground_height(x, z) + .022, z) for x, z in quad],
                      "tread" if lane in (1, 5) else "gravel", variation=.095)
    assert platform_min <= -PAD_HALF_LENGTH and platform_max >= PAD_HALF_LENGTH


def build_dock(stop, terrain, index):
    mesh = Mesh(1700 + index)
    raw_pose = stop["pose"]
    origin, along, out, deck_top, grade = frame(raw_pose, stop["side"])
    lip_top = lambda x, z: deck_top - DECK_LIP_STEP + z * grade

    def to_world(x, z):
        return origin[[0, 2]] + out * x + along * z

    def floor(x, z):
        # Use the shaped native grade at the back of the apron. At the edge,
        # instead match the flatbed's slope and lip to within 45 mm.
        terrain_y = terrain(*to_world(x, z)) - origin[1] + 0.035
        blend = np.clip((x - 2.55) / 1.25, 0, 1)
        return float(lip_top(x, z) * (1 - blend) + terrain_y * blend)

    if "approach" in stop:
        def ground_height(x, z):
            return terrain(*to_world(x, z)) - origin[1] + .037

        add_yard_surfaces(mesh, stop["dock"], stop["approach"], ground_height)

    def bottom(x, z):
        return min(terrain(*to_world(x, z)) - origin[1] - 0.10, lip_top(x, z) - 0.78)

    # Structural wall below the timber nosing. Drawing-only geometry stays
    # clear of the carriage even when the dock is not in use.
    mesh.prism(INNER_EDGE + 0.04, 2.61, -PAD_HALF_LENGTH, PAD_HALF_LENGTH, bottom,
               lambda x, z: floor(x, z) - 0.11, "mortar", variation=0.11)
    courses = 4
    course_height = 0.30
    for level in range(courses):
        y_top = -0.12 - course_height * level
        joints = [-PAD_HALF_LENGTH]
        shift = 0.27 if level % 2 else 0.
        joints.extend(z + shift for z in np.arange(-4.82, 4.85, 0.80))
        joints.append(PAD_HALF_LENGTH)
        for z0, z1 in zip(joints, joints[1:]):
            depth = mesh.random.uniform(0.073, 0.145)
            # Narrow mortar channels break up the limestone face.
            mesh.prism(INNER_EDGE + 0.012, INNER_EDGE + depth, z0 + 0.022, z1 - 0.022,
                       lambda x, z: lip_top(x, z) + y_top - course_height + 0.025,
                       lambda x, z: lip_top(x, z) + y_top, "stone", variation=0.19)

    # Sawn hardwood nosing with accurately scaled plank seams and a settled,
    # dusted concrete lane behind it.
    for plank in range(45):
        z = -PAD_HALF_LENGTH + 0.24 * plank
        mesh.prism(INNER_EDGE, 2.62, z, min(5.4, z + 0.231),
                   lambda x, s: lip_top(x, s) - 0.11, lip_top,
                   "timber", "timber-end", variation=0.23)
    for x in np.arange(2.62, PAD_END, 0.40):
        for row in range(24):
            z = -PAD_HALF_LENGTH + 0.45 * row
            mesh.quad_on_height(x, min(PAD_END, x + 0.40), z, min(5.4, z + 0.45),
                                floor, "concrete", variation=0.065)

    # Dark steel plates are shown folded back upon the dock. No part spans
    # the gap or blocks a passing car.
    for z_mid in (-1.10, 1.10):
        mesh.prism(1.91, 2.01, z_mid - 0.51, z_mid + 0.51,
                   lambda x, s: lip_top(x, s) + 0.025,
                   lambda x, s: lip_top(x, s) + 0.78,
                   "steel", "steel-edge")
        mesh.prism(1.99, 2.23, z_mid - 0.46, z_mid + 0.46,
                   lambda x, s: lip_top(x, s) + 0.015,
                   lambda x, s: lip_top(x, s) + 0.105, "rust", "steel-edge")
        for z in np.linspace(z_mid - 0.44, z_mid + 0.44, 8):
            mesh.prism(1.89, 1.915, z - 0.013, z + 0.013,
                       lambda x, s: lip_top(x, s) + 0.06,
                       lambda x, s: lip_top(x, s) + 0.73, "steel-edge", variation=0.08)
        for x in (3.10, 3.65, 4.20, 4.75, 5.30):
            height = lambda x, s: floor(x, s) + 0.012
            mesh.quad_on_height(x, x + 0.26, z_mid - 0.036, z_mid + 0.036,
                                height, "yellow", variation=0.09)

    for z in (-4.91, 4.91, -3.88, 3.88):
        x = 2.02
        ground = lip_top(x, z)
        mesh.prism(x - 0.075, x + 0.075, z - 0.075, z + 0.075,
                   ground - 0.04, ground + 0.65, "steel-edge")
        for high in (0.20, 0.43):
            mesh.prism(x - 0.083, x + 0.083, z - 0.083, z + 0.083,
                       ground + high, ground + high + 0.11, "yellow")

    # Station board on the side of the clear center loading route.
    board_x, board_z = 4.95, -4.12
    board_y = floor(board_x, board_z) + 1.86
    for z in (board_z - 1.24, board_z + 1.24):
        mesh.prism(board_x, board_x + 0.12, z - 0.055, z + 0.055,
                   floor(board_x, z) - 0.08, board_y + 0.06, "timber-end")
    mesh.prism(board_x - 0.065, board_x + 0.07, board_z - 1.56, board_z + 1.56,
               board_y - 0.57, board_y + 0.055, "green", "timber")
    mesh.prism(board_x - 0.074, board_x - 0.061, board_z - 1.54, board_z + 1.54,
               board_y - 0.53, board_y - 0.507, "cream", variation=0.0)
    title = ("WEST LOADING", "EAST UNLOADING")[index]
    # From the railway side, the local Z axis on a left dock points to the
    # left of the viewer. Reflect the letters before placing the dock.
    if stop["side"] == "right":
        mesh.sign_letters(board_x - 0.075, board_y - 0.050, board_z, title, 0.032)
        mesh.sign_letters(board_x - 0.075, board_y - 0.318, board_z, "F-20", 0.020)
    else:
        start = len(mesh.positions)
        mesh.sign_letters(board_x - 0.075, board_y - 0.050, board_z, title, 0.032)
        mesh.sign_letters(board_x - 0.075, board_y - 0.318, board_z, "F-20", 0.020)
        for vertex in range(start, len(mesh.positions)):
            mesh.positions[vertex][2] = 2 * board_z - mesh.positions[vertex][2]
        # Restore glyph face winding after reflecting only its Z axis.
        for face, triangle in enumerate(mesh.indices):
            if triangle[0] >= start:
                mesh.indices[face] = (triangle[0], triangle[2], triangle[1])

    return mesh, origin, along, out, deck_top, grade, floor


def export_glb(filename, name, mesh, along, out, model_scale):
    transform = np.array([[out[0], 0, along[0]], [0, 1, 0], [out[1], 0, along[1]]])
    positions = np.asarray(np.asarray(mesh.positions) @ transform.T / model_scale, dtype="<f4")
    normals = np.asarray(np.asarray(mesh.normals) @ transform.T, dtype="<f4")
    colors = np.rint(np.asarray(mesh.colors) * 65535).astype("<u2")
    indices = np.asarray(mesh.indices, dtype="<u2")
    if np.linalg.det(transform) < 0:
        indices = indices[:, [0, 2, 1]]
    assert len(positions) <= 65535
    assert positions[np.unique(indices)].shape == positions.shape
    assert np.allclose((normals * normals).sum(axis=1), 1.0, atol=1e-6)

    binary = bytearray()
    views, accessors = [], []
    for array, shape, component, target in (
        (positions, "VEC3", 5126, 34962), (normals, "VEC3", 5126, 34962),
        (colors, "VEC4", 5123, 34962), (indices.ravel(), "SCALAR", 5123, 34963),
    ):
        binary.extend(b"\0" * (-len(binary) % 4))
        data = array.tobytes()
        views.append({"buffer": 0, "byteOffset": len(binary), "byteLength": len(data), "target": target})
        info = {"bufferView": len(views) - 1, "componentType": component, "count": len(array), "type": shape}
        if array is positions:
            info.update(min=array.min(axis=0).tolist(), max=array.max(axis=0).tolist())
        if array is colors:
            info["normalized"] = True
        accessors.append(info)
        binary.extend(data)

    document = {
        "asset": {"version": "2.0", "generator": "Groundwork Quarry loading docks"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"name": name, "mesh": 0}],
        "meshes": [{"name": name, "primitives": [{
            "attributes": {"POSITION": 0, "NORMAL": 1, "COLOR_0": 2}, "indices": 3, "material": 0
        }]}],
        "materials": [{"name": "Limestone, oak, steel and lettering",
                       "pbrMetallicRoughness": {"metallicFactor": 0, "roughnessFactor": 0.90}}],
        "accessors": accessors, "bufferViews": views, "buffers": [{"byteLength": len(binary)}],
    }
    encoded = json.dumps(document, separators=(",", ":")).encode()
    encoded += b" " * (-len(encoded) % 4)
    binary.extend(b"\0" * (-len(binary) % 4))
    size = 12 + 8 + len(encoded) + 8 + len(binary)
    expected_normal = np.cross(positions[indices[:, 1]] - positions[indices[:, 0]],
                               positions[indices[:, 2]] - positions[indices[:, 0]])
    assert np.min((expected_normal * normals[indices[:, 0]]).sum(axis=1)) > 0, name
    filename.write_bytes(struct.pack("<4sII", b"glTF", 2, size)
                         + struct.pack("<I4s", len(encoded), b"JSON") + encoded
                         + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stops", type=Path, help="Survey output with exact poses and pad sides")
    parser.add_argument("runtime_height", type=Path)
    parser.add_argument("stock_map", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    stops = json.loads(args.stops.read_text())
    stops = stops["stops"] if isinstance(stops, dict) else stops
    if len(stops) != 2:
        raise ValueError("Expected West and East stop coordinates")
    with ZipFile(args.stock_map) as archive:
        dimensions = json.loads(archive.read("manifest.json"))["dimensions"]
    terrain = sampled_ground(args.runtime_height, dimensions)
    args.out.mkdir(parents=True, exist_ok=True)
    roles, anchors, checks = [], [], []
    for index, stop in enumerate(stops):
        direction = ("West", "East")[index]
        ordinal = FIRST_MARKER + index
        file = f"Quarry_{direction}_Loading_Stop.glb"
        name = ("West Loading Dock", "East Unloading Dock")[index]
        mesh, origin, along, out, deck_top, grade, floor = build_dock(stop, terrain, index)
        model_scale = struct.unpack("<f", struct.pack("<I", 0x3f804000 + 0x1000 * ordinal))[0]
        export_glb(args.out / file, name, mesh, along, out, model_scale)
        roles.append({"ordinal": ordinal, "assetFile": file,
                      "assetPath": f"models/map/quarry/{direction.lower()}_loading_stop.glb"})
        anchors.append({"name": name, "markerOrdinal": ordinal, "position": origin.tolist()})
        carriage_scale = stop["pose"]["scale"]
        checks.append({
            "name": name,
            "modelGround": float(terrain(*origin[[0, 2]])),
            "innerEdgeM": INNER_EDGE,
            "clearFromFlatbedPlankM": INNER_EDGE - FLATBED_PLANK_HALF_WIDTH * carriage_scale,
            "clearFromFlatbedSideChannelM": INNER_EDGE - 1.386 * carriage_scale,
            "plankHeightAtCenterM": float(origin[1] + deck_top),
            "lipHeightAtCenterM": float(origin[1] + deck_top - DECK_LIP_STEP),
            "padAlongSlope": grade,
            "triangles": len(mesh.indices),
        })
    for name, value in (("loading_stop_assets", roles), ("loading_stop_anchors", anchors),
                        ("loading_stop_visual_qa", checks)):
        (args.out / f"{name}.json").write_text(json.dumps(value, indent=2) + "\n")


if __name__ == "__main__":
    main()

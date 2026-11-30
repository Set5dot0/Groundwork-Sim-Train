"""Build the Quarry Perimeter Loop as local, terrain-aligned track assets.

Input is a JSON object containing open or closed rail-head [x,y,z] stations.
Closed loops may repeat their first point. Bridge limits use cumulative 3-D
centreline metres, with optional XYZ endpoints for exact bridge fit. Terrain
flanks are sampled at 2.1 m, 4 m and 6 m, with optional 10 m and 14 m flanks
to taper longer earthwork. Bank width limits use plan stations and apply on one
side by name. Output includes GLBs and both placement manifests.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

import numpy as np


GAUGE = 1.435
DEFAULT_TILE_LIMIT = 185.0
TILE_MARKERS = range(37, 64)
SLEEPER_PITCH = 0.60
CHUNK_MAX = 36.0
RAIL_INTERVAL = 0.68
BALLAST_INTERVAL = 0.85
MIN_BANK = 2.1
BANK_SLOPE = 1.5
FLANK_WIDTHS = (MIN_BANK, 4.0, 6.0, 10.0, 14.0)
MAX_SHOULDER = FLANK_WIDTHS[-1]
BANK_LIMIT_TAPER = 2.0
GRAVEL_TOP = -.296
# The map raster can dip between surveyed flank lanes. Bury the tapered foot
# enough to keep the bank joined to these sub-lane ground features.
BANK_EMBED = .70
BUFFER_TARGET = {"attribute": 34962, "index": 34963}
MATERIALS = [
    ("Polished rail crowns", 0.62, 0.36),
    ("Oxidized rails and tie plates", 0.54, 0.73),
    ("Creosoted timber", 0.0, 0.88),
    ("Quarry ballast", 0.0, 0.96),
    ("Grade-crossing rubber", 0.0, 0.89),
]
# Modern glTF color values are linear; conversion preserves the weathered,
# somewhat desaturated look when seen in daylight.
CROWN = (0.50, 0.51, 0.50)
RUST = (0.17, 0.093, 0.058)
TIMBER = (0.18, 0.115, 0.072)
BALLAST = (0.23, 0.214, 0.188)
EARTH = (0.176, 0.133, 0.089)
RUBBER = (0.077, 0.075, 0.068)
# Closed section of one I-rail, CCW in side/up coordinates. Crown is y=0.
RAIL_SECTION = np.array([
    (-.060, -.158), (.060, -.158), (.058, -.141), (.017, -.126),
    (.013, -.060), (.035, -.042), (.037, -.013), (.030, 0.0),
    (-.030, 0.0), (-.037, -.013), (-.035, -.042), (-.013, -.060),
    (-.017, -.126), (-.058, -.141),
], dtype=float)


def normalize(values):
    return values / np.linalg.norm(values, axis=-1, keepdims=True)


class Route:
    def __init__(self, data):
        positions = np.asarray(data["points"], dtype=float)
        if (positions.ndim != 2 or positions.shape[1] != 3 or len(positions) < 3
                or not np.isfinite(positions).all()):
            raise ValueError("Specify at least three finite rail-head [x,y,z] points")
        self.closed = bool(data.get("closed", True))
        repeated = np.linalg.norm(positions[0] - positions[-1]) < 1e-6
        ground = data.get("ground_y", data.get("terrain_y"))
        self.ground = {}
        terrain_fields = [("ground_y", ground)]
        for side in ("left", "right"):
            key = side + "_ground_y"
            terrain_fields.append((key, ground))
            terrain_fields.extend((lanekey(key, w), None) for w in FLANK_WIDTHS[1:])
        for key, fallback in terrain_fields:
            lane = data.get(key, fallback)
            if lane is None:
                continue
            lane = np.asarray(lane, dtype=float)
            if lane.shape != (len(positions),) or not np.isfinite(lane).all():
                raise ValueError(f"{key} must match the route point count")
            if self.closed and not repeated:
                lane = np.r_[lane, lane[0]]
            elif repeated and abs(lane[0] - lane[-1]) > 1e-4:
                raise ValueError("Loop-seam ground heights must agree")
            self.ground[key] = lane
        if self.closed and not repeated:
            positions = np.vstack((positions, positions[0]))
        self.points = positions
        differences = np.diff(positions, axis=0)
        sizes = np.linalg.norm(differences, axis=1)
        horizontal = np.linalg.norm(differences[:, [0, 2]], axis=1)
        if np.min(horizontal) < 1e-5 or np.max(abs(differences[:, 1])/horizontal) > 0.35:
            raise ValueError("Rail segments must be nonvertical with a grade below 35 percent")
        segments = differences / sizes[:, None]
        if np.any(np.sum(segments[:-1] * segments[1:], axis=-1) < math.cos(math.radians(22))):
            raise ValueError("Curve bend exceeds 22 degrees between adjacent route segments")
        if self.closed and np.dot(segments[0], segments[-1]) < math.cos(math.radians(22)):
            raise ValueError("Route bends more than 22 degrees at the loop seam")
        start = normalize(segments[0] + segments[-1]) if self.closed else segments[0]
        end = start if self.closed else segments[-1]
        self.directions = np.vstack((start, normalize(segments[:-1] + segments[1:]), end))
        self.stations = np.r_[0., np.cumsum(sizes)]
        self.plan_stations = np.r_[0., np.cumsum(horizontal)]
        self.length = float(self.stations[-1])
        self.span_endpoint_errors = []
        self.bridges = self.resolve_spans(data.get("bridges", []), "Bridge")
        self.road_crossings = self.resolve_spans(data.get("road_crossings", []), "Road crossing")
        occupied = sorted(self.bridges + self.road_crossings)
        if any(a[1] > b[0] + 1e-6 for a, b in zip(occupied, occupied[1:])):
            raise ValueError("Bridges and road crossings may not overlap")
        self.bank_limits = {"left": [], "right": []}
        for span in data.get("bank_width_limits", []):
            side = span["side"]
            lo, hi, width = (float(span[key]) for key in ("start_m", "end_m", "width_m"))
            if not (side in self.bank_limits and 0 <= lo < hi <= self.plan_stations[-1] + .01
                    and MIN_BANK <= width <= MAX_SHOULDER):
                raise ValueError(f"Invalid bank width limit {span}")
            self.bank_limits[side].append((lo, hi, width))

    def resolve_spans(self, data, label):
        spans = []
        for span in data:
            start, end = float(span["start_m"]), float(span["end_m"])
            if "start" in span and "end" in span:
                # The plan stations disambiguate equal XYZ at the closed seam.
                start = self.station_at_point(span["start"], start)
                end = self.station_at_point(span["end"], end)
            if not (0 <= start < end <= self.length + 0.0005):
                raise ValueError(f"{label} limits must lie within the route")
            spans.append((start, min(end, self.length)))
        return sorted(spans)

    def station_at_point(self, coordinates, plan_station):
        point = np.asarray(coordinates, dtype=float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError("Bridge endpoints must be finite [x,y,z] points")
        edges = np.diff(self.points, axis=0)
        origins = self.points[:-1]
        projections = np.clip(np.sum(edges * (point - origins), axis=1)
                              / np.sum(edges * edges, axis=1), 0, 1)
        nearest = origins + projections[:, None]*edges
        errors = np.linalg.norm(nearest - point, axis=1)
        tied = np.flatnonzero(errors <= errors.min() + 1e-9)
        edge_lengths = np.diff(self.stations)
        tied_stations = self.stations[tied] + projections[tied]*edge_lengths[tied]
        index = tied[np.argmin(abs(tied_stations - plan_station))]
        if errors[index] > .03:
            raise ValueError(f"Bridge endpoint is {errors[index]:.3f} m off the rail-head line")
        self.span_endpoint_errors.append(float(errors[index]))
        return float(self.stations[index] + projections[index]*edge_lengths[index])

    def at(self, stations):
        stations = np.asarray(stations)
        world = np.column_stack([np.interp(stations, self.stations, col) for col in self.points.T])
        forward = normalize(np.column_stack(
            [np.interp(stations, self.stations, col) for col in self.directions.T]))
        right = normalize(np.column_stack((forward[:, 2], np.zeros(len(world)), -forward[:, 0])))
        up = np.cross(forward, right)
        return world, right, up, forward

    def span_kind(self, station):
        if any(lo <= station < hi for lo, hi in self.bridges):
            return "bridge"
        if any(lo <= station < hi for lo, hi in self.road_crossings):
            return "road"
        return "ground"

    def bank_caps(self, stations, side, natural_widths):
        plan = np.interp(stations, self.stations, self.plan_stations)
        caps = natural_widths.copy()
        for lo, hi, width in self.bank_limits[side]:
            delta = np.maximum(0., np.maximum(lo - plan, plan - hi))
            if self.closed:
                delta = np.minimum(delta, np.minimum(lo + self.plan_stations[-1] - plan,
                                                     plan + self.plan_stations[-1] - hi))
            taper = np.clip(1.0 - delta / BANK_LIMIT_TAPER, 0., 1.)
            caps = np.minimum(caps, natural_widths + taper*(width - natural_widths))
        return caps

    def sample(self, lo, hi, interval, follow_knots=False):
        regular = np.linspace(lo, hi, 1 + math.ceil((hi - lo) / interval))
        if not follow_knots:
            return regular
        knots = self.stations[(self.stations > lo) & (self.stations < hi)]
        return np.unique(np.r_[regular, knots])


class Mesh:
    def __init__(self):
        self.parts = [[] for _ in MATERIALS]

    def add(self, material, positions, faces, colors, normals=None):
        positions = np.asarray(positions)
        faces = np.asarray(faces, dtype=int).reshape((-1, 3))
        triangles = positions[faces]
        norm = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        lengths = np.linalg.norm(norm, axis=1)
        valid = lengths > 1e-10
        if not np.any(valid):
            return
        triangles = triangles[valid]
        if normals is None:
            normal = norm[valid] / lengths[valid, None]
            normal = np.repeat(normal[:, None], 3, axis=1)
        else:
            normal = np.asarray(normals)[faces[valid]]
        colors = np.broadcast_to(np.asarray(colors), positions.shape)
        color = colors[faces[valid]]
        vertex = np.concatenate((triangles, normal, color), axis=-1)
        self.parts[material].append(vertex.reshape((-1, 9)))

    def swept(self, sections, section_colors, edge_materials, frame=None):
        """Emit open-ended longitudinal strips along a winding-CCW section."""
        count, width, _ = sections.shape
        for edge, material in enumerate(edge_materials):
            other = (edge + 1) % width
            positions = sections[:, [edge, other], :].reshape((-1, 3))
            rows = 2 * np.arange(count - 1)
            quads = np.column_stack((rows, rows + 1, rows + 3, rows + 2))
            faces = np.concatenate((quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]))
            normals = None
            if frame is not None:
                forward = frame
                cross = sections[:, other] - sections[:, edge]
                edge_normals = normalize(np.cross(cross, forward))
                normals = np.repeat(edge_normals, 2, axis=0)
            self.add(material, positions, faces, section_colors[:, [edge, other], :].reshape((-1, 3)),
                     normals)


class GLB:
    def __init__(self):
        self.binary = bytearray()
        self.doc = {
            "asset": {"version": "2.0", "generator": "Quarry Railway"},
            "scene": 0, "scenes": [{"nodes": []}], "nodes": [], "meshes": [],
            "buffers": [], "bufferViews": [], "accessors": [],
            "materials": [{"name": name, "pbrMetallicRoughness": {
                "baseColorFactor": [1., 1., 1., 1.], "metallicFactor": metal,
                "roughnessFactor": roughness}} for name, metal, roughness in MATERIALS],
        }
        self.summary = []

    def accessor(self, values, kind, component, target, bounds=False):
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        data = values.tobytes()
        view = len(self.doc["bufferViews"])
        self.doc["bufferViews"].append({"buffer": 0, "byteOffset": len(self.binary),
                                        "byteLength": len(data), "target": BUFFER_TARGET[target]})
        self.binary.extend(data)
        index = len(self.doc["accessors"])
        record = {"bufferView": view, "componentType": component, "count": len(values), "type": kind}
        if bounds:
            record.update(min=values.min(axis=0).tolist(), max=values.max(axis=0).tolist())
        self.doc["accessors"].append(record)
        return index

    def node(self, mesh, origin, scale, lo, hi):
        primitives = []
        triangles, vertices = 0, 0
        radius = 0.
        name = "Quarry track %05.1f-%05.1f m" % (lo, hi)
        for material, parts in enumerate(mesh.parts):
            if not parts:
                continue
            data = np.concatenate(parts)
            data[:, :3] = (data[:, :3] - origin) / scale
            # Quantize shades before deduplication to merge equal values at
            # common edges. Keep the game's established float COLOR_0 format.
            data[:, 3:6] = np.round(data[:, 3:6], 4)
            data[:, 6:] = np.round(np.clip(data[:, 6:], 0., 1.) * 255)
            unique, faces = np.unique(data.astype("<f4"), axis=0, return_inverse=True)
            faces = faces.astype("<u2" if len(unique) <= 65536 else "<u4")
            radius = max(radius, float(np.max(np.linalg.norm(unique[:, :3], axis=1))) * scale)
            rgba = np.column_stack((unique[:, 6:]/np.float32(255), np.ones(len(unique), dtype="<f4")))
            primitives.append({"attributes": {
                "POSITION": self.accessor(unique[:, :3], "VEC3", 5126, "attribute", True),
                "NORMAL": self.accessor(unique[:, 3:6], "VEC3", 5126, "attribute"),
                "COLOR_0": self.accessor(rgba, "VEC4", 5126, "attribute"),
            }, "indices": self.accessor(faces, "SCALAR", 5123 if faces.itemsize == 2 else 5125, "index"),
                "material": material})
            triangles += len(faces) // 3
            vertices += len(unique)
        node = len(self.doc["nodes"])
        self.doc["scenes"][0]["nodes"].append(node)
        self.doc["nodes"].append({"name": name, "mesh": len(self.doc["meshes"])})
        self.doc["meshes"].append({"name": name, "primitives": primitives})
        self.summary.append({"fromM": lo, "toM": hi, "primitives": len(primitives),
                             "triangles": triangles, "vertices": vertices, "radiusM": radius})

    def write(self, output):
        self.binary.extend(b"\0" * (-len(self.binary) % 4))
        self.doc["buffers"] = [{"byteLength": len(self.binary)}]
        document = json.dumps(self.doc, separators=(",", ":"), allow_nan=False).encode()
        document += b" " * (-len(document) % 4)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28+len(document)+len(self.binary),
                                       len(document), b"JSON")
                           + document + struct.pack("<I4s", len(self.binary), b"BIN\0") + self.binary)


def sections_in_world(route, stations, sections):
    world, right, up, _ = route.at(stations)
    return world[:, None, :] + right[:, None] * sections[..., 0, None] + up[:, None] * sections[..., 1, None]


def rails(mesh, route, lo, hi):
    stations = route.sample(lo, hi, RAIL_INTERVAL)
    section = RAIL_SECTION[None].repeat(len(stations), axis=0)
    colors = np.broadcast_to(np.asarray(RUST), (len(stations), len(RAIL_SECTION), 3)).copy()
    for top in range(6, 10):
        colors[:, top] = np.asarray(CROWN) * (1.0 if top in (7, 8) else 0.76)
    weather = 0.97 + 0.021 * np.cos(2*np.pi * stations / route.length * 71) + 0.014*np.sin(2*np.pi * stations / route.length * 37)
    colors *= weather[:, None, None]
    edges = [0 if edge in (6, 7, 8) else 1 for edge in range(len(RAIL_SECTION))]
    for direction in (-1, 1):
        shifted = section + [direction * GAUGE/2, 0]
        forward = route.at(stations)[3]
        mesh.swept(sections_in_world(route, stations, shifted), colors, edges, forward)


def sample_lane(route, heights, stations, default):
    if heights is None:
        return default
    return np.interp(stations, route.stations, heights)


def lanekey(side, flank_width):
    return side if flank_width == MIN_BANK else f"{side}_{flank_width:g}"


def side_bank(route, stations, side, plane, ground, max_shoulder):
    side_field = side + "_ground_y"
    flank = sample_lane(route, route.ground.get(side_field), stations, ground)
    widths = np.full(len(stations), MIN_BANK, dtype=float)
    heights = flank.copy()
    filled = widths >= 1.255 + BANK_SLOPE * np.maximum(0., plane + GRAVEL_TOP - heights)
    previous_width, previous_height = MIN_BANK, flank
    terrain_bands = [(previous_width, previous_height)]
    for candidate_width in FLANK_WIDTHS[1:]:
        if previous_width >= max_shoulder:
            break
        terrain = sample_lane(route, route.ground.get(lanekey(side_field, candidate_width)), stations, None)
        if terrain is None:
            continue
        if candidate_width > max_shoulder:
            blend = (max_shoulder - previous_width) / (candidate_width - previous_width)
            terrain = (1-blend)*previous_height + blend*terrain
            candidate_width = max_shoulder
        prev_error = previous_width - 1.255 - BANK_SLOPE * np.maximum(0., plane + GRAVEL_TOP - previous_height)
        next_error = candidate_width - 1.255 - BANK_SLOPE * np.maximum(0., plane + GRAVEL_TOP - terrain)
        remaining = ~filled
        fraction = np.clip(-prev_error / np.maximum(1e-6, next_error - prev_error), 0., 1.)
        fraction[next_error < 0] = 1.
        widths[remaining] = previous_width + fraction[remaining]*(candidate_width - previous_width)
        heights[remaining] = previous_height[remaining] + fraction[remaining]*(terrain[remaining] - previous_height[remaining])
        filled |= next_error >= 0
        previous_width, previous_height = candidate_width, terrain
        terrain_bands.append((previous_width, previous_height))

    if route.bank_limits[side]:
        caps = route.bank_caps(stations, side, widths)
        narrowed = caps < widths
        widths = np.minimum(widths, caps)
        limited_height = flank.copy()
        for (a, ya), (b, yb) in zip(terrain_bands, terrain_bands[1:]):
            limited_height += np.clip((widths - a)/(b - a), 0., 1.) * (yb - ya)
        heights[narrowed] = limited_height[narrowed]
    return widths, heights


def ballast_profile(route, stations, max_shoulder):
    rail = np.interp(stations, route.stations, route.points[:, 1])
    ground = sample_lane(route, route.ground.get("ground_y"), stations, rail - .44)
    left_width, left = side_bank(route, stations, "left", rail, ground, max_shoulder)
    right_width, right = side_bank(route, stations, "right", rail, ground, max_shoulder)
    plane = rail[:, None]
    base = np.column_stack((left, ground, right))
    skirt = np.minimum(plane - .46, base - BANK_EMBED)
    deepest = np.max(plane - skirt, axis=1)
    deepest_index = int(np.argmax(deepest)) if len(deepest) else None
    if deepest_index is not None and deepest[deepest_index] > 12.0:
        raise ValueError(f"Embankment at {stations[deepest_index]:.1f} m requires "
                         f"{deepest[deepest_index]:.1f} m of fill; revise grade or span the gap")
    # Use horizontal offsets and absolute ground heights for the embankment.
    # Rotating these surveyed depths with grade would move the toe off its sample.
    return skirt - plane, np.column_stack((left_width, right_width)), base


def gravel(mesh, route, lo, hi, max_shoulder):
    stations = route.sample(lo, hi, BALLAST_INTERVAL, follow_knots=True)
    near, bank, base = ballast_profile(route, stations, max_shoulder)
    # Keep a shallow crib of crushed rock over each earth bank. Keep the
    # shoulder break on the sloped face so stone details remain on its surface.
    riprap_width = np.minimum(1.78, bank)
    edge_y = GRAVEL_TOP + (near[:, [0, 2]] - GRAVEL_TOP) * (riprap_width - 1.255) / (bank - 1.255)
    depths = np.column_stack((near, edge_y[:, 1],
                              np.full((len(stations), 5), GRAVEL_TOP), edge_y[:, 0]))
    sides = np.column_stack((-bank[:, 0], np.zeros(len(stations)), bank[:, 1], riprap_width[:, 1],
                             np.broadcast_to([1.255, .72, 0., -.72, -1.255], (len(stations), 5)),
                             -riprap_width[:, 0]))
    edge_tones = np.array([.86,.79,.86,.95,1.06,1.01,.96,1.01,1.06,.95])
    earth_colors = edge_tones[:3, None] * EARTH
    rock_colors = edge_tones[3:, None] * BALLAST
    variety = 0.96 + .13 * np.cos(stations * 8.16) + .069 * np.sin(stations * 2.14)
    colors = variety[:, None, None] * np.vstack((earth_colors, rock_colors))
    world, right, _, _ = route.at(stations)
    world = world[:, None, :] + right[:, None] * sides[..., None]
    world[:, :, 1] += depths
    mesh.swept(world, colors, [3] * sides.shape[1])
    ends = {bound for span in route.bridges + route.road_crossings for bound in span}
    if not route.closed:
        ends.update([0, route.length])
    faces = np.array([(0, 1, 6), (0, 6, 7), (0, 7, 8), (0, 8, 9),
                      (1, 2, 3), (1, 3, 4), (1, 4, 5), (1, 5, 6)])
    if lo in ends:
        mesh.add(3, world[0], faces[:, ::-1], colors[0])
    if hi in ends:
        mesh.add(3, world[-1], faces, colors[-1])
    embed = float(np.min(base - world[:, :3, 1]))
    rail = np.interp(stations, route.stations, route.points[:, 1])
    fill = float(np.max(rail[:, None] - base))
    cover = float(np.min(rail - base[:, 1]))
    return embed, fill, float(np.max(bank)), cover


def crossing_deck(mesh, route, lo, hi):
    stations = route.sample(lo, hi, RAIL_INTERVAL, follow_knots=True)
    # Three flush fields leave flangeways inside both rails. Outside ramps
    # feather onto the existing paved surface with no raised ballast strip.
    left_edge, right_edge = -GAUGE/2, GAUGE/2
    shapes = (
        [(-1.68,-.083), (left_edge-.042,-.083), (left_edge-.042,-.019),
         (-1.49,-.019), (-1.68,-.067)],
        [(left_edge+.064,-.083), (right_edge-.064,-.083), (right_edge-.064,-.019),
         (left_edge+.064,-.019)],
        [(right_edge+.042,-.083), (1.68,-.083), (1.68,-.067),
         (1.49,-.019), (right_edge+.042,-.019)],
    )
    for polygon in shapes:
        section = np.broadcast_to(np.asarray(polygon), (len(stations), len(polygon), 2))
        tone = .93 + .067*np.cos(stations * math.tau / .47)
        colors = np.broadcast_to(tone[:, None, None] * RUBBER,
                                 (len(stations), len(polygon), 3))
        mesh.swept(sections_in_world(route, stations, section), colors, [4] * len(polygon),
                   route.at(stations)[3])
    datum = np.interp(stations, route.stations, route.points[:, 1])
    heights = sample_lane(route, route.ground.get("ground_y"), stations, datum-.02)
    gap = datum - heights
    return float(gap.min()), float(gap.max())


def chamfered_tie(width, thickness, y_bottom, y_top):
    half_width, half_length = width / 2, thickness / 2
    cut = .034
    ring = np.array([
        (-half_width + cut, -half_length), (half_width-cut, -half_length),
        (half_width, -half_length+cut), (half_width, half_length-cut),
        (half_width-cut, half_length), (-half_width+cut, half_length),
        (-half_width, half_length-cut), (-half_width, -half_length+cut),
    ])
    # Generate bevel and split the otherwise flat face to carry subtle grain.
    tiers = ((1., y_bottom), (1., y_top-.028), (.985, y_top), (.51, y_top+.0002))
    vertex = np.concatenate([
        np.column_stack((ring[:, 0]*factor, np.full(8, y), ring[:, 1]*factor))
        for factor, y in tiers
    ])
    sides = []
    for ring_index in range(len(tiers) - 1):
        row = ring_index * 8
        for i in range(8):
            j = (i+1)%8
            sides.extend(((row+i, row+i+8, row+j+8), (row+i, row+j+8, row+j)))
    sides.extend((0, i, i+1) for i in range(1, 7))
    sides.extend((24, 24+i+1, 24+i) for i in range(1, 7))
    return vertex, np.asarray(sides)


def block(width, top, depth, bottom, center_x):
    x, z = width/2, depth/2
    vertex = np.array([
        (-x+center_x, bottom, -z), (x+center_x, bottom, -z),
        (x+center_x, bottom, z), (-x+center_x, bottom, z),
        (-x+center_x, top, -z), (x+center_x, top, -z),
        (x+center_x, top, z), (-x+center_x, top, z),
    ])
    # The block sits in timber or overlaps a larger fixture at its base.
    faces = np.array([[4,7,6],[4,6,5],
                      [0,4,5],[0,5,1], [1,5,6],[1,6,2],
                      [2,6,7],[2,7,3], [3,7,4],[3,4,0]])
    return vertex, faces


def rigid(template, wp, right, up, forward):
    return wp + template[:, :1] * right + template[:, 1:2] * up + template[:, 2:] * forward


def ties(mesh, route, stations, rng, details, max_shoulder, on_bridge):
    normal = chamfered_tie(2.64, .235, -.305, -.153)
    bridge = chamfered_tie(3.05, .257, -.350, -.153)
    plates = [block(.20, -.151, .17, -.169, direction*GAUGE/2) for direction in (-1, 1)]
    spikes = [block(.038, -.116, .038, -.153, direction*GAUGE/2 + face*.082)
              for direction in (-1, 1) for face in (-1, 1)]
    wp, right, up, forward = route.at(stations)
    if details and not on_bridge:
        near, bank, _ = ballast_profile(route, stations, max_shoulder)
    for i, vectors in enumerate(zip(wp, right, up, forward, strict=True)):
        template, faces = bridge if on_bridge else normal
        tone = np.clip(rng.normal(0.91 if on_bridge else 1.0, 0.12), .68, 1.32)
        stains = rng.uniform(.83, 1.15, (len(template), 1))
        mesh.add(2, rigid(template, *vectors), faces, stains * tone * TIMBER)
        for part, indices in plates + spikes:
            mesh.add(1, rigid(part, *vectors), indices, np.asarray(RUST) * .72)
        if on_bridge or not details:
            continue
        # Individual angular stone faces prevent a featureless sloping bank.
        for side in (-1, 1):
            for _ in range(2):
                lane = 0 if side < 0 else 1
                x = side * rng.uniform(1.27, min(2.1, bank[i, lane]-.05))
                z = rng.uniform(-.29,.29)
                flank = near[i, 0 if side < 0 else 2]
                b = GRAVEL_TOP + (flank - GRAVEL_TOP) * (abs(x) - 1.255) / (bank[i, lane] - 1.255)
                b -= .014
                w = rng.uniform(.026,.071)
                h = rng.uniform(.018,.066)
                rock = np.asarray([
                    [x-w,b,z-w], [x+w,b,z-w*.72], [x+w*.66,b,z+w], [x-w*.8,b,z+w*.7],
                    [x-rng.uniform(-.012,.027),b+h,z+rng.uniform(-.021,.021)],
                ])
                rock_faces = np.array([[0,4,1],[1,4,2],[2,4,3],[3,4,0]])
                mesh.add(3, rigid(rock,*vectors), rock_faces,
                         np.asarray(BALLAST) * rng.uniform(.68,1.34))


def marker_scale(ordinal):
    return struct.unpack("<f", struct.pack("<I", 0x3f804000 + 0x1000 * ordinal))[0]


def build(route, output, tile_limit, details, max_shoulder):
    rng = np.random.default_rng(4198)
    count = max(1, round(route.length / SLEEPER_PITCH))
    interval = route.length / count
    sleepers = (np.arange(count) + .5) * interval
    tile_count = math.ceil(route.length / tile_limit)
    if tile_count > len(TILE_MARKERS):
        raise ValueError(f"{tile_count} tiles exceed the allowed marker count")
    boundaries = np.linspace(0., route.length, tile_count + 1)
    tiles, assets, summaries = [], [], []
    bed_metres = 0.
    ties_on_decks = 0
    road_metres = 0.
    road_min_gap = float("inf")
    road_max_gap = float("-inf")
    max_fill = 0.
    max_bank = 0.
    shallowest_embed = float("inf")
    lowest_rail_clearance = float("inf")
    shallowest_station = None
    for number, (tile_lo, tile_hi) in enumerate(zip(boundaries, boundaries[1:]), 1):
        ordinal = TILE_MARKERS[number-1]
        name = f"Quarry Perimeter Track {number:02d}"
        filename = f"Quarry_Perimeter_Track_{number:02d}.glb"
        asset_path = f"models/map/quarry/perimeter_track_{number:02d}.glb"
        origin = route.at([(tile_lo + tile_hi) / 2])[0][0]
        scale = marker_scale(ordinal)
        gltf = GLB()
        markers = list(np.linspace(tile_lo, tile_hi, 1 + math.ceil((tile_hi-tile_lo) / CHUNK_MAX)))
        markings = route.bridges + route.road_crossings
        markers += [station for span in markings for station in span if tile_lo < station < tile_hi]
        marks = sorted(set(markers))
        for lo, hi in zip(marks, marks[1:]):
            mesh = Mesh()
            rails(mesh, route, lo, hi)
            kind = route.span_kind((lo+hi)/2)
            local_ties = sleepers[(sleepers >= lo) & (sleepers < hi)]
            if kind == "bridge":
                ties_on_decks += len(local_ties)
            elif kind == "road":
                min_gap, max_gap = crossing_deck(mesh, route, lo, hi)
                road_min_gap = min(road_min_gap, min_gap)
                road_max_gap = max(road_max_gap, max_gap)
                road_metres += hi-lo
            else:
                embed, fill, bank, cover = gravel(mesh, route, lo, hi, max_shoulder)
                bed_metres += hi-lo
                max_fill = max(max_fill, fill)
                max_bank = max(max_bank, bank)
                shallowest_embed = min(shallowest_embed, embed)
                if cover < lowest_rail_clearance:
                    lowest_rail_clearance = cover
                    shallowest_station = [lo, hi]
            if kind != "road":
                ties(mesh, route, local_ties, rng, details, max_shoulder, kind == "bridge")
            gltf.node(mesh, origin, scale, lo, hi)
            gltf.summary[-1]["bridge"] = kind == "bridge"
            gltf.summary[-1]["roadCrossing"] = kind == "road"
        model = output / filename
        gltf.write(model)
        radius = max(item["radiusM"] for item in gltf.summary)
        tiles.append({"name": name, "file": filename, "markerOrdinal": ordinal,
                      "position": origin.tolist(), "start_m": tile_lo, "end_m": tile_hi,
                      "radius_m": radius})
        assets.append({"ordinal": ordinal, "assetFile": filename, "assetPath": asset_path})
        summaries.append({"assetFile": filename, "markerOrdinal": ordinal, "scale": scale,
                          "bytes": model.stat().st_size, "sha256": hashlib.sha256(model.read_bytes()).hexdigest(),
                          "radiusM": radius, "features": gltf.summary})
    if route.closed:
        positions, right, up, forward = route.at([0., route.length])
        for lane in (positions, right, up, forward):
            if not np.allclose(lane[0], lane[1], atol=1e-8):
                raise ValueError("The rail strip is open at the loop seam")
    assert abs(bed_metres + road_metres + sum(hi-lo for lo, hi in route.bridges) - route.length) < 1e-6
    road_sleepers = sum(int(np.sum((sleepers >= lo) & (sleepers < hi))) for lo, hi in route.road_crossings)
    info = {"standardGaugeCenterSpacingM": GAUGE, "routeLengthM": route.length,
            "railHeadIsRouteY": True, "tiles": summaries, "closed": route.closed,
            "totalTriangles": sum(chunk["triangles"] for tile in summaries for chunk in tile["features"]),
            "totalVertices": sum(chunk["vertices"] for tile in summaries for chunk in tile["features"]),
            "tiePitchM": interval, "totalSleepers": count - road_sleepers, "bridgeSleepers": ties_on_decks,
            "ballastLengthM": bed_metres, "bridges": route.bridges,
            "roadCrossingLengthM": road_metres, "roadCrossings": route.road_crossings,
            "roadRailheadClearanceM": [road_min_gap, road_max_gap] if road_metres else None,
            "maxSpanEndpointErrorM": max(route.span_endpoint_errors, default=None),
            "maxBallastShoulderHalfWidthM": max_bank,
            "bankWidthLimitsAtPlanStations": route.bank_limits,
            "maxDryBallastFillM": max_fill if route.ground else None,
            "targetToeEmbedM": BANK_EMBED if route.ground else None,
            "minimumDryRailHeadClearanceM": (lowest_rail_clearance
                if route.ground and math.isfinite(lowest_rail_clearance) else None),
            "minimumDryRailHeadClearanceChunkM": shallowest_station if route.ground else None,
            "minimumSkirtEmbedInTerrainM": shallowest_embed if route.ground and math.isfinite(shallowest_embed) else None,
            "maxAssetRadiusM": max(item["radiusM"] for item in summaries),
            "totalBytes": sum(item["bytes"] for item in summaries)}
    (output / "track_tiles.json").write_text(json.dumps(tiles, indent=2) + "\n")
    (output / "track_assets.json").write_text(json.dumps(assets, indent=2) + "\n")
    (output / "track_qa.json").write_text(json.dumps(info, indent=2) + "\n")
    print(f"{route.length:.1f}m; {tile_count} assets; {info['totalSleepers']} sleepers ({ties_on_decks} bridge); "
          f"{info['totalTriangles']:,} triangles; {info['totalBytes']/1048576:.2f} MiB; "
          f"cull radius <= {info['maxAssetRadiusM']:.2f}m")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path)
    parser.add_argument("output", type=Path, help="Directory for GLBs and placement manifests")
    parser.add_argument("--tile-limit", type=float, default=DEFAULT_TILE_LIMIT,
                        help="Maximum tile length in centreline metres")
    parser.add_argument("--bank-half-width", type=float, default=MAX_SHOULDER,
                        help="Max. embankment toe offset, within surveyed flank samples")
    parser.add_argument("--no-stones", action="store_true", help="Omit individual loose ballast rocks")
    args = parser.parse_args()
    if not 35 <= args.tile_limit <= 220 or not MIN_BANK <= args.bank_half_width <= MAX_SHOULDER:
        parser.error("Choose tile limit 35–220 m and bank half-width 2.1–14 m")
    build(Route(json.loads(args.route.read_text())), args.output, args.tile_limit,
          not args.no_stones, args.bank_half_width)


if __name__ == "__main__":
    main()

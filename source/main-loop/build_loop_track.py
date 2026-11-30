"""Build colored, route-aligned Quarry track and bridge decking as a GLB.

Input is a JSON object containing open or closed rail-head [x,y,z] stations.
Closed loops may repeat their first point. Bridge limits use cumulative 3-D
centreline metres, with optional XYZ endpoints for exact bridge fit. The
output is local to --origin and --scale.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

import numpy as np


GAUGE = 1.435
MARKER_SCALE = 1.0048828125
SLEEPER_PITCH = 0.60
CHUNK_MAX = 36.0
RAIL_INTERVAL = 0.62
BALLAST_INTERVAL = 0.75
BUFFER_TARGET = {"attribute": 34962, "index": 34963}
MATERIALS = [
    ("Polished rail crowns", 0.62, 0.36),
    ("Oxidized rails and tie plates", 0.54, 0.73),
    ("Creosoted timber", 0.0, 0.88),
    ("Quarry ballast", 0.0, 0.96),
]
# Modern glTF color values are linear; conversion preserves the weathered,
# somewhat desaturated look when seen in daylight.
CROWN = (0.50, 0.51, 0.50)
RUST = (0.17, 0.093, 0.058)
TIMBER = (0.18, 0.115, 0.072)
BALLAST = (0.23, 0.214, 0.188)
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
        terrain = [data.get("left_ground_y", ground), ground, data.get("right_ground_y", ground)]
        sampled = []
        for lane in terrain:
            if lane is None:
                sampled.append(None)
                continue
            lane = np.asarray(lane, dtype=float)
            if lane.shape != (len(positions),) or not np.isfinite(lane).all():
                raise ValueError("Ground heights must match the route point count")
            if self.closed and not repeated:
                lane = np.r_[lane, lane[0]]
            elif repeated and abs(lane[0] - lane[-1]) > 1e-4:
                raise ValueError("Loop-seam ground heights must agree")
            sampled.append(lane)
        if self.closed and not repeated:
            positions = np.vstack((positions, positions[0]))
        self.points = positions
        self.ground = sampled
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
        self.length = float(self.stations[-1])
        bridges = []
        self.bridge_endpoint_errors = []
        for bridge in data.get("bridges", []):
            start, end = float(bridge["start_m"]), float(bridge["end_m"])
            if "start" in bridge and "end" in bridge:
                # Bridge coordinates outrank nominal station distances. They
                # account for grade and the difference between arc and chord.
                start = self.station_at_point(bridge["start"])
                end = self.station_at_point(bridge["end"])
            if not (0 <= start < end <= self.length + 0.0005):
                raise ValueError("Bridge limits must lie within the route")
            bridges.append((start, min(end, self.length)))
        self.bridges = sorted(bridges)
        if any(a[1] > b[0] for a, b in zip(self.bridges, self.bridges[1:])):
            raise ValueError("Bridge limits may not overlap")

    def station_at_point(self, coordinates):
        point = np.asarray(coordinates, dtype=float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError("Bridge endpoints must be finite [x,y,z] points")
        edges = np.diff(self.points, axis=0)
        origins = self.points[:-1]
        projections = np.clip(np.sum(edges * (point - origins), axis=1)
                              / np.sum(edges * edges, axis=1), 0, 1)
        nearest = origins + projections[:, None]*edges
        errors = np.linalg.norm(nearest - point, axis=1)
        index = int(np.argmin(errors))
        if errors[index] > .03:
            raise ValueError(f"Bridge endpoint is {errors[index]:.3f} m off the rail-head line")
        self.bridge_endpoint_errors.append(float(errors[index]))
        return float(self.stations[index] + projections[index] * np.linalg.norm(edges[index]))

    def at(self, stations):
        stations = np.asarray(stations)
        world = np.column_stack([np.interp(stations, self.stations, col) for col in self.points.T])
        forward = normalize(np.column_stack(
            [np.interp(stations, self.stations, col) for col in self.directions.T]))
        right = normalize(np.column_stack((forward[:, 2], np.zeros(len(world)), -forward[:, 0])))
        up = np.cross(forward, right)
        return world, right, up, forward

    def is_bridge(self, station):
        return any(lo <= station < hi for lo, hi in self.bridges)

    def sample(self, lo, hi, interval):
        return np.unique(np.r_[
            np.linspace(lo, hi, 1 + math.ceil((hi - lo) / interval)),
            self.stations[(self.stations > lo) & (self.stations < hi)],
        ])


class Mesh:
    def __init__(self):
        self.parts = [[] for _ in MATERIALS]

    def add(self, material, positions, faces, colors):
        positions = np.asarray(positions)
        faces = np.asarray(faces, dtype=int).reshape((-1, 3))
        triangles = positions[faces]
        norm = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        lengths = np.linalg.norm(norm, axis=1)
        valid = lengths > 1e-10
        if not np.any(valid):
            return
        triangles = triangles[valid]
        normal = norm[valid] / lengths[valid, None]
        colors = np.broadcast_to(np.asarray(colors), positions.shape)
        color = colors[faces[valid]]
        vertex = np.concatenate((triangles, np.repeat(normal[:, None], 3, axis=1), color,
                                 np.ones((*triangles.shape[:2], 1))), axis=-1)
        self.parts[material].append(vertex.reshape((-1, 10)).astype("<f4"))

    def swept(self, sections, section_colors, edge_materials):
        """Emit open-ended longitudinal strips along a winding-CCW section."""
        count, width, _ = sections.shape
        for edge, material in enumerate(edge_materials):
            other = (edge + 1) % width
            positions = sections[:, [edge, other], :].reshape((-1, 3))
            rows = 2 * np.arange(count - 1)
            quads = np.column_stack((rows, rows + 1, rows + 3, rows + 2))
            faces = np.concatenate((quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]))
            self.add(material, positions, faces, section_colors[:, [edge, other], :].reshape((-1, 3)))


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
        name = "Quarry track %05.1f-%05.1f m" % (lo, hi)
        for material, parts in enumerate(mesh.parts):
            if not parts:
                continue
            data = np.concatenate(parts)
            data[:, :3] = (data[:, :3] - origin) / scale
            # Snap secondary lanes so duplicates deduplicate without changing
            # the rendered colors, or allowing smoothing between hard faces.
            data[:, 3:] = np.round(data[:, 3:], 5)
            unique, faces = np.unique(data, axis=0, return_inverse=True)
            faces = faces.astype("<u2" if len(unique) <= 65536 else "<u4")
            primitives.append({"attributes": {
                "POSITION": self.accessor(unique[:, :3], "VEC3", 5126, "attribute", True),
                "NORMAL": self.accessor(unique[:, 3:6], "VEC3", 5126, "attribute"),
                "COLOR_0": self.accessor(unique[:, 6:10], "VEC4", 5126, "attribute"),
            }, "indices": self.accessor(faces, "SCALAR", 5123 if faces.itemsize == 2 else 5125, "index"),
                "material": material})
            triangles += len(faces) // 3
            vertices += len(unique)
        node = len(self.doc["nodes"])
        self.doc["scenes"][0]["nodes"].append(node)
        self.doc["nodes"].append({"name": name, "mesh": len(self.doc["meshes"])})
        self.doc["meshes"].append({"name": name, "primitives": primitives})
        self.summary.append({"fromM": lo, "toM": hi, "primitives": len(primitives),
                             "triangles": triangles, "vertices": vertices})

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
        mesh.swept(sections_in_world(route, stations, shifted), colors, edges)


def ballast_profile(route, stations):
    plane = np.interp(stations, route.stations, route.points[:, 1])
    depth = np.zeros((len(stations), 3))
    for index, ground in enumerate(route.ground):
        if ground is None:
            depth[:, index] = -.58
        else:
            ground_y = np.interp(stations, route.stations, ground)
            # The supplied flank heights describe stations 2.1 m from
            # centre, so both base corners meet land across a tilted bank.
            depth[:, index] = -np.clip(plane-ground_y+0.17, .46, 2.45)
    return depth


def gravel(mesh, route, lo, hi):
    stations = route.sample(lo, hi, BALLAST_INTERVAL)
    near = ballast_profile(route, stations)
    side = np.broadcast_to([-2.1, 0., 2.1, 1.255, .72, 0., -.72, -1.255], (len(stations), 8))
    depth = np.column_stack((near, np.full((len(stations), 5), -.296)))
    sections = np.stack((side, depth), axis=-1)
    taper = np.array([.70,.66,.70,1.08,1.01,.96,1.01,1.08])[None, :]
    variety = 0.96 + .09 * np.cos(stations * 8.16) + .069 * np.sin(stations * 2.14)
    colors = variety[:, None, None] * taper[:, :, None] * BALLAST
    world = sections_in_world(route, stations, sections)
    mesh.swept(world, colors, [3] * side.shape[1])
    ends = {bound for span in route.bridges for bound in span}
    if not route.closed:
        ends.update([0, route.length])
    faces = np.array([(0, 1, 5), (0, 5, 6), (0, 6, 7),
                      (1, 2, 3), (1, 3, 4), (1, 4, 5)])
    if lo in ends:
        mesh.add(3, world[0], faces[:, ::-1], colors[0])
    if hi in ends:
        mesh.add(3, world[-1], faces, colors[-1])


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


def block(width, top, depth, bottom, center_x=0):
    x, z = width/2, depth/2
    vertex = np.array([
        (-x+center_x, bottom, -z), (x+center_x, bottom, -z),
        (x+center_x, bottom, z), (-x+center_x, bottom, z),
        (-x+center_x, top, -z), (x+center_x, top, -z),
        (x+center_x, top, z), (-x+center_x, top, z),
    ])
    faces = np.array([[0,1,2],[0,2,3], [4,7,6],[4,6,5],
                      [0,4,5],[0,5,1], [1,5,6],[1,6,2],
                      [2,6,7],[2,7,3], [3,7,4],[3,4,0]])
    return vertex, faces


def rigid(template, wp, right, up, forward):
    return wp + template[:, :1] * right + template[:, 1:2] * up + template[:, 2:] * forward


def ties(mesh, route, stations, rng, details):
    normal = chamfered_tie(2.64, .235, -.305, -.153)
    bridge = chamfered_tie(3.05, .257, -.350, -.153)
    plates = [block(.20, -.151, .17, -.169, direction*GAUGE/2) for direction in (-1, 1)]
    spikes = [block(.038, -.116, .038, -.153, direction*GAUGE/2 + face*.082)
              for direction in (-1, 1) for face in (-1, 1)]
    wp, right, up, forward = route.at(stations)
    near = ballast_profile(route, stations)
    for i, station in enumerate(stations):
        vectors = wp[i], right[i], up[i], forward[i]
        on_bridge = route.is_bridge(station)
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
            for _ in range(3):
                x = side * rng.uniform(1.34, 1.66)
                z = rng.uniform(-.29,.29)
                flank = near[i, 0 if side < 0 else 2]
                b = -.296 + (flank + .296) * (abs(x) - 1.255) / (.845)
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


def build(route, output, origin, scale, details):
    rng = np.random.default_rng(4198)
    gltf = GLB()
    count = max(1, round(route.length / SLEEPER_PITCH))
    interval = route.length / count
    sleepers = (np.arange(count) + .5) * interval
    markers = [0., route.length]
    markers.extend(np.linspace(0, route.length, 1+math.ceil(route.length/CHUNK_MAX))[1:-1])
    markers.extend(station for span in route.bridges for station in span)
    marks = sorted(set(markers))
    bed_metres = 0.
    ties_on_decks = 0
    max_dry_fill = 0.
    shallowest_skirt_embed = float("inf")
    for lo, hi in zip(marks, marks[1:]):
        mesh = Mesh()
        rails(mesh, route, lo, hi)
        has_deck = route.is_bridge((lo+hi)/2)
        local_ties = sleepers[(sleepers >= lo) & (sleepers < hi)]
        if has_deck:
            ties_on_decks += len(local_ties)
        else:
            gravel(mesh, route, lo, hi)
            bed_metres += hi-lo
            check_at = route.sample(lo, hi, BALLAST_INTERVAL)
            depth = ballast_profile(route, check_at)
            position, _, up, _ = route.at(check_at)
            for index, ground_y in enumerate(route.ground):
                if ground_y is None:
                    continue
                sampled = np.interp(check_at, route.stations, ground_y)
                fill = position[:, 1] - sampled
                embed = sampled - (position[:, 1] + depth[:, index] * up[:, 1])
                max_dry_fill = max(max_dry_fill, float(np.max(fill)))
                shallowest_skirt_embed = min(shallowest_skirt_embed, float(np.min(embed)))
        ties(mesh, route, local_ties, rng, details)
        gltf.node(mesh, origin, scale, lo, hi)
        gltf.summary[-1]["bridge"] = has_deck
    gltf.write(output)
    if route.closed:
        positions, right, up, forward = route.at([0., route.length])
        for lane in (positions, right, up, forward):
            assert np.allclose(lane[0], lane[1], atol=1e-8)
    info = {"source": "Quarry I-rail, creosoted timber and crushed stone",
            "standardGaugeCenterSpacingM": GAUGE, "routeLengthM": route.length, "closed": route.closed,
            "mapOrigin": origin.tolist(), "mapScale": scale, "meshNodes": len(gltf.summary),
            "totalTriangles": sum(item["triangles"] for item in gltf.summary),
            "totalVertices": sum(item["vertices"] for item in gltf.summary),
            "railHeadIsRouteY": True, "features": gltf.summary, "tiePitchM": interval,
            "totalSleepers": count, "bridgeSleepers": ties_on_decks,
            "ballastLengthM": bed_metres, "bridges": route.bridges,
            "maxBridgeEndpointErrorM": max(route.bridge_endpoint_errors, default=None),
            "ballastHasTerrainSkirts": any(height is not None for height in route.ground),
            "ballastShoulderBaseHalfWidthM": 2.1,
            "maxDryBallastFillM": max_dry_fill if math.isfinite(shallowest_skirt_embed) else None,
            "minimumSkirtEmbedInTerrainM": shallowest_skirt_embed if math.isfinite(shallowest_skirt_embed) else None,
            "modelBytes": output.stat().st_size,
            "sha256": hashlib.sha256(output.read_bytes()).hexdigest()}
    assert abs(bed_metres + sum(hi-lo for lo, hi in route.bridges) - route.length) < 1e-6
    output.with_suffix(".qa.json").write_text(json.dumps(info, indent=2) + "\n")
    print(f"{route.length:.1f}m, {count} sleepers ({ties_on_decks} bridge), "
          f"{len(gltf.summary)} sections, {info['totalTriangles']:,} triangles, "
          f"{info['modelBytes']/1048576:.2f} MiB, sha256 {info['sha256'][:12]}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--origin", nargs=3, type=float, default=(0., 0., 0.), metavar=("X","Y","Z"))
    parser.add_argument("--scale", type=float, default=MARKER_SCALE)
    parser.add_argument("--no-stones", action="store_true", help="Omit individual loose ballast rocks")
    args = parser.parse_args()
    if not (args.scale > 0 and math.isfinite(args.scale) and all(map(math.isfinite, args.origin))):
        parser.error("Scale must be positive, with finite scale and origin")
    build(Route(json.loads(args.route.read_text())), args.output, np.asarray(args.origin),
          args.scale, not args.no_stones)


if __name__ == "__main__":
    main()

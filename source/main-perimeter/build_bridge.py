#!/usr/bin/env python3
"""Generate quarry plate-girder and timber-trestle railway bridges.

The local rail head is Y=0, with the route aligned to +Z. The mesh supplies
deck structure, side walkways, bracing and masonry, while rails and
sleepers come from the existing railway mesh.
"""

from argparse import ArgumentParser
from array import array
import json
import math
from pathlib import Path
import random
import struct
import sys

CLEAR_WIDTH = 4.90
MAIN_BEAM_CENTER = 1.58
DECK_TOP = -0.35
DECK_UNDERSIDE = -0.42

# sRGB palette specified here and converted to glTF linear vertex colours.
STEEL = (0.26, 0.30, 0.29)
BRIDGE_GREEN = (0.20, 0.35, 0.31)
RUST = (0.47, 0.30, 0.22)
RIVET = (0.36, 0.37, 0.34)
TIMBER = (0.37, 0.27, 0.17)
STONE = (0.52, 0.48, 0.40)
CAP = (0.57, 0.55, 0.48)
MORTAR = (0.31, 0.29, 0.25)


def subtract(a, b):
    return tuple(x - y for x, y in zip(a, b))


def cross(a, b):
    ax, ay, az = a
    bx, by, bz = b
    return ay * bz - az * by, az * bx - ax * bz, ax * by - ay * bx


def norm(v):
    length = math.sqrt(sum(t * t for t in v))
    return tuple(x / length for x in v)


def linear(rgb):
    return tuple(x / 12.92 if x < 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in rgb)


def mix(a, b, fraction):
    return tuple(x + (y - x) * fraction for x, y in zip(a, b))


class Mesh:
    def __init__(self, seed):
        self.vertices = []
        self.normals = []
        self.colors = []
        self.indices = []
        self.rng = random.Random(seed)

    def tinted(self, rgb, amount):
        factor = self.rng.uniform(1 - amount, 1 + amount)
        return tuple(min(1, component * factor) for component in rgb)

    def face(self, points, color, variation=0):
        normal = norm(cross(subtract(points[1], points[0]), subtract(points[2], points[0])))
        base = len(self.vertices)
        for point in points:
            self.vertices.append(point)
            self.normals.append(normal)
            self.colors.append(linear(self.tinted(color, variation)) + (1.0,))
        for index in range(1, len(points) - 1):
            self.indices.extend((base, base + index, base + index + 1))

    def parallelepiped(self, midpoint, directions, color, variation=0.06):
        def corner(signs):
            return tuple(midpoint[k] + sum(sign * direction[k] for sign, direction
                                           in zip(signs, directions)) for k in range(3))

        faces = (
            ((-1, -1, 1), (-1, 1, 1), (-1, 1, -1), (-1, -1, -1)),
            ((1, -1, -1), (1, 1, -1), (1, 1, 1), (1, -1, 1)),
            ((-1, -1, -1), (1, -1, -1), (1, -1, 1), (-1, -1, 1)),
            ((-1, 1, 1), (1, 1, 1), (1, 1, -1), (-1, 1, -1)),
            ((-1, -1, -1), (-1, 1, -1), (1, 1, -1), (1, -1, -1)),
            ((1, -1, 1), (1, 1, 1), (-1, 1, 1), (-1, -1, 1)),
        )
        for signs in faces:
            shade = self.tinted(color, variation)
            self.face([corner(s) for s in signs], shade, variation * 0.55)

    def box(self, center, dimension, color, variation=0.06):
        x, y, z = (size * 0.5 for size in dimension)
        self.parallelepiped(center, ((x, 0, 0), (0, y, 0), (0, 0, z)), color, variation)

    def longitudinal(self, x, y, span, width, height, color):
        panels = math.ceil(span / 1.2)
        length = span / panels
        for i in range(panels):
            z = (i + 0.5) * length - span * 0.5
            self.box((x, y, z), (width, height, length), color, 0.025)

    def beam(self, a, b, width, depth, color):
        axis = norm(subtract(b, a))
        guide = (0, 1, 0) if abs(axis[1]) < 0.95 else (1, 0, 0)
        sideways = norm(cross(guide, axis))
        up = cross(axis, sideways)
        half_length = tuple(value * 0.5 for value in subtract(b, a))
        mid = tuple((x + y) * 0.5 for x, y in zip(a, b))
        self.parallelepiped(mid, (tuple(v * width * 0.5 for v in sideways),
                                 tuple(v * depth * 0.5 for v in up),
                                 half_length), color)

    def rivet(self, center, side, radius=0.023):
        x, y, z = center
        outer = []
        inner = []
        for index in range(6):
            angle = index * math.tau / 6
            if side < 0:
                angle = -angle
            dy = radius * math.cos(angle)
            dz = radius * math.sin(angle)
            outer.append((x + side * 0.016, y + dy * 0.72, z + dz * 0.72))
            inner.append((x, y + dy, z + dz))
        self.face(outer, RIVET, 0.14)
        for index in range(6):
            following = (index + 1) % 6
            self.face([outer[index], inner[index], inner[following], outer[following]], RIVET, 0.15)


def build_steel(mesh, span, segments, profile="deck"):
    half = span * 0.5
    if profile in ('pony', 'road'):
        top, bottom = (1.35, -.53) if profile == 'road' else (1.08, -.72)
        beam_center = 2.65
    else:
        top = DECK_UNDERSIDE
        bottom = top - max(0.92, min(2.27, span / (12.0 * segments)))
        beam_center = MAIN_BEAM_CENTER
    depth = top - bottom
    divisions = max(5, math.ceil(span / 1.9))
    spacing = span / divisions
    joints = [-half + index * spacing for index in range(1, divisions)]
    uprights = [-half + 0.23, *joints, half - 0.23]
    weathered = lambda: mix(STEEL, RUST, mesh.rng.uniform(0.06, 0.23))

    for side in (-1, 1):
        x = beam_center * side
        for start, end in zip([-half, *joints], [*joints, half]):
            center = (start + end) * 0.5
            mesh.box((x, (top + bottom) * 0.5, center),
                     (0.085, depth, end - start), weathered(), 0.15)
        mesh.longitudinal(x, top, span, 0.34, 0.13, weathered())
        mesh.longitudinal(x, bottom, span, 0.34, 0.13, weathered())
        for z in uprights:
            mesh.box((x + side * 0.071, (top + bottom) * 0.5, z),
                     (0.075, depth - 0.06, 0.24), weathered())
            for column in (-0.075, 0.075):
                for level in range(6):
                    y = bottom + 0.12 + level * (depth - 0.24) / 5.0
                    mesh.rivet((x + side * 0.110, y, z + column), side)
        for z in (-half + 0.11, half - 0.11):
            offset, thickness = (.057, .070) if profile == 'road' else (.086, .127)
            mesh.box((x, bottom - offset, z), (0.52, thickness, 0.4), STEEL)

    for z in [-half + 0.25, *joints, half - 0.25]:
        cross_beam_y = -0.505 if profile == 'road' else -0.51
        mesh.beam((-2.73, cross_beam_y, z), (2.73, cross_beam_y, z), 0.16, 0.22, STEEL)
        mesh.beam((-beam_center, bottom + 0.03, z), (beam_center, bottom + 0.03, z),
                  0.09, 0.09, STEEL)
    for first, second in zip(uprights[:-1], uprights[1:]):
        mid_y = bottom + 0.15
        mesh.beam((-beam_center, mid_y, first),
                  (beam_center, mid_y, second), 0.075, 0.08, STEEL)
        mesh.beam((beam_center, mid_y - 0.04, first),
                  (-beam_center, mid_y - 0.04, second), 0.075, 0.08, STEEL)
    return bottom


def build_lattice(mesh, span):
    """Open-sided trusses keep the track and loading envelope clear."""
    half = span * .5
    low, high = -.56, 1.34
    panels = max(4, math.ceil(span / 2.90))
    joints = [-half + span * index / panels for index in range(panels + 1)]
    color = mix(BRIDGE_GREEN, STEEL, .28)
    web = mix(BRIDGE_GREEN, RUST, .15)
    for sign in (-1, 1):
        x = sign * 2.66
        mesh.longitudinal(x, high, span, .29, .205, color)
        mesh.longitudinal(x, low, span, .31, .16, color)
        for i, (start, end) in enumerate(zip(joints, joints[1:])):
            first, last = (low, high) if i % 2 == 0 else (high, low)
            mesh.beam((x, first, start + .075), (x, last, end - .075), .20, .17, web)
        for index, z in enumerate(joints):
            station = max(-half + .15, min(half - .15, z))
            end_post = index in (0, panels)
            if index % 2 == 0 or end_post:
                mesh.box((x, (high + low) * .5, station),
                         (.24 if end_post else .155, high - low, .245), color)
            for level in (low + .03, high - .04):
                gusset_x = x + sign * .145
                mesh.box((gusset_x, level, station), (.06, .27, .30), web)
                for delta in (-.070, .070):
                    mesh.rivet((gusset_x + sign * .034, level, station + delta), sign)
        for direction in (-1, 1):
            mesh.box((x, low - .097, direction * (half - .18)), (.55, .12, .35), STEEL)

    for z in joints[1:-1]:
        mesh.beam((-2.77, -.535, z), (2.77, -.535, z), .18, .235, color)
    for first, second in zip(joints[1:-2], joints[2:-1]):
        mesh.beam((-2.65, -.49, first), (2.65, -.49, second), .09, .085, STEEL)
        mesh.beam((2.65, -.51, first), (-2.65, -.51, second), .09, .085, STEEL)
    return low


def build_timbers(mesh, span, profile):
    half = span * 0.5
    plank_count = max(8, math.ceil(span / 0.32))
    plank_pitch = span / plank_count
    for side in (-1, 1):
        # Twin stringers below the rail ties and narrow inspection walkway.
        stringer_height = -0.482 if profile == 'road' else -0.51
        stringer_depth = 0.264 if profile == 'road' else 0.32
        mesh.longitudinal(side * 0.96, stringer_height, span, 0.28, stringer_depth, TIMBER)
        mesh.longitudinal(side * 2.33, -0.39, span, 0.27, 0.29, TIMBER)
        for index in range(plank_count):
            texture = mix(TIMBER, CAP, mesh.rng.uniform(0.02, 0.23))
            z = -half + (index + 0.5) * plank_pitch
            mesh.box((side * 2.33, -0.315, z),
                     (0.88, 0.095, plank_pitch - 0.014), texture, 0.20)

        if profile in ("pony", "road", "lattice"):
            continue
        rail_x = side * (CLEAR_WIDTH * 0.5 + 0.30)
        poles = math.ceil(span / 2.0)
        for index in range(poles + 1):
            z = -half + 0.10 + index * (span - 0.20) / poles
            mesh.box((rail_x, 0.28, z), (0.07, 1.17, 0.075), STEEL)
            mesh.box((rail_x, -0.28, z), (0.16, 0.06, 0.15), RUST)
        mesh.longitudinal(rail_x, 0.90, span, 0.088, 0.085, STEEL)
        mesh.longitudinal(rail_x, 0.37, span, 0.055, 0.055, mix(STEEL, RUST, 0.16))


def masonry(mesh, x, z, width, depth, bed, cap):
    """Build a coursed stone wall with its lowest course buried."""
    if cap - bed < 0.20:
        return
    course_count = max(1, math.ceil((cap - bed) / 0.34))
    course_top = cap - 0.12
    course = (course_top - bed) / course_count
    mesh.box((x, (course_top + bed) * 0.5, z),
             (width - 0.026, course_top - bed, depth - 0.026), MORTAR)
    for level in range(course_count):
        center_y = bed + (level + 0.5) * course
        for side in (-1, 1):
            for across_x, length in ((True, width), (False, depth - 0.08)):
                block_count = max(2, math.ceil(length / 0.56))
                offset = 0.33 if level % 2 else 0.0
                edges = [-length * 0.5]
                for index in range(1, block_count + 1):
                    edge = -length * 0.5 + (index - offset) * length / block_count
                    if edge < length * 0.5 - 0.12:
                        edges.append(edge)
                edges.append(length * 0.5)
                for first, second in zip(edges[:-1], edges[1:]):
                    center = (first + second) * 0.5
                    color = mix(STONE, MORTAR, mesh.rng.uniform(0, 0.43))
                    size = second - first - 0.016
                    projection = mesh.rng.uniform(0.08, 0.13)
                    if across_x:
                        mesh.box((x + center, center_y, z + side * (depth * 0.5 - 0.04)),
                                 (size, course - 0.014, projection), color, 0.13)
                    else:
                        mesh.box((x + side * (width * 0.5 - 0.04), center_y, z + center),
                                 (projection, course - 0.014, size), color, 0.13)
    mesh.box((x, cap - 0.08, z), (width + 0.24, 0.16, depth + 0.21), CAP, 0.11)


def build_trestle_deck(mesh, span):
    """Tall timber spans use paired beams under each rail and patterned girts."""
    bottom = -0.98
    for x in (-1.31, -.66, .66, 1.31):
        color = mix(TIMBER, STEEL, mesh.rng.uniform(.05, .21))
        mesh.longitudinal(x, -.68, span, .34, .60, color)
    spacings = max(2, int(math.ceil(span / 1.65)))
    for index in range(spacings):
        station = ((index + .5) / spacings - .5) * span
        color = mix(TIMBER, RUST, mesh.rng.uniform(0, .12))
        mesh.box((0, -.80, station), (4.20, .24, .31), color)
    return bottom


def build_trestle_bents(mesh, stations, depths, stringer_bottom):
    # Repeating braced frames support short timber girders. Their footing
    # height follows ground measurements at each bent, not a global Z plane.
    previous = None
    for z, depth in zip(stations, depths):
        cap_mid = stringer_bottom - .16
        beam_y = cap_mid + .12
        low = min(-depth, cap_mid - 1.35)
        high = cap_mid - .11
        length = high - low
        toe = min(.88, length * .105)
        color = mix(TIMBER, RUST, mesh.rng.uniform(.10, .25))
        brace = mix(TIMBER, STEEL, .15)
        mesh.box((0, cap_mid, z), (4.51, .32, .45), color, .09)
        outer_ground = 1.65 + toe

        for side in (-1, 1):
            for x in (side * .61, side * 1.65):
                foot = x if abs(x) < 1.0 else side * outer_ground
                mesh.beam((foot, low + .12, z), (x, beam_y, z), .29, .32, color)
                # Massive plain plinths read as fitted rock at grazing angles.
                mesh.box((foot, low - .17, z), (.69, .64, .72), STONE, .13)
                mesh.box((foot, low + .12, z), (.53, .12, .59), STEEL)
                mesh.box((x, high - .015, z + .16), (.30, .11, .03), RUST)

        tiers = max(1, int(math.ceil(length / 2.65)))
        for tier in range(tiers):
            start, end = (tier + .10) / tiers, (tier + .91) / tiers
            y0, y1 = low + start * length, low + end * length
            x0, x1 = 1.65 + toe * (1 - start), 1.65 + toe * (1 - end)
            mesh.beam((-x0, y0, z + .15), (x1, y1, z + .15), .135, .155, brace)
            mesh.beam((x0, y0, z - .15), (-x1, y1, z - .15), .135, .155, brace)
            mesh.box((0, y0, z), (x0 * 2 + .2, .19, .24), color)

        if previous is not None:
            previous_z, previous_low, previous_outer = previous
            for side in (-1, 1):
                mesh.beam((side * 1.68, high - .08, previous_z),
                          (side * outer_ground, low + .28, z), .14, .16, brace)
                mesh.beam((side * previous_outer, previous_low + .26, previous_z),
                          (side * 1.70, high - .17, z), .14, .16, brace)
                mesh.beam((side * 1.66, high - .21, previous_z),
                          (side * 1.66, high - .21, z), .17, .17, color)
        previous = (z, low, outer_ground)


def build_bridge(span, depth, pier_count=0, abutment_depth=1.8, seed=17, pier_depths=None,
                 profile='deck', pier_stations=None, trestle_bearings=()):
    if profile not in ('deck', 'pony', 'trestle', 'road', 'lattice'):
        raise ValueError('Choose the deck, pony, trestle, road, or lattice profile.')
    if not 4.0 <= span <= 950 or not 1.5 <= depth <= 45 or not 0 <= pier_count <= 196:
        raise ValueError('Span must be 4–950 m, usable height 1.5–45 m, and pier count 0–196.')
    end_depths = (abutment_depth, abutment_depth) if isinstance(abutment_depth, (float, int)) else abutment_depth
    if len(end_depths) != 2 or not all(height is None or 0.6 <= height <= 45 for height in end_depths):
        raise ValueError('Abutment depths must be 0.6–45 m or absent at a shared support.')
    if pier_depths is None:
        pier_depths = [depth] * pier_count
    if len(pier_depths) != pier_count or not all(1.5 <= height <= 45 for height in pier_depths):
        raise ValueError('Pier depths must match the pier count and be 1.5–45 m.')
    if pier_stations is None:
        pier_stations = [(i + 1) * span / (pier_count + 1) for i in range(pier_count)]
    if len(pier_stations) != pier_count or not all(.8 <= station <= span - .8
                                                   for station in pier_stations):
        raise ValueError('Pier stations must fall inside the span and match the pier count.')
    if any(b - a < 1.25 for a, b in zip(pier_stations[:-1], pier_stations[1:])):
        raise ValueError('Pier stations must be ordered and spaced at least 1.25 m.')
    mesh = Mesh(seed)
    if profile == 'trestle':
        bottom = build_trestle_deck(mesh, span)
    elif profile == 'lattice':
        bottom = build_lattice(mesh, span)
    else:
        bottom = build_steel(mesh, span, pier_count + 1, profile)
    build_timbers(mesh, span, profile)
    structure_bottom = min(v[1] for v in mesh.vertices)
    # The wall top meets the bridge bearings without entering the timber deck.
    cap_at_ends = bottom - (0.09 if profile == 'road' else 0.147)
    side_structure = profile in ("pony", "road", "lattice")
    support_width = 5.80 if side_structure else 4.82
    for end_index, (side, end_depth) in enumerate(zip((-1, 1), end_depths)):
        if end_depth is None:
            continue
        center_z = side * (span * 0.5 + 0.27)
        foundation = min(-end_depth, cap_at_ends - 0.85) - 0.26
        wall_cap = min(cap_at_ends, -.98) if end_index in trestle_bearings else cap_at_ends
        masonry(mesh, 0, center_z, support_width, 1.45, foundation, wall_cap)
        if wall_cap < cap_at_ends:
            for wing in (-1, 1):
                height = cap_at_ends - wall_cap
                mesh.box((wing * 2.64, (wall_cap + cap_at_ends) * .5, center_z),
                         (.74, height, 1.49), CAP)
        for wing in (-1, 1):
            masonry(mesh, (support_width * 0.5 - 0.31) * wing, center_z + side * 0.45, 0.58, 2.05,
                    foundation, cap_at_ends + 0.41)
    placed_piers = [station - span * 0.5 for station in pier_stations]
    if profile == 'trestle':
        build_trestle_bents(mesh, placed_piers, pier_depths, bottom)
    else:
        for z, pier_depth in zip(placed_piers, pier_depths):
            pier_width = support_width if side_structure else 3.86
            masonry(mesh, 0, z, pier_width, min(2.45, 1.15 + depth / 15), -pier_depth - 0.32,
                    bottom - 0.06)

    xs, elevations, _ = zip(*mesh.vertices)
    return mesh, {
        'span_m': span,
        'profile': profile,
        'maximum_width_m': max(xs) - min(xs),
        'guardrail_inner_width_m': CLEAR_WIDTH,
        'rail_gauge_m': 1.435,
        'rail_top_datum_m': 0,
        'highest_center_deck_member_m': DECK_TOP,
        'lowest_superstructure_m': structure_bottom,
        'overhead_obstructions': False,
        'pier_count': pier_count,
        'pier_stations_m': pier_stations,
        'abutment_count': sum(depth is not None for depth in end_depths),
        'trestle_bearings': list(trestle_bearings),
        'girder_bottom_m': bottom,
        'bed_below_rail_head_m': depth,
        'lowest_geometry_m': min(elevations),
        'triangle_count': len(mesh.indices) // 3
    }


class GLB:
    def __init__(self):
        self.document = {
            'asset': {'version': '2.0', 'generator': 'Quarry Bridge Kit'},
            'scene': 0, 'scenes': [{'nodes': [0]}],
            'nodes': [{'name': 'Quarry plate-girder bridge', 'mesh': 0}],
            'meshes': [], 'materials': [], 'buffers': [], 'bufferViews': [], 'accessors': [],
        }
        self.binary = bytearray()

    def append(self, spec, data, kind, component, minimum=None, maximum=None):
        target = 34963 if kind == 'SCALAR' else 34962
        self.binary.extend(b'\0' * (-len(self.binary) % 4))
        offset = len(self.binary)
        if sys.byteorder != 'little':
            data.byteswap()
        payload = data.tobytes()
        self.binary.extend(payload)
        views = self.document['bufferViews']
        views.append({'buffer': 0, 'byteOffset': offset, 'byteLength': len(payload), 'target': target})
        accessors = self.document['accessors']
        accessor = {'bufferView': len(views) - 1, 'type': kind, 'count': spec, 'componentType': component}
        if minimum is not None:
            accessor['min'] = minimum
            accessor['max'] = maximum
        accessors.append(accessor)
        return len(accessors) - 1

    def mesh(self, model, qa):
        count = len(model.vertices)
        minimum = [min(values) for values in zip(*model.vertices)]
        maximum = [max(values) for values in zip(*model.vertices)]
        positions = self.append(count, array('f', (c for v in model.vertices for c in v)),
                                'VEC3', 5126, minimum, maximum)
        normals = self.append(count, array('f', (c for v in model.normals for c in v)), 'VEC3', 5126)
        colors = self.append(count, array('f', (c for v in model.colors for c in v)), 'VEC4', 5126)
        index_code, code = ('H', 5123) if count <= 65536 else ('I', 5125)
        indices = self.append(len(model.indices), array(index_code, model.indices), 'SCALAR', code)
        material_index = len(self.document['materials'])
        self.document['materials'].append({
            'name': 'Weathered railway iron, timber and ashlar',
            'pbrMetallicRoughness': {'metallicFactor': 0.12, 'roughnessFactor': 0.91}
        })
        mesh_index = len(self.document['meshes'])
        self.document['meshes'].append({
            'primitives': [{'attributes': {'POSITION': positions, 'NORMAL': normals, 'COLOR_0': colors},
                            'indices': indices, 'material': material_index, 'mode': 4}],
            'extras': qa
        })
        self.document['buffers'] = [{'byteLength': len(self.binary)}]
        return minimum, maximum, mesh_index

    def write(self, path):
        text = json.dumps(self.document, separators=(',', ':')).encode()
        text += b' ' * (-len(text) % 4)
        self.binary.extend(b'\0' * (-len(self.binary) % 4))
        size = 12 + 16 + len(text) + len(self.binary)
        chunks = (struct.pack('<4sII', b'glTF', 2, size), struct.pack('<I4s', len(text), b'JSON'),
                  text, struct.pack('<I4s', len(self.binary), b'BIN\0'), self.binary)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b''.join(chunks))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--span', type=float, required=True, help='Clear structural crossing length in metres.')
    parser.add_argument('--deck-to-bed', type=float, required=True, help='Railhead height above the channel bottom.')
    parser.add_argument('--pier-count', type=int, default=0)
    parser.add_argument('--profile', choices=('deck', 'pony', 'trestle', 'road', 'lattice'), default='deck')
    parser.add_argument('--abutment-depth', type=float, default=1.8)
    parser.add_argument('--seed', type=int, default=17)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    mesh, fit = build_bridge(args.span, args.deck_to_bed, args.pier_count, args.abutment_depth,
                             args.seed, profile=args.profile)
    result = GLB()
    minimum, maximum, _ = result.mesh(mesh, fit)
    fit['bounding_box_m'] = [minimum, maximum]
    result.write(args.output)
    if not (minimum[0] < -CLEAR_WIDTH / 2 and maximum[0] > CLEAR_WIDTH / 2):
        raise RuntimeError('Bridge guard widths do not straddle the loading gauge.')
    print(json.dumps(fit, indent=2))


if __name__ == '__main__':
    main()

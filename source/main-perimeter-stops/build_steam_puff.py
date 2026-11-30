#!/usr/bin/env python3
"""Build an original steam volume for the game's opaque train-material path."""

import argparse
from array import array
import hashlib
import json
import math
from pathlib import Path
import random
import struct
import sys


PUFF_ASSET = 'Quarry_Steam_Puff.glb'
PUFF_PATH = 'models/map/quarry/quarry-steam-puff.glb'
PUFF_MARKERS = range(114, 118)
SEED = 170164
PARTICLE_COUNT = 2600
FIXED_DEPTH_RADIUS = .34
TETRAHEDRON = (
    (1., 1., 1.), (1., -1., -1.), (-1., 1., -1.), (-1., -1., 1.),
)
TETRAHEDRON_FACES = (
    (0, 1, 2), (0, 3, 1), (0, 2, 3), (1, 3, 2),
)

# Irregular overlapping lobes give the mist a stronger core and softer edges.
# Ellipsoid densities are stochastically sampled, so the falloff stays visible
# without needing translucency or the vehicle's texture atlas.
LOBES = (
    (42, (0, -.09, 0), (.29, .36, .29)),
    (16, (-.34, .15, .03), (.22, .22, .23)),
    (13, (.37, .09, .16), (.23, .23, .23)),
    (11, (.15, .33, -.31), (.23, .25, .22)),
    (10, (-.05, -.33, .24), (.19, .21, .23)),
    (8, (.01, .40, .31), (.22, .21, .22)),
)


def normal(v):
    length = math.sqrt(sum(c*c for c in v))
    return tuple(c / length for c in v)


def cross(a, b):
    return (a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0])


def linear(value):
    return ((value + .055) / 1.055) ** 2.4


def steam_material(point, general_tone):
    depth = point[1] * .033 + point[2] * .019
    tone = max(.76, min(.995, .941 + depth + general_tone))
    return tuple(round(linear(min(1, tone + tint)) * 65535) for tint in (-.008, .005, .012)) + (65535,)


def make_mist():
    rng = random.Random(SEED)
    positions, normals, colors, triangles = [], [], [], []
    while len(triangles) < PARTICLE_COUNT * 12:
        _, center, spread = rng.choices(LOBES, weights=[lobe[0] for lobe in LOBES], k=1)[0]
        point = tuple(rng.gauss(c, shape) for c, shape in zip(center, spread))
        distance = math.sqrt(sum(axis*axis for axis in point))
        if distance > .96:
            continue
        radius = rng.uniform(.012, .026) * (1 - .18*distance)
        forward = normal((rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)))
        side = normal(cross(forward, (0, 1, 0) if abs(forward[1]) < .9 else (1, 0, 0)))
        up = cross(forward, side)
        shade = rng.gauss(0, .027)
        color = steam_material(point, shade)
        light = normal((rng.gauss(0, .16), rng.uniform(.77, .99), rng.gauss(0, .16)))
        beginning = len(positions)
        for h, v, d in TETRAHEDRON:
            positions.append(tuple(p + radius*(h*a + v*b + d*c)
                                   for p, a, b, c in zip(point, side, up, forward)))
            normals.append(light)
            colors.append(color)
        for face in TETRAHEDRON_FACES:
            triangles.extend(beginning + j for j in face)
    radius = max(math.hypot(x, y) for x, y, _ in positions)
    depth = max(abs(z) for _, _, z in positions)
    # X and Y expand with each puff. The native prop keeps its authored Z
    # scale for identification, so its depth is intentionally shed here.
    scaled = [(x / radius, y / radius, z / depth * FIXED_DEPTH_RADIUS) for x, y, z in positions]
    return scaled, normals, colors, triangles


def binary_array(typecode, components):
    data = array(typecode, components)
    if sys.byteorder != 'little':
        data.byteswap()
    return data.tobytes()


def glb(positions, normals, colors, indices):
    minimum = [min(lane) for lane in zip(*positions)]
    maximum = [max(lane) for lane in zip(*positions)]
    entries = [
        ('VEC3', 5126, positions, 'f', 34962),
        ('VEC3', 5126, normals, 'f', 34962),
        ('VEC4', 5123, colors, 'H', 34962),
        ('SCALAR', 5123, indices, 'H', 34963),
    ]
    views, accessors, binary = [], [], bytearray()
    for accessor, (kind, component, rows, typecode, target) in enumerate(entries):
        data = binary_array(typecode, (value for row in rows for value in row)
                            if kind != 'SCALAR' else rows)
        binary.extend(b'\0' * (-len(binary) % 4))
        views.append({'buffer': 0, 'byteOffset': len(binary), 'byteLength': len(data), 'target': target})
        binary.extend(data)
        info = {'bufferView': accessor, 'type': kind, 'count': len(rows), 'componentType': component}
        if accessor == 0:
            info['min'], info['max'] = minimum, maximum
        if accessor == 2:
            info['normalized'] = True
        accessors.append(info)
    binary.extend(b'\0' * (-len(binary) % 4))
    spec = {
        'asset': {'version': '2.0', 'generator': 'Quarry No. 17 procedural steam FX'},
        'scene': 0,
        'scenes': [{'nodes': [0]}],
        'nodes': [{'name': 'Steam pulse', 'mesh': 0}],
        'meshes': [{'primitives': [{
            'attributes': {'POSITION': 0, 'NORMAL': 1, 'COLOR_0': 2},
            'indices': 3, 'material': 0, 'mode': 4,
        }]}],
        'materials': [{
            'name': 'Diffuse opaque mist particles',
            'alphaMode': 'OPAQUE',
            'doubleSided': True,
            'emissiveFactor': [.24, .25, .28],
            'pbrMetallicRoughness': {
                'baseColorFactor': [1, 1, 1, 1],
                'roughnessFactor': 1.0,
                'metallicFactor': 0.0,
            },
        }],
        'buffers': [{'byteLength': len(binary)}],
        'bufferViews': views,
        'accessors': accessors,
    }
    text = json.dumps(spec, separators=(',', ':')).encode()
    text += b' ' * (-len(text) % 4)
    total = 28 + len(text) + len(binary)
    return (struct.pack('<4sII', b'glTF', 2, total) + struct.pack('<I4s', len(text), b'JSON') +
            text + struct.pack('<I4s', len(binary), b'BIN\0') + binary)


def stack_geometry(locomotive_bytes):
    text_size = struct.unpack_from('<I', locomotive_bytes, 12)[0]
    document = json.loads(locomotive_bytes[20:20 + text_size])
    data_offset = 28 + text_size
    orientation = next(node['matrix'] for node in document['nodes']
                       if node.get('name') == 'Groundwork orientation')
    boiler = next(node for node in document['nodes'] if node.get('name') == 'Boiler_and_fittings')
    face_vertices = []
    for part in document['meshes'][boiler['mesh']]['primitives']:
        accessor = document['accessors'][part['attributes']['POSITION']]
        view = document['bufferViews'][accessor['bufferView']]
        baseline = data_offset + view.get('byteOffset', 0) + accessor.get('byteOffset', 0)
        stride = view.get('byteStride', 12)
        face_vertices.extend(struct.unpack_from('<3f', locomotive_bytes, baseline + i*stride)
                             for i in range(accessor['count']))
    top_y = max(v[1] for v in face_vertices)
    rim = [v for v in face_vertices if abs(v[1] - top_y) < 1e-5]
    ax, az = [(max(v[axis] for v in rim) + min(v[axis] for v in rim))*.5 for axis in (0, 2)]
    p = (ax, top_y, az, 1)
    pivot = [round(sum(orientation[col*4 + row] * p[col] for col in range(4)), 5)
             for row in range(3)]
    radii = sorted(math.hypot(v[0] - ax, v[2] - az) for v in rim)
    return pivot, round(radii[0], 5), round(radii[-1], 5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--locomotive', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    model = make_mist()
    encoded = glb(*model)
    locomotive = args.locomotive.read_bytes()
    mouth_center, bore, rim = stack_geometry(locomotive)
    asset = args.output / PUFF_ASSET
    asset.write_bytes(encoded)
    roles = [{'ordinal': marker, 'assetFile': PUFF_ASSET, 'assetPath': PUFF_PATH}
             for marker in PUFF_MARKERS]
    metadata = {
        'steam_asset': asset.name,
        'asset_sha256': hashlib.sha256(encoded).hexdigest(),
        'tested_locomotive_sha256': hashlib.sha256(locomotive).hexdigest(),
        'stack_exit_model_xyz_m': mouth_center,
        'stack_lip_inner_radius_m': bore,
        'stack_lip_outer_radius_m': rim,
        'puff_xy_radius_local_m': 1.0,
        'puff_fixed_depth_radius_local_m': FIXED_DEPTH_RADIUS,
        'material_alpha_mode': 'OPAQUE',
        'tint_storage': 'normalized U16 VEC4',
        'particles': PARTICLE_COUNT,
        'triangles': len(model[3]) // 3,
        'marker_ordinals': list(PUFF_MARKERS),
    }
    (args.output / 'steam_asset_roles.json').write_text(json.dumps(roles, indent=2) + '\n')
    (args.output / 'steam_geometry.qa.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(json.dumps(metadata, indent=2))


if __name__ == '__main__':
    main()

"""Replace No. 17 tender coal with a continuous heap and embedded coal lumps."""
import argparse
from collections import Counter
import copy
import hashlib
import importlib.util
import json
from pathlib import Path

import numpy as np

EXPECTED_INPUT_SHA256 = '793286cd9552814cfd036293cc5b4fc9f07b0c2822120ded286bb98225ec7b18'
HERE = Path(__file__).resolve().parent
HELPERS = HERE / 'build_assets.py'
SEED = 170016
X_MIN, X_MAX = -1.174, 1.550
BASE_Y = 2.040
RIM_X = np.array([-1.195, -1.137, -0.974, 0.470, 0.720, 1.370, 1.595])
RIM_Y = np.array([2.510, 2.633, 2.672, 2.670, 2.590, 2.238, 2.072])


def load_helpers():
    spec = importlib.util.spec_from_file_location('quarry_asset_helpers', HELPERS)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rim_height(x):
    return float(np.interp(x, RIM_X, RIM_Y))


def edge_height(x):
    # Original side plates slope down toward the open coal-chute end.
    return max(2.095, rim_height(x) - 0.045)


def half_width(x):
    # Inner side surfaces run from Z=.852 at Y=2.072 to Z=.968 at the rim.
    return 0.852 + 0.116 * (edge_height(x) - 2.072) / 0.600 - 0.014


def surface_height(x, z):
    along = np.clip((x - X_MIN) / (X_MAX - X_MIN), 0.0, 1.0)
    side = np.clip(abs(z) / half_width(x), 0.0, 1.0)
    length_profile = np.sin(np.pi * along) ** 0.76
    width_profile = (1.0 - side * side) ** 0.72
    ridge = 0.385 * length_profile * width_profile
    irregularity = (0.024 * np.sin(14.2 * x + 8.1 * z)
                    + 0.019 * np.sin(21.4 * z - 5.7 * x)
                    + 0.014 * np.cos(10.9 * x - 18.0 * z))
    return edge_height(x) + ridge + irregularity * length_profile * width_profile


def make_heap(rng):
    nx, nz = 46, 30
    positions = []
    for i in range(nx + 1):
        row_x = X_MIN + (X_MAX - X_MIN) * i / nx
        for j in range(nz + 1):
            x = row_x
            side_fraction = -1.0 + 2.0 * j / nz
            if 0 < i < nx and 0 < j < nz:
                x += rng.uniform(-0.26, 0.26) * (X_MAX - X_MIN) / nx
                side_fraction += rng.uniform(-0.26, 0.26) * 2 / nz
            z = side_fraction * half_width(x)
            positions.append([x, surface_height(x, z), z])
    positions = np.asarray(positions)
    faces = []
    for i in range(nx):
        for j in range(nz):
            a = i * (nz + 1) + j
            b, c, d = a + nz + 1, a + nz + 2, a + 1
            if (i + j) % 2:
                faces.extend([[a, d, b], [d, c, b]])
            else:
                faces.extend([[a, c, b], [a, d, c]])

    perimeter = list(range(nz + 1))
    perimeter += [i * (nz + 1) + nz for i in range(1, nx + 1)]
    perimeter += [nx * (nz + 1) + j for j in range(nz - 1, -1, -1)]
    perimeter += [i * (nz + 1) for i in range(nx - 1, 0, -1)]
    points = positions.tolist()
    bottom = []
    for index in perimeter:
        bottom.append(len(points))
        points.append([positions[index, 0], BASE_Y, positions[index, 2] * 0.830 / half_width(positions[index, 0])])
    bottom_center = len(points)
    points.append([(X_MIN + X_MAX) / 2, BASE_Y, 0])
    positions = np.asarray(points)
    for i, top_a in enumerate(perimeter):
        j = (i + 1) % len(perimeter)
        top_b, bottom_a, bottom_b = perimeter[j], bottom[i], bottom[j]
        side_faces = [[top_a, bottom_b, top_b], [top_a, bottom_a, bottom_b]]
        for face in side_faces:
            triangle = positions[face]
            normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
            radial = triangle.mean(axis=0) - [(X_MIN + X_MAX) / 2, BASE_Y, 0]
            radial[1] = 0
            if np.dot(normal, radial) < 0:
                face[1], face[2] = face[2], face[1]
            faces.append(face)
        face = [bottom_center, bottom_b, bottom_a]
        triangle = positions[face]
        if np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])[1] > 0:
            face[1], face[2] = face[2], face[1]
        faces.append(face)
    return positions, np.asarray(faces, dtype=int), nx, nz


def triangulated_height(heap, faces, x, z):
    triangles = heap[faces]
    a = triangles[:, 0][:, [0, 2]]
    u = triangles[:, 1][:, [0, 2]] - a
    v = triangles[:, 2][:, [0, 2]] - a
    q = np.array([x, z]) - a
    determinant = u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    first = (q[:, 0] * v[:, 1] - q[:, 1] * v[:, 0]) / determinant
    second = (u[:, 0] * q[:, 1] - u[:, 1] * q[:, 0]) / determinant
    inside = (first >= -1e-7) & (second >= -1e-7) & (first + second <= 1 + 1e-7)
    assert np.any(inside), 'lump point lies beyond the triangulated heap footprint'
    elevations = (triangles[:, 0, 1] + first * (triangles[:, 1, 1] - triangles[:, 0, 1])
                  + second * (triangles[:, 2, 1] - triangles[:, 0, 1]))
    return float(np.max(elevations[inside]))


def make_lumps(rng, heap, heap_faces):
    phi = (1 + np.sqrt(5)) / 2
    base = np.array([[-1, phi, 0], [1, phi, 0], [-1, -phi, 0], [1, -phi, 0],
                     [0, -1, phi], [0, 1, phi], [0, -1, -phi], [0, 1, -phi],
                     [phi, 0, -1], [phi, 0, 1], [-phi, 0, -1], [-phi, 0, 1]], dtype=float)
    base /= np.linalg.norm(base, axis=1)[:, None]
    faces = np.array([[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11],
                      [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8],
                      [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9],
                      [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]])
    result = []
    minimum_embedding = float('inf')
    for i in range(15):
        for j in range(8):
            if rng.random() < 0.13:
                continue
            x = X_MIN + 0.16 + (X_MAX - X_MIN - 0.32) * (i + rng.uniform(0.1, 0.9)) / 15
            z = (-0.83 + 1.66 * (j + rng.uniform(0.1, 0.9)) / 8) * half_width(x)
            radii = np.array([rng.uniform(0.055, 0.125), rng.uniform(0.065, 0.115),
                              rng.uniform(0.055, 0.112)])
            angle = rng.uniform(0, 2 * np.pi)
            cosine, sine = np.cos(angle), np.sin(angle)
            rotation = np.array([[cosine, 0, -sine], [0, 1, 0], [sine, 0, cosine]])
            points = base * rng.uniform(0.84, 1.17, size=(12, 1)) * radii
            points = points @ rotation.T
            heap_y = triangulated_height(heap, heap_faces, x, z)
            center = np.array([x, heap_y - 0.55 * radii[1], z])
            points += center
            assert points[:, 0].min() > X_MIN and points[:, 0].max() < X_MAX
            assert all(abs(p[2]) < half_width(p[0]) for p in points)
            # The center and lower pole penetrate the closed heap, so the pieces
            # read as embedded fragments of the load rather than a floating pile.
            embedding = heap_y - center[1]
            assert embedding > 0
            minimum_embedding = min(minimum_embedding, embedding)
            actual_surfaces = [triangulated_height(heap, heap_faces, p[0], p[2]) for p in points]
            assert any(p[1] < y for p, y in zip(points, actual_surfaces))
            result.append((points, faces.copy()))
    return result, minimum_embedding


def make_small_fragments(rng, heap, heap_faces):
    # Low irregular wedges provide a second scale of angular coal texture.
    base = np.array([[-1, -1, -1], [1, -1, -1], [1, -1, 1], [-1, -1, 1],
                     [-0.85, 0.60, -0.75], [0.90, 0.95, -0.80],
                     [0.72, 0.45, 0.82], [-0.78, 0.88, 0.88]], dtype=float)
    faces = np.array([[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7],
                      [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5],
                      [2, 3, 7], [2, 7, 6], [3, 0, 4], [3, 4, 7]])
    result = []
    minimum_embedding = float('inf')
    for i in range(30):
        for j in range(16):
            if rng.random() < 0.025:
                continue
            x = X_MIN + 0.09 + (X_MAX - X_MIN - 0.18) * (i + rng.uniform(0.05, 0.95)) / 30
            z = (-0.90 + 1.80 * (j + rng.uniform(0.05, 0.95)) / 16) * half_width(x)
            radii = np.array([rng.uniform(0.020, 0.050), rng.uniform(0.019, 0.042),
                              rng.uniform(0.019, 0.043)])
            angle = rng.uniform(0, 2 * np.pi)
            cosine, sine = np.cos(angle), np.sin(angle)
            rotation = np.array([[cosine, 0, -sine], [0, 1, 0], [sine, 0, cosine]])
            points = base * rng.uniform(0.85, 1.12, size=(8, 1)) * radii
            points = points @ rotation.T
            heap_y = triangulated_height(heap, heap_faces, x, z)
            buried_fraction = rng.uniform(0.28, 0.70)
            center = np.array([x, heap_y - buried_fraction * radii[1], z])
            points += center
            assert points[:, 0].min() > X_MIN and points[:, 0].max() < X_MAX
            assert all(abs(p[2]) < half_width(p[0]) for p in points)
            actual_surfaces = [triangulated_height(heap, heap_faces, p[0], p[2]) for p in points]
            assert any(p[1] < y for p, y in zip(points, actual_surfaces))
            assert any(p[1] > y for p, y in zip(points, actual_surfaces))
            minimum_embedding = min(minimum_embedding, heap_y - center[1])
            # Orient each wedge face outward after the deliberately uneven corners.
            outward_faces = faces.copy()
            for face in outward_faces:
                triangle = points[face]
                normal = np.cross(triangle[1] - triangle[0], triangle[2] - triangle[0])
                if np.dot(normal, triangle.mean(axis=0) - center) < 0:
                    face[1], face[2] = face[2], face[1]
            result.append((points, outward_faces))
    return result, minimum_embedding


def flatten_triangles(positions, faces, rng, low=0.012, high=0.0265):
    triangles = positions[faces]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    assert np.all(np.linalg.norm(normals, axis=1) > 1e-10)
    normals /= np.linalg.norm(normals, axis=1)[:, None]
    value = rng.uniform(low, high, size=(len(faces), 1))
    tint = np.array([0.96, 0.98, 1.0])
    rgb = value * tint
    rgba = np.column_stack([rgb, np.ones(len(rgb))])
    return triangles.reshape(-1, 3), np.repeat(normals, 3, axis=0), np.repeat(rgba, 3, axis=0)


def unchanged_fingerprint(helpers, document, binary, coal_mesh):
    sha = hashlib.sha256()
    for index, mesh in enumerate(document['meshes']):
        if index == coal_mesh:
            continue
        for primitive in mesh['primitives']:
            sha.update(str(primitive.get('material')).encode())
            for name, accessor in sorted(primitive['attributes'].items()):
                sha.update(name.encode())
                sha.update(helpers.read_accessor(document, binary, accessor).tobytes())
            if 'indices' in primitive:
                sha.update(helpers.read_accessor(document, binary, primitive['indices']).tobytes())
    for animation in document.get('animations', []):
        sha.update(json.dumps(animation['channels'], sort_keys=True).encode())
        for sampler in animation['samplers']:
            for key in ['input', 'output']:
                sha.update(helpers.read_accessor(document, binary, sampler[key]).tobytes())
    return sha.hexdigest()


def build(source, destination):
    helpers = load_helpers()
    original_bytes = source.read_bytes()
    assert hashlib.sha256(original_bytes).hexdigest() == EXPECTED_INPUT_SHA256
    document, original_binary = helpers.read_glb(original_bytes)
    original_nodes = copy.deepcopy(document['nodes'])
    original_materials = copy.deepcopy(document['materials'])
    coal_node = next(node for node in document['nodes'] if node.get('name') == 'Tender_coal_load')
    coal_mesh = coal_node['mesh']
    before = unchanged_fingerprint(helpers, document, original_binary, coal_mesh)
    rng = np.random.default_rng(SEED)
    heap, faces, nx, nz = make_heap(rng)
    top_triangles = heap[faces[:nx * nz * 2]]
    top_normal_y = np.cross(top_triangles[:, 1] - top_triangles[:, 0],
                            top_triangles[:, 2] - top_triangles[:, 0])[:, 1]
    assert np.all(top_normal_y > 0), 'top grid has a folded triangle'
    for i in range(nx):
        for j in range(nz):
            a = i * (nz + 1) + j
            quad = heap[[a, a + 1, a + nz + 2, a + nz + 1]]
            edges = np.roll(quad, -1, axis=0) - quad
            assert np.all(np.cross(edges, np.roll(edges, -1, axis=0))[:, 1] > 0), 'top cell is not simple and convex'
    edge_counts = Counter(tuple(sorted(edge)) for face in faces
                          for edge in [(face[0], face[1]), (face[1], face[2]), (face[2], face[0])])
    assert set(edge_counts.values()) == {2}, 'continuous heap must be a closed manifold'
    triangles = heap[faces]
    volume = np.sum(np.einsum('ij,ij->i', triangles[:, 0],
                             np.cross(triangles[:, 1], triangles[:, 2]))) / 6
    assert volume > 0
    lumps, minimum_embedding = make_lumps(rng, heap, faces[:nx * nz * 2])
    small_fragments, minimum_small_embedding = make_small_fragments(rng, heap, faces[:nx * nz * 2])
    parts = [flatten_triangles(heap, faces, rng, 0.011, 0.0185)]
    parts += [flatten_triangles(points, indices, rng) for points, indices in lumps]
    parts += [flatten_triangles(points, indices, rng, 0.009, 0.024)
              for points, indices in small_fragments]
    positions, normals, colors = [np.vstack([part[i] for part in parts]) for i in range(3)]
    binary = bytearray(original_binary)
    coal_material = next(i for i, material in enumerate(document['materials']) if material['name'] == 'coal')
    document['meshes'][coal_mesh]['primitives'] = [{
        'attributes': {
            'POSITION': helpers.append_attribute(document, binary, positions, 'VEC3'),
            'NORMAL': helpers.append_attribute(document, binary, normals, 'VEC3'),
            'COLOR_0': helpers.append_attribute(document, binary, colors, 'VEC4'),
        },
        'material': coal_material,
        'mode': 4,
    }]
    document, binary, _ = helpers.compact_buffers(document, binary)
    assert document['nodes'] == original_nodes
    assert document['materials'] == original_materials
    after = unchanged_fingerprint(helpers, document, binary, coal_mesh)
    assert before == after, 'unrelated geometry or animation changed'
    geometry = helpers.scene_geometry(document, binary)
    # Closed base surface uses every grid cell. Each lump overlaps that mass.
    assert len(faces) == nx * nz * 2 + (2 * nx + 2 * nz) * 3
    assert positions[:, 0].min() >= X_MIN - 1e-7
    assert positions[:, 0].max() <= X_MAX + 1e-7
    assert positions[:, 1].min() >= BASE_Y - 1e-7
    assert positions[:, 1].max() <= 3.09247422
    inner_wall_limit = 0.852 + 0.116 * np.maximum(positions[:, 1] - 2.072, 0) / 0.600
    assert np.all(np.abs(positions[:, 2]) < inner_wall_limit), 'coal crosses inner side walls'
    destination.parent.mkdir(parents=True, exist_ok=True)
    encoded = helpers.write_glb(document, binary)
    destination.write_bytes(encoded)
    check_document, check_binary = helpers.read_glb(encoded)
    assert unchanged_fingerprint(helpers, check_document, check_binary, coal_mesh) == before
    summary = {
        'inputSha256': EXPECTED_INPUT_SHA256,
        'outputSha256': hashlib.sha256(encoded).hexdigest(),
        'seed': SEED,
        'continuousHeapTriangles': len(faces),
        'heapClosedManifold': True,
        'allTopTrianglesUpward': True,
        'minimumTopProjectedDoubleAreaM2': float(np.min(top_normal_y)),
        'allTopCellsSimpleAndConvex': True,
        'heapVolumeM3': float(volume),
        'innerSideWallContainment': True,
        'embeddedLumps': len(lumps),
        'minimumLumpCenterEmbeddingM': minimum_embedding,
        'secondaryFragments': len(small_fragments),
        'minimumFragmentCenterEmbeddingM': minimum_small_embedding,
        'embeddingCheckedAgainstTriangulatedHeap': True,
        'totalCoalTriangles': len(positions) // 3,
        'coalSourceMinimum': positions.min(axis=0).tolist(),
        'coalSourceMaximum': positions.max(axis=0).tolist(),
        'bunkerInteriorX': [X_MIN, X_MAX],
        'closedMassBaseY': BASE_Y,
        'unchangedGeometryAndAnimationFingerprint': before,
        'nodesAndMaterialsUnchanged': True,
        'sceneGeometry': geometry,
    }
    destination.with_suffix('.checks.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps({key: value for key, value in summary.items() if key != 'sceneGeometry'}, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('source', type=Path, help='Quarry_Coal_Tender.glb from v0.1.5')
    parser.add_argument('output', type=Path)
    arguments = parser.parse_args()
    build(arguments.source, arguments.output)

"""Split the proven Quarry GLBs into independent distance-driven mechanical props.

Every resulting GLB has native +Z forward / +Y up axes and an identity node.
Its vertices compensate the exact authored marker scale. Original colours,
materials, triangle ordering and local pivot geometry are retained.
"""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import struct

import numpy as np

from build_assets import (append_attribute, compact_buffers, local_matrix,
                          read_accessor, read_glb, write_glb)


BASE = 0x3f804000
STEP = 0x1000
C = np.array([[0., 0., -1.], [0., 1., 0.], [1., 0., 0.]])
MODELS = ['Quarry_No_17', 'Quarry_Coal_Tender', 'Flatbed', 'Hopper', 'Caboose']
PARTS = [
    (0, 8, 'driver', 'wheel'), (0, 9, 'driver', 'wheel'), (0, 10, 'driver', 'wheel'),
    (0, 11, 'coupling_left', 'coupling'), (0, 12, 'connecting_left', 'connecting'),
    (0, 13, 'crosshead_left', 'crosshead'), (0, 14, 'coupling_right', 'coupling'),
    (0, 15, 'connecting_right', 'connecting'), (0, 16, 'crosshead_right', 'crosshead'),
    (1, 6, 'axle', 'wheel'), (1, 7, 'axle', 'wheel'),
    (2, 6, 'axle', 'wheel'), (2, 7, 'axle', 'wheel'),
    (3, 4, 'axle', 'wheel'), (3, 5, 'axle', 'wheel'),
    (4, 4, 'axle', 'wheel'), (4, 5, 'axle', 'wheel'),
]


def scale(ordinal):
    return struct.unpack('<f', struct.pack('<I', BASE + ordinal * STEP))[0]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def world_matrices(document):
    result = {}

    def visit(index, parent):
        result[index] = parent @ local_matrix(document['nodes'][index])
        for child in document['nodes'][index].get('children', []):
            visit(child, result[index])

    for root in document['scenes'][document.get('scene', 0)]['nodes']:
        visit(root, np.eye(4))
    return result


def asset_document(original, binary, selected, ratio, component=False):
    result = {key: copy.deepcopy(original[key]) for key in
              ('asset', 'materials', 'bufferViews', 'accessors', 'buffers')}
    result['asset']['generator'] = 'Quarry distance-driven mechanical asset splitter'
    result.update({'scene': 0, 'scenes': [{'nodes': []}], 'nodes': [], 'meshes': []})
    packed = bytearray(binary[:original['buffers'][0]['byteLength']])
    matrices = world_matrices(original)
    numerical_error = 0.
    triangles = 0
    for node_index in selected:
        source_node = original['nodes'][node_index]
        mesh = copy.deepcopy(original['meshes'][source_node['mesh']])
        transform = np.eye(4)
        if component:
            transform[:3, :3] = C
        else:
            transform = matrices[node_index]
        normal_matrix = np.linalg.inv(transform[:3, :3]).T
        for primitive in mesh['primitives']:
            positions = read_accessor(original, binary, primitive['attributes']['POSITION'])
            normals = read_accessor(original, binary, primitive['attributes']['NORMAL'])
            transformed = (positions @ transform[:3, :3].T + transform[:3, 3]) * ratio
            new_normals = normals @ normal_matrix.T
            new_normals /= np.linalg.norm(new_normals, axis=1)[:, None]
            primitive['attributes']['POSITION'] = append_attribute(result, packed, transformed, 'VEC3')
            primitive['attributes']['NORMAL'] = append_attribute(result, packed, new_normals, 'VEC3')
            numerical_error = max(numerical_error, float(np.max(np.abs(transformed - transformed.astype('<f4')))))
            count = (original['accessors'][primitive['indices']]['count'] if 'indices' in primitive
                     else len(positions))
            assert primitive.get('mode', 4) == 4 and count % 3 == 0
            triangles += count // 3
        mesh_index = len(result['meshes'])
        result['meshes'].append(mesh)
        index = len(result['nodes'])
        result['nodes'].append({'name': source_node['name'], 'mesh': mesh_index})
        result['scenes'][0]['nodes'].append(index)
    used_materials = sorted({primitive['material'] for mesh in result['meshes']
                             for primitive in mesh['primitives']})
    material_map = {old: new for new, old in enumerate(used_materials)}
    result['materials'] = [result['materials'][i] for i in used_materials]
    for mesh in result['meshes']:
        for primitive in mesh['primitives']:
            primitive['material'] = material_map[primitive['material']]
    result['buffers'][0]['byteLength'] = len(packed)
    result, packed, _ = compact_buffers(result, packed)
    return write_glb(result, packed), triangles, numerical_error


def sample_channel(document, binary, node_index, path, fraction):
    node = document['nodes'][node_index]
    default = node.get(path, [0, 0, 0, 1] if path == 'rotation' else [0, 0, 0])
    for animation in document.get('animations', []):
        for channel in animation['channels']:
            if channel['target'] != {'node': node_index, 'path': path}:
                continue
            sampler = animation['samplers'][channel['sampler']]
            assert sampler.get('interpolation', 'LINEAR') == 'LINEAR'
            times = read_accessor(document, binary, sampler['input']).ravel()
            values = read_accessor(document, binary, sampler['output'])
            t = times[0] + fraction * (times[-1] - times[0])
            index = int(np.searchsorted(times, t, side='right')) - 1
            index = max(0, min(index, len(times) - 2))
            blend = (t - times[index]) / (times[index + 1] - times[index])
            left, right = values[index], values[index + 1]
            if path == 'rotation':
                dot = float(left @ right)
                if dot < 0:
                    right, dot = -right, -dot
                if dot < .9995:
                    angle = math.acos(min(1., dot))
                    return (left * math.sin((1 - blend) * angle) + right * math.sin(blend * angle)) / math.sin(angle)
            value = left + (right - left) * blend
            return value / np.linalg.norm(value) if path == 'rotation' else value
    return np.array(default, dtype=float)


def samples(document, binary, node_index, offset):
    result = []
    for index in range(65):
        translation = C @ sample_channel(document, binary, node_index, 'translation', index / 64.)
        translation += offset
        rotation = sample_channel(document, binary, node_index, 'rotation', index / 64.)
        native_rotation = np.r_[C @ rotation[:3], rotation[3]]
        result.append([float(v) for v in np.r_[translation, native_rotation]])
    return result


def header(manifest):
    rows = ['/* Generated from the published GLB node clips. Native +Z forward, metres. */',
            '#ifndef TRAIN_FREIGHT_ANIMATION_DATA_H', '#define TRAIN_FREIGHT_ANIMATION_DATA_H',
            '#define FREIGHT_ANIMATION_FRAME_COUNT 65', '#define FREIGHT_ANIMATION_PART_COUNT 17',
            '/* frame = translation xyz, quaternion xyzw; one full driver revolution. */',
            'static const float freight_animation_frames[17][65][7] = {']
    for item in manifest['parts']:
        rows.append('  { /* ordinal %d: %s */' % (item['ordinal'], item['sourceNode']))
        for sample in item['cycleSamples']:
            rows.append('    {' + ', '.join(format(v, '.9g') + ('f' if '.' in format(v, '.9g') or 'e' in format(v, '.9g') else '.0f') for v in sample) + '},')
        rows.append('  },')
    rows += ['};', '#endif', '']
    return '\n'.join(rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=Path('ground-work/mod'))
    parser.add_argument('--output', type=Path, default=Path('freight-work/animation/assets'))
    parser.add_argument('--manifest', type=Path, default=Path('freight-work/animation/animated_assets.json'))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    sources = []
    for name in MODELS:
        data = (args.source / (name + '.glb')).read_bytes()
        document, binary = read_glb(data)
        sources.append((document, binary))
    manifest = {'schema': 1, 'coordinateSystem': '+X right,+Y up,+Z forward; metres',
                'driverRollingRadius': .730, 'carRollingRadius': .5475,
                'cycleConvention': 'wheel angle +2*pi*cycles about native +X; cycles=signedTravel/(2*pi*.730*physicalScale)',
                'bodies': [], 'parts': []}
    for car, (name, (document, binary)) in enumerate(zip(MODELS, sources)):
        movable = {node for owner, node, _, _ in PARTS if owner == car}
        selected = [index for index, node in enumerate(document['nodes'])
                    if 'mesh' in node and index not in movable]
        ordinal = 80 + car
        result, triangles, error = asset_document(document, binary, selected, scale(32 + car) / scale(ordinal))
        filename = name + '_Body.glb'
        (args.output / filename).write_bytes(result)
        manifest['bodies'].append({'ordinal': ordinal, 'assetFile': filename,
            'assetPath': 'models/map/quarry/anim_' + filename.lower(), 'car': car,
            'physicalScale': scale(32 + car), 'markerScale': scale(ordinal),
            'sha256': sha(result), 'bytes': len(result), 'triangles': triangles,
            'maximumVertexRoundingErrorM': error})
    for part_index, (car, node_index, component, kind) in enumerate(PARTS):
        document, binary = sources[car]
        node = document['nodes'][node_index]
        ordinal = 85 + part_index
        result, triangles, error = asset_document(document, binary, [node_index],
                                                  scale(32 + car) / scale(ordinal), True)
        filename = MODELS[car] + '_' + node['name'].replace(' ', '_') + '.glb'
        (args.output / filename).write_bytes(result)
        offset = np.array([0., 0., .17 if car == 0 else 0.])
        cycle = samples(document, binary, node_index, offset)
        manifest['parts'].append({'ordinal': ordinal, 'assetFile': filename,
            'assetPath': 'models/map/quarry/anim_' + filename.lower(), 'car': car,
            'sourceNodeIndex': node_index, 'sourceNode': node['name'], 'kind': kind,
            'pivot': (C @ np.array(node.get('translation', [0, 0, 0])) + offset).tolist(),
            'restRotation': cycle[0][3:], 'physicalScale': scale(32 + car),
            'markerScale': scale(ordinal), 'wheelRadius': .730 if car == 0 else .5475,
            'cycleSamples': cycle, 'sha256': sha(result), 'bytes': len(result),
            'triangles': triangles, 'maximumVertexRoundingErrorM': error})
    manifest['sourceSha256'] = {name + '.glb': sha((args.source / (name + '.glb')).read_bytes()) for name in MODELS}
    manifest['totalOutputBytes'] = sum(item['bytes'] for group in ('bodies', 'parts') for item in manifest[group])
    args.manifest.write_text(json.dumps(manifest, indent=2) + '\n')
    args.manifest.with_name('train_freight_animation_data.h').write_text(header(manifest))
    print(json.dumps({'assets': 22, 'totalBytes': manifest['totalOutputBytes'],
                      'manifest': str(args.manifest)}, indent=2))


if __name__ == '__main__':
    main()

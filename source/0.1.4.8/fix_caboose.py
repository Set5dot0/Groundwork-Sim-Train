"""Clear glazing and usable end doors for the exact v0.2.4 caboose assets."""
import argparse
import copy
import hashlib
import json
from pathlib import Path

import numpy as np

from build_assets import (append_attribute, compact_buffers, read_accessor,
                          read_glb, scene_geometry, write_glb)
from build_animated_assets import asset_document, scale


SOURCE_SHA = '9c55b3455634e06e1647170ba26fe412c9ef32179948b53c089eeee1396f0e15'
BODY_SHA = '24142ccc9bfb2fb893d534de66555cc8bea72d896c3a1bd2992d28a8801b4809'
GLASS_NAME = 'quarry_caboose_clear_glass'
GLASS_RGBA = [.80, .90, .94, .10]
WARP_Y = [2.890, 2.9485, 3.175]
WARP_TARGET = [2.890, 3.035, 3.175]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def animation_fingerprint(document, binary):
    values = []
    for animation in document.get('animations', []):
        for channel in animation['channels']:
            sampler = animation['samplers'][channel['sampler']]
            values.append({'node': channel['target'],
                           'input': read_accessor(document, binary, sampler['input']).tolist(),
                           'output': read_accessor(document, binary, sampler['output']).tolist()})
    return sha(json.dumps(values, separators=(',', ':')).encode())


def fix(source):
    assert sha(source) == SOURCE_SHA
    original, original_binary = read_glb(source)
    document = copy.deepcopy(original)
    binary = bytearray(original_binary[:original['buffers'][0]['byteLength']])
    glass = next(i for i, material in enumerate(document['materials'])
                 if material['name'] == 'C-22 window glass')
    material = document['materials'][glass]
    material['name'] = GLASS_NAME
    material['alphaMode'] = 'BLEND'
    material['doubleSided'] = True
    material['pbrMetallicRoughness']['baseColorFactor'] = [1, 1, 1, 1]
    glass_triangles = glass_primitives = 0
    moved_vertices = 0
    for node in document['nodes']:
        if 'mesh' not in node:
            continue
        bulkhead = node['name'] in ['C22 front bulkhead and casing', 'C22 rear bulkhead and casing']
        if node['name'] in ['C22 front door leaf', 'C22 rear door leaf']:
            # Both hinges are asymmetric. The same 180-degree Y turn holds
            # each leaf flat against its own end wall, outside the doorway.
            node['rotation'] = [0, -1, 0, 0]
        for primitive in document['meshes'][node['mesh']]['primitives']:
            if primitive['material'] == glass:
                count = document['accessors'][primitive['attributes']['COLOR_0']]['count']
                colors = np.tile(GLASS_RGBA, (count, 1))
                primitive['attributes']['COLOR_0'] = append_attribute(document, binary, colors, 'VEC4')
                index_count = (document['accessors'][primitive['indices']]['count'] if 'indices' in primitive
                               else count)
                glass_triangles += index_count // 3
                glass_primitives += 1
            if bulkhead:
                accessor = primitive['attributes']['POSITION']
                positions = read_accessor(original, original_binary, accessor)
                y = positions[:, 1].copy()
                positions[:, 1] = np.interp(y, WARP_Y, WARP_TARGET, left=WARP_Y[0], right=WARP_Y[-1])
                positions[y <= WARP_Y[0], 1] = y[y <= WARP_Y[0]]
                positions[y >= WARP_Y[-1], 1] = y[y >= WARP_Y[-1]]
                moved_vertices += int(np.count_nonzero(np.abs(positions[:, 1] - y) > 1e-9))
                # The bulkheads are boxes with axis-aligned face normals.
                # A monotonic change in Y preserves all their face normals.
                normals = read_accessor(original, original_binary, primitive['attributes']['NORMAL'])
                assert np.max(np.sum(np.abs(normals) > 1e-5, axis=1)) == 1
                primitive['attributes']['POSITION'] = append_attribute(document, binary, positions, 'VEC3')
    assert glass_triangles == 28 and glass_primitives == 7
    document['buffers'][0]['byteLength'] = len(binary)
    document, binary, _ = compact_buffers(document, binary)
    result = write_glb(document, binary)
    final, final_binary = read_glb(result)
    assert animation_fingerprint(original, original_binary) == animation_fingerprint(final, final_binary)
    assert len(final['nodes']) == len(original['nodes'])
    assert scene_geometry(original, original_binary)['axles'] == scene_geometry(final, final_binary)['axles']
    changed_position_nodes = []
    for before_node, after_node in zip(original['nodes'], final['nodes']):
        if 'mesh' not in before_node:
            assert before_node == after_node
            continue
        name = before_node['name']
        before_mesh = original['meshes'][before_node['mesh']]
        after_mesh = final['meshes'][after_node['mesh']]
        assert len(before_mesh['primitives']) == len(after_mesh['primitives'])
        positions_changed = False
        for before, after in zip(before_mesh['primitives'], after_mesh['primitives']):
            for attribute in before['attributes']:
                a = read_accessor(original, original_binary, before['attributes'][attribute])
                b = read_accessor(final, final_binary, after['attributes'][attribute])
                if attribute == 'POSITION' and name in ['C22 front bulkhead and casing', 'C22 rear bulkhead and casing']:
                    positions_changed |= not np.array_equal(a, b)
                    assert np.array_equal(a[:, [0, 2]], b[:, [0, 2]])
                elif attribute == 'COLOR_0' and before['material'] == glass:
                    assert np.max(np.abs(b - GLASS_RGBA)) < 1 / 65535
                else:
                    assert np.array_equal(a, b)
            if 'indices' in before:
                assert np.array_equal(read_accessor(original, original_binary, before['indices']),
                                      read_accessor(final, final_binary, after['indices']))
        if positions_changed:
            changed_position_nodes.append(name)
        if 'door leaf' not in name:
            assert before_node == after_node
        else:
            expected = copy.deepcopy(before_node)
            expected['rotation'] = [0, -1, 0, 0]
            assert expected == after_node
    return result, {'glassMaterial': GLASS_NAME, 'glassRGBA': GLASS_RGBA,
                    'glassPrimitives': glass_primitives, 'glassTrianglesRetained': glass_triangles,
                    'bulkheadWarpY': WARP_Y, 'bulkheadWarpTargetY': WARP_TARGET,
                    'movedBulkheadVertices': moved_vertices, 'positionEdits': changed_position_nodes,
                    'doorLeafDegreesAroundY': -180, 'wheelAnimationFingerprint': animation_fingerprint(final, final_binary),
                    'allOtherPositionsColorsNormalsIndicesUnchanged': True,
                    'sourceGeometry': scene_geometry(original, original_binary),
                    'finalGeometry': scene_geometry(final, final_binary)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, default=Path('freight-work/mod'))
    parser.add_argument('--output', type=Path, default=Path('caboose-work/assets/output'))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    original = (args.source / 'Caboose.glb').read_bytes()
    assert sha((args.source / 'Caboose_Body.glb').read_bytes()) == BODY_SHA
    result, qa = fix(original)
    (args.output / 'Caboose.glb').write_bytes(result)
    document, binary = read_glb(result)
    selected = [index for index, node in enumerate(document['nodes'])
                if 'mesh' in node and 'axle' not in node['name'].lower()]
    body, _, error = asset_document(document, binary, selected, scale(36) / scale(84))
    (args.output / 'Caboose_Body.glb').write_bytes(body)
    assets = []
    for name, path, data in [('Caboose.glb', 'models/map/quarry/no17-caboose.glb', result),
                             ('Caboose_Body.glb', 'models/map/quarry/anim_caboose_body.glb', body)]:
        assets.append({'assetFile': name, 'assetPath': path, 'assetSha256': sha(data), 'bytes': len(data)})
    manifest = {'schema': 1, 'sourceSha256': SOURCE_SHA, 'sourceBodySha256': BODY_SHA,
                'assets': assets, 'glassMaterial': GLASS_NAME, 'glassRGBA': GLASS_RGBA,
                'bodyOrdinal': 84, 'bodyMarkerScale': scale(84), 'physicalScale': scale(36),
                'requiresNativeGlassMaterialException': True,
                'legacyWheelPivotsAndClipsPreserved': True,
                'animatedAxleFilesUnchanged': ['Caboose_Caboose_axle_1.glb', 'Caboose_Caboose_axle_2.glb']}
    qa['bodyMaximumVertexRoundingErrorM'] = error
    folder = Path(__file__).resolve().parent
    (folder / 'caboose_assets.json').write_text(json.dumps(manifest, indent=2) + '\n')
    (folder / 'caboose_assets.qa.json').write_text(json.dumps(qa, indent=2) + '\n')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()

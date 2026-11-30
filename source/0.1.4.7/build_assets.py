"""Normalize the original Quarry rolling stock and carry diffuse color in vertices."""
import argparse
import copy
import hashlib
from io import BytesIO
import json
from pathlib import Path
import struct

import numpy as np
from PIL import Image

ASSETS = {
    'Quarry_No_17_Rail_Fit.glb': 'Quarry_No_17.glb',
    'Quarry_Coal_Tender.glb': 'Quarry_Coal_Tender.glb',
    'Flatbed.glb': 'Flatbed.glb',
    'Hopper.glb': 'Hopper.glb',
    'Caboose.glb': 'Caboose.glb',
}
DTYPES = {5120: 'i1', 5121: 'u1', 5122: '<i2', 5123: '<u2', 5125: '<u4', 5126: '<f4'}
WIDTHS = {'SCALAR': 1, 'VEC2': 2, 'VEC3': 3, 'VEC4': 4, 'MAT4': 16}


def read_glb(data):
    magic, version, size = struct.unpack_from('<4sII', data)
    assert magic == b'glTF' and version == 2 and size == len(data)
    json_size, json_kind = struct.unpack_from('<I4s', data, 12)
    assert json_kind == b'JSON'
    document = json.loads(data[20:20 + json_size])
    binary_size, binary_kind = struct.unpack_from('<I4s', data, 20 + json_size)
    assert binary_kind == b'BIN\0'
    binary = data[28 + json_size:]
    assert binary_size == len(binary)
    assert len(document['buffers']) == 1 and 'uri' not in document['buffers'][0]
    assert all('uri' not in image for image in document.get('images', []))
    assert document['buffers'][0]['byteLength'] <= len(binary)
    return document, binary


def write_glb(document, binary):
    encoded = json.dumps(document, separators=(',', ':'), ensure_ascii=False).encode()
    encoded += b' ' * (-len(encoded) % 4)
    binary = bytes(binary) + b'\0' * (-len(binary) % 4)
    size = 12 + 8 + len(encoded) + 8 + len(binary)
    return (struct.pack('<4sIII4s', b'glTF', 2, size, len(encoded), b'JSON') + encoded
            + struct.pack('<I4s', len(binary), b'BIN\0') + binary)


def read_accessor(document, binary, index):
    accessor = document['accessors'][index]
    assert 'sparse' not in accessor
    view = document['bufferViews'][accessor['bufferView']]
    dtype = np.dtype(DTYPES[accessor['componentType']])
    width = WIDTHS[accessor['type']]
    offset = view.get('byteOffset', 0) + accessor.get('byteOffset', 0)
    stride = view.get('byteStride', dtype.itemsize * width)
    values = np.ndarray((accessor['count'], width), dtype=dtype, buffer=binary,
                        offset=offset, strides=(stride, dtype.itemsize)).astype(np.float64)
    if accessor.get('normalized'):
        assert accessor['componentType'] in (5120, 5121, 5122, 5123)
        values /= np.iinfo(dtype).max
        if np.issubdtype(dtype, np.signedinteger):
            values = np.maximum(values, -1)
    return values


def local_matrix(node):
    if 'matrix' in node:
        return np.array(node['matrix'], dtype=np.float64).reshape(4, 4, order='F')
    x, y, z, w = node.get('rotation', [0, 0, 0, 1])
    rotation = np.array([
        [1 - 2*(y*y + z*z), 2*(x*y - z*w), 2*(x*z + y*w)],
        [2*(x*y + z*w), 1 - 2*(x*x + z*z), 2*(y*z - x*w)],
        [2*(x*z - y*w), 2*(y*z + x*w), 1 - 2*(x*x + y*y)],
    ])
    matrix = np.eye(4)
    matrix[:3, :3] = rotation @ np.diag(node.get('scale', [1, 1, 1]))
    matrix[:3, 3] = node.get('translation', [0, 0, 0])
    return matrix


def scene_geometry(document, binary):
    meshes = []
    axles = []

    def visit(index, parent):
        node = document['nodes'][index]
        matrix = parent @ local_matrix(node)
        if 'axle' in node.get('name', '').lower():
            axles.append({'node': node['name'], 'position': matrix[:3, 3].tolist()})
        if 'mesh' in node:
            points = []
            for primitive in document['meshes'][node['mesh']]['primitives']:
                positions = read_accessor(document, binary, primitive['attributes']['POSITION'])
                points.append(positions @ matrix[:3, :3].T + matrix[:3, 3])
            points = np.vstack(points)
            minimum, maximum = points.min(axis=0), points.max(axis=0)
            meshes.append({'node': node.get('name', ''), 'minimum': minimum.tolist(),
                           'maximum': maximum.tolist()})
        for child in node.get('children', []):
            visit(child, matrix)

    for node in document['scenes'][document.get('scene', 0)]['nodes']:
        visit(node, np.eye(4))
    minimum = np.min([mesh['minimum'] for mesh in meshes], axis=0)
    maximum = np.max([mesh['maximum'] for mesh in meshes], axis=0)
    return {'minimum': minimum.tolist(), 'maximum': maximum.tolist(),
            'dimensions': (maximum - minimum).tolist(),
            'center': ((minimum + maximum) / 2).tolist(), 'meshes': meshes, 'axles': axles}


def append_attribute(document, binary, values, kind):
    binary.extend(b'\0' * (-len(binary) % 4))
    offset = len(binary)
    is_color = kind == 'VEC4'
    if is_color:
        assert np.all(values >= 0) and np.all(values <= 1)
        encoded = np.rint(np.asarray(values) * 65535).astype('<u2').tobytes()
    else:
        encoded = np.asarray(values, dtype='<f4').tobytes()
    binary.extend(encoded)
    view_index = len(document['bufferViews'])
    document['bufferViews'].append({'buffer': 0, 'byteOffset': offset,
                                   'byteLength': len(encoded), 'target': 34962})
    index = len(document['accessors'])
    accessor = {'bufferView': view_index, 'componentType': 5123 if is_color else 5126,
                'count': len(values), 'type': kind}
    if is_color:
        accessor['normalized'] = True
    if kind == 'VEC3':
        accessor['min'] = np.min(values, axis=0).tolist()
        accessor['max'] = np.max(values, axis=0).tolist()
    document['accessors'].append(accessor)
    return index


def linear_rgb(rgb):
    return np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)


def texture_image(document, binary, texture):
    image = document['images'][document['textures'][texture]['source']]
    view = document['bufferViews'][image['bufferView']]
    offset = view.get('byteOffset', 0)
    rgba = np.asarray(Image.open(BytesIO(binary[offset:offset + view['byteLength']])).convert('RGBA'), dtype=float) / 255
    rgba[:, :, :3] = linear_rgb(rgba[:, :, :3])
    return rgba


def sample_texture(image, uv, sampler):
    def wrap(value, mode):
        if mode == 33071:
            return np.clip(value, 0, 1)
        if mode == 33648:
            return 1 - np.abs(np.mod(value, 2) - 1)
        return np.mod(value, 1)
    u = wrap(uv[:, 0], sampler.get('wrapS', 10497))
    v = wrap(uv[:, 1], sampler.get('wrapT', 10497))
    height, width = image.shape[:2]
    x = np.clip(u * width - 0.5, 0, width - 1)
    y = np.clip(v * height - 0.5, 0, height - 1)
    ix, iy = x.astype(int), y.astype(int)
    jx, jy = np.minimum(ix + 1, width - 1), np.minimum(iy + 1, height - 1)
    fx, fy = (x - ix)[:, None], (y - iy)[:, None]
    return ((image[iy, ix] * (1 - fx) + image[iy, jx] * fx) * (1 - fy)
            + (image[jy, ix] * (1 - fx) + image[jy, jx] * fx) * fy)


def bake_textured_primitive(original, original_binary, document, binary, primitive):
    material = original['materials'][primitive['material']]
    pbr = material['pbrMetallicRoughness']
    texture = pbr['baseColorTexture']['index']
    texture_document = original['textures'][texture]
    sampler = original.get('samplers', [{}])[texture_document.get('sampler', 0)]
    image = texture_image(original, original_binary, texture)
    positions = read_accessor(original, original_binary, primitive['attributes']['POSITION'])
    normals = read_accessor(original, original_binary, primitive['attributes']['NORMAL'])
    uv = read_accessor(original, original_binary, primitive['attributes']['TEXCOORD_0'])
    colors = np.ones((len(positions), 4))
    if 'COLOR_0' in primitive['attributes']:
        old_colors = read_accessor(original, original_binary, primitive['attributes']['COLOR_0'])
        colors[:, :old_colors.shape[1]] = old_colors
    source = np.column_stack([positions, normals, uv, colors])
    indices = read_accessor(original, original_binary, primitive['indices']).astype(np.int64).ravel()
    assert len(indices) % 3 == 0 and primitive.get('mode', 4) == 4
    # Fine lettering uses a 128-pixel sampling grid. Repeating wood grain uses
    # 32 pixels per tile so dense furniture does not gain excessive geometry.
    resolution = 32 if any(word in material.get('name', '').lower() for word in ['wood', 'oak']) else 128
    size = np.array([image.shape[1], image.shape[0]], float)
    grid = size * min(1, resolution / max(size))
    leaves = []
    maximum_surface_error = 0.0
    for face in source[indices].reshape(-1, 3, source.shape[1]):
        pending = [face]
        while pending:
            triangle = pending.pop()
            deltas = triangle[[1, 2, 0], 6:8] - triangle[:, 6:8]
            lengths = np.sum((deltas * grid) ** 2, axis=1)
            edge = int(np.argmax(lengths))
            if lengths[edge] <= 2.25:
                surface_normal = np.cross(face[1, :3] - face[0, :3], face[2, :3] - face[0, :3])
                surface_norm = np.linalg.norm(surface_normal)
                if surface_norm > 1e-12:
                    error = np.max(np.abs((triangle[:, :3] - face[0, :3]) @ surface_normal)) / surface_norm
                    maximum_surface_error = max(maximum_surface_error, float(error))
                leaves.append(triangle)
                continue
            first, second, third = edge, (edge + 1) % 3, (edge + 2) % 3
            midpoint = (triangle[first] + triangle[second]) * 0.5
            pending.append(np.array([triangle[first], midpoint, triangle[third]]))
            pending.append(np.array([midpoint, triangle[second], triangle[third]]))
    triangles = np.asarray(leaves)
    mask = material.get('alphaMode') == 'MASK'
    factor = np.asarray(pbr.get('baseColorFactor', [1, 1, 1, 1]))
    if mask:
        midpoint_uv = triangles[:, :, 6:8].mean(axis=1)
        midpoint_alpha = sample_texture(image, midpoint_uv, sampler)[:, 3] * factor[3]
        triangles = triangles[midpoint_alpha >= material.get('alphaCutoff', 0.5)]
    vertices = triangles.reshape(-1, source.shape[1])
    sampled = sample_texture(image, vertices[:, 6:8], sampler)
    baked_colors = sampled * vertices[:, 8:12] * factor
    if mask:
        baked_colors[:, 3] = 1
    new_normals = vertices[:, 3:6]
    new_normals /= np.maximum(np.linalg.norm(new_normals, axis=1)[:, None], 1e-12)
    # Reuse vertices along subdivision edges. Attribute equality includes
    # normal and colour, so flat edges and artwork boundaries stay distinct.
    baked_colors = np.rint(baked_colors * 65535) / 65535
    packed = np.column_stack([vertices[:, :3], new_normals, baked_colors]).astype('<f4')
    unique, inverse = np.unique(packed, axis=0, return_inverse=True)
    primitive['attributes'] = {
        'POSITION': append_attribute(document, binary, unique[:, :3], 'VEC3'),
        'NORMAL': append_attribute(document, binary, unique[:, 3:6], 'VEC3'),
        'COLOR_0': append_attribute(document, binary, unique[:, 6:10], 'VEC4'),
    }
    binary.extend(b'\0' * (-len(binary) % 4))
    index_offset = len(binary)
    index_data = inverse.astype('<u4').tobytes()
    binary.extend(index_data)
    index_view = len(document['bufferViews'])
    document['bufferViews'].append({'buffer': 0, 'byteOffset': index_offset,
                                   'byteLength': len(index_data), 'target': 34963})
    primitive['indices'] = len(document['accessors'])
    document['accessors'].append({'bufferView': index_view, 'componentType': 5125,
                                 'count': len(inverse), 'type': 'SCALAR'})

    return {'material': material.get('name', ''), 'sourceVertices': len(positions),
            'outputVertices': len(unique), 'outputTriangles': len(triangles), 'textureGrid': resolution,
            'removedTransparentTriangles': len(leaves) - len(triangles),
            'maximumSurfaceErrorM': maximum_surface_error}


def compact_buffers(document, binary):
    document = copy.deepcopy(document)
    used = set()
    for mesh in document['meshes']:
        for primitive in mesh['primitives']:
            used.update(primitive['attributes'].values())
            if 'indices' in primitive:
                used.add(primitive['indices'])
            for target in primitive.get('targets', []):
                used.update(target.values())
    for animation in document.get('animations', []):
        for sampler in animation['samplers']:
            used.update([sampler['input'], sampler['output']])
    for skin in document.get('skins', []):
        if 'inverseBindMatrices' in skin:
            used.add(skin['inverseBindMatrices'])
    old_accessors = document['accessors']
    mapping = {old: new for new, old in enumerate(sorted(used))}
    document['accessors'] = [copy.deepcopy(old_accessors[old]) for old in sorted(used)]
    for mesh in document['meshes']:
        for primitive in mesh['primitives']:
            primitive['attributes'] = {key: mapping[value] for key, value in primitive['attributes'].items()}
            if 'indices' in primitive:
                primitive['indices'] = mapping[primitive['indices']]
            for target in primitive.get('targets', []):
                target.update({key: mapping[value] for key, value in target.items()})
    for animation in document.get('animations', []):
        for sampler in animation['samplers']:
            sampler['input'] = mapping[sampler['input']]
            sampler['output'] = mapping[sampler['output']]
    for skin in document.get('skins', []):
        if 'inverseBindMatrices' in skin:
            skin['inverseBindMatrices'] = mapping[skin['inverseBindMatrices']]
    # All source texture artwork is represented in the coloured geometry.
    # Retain source PNGs in the reproducible input kit, while the game gets a
    # compact GLB without unused texture decodes or orphaned mesh data.
    for key in ['images', 'textures', 'samplers']:
        document.pop(key, None)
    used_views = sorted({accessor['bufferView'] for accessor in document['accessors']})
    view_map = {old: new for new, old in enumerate(used_views)}
    views = []
    packed = bytearray()
    for index in used_views:
        view = copy.deepcopy(document['bufferViews'][index])
        offset = view.get('byteOffset', 0)
        data = binary[offset:offset + view['byteLength']]
        packed.extend(b'\0' * (-len(packed) % 4))
        view['byteOffset'] = len(packed)
        view['buffer'] = 0
        packed.extend(data)
        views.append(view)
    document['bufferViews'] = views
    for accessor in document['accessors']:
        accessor['bufferView'] = view_map[accessor['bufferView']]
    document['buffers'][0]['byteLength'] = len(packed)
    return document, packed, mapping


def convert(source):
    original, original_binary = read_glb(source)
    document = copy.deepcopy(original)
    original_geometry = scene_geometry(original, original_binary)
    center_x = original_geometry['center'][0]
    center_z = original_geometry['center'][2]
    # Keep the locomotive's published conversion identical to v0.1.4. Its
    # binary mesh coordinates round the intended -0.17 centre slightly.
    if document['nodes'][document['scenes'][document.get('scene', 0)]['nodes'][0]].get('name') == 'No. 17 - locomotive':
        center_x, center_z = -0.17, 0.0
    scene = document['scenes'][document.get('scene', 0)]
    orientation = {'name': 'Groundwork orientation',
                   'matrix': [0, 0, 1, 0, 0, 1, 0, 0, -1, 0, 0, 0,
                              center_z, 0, -center_x, 1],
                   'children': list(scene['nodes'])}
    scene['nodes'] = [len(document['nodes'])]
    document['nodes'].append(orientation)

    binary = bytearray(original_binary[:original['buffers'][0]['byteLength']])
    texture_bakes = []
    factors = [material.get('pbrMetallicRoughness', {}).get('baseColorFactor', [1, 1, 1, 1])
               for material in original.get('materials', [])]
    for mesh in document['meshes']:
        for primitive in mesh['primitives']:
            material = original['materials'][primitive['material']]
            if 'baseColorTexture' in material.get('pbrMetallicRoughness', {}):
                texture_bakes.append(bake_textured_primitive(
                    original, original_binary, document, binary, primitive))
                continue
            count = document['accessors'][primitive['attributes']['POSITION']]['count']
            factor = np.array(factors[primitive['material']], dtype=np.float64)
            if 'COLOR_0' in primitive['attributes']:
                colors = read_accessor(original, original_binary, primitive['attributes']['COLOR_0'])
                if colors.shape[1] == 3:
                    colors = np.column_stack([colors, np.ones(count)])
                colors *= factor
            else:
                colors = np.tile(factor, (count, 1))
            primitive['attributes']['COLOR_0'] = append_attribute(document, binary, colors, 'VEC4')
            for attribute in list(primitive['attributes']):
                if attribute.startswith('TEXCOORD_'):
                    del primitive['attributes'][attribute]
    for material in document.get('materials', []):
        material.setdefault('pbrMetallicRoughness', {})['baseColorFactor'] = [1, 1, 1, 1]
        material['pbrMetallicRoughness'].pop('baseColorTexture', None)
    document['buffers'][0]['byteLength'] = len(binary)
    validate_conversion(original, original_binary, document, binary)
    compacted, compact_binary, accessor_map = compact_buffers(document, binary)
    for before, after in accessor_map.items():
        assert np.array_equal(read_accessor(document, binary, before),
                              read_accessor(compacted, compact_binary, after))
    result = write_glb(compacted, compact_binary)
    converted, converted_binary = read_glb(result)
    geometry = scene_geometry(converted, converted_binary)
    return result, {
        'sourceSha256': hashlib.sha256(source).hexdigest(),
        'outputSha256': hashlib.sha256(result).hexdigest(),
        'outputBytes': len(result),
        'vertexColorFormat': 'normalized unsigned short RGBA',
        'sourceGeometry': original_geometry,
        'nativeGeometry': geometry,
        'sourceToNativeMatrix': orientation['matrix'],
        'materials': len(document['materials']),
        'textureBakes': texture_bakes,
        'nativeOpacityLimit': [material.get('name', '') for material in original['materials']
                               if material.get('alphaMode') == 'BLEND'],
        'primitives': sum(len(mesh['primitives']) for mesh in document['meshes']),
        'animationClips': [animation.get('name', '') for animation in document.get('animations', [])],
        'railTopY': 0,
        'railGaugeM': 1.435,
    }


def validate_conversion(original, original_binary, converted, converted_binary):
    # Every existing accessor, texture byte, source node and animation remains
    # identical. Base tint moves from the material uniform into vertex colour.
    assert converted['nodes'][:-1] == original['nodes']
    assert converted.get('animations') == original.get('animations')
    assert converted.get('images') == original.get('images')
    assert converted.get('textures') == original.get('textures')
    assert converted['accessors'][:len(original['accessors'])] == original['accessors']
    original_length = original['buffers'][0]['byteLength']
    assert converted_binary[:original_length] == original_binary[:original_length]
    for before, after in zip(original['materials'], converted['materials']):
        expected = copy.deepcopy(before)
        expected.setdefault('pbrMetallicRoughness', {})['baseColorFactor'] = [1, 1, 1, 1]
        expected['pbrMetallicRoughness'].pop('baseColorTexture', None)
        assert after == expected
    for original_mesh, mesh in zip(original['meshes'], converted['meshes']):
        for before, after in zip(original_mesh['primitives'], mesh['primitives']):
            if 'baseColorTexture' in original['materials'][before['material']].get('pbrMetallicRoughness', {}):
                assert set(after['attributes']) == {'POSITION', 'NORMAL', 'COLOR_0'}
                count = converted['accessors'][after['attributes']['POSITION']]['count']
                assert converted['accessors'][after['indices']]['count'] % 3 == 0
                assert len(read_accessor(converted, converted_binary, after['attributes']['COLOR_0'])) == count
                continue
            assert {key: value for key, value in before['attributes'].items() if key != 'COLOR_0'} == {
                key: value for key, value in after['attributes'].items() if key != 'COLOR_0'}
            factor = np.array(original['materials'][before['material']].get(
                'pbrMetallicRoughness', {}).get('baseColorFactor', [1, 1, 1, 1]))
            colors = read_accessor(converted, converted_binary, after['attributes']['COLOR_0'])
            if 'COLOR_0' in before['attributes']:
                expected = read_accessor(original, original_binary, before['attributes']['COLOR_0'])
                if expected.shape[1] == 3:
                    expected = np.column_stack([expected, np.ones(len(expected))])
                expected *= factor
            else:
                expected = np.tile(factor, (len(colors), 1))
            assert np.allclose(colors, expected, rtol=1e-6, atol=0.000008)
            assert colors.shape[0] == converted['accessors'][after['attributes']['POSITION']]['count']
            # Standard PBR multiplies material tint, vertex tint and texture.
            # This identity preserves the source diffuse result exactly.
            assert np.allclose(colors * after_material_factor(converted, after), expected, rtol=1e-6, atol=0.000008)


def after_material_factor(document, primitive):
    return np.array(document['materials'][primitive['material']]['pbrMetallicRoughness']['baseColorFactor'])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('models', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report = {}
    for source_name, output_name in ASSETS.items():
        result, metadata = convert((args.models / source_name).read_bytes())
        (args.output / output_name).write_bytes(result)
        report[output_name] = metadata
        geometry = metadata['nativeGeometry']
        print(output_name, 'native bounds', geometry['minimum'], geometry['maximum'],
              'vertex-color primitives', metadata['primitives'])
    assert sum(item['outputBytes'] for item in report.values()) < 30 * 1024 * 1024
    (args.output / 'asset_metadata.json').write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    main()

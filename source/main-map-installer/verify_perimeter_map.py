"""Verify the reconstructed map's placement, rail bindings and preserved stock data."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from zipfile import ZipFile

from build_map_delta import STOCK_SHA256, VARIANTS


CAR_LABELS = ('Quarry No. 17', 'Coal tender', 'F-20 equipment flatbed', 'Ore hopper', 'Caboose')


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def ground_height(terrain, dimensions, x, z):
    step = dimensions['cellSizeM']
    p = (x - dimensions['originX']) / step
    q = (z - dimensions['originZ']) / step
    i, j = math.floor(p), math.floor(q)
    width = dimensions['pointsX']
    height = dimensions['pointsZ']
    assert 0 <= i < width - 1 and 0 <= j < height - 1, (x, z)

    def cell(x_index, z_index):
        return struct.unpack_from('<f', terrain, 4 * (z_index * width + x_index))[0]

    u, v = p - i, q - j
    return ((1 - u) * (1 - v) * cell(i, j) + u * (1 - v) * cell(i + 1, j)
            + (1 - u) * v * cell(i, j + 1) + u * v * cell(i + 1, j + 1))


def verify_fill(stock, graded, expected, entries):
    base_name, runtime_name = entries['baseHeight'], entries['runtimeHeight']
    old_runtime, new_runtime = stock.read(runtime_name), graded.read(runtime_name)
    old_base, new_base = stock.read(base_name), graded.read(base_name)
    assert len(old_runtime) == len(new_runtime) == len(old_base) == len(new_base)
    assert new_runtime == expected
    protected = stock.read(entries['protectedMask'])
    base_surface = stock.read(entries['baseSurface'])
    runtime_surface = stock.read(entries['runtimeSurface'])
    water = stock.read(entries['waterDepth'])
    raised = 0
    for cell, off in enumerate(range(0, len(old_runtime), 4)):
        old_value = old_runtime[off:off + 4]
        new_value = new_runtime[off:off + 4]
        base_value = old_base[off:off + 4]
        if old_value != new_value:
            before, = struct.unpack('<f', old_value)
            after, = struct.unpack('<f', new_value)
            water_depth, = struct.unpack_from('<f', water, off)
            assert math.isfinite(after) and after > before, cell
            assert not protected[cell] and water_depth <= 0.001, cell
            assert runtime_surface[cell] != 3 and base_surface[cell] != 3, cell
            base_height, = struct.unpack('<f', base_value)
            base_value = struct.pack('<f', base_height + (after - before))
            raised += 1
        assert new_base[off:off + 4] == base_value, cell
    assert raised > 0
    print(f'PASS {raised} raised dry cells with identical offsets in base and runtime height; '
          'all protected, paved and wet cells preserved')
    return new_runtime


def verify(stock, derived, stage, route_folder, runtime_height, asset_roles):
    variant = 'graded' if runtime_height else 'perimeter'
    data = stage / 'source' / route_folder
    route = read_json(data / 'route.json')
    poses = read_json(data / 'perimeter_poses.json')['carSpawns']
    tips = read_json(data / 'track_tiles.json') + read_json(data / 'bridge_tiles.json')
    roles = read_json(stage / asset_roles)
    assert len(roles) == len(tips)
    files = {role['ordinal']: role['assetFile'] for role in roles}
    assert len(files) == len(tips)
    for tile in tips:
        assert files[tile['markerOrdinal']] == tile['file']
        with (stage / tile['file']).open('rb') as model:
            assert model.read(4) == b'glTF'
    expected_placements = {
        label: (32 + index, pose['xyz'], pose['heading'])
        for index, (label, pose) in enumerate(zip(CAR_LABELS, poses, strict=True))
    }
    expected_placements.update({
        tile['name']: (tile['markerOrdinal'], tile['position'], 0.0)
        for tile in tips
    })

    with ZipFile(stock) as old, ZipFile(derived) as railway:
        before = old.namelist()
        assert railway.namelist() == before
        assert railway.testzip() is None
        manifest = json.loads(railway.read('manifest.json'))
        unchanged = set(before) - {'manifest.json', 'project.json'}
        if runtime_height:
            unchanged -= {manifest['entries']['baseHeight'], manifest['entries']['runtimeHeight']}
        for name in before:
            if name in unchanged:
                assert railway.read(name) == old.read(name), name
        identity = VARIANTS[variant].identity
        assert all(manifest[key] == value for key, value in identity.items())
        assert manifest['contentHash'] == sha256(b''.join(railway.read(n) for n in before[1:])).hexdigest()
        original = json.loads(old.read('project.json'))
        result = json.loads(railway.read('project.json'))
        assert all(original[key] == result[key] for key in original if key not in {*identity, 'entities'})
        left = {row['id']: row for row in original['entities']}
        right = {row['id']: row for row in result['entities']}
        assert manifest['counts']['entities'] == len(right) == len(result['entities'])
        assert set(left) - set(right) == {obj['id'] for obj in route['vegetation_clearance']}
        assert all(left[key] == right[key] for key in left.keys() & right.keys())
        introduced = [row for key, row in right.items() if key not in left]
        assert len(introduced) == len(expected_placements)
        assert set(row['label'] for row in introduced) == set(expected_placements)
        terrain = (verify_fill(old, railway, runtime_height.read_bytes(), manifest['entries']) if runtime_height
                   else old.read(manifest['entries']['runtimeHeight']))
        dimensions = manifest['dimensions']
        max_error = 0.0
        for row in introduced:
            label = row['label']
            ordinal, xyz, heading = expected_placements[label]
            x, y_offset, z = row['position']
            restored_y = y_offset + ground_height(terrain, dimensions, x, z)
            max_error = max(max_error, abs(x - xyz[0]), abs(restored_y - xyz[1]), abs(z - xyz[2]))
            assert row['heading'] == row['rotation'][1] == heading, label
            scale_bits, = struct.unpack('<I', struct.pack('<f', row['scale']))
            assert scale_bits == 0x3f804000 + ordinal * 0x1000, label
        assert max_error < 1e-5, max_error
    assert sha256(stock.read_bytes()).hexdigest() == STOCK_SHA256
    print(f'PASS exact stock archive and untouched members, {len(introduced)} surveyed placements, '
          f'{len(left)-len(right.keys() & left.keys())} corridor removals, max XYZ error {max_error:.3g} m')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stock', type=Path)
    parser.add_argument('stage', type=Path)
    parser.add_argument('helper', type=Path, help='Locally compiled native installer')
    parser.add_argument('--runtime-height', type=Path, help='Expected height grid for the graded perimeter')
    parser.add_argument('--route-folder', default='main-perimeter')
    parser.add_argument('--asset-roles', default='perimeter_asset_roles.json')
    opts = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='rail overlay ') as folder:
        maps = Path(folder)
        stock = maps / 'main-map.groundwork-simulator-map'
        shutil.copyfile(opts.stock, stock)
        variant = 'graded' if opts.runtime_height else 'perimeter'
        output = maps / VARIANTS[variant].destination
        delta = 'Main_Graded_Perimeter_Railway_Map_Delta.json' if opts.runtime_height else 'Main_Perimeter_Railway_Map_Delta.json'
        subprocess.run([str(opts.helper.resolve()), '-assets-maps', str(maps),
                        '-delta', str(opts.stage / delta)],
                       check=True)
        verify(stock, output, opts.stage, opts.route_folder, opts.runtime_height, opts.asset_roles)


if __name__ == '__main__':
    main()

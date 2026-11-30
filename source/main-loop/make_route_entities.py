"""Convert surveyed absolute heights into native authored prop offsets."""

import argparse
import json
import math
from pathlib import Path
import struct
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile

from build_map_delta import MAIN_ID


NAMES = ('Quarry No. 17', 'Coal tender', 'F-20 equipment flatbed', 'Ore hopper', 'Caboose')
STOCK_ALIAS = 'megacity-vehicles-train-01'


def model_marker(index):
    return struct.unpack('<f', struct.pack('<I', 0x3f804000 + 0x1000 * index))[0]


def sample(heights, dimensions, x, z):
    column = (x - dimensions['originX']) / dimensions['cellSizeM']
    row = (z - dimensions['originZ']) / dimensions['cellSizeM']
    width, height = dimensions['pointsX'], dimensions['pointsZ']
    assert 0 <= column < width - 1 and 0 <= row < height - 1
    left, top = int(column), int(row)
    fraction_x, fraction_z = column - left, row - top
    nw, ne = struct.unpack_from('<2f', heights, 4 * (top * width + left))
    sw, se = struct.unpack_from('<2f', heights, 4 * ((top + 1) * width + left))
    return (nw + (ne - nw) * fraction_x) * (1 - fraction_z) + (sw + (se - sw) * fraction_x) * fraction_z


def build(map_path, route, poses):
    with ZipFile(map_path) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        assert manifest['id'] == MAIN_ID
        dim = manifest['dimensions']
        terrain = archive.read(manifest['entries']['runtimeHeight'])
        assert len(terrain) == 4 * dim['pointsX'] * dim['pointsZ']

    def prop(name, position, heading, pitch, marker):
        x, y, z = position
        height_offset = y - sample(terrain, dim, x, z)
        return {
            'id': 'entity-' + str(uuid5(NAMESPACE_URL, 'setaname:groundwork:main-railway:' + name)),
            'label': name,
            'assetId': STOCK_ALIAS,
            'tags': [],
            'position': [x, height_offset, z],
            'rotation': [pitch, heading, 0.0],
            'heading': heading,
            'scale': marker,
        }

    train = []
    for index, (name, car) in enumerate(zip(NAMES, poses['carSpawns'], strict=True)):
        qx, qy, qz, qw = car['rotation']
        forward_y = 2.0 * (qy * qz - qw * qx)
        assert model_marker(index + 8) == car['scale']
        train.append(prop(name, car['xyz'], car['heading'], -math.asin(forward_y), car['scale']))
    x, z = route['center']
    static = [prop(name, [x, 0.0, z], 0.0, 0.0, model_marker(index))
              for name, index in [('Quarry railway loop', 6), ('Quarry railway bridges', 7)]]
    return {
        'entities': train + static,
        'remove_entity_ids': [item['id'] for item in route['vegetation_clearance']],
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main_map', type=Path)
    parser.add_argument('route', type=Path)
    parser.add_argument('poses', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    edits = build(args.main_map, json.loads(args.route.read_text()), json.loads(args.poses.read_text()))
    args.output.write_text(json.dumps(edits, indent=2) + '\n')

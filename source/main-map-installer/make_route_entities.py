"""Convert surveyed absolute coordinates into native authored prop offsets."""

import argparse
import json
import math
from pathlib import Path
import struct
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile

from build_map_delta import HEIGHT_SIZE, MAIN_ID, VARIANTS


NAMES = ('Quarry No. 17', 'Coal tender', 'F-20 equipment flatbed', 'Ore hopper', 'Caboose')
STOCK_ALIAS = 'megacity-vehicles-train-01'

# Marker 6–12 is the circle. Mountain used 13–31 for its train and
# current artwork, with additional range for its earlier developer assets.
# Perimeter reserves slots 32–36 for cars and the remainder for tiled scenery.
MARKERS = {
    'circle': (8, 6, {6}, 7, {7}),
    'mountain': (15, 13, {13, *range(20, 27), *range(35, 64)}, 14, {14, *range(27, 64)}),
    'perimeter': (32, 37, set(range(37, 64)), 64, set(range(64, 128))),
}
MARKERS['graded'] = MARKERS['perimeter']
MARKERS['stops'] = (32, 37, set(range(37, 64)), 64, set(range(64, 73)))


def model_marker(index):
    return struct.unpack('<f', struct.pack('<I', 0x3f804000 + 0x1000 * index))[0]


def sample(heights, dimensions, x, z):
    column = (x - dimensions['originX']) / dimensions['cellSizeM']
    row = (z - dimensions['originZ']) / dimensions['cellSizeM']
    width, height = dimensions['pointsX'], dimensions['pointsZ']
    if not (0 <= column < width - 1 and 0 <= row < height - 1):
        raise ValueError(f'Authored asset at ({x}, {z}) is outside the map')
    left, top = int(column), int(row)
    fraction_x, fraction_z = column - left, row - top
    nw, ne = struct.unpack_from('<2f', heights, 4 * (top * width + left))
    sw, se = struct.unpack_from('<2f', heights, 4 * ((top + 1) * width + left))
    return (nw + (ne - nw) * fraction_x) * (1 - fraction_z) + (sw + (se - sw) * fraction_x) * fraction_z


def tile_array(path):
    if path is None:
        return []
    rows = json.loads(path.read_text())
    if not isinstance(rows, list) or not rows:
        raise ValueError(f'Expected a nonempty list of static asset anchors in {path}')
    return rows


def anchor_entity(item, allowed):
    ordinal = item['markerOrdinal']
    if type(ordinal) is not int or ordinal not in allowed:
        raise ValueError(f'Unexpected static asset marker {ordinal!r}')
    pos = item['position']
    if not isinstance(pos, list) or len(pos) != 3 or not all(math.isfinite(axis) for axis in pos):
        raise ValueError(f'Expected three world coordinates for marker {ordinal}')
    name = item.get('name', f'Quarry railway asset {ordinal}')
    return name, pos, ordinal


def build(map_path, route, poses, variant='perimeter', track_tiles=(), bridge_tiles=(), bridge_anchor=None,
          runtime_height=None, extra_props=()):
    with ZipFile(map_path) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        assert manifest['id'] == MAIN_ID
        dim = manifest['dimensions']
        terrain = archive.read(manifest['entries']['runtimeHeight'])
        assert len(terrain) == 4 * dim['pointsX'] * dim['pointsZ']
    if (variant in ('graded', 'stops')) != (runtime_height is not None):
        raise ValueError('A revised runtime height raster is required for the graded and loading-stop routes')
    if extra_props and variant != 'stops':
        raise ValueError('Loading stop props are supported only in the loading-stop map')
    if runtime_height is not None:
        terrain = runtime_height.read_bytes()
        if len(terrain) != HEIGHT_SIZE:
            raise ValueError('The revised height raster does not match the stock sample grid')

    def prop(name, position, heading, pitch, marker, roll=0.0):
        x, y, z = position
        height_offset = y - sample(terrain, dim, x, z)
        # The circle map retains its previously distributed authored IDs.
        legacy_variant = 'perimeter' if variant == 'graded' else variant
        id_prefix = 'main-railway' if variant == 'circle' else VARIANTS[legacy_variant].slug
        return {
            'id': 'entity-' + str(uuid5(NAMESPACE_URL, f'setaname:groundwork:{id_prefix}:{name}')),
            'label': name,
            'assetId': STOCK_ALIAS,
            'tags': [],
            'position': [x, height_offset, z],
            'rotation': [pitch, heading, roll],
            'heading': heading,
            'scale': marker,
        }

    first_train, first_track, tracks_allowed, first_bridge, bridges_allowed = MARKERS[variant]
    train = []
    for index, (name, car) in enumerate(zip(NAMES, poses['carSpawns'], strict=True)):
        qx, qy, qz, qw = car['rotation']
        forward_y = 2.0 * (qy * qz - qw * qx)
        assert model_marker(index + first_train) == car['scale'], (name, car['scale'])
        marker = model_marker(80 + index) if variant == 'stops' else car['scale']
        train.append(prop(name, car['xyz'], car['heading'], -math.asin(forward_y), marker))

    if bridge_anchor is not None and bridge_tiles:
        raise ValueError('Supply either bridge tile metadata or a single bridge anchor')
    tracks = [anchor_entity(tile, tracks_allowed) for tile in track_tiles]
    bridges = [anchor_entity(tile, bridges_allowed) for tile in bridge_tiles]
    if not tracks:
        x, z = route['center']
        tracks = [("Quarry railway loop", [x, 0.0, z], first_track)]
    if not bridges and route['bridges']:
        if bridge_anchor is None:
            x, z = route['center']
            bridge_anchor = [x, 0.0, z]
        bridges = [("Quarry railway bridges", bridge_anchor, first_bridge)]
    ordinals = [ordinal for _, _, ordinal in tracks + bridges]
    if len(set(ordinals)) != len(ordinals) or first_track not in ordinals or (bridges and first_bridge not in ordinals):
        raise ValueError('Duplicate marker or missing primary track or bridge marker')
    static = [prop(name, position, 0.0, 0.0, model_marker(ordinal))
              for name, position, ordinal in tracks + bridges]
    new_props = []
    if variant == 'stops':
        permitted = set(range(73, 80)) | set(range(85, 128))
        seen = set()
        for item in extra_props:
            name, pos, ordinal = anchor_entity(item, permitted)
            if ordinal in seen:
                raise ValueError(f'Duplicate loading-stop prop marker {ordinal}')
            seen.add(ordinal)
            pitch, heading, roll = item.get('rotation', [0.0, 0.0, 0.0])
            if not all(math.isfinite(value) for value in (pitch, heading, roll)):
                raise ValueError(f'Invalid rotation on {name}')
            new_props.append(prop(name, pos, heading, pitch, model_marker(ordinal), roll))
        if not {73, 74} <= seen:
            raise ValueError('Both loading stops require authored markers')
    result = train + static + new_props
    if len({entity['id'] for entity in result}) != len(result):
        raise ValueError('Duplicate authored prop labels')
    return {
        'route_variant': variant,
        'entities': result,
        'remove_entity_ids': [item['id'] for item in route['vegetation_clearance']],
    }


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main_map', type=Path)
    parser.add_argument('route', type=Path)
    parser.add_argument('poses', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--route-variant', choices=VARIANTS, default='perimeter')
    parser.add_argument('--track-tiles', type=Path)
    parser.add_argument('--bridge-tiles', type=Path)
    parser.add_argument('--bridge-anchor', type=float, nargs=3, metavar=('X', 'Y', 'Z'))
    parser.add_argument('--runtime-height', type=Path)
    parser.add_argument('--extra-props', type=Path)
    args = parser.parse_args()
    edits = build(args.main_map, json.loads(args.route.read_text()), json.loads(args.poses.read_text()),
                  args.route_variant, tile_array(args.track_tiles), tile_array(args.bridge_tiles),
                  args.bridge_anchor, args.runtime_height, tile_array(args.extra_props))
    args.output.write_text(json.dumps(edits, indent=2) + '\n')

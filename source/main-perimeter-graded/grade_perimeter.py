"""Build native subgrade on the stock map's dry Perimeter Railway sections."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from scipy.ndimage import distance_transform_edt, map_coordinates
from scipy.spatial import cKDTree


ROOT = Path(__file__).resolve().parents[2]
STOCK = ROOT / 'loop-work/inputs/main-map.groundwork-simulator-map'
ROUTE = ROOT / 'perimeter-work/survey/main_loop_route.json'
SUBGRADE = .62
CREST_HALF_WIDTH = 2.
SHOULDERS = np.array([2.1, 4., 6., 10., 14.])
BRIDGE_GUARD = 1.55
BRIDGE_TRANSITION = 6.
INTERPOLATION_GUARD = 1.45


def sample(array, xz, origin, order=1):
    return map_coordinates(array, np.asarray(xz - origin).T[::-1], order=order, mode='nearest')


def point_in_polygon(xz, vertices):
    a = np.asarray(vertices)
    b = np.roll(a, 1, axis=0)
    x, z = xz.T
    edges = ((z[:, None] > a[:, 1]) != (z[:, None] > b[:, 1]))
    edges &= x[:, None] < (
        a[:, 0] + (b[:, 0] - a[:, 0]) * (z[:, None] - a[:, 1]) / (b[:, 1] - a[:, 1] + 1e-12))
    return np.sum(edges, axis=1) % 2 == 1


def toe_profile(rail_y, flank, stations, side, route):
    widths = SHOULDERS[:, None]
    need_width = 1.255 + 1.5 * np.maximum(0., rail_y[None] - .296 - flank)
    error = widths - need_width
    good = error >= 0
    upper = np.where(good.any(axis=0), good.argmax(axis=0), len(SHOULDERS) - 1)
    lower = np.maximum(0, upper - 1)
    i = np.arange(len(rail_y))
    ratio = np.clip(-error[lower, i] / np.maximum(1e-8, error[upper, i] - error[lower, i]), 0., 1.)
    ratio[error[upper, i] < 0] = 1.
    bank_width = SHOULDERS[lower] + ratio * (SHOULDERS[upper] - SHOULDERS[lower])
    for cap in route.get('bank_width_limits', []):
        if cap['side'] == side:
            outside = np.maximum.reduce([
                cap['start_m'] - stations, stations - cap['end_m'], np.zeros(len(stations))
            ])
            blend = np.clip(outside / 2., 0., 1.)
            bank_width = np.minimum(bank_width, bank_width * blend + cap['width_m'] * (1. - blend))
    return bank_width


def nearest_track(query, xz, stations, period):
    tree = cKDTree(xz)
    draws = tree.query(query)
    near = draws[0] <= SHOULDERS[-1] + .3
    subquery = query[near]
    segment_index = (draws[1][near, None] + np.array([-2, -1, 0, 1])) % len(xz)
    segment_next = (segment_index + 1) % len(xz)
    a = xz[segment_index]
    step = xz[segment_next] - a
    squared_length = (step * step).sum(axis=2)
    fraction = np.clip(((subquery[:, None] - a) * step).sum(axis=2) / squared_length, 0, 1)
    through = a + fraction[:, :, None] * step
    gap = subquery[:, None] - through
    best = (gap * gap).sum(axis=2).argmin(axis=1)
    i = np.arange(len(best))
    cross = gap[i, best]
    local = step[i, best]
    local /= np.linalg.norm(local, axis=1)[:, None]
    lateral = (cross * np.c_[-local[:, 1], local[:, 0]]).sum(axis=1)
    first, ratio = segment_index[i, best], fraction[i, best]
    planar_length = np.diff(np.r_[stations, period])
    station = stations[first] + ratio * planar_length[first]
    return near, first, ratio, station, lateral, subquery


def bridge_distance(station, bridges, period):
    distance = np.full(len(station), np.inf)
    for bridge in bridges:
        start, end = bridge['start_m'], bridge['end_m']
        active = (station >= start) & (station <= end)
        distance[active] = 0.
        for edge in (start, end):
            to_edge = abs(station - edge)
            distance = np.minimum(distance, np.minimum(to_edge, period - to_edge))
    return distance


def asset_exclusions(xz, project, route):
    removed = {row['id'] for row in route['vegetation_clearance']}
    plant = ('new-tree-', 'stylized-tree-', 'swiggly-', 'forest-stick-', 'cartoon-plant-', 'stone-small-', 'rock-plus-small-')
    avoid = np.zeros(len(xz), dtype=bool)
    for obstacle in project['entities'] + project['spawns']:
        asset = obstacle.get('assetId', '')
        if obstacle['id'] in removed or asset.startswith(plant):
            continue
        x, _, z = obstacle['position']
        radius = 1.05 if asset.startswith('fence-') else min(9., 2.25 + 1.4 * obstacle.get('scale', 1))
        avoid |= np.sum((xz - [x, z]) ** 2, axis=1) < radius ** 2
    for zone in project['zones']:
        if zone['shape'] == 'polygon':
            avoid |= point_in_polygon(xz, zone['points'])
        elif zone['shape'] == 'circle':
            avoid |= np.sum((xz - zone['center']) ** 2, axis=1) < (zone['radiusM'] + 1.) ** 2
    return avoid


def signed_characteristics(route, grid, source, origin):
    points = np.asarray(route['points'])
    xz, head = points[:, [0, 2]], points[:, 1]
    stations = np.asarray(route['stations_m'])
    period = route['length_m']
    near, start, fraction, station, side, selected_xz = nearest_track(grid, xz, stations, period)
    next_ = (start + 1) % len(xz)
    centre = xz[start] + fraction[:, None] * (xz[next_] - xz[start])
    forward = xz[next_] - xz[start]
    forward /= np.linalg.norm(forward, axis=1)[:, None]
    left = np.c_[-forward[:, 1], forward[:, 0]]
    normal = np.where(side[:, None] >= 0, left, -left)
    rail = head[start] + fraction * (head[next_] - head[start])
    limits = []
    for label in ('left', 'right'):
        values = np.array([
            route[f'{label}_ground_y' + ('' if offset == 2.1 else f'_{offset:g}')]
            for offset in SHOULDERS
        ])
        limits.append(toe_profile(head, values, stations, label, route))
    side_limit = np.where(side >= 0,
                          limits[0][start] + fraction * (limits[0][next_] - limits[0][start]),
                          limits[1][start] + fraction * (limits[1][next_] - limits[1][start]))
    toe_level = sample(source, centre + side_limit[:, None] * normal, origin)
    return near, station, abs(side), selected_xz, rail, side_limit, toe_level


def terrain_fill(source, prohibited, grid, origin, project, route):
    near, station, lateral, query, rail, limit, toe = signed_characteristics(route, grid, source, origin)
    natural = source.ravel()[near].astype(float)
    crest_width = np.minimum(CREST_HALF_WIDTH, .82 * limit)
    shoulder = np.clip((lateral - crest_width) / (limit - crest_width), 0., 1.)
    crest = rail - SUBGRADE
    target = crest + shoulder * (toe - crest)
    # The outer feather softens the toe at one-metre raster resolution, while
    # leaving the central support and most of the grade slope fully compact.
    edge_weight = np.clip((limit - lateral) / .9, 0., 1.)
    along = bridge_distance(station, route['bridges'], route['length_m'])
    opening_weight = np.clip((along - BRIDGE_GUARD) / BRIDGE_TRANSITION, 0., 1.)
    opening_weight *= opening_weight * (3 - 2 * opening_weight)
    available = ~prohibited.ravel()[near] & ~asset_exclusions(query, project, route)
    lift = np.maximum(target - natural, 0.) * edge_weight * opening_weight
    lift = np.where(available & (lift >= .01), lift, 0.).astype('<f4')
    result = source.copy()
    result.ravel()[near] += lift
    return result, station, lateral, along, near


def write_graded_route(route, output, runtime, origin, runtime_hash):
    data = dict(route)
    points = np.asarray(route['points'])
    xz = points[:, [0, 2]]
    forward = np.roll(xz, -1, axis=0) - np.roll(xz, 1, axis=0)
    forward /= np.linalg.norm(forward, axis=1)[:, None]
    left = np.c_[-forward[:, 1], forward[:, 0]]
    data['ground_y'] = sample(runtime, xz, origin).tolist()
    for label, direction in (('left', left), ('right', -left)):
        for width in SHOULDERS:
            key = f'{label}_ground_y' + ('' if width == 2.1 else f'_{width:g}')
            data[key] = sample(runtime, xz + width * direction, origin).tolist()
    data['graded_runtime_height_sha256'] = runtime_hash
    data['native_subgrade_below_rail_m'] = SUBGRADE
    data['native_subgrade_half_width_m'] = CREST_HALF_WIDTH
    data['native_bridge_grade_guard_m'] = BRIDGE_GUARD
    bridge = bridge_distance(np.asarray(route['stations_m']), route['bridges'], route['length_m'])
    fill = points[:, 1] - np.asarray(data['ground_y'])
    data['max_dry_head_to_ground_m'] = float(fill[bridge > 0.].max())
    data['station'] = dict(route['station'])
    x, _, z = data['station']['boarding_point']
    board_y = float(sample(runtime, np.array([[x, z]]), origin)[0])
    data['station']['boarding_point'] = [x, board_y, z]
    data['station']['rail_height_above_boarding_m'] = data['station']['position'][1] - board_y
    output.write_text(json.dumps(data, separators=(',', ':')) + '\n')
    return data, bridge, fill


def build(stock, route_path, output):
    route = json.loads(route_path.read_text())
    with ZipFile(stock) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        project = json.loads(archive.read(manifest['entries']['project']))
        dims = manifest['dimensions']
        assert dims['cellSizeM'] == 1.
        shape = dims['pointsZ'], dims['pointsX']
        def raster(key, type_):
            return np.frombuffer(archive.read(manifest['entries'][key]), type_).reshape(shape)
        original = raster('runtimeHeight', '<f4')
        asphalt = (raster('runtimeSurface', 'u1') == 3) | (raster('baseSurface', 'u1') == 3)
        water = raster('waterDepth', '<f4') > .001
        protected = raster('protectedMask', 'u1') != 0
    assert manifest['id'] == route['source_map_id']
    source_hash = sha256(original.tobytes()).hexdigest()
    assert source_hash == route['source_height_sha256']
    locked = asphalt | water | protected
    prohibited = distance_transform_edt(~locked) <= INTERPOLATION_GUARD
    origin = np.array([dims['originX'], dims['originZ']])
    z, x = np.indices(shape)
    grid = np.c_[x.ravel(), z.ravel()] + origin
    runtime, gridstation, lateral, along, near = terrain_fill(original, prohibited, grid, origin, project, route)
    difference = runtime - original
    assert not np.any(difference < 0)
    assert not np.any(difference[prohibited])
    assert not np.any(difference.ravel()[near][along <= BRIDGE_GUARD])
    assert not np.any(difference.ravel()[~near])
    output.mkdir(parents=True, exist_ok=True)
    height_path = output / 'runtime-height.f32'
    height_bytes = runtime.astype('<f4', copy=False).tobytes()
    height_hash = sha256(height_bytes).hexdigest()
    height_path.write_bytes(height_bytes)
    updated, bridge, new_clearance = write_graded_route(
        route, output / 'native_graded_route.json', runtime, origin, height_hash)
    design_clearance = np.array(route['points'])[:, 1] - np.array(route['ground_y'])
    dry = bridge > BRIDGE_GUARD + BRIDGE_TRANSITION
    raised = difference > 0
    samples = int(np.sum(raised))
    report = {
        'map': manifest['name'],
        'route_length_m': route['length_3d_m'],
        'datum': 'Absolute game coordinates, 1 m grid, little-endian float32 [Z][X]',
        'raster_shape': shape,
        'source_runtime_sha256': source_hash,
        'result_runtime_sha256': height_hash,
        'modified_height_cells': samples,
        'modified_land_area_approx_m2': samples,
        'fill_volume_approx_m3': float(difference.sum(dtype=np.float64)),
        'maximum_fill_m': float(difference.max()),
        'minimum_dry_railhead_to_ground_m': float(new_clearance[bridge>0].min()),
        'max_dry_clearance_outside_bridge_transition_m': float(new_clearance[dry].max()),
        'stock_dry_clearance_p95_outside_bridge_transition_m': float(np.quantile(design_clearance[dry], .95)),
        'grounded_dry_clearance_p95_outside_bridge_transition_m': float(np.quantile(new_clearance[dry], .95)),
        'dry_rail_underfill_over_one_m_before': float(np.sum(dry & (design_clearance > 1.)) * route['sample_step_m']),
        'dry_rail_underfill_over_one_m_after': float(np.sum(dry & (new_clearance > 1.)) * route['sample_step_m']),
        'protected_water_cells_raised': int(np.count_nonzero(raised & water)),
        'protected_pavement_cells_raised': int(np.count_nonzero(raised & asphalt)),
        'protected_land_cells_raised': int(np.count_nonzero(raised & protected)),
        'bridge_cells_raised': int(np.count_nonzero(difference.ravel()[near][along == 0.])),
        'bridge_end_guard_m': BRIDGE_GUARD,
        'bridge_end_taper_m': BRIDGE_TRANSITION,
        'target_railhead_to_crest_m': SUBGRADE,
        'target_crest_half_width_m': CREST_HALF_WIDTH,
        'boarding': updated['station'],
    }
    text = json.dumps(report, indent=2) + '\n'
    (output / 'earthwork_report.json').write_text(text)
    print(text)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stock', type=Path, default=STOCK)
    parser.add_argument('--route', type=Path, default=ROUTE)
    parser.add_argument('--output', type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    build(args.stock, args.route, args.output)

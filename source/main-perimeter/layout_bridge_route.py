#!/usr/bin/env python3
"""Fit quarry bridges to surveyed valleys and stream crossings."""

from argparse import ArgumentParser
from array import array
from bisect import bisect_left, bisect_right
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
import struct
from zipfile import ZipFile

from build_bridge import GLB, Mesh
from place_bridges import RouteSection, fit_bridge, place, transform_span

BRIDGE_SCALE_FIRST = 0x3f804000
BRIDGE_SCALE_STEP = 0x1000
FIRST_BRIDGE_MARKER = 64
LAST_BRIDGE_MARKER = 127
MAX_TILE_LENGTH_M = 176
MAX_ASSET_RADIUS_M = 115


class Terrain:
    def __init__(self, filename, map_id):
        with ZipFile(filename) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            if manifest['id'] != map_id:
                raise ValueError('The terrain must belong to the surveyed map.')
            self.dimensions = manifest['dimensions']
            self.height = self.read_raster(archive, manifest['entries']['runtimeHeight'])
            self.water = self.read_raster(archive, manifest['entries']['waterDepth'])
            self.surface = archive.read(manifest['entries']['baseSurface'])
            if len(self.surface) != self.dimensions['pointCount']:
                raise ValueError('Wrong sample count in the terrain surface raster.')

    def read_raster(self, archive, name):
        raster = array('f')
        raster.frombytes(archive.read(name))
        if sys.byteorder != 'little':
            raster.byteswap()
        if len(raster) != self.dimensions['pointCount']:
            raise ValueError(f'Wrong sample count in {name}')
        return raster

    def sample(self, x, z, raster):
        d = self.dimensions
        at_x = (x - d['originX']) / d['cellSizeM']
        at_z = (z - d['originZ']) / d['cellSizeM']
        ix, iz = math.floor(at_x), math.floor(at_z)
        if not (0 <= ix < d['pointsX'] - 1 and 0 <= iz < d['pointsZ'] - 1):
            raise ValueError('Route is outside the measured terrain.')
        fx, fz = at_x - ix, at_z - iz
        idx = iz * d['pointsX'] + ix
        lower, upper = idx, idx + d['pointsX']
        a = raster[lower] * (1 - fx) + raster[lower + 1] * fx
        b = raster[upper] * (1 - fx) + raster[upper + 1] * fx
        return a * (1 - fz) + b * fz

    def is_paved(self, x, z):
        d = self.dimensions
        ix = round((x - d['originX']) / d['cellSizeM'])
        iz = round((z - d['originZ']) / d['cellSizeM'])
        return (0 <= ix < d['pointsX'] and 0 <= iz < d['pointsZ']
                and self.surface[iz * d['pointsX'] + ix] == 3)

    def support_is_on_pavement(self, bridge, station, half_length, half_width):
        # Include the masonry spread at both ends of each support. The
        # 0.3 m sample step is finer than the source terrain cell.
        steps_z = math.ceil(half_length * 2 / .30)
        steps_x = math.ceil(half_width * 2 / .30)
        for forward_step in range(steps_z + 1):
            forward = half_length * (2 * forward_step / steps_z - 1)
            point, (dx, dz), _ = bridge.frame(station + forward)
            for sideways_step in range(steps_x + 1):
                sideways = half_width * (2 * sideways_step / steps_x - 1)
                x = point[0] + dz * sideways
                z = point[2] - dx * sideways
                if self.is_paved(x, z):
                    return True
        return False

    def footprint_depth(self, bridge, station, half_length):
        depth = 0
        for forward in (-half_length, 0, half_length):
            point, (dx, dz), _ = bridge.frame(station + forward)
            for sideways in (-3.15, -1.6, 0, 1.6, 3.15):
                x = point[0] + dz * sideways
                z = point[2] - dx * sideways
                depth = max(depth, point[1] - self.sample(x, z, self.height))
        return depth

    def crossing_clearances(self, bridge):
        wet_clearance = []
        dry_depths = []
        asphalt_clearance = []
        steps = math.ceil(bridge.length / 0.32)
        for index in range(steps + 1):
            station = index * bridge.length / steps
            point, (dx, dz), _ = bridge.frame(station)
            for offset in (-3.1, -2.3, -1.4, -.7, 0, .7, 1.4, 2.3, 3.1):
                x = point[0] + dz * offset
                z = point[2] - dx * offset
                water = self.sample(x, z, self.water)
                head_to_ground = point[1] - self.sample(x, z, self.height)
                if water >= 0.15:
                    wet_clearance.append(head_to_ground - water)
                else:
                    dry_depths.append(head_to_ground)
                if self.is_paved(x, z):
                    asphalt_clearance.append(head_to_ground)
        wet_fraction = len(wet_clearance) / (len(wet_clearance) + len(dry_depths))
        return (min(wet_clearance, default=None), max(dry_depths, default=0),
                wet_fraction, min(asphalt_clearance, default=None))


def source_curve(route, start, end):
    points = route['points']
    period = route['length_m']
    step = route['sample_step_m']
    stations = route.get('stations_m', [index * step for index in range(len(points))])
    if len(stations) != len(points):
        raise ValueError('Each route point needs a paired station.')
    if not 0 <= start <= period or not 0 <= end <= period:
        raise ValueError('Crossing stations must be on the route.')
    if end < start:
        if not route.get('closed'):
            raise ValueError('An open route cannot wrap across its limits.')
        end += period
    if route.get('closed'):
        if stations[-1] < period - .001:
            points = [*points, points[0]]
            stations = [*stations, period]
        if end > period:
            points = [*points, *points[1:]]
            stations = [*stations, *(period + station for station in stations[1:])]

    def position(station):
        later = min(len(points) - 1, bisect_right(stations, station))
        earlier = max(0, later - 1)
        a, b = stations[earlier], stations[later]
        fraction = (station - a) / (b - a) if b > a else 0
        return [x + (y - x) * fraction for x, y in zip(points[earlier], points[later])]

    begin = bisect_right(stations, start + .045)
    finish = bisect_left(stations, end - .045)
    return [position(start), *points[begin:finish], position(end)]


def structure_type(span, headroom, tallest_dry, wet_share):
    """Limit low bridges to shallow side girders and avoid wood in channels."""
    if headroom is not None and (headroom < 2.9 or wet_share > .45):
        return 'pony'
    if span.length >= 13 and tallest_dry >= 4.5 and wet_share < .10:
        return 'trestle'
    return 'deck'


def ground_foundation(terrain, span, station, profile):
    # Include the footprint ends and the pier toe sides in the foundation depth.
    width = 0.95 if profile == 'trestle' else 1.15
    return max(1.5, terrain.footprint_depth(span, station, width))


def support_plan(span, bridge, route, pier_count, terrain=None, profile='deck'):
    period = route['length_m']
    start, end = bridge['start_m'], bridge['end_m']
    if end < start:
        end += period
    metres_per_station = span.length / (end - start)

    blocked = []
    for road in bridge.get('support_exclusions', []):
        for turn in (-period, 0, period):
            low = (road['start_m'] + turn - start) * metres_per_station
            high = (road['end_m'] + turn - start) * metres_per_station
            if road['end_m'] < road['start_m']:
                high += period * metres_per_station
            if low < span.length and high > 0:
                blocked.append((max(.8, low - .12), min(span.length - .8, high + .12)))
    intervals = []
    cursor = .8
    last = span.length - .8
    for low, high in sorted(blocked):
        if low > cursor:
            intervals.append((cursor, low))
        cursor = max(cursor, high)
    if cursor < last:
        intervals.append((cursor, last))

    stations = []
    minimum_spacing = 1.55 if profile == 'trestle' else 2.65
    for index in range(pier_count):
        ideal = span.length * (index + 1) / (pier_count + 1)
        candidates = []
        for lower, upper in intervals:
            if stations:
                lower = max(lower, stations[-1] + minimum_spacing)
            if lower <= upper:
                center = min(upper, max(lower, ideal))
                candidates.append(center)
                # If a buffered support still touches paved terrain, use
                # the closest surveyed-safe portion of the open interval.
                if terrain is not None and terrain.support_is_on_pavement(span, center, 1.25, 3.13):
                    candidates.pop()
                    for offset in (.3, -.3, .6, -.6, 1, -1, 1.4, -1.4):
                        position = center + offset
                        if lower <= position <= upper:
                            if not terrain.support_is_on_pavement(span, position, 1.25, 3.13):
                                candidates.append(position)
        if candidates:
            station = min(candidates, key=lambda point: abs(point - ideal))
            stations.append(station)
    return stations, blocked


def layout_for_route(route, terrain):
    layouts = []
    trestle_joints = set()
    for bridge in route['bridges']:
        for end in ('start', 'end'):
            if bridge.get(f'shared_{end}_support'):
                trestle_joints.add(bridge[f'{end}_m'])
    for bridge in route['bridges']:
        points = source_curve(route, bridge['start_m'], bridge['end_m'])
        if len(points) < 2:
            raise ValueError(f'Bridge {bridge["name"]} has no usable station interval.')
        if not (math.dist(points[0], bridge['start']) < .03 and
                math.dist(points[-1], bridge['end']) < .03):
            raise ValueError(f'Bridge {bridge["name"]} does not match the rail alignment.')
        span = RouteSection(points)
        headroom, tallest_dry, wet_share, asphalt = terrain.crossing_clearances(span)
        default_profile = ('road' if asphalt is not None or bridge.get('support_exclusions')
                           else structure_type(span, headroom, tallest_dry, wet_share))
        profile = bridge.get('profile', default_profile)
        if bridge.get('kind') == 'road' or asphalt is not None or bridge.get('min_head_to_tutorial_road'):
            profile = 'road'
        elif headroom is not None and headroom < .98:
            profile = 'road'
        elif bridge.get('kind') == 'water' and span.length >= 48 and profile != 'trestle':
            profile = 'lattice'
        elif headroom is not None and headroom < 1.55 and profile == 'deck':
            profile = 'pony'
        bay_length = {'pony': 18, 'road': 21, 'deck': 21, 'trestle': 5.25, 'lattice': 24}[profile]
        if profile == 'deck' and headroom is not None and headroom < 2.70:
            # Shallower girder bays leave useful room over the floodplain.
            bay_length = 16.5
        pier_count = max(0, math.ceil(span.length / bay_length) - 1)
        # Always bear the steel plate girders on a sensible pier for spans over
        # 16m, even at their oblique approaches. Short spans need only abutments.
        if profile == 'pony' and span.length > 16:
            pier_count = max(1, pier_count)
        pier_stations, exclusions = support_plan(span, bridge, route, pier_count, terrain, profile)
        pier_count = len(pier_stations)
        abutments = []
        trestle_bearings = []
        paved_footings = 0
        for index, (end, station, footing) in enumerate((('start', 0, -.27),
                                                        ('end', span.length, span.length + .27))):
            if bridge.get(f'shared_{end}_support'):
                abutments.append(None)
            else:
                abutments.append(max(0.9, terrain.footprint_depth(span, station, 1.6)))
                paved_footings += terrain.support_is_on_pavement(span, footing, 1.6, 3.13)
                if bridge[f'{end}_m'] in trestle_joints:
                    trestle_bearings.append(index)
        paved_footings += sum(terrain.support_is_on_pavement(span, station, 1.25, 3.13)
                              for station in pier_stations)
        pier_depths = [ground_foundation(terrain, span, station, profile) for station in pier_stations]
        foundation_depths = [*pier_depths, *(depth for depth in abutments if depth is not None)]
        layout = {
            'name': bridge['name'],
            'centerline': points,
            'profile': profile,
            'rail_to_bed': max(1.5, tallest_dry, bridge['max_deck_to_bed'], *foundation_depths),
            'abutment_depth': abutments,
            'trestle_bearings': trestle_bearings,
            'pier_count': pier_count,
            'pier_stations': pier_stations,
            'pier_depths': pier_depths,
            'minimum_rail_height_over_water_m': headroom,
            'crossing_wet_fraction': wet_share,
            'minimum_rail_height_over_pavement_m': asphalt,
            'minimum_rail_height_over_tutorial_road_m': bridge.get('min_head_to_tutorial_road'),
            'local_support_exclusions': exclusions,
            'footings_touching_pavement': paved_footings,
            'route_start_m': bridge['start_m'],
            'route_end_m': bridge['end_m'],
            'route_length_m': route['length_m'],
        }
        layouts.append(layout)
    return layouts

def verify_water(report, layout):
    headroom = layout['minimum_rail_height_over_water_m']
    report['measured_minimum_rail_height_over_water_m'] = headroom
    if headroom is not None:
        steel_clearance = headroom + report['lowest_superstructure_m']
        report['measured_minimum_superstructure_height_over_water_m'] = steel_clearance
        report['dry_superstructure_at_surveyed_water'] = steel_clearance >= 0
    pavement = layout.get('minimum_rail_height_over_pavement_m')
    if pavement is not None:
        report['minimum_superstructure_height_over_pavement_m'] = (
            pavement + report['lowest_superstructure_m'])
    tutorial_road = layout.get('minimum_rail_height_over_tutorial_road_m')
    if tutorial_road is not None:
        report['minimum_superstructure_height_over_tutorial_road_m'] = (
            tutorial_road + report['lowest_superstructure_m'])
    report['local_support_exclusions_m'] = layout.get('local_support_exclusions', [])
    report['footings_touching_pavement'] = layout.get('footings_touching_pavement', 0)
    supports = [0.27, *report['pier_stations_m'], report['span_m'] - 0.27]
    report['longest_supported_bay_m'] = max(b - a for a, b in zip(supports, supports[1:]))
    report['abutment_depths_m'] = layout['abutment_depth']
    report['pier_depths_m'] = layout['pier_depths']
    report['crossing_wet_fraction'] = layout['crossing_wet_fraction']
    report['route_start_m'] = layout['route_start_m']
    report['route_end_m'] = layout['route_end_m']


def split_bridge_mesh(bridge, span_length, tile_count):
    """Partition finished triangles without rebuilding supports or route seams."""
    if tile_count == 1:
        return [bridge]
    tiles = [Mesh(0) for _ in range(tile_count)]
    mapped = [{} for _ in range(tile_count)]
    for offset in range(0, len(bridge.indices), 3):
        triangle = bridge.indices[offset:offset + 3]
        station = span_length * .5 + sum(bridge.vertices[index][2] for index in triangle) / 3
        tile_index = max(0, min(tile_count - 1, int(station / span_length * tile_count)))
        tile = tiles[tile_index]
        local_indices = mapped[tile_index]
        for index in triangle:
            if index not in local_indices:
                local_indices[index] = len(tile.vertices)
                tile.vertices.append(bridge.vertices[index])
                tile.normals.append(bridge.normals[index])
                tile.colors.append(bridge.colors[index])
            tile.indices.append(local_indices[index])
    return tiles


def build_tiles(layouts, out_dir, max_tile_length=MAX_TILE_LENGTH_M):
    if not 25 <= max_tile_length <= MAX_TILE_LENGTH_M:
        raise ValueError(f'Bridge tiles must cover 25–{MAX_TILE_LENGTH_M} m of route or less.')
    out_dir.mkdir(parents=True, exist_ok=True)
    audit, roles = [], []
    for index, layout in enumerate(layouts):
        span, bridge, report = fit_bridge(layout, seed=17 + index)
        verify_water(report, layout)
        count = math.ceil(span.length / max_tile_length)
        if FIRST_BRIDGE_MARKER + len(roles) + count - 1 > LAST_BRIDGE_MARKER:
            raise ValueError('The surveyed crossings exceed the available perimeter bridge asset slots.')
        parts = split_bridge_mesh(bridge, span.length, count)
        report['name'] = layout['name']
        report['tiles'] = []
        start = layout['route_start_m']
        end = layout['route_end_m']
        period = layout.get('route_length_m')
        if end < start:
            end += period

        for part, model in enumerate(parts):
            ordinal = FIRST_BRIDGE_MARKER + len(roles)
            name = f'Quarry_Perimeter_Bridge_{index + 1:02d}_{part + 1:02d}.glb'
            scale = struct.unpack('<f', struct.pack('<I', BRIDGE_SCALE_FIRST +
                                                    BRIDGE_SCALE_STEP * ordinal))[0]
            position, _, _ = span.frame(span.length * (part + .5) / count)
            transform_span(model, span, position, scale)
            radius = scale * max(math.sqrt(sum(axis * axis for axis in point))
                                 for point in model.vertices)
            if radius > MAX_ASSET_RADIUS_M:
                raise ValueError(f'{name} extends {radius:.1f}m from its native anchor.')
            start_m = start + (end - start) * part / count
            end_m = start + (end - start) * (part + 1) / count
            if period and end > period:
                start_m, end_m = start_m % period, end_m % period
            label = layout['name'] if count == 1 else f'{layout["name"]} ({part + 1}/{count})'
            role = {'name': label, 'file': name, 'markerOrdinal': ordinal, 'position': position,
                    'start_m': start_m, 'end_m': end_m, 'bridgeIndex': index}
            details = {'asset_file': name, 'marker_ordinal': ordinal, 'asset_origin_m': position,
                       'maximum_asset_radius_m': radius, 'triangle_count': len(model.indices) // 3}
            result = GLB()
            minimum, maximum, mesh_index = result.mesh(model, details.copy())
            result.document['nodes'][0] = {'name': label, 'mesh': mesh_index}
            result.write(out_dir / name)
            details['asset_bounding_box_m'] = [minimum, maximum]
            details['sha256'] = sha256((out_dir / name).read_bytes()).hexdigest()
            report['tiles'].append(details)
            roles.append(role)
        if sum(tile['triangle_count'] for tile in report['tiles']) != report['triangle_count']:
            raise ValueError(f'Bridge tile triangle count changed across {layout["name"]}.')
        audit.append(report)
    return audit, roles


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--route', type=Path, required=True)
    parser.add_argument('--terrain', type=Path, required=True, help='Matching local stock map.')
    format_ = parser.add_mutually_exclusive_group(required=True)
    format_.add_argument('--output', type=Path, help='Combine crossings in one GLB.')
    format_.add_argument('--tile-directory', type=Path, help='Build each crossing at a local anchor.')
    parser.add_argument('--layout-output', type=Path)
    parser.add_argument('--tiles-output', type=Path, help='Asset and anchor list for the map installer.')
    parser.add_argument('--max-tile-length', type=float, default=MAX_TILE_LENGTH_M)
    parser.add_argument('--scale', type=float)
    parser.add_argument('--asset-origin', type=float, nargs=3)
    args = parser.parse_args()
    route = json.loads(args.route.read_text())
    terrain = Terrain(args.terrain, route['source_map_id'])
    layouts = layout_for_route(route, terrain)
    if args.tile_directory:
        audit, roles = build_tiles(layouts, args.tile_directory, args.max_tile_length)
        role_path = args.tiles_output or args.tile_directory / 'bridge_tiles.json'
        role_path.write_text(json.dumps(roles, indent=2) + '\n')
        (args.tile_directory / 'bridge_geometry.qa.json').write_text(
            json.dumps(audit, indent=2) + '\n'
        )
    else:
        if args.asset_origin is None or args.scale is None:
            parser.error('A combined GLB requires --asset-origin and --scale.')
        audit = place(None, layouts, args.output, args.asset_origin, args.scale)
        for report, layout in zip(audit, layouts):
            verify_water(report, layout)
    if args.layout_output:
        args.layout_output.write_text(json.dumps(layouts, indent=2) + '\n')
    print(json.dumps(audit, indent=2))


if __name__ == '__main__':
    main()

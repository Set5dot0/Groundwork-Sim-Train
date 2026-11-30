#!/usr/bin/env python3
"""Fit four original quarry bridge structures to the surveyed rail loop."""

from argparse import ArgumentParser
from array import array
import json
import math
from pathlib import Path
import sys
from zipfile import ZipFile

from place_bridges import RouteSection, place


class Terrain:
    def __init__(self, filename, map_id):
        with ZipFile(filename) as archive:
            manifest = json.loads(archive.read('manifest.json'))
            if manifest['id'] != map_id:
                raise ValueError('The terrain must belong to the surveyed map.')
            self.dimensions = manifest['dimensions']
            self.height = self.read_raster(archive, manifest['entries']['runtimeHeight'])
            self.water = self.read_raster(archive, manifest['entries']['waterDepth'])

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

    def footprint_depth(self, bridge, station, half_length):
        depth = 0
        for forward in (-half_length, 0, half_length):
            point, (dx, dz), _ = bridge.frame(station + forward)
            for sideways in (-3.15, -1.6, 0, 1.6, 3.15):
                x = point[0] + dz * sideways
                z = point[2] - dx * sideways
                depth = max(depth, point[1] - self.sample(x, z, self.height))
        return depth

    def minimum_water_clearance(self, bridge):
        clearances = []
        steps = math.ceil(bridge.length / 0.25)
        for index in range(steps + 1):
            station = index * bridge.length / steps
            point, (dx, dz), _ = bridge.frame(station)
            for offset in (-2.8, -1.4, 0, 1.4, 2.8):
                x = point[0] + dz * offset
                z = point[2] - dx * offset
                water = self.sample(x, z, self.water)
                if water >= 0.15:
                    clearances.append(point[1] - self.sample(x, z, self.height) - water)
        return min(clearances, default=None)


def layout_for_route(route, terrain):
    surveyed = route['points']
    step = route['sample_step_m']
    layouts = []
    for bridge in route['bridges']:
        start = round(bridge['start_m'] / step)
        end = round(bridge['end_m'] / step)
        if end < start:
            end += len(surveyed)
        points = [surveyed[index % len(surveyed)] for index in range(start, end + 1)]
        if len(points) < 2:
            raise ValueError(f'Bridge {bridge["name"]} has no usable station interval.')
        if not (math.dist(points[0], bridge['start']) < .001 and
                math.dist(points[-1], bridge['end']) < .001):
            raise ValueError(f'Bridge {bridge["name"]} does not match the rail alignment.')
        span = RouteSection(points)
        piers = 1 if span.length > 16 else 0
        abutments = [max(0.9, terrain.footprint_depth(span, station, 1.60))
                     for station in (0, span.length)]
        pier_depths = [max(1.5, terrain.footprint_depth(span, span.length * .5, 0.9))] if piers else []
        layouts.append({
            'name': bridge['name'],
            'centerline': points,
            'profile': 'pony',
            'rail_to_bed': max(1.5, bridge['max_deck_to_bed'], *abutments, *pier_depths),
            'abutment_depth': abutments,
            'pier_count': piers,
            'pier_depths': pier_depths,
            'minimum_rail_height_over_water_m': terrain.minimum_water_clearance(span),
        })
    return layouts


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--route', type=Path, required=True)
    parser.add_argument('--terrain', type=Path, required=True, help='Matching local stock map.')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--layout-output', type=Path)
    parser.add_argument('--scale', type=float, required=True)
    parser.add_argument('--asset-origin', type=float, nargs=3, required=True)
    args = parser.parse_args()
    route = json.loads(args.route.read_text())
    terrain = Terrain(args.terrain, route['source_map_id'])
    layouts = layout_for_route(route, terrain)
    audit = place(None, layouts, args.output, args.asset_origin, args.scale)
    for report, layout in zip(audit, layouts):
        report['measured_minimum_rail_height_over_water_m'] = layout['minimum_rail_height_over_water_m']
        if layout['minimum_rail_height_over_water_m'] is not None:
            report['measured_minimum_superstructure_height_over_water_m'] = (
                layout['minimum_rail_height_over_water_m'] + report['lowest_superstructure_m'])
        report['abutment_depths_m'] = layout['abutment_depth']
        report['pier_depths_m'] = layout['pier_depths']
    if args.layout_output:
        args.layout_output.write_text(json.dumps(layouts, indent=2) + '\n')
    print(json.dumps(audit, indent=2))


if __name__ == '__main__':
    main()

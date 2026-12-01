#!/usr/bin/env python3
"""Build native hitboxes from the railway release's surveyed routes and spans."""

import argparse
import bisect
import importlib.util
import io
import json
import math
from pathlib import Path
import random
import struct
from zipfile import ZipFile

from bridge_road_geometry import build_structure, read_plans


def delta(a, b):
    return tuple(last - first for first, last in zip(a, b))


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def unit(vector):
    length = math.hypot(*vector)
    return tuple(value / length for value in vector)


def rotation(right, up, forward):
    m = tuple(zip(right, up, forward))
    # Select the largest quaternion component for stable rotations near 180°.
    x, y, z = (m[index][index] for index in range(3))
    candidates = (1+x-y-z, 1-x+y-z, 1-x-y+z, 1+x+y+z)
    index = max(range(4), key=candidates.__getitem__)
    v = math.sqrt(candidates[index]) * .5
    d = 4 * v
    if index == 0:
        return (v, (m[0][1]+m[1][0])/d, (m[0][2]+m[2][0])/d, (m[2][1]-m[1][2])/d)
    if index == 1:
        return ((m[0][1]+m[1][0])/d, v, (m[1][2]+m[2][1])/d, (m[0][2]-m[2][0])/d)
    if index == 2:
        return ((m[0][2]+m[2][0])/d, (m[1][2]+m[2][1])/d, v, (m[1][0]-m[0][1])/d)
    return ((m[2][1]-m[1][2])/d, (m[0][2]-m[2][0])/d, (m[1][0]-m[0][1])/d, v)


class Route:
    def __init__(self, points):
        self.points = points
        self.stations = [0.0]
        self.directions = []
        for first, last in zip(points, points[1:]):
            dx, _, dz = delta(first, last)
            length = math.hypot(dx, dz)
            self.stations.append(self.stations[-1] + length)
            self.directions.append((dx/length, dz/length))
        self.tangents = [self.directions[0]]
        for first, last in zip(self.directions, self.directions[1:]):
            self.tangents.append(unit(tuple(a+b for a,b in zip(first,last))))
        self.tangents.append(self.directions[-1])
        self.length = self.stations[-1]

    def world(self, x, y, station):
        lane = min(max(bisect.bisect_right(self.stations, station)-1, 0), len(self.points)-2)
        a, b = self.stations[lane:lane+2]
        fraction = (station-a)/(b-a)
        px, py, pz = (v + fraction*(w-v) for v,w in zip(self.points[lane], self.points[lane+1]))
        clamped = min(1.0, max(0.0, fraction))
        tx, tz = unit(tuple(v + clamped*(w-v) for v,w in
                            zip(self.tangents[lane], self.tangents[lane+1])))
        return (px + tz*x, py + y, pz - tx*x)


def shape(center, axes, half):
    q = rotation(*axes)
    reach = tuple(sum(abs(axis[index]) * extent for axis, extent in zip(axes, half))
                  for index in (0, 2))
    return (center, q, half, *reach)


def beam(first, last, width, depth, overlap=0.0):
    direction = delta(first, last)
    forward = unit(direction)
    guide = (0, 1, 0) if abs(forward[1]) < .95 else (1, 0, 0)
    right = unit(cross(guide, forward))
    up = cross(forward, right)
    center = tuple((a+b)*.5 for a,b in zip(first,last))
    return shape(center, (right, up, forward),
                 (width*.5, depth*.5, math.hypot(*direction)*.5 + overlap))


def sections(route, start, end, step):
    count = max(1, math.ceil((end-start)/step))
    stations = [start+(end-start)*i/count for i in range(count+1)]
    return zip(stations, stations[1:])


def band(boxes, route, start, end, x, y, width, height, step=2.0):
    for first, last in sections(route, start, end, step):
        boxes.append(beam(route.world(x, y, first), route.world(x, y, last),
                          width, height, .045))


def rail_track(boxes, route, bridge_intervals):
    limits = sorted({0, route.length, *(limit for pair in bridge_intervals for limit in pair)})
    for start, end in zip(limits, limits[1:]):
        if end-start < 0.02:
            continue
        for side in (-1, 1):
            band(boxes, route, start, end, side*.7175, -.081, .105, .162)
        middle = (start+end)*.5
        if not any(first <= middle <= last for first, last in bridge_intervals):
            band(boxes, route, start, end, 0, -.287, 2.06, .16, 2.8)


class BridgeParts:
    """Read the bridge mesh builder's structural dimensions as oriented boxes."""

    def __init__(self, route, boxes):
        self.route = route
        self.boxes = boxes
        self.rng = random.Random(17)

    def box(self, center, size, color, bevel=0):
        x, y, z = center
        w, h, length = size
        if min(w, h, length) < .048:
            return
        station = z + self.route.length*.5
        band(self.boxes, self.route, station-length*.5, station+length*.5,
             x, y, w, h)

    def longitudinal(self, x, y, length, width, height, color):
        band(self.boxes, self.route, 0, length, x, y, width, height)

    def beam(self, a, b, width, depth, color):
        for first, last in sections(self.route, 0, 1, min(1, 2.0/max(abs(a[2]-b[2]), .01))):
            points = []
            for fraction in (first, last):
                x, y, z = tuple(u + fraction*(v-u) for u,v in zip(a,b))
                points.append(self.route.world(x, y, z + self.route.length*.5))
            if math.dist(*points) > .015:
                self.boxes.append(beam(*points, width, depth, .018))

    def rivet(self, *args):
        pass


def solid_wall(mesh, x, z, width, depth, bed, cap):
    if cap - bed >= .20:
        mesh.box((x, (cap+bed)*.5, z), (width, cap-bed, depth), None)
        mesh.box((x, cap-.08, z), (width+.24, .16, depth+.21), None)


def bridge(boxes, recipe, layout, road_plan=None):
    route = Route(layout['centerline'])
    mesh = BridgeParts(route, boxes)
    span = route.length
    profile = layout['profile']
    stations = layout.get('pier_stations')
    depths = layout['pier_depths']
    if stations is None:
        stations = [span*(i+1)/(len(depths)+1) for i in range(len(depths))]
    assert len(stations) == len(depths)

    # The top is flush with the inspection walkways and covers the sleeper gaps.
    band(boxes, route, 0, span, 0, -.354, 5.54, .17)
    if road_plan:
        bottom = build_structure(mesh, recipe, layout, road_plan, span, collider_wall=solid_wall)
    elif profile == 'trestle':
        bottom = recipe.build_trestle_deck(mesh, span)
        recipe.build_trestle_bents(mesh, [at-span*.5 for at in stations], depths, bottom)
    elif profile == 'lattice':
        bottom = recipe.build_lattice(mesh, span)
    else:
        bottom = recipe.build_steel(mesh, span, len(depths)+1, profile)
    if profile in ('trestle', 'deck'):
        for side in (-1, 1):
            mesh.longitudinal(side*2.75, .90, span, .088, .085, None)
            mesh.longitudinal(side*2.75, .37, span, .055, .055, None)
            poles = math.ceil(span/2)
            for index in range(poles+1):
                z = -span*.5+.10+index*(span-.20)/poles
                mesh.box((side*2.75, .28, z), (.07, 1.17, .075), None)

    if road_plan:
        return
    sides = profile in ('pony', 'road', 'lattice')
    support_width = 5.80 if sides else 4.82
    cap = bottom - (.09 if profile == 'road' else .147)
    for index, (side, depth) in enumerate(zip((-1, 1), layout['abutment_depth'])):
        if depth is None:
            continue
        center = side*(span*.5+.27)
        foundation = min(-depth, cap-.85)-.26
        wall_cap = min(cap, -.98) if index in layout.get('trestle_bearings', []) else cap
        solid_wall(mesh, 0, center, support_width, 1.45, foundation, wall_cap)
        for wing in (-1, 1):
            solid_wall(mesh, wing*(support_width*.5-.31), center+side*.45,
                       .58, 2.05, foundation, cap+.41)
    if profile != 'trestle':
        for at, depth in zip(stations, depths):
            solid_wall(mesh, 0, at-span*.5, support_width if sides else 3.86,
                       min(2.45, 1.15+layout['rail_to_bed']/15), -depth-.32, bottom-.06)


def recipe_for(folder):
    spec = importlib.util.spec_from_file_location(folder.name, folder/'build_bridge.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hill_route(source, name):
    folder = source/f'main-{name}'
    circle = name == 'loop'
    route = json.loads((folder/('main_loop_route.json' if circle else 'route.json')).read_text())
    combined = Route(route['points']+[route['points'][0]])
    layouts = []
    if circle:
        audits = json.loads((folder/'Quarry_Main_Loop_Bridges.qa.json').read_text())
        for info, audit in zip(route['bridges'], audits, strict=True):
            start = round(info['start_m']/route['sample_step_m'])
            end = round(info['end_m']/route['sample_step_m'])
            points = [route['points'][index % len(route['points'])] for index in range(start,end+1)]
            assert math.dist(points[0],audit['start']) < .001 and math.dist(points[-1],audit['end']) < .001
            layouts.append(dict(centerline=points, profile=audit['profile'],
                                abutment_depth=audit['abutment_depths_m'],
                                pier_depths=audit['pier_depths_m'],
                                rail_to_bed=audit['bed_below_rail_head_m']))
    else:
        layouts = json.loads((folder/'bridge_layout.json').read_text())
    intervals = [(layout.get('route_start_m', section['start_m']),
                  layout.get('route_end_m', section['end_m']))
                 for layout, section in zip(layouts,route['bridges'],strict=True)]
    # Railheads in the loading-stop and graded variants use the same survey.
    if name == 'perimeter':
        stops = json.loads((source/'main-perimeter-stops/stops_route.json').read_text())
        assert stops['points'] == route['points']
    boxes = []
    rail_track(boxes, combined, intervals)
    recipe = recipe_for(folder)
    plans = read_plans()
    for layout in layouts:
        bridge(boxes, recipe, layout, plans.get(layout.get('name')))
    return boxes


def flat_route(archive, map_name):
    with ZipFile(io.BytesIO(archive.read(map_name))) as source:
        manifest = json.loads(source.read('manifest.json'))
        project = json.loads(source.read(manifest['entries']['project']))
        dimensions = manifest['dimensions']
        with source.open(manifest['entries']['runtimeHeight']) as raster:
            raster.seek(4*(-dimensions['originZ']*dimensions['pointsX']-dimensions['originX']))
            ground, = struct.unpack('<f', raster.read(4))
        line, = project['railways']['lines']
    points = [(x, ground+.2998, z) for x,z in line['points']]
    boxes = []
    rail_track(boxes, Route(points), ())
    return boxes, manifest['id']


def emit(path, data, maps):
    def flt(value):
        result = f'{value:.7f}'.rstrip('0').rstrip('.')
        if '.' not in result:
            result += '.0'
        return result+'f'

    def group(values):
        return '{'+', '.join(map(flt,values))+'}'

    lines = ['/* Generated by build_track_colliders.py from the packaged railway survey. */']
    for name, boxes in data.items():
        assert all(math.isfinite(v) for center,q,half,rx,rz in boxes for v in (*center,*q,*half,rx,rz))
        assert all(abs(math.hypot(*q)-1) < 1e-7 and min(half)>0 for _,q,half,_,_ in boxes)
        lines.append(f'static const TrackBox {name}_parts[] = {{')
        for center,q,half,rx,rz in sorted(boxes, key=lambda item: item[0][0]):
            lines.append('    {' + ', '.join((group(center),group(q),group(half),flt(rx),flt(rz))) + '},')
        lines += ['};', '']
        print(f'{name}: {len(boxes)} collision boxes')
    lines += ['static TrackGeometry track_geometry(unsigned route)', '{', '    switch (route) {']
    for index, (name, boxes) in enumerate(data.items()):
        lines += [f'    case {index}: return (TrackGeometry){{',
                  f'        {name}_parts, sizeof({name}_parts)/sizeof({name}_parts[0]),',
                  f'        {flt(max(box[3] for box in boxes)+.01)}}};']
    lines += ['    default: return (TrackGeometry){0};', '    }', '}', '']
    lines.append('static const struct { char id[41]; unsigned route; } track_maps[] = {')
    indices = {name: index for index, name in enumerate(data)}
    for map_id, name in maps:
        assert len(map_id) == 40
        lines.append(f'    {{"{map_id}", {indices[name]}}},')
    lines.append('};')
    path.write_text('\n'.join(lines)+'\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('release', type=Path)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    maps = [
        ('map-cdaee8a9-a4c2-55f5-9636-d5b4b947c4ae','loop'),
        ('map-0e745cd1-cf28-5c8c-a325-39fe39fa1911','mountain'),
        ('map-25202eef-3791-5824-8838-af755979fe64','perimeter'),
        ('map-9e4b74f0-3b31-5eb5-ad9a-5c017936758c','perimeter'),
        ('map-7cde0c7b-fd83-5c39-b647-661e97abc8a8','perimeter'),
        ('map-f40cf091-980e-5528-a52e-521fe21e8be7','flat_freight'),
    ]
    data = {name:hill_route(args.source,name) for name in ('loop','mountain','perimeter')}
    with ZipFile(args.release) as archive:
        drive, drive_id = flat_route(archive,'Flat_Railway_Drive.groundwork-simulator-map')
        freight, freight_id = flat_route(archive,'Flat_Railway_No_17_Freight.groundwork-simulator-map')
        _, shuttle_id = flat_route(archive,'Flat_Railway_Shuttle.groundwork-simulator-map')
        maps += [(drive_id,'flat_drive'),(freight_id,'flat_freight'),(shuttle_id,'flat_drive')]
    data.update(flat_drive=drive, flat_freight=freight)
    emit(args.output,data,maps)


if __name__ == '__main__':
    main()

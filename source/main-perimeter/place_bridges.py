#!/usr/bin/env python3
"""Place straight or swept bridge spans along a rail route."""

from argparse import ArgumentParser
from bisect import bisect_right
import json
import math
from pathlib import Path
import struct

from build_bridge import GLB, build_bridge, norm

TRACK_MARKER_SCALE = struct.unpack('<f', struct.pack('<I', 0x3f809000))[0]
RAIL_TOP = 0.2998


def read_asset(path):
    data = path.read_bytes()
    magic, version, file_length, json_length, json_type = struct.unpack_from('<4sIII4s', data)
    if (magic, version, file_length, json_type) != (b'glTF', 2, len(data), b'JSON'):
        raise ValueError('Expected embedded glTF 2.0 asset.')
    document = json.loads(data[20:20 + json_length])
    position = 20 + json_length
    binary_length, kind = struct.unpack_from('<I4s', data, position)
    if kind != b'BIN\x00' or position + 8 + binary_length != len(data):
        raise ValueError('Expected a single embedded GLB buffer.')
    return document, bytearray(data[position + 8:])


class RouteSection:
    def __init__(self, centerline):
        if len(centerline) < 2 or any(len(point) != 3 or not all(map(math.isfinite, point))
                                      for point in centerline):
            raise ValueError('Each span needs at least two finite [X, rail-head Y, Z] points.')
        self.points = centerline
        self.stations = [0.0]
        self.directions = []
        self.grades = []
        for start, end in zip(centerline[:-1], centerline[1:]):
            dx, dy, dz = (b - a for a, b in zip(start, end))
            length = math.hypot(dx, dz)
            if length < 0.04:
                raise ValueError('Bridge section points must have distinct horizontal coordinates.')
            self.stations.append(self.stations[-1] + length)
            self.directions.append((dx / length, dz / length))
            self.grades.append(dy / length)

        self.tangents = [self.directions[0]]
        for incoming, outgoing in zip(self.directions[:-1], self.directions[1:]):
            self.tangents.append(norm((incoming[0] + outgoing[0], incoming[1] + outgoing[1])))
        self.tangents.append(self.directions[-1])

    @property
    def length(self):
        return self.stations[-1]

    def frame(self, station):
        lane = max(0, min(len(self.points) - 2, bisect_right(self.stations, station) - 1))
        start, end = self.points[lane:lane + 2]
        seg_start, seg_end = self.stations[lane:lane + 2]
        frac = (station - seg_start) / (seg_end - seg_start)
        point = tuple(a + frac * (b - a) for a, b in zip(start, end))
        tangent_start, tangent_end = self.tangents[lane:lane + 2]
        yaw_frac = max(0.0, min(1.0, frac))
        direction = norm(tuple(start + yaw_frac * (end - start)
                               for start, end in zip(tangent_start, tangent_end)))
        return point, direction, self.grades[lane]


def transform_span(bridge, route, asset_origin, marker_scale):
    origin_x, origin_y, origin_z = asset_origin
    cache = {}
    half = route.length * 0.5
    for index, (x, y, z) in enumerate(bridge.vertices):
        if z not in cache:
            cache[z] = route.frame(z + half)
        (center_x, center_y, center_z), (dx, dz), grade = cache[z]
        bridge.vertices[index] = ((center_x - origin_x + dz * x) / marker_scale,
                                  (center_y - origin_y + y) / marker_scale,
                                  (center_z - origin_z - dx * x) / marker_scale)

        nx, ny, nz = bridge.normals[index]
        longitudinal = nz - grade * ny
        bridge.normals[index] = norm((dz * nx + dx * longitudinal, ny,
                                      -dx * nx + dz * longitudinal))


def fit_bridge(span, seed=17):
    centerline = span['centerline'] if 'centerline' in span else [span['start'], span['end']]
    route = RouteSection(centerline)
    bridge, report = build_bridge(route.length, span['rail_to_bed'], span.get('pier_count', 0),
                                  span.get('abutment_depth', 1.8), seed=seed,
                                  pier_depths=span.get('pier_depths'), profile=span.get('profile', 'pony'),
                                  pier_stations=span.get('pier_stations'),
                                  trestle_bearings=span.get('trestle_bearings', ()))
    report['start'] = centerline[0]
    report['end'] = centerline[-1]
    report['centerline_samples'] = len(centerline)
    return route, bridge, report


def place(input_glb, spans, output_glb, asset_origin=(0, RAIL_TOP, 0),
          marker_scale=TRACK_MARKER_SCALE):
    if not math.isfinite(marker_scale) or marker_scale <= 0:
        raise ValueError('Specify a positive rail-asset scale.')
    result = GLB()
    if input_glb is not None:
        result.document, result.binary = read_asset(input_glb)
    else:
        result.document['nodes'].clear()
        result.document['scenes'][0]['nodes'].clear()
    measured = []
    scene = result.document['scenes'][result.document.get('scene', 0)]
    for index, span in enumerate(spans):
        route, bridge, fit = fit_bridge(span, seed=17 + index)
        transform_span(bridge, route, asset_origin, marker_scale)
        minimum, maximum, mesh_index = result.mesh(bridge, fit)
        fit['asset_bounding_box_m'] = [minimum, maximum]
        node_index = len(result.document['nodes'])
        result.document['nodes'].append({'name': span.get('name', f'Quarry bridge {index + 1}'),
                                         'mesh': mesh_index})
        scene['nodes'].append(node_index)
        measured.append(fit)
    if not measured:
        raise ValueError('Specify at least one bridge in the layout.')
    result.write(output_glb)
    return measured


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('--track', type=Path, help='Optional existing GLB to append to.')
    parser.add_argument('--layout', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--scale', type=float, default=TRACK_MARKER_SCALE)
    parser.add_argument('--asset-origin', type=float, nargs=3, default=[0, RAIL_TOP, 0])
    args = parser.parse_args()
    layout = json.loads(args.layout.read_text())
    audit = place(args.track, layout, args.output, args.asset_origin, args.scale)
    print(json.dumps(audit, indent=2))


if __name__ == '__main__':
    main()

"""Build the No. 17 freight test map and track-aligned poses for its five vehicles."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import uuid
from zipfile import ZIP_DEFLATED, ZipFile


MODELS = (
    ("Quarry_No_17.glb", "No. 17 - locomotive", "Quarry No. 17"),
    ("Quarry_Coal_Tender.glb", "No. 17 - coal tender", "Coal tender"),
    ("Flatbed.glb", "F-20 - equipment flatbed", "F-20 equipment flatbed"),
    ("Hopper.glb", "H-21 - earth hopper", "H-21 earth hopper"),
    ("Caboose.glb", "C-22 - caboose", "C-22 caboose"),
)
MAP_FILE = "Flat_Railway_No_17_Freight.groundwork-simulator-map"
MAP_TITLE = "Flat Railway No. 17 Freight"
START_X = 3.125
RAIL_HEIGHT = 0.2998
CURVE_START = 26.0
RADIUS = 110.0
SAMPLE_COUNT = 129
STRAIGHT_START_X = -68.875
BUFFER_ALLOWANCE_M = 0.2


def marker(index):
    return struct.unpack("<f", struct.pack("<I", 0x3f804000 + 0x1000 * index))[0]


def track_at(distance):
    if distance <= CURVE_START:
        return START_X + distance, 0.0
    turn = (distance - CURVE_START) / RADIUS
    return START_X + CURVE_START + RADIUS * math.sin(turn), RADIUS * (1 - math.cos(turn))


def car_pose(distance, offsets, axle_positions):
    rear, front = axle_positions[0], axle_positions[-1]
    rear_x, rear_z = track_at(distance + offsets + rear)
    front_x, front_z = track_at(distance + offsets + front)
    yaw = math.atan2(front_x - rear_x, front_z - rear_z)
    center = (rear + front) * 0.5
    z = (rear_z + front_z) * 0.5 - center * math.cos(yaw)
    return ((rear_x + front_x) * 0.5 - center * math.sin(yaw),
            0.0 if abs(z) < 1e-12 else z,
            math.sin(yaw * 0.5), math.cos(yaw * 0.5))


def write_map(source, destination, parked):
    with ZipFile(source) as archive:
        names = archive.namelist()
        assert names[0] == "manifest.json"
        manifest = json.loads(archive.read(names[0]))
        files = {name: archive.read(name) for name in names[1:]}
    assert hashlib.sha256(b"".join(files.values())).hexdigest() == manifest["contentHash"]
    project_entry = manifest["entries"]["project"]
    project = json.loads(files[project_entry])
    identity = {
        "name": MAP_TITLE,
        "slug": "setaname-flat-railway-no-17-freight",
        "id": "map-" + str(uuid.uuid5(uuid.NAMESPACE_URL, "setaname:groundwork:railway:no-17-freight")),
        "description": "Drive Quarry No. 17 and its four cars on a flat test line with a broad curve.",
        "updatedAt": "2026-11-30T04:30:00Z",
    }
    manifest.update(identity)
    project.update(identity)
    locomotive, = project["entities"]
    assert locomotive["assetId"] == "megacity-vehicles-train-01" and locomotive["scale"] == marker(0)
    entities = []
    for index, ((_, _, label), pose) in enumerate(zip(MODELS, parked)):
        x, z, qy, qw = pose
        yaw = 2 * math.atan2(qy, qw)
        entity = locomotive.copy()
        entity.update(
            id="entity-" + str(uuid.uuid5(uuid.NAMESPACE_URL, f"{identity['id']}:{label}")),
            heading=yaw, rotation=[0, yaw, 0], label=label,
            position=[x, RAIL_HEIGHT, z], scale=marker(index),
        )
        entities.append(entity)
    project["entities"] = entities
    manifest["counts"]["entities"] = len(entities)
    player = next(item for item in project["spawns"] if item["kind"] == "player")
    player["position"] = [0.95, 0, -2.8]
    line, = project["railways"]["lines"]
    assert line["railway"]["gaugeM"] == 1.435
    assert line["points"][0] == [-36.875, 0.0]
    line["points"][0] = [STRAIGHT_START_X, 0.0]
    encode = lambda doc: (json.dumps(doc, sort_keys=True, indent=2) + "\n").encode()
    files[project_entry] = encode(project)
    manifest["contentHash"] = hashlib.sha256(b"".join(files.values())).hexdigest()
    with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr("manifest.json", encode(manifest))
        for name, data in files.items():
            archive.writestr(name, data)
    return line["points"]


def interpolate(samples, step):
    index = min(int(step), len(samples) - 2)
    fraction = step - index
    x, z, qy, qw = (a + fraction * (b - a) for a, b in zip(samples[index], samples[index + 1]))
    yaw = 2 * math.atan2(qy, qw)
    return x, z, math.sin(yaw), math.cos(yaw)


def line_distance(x, z, line):
    minimum = float("inf")
    for (ax, az), (bx, bz) in zip(line, line[1:]):
        dx, dz = bx - ax, bz - az
        step = max(0, min(1, ((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz)))
        minimum = min(minimum, math.hypot(x - ax - step * dx, z - az - step * dz))
    return minimum


def corners(pose, geometry, scale):
    x, z, fx, fz = pose
    return [(x + (side * fz + along * fx) * scale, z + (-side * fx + along * fz) * scale)
            for side in (geometry["minimum"][0], geometry["maximum"][0])
            for along in (geometry["minimum"][2], geometry["maximum"][2])]


def verify(samples, geometry, axles, line):
    axle_errors = [0.0] * len(samples)
    minimum_gaps = [float("inf")] * (len(samples) - 1)
    minimum_track_room = float("inf")
    for interval in range((SAMPLE_COUNT - 1) * 8 + 1):
        poses = [interpolate(rows, interval / 8) for rows in samples]
        bounds = [corners(pose, car, marker(index)) for index, (pose, car) in enumerate(zip(poses, geometry))]
        for index, ((x, z, fx, fz), car_axles) in enumerate(zip(poses, axles)):
            for along in car_axles:
                track_error = line_distance(x + along * fx, z + along * fz, line)
                axle_errors[index] = max(axle_errors[index], track_error)
            back_room = min(x for x, _ in bounds[index]) - STRAIGHT_START_X
            end_x, end_z = line[-1]
            last_dx, last_dz = end_x - line[-2][0], end_z - line[-2][1]
            length = math.hypot(last_dx, last_dz)
            front_room = min(((end_x - px) * last_dx + (end_z - pz) * last_dz) / length for px, pz in bounds[index])
            minimum_track_room = min(minimum_track_room, back_room, front_room)
        for index, (lead, rear) in enumerate(zip(bounds, bounds[1:])):
            _, _, fx, fz = poses[index]
            gap = min(px * fx + pz * fz for px, pz in lead) - max(px * fx + pz * fz for px, pz in rear)
            minimum_gaps[index] = min(minimum_gaps[index], gap)
    assert max(axle_errors) < 0.018, axle_errors
    assert min(minimum_gaps) > 0.03, minimum_gaps
    assert minimum_track_room > 2.5, minimum_track_room
    return {"maximumAxleCentrelineErrorM": axle_errors, "minimumCarBodyGapsM": minimum_gaps,
            "minimumTrackEndClearanceM": minimum_track_room}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", type=Path, required=True)
    parser.add_argument("--freight-set", type=Path, required=True)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    args = parser.parse_args()

    metadata = json.loads(args.models.read_text())
    with ZipFile(args.freight_set) as archive:
        assembly = archive.read("Models/Quarry_Train_Empty_Flatbed.glb")
    assembly_json = json.loads(assembly[20:20 + struct.unpack_from("<I", assembly, 12)[0]])
    original_offsets = {node["name"]: node.get("translation", [0])[0] for node in assembly_json["nodes"]}
    geometry = [metadata[name]["nativeGeometry"] for name, _, _ in MODELS]
    axles = [[axle["position"][2] * marker(index) for axle in car["axles"]]
             for index, car in enumerate(geometry)]
    offsets = [0.0] + [0.17 * marker(0) + original_offsets[node] - BUFFER_ALLOWANCE_M * index
                       for index, (_, node, _) in enumerate(MODELS[1:], 1)]
    samples = [[car_pose(-30.0 + 0.75 * index, offset, positions)
                for index in range(SAMPLE_COUNT)] for offset, positions in zip(offsets, axles)]
    samples = [[struct.unpack("<4f", struct.pack("<4f", *row)) for row in rows] for rows in samples]
    parked = [rows[40] for rows in samples]
    assert parked[0][:2] == (START_X, 0.0)
    args.output.mkdir(parents=True, exist_ok=True)
    args.source.mkdir(parents=True, exist_ok=True)
    line = write_map(args.map, args.output / MAP_FILE, parked)
    qa = verify(samples, geometry, axles, line)
    qa.update(models=[model for model, _, _ in MODELS], carOffsetsM=offsets, samples=SAMPLE_COUNT)
    (args.source / "motion_geometry_qa.json").write_text(json.dumps(qa, indent=2) + "\n")

    source = [
        '.section .train_code,"ax",@progbits', ".p2align 4",
        ".global train_samples", "train_samples:",
    ]
    for (model, _, _), rows in zip(MODELS, samples):
        source.append(f"    # {model}")
        source.extend("    .float " + ", ".join(f"{value:.10f}" for value in row) for row in rows)
    source.extend((".global train_view_headings", "train_view_headings:"))
    source.extend(f"    .float {2 * math.atan2(qy, qw):.10f}" for _, _, qy, qw in samples[0])
    source.extend(('.section .note.GNU-stack,"",@progbits', ""))
    (args.source / "train_samples.S").write_text("\n".join(source))
    print(json.dumps(qa, indent=2))


if __name__ == "__main__":
    main()

"""Generate equal-distance consist poses from closed XYZ rail-top coordinates."""
import argparse
import bisect
import json
import math
from pathlib import Path
import struct

MODELS = ("Quarry_No_17.glb", "Quarry_Coal_Tender.glb", "Flatbed.glb",
          "Hopper.glb", "Caboose.glb")
PROFILES = {
    "circle": ("train_loop", 0x3F80C000, 1_000_000),
    "mountain": ("train_mountain", 0x3F813000, 100_000),
    "perimeter": ("train_perimeter", 0x3F824000, 100_000),
}
ROUTE_POSITION_MAX = 0x3fffffff


def marker(car, first):
    return struct.unpack("<f", struct.pack("<I", first + 0x1000 * car))[0]


def track_points(route):
    points = route["points"]
    if len(points) < 3 or any(len(p) != 3 or not all(math.isfinite(n) for n in p) for p in points):
        raise ValueError("Provide at least three finite XYZ rail-head coordinates.")
    points = [tuple(p) for p in points]
    if points[-1] != points[0]:
        points += [points[0]]
    distances = [0.0]
    for a, b in zip(points, points[1:]):
        distance = math.dist(a, b)
        if distance < 0.000001:
            raise ValueError("The route contains consecutive duplicate points.")
        if math.hypot(a[0] - b[0], a[2] - b[2]) < 0.000001:
            raise ValueError("The route contains a vertical segment.")
        distances.append(distances[-1] + distance)

    def at(distance):
        distance %= distances[-1]
        index = min(bisect.bisect_right(distances, distance) - 1, len(points) - 2)
        fraction = (distance - distances[index]) / (distances[index + 1] - distances[index])
        return tuple(a + fraction * (b - a) for a, b in zip(points[index], points[index + 1]))

    return distances[-1], at


def axle_pose(at, distance, axles):
    rear, front = min(axles), max(axles)
    a, b = at(distance + rear), at(distance + front)
    delta = tuple(y - x for x, y in zip(a, b))
    if math.hypot(delta[0], delta[2]) < 0.000001:
        raise ValueError("A car's axle centers do not define a horizontal heading.")
    norm = math.hypot(*delta)
    forward = tuple(n / norm for n in delta)
    heading = math.atan2(forward[0], forward[2])
    pitch = -math.asin(max(-1.0, min(1.0, forward[1])))
    cp, sp = math.cos(pitch / 2), math.sin(pitch / 2)
    ch, sh = math.cos(heading / 2), math.sin(heading / 2)
    center = (rear + front) / 2
    xyz = tuple((x + y) / 2 - center * direction for x, y, direction in zip(a, b, forward))
    return (*xyz, sp * ch, cp * sh, -sp * sh, cp * ch, heading)


def build(route, metadata, spacing, sample_step, profile="circle"):
    symbol, scale_first, units_per_metre = PROFILES[profile]
    length, at = track_points(route)
    if not 50 <= length <= ROUTE_POSITION_MAX / units_per_metre:
        raise ValueError(f"The {profile} route must be 50–{ROUTE_POSITION_MAX / units_per_metre:.1f} m long.")
    if not math.isfinite(sample_step) or not 0.25 <= sample_step <= 1.0:
        raise ValueError("Pose samples must be spaced 0.25–1 m apart.")
    if len(spacing) != len(MODELS) or any(not math.isfinite(n) for n in spacing):
        raise ValueError("Provide one finite car offset for each of the five models.")
    sample_count = math.ceil(length / sample_step)
    length_ticks = round(length * units_per_metre)
    start = float(route.get("startM", 0))
    if not math.isfinite(start):
        raise ValueError("Provide a finite startM distance in metres.")
    gap = float(route.get("extraCouplerGapM", 0))
    if not math.isfinite(gap) or gap < 0 or gap > 1:
        raise ValueError("Provide an extraCouplerGapM of 0–1 m.")
    spacing = [offset - car * gap for car, offset in enumerate(spacing)]
    start_ticks = round((start % length) * units_per_metre) % length_ticks
    rows = ['.section .rodata,"a",@progbits', ".p2align 4",
            f".global {symbol}_sample_count, {symbol}_length, {symbol}_start, {symbol}_samples",
            f"{symbol}_sample_count:\n    .long {sample_count}",
            f"{symbol}_length:\n    .long {length_ticks}",
            f"{symbol}_start:\n    .long {start_ticks}", ".p2align 4", f"{symbol}_samples:"]
    parked = []
    for car, model in enumerate(MODELS):
        data = metadata[model]["nativeGeometry"]["axles"]
        scale = marker(car, scale_first)
        axles = [entry["position"][2] * scale for entry in data]
        if not axles or max(axles) - min(axles) < 0.1:
            raise ValueError(f"Cannot establish front and rear axle positions for {model}.")
        heading_previous = None
        for index in range(sample_count + 1):
            pose = axle_pose(at, (index % sample_count) * length / sample_count + spacing[car], axles)
            heading = pose[-1]
            if heading_previous is not None:
                while heading - heading_previous > math.pi:
                    heading -= math.tau
                while heading - heading_previous < -math.pi:
                    heading += math.tau
            heading_previous = heading
            values = (*pose[:-1], heading)
            rows.append("    .float " + ", ".join(f"{n:.9f}" for n in values))
        spawn = axle_pose(at, start_ticks * length / length_ticks + spacing[car], axles)
        parked.append({"xyz": list(spawn[:3]), "rotation": list(spawn[3:7]),
                       "heading": spawn[-1], "scale": scale})
    rows.append('.section .note.GNU-stack,"",@progbits')
    return "\n".join(rows) + "\n", {
        "lengthM": length, "phase": length_ticks, "startPhase": start_ticks,
        "phasePerMetre": units_per_metre,
        "samples": sample_count, "carSpawns": parked}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--route", type=Path, required=True)
    parser.add_argument("--metadata", type=Path, required=True)
    parser.add_argument("--freight-geometry", type=Path, required=True)
    parser.add_argument("--assembly", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    parser.add_argument("--step", type=float, default=0.75)
    parser.add_argument("--profile", choices=PROFILES, default="circle")
    args = parser.parse_args()
    assembly, summary = build(json.loads(args.route.read_text()), json.loads(args.metadata.read_text()),
                              json.loads(args.freight_geometry.read_text())["carOffsetsM"], args.step,
                              args.profile)
    args.assembly.parent.mkdir(parents=True, exist_ok=True)
    args.assembly.write_text(assembly)
    args.summary.write_text(json.dumps(summary, indent=2) + "\n")


if __name__ == "__main__":
    main()

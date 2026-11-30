"""Audit placed track GLBs against the source route and asset table."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from itertools import pairwise
import json
import struct

import numpy as np

from build_perimeter_track import GAUGE, RAIL_SECTION, SLEEPER_PITCH, TILE_MARKERS, Route, marker_scale


def load_file(path):
    data = path.read_bytes()
    magic, version, size, length, kind = struct.unpack_from("<4sIII4s", data)
    assert (magic, version, size, kind) == (b"glTF", 2, len(data), b"JSON")
    document = json.loads(data[20:20+length])
    bin_size, bin_type = struct.unpack_from("<I4s", data, 20+length)
    assert bin_type == b"BIN\x00" and bin_size + 28 + length == len(data)
    return document, memoryview(data)[28+length:], sha256(data).hexdigest()


def accessor(document, raw, index, components):
    a = document["accessors"][index]
    view = document["bufferViews"][a["bufferView"]]
    rtype = {5126: "<f4", 5121: "u1", 5123: "<u2", 5125: "<u4"}[a["componentType"]]
    assert a["type"] == ("SCALAR" if components == 1 else f"VEC{components}")
    assert view.get("byteStride") is None
    assert a.get("byteOffset", 0) + a["count"] * components * np.dtype(rtype).itemsize <= view["byteLength"]
    assert view["byteOffset"] + view["byteLength"] <= len(raw)
    values = np.frombuffer(raw, dtype=rtype, offset=view["byteOffset"] + a.get("byteOffset", 0),
                           count=a["count"] * components)
    return values.reshape((a["count"], components)), a


def rail_end_at(route, station):
    xyz, right, up, _ = route.at([station])
    two_sections = np.vstack((RAIL_SECTION + [-GAUGE/2, 0], RAIL_SECTION + [GAUGE/2, 0]))
    return xyz + two_sections[:, :1] * right + two_sections[:, 1:] * up


def validate(route_file, asset_dir):
    route = Route(json.loads(route_file.read_text()))
    tiles = json.loads((asset_dir / "track_tiles.json").read_text())
    assets = json.loads((asset_dir / "track_assets.json").read_text())
    qa = json.loads((asset_dir / "track_qa.json").read_text())
    assert len(tiles) == len(assets) == len(qa["tiles"])
    assert tiles[0]["start_m"] == 0. and tiles[-1]["end_m"] == route.length
    assert all(a["end_m"] == b["start_m"] for a, b in pairwise(tiles))
    assert [tile["markerOrdinal"] for tile in tiles] == list(TILE_MARKERS[:len(tiles)])
    assert sum(report["bytes"] for report in qa["tiles"]) == qa["totalBytes"]
    count = max(1, round(route.length/SLEEPER_PITCH))
    sleepers = (np.arange(count) + .5) * (route.length / count)
    worst_alignment = 0.
    for number, (tile, asset, report) in enumerate(zip(tiles, assets, qa["tiles"], strict=True), 1):
        assert tile["file"] == asset["assetFile"] == report["assetFile"]
        assert tile["markerOrdinal"] == asset["ordinal"] == report["markerOrdinal"]
        assert tile["file"] == f"Quarry_Perimeter_Track_{number:02d}.glb"
        assert asset["assetPath"] == f"models/map/quarry/perimeter_track_{number:02d}.glb"
        assert 0. < tile["end_m"]-tile["start_m"] <= 220.
        model = asset_dir / tile["file"]
        assert model.stat().st_size == report["bytes"]
        doc, raw, digest = load_file(model)
        assert digest == report["sha256"]
        assert len(doc["meshes"]) == len(report["features"])
        scale = marker_scale(tile["markerOrdinal"])
        origin = np.array(tile["position"])
        assert scale == report["scale"]
        start, end = tile["start_m"], tile["end_m"]
        assert np.allclose(origin, route.at([.5*(start+end)])[0][0], rtol=0., atol=1e-9)
        features = report["features"]
        assert features[0]["fromM"] == start and features[-1]["toM"] == end
        assert all(a["toM"] == b["fromM"] for a, b in pairwise(features))
        # Compare both complete rail profiles at every primitive break and
        # asset seam in map coordinates, including the loop's closing point.
        for mesh, chunk in zip(doc["meshes"], report["features"], strict=True):
            lo, hi = chunk["fromM"], chunk["toM"]
            kind = route.span_kind(.5*(lo+hi))
            assert (kind == "bridge") == chunk["bridge"]
            assert (kind == "road") == chunk["roadCrossing"]
            have_ties = kind != "road" and np.any((sleepers >= lo) & (sleepers < hi))
            mats = {primitive["material"] for primitive in mesh["primitives"]}
            assert mats & {0, 1} == {0, 1}
            assert (4 in mats) == (kind == "road")
            assert (3 in mats) == (kind == "ground")
            assert (2 in mats) == have_ties
            drawn_rails = []
            for primitive in mesh["primitives"]:
                props = primitive["attributes"]
                pos, p = accessor(doc, raw, props["POSITION"], 3)
                norm, n = accessor(doc, raw, props["NORMAL"], 3)
                colors, c = accessor(doc, raw, props["COLOR_0"], 4)
                ix, i = accessor(doc, raw, primitive["indices"], 1)
                assert p["componentType"] == n["componentType"] == c["componentType"] == 5126
                assert i["componentType"] in (5123, 5125)
                assert len(pos) == len(norm) == len(colors)
                assert np.array_equal(pos.min(axis=0), p["min"]) and np.array_equal(pos.max(axis=0), p["max"])
                assert np.isfinite(pos).all() and np.isfinite(norm).all()
                assert np.isfinite(colors).all() and np.all((colors >= 0) & (colors <= 1))
                assert len(ix) % 3 == 0 and int(ix.max()) < len(pos)
                assert np.max(abs(np.linalg.norm(norm, axis=1) - 1)) <= .001
                assert np.max(np.linalg.norm(pos, axis=1)) * scale <= tile["radius_m"]+1e-4
                if primitive["material"] in (0, 1):
                    drawn_rails.append(pos.astype(float) * scale + origin)
            pworld = np.vstack(drawn_rails)
            for station in (lo, hi):
                intended = rail_end_at(route, station)
                misses = np.min(np.linalg.norm(intended[:, None] - pworld, axis=2), axis=1)
                worst_alignment = max(worst_alignment, float(np.max(misses)))
    assert worst_alignment < 1e-5, worst_alignment
    return {"tiles": len(tiles), "worstRailProfileEndpointAlignmentM": worst_alignment,
            "minimumDryRailHeadClearanceM": qa["minimumDryRailHeadClearanceM"]}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path)
    parser.add_argument("asset_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(validate(args.route, args.asset_dir), indent=2))

"""Audit placed track GLBs against the source route and asset table."""

from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path
from itertools import pairwise
import json
import struct

import numpy as np

from build_mountain_track import GAUGE, Route, marker_scale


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


def crown_at(route, station):
    xyz, right, _, _ = route.at([station])
    offsets = np.array([-GAUGE/2-.030, -GAUGE/2+.030, GAUGE/2-.030, GAUGE/2+.030])
    return xyz + offsets[:, None] * right


def validate(route_file, asset_dir):
    route = Route(json.loads(route_file.read_text()))
    tiles = json.loads((asset_dir / "track_tiles.json").read_text())
    assets = json.loads((asset_dir / "track_assets.json").read_text())
    qa = json.loads((asset_dir / "track_qa.json").read_text())
    assert len(tiles) == len(assets) == len(qa["tiles"])
    assert tiles[0]["start_m"] == 0. and tiles[-1]["end_m"] == route.length
    assert all(a["end_m"] == b["start_m"] for a, b in pairwise(tiles))
    assert len({tile["markerOrdinal"] for tile in tiles}) == len(tiles)
    worst_alignment = 0.
    for tile, asset, report in zip(tiles, assets, qa["tiles"], strict=True):
        assert tile["file"] == asset["assetFile"] == report["assetFile"]
        assert tile["markerOrdinal"] == asset["ordinal"] == report["markerOrdinal"]
        model = asset_dir / tile["file"]
        assert model.stat().st_size == report["bytes"]
        doc, raw, digest = load_file(model)
        assert digest == report["sha256"]
        assert len(doc["meshes"]) == len(report["features"])
        scale = marker_scale(tile["markerOrdinal"])
        origin = np.array(tile["position"])
        assert scale == report["scale"]
        # Drawn rail crowns at every primitive break and tile seam must
        # reconstruct exactly in world coordinates despite changing origins.
        for mesh, chunk in zip(doc["meshes"], report["features"], strict=True):
            mats = {primitive["material"] for primitive in mesh["primitives"]}
            assert mats & {0, 1} == {0, 1}
            assert (4 in mats) == chunk["roadCrossing"]
            assert (3 in mats) == (not chunk["bridge"] and not chunk["roadCrossing"])
            assert (2 in mats) == (not chunk["roadCrossing"])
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
                if primitive["material"] != 0:
                    continue
                pworld = pos.astype(float) * scale + origin
                for station in (chunk["fromM"], chunk["toM"]):
                    intended = crown_at(route, station)
                    misses = np.min(np.linalg.norm(intended[:, None] - pworld[None], axis=2), axis=1)
                    worst_alignment = max(worst_alignment, float(np.max(misses)))
    assert worst_alignment < 5e-5, worst_alignment
    return {"tiles": len(tiles), "worstCrownEndpointAlignmentM": worst_alignment}


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("route", type=Path)
    parser.add_argument("asset_dir", type=Path)
    args = parser.parse_args()
    print(json.dumps(validate(args.route, args.asset_dir), indent=2))

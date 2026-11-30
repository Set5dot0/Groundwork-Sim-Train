"""Fit the original Quarry track kit to a level freight map and bake its colors."""

import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

import numpy as np

from build_assets import (
    append_attribute,
    local_matrix,
    read_accessor,
    read_glb,
    sample_texture,
    texture_image,
    write_glb,
)

# Match the authored quarry track entity in the freight map.
MARKER_SCALE = struct.unpack("<f", struct.pack("<I", 0x3F809000))[0]
RAIL_TOP = 0.2998
# Sample at a scale the vertex mesh can retain. The original loose stones,
# rail profiles and fasteners still supply finer relief as actual geometry.
SAMPLES_PER_TILE = {
    "Weathered rail steel": (2, 8),
    "Seasoned oak sleepers": (10, 2.75),
    "Sawn oak ends": (5, 4),
    "Crushed stone": (6, 6),
}


def split_texture_triangles(triangles, grid):
    """Bisect the longest edge in texture space until the bake can resolve it."""
    ends = np.array([1, 2, 0])
    leaves = []
    while len(triangles):
        edges = (triangles[:, ends, 6:8] - triangles[:, :, 6:8]) * grid
        lengths_sq = (edges * edges).sum(axis=2)
        longest = lengths_sq.argmax(axis=1)
        needs_split = lengths_sq[np.arange(len(longest)), longest] > 2.25
        leaves.append(triangles[~needs_split])
        if not needs_split.any():
            break
        split = triangles[needs_split]
        begin = longest[needs_split]
        row = np.arange(len(split))
        first = split[row, begin]
        second = split[row, (begin + 1) % 3]
        third = split[row, (begin + 2) % 3]
        midpoint = (first + second) * 0.5
        triangles = np.concatenate((
            np.stack((first, midpoint, third), axis=1),
            np.stack((midpoint, second, third), axis=1),
        ))
    return np.concatenate(leaves)


def colored_triangles(doc, data, primitive, material_samples):
    attributes = primitive["attributes"]
    indices = read_accessor(doc, data, primitive["indices"]).astype(np.int64).reshape(-1, 3)
    positions = read_accessor(doc, data, attributes["POSITION"])
    normals = read_accessor(doc, data, attributes["NORMAL"])
    material_index = primitive["material"]
    factor, grid, image, sampler = material_samples[material_index]
    colors = np.ones((len(positions), 4))
    if "COLOR_0" in attributes:
        old_colors = read_accessor(doc, data, attributes["COLOR_0"])
        colors[:, :old_colors.shape[1]] = old_colors
    source_triangles = np.column_stack((positions, normals, colors))[indices]

    # This map is flat at its datum throughout. Buried underside triangles add
    # no visible detail. Leave 1 mm tolerance for map height quantization.
    visible = np.any(source_triangles[:, :, 1] >= -RAIL_TOP - 0.001, axis=1)
    source_triangles = source_triangles[visible]
    if image is not None and len(source_triangles):
        uv = read_accessor(doc, data, attributes["TEXCOORD_0"])[indices[visible]]
        with_uv = np.concatenate((source_triangles[:, :, :6], uv, source_triangles[:, :, 6:]), axis=2)
        baked = split_texture_triangles(with_uv, grid).reshape(-1, 12)
        colors = sample_texture(image, baked[:, 6:8], sampler) * baked[:, 8:] * factor
        return np.column_stack((baked[:, :6], colors)), len(indices), int(visible.sum())
    flat = source_triangles.reshape(-1, 10)
    flat[:, 6:] *= factor
    return flat, len(indices), int(visible.sum())


def material_inputs(doc, data):
    samples = []
    for material in doc["materials"]:
        pbr = material["pbrMetallicRoughness"]
        factor = np.array(pbr.get("baseColorFactor", [1, 1, 1, 1]))
        image = sampler = grid = None
        if "baseColorTexture" in pbr:
            texture_index = pbr["baseColorTexture"]["index"]
            texture = doc["textures"][texture_index]
            sampler = doc["samplers"][texture["sampler"]] if "sampler" in texture else {}
            image = texture_image(doc, data, texture_index)
            grid = SAMPLES_PER_TILE[material["name"]]
        samples.append((factor, grid, image, sampler))
    return samples


def linear_distance_profile(points, centerline):
    """Check the track profile against nearest centerline spans."""
    nearest_distance_sq = np.full(len(points), np.inf)
    offset = np.zeros(len(points))
    for start, end in zip(centerline[:-1], centerline[1:]):
        direction = end - start
        length = np.linalg.norm(direction)
        direction /= length
        delta = points - start
        station = np.clip(delta @ direction, 0.0, length)
        across = direction[0] * delta[:, 1] - direction[1] * delta[:, 0]
        distance = delta - station[:, None] * direction
        distance_sq = (distance * distance).sum(axis=1)
        nearer = distance_sq < nearest_distance_sq
        nearest_distance_sq[nearer] = distance_sq[nearer]
        offset[nearer] = across[nearer]
    return offset


def append_indices(doc, binary, indices, vertex_count):
    binary.extend(b"\0" * (-len(binary) % 4))
    use_short = vertex_count <= 65536
    payload = indices.astype("<u2" if use_short else "<u4").tobytes()
    buffer_view = len(doc["bufferViews"])
    doc["bufferViews"].append({"buffer": 0, "byteOffset": len(binary),
                               "byteLength": len(payload), "target": 34963})
    binary.extend(payload)
    accessor = len(doc["accessors"])
    doc["accessors"].append({"bufferView": buffer_view, "componentType": 5123 if use_short else 5125,
                             "count": len(indices), "type": "SCALAR"})
    return accessor


def bake_route(source, centerline):
    doc, data = read_glb(source)
    material_samples = material_inputs(doc, data)
    outgoing = {
        "asset": {"version": "2.0", "generator": "Quarry track vertex-color bake"},
        "scene": 0, "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Quarry timber track", "mesh": 0}],
        "materials": [], "buffers": [], "bufferViews": [], "accessors": [],
    }
    binary = bytearray()
    batches = [[] for _ in doc["materials"]]
    original_faces = np.zeros(len(batches), dtype=int)
    visible_faces = np.zeros(len(batches), dtype=int)
    cache = {}

    def visit(node_index, parent_transform):
        node = doc["nodes"][node_index]
        transform = parent_transform @ local_matrix(node)
        if "mesh" in node:
            mesh_index = node["mesh"]
            if mesh_index not in cache:
                cache[mesh_index] = [
                    (part["material"], *colored_triangles(doc, data, part, material_samples))
                    for part in doc["meshes"][mesh_index]["primitives"]
                ]
            normal_matrix = np.linalg.inv(transform[:3, :3]).T
            for material, vertices, input_count, visible_count in cache[mesh_index]:
                vertices = vertices.copy()
                vertices[:, :3] = vertices[:, :3] @ transform[:3, :3].T + transform[:3, 3]
                vertices[:, 3:6] = vertices[:, 3:6] @ normal_matrix.T
                batches[material].append(vertices)
                original_faces[material] += input_count
                visible_faces[material] += visible_count
        for child in node.get("children", []):
            visit(child, transform)

    for root in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        visit(root, np.eye(4))

    primitives = []
    statistics = []
    for material, chunks in enumerate(batches):
        vertices = np.concatenate(chunks)
        if not len(vertices):
            continue
        name = doc["materials"][material]["name"]
        if name == "Burnished railhead":
            top = vertices[abs(vertices[:, 1]) < 1e-8, :3]
            offsets = linear_distance_profile(top[:, [0, 2]], centerline)
            assert np.all(abs(abs(offsets) - 0.7175) < 0.038)
            assert min(offsets) < -0.71 and max(offsets) > 0.71
        vertices[:, :3] /= MARKER_SCALE
        lengths = np.linalg.norm(vertices[:, 3:6], axis=1)
        assert not np.any(lengths < 0.5)
        vertices[:, 3:6] /= lengths[:, None]
        vertices[:, 6:] = np.rint(vertices[:, 6:] * 65535) / 65535
        unique, inverse = np.unique(vertices.astype("<f4"), axis=0, return_inverse=True)
        baked_material = {
            key: value for key, value in doc["materials"][material]["pbrMetallicRoughness"].items()
            if key not in ("baseColorFactor", "baseColorTexture", "metallicRoughnessTexture")
        }
        outgoing["materials"].append({"name": name, "pbrMetallicRoughness": baked_material})
        primitives.append({
            "material": len(outgoing["materials"]) - 1,
            "attributes": {
                "POSITION": append_attribute(outgoing, binary, unique[:, :3], "VEC3"),
                "NORMAL": append_attribute(outgoing, binary, unique[:, 3:6], "VEC3"),
                "COLOR_0": append_attribute(outgoing, binary, unique[:, 6:10], "VEC4"),
            },
            "indices": append_indices(outgoing, binary, inverse, len(unique)),
        })
        statistics.append({
            "name": name, "sourceTriangles": int(original_faces[material]),
            "visibleSourceTriangles": int(visible_faces[material]),
            "bakedTriangles": len(vertices) // 3,
            "bakedVertices": len(unique),
            "linearRgbMin": unique[:, 6:9].min(axis=0).tolist(),
            "linearRgbMax": unique[:, 6:9].max(axis=0).tolist(),
        })
    outgoing["meshes"] = [{"name": "Quarry rails, oak sleepers and ballast", "primitives": primitives}]
    outgoing["buffers"] = [{"byteLength": len(binary)}]
    return write_glb(outgoing, binary), statistics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("map", type=Path, help="Freight map with its original procedural route")
    parser.add_argument("kit", type=Path, help="Extracted Quarry_Replacement_Track.zip folder")
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    builder = args.kit / "Tools/Build_Track_Route.py"
    panel = args.kit / "Models/Quarry_Track_6m.glb"
    with TemporaryDirectory(prefix="quarry-rails-") as temp:
        assembled = Path(temp) / "fitted.glb"
        subprocess.run([sys.executable, str(builder), str(args.map), str(panel), str(assembled)], check=True)
        fitted = assembled.read_bytes()
    from zipfile import ZipFile
    with ZipFile(args.map) as archive:
        project = json.loads(archive.read("project.json"))
    line, = project["railways"]["lines"]
    centerline = np.asarray(line["points"])
    result, stats = bake_route(fitted, centerline)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(result)
    audit = {
        "sourcePanelSha256": hashlib.sha256(panel.read_bytes()).hexdigest(),
        "sha256": hashlib.sha256(result).hexdigest(),
        "bytes": len(result),
        "routeLengthM": float(np.linalg.norm(np.diff(centerline, axis=0), axis=1).sum()),
        "gaugeM": line["railway"]["gaugeM"],
        "railTopRelativeToTerrainM": RAIL_TOP,
        "mapEntityPosition": [0, RAIL_TOP, 0],
        "mapEntityScale": MARKER_SCALE,
        "mapEntityRotation": [0, 0, 0],
        "triangles": sum(item["bakedTriangles"] for item in stats),
        "materials": stats,
    }
    args.output.with_suffix(".qa.json").write_text(json.dumps(audit, indent=2) + "\n")
    print(f"{args.output.name} {len(result):,} bytes {audit['triangles']:,} triangles {audit['sha256']}")


if __name__ == "__main__":
    main()

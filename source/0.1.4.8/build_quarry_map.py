"""Add a static Quarry route model to a separate No. 17 freight map."""

import argparse
import copy
import hashlib
import json
from pathlib import Path
import struct
import tempfile
import uuid
from zipfile import ZIP_DEFLATED, ZipFile


MAP_TITLE = "Flat Railway No. 17 Freight - Quarry Track"
MAP_SLUG = "setaname-flat-railway-no-17-freight-quarry-track"
DESCRIPTION = "Drive Quarry No. 17 and its four cars on the custom Quarry track."
SOURCE_MAP_ID = "map-68f458d2-71b7-5904-80c0-aabbf8ab11ca"
SOURCE_MAP_HASH = "5a7781f31b7976176c92084a27b1b59ed5b95613277b28d58cabbe3c1a026b3f"
TRACK_SCALE = struct.unpack("<f", struct.pack("<I", 0x3f809000))[0]
RAIL_TOP_M = 0.2998
TRACK_ASSET_ALIAS = "megacity-vehicles-train-01"


def encode(document):
    return (json.dumps(document, sort_keys=True, indent=2) + "\n").encode()


def content_hash(members):
    digest = hashlib.sha256()
    for data in members.values():
        digest.update(data)
    return digest.hexdigest()


def new_id(prefix, name):
    return f"{prefix}-{uuid.uuid5(uuid.NAMESPACE_URL, f'setaname:groundwork:{name}')}"


def build(source, destination):
    source = source.resolve()
    destination = destination.resolve()
    if source == destination:
        raise ValueError("Choose a new filename for the Quarry Track map.")

    with ZipFile(source) as archive:
        names = archive.namelist()
        if not names or names[0] != "manifest.json" or len(names) != len(set(names)):
            raise ValueError("Expected a map archive with a leading manifest and unique members.")
        entries = [copy.copy(info) for info in archive.infolist()]
        comment = archive.comment
        manifest = json.loads(archive.read(names[0]))
        members = {name: archive.read(name) for name in names[1:]}

    if manifest.get("formatVersion") != 1 or manifest.get("id") != SOURCE_MAP_ID:
        raise ValueError("Use the original Flat Railway No. 17 Freight map.")
    if manifest.get("contentHash") != SOURCE_MAP_HASH or content_hash(members) != SOURCE_MAP_HASH:
        raise ValueError("The source must match the No. 17 freight route used to align the track model.")

    project_entry = manifest["entries"]["project"]
    project = json.loads(members[project_entry])
    identity = {
        "id": new_id("map", MAP_SLUG),
        "name": MAP_TITLE,
        "slug": MAP_SLUG,
        "description": DESCRIPTION,
    }
    manifest.update(identity)
    project.update(identity)

    # The train follows its own pose table. Removing the native line only
    # prevents the stock track renderer from drawing over the custom route.
    project["railways"]["lines"] = []
    project["entities"].append({
        "id": new_id("entity", MAP_SLUG + ":quarry-track"),
        "assetId": TRACK_ASSET_ALIAS,
        "label": "Quarry Track",
        "position": [0.0, RAIL_TOP_M, 0.0],
        "heading": 0.0,
        "rotation": [0.0, 0.0, 0.0],
        "scale": TRACK_SCALE,
        "tags": [],
    })
    manifest["counts"]["railways"] = len(project["railways"]["lines"])
    manifest["counts"]["entities"] = len(project["entities"])
    members[project_entry] = encode(project)
    manifest["contentHash"] = content_hash(members)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".quarry-track-", dir=destination.parent) as directory:
        temporary = Path(directory) / destination.name
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            archive.comment = comment
            archive.writestr(entries[0], encode(manifest), compresslevel=9)
            for entry in entries[1:]:
                archive.writestr(entry, members[entry.filename], compresslevel=9)
        with ZipFile(temporary) as archive:
            assert archive.testzip() is None
            assert content_hash({name: archive.read(name) for name in members}) == manifest["contentHash"]
        temporary.replace(destination)

    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Flat Railway No. 17 Freight map from v0.1.6")
    parser.add_argument("destination", type=Path, help="Output Quarry Track map")
    args = parser.parse_args()
    print(build(args.source, args.destination))

"""Give the 0.1.3.5 train test a separate map identity with a nearby start."""
from pathlib import Path
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED
import hashlib
import json
import sys

source, destination = map(Path, sys.argv[1:])
name = "Flat Railway Drive"
slug = "setaname-flat-railway-drive"
map_id = "map-99d02439-d07d-4a8d-b4c7-0bb5c47c4033"
description = "A flat test world with a controllable locomotive and an on-foot start next to the track."

with ZipFile(source) as archive:
    contents = {info.filename: archive.read(info) for info in archive.infolist() if not info.is_dir()}

def dumps(document):
    return (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()

def content_hash(files):
    sha = hashlib.sha256()
    for name, data in files.items():
        if name != "manifest.json":
            sha.update(data)
    return sha.hexdigest()

manifest = json.loads(contents["manifest.json"])
assert content_hash(contents) == manifest["contentHash"], "unexpected source package hash"
project = json.loads(contents["project.json"])
date = "2026-11-17T00:00:00Z"
for doc in (manifest, project):
    doc.update(name=name, slug=slug, id=map_id, description=description, updatedAt=date)

player = next(spawn for spawn in project["spawns"] if spawn["kind"] == "player")
player["position"] = [3.125, 0, -4.5]
player["label"] = "Locomotive access"
contents["project.json"] = dumps(project)
manifest["contentHash"] = content_hash(contents)
contents["manifest.json"] = dumps(manifest)

with ZipFile(destination, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
    for key, data in contents.items():
        info = ZipInfo(key, (2026, 11, 17, 0, 0, 0))
        archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)

with ZipFile(destination) as archive:
    assert archive.testzip() is None
    assert content_hash({name: archive.read(name) for name in archive.namelist()}) == manifest["contentHash"]
print(destination, manifest["contentHash"])

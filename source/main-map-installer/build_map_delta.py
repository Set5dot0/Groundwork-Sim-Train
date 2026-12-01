"""Create a small railway-only overlay for a locally installed Main Map."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
import math
from pathlib import Path
from dataclasses import dataclass
import struct
import uuid
from zipfile import ZipFile


MAIN_ID = "map-9a76a3b4-af3c-4f3b-aaa3-0c1105a91093"
STOCK_SHA256 = {
    "3e19701655bd26f81b9f7c8634b12ba7d71ca3de34fc8f107189cb5f4c7fad42",
    "7b6952967f08c51c56c0557e05d6a7e257ba46c9bb01a7f9f6953dc638660b1d",
}
HEIGHT_SIZE = 785 * 753 * 4
# Six panels in Fence path 22 overlap the Granite Bend approach.
PERIMETER_FENCE_CLEARANCE_IDS = {
    'entity-586045ac-b1c2-45eb-85ce-88dc1c628858',
    'entity-fa9b924d-28bd-43e8-906e-f016062878cf',
    'entity-7f497fda-c254-4140-a9f4-916eeaad329f',
    'entity-90d802fe-164b-4382-a138-a296f72e546a',
    'entity-19923dc7-5c24-477d-ad63-7132bd82b045',
    'entity-7df4a824-1fa3-4f8d-88ae-5d8bf469e693',
}


@dataclass(frozen=True)
class MapVariant:
    title: str
    slug: str
    destination: str
    description: str

    @property
    def identity(self):
        return {
            'id': 'map-' + str(uuid.uuid5(uuid.NAMESPACE_URL, 'setaname:groundwork:' + self.slug)),
            'name': self.title,
            'slug': self.slug,
            'description': self.description,
        }


VARIANTS = {
    'circle': MapVariant(
        "MAIN MAP v2 - Quarry Railway", "main-map-v2-quarry-railway",
        "main-map-quarry-railway.groundwork-simulator-map",
        "The main valley with an added driveable Quarry No. 17 railway loop.",
    ),
    'mountain': MapVariant(
        "MAIN MAP v2 - Quarry Mountain Railway", "main-map-v2-quarry-mountain-railway",
        "main-map-quarry-mountain-railway.groundwork-simulator-map",
        "The main valley with a railway that follows the grades and bends of the terrain.",
    ),
    'perimeter': MapVariant(
        "MAIN MAP v2 - Perimeter Railway", "main-map-v2-perimeter-railway",
        "main-map-perimeter-railway.groundwork-simulator-map",
        "A railway loop around the north, east, south and west sides of the main map.",
    ),
    'graded': MapVariant(
        "MAIN MAP v2 - Perimeter Railway (Graded)", "main-map-v2-perimeter-railway-graded",
        "main-map-perimeter-railway-graded.groundwork-simulator-map",
        "The full perimeter railway with earth embankments under the raised dry track.",
    ),
    'stops': MapVariant(
        "MAIN MAP v2 - Perimeter Railway (Loading Stops)", "main-map-v2-perimeter-railway-loading-stops",
        "main-map-perimeter-railway-loading-stops.groundwork-simulator-map",
        "The graded perimeter railway with two equipment loading stops and animated steam locomotion.",
    ),
}



def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def skip_space(text, position):
    while text[position] in ' \r\n\t':
        position += 1
    return position


def top_level_spans(text):
    decoder = json.JSONDecoder()
    position = skip_space(text, 0)
    assert text[position] == '{'
    position = skip_space(text, position + 1)
    while text[position] != '}':
        key, key_end = decoder.raw_decode(text, position)
        colon = skip_space(text, key_end)
        assert text[colon] == ':'
        start = skip_space(text, colon + 1)
        if key == 'entities':
            assert text[start] == '['
            at = skip_space(text, start + 1)
            entities = []
            while text[at] != ']':
                item, end = decoder.raw_decode(text, at)
                entities.append((at, end, item['id']))
                at = skip_space(text, end)
                if text[at] == ']':
                    break
                assert text[at] == ','
                at = skip_space(text, at + 1)
            end = at + 1
            yield key, start, end, entities
        else:
            value, end = decoder.raw_decode(text, start)
            yield key, start, end, value
        position = skip_space(text, end)
        if text[position] == '}':
            break
        assert text[position] == ','
        position = skip_space(text, position + 1)


def changes(project, added_entities, remove_ids, identity):
    text = project.decode()
    changes = []
    found = set()

    def add(start, end, new):
        changes.append((start, end, new))

    for key, start, end, value in top_level_spans(text):
        if key in identity:
            found.add(key)
            add(start, end, encode(identity[key]))
        if key != 'entities':
            continue
        removed = {index for index, (_, _, id_) in enumerate(value) if id_ in remove_ids}
        assert len(removed) == len(remove_ids)
        # Append the new entities at the last survivor. This keeps original
        # entities and all their data byte-for-byte, including JSON values.
        retained_indices = [i for i in range(len(value)) if i not in removed]
        assert retained_indices
        group_start = None
        for index in range(len(value) + 1):
            if index in removed:
                if group_start is None:
                    group_start = index
            elif group_start is not None:
                start_pos = value[group_start][0]
                end_pos = value[index][0] if index < len(value) else value[-1][1]
                if index == len(value):
                    start_pos = value[group_start - 1][1]
                add(start_pos, end_pos, b'')
                group_start = None
        tail = value[retained_indices[-1]][1]
        add(tail, tail, b',' + encode(added_entities)[1:-1])
    assert found == set(identity)

    # JSON spans index Unicode characters. Convert all selected boundaries
    # to byte offsets in one linear pass, even for a long corridor.
    positions = sorted({pos for start, end, _ in changes for pos in (start, end)})
    offsets = {}
    previous_char = previous_byte = 0
    for position in positions:
        previous_byte += len(text[previous_char:position].encode('utf-8'))
        offsets[position] = previous_byte
        previous_char = position
    return sorted(((offsets[start], offsets[end], new) for start, end, new in changes),
                  key=lambda item: (item[0], item[1]))


def apply(project, edits):
    output = bytearray()
    cursor = 0
    for start, end, replacement in edits:
        assert cursor <= start <= end <= len(project)
        output.extend(project[cursor:start])
        output.extend(replacement)
        cursor = end
    output.extend(project[cursor:])
    return bytes(output)


def encode_height_delta(member, before, after):
    spans = []
    start = None
    for at in range(0, HEIGHT_SIZE, 4):
        if before[at:at + 4] != after[at:at + 4]:
            if start is None:
                start = at
        elif start is not None:
            spans.append((start, at))
            start = None
    if start is not None:
        spans.append((start, HEIGHT_SIZE))
    if not spans:
        raise ValueError(f'No graded terrain changes in {member}')
    change = {
        'member': member,
        'source_sha256': sha256(before).hexdigest(),
        'result_sha256': sha256(after).hexdigest(),
        'byte_length': len(before),
        'spans': [{'offset': start, 'f32_base64': b64encode(after[start:end]).decode()}
                  for start, end in spans],
    }
    return change, sum((end - start) // 4 for start, end in spans)


def terrain_changes(archive, entries, revised_runtime):
    base_name, runtime_name = entries['baseHeight'], entries['runtimeHeight']
    base, runtime = archive.read(base_name), archive.read(runtime_name)
    if len(base) != HEIGHT_SIZE or len(runtime) != HEIGHT_SIZE or len(revised_runtime) != HEIGHT_SIZE:
        raise ValueError('Height rasters must match the 785 x 753 stock sample grid')
    revised_base = bytearray(base)
    for at in range(0, HEIGHT_SIZE, 4):
        if runtime[at:at + 4] == revised_runtime[at:at + 4]:
            continue
        old_y, = struct.unpack_from('<f', runtime, at)
        new_y, = struct.unpack_from('<f', revised_runtime, at)
        if not math.isfinite(new_y) or new_y <= old_y:
            raise ValueError(f'Expected finite fill-only heights at sample {at // 4}')
        base_y, = struct.unpack_from('<f', base, at)
        struct.pack_into('<f', revised_base, at, base_y + (new_y - old_y))
    payloads = {base_name: revised_base, runtime_name: revised_runtime}
    serialized = []
    for member, original in ((base_name, base), (runtime_name, runtime)):
        edit, cells = encode_height_delta(member, original, payloads[member])
        serialized.append(edit)
        print(f'{member}: {cells} raised samples in {len(edit["spans"])} runs')
    return payloads, serialized


def build(archive_path, route_entities, destination, route=None, runtime_height=None):
    details = json.loads(route_entities.read_text())
    from_entities = details.get('route_variant')
    if route is not None and from_entities is not None and route != from_entities:
        raise ValueError(f"Route selection {route!r} disagrees with the {from_entities!r} entities")
    route = route or from_entities or 'perimeter'
    variant = VARIANTS[route]
    if (route in ('graded', 'stops')) != (runtime_height is not None):
        raise ValueError('A revised runtime height raster is required for the graded and loading-stop routes')
    identity = variant.identity
    archive_sha = sha256(archive_path.read_bytes()).hexdigest()
    if archive_sha not in STOCK_SHA256:
        raise ValueError(f"Unsupported stock map archive SHA-256: {archive_sha}")
    add_entities = details['entities']
    removals = set(details['remove_entity_ids'])
    with ZipFile(archive_path) as archive:
        order = archive.namelist()
        assert order[0] == 'manifest.json' and order.count('project.json') == 1
        manifest = json.loads(archive.read('manifest.json'))
        assert manifest['id'] == MAIN_ID and manifest['name'] == "MAIN MAP v2"
        project = archive.read('project.json')
        previous = json.loads(project)
        for entity in previous['entities']:
            id_, asset = entity['id'], entity['assetId']
            if id_ not in removals or asset.startswith(
                ('stylized-tree-', 'new-tree-', 'forest-stick-', 'swiggly-', 'cartoon-plant-',
                 'stone-small-', 'rock-plus-small-')
            ):
                continue
            if route in ('perimeter', 'graded', 'stops') and id_ in PERIMETER_FENCE_CLEARANCE_IDS and asset.startswith('fence-'):
                continue
            raise ValueError(f'The {route} route cannot clear {asset} ({id_})')
        edits = changes(project, add_entities, removals, identity)
        updated = apply(project, edits)
        actual = json.loads(updated)
        expected = dict(previous)
        expected.update(identity)
        expected['entities'] = [row for row in previous['entities'] if row['id'] not in removals] + add_entities
        assert expected == actual
        assert len({e['id'] for e in actual['entities']}) == len(actual['entities'])
        terrain, terrain_edits = ({}, [])
        if runtime_height is not None:
            terrain, terrain_edits = terrain_changes(archive, manifest['entries'], runtime_height.read_bytes())
        source_hash, result_hash = sha256(), sha256()
        for name in order[1:]:
            data = archive.read(name)
            source_hash.update(data)
            result_hash.update(updated if name == 'project.json' else terrain.get(name, data))
        assert source_hash.hexdigest() == manifest['contentHash']
        manifest.update(identity)
        manifest['counts']['entities'] = len(actual['entities'])
        manifest['contentHash'] = result_hash.hexdigest()
    delta = {
        'source_archive_sha256': archive_sha,
        'project_member': 'project.json',
        'project_sha256': sha256(project).hexdigest(),
        'replacements': [
            {'offset': start, 'remove': end - start, 'utf8_base64': b64encode(new).decode()}
            for start, end, new in edits
        ],
        'manifest_utf8_base64': b64encode(encode(manifest)).decode(),
        'destination_file': variant.destination,
        'result_content_sha256': result_hash.hexdigest(),
    }
    if terrain_edits:
        delta['terrain_replacements'] = terrain_edits
    destination.write_text(json.dumps(delta, indent=2) + '\n')
    print(f"Overlay adds {len(add_entities)} railway entities and clears {len(removals)} scenery entities.")
    print(f"Result content SHA-256 {result_hash.hexdigest()}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main_map', type=Path)
    parser.add_argument('route_entities', type=Path)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--route', choices=VARIANTS)
    parser.add_argument('--runtime-height', type=Path)
    args = parser.parse_args()
    build(args.main_map, args.route_entities, args.destination, args.route, args.runtime_height)

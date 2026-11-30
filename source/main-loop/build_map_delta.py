"""Create a small railway-only overlay for a locally installed Main Map."""

import argparse
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import uuid
from zipfile import ZipFile


MAIN_ID = "map-9a76a3b4-af3c-4f3b-aaa3-0c1105a91093"
TITLE = "MAIN MAP v2 - Quarry Railway"
SLUG = "main-map-v2-quarry-railway"
DESTINATION = "main-map-quarry-railway.groundwork-simulator-map"
IDENTITY = {
    'id': 'map-' + str(uuid.uuid5(uuid.NAMESPACE_URL, 'setaname:groundwork:' + SLUG)),
    'name': TITLE,
    'slug': SLUG,
    'description': "The main valley with an added driveable Quarry No. 17 railway loop.",
}


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def byte_position(text, position):
    return len(text[:position].encode())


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


def changes(project, added_entities, remove_ids):
    text = project.decode()
    changes = []
    found = set()

    def add(start, end, new):
        changes.append((byte_position(text, start), byte_position(text, end), new))

    for key, start, end, value in top_level_spans(text):
        if key in IDENTITY:
            found.add(key)
            add(start, end, encode(IDENTITY[key]))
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
    assert found == set(IDENTITY)
    return sorted(changes, key=lambda item: (item[0], item[1]))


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


def build(archive_path, route_entities, destination):
    details = json.loads(route_entities.read_text())
    add_entities = details['entities']
    removals = set(details['remove_entity_ids'])
    with ZipFile(archive_path) as archive:
        order = archive.namelist()
        assert order[0] == 'manifest.json' and order.count('project.json') == 1
        manifest = json.loads(archive.read('manifest.json'))
        assert manifest['id'] == MAIN_ID and manifest['name'] == "MAIN MAP v2"
        project = archive.read('project.json')
        previous = json.loads(project)
        assert all(e['id'] not in removals or e['assetId'].startswith(
            ('stylized-tree-', 'new-tree-', 'forest-stick-', 'swiggly-', 'cartoon-plant-', 'stone-small-'))
            for e in previous['entities'])
        edits = changes(project, add_entities, removals)
        updated = apply(project, edits)
        actual = json.loads(updated)
        expected = dict(previous)
        expected.update(IDENTITY)
        expected['entities'] = [row for row in previous['entities'] if row['id'] not in removals] + add_entities
        assert expected == actual
        assert len({e['id'] for e in actual['entities']}) == len(actual['entities'])
        source_hash, result_hash = sha256(), sha256()
        for name in order[1:]:
            data = archive.read(name)
            source_hash.update(data)
            result_hash.update(updated if name == 'project.json' else data)
        assert source_hash.hexdigest() == manifest['contentHash']
        manifest.update(IDENTITY)
        manifest['counts']['entities'] = len(actual['entities'])
        manifest['contentHash'] = result_hash.hexdigest()
    delta = {
        'source_archive_sha256': sha256(archive_path.read_bytes()).hexdigest(),
        'project_member': 'project.json',
        'project_sha256': sha256(project).hexdigest(),
        'replacements': [
            {'offset': start, 'remove': end - start, 'utf8_base64': b64encode(new).decode()}
            for start, end, new in edits
        ],
        'manifest_utf8_base64': b64encode(encode(manifest)).decode(),
        'destination_file': DESTINATION,
        'result_content_sha256': result_hash.hexdigest(),
    }
    destination.write_text(json.dumps(delta, indent=2) + '\n')
    print(f"Overlay adds {len(add_entities)} railway entities and clears {len(removals)} scenery entities.")
    print(f"Result content SHA-256 {result_hash.hexdigest()}")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('main_map', type=Path)
    parser.add_argument('route_entities', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    build(args.main_map, args.route_entities, args.destination)

"""Keep the Windows patch manifest small by storing its verified binary tails."""

from hashlib import sha256
import json
from pathlib import Path
import sys


def split(path):
    spec = json.loads(path.read_text(encoding='utf-8'))
    assert spec['gameVersion'] in ('0.1.4.7', '0.1.4.8')
    for variant in spec['variants']:
        kind = variant['kind']
        assert kind in ('original', 'menu-selector')
        tail = bytes.fromhex(variant.pop('append'))
        name = f'Rail_Patch_Tail_{kind}.bin'
        (path.parent / name).write_bytes(tail)
        variant['appendFile'] = name
        variant['appendSha256'] = sha256(tail).hexdigest()
    path.write_text(json.dumps(spec, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    split(Path(sys.argv[1]))

"""Check exact payload assembly and reversal with the installer's modelPart rules."""
import argparse
import hashlib
import json
from pathlib import Path


def sha(data):
    return hashlib.sha256(data).hexdigest()


def payload_from_manifest(spec, variant, root):
    assets = spec.get('assets') or ([spec] if spec.get('assetFile') else [])
    models = [(root/asset['assetFile']).read_bytes() for asset in assets]
    assert all(sha(model)==asset['assetSha256'] for model,asset in zip(models,assets))
    parts = variant.get('modelParts')
    if parts is None:
        parts = ([{'assetIndex':0,'offsetInPayload':variant['modelOffsetInPayload']}]
                 if models else [])
    parts = sorted(parts,key=lambda part:part['offsetInPayload'])
    assert sorted(part['assetIndex'] for part in parts)==list(range(len(models)))
    if 'appendFile' in variant:
        name = variant['appendFile']
        assert name in ('Rail_Patch_Tail_original.bin', 'Rail_Patch_Tail_menu-selector.bin')
        tail = (root/name).read_bytes()
        assert tail and sha(tail) == variant['appendSha256']
    else:
        tail = bytes.fromhex(variant['append'])
    size = len(tail)+sum(map(len,models))
    payload = bytearray(size)
    written = consumed = 0
    for part in parts:
        offset = part['offsetInPayload']
        model = models[part['assetIndex']]
        gap = offset-written
        assert 0<=gap<=len(tail)-consumed
        assert offset<=size-len(model)
        payload[written:offset]=tail[consumed:consumed+gap]
        payload[offset:offset+len(model)]=model
        consumed+=gap
        written=offset+len(model)
    payload[written:]=tail[consumed:]
    assert len(payload)==size
    return payload


def check(root, game):
    spec = json.loads((root/'Rail_Patch_Data.json').read_text())
    data = game.read_bytes()
    before_hash = sha(data)
    variant = next(v for v in spec['variants'] if v['inputSha256']==before_hash)
    payload = payload_from_manifest(spec,variant,root)
    insert = variant.get('insertOffset',len(data))
    output = bytearray(data)
    for change in variant['changes']:
        offset=change['offset']
        before,after=(bytes.fromhex(change[key]) for key in ('before','after'))
        assert len(before)==len(after)
        assert output[offset:offset+len(before)]==before
        output[offset:offset+len(after)]=after
    output[insert:insert]=payload
    assert len(output)==variant['outputSize']
    assert sha(output)==variant['outputSha256']
    del output[insert:insert+len(payload)]
    for change in variant['changes']:
        offset=change['offset']
        before,after=(bytes.fromhex(change[key]) for key in ('before','after'))
        assert output[offset:offset+len(after)]==after
        output[offset:offset+len(before)]=before
    assert sha(output)==before_hash
    print(f'PASS exact {len(spec.get("assets",[]))}-model Windows payload assembly and reversal for {variant["kind"]}.')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('game',type=Path)
    args=parser.parse_args()
    check(args.root,args.game)

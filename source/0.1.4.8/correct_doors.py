"""Correct only the v0.2.5 caboose door pivots, poses and small hinge details."""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path

import numpy as np

from build_assets import append_attribute, compact_buffers, read_accessor, read_glb, write_glb
from build_animated_assets import asset_document, scale, world_matrices


HERE = Path(__file__).resolve().parent
SOURCE_SHA = '490c1895d2b8bd89a082c6e298ed6c7d11792e655ec834247e95b3812e463d5a'
BODY_SHA = '25ecd3f9ee18ee764d909b64596e54136e23f7ec9a0daa1bde151ec9752bf701'
C = np.array([[0., 0., -1.], [0., 1., 0.], [1., 0., 0.]])


def sha(value):
    return hashlib.sha256(value).hexdigest()


class Parts:
    def __init__(self):
        self.triangles = []

    def triangle(self, a, b, c):
        self.triangles.append([a, b, c])

    def quad(self, a, b, c, d):
        self.triangle(a, b, c)
        self.triangle(a, c, d)

    def box(self, low, high):
        x0, y0, z0 = low
        x1, y1, z1 = high
        points = [(x0,y0,z0),(x1,y0,z0),(x1,y1,z0),(x0,y1,z0),
                  (x0,y0,z1),(x1,y0,z1),(x1,y1,z1),(x0,y1,z1)]
        for a,b,c,d in [(0,3,2,1),(4,5,6,7),(0,1,5,4),(3,7,6,2),(0,4,7,3),(1,2,6,5)]:
            self.quad(points[a], points[b], points[c], points[d])

    def cylinder_y(self, y0, y1, x, z, radius, segments=12):
        for index in range(segments):
            a = index * 2 * math.pi / segments
            b = (index + 1) * 2 * math.pi / segments
            p = (x + radius*math.cos(a), y0, z + radius*math.sin(a))
            q = (x + radius*math.cos(b), y0, z + radius*math.sin(b))
            r = (q[0], y1, q[2])
            s = (p[0], y1, p[2])
            self.quad(p, s, r, q)
            self.triangle((x,y0,z), p, q)
            self.triangle((x,y1,z), r, s)


def material_index(document, name):
    return next(i for i, material in enumerate(document['materials']) if material['name'] == name)


def material_color(document, binary, material):
    for mesh in document['meshes']:
        for primitive in mesh['primitives']:
            if primitive['material'] == material:
                return read_accessor(document, binary, primitive['attributes']['COLOR_0'])[0]
    raise ValueError(material)


def add_mesh(document, binary, name, parts, material, color, parent):
    triangles = np.asarray(parts.triangles, dtype=float)
    normals = np.cross(triangles[:,1]-triangles[:,0], triangles[:,2]-triangles[:,0])
    norm = np.linalg.norm(normals, axis=1)
    assert np.all(norm > 1e-12)
    normals /= norm[:,None]
    positions = triangles.reshape(-1,3)
    attributes = {
        'POSITION': append_attribute(document, binary, positions, 'VEC3'),
        'NORMAL': append_attribute(document, binary, np.repeat(normals,3,axis=0), 'VEC3'),
        'COLOR_0': append_attribute(document, binary, np.tile(color,(len(positions),1)), 'VEC4'),
    }
    mesh = len(document['meshes'])
    document['meshes'].append({'name':name,'primitives':[{'attributes':attributes,'material':material,'mode':4}]})
    node = len(document['nodes'])
    document['nodes'].append({'name':name,'mesh':mesh})
    document['nodes'][parent].setdefault('children',[]).append(node)
    return node, len(triangles)


def fingerprint_animations(document, binary):
    data = []
    for animation in document.get('animations',[]):
        for channel in animation['channels']:
            sampler = animation['samplers'][channel['sampler']]
            data.append([channel['target'], read_accessor(document,binary,sampler['input']).tolist(),
                         read_accessor(document,binary,sampler['output']).tolist()])
    return sha(json.dumps(data,separators=(',',':')).encode())


def footprints(document, binary, leaves):
    matrices = world_matrices(document)
    result = []
    for leaf in leaves:
        points = []

        def visit(index):
            node = document['nodes'][index]
            if 'mesh' in node:
                matrix = matrices[index]
                for primitive in document['meshes'][node['mesh']]['primitives']:
                    p = read_accessor(document,binary,primitive['attributes']['POSITION'])
                    p = p @ matrix[:3,:3].T + matrix[:3,3]
                    points.append(p)
            for child in node.get('children',[]):
                visit(child)

        visit(leaf)
        p = np.vstack(points)
        pivot = matrices[leaf][:3,3]
        result.append({'name':document['nodes'][leaf]['name'],'pivot':pivot.tolist(),
                       'minimum':p.min(0).tolist(),'maximum':p.max(0).tolist(),
                       'projectedXZ':np.unique(p[:,[0,2]],axis=0).tolist()})
    return result


def build(source, config):
    assert sha(source) == SOURCE_SHA
    original, original_binary = read_glb(source)
    document = copy.deepcopy(original)
    binary = bytearray(original_binary[:original['buffers'][0]['byteLength']])
    gunmetal = material_index(document,'gunmetal')
    dark_edge = material_index(document,'C22 edge rail')
    colors = {index:material_color(original,original_binary,index) for index in [gunmetal,dark_edge]}
    leaf_ids = []
    new_triangles = 0
    for end in ['front','rear']:
        node_index = next(i for i,node in enumerate(document['nodes']) if node.get('name') == 'C22 '+end+' door leaf')
        leaf_ids.append(node_index)
        node = document['nodes'][node_index]
        normal_sign = 1 if end == 'front' else -1
        free_sign = -normal_sign
        node['translation'][0] = normal_sign * config[end]['hingeDepth']
        angle = math.radians(config[end]['angleDegrees'])
        node['rotation'] = [0,math.sin(angle/2),0,math.cos(angle/2)]
        leaf = Parts()
        edge = Parts()
        # Thin dark binding on the original free edge makes the door thickness
        # legible, without covering either painted face or clear window.
        z = free_sign * .735
        edge.box((-.038,.052,z-.004),(.038,1.714,z+.004))
        _, count = add_mesh(document,binary,'C22 '+end+' dark green door edge',edge,dark_edge,colors[dark_edge],node_index)
        new_triangles += count
        for y in [.24,.86,1.49]:
            # A real vertical pin at the jamb is shared by its rotating straps.
            leaf.cylinder_y(y-.05,y+.05,0,0,.013)
            z0,z1 = sorted([free_sign*.014,free_sign*.110])
            leaf.box((-.042,y-.022,z0),(.042,y+.022,z1))
        _, count = add_mesh(document,binary,'C22 '+end+' door edge and hinge straps',leaf,gunmetal,colors[gunmetal],node_index)
        new_triangles += count
        jamb = Parts()
        source_x = normal_sign * config[end]['hingeDepth']
        source_z = normal_sign * .360
        for y in [.24,.86,1.49]:
            # Plates join the pin to the original casing face. These remain
            # stationary while the leaf opens around the original jamb side.
            x0,x1 = sorted([normal_sign*2.257, source_x])
            z0,z1 = sorted([source_z + normal_sign*.008, source_z + normal_sign*.090])
            jamb.box((x0,1.24+y-.031,z0),(x1,1.24+y+.031,z1))
        _, count = add_mesh(document,binary,'C22 '+end+' fixed hinge mounting plates',jamb,gunmetal,colors[gunmetal],0)
        new_triangles += count
    document['buffers'][0]['byteLength'] = len(binary)
    document,binary,_ = compact_buffers(document,binary)
    output = write_glb(document,binary)
    final, final_binary = read_glb(output)
    assert fingerprint_animations(original,original_binary) == fingerprint_animations(final,final_binary)
    assert original['materials'] == final['materials']
    # Original mesh arrays (including headers, flooring, glass and artwork)
    # are entirely unchanged. Only the two leaf node transforms are edited.
    for old_mesh,new_mesh in zip(original['meshes'],final['meshes']):
        assert len(old_mesh['primitives']) == len(new_mesh['primitives'])
        for old,new in zip(old_mesh['primitives'],new_mesh['primitives']):
            assert old['material'] == new['material']
            for attribute in old['attributes']:
                assert np.array_equal(read_accessor(original,original_binary,old['attributes'][attribute]),
                                      read_accessor(final,final_binary,new['attributes'][attribute]))
            if 'indices' in old:
                assert np.array_equal(read_accessor(original,original_binary,old['indices']),
                                      read_accessor(final,final_binary,new['indices']))
    return output, {'originalMeshArraysMaterialsAndAnimationsUnchanged':True,
                    'addedTriangles':new_triangles,'doorFootprints':footprints(final,final_binary,leaf_ids),
                    'configuration':config,'wheelAnimationFingerprint':fingerprint_animations(final,final_binary)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source',type=Path,default=Path('caboose-work/mod'))
    parser.add_argument('--output',type=Path,default=HERE/'output')
    parser.add_argument('--config',type=Path,default=HERE/'door_configuration.json')
    args = parser.parse_args()
    assert sha((args.source/'Caboose_Body.glb').read_bytes()) == BODY_SHA
    config = json.loads(args.config.read_text())
    data,qa = build((args.source/'Caboose.glb').read_bytes(),config)
    args.output.mkdir(parents=True,exist_ok=True)
    (args.output/'Caboose.glb').write_bytes(data)
    document,binary = read_glb(data)
    selected = [i for i,node in enumerate(document['nodes']) if 'mesh' in node and 'axle' not in node['name'].lower()]
    body,_,error = asset_document(document,binary,selected,scale(36)/scale(84))
    (args.output/'Caboose_Body.glb').write_bytes(body)
    assets = [{'assetFile':name,'assetPath':path,'assetSha256':sha(value),'bytes':len(value)} for name,path,value in [
        ('Caboose.glb','models/map/quarry/no17-caboose.glb',data),
        ('Caboose_Body.glb','models/map/quarry/anim_caboose_body.glb',body)]]
    manifest = {'schema':1,'sourceSha256':SOURCE_SHA,'sourceBodySha256':BODY_SHA,'assets':assets,
                'configuration':config,'glassMaterial':'quarry_caboose_clear_glass',
                'legacyWheelPivotsAndClipsPreserved':True,'physicalScale':scale(36),'bodyMarkerScale':scale(84)}
    qa['bodyMaximumVertexRoundingErrorM'] = error
    (HERE/'door_assets.json').write_text(json.dumps(manifest,indent=2)+'\n')
    (HERE/'door_assets.qa.json').write_text(json.dumps(qa,indent=2)+'\n')
    print(json.dumps(manifest,indent=2))


if __name__ == '__main__':
    main()

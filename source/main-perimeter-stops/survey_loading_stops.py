"""Build two native equipment aprons and side-dock anchors along the graded perimeter railway."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from zipfile import ZipFile

import numpy as np
from scipy.ndimage import distance_transform_edt, map_coordinates
from scipy.spatial import cKDTree

SOURCE = Path(__file__).resolve().parents[1]
ROOT = SOURCE.parent
sys.path.insert(0, str(SOURCE / '0.1.4.7'))
from build_loop_pose import axle_pose, marker, track_points


STOCK = ROOT / 'main-map.groundwork-simulator-map'
GRADED_SOURCE = ROOT / 'build/graded/runtime-height.f32'
GRADED_ROUTE = ROOT / 'build/graded/native_graded_route.json'
MODELS = SOURCE / '0.1.4.7/asset_metadata.json'
GEOMETRY = SOURCE / '0.1.4.7/motion_geometry_qa.json'
LAND_MASK_DISTANCE = math.sqrt(2) + .01
RAIL_NATIVE_GUARD = 3.10
DOCK_INNER_X = 1.72
FLATBED_DECK = 1.29
DOCK_STEP = .045
PAD = (3.15, 13.4, -8., 8.)
PAD_FEATHER = 4.3
ROAD_HALF_WIDTH = 2.9
ROAD_FEATHER = 4.3
PHASE_PER_M = 100_000


def sample(raster, coords, origin, order=1):
    coords = np.asarray(coords)
    query = np.moveaxis(coords - origin, -1, 0)[::-1]
    return map_coordinates(raster, query, order=order, mode='nearest')


def smooth(weight):
    value = np.clip(weight, 0., 1.)
    return value * value * (3 - 2 * value)


def sites(route, geometry, models):
    travel = np.asarray(route['points'])
    travel = np.vstack((travel, travel[:1]))
    distance = np.r_[0., np.cumsum(np.linalg.norm(np.diff(travel, axis=0), axis=1))]
    plan = np.r_[route['stations_m'], route['length_m']]
    _, on_track = track_points(route)
    flatbed = models['Flatbed.glb']['nativeGeometry']
    scale = marker(2, 0x3F824000)
    axles = [axle['position'][2] * scale for axle in flatbed['axles']]
    offset = geometry['carOffsetsM'][2] - 2 * route['extraCouplerGapM']
    early_freight = route['startM'] + offset
    positions = [
        ('west', 'West Siding Loading Stop', early_freight, (10.2, -7.0), (15., -31.)),
        ('east', 'East Ridge Loading Stop', np.interp(776., plan, distance), (9., 7.0), (6.5, 22.)),
    ]
    output = []
    for slug, name, metres, road_start, road_end in positions:
        x, y, z, qx, qy, qz, qw, heading = axle_pose(on_track, metres, axles)
        along = 2 * (qy * qz - qw * qx)
        pitch = -math.asin(along)
        outfacing = [-math.cos(heading), math.sin(heading)]
        forward = [math.sin(heading), math.cos(heading)]
        deck = y + FLATBED_DECK * scale * math.cos(pitch)
        loco = float(metres - offset)
        output.append({
            'id': slug, 'name': name, 'side': 'left', 'position': [x,y,z],
            'heading': heading, 'pitch': pitch, 'scale': scale,
            'pose': {'xyz': [x,y,z], 'rotation': [qx,qy,qz,qw], 'heading': heading,
                     'pitch': pitch, 'scale': scale},
            'outward_xz': outfacing, 'forward_xz': forward,
            'route_plan_m': float(np.interp(metres, distance, plan)),
            'flatbed_arclength_m': float(metres), 'locomotive_arclength_m': loco,
            'locomotive_phase': round(loco * PHASE_PER_M),
            'dock': {'top_y': deck - DOCK_STEP, 'physics_deck_center_y': deck,
                     'along_grade': -math.tan(pitch), 'inner_edge_local_x': DOCK_INNER_X,
                     'platform_start_local_x': 2.55, 'platform_end_local_x': 6.0,
                     'platform_half_length_m': 5.4, 'native_pad_bounds_local': list(PAD)},
            'approach': {'start_local_xz': list(road_start), 'end_local_xz': list(road_end),
                         'travel_width_m': ROAD_HALF_WIDTH * 2},
        })
    return output


def world_coords(site, uv):
    xy = np.asarray(site['pose']['xyz'])[[0, 2]]
    uv = np.asarray(uv)
    return xy + uv[..., 0, None] * site['outward_xz'] + uv[..., 1, None] * site['forward_xz']


def local_coords(site, xz):
    xy = np.asarray(site['pose']['xyz'])[[0, 2]]
    relative = xz - xy
    return relative @ site['outward_xz'], relative @ site['forward_xz']


def rectangle_outside(u, v, bounds):
    a, b, c, d = bounds
    along_u = np.maximum(np.maximum(a - u, u - b), 0.)
    along_v = np.maximum(np.maximum(c - v, v - d), 0.)
    return np.hypot(along_u, along_v)


def ramp_advance(position, road_length, easing):
    distance = np.clip(position, 0, road_length)
    return np.where(
        distance < easing, distance ** 2 / (2 * easing),
        np.where(distance > road_length - easing,
                 road_length - easing - (road_length - distance) ** 2 / (2 * easing),
                 distance - easing / 2)
    ) / (road_length - easing)


def grading(site, base, grid, origin):
    u, v = local_coords(site, grid)
    apron_top = site['dock']['top_y']
    apron_pitch = site['dock']['along_grade']
    pad_center = apron_top + apron_pitch * v
    pad_outside = rectangle_outside(u, v, PAD)
    pad_weight = 1 - smooth(pad_outside / PAD_FEATHER)
    # Keep the static dock lip near the cars while the drivable native apron
    # and the rail collision envelope remain separated by stock terrain.
    inside_border = smooth((u - RAIL_NATIVE_GUARD) / .65)
    pad_rise = np.maximum(pad_center - base, 0) * pad_weight * inside_border

    start = np.asarray(site['approach']['start_local_xz'])
    end = np.asarray(site['approach']['end_local_xz'])
    road_dir = end - start
    length = float(np.linalg.norm(road_dir))
    road_dir /= length
    normal = np.array([-road_dir[1], road_dir[0]])
    planar = np.stack([u - start[0], v - start[1]], axis=-1)
    progress = planar @ road_dir
    transverse = abs(planar @ normal)
    ramp_start_y = apron_top + apron_pitch * start[1]
    mouth_check = world_coords(site, end + np.array([-2., -1., 0., 1., 2.])[:, None] * normal)
    ramp_end_y = float(np.median(sample(base, mouth_check, origin)))
    easing = 2.1
    ramp_center = ramp_start_y + (ramp_end_y - ramp_start_y) * ramp_advance(progress, length, easing)
    paved = np.clip(transverse - ROAD_HALF_WIDTH, 0., np.inf)
    ramp_weight = 1 - smooth(paved / ROAD_FEATHER)
    end_feather = 1 - smooth((progress - (length - 2.)) / 4.7)
    start_feather = smooth((progress + 2.) / 2.)
    ramp_rise = np.maximum(ramp_center - base, 0) * ramp_weight * end_feather * start_feather * inside_border
    lift = np.maximum(pad_rise, ramp_rise)
    centerline = np.linspace(start, end, max(6, round(length/2)))
    cl_world = world_coords(site, centerline)
    cl_y = ramp_start_y + (ramp_end_y-ramp_start_y) * ramp_advance(
        np.linspace(0, length, len(centerline)), length, easing)
    site['approach'].update({
        'length_m': length, 'maximum_designed_grade': abs(ramp_start_y-ramp_end_y)/(length-easing),
        'design_end_y': ramp_end_y, 'centerline_world_xyz': np.c_[cl_world[:,0], cl_y, cl_world[:,1]].tolist(),
        'mouth_world_xz': world_coords(site, end).tolist(),
    })
    return lift, u, v, pad_outside, progress, transverse, normal


def read_stock(path):
    with ZipFile(path) as archive:
        manifest = json.loads(archive.read('manifest.json'))
        project = json.loads(archive.read(manifest['entries']['project']))
        dims=manifest['dimensions']
        shape=dims['pointsZ'],dims['pointsX']
        origin=np.asarray([dims['originX'],dims['originZ']])
        def raster(key, dtype):
            return np.frombuffer(archive.read(manifest['entries'][key]),dtype).reshape(shape)
        water = raster('waterDepth','<f4') > .001
        asphalt = (raster('runtimeSurface','u1') == 3) | (raster('baseSurface','u1') == 3)
        protected = raster('protectedMask','u1') != 0
        return shape, origin, project, water, asphalt, protected


def build(stock, runtime, route_path, output):
    route = json.loads(route_path.read_text())
    shape, origin, project, water, asphalt, protected = read_stock(stock)
    source_bytes=runtime.read_bytes()
    assert sha256(source_bytes).hexdigest() == route['graded_runtime_height_sha256']
    source=np.frombuffer(source_bytes, '<f4').reshape(shape)
    markers = sites(route, json.loads(GEOMETRY.read_text()), json.loads(MODELS.read_text()))
    axis=cKDTree(np.asarray(route['points'])[:,[0,2]])
    z,x=np.indices(shape)
    grid=np.stack([x+origin[0],z+origin[1]],axis=-1)
    danger=distance_transform_edt(~(water | asphalt | protected)) <= LAND_MASK_DISTANCE
    result=source.copy()
    old_removed={row['id'] for row in route['vegetation_clearance']}
    removable=('new-tree-','stylized-tree-','swiggly-','forest-stick-','cartoon-plant-',
               'stone-small-','rock-plus-small-')
    cleared=[]
    for site in markers:
        lift,u,v,outside,progress,transverse,ramp_normal=grading(site, source, grid, origin)
        changed = lift >= .008
        changed[changed] &= axis.query(grid[changed])[0] > RAIL_NATIVE_GUARD
        assert not (changed & danger).any()
        cells=grid[changed]
        tree=cKDTree(cells)
        for obj in project['entities'] + project['spawns']:
            if obj['id'] in old_removed:
                continue
            x,_,z=obj['position']
            if tree.query([x,z])[0] > 4.:
                continue
            asset=obj.get('assetId','')
            if not asset.startswith(removable):
                assert tree.query([x,z])[0] > 2.35, (site['id'],obj.get('label'),asset)
                continue
            a,b=local_coords(site,np.array([[x,z]]))
            if rectangle_outside(a,b,PAD)[0] > 3.1 and tree.query([x,z])[0] > 1.5:
                continue
            old_removed.add(obj['id'])
            cleared.append({'id':obj['id'],'asset':asset,'stop':site['id']})
        for zone in project['zones']:
            if zone['shape'] == 'circle':
                assert tree.query(zone['center'])[0] > zone['radiusM']+1.
            else:
                bounds=np.asarray(zone['points'])
                assert ((cells.max(0)<bounds.min(0)-1) | (cells.min(0)>bounds.max(0)+1)).any()
        result[changed]=(source[changed]+lift[changed]).astype('<f4')
        site['earthwork']={
            'changed_height_cells':int(changed.sum()), 'maximum_raise_m':float(lift[changed].max()),
            'fill_m3_estimate':float(lift[changed].sum(dtype=np.float64)),
            'nearest_rail_m_at_modified_cell':float(axis.query(cells)[0].min()),
        }
        cl = np.array(site['approach']['centerline_world_xyz'])
        check_t = np.linspace(0,1,181)
        ramp_start = np.asarray(site['approach']['start_local_xz'])
        ramp_end = np.asarray(site['approach']['end_local_xz'])
        ramp_center = np.outer(1-check_t,ramp_start) + np.outer(check_t,ramp_end)
        locals_ = ramp_center[None] + np.array([-1.9,0,1.9])[:,None,None]*ramp_normal
        world=world_coords(site,locals_)
        drive_surface=sample(result,world,origin)
        run=np.linalg.norm(np.diff(world,axis=1),axis=-1)
        grade=abs(np.diff(drive_surface,axis=1))/run
        site['approach']['maximum_checked_running_grade']=float(grade.max())
        cl[:,1]=sample(result,cl[:,[0,2]],origin)
        site['approach']['centerline_world_xyz']=cl.tolist()
        exercise=world_coords(site,np.stack(np.meshgrid(np.arange(5.,11.1,.25),np.arange(-5.2,5.21,.25)),axis=-1))
        verified=sample(result,exercise,origin)
        _, along=local_coords(site,exercise)
        err=verified-(site['dock']['top_y']+along*site['dock']['along_grade'])
        site['earthwork']['max_native_loading_apron_deviation_m']=float(abs(err).max())
    assert not np.any(result < source)
    assert not np.any((result!=source) & danger)
    output.mkdir(parents=True,exist_ok=True)
    bytes_=result.astype('<f4',copy=False).tobytes()
    raster_hash=sha256(bytes_).hexdigest()
    (output/'runtime-height.f32').write_bytes(bytes_)
    data={
        'source_runtime_sha256':sha256(source_bytes).hexdigest(), 'result_runtime_sha256':raster_hash,
        'route_length_m':route['length_3d_m'], 'raster_shape':list(shape),
        'positive_fill_only':True, 'native_edit_minimum_rail_distance_m':RAIL_NATIVE_GUARD,
        'stops':markers,'vegetation_clearance':cleared,
        'stop_geometry_reference':'F20 native body pose; side left points toward the map interior.',
    }
    (output/'loading_stops.json').write_text(json.dumps(data,indent=2)+'\n')
    print(json.dumps({
        'extra_fill_cells':int(np.count_nonzero(result!=source)), 'max_fill_m':float((result-source).max()),
        'scenery_clearance':len(cleared),'height_sha256':raster_hash,
        'stops':[{k:r[k] for k in ('name','pose','dock','earthwork')} |
                 {'max_approach_grade':r['approach']['maximum_checked_running_grade']} for r in markers]
    },indent=2))


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stock',type=Path,default=STOCK)
    parser.add_argument('--graded-height',type=Path,default=GRADED_SOURCE)
    parser.add_argument('--route',type=Path,default=GRADED_ROUTE)
    parser.add_argument('--output',type=Path,default=Path(__file__).resolve().parent)
    args=parser.parse_args()
    build(args.stock,args.graded_height,args.route,args.output)

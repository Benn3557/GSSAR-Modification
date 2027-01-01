"""Custom course meshes, PC collision octrees and navigation for Gassar projects."""
from collections import defaultdict
import struct
import numpy as np

# PC surface name, explicit g_speed, collision ID, audio event, seen in PC tracks.
# Preserve previously saved role identifiers, including SAND and ROAD.
GROUND_PRESETS={
    'ROAD':('track_asphalt',1.0,2706739903,'track_asphalt',True),
    'GROUND_TRACK_ASPHALT_SEMI':('track_asphalt_semi',1.0,995474799,'track_asphalt',True),
    'GROUND_TRACK_CASTLE_COBBLES':('track_castle_cobbles',None,557533899,'track_castle_cobbles',True),
    'GROUND_TRACK_HARD_SNOW':('track_hard_snow',None,1490765633,'track_hard_snow',True),
    'DEEP_SNOW':('track_deep_snow',0.5,1997690407,'track_deep_snow',True),
    'GROUND_TRACK_DUAL_PHASE_ICE':('track_dual_phase_ice',1.0,3523969999,'track_ice',True),
    'GROUND_TRACK_STONE':('track_stone',None,3058265932,'track_stone',True),
    'GROUND_TRACK_STONE_WATER_BEACH':('track_stone_water_beach',1.0,2576696032,'offtrack_stone_water',True),
    'GROUND_OFFTRACK_STONE_WATER':('offtrack_stone_water',1.0,1096382666,'offtrack_stone_water',True),
    'GROUND_TRACK_STONE_CRUMBLING':('track_stone_crumbling',0.8,3451178787,'track_stone_crumbling',True),
    'SAND':('track_sand',1.0,1737378230,'track_sand',True),
    'WET_SAND':('track_wet_sand',0.7,1741838499,'track_wet_sand',True),
    'GROUND_TRACK_WOODEN_BOARDS':('track_wooden_boards',None,333937582,'track_wooden_boards',True),
    'GROUND_TRACK_RICKETY_WOODEN_BOARDS':('track_rickety_wooden_boards',None,3569782351,'track_rickety_wooden_boards',True),
    'GROUND_TRACK_ROPEBRIDGE':('track_ropebridge',None,1283603749,'track_ropebridge',True),
    'GROUND_TRACK_STEELWIREBRIDGE':('track_steelwirebridge',None,3749182288,'track_steelwirebridge',True),
    'GROUND_TRACK_BILLYMOUNTAINROCK':('track_BillyMountainRock',None,1621240144,'track_BillyMountainRock',True),
    'GROUND_TRACK_SOLIDIFIEDLAVA':('track_solidifiedlava',1.0,602749003,'track_solidifiedlava',True),
    'GROUND_TRACK_GRASS':('track_grass',None,3240586274,'track_grass',True),
    'GROUND_TRACK_GRASS_NO_SKID':('track_grass_no_skid',None,3228628066,'track_grass',True),
    'GROUND_TRACK_GRASS_HOTD':('track_grass_hotd',0.8,3215159037,'track_grass',True),
    'GROUND_TRACK_GRASSCHEVRON':('track_grasschevron',None,1394562151,'track_grass',True),
    'GROUND_TRACK_LONG_GRASS':('track_long_grass',0.8,2668291169,'track_long_grass',True),
    'GROUND_OFFTRACK_VEGETATION':('offtrack_vegetation',0.8,1506426640,'track_long_grass',False),
    'GROUND_OFFTRACK_LAVA':('offtrack_lava',0.1,2508576600,'offtrack_lava',True),
    'GROUND_TRACK_BLUEMONKEYSTONE':('track_bluemonkeystone',None,3755263084,'track_stone',True),
    'GROUND_TRACK_BROWNMONKEYSTONE':('track_brownmonkeystone',None,1371242620,'track_stone',True),
    'GROUND_TRACK_SAMBAROOFTOP1':('track_sambarooftop1',None,524169260,'track_stone',True),
    'GROUND_TRACK_SAMBAROOFTOP2':('track_sambarooftop2',None,1578855935,'track_stone',True),
    'GROUND_TRACK_TECHNOMETAL':('track_technometal',None,1090460648,'track_metal',True),
    'GROUND_TRACK_TECHNOMETALMESH':('track_technometalmesh',None,518755844,'track_metal',True),
    'GROUND_TRACK_TECHNOMETALRUNOFF':('track_technometalrunoff',0.8,1832302855,'track_technometalrunoff',True),
    'GROUND_TRACK_MUD':('track_mud',None,1439646678,'track_mud',True),
    'GROUND_TRACK_SMB_HARSHSLOW':('track_SMB_HarshSlow',0.2,2496647194,'track_SMB_HarshSlow',False),
    'GROUND_TRACK_METAL':('track_metal',None,585357407,'track_metal',True),
    'OFFTRACK_METAL':('offtrack_metal',0.9,1957007516,'offtrack_metal',True),
    'GROUND_TRACK_CANVAS':('track_canvas',None,2539231241,'track_canvas',True),
    'GROUND_TRACK_PACKED_DIRT':('track_packed_dirt',None,3729687676,'track_packed_dirt',True),
    'GROUND_TRACK_PUDDLEDIRT':('track_puddledirt',None,3602570161,'track_mud',False),
    'LOOSE_DIRT':('offtrack_loose_dirt',0.8,2657943598,'offtrack_loose_dirt',True),
    'GROUND_TRACK_PLASTIC':('track_plastic',None,1741250087,'track_plastic',False),
    'GROUND_TRACK_CASINOSMOOTH':('track_casinosmooth',None,206174037,'track_casinosmooth',True),
    'GROUND_OFFTRACK_CASINOBUMPY':('offtrack_casinobumpy',0.9,2318408088,'offtrack_casinobumpy',True),
    'GROUND_TRACK_WOODSMOOTH':('track_woodsmooth',None,3317481998,'track_woodsmooth',True),
    'GROUND_TRACK_TILESSMOOTH':('track_tilessmooth',None,131793912,'track_tilessmooth',True),
    'GROUND_TRACK_TILESWATER':('track_tileswater',None,360844994,'offtrack_stone_water',True),
    'GROUND_TRACK_CARPET':('track_carpet',None,3314294166,'track_carpet',True),
    'GROUND_TRACK_CARPETRED':('track_carpetred',None,890617782,'track_carpet',True),
    'GROUND_TRACK_CARPETBLUE':('track_carpetblue',None,1602010558,'track_carpet',True),
    'GROUND_TRACK_FELT':('track_felt',None,3987820200,'track_felt',True),
    'GROUND_OFFTRACK_CARPET':('offtrack_carpet',None,4144898390,'track_carpet',False),
    'GROUND_TRACK_GLASS':('track_glass',None,378067332,'track_glass',True),
    'GROUND_TRACK_RUBBER':('track_rubber',None,940138825,'track_rubber',False),
    'GROUND_TRACK_ROOFSLATE':('track_roofslate',None,1995364945,'track_roofslate',True),
    'GROUND_OFFTRACK_LEAFGUTTER':('offtrack_leafgutter',None,532367404,'track_long_grass',False),
    'GROUND_TRACK_REFLECTIVE':('track_reflective',None,1920072222,'track_reflective',False),
    'GROUND_OFFTRACK_ASPHALT':('offtrack_asphalt',None,708922564,'track_asphalt',False),
    'OFFTRACK_PAVEMENT':('offtrack_pavement',0.85,556042192,'track_asphalt',True),
    'GROUND_OFFTRACK_GRASS':('offtrack_grass',0.8,3737935635,'track_long_grass',False),
    'GROUND_OFFTRACK_LONG_GRASS':('offtrack_long_grass',0.8,3709063839,'track_long_grass',False),
    'OFFTRACK_SAND':('offtrack_sand',0.8,3793440920,'track_sand',True),
    'SAND_WATER':('offtrack_sand_water',0.5,2276187161,'offtrack_sand_water',True),
    'GROUND_OFFTRACK_DEEP_SNOW':('offtrack_deep_snow',0.65,2538207491,'track_deep_snow',False),
    'GROUND_ASPHALT':('asphalt',None,3798233642,'track_asphalt',False),
    'GROUND_GRASS':('grass',0.9,2802492851,'track_grass',False),
    'LEGACY_SAND':('sand',0.75,3576039871,'track_sand',True),
    'GROUND_ROCK':('rock',0.9,3860865138,'track_stone',True),
    'GROUND_TRACK_JUMPS':('track_jumps',0.85,2087355930,'track_jumps',False),
}

SURFACES = {'RESET': (32768, 819019053), 'ROAD': (32769, 2706739903), 'WALL': (32768, 985490732),
            'COLLISION': (32769, 2706739903)}
SURFACES.update({role:(32769,p[2]) for role,p in GROUND_PRESETS.items()})


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def game_coords(xyz):
    return xyz[..., [0, 2, 1]] * (1, 1, -1)


def blender_coords(xyz):
    return xyz[..., [0, 2, 1]] * (1, -1, 1)


def collision_chunk(pair, batches, replace):
    """Build the six PC arrays. Internal references are offsets from COLI data."""
    if b'COLI' not in pair.chunks:
        raise ValueError('This source has no PC collision chunk')
    base, size = pair.chunks[b'COLI']
    data = bytes(pair.out[0][base:base+size])
    header = struct.unpack_from('<20I', data)
    if header[1] != 65538 or header[12] != 80:
        raise ValueError('Unsupported PC collision version')
    pair.new_collision=collision_payload(batches,data if not replace else None,data[:80],data[header[17]:])
    faces,nodes=struct.unpack_from('<II',pair.new_collision,12)
    pair.edits.append(f'Collision: {faces} triangles, {nodes} octree nodes')


def reduce_walls(context,batches,notes,budget=None):
    import bpy
    keep=[b for b in batches if b[0]!='WALL']
    walls=[b for b in batches if b[0]=='WALL']
    count=sum(len(f) for _,_,f in walls)
    if budget is None:budget=65535-sum(len(f) for _,_,f in keep)
    if not 0<budget<count:return batches
    xyz,ids=np.unique(np.vstack([v[f].reshape(-1,3) for _,v,f in walls]).astype('f'),axis=0,return_inverse=True)
    faces=ids.reshape(-1,3)
    # Drop repeated triangles with the same winding before decimation.
    faces=np.take_along_axis(faces,(faces.argmin(1)[:,None]+np.arange(3))%3,axis=1)
    faces=np.unique(faces,axis=0)
    mesh=bpy.data.meshes.new('Temporary wall collision')
    obj=bpy.data.objects.new(mesh.name,mesh)
    try:
        mesh.from_pydata(xyz.tolist(),[],faces.tolist())
        mesh.validate()
        mesh.update()
        context.scene.collection.objects.link(obj)
        mod=obj.modifiers.new('Collision only','DECIMATE')
        mod.use_collapse_triangulate=True
        ratio=min(1.,budget/len(faces))
        for _ in range(5):
            mod.ratio=ratio
            result=obj.evaluated_get(context.evaluated_depsgraph_get()).data
            v=np.empty((len(result.vertices),3),'f')
            f=np.empty((len(result.loop_triangles),3),np.int32)
            result.vertices.foreach_get('co',v.ravel())
            result.loop_triangles.foreach_get('vertices',f.ravel())
            if not len(f):raise ValueError('Wall simplification removed all walls')
            if len(f)<=budget:
                notes.append(f'Wall collision reduced from {count:,} to {len(f):,} triangles. Check barriers for gaps.')
                return keep+[('WALL',v,f)]
            ratio*=.98*budget/len(f)
        raise ValueError('Walls still exceed the PC collision budget. Simplify wall meshes.')
    finally:
        bpy.data.objects.remove(obj,do_unlink=True)
        bpy.data.meshes.remove(mesh)


def resolve_ground_overlaps(batches,notes):
    # Match the float32 positions used by COLI. Cyclic rotations preserve
    # winding. Keep opposite faces, barriers and triggers independent.
    winners={}
    masks={}
    removed=0
    for i,(role,v,f) in enumerate(batches):
        if role not in GROUND_PRESETS and role!='COLLISION':continue
        speed=GROUND_PRESETS['ROAD' if role=='COLLISION' else role][1]
        speed=1. if speed is None else speed
        masks[i]=np.ones(len(f),bool)
        for j,tri in enumerate(np.asarray(v,dtype='<f4')[f]):
            a,b,c=map(tuple,tri)
            key=min((a,b,c),(b,c,a),(c,a,b))
            if key in winners:
                prior,k,l=winners[key]
                removed+=1
                if speed>=prior:
                    masks[i][j]=False
                    continue
                masks[k][l]=False
            winners[key]=(speed,i,j)
    if not removed:return batches
    notes.append(f'Removed {removed:,} duplicate ground collision triangles, preferring slower presets.')
    return [(role,v,f[masks[i]] if i in masks else f) for i,(role,v,f) in enumerate(batches)
            if i not in masks or masks[i].any()]


def margins(scene):
    nav=list(getattr(scene,'gassar_nav_pad',[0]*5))+[getattr(scene,'gassar_nav_extra',0)]
    return nav,list(getattr(scene,'gassar_col_pad',[0]*6))


def collision_dtype(payload):
    return '<u4' if payload[:4]==b'GC32' else '<u2'


def vertical_faces(normals):
    return np.abs(normals[:,1])<.25*np.linalg.norm(normals,axis=1)


def smooth_grass_edges(xyz,faces,props):
    """Ease grass toward the nearest asphalt plane in game coordinates."""
    ids=props[:,1].astype(np.uint32)+(props[:,2].astype(np.uint32)<<16)
    grass=np.isin(ids,[v[2] for v in GROUND_PRESETS.values() if 'grass' in v[0]])
    road=ids==SURFACES['ROAD'][1]
    if not grass.any() or not road.any():return 0
    a,b,c=xyz[faces].astype(float).transpose(1,0,2)
    normal=unit(np.cross(b-a,c-a))
    movable=np.zeros(len(xyz),bool)
    movable[faces[grass]]=True
    movable[faces[~grass | (normal[:,1]<.65)]]=False
    # Index nearby grass vertices, including along long asphalt edges.
    radius=10.
    grid=defaultdict(list)
    for j in np.flatnonzero(movable):
        grid[tuple(np.floor(xyz[j,[0,2]]/radius).astype(int))].append(j)
    if not grid:return 0
    best=np.full(len(xyz),radius**2)
    shift=np.zeros(len(xyz))
    for k in np.flatnonzero(road & (normal[:,1]>.8)):
        for start,end in ((a[k],b[k]),(b[k],c[k]),(c[k],a[k])):
            line=end-start
            line[1]=0
            length2=line@line
            if length2<1e-10:continue
            lo=np.floor(np.minimum(start,end)/radius).astype(int)-1
            hi=np.floor(np.maximum(start,end)/radius).astype(int)+2
            if (hi[0]-lo[0])*(hi[2]-lo[2])>len(grid):
                near=np.flatnonzero(movable)
            else:
                near=[j for x in range(lo[0],hi[0]) for z in range(lo[2],hi[2])
                      for j in grid.get((x,z),())]
            if not len(near):continue
            delta=xyz[near]-start
            gap=delta-np.clip(delta@line/length2,0,1)[:,None]*line
            dist2=gap[:,0]**2+gap[:,2]**2
            height=delta@normal[k]/normal[k,1]
            # Ignore other decks and taper the adjustment away from the seam.
            mask=(dist2<best[near]) & (abs(height)<.15+.7*np.sqrt(dist2))
            chosen=np.asarray(near)[mask]
            best[chosen]=dist2[mask]
            shift[chosen]=-np.clip(height[mask]*.6,-.4,.4)*(1-dist2[mask]/radius**2)**2
    # Reject moves that create steep faces on narrow strips of grass.
    tri=faces[grass]
    while True:
        p,q,r=xyz[tri].astype(float).transpose(1,0,2)
        for j,point in enumerate((p,q,r)):point[:,1]+=shift[tri[:,j]]
        y=unit(np.cross(q-p,r-p))[:,1]
        bad=(y<normal[grass,1]-.08) & np.any(shift[tri]!=0,axis=1)
        if not bad.any():break
        shift[tri[bad]]=0
    xyz[:,1]+=shift
    return np.count_nonzero(shift)


def collision_payload(batches,data=None,prefix=None,tail=b'',padding=None,wide=False,vertical_walls=False,
                      smooth_grass=False,notes=None):
    if wide and (prefix or data is not None or tail):
        raise ValueError('GC32 is a standalone editor format')
    dtype='<u4' if wide else '<u2'
    verts, triangles, meta = [], [], []
    if data is not None:
        header=struct.unpack_from("<20I",data)
        xyz = np.frombuffer(data,'<f4',count=header[2]*4,offset=80).reshape(-1,4)[:,:3]
        rows = np.frombuffer(data,'<u2',count=header[3]*6,offset=header[13]).reshape(-1,6)
        verts.append(xyz)
        triangles.append(rows[:,:3].astype(int))
        meta.append(rows[:,3:])
    count = sum(map(len,verts))
    for role, xyz, faces in batches:
        verts.append(xyz)
        triangles.append(faces+count)
        count += len(xyz)
        flags, surface = SURFACES[role]
        meta.append(np.tile([flags,surface & 65535,surface>>16],(len(faces),1)))
    xyz = np.vstack(verts).astype('<f4')
    faces = np.vstack(triangles)
    props = np.vstack(meta)
    # Share identical positions across UV seams.
    xyz, mapping = np.unique(xyz,axis=0,return_inverse=True)
    faces = mapping.reshape(-1)[faces]
    if smooth_grass:
        count=smooth_grass_edges(xyz,faces,props)
        if notes is not None:notes.append(f'Smoothed {count} grass collision vertices near asphalt.')
    v = xyz[faces]
    normals = np.cross(v[:,1]-v[:,0],v[:,2]-v[:,0])
    valid = np.linalg.norm(normals,axis=1)>1e-8
    faces,props,normals,v = faces[valid],props[valid],unit(normals[valid]),v[valid]
    if vertical_walls:
        mask=(props[:,0]==32769)&vertical_faces(normals)
        flags,surface=SURFACES['WALL']
        props[mask]=[flags,surface & 65535,surface>>16]
    # Strip unused and degenerate-only vertices before checking PC indices.
    used,remap=np.unique(faces.ravel(),return_inverse=True)
    xyz,faces=xyz[used],remap.reshape(faces.shape)
    if not len(faces):raise ValueError('No valid collision triangles')
    if max(len(faces),len(xyz))>np.iinfo(dtype).max and wide:raise ValueError('32-bit collision index overflow')
    if not wide and (len(faces)>65535 or len(xyz)>65535):
        raise ValueError(f'PC collision has {len(faces):,} triangles and {len(xyz):,} vertices. Each must be 1–65,535. Simplify collision meshes.')
    lo,hi = xyz.min(0),xyz.max(0)
    # A flat course still needs a nonzero vertical search volume.
    pad = np.maximum(0.0, 0.5-(hi-lo)/2)
    lo,hi = lo-pad,hi+pad
    if padding is not None and any(padding):
        from .NativeCourse import bounds_padding
        down,up=bounds_padding(padding)
        # Rebuild subdivisions from the same rounded root used by the game.
        lo,hi=(lo-down).astype('<f4'),(hi+up).astype('<f4')
    low,high = v.min(1),v.max(1)
    nodes,refs = [],[]
    def visit(ids, a, b, depth):
        idx = len(nodes)
        nodes.append(None)
        first = len(refs)
        children = [0]*8
        if len(ids)>50 and depth<9 and (wide or len(nodes)<64000):
            mid = (a+b)*0.5
            parts=[]
            for j in range(8):
                upper=np.array([j&1,j&2,j&4],bool)
                left,right=np.where(upper,mid,a),np.where(upper,b,mid)
                subset=ids[np.all((high[ids]>=left)&(low[ids]<=right),axis=1)]
                if len(subset):parts.append((j,subset,left,right))
            if sum(len(it[1]) for it in parts)<len(ids)*4 and max(len(it[1]) for it in parts)<len(ids):
                for j,subset,left,right in parts:
                    children[j]=visit(subset,left,right,depth+1)
        if not any(children):refs.extend(ids.tolist())
        nodes[idx]=struct.pack('<10I' if wide else '<II8H',0 if any(children) else len(ids),first,*children)
        return idx
    visit(np.arange(len(faces)),lo,hi,0)
    if wide:prefix=struct.pack('<4sI',b'GC32',1)+bytes(72)
    out=bytearray(prefix or struct.pack("<II",0,65538)+bytes(72))
    struct.pack_into('<4I6f',out,8,len(xyz),len(faces),len(nodes),len(refs),*lo,*hi)
    arrays=(np.column_stack((xyz,np.ones(len(xyz)))).astype('<f4').tobytes(),
            np.column_stack((faces,props)).astype(dtype).tobytes(),
            np.column_stack((normals,np.zeros(len(normals)))).astype('<f4').tobytes(),
            b''.join(nodes),np.array(refs,dtype).tobytes(),tail)
    for i,block in enumerate(arrays):
        out.extend(bytes(-len(out)%16))
        struct.pack_into('<I',out,48+4*i,len(out))
        out.extend(block)
    return out


def race_segments(course):
    """Directed links, including the seam and the two ends of each open fork."""
    main=np.asarray(course['route'],float)
    paths=[np.vstack((main,main[0]))]
    for fork in branches(course.get('branch')):
        paths.append(np.vstack((main[fork['split']],fork['points'],main[fork['merge']])))
    return np.concatenate([np.stack((p[:-1],p[1:]),axis=1) for p in paths])


def bias_wall_normals(payload,segments,degrees,surface=SURFACES['WALL'][1]):
    """Experimental PC export. Rotate road-facing contact normals in yaw only.

    Apply once to fresh collision. The input, octree and face records stay intact.
    """
    if not 0<=degrees<=4:raise ValueError('Wall angle must be between 0 and 4 degrees')
    if not degrees:return payload,0
    if payload[:4]==b'GC32':raise ValueError('Wall angle needs PC collision')
    h=struct.unpack_from('<20I',payload)
    xyz=np.frombuffer(payload,'<f4',h[2]*4,h[12]).reshape(-1,4)[:,:3]
    faces=np.frombuffer(payload,'<u2',h[3]*6,h[13]).reshape(-1,6)
    ids=np.flatnonzero((faces[:,3]==32768)&(faces[:,4]==(surface&65535))&(faces[:,5]==surface>>16))
    out=bytearray(payload)
    normals=np.frombuffer(out,'<f4',h[3]*4,h[14]).reshape(-1,4)[:,:3]
    tri=xyz[faces[ids,:3]].astype(float)
    geom=unit(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]))
    # Avoid sloped terrain, long spanning faces and already edited normals.
    span=np.ptp(tri,axis=1)
    # Include the thin, downward-facing lower bevel on DS barriers.
    bevel=(span[:,1]<1.)&(geom[:,1]<0)&(geom[:,1]>-.4)
    eligible=((np.abs(geom[:,1])<.25)|bevel)&(span.max(1)<=40)
    eligible&=np.linalg.norm(geom-normals[ids],axis=1)<1e-4
    ids,centers=ids[eligible],tri[eligible].mean(1)
    if not len(ids):return payload,0
    starts,ends=np.asarray(segments,float).transpose(1,0,2)
    step=ends-starts
    lengths=np.sum(step*step,axis=1)
    if not np.all(np.isfinite(lengths)) or np.any(lengths<1e-10):
        raise ValueError('Check for invalid or overlapping waypoints')
    directions=unit(step[:,[0,2]])
    # Group nearby faces to bound the number of face/link pairs in memory.
    cells=defaultdict(list)
    for i,cell in enumerate(np.floor(centers[:,[0,2]]/64).astype(int)):
        cells[tuple(cell)].append(i)
    lo,hi=np.minimum(starts,ends)-64,np.maximum(starts,ends)+64
    angle=np.deg2rad(degrees)
    count=0
    for group in cells.values():
        points=centers[group]
        links=np.flatnonzero(np.all((lo<=points.max(0))&(hi>=points.min(0)),axis=1))
        if not len(links):continue
        batch=max(1,65536//len(links))
        for offset in range(0,len(group),batch):
            ii=group[offset:offset+batch]
            row=np.arange(len(ii))
            delta=starts[links]-centers[ii,None,:]
            t=np.clip(-np.einsum('ijk,jk->ij',delta,step[links])/lengths[links],0,1)
            delta+=t[:,:,None]*step[links]
            distance=np.linalg.norm(delta,axis=2)
            nearest=distance.argmin(1)
            gap=distance[row,nearest]
            toward=delta[row,nearest]
            forward=directions[links[nearest]]
            # At crossings or hairpins leave the original normal if nearby
            # racing lines disagree on the driving direction.
            alignment=np.einsum('ik,jk->ij',forward,directions[links])
            keep=~np.any((distance<=gap[:,None]+3)&(alignment<.5),axis=1)
            n=normals[ids[ii]].astype(float)
            tangent=unit(np.column_stack((-n[:,2],n[:,0])))
            along=np.sum(tangent*forward,axis=1)
            keep&=(gap<=64)&(np.abs(toward[:,1])<=8)&(np.abs(along)>=.866)
            keep&=np.sum(unit(toward[:,[0,2]])*n[:,[0,2]],axis=1)>.75
            # Choose the local tangent sign independently on each side.
            x,z=n[:,0].copy(),n[:,2].copy()
            sine=np.sign(along)*np.sin(angle)
            n[:,0]=x*np.cos(angle)-z*sine
            n[:,2]=z*np.cos(angle)+x*sine
            normals[ids[ii][keep]]=unit(n[keep])
            count+=int(keep.sum())
    return out,count


def finish_collision(pair):
    # Apply last, after all references into the original CPU buffer have been used.
    payload=getattr(pair,'new_collision',None)
    if payload is None:return
    buf=pair.out[0]
    start=pair.chunks[b'COLI'][0]-16
    old_size=struct.unpack_from('<I',buf,start+4)[0]
    new_size=(len(payload)+16+127)&~127
    chunk=bytearray(buf[start:start+16])+payload
    chunk.extend(bytes(new_size-len(chunk)))
    struct.pack_into('<II',chunk,4,new_size,len(payload))
    buf[start:start+old_size]=chunk
    prefix=struct.unpack_from('<I',pair.raw[0])[0]
    if prefix in (len(pair.raw[0]),len(pair.raw[0])-4):
        struct.pack_into('<I',buf,0,prefix+new_size-old_size)


def diffuse_tints(mesh,slots,mats,faces,loops,neutral=None):
    """Match the image times color-attribute setup used by Blender glTF imports."""
    result=None
    for i in np.unique(mats):
        if i>=len(slots):continue
        material=slots[i].material
        if not material or not material.node_tree:continue
        from .CourseTexture import surface_color
        info={}
        surface_color(material,info)
        shader=info.get('shader')
        if not shader:continue
        pin=shader.inputs['Emission Color' if info.get('emission') else 'Base Color']
        if not pin.is_linked:continue
        selected=mats==i
        def value(pin,depth=0):
            if depth>12:return None
            if not pin.is_linked:return np.asarray(pin.default_value[:3])
            node=pin.links[0].from_node
            if node.type=='TEX_IMAGE':return np.ones(3)
            if node.type=='REROUTE':return value(node.inputs[0],depth+1)
            if node.type in ('ATTRIBUTE','VERTEX_COLOR'):
                name=getattr(node,'attribute_name',None) or getattr(node,'layer_name','')
                attr=mesh.color_attributes.get(name) if name else mesh.color_attributes.active_color
                if not attr or attr.domain not in ('CORNER','POINT'):return None
                data=np.empty((len(attr.data),4),'f')
                attr.data.foreach_get('color',data.ravel())
                indices=loops[selected] if attr.domain=='CORNER' else faces[selected]
                return data[indices,:3]
            if node.type not in ('MIX','MIX_RGB') or node.blend_type!='MULTIPLY' or node.inputs[0].is_linked:return None
            pins=[p for p in node.inputs if p.enabled and p.type=='RGBA']
            if len(pins)!=2:return None
            x,y=[value(p,depth+1) for p in pins]
            if x is None or y is None:return None
            return x*(1+(y-1)*node.inputs[0].default_value)
        rgb=value(pin)
        if rgb is None:continue
        # The single diffuse pass cannot add a second emission map.
        if info.get('emission'):rgb=rgb*shader.inputs['Emission Strength'].default_value
        if neutral is not None and not info.get('texture'):neutral.add(int(i))
        if rgb.ndim==1 and np.allclose(rgb,1):continue
        if not np.isfinite(rgb).all():raise ValueError(f'Invalid vertex color in {material.name}')
        if result is None:result=np.full((*faces.shape,3),255,'u1')
        rgb=np.clip(rgb,0,1)
        if info.get('texture') and getattr(material.original,'gassar_black_tint',False) and rgb.ndim==3:
            rgb=np.where(np.all(rgb==0,axis=2,keepdims=True),1.,rgb)
        result[selected]=np.rint(255*np.where(rgb<=.0031308,12.92*rgb,1.055*rgb**(1/2.4)-.055))
    return result


def opacity_factors(mesh,slots,mats,faces,loops):
    """Split texture alpha from scalar and corner alpha in imported multiply nodes."""
    from .CourseTexture import surface_color
    result={}
    for i in np.unique(mats):
        if i>=len(slots):continue
        info={}
        image,_=surface_color(slots[i].material,info)
        shader=info.get('shader')
        if not image or not shader:continue
        mask=mats==i
        factors=[]
        def visit(pin,depth=0):
            if depth>12:return False
            if not pin.is_linked:
                factors.append(float(pin.default_value))
                return True
            link=pin.links[0]
            node=link.from_node
            if node.type=='REROUTE':return visit(node.inputs[0],depth+1)
            if node.type=='MATH' and node.operation=='MULTIPLY':
                return all(visit(x,depth+1) for x in node.inputs[:2])
            if link.from_socket.name!='Alpha':return False
            if node.type=='TEX_IMAGE':return node==info['texture']
            if node.type not in ('ATTRIBUTE','VERTEX_COLOR'):return False
            name=getattr(node,'attribute_name','') or getattr(node,'layer_name','')
            attr=mesh.color_attributes.get(name) if name else mesh.color_attributes.active_color
            if not attr or attr.domain not in ('CORNER','POINT'):return False
            values=np.empty((len(attr.data),4),'f')
            attr.data.foreach_get('color',values.ravel())
            factors.append(values[(loops if attr.domain=='CORNER' else faces)[mask],3])
            return True
        if not visit(shader.inputs['Alpha']) or not factors:continue
        scale=1.
        alpha=np.ones((mask.sum(),3),'f')
        for value in factors:
            if np.isscalar(value):scale*=value
            else:alpha*=value
        if 0<=scale<=1 and (scale<1 or np.any(alpha<1)):
            result[int(i)]=(scale,np.rint(255*np.clip(alpha,0,1)).astype('u1'))
    return result


def read_mesh(obj, deps, with_tints=False,neutral=None,normal_out=None,opacity_out=None,paint_out=None,local_space=False):
    weighted=local_space and any(m.type=='ARMATURE' and m.show_viewport and m.object for m in obj.modifiers)
    evaluated=obj if weighted else obj.evaluated_get(deps)
    mesh=evaluated.to_mesh()
    try:
        if not mesh or not len(mesh.polygons):
            raise ValueError(f'{obj.name}: no faces. Mark helpers as Ignore.')
        mesh.calc_loop_triangles()
        if paint_out is not None and 'gassar_collision_face' in obj.data.attributes:
            attr=mesh.attributes.get('gassar_collision_face')
            if not attr or attr.domain!='FACE' or attr.data_type!='INT':
                raise ValueError(obj.name+': modifier removed collision painting')
            ids=np.empty(len(mesh.loop_triangles),'i')
            mesh.loop_triangles.foreach_get('polygon_index',ids)
            values=np.empty(len(mesh.polygons),'i')
            attr.data.foreach_get('value',values)
            paint_out.append(values[ids])
        co=np.empty((len(mesh.vertices),3),'f')
        mesh.vertices.foreach_get('co',co.ravel())
        matrix=np.eye(4) if local_space else np.array(evaluated.matrix_world)
        xyz=game_coords(co @ matrix[:3,:3].T + matrix[:3,3])
        if not np.isfinite(xyz).all():raise ValueError(f'{obj.name}: invalid coordinates')
        faces=np.empty((len(mesh.loop_triangles),3),'i')
        loops=np.empty_like(faces)
        mesh.loop_triangles.foreach_get('vertices',faces.ravel())
        mesh.loop_triangles.foreach_get('loops',loops.ravel())
        if np.linalg.det(matrix[:3,:3])<0:
            faces=faces[:,::-1]
            loops=loops[:,::-1]
        uv=None
        layer=next((l for l in mesh.uv_layers if l.active_render),mesh.uv_layers.active)
        if layer:
            uv=np.empty((len(mesh.loops),2),'f')
            layer.data.foreach_get('uv',uv.ravel())
            uv=uv[loops]
        mats=np.empty(len(faces),'i')
        mesh.loop_triangles.foreach_get('material_index',mats)
        names=[slot.material.name if slot.material else '' for slot in evaluated.material_slots]
        if with_tints:
            if opacity_out is not None:
                opacity_out.update(opacity_factors(mesh,evaluated.material_slots,mats,faces,loops))
            if normal_out is not None and abs(np.linalg.det(matrix[:3,:3]))>1e-12:
                # Preserve split normals through nonuniform scale and mirrored objects.
                local=np.empty((len(mesh.loops),3),'f')
                mesh.corner_normals.foreach_get('vector',local.ravel())
                world=unit(game_coords(local @ np.linalg.inv(matrix[:3,:3])))
                if np.isfinite(world).all():normal_out.append(world[loops].astype('<f2'))
            from .CourseTexture import texture_uv
            if uv is not None:
                for i in np.unique(mats):
                    if i>=len(names):continue
                    selected=mats==i
                    uv[selected]=texture_uv(evaluated.material_slots[i].material,mesh,loops[selected],uv[selected])
            return xyz,faces,uv,mats,names,diffuse_tints(mesh,evaluated.material_slots,mats,faces,loops,neutral)
        return xyz,faces,uv,mats,names
    finally:
        evaluated.to_mesh_clear()


def split_objects(scene,s):
    originals,rigs,extra={}, {}, []
    groups=defaultdict(list)
    for obj in scene.objects:
        if 'gassar_track' in obj:continue
        if obj.type=='ARMATURE':rigs[obj.get('gassar_rig')]=obj
        if obj.type!='MESH':continue
        key=obj.get('gassar_part')
        if obj.get('gassar_role'):
            extra.append(obj)
        elif key:groups[key].append(obj)
        else:extra.append(obj)
    for key,group in groups.items():
        # Blender duplicates inherit custom properties. Prefer the unsuffixed original.
        group.sort(key=lambda o:(not o.name.startswith(str(key)+' '),len(o.name),o.name))
        originals[key]=group[0]
        extra.extend(group[1:])
    if extra and 'track.Forest' not in s.forests:
        raise ValueError('Extra meshes require a PC track project. Open a track exported from GassarStudio.')
    return originals,rigs,extra


def pack_slot(pair,p,xyz,faces,uv):
    if len(xyz)>65535:raise ValueError('Mesh batch exceeds PC index range')
    stride=p.stride
    stream=bytearray(p.stream[:stride]*len(xyz))
    def field(offset,fmt,width):
        return np.ndarray((len(xyz),width),dtype=fmt,buffer=stream,offset=offset,
                          strides=(stride,np.dtype(fmt).itemsize))
    local=xyz @ p.inv[:3,:3].T+p.inv[:3,3]
    field(p.pos,'<f4',3)[:]=local
    if p.normal>=0:
        n=np.zeros_like(local)
        t=local[faces]
        flat=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0])
        for i in range(3):np.add.at(n,faces[:,i],flat)
        fmt={2:'<f4',16:'<f2',10:'<i2'}.get(p.nfmt)
        if fmt:field(p.normal,fmt,3)[:]=unit(n)*(32767 if p.nfmt==10 else 1)
    fmt={1:'<f4',2:'<f4',3:'<f4',15:'<f2',16:'<f2'}.get(p.fmt)
    if fmt and p.uvo>=0:
        if not np.isfinite(uv).all() or (fmt=='<f2' and np.abs(uv).max()>65504):
            raise ValueError('Invalid or excessively large UV coordinates')
        field(p.uvo,fmt,2)[:]=uv
    pair.resize(p,stream,faces.astype('<u2').tobytes(),len(xyz))
    # Primitive bounds are in branch-local space.
    if p.address is not None:
        base=next(f[1] for f in pair.forests() if f[0]==pair.names[p.rig[0]])
        center=((local.max(0)+local.min(0))/2).astype('<f4')
        extent=np.abs(local-center).max(0)+0.01
        radius=np.linalg.norm(local-center,axis=1).max()+0.01
        # The PC primitive stores a box frame and half extents before the sphere.
        # Use local axes so neither test refers to the previous mesh.
        at=base+p.address
        struct.pack_into('<16f',pair.out[0],at,1,0,0,0,0,1,0,0,0,0,1,0,*center,1)
        struct.pack_into('<4f',pair.out[0],at+0x40,*extent,radius)
        struct.pack_into('<4f',pair.out[0],at+0x50,*center,radius)


def hide_primitive(pair,p,base,gpu):
    # Keep a nonempty index buffer for the PC loader. Repeated vertex 0
    # makes every triangle degenerate without touching shared source buffers.
    at=base+p.address+0x8c
    if not p.indices or len(p.indices)%2 or not len(p.v):
        raise ValueError(f'{p.key}: invalid template mesh')
    offset=pair.append_gpu(gpu,bytes(len(p.indices)))
    struct.pack_into('<II',pair.out[0],at,len(p.indices)//2,offset)


def course_visibility(pair):
    # Seaside Hill Easy record 0 has the full mesh mask and both complete
    # sector runs. Only reuse it when the source layout matches exactly.
    base,size=pair.chunks.get(b'PVD4',(0,0))
    data=pair.raw[0][base:base+size]
    if size!=95940 or struct.unpack_from('<10I',data)!=(1,1,23,51,15488,95736,118,48,75,9488):
        raise ValueError('Full course visibility requires the Seaside Hill Easy PC layout')
    mask,_,first,second=struct.unpack_from('<4I',data,15488)
    if (mask!=17392 or struct.unpack_from('<4H',data,first)!=(0,23,65535,0)
        or struct.unpack_from('<4H',data,second)!=(0,75,65535,0)):
        raise ValueError('Unexpected default visibility record')
    pair.out[0][base+15504:base+17392]=data[15488:15504]*118
    pair.edits.append('PVD4: use the default visibility record throughout the circuit')


def combined_gain(mat):
    # The tangent-space shader has no verified emission layer.
    if mat and mat.gssar_effect=='COMBINE' and mat.gssar_use_maps and mat.gssar_use_glow:
        return tuple(1+v*mat.gssar_glow_strength/100 for v in mat.gssar_glow_color)


def material_effect(name,textures):
    import bpy
    mat=bpy.data.materials.get(name) if name else None
    kind=getattr(mat,'gssar_effect','NONE')
    if kind=='COMBINE':
        from .material_effects import layers
        active=layers(mat)
        if active=={'GLOW','METAL'}:
            return ['GLOW_METAL',*(v*mat.gssar_glow_strength/100 for v in mat.gssar_glow_color),
                    *mat.gssar_specular_color,mat.gssar_shininess]
        if 'MAPS' in active:active.discard('GLOW')
        if active=={'MAPS','METAL'}:
            from .SurfaceMaps import collect
            return collect(mat,textures,tuple(mat.gssar_specular_color))
        kind=next(iter(active),'NONE')
    if kind=='GLASS':
        return ['GLASS',mat.gssar_reflection_strength]
    if kind=='MAPS':
        from .SurfaceMaps import collect
        return collect(mat,textures)
    if kind=='GLOW':
        return [kind,*(v*mat.gssar_glow_strength/100 for v in mat.gssar_glow_color)]
    if kind=='METAL':
        return [kind,*mat.gssar_specular_color,mat.gssar_shininess]
    return None


def solid_block(material,role):
    # DXT1 constant RGB565 endpoint, selector zero for every pixel.
    rgb={'ROAD':(.16,.16,.18),'WALL':(.8,.3,.04)}.get(role,(.5,.5,.5))
    if material:
        rgb=material.diffuse_color[:3]
        if material.node_tree:
            if __package__:from .CourseTexture import surface_color
            else:from CourseTexture import surface_color
            _,color=surface_color(material)
            if color is not None:rgb=color
    gain=combined_gain(material)
    if gain is not None:rgb=np.multiply(rgb,gain)
    linear=np.clip(rgb,0,1)
    srgb=np.where(linear<=.0031308,12.92*linear,1.055*linear**(1/2.4)-.055)
    r,g,b=np.rint(srgb*[31,63,31]).astype(int)
    return struct.pack('<HHI',(r<<11)|(g<<5)|b,0,0)


def build_meshes(pair,s,scene,objects,extra):
    import bpy
    replace=bool(scene.get('gassar_replace',False))
    if not extra and not replace:return set()
    deps=bpy.context.evaluated_depsgraph_get()
    batches=defaultdict(list)
    collision=[]
    assigned=set()
    animated={a.rig for a in s.clips}
    track=[p for p in s.parts if s.forests[p.rig[0]]=='track.Forest']
    solid=replace and scene.get('gassar_solid')
    used=set()
    if replace and not solid and scene.get('gassar_keep_sky'):
        assigned.update(p.key for p in track if p.mat.lower().startswith('sky'))
    slots=[p for p in track if p.indices and p.skin is None and p.rig not in animated and
           p.primitive!=5 and p.stride>0 and p.pos>=0 and p.step==p.stride and
           p.uvo>=0 and p.fmt in (1,2,3,15,16) and p.tex>=0 and
           65535 not in np.frombuffer(p.indices,'<u2') and np.isfinite(p.inv).all()]
    for obj in extra:
        role=obj.get('gassar_role','VISUAL')
        if role=='IGNORE':continue
        xyz,faces,uv,mats,names=read_mesh(obj,deps)
        if role in SURFACES:collision.append((role,xyz,faces))
        if role=='COLLISION':continue
        for mat in np.unique(mats):
            mask=mats==mat
            pts=xyz[faces[mask]]
            coords=uv[mask] if uv is not None else pts[:,:,[0,2]]/8.0
            name=names[mat] if 0<=mat<len(names) else ''
            hint=obj.get('gassar_material','') or name
            if solid:
                hint=solid_block(bpy.data.materials.get(name) if name else None,role)
            batches[hint].append(np.concatenate([pts,coords],axis=2))
    if replace and not batches:
        raise ValueError('Mark the imported course as Road or Scenery before replacing the template')
    if replace and not collision:
        raise ValueError('Mark a road or collision mesh to replace the course collision')
    # Reserve explicit native IDs before automatic matches consume them.
    native_ids={p.key for p in slots}
    for hint,chunks in sorted(batches.items(),key=lambda entry:entry[0] not in native_ids):
        triangles=np.concatenate(chunks)
        offset=0
        while offset<len(triangles):
            candidates=[p for p in slots if p.key not in assigned and (replace or len(p.v)<65000)]
            if not candidates:raise ValueError('No compatible static track material slots remain')
            def score(p):
                exact=hint and hint in (p.key,p.mat,s.textures[p.tex][0])
                text=(p.mat+' '+s.textures[p.tex][0]).lower()
                road=any(w in text for w in ('asphalt','road','track_','tarmac','slabs','paving'))
                safe=not any(w in text for w in ('alpha','glass','shadow','water','sky','sprite','leaf'))
                return (bool(exact),safe,road,len(p.faces))
            if solid:
                candidates=[p for p in candidates if p.tex not in used and score(p)[1]
                            and s.textures[p.tex][1][84:88]==b'DXT1']
                for slot in sorted(candidates,key=score,reverse=True):
                    used.add(slot.tex)
                    dds=s.textures[slot.tex][1]
                    if len(dds)<=128 or len(dds)%8 or any(dds[112:116]):continue
                    if pair.raw[1].count(dds)!=1:continue
                    pair.texture(s.textures[slot.tex][0],dds,dds[:128]+hint*((len(dds)-128)//8))
                    break
                else:raise ValueError('No unique opaque DXT1 slots remain. Reduce the number of colors or meshes.')
            else:slot=max(candidates,key=score)
            assigned.add(slot.key)
            # Duplicate vertices only at seams and split large batches on triangle boundaries.
            available=65535 if replace else 65535-len(slot.v)
            part=triangles[offset:offset+available//3]
            rows,ix=np.unique(part.reshape(-1,5),axis=0,return_inverse=True)
            indices=ix.reshape(-1,3)
            if not replace:
                original=objects.get(slot.key)
                if original is None:
                    raise ValueError(f'Original {slot.key} missing. Choose Replace Course to remove the template.')
                # Preserve the edited source slot alongside its new geometry.
                orig,old_faces,old_uv,_,_=read_mesh(original,deps)
                if len(orig)!=len(slot.v):
                    raise ValueError(f'{slot.key}: select another native material slot for the extra geometry')
                old_coords=slot.uv[:,:2].copy()
                if old_uv is not None:
                    if not scene.get('gassar_native_uv'):old_uv[:,:,1]=1-old_uv[:,:,1]
                    old_coords[old_faces.ravel()]=old_uv.reshape(-1,2)
                indices=np.vstack((old_faces,indices+len(orig)))
                rows=np.vstack((np.column_stack((orig,old_coords)),rows))
            pack_slot(pair,slot,rows[:,:3],indices,rows[:,3:])
            label=hint.hex() if solid else hint
            pair.edits.append(f'{label or "Unassigned"} uses {slot.key} {slot.mat}')
            offset+=len(part)
    if replace:
        if scene.get('gassar_full_visibility'):course_visibility(pair)
        bases={name:(cpu,gpu) for name,cpu,gpu,_ in pair.forests()}
        for p in s.parts:
            name=s.forests[p.rig[0]]
            if p.key in assigned:continue
            if name not in ('track.Forest','track_shadow.Forest') and not (solid and name in ('envmap.Forest','LensFlare.Forest')):continue
            if p.address is None or p.address<0:
                raise ValueError('Replace Course needs a fresh GassarStudio track export with mesh addresses')
            base,gpu=bases[name]
            at=base+p.address+0x8c
            if struct.unpack_from('<I',pair.raw[0],at)[0]*2!=len(p.indices):
                raise ValueError(f'{p.key}: mismatched template index count')
            hide_primitive(pair,p,base,gpu)
            assigned.add(p.key)
    if collision:collision_chunk(pair,collision,replace)
    return assigned


def path_points(obj,context):
    """Walk a single mesh or evaluated curve loop, keeping its authored direction."""
    ev=obj.evaluated_get(context.evaluated_depsgraph_get())
    mesh=ev.to_mesh()
    try:
        if mesh is None or len(mesh.vertices)<3 or len(mesh.polygons):
            raise ValueError('Choose a closed edge loop or cyclic curve without bevel')
        adj=defaultdict(list)
        for e in mesh.edges:
            a,b=e.vertices
            adj[a].append(b)
            adj[b].append(a)
        if any(len(adj[i])!=2 for i in range(len(mesh.vertices))):
            raise ValueError('Route must be a single closed loop without forks')
        order=[0]
        prev=-1
        while len(order)<=len(mesh.vertices):
            i=order[-1]
            nxt=next(k for k in adj[i] if k!=prev)
            if nxt==0:break
            order.append(nxt)
            prev=i
        if len(order)!=len(mesh.vertices):raise ValueError('Use one closed route')
        points=np.array([tuple(ev.matrix_world @ mesh.vertices[j].co) for j in order])
        if context.scene.get('gassar_reverse'):points=points[(-np.arange(len(points)))%len(points)]
        return points
    finally:
        ev.to_mesh_clear()


def sampler(points):
    steps=np.roll(points,-1,axis=0)-points
    lengths=np.linalg.norm(steps,axis=1)
    if not np.isfinite(lengths).all() or lengths.min()<1e-5:
        raise ValueError('Route has repeated or invalid points')
    ends=np.cumsum(lengths)
    total=ends[-1]
    starts=ends-lengths
    def at(t):
        dist=(np.asarray(t)%1)*total
        i=np.minimum(np.searchsorted(ends,dist,side='right'),len(steps)-1)
        return points[i]+steps[i]*((dist-starts[i])/lengths[i])[...,None]
    return at,total


def prepare_course(pair,scene):
    """Rebuild missing navigation from the authored loop, preserving fitted edits."""
    import bpy
    if not scene.get('gassar_replace'):return
    if __package__:
        from .TrackBridge import tables,export_track
    else:
        from TrackBridge import tables,export_track
    present={o.get('gassar_track') for o in scene.objects}
    missing={t.name for t in tables(pair)}-present-{'Collision'}
    fitted=bool(scene.get('gassar_route_length'))
    if not missing and (fitted or not scene.get('gassar_new_course')):return
    paths=[o for o in scene.objects if o.get('gassar_path')]
    if len(paths)!=1:
        raise ValueError('Select your closed path and click Fit Route to Loop, or use Add Waypoint at Cursor to draw one course path.')
    points=path_points(paths[0],bpy.context)
    sampler(points)
    export_track(pair,missing_only=True)
    width=scene.get('gassar_route_width',18) if fitted else scene.get('gassar_width',18)
    fit_route(pair,scene,points,width,missing if fitted else None)


def fit_route(pair,scene,points,width,only=None):
    """Resample the source graph by track distance, including out-of-order waypoints."""
    if __package__:
        from .TrackBridge import tables
    else:
        from TrackBridge import tables
    arrays={t.name:t for t in tables(pair)}
    objects={o.get('gassar_track'):o for o in scene.objects if 'gassar_track' in o}
    if 'Waypoints' not in arrays or not objects:
        raise ValueError('Open a current GassarStudio track project with PC track data')
    start,size=pair.chunks[b'TRAK']
    d=pair.raw[0][start:start+size]
    u=lambda o:struct.unpack_from('<I',d,o)[0]
    f=lambda o:struct.unpack_from('<f',d,o)[0]
    total=f(100 if u(4)==8 else 112)
    if total<=0:raise ValueError('Missing source track length')
    at,length=sampler(points)
    way=arrays['Waypoints']
    fraction=np.array([f(i-start+112)/total for i in way.offsets])
    def frame(t):
        tangent=unit(at(t+0.001)-at(t-0.001))
        right=unit(np.cross(tangent,[0.,0.,1.]))
        return tangent,right
    new={'Waypoints':at(fraction)}
    link_phase={}
    boundary=[]
    for i,wp in enumerate(way.offsets-start):
        for j in range(u(wp+124)):
            link=u(wp+132)+160*j
            link_phase[link]=fraction[i]
            _,right=frame(fraction[i])
            boundary.extend([new['Waypoints'][i]+right*width/2,new['Waypoints'][i]-right*width/2])
    if boundary:new['Link boundaries']=np.array(boundary)
    for name,t in arrays.items():
        if name.startswith('Racing line '):
            phase=[link_phase.get(u(o-start+40),j/len(t.xyz)) for j,o in enumerate(t.offsets)]
            new[name]=at(phase)
            new[name.replace('Racing','Safe')]=new[name]
    if 'Track markers' in arrays:
        phase=np.array([f(k-start+64)/total for k in arrays['Track markers'].offsets])
        new['Track markers']=at(phase)
    # Keep prop heights and lateral offsets near the old course centerline.
    original=blender_coords(way.xyz)
    for name in ('Locators','Trigger centers'):
        if name not in arrays:continue
        out=[]
        for pt in blender_coords(arrays[name].xyz):
            i=np.argmin(np.linalg.norm(original-pt,axis=1))
            delta=pt-original[i]
            direction=blender_coords(np.array(struct.unpack_from('<3f',d,way.offsets[i]-start+16)))
            lateral=np.dot(delta,unit(np.cross(direction,[0.,0.,1.])))
            _,right=frame(fraction[i])
            out.append(new['Waypoints'][i]+right*np.clip(lateral,-width*.4,width*.4)+[0,0,delta[2]])
        if name=='Locators' and scene.get('gassar_new_course') and scene.get('gassar_solid'):
            hashes=objects[name].data.attributes['Tree hash'].data
            floor=min(v[2] for v in new['Waypoints'])-1000
            for i,h in enumerate(hashes):
                if h.value!=1518607642:out[i][2]=floor
        new[name]=np.asarray(out)
    for name,co in new.items():
        if name not in objects or len(objects[name].data.vertices)!=len(co):
            raise ValueError(f'Missing or resized {name}')
    for name,co in new.items():
        if only is not None and name not in only:continue
        obj=objects[name]
        obj.matrix_world.identity()
        obj.data.vertices.foreach_set('co',np.asarray(co,'f').ravel())
        obj.data.update()
    scene['gassar_route_length']=float(length)
    scene['gassar_route_width']=float(width)
    return len(fraction)


def refresh_navigation(pair,scene):
    if not scene.get('gassar_route_length'):return
    base,size=pair.chunks[b'TRAK']
    buf=memoryview(pair.out[0])[base:base+size]
    def u(o):return struct.unpack_from('<I',buf,o)[0]
    def f(o):return struct.unpack_from('<f',buf,o)[0]
    def v(o):return np.array(struct.unpack_from('<3f',buf,o))
    def put(o,*values):struct.pack_into('<'+'f'*len(values),buf,o,*values)
    ptr=0x44 if u(4)==8 else 0x4c
    dist=100 if u(4)==8 else 112
    length=scene['gassar_route_length']
    ratio=length/f(dist)
    ways=[u(ptr)+176*i for i in range(u(24))]
    coords=np.array([v(w) for w in ways])
    put(dist,length,coords[:,1].min(),coords[:,0].min(),coords[:,2].min(),coords[:,0].max(),coords[:,2].max())
    put(dist+28,coords[:,1].max())
    up=np.array([0.,1.,0.])
    for w in ways:
        put(w+112,f(w+112)*ratio)
        for j in range(u(w+124)):
            link=u(w+132)+160*j
            source=u(link+124)
            if source not in ways:raise ValueError('Unknown waypoint link layout')
            point=v(w)
            delta=v(source)-point if u(4)==8 else point-v(source)
            if np.linalg.norm(delta)<1e-5:raise ValueError('Route collapses a waypoint link. Adjust the route.')
            direction=unit(delta)
            left,right=v(link+32),v(link+16)
            width=np.linalg.norm(right-left)
            normal=unit(np.cross(direction,right-left))
            if normal[1]<0:normal=-normal
            if np.linalg.norm(normal)<0.1:normal=up
            put(w+16,*direction)
            put(w+32,*normal)
            put(link,*direction)
            put(link+48,*(left+(right-left)*f(link+112)))
            put(link+64,*(left+(right-left)*f(link+116)))
            put(link+80,*direction)
            put(link+96,np.dot(direction,point))
            put(link+128,np.linalg.norm(delta),width)
            count=u(link+136)
            start=u(link+140)
            if start+count*16>size:raise ValueError('Invalid cross section')
            for k in range(count):put(start+16*k,*(left+(right-left)*k/max(1,count-1)))
    for i in range(u(32)):
        marker=u(ptr+8)+96*i
        put(marker+64,f(marker+64)*ratio)
        w=u(marker+56)
        if w in ways:
            put(marker+16,*v(w+16))
            put(marker+32,*v(w+32))
    for i in range(u(28)):
        line=u(ptr+4)+32*i
        segments=[u(line+4)+64*j for j in range(u(line))]
        total=0.
        for j,seg in enumerate(segments):
            if j+1==len(segments) and not u(line+8):break
            distance=np.linalg.norm(v(segments[(j+1)%len(segments)])-v(seg))
            put(seg+44,distance)
            total+=distance
        put(line+16,total)
    pair.edits.append(f'Navigation: {len(ways)} waypoints, {length:.1f} units')



PHYSICS={0:'Normal',1:'Sticky',32:'Weak Sticky',64:'Double Gravity',65:'Sticky + Double Gravity'}


def physics_points(obj):
    if obj.type=='MESH':return obj.data.vertices
    if obj.type!='CURVE' or len(obj.data.splines)!=1:raise ValueError('Select a single waypoint path')
    spline=obj.data.splines[0]
    return spline.bezier_points if spline.type=='BEZIER' else spline.points


def physics_for(obj,targets,key='gassar_physics'):
    """Map authored point settings to the final main or alternate racing line."""
    from mathutils.kdtree import KDTree
    values=obj.get(key)
    if values is None:return [0]*len(targets)
    points=physics_points(obj)
    if len(points)!=len(values):
        raise ValueError(f'{obj.name}: waypoint count changed. Clear and reassign {key}.')
    coords=game_coords(np.array([tuple(obj.matrix_world @ p.co.xyz) for p in points]))
    def nearest(source,dest):
        tree=KDTree(len(source))
        for i,p in enumerate(source):tree.insert(p,i)
        tree.balance()
        return [tree.find(p)[1] for p in dest]
    values=np.asarray(values,dtype=int if key=='gassar_physics' else float)
    mapped=values[nearest(coords,targets)]
    # Keep short painted sections when several control points collapse into one.
    active=np.flatnonzero(values)
    if len(active):
        candidates=nearest(targets,coords[active])
        for i,j in zip(active,candidates):
            if not mapped[j]:mapped[j]=values[i]
        for flag in np.unique(values[active]):
            if not np.any(mapped==flag):
                raise ValueError(f'{obj.name}: a {key} setting was lost during spacing. Mark a longer section or increase resolution.')
    return mapped.tolist()


def race_path(context):
    scene=context.scene
    paths=[o for o in scene.objects if o.get('gassar_path')]
    if len(paths)!=1:raise ValueError('Fit one closed course path first')
    points=path_points(paths[0],context)
    anchor=int(paths[0].get('gassar_start_index',0))
    if not 0<=anchor<len(points):
        raise ValueError('Path topology changed. Set the start again near the cursor.')
    if scene.gassar_reverse:anchor=-anchor
    return np.roll(points,-anchor,axis=0)


def route_collision(points,width,wall_height=0.):
    """Continuous road and two inward barriers in game coordinates."""
    if len(points)*6>65535:raise ValueError('Increase waypoint spacing to use route collision (max 10,922 points)')
    direction=unit(np.roll(points,-1,axis=0)-points)
    side=unit(np.cross(direction+np.roll(direction,1,axis=0),[0.,1.,0.]))
    if np.min(np.linalg.norm(side,axis=1))<.9:raise ValueError('Check vertical or reversing route segments')
    left,right=points-side*width*.5,points+side*width*.5
    i=np.arange(0,len(points)*2,2)
    j=(i+2)%(2*len(points))
    faces=np.stack([np.stack([i,i+1,j+1],1),np.stack([i,j+1,j],1)],1).reshape(-1,3)
    def strip(role,a,b):
        return role,np.stack([a,b],1).reshape(-1,3),faces
    if not np.isfinite(wall_height) or wall_height<0:raise ValueError('Invalid barrier height')
    height=wall_height or max(6.,width*.25)
    up=np.array([0.,height,0.])
    # Keep the seam overlap fixed so tall walls do not grow into lower lanes.
    overlap=np.array([0.,min(height, max(6.,width*.25))*.12,0.])
    road=strip('COLLISION',left,right)
    a,b,c=road[1][faces].transpose(1,0,2)
    bad=np.flatnonzero(np.cross(b-a,c-a)[:,1]<=0)
    if bad.size:raise ValueError(f'Route collision folds at point {bad[0]//2+1}. Smooth the turn or reduce road width.')
    return [road,strip('WALL',left+up,left-overlap),strip('WALL',right-overlap,right+up)]


def alternate_route(context,main):
    """Snap one open Blender spline to the current main line in driving order."""
    scene=context.scene
    if any(o.get('gassar_branch_draft') for o in scene.objects):
        raise ValueError('Connect the unfinished alternate route or cancel it before exporting')
    paths=[o for o in scene.objects if o.get('gassar_branch')]
    if not paths:return None
    return combine_branches([read_branch(context,main,obj) for obj in paths])


def branches(branch):
    return [branch,*branch.get('others',[])] if branch else []


def combine_branches(items):
    if not items:return None
    return dict(items[0],others=items[1:]) if len(items)>1 else items[0]


def branch_count(course):
    return sum(len(f['points']) for f in branches(course.get('branch')))


def read_branch(context,main,obj):
    scene=context.scene
    if obj.type!='CURVE' or len(obj.data.splines)!=1 or obj.data.splines[0].use_cyclic_u:
        raise ValueError('Use one open curve for the alternate path')
    ev=obj.evaluated_get(context.evaluated_depsgraph_get())
    mesh=ev.to_mesh()
    try:
        if mesh.polygons or len(mesh.vertices)<3:raise ValueError('Use an open curve with 3+ points and no bevel')
        pts=game_coords(np.array([tuple(ev.matrix_world @ v.co) for v in mesh.vertices]))
    finally:ev.to_mesh_clear()
    result=branch_points(scene,main,pts)
    result['object']=obj.name
    return result


def branch_points(scene,main,pts):
    ends=np.linalg.norm(pts[[0,-1],None,:]-main[None,:,:],axis=2)
    if ends.min(1).max()>scene.gassar_width:raise ValueError('Move both alternate endpoints within one road width of the main path')
    a,b=map(int,ends.argmin(1))
    if a>b:a,b=b,a;pts=pts[::-1].copy()
    if a==0 or b-a<2:raise ValueError('Place split and merge away from the finish and at least two links apart')
    pts[0],pts[-1]=main[a],main[b]
    dist=np.r_[0.,np.cumsum(np.linalg.norm(np.diff(pts,axis=0),axis=1))]
    if np.min(np.diff(dist))<1e-5:raise ValueError('Repeated points on alternate path')
    count=max(2,int(np.ceil(dist[-1]/scene.gassar_spacing)))
    if count+len(main)>65535:raise ValueError('Increase waypoint spacing')
    samples=np.linspace(0,dist[-1],count+1)[1:-1]
    extra=np.array([np.interp(samples,dist,c) for c in pts.T]).T
    return dict(split=a,merge=b,points=extra.tolist())


def other_line(main,branch):
    return np.vstack((main[:branch['split']+1],branch['points'],main[branch['merge']:]))


def tracking_routes(course):
    """Match serialized links, including the shared outgoing link at a merge."""
    main=np.asarray(course['route'],float)
    def sides(p):
        d=unit(np.roll(p,-1,axis=0)-p)
        return unit(np.cross(d+np.roll(d,1,axis=0),[0,1,0]))
    ids=np.arange(len(main))
    side=sides(main)
    yield ids,main,side
    offset=len(main)
    for branch in branches(course.get('branch')):
        split,merge=branch['split'],branch['merge']
        alt=other_line(main,branch)
        idx=np.r_[ids[:split+1],offset+np.arange(len(branch['points'])),ids[merge:]]
        offset+=len(branch['points'])
        axes=sides(alt)
        axes[idx==merge]=side[merge]
        yield idx,alt,axes


def span_intersections(points,axes):
    # Signed distances along adjacent cross sections in the horizontal plane.
    def cross(a,b):return a[:,0]*b[:,2]-a[:,2]*b[:,0]
    step=np.roll(points,-1,axis=0)-points
    after=np.roll(axes,-1,axis=0)
    det=cross(axes,after)
    det[np.abs(det)<1e-10]=np.nan
    return cross(step,after)/det,cross(step,axes)/det


def distant_crossings(p,axes,h):
    """Sweep span bounds in X. Ignore grade-separated crossings and neighbors."""
    extent=np.abs(axes)*h[:,None]
    lo,hi=p-extent,p+extent
    order=lo[:,0].argsort()
    end=np.searchsorted(lo[order,0],hi[order,0],side='right')
    def det(x,y):return x[:,0]*y[:,2]-x[:,2]*y[:,0]
    for start in range(0,len(order),256):
        pairs=[(order[i],j) for i in range(start,min(start+256,len(order))) for j in order[i+1:end[i]]]
        if not pairs:continue
        i,j=np.array(pairs).T
        keep=((abs(i-j)>1)&(abs(i-j)<len(p)-1)&(abs(p[i,1]-p[j,1])<3)&
              (lo[i,2]<=hi[j,2])&(lo[j,2]<=hi[i,2]))
        i,j=i[keep],j[keep]
        step=p[j]-p[i]
        den=det(axes[i],axes[j])
        parallel=abs(den)<1e-10
        den[parallel]=np.nan
        a=det(step,axes[j])/den
        b=det(step,axes[i])/den
        same=parallel&(abs(det(step,axes[i]))<1e-5)
        if same.any():
            mid=step[same]*.5
            a[same]=(mid*axes[i[same]]).sum(1)
            b[same]=-(mid*axes[j[same]]).sum(1)
        hit=(abs(a)<=h[i])&(abs(b)<=h[j])
        yield from zip(i[hit],j[hit],a[hit],b[hit])


def limit_corners(course):
    n=len(course['route'])
    extra=branch_count(course)
    widths=np.r_[course.get('progress_widths',[course['width']]*n),np.full(extra,course['width'])].astype(float)
    routes=list(tracking_routes(course))
    links=[]
    for ids,p,axes in routes:
        a,b=span_intersections(p,axes)
        dst=np.roll(ids,-1)
        # Keep a 15 percent margin on each side of the intersection.
        for nodes,offset in ((ids,a),(dst,b)):
            cap=np.where(np.isfinite(offset),np.maximum(.1,1.7*np.abs(offset)),np.inf)
            np.minimum.at(widths,nodes,cap)
        for i,j,x,y in distant_crossings(p,axes,widths[ids]/2):
            # Shorten the span whose tip is closer to the crossing.
            k,offset=(ids[i],x) if abs(x)/widths[ids[i]]>=abs(y)/widths[ids[j]] else (ids[j],y)
            widths[k]=min(widths[k],max(.1,1.7*abs(offset)))
        links.append((ids,dst,np.linalg.norm(np.roll(p,-1,axis=0)-p,axis=1)))
    # Shortest-path envelope limits the change of each half-width to 0.5 per unit.
    import heapq
    graph=[[] for _ in widths]
    for src,dst,lengths in links:
        for i,j,length in zip(src,dst,lengths):
            graph[i].append((j,length))
            graph[j].append((i,length))
    queue=[(w,i) for i,w in enumerate(widths)]
    heapq.heapify(queue)
    while queue:
        w,i=heapq.heappop(queue)
        if w>widths[i]:continue
        for j,length in graph[i]:
            if w+length<widths[j]:
                widths[j]=w+length
                heapq.heappush(queue,(widths[j],j))
    course['progress_widths']=widths[:n].tolist()
    if extra:course['branch_widths']=widths[n:].tolist()


def fork_collision(main,width,height,branch):
    """Union road ribbons. Clip internal barriers and overlapping road triangles in XZ."""
    first=route_collision(main,width,height)
    def triangles(batch):
        _,v,f=batch
        return v[f]
    primary=triangles(first[0])

    def subtract(tris,cutters):
        # Partition each source polygon against half-planes of nearby triangles.
        low=cutters.min(1)-[.00001,2.,.00001]
        high=cutters.max(1)+[.00001,2.,.00001]
        output=[]
        for tri in tris:
            ids=np.flatnonzero(((high>=tri.min(0))&(low<=tri.max(0))).all(1))
            pieces=[list(tri)]
            for clip in cutters[ids]:
                if not pieces:break
                result=[]
                for poly in pieces:
                    for q,r in zip(clip,clip[[1,2,0]]):
                        if not poly:break
                        # All drivable triangles point up.
                        n=np.array([r[2]-q[2],0.,q[0]-r[0]])
                        inside=[];outside=[]
                        prev=poly[-1];d=(prev-q)@n
                        for point in poly:
                            e=(point-q)@n
                            if (e>=-1e-7)!=(d>=-1e-7):
                                hit=prev+(point-prev)*np.clip(d/(d-e),0,1)
                                inside.append(hit);outside.append(hit)
                            (inside if e>=-1e-7 else outside).append(point)
                            prev,d=point,e
                        if len(outside)>=3:result.append(outside)
                        poly=inside
                pieces=result
            for poly in pieces:
                output.extend((poly[0],poly[j],poly[j+1]) for j in range(1,len(poly)-1))
        return output
    def batch(role,tri):
        v=np.asarray(tri).reshape(-1,3)
        return role,v,np.arange(len(v)).reshape(-1,3)
    road=[]
    walls=[]
    ribbons=[]
    for branch in branches(branch):
        alt=other_line(main,branch)
        second=route_collision(alt,width,height)
        a=branch['split']
        b=a+len(branch['points'])+1
        # Match the exact cross sections at both ends to avoid seams.
        for (_,v,_),(_,other,_) in zip(first,second):
            for i,j in [(a,a),(branch['merge'],b)]:other[2*j:2*j+2]=v[2*i:2*i+2]
        secondary=triangles(second[0])[2*a:2*b]
        clipped=subtract(secondary,primary)
        if not clipped:raise ValueError('Alternate road lies entirely on existing road')
        road.extend(clipped)
        ribbons.append((secondary,[triangles(second[side])[2*a:2*b] for side in (1,2)]))
        primary=np.vstack((primary,secondary))
    for side in (1,2):
        walls.extend(subtract(triangles(first[side]),np.vstack([r[0] for r in ribbons])))
        for ribbon,sides in ribbons:
            cutters=np.vstack([triangles(first[0])]+[r[0] for r in ribbons if r[0] is not ribbon])
            walls.extend(subtract(sides[side-1],cutters))
    return [first[0],batch('COLLISION',road),batch('WALL',walls)]


def reset_floor(points,width,drop):
    # Non-drivable native reset surface. Subdivide to limit octree duplication.
    lo,hi=points.min(0),points.max(0)
    margin=max(width*3,80.)
    x,z=[np.linspace(lo[i]-margin,hi[i]+margin,17) for i in (0,2)]
    vertices=np.array([(a,lo[1]-drop,b) for a in x for b in z])
    faces=[]
    for i in range(16):
        for j in range(16):
            p=17*i+j
            faces.extend(((p,p+1,p+18),(p,p+18,p+17)))
    return 'RESET',vertices,np.array(faces)


def prepare_route(main,enabled,notes):
    # These are conservative heuristics, not engine limits. Keep the start fixed.
    if not enabled:return main,False
    edges=np.roll(main,-1,axis=0)-main
    lengths=np.linalg.norm(edges,axis=1)
    typical=np.median(lengths)
    # A stray final point can send the grid far away from the finish.
    if (len(main)>=16 and typical>0 and min(lengths[-2:])>6*typical
            and .4*typical<np.linalg.norm(main[0]-main[-2])<1.6*typical
            and edges[-2]@edges[-1]<-.995*lengths[-2]*lengths[-1]):
        main=main[:-1]
        notes.append('Skipped a long reversing final waypoint on export. Check the finish line.')
    sample,total=sampler(main)
    if len(main)>600 and total/len(main)<6:
        count=max(32,int(np.ceil(total/10.)))
        if count<len(main):
            notes.append(f'Auto-spaced {len(main)} waypoints to {count} for CPU racing. Check tight bends.')
            return sample(np.arange(count)/count),True
    return main,False


def fit_route_height(main,collision):
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    import struct
    n,m=struct.unpack_from('<2I',collision,8)
    vertices,indices=struct.unpack_from('<2I',collision,48)
    v=np.frombuffer(collision,'<f4',n*4,vertices).reshape(-1,4)[:,:3]
    f=np.frombuffer(collision,collision_dtype(collision),m*6,indices).reshape(-1,6)
    road=f[f[:,3]==32769,:3]
    if not len(road):return [False]*len(main)
    tree=BVHTree.FromPolygons(v.tolist(),road.tolist(),all_triangles=True)
    found=[]
    for pt in main:
        hits=[tree.ray_cast(Vector(pt),Vector((0,d,0)),8) for d in (-1,1)]
        hits=[h for h in hits if h[0] is not None and h[1].y>.1]
        found.append(bool(hits))
        if hits:pt[1]=min(hits,key=lambda h:h[3])[0].y+.12
    return found


def drift_settings(scene,course):
    if not getattr(scene,'gassar_cpu_drift',False):return
    if getattr(scene,'gassar_manual_drift',False):
        course['manual_drift']=[(o.name,game_coords(np.array(o.matrix_world.translation)).tolist())
            for o in scene.objects if o.type=='EMPTY' and o.get('gassar_drift_entry')]
    else:course['cpu_drift_angle']=scene.gassar_cpu_drift_angle


def spot_point(context,obj):
    """Fit one PC point to the centre and width of a Blender spot footprint."""
    from mathutils import Vector
    graph=context.evaluated_depsgraph_get()
    light=obj.evaluated_get(graph)
    data=light.data
    origin=light.matrix_world.translation
    axis=light.matrix_world.to_quaternion() @ Vector((0,0,-1))
    limit=data.cutoff_distance
    hit,target,normal,_,surface,_=context.scene.ray_cast(graph,origin,axis,distance=limit)
    if not hit:
        raise ValueError(f'{obj.name}: Spot misses the scene within {limit:.1f} units. Check aim and light reach.')
    distance=(target-origin).length
    if distance<.1:
        raise ValueError(f'{obj.name}: Spot touches {surface.name}. Move it clear of the fixture.')
    if normal.dot(axis)>0:normal.negate()
    # A softer cone has a smaller bright core. Bound wide cones by light reach.
    half=min(float(data.spot_size)*.5,1.55)
    width=min(limit,distance*np.tan(half)*(1-.35*data.spot_blend))
    lift=min(6.,width*.28,distance*.75)
    radius=min(limit,max(.1,float(np.hypot(width,lift))))
    return target+normal*lift,radius,surface.name


def collect_course(context,route_only=False,collision_mode=None):
    """Portable source archive. No native libraries or source buffers required."""
    import bpy
    scene=context.scene
    from . import CourseTools
    proxy=CourseTools.active_proxy(scene) if collision_mode!='SOURCE' else None
    if collision_mode:route_only=True
    points=race_path(context)
    _,length=sampler(points)
    from .CourseTexture import surface_color,image_dds,uses_cutout,diffuse_layers,shared_uv,image_mask
    meshes=[]
    collision=[]
    textures={}
    encoded={}
    checked=set()
    notes=[]
    manual_casters=[]
    luminous=set()
    main,resampled=prepare_route(game_coords(points),scene.gassar_auto_route,notes)
    if not resampled and len(points)>600 and length/len(points)<6:
        notes.append(f'Dense route ({len(points)} waypoints, {length/len(points):.2f} units apart). Run Auto Space Waypoints after scaling.')
    from . import scenery,material_motion as mm
    motion,shots=({},[]) if route_only else scenery.bake(context)
    fixed=scenery.fixed_geometry(context)
    if fixed and not scene.gassar_route_collision:
        notes.append('Collision frozen at each Auto start frame for '+', '.join(fixed))
    if motion:notes.append(f'Animated scenery: {len(motion)} objects. Road collision and shadows stay static.')
    deps=context.evaluated_depsgraph_get()
    for obj in scene.objects:
        role=obj.get('gassar_role','VISUAL')
        if obj.type!='MESH' or obj.get('gassar_path'):continue
        if obj.get('gassar_wall_proxy'):
            if obj!=proxy:continue
            role='WALL_COLLISION'
        if role=='IGNORE':continue
        neutral=set()
        paint=[]
        if route_only and role not in SURFACES and role!='WALL_COLLISION' and 'gassar_collision_face' not in obj.data.attributes:continue
        if role=='SHADOW_ONLY':
            if scene.gassar_native_shadows:
                xyz,faces,*_=read_mesh(obj,deps)
                manual_casters.append((xyz,faces))
            else:notes.append('Native shadows off. Skipped shadow-only mesh '+obj.name)
            continue
        if role in ('OCEAN','POOL'):
            xyz,faces,*_=read_mesh(obj,deps)
            meshes.append(dict(name=obj.name,role=role,environment=role,cast_shadow=False,
                vertices=xyz.tolist(),triangles=faces.tolist(),materials=[role],uv=None))
            continue
        shading=[]
        opacity={}
        if route_only or role in ('COLLISION','WALL_COLLISION','RESET'):
            xyz,faces,uv,mats,names=read_mesh(obj,deps,paint_out=paint)
            tints=None
        else:
            xyz,faces,uv,mats,names,tints=read_mesh(obj,deps,with_tints=True,neutral=neutral,paint_out=paint,
                normal_out=shading if scene.gassar_source_normals and role!='SKY' else None,
                opacity_out=opacity if scene.gassar_opacity and role!='SKY' else None,local_space=obj.name in motion)
        surface_xyz,surface_faces,surface_paint=fixed.get(obj.name,(xyz,faces,paint))
        if role in GROUND_PRESETS or role=='COLLISION':
            a,b,c=surface_xyz[surface_faces].transpose(1,0,2)
            normals=np.cross(b-a,c-a)
            area=np.linalg.norm(normals,axis=1).sum()
            # Correct a consistently upside-down road, never reorient mixed walls.
            if area and normals[:,1].sum() < -.9*area:
                faces=faces[:,::-1]
                surface_faces=surface_faces[:,::-1]
                if uv is not None:uv=uv[:,::-1]
                if tints is not None:tints=tints[:,::-1]
                if shading:shading[0]=-shading[0][:,::-1]
                opacity={i:(scale,a[:,::-1]) for i,(scale,a) in opacity.items()}
                notes.append('Flipped downward road '+obj.name)
        CourseTools.append_collision(collision,role,surface_xyz,surface_faces,surface_paint,proxy is not None and obj!=proxy)
        if route_only or obj==proxy:continue
        alpha=None
        if opacity:
            alpha=np.full(faces.shape,255,'u1')
            for i,(scale,a) in opacity.items():
                alpha[mats==i]=a if scale>0 else 0
            if not alpha.any():continue
        if role not in ('COLLISION','WALL_COLLISION','RESET'):
            for index in np.unique(mats):
                if index>=len(names):continue
                name=names[index]
                if not name or name in checked:continue
                checked.add(name)
                material=bpy.data.materials.get(name)
                info={}
                image,_=surface_color(material,info)
                shader=info.get('shader')
                emission=None
                power=0.
                if image and shader and not info.get('emission') and shader.inputs['Emission Color'].is_linked and shader.inputs['Emission Strength'].default_value>0:
                    link=shader.inputs['Emission Color'].links[0]
                    node=link.from_node
                    base=info['texture']
                    if (scene.gassar_night and node.type=='TEX_IMAGE' and node.image and
                        link.from_socket.name=='Color' and not shader.inputs['Emission Strength'].is_linked and
                        shared_uv(base,node)):
                        emission=node.image
                        power=shader.inputs['Emission Strength'].default_value
                        luminous.add(name)
                    else:notes.append(name+' uses diffuse only. Bake emission into the base image to include glow.')
                if not image and material and material.gassar_finish and material.gassar_detail:
                    notes.append(name+' needs a Base Color image for the extra detail layer')
                if not image and material and material.node_tree:
                    if any(n.type.startswith('TEX_') for n in material.node_tree.nodes):
                        notes.append(name+' has no supported diffuse image. Bake the color to an image and connect it to Base Color.')
                if image:
                    if uv is None:notes.append(obj.name+' has no UV map. Using planar projection.')
                    scale=opacity.get(index,(1.,))[0]
                    layers=CourseTools.material_layers(material,diffuse_layers(info))
                    if layers:notes.append(name+' baked color layers using '+', '.join(l[1] for l in layers))
                    coverage=image_mask(shader.inputs['Alpha'],info['texture']) if shader else None
                    if coverage==(image,'Alpha'):coverage=None
                    if coverage:notes.append(name+' baked opacity from '+coverage[0].name+' ('+coverage[1]+')')
                    if mm.animated(material) and (emission or layers or coverage or scale<1):
                        raise ValueError(name+': use an opaque base without extra layers for animated glow')
                    gain=combined_gain(material)
                    if gain:notes.append(name+' baked glow tint into the normal-mapped surface')
                    key=(image,uses_cutout(material,image),emission,power,scale,layers,coverage,gain)
                    if key not in encoded:encoded[key]=image_dds(*key[:2],emission=emission,power=power,opacity=scale,layers=layers,coverage=coverage,glow_gain=gain).hex()
                    textures[name]=encoded[key]
        if role not in ('COLLISION','WALL_COLLISION','RESET','SKY'):
            tints=CourseTools.bake_finish(xyz,faces,mats,names,shading,tints)
        # A vertex-only material already contains its whole color in the tint.
        colors=['ffff000000000000' if i in neutral else solid_block(bpy.data.materials.get(name) if name else None,role).hex()
                for i,name in enumerate(names or [''])]
        meshes.append(dict(name=obj.name,role=role,reflect=obj.gssar_reflect,cast_shadow=obj.visible_shadow,corner_normals=shading[0].tobytes().hex() if shading else None,tints=None if tints is None else tints.tobytes().hex(),vertices=xyz.tolist(),triangles=faces.tolist(),
                           alpha=alpha.tobytes().hex() if alpha is not None else None,blend_slots=list(opacity),
                           uv=None if uv is None else uv.tolist(),material_indices=mats.tolist(),
                           materials=names or [''],solid_dxt1_blocks=colors))
        if role not in ('SKY','COLLISION','WALL_COLLISION','RESET'):
            effects=[material_effect(label,textures) for label in names]
            if motion.get(obj.name,{}).get('skin') and any(effects):
                raise ValueError(obj.name+': surface effects require a rigid mesh')
            if any(effects):
                meshes[-1]['effects']=effects
        mode=getattr(obj,'gssar_road_shadow','FULL')
        if (scene.gassar_native_shadows and not route_only and mode!='FULL' and role in GROUND_PRESETS
                and obj.visible_shadow and obj.name not in motion):
            road_proxy=road_shadow_geometry(xyz,faces,mode,obj.gssar_road_recess)
            meshes[-1]['cast_shadow']=False
            if road_proxy is not None:
                manual_casters.append(road_proxy)
                notes.append(f'{obj.name}: {len(road_proxy[1])} road shadow triangles')
            else:notes.append(f'{obj.name}: no matching shadow faces. Receives shadows only.')
        if obj.name in motion:
            if any(e and e[0]=='GLASS' for e in meshes[-1].get('effects',())):
                raise ValueError(obj.name+': separate static glass from animated scenery')
            item=motion[obj.name]
            for channel,index in enumerate(item.get('uv_slots',[])):
                mat=obj.data.materials[index]
                if mm.animated(mat) or mm.uv_mode(mat)=='FRAMES':
                    item.setdefault('step_uv',[]).append(channel)
                if mm.animated(mat):
                    mm.bake_glow(mat,meshes[-1],item,index,channel,textures,notes)
                elif mm.uv_mode(mat)=='FRAMES':
                    cols,rows=mm.grid(mat)
                    for tri,slot in zip(meshes[-1]['uv'],meshes[-1]['material_indices']):
                        if slot==index:
                            for corner in tri:
                                corner[0]/=cols
                                corner[1]/=rows
            meshes[-1].update(motion[obj.name],cast_shadow=False)
            if motion[obj.name].get('collision_mode')=='PLATFORM':
                clips=motion[obj.name].get('clips') or [motion[obj.name]]
                poses=np.vstack([clip['motion'] for clip in clips])
                if np.any(np.ptp(poses[:,[0,2]],axis=0)>1e-4):
                    notes.append(obj.name+': Rideable Platform moves horizontally. Cars will not be carried sideways.')
    branch=alternate_route(context,main)
    if getattr(scene,'gassar_route_collision',False):
        resets=[item for item in collision if item[0]=='RESET']
        args=(main,scene.gassar_width,getattr(scene,'gassar_wall_height',0.))
        collision=fork_collision(*args,branch) if branch else route_collision(*args)
        if scene.gassar_auto_reset and getattr(scene,'gassar_reset_rails',True):
            # Add a non-solid trigger above each barrier. Normal riding is unaffected.
            rise=scene.gassar_wall_height or max(6.,scene.gassar_width*.25)
            for role,v,f in list(collision):
                if role=='WALL':
                    for step in range(1,1+int(np.ceil(40/max(rise,1)))):
                        resets.append(('RESET',v+[0,step*rise,0],f))
        collision.extend(resets)
    if scene.gassar_auto_reset:
        locations=np.vstack([main]+[b['points'] for b in branches(branch)])
        collision.append(reset_floor(locations,scene.gassar_width,scene.gassar_reset_drop))
    if not any(role in GROUND_PRESETS or role=='COLLISION' for role,_,_ in collision):
        raise ValueError('Mark a road or collision mesh before exporting')
    if getattr(scene,'gassar_resolve_ground',False) and not scene.gassar_route_collision:
        collision=resolve_ground_overlaps(collision,notes)
    if collision_mode:return collision
    wide=getattr(scene,'gassar_collision32',False)
    if not wide and not proxy and getattr(scene,'gassar_reduce_walls',False) and not scene.gassar_route_collision:
        collision=reduce_walls(context,collision,notes)
    nav_pad,col_pad=margins(scene)
    payload=collision_payload(collision,padding=col_pad,wide=wide,
                              vertical_walls=getattr(scene,'gassar_vertical_walls',False),
                              smooth_grass=getattr(scene,'gassar_smooth_grass',False),notes=notes)
    if resampled and not scene.gassar_route_collision:
        fit_route_height(main,payload)
        notes.append('Adjusted resampled waypoint heights to nearby road collision. Check jumps and bridges.')
    _,length=sampler(main)
    course=dict(version=1,daylight=bool(getattr(scene,'gassar_daylight',False)),axes='X right, Y up, -Z forward',closed=True,
                route=main.tolist(),length=float(length),
                width=scene.gassar_width,checkpoints=scene.gassar_checkpoints,meshes=meshes,
                textures=textures,notes=notes)
    if wide:
        course['collision_format']='GC32'
        n,m=struct.unpack_from('<II',payload,8)
        notes.append(f'32-bit source collision: {m:,} triangles, {n:,} vertices')
    if any(nav_pad):course['nav_padding']=nav_pad
    if any(col_pad):course['collision_padding']=col_pad
    if branch:course['branch']=branch
    path=next(o for o in scene.objects if o.get('gassar_path'))
    flags=physics_for(path,main)
    for branch in branches(branch):
        alt=scene.objects[branch['object']]
        flags.extend(physics_for(alt,np.asarray(branch['points'])))
    if any(flags):
        course['waypoint_physics']=flags
        notes.append(f'Track physics enabled on {np.count_nonzero(flags)} exported waypoints')
    if getattr(scene,'gassar_fit_progress',False):
        widths=progress_widths(main,payload,scene.gassar_width,scene.gassar_progress_limit)
        course['progress_widths']=widths.tolist()
        notes.append(f'Main route tracking widths {widths.min():.1f} to {widths.max():.1f}. Check nearby turns and crossings.')
    if 'gassar_widths' in path:
        overrides=np.asarray(physics_for(path,main,'gassar_widths'))
        course['progress_widths']=np.where(overrides>0,overrides,course.get('progress_widths',scene.gassar_width)).tolist()
    if scene.gassar_corner_limit:
        requested=scene.gassar_straight_width
        if requested and not scene.gassar_fit_progress:
            course['progress_widths']=np.where(overrides>0,overrides,requested).tolist() if 'gassar_widths' in path else [requested]*len(main)
        limit_corners(course)
    if scene.gassar_custom_grid:
        grid={}
        for obj in scene.objects:
            if obj.type!='EMPTY' or 'gassar_grid_slot' not in obj:continue
            slot=obj['gassar_grid_slot']
            if slot in grid:raise ValueError(f'Duplicate Grid {slot}. Remove the duplicate arrow.')
            matrix=np.asarray(obj.evaluated_get(deps).matrix_world)
            grid[slot]=game_coords(matrix[:3,[3,2]].T).tolist()
        if set(grid)!=set(range(1,9)):raise ValueError('Custom grid needs all eight arrows. Restore missing slots or disable Use custom grid.')
        course['start_grid']=[grid[i] for i in range(1,9)]
    drift_settings(scene,course)
    if getattr(scene,'gassar_ai_pavement',False):
        course['ai_limits']=pavement_limits(course,payload)
    if route_only:return course,payload
    objects=[]
    for obj in scene.objects:
        kind=obj.get('gassar_race_object')
        if not kind or obj.hide_render:continue
        matrix=obj.evaluated_get(deps).matrix_world
        if not np.allclose(np.array(matrix.to_3x3()).T@np.array(matrix.to_3x3()),np.eye(3),atol=1e-5) or matrix.to_3x3().determinant()<0:
            raise ValueError(f'{obj.name}: race objects must have unit scale and no shear')
        q=matrix.to_quaternion()
        objects.append(dict(kind=kind,name=obj.name,position=game_coords(np.array(matrix.translation)).tolist(),
                            rotation=[q.x,q.z,-q.y,q.w]))
    if objects:course['race_objects']=objects
    if scene.gassar_native_shadows:
        course['native_shadows']=True
        course['shadow_grid']=scene.gassar_shadow_grid
        course['shadow_offset']=scene.gassar_shadow_offset
        course['local_shadows']=scene.gassar_local_shadows
        course['daylight']=True
        if scene.gassar_bake_shadow:notes.append('Native shadows enabled. Skipped vertex shadow bake to avoid doubled shading.')
    lamps=[]
    for obj in scene.objects:
        if obj.type!='LIGHT' or not obj.gssar_track_light or obj.hide_render:continue
        data=obj.data
        if data.type not in {'POINT','SPOT'} or data.energy<=0:continue
        if data.cutoff_distance<=0:raise ValueError(f'{obj.name} needs a positive light radius')
        position,radius=obj.matrix_world.translation,data.cutoff_distance
        if data.type=='SPOT':
            position,radius,surface=spot_point(context,obj)
            notes.append(f'{obj.name}: Spot approximated by a PC point on {surface}, reach {radius:.1f}')
        lamps.append((game_coords(np.array(position)),tuple(data.color),data.energy/1000.,radius))
    if lamps:course['track_lamps']=lamps
    course['daylight_strength']=scene.gassar_daylight_strength
    course['sky_ev']=scene.gassar_sky_ev
    course['night']=scene.gassar_night
    course['sky_reflections']=scene.gssar_sky_reflections
    course['reflection_ev']=scene.gssar_reflection_ev
    course['reflection_mode']=scene.gssar_reflection_mode
    course['reflection_radius']=scene.gssar_reflection_radius
    from .Environment import collect,remove_water_copies
    remove_water_copies(course)
    if scene.gssar_sky_source!='AUTO':
        from . import skybox
        skybox.export(scene,course)
    elif scene.gassar_cloud_sky and not scene.gassar_sea_sky:
        from .CourseTexture import add_cloud_sky
        add_cloud_sky(course)
    if scene.gassar_clean_roads:clean_road_draws(course)
    bake_track_light(course,scene.gassar_exposure,0 if scene.gassar_native_shadows else scene.gassar_bake_shadow,scene.gassar_ambient)
    if luminous:
        notes.append(f'Baked emission into {len(luminous)} materials')
        # The combined image already contains the dark base. Attenuate
        # vertex tint so it cannot recolor bright windows or signs.
        for mesh in course['meshes']:
            if not mesh.get('tints') or mesh['role']=='SKY':continue
            slots=[i for i,name in enumerate(mesh['materials']) if name in luminous]
            if not slots:continue
            mask=np.isin(mesh['material_indices'],slots)
            colors=np.frombuffer(bytes.fromhex(mesh['tints']),'u1').reshape(-1,3,3).copy()
            colors[mask]=np.rint(145+.35*colors[mask])
            mesh['tints']=colors.tobytes().hex()
    if (scene.gassar_native_shadows and not manual_casters and
        not any(m.get('cast_shadow',True) and m['role'] not in ('SKY','COLLISION','WALL_COLLISION','RESET')
                for m in course['meshes'])):
        course['native_shadows']=False
        notes.append('No static shadow casters remain. Skipped the shadow forest.')
    elif scene.gassar_native_shadows and scene.gassar_shadow_proxy:
        if (motion and not manual_casters and not any(m.get('cast_shadow',True) and
                m['role'] not in GROUND_PRESETS and m['role'] not in ('SKY','COLLISION','WALL_COLLISION','RESET')
                for m in course['meshes'])):
            notes.append('Only static ground remains for shadows. Using its full mesh.')
        else:course['shadow_proxy']=shadow_proxy(course,manual_casters)
    elif manual_casters:
        course['manual_casters']=shadow_proxy(course,manual_casters,automatic=False)
    collect(course,scene)
    from . import particles
    particles.collect(course,scene)
    if hasattr(scene,"gssar_weather"):
        from . import weather
        weather.collect(course,scene)
    if shots:course['intro_shots']=shots
    angle=getattr(scene,'gassar_wall_angle',0.)
    if angle and not wide:
        payload,changed=bias_wall_normals(payload,race_segments(course),angle)
        notes.append(f'Experimental wall angle {angle:g} degrees applied to {changed:,} barrier triangles.')
    return course,payload


def write_course(context,destination):
    import json, zipfile
    from pathlib import Path
    course,payload=collect_course(context)
    encoded=json.dumps(course,allow_nan=False,separators=(',',':'))
    path=Path(destination)
    with path.open('xb') as stream:
        try:
            with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as archive:
                archive.writestr('course.json',encoded)
                archive.writestr('collision.gc32' if course.get('collision_format')=='GC32' else 'collision.bin',payload)
                import bpy,tempfile
                if bpy.data.actions:
                    # Include unassigned actions too, without changing the open file.
                    with tempfile.TemporaryDirectory() as folder:
                        library=Path(folder)/'Animations.blend'
                        bpy.data.libraries.write(str(library),{context.scene,*bpy.data.actions},
                                                 path_remap='ABSOLUTE',fake_user=True,compress=True)
                        archive.write(library,library.name)
        except Exception:
            stream.close()
            path.unlink()
            raise


def progress_widths(points,collision,minimum,limit):
    """Fit symmetric race links to connected road samples without changing physics."""
    from mathutils.bvhtree import BVHTree
    if limit<minimum:raise ValueError('Maximum tracking width must be at least Road width')
    n,m=struct.unpack_from('<2I',collision,8)
    vo,fo=struct.unpack_from('<2I',collision,48)
    verts=np.frombuffer(collision,'<f4',n*4,vo).reshape(-1,4)[:,:3]
    faces=np.frombuffer(collision,collision_dtype(collision),m*6,fo).reshape(-1,6)
    road=faces[faces[:,3]==32769,:3]
    if not len(road):raise ValueError('Tracking width needs drivable collision')
    tree=BVHTree.FromPolygons(verts.tolist(),road.tolist(),all_triangles=True,epsilon=.001)
    p=np.asarray(points,float)
    steps=np.roll(p,-1,axis=0)-p
    dirs=unit(steps)
    side=unit(np.cross(dirs+np.roll(dirs,1,axis=0),[0,1,0]))
    # Prevent neighboring cross sections from folding over on sharp turns.
    turn=np.linalg.norm(np.roll(side,-1,axis=0)-side,axis=1)
    radius=np.linalg.norm(steps,axis=1)/np.maximum(turn,1e-6)
    caps=np.minimum(limit/2,.85*np.minimum(radius,np.roll(radius,1)))
    reach=np.full(len(p),minimum/2,dtype=float)
    step=max(1.,limit/128)
    for i,center in enumerate(p):
        for sign in (-1,1):
            height=center[1]
            for offset in np.arange(step,caps[i]+step,step):
                offset=min(offset,caps[i])
                x,_,z=center+side[i]*(sign*offset)
                hit,normal,_,_=tree.ray_cast((x,height+1.5,z),(0,-1,0),3.)
                if hit is None or normal.y<.2:break
                height=hit.y
                reach[i]=max(reach[i],offset)
    # Limit abrupt width changes, including across the lap seam.
    for _ in range(4):
        reach=np.minimum(reach,np.minimum(np.roll(reach,1),np.roll(reach,-1))+5.)
    return 2*reach


def pavement_limits(course,payload):
    """Constrain AI lateral limits only. Preserve player progress spans and waypoint positions."""
    from mathutils.bvhtree import BVHTree
    n,m=struct.unpack_from('<2I',payload,8)
    vo,fo=struct.unpack_from('<2I',payload,48)
    vertices=np.frombuffer(payload,'<f4',n*4,vo).reshape(-1,4)[:,:3]
    faces=np.frombuffer(payload,collision_dtype(payload),6*m,fo).reshape(-1,6)
    faces=faces[faces[:,3]==32769]
    surfaces=faces[:,4].astype(np.int64)+65536*faces[:,5].astype(np.int64)
    avoid=np.isin(surfaces,[v[1] for k,v in SURFACES.items() if 'GRASS' in k or 'SAND' in k])
    tree=BVHTree.FromPolygons(vertices.tolist(),faces[:,:3].tolist(),all_triangles=True,epsilon=.001)
    widths=np.r_[course.get('progress_widths',[course['width']]*len(course['route'])),
                 course.get('branch_widths',[course['width']]*branch_count(course))]
    limits={}
    for idx,points,axes in tracking_routes(course):
        for i,(p,axis) in enumerate(zip(points,axes)):
            src=idx[i]
            key=f'{src}/{idx[(i+1)%len(idx)]}'
            if key in limits:continue
            width=widths[src]
            bounds=[]
            for sign in (-1,1):
                height=p[1]
                cap=width*.3
                valid=0.
                for d in np.linspace(0,cap,max(3,int(np.ceil(cap))+1)):
                    x,_,z=p+axis*(sign*d)
                    hit,normal,face,_=tree.ray_cast((x,height+2,z),(0,-1,0),4.)
                    if hit is None or normal.y<.2 or avoid[face]:break
                    height=hit.y
                    valid=d
                else:valid=cap+2
                bounds.append(.5+sign*min(.3,max(.5,valid-2)/width))
            limits[key]=bounds
    return limits


def grass_warnings(course,tree,faces,height,issues,terrain='grass'):
    """Test the exported line and a short chord across each corner separately."""
    from mathutils import Vector
    ids=faces[:,4].astype(np.int64)+65536*faces[:,5].astype(np.int64)
    grass=np.isin(ids,[val[1] for key,val in SURFACES.items() if terrain.upper() in key])
    if not grass.any() or grass.all():return []
    up=Vector((0,height,0))
    down=Vector((0,-1,0))
    def on_grass(point):
        hit,normal,index,_=tree.ray_cast(Vector(point)+up,down,height*2)
        return hit is not None and normal.y>.1 and grass[index]
    notes=[]
    seen=set()
    corners=set()
    for r,(idx,path,_) in enumerate(tracking_routes(course)):
        label=f'Alternate {r}' if r else 'Main'
        direct=[]
        cuts=[]
        for i,p in enumerate(path):
            j=(i+1)%len(path)
            a,b=path[i-1]-p,path[j]-p
            edge=(idx[i],idx[j])
            if edge not in seen:
                seen.add(edge)
                steps=min(128,max(2,int(np.ceil(np.linalg.norm(b)/2))))
                for k in range(steps):
                    q=p+b*(k/steps)
                    if on_grass(q):
                        direct.append(i+1)
                        if issues is not None:issues.append((f'{label} link {i+1} on {terrain}',q))
                        break
            corner=(idx[i-1],*edge)
            if corner in corners:continue
            corners.add(corner)
            length=min(np.linalg.norm(a),np.linalg.norm(b),course['width'])
            if length<.01:continue
            a,b=a*(length/np.linalg.norm(a)),b*(length/np.linalg.norm(b))
            q=p+(a+b)*.5
            if np.linalg.norm(q-p)<.25:continue
            if on_grass(q) and not any(on_grass(x) for x in (p,p+a*.5,p+b*.5)):
                cuts.append(i+1)
                if issues is not None:issues.append((f'{label} possible {terrain} cut {i+1}',q))
        for hits,text in ((direct,f'line crosses {terrain} on link(s)'),(cuts,f'possible {terrain} cut at waypoint(s)')):
            if hits:notes.append(f'{label} {text} '+', '.join(map(str,hits[:8]))+(' ...' if len(hits)>8 else ''))
    return notes


def race_warnings(course,collision,issues=None):
    """Check the route and grid against the final collision triangles without altering them."""
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    import struct
    from . import NativeCourse
    nav=NativeCourse.navigation(course)
    NativeCourse.check_navigation(nav)
    n,m=struct.unpack_from('<2I',collision,8)
    vertices,indices=struct.unpack_from('<2I',collision,48)
    v=np.frombuffer(collision,'<f4',n*4,vertices).reshape(-1,4)[:,:3]
    f=np.frombuffer(collision,collision_dtype(collision),m*6,indices).reshape(-1,6)
    road=f[f[:,3]==32769,:3]
    if not len(road):return ['No drivable collision']
    tree=BVHTree.FromPolygons(v.tolist(),road.tolist(),all_triangles=True,epsilon=.001)
    height=max(1.,course['width']*.1)
    def supported(point):
        hit,normal,_,_=tree.ray_cast(Vector(point)+Vector((0,height,0)),Vector((0,-1,0)),height*2)
        if hit is not None and normal.y>.1:return True
        # A ray exactly on a shared edge may miss both triangles at float32
        # precision. Only accept the nearest point within a centimetre.
        hit,normal,_,_=tree.find_nearest(Vector(point),.01)
        return hit is not None and normal.y>.1
    points=np.array(course['route'])
    alternatives=[other_line(points,b) for b in branches(course.get('branch'))]
    missing=0
    for i,p in enumerate(points):
        if not supported(p):
            missing+=1
            if issues is not None:issues.append((f'Waypoint {i+1} off road',p))
    notes=grass_warnings(course,tree,f[f[:,3]==32769],height,issues)
    notes+=grass_warnings(course,tree,f[f[:,3]==32769],height,issues,'sand')
    if sampler(points)[1]<course['width']*4:
        notes.append('Lap is under four road widths long. Scale up all meshes and the route before racing.')
    if missing:notes.append(f'{missing} waypoint(s) off road or too far from the surface')
    # A bridge gap can lie entirely between two valid waypoints. Sample
    # inside links too, with a bounded number of rays on very large scenes.
    gaps=[]
    for i,(start,end) in enumerate(zip(points,np.roll(points,-1,axis=0))):
        steps=min(128,max(2,int(np.ceil(np.linalg.norm(end-start)/height))))
        for j in range(1,steps):
            sample=start+(end-start)*(j/steps)
            if not supported(sample):
                gaps.append(i+1)
                if issues is not None:issues.append((f'Gap after waypoint {i+1}',sample))
                break
    if gaps:
        labels=', '.join(map(str,gaps[:8]))+(' ...' if len(gaps)>8 else '')
        notes.append(f'Check gaps or elevation after waypoint(s) {labels}')
    for alt in alternatives:
        for i,(a,b) in enumerate(zip(alt,np.roll(alt,-1,axis=0))):
            if any(not supported(a+(b-a)*t) for t in np.linspace(0,1,9)):
                if issues is not None:issues.append((f'Alternate link {i+1}',(a+b)*.5))
                notes.append(f'Alternate road unsupported near link {i+1}')
                break
    markers=struct.unpack_from('<I',nav,76)[0]
    if course.get('cpu_drift_angle') and not any(struct.unpack_from('<I',nav,markers+96*i+48)[0]==5
            for i in range(struct.unpack_from('<I',nav,32)[0])):
        notes.append('No CPU drift markers. Lower Minimum bend or check waypoint spacing.')
    # Detect a second crossing on a nearby hairpin before a game test.
    # This geometric check does not simulate the game's race state machine.
    route=points.astype('<f4').astype(float)
    step=np.roll(route,-1,axis=0)-route
    for i in [0]+list(range(9,struct.unpack_from('<I',nav,32)[0])):
        at=markers+96*i
        if struct.unpack_from('<I',nav,at+48)[0] not in (1,3):continue
        center=struct.unpack_from('<3f',nav,at)
        direction=struct.unpack_from('<3f',nav,at+16)
        radius=struct.unpack_from('<f',nav,at+52)[0]
        before=(route-center)@direction
        after=np.roll(before,-1)
        ix=np.flatnonzero((before<0)&(after>=0))
        t=before[ix]/(before[ix]-after[ix])
        hits=route[ix]+step[ix]*t[:,None]
        count=np.count_nonzero(np.linalg.norm(hits-center,axis=1)<radius)
        label='Finish line' if not i else f'Gate {i-8}'
        if count!=1 and issues is not None:issues.append((label+' crossing count '+str(count),center))
        if count!=1:notes.append(f'{label} has {count} forward crossings. Check width and nearby turns.')
        for alt in alternatives:
            v=(alt-center)@direction
            j=np.flatnonzero((v<0)&(np.roll(v,-1)>=0))
            ratio=v[j]/(v[j]-np.roll(v,-1)[j])
            hit=alt[j]+(np.roll(alt,-1,axis=0)-alt)[j]*ratio[:,None]
            if np.count_nonzero(np.linalg.norm(hit-center,axis=1)<radius)!=1:
                if issues is not None:issues.append((label+' alternate crossing',center))
                notes.append(label+' must cross the alternate line once')
        if not supported(center):
            notes.append(label+' is off the road')
            if issues is not None:issues.append((label+' off road',center))
    grid=[struct.unpack_from('<3f',nav,markers+i*96) for i in range(1,9)]
    outside=[]
    for i,point in enumerate(grid,1):
        w=struct.unpack_from('<I',nav,markers+i*96+56)[0]
        link=struct.unpack_from('<I',nav,w+132)[0]
        left,right=[np.array(struct.unpack_from('<3f',nav,link+k)) for k in (16,32)]
        if abs((point-(left+right)*.5)@unit(right-left))>np.linalg.norm(right-left)*.5:
            outside.append(str(i))
            if issues is not None:issues.append((f"Grid {i} outside tracking",point))
    if outside:notes.append('Grid slots outside race tracking width: '+', '.join(outside))
    off=[str(i+1) for i,p in enumerate(grid) if not supported(p)]
    if issues is not None:
        for slot in off:issues.append(('Grid '+slot+' off road',grid[int(slot)-1]))
    if off:notes.append('Grid slots off road: '+', '.join(off))
    if min(np.linalg.norm(np.subtract(a,b)) for i,a in enumerate(grid) for b in grid[:i])<5:
        notes.append('Tight start grid. Consider scaling the course and road width together.')
    return notes


def bake_track_light(course,ev,strength,ambient=0):
    # Work on exported corner colors only. Never change Blender data or collision.
    if ev==0 and strength==0 and ambient==0:return
    visible=[m for m in course['meshes'] if m['role'] not in
             ('SKY','OCEAN','POOL','COLLISION','WALL_COLLISION','RESET')]
    tree=None
    if strength or ambient:
        from mathutils.bvhtree import BVHTree
        from mathutils import Vector
        def caster_tree(respect_visibility):
            vertices=[]
            triangles=[]
            for m in visible:
                # Foliage cards must not cast rectangular silhouettes.
                if respect_visibility and not m.get('cast_shadow',True):continue
                opaque=[i not in m.get('blend_slots',()) and course['textures'].get(name,'')[168:176]!='44585433' for i,name in enumerate(m['materials'])]
                keep=np.asarray(opaque)[m['material_indices']]
                if not keep.any():continue
                triangles.extend((np.asarray(m['triangles'])[keep]+len(vertices)).tolist())
                vertices.extend(m['vertices'])
            return BVHTree.FromPolygons(vertices,triangles,all_triangles=True) if triangles else None
        tree=caster_tree(not strength)
        sun=Vector((.42,.84,.34)).normalized()
        rays=[(sun,500.,.55)]+[(Vector((x,1,z)).normalized(),8.,.1125)
                              for x,z in ((1,0),(-1,0),(0,1),(0,-1))]
        # Avoid treating thin overlapping road layers as overhead geometry.
        road_rays=[((sun+Vector((x,0,z))).normalized(),500.,.11)
                   for x,z in ((0,0),(.09,0),(-.09,0),(0,.09),(0,-.09))]+rays[1:]
        def occlusion(point):
            p=Vector(point)
            return sum(weight for direction,distance,weight in active_rays
                       if tree.ray_cast(p+direction*bias,direction,distance)[0] is not None)
        # Sample the sky hemisphere in game coordinates (+Y up). Fade
        # nearby obstructions smoothly to zero at the search radius.
        sky_dirs=[Vector((x,h,z)).normalized() for x,h,z in
                  ((1,.6,0),(-1,.6,0),(0,.6,1),(0,.6,-1),
                   (1,2,1),(-1,2,1),(1,2,-1),(-1,2,-1))]
        def nearby(point):
            p=Vector(point)
            total=0.
            for d in sky_dirs:
                distance=ambient_tree.ray_cast(p+d*bias,d,10.)[3]
                if distance is not None:
                    total+=(1-distance/10.)**2
            return total/len(sky_dirs)
        ambient_tree=tree
        if ambient and strength and any(not m.get('cast_shadow',True) for m in visible):
            # Preserve the legacy sun bake while respecting caster exclusions.
            ambient_tree=caster_tree(True)
    # A visual copy of a drivable surface must shade identically for draw deduplication.
    import hashlib
    def surface_key(m):
        return hashlib.sha256(np.asarray(m['vertices'],dtype='<f4')[np.asarray(m['triangles'])].tobytes()).digest()
    roads={surface_key(m) for m in visible if m['role']=='ROAD'} if tree is not None else set()
    for m in visible:
        faces=np.asarray(m['triangles'])
        rgb=np.ones((*faces.shape,3),'f')
        if m.get('tints'):
            c=np.frombuffer(bytes.fromhex(m['tints']),'u1').reshape(rgb.shape)/255.
            rgb=np.where(c<=.04045,c/12.92,((c+.055)/1.055)**2.4)
        rgb*=2.**ev
        if tree is not None:
            road=m['role']=='ROAD' or surface_key(m) in roads
            active_rays,bias=(road_rays,.8) if road else (rays,.06)
            # UV and normal seams split vertices without changing ray origins.
            points,inverse=np.unique(np.asarray(m['vertices'],dtype='f'),axis=0,return_inverse=True)
            samples=inverse.reshape(-1)[faces]
            if strength:
                shade=np.fromiter(map(occlusion,points),dtype='f')
                rgb*=1-strength*shade[samples,None]*np.array([1.,.94,.82])
            if ambient and ambient_tree is not None:
                shade=np.fromiter(map(nearby,points),dtype='f')
                rgb*=1-ambient*shade[samples,None]*np.array([1.,.96,.89])
        rgb=np.clip(rgb,0,1)
        m['tints']=np.rint(255*np.where(rgb<=.0031308,12.92*rgb,1.055*rgb**(1/2.4)-.055)).astype('u1').tobytes().hex()


def clean_road_draws(course):
    # Collision has already been serialized. Retain the denser visible road.
    from mathutils.bvhtree import BVHTree
    from mathutils import Vector
    kept=[]
    skip=set()
    def covers(samples,tree):
        return all(tree.find_nearest(Vector(p),.1)[0] is not None for p in samples)
    for m in sorted(course['meshes'],key=lambda x:-len(x['triangles'])):
        if m.get('motion') or m['role']!='ROAD' or len(m['materials'])!=1 or not m['materials'][0]:continue
        v=np.asarray(m['vertices'])
        faces=np.asarray(m['triangles'])
        a,b,c=v[faces].transpose(1,0,2)
        area=np.linalg.norm(np.cross(b-a,c-a),axis=1).sum()
        if area<1:continue
        bounds=np.stack((v.min(0),v.max(0)))
        samples=np.vstack((v,(a+b+c)/3))
        tree=BVHTree.FromPolygons(m['vertices'],m['triangles'],all_triangles=True)
        for other,size,box,points,bvh in kept:
            if other['materials']!=m['materials'] or abs(size-area)>.001*area:continue
            if np.max(np.abs(bounds-box))>.1:continue
            if covers(samples,bvh) and covers(points,tree):
                skip.add(id(m))
                course['notes'].append(f"Skipped overlapping road {m['name']}, kept {other['name']} for rendering")
                break
        else:kept.append((m,area,bounds,samples,tree))
    course['meshes']=[m for m in course['meshes'] if id(m) not in skip]


def road_shadow_geometry(xyz,faces,mode,recess):
    # Work in game coordinates (Y up). Never move the rendered or collision mesh.
    a,b,c=np.asarray(xyz)[faces].transpose(1,0,2)
    normal=np.cross(b-a,c-a)
    length=np.linalg.norm(normal,axis=1)
    keep=np.abs(normal[:,1])<.5*length
    if mode=='DECK':
        keep |= normal[:,1]>=.5*length
    elif mode!='SIDES':raise ValueError('Unknown road shadow mode')
    selected=faces[keep & (length>1e-8)]
    if not len(selected):return None
    ids,indices=np.unique(selected,return_inverse=True)
    points=np.array(xyz[ids],dtype=float,copy=True)
    points[:,1]-=recess
    indices=indices.reshape(-1,3)
    # Open walls have no back faces. Retain the silhouette from either direction.
    return points,np.vstack((indices,indices[:,::-1]))

def shadow_proxy(course,manual=(),automatic=True):
    # Build small inset hulls for solid connected parts only. A single hull
    # around a whole scene would fill tunnels and bridge openings.
    import bmesh
    from itertools import product
    directions=np.array([v for v in product((-1,0,1),repeat=3)
                         if sum(abs(i) for i in v) in (1,3)],float).T
    width=max(1.,course['width'])
    vertices=[]
    triangles=[]
    seen=set()
    for xyz,faces in manual:
        triangles.extend((faces+len(vertices)).tolist())
        vertices.extend(xyz.tolist())
    for m in (course['meshes'] if automatic else ()):
        if m['role'] in GROUND_PRESETS or m['role'] in ('SKY','RESET','COLLISION','WALL_COLLISION') or not m.get('cast_shadow',True):continue
        opaque=np.array([i not in m.get('blend_slots',()) and course['textures'].get(name,'')[168:176]!='44585433' for i,name in enumerate(m['materials'])])
        faces=np.asarray(m['triangles'])[opaque[m['material_indices']]]
        if not len(faces):continue
        # Connect seams at matching world positions, regardless of split UVs.
        points,indices=np.unique(np.round(np.asarray(m['vertices'])[faces].reshape(-1,3),4),axis=0,return_inverse=True)
        ids=indices.reshape(-1,3)
        parent=np.arange(len(points))
        while True:
            prev=parent.copy()
            np.minimum.at(parent,ids,parent[ids].min(axis=1)[:,None])
            parent=parent[parent]
            if np.array_equal(prev,parent):break
        order=np.argsort(parent)
        for group in np.split(order,np.flatnonzero(np.diff(parent[order]))+1):
            if len(group)<4:continue
            p=points[group]
            size=np.ptp(p,axis=0)
            if size[1]<.14*width or min(size)<.04*width or max(size)>6*width:continue
            hull=p[np.unique(np.argmax(p@directions,axis=0))]
            key=hull.tobytes()
            if key in seen or len(hull)<4 or np.linalg.matrix_rank(hull-hull[0])<3:continue
            seen.add(key)
            bm=bmesh.new()
            try:
                center=hull.mean(0)
                for pos in center+.88*(hull-center):bm.verts.new(pos)
                bmesh.ops.convex_hull(bm,input=list(bm.verts))
                bmesh.ops.triangulate(bm,faces=list(bm.faces))
                bm.verts.index_update()
                offset=len(vertices)
                triangles.extend([[offset+v.index for v in f.verts] for f in bm.faces])
                vertices.extend([list(v.co) for v in bm.verts])
            finally:bm.free()
    if not triangles:raise ValueError('No suitable solid shadow objects. Disable compact shadow proxies.')
    return dict(name='Compact shadow geometry',role='VISUAL',vertices=vertices,triangles=triangles,
                materials=[''],material_indices=[0]*len(triangles),uv=None,solid_dxt1_blocks=['ffff000000000000'])

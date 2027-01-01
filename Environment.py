"""Opt-in PC environment data from a local Seaside Hill Easy bridge project."""
from pathlib import Path
import struct
import zlib
import numpy as np


def ripple_map(dds,strength):
    """Attenuate the alpha and green normal channels in every BC3 mip."""
    if strength==1:return dds
    if dds[84:88]!=b'DXT5' or (len(dds)-128)%16:raise ValueError('Expected BC3 water normals')
    out=bytearray(dds)
    blocks=np.frombuffer(out,'u1',offset=128).reshape(-1,16)
    a,b=blocks[:,:2].astype('f').T
    palette=np.empty((len(a),8),'f')
    palette[:,0],palette[:,1]=a,b
    for i in range(2,8):
        short=((6-i)*a+(i-1)*b)/5 if i<6 else 255*(i-6)
        palette[:,i]=np.where(a>b,((8-i)*a+(i-1)*b)/7,short)
    # Refit the explicit 0/255 selectors too, otherwise isolated spikes remain.
    shifts=3*np.arange(16,dtype='<u8')
    bits=sum(blocks[:,2+i].astype('<u8')<<(8*i) for i in range(6))
    pixels=np.take_along_axis(palette,((bits[:,None]>>shifts)&7).astype(int),axis=1)
    pixels=128+(pixels-128)*strength
    hi,lo=np.rint(pixels.max(1)),np.rint(pixels.min(1))
    blocks[:,0],blocks[:,1]=hi,lo
    t=np.rint((hi[:,None]-pixels)*7/np.maximum(1,hi-lo)[:,None]).clip(0,7).astype(int)
    codes=np.array([0,2,3,4,5,6,7,1],dtype='<u8')[t]
    codes[hi==lo]=0
    bits=np.sum(codes<<shifts,axis=1,dtype='<u8')
    for i in range(6):blocks[:,2+i]=(bits>>(8*i))&255
    colors=blocks[:,8:12].view('<u2')
    green=((colors>>5)&63).astype('f')
    colors[:]=(colors&0xf81f)|(np.rint(32+(green-32)*strength).astype('<u2')<<5)
    return bytes(out)


def subdivide_pool(xyz,faces):
    # Bisect long edges at exact midpoints so adjacent faces agree.
    pending=xyz[faces]
    done=[]
    total=0
    while len(pending):
        edges=pending-np.roll(pending,-1,axis=1)
        lengths=np.sum(edges*edges,axis=2)
        long=lengths.max(1)>24**2
        done.append(pending[~long])
        total+=len(done[-1])
        if not long.any():break
        if total+2*long.sum()>300000:
            raise ValueError('Pool subdivision too dense. Disable Subdivide pools or use Ocean for large surfaces.')
        idx=lengths[long].argmax(1)
        tri=pending[long]
        a,b,c=(tri[np.arange(len(tri)),(idx+i)%3] for i in range(3))
        mid=(a+b)*.5
        pending=np.concatenate((np.stack((a,mid,c),1),np.stack((mid,b,c),1)))
    return np.concatenate(done) if done else pending


def remove_water_copies(course):
    """Prefer a native water draw over a completely coincident scenery mesh."""
    water=[m for m in course['meshes'] if m['role'] in ('POOL','OCEAN')]
    if not water:return
    counts={len(m['triangles']) for m in water}
    def key(m):
        triangles=np.asarray(m['vertices'],dtype='<f4')[np.asarray(m['triangles'],dtype=int)]
        return tuple(sorted(tuple(sorted(map(tuple,t))) for t in triangles))
    selected={}
    for m in water:
        k=key(m)
        if k in selected and selected[k]['role']!=m['role']:
            raise ValueError('Coincident Ocean and Pool meshes. Choose one water role.')
        selected.setdefault(k,m)
    keep=[]
    for m in course['meshes']:
        if m['role'] in ('VISUAL','POOL','OCEAN') and len(m['triangles']) in counts:
            owner=selected.get(key(m))
            if owner is not None and owner is not m:
                course['notes'].append(f"Skipped duplicate water surface {m['name']}, kept {owner['name']}")
                continue
        keep.append(m)
    course['meshes']=keep


def pool_flow(mesh,speed,direction):
    # Whole texture repeats keep both normal layers continuous at loop boundaries.
    frames=round(30/speed)
    if frames>19999:raise ValueError('Pool flow is too slow. Use at least 0.002 or zero.')
    u=int('+U' in direction)-int('-U' in direction)
    v=int('+V' in direction)-int('-V' in direction)
    motion=[[0,0,0,0,0,0,1,1,1,1]]*(frames+1)
    uv=[[[u*t,v*t,0,1,1],[-v*t,u*t,0,1,1]] for t in np.linspace(0,1,frames+1)]
    mesh.update(motion=motion,uv_slots=[0,1],clips=[dict(name='Auto',motion=motion,uv=uv)])


def pool_shader(profile,tint,brightness):
    """Scale the additive RGB term independently of the reflection texture."""
    from .NativeCourse import name_hash
    rgb=struct.pack('<3f',*(v*brightness for v in tint))
    if rgb==struct.pack('<3f',.1405,.1405,.1405):
        return
    if profile['flags']!=0x1ab or len(profile['params'])!=14:
        raise ValueError('Water tint requires the PC Pool material')
    params=list(profile['params'])
    params[6:9]=struct.unpack('<3I',rgb)
    # The game can reuse compiled constants for materials sharing a key.
    night=rgb==struct.pack('<3f',.015,.29,.32)
    key='MistTealPool01' if night else 'PoolTint_'+rgb.hex()
    profile.update(params=params,key=name_hash(key))


def collect(course,scene):
    import bpy
    water={m['role'] for m in course['meshes']} & {'OCEAN','POOL'}
    custom=scene.gssar_sky_source!='AUTO'
    sky=scene.gassar_sea_sky and not custom
    lighting=scene.gassar_sea_lighting
    if not (sky or water or lighting):return
    if 'POOL' in water:
        course['pool_alpha']=round(scene.gassar_pool_alpha*255)
        for mesh in course['meshes']:
            if mesh['role']=='POOL':
                mesh['subdivide']=scene.gassar_pool_subdivide
                mesh['tile_size']=scene.gassar_pool_tile
                if scene.gassar_pool_speed:
                    pool_flow(mesh,scene.gassar_pool_speed,scene.gassar_pool_direction)
    from . import sources
    source=sources.resolve(scene,True)
    if not source and water=={'POOL'} and not sky and not lighting:
        standalone_pool(course,scene.gassar_pool_ripples)
    else:
        read_project(course,source or sources.require(scene,True),water,sky,lighting,False,scene.gassar_pool_ripples)
    if 'POOL' in water:
        pool_shader(course['environment']['POOL'],scene.gassar_pool_tint,scene.gassar_pool_brightness)
        key='PC:POOL_REFLECTRIGHT.TGA'
        course['textures'][key]=styled_pool(scene,bytes.fromhex(course['textures'][key])).hex()
        if scene.gassar_pool_capture:
            course['notes'].append('Custom pool reflection from '+scene.gassar_pool_capture.name)


def read_project(course,root,water,sky,lighting,dark,ripples=1):
    from . import BlenderBridge as bridge
    title='House of the Dead Easy' if dark else 'Seaside Hill Easy'
    direct=root.is_file() and not dark
    if not direct and not (root/'scene.bin').is_file():
        raise ValueError('Choose Scene.blend from a '+title+' GassarStudio project')
    pair=bridge.Pair(root)
    if lighting:
        data=pair.lighting()
        if not data:raise ValueError(pair.light_warning.split('. Exporting')[0])
        sh=zlib.decompress(data[0])
        count,table=struct.unpack_from('<II',sh,20)
        samples=[]
        for i in range(count):
            pos,n=struct.unpack_from('<II',sh,20+table+8*i)
            samples.append(np.frombuffer(sh,'<f4',n*36,20+pos).reshape(n,36)[:,:32])
        # Reuse a representative outdoor sample, never the source road coordinates.
        values=np.concatenate(samples)
        if not np.isfinite(values).all():raise ValueError('Non-finite PC lighting')
        course['environment_sh']=np.median(values,axis=0).tolist()
        if dark:course['night_sh']=True
        course['notes'].append('Racer lighting adapted from original PC samples to the new route')
    if not (water or sky):return
    if sky and any(m['role']=='SKY' for m in course['meshes']):
        raise ValueError('Choose either a custom Sky mesh or the '+title+' sky')
    source=None if direct else bridge.parse(root/'scene.bin')
    base=next((x[1] for x in pair.forests() if x[0]=='track.Forest'),None)
    if base is None:raise ValueError('Missing track.Forest in environment source')
    def ints(off,n=1):
        return struct.unpack_from('<%dI'%n,pair.raw[0],base+off)
    textures={} if direct else dict(source.textures)
    gpu=4+next(x[2] for x in pair.forests() if x[0]=='track.Forest')
    profiles=course.setdefault('environment',{})
    for role,material,stride,flags,names in (
        ('POOL','Pool',36,0x1ab,['WATER_NORMAL2','WATER_NORMAL','POOL_REFLECTRIGHT']),
        ('OCEAN','phong2',40,0x801af,['SSH_REEF_SEA','WATER_NORMAL','WATER_NORMAL2','WATER02','REFLECTONSEA']),
        ('Sky2','Sky2',24,0x12,['SKY_TEMPERATE_MIDDAY_01']),
        ('Sky3','Sky3',24,0x12,['SKY_TEMPERATE_MIDDAY_02']),
        ('SkyHOD1','sky_sky_SKY',28,0x12,['HOD_EASY_SKY1']),
        ('SkyHOD2','lambert2',28,0x12,['HOD_EASY_SKY2'])):
        dome=role.startswith('Sky')
        if dome and dark!=role.startswith('SkyHOD'):continue
        if not (sky if dome else role in water):continue
        if direct:
            p=pc_part(pair,gpu,ints,role,stride)
        else:
            p=next((p for p in source.parts if p.mat==material and p.stride==stride and
                    p.tex>=0 and source.textures[p.tex][0]==names[0]+'.TGA'),None)
        if p is None or p.address is None:raise ValueError('Use a current '+title+' project for '+role)
        prim=ints(p.address+128,10)
        m=ints(prim[2],32)
        if m[1]!=flags or m[29]!=len(names) or m[3]>32 or max(m[5:11])>16:
            raise ValueError('Incompatible PC environment material '+material)
        layers=[ints(m[11+i],n) if n else [] for i,n in enumerate(m[5:11])]
        bindings=[]
        for name,ptr in zip(names,ints(m[30],m[29])):
            label=name+'.TGA'
            dds=textures.get(label,b'')
            mode,res=ints(ptr,2)
            at=base+ints(res)[0]
            if direct:dds=pc_texture(pair.raw[1],gpu+ints(res,3)[2])
            if not dds.startswith(b'DDS ') or not pair.raw[0].startswith(label.encode()+b'\0',at):
                raise ValueError('Missing original PC texture '+label)
            key='PC:'+label
            if role=='POOL' and name.startswith('WATER_NORMAL') and ripples!=1:
                key='Pool:'+label
                dds=ripple_map(dds,ripples)
            course['textures'][key]=dds.hex()
            bindings.append((mode,label))
        profiles[role]=dict(name=material,flags=flags,key=m[2],params=ints(m[4],m[3]),
            layers=layers,settings=m[17:29],bindings=bindings,keys=prim[:2],stride=stride)
        if dome:
            vertices=p.v[:,:3].copy()
            if dark:
                # The original dome rim sits above zero. Extend it below the
                # custom course horizon without flattening the upper sky.
                floor=np.min(np.asarray(course['route'])[:,1])-240
                vertices[:,1]+=(floor-63.2854)*np.clip(1-(vertices[:,1]-63.2854)/1600,0,1)
            course['meshes'].append(dict(name=role,role='SKY',environment=role,
                vertices=vertices.tolist(),triangles=p.faces.tolist(),uv=p.uv[p.faces,:2].tolist(),
                materials=[role],material_indices=[0]*len(p.faces),cast_shadow=False))
    course['notes'].append('PC environment from '+title)


def draws(mesh):
    role=mesh['environment']
    xyz=np.asarray(mesh['vertices'],dtype='f')
    faces=np.asarray(mesh['triangles'])
    dome=role.startswith('Sky')
    triangles=subdivide_pool(xyz,faces) if mesh.get('subdivide') else xyz[faces]
    for start in range(0,len(triangles),21845):
        pts=triangles[start:start+21845]
        count=len(pts)
        n=np.cross(pts[:,1]-pts[:,0],pts[:,2]-pts[:,0])
        lengths=np.linalg.norm(n,axis=1)
        valid=lengths>1e-8
        if not valid.any():continue
        n=n[valid]/lengths[valid,None]
        pts=pts[valid]
        if dome:
            uv=np.asarray(mesh['uv'][start:start+count],dtype='f')[valid]
            if not role.startswith('SkyHOD'):uv[:,:,1]=1-uv[:,:,1]
        else:
            if np.any(np.abs(n[:,1])<.9):raise ValueError(mesh['name']+' needs a nearly horizontal water surface')
            down=n[:,1]<0
            pts[down]=pts[down,::-1]
            n[down]*=-1
            uv=pts[:,:,[0,2]]/(700 if role=='OCEAN' else mesh.get('tile_size',64))
        rows=np.concatenate((pts,np.broadcast_to(n[:,None,:],pts.shape),uv),axis=2).reshape(-1,8)
        if not np.isfinite(rows).all() or np.max(np.abs(rows[:,6:]))>65504:raise ValueError('Invalid environment coordinates')
        yield rows,role


def write(cpu,gpu,resources,course,role,rows,stream):
    from .NativeCourse import pack
    profile=course['environment'][role]
    dome=role.startswith('Sky')
    ocean=role=='OCEAN'
    dark=role.startswith('SkyHOD')
    attrs=[(0,2,0),(12,16,3)]
    if not dome:attrs.extend([(20,16,6),(28,4,10)])
    if dark:attrs.append((20,4,10))
    off=24 if dark else 20 if dome else 32
    attrs.append((off,16 if ocean else 15,5))
    decl=cpu.add(b''.join(pack('HH4B',0,off,fmt,0,usage,0) for off,fmt,usage in attrs)+pack('HH4B',255,0,17,0,0,0),4)
    textures=[]
    for mode,name in profile['bindings']:
        key='PC:'+name
        if role=='POOL' and 'Pool:'+name in course['textures']:key='Pool:'+name
        if key not in resources:
            image=bytes.fromhex(course['textures'][key])
            resources[key]=cpu.add(pack('4I',cpu.string(name),0,gpu.add(image),0))
        textures.append(cpu.add(pack('4If',mode,resources[key],0,0,1.)))
    mat=cpu.add(bytes(128))
    params=profile['params']
    cpu.put(mat+4,'4I',profile['flags'],profile['key'],len(params),cpu.pointers(params))
    for i,layer in enumerate(profile['layers']):
        if layer:
            cpu.put(mat+20+4*i,'I',len(layer))
            cpu.put(mat+44+4*i,'I',cpu.pointers(layer))
    cpu.put(mat+68,'12I',*profile['settings'])
    cpu.put(mat+116,'3I',len(textures),cpu.pointers(textures),cpu.string(profile['name']))
    stride=profile['stride']
    buf=np.zeros((len(rows),stride),'u1')
    buf[:,:12].view('<f4')[:]=rows[:,:3]
    buf[:,12:20].view('<f2')[:]=np.column_stack((rows[:,3:6],np.ones(len(rows))))
    if not dome:
        normal=rows[:,3:6]
        tangent=np.array([1.,0.,0.])-normal*normal[:,0:1]
        tangent/=np.linalg.norm(tangent,axis=1)[:,None]
        buf[:,20:28].view('<f2')[:]=np.column_stack((tangent,-np.ones(len(rows))))
        buf[:,28:32]=[255,255,255,0 if ocean else course.get('pool_alpha',127)]
    if dark:buf[:,20:24]=[140,140,140,255]
    buf[:,off:off+4].view('<f2')[:]=rows[:,6:8]
    if ocean:buf[:,36:].view('<f2')[:]=rows[:,6:8]/3
    cpu.put(stream,'10I',decl,0,0,stride,len(rows),gpu.add(buf.tobytes()),0,0,0,27 if dark else 19 if dome else 287)
    return mat

# DDS face order +X,-X,+Y,-Y,+Z,-Z, converted from PC to Blender space.
def capture_pool(context):
    import bpy
    from mathutils.bvhtree import BVHTree
    from .scenery import visual
    from .CourseTexture import surface_color
    deps=context.evaluated_depsgraph_get()
    vertices=[]
    triangles=[]
    coords=[]
    slots=[]
    materials=[]
    for obj in context.visible_objects:
        if obj.type!='MESH' or obj.hide_render or not visual(obj) or obj.get('gassar_path'):continue
        evaluated=obj.evaluated_get(deps)
        mesh=evaluated.data
        if not mesh.loop_triangles:continue
        start=len(vertices)
        vertices.extend(evaluated.matrix_world@v.co for v in mesh.vertices)
        uv=mesh.uv_layers.active
        base=len(materials)
        materials.extend([slot.material for slot in evaluated.material_slots] or [None])
        for tri in mesh.loop_triangles:
            triangles.append(tuple(start+i for i in tri.vertices))
            slots.append(min(base+tri.material_index,len(materials)-1))
            coords.append([uv.data[i].uv[:] for i in tri.loops] if uv else [(0,0)]*3)
    if not triangles:raise ValueError('No visible track meshes to capture.')
    tree=BVHTree.FromPolygons(vertices,triangles,all_triangles=True)
    origin=context.scene.cursor.location.copy()
    y,x=np.mgrid[:256,:256]
    u,v=(x+.5)/128-1,(y+.5)/128-1
    w=np.ones_like(u)
    axes=[(w,-v,-u),(-w,-v,u),(u,w,v),(u,-w,-v),(u,-v,w),(-u,-v,-w)]
    rays=np.concatenate([np.stack((a,-c,b),axis=-1).reshape(-1,3) for a,b,c in axes])
    rays/=np.linalg.norm(rays,axis=1)[:,None]
    # Simple daylight sky and dark ground for rays that miss the course.
    rgb=np.array([.78,.91,1])+np.maximum(rays[:,2:],0)*[-.68,-.46,-.08]
    rgb[rays[:,2]<0]=[.06,.12,.15]
    ids=np.full(len(rays),-1,dtype=int)
    dist=np.empty(len(rays))
    for j,direction in enumerate(rays.tolist()):
        _,_,i,t=tree.ray_cast(origin,direction)
        if i is not None:ids[j],dist[j]=i,t
    hits=np.flatnonzero(ids>=0)
    if not len(hits):raise ValueError('No scenery visible from the 3D cursor.')
    xyz=np.asarray(vertices)
    faces=np.asarray(triangles)
    uv=np.asarray(coords)
    indices=np.asarray(slots)[ids[hits]]
    for slot in np.unique(indices):
        pixels=hits[indices==slot]
        mat=materials[slot]
        image,color=surface_color(mat) if mat else (None,None)
        rgb[pixels]=color[:3] if color is not None else mat.diffuse_color[:3] if mat else [.4]*3
        if not image or not all(image.size):continue
        width,height=image.size
        buf=np.empty(width*height*4,'f')
        image.pixels.foreach_get(buf)
        idx=ids[pixels]
        a,b,c=xyz[faces[idx]].transpose(1,0,2)
        e,f=b-a,c-a
        offset=np.array(origin)+rays[pixels]*dist[pixels,None]-a
        normal=np.cross(e,f)
        normal/=np.maximum((normal*normal).sum(1,keepdims=True),1e-30)
        s=(np.cross(offset,f)*normal).sum(1,keepdims=True)
        t=(np.cross(e,offset)*normal).sum(1,keepdims=True)
        l,m,n=uv[idx].transpose(1,0,2)
        ix,iy=np.floor((l+s*(m-l)+t*(n-l))*[width,height]).astype(int).T
        rgb[pixels]=buf.reshape(height,width,4)[iy%height,ix%width,:3]
    atlas=bpy.data.images.new('Pool reflection',1536,256,alpha=False)
    rgba=np.ones((256,1536,4),'f')
    rgba[:,:,:3]=rgb.reshape(6,256,256,3).transpose(1,0,2,3)[::-1].reshape(256,1536,3)
    atlas.pixels.foreach_set(np.clip(rgba,0,1).ravel())
    atlas.update()
    atlas.pack()
    context.scene.gassar_pool_capture=atlas


def cube_pixels(dds):
    """Decode the top BC1 level of each face into linear RGB, top row first."""
    if len(dds)!=262352 or dds[84:88]!=b'DXT1' or struct.unpack_from('<I',dds,112)[0]!=0xfe00:
        raise ValueError('Expected a 256 pixel BC1 pool cubemap with nine mip levels.')
    data=np.ndarray((6,4096,2),'<u4',dds,128,strides=(43704,8,4)).reshape(-1,2)
    a,b=data[:,0]&65535,data[:,0]>>16
    def rgb(x):return np.stack((x>>11,(x>>5)&63,x&31),1).astype('f')/[31,63,31]
    x,y=rgb(a),rgb(b)
    palette=np.stack((x,y,(2*x+y)/3,(x+2*y)/3),axis=1)
    mask=a<=b
    palette[mask,2]=(x[mask]+y[mask])/2
    palette[mask,3]=0
    idx=(data[:,1,None]>>(2*np.arange(16,dtype=np.uint32)))&3
    pixels=palette[np.arange(len(data))[:,None],idx]
    pixels=pixels.reshape(6,64,64,4,4,3).transpose(0,1,3,2,4,5).reshape(6,256,256,3)
    return np.where(pixels<=.04045,pixels/12.92,((pixels+.055)/1.055)**2.4).astype('f')


def styled_pool(scene,template):
    from .CourseTexture import encode_rgba
    image=scene.gassar_pool_capture
    strength=scene.gassar_pool_strength
    saturation=scene.gassar_pool_saturation
    if not scene.gassar_pool_lagoon and not image and strength==1 and saturation==1:return template
    if image:
        if tuple(image.size)!=(1536,256):raise ValueError('Capture a new pool reflection at the 3D cursor.')
        pixels=np.empty(1536*256*4,'f')
        image.pixels.foreach_get(pixels)
        faces=np.stack(np.split(pixels.reshape(256,1536,4)[::-1,:,:3],6,axis=1))
    else:faces=cube_pixels(template)
    if saturation!=1:
        grey=faces@np.array([.2126,.7152,.0722],dtype='f')
        faces=np.clip(grey[...,None]+saturation*(faces-grey[...,None]),0,1)
    if strength!=1:
        faces=faces*strength+np.array(scene.gassar_pool_color,dtype='f')*(1-strength)
    data=b''.join(bytes(encode_rgba(f,False,False,'Pool reflection'))[128:] for f in faces)
    if len(data)!=262224:raise ValueError('Unexpected pool cubemap length.')
    if scene.gassar_pool_lagoon:
        # Tint both RGB565 endpoints of each DXT1 block across all mip levels.
        blocks=np.frombuffer(data,'<u2').copy().reshape(-1,4)
        colors=blocks[:,:2]
        r,g,b=colors>>11,(colors>>5)&63,colors&31
        colors[:]=((r//7)<<11)|((g*3//4+14)<<5)|(b*2//3+11)
        # Tint can reverse the endpoints. Preserve BC1 four-colour mode by
        # swapping them and remapping each selector (0 <-> 1, 2 <-> 3).
        reverse=colors[:,0]<colors[:,1]
        colors[reverse]=colors[reverse,::-1]
        blocks[reverse,2:]^=0x5555
        # Equal endpoints put DXT1 in transparency mode. Select opaque index 0.
        blocks[colors[:,0]==colors[:,1],2:]=0
        data=blocks.tobytes()
    return template[:128]+data


def preview_pool(scene):
    import bpy
    from . import sources
    course=dict(textures={},notes=[],meshes=[])
    source=sources.resolve(scene,True)
    if source:read_project(course,source,{'POOL'},False,False,False)
    else:standalone_pool(course,1)
    faces=cube_pixels(styled_pool(scene,bytes.fromhex(course['textures']['PC:POOL_REFLECTRIGHT.TGA'])))
    rgba=np.ones((512,768,4),'f')
    rgba[:,:,:3]=faces.reshape(2,3,256,256,3).transpose(0,2,1,3,4).reshape(512,768,3)[::-1]
    img=next((i for i in bpy.data.images if i.get('gssar_pool_preview') and
              i!=scene.gassar_pool_capture and tuple(i.size)==(768,512)),None)
    if img is None:
        img=bpy.data.images.new('Pool preview (+X -X +Y / -Y +Z -Z)',768,512,alpha=False)
        img['gssar_pool_preview']=True
    img.pixels.foreach_set(rgba.ravel())
    img.update()
    return img


def pc_part(pair,gpu,ints,role,stride):
    """Primitive offsets relative to track.Forest in the hash-verified PC ZIF."""
    from types import SimpleNamespace
    address={'POOL':2782720,'OCEAN':18976,'Sky2':3337264,'Sky3':3336816}[role]
    part=SimpleNamespace(address=address)
    prim=ints(address+128,10)
    stream=ints(prim[6],6)
    if stream[3]!=stride:raise ValueError('Unexpected PC vertex format for '+role)
    if role.startswith('Sky'):
        raw=pair.raw[1]
        pos=gpu+stream[5]
        part.v=np.ndarray((stream[4],3),'<f4',raw,pos,strides=(stride,4))
        part.uv=np.ndarray((stream[4],2),'<f2',raw,pos+20,strides=(stride,2)).astype('f')
        part.uv[:,1]=1-part.uv[:,1]
        part.faces=np.frombuffer(raw,'<u2',prim[3],gpu+prim[4]).reshape(-1,3)
    return part


def pc_texture(raw,pos):
    header=raw[pos:pos+128]
    if not header.startswith(b'DDS '):raise ValueError('Missing PC texture header')
    h,w,_,_,levels=struct.unpack_from('<5I',header,12)
    cube=struct.unpack_from('<I',header,112)[0]&512
    fmt=header[84:88]
    size=0
    for _ in range(levels):
        size+=w*h*4 if fmt==bytes(4) else ((w+3)//4)*((h+3)//4)*(8 if fmt==b'DXT1' else 16)
        h,w=max(1,h//2),max(1,w//2)
    return raw[pos:pos+128+size*(6 if cube else 1)]


def standalone_pool(course,strength):
    """PC pool shader layout with locally generated water textures."""
    from .CourseTexture import encode_rgba
    profile=dict(name='Pool',flags=0x1ab,key=1825364314,stride=36,keys=(1402183171,2469118925),
        params=[1073741824,0,1051293909,1051293909,1065353216,1062857102,1041227579,
                1041227579,1041227579,1056825693,1056825693,1056825693,1109623046,1063134597],
        layers=[[17063958,17129514,218390528],[102],[],[],[811158],[286737,17653761]],
        settings=[286720,0,3145728,256,0,0,0,0,0,655360,0,0],
        bindings=[(405,'WATER_NORMAL2.TGA'),(405,'WATER_NORMAL.TGA'),(128,'POOL_REFLECTRIGHT.TGA')])
    course.setdefault('environment',{})['POOL']=profile
    def header(cube):
        n=256 if cube else 512
        d=bytearray(128)
        struct.pack_into('<4s7I',d,0,b'DDS ',124,0xa1007,n,n,n*n//2 if cube else n*n,0,n.bit_length())
        struct.pack_into('<II4s',d,76,32,4,b'DXT1' if cube else b'DXT5')
        struct.pack_into('<II',d,108,0x401008,0xfe00 if cube else 0)
        return d
    for i,(_,name) in enumerate(profile['bindings'][:2]):
        # Periodic slopes in BC3 alpha and green, one average per block.
        d=header(False)
        for level in range(10):
            n=max(1,128>>level)
            y,x=(np.indices((n,n))+.5)*(2*np.pi/n)
            amp=strength*min(1,n/16)
            a=128+np.rint(amp*(25*np.cos((3+i)*x+2*y)+12*np.cos(x-7*y)))
            g=32+np.rint(amp*(4*np.cos((3+i)*x+2*y)-5*np.cos(x-7*y)))
            blocks=np.zeros((n,n,16),dtype='u1')
            blocks[:,:,:2]=a[:,:,None]
            blocks[:,:,8:12].view('<u2')[:]=((g.astype('<u2')<<5)|0xf81f)[:,:,None]
            d.extend(blocks.tobytes())
        course['textures']['PC:'+name]=d.hex()
    cube=header(True)
    y,x=(np.indices((256,256))+.5)/128-1
    w=np.ones_like(y)
    for v in (-y,-y,w,-w,-y,-y):
        height=v/np.sqrt(1+x*x+y*y)
        sky=np.clip(height[:,:,None],0,1)
        rgb=np.where(height[:,:,None]<0,[.035,.13,.16],[.73,.91,1]+sky*[-.62,-.48,-.1])
        cube.extend(encode_rgba(rgb.astype('f'),False,False,'Pool sky')[128:])
    course['textures']['PC:POOL_REFLECTRIGHT.TGA']=cube.hex()
    course['notes'].append('Pool uses generated ripples and a built-in sky unless a capture is selected.')

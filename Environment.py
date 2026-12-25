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


def collect(course,scene):
    import bpy
    water={m['role'] for m in course['meshes']} & {'OCEAN','POOL'}
    dark=bool(scene.gassar_night and scene.gassar_dark_project)
    sky=scene.gassar_sea_sky and not dark
    lighting=scene.gassar_sea_lighting
    if dark:
        root=Path(bpy.path.abspath(scene.gassar_dark_project)).parent
        read_project(course,root,set(),True,lighting,True)
        lighting=False
    if not (sky or water or lighting):return
    if 'POOL' in water:
        course['pool_alpha']=round(scene.gassar_pool_alpha*255)
        for mesh in course['meshes']:
            if mesh['role']=='POOL':
                mesh['subdivide']=scene.gassar_pool_subdivide
                mesh['tile_size']=scene.gassar_pool_tile
    root=Path(bpy.path.abspath(scene.gassar_environment)).parent
    read_project(course,root,water,sky,lighting,False,scene.gassar_pool_ripples)


def read_project(course,root,water,sky,lighting,dark,ripples=1):
    from . import BlenderBridge as bridge
    title='House of the Dead Easy' if dark else 'Seaside Hill Easy'
    if not (root/'scene.bin').is_file():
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
    source=bridge.parse(root/'scene.bin')
    base=next((x[1] for x in pair.forests() if x[0]=='track.Forest'),None)
    if base is None:raise ValueError('Missing track.Forest in environment source')
    def ints(off,n=1):
        return struct.unpack_from('<%dI'%n,pair.raw[0],base+off)
    textures={name:dds for name,dds in source.textures}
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

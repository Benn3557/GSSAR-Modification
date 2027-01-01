"""PC tangent-space materials for static custom course surfaces."""
import struct
import zlib
import numpy as np
from .CourseTexture import blocks


def normal_blocks(xy):
    # DXT5nm stores tangent X in alpha and Y in green.
    h,w=xy.shape[:2]
    rgb=np.ones((h,w,3),'f')
    rgb[:,:,1]=xy[:,:,1]
    color=np.frombuffer(blocks(rgb),'<u8')
    x=np.pad(xy[:,:,0],((0,-h%4),(0,-w%4)),mode='edge')
    tiles=x.reshape((h+3)//4,4,(w+3)//4,4).transpose(0,2,1,3).reshape(-1,16)
    out=np.empty((len(color),2),'<u8')
    out[:,1]=color
    for i in range(0,len(color),4096):
        a=np.rint(tiles[i:i+4096]*255)
        hi,lo=a.max(1),a.min(1)
        n=np.rint((hi[:,None]-a)*7/np.maximum(1,hi-lo)[:,None]).astype(int)
        idx=np.array([0,2,3,4,5,6,7,1],'<u8')[n]
        bits=(idx<<np.arange(16,64,3,dtype='<u8')).sum(1)
        out[i:i+len(a),0]=bits | (hi+256*lo).astype('<u8')
    return out.tobytes()


def packed_normal(mat):
    mode=mat.gssar_normal_channels
    if mode!='AUTO':return mode=='AG'
    image=mat.gssar_normal_map
    if not image or not image.filepath.lower().endswith('.dds'):return False
    count=image.size[0]*image.size[1]
    if not count:return False
    data=image.pixels
    samples=np.array([data[i:i+4] for i in (4*((j*104729)%count) for j in range(min(count,128)))])
    return bool(samples[:,0].mean()>.95 and .15<samples[:,3].mean()<.85)


def original_normal(image):
    # Keep authored BC3 blocks and mip levels if the Blender image is unchanged.
    import bpy
    from pathlib import Path
    if image.is_dirty or image.source!='FILE':return
    try:
        if image.packed_file:
            raw=image.packed_file.data
        else:
            path=Path(bpy.path.abspath(image.filepath,library=image.library))
            if path.stat().st_size>24*1024*1024:return
            raw=path.read_bytes()
    except OSError:return
    w,h=image.size
    levels=max(w,h).bit_length()
    if (len(raw)<128 or raw[:4]!=b'DDS ' or raw[84:88]!=b'DXT5' or
        struct.unpack_from('<II',raw,12)!=(h,w) or struct.unpack_from('<I',raw,28)[0]!=levels
        or struct.unpack_from('<I',raw,112)[0]):return
    size=sum(((max(1,w>>i)+3)//4)*((max(1,h>>i)+3)//4)*16 for i in range(levels))
    if len(raw)==128+size:return raw


def map_dds(image,normal,flip=False,tint=None,packed=False):
    w,h=image.size
    if not all(4<=s<=4096 and not s&(s-1) for s in (w,h)):
        raise ValueError(f'{image.name}: use power-of-two dimensions from 4 to 4096')
    if not image.colorspace_settings.is_data:
        raise ValueError(f'{image.name}: set the map colour space to Non-Color')
    if normal and packed and not flip:
        original=original_normal(image)
        if original:return original
    pixels=np.empty(w*h*4,'f')
    image.pixels.foreach_get(pixels)
    rgba=pixels.reshape(h,w,4)[::-1]
    a=rgba[:,:,[3,1]].copy() if normal and packed else rgba[:,:,:2 if normal else 3].copy()
    if not np.isfinite(a).all():raise ValueError('Invalid map pixels in '+image.name)
    np.clip(a,0,1,out=a)
    if normal and flip:a[:,:,1]=1-a[:,:,1]
    if tint is not None:a*=tint
    return encode_map(a,normal)


def encode_map(a,normal):
    h,w=a.shape[:2]
    data=bytearray(128)
    levels=max(w,h).bit_length()
    struct.pack_into('<4s7I',data,0,b'DDS ',124,0xa1007,h,w,w*h//(1 if normal else 2),0,levels)
    struct.pack_into('<II4s',data,76,32,4,b'DXT5' if normal else b'DXT1')
    struct.pack_into('<I',data,108,0x401008)
    for _ in range(levels):
        data.extend(normal_blocks(a) if normal else blocks(a))
        if len(a)>1:a=(a[::2]+a[1::2])*.5
        if a.shape[1]>1:a=(a[:,::2]+a[:,1::2])*.5
    return bytes(data)


def collect(mat,textures,tint=None):
    if not mat.gssar_normal_map:raise ValueError(mat.name+': select a normal map')
    keys=[]
    for normal,image in [(True,mat.gssar_normal_map),(False,mat.gssar_specular_map)]:
        if not image:continue
        flip=normal and mat.gssar_flip_green
        key=f'\0map:{normal}:{flip}:{image.name_full}'
        packed=normal and packed_normal(mat)
        if packed:key+=':DXT5nm'
        colour=None if normal else tint
        if colour is not None:key+=repr(colour)
        if key not in textures:textures[key]=map_dds(image,normal,flip,colour,packed).hex()
        keys.append(key)
    if tint is not None and not mat.gssar_specular_map:
        key='\0metal:'+repr(tint)
        if key not in textures:
            pixels=np.full((4,4,3),tint,dtype='f')
            textures[key]=encode_map(pixels,False).hex()
        keys.append(key)
    if len(keys)==1:
        # PC normal-only shader 0x32 darkened both flat and packed normals
        # on the test track's night road. Match the verified 0x100063 black-mask export.
        key='\0maps:matte16'
        if key not in textures:
            textures[key]=encode_map(np.zeros((16,16,3),dtype='f'),False).hex()
        return ['MAPS',20,*keys,key]
    return ['MAPS',mat.gssar_shininess,*keys]


def tangent_stream(data,rows):
    tri=rows.reshape(-1,3,rows.shape[1])
    a,b=(tri[:,i]-tri[:,0] for i in (1,2))
    det=a[:,6]*b[:,7]-b[:,6]*a[:,7]
    if np.any(abs(det)<1e-10):raise ValueError('Mapped faces need non-degenerate UVs')
    t=(a[:,:3]*b[:,7:8]-b[:,:3]*a[:,7:8])/det[:,None]
    v=(b[:,:3]*a[:,6:7]-a[:,:3]*b[:,6:7])/det[:,None]
    n=rows[:,3:6]
    t=t.repeat(3,0)
    t-=n*(t*n).sum(1,keepdims=True)
    length=np.linalg.norm(t,axis=1,keepdims=True)
    if np.any(length<1e-10):raise ValueError('Invalid normal map tangent')
    t/=length
    # PC tangent.w uses cross(T,N), as in Seaside Hill and HOD mapped draws.
    sign=np.where((np.cross(t,n)*v.repeat(3,0)).sum(1)<0,-1.,1.)
    tangent=np.column_stack((t,sign)).astype('<f2').view('u1')
    buf=np.frombuffer(data,'u1').reshape(-1,28)
    return np.hstack((buf[:,:20],tangent,buf[:,20:])).tobytes()


def bind(cpu,gpu,resources,mat,effect,textures):
    _,power,*keys=effect
    spec=len(keys)==2
    if cpu[mat+100]:raise ValueError('Normal maps require opaque materials')
    def u(p):return struct.unpack_from('<I',cpu,p)[0]
    slots=[u(u(mat+120))]
    for i,key in enumerate(keys):
        if key not in resources:
            dds=bytes.fromhex(textures[key])
            label='Map_%08x.dds'%zlib.crc32(dds)
            resources[key]=cpu.add(struct.pack('<4I',cpu.string(label),0,gpu.add(dds),0))
        slots.append(cpu.add(struct.pack('<4If',(0x185,0x205)[i],resources[key],0,0,1.)))
    cpu.put(mat+116,'II',len(slots),cpu.pointers(slots))
    cpu.put(mat+4,'I',0x100063 if spec else 0x32)
    cpu.put(mat+68,'I',0x26000 if spec else 0)
    cpu.put(mat+76,'I',0x200000)
    cpu.put(mat+104,'I',0x20a0000 if spec else 0xa0000)
    cpu.put(mat+40,'I',1)
    cpu.put(mat+64,'I',cpu.add(struct.pack('<I',0x11),4))
    if spec:
        cpu.put(mat+12,'II',4,cpu.add(struct.pack('<4f',4,0,1,power),4))
        cpu.put(mat+36,'I',1)
        cpu.put(mat+60,'I',cpu.add(struct.pack('<I',0x36021),4))


def horizon(strength):
    from .CourseTexture import encode_rgba
    y,x=np.indices((64,64))
    cube=bytearray()
    for i in range(6):
        face=np.zeros((64,64,3))
        face[:]=[.03,.12,.19]
        face[y<32]=[.16,.52,.86]
        face[(y>25)&(y<32)]=[.85,.94,1]
        face[(y>=32)&(y<48)&(x%21<12)]=[.02,.06,.18]
        if i==2:face[:]=[.12,.42,.8]
        if i==3:face[:]=[.04,.07,.12]
        rgba=np.dstack((face*(strength/100),np.ones_like(x))).astype('f')
        data=encode_rgba(rgba,False,False,'Glass')
        cube.extend(data if i==0 else data[128:])
    struct.pack_into('<I',cube,112,0xfe00)
    return bytes(cube)


def glass(cpu,gpu,resources,color,rows,stream,strength):
    from .Environment import write
    from .NativeCourse import name_hash
    if color[84:88]!=b'DXT1':
        raise ValueError('Glass requires an opaque base colour or image. Remove alpha blending.')
    pane='Pane_%08x.dds'%zlib.crc32(color)
    cube='Horizon_%08x.dds'%zlib.crc32(struct.pack('<f',strength))
    values=(1,0,.27272,.27272,.27272,.9,.719,.719,.719,20,.8,1,1,1)
    profile=dict(name='BayPane',flags=0x20a09cf,key=name_hash('BayPane'),
        keys=[3857247839,4067949147],stride=24,bindings=[(133,pane),(1408,cube)],
        params=struct.unpack('<14I',struct.pack('<14f',*values)),
        layers=[[0xb001],[0x26],[],[0x5601a],[0x96066],[]],
        settings=[0xa6000,24758,0,256,0,0,1,0,2,0x20a0000,0,0])
    textures={}
    if 'PC:'+pane not in resources:textures['PC:'+pane]=color.hex()
    if 'PC:'+cube not in resources:textures['PC:'+cube]=horizon(strength).hex()
    course=dict(environment={'SkyGlass':profile},textures=textures)
    mat=write(cpu,gpu,resources,course,'SkyGlass',rows,stream)
    # Static scenery has no animated scalar table. Store the value inline.
    cpu.put(mat+96,'I',cpu.add(struct.pack('<If',0,.55),4))
    return mat


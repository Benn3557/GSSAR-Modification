"""PC Gassar scene interchange. Run from GassarStudio with Blender in background mode."""
import hashlib
import math
import struct
import sys
import traceback
import zlib
from pathlib import Path
from types import SimpleNamespace as Record
import numpy as np


def parse(path):
    with path.open('rb') as f:
        def read(n):
            if n < 0 or n > 2**31-1:
                raise ValueError('Bad scene length')
            b = f.read(n)
            if len(b) != n:
                raise ValueError('Incomplete scene.bin')
            return b

        def ints(n):
            return struct.unpack('<' + 'i'*n, read(4*n))

        def num():
            return ints(1)[0]

        def blob():
            return read(num())

        def string():
            return blob().decode('utf8', 'replace')

        def arr(dtype='<f4'):
            return np.frombuffer(blob(), dtype)

        version=num()
        if version not in (0x47534231,0x47534232,0x47534233,0x47534234):
            raise ValueError('Wrong scene format')
        textures = [(string(), blob()) for _ in range(num())]
        forests, rigs, parts = [], {}, []
        for fi in range(num()):
            name = string()
            forests.append(name)
            for ti in range(num()):
                parents, trs = arr('<i4'), arr().reshape(-1, 10)
                names = [string() for _ in range(num())]
                rigs[fi, ti] = Record(parents=parents, trs=trs, names=names)
            v, uv, indices = arr().reshape(-1, 6), arr().reshape(-1, 4), arr('<u4')
            for pi in range(num()):
                ti, bone, vs, nv, ix, ni, tex = ints(7)
                material = string()
                skin = np.frombuffer(read(nv*24), dtype=[('bone','<i2',4),('weight','<f4',4)]) if num() else None
                stride, pos, step, uvo, fmt = ints(5)
                inv = np.frombuffer(read(64), '<f4').reshape(4,4)
                faces=indices[ix:ix+ni].reshape(-1,3).astype('i8')-vs
                if faces.min()<0 or faces.max()>=nv:raise ValueError('Invalid native triangle indices')
                # Degenerate strip connectors and duplicate faces are invalid in Blender.
                # Keep their original index bytes in the PC pair.
                sorted_faces=np.sort(faces)
                keep=np.unique(sorted_faces,axis=0,return_index=True)[1]
                keep=keep[np.all(np.diff(sorted_faces[keep],axis=1)!=0,axis=1)]
                parts.append(Record(key=f'{fi}.{pi}', rig=(fi,ti), bone=bone, tex=tex,
                                    mat=material, v=v[vs:vs+nv], uv=uv[vs:vs+nv],
                                    faces=faces[np.sort(keep)],
                                    skin=skin, stride=stride, pos=pos, step=step, uvo=uvo,
                                    fmt=fmt, inv=inv, stream=blob(), extra=blob()))
                p=parts[-1]
                p.indices=b''
                p.address=None
                p.blend=0
                if version>=0x47534232:
                    p.primitive,p.indices,p.palette=num(),blob(),arr('<i4').tolist()
                    p.normal,p.nfmt,p.weights,p.wfmt,p.bones,p.bfmt=ints(6)
                    if version>=0x47534233:p.address=num()
                    if version>=0x47534234:p.blend=num()
        clips = []
        for i in range(num()):
            name = string()
            fi, ti, kind, frames, bones = ints(5)
            fps = struct.unpack('<f',read(4))[0]
            dim = num()
            masks, keys, values, packed, samples = arr('<u4'), arr('<i2'), arr(), blob(), arr()
            clips.append(Record(i=i, name=name, rig=(fi,ti), kind=kind, frames=frames, bones=bones,
                                fps=fps, dim=dim, masks=masks, keys=keys, values=values,
                                packed=packed, samples=samples))
        if f.read(1):
            raise ValueError('Unexpected trailing data')
        return Record(textures=textures, forests=forests, rigs=rigs, parts=parts, clips=clips)


def spline_samples(a,keys,block,dim):
    """Evaluate native PC segment end times at integer source frames."""
    if not keys:return np.tile(block[:dim],(a.frames,1))
    ends=np.asarray(keys,dtype=int)
    if np.any(np.diff(ends)<0):raise ValueError('Unsorted key times')
    f=np.arange(a.frames)
    seg=np.minimum(np.searchsorted(ends,f),len(ends)-1)
    start=np.r_[0,ends[:-1]][seg]
    t=np.clip((f-start)/np.maximum(1,ends[seg]-start),0,1).astype('f')[:,None]
    if a.kind==1:
        x,y,z,w=block.reshape(-1,dim,4)[seg].transpose(2,0,1)
        return ((x*t+y)*t+z)*t+w
    segments=block[dim:].reshape(-1,3,dim)
    p0=np.vstack((block[:dim],segments[:,2]))[seg]
    m0,m1,p1=segments[seg].transpose(1,0,2)
    return (2*t**3-3*t**2+1)*p0+(t**3-2*t**2+t)*m0+(-2*t**3+3*t**2)*p1+(t**3-t**2)*m1


def recover_clips(s,root):
    # Older scene.bin files preserve type 1 coefficients, but omit UV/float
    # counts. The matching original forest provides the layout and UV slots.
    if not any(a.kind in (1,4) for a in s.clips):return
    paths=list((root/'Source').glob('*.zif'))
    if len(paths)!=1:return
    data=zlib.decompress(paths[0].read_bytes())
    pos=4 if struct.unpack_from('<I',data)[0] in (len(data),len(data)-4) else 0
    while pos+16<=len(data):
        tag,length=struct.unpack_from('<4sI',data,pos)
        if tag==b'FORE':break
        if length<16:return
        pos+=length
    else:return
    base=pos+16
    def u(offset):return struct.unpack_from('<I',data,offset)[0]
    forests={}
    if u(base)>4096:return
    for i in range(u(base)):
        start=base+u(base+8+16*i)
        name=data[start:start+256].split(b'\0',1)[0].decode('utf8','replace')
        forests[name]=base+u(base+12+16*i)
    counters={}
    layouts={}
    for a in s.clips:
        index=counters.get(a.rig,0)
        counters[a.rig]=index+1
        if a.kind not in (1,4) or not 1<=a.frames<=200000 or a.rig not in s.rigs:continue
        try:
            fi,ti=a.rig
            forest=forests.get(s.forests[fi])
            if forest is None:continue
            if not 0<=ti<u(forest):continue
            tree=forest+u(forest+u(forest+4)+4*ti)
            if index>=u(tree+76):continue
            anim=forest+u(forest+u(tree+80)+12*index)
            kind,frames,bones,uv,scalars=struct.unpack_from('<5I',data,anim)
            if (kind,frames,bones)!=(a.kind,a.frames,a.bones) or uv>8192 or scalars>8192:continue
            if a.kind==1 and not a.keys.size and any(a.masks):
                # Visibility-only clips have no float payload, so older
                # bridges omitted the key directory. Recover it in place.
                cursor=anim+24+8*bones+4*len(a.masks)
                start=cursor
                for mask in a.masks:
                    for _ in range(int(mask).bit_count()):
                        count=struct.unpack_from('<H',data,cursor+2)[0]
                        cursor+=4+2*count
                if cursor<=forest+u(anim+20):
                    a.keys=np.frombuffer(data,'<i2',(cursor-start)//2,start).copy()
            if uv:layouts[a.rig]=(forest,uv)
            decode_extra(a,s.rigs[a.rig],uv,scalars)
        except (ValueError,IndexError,struct.error) as error:
            print('Preserving unsupported animation channels',a.i,a.name,error)
    for p in s.parts:
        if p.rig in layouts and p.address is not None:
            forest,count=layouts[p.rig]
            addr=forest+p.address+96
            if 0<=addr<len(data) and data[addr]<min(count,255):p.uv_anim=data[addr]


def decode_extra(a,sk,uv,scalars):
    si=vi=0
    extras={}
    samples=None
    if not a.samples.size and a.bones and len(sk.trs)>=a.bones:
        if a.bones*a.frames>8000000:raise ValueError('Large undecoded clip')
        samples=np.tile(sk.trs[:a.bones],(a.frames,1,1))
    def active(bit):
        return int(a.masks[bit//32])&(1<<(bit%32))
    def stream(dim):
        nonlocal si,vi
        n=int(a.keys[si+1])
        if n<0 or si+n+2>len(a.keys):raise ValueError('Invalid key count')
        keys=a.keys[si+2:si+2+n].tolist()
        si+=n+2
        if not dim:return keys
        length=dim*(4*n if a.kind==1 else 1+3*n)
        if not length or vi+length>len(a.values):raise ValueError('Incomplete curve')
        vi+=length
        return keys,a.values[vi-length:vi]
    for b in range(a.bones):
        for ch,dim in enumerate((3,4,3,0)):
            if not active(b*4+ch):continue
            if ch==3:
                times=stream(0)
                extras[f'Visible {b}']=(1-np.searchsorted(times,np.arange(a.frames),side='right')%2)[:,None]
                continue
            keys,block=stream(dim)
            if samples is not None:
                values=spline_samples(a,keys,block,dim)
                if dim==4:values/=np.maximum(np.linalg.norm(values,axis=1,keepdims=True),1e-8)
                off=(0,3,7)[ch]
                samples[:,b,off:off+dim]=values
    for i in range(uv):
        for ch,(name,dim) in enumerate((('Offset',2),('Angle',1),('Scale',2))):
            if active(4*(a.bones+i)+ch):
                keys,block=stream(dim)
                extras[f'UV {i} {name}']=spline_samples(a,keys,block,dim)
    for i in range(scalars):
        if active(4*(a.bones+uv)+i):
            keys,block=stream(1)
            extras[f'Float {i}']=spline_samples(a,keys,block,1)
    if not all(np.isfinite(v).all() for v in extras.values()):raise ValueError('Invalid animation values')
    a.extras=extras
    if samples is not None and (vi or extras or not any(a.masks)) and np.isfinite(samples).all():
        if not (vi or extras):a.rest_only=True
        a.samples=samples.ravel()
        a.recovered=True


def extra_curves(a,rig,curves):
    for name,values in getattr(a,'extras',{}).items():
        if name not in rig:rig[name]=[float(x) for x in values[0]]
        for i,col in enumerate(values.T):
            fc=curves.new('["'+name+'"]',index=i)
            frames=np.arange(len(col))
            if name.startswith('Visible '):frames=np.r_[0,np.flatnonzero(np.diff(col))+1]
            fc.keyframe_points.add(len(frames))
            fc.keyframe_points.foreach_set('co',np.column_stack((frames+1,col[frames])).astype('f').ravel())
            for pt in fc.keyframe_points:pt.interpolation='CONSTANT' if name.startswith('Visible ') else 'LINEAR'
            fc.update()


def bind_uv(mat,index,rig):
    if not mat or not mat.node_tree or index is None or rig is None:return
    tree=mat.node_tree
    tex=next((node for node in tree.nodes if node.type=='TEX_IMAGE' and 'gassar_dds_slot' in node),None)
    if not tex or mat.get('gassar_uv_motion'):return
    active=[(f'UV {index} {name}',socket,axes) for name,socket,axes in
            [('Offset','Location',(0,1)),('Angle','Rotation',(2,)),('Scale','Scale',(0,1))]
            if f'UV {index} {name}' in rig]
    if not active:return
    mapping=tree.nodes.new('ShaderNodeMapping')
    mapping.label='PC texture animation'
    mapping.location=tex.location.x-240,tex.location.y
    coord=tree.nodes.new('ShaderNodeTexCoord')
    coord.location=mapping.location.x-200,mapping.location.y
    tree.links.new(coord.outputs['UV'],mapping.inputs['Vector'])
    tree.links.new(mapping.outputs[0],tex.inputs['Vector'])
    for key,socket,axes in active:
        for i,axis in enumerate(axes):
            driver=mapping.inputs[socket].driver_add('default_value',axis).driver
            driver.type='AVERAGE'
            var=driver.variables.new()
            var.type='SINGLE_PROP'
            var.targets[0].id=rig
            var.targets[0].data_path=f'["{key}"][{i}]'
    mat['gassar_uv_motion']=True


def channels(a):
    si = vi = po = 0
    for b in range(a.bones):
        mask = int(a.masks[b//8]) >> (b%8*4)
        for ch in range(4):
            if not mask & (1 << ch):
                continue
            count = int(a.keys[si+1])
            keys = a.keys[si+2:si+2+count].astype(int).tolist()
            si += count+2
            if ch == 3:
                continue
            dim = a.dim if ch == 1 else 3
            length = dim*(4*count if a.kind == 1 else 1+3*count)
            width = 4 if a.kind == 8 else 1 if a.kind in (9,10) else 2
            yield Record(b=b,ch=ch,keys=keys,dim=dim,vi=vi,n=length,po=po,width=width)
            vi += length
            po = (po+8+width*length+3)&~3


def quat(row):
    q = Quaternion((float(row[6]), *row[3:6]))
    q.normalize()
    return q


def rig_object(key, sk, col):
    data = bpy.data.armatures.new(f'Rig {key}')
    rig = bpy.data.objects.new(data.name, data)
    col.objects.link(rig)
    rig.rotation_euler.x = math.pi/2
    rig['gassar_rig'] = str(key)
    bpy.context.view_layer.objects.active = rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    eb = data.edit_bones
    bones = []
    worlds = {}
    def world(b):
        if b not in worlds:
            row = sk.trs[b]
            parent = int(sk.parents[b])
            worlds[b] = Matrix.Identity(4)
            local = Matrix.LocRotScale(Vector(row[:3]), quat(row), Vector(row[7:10]))
            worlds[b] = world(parent) @ local if 0 <= parent < len(sk.parents) else local
        return worlds[b]
    for b in range(len(sk.parents)):
        name = sk.names[b] if b < len(sk.names) else 'Branch'
        bone = eb.new(f'{b:04d} {name}')
        bone.head, bone.tail = (0,0,0),(0,0.12,0)
        bone.matrix = world(b).normalized()
        bones.append(bone)
    for i, p in enumerate(sk.parents):
        if 0 <= p < len(bones) and p != i:
            bones[i].parent = bones[int(p)]
    bpy.ops.object.mode_set(mode='OBJECT')
    rig.select_set(False)
    rig.show_in_front = False
    data.display_type = 'STICK'
    return rig


def curves_of(action):
    return action.layers[0].strips[0].channelbag(action.slots[0]).fcurves


def action_hash(action,extras_only=False):
    h = hashlib.sha256()
    for fc in curves_of(action):
        if extras_only and not fc.data_path.startswith('[\"'):continue
        h.update(f'{fc.data_path}:{fc.array_index}'.encode())
        pts = np.empty(len(fc.keyframe_points)*2, 'f')
        fc.keyframe_points.foreach_get('co',pts)
        h.update(pts.tobytes())
    return h.hexdigest()


def pose_values(row, bind, ch):
    q = quat(bind).inverted()
    if ch == 0:
        return q @ (Vector(row[:3])-Vector(bind[:3]))
    if ch == 1:
        return q @ quat(row)
    return [row[i]/bind[i] if abs(bind[i])>1e-8 else 1 for i in range(7,10)]


def add_action(a, sk, rig):
    samples = a.samples.reshape(a.frames,a.bones,10)
    action = bpy.data.actions.new(f'{a.name} [{a.i}]')
    action.use_fake_user = True
    action['gassar_clip'] = a.i
    action['source_fps'] = a.fps
    action.use_frame_range = True
    action.frame_start, action.frame_end = 1, max(2,a.frames)
    slot = action.slots.new('OBJECT',rig.name)
    strip = action.layers.new('PC animation').strips.new(type='KEYFRAME')
    curves = strip.channelbags.new(slot).fcurves
    for c in channels(a):
        if c.b >= len(sk.trs):
            continue
        bone = rig.pose.bones[sk.blender_names[c.b]]
        prop = ('location','rotation_quaternion','scale')[c.ch]
        path = bone.path_from_id(prop)
        frames = sorted({0, a.frames-1, *(k for k in c.keys if 0<=k<a.frames)})
        vals = [pose_values(samples[f,c.b],sk.trs[c.b],c.ch) for f in frames]
        if c.ch == 1:
            for j in range(1,len(vals)):
                if vals[j].dot(vals[j-1])<0:
                    vals[j].negate()
        for i in range(len(vals[0])):
            fc = curves.new(path,index=i)
            fc.keyframe_points.add(len(frames))
            fc.keyframe_points.foreach_set('co',[x for f,v in zip(frames,vals) for x in (f+1,float(v[i]))])
            for point in fc.keyframe_points:
                point.interpolation='LINEAR'
            fc.update()
    if getattr(a,'rest_only',False):
        action['gassar_rest_only']=True
        # A timed bind pose is a real entry but has no moving channels.
        rig['PC bind pose']=0.
        fc=curves.new('["PC bind pose"]')
        fc.keyframe_points.insert(1,0)
        if a.frames>1:fc.keyframe_points.insert(a.frames,0)
    extra_curves(a,rig,curves)
    action['gassar_rig']=str(a.rig)
    action['gassar_tree']=sk.names[0] if sk.names else rig.name
    action['source_hash'] = action_hash(action)
    action['extra_hash']=action_hash(action,True)
    ad = rig.animation_data_create()
    # Give every clip an explicit rig binding. Keep preview strips muted so
    # switching the active action never blends unrelated animations.
    track=ad.nla_tracks.new()
    track.name=action.name
    track.mute=True
    strip=track.strips.new(action.name,1,action)
    strip.action_slot=slot
    strip.extrapolation='NOTHING'
    if not getattr(a,'rest_only',False) and (ad.action is None or (a.name=='Speed1' and not ad.action.name.startswith('Speed1 ['))):
        ad.action=action
        ad.action_slot=slot


def preview_surface(mat,tex,shader,images,blend,fps):
    """Blender display only. Keep the tagged source node for DDS replacements."""
    tree=mat.node_tree
    link=tree.links.new
    name=tex.image.name[6:].upper()
    def new(kind,x,y):
        n=tree.nodes.new('ShaderNode'+kind)
        n.location=(x,y)
        return n
    def scroll(source,target,scale,speed):
        mapping=new('Mapping',target.location.x-240,target.location.y)
        mapping.inputs['Scale'].default_value=(scale,scale,scale)
        link(source,mapping.inputs['Vector'])
        for i,rate in enumerate(speed):
            if rate:
                mapping.inputs['Location'].driver_add('default_value',i).driver.expression=f'frame*{rate/fps}'
        link(mapping.outputs[0],target.inputs['Vector'])
    output=tree.nodes.get('Material Output')
    if blend==4:
        # Add light without covering the surface behind the particle quad.
        shader.location=(50,-520)
        emission=new('Emission',80,240)
        link(tex.outputs['Color'],emission.inputs['Color'])
        strength=tex.outputs['Alpha']
        if name=='SEA_SPARKLES.TGA' and 'SEA_SPARKLES_MASK.TGA' in images:
            mask=new('TexImage',-660,-220)
            mask.image=images['SEA_SPARKLES_MASK.TGA']
            uv=new('UVMap',-900,-220)
            uv.uv_map='UV2'
            link(uv.outputs[0],mask.inputs['Vector'])
            for i,value in enumerate((mask.outputs['Alpha'],mask.outputs['Color'],.22)):
                mul=new('Math',-360+i*175,-140)
                mul.operation='MULTIPLY'
                link(strength,mul.inputs[0])
                if isinstance(value,float):mul.inputs[1].default_value=value
                else:link(value,mul.inputs[1])
                strength=mul.outputs[0]
        link(strength,emission.inputs['Strength'])
        add=new('AddShader',320,220)
        link(emission.outputs[0],add.inputs[0])
        link(new('BsdfTransparent',100,20).outputs[0],add.inputs[1])
        output.location=(560,220)
        link(add.outputs[0],output.inputs['Surface'])
        mat.surface_render_method='BLENDED'
        return
    if name.startswith('SKY_'):
        mat.use_backface_culling=True
        emission=new('Emission',0,420)
        link(tex.outputs['Color'],emission.inputs[0])
        link(emission.outputs[0],output.inputs['Surface'])
        return
    if name=='SSH_WALL_WATERFALL.TGA':
        scroll(new('TexCoord',-900,240).outputs['UV'],tex,1,(0,.24))
        shader.inputs['Roughness'].default_value=.28
        return
    pool=mat.name.split('.')[0]=='Pool' and name.startswith('WATER_NORMAL')
    if not pool and name!='SSH_REEF_SEA.TGA':return
    if pool:
        tree.links.remove(shader.inputs['Base Color'].links[0])
        shader.inputs['Base Color'].default_value=(.025,.48,.68,1)
        waves=tex
    else:
        shader.inputs['Alpha'].default_value=.92
        waves=new('TexImage',-840,-180)
        waves.image=images.get('WATER_NORMAL.TGA')
        if not waves.image:
            tree.nodes.remove(waves)
            return
    shader.inputs['Roughness'].default_value=.17
    shader.inputs['IOR'].default_value=1.333
    # PC water packs the two horizontal normal components in alpha and green.
    waves.location=(-840,-180)
    waves.image.colorspace_settings.name='Non-Color'
    waves.image.alpha_mode='CHANNEL_PACKED'
    scroll(new('NewGeometry',-1340,-180).outputs['Position'],waves,.035 if pool else .012,(.013,-.009))
    split=new('SeparateColor',-540,-180)
    link(waves.outputs['Color'],split.inputs[0])
    combine=new('CombineColor',-340,-180)
    link(waves.outputs['Alpha'],combine.inputs[0])
    link(split.outputs['Green'],combine.inputs[1])
    combine.inputs[2].default_value=1
    normal=new('NormalMap',-150,-180)
    normal.space='WORLD'
    normal.inputs['Strength'].default_value=.42
    link(combine.outputs[0],normal.inputs['Color'])
    link(normal.outputs[0],shader.inputs['Normal'])


def make_scene(s, root):
    recover_clips(s,root)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene['gassar_native_uv']=True
    scene.render.fps=round(next((a.fps for a in s.clips if a.samples.size and 1<=a.fps<=240),30))
    scene.frame_end=max([1]+[a.frames for a in s.clips if a.samples.size])
    track=any(name.lower()=='track.forest' for name in s.forests)
    cols=[]
    for name in s.forests:
        col=bpy.data.collections.new(name)
        scene.collection.children.link(col)
        if (any(k in name.lower() for k in ('effect','shadow','lensflare')) or
                (track and name.lower() in ('cameras.forest','envmap.forest'))):
            col.hide_viewport=True
            col.hide_render=True
        cols.append(col)
    tex=root.resolve()/'Textures'
    tex.mkdir(exist_ok=True)
    images={}
    texture_names=[]
    for i,(name,dds) in enumerate(s.textures):
        if not dds: continue
        path=tex/f'{i:05d}.dds'
        texture_names.append(path.name+'    '+name)
        if not path.exists(): path.write_bytes(dds)
        try:
            img=bpy.data.images.load(str(path))
            img.filepath='//Textures/'+path.name
            img.name=f'{i:05d} {name}'
            img.use_fake_user=True
            images[i]=img
        except RuntimeError:
            print('DDS retained externally',name)
    (tex/'names.txt').write_text('\n'.join(texture_names),encoding='utf8')
    rigs={}
    animated={a.rig for a in s.clips if a.samples.size}
    animated.update(p.rig for p in s.parts if p.skin is not None)
    for k in sorted(animated):
        sk=s.rigs[k]
        if not len(sk.parents): continue
        rig=rig_object(k,sk,cols[k[0]])
        rigs[k]=rig
        names={int(b.name[:4]):b.name for b in rig.data.bones}
        sk.blender_names=[names[i] for i in range(len(sk.parents))]
    materials={}
    by_name={}
    for i,img in images.items():by_name.setdefault(s.textures[i][0].upper(),img)
    eyes=next((images[i] for i,(name,_) in enumerate(s.textures) if name=='AIAI_EYE_ALL.TGA' and i in images),None)
    preview_focus=None
    for p in s.parts:
        data=bpy.data.meshes.new(p.key)
        data.from_pydata(p.v[:,:3].tolist(),[],p.faces.tolist())
        data.update()
        obj=bpy.data.objects.new(f'{p.key} {p.mat}',data)
        cols[p.rig[0]].objects.link(obj)
        obj['gassar_part']=p.key
        obj['source_vertices']=len(p.v)
        obj['source_triangles']=len(p.faces)
        obj['texture_slot']=p.tex
        if p.indices and p.skin is not None:obj['bone_palette']=p.palette
        obj['tree']=p.rig[1]
        obj.rotation_euler.x=math.pi/2
        if len(p.uv)==len(p.v):
            for j in (0,2):
                if j and not (p.fmt in (3,16) or p.uv[:,2:].any()):continue
                uv=data.uv_layers.new(name='UVMap' if not j else 'UV2')
                xy=p.uv[p.faces.ravel(),j:j+2].copy()
                uv.data.foreach_set('uv',xy.ravel())
            data.uv_layers.active_index=0
            data.uv_layers[0].active_render=True
        data.polygons.foreach_set('use_smooth',np.ones(len(data.polygons),dtype=bool))
        if len(p.faces) and np.isfinite(p.v[:,3:]).all():
            data.normals_split_custom_set_from_vertices(p.v[:,3:].tolist())
        tinted=p.mat.startswith('Tint_') and p.stride==28 and len(p.stream)>=28*len(p.v)
        if tinted:
            rgba=np.frombuffer(p.stream,'u1',28*len(p.v)).reshape(-1,28)[:,[22,21,20,23]]
            attr=data.color_attributes.new(name='Color',type='BYTE_COLOR',domain='POINT')
            attr.data.foreach_set('color_srgb',(rgba.astype('f')/255).ravel())
        key=(p.mat,p.tex,p.blend,tinted,(p.rig,p.uv_anim) if hasattr(p,'uv_anim') else None)
        if key not in materials:
            mat=bpy.data.materials.new(p.mat or 'Material')
            mat.use_nodes=True
            if p.tex in images:
                nodes=mat.node_tree.nodes
                node=nodes.new('ShaderNodeTexImage')
                node.image=images[p.tex]
                node['gassar_source_image']=node.image
                node['gassar_dds_slot']=p.tex
                node.label=f'Diffuse {p.tex:05d}'
                node.location=(-420,240)
                link=mat.node_tree.links.new
                shader=nodes.get('Principled BSDF')
                color=node.outputs['Color']
                if p.blend in (1,2):
                    alpha=node.outputs['Alpha']
                    if p.blend==1:
                        test=nodes.new('ShaderNodeMath')
                        test.operation='GREATER_THAN'
                        test.inputs[1].default_value=.49999
                        test.location=(-200,-160)
                        link(alpha,test.inputs[0])
                        alpha=test.outputs[0]
                    link(alpha,shader.inputs['Alpha'])
                if eyes and p.mat=='FACE' and s.textures[p.tex][0]=='AIAI_FACE.TGA':
                    # Mirror the viewport shader. UV2 selects skin, UVMap selects the eye atlas.
                    eye=nodes.new('ShaderNodeTexImage')
                    eye.image=eyes
                    for tex,uvname,y in [(node,'UV2',360),(eye,'UVMap',30)]:
                        mapping=nodes.new('ShaderNodeUVMap')
                        mapping.uv_map=uvname
                        mapping.location=(-1080,y)
                        tex.location=(-840,y)
                        link(mapping.outputs['UV'],tex.inputs['Vector'])
                    mix=nodes.new('ShaderNodeMixRGB')
                    mix.location=(-360,260)
                    link(eye.outputs['Alpha'],mix.inputs[0])
                    link(color,mix.inputs[1])
                    link(eye.outputs['Color'],mix.inputs[2])
                    color=mix.outputs[0]
                    shader.inputs['Roughness'].default_value=0.85
                if tinted:
                    attr=nodes.new('ShaderNodeVertexColor')
                    attr.layer_name='Color'
                    if p.blend==2:
                        opacity=nodes.new('ShaderNodeMath')
                        opacity.operation='MULTIPLY'
                        opacity.label='Texture × vertex opacity'
                        opacity.location=(-200,-200)
                        link(node.outputs['Alpha'],opacity.inputs[0])
                        link(attr.outputs['Alpha'],opacity.inputs[1])
                        link(opacity.outputs[0],shader.inputs['Alpha'])
                    tint=nodes.new('ShaderNodeMixRGB')
                    tint.blend_type='MULTIPLY'
                    tint.inputs[0].default_value=1
                    link(color,tint.inputs[1])
                    link(attr.outputs['Color'],tint.inputs[2])
                    color=tint.outputs[0]
                link(color,shader.inputs['Base Color'])
                if track:preview_surface(mat,node,shader,by_name,p.blend,scene.render.fps)
            materials[key]=mat
        data.materials.append(materials[key])
        if track and p.tex in images:
            texture_name=s.textures[p.tex][0].upper()
            if texture_name.startswith('SKY_'):
                obj.visible_shadow=False
                obj.visible_diffuse=False
            if preview_focus is None and p.mat=='Pool' and texture_name.startswith('WATER_NORMAL'):
                preview_focus=obj
        if p.rig in rigs:
            rig=rigs[p.rig]
            names=s.rigs[p.rig].blender_names
            def group(b):
                return obj.vertex_groups.get(names[b]) or obj.vertex_groups.new(name=names[b])
            if p.skin is not None:
                for j,v in enumerate(p.skin):
                    for b,w in zip(v['bone'],v['weight']):
                        if 0<=b<len(names) and w>0:group(b).add([j],float(w),'REPLACE')
            elif 0<=p.bone<len(names):
                group(p.bone).add(list(range(len(p.v))),1,'REPLACE')
            obj.modifiers.new('PC rig','ARMATURE').object=rig
    for a in s.clips:
        if a.samples.size and a.rig in rigs:
            add_action(a,s.rigs[a.rig],rigs[a.rig])
    by_key={o.get('gassar_part'):o for o in scene.objects if o.type=='MESH'}
    for part in s.parts:
        if hasattr(part,'uv_anim') and part.key in by_key:
            bind_uv(by_key[part.key].active_material,part.uv_anim,rigs.get(part.rig))
    scene.frame_set(1)
    source_pair=Pair(root)
    export_track(source_pair)
    lighting=source_pair.lighting()
    if lighting:
        for path,data in zip(pcrt_paths(source_pair.files[0]),lighting):
            stored=root/'Source'/'PCRT'/path.name
            stored.parent.mkdir(exist_ok=True)
            if not stored.exists():stored.write_bytes(data)
            scene['gassar_pcrt_'+path.suffix[1:]]=hashlib.sha256(data).hexdigest()
    if source_pair.light_warning:print(source_pair.light_warning)
    if track:
        scene.world=bpy.data.worlds.new('Track daylight')
        scene.world.color=(.48,.65,.85)
        sun=bpy.data.lights.new('Track sunlight','SUN')
        sun.energy=2.2
        sun.angle=.12
        light=bpy.data.objects.new('Track sunlight',sun)
        scene.collection.objects.link(light)
        light.rotation_euler=(.48,-.52,-.35)
    for area in bpy.context.screen.areas:
        if area.type=='VIEW_3D':
            area.spaces.active.shading.color_type='TEXTURE'
            if eyes or track:area.spaces.active.shading.type='MATERIAL'
            if track:
                area.spaces.active.shading.use_scene_lights=True
                area.spaces.active.overlay.show_extras=False
                if preview_focus is not None:
                    view=area.spaces.active.region_3d
                    center=sum((Vector(c) for c in preview_focus.bound_box),Vector())/8
                    view.view_location=preview_focus.matrix_world @ center
                    view.view_distance=460
                    view.view_rotation=Vector((-120,220,-330)).to_track_quat('-Z','Y')
            area.spaces.active.overlay.show_bones=False
            area.spaces.active.clip_end=50000
    for p in (root/'Source').glob('*'):
        if p.suffix.lower() in ('.zif','.zig'):
            scene['gassar_'+p.suffix[1:].lower()]=hashlib.sha256(p.read_bytes()).hexdigest()
    (root/'Clips.txt').write_text('\n'.join(
        f'{a.i}    {a.name}   {a.frames} frames   {a.fps:g} fps   '+
        ('Bind pose' if getattr(a,'rest_only',False) else 'Action' if a.samples.size else 'Preserved in source') for a in s.clips),encoding='utf8')
    scene['gassar_id']=hashlib.sha256((root/'scene.bin').read_bytes()).hexdigest()
    bpy.ops.wm.save_as_mainfile(filepath=str(root/'Scene.blend'),relative_remap=False)
    print('Exported',len(s.parts),'parts',len(images),'textures',len(bpy.data.actions),'actions')




def pcrt_paths(main):
    return tuple(main.with_name(main.stem+'_PCRT_SH_Data'+ext) for ext in ('.zif','.zig'))


def original_lighting(files,compressed):
    # Older projects and renamed Windows copies may have no adjacent companions.
    # Only use a local reference when BOTH compressed main files match exactly.
    import os
    import re
    steam=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Steam'
    library=steam/'steamapps/common/Misiis/Tracks/Resource/Tracks'
    roots=[library]
    if os.getenv('GASSAR_TRACKS'):roots.insert(0,Path(os.environ['GASSAR_TRACKS']))
    name=re.sub(r' - Copy(?: \(\d+\))?$','',files[0].stem,flags=re.I)
    for folder in roots:
        main=folder/(name+'.zif')
        paths=pcrt_paths(main)
        if not all(p.is_file() for p in paths):continue
        if all(p.is_file() and p.read_bytes()==b for p,b in zip((main,main.with_suffix('.zig')),compressed)):
            return paths


def validate_lighting(nav,sh,gpu):
    if sh[4:8]!=b'SH01' or gpu!=bytes(4):raise ValueError('Invalid PC PCRT pair')
    count,table=struct.unpack_from('<II',sh,20)
    version=struct.unpack_from('<I',nav,4)[0]
    expected=struct.unpack_from('<I',nav,24)[0]
    start=struct.unpack_from('<I',nav,76 if version>=9 else 68)[0]
    if count!=expected or not count:
        raise ValueError(f'PCRT has {count} lighting records for {expected} waypoints')
    for i in range(count):
        offset,num=struct.unpack_from('<II',sh,20+table+i*8)
        if not num or 20+offset+144*num>len(sh):raise ValueError('Invalid PCRT sample range')
        center=struct.unpack_from('<3f',sh,20+offset+128)
        waypoint=struct.unpack_from('<3f',nav,start+176*i)
        # All 27 original PC courses have center samples within four units.
        if not math.dist(center,waypoint)<=5:
            raise ValueError(f'PCRT location differs at waypoint {i+1}')


class Pair:
    """Keep unknown chunks intact. GPU pointer values are relative to each forest."""
    def __init__(self,root):
        self.files=[root] if root.is_file() else list((root/'Source').glob('*.zif'))
        if len(self.files)!=1:raise ValueError('Expected one original PC pair')
        self.files.append(self.files[0].with_suffix('.zig'))
        self.z=[p.read_bytes() for p in self.files]
        self.raw=[zlib.decompress(b) for b in self.z]
        self.out=[bytearray(b) for b in self.raw]
        self.edits=[]
        self.light_warning=''
        self.has_lighting=False
        self.chunks={}
        self.growth={}
        self.clip_jobs={}
        raw=self.raw[0]
        at=4 if struct.unpack_from('<I',raw)[0] in (len(raw),len(raw)-4) else 0
        while at+16<=len(raw):
            tag,size,n=struct.unpack_from('<4sII',raw,at)
            if size<16 or at+size>len(raw) or n>size-16:break
            self.chunks.setdefault(tag,(at+16,n))
            at+=size

    def lighting(self):
        if b'TRAK' not in self.chunks:return
        main=self.files[0]
        paths=pcrt_paths(main.parent/'PCRT'/main.name)
        if not any(p.exists() for p in paths):paths=pcrt_paths(main)
        try:
            if not any(p.exists() for p in paths):
                paths=original_lighting(self.files,self.z)
            if not paths or not all(p.is_file() for p in paths):
                raise ValueError('Missing matching PCRT pair')
            data=tuple(p.read_bytes() for p in paths)
            start,size=self.chunks[b'TRAK']
            validate_lighting(self.out[0][start:start+size],*(zlib.decompress(b) for b in data))
            return data
        except (ValueError,OSError,zlib.error,struct.error) as error:
            self.light_warning=f'{error}. Exporting track only without PCRT.'

    def forests(self):
        start,n=self.chunks[b'FORE']
        data=self.raw[0]
        count=struct.unpack_from('<I',data,start)[0]
        if 4+count*16>n:raise ValueError('Invalid forest library')
        for j in range(count):
            at=start+4+j*16
            _,name,cpu,gpu=struct.unpack_from('<4I',data,at)
            end=data.find(b'\0',start+name,start+n)
            yield data[start+name:end].decode('utf8','replace'),start+cpu,gpu,at+12

    def append_gpu(self,gpu,data):
        boundary=min([f[2] for f in self.forests() if f[2]>gpu]+[len(self.raw[1])-self.prefix])
        block=self.growth.setdefault(boundary,bytearray())
        block.extend(bytes(-(boundary+len(block))%16))
        offset=boundary-gpu+len(block)
        if offset+len(data)>0x7fffffff:raise ValueError('PC forest pointer range exceeded')
        block.extend(data)
        return offset

    def texture(self,name,old,new):
        if old==new:return
        if len(new)<128 or any(new[i:j]!=old[i:j] for i,j in [(0,8),(24,28),(76,108),(112,116)]):
            raise ValueError(f'{name}: keep the original DDS format and texture type')
        if new[12:20]==old[12:20] and new[28:32]==old[28:32]:
            self.patch('DDS '+name,old,old[:128]+new[128:])
            return
        h,w=struct.unpack_from('<II',new,12)
        levels=max(1,struct.unpack_from('<I',new,28)[0])
        code=new[84:88]
        if not w or not h or levels>max(w,h).bit_length() or any(new[112:116]):
            raise ValueError(f'{name}: invalid or unsupported DDS dimensions')
        size=128
        for i in range(levels):
            x,y=max(1,w>>i),max(1,h>>i)
            if code in (b'DXT1',b'DXT3',b'DXT5'):
                size+=((x+3)//4)*((y+3)//4)*(8 if code==b'DXT1' else 16)
            elif new[88:92]==struct.pack('<I',32):size+=x*y*4
            else:raise ValueError(f'{name}: unsupported DDS format for resizing')
        if size!=len(new):raise ValueError(f'{name}: incorrect DDS mip data size')
        cpu,video=self.raw
        found=[]
        start,n=self.chunks[b'FORE']
        for _,base,gpu,_ in self.forests():
            end=min([f[1] for f in self.forests() if f[1]>base]+[start+n])
            boundary=min([f[2] for f in self.forests() if f[2]>gpu]+[len(video)-self.prefix])
            off=video.find(old,gpu+self.prefix,boundary+self.prefix)
            while off>=0:
                ptr=struct.pack('<I',off-gpu-self.prefix)
                k=cpu.find(ptr,base+8,end)
                while k>=0:
                    text=base+struct.unpack_from('<I',cpu,k-8)[0]
                    if k%4==0 and cpu.startswith(name.encode()+b'\0',text):
                        found.append((gpu,k))
                    k=cpu.find(ptr,k+1,end)
                off=video.find(old,off+1,boundary+self.prefix)
        if len(found)!=1:raise ValueError(f'{name}: ambiguous DDS pointer')
        gpu,k=found[0]
        struct.pack_into('<I',self.out[0],k,self.append_gpu(gpu,new))
        self.edits.append(f'{name} resized to {w} x {h}, {levels} levels')

    def resize(self,p,stream,indices,nv):
        matches=[f for f in self.forests() if f[0]==self.names[p.rig[0]]]
        if len(matches)!=1:raise ValueError(f'{p.key}: unrecognized forest')
        name,base,gpu,_=matches[0]
        cpu,video=self.raw
        _,end=self.chunks[b'FORE']
        end+=self.chunks[b'FORE'][0]
        gpu0=gpu+self.prefix
        def verify(q):
            if q<base or q+20>end:return None
            count,ip,_,vs,kind=struct.unpack_from('<5I',cpu,q)
            if count*2!=len(p.indices) or kind!=p.primitive or base+vs+24>end:return None
            stride,vertices,vp=struct.unpack_from('<3I',cpu,base+vs+12)
            if stride!=p.stride or vertices!=len(p.v):return None
            if not video.startswith(p.indices,gpu0+ip) or not video.startswith(p.stream,gpu0+vp):return None
            return base+vs
        if p.address is not None:
            q=base+p.address+0x8c
            vs=verify(q)
        else:
            found=[]
            key=struct.pack('<I',len(p.indices)//2)
            at=cpu.find(key,base,end)
            while at>=0:
                if verify(at):found.append(at)
                at=cpu.find(key,at+1,end)
            if len(found)!=1:raise ValueError(f'{p.key}: export a fresh Blender project before resizing')
            q=found[0]
            vs=verify(q)
        if not vs:raise ValueError(f'{p.key}: native stream pointers could not be verified')
        if self.out[0][vs+16:vs+24]!=cpu[vs+16:vs+24]:
            raise ValueError(f'{p.key}: this stream is shared by several primitives')
        struct.pack_into('<II',self.out[0],q,len(indices)//2,self.append_gpu(gpu,indices))
        struct.pack_into('<II',self.out[0],vs+16,nv,self.append_gpu(gpu,stream))
        self.edits.append(f'Mesh {p.key} resized to {nv} vertices, {len(indices)//6} triangles')

    def patch(self,label,old,new):
        new=bytes(new)
        if old==new:return
        if len(old)!=len(new) or len(old)<12:
            raise ValueError(f'{label}: unsupported native buffer size')
        hits=[]
        for i,b in enumerate(self.raw):
            at=b.find(old)
            if at>=0:
                if b.find(old,at+1)>=0:raise ValueError(f'{label}: duplicate native buffers')
                hits.append((i,at))
        if len(hits)!=1:raise ValueError(f'{label}: cannot uniquely locate native data')
        i,at=hits[0]
        if self.out[i][at:at+len(old)]!=old:
            if self.out[i][at:at+len(old)]==new:return
            raise ValueError(f'{label}: conflicting edits to a shared buffer')
        self.out[i][at:at+len(old)]=new
        self.edits.append(label)

    def save(self,dest):
        if self.growth:
            # Insert before the following forest, retaining its original page alignment.
            for boundary,block in sorted(self.growth.items(),reverse=True):
                block.extend(bytes(-len(block)%4096))
                at=boundary+self.prefix
                self.out[1][at:at]=block
            for _,_,gpu,ptr in self.forests():
                shift=sum(len(block) for end,block in self.growth.items() if end<=gpu)
                struct.pack_into('<I',self.out[0],ptr,gpu+shift)
            if self.prefix:
                struct.pack_into('<I',self.out[1],0,len(self.out[1])-self.prefix+self.prefix_bias)
        finish_collision(self)
        lighting=self.lighting()
        if lighting:
            for path,data in zip(pcrt_paths(self.files[0]),lighting):
                digest=bpy.context.scene.get('gassar_pcrt_'+path.suffix[1:])
                if digest and digest!=hashlib.sha256(data).hexdigest():
                    raise ValueError('Original PCRT changed. Restore the matching lighting files.')
        if self.clip_jobs or getattr(self,'intro_jobs',None):
            if __package__:from .CameraWriter import finish
            else:from CameraWriter import finish
            finish(self)
        dest.mkdir()
        for p,src,b,raw in zip(self.files,self.z,self.out,self.raw):
            payload=src if b==raw else zlib.compress(b,9)
            if zlib.decompress(payload)!=b:raise ValueError('Compression verification failed')
            (dest/p.name).write_bytes(payload)
        if lighting:
            for path,data in zip(pcrt_paths(self.files[0]),lighting):(dest/path.name).write_bytes(data)
            self.has_lighting=True
        report='\n'.join(self.edits) or 'Original pair, unchanged'
        if getattr(self,'locator_warning',None):report+='\n'+self.locator_warning
        if lighting:report+='\nOriginal PCRT lighting preserved'
        if self.light_warning:report+='\n'+self.light_warning
        (dest/'changes.txt').write_text(report,encoding='utf8')


def update_weights(p,obj,stream):
    if p.skin is None or not p.indices:return
    names={g.index:g.name for g in obj.vertex_groups}
    for j,v in enumerate(obj.data.vertices):
        source=p.skin[min(j,len(p.skin)-1)]
        old={int(b):float(w) for b,w in zip(source['bone'],source['weight']) if b>=0 and w>0}
        new={int(names[g.group].split(' ')[0]):g.weight for g in v.groups if g.weight>0}
        if old.keys()==new.keys() and all(abs(old[k]-new[k])<1e-6 for k in old):continue
        if not new or len(new)>4 or not set(new).issubset(p.palette):
            raise ValueError(f'{obj.name}: use 1–4 influences from the original bone palette')
        if p.wfmt not in (4,8) or p.bfmt not in (4,5,8) or min(p.weights,p.bones)<0:
            raise ValueError(f'{obj.name}: unsupported skin encoding')
        base=j*abs(p.stride)
        order=sorted(new,key=new.get,reverse=True)
        weights=[round(255*new[b]/sum(new.values())) for b in order]
        weights[0]+=255-sum(weights)
        indices=[p.palette.index(b) for b in order]
        struct.pack_into('4B',stream,base+p.weights,*(weights+[0]*(4-len(order))))
        struct.pack_into('4B',stream,base+p.bones,*(indices+[0]*(4-len(order))))


def encode_uv(obj,p,fmt,vertex,values):
    try:
        if p.fmt==9:values=[round(float(x)*32767) for x in values]
        return struct.pack('<'+fmt*len(values),*values)
    except (OverflowError,struct.error) as error:
        raise ValueError(f'{obj.name}: UV outside the native format range at vertex {vertex}') from error


def split_uv_seams(p,obj,stream,ids,uv,fmt,different):
    """Clone complete native records only where encoded UVs disagree."""
    data=obj.data
    nv=len(data.vertices)
    if (p.stride<=0 or not p.indices or p.primitive==5 or
        not np.array_equal(np.frombuffer(p.indices,'<u2'),p.faces.ravel())):
        raise ValueError(f'{obj.name}: new UV seams need an indexed triangle list without morphs or filtered faces')
    if len(stream)!=nv*p.stride:
        raise ValueError(f'{obj.name}: cannot split a nonstandard vertex buffer')
    mapped=np.empty(len(ids),'i')
    variants={}
    claimed=set()
    # Keep untouched corners on the original indices, regardless of face order.
    for corner in np.argsort(different,kind='stable'):
        vertex=int(ids[corner])
        packed=encode_uv(obj,p,fmt,vertex,uv[corner])
        key=(vertex,packed)
        if key not in variants:
            if vertex in claimed:
                if nv>=65535:raise ValueError(f'{obj.name}: UV seams exceed 65,535 vertices. Split the mesh into parts.')
                start=vertex*p.stride
                stream.extend(stream[start:start+p.stride])
                target=nv
                nv+=1
            else:
                claimed.add(vertex)
                target=vertex
            at=target*p.stride+p.uvo
            stream[at:at+len(packed)]=packed
            variants[key]=target
        mapped[corner]=variants[key]
    data.calc_loop_triangles()
    corners=np.empty(3*len(data.loop_triangles),'i')
    data.loop_triangles.foreach_get('loops',corners)
    return mapped[corners].astype('<u2').tobytes(),nv


def update_mesh(pair,p,obj):
    data=obj.data
    nv=len(data.vertices)
    if not 0<nv<=65535:
        raise ValueError(f'{obj.name}: PC indices are 16-bit. Split geometry across mesh parts.')
    ids=np.empty(len(data.loops),'i')
    data.loops.foreach_get('vertex_index',ids)
    topology=nv!=len(p.v) or not np.array_equal(ids,p.faces.ravel()) or len(data.polygons)!=len(p.faces)
    if topology:
        if not p.indices or p.primitive==5 or 65535 in np.frombuffer(p.indices,'<u2') or p.stride<0:
            raise ValueError(f'{obj.name}: keep strip and morph topology intact')
        data.calc_loop_triangles()
        triangles=np.empty(len(data.loop_triangles)*3,'i')
        data.loop_triangles.foreach_get('vertices',triangles)
        if not len(triangles):raise ValueError(f'{obj.name}: no triangles')
        index_bytes=triangles.astype('<u2').tobytes()
    if any(m.type!='ARMATURE' for m in obj.modifiers):
        raise ValueError(f'{obj.name}: apply mesh modifiers before import')
    pos=np.empty((nv,3),'f')
    data.vertices.foreach_get('co',pos.ravel())
    # Hidden effect collections can have an unevaluated world matrix on file open.
    matrix=Matrix.Rotation(-math.pi/2,4,'X') @ (obj.matrix_world if obj.parent else obj.matrix_basis)
    if not np.allclose(np.array(matrix),np.eye(4),atol=1e-6):
        mat=np.array(matrix)
        pos=pos @ mat[:3,:3].T+mat[:3,3]
    stream,extra=bytearray(p.stream),bytearray(p.extra)
    if topology:
        stream=stream[:nv*p.stride]+stream[-p.stride:]*max(0,nv-len(p.v))
    src=np.minimum(np.arange(nv),len(p.v)-1)
    changed=np.any(pos!=p.v[src,:3],axis=1)
    if changed.any():
        if p.pos<0 or p.step<=0 or not np.isfinite(pos).all():
            raise ValueError(f'{obj.name}: unsupported position stream')
        local=np.ndarray((nv,3),dtype='<f4',buffer=extra if p.stride<0 else stream,
                         offset=p.pos,strides=(p.step,4))
        delta=(pos[changed]-p.v[src[changed],:3]) @ p.inv[:3,:3].T
        if not np.isfinite(delta).all():raise ValueError(f'{obj.name}: invalid vertex transform')
        local[changed]+=delta
    if p.indices and (topology or changed.any()) and p.normal>=0:
        fmt={2:'f',16:'e',10:'h'}.get(p.nfmt)
        if fmt:
            normals=np.empty((nv,3),'f')
            data.vertices.foreach_get('normal',normals.ravel())
            # Position deltas use the object transform followed by the
            # world-to-native transform. Normals need the inverse transpose.
            linear=p.inv[:3,:3] @ np.array(matrix.to_3x3())
            try:normals=normals @ np.linalg.inv(linear)
            except np.linalg.LinAlgError as error:
                raise ValueError(f'{obj.name}: cannot transform normals with a zero scale') from error
            lengths=np.linalg.norm(normals,axis=1)
            normals/=np.maximum(lengths[:,None],1e-12)
            # Moving one corner also changes the face contribution at its
            # neighbors. Leave disconnected surfaces and loose vertices intact.
            if topology:affected=np.arange(nv)
            else:affected=np.unique(p.faces[changed[p.faces].any(axis=1)])
            affected=affected[lengths[affected]>1e-12]
            for j in affected:
                n=normals[j]
                if fmt=='h':n=np.rint(n*32767).astype(int)
                struct.pack_into('<'+fmt*3,stream,int(j)*abs(p.stride)+p.normal,*n)
    if p.mat.startswith('Tint_') and p.stride==28:
        attr=data.color_attributes.get('Color')
        if attr and attr.domain=='POINT':
            colors=np.empty((nv,4),'f')
            attr.data.foreach_get('color_srgb',colors.ravel())
            np.frombuffer(stream,'u1',nv*28).reshape(nv,28)[:,20:23]=np.rint(np.clip(colors[:,[2,1,0]],0,1)*255)
            if p.blend==2:
                np.frombuffer(stream,'u1',nv*28).reshape(nv,28)[:,23]=np.rint(np.clip(colors[:,3],0,1)*255)
    update_weights(p,obj,stream)
    if len(data.uv_layers) and len(ids):
        uv=np.empty((len(ids),2),'f')
        primary=data.uv_layers.get('UVMap') or data.uv_layers[0]
        primary.data.foreach_get('uv',uv.ravel())
        if p.mat.startswith(('Tint_','Diffuse_','SKY_')) and len(obj.material_slots)==1:
            if __package__:from .CourseTexture import texture_uv
            else:from CourseTexture import texture_uv
            uv[:]=texture_uv(obj.material_slots[0].material,data,np.arange(len(ids)),uv)
        secondary=data.uv_layers.get('UV2')
        if secondary and p.fmt in (3,16):
            if secondary==primary:raise ValueError(f'{obj.name}: restore the primary UVMap layer')
            uv2=np.empty_like(uv)
            secondary.data.foreach_get('uv',uv2.ravel())
            uv=np.column_stack((uv,uv2))
        if not bpy.context.scene.get('gassar_native_uv'):uv[:,1::2]=1-uv[:,1::2]
        if not np.isfinite(uv).all():raise ValueError(f'{obj.name}: invalid UV coordinates')
        different=np.any(np.abs(uv-p.uv[src[ids],:uv.shape[1]])>2e-6,axis=1)
        if different.any():
            if p.uvo<0 or not np.isfinite(uv).all():raise ValueError(f'{obj.name}: no editable UV buffer')
            by_vertex=np.zeros((nv,uv.shape[1]),'f')
            by_vertex[ids]=uv
            fmt={1:'f',2:'f',3:'f',15:'e',16:'e',9:'h'}.get(p.fmt)
            if not fmt:raise ValueError(f'{obj.name}: unsupported UV encoding')
            if p.uvo+struct.calcsize('<'+fmt*uv.shape[1])>abs(p.stride):
                raise ValueError(f'{obj.name}: UVs exceed the native vertex stride')
            if not np.allclose(by_vertex[ids],uv,atol=2e-6,rtol=0):
                index_bytes,count=split_uv_seams(p,obj,stream,ids,uv,fmt,different)
                pair.resize(p,stream,index_bytes,count)
                return
            for j in np.unique(ids[different]):
                packed=encode_uv(obj,p,fmt,j,by_vertex[j])
                at=int(j)*abs(p.stride)+p.uvo
                stream[at:at+len(packed)]=packed
    if topology:
        pair.resize(p,stream,index_bytes,nv)
        return
    pair.patch('mesh '+p.key,p.stream,stream)
    pair.patch('morph base '+p.key,p.extra,extra)


def encode_channel(block,a,c,vals):
    if not np.isfinite(vals).all():raise ValueError('Nonfinite animation sample')
    if a.kind in (1,4):
        block[4*c.vi:4*(c.vi+c.n)]=vals.astype('<f4').tobytes()
        return
    lo,span=struct.unpack_from('<ff',block,c.po)
    if c.width==4:
        raw=vals.astype('<f4').tobytes()
    else:
        if vals.min()<lo or vals.max()>lo+span:
            lo=float(vals.min())
            span=float(vals.max())-lo
            struct.pack_into('<ff',block,c.po,lo,span)
        limit=2**(8*c.width)-1
        raw=np.rint(np.clip((vals-lo)/max(span,1e-30),0,1)*limit).astype('<u'+str(c.width)).tobytes()
    block[c.po+8:c.po+8+len(raw)]=raw


def update_action(pair,a,sk,action,rig):
    if action_hash(action)==action.get('source_hash'):return
    if 'extra_hash' in action and action_hash(action,True)!=action['extra_hash']:
        raise ValueError(f'{action.name}: texture, visibility and float curves are preview only. Restore those keys before exporting.')
    old=a.packed or a.values.tobytes()
    block=bytearray(old)
    curves={(fc.data_path,fc.array_index):fc for fc in curves_of(action) if not fc.data_path.startswith('["')}
    samples=a.samples.reshape(a.frames,a.bones,10)
    expected=set()
    for c in channels(a):
        if c.b>=len(sk.trs):continue
        row=sk.trs[c.b]
        prop=('location','rotation_quaternion','scale')[c.ch]
        path=rig.pose.bones[sk.blender_names[c.b]].path_from_id(prop)
        keys=[(path,i) for i in range(4 if c.ch==1 else 3)]
        expected.update(keys)
        fc=[curves[k] for k in keys]
        frames=sorted({0,a.frames-1,*(k for k in c.keys if 0<=k<a.frames)})
        if any([pt.co.x-1 for pt in f.keyframe_points]!=frames for f in fc):
            raise ValueError(f'{action.name}: keep original key times')
        vals=a.values[c.vi:c.vi+c.n].copy()
        touched=False
        for frame in frames:
            xyz=[f.evaluate(frame+1) for f in fc]
            original=pose_values(samples[frame,c.b],row,c.ch)
            if np.allclose(xyz,original,atol=2e-6) or (c.ch==1 and np.allclose(xyz,-np.array(original),atol=2e-6)):continue
            if c.ch==0:value=np.array(quat(row) @ Vector(xyz))+row[:3]
            elif c.ch==1:
                q=quat(row) @ Quaternion(xyz).normalized()
                value=np.array([q.x,q.y,q.z,q.w])
                if np.dot(value,samples[frame,c.b,3:7])<0:value=-value
                value=value[:c.dim]
            else:value=np.array(xyz)*row[7:10]
            k=0 if frame==0 else c.keys.index(frame)+1 if frame in c.keys else len(c.keys)
            if a.kind==1:
                cubics=vals.reshape(-1,c.dim,4)
                if k: cubics[k-1,:,2]+=value-cubics[k-1].sum(axis=1)
                if k<len(cubics):
                    cubics[k,:,2]+=cubics[k,:,3]-value
                    cubics[k,:,3]=value
            else:
                vals[3*k*c.dim:(3*k+1)*c.dim]=value
            touched=True
        if touched:encode_channel(block,a,c,vals)
    if set(curves)!=expected:raise ValueError(f'{action.name}: unsupported channel changes')
    if block==old:raise ValueError(f'{action.name}: edit did not map to a native key')
    pair.patch('action '+action.name,old,block)


def import_scene(s,root,blend,destination):
    bpy.ops.wm.open_mainfile(filepath=str(Path(blend).resolve()),load_ui=False,use_scripts=False)
    export_current_scene(s,root,destination)


def diffuse_replacements(s,objects):
    """Only explicit image swaps on the original tagged diffuse node replace DDS slots."""
    if __package__:from .CourseTexture import image_dds
    else:from CourseTexture import image_dds
    swaps={}
    for p in s.parts:
        obj=objects.get(p.key)
        if obj is None or p.tex<0:continue
        for slot in obj.material_slots:
            mat=slot.material
            if not mat or not mat.node_tree:continue
            for node in mat.node_tree.nodes:
                if node.type!='TEX_IMAGE' or node.get('gassar_dds_slot')!=p.tex:continue
                if node.image==node.get('gassar_source_image'):continue
                if not node.image:raise ValueError(f'{mat.name}: diffuse image removed')
                if p.tex in swaps and swaps[p.tex]!=node.image:
                    raise ValueError(f'Conflicting Blender replacements for shared texture {p.tex}')
                swaps[p.tex]=node.image
    result={}
    for index,image in swaps.items():
        name,old=s.textures[index]
        code=old[84:88]
        if code not in (b'DXT1',b'DXT3') or any(old[112:116]):
            raise ValueError(f'{name}: replace this format using the numbered DDS file')
        new=image_dds(image,code==b'DXT3',force_bc2=True)
        # Some PC DDS headers omit flags or store fewer mip levels.
        if old[12:20]==new[12:20] and len(old)<=len(new):
            new=old[:128]+new[128:len(old)]
        else:
            new=new[:76]+old[76:108]+new[108:]
        result[index]=new
    return result


def export_current_scene(s,root,destination):
    if bpy.context.scene.get('gassar_id')!=hashlib.sha256((root/'scene.bin').read_bytes()).hexdigest():
        raise ValueError('This blend file does not match scene.bin')
    pair=Pair(root)
    pair.names=s.forests
    gpu_size=struct.unpack_from('<I',pair.raw[1])[0]
    pair.prefix=4 if gpu_size in (len(pair.raw[1])-4,len(pair.raw[1])) else 0
    pair.prefix_bias=4 if gpu_size==len(pair.raw[1]) else 0
    for extension,data in zip(('zif','zig'),pair.z):
        digest=bpy.context.scene.get('gassar_'+extension)
        if digest and digest!=hashlib.sha256(data).hexdigest():
            raise ValueError(f'The original {extension.upper()} changed. Restore the matching Source pair.')
    scene=bpy.context.scene
    objects,rigs,extra=split_objects(scene,s)
    prepare_course(pair,scene)
    if scene.get('gassar_new_course') and not (scene.get('gassar_replace') and scene.get('gassar_route_length') and scene.get('gassar_track_data')):
        raise ValueError('New Course requires a fitted route. Select your loop and use Fit Route to Loop.')
    import_track(pair)
    refresh_navigation(pair,scene)
    built=build_meshes(pair,s,scene,objects,extra)
    for p in s.parts:
        if p.key in built:continue
        if p.key not in objects:
            if scene.get('gassar_replace'):continue
            raise ValueError(f'Missing original part {p.key}. Use New Course for a replacement.')
        update_mesh(pair,p,objects[p.key])
    replacements={} if scene.get('gassar_replace') else diffuse_replacements(s,objects)
    for i,(name,dds) in enumerate(s.textures):
        if scene.get('gassar_replace') and scene.get('gassar_solid'):break
        if not dds:continue
        new=(root/'Textures'/f'{i:05d}.dds').read_bytes()
        if i in replacements:
            if new!=dds and new!=replacements[i]:raise ValueError(f'{name}: both numbered DDS and Blender image changed')
            new=replacements[i]
        if scene.get('gassar_linked_dds') and new!=dds and len(new)==len(dds) and new[:128]==dds[:128]:
            # Only replace identical copies when every same-data entry explicitly agrees.
            copies=[j for j,(label,blob) in enumerate(s.textures) if label==name and blob==dds]
            if len(copies)>1 and pair.raw[1].count(dds[128:])==len(copies):
                if any((root/'Textures'/f'{j:05d}.dds').read_bytes()!=new for j in copies):
                    raise ValueError('Conflicting copies of '+name)
                if i==copies[0]:
                    pos=0
                    for j in copies:
                        pos=pair.raw[1].index(dds[128:],pos)
                        if pair.out[1][pos:pos+len(dds)-128]!=dds[128:]:raise ValueError('Overlapping DDS '+name)
                        pair.out[1][pos:pos+len(dds)-128]=new[128:]
                        pos+=len(dds)-128
                    pair.edits.append('Linked DDS '+name)
                continue
        pair.texture(name,dds,new)
    actions={}
    for action in bpy.data.actions:
        if 'gassar_clip' not in action:continue
        index=action['gassar_clip']
        if index in actions:raise ValueError(f'Duplicate clip ID {index}: {actions[index].name} and {action.name}')
        actions[index]=action
    if __package__:from . import ClipWriter
    else:import ClipWriter
    rebuilt=ClipWriter.prepare(pair,s,actions,rigs,sys.modules[__name__])
    for a in s.clips:
        if a.rig in rebuilt:continue
        if not a.samples.size:
            action=actions.get(a.i)
            if action and 'extra_hash' in action and action_hash(action)!=action.get('source_hash'):
                raise ValueError(f'{action.name}: this recovered clip is preview only. Restore its original keys.')
            continue
        rig=rigs.get(str(a.rig))
        if rig is None and scene.get('gassar_replace'):continue
        if rig is None or a.i not in actions:raise ValueError(f'Missing rig or action {a.name}')
        sk=s.rigs[a.rig]
        names={int(b.name[:4]):b.name for b in rig.data.bones}
        sk.blender_names=[names[i] for i in range(len(sk.parents))]
        act=actions[a.i]
        if sk.names and sk.names[0].startswith('CameraAnim') and (act.get('gssar_rebuild') or
                round(act.frame_end)!=a.frames or action_hash(act)!=act.get('source_hash') or
                any(f.mute or f.modifiers or any(p.interpolation!='LINEAR' for p in f.keyframe_points)
                    for f in curves_of(act) if f.data_path.startswith('pose.'))):
            if not hasattr(pair,'intro_jobs'):pair.intro_jobs=[]
            pair.intro_jobs.append((a,sk,act,rig,list(channels(a)),decode_extra))
        else:update_action(pair,a,sk,act,rig)
    pair.save(Path(destination))
    return pair


if __package__:
    import bpy
    from .TrackBridge import export_track, import_track
    from .TrackBuilder import split_objects, build_meshes, finish_collision, refresh_navigation, prepare_course
    from mathutils import Matrix, Vector, Quaternion
elif __name__=='__main__':
    import bpy
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from TrackBridge import export_track, import_track
    from TrackBuilder import split_objects, build_meshes, finish_collision, refresh_navigation, prepare_course
    from mathutils import Matrix, Vector, Quaternion
    mode, folder, *args=sys.argv[sys.argv.index('--')+1:]
    root=Path(folder).resolve()
    try:
        if mode=='export':
            make_scene(parse(root/'scene.bin'),root)
        else:
            blend,destination=args
            bpy.ops.wm.open_mainfile(filepath=str(Path(blend).resolve()),load_ui=False,use_scripts=False)
            if bpy.context.scene.get('gassar_scratch'):
                # Only load our bundled package, never modules from a project folder.
                sys.path.insert(0,str(Path(__file__).resolve().parent/'addon-package'))
                import gassar_pc
                from gassar_pc import NativeCourse,TrackBuilder
                gassar_pc.register()
                course,col=TrackBuilder.collect_course(bpy.context)
                gassar_pc.panel.attach_item_source(bpy.context.scene,course)
                notes=course['notes']+TrackBuilder.race_warnings(course,col)
                target=Path(destination)
                target.mkdir()
                NativeCourse.save_pair(target/'SeasideHill_Easy.zif',course,col,lighting=True)
                (target/'Checks.txt').write_text('\n'.join(notes) or 'Course checks passed',encoding='utf8')
            else:
                if not (root/'scene.bin').is_file():raise ValueError('Choose a Gassar standalone course or a project beside scene.bin and Source')
                export_current_scene(parse(root/'scene.bin'),root,destination)
    except Exception:
        (root/'bridge-error.txt').write_text(traceback.format_exc(),encoding='utf8')
        raise

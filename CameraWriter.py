"""Rebuild edited PC CameraAnim trees in a new section of cameras.Forest."""
import struct
import numpy as np
from mathutils import Quaternion,Vector
if __package__:
    from .NativeCourse import Block,pack,name_hash,animation
else:
    from NativeCourse import Block,pack,name_hash,animation


def curves(action):
    return action.layers[0].strips[0].channelbag(action.slots[0]).fcurves


def samples(action,bone,row,n):
    # Pose curves are relative to the branch bind rotation, in Blender WXYZ order.
    fs={(f.data_path,f.array_index):f for f in curves(action)}
    def track(prop,defaults):
        path=bone.path_from_id(prop)
        columns=[]
        for i,v in enumerate(defaults):
            fc=fs.get((path,i))
            columns.append([fc.evaluate(k+1) for k in range(n)] if fc else [v]*n)
        return np.array(columns,dtype='<f4').T
    p=track('location',(0,0,0))
    q=track('rotation_quaternion',(1,0,0,0))
    bind=Quaternion((row[6],*row[3:6])).normalized()
    p=p@np.array(bind.to_matrix(),dtype='f').T+row[:3]
    q=np.array([tuple(bind@Quaternion(x).normalized()) for x in q],dtype='f')[:,[1,2,3,0]]
    q[1:]*=np.cumprod(np.where((q[1:]*q[:-1]).sum(axis=1)<0,-1,1))[:,None]
    return p,q


def original_motion(action,bone,a,src,bind,groups,n):
    # Blender imports sparse native keys with linear interpolation. Leave
    # untouched branches on their original spline samples when another changes.
    props=('location','rotation_quaternion')
    fs=[f for f in curves(action) if f.data_path in [bone.path_from_id(p) for p in props]]
    expected={props[c.ch]:sorted({0,a.frames-1,*[k for k in c.keys if 0<=k<a.frames]})
              for c in groups if c.b==src and c.ch<2}
    if len(fs)!=sum(3 if p=='location' else 4 for p in expected):return
    rows=a.samples.reshape(a.frames,a.bones,10)[:,src]
    inv=Quaternion((bind[6],*bind[3:6])).normalized().inverted()
    for prop,keys in expected.items():
        subset=sorted((f for f in fs if f.data_path==bone.path_from_id(prop)),key=lambda f:f.array_index)
        if len(subset)!=(3 if prop=='location' else 4):return
        for f in subset:
            if f.modifiers or f.mute or [p.co.x-1 for p in f.keyframe_points]!=keys:return
            if any(p.interpolation!='LINEAR' for p in f.keyframe_points):return
        for j,k in enumerate(keys):
            row=rows[k]
            vals=np.array([f.keyframe_points[j].co.y for f in subset])
            if prop=='location':
                ref=np.array(inv @ (Vector(row[:3])-Vector(bind[:3])))
                if not np.allclose(vals,ref,atol=2e-6):return
            else:
                ref=np.array(inv @ Quaternion((row[6],*row[3:6])).normalized())
                if min(np.linalg.norm(vals-ref),np.linalg.norm(vals+ref))>2e-6:return
    rows=rows[np.minimum(np.arange(n),a.frames-1)]
    return rows[:,:3],rows[:,3:7]


def rebuild(cpu,a,sk,action,rig,groups,decode_extra):
    def u(at):return struct.unpack_from('<I',cpu,at)[0]
    def array(at,i):return u(u(at)+4*i)
    tree=array(4,a.rig[1])
    old=u(tree+8)
    entry=u(tree+80)
    anim=u(entry)
    scalar_count=u(anim+16)
    if (u(tree+76)!=1 or old!=a.bones or u(tree+48)!=old-1 or
        u(anim+12) or u(tree+28) or u(tree+32) or u(tree+40) or u(tree+56) or u(tree+64)):
        raise ValueError('Unsupported camera tree layout. No output written.')
    lenses={u(ptr):ptr for ptr in (array(tree+52,i) for i in range(old-1))}
    bones=sorted((b for b in rig.pose.bones if not b.bone.get('gssar_removed')),key=lambda b:b.name)
    count=len(bones)
    n=round(action.frame_end)
    if not 2<=count<=8192 or not 2<=n<=20000 or n*count>1000000:
        raise ValueError('Intro requires 1–8191 shots, 2–20000 frames and at most one million branch samples.')
    branches=[]
    cameras=[]
    binds=[bytearray() for _ in range(3)]
    streams={}
    for i,bone in enumerate(bones):
        src=int(bone.bone.get('gssar_source',int(bone.name[:4])))
        branch=array(tree+12,src)
        if src>=old or (i and (src not in lenses or bone.parent!=bones[0])) or u(branch+4)>>16:
            raise ValueError('Expected simple camera branches under the intro root.')
        copy=cpu.add(cpu[branch:branch+20],4)
        cpu.put(copy,'3h',0 if i else -1,-1 if i else 1,i+1 if i and i+1<count else -1)
        if i and 'gssar_source' in bone.bone:
            name=bone.name[5:]
            cpu.put(copy+8,'3I',name_hash(name),cpu.string(name),0)
        branches.append(copy)
        for k,block in enumerate(binds):
            offset=u(tree+16+k*4)+src*16
            block.extend(cpu[offset:offset+16])
        if i:
            ptr=lenses[src]
            lens=cpu.add(cpu[ptr:ptr+20],4)
            cpu.put(lens,'I',i)
            if 'gssar_fov' in bone.bone:
                fov=bone.bone['gssar_fov']
                cpu.put(lens+8,'fIf',fov,0,fov)
            cameras.append(lens)
            original=original_motion(action,bone,a,src,sk.trs[src],groups,n)
            streams[4*i],streams[4*i+1]=original or samples(action,bone,sk.trs[src],n)
    for k in range(scalar_count):
        fc=next((x for x in curves(action) if x.data_path=='["Float %d"]'%k),None)
        if fc:streams[4*count+k]=np.array([[fc.evaluate(t+1)] for t in range(n)],dtype='f')
        elif int(a.masks[(4*old+k)//32]) & (1<<((4*old+k)%32)):
            decode_extra(a,sk,0,scalar_count)
            streams[4*count+k]=a.extras['Float %d'%k][np.minimum(np.arange(n),a.frames-1)]
    cpu.put(tree+8,'5I',count,cpu.pointers(branches),*(cpu.add(block) for block in binds))
    cpu.put(tree+48,'2I',count-1,cpu.pointers(cameras))
    cpu.put(entry,'I',animation(cpu,n,count,streams,scalar_count))


def finish(pair):
    # Inner pointers are forest-relative. Only the outer FORE directory's
    # name and CPU pointers after this page move. Its RELO entries stay put.
    if __package__:from . import ClipWriter
    else:import ClipWriter
    jobs={k:list(v) for k,v in pair.clip_jobs.items()}
    if getattr(pair,'intro_jobs',None):
        key=next(name for name,_,_,_ in pair.forests() if name.lower()=='cameras.forest')
        jobs.setdefault(key,[]).extend((None,job) for job in pair.intro_jobs)
    paths={name:cpu for name,cpu,_,_ in pair.forests()}
    for name in sorted(jobs,key=paths.get,reverse=True):
        extend(pair,paths[name],jobs[name],ClipWriter)


def extend(pair,start,jobs,writer):
    buf=pair.out[0]
    def u(at):return struct.unpack_from('<I',buf,at)[0]
    base,_=pair.chunks[b'FORE']
    size=u(base-8)
    refs=[base+8+16*i+j for i in range(u(base)) for j in (0,4)]
    end=min([base+u(p) for p in refs if base+u(p)>start]+[base+size])
    cpu=Block(buf[start:end])
    for ti,job in jobs:
        if ti is None:
            rebuild(cpu,*job)
            pair.edits.append('Rebuilt intro '+job[1].names[0])
        else:writer.rebuild(cpu,ti,job,animation,pair.edits)
    growth=len(cpu)-(end-start)
    cpu.extend(bytes(-growth%4096))
    growth=len(cpu)-(end-start)
    for p in refs:
        if base+u(p)>=end:struct.pack_into('<I',buf,p,u(p)+growth)
    struct.pack_into('<II',buf,base-12,u(base-12)+growth,size+growth)
    if u(0) in (len(buf),len(buf)-4):struct.pack_into('<I',buf,0,u(0)+growth)
    buf[start:end]=cpu

"""Compile regular Blender actions into PC type 1 animation entries."""
import struct
import numpy as np
from mathutils import Quaternion
if __package__:
    from .NativeCourse import pack,name_hash
else:
    from NativeCourse import pack,name_hash


def changed(action,a,bridge):
    if not action:return False
    if action.get('gssar_deleted') or action.get('gssar_new_name'):return True
    if round(action.frame_end)!=max(2,a.frames):return True
    if bridge.action_hash(action)!=action.get('source_hash'):return True
    for f in bridge.curves_of(action):
        if f.data_path=='["PC bind pose"]':continue
        mode='CONSTANT' if f.data_path.startswith('["Visible ') else 'LINEAR'
        if f.mute or f.modifiers or any(k.interpolation!=mode for k in f.keyframe_points):return True
    return False


def prepare(pair,s,actions,rigs,bridge):
    groups={}
    for a in s.clips:groups.setdefault(a.rig,[]).append(a)
    new={}
    for idx,act in actions.items():
        if idx>=0 or act.get('gssar_deleted'):continue
        src=act['gssar_template']
        if not 0<=src<len(s.clips):raise ValueError('Missing source for '+act.name)
        new.setdefault(s.clips[src].rig,[]).append(act)
    jobs={}
    for key,clips in groups.items():
        sk=s.rigs[key]
        if sk.names and sk.names[0].startswith('CameraAnim'):continue
        rig=rigs.get(str(key))
        if not rig and not new.get(key):continue
        edited={a.i for a in clips if changed(actions.get(a.i),a,bridge)}
        if not edited and not new.get(key):continue
        if not rig:raise ValueError('Missing rig for custom animation')
        for a in clips:
            if a.samples.size and a.i not in actions:
                raise ValueError(f'Missing action {a.name}. Load Missing Animations, then use Delete Clip.')
        names={int(b.name[:4]):b.name for b in rig.data.bones}
        sk.blender_names=[names[i] for i in range(len(sk.parents))]
        jobs[key]=(clips,edited,new.get(key,[]),actions,sk,rig,bridge)
    if jobs:
        for (fi,ti),job in jobs.items():
            pair.clip_jobs.setdefault(s.forests[fi],[]).append((ti,job))
    return jobs


def sample(fs,defaults,n):
    cols=[]
    for i,default in enumerate(defaults):
        f=fs.get(i)
        if f and not f.mute and (f.keyframe_points or f.sampled_points or f.modifiers):
            cols.append([f.evaluate(t) for t in range(1,n+1)])
        else:cols.append([default]*n)
    return np.array(cols,dtype='<f4').T


def motion(a,act,sk,rig,n,bridge,uv,scalars):
    if not a.samples.size or a.bones!=len(sk.trs):
        raise ValueError(f'{act.name}: unsupported source skeleton or animation')
    if len(act.layers)!=1 or len(act.slots)!=1 or len(act.layers[0].strips)!=1:
        raise ValueError(f'{act.name}: use one keyframe strip and one action slot')
    paths={}
    for f in bridge.curves_of(act):
        paths.setdefault(f.data_path,{})[f.array_index]=f
    original=a.samples.reshape(a.frames,a.bones,10)
    groups={(c.b,c.ch):c for c in bridge.channels(a)}
    streams={}
    frames=np.minimum(np.arange(n),a.frames-1)
    for i,name in enumerate(sk.blender_names):
        pb=rig.pose.bones[name]
        bind=sk.trs[i]
        q=bridge.quat(bind)
        for ch,(prop,defaults,off) in enumerate((('location',(0,0,0),0),
                ('rotation_quaternion',(1,0,0,0),3),('scale',(1,1,1),7))):
            fs=paths.pop(pb.path_from_id(prop),{})
            if not fs:continue
            # Reuse the game's spline samples for untouched channels. Blender
            # shows sparse transform keys and interpolates differently.
            c=groups.get((i,ch))
            if c and set(fs)==set(range(len(defaults))):
                keys=sorted({0,a.frames-1,*(k for k in c.keys if 0<=k<a.frames)})
                if all(not f.mute and not f.modifiers and len(f.keyframe_points)==len(keys)
                       and all(p.co.x==k+1 and p.interpolation=='LINEAR' for p,k in zip(f.keyframe_points,keys))
                       for f in fs.values()):
                    expected=np.array([bridge.pose_values(original[k,i],bind,ch) for k in keys])
                    actual=np.array([[p.co.y for p in fs[j].keyframe_points] for j in range(len(defaults))]).T
                    if ch==1:expected[(expected*actual).sum(axis=1)<0]*=-1
                    if np.allclose(expected,actual,atol=2e-6,rtol=1e-7):
                        streams[4*i+ch]=original[frames,i,off:off+len(defaults)]
                        continue
            values=sample(fs,defaults,n)
            if ch==0:values=values@np.array(q.to_matrix(),dtype='f').T+bind[:3]
            elif ch==1:
                if np.any(np.linalg.norm(values,axis=1)<1e-7):raise ValueError('Zero rotation on '+name)
                values=np.array([tuple(q@Quaternion(row).normalized()) for row in values],dtype='f')[:,[1,2,3,0]]
                values[1:]*=np.cumprod(np.where((values[1:]*values[:-1]).sum(axis=1)<0,-1,1))[:,None]
            else:values*=bind[7:10]
            streams[4*i+ch]=values
    def extra(key,bit,defaults,visible=False):
        fs=paths.pop('["'+key+'"]',{})
        if fs:
            vals=sample(fs,defaults,n)
        elif 'extra_hash' not in act and key in getattr(a,'extras',{}):
            vals=a.extras[key][frames]
        else:return
        if visible:
            toggles=np.flatnonzero(np.diff(np.r_[True,vals[:,0]>=.5])).astype('<u2')
            if len(toggles):streams[bit]=toggles
        else:streams[bit]=vals
    for i in range(a.bones):extra(f'Visible {i}',4*i+3,(1,),True)
    for i in range(uv):
        for ch,(prop,defaults) in enumerate((('Offset',(0,0)),('Angle',(0,)),('Scale',(1,1)))):
            extra(f'UV {i} {prop}',4*(a.bones+i)+ch,defaults)
    for i in range(scalars):extra(f'Float {i}',4*(a.bones+uv)+i,(0,))
    paths.pop('["PC bind pose"]',None)
    if paths:raise ValueError(f'{act.name}: unsupported curve {next(iter(paths))}. Use pose bone location, quaternion or scale.')
    return streams


def rebuild(cpu,ti,job,encode,edits):
    clips,edited,new,actions,sk,rig,bridge=job
    def u(at):return struct.unpack_from('<I',cpu,at)[0]
    tree=u(u(4)+4*ti)
    table=u(tree+80)
    if u(tree+76)!=len(clips):raise ValueError('Animation table differs from source')
    entries=bytearray()
    used=set()
    templates={a.i:(table+12*i,a) for i,a in enumerate(clips)}
    def compile_entry(a,act,ptr):
        src=u(ptr)
        uv,scalars=u(src+12),u(src+16)
        if a.kind in (1,4) and (not a.samples.size or 'extra_hash' not in act):
            bridge.decode_extra(a,sk,uv,scalars)
        n=round(act.frame_end)
        if not 2<=n<=20000 or n*(a.bones+uv+scalars)>8000000:
            raise ValueError('Clip must have 2–20000 frames and at most eight million channel groups.')
        streams=motion(a,act,sk,rig,n,bridge,uv,scalars)
        return encode(cpu,n,a.bones,streams,scalars,uv)
    for a in clips:
        ptr,_=templates[a.i]
        act=actions.get(a.i)
        if act and act.get('gssar_deleted'):
            edits.append('Removed '+act.name)
            continue
        used.add(u(ptr+8))
        if a.i in edited:
            entries.extend(pack('I',compile_entry(a,act,ptr))+cpu[ptr+4:ptr+12])
            edits.append('Rebuilt '+act.name)
        else:entries.extend(cpu[ptr:ptr+12])
    for act in sorted(new,key=lambda a:-a['gassar_clip']):
        ptr,a=templates[act['gssar_template']]
        name=act['gssar_new_name'].strip()
        if not name or name_hash(name) in used:raise ValueError('Empty or duplicate clip name on this rig: '+name)
        used.add(name_hash(name))
        entries.extend(pack('3I',compile_entry(a,act,ptr),cpu.string(name),name_hash(name)))
        edits.append('Added '+name)
    cpu.put(tree+76,'2I',len(entries)//12,cpu.add(entries or bytes(12),4))

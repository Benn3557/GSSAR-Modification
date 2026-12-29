"""Track intro shots. Only Apply writes to the native rig action."""
import math
import ast
import struct
import zlib
from functools import lru_cache
from pathlib import Path
import bpy
from . import BlenderBridge as bridge

@lru_cache(maxsize=12)
def lenses(path,stamp,tree_index):
    data=zlib.decompress(path.read_bytes())
    def u(at):return struct.unpack_from('<I',data,at)[0]
    pos=4 if u(0) in (len(data),len(data)-4) else 0
    while data[pos:pos+4]!=b'FORE':
        size=u(pos+4)
        if size<16:return {}
        pos+=size
    base=pos+16
    for i in range(min(4096,u(base))):
        name=base+u(base+8+16*i)
        if data[name:name+15].lower()!=b'cameras.forest\0':continue
        f=base+u(base+12+16*i)
        if not 0<=tree_index<u(f):return {}
        tree=f+u(f+u(f+4)+4*tree_index)
        result={}
        for j in range(min(1024,u(tree+48))):
            ptr=f+u(f+u(tree+52)+4*j)
            branch,kind,fov=struct.unpack_from('<iif',data,ptr)
            if 1<fov<175:result[branch]=fov
        return result
    return {}

def angle(rig,bone):
    if 'gssar_fov' in bone.bone:return math.radians(bone.bone['gssar_fov'])
    try:
        path=next((Path(bpy.data.filepath).parent/'Source').glob('*.zif'))
        tree=ast.literal_eval(rig['gassar_rig'])[1]
        return math.radians(lenses(path,path.stat().st_mtime_ns,tree)[int(bone.name[:4])])
    except (OSError,ValueError,TypeError,SyntaxError,KeyError,IndexError,StopIteration,struct.error,zlib.error):
        return math.radians(65)

def shots(rig):
    if not rig or not rig.pose:return []
    bones=sorted(rig.pose.bones,key=lambda b:b.name)
    if not bones or 'CameraAnim' not in bones[0].name:return []
    return [b for b in bones[1:] if not b.bone.get('gssar_removed')]

def tracks(action,bone):
    curves=bridge.curves_of(action)
    return {prop:[f for f in curves if f.data_path==bone.path_from_id(prop)]
            for prop in ('location','rotation_quaternion')}

def times(group):
    return sorted({int(p.co.x) for f in group for p in f.keyframe_points})

def take_poll(scene,obj):
    return obj.type=='CAMERA' and obj.get('gssar_take') is not None and obj.name in scene.objects

def preview(ctx,cam):
    view=ctx.space_data
    view.lock_camera=False
    view.use_local_camera=True
    view.camera=cam
    view.region_3d.view_perspective='CAMERA'

def camera(scene,name):
    data=bpy.data.cameras.new(name)
    data.sensor_fit='HORIZONTAL'
    data.angle=math.radians(65)
    data.clip_end=50000
    obj=bpy.data.objects.new(name,data)
    scene.collection.objects.link(obj)
    obj.rotation_mode='QUATERNION'
    return obj

def view_shot(ctx,rig,bone):
    scene=ctx.scene
    cam=next((o for o in scene.objects if o.type=='CAMERA' and o.get('gssar_monitor')),None)
    if not cam:
        cam=camera(scene,'GSSAR Intro Preview')
        cam['gssar_monitor']=True
        cam.hide_select=True
        cam.constraints.new('COPY_TRANSFORMS')
    con=next((c for c in cam.constraints if c.type=='COPY_TRANSFORMS'),None)
    if not con:con=cam.constraints.new('COPY_TRANSFORMS')
    cam.data.angle=angle(rig,bone)
    con.target=rig
    con.subtarget=bone.name
    ctx.view_layer.update()
    preview(ctx,cam)

def add_take(scene,action,rig,bone):
    groups=tracks(action,bone)
    keys={prop:set(times(group)) for prop,group in groups.items()}
    frames=sorted({1,round(action.frame_end)}.union(*keys.values()))
    from mathutils import Matrix,Vector,Quaternion
    view_shot(bpy.context,rig,bone)
    rest=rig.matrix_world @ bone.bone.matrix_local
    def read(prop,defaults):
        values=list(defaults)
        for f in groups[prop]:values[f.array_index]=f.evaluate(t)
        return values
    cam=camera(scene,'Take %d '%action['gassar_clip']+bone.name[5:])
    cam.data.angle=angle(rig,bone)
    cam['gssar_take']=action['gassar_clip']
    previous=None
    for t in frames:
        mat=rest @ Matrix.LocRotScale(Vector(read('location',(0,0,0))),
                Quaternion(read('rotation_quaternion',(1,0,0,0))).normalized(),None)
        cam.location=mat.translation
        q=mat.to_quaternion()
        if previous is not None:q.make_compatible(previous)
        cam.rotation_quaternion=q
        previous=q
        for prop,group in groups.items():
            if t in keys[prop] or t in (1,round(action.frame_end)):cam.keyframe_insert(data_path=prop,frame=t)
    for fc in bridge.curves_of(cam.animation_data.action):
        for p in fc.keyframe_points:p.interpolation='LINEAR'
        fc.update()
    scene.gssar_take=cam
    scene.frame_set(1)
    return cam

def write_tracks(action,bone,values):
    fs=bridge.curves_of(action)
    for group in tracks(action,bone).values():
        for f in group:fs.remove(f)
    for prop,start,size in [('location',0,3),('rotation_quaternion',3,4)]:
        for i in range(size):
            f=fs.new(bone.path_from_id(prop),index=i)
            f.keyframe_points.add(len(values))
            f.keyframe_points.foreach_set('co',[x for t,row in enumerate(values,1) for x in (t,row[start+i])])
            for point in f.keyframe_points:point.interpolation='LINEAR'
            f.update()
    action['gssar_rebuild']=True
    action.update_tag()


def apply_take(scene,action,rig,bone,cam):
    from mathutils import Matrix,Vector,Quaternion
    n=round(action.frame_end)
    if not 2<=n<=20000:raise ValueError('Choose a clip length from 2 to 20000 frames.')
    ad=cam.animation_data
    simple=(not cam.parent and not cam.constraints and cam.rotation_mode=='QUATERNION'
            and not cam.delta_location.length and cam.delta_rotation_quaternion.w==1
            and not (ad and (ad.drivers or ad.nla_tracks)))
    fs={}
    if simple and ad and ad.action:
        fs={(f.data_path,f.array_index):f for f in bridge.curves_of(ad.action)}
    def read(prop):
        return [fs[prop,i].evaluate(t) if (prop,i) in fs else v for i,v in enumerate(getattr(cam,prop))]
    inv=rig.matrix_world.inverted()
    values=[]
    before=scene.frame_current
    prev=None
    try:
        for t in range(1,n+1):
            if simple:
                world=Matrix.LocRotScale(Vector(read('location')),Quaternion(read('rotation_quaternion')).normalized(),None)
            else:
                scene.frame_set(t)
                world=cam.matrix_world.copy()
            basis=rig.convert_space(pose_bone=bone,matrix=inv@world,from_space='POSE',to_space='LOCAL')
            q=basis.to_quaternion()
            if prev is not None:q.make_compatible(prev)
            prev=q
            values.append((*basis.translation,*q))
        write_tracks(action,bone,values)
        if abs(cam.data.angle-angle(rig,bone))>1e-5:
            bone.bone['gssar_fov']=math.degrees(cam.data.angle)
    finally:scene.frame_set(before)


def duplicate(ctx,action,rig,bone):
    name=bone.name
    src=bone.bone.get('gssar_source',int(name[:4]))
    idx=max(int(b.name[:4]) for b in rig.data.bones)+1
    if idx>8191:raise ValueError('Camera branch limit reached.')
    ctx.view_layer.objects.active=rig
    rig.select_set(True)
    bpy.ops.object.mode_set(mode='EDIT')
    try:
        eb=rig.data.edit_bones
        orig=eb[name]
        new=eb.new('%04d ScenicCam_%d'%(idx,idx))
        new.head,new.tail,new.roll,new.parent=orig.head,orig.tail,orig.roll,orig.parent
        target=new.name
    finally:bpy.ops.object.mode_set(mode='OBJECT')
    dest=rig.pose.bones[target]
    dest.bone['gssar_source']=src
    dest.bone['gssar_fov']=math.degrees(angle(rig,rig.pose.bones[name]))
    fs=bridge.curves_of(action)
    for prop,group in tracks(action,rig.pose.bones[name]).items():
        for old in group:
            f=fs.new(dest.path_from_id(prop),index=old.array_index)
            for p in old.keyframe_points:
                point=f.keyframe_points.insert(*p.co,options={'FAST'})
                point.interpolation=p.interpolation
            f.update()
    action['gssar_rebuild']=True
    action.update_tag()
    return dest

class GSSAR_OT_intro(bpy.types.Operator):
    bl_idname='gassar.intro'
    bl_label='Track Intro Camera'
    bl_options={'REGISTER','UNDO'}
    operation:bpy.props.StringProperty()
    def invoke(self,ctx,event):
        if self.operation in ('DELETE','APPLY','REMOVE'):
            return ctx.window_manager.invoke_confirm(self,event,
                title={'DELETE':'Delete this Blender take?','REMOVE':'Remove this shot from the exported intro?','APPLY':'Replace the entire shot with this take?'}[self.operation])
        return self.execute(ctx)
    def execute(self,ctx):
        from . import clips
        s=ctx.scene
        action,rig=clips.selected(s)
        choices=shots(rig)
        op=self.operation
        cam=s.gssar_take
        if not choices or ctx.mode!='OBJECT':
            self.report({'WARNING'},'Select CameraAnim in Object Mode.')
            return {'CANCELLED'}
        if s.gssar_shot>len(choices):
            self.report({'WARNING'},'Choose a shot from 1 to %d.'%len(choices))
            return {'CANCELLED'}
        bone=choices[s.gssar_shot-1]
        if op not in ('VIEW','ADD','NEW','REMOVE') and (not cam or not take_poll(s,cam) or cam['gssar_take']!=action['gassar_clip']):
            self.report({'WARNING'},'Choose a take for this intro.')
            return {'CANCELLED'}
        try:
            if op in ('NEW','REMOVE'):
                clips.activate(s,action,rig)
                if op=='NEW':
                    bone=duplicate(ctx,action,rig,bone)
                    s.gssar_shot=len(shots(rig))
                else:
                    if len(choices)==1:raise ValueError('Keep at least one intro shot.')
                    bone.bone['gssar_removed']=True
                    action['gssar_rebuild']=True
                    s.gssar_shot=min(s.gssar_shot,len(choices)-1)
                    bone=shots(rig)[s.gssar_shot-1]
                view_shot(ctx,rig,bone)
            elif op=='DELETE':
                if cam==s.camera or cam.users_scene[:]!=(s,):
                    raise ValueError('Detach the take from other scenes or the render camera first.')
                data=cam.data
                anim=cam.animation_data and cam.animation_data.action
                s.gssar_take=None
                bpy.data.objects.remove(cam,do_unlink=True)
                if not data.users:bpy.data.cameras.remove(data)
                if anim and not anim.users:bpy.data.actions.remove(anim)
                view_shot(ctx,rig,bone)
            elif op=='KEY':
                if cam.rotation_mode!='QUATERNION':
                    raise ValueError('Use quaternion rotation for take keys.')
                for prop in ('location','rotation_quaternion'):cam.keyframe_insert(data_path=prop)
            elif op=='UNKEY':
                if cam.animation_data and cam.animation_data.action:
                    for prop in ('location','rotation_quaternion'):
                        cam.keyframe_delete(data_path=prop)
            elif op=='APPLY':
                clips.activate(s,action,rig)
                apply_take(s,action,rig,bone,cam)
                view_shot(ctx,rig,bone)
                self.report({'INFO'},'Applied all frames. Preview before exporting.')
            else:
                clips.activate(s,action,rig)
                if op=='VIEW':view_shot(ctx,rig,bone)
                else:
                    if op=='ADD':cam=add_take(s,action,rig,bone)
                    if not cam.visible_get():raise ValueError('Unhide the take before editing.')
                    s.gassar_clip_filter=False
                    for obj in ctx.selected_objects:obj.select_set(False)
                    cam.select_set(True)
                    ctx.view_layer.objects.active=cam
                    preview(ctx,cam)
        except (ValueError,RuntimeError) as exc:
            self.report({'WARNING'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}

def draw(box,s,action,rig):
    choices=shots(rig)
    if not choices:return
    ui=box.box()
    ui.label(text='Track Intro · CameraAnim',icon='CAMERA_DATA')
    bone=choices[min(s.gssar_shot,len(choices))-1]
    ui.prop(s,'gssar_shot',text='Shot (1–%d)'%len(choices))
    if s.gssar_shot>len(choices):return
    ui.label(text=bone.name[5:])
    for prop,group in tracks(action,bone).items():
        label='Position' if prop=='location' else 'Rotation'
        keys=times(group)
        ui.label(text=label+'  '+(str(len(keys))+' keys' if len(keys)>5 else ', '.join(map(str,keys)) or 'Fixed'))
    def button(row,op,title):
        row.operator('gassar.intro',text=title).operation=op
    row=ui.row(align=True)
    button(row,'NEW','Add Shot')
    button(row,'REMOVE','Delete Shot')
    ui.prop(action,'frame_end',text='Clip end')
    row=ui.row(align=True)
    button(row,'VIEW','View Shot')
    button(row,'ADD','Add Take')
    ui.prop(s,'gssar_take',text='Take')
    if s.gssar_take:
        if s.gssar_take.get('gssar_take')!=action['gassar_clip']:
            ui.label(text='Pick a take from this clip.')
            return
        ui.prop(s.gssar_take,'name',text='Name')
        row=ui.row(align=True)
        button(row,'EDIT','Edit Take')
        button(row,'DELETE','Delete Take')
        row=ui.row(align=True)
        button(row,'KEY','Insert Key')
        button(row,'UNKEY','Delete Key')
        ui.prop(s.gssar_take.data,'angle',text='Field of view')
        ui.label(text='Apply samples every frame.',icon='INFO')
        button(ui,'APPLY','Apply Take to '+bone.name[5:])

def register():
    bpy.utils.register_class(GSSAR_OT_intro)
    bpy.types.Scene.gssar_shot=bpy.props.IntProperty(name='Intro shot',min=1,default=1)
    bpy.types.Scene.gssar_take=bpy.props.PointerProperty(type=bpy.types.Object,poll=take_poll)
def unregister():
    del bpy.types.Scene.gssar_shot,bpy.types.Scene.gssar_take
    bpy.utils.unregister_class(GSSAR_OT_intro)

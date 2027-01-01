"""Editable motion tools for scenery. Export continues to sample evaluated poses."""
import json
import math
import time
import bpy
from bpy.props import EnumProperty, FloatProperty, IntProperty, BoolProperty, PointerProperty
from . import scenery


def curves(obj):
    ad=obj.animation_data
    if not ad or not ad.action:return []
    action=ad.action
    if hasattr(action,'layers') and hasattr(ad,'action_slot'):
        return [fc for layer in action.layers for strip in layer.strips
                for bag in strip.channelbags if bag.slot==ad.action_slot for fc in bag.fcurves]
    return list(action.fcurves)


def rotation(obj):
    return {'QUATERNION':'rotation_quaternion','AXIS_ANGLE':'rotation_axis_angle'}.get(obj.rotation_mode,'rotation_euler')


def options(*names):
    return [(n,n.replace('_',' ').title(),'') for n in names]


def signature(fcs):
    import hashlib
    keys=[(fc.data_path,fc.array_index,fc.mute,fc.lock,fc.extrapolation,
           [(tuple(k.co),tuple(k.handle_left),tuple(k.handle_right),k.interpolation,
             k.handle_left_type,k.handle_right_type) for k in fc.keyframe_points],
           [(m.type,m.mute,getattr(m,'mode_before',None),getattr(m,'mode_after',None)) for m in fc.modifiers])
          for fc in fcs]
    return hashlib.sha256(repr(keys).encode()).hexdigest()


def live_channels(obj,p):
    import json
    state=json.loads(p.live)
    ad=obj.animation_data
    if not ad or not ad.action or ad.action.name!=state['action'] or ad.action.users>1+int(ad.action.use_fake_user)+sum(e.action==ad.action for e in obj.gssar_actions):
        raise ValueError('Action changed or shared. Keys preserved.')
    owned=[fc for fc in curves(obj) if fc.data_path==state['path'] and fc.array_index in state['indices']]
    con=obj.constraints.get(state['constraint']) if state['constraint'] else None
    if signature(owned)!=state['hash'] or (state['constraint'] and (not con or con.type!='FOLLOW_PATH')):
        raise ValueError('Manual changes detected. Keys preserved.')
    return state,owned,con


def clear_live(obj,p,previous):
    state,owned,con=previous
    ad=obj.animation_data
    bags=[bag for layer in ad.action.layers for strip in layer.strips
          for bag in strip.channelbags if bag.slot==ad.action_slot]
    for bag in bags:
        for fc in list(bag.fcurves):
            if fc in owned:bag.fcurves.remove(fc)
    if con:obj.constraints.remove(con)
    for i,val in zip(state['indices'],state['base']):
        getattr(obj,state['transform'])[i]=val
    obj.gassar_motion=state['motion']
    if state['label']:obj['gssar_generated_playback']=state['label']
    elif 'gssar_generated_playback' in obj:del obj['gssar_generated_playback']
    p.live=''


def refresh(p,ctx):
    if not p.live or not ctx:return
    obj=p.id_data
    try:
        try:previous=live_channels(obj,p)
        except ValueError:
            p.live=''
            raise
        generate(ctx.scene,obj,p,True,previous)
        p.notice=''
        obj.update_tag()
        ctx.scene.frame_set(ctx.scene.frame_current,subframe=ctx.scene.frame_subframe)
    except (ValueError,RuntimeError) as exc:
        p.notice=str(exc)


class GSSAR_MotionSettings(bpy.types.PropertyGroup):
    original:bpy.props.StringProperty(options={'HIDDEN'})
    started:bpy.props.BoolProperty(options={'HIDDEN','SKIP_SAVE'})
    live:bpy.props.StringProperty(options={'HIDDEN'})
    notice:bpy.props.StringProperty(options={'HIDDEN','SKIP_SAVE'})
    channel:EnumProperty(name='Channel',items=options('ALL','LOCATION','ROTATION','SCALE'))
    interpolation:EnumProperty(name='Interpolation',items=options('BEZIER','LINEAR','CONSTANT'))
    kind:EnumProperty(name='Preset',items=options('SPIN','BOB','SWING','SLIDE','ORBIT','FOLLOW_PATH','SWAY'),options=set(),update=refresh)
    axis:EnumProperty(name='Axis',items=options('X','Y','Z'),default='Z',options=set(),update=refresh)
    distance:FloatProperty(name='Distance',default=2,min=.001,subtype='DISTANCE',options=set(),update=refresh)
    angle:FloatProperty(name='Angle',default=math.radians(25),min=.001,max=math.pi,subtype='ANGLE',options=set(),update=refresh)
    cycles:IntProperty(name='Cycles',min=1,max=100,default=1,options=set(),update=refresh)
    reverse:BoolProperty(name='Reverse',options=set(),update=refresh)
    path:PointerProperty(name='Path',type=bpy.types.Object,poll=lambda self,o:o.type=='CURVE',options=set(),update=refresh)
    playback:EnumProperty(name='Playback',items=options('LOOP','PING_PONG'),options=set(),update=refresh)


def manual(obj,p,frame,remove):
    channels={'LOCATION':'location','ROTATION':rotation(obj),'SCALE':'scale'}
    paths=list(channels.values()) if p.channel=='ALL' else [channels[p.channel]]
    if remove:
        changed=False
        for fc in curves(obj):
            if fc.data_path in paths and any(abs(k.co.x-frame)<.0001 for k in fc.keyframe_points):
                changed |= obj.keyframe_delete(data_path=fc.data_path,index=fc.array_index,frame=frame)
        if not changed:raise ValueError('No matching keys at this frame.')
        return
    for path in paths:
        obj.keyframe_insert(data_path=path,frame=frame)
    for fc in curves(obj):
        if fc.data_path in paths:
            for k in fc.keyframe_points:
                if abs(k.co.x-frame)<.0001:k.interpolation=p.interpolation
            fc.update()


def generate(scene,obj,p,live=False,previous=None):
    start,end,count=scenery.timing(scene,obj,obj.find_armature())
    kind=p.kind
    axis='XYZ'.index(p.axis)
    sign=-1 if p.reverse else 1
    ping=p.playback=='PING_PONG'
    steps=p.cycles*(2 if ping else 1)
    if count-1<steps*4 or end-start<steps*4:
        raise ValueError('Use at least four frames and four export samples per cycle or leg.')
    rotating=kind in {'SPIN','SWING','SWAY'}
    if rotating and rotation(obj)!='rotation_euler':
        raise ValueError('Select an Euler rotation mode for rotation presets.')
    path='rotation_euler' if rotating else 'location'
    indices=[axis] if kind!='ORBIT' else [(axis+1)%3,(axis+2)%3]
    if kind=='FOLLOW_PATH':indices=[0,1,2]
    ad=obj.animation_data
    existing=curves(obj)+(list(ad.drivers) if ad else [])
    if previous:existing=[fc for fc in existing if fc not in previous[1]]
    if any(fc.data_path==path and fc.array_index in indices for fc in existing):
        raise ValueError('Keys or drivers already control this axis. Play current keys or choose a free axis.')
    if kind=='FOLLOW_PATH':
        if not p.path or p.path.name not in scene.objects or not p.path.data.splines:
            raise ValueError('Choose a curve with a spline in this scene.')
        if any(not previous or c!=previous[2] for c in obj.constraints) or obj.parent or not p.path.data.use_path:
            raise ValueError('Use an unparented prop without constraints and enable Path Animation on the curve.')
        if not ping and not p.path.data.splines[0].use_cyclic_u:
            raise ValueError('Choose Ping Pong for an open path.')
    if previous:clear_live(obj,p,previous)
    transform=path
    original=[getattr(obj,path)[i] for i in indices]
    con=None
    if kind=='FOLLOW_PATH':
        con=obj.constraints.new('FOLLOW_PATH')
        con.target=p.path
        con.use_fixed_location=True
        con.use_curve_follow=True
        con.forward_axis='FORWARD_Y'
        con.up_axis='UP_Z'
        obj.location=(0,0,0)
        path=con.path_from_id('offset_factor')
    base=list(getattr(obj,'rotation_euler' if rotating else 'location'))
    smooth=kind not in {'SPIN','FOLLOW_PATH'}
    divisions=16 if smooth else 4
    repeat_path=kind=="FOLLOW_PATH" and not ping and steps>1
    for i in range((1 if repeat_path else steps)*divisions+1):
        frame=start+(end-start)*i/(steps*divisions)
        t=i/divisions
        if ping:t=1-abs(t%2-1)
        a=sign*math.tau*t
        if kind=='FOLLOW_PATH':
            con.offset_factor=1-t if p.reverse else t
            con.keyframe_insert(data_path='offset_factor',frame=frame)
            continue
        if kind=='SPIN':values=[a]
        elif kind=='SWING':values=[p.angle*math.sin(a)]
        elif kind=='SWAY':values=[p.angle*(.8*math.sin(a)+.2*math.sin(2*a))]
        elif kind=='BOB':values=[p.distance*math.sin(a)]
        elif kind=='SLIDE':values=[sign*p.distance*(1-math.cos(a))/2]
        else:values=[p.distance*(math.cos(a)-1),p.distance*math.sin(a)]
        for idx,value in zip(indices,values):
            getattr(obj,path)[idx]=base[idx]+value
            obj.keyframe_insert(data_path=path,index=idx,frame=frame)
    for fc in curves(obj):
        if fc.data_path==path and fc.array_index in indices:
            if repeat_path:fc.modifiers.new('CYCLES')
            for k in fc.keyframe_points:k.interpolation='BEZIER' if smooth else 'LINEAR'
            fc.update()
    if live:
        import json
        owned=[fc for fc in curves(obj) if fc.data_path==path and fc.array_index in indices]
        p.live=json.dumps(dict(action=obj.animation_data.action.name,transform=transform,
            path=path,indices=indices,base=original,hash=signature(owned),
            constraint=con.name if con else '',motion=obj.gassar_motion,
            label=obj.get('gssar_generated_playback','')))
    obj['gssar_generated_playback']=p.playback
    if obj.gassar_motion=='STATIC' or kind=='FOLLOW_PATH':obj.gassar_motion='BAKE'


def snapshot(obj):
    return json.dumps([list(obj.location),obj.rotation_mode,
                       list(getattr(obj,rotation(obj))),list(obj.scale)])


def restore(ctx,obj):
    global preview_token
    p=obj.gssar_keys
    if not p.original:raise ValueError('Save an original transform first.')
    if p.live:raise ValueError('Keep or cancel the live keys first.')
    location,mode,angles,scale=json.loads(p.original)
    if mode!=obj.rotation_mode:
        raise ValueError('Switch rotation mode back to '+mode+' before restoring.')
    preview_token=None
    if ctx.screen and ctx.screen.is_animation_playing and bpy.ops.screen.animation_cancel.poll():
        bpy.ops.screen.animation_cancel(restore_frame=False)
    # No frame change or key insertion. Animated channels resume on the next frame.
    obj.location=location
    setattr(obj,rotation(obj),angles)
    obj.scale=scale


preview_token=None


def has_motion(obj):
    node=obj
    while node:
        ad=node.animation_data
        if node.constraints or (ad and (ad.drivers or ad.nla_tracks)):return True
        if any(len(fc.keyframe_points)>1 or fc.modifiers or fc.sampled_points for fc in curves(node)):return True
        node=node.parent
    rig=obj.find_armature() if obj.type=='MESH' else None
    return bool(rig and scenery.moving(rig))


class GSSAR_OT_motion_keys(bpy.types.Operator):
    bl_idname='gassar.motion_keys'
    bl_label='Edit scenery animation'
    bl_options={'REGISTER','UNDO'}
    operation:EnumProperty(items=options('KEY','REMOVE','GENERATE','SELECT','LIVE','KEEP','CANCEL','SAVE','RESTORE'))
    target:bpy.props.StringProperty()

    def execute(self,ctx):
        obj=ctx.active_object
        scene=ctx.scene
        try:
            global preview_token
            if self.operation=='SELECT':
                target=scene.objects.get(self.target)
                if not target:raise ValueError('Object no longer available.')
                scene.gssar_motion_target=target
                return bpy.ops.gassar.course_motion(operation='PICK')
            if not scenery.eligible(scene,obj) or ctx.mode!='OBJECT':
                raise ValueError('Select scenery in Object Mode.')
            p=obj.gssar_keys
            if self.operation=='RESTORE':
                restore(ctx,obj)
                self.report({'INFO'},'Transform restored. Animated channels resume when the frame changes.')
                return {'FINISHED'}
            if self.operation=='SAVE':
                if p.live:raise ValueError('Finish the live preview first.')
                p.original=snapshot(obj)
                self.report({'INFO'},'Original transform saved for '+obj.name)
                return {'FINISHED'}
            original=snapshot(obj) if not p.original else None
            ad=obj.animation_data
            if ad and ad.action and ad.action.users>1+int(ad.action.use_fake_user)+sum(e.action==ad.action for e in obj.gssar_actions):
                raise ValueError('Make the action single-user before editing shared keys.')
            p=obj.gssar_keys
            if self.operation=='KEEP':
                p.live=''
            elif self.operation=='CANCEL':
                clear_live(obj,p,live_channels(obj,p))
            elif p.live:raise ValueError('Keep or cancel the live keys first.')
            elif self.operation in {'LIVE','GENERATE'}:generate(scene,obj,p,self.operation=='LIVE')
            else:manual(obj,p,scene.frame_current+scene.frame_subframe,self.operation=='REMOVE')
            if original and self.operation in {'LIVE','GENERATE','KEY'}:p.original=original
            if self.operation in {'LIVE','KEEP','CANCEL'}:preview_token=None
            if self.operation=='LIVE' and not bpy.app.background:
                start,_,_=scenery.timing(scene,obj,obj.find_armature())
                scene.frame_set(start)
            if self.operation=='LIVE' and not bpy.app.background and not ctx.screen.is_animation_playing:
                if bpy.ops.screen.animation_play.poll():
                    p.started='FINISHED' in bpy.ops.screen.animation_play()
            elif self.operation in {'CANCEL','KEEP'} and p.started:
                if ctx.screen.is_animation_playing and bpy.ops.screen.animation_cancel.poll():
                    bpy.ops.screen.animation_cancel(restore_frame=False)
                p.started=False
            p.notice=''
            scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)
        except (ValueError,RuntimeError) as exc:
            if obj and self.operation=='LIVE':obj.gssar_keys.notice=str(exc)
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class GSSAR_OT_preview_motion(bpy.types.Operator):
    bl_idname='gassar.preview_motion'
    bl_label='Preview once in Blender'
    bl_description='Play the export range once. Esc restores the starting frame. Game clips loop'
    def execute(self,ctx):
        obj=ctx.active_object
        if not obj or not has_motion(obj):
            self.report({'WARNING'},'No motion to play. Start Live Preview or add two different poses.')
            return {'CANCELLED'}
        try:self.start,self.end,n=scenery.timing(ctx.scene,obj,obj.find_armature())
        except ValueError as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        global preview_token
        if ctx.screen.is_animation_playing:
            if not bpy.ops.screen.animation_cancel.poll():
                self.report({'WARNING'},'Pause the timeline first.')
                return {'CANCELLED'}
            bpy.ops.screen.animation_cancel(restore_frame=False)
        if not obj.gssar_keys.original and not obj.gssar_keys.live:
            obj.gssar_keys.original=snapshot(obj)
        self.token=preview_token=time.monotonic_ns()
        self.duration=(n-1)/30
        self.original=(ctx.scene.frame_current,ctx.scene.frame_subframe)
        ctx.scene.frame_set(self.start)
        self.begin=time.monotonic()
        self.timer=ctx.window_manager.event_timer_add(1/30,window=ctx.window)
        ctx.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self,ctx):
        ctx.window_manager.event_timer_remove(self.timer)
        global preview_token
        preview_token=None
        ctx.scene.frame_set(self.original[0],subframe=self.original[1])

    def modal(self,ctx,event):
        global preview_token
        if preview_token!=self.token:
            ctx.window_manager.event_timer_remove(self.timer)
            return {'CANCELLED'}
        if ctx.screen.is_animation_playing:
            preview_token=None
            ctx.window_manager.event_timer_remove(self.timer)
            return {'CANCELLED'}
        if event.type=='ESC':
            self.cancel(ctx)
            return {'CANCELLED'}
        if event.type=='TIMER':
            t=min(1,(time.monotonic()-self.begin)/self.duration)
            f=self.start+t*(self.end-self.start)
            ctx.scene.frame_set(math.floor(f),subframe=f%1)
            if t>=1:
                self.cancel(ctx)
                return {'FINISHED'}
        return {'PASS_THROUGH'}


def manager(ui,scene):
    ui.prop(scene,'gssar_show_manager',text='Animation Manager',icon='ACTION')
    if not scene.gssar_show_manager:return
    box=ui.box()
    for obj in scene.objects:
        if obj.type!='MESH' or not scenery.eligible(scene,obj) or obj.gassar_motion=='STATIC':continue
        rig=obj.find_armature()
        if not (scenery.moving(obj) or (rig and scenery.moving(rig)) or
                any(m and (m.gssar_uv or scenery.preset(m)) for m in obj.data.materials)):continue
        try:duration='%.2fs'%((scenery.timing(scene,obj,rig)[2]-1)/30)
        except ValueError:duration='Invalid range'
        button=box.operator('gassar.motion_keys',text=obj.name,icon='RESTRICT_SELECT_OFF')
        button.operation='SELECT'
        button.target=obj.name
        mode=obj.gssar_collision_mode.replace('_',' ').title()
        playback='Ping Pong' if obj.get('gssar_generated_playback')=='PING_PONG' else 'Loop'
        box.label(text=f'{duration}  /  {playback}  /  {mode}')


def draw(box,obj):
    p=obj.gssar_keys
    ui=box.column()
    ui.enabled=bpy.context.mode=='OBJECT'
    controls=ui.column(align=True)
    controls.enabled=not p.live
    controls.operator('gassar.motion_keys',text='Replace Saved Transform' if p.original else 'Save Original Transform',icon='BOOKMARKS').operation='SAVE'
    row=controls.row()
    row.enabled=bool(p.original)
    row.operator('gassar.motion_keys',text='Restore Original Transform',icon='LOOP_BACK').operation='RESTORE'
    if p.live:ui.label(text='Keep or cancel before restoring.')
    ui.label(text='Manual keys',icon='KEY_HLT')
    ui.prop(p,'channel')
    ui.prop(p,'interpolation')
    row=ui.row(align=True)
    row.enabled=not p.live
    for op,label in [('KEY','Add / Update'),('REMOVE','Remove Key')]:
        row.operator('gassar.motion_keys',text=label).operation=op
    ready=has_motion(obj)
    status='Playing once' if preview_token else ('Playing timeline' if bpy.context.screen.is_animation_playing else 'Stopped')
    ui.label(text=f'{status}  /  Frame {bpy.context.scene.frame_current}',icon='TIME')
    if ready:
        ui.operator('gassar.preview_motion',text='Play Current Keys Once',icon='PLAY')
        if not p.live:ui.label(text='Plays existing motion, not preset edits.')
    else:
        ui.label(text='No motion yet. Add two different poses.')
    if obj.type!='MESH' or obj.find_armature():return
    ui.separator()
    ui.label(text='Object motion presets',icon='ANIM_DATA')
    if not p.live:ui.label(text='Start Live Preview to see slider changes.')
    ui.prop(p,'kind')
    if p.kind=='FOLLOW_PATH':
        ui.prop(p,'path')
        ui.label(text='Moves origin to path. Local +Y forward.')
    else:ui.prop(p,'axis',expand=True)
    if p.kind in {'BOB','SLIDE','ORBIT'}:ui.prop(p,'distance')
    if p.kind in {'SWING','SWAY'}:ui.prop(p,'angle')
    ui.prop(p,'cycles')
    ui.prop(p,'reverse')
    ui.prop(p,'playback')
    if p.notice:
        import textwrap
        for line in textwrap.wrap(p.notice,38):ui.label(text=line,icon='ERROR')
    if p.live:
        ui.label(text='Live preset active. Adjust sliders now.',icon='PLAY')
        if not preview_token:
            playing=bpy.context.screen.is_animation_playing
            ui.operator('screen.animation_play',text='Pause Preview' if playing else 'Resume Preview',icon='PAUSE' if playing else 'PLAY')
        row=ui.row(align=True)
        keep=row.row(align=True)
        keep.operator('gassar.motion_keys',text='Keep Last Valid Keys' if p.notice else 'Keep Keys').operation='KEEP'
        row.operator('gassar.motion_keys',text='Cancel').operation='CANCEL'
    else:
        ui.operator('gassar.motion_keys',text='Start Live Preview',icon='PLAY').operation='LIVE'
        ui.operator('gassar.motion_keys',text='Generate Editable Keys').operation='GENERATE'


classes=(GSSAR_MotionSettings,GSSAR_OT_motion_keys,GSSAR_OT_preview_motion)


def register():
    for cls in classes:bpy.utils.register_class(cls)
    bpy.types.Object.gssar_keys=PointerProperty(type=GSSAR_MotionSettings)
    bpy.types.Scene.gssar_show_manager=BoolProperty(default=False,options=set())


def unregister():
    del bpy.types.Scene.gssar_show_manager,bpy.types.Object.gssar_keys
    for cls in reversed(classes):bpy.utils.unregister_class(cls)

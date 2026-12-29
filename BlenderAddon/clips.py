"""Browse native animation entries and recover missing actions in old Studio scenes."""
import hashlib
from . import intro
from pathlib import Path
import bpy
from . import BlenderBridge as bridge
from .sections import section

def add_missing(context):
    scene=context.scene
    root=Path(bpy.data.filepath).parent
    blob=root/'scene.bin'
    if not blob.is_file() or hashlib.sha256(blob.read_bytes()).hexdigest()!=scene.get('gassar_id'):
        raise ValueError('Open the matching Scene.blend beside scene.bin and Source.')
    source=bridge.parse(blob)
    bridge.recover_clips(source,root)
    existing={a['gassar_clip']:a for a in bpy.data.actions if 'gassar_clip' in a}
    rigs={o.get('gassar_rig'):o for o in scene.objects if o.type=='ARMATURE'}
    parts={o.get('gassar_part'):o for o in scene.objects if o.type=='MESH'}
    created=set()
    count=0
    for clip in source.clips:
        key=str(clip.rig)
        if clip.i in existing:
            existing[clip.i]['gassar_rig']=key
            names=source.rigs[clip.rig].names
            if names:existing[clip.i]['gassar_tree']=names[0]
            continue
        if not clip.samples.size:continue
        sk=source.rigs[clip.rig]
        if not len(sk.parents):continue
        if key not in rigs:
            rig=bridge.rig_object(clip.rig,sk,scene.collection)
            rigs[key]=rig
            created.add(key)
        rig=rigs[key]
        sk.blender_names=[bone.name for bone in sorted(rig.data.bones,key=lambda b:int(b.name[:4]))]
        bridge.add_action(clip,sk,rig)
        count+=1
    for part in source.parts:
        obj=parts.get(part.key)
        key=str(part.rig)
        if obj is None or key not in rigs:continue
        rig=rigs[key]
        if key in created and part.skin is None and 0<=part.bone<len(source.rigs[part.rig].parents):
            name=source.rigs[part.rig].blender_names[part.bone]
            group=obj.vertex_groups.get(name) or obj.vertex_groups.new(name=name)
            group.add(list(range(len(obj.data.vertices))),1,'REPLACE')
            obj.modifiers.new('PC rig','ARMATURE').object=rig
        if hasattr(part,'uv_anim') and obj.active_material and not obj.active_material.get('gassar_uv_motion'):
            if obj.active_material.users>1:obj.active_material=obj.active_material.copy()
            bridge.bind_uv(obj.active_material,part.uv_anim,rig)
    scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)
    return count,len(source.clips)-sum(bool(a.samples.size) for a in source.clips)

class GSSAR_OT_load_clips(bpy.types.Operator):
    bl_idname='gassar.load_clips'
    bl_label='Load Missing Animations'
    bl_description='Read all supported clips from the original Studio project without replacing existing actions'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        try:count,skipped=add_missing(context)
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        if context.scene.gassar_clip_mode=='SOLO':changed(context.scene,context)
        self.report({'WARNING'} if skipped else {'INFO'},f'{count} actions added. {skipped} entries preserved in source only.')
        return {'FINISHED'}

class GSSAR_UL_clips(bpy.types.UIList):
    def filter_items(self,context,data,propname):
        actions=getattr(data,propname)
        term=self.filter_name.casefold()
        active=object_rig(context.active_object) if context.scene.gassar_clip_filter else None
        def matches(action):
            if not context.scene.gassar_clip_filter:return True
            return belongs(active,action)
        flags=[self.bitflag_filter_item if 'gassar_clip' in a and matches(a) and term in (a.name+' '+a.get('gassar_tree','')+' '+a.get('gssar_new_name','')).casefold() else 0 for a in actions]
        return flags,[]
    def draw_item(self,context,layout,data,item,icon,active_data,active_propname,index):
        layout.label(text=(item.get('gassar_tree')+' - Intro' if item.get('gassar_tree','').startswith('CameraAnim') else item.get('gssar_new_name',item.name)),icon='ACTION')
        layout.label(text='Deleted' if item.get('gssar_deleted') else 'Bind pose' if item.get('gassar_rest_only') else item.get('gassar_tree',item.get('gassar_rig','')))

def belongs(rig,action):
    if not rig or rig.type!='ARMATURE' or not rig.get('gassar_rig'):return False
    if not action or 'gassar_clip' not in action:return False
    key=action.get('gassar_rig')
    if key:return rig['gassar_rig']==key
    ad=rig.animation_data
    return bool(ad and (ad.action==action or any(strip.action==action for track in ad.nla_tracks for strip in track.strips)))

def owner(scene,action):
    return next((rig for rig in scene.objects if belongs(rig,action)),None)

def selected(scene):
    idx=scene.gassar_clip_index
    if 0<=idx<len(bpy.data.actions):
        action=bpy.data.actions[idx]
        return action,owner(scene,action)
    return None,None

def object_rig(obj):
    if not obj:return None
    if obj.type=='ARMATURE':return obj
    if obj.type=='MESH':return obj.find_armature()

# Save only bindings paused by this panel. The action stays on the rig and
# keeps its users. Slot identifiers survive scene save/reload and reordering.
PAUSE='_gssar_preview_paused'

def resume(rig):
    if PAUSE not in rig:return
    state=rig[PAUSE]
    ad=rig.animation_data
    if ad:
        if ad.action and not ad.action_slot and ad.action==state['action']:
            slot=next((x for x in ad.action.slots if x.identifier==state['slot']),None)
            if slot:ad.action_slot=slot
        if state['nla']:ad.use_nla=True
    del rig[PAUSE]

def isolate(scene,chosen):
    for rig in scene.objects:
        if rig.type!='ARMATURE' or not rig.get('gassar_rig'):continue
        if chosen is None or rig==chosen:
            resume(rig)
            continue
        ad=rig.animation_data
        if not ad or not ad.action_slot or ad.use_tweak_mode or PAUSE in rig:continue
        if 'gassar_clip' not in ad.action:continue
        rig[PAUSE]={'action':ad.action,'slot':ad.action_slot.identifier,'nla':ad.use_nla}
        ad.action_slot=None
        ad.use_nla=False

def activate(scene,action,rig):
    if not action.slots or (rig.animation_data and rig.animation_data.use_tweak_mode):
        raise ValueError('Exit NLA tweak mode and choose a clip with an action slot.')
    isolate(scene,rig if scene.gassar_clip_mode=='SOLO' else None)
    ad=rig.animation_data_create()
    ad.action=action
    ad.action_slot=action.slots[0]
    scene.frame_start=1
    scene.frame_end=max(2,round(action.frame_end))
    rate=action.get('source_fps',30)
    if 1<=rate<=240:
        scene.render.fps=round(rate)
        scene.render.fps_base=round(rate)/rate
    scene.frame_set(1)

def frame_rig(context,rig):
    from mathutils import Vector
    view=context.space_data
    if not view or view.type!='VIEW_3D':return 'Use Snap to Object from a 3D viewport.'
    region=view.region_3d
    if not region or view.lock_object or view.lock_cursor:return 'Unlock the viewport before framing.'
    deps=context.evaluated_depsgraph_get()
    points=[]
    for obj in context.scene.objects:
        if obj.type!='MESH':continue
        if obj!=rig and object_rig(obj)!=rig and obj.parent!=rig:continue
        if not obj.visible_get(view_layer=context.view_layer,viewport=view):continue
        mesh=obj.evaluated_get(deps)
        points.extend(mesh.matrix_world @ Vector(p) for p in mesh.bound_box)
    if not points:
        if not rig.visible_get(view_layer=context.view_layer,viewport=view):
            return 'This clip has no visible mesh or rig. Check collection visibility.'
        if rig.type!='ARMATURE':return 'No visible mesh to frame.'
        pose=rig.evaluated_get(deps)
        points=[pose.matrix_world @ p for bone in pose.pose.bones for p in (bone.head,bone.tail)]
    if not points:return 'This clip has no geometry to frame.'
    # Frame the evaluated geometry directly. Selection, object transforms
    # and the actual scene camera remain untouched, even in camera view.
    center=Vector([(min(axis)+max(axis))*.5 for axis in zip(*points)])
    radius=max(.05,max((point-center).length for point in points))
    window=next(r for r in context.area.regions if r.type=='WINDOW')
    width,height=window.width,window.height
    if view.overlay.show_overlays or view.show_region_ui:
        width=max(1,width-sum(r.width for r in context.area.regions if r.type in {'UI','TOOLS'} and r.width>1))
    aspect=max(window.width,height)/max(1,min(width,height))
    distance=radius*1.15*(1+(view.lens*aspect/36)**2)**.5
    if region.view_perspective=='CAMERA':region.view_perspective='PERSP'
    region.view_location=center
    region.view_distance=max(distance,radius+view.clip_start*2)
    if view.clip_end<region.view_distance+radius:view.clip_end=(region.view_distance+radius)*1.1
    context.area.tag_redraw()
    return None

def filter_changed(scene,context):
    if not scene.gassar_clip_filter:return
    rig=object_rig(context.active_object)
    if not rig:return
    action=rig.animation_data.action if rig.animation_data else None
    if not belongs(rig,action):
        action=next((a for a in bpy.data.actions if belongs(rig,a)),None)
    if action:scene.gassar_clip_index=bpy.data.actions.find(action.name)

def changed(scene,context):
    if scene!=context.scene:return
    action,rig=selected(scene)
    if scene.gassar_clip_mode=='ALL':
        if any(PAUSE in o for o in scene.objects):
            isolate(scene,None)
            scene.frame_set(scene.frame_current,subframe=scene.frame_subframe)
    elif rig and not action.get('gssar_deleted') and action.slots and not (rig.animation_data and rig.animation_data.use_tweak_mode):
        activate(scene,action,rig)
    else:isolate(scene,None)
    if scene.gassar_clip_snap and rig:frame_rig(context,rig)

class GSSAR_OT_frame_clip(bpy.types.Operator):
    bl_idname='gassar.frame_clip'
    bl_label='Snap to Object'
    bl_description='Frame the selected clip’s visible meshes in this viewport without moving the scene camera'
    def execute(self,context):
        action,rig=selected(context.scene)
        message=frame_rig(context,rig) if rig else 'Select a clip with a matching rig first.'
        if message:
            self.report({'WARNING'},message)
            return {'CANCELLED'}
        return {'FINISHED'}

class GSSAR_OT_preview_clip(bpy.types.Operator):
    bl_idname='gassar.preview_clip'
    bl_label='Preview Selected Clip'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        scene=context.scene
        action,rig=selected(scene)
        if not rig:
            self.report({'ERROR'},'No matching rig. Load Missing Animations first.')
            return {'CANCELLED'}
        try:activate(scene,action,rig)
        except ValueError as exc:
            self.report({'WARNING'},str(exc))
            return {'CANCELLED'}
        if rig.visible_get() and not scene.gassar_clip_filter:
            context.view_layer.objects.active=rig
            rig.select_set(True)
        message=frame_rig(context,rig) if scene.gassar_clip_snap else None
        self.report({'INFO'},message or ('Bind pose has no motion' if action.get('gassar_rest_only') else 'Press Space to play'))
        return {'FINISHED'}

class GSSAR_OT_manage_clip(bpy.types.Operator):
    bl_idname='gassar.manage_clip'
    bl_label='Manage Animation'
    bl_options={'REGISTER','UNDO'}
    operation:bpy.props.StringProperty(options={'HIDDEN'})
    clip_name:bpy.props.StringProperty(name='Game clip name',default='Custom',maxlen=63)

    @classmethod
    def description(cls,context,properties):
        return {'ADD':'Duplicate this clip on the same rig. New names require a game trigger',
                'EDIT':'Activate this action and select its rig for editing in Pose Mode or the Graph Editor',
                'DELETE':'Exclude this entry from export, keeping a restorable copy',
                'RESTORE':'Include this clip in the next export'}.get(properties.operation,'Manage animation')

    def invoke(self,context,event):
        if self.operation=='ADD':
            return context.window_manager.invoke_props_dialog(self,title='Duplicate as new animation')
        if self.operation=='DELETE':
            return context.window_manager.invoke_confirm(self,event,title='Remove clip from export? You can restore it later.')
        return self.execute(context)

    def execute(self,context):
        scene=context.scene
        act,rig=selected(scene)
        if not rig or intro.shots(rig) or (rig.animation_data and rig.animation_data.use_tweak_mode):
            self.report({'WARNING'},'Choose a regular clip outside NLA tweak mode.')
            return {'CANCELLED'}
        op=self.operation
        if op=='RESTORE':
            act.pop('gssar_deleted',None)
        elif op=='DELETE':
            act['gssar_deleted']=True
            other=next((x for x in bpy.data.actions if belongs(rig,x) and not x.get('gssar_deleted')),None)
            if other:
                scene.gassar_clip_index=bpy.data.actions.find(other.name)
                activate(scene,other,rig)
            else:
                resume(rig)
                if rig.animation_data:rig.animation_data.action=None
                isolate(scene,None)
            return {'FINISHED'}
        elif op=='ADD':
            name=self.clip_name.strip()
            if not name or any(belongs(rig,x) and not x.get('gssar_deleted') and
                               x.get('gssar_new_name',x.name.split(' [')[0])==name for x in bpy.data.actions):
                self.report({'WARNING'},'Choose a unique, nonempty name for this rig.')
                return {'CANCELLED'}
            idx=min([0]+[x.get('gassar_clip',0) for x in bpy.data.actions])-1
            template=act.get('gssar_template',act['gassar_clip'])
            act=act.copy()
            act.use_fake_user=True
            act.name=f'{name} [{idx}]'
            act['gassar_clip']=idx
            act['gssar_template']=template
            act['gssar_new_name']=name
            act['gassar_rig']=rig['gassar_rig']
            act.pop('gssar_deleted',None)
            act.pop('gassar_rest_only',None)
            scene.gassar_clip_index=bpy.data.actions.find(act.name)
        activate(scene,act,rig)
        if self.operation in ('EDIT','ADD') and context.mode=='OBJECT' and rig.visible_get():
            for o in context.selected_objects:o.select_set(False)
            context.view_layer.objects.active=rig
            rig.select_set(True)
        return {'FINISHED'}


def regular_controls(box,s,action,rig):
    def button(row,op,label):
        row.operator('gassar.manage_clip',text=label).operation=op
    if action.get('gssar_deleted'):
        button(box,'RESTORE','Restore Deleted Clip')
        return
    row=box.row(align=True)
    button(row,'ADD','Add Clip')
    button(row,'EDIT','Edit Clip')
    button(row,'DELETE','Delete Clip')
    box.prop(action,'frame_end',text='Clip end')
    if action.get('gssar_new_name'):
        box.prop(action,'["gssar_new_name"]',text='Game name')
    box.label(text='Edit pose keys or curves in the Graph Editor.')


def draw(layout,s):
    box=section(layout,'clips','03  Animations',False)
    if box:
        box.operator('gassar.load_clips',icon='IMPORT')
        box.prop(s,'gassar_clip_mode',expand=True)
        box.prop(s,'gassar_clip_filter')
        box.template_list('GSSAR_UL_clips','native',bpy.data,'actions',s,'gassar_clip_index',rows=5)
        controls=box.column(align=True)
        if s.gassar_clip_filter:
            rig=object_rig(bpy.context.active_object)
            controls.enabled=bool(rig and selected(s)[1]==rig)
            if not controls.enabled:box.label(text='Select a matching clip',icon='INFO')
        if selected(s)[0] and selected(s)[0].get('gssar_deleted'):
            regular_controls(controls,s,*selected(s))
            return
        controls.operator('gassar.preview_clip',icon='PLAY')
        controls.operator('gassar.frame_clip',icon='VIEWZOOM')
        box.prop(s,'gassar_clip_snap')
        action,rig=selected(s)
        if rig and controls.enabled:
            if intro.shots(rig):intro.draw(box,s,action,rig)
            else:regular_controls(box,s,action,rig)

classes=(GSSAR_OT_manage_clip,GSSAR_UL_clips,GSSAR_OT_preview_clip,GSSAR_OT_load_clips,GSSAR_OT_frame_clip)
def register():
    intro.register()
    for cls in classes:bpy.utils.register_class(cls)
    s=bpy.types.Scene
    s.gassar_clip_snap=bpy.props.BoolProperty(name='Auto-frame on selection',default=False,
        description='Snap this viewport to the animated object when picking a clip')
    s.gassar_clip_filter=bpy.props.BoolProperty(name='List clips for active object only',default=False,
        description='Filter the list by the selected mesh or armature',update=filter_changed)
    s.gassar_clip_mode=bpy.props.EnumProperty(name='Playback',items=[
        ('ALL','All Animations','Play the active animation on each imported rig'),
        ('SOLO','Selected Only','Play the highlighted clip and pause other imported rigs in place')],
        default='ALL',update=changed)
    s.gassar_clip_index=bpy.props.IntProperty(default=0,min=0,update=changed)
def unregister():
    intro.unregister()
    for obj in bpy.data.objects:
        if PAUSE in obj:resume(obj)
    for name in ('gassar_clip_index','gassar_clip_mode','gassar_clip_filter','gassar_clip_snap'):
        delattr(bpy.types.Scene,name)
    for cls in reversed(classes):bpy.utils.unregister_class(cls)

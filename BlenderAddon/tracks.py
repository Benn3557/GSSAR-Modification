"""Separate Blender scenes for PC TSOs sharing a single MissionParams snapshot."""
from pathlib import Path
import struct
import zlib
import bpy
import numpy as np
from bpy_extras.io_utils import ImportHelper
from .sections import section
from . import fullmap


def project(scene):
    return scene.gassar_map_project or scene


def layouts(scene):
    owner=project(scene)
    return [s for s in bpy.data.scenes if (s==owner or s.gassar_map_project==owner) and 'tso_source' in s]


def slot(scene):
    return Path(scene.get('tso_filename','')).stem.lower()


def selected(scene):
    return project(scene).gassar_missions.get(scene.gassar_mission)


def slots():
    from .grandprix import TRACKS
    return TRACKS+['seasidehill_arena','monkeyball_arena','hotd_arena']


def road(path):
    data=zlib.decompress(path.read_bytes())[4:]
    start=data.find(b'COLI')
    if start<0:raise ValueError('Missing PC collision mesh')
    start+=16
    h=struct.unpack_from('<20I',data,start)
    n,m=h[2:4]
    if h[1]!=65538 or h[12]!=80 or not 0<n<=65536 or not 0<m<=1000000:
        raise ValueError('Unsupported collision layout')
    v=np.frombuffer(data,'<f4',4*n,start+h[12]).reshape(-1,4)
    f=np.frombuffer(data,'<u2',6*m,start+h[13]).reshape(-1,6)
    if f[:,:3].max()>=n or not np.isfinite(v[:,:3]).all():
        raise ValueError('Invalid collision mesh')
    return v[:,[0,2,1]]*(1,-1,1),f[:,:3],f[:,3]


def preview(scene,path):
    verts,faces,flags=road(path)
    mesh=bpy.data.meshes.new('Road reference')
    mesh.from_pydata(verts.tolist(),[],faces.tolist())
    mesh.update()
    for name,color in [('Road',(.28,.35,.41,1)),('Barrier and terrain',(.16,.19,.22,1))]:
        key='Gassar reference - '+name
        mat=bpy.data.materials.get(key) or bpy.data.materials.new(key)
        mat.diffuse_color=color
        mesh.materials.append(mat)
    mesh.polygons.foreach_set('material_index',(flags!=32769).astype(np.int32))
    obj=bpy.data.objects.new('Reference - '+path.stem,mesh)
    obj['gassar_role']='IGNORE'
    obj.hide_render=True
    obj.hide_select=True
    scene.collection.objects.link(obj)
    scene['gassar_reference']=path.stem.lower()


def switch(context,key,path=None,visual=None,lightweight=False):
    context.window.cursor_set('WAIT')
    try:
        return _switch(context,key,path,visual,lightweight)
    finally:
        context.window.cursor_set('DEFAULT')


def _switch(context,key,path,visual,lightweight):
    from . import missions,tso
    current=context.scene
    owner=project(current)
    if key not in slots():raise ValueError('Choose a PC track or arena filename')
    existing=next((s for s in layouts(current) if slot(s)==key),None)
    if existing and path is not None:
        raise ValueError('This slot is already open. Switch to it to keep your edits.')
    if existing and visual:
        if existing==owner:
            raise ValueError('This is your original project scene. Use its existing map or choose another slot.')
        fullmap.attach(existing,visual,key)
    created=not existing
    if not existing:
        path=path or missions.DEFAULT.parent/'TSOData'/(key+'.tso')
        if not path.is_file():raise ValueError('Missing '+path.name+'. Use Open TSO File.')
        tso.parse_tso(path.read_bytes())
        existing=bpy.data.scenes.new('TSO - '+key)
        try:
            existing.gassar_map_project=owner
            existing.gassar_track_picker=key
            zif=path.parent.parent/'Tracks'/(key+'.zif')
            if not zif.exists():zif=missions.DEFAULT.parent/'Tracks'/(key+'.zif')
            if lightweight:
                if zif.exists():preview(existing,zif)
            else:
                fullmap.attach(existing,visual or zif,key)
            tso.load(existing,path,False)
            existing['gassar_tso_path']=str(path)
        except Exception:
            bpy.data.scenes.remove(existing)
            raise
    r=selected(current)
    context.window.scene=existing
    if r and r.track==key:existing.gassar_mission=r.name
    elif not selected(existing) or selected(existing).track!=key:
        existing.gassar_mission=next((x.name for x in owner.gassar_missions if x.track==key),'')
    context.view_layer.update()
    missions.refresh(existing,context)
    if context.area and context.area.type=='VIEW_3D' and existing.get('gassar_reference'):
        view=context.space_data
        view.clip_end=max(view.clip_end,50000)
        if existing.gassar_full_map:
            view.shading.type='MATERIAL'
            view.shading.use_scene_lights=False
            view.overlay.show_bones=False
        if (created or visual) and view.region_3d and view.region_3d.view_perspective!='CAMERA':
            start=next((o for o in tso.markers(existing) if o.get('tso_line')=='Start'),None)
            if start:
                view.region_3d.view_location=start.location.copy()
                view.region_3d.view_distance=180
                return existing
            reference=next((o for o in existing.objects if o.name.startswith('Reference - ')),None)
            if reference:
                from mathutils import Vector
                view.region_3d.view_location=sum((Vector(p) for p in reference.bound_box),Vector())/8
                view.region_3d.view_distance=max(reference.dimensions)*1.3
    return existing


class GASSAR_OT_track_switch(bpy.types.Operator):
    bl_idname='gassar.track_switch'
    bl_label='Open Installed Track'
    bl_description='Open the track in its own scene or return to its saved edits'
    key:bpy.props.StringProperty(options={'SKIP_SAVE'})
    lightweight:bpy.props.BoolProperty(options={'SKIP_SAVE'})

    def execute(self,context):
        if self.key=='HOME':
            context.window.scene=project(context.scene)
            return {'FINISHED'}
        try:switch(context,self.key or context.scene.gassar_track_picker,lightweight=self.lightweight)
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}
        return {'FINISHED'}


class GASSAR_OT_track_file(bpy.types.Operator,ImportHelper):
    bl_idname='gassar.track_file'
    bl_label='Open TSO File in New Scene'
    filename_ext='.tso'
    filter_glob:bpy.props.StringProperty(default='*.tso',options={'HIDDEN'})

    def execute(self,context):
        path=Path(bpy.path.abspath(self.filepath))
        try:switch(context,path.stem.lower(),path)
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}
        return {'FINISHED'}


class GASSAR_OT_track_assign(bpy.types.Operator):
    bl_idname='gassar.track_assign'
    bl_label='Change Mission Track'
    bl_options={'UNDO'}
    repair:bpy.props.BoolProperty(options={'SKIP_SAVE'})
    restore:bpy.props.BoolProperty(options={'SKIP_SAVE'})
    destination:bpy.props.StringProperty(options={'SKIP_SAVE'})

    def invoke(self,context,event):
        scene=context.scene
        r=selected(scene)
        if not r:return {'CANCELLED'}
        if self.repair:
            return context.window_manager.invoke_confirm(self,event,
                title='Start with separate mission groups?',
                message='Existing placements stay in their old groups. Add new items and lines for this mission.')
        target=self.destination or slot(scene)
        if self.restore:
            from . import missions
            target=missions.catalog(project(scene)['mission_params_data'])[0][r.number][2]
        return context.window_manager.invoke_confirm(self,event,
            title=f'Assign Mission {r.number:02d} to {target}?',
            message='Existing objects stay on their maps. Occupied mission groups will be separated.')

    def execute(self,context):
        from . import missions
        s=context.scene
        r=selected(s)
        if not r:return {'CANCELLED'}
        original=missions.catalog(project(s)['mission_params_data'])[0][r.number][2]
        key=original if self.restore else (self.destination or slot(s))
        if self.destination and not self.restore:
            try:s=switch(context,key)
            except Exception as e:
                self.report({'ERROR'},str(e))
                return {'CANCELLED'}
            s.gassar_mission=r.name
        if key not in slots():return {'CANCELLED'}
        if key==r.track and not self.repair:return {'FINISHED'}
        try:missions.map_groups(s,r,key,self.repair)
        except ValueError as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        old=r.name
        r.track=key
        r.name=old.rsplit(' (',1)[0]+' ('+key+')'
        for scene in [project(s)]+[v for v in layouts(s) if v!=project(s)]:
            if scene.gassar_mission==old:scene.gassar_mission=r.name
        if key==slot(s):
            s.gassar_only_mission=True
            s.gassar_use_group=False
            missions.refresh(s,context)
        self.report({'INFO'},f'Mission {r.number:02d} uses {key}. Check its items and lines.')
        return {'FINISHED'}


def draw(ui,s):
    box=section(ui,'tracks','Track Layouts',False)
    if not box:return
    box.prop(s,'gassar_track_picker',text='Map')
    key=s.gassar_track_picker
    target=next((other for other in layouts(s) if slot(other)==key),None)
    if target!=project(s):
        box.operator('gassar.full_map',text='Replace Map File' if target else 'Open Map File',icon='FILE_FOLDER').key=key
        box.label(text='Blender project or PC ZIF + ZIG')
    if not target:
        box.operator('gassar.track_switch',icon='WORLD').key=key
        box.operator('gassar.track_switch',text='Collision Only').lightweight=True
    r=selected(s)
    if r and r.track!=s.gassar_track_picker:
        box.operator('gassar.track_assign',text=f'Assign {r.number:02d} & Open Map').destination=s.gassar_track_picker
    box.operator('gassar.track_file',icon='FILE_FOLDER')
    entries=layouts(s)
    if len(entries)>1:
        box.label(text='Open tracks')
        for other in entries:
            box.operator('gassar.track_switch',text=slot(other),depress=other==s).key=slot(other)
    if s.gassar_map_project:
        if s.gassar_full_map:
            box.label(text='Map: '+Path(s['gassar_visual_path']).name,icon='MESH_DATA')
        else:
            box.label(text='Collision preview' if s.get('gassar_reference') else 'Markers only',icon='INFO')
    if s.gassar_map_project and 'tso_source' not in project(s):
        box.operator('gassar.track_switch',text='Return to Main Scene').key='HOME'


def assignment(box,s,r):
    from . import missions
    original=missions.catalog(project(s)['mission_params_data'])[0][r.number][2]
    box.label(text='Mission map: '+r.track)
    if r.track!=slot(s):
        box.operator('gassar.track_switch',text='Open Mission Map').key=r.track
        if slot(s) in slots():
            box.operator('gassar.track_assign',text=f'Assign {r.number:02d} to {slot(s)}').restore=False
            box.label(text='Placements stay on their own maps.')
    if r.track!=original:
        box.operator('gassar.track_assign',text='Restore Map: '+original).restore=True
    if r.track==slot(s):
        shared={g for other in project(s).gassar_missions if other.track==r.track and other.number!=r.number
                for g in other.groups.split() if g.startswith('MISSION1_')}
        if shared.intersection(r.groups.split()):
            box.operator('gassar.track_assign',text='Separate Mission Objects & Lines').repair=True
        elif r.get('groups_'+r.track):
            box.label(text='Separate mission groups',icon='INFO')
    if missions.active_rule(s,r)==8:box.label(text='Edit cup races in Grand Prix.')


def changed(s):
    from . import missions
    owner=project(s)
    if not owner.gassar_missions:return False
    rows=missions.catalog(owner['mission_params_data'])[0]
    return any(r.track!=rows[r.number][2] or r.groups.split()!=rows[r.number][4] for r in owner.gassar_missions)


classes=(fullmap.GASSAR_OT_full_map,GASSAR_OT_track_switch,GASSAR_OT_track_file,GASSAR_OT_track_assign)
def register():
    bpy.types.Scene.gassar_full_map=bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.Scene.gassar_map_project=bpy.props.PointerProperty(type=bpy.types.Scene)
    bpy.types.Scene.gassar_track_picker=bpy.props.EnumProperty(items=[(k,k,k) for k in slots()],default='seasidehill_easy')
    for cls in classes:bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):bpy.utils.unregister_class(cls)
    del bpy.types.Scene.gassar_track_picker
    del bpy.types.Scene.gassar_full_map
    del bpy.types.Scene.gassar_map_project

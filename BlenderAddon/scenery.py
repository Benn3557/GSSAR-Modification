"""Standalone animation authoring and evaluated PC sampling at 30 Hz."""
import math
import bpy
import numpy as np
from mathutils import Matrix
from .sections import section

BASIS=Matrix(((1,0,0,0),(0,0,1,0),(0,-1,0,0),(0,0,0,1)))
INV=BASIS.transposed()


def shots(scene):
    return sorted((o for o in scene.objects if o.type=='CAMERA' and o.get('gssar_intro')),
                  key=lambda o:(o['gssar_intro'],o.name))


def source(obj):
    # A rigid prop can also follow an animated bone or an animated parent.
    node=obj
    while node:
        if node.gssar_actions:return node
        node=node.parent
    return obj


def visual(obj):
    from .TrackBuilder import GROUND_PRESETS
    role=obj.get('gassar_role','VISUAL')
    return role in ('VISUAL','WALL') or role in GROUND_PRESETS


def has_collision(obj):
    return obj.get('gassar_role','VISUAL')!='VISUAL' or 'gassar_collision_face' in obj.data.attributes


def init_range(obj,context):
    if obj.gssar_custom_range and not obj.is_property_set('gssar_start'):
        obj.gssar_start=context.scene.frame_start
        obj.gssar_end=context.scene.frame_end


from . import material_motion
from .material_motion import uv_sample as preset_sample


def preset(mat):
    return material_motion.uv_mode(mat)!='NONE' or material_motion.animated(mat)


def timing(scene,obj=None,rig=None):
    owner=obj
    if obj and not obj.gssar_custom_range:
        owner=rig or obj.parent
        while owner and not owner.gssar_custom_range:owner=owner.parent
    if owner:
        start,end,speed=owner.gssar_start,owner.gssar_end,owner.gssar_speed
    else:
        start,end,speed=scene.frame_start,scene.frame_end,1.
    count=round((end-start)*30*scene.render.fps_base/(scene.render.fps*speed))+1
    if not 2<=count<=20000:
        label=owner.name if owner else 'Scene'
        raise ValueError(label+': choose a range and speed giving 2 to 20000 samples at 30 fps.')
    return start,end,count


def fixed_geometry(context):
    # Collision is always a world-space snapshot, including when a second
    # action is being previewed or a mesh uses face-specific surface tags.
    from .TrackBuilder import read_mesh
    scene=context.scene
    targets=[]
    for o in scene.objects:
        if (o.type!='MESH' or not visual(o) or not has_collision(o) or o.gassar_motion=='STATIC'
                or o.get('gassar_path') or o.get('gassar_wall_proxy')):continue
        rig=next((m.object for m in o.modifiers if m.type=='ARMATURE' and m.show_viewport),None)
        if moving(o) or (rig and moving(rig)) or any(m and (m.gssar_uv or preset(m)) for m in o.data.materials):
            targets.append((timing(scene,o,rig)[0],o))
    if not targets:return {}
    original=scene.frame_current,scene.frame_subframe
    saved={}
    fixed={}
    try:
        for obj in scene.objects:
            if not obj.gssar_actions:continue
            ad=obj.animation_data
            act=ad and ad.action
            first=obj.gssar_actions[0].action
            if act==first:continue
            if act and len(act.slots)!=1:raise ValueError('Use a single action slot on '+obj.name)
            assign(obj,first)
            saved[obj]=act
        previous=None
        for start,o in sorted(targets,key=lambda pair:pair[0]):
            if start!=previous:
                scene.frame_set(start)
                deps=context.evaluated_depsgraph_get()
                previous=start
            paint=[]
            xyz,faces,*_=read_mesh(o,deps,paint_out=paint)
            fixed[o.name]=(xyz,faces,paint)
    finally:
        for obj,act in saved.items():assign(obj,act)
        scene.frame_set(original[0],subframe=original[1])
    return fixed


def moving(obj):
    if obj.gassar_motion=='STATIC':return False
    if obj.gassar_motion=='BAKE':return True
    node=obj
    while node:
        ad=node.animation_data
        if node.gssar_actions or (ad and (ad.action or ad.nla_tracks or ad.drivers)):return True
        node=node.parent
    return False


def mapping(mat,create=False):
    from .CourseTexture import surface_color
    info={}
    surface_color(mat,info)
    tex=info.get('texture')
    if not tex:return None
    tree=mat.node_tree
    link=next(iter(tex.inputs['Vector'].links),None)
    if link and link.from_node.type=='MAPPING':
        node=link.from_node
        if node.vector_type!='POINT' or any(sock.is_linked for sock in list(node.inputs)[1:]):
            raise ValueError('Use a Point Mapping node with unlinked transform inputs.')
        return node
    if not create:return None
    node=tree.nodes.new('ShaderNodeMapping')
    node.label='GSSAR Texture Motion'
    node.location=tex.location.x-240,tex.location.y
    if link:socket=link.from_socket
    else:
        coord=tree.nodes.new('ShaderNodeTexCoord')
        coord.location=node.location.x-220,node.location.y
        socket=coord.outputs['UV']
    tree.links.new(socket,node.inputs['Vector'])
    tree.links.new(node.outputs['Vector'],tex.inputs['Vector'])
    return node


def transform(matrix,previous,label,camera=False):
    loc,q,scale=matrix.decompose()
    if min(scale)<=1e-6 or not np.allclose(matrix,Matrix.LocRotScale(loc,q,scale),atol=2e-5):
        raise ValueError(label+': remove shear or negative scale before baking.')
    if previous and np.dot(previous[-1][3:7],(q.x,q.y,q.z,q.w))<0:q.negate()
    previous.append([*loc,q.x,q.y,q.z,q.w]+([] if camera else list(scale)))


def assign(owner,act):
    ad=owner.animation_data_create()
    if ad.use_tweak_mode:raise ValueError('Exit NLA tweak mode on '+owner.name)
    if act and len(act.slots)!=1:raise ValueError('Use a single action slot on '+owner.name)
    ad.action=act
    if act:ad.action_slot=act.slots[0]


def skin_data(obj,rig):
    if len(obj.modifiers)!=1 or obj.modifiers[0].type!='ARMATURE':
        raise ValueError(obj.name+': apply other modifiers before exporting a weighted mesh.')
    mod=obj.modifiers[0]
    if mod.use_deform_preserve_volume or mod.vertex_group or not mod.use_vertex_groups or mod.use_bone_envelopes:
        raise ValueError(obj.name+': use linear vertex group skinning without an override group.')
    bones=list(rig.data.bones)
    if not 1<=len(bones)<=255:raise ValueError(rig.name+': expected 1 to 255 bones.')
    ids={b.name:i for i,b in enumerate(bones)}
    groups={g.index:ids[g.name] for g in obj.vertex_groups if g.name in ids and rig.data.bones[g.name].use_deform}
    weights=bytearray()
    for v in obj.data.vertices:
        items=sorted(((g.weight,groups[g.group]) for g in v.groups if g.group in groups and g.weight>0),reverse=True)
        if not 1<=len(items)<=4:raise ValueError(f'{obj.name}: vertex {v.index} needs 1 to 4 bone weights.')
        total=sum(w for w,_ in items)
        quant=[round(255*w/total) for w,_ in items]
        quant[0]+=255-sum(quant)
        weights.extend(bytes(quant).ljust(4,b'\0')+bytes(i for _,i in items).ljust(4,b'\0'))
    rel=obj.matrix_world.inverted()@rig.matrix_world
    rest=[BASIS@rel@b.matrix_local@INV for b in bones]
    parents=[ids[b.parent.name]+1 if b.parent else 0 for b in bones]
    bind=[]
    for i,mat in enumerate(rest):
        transform(rest[parents[i]-1].inverted()@mat if parents[i] else mat,bind,bones[i].name)
    return dict(names=[b.name for b in bones],parents=parents,bind=bind,weights=weights.hex(),
                inverse=[list(np.array(m.inverted()).T.ravel().astype(float)) for m in rest])


def sample_skin(skin,rig,clip):
    tracks=clip['bones']
    for i,name in enumerate(skin['names']):
        bone=rig.pose.bones[name]
        local=bone.parent.matrix.inverted()@bone.matrix if bone.parent else rig.matrix_world@bone.matrix
        transform(BASIS@local@INV,tracks[i],name)


def wall_axis(obj):
    # Object dimensions include unapplied scale and follow the local axes.
    return 0 if obj.dimensions.x<obj.dimensions.y else 1


def hitbox_scale(obj,settings):
    scale=list(settings.gssar_box_scale)
    if obj.gssar_collision_mode=='SOLID_WALL':
        scale[wall_axis(obj)]*=obj.gssar_wall_thickness/100
    return scale


def bake(context):
    from . import material_preview
    material_preview.stop()
    scene=context.scene
    targets=[]
    rigs={}
    for o in scene.objects:
        if (o.type!='MESH' or o.get('gassar_path') or o.get('gassar_wall_proxy') or
            not visual(o)):continue
        for mat in o.data.materials:
            if mat and preset(mat):
                error=material_preview.problem(o,mat)
                if error:raise ValueError(f'{o.name} / {mat.name}: {error}')
        if o.gassar_motion=='STATIC':continue
        slots=[i for i,m in enumerate(o.data.materials) if m and (m.gssar_uv or preset(m))]
        rig=next((m.object for m in o.modifiers if m.type=='ARMATURE' and m.show_viewport),None)
        if o.gssar_moving_box:
            if rig or has_collision(o):
                raise ValueError(o.name+': Moving collision requires rigid Scenery without painted collision.')
            if not moving(o):
                raise ValueError(o.name+': add transform keys or choose Bake for moving collision.')
        if not moving(o) and not slots and not (rig and moving(rig)):continue
        if o.data.shape_keys:raise ValueError(o.name+': shape keys require Static export.')
        if rig:
            if o.gssar_actions:raise ValueError(o.name+': manage clips on the armature.')
            rigs[o]=rig
        for slot in slots:
            mat=o.data.materials[slot]
            if preset(mat):continue
            if not mapping(o.data.materials[slot]):raise ValueError(o.name+': connect a Mapping node to the diffuse image.')
        targets.append((o,source(rig or o),slots))
    cameras=shots(scene)
    if not targets and not cameras:return {},[]
    intro_range=timing(scene) if cameras else None
    ranges={o:timing(scene,o,rigs.get(o)) for o,_,_ in targets}
    total=len(cameras)*intro_range[2] if cameras else 0
    for obj,owner,slots in targets:
        cost=1+len(slots)+(len(rigs[obj].data.bones) if obj in rigs else 0)
        if obj.gssar_moving_box:cost+=1+len(obj.gssar_extra_boxes)
        total+=ranges[obj][2]*cost*max(1,len(owner.gssar_actions))
    if total>1000000:
        raise ValueError('Shorten the animation range or mark stationary props Static.')
    original=scene.frame_current,scene.frame_subframe
    result={o.name:dict(clips=[],uv_slots=slots) for o,_,slots in targets}
    for obj,_,_ in targets:
        if obj.gssar_moving_box:
            def box_data(settings):
                sx,sy,sz=hitbox_scale(obj,settings)
                x,y,z=settings.gssar_box_offset
                return dict(box_scale=[sx,sz,sy],box_offset=[x,z,-y])
            result[obj.name].update(moving_box=True,collision_mode=obj.gssar_collision_mode,
                extra_boxes=[box_data(b) for b in obj.gssar_extra_boxes],**box_data(obj))
    for obj,rig in rigs.items():result[obj.name]['skin']=skin_data(obj,rig)
    intro=[dict(motion=[],fov=None) for cam in cameras]
    saved={}
    try:
        for _,owner,_ in targets:
            if not owner.gssar_actions or owner in saved:continue
            entries=owner.gssar_actions
            if any(not e.action for e in entries):raise ValueError('Missing action on '+owner.name)
            if owner.animation_data and owner.animation_data.use_tweak_mode:raise ValueError('Exit NLA tweak mode on '+owner.name)
            if owner.animation_data and owner.animation_data.action and len(owner.animation_data.action.slots)!=1:
                raise ValueError('Use a single action slot on '+owner.name)
            saved[owner]=owner.animation_data and owner.animation_data.action
        for j in range(max([1]+[len(o.gssar_actions) for o in saved])):
            for owner in saved:
                entries=owner.gssar_actions
                assign(owner,entries[j if j<len(entries) else 0].action)
            batches={intro_range:[]} if cameras and not j else {}
            for o,owner,slots in targets:
                if j and j>=len(owner.gssar_actions):continue
                clip=dict(name=owner.gssar_actions[j].name.strip() if j else 'Auto',motion=[],uv=[])
                if o in rigs:clip['bones']=[[] for b in rigs[o].data.bones]
                result[o.name]['clips'].append(clip)
                batches.setdefault(ranges[o],[]).append((o,clip,slots))
            for (start,end,count),active in batches.items():
                for i in range(count):
                    frame=start+(end-start)*i/(count-1)
                    scene.frame_set(math.floor(frame),subframe=frame-math.floor(frame))
                    deps=context.evaluated_depsgraph_get()
                    if not j and (start,end,count)==intro_range:
                        for cam,shot in zip(cameras,intro):
                            obj=cam.evaluated_get(deps)
                            if obj.data.type!='PERSP':raise ValueError(cam.name+': use a perspective camera.')
                            fov=math.degrees(obj.data.angle_x)
                            if shot['fov'] is not None and abs(shot['fov']-fov)>.0001:
                                raise ValueError(cam.name+': use a fixed lens per shot.')
                            shot['fov']=fov
                            transform(BASIS@obj.matrix_world,shot['motion'],cam.name,True)
                    for obj,clip,slots in active:
                        evaluated=obj.evaluated_get(deps)
                        if obj in rigs:
                            sample_skin(result[obj.name]['skin'],rigs[obj].evaluated_get(deps),clip)
                            clip['motion'].append([0,0,0,0,0,0,1,1,1,1])
                        else:transform(BASIS@evaluated.matrix_world@INV,clip['motion'],obj.name)
                        if slots:
                            sample=[]
                            for slot in slots:
                                material=obj.data.materials[slot]
                                if preset(material):
                                    sample.append(preset_sample(material,i/30))
                                    continue
                                node=mapping(evaluated.data.materials[slot])
                                loc,rot,scale=[sock.default_value for sock in list(node.inputs)[1:]]
                                if abs(rot.x)+abs(rot.y)>1e-6:raise ValueError('UV animation supports Z rotation only.')
                                sample.append([loc.x,loc.y,rot.z,scale.x,scale.y])
                            clip['uv'].append(sample)
    finally:
        for owner,act in saved.items():assign(owner,act)
        scene.frame_set(original[0],subframe=original[1])
    for o,owner,slots in targets:
        item=result[o.name]
        motion=item['clips'][0]['motion']
        if o not in rigs and not owner.gssar_actions and not slots and np.allclose(motion,motion[0],atol=1e-6,rtol=0):
            if o.gssar_moving_box:raise ValueError(o.name+': Moving collision needs changing transforms in the export range.')
            del result[o.name]
        else:item['motion']=motion
    return result,intro


class GSSAR_SceneryClip(bpy.types.PropertyGroup):
    action:bpy.props.PointerProperty(type=bpy.types.Action)


class GSSAR_OT_course_motion(bpy.types.Operator):
    bl_idname='gassar.course_motion'
    bl_label='Custom Track Animation'
    bl_options={'REGISTER','UNDO'}
    operation:bpy.props.StringProperty()
    index:bpy.props.IntProperty(default=0)

    @classmethod
    def description(cls,ctx,props):
        return {'CAMERA':'Create an intro camera at the current viewport position',
                'USE':'Include the selected Blender camera as an intro shot',
                'SHOTKEY':'Key the shot position and rotation at the current frame',
                'UNLINK':'Exclude this shot from export and keep its Blender camera',
                'VIEW':'Preview the shot in this viewport',
                'ADD':'Register the current motion as Auto or copy the active action into a new clip',
                'REMOVE':'Keep the action in Blender and remove the entry. The first remaining clip becomes Auto',
                'EDIT':'Activate this action for editing and playback',
                'UV':'Connect a Mapping node to the diffuse image for all scenery using this material',
                'UVKEY':'Key the texture offset, Z rotation and scale',
                'SNAP':'Frame this prop or its rig in the 3D viewport'}.get(props.operation,'Custom track animation')

    def invoke(self,ctx,event):
        if self.operation in ('REMOVE','UNLINK'):
            return ctx.window_manager.invoke_confirm(self,event,title='Remove this entry from the course?')
        return self.execute(ctx)

    def execute(self,ctx):
        from .intro import preview
        scene=ctx.scene
        obj=ctx.active_object
        op=self.operation
        try:
            if op=='PICK':
                target=scene.gssar_motion_target
                if not eligible(scene,target):raise ValueError('Choose a scenery object in Find first.')
                if target.name not in ctx.view_layer.objects or not target.visible_get() or target.hide_select:
                    raise ValueError('Unhide the object and enable selection first.')
                for selected in ctx.selected_objects:selected.select_set(False)
                target.select_set(True)
                ctx.view_layer.objects.active=target
                return {'FINISHED'}
            if op=='SNAP':
                from .clips import frame_rig
                error=frame_rig(ctx,obj)
                if error:raise ValueError(error)
                return {'FINISHED'}
            if op in ('CAMERA','USE','VIEW','UNLINK','SHOTKEY'):
                cams=shots(scene)
                if op=='CAMERA':
                    data=bpy.data.cameras.new('Intro')
                    data.clip_end=50000
                    data.sensor_fit='HORIZONTAL'
                    cam=bpy.data.objects.new('Intro Shot',data)
                    scene.collection.objects.link(cam)
                    cam.matrix_world=ctx.space_data.region_3d.view_matrix.inverted()
                elif op=='USE':
                    if not obj or obj.type!='CAMERA':raise ValueError('Select a camera.')
                    cam=obj
                else:cam=cams[self.index]
                if op in ('CAMERA','USE'):
                    cam['gssar_intro']=max([0]+[c['gssar_intro'] for c in cams])+1
                if op=='UNLINK':
                    del cam['gssar_intro']
                    return {'FINISHED'}
                if op=='SHOTKEY':
                    cam.keyframe_insert(data_path='location')
                    cam.keyframe_insert(data_path={'QUATERNION':'rotation_quaternion','AXIS_ANGLE':'rotation_axis_angle'}.get(cam.rotation_mode,'rotation_euler'))
                    return {'FINISHED'}
                for selected in ctx.selected_objects:selected.select_set(False)
                cam.select_set(True)
                ctx.view_layer.objects.active=cam
                preview(ctx,cam)
                return {'FINISHED'}
            if op in ('UV','UVKEY'):
                mat=obj.active_material
                if not mat:raise ValueError('Select a prop with a textured material.')
                node=mapping(mat,op=='UV')
                if not node:raise ValueError('Connect an image texture to the material base color.')
                mat.gssar_uv=True
                if op=='UVKEY':
                    for sock in list(node.inputs)[1:]:sock.keyframe_insert(data_path='default_value')
                return {'FINISHED'}
            entries=obj.gssar_actions
            ad=obj.animation_data_create()
            if ad.use_tweak_mode:raise ValueError('Exit NLA tweak mode first.')
            if op=='EDIT' and not entries[self.index].action:raise ValueError('Choose an action to edit first.')
            if op=='ADD':
                if not entries:
                    if not ad.action:
                        for path in ('location','scale',{'QUATERNION':'rotation_quaternion','AXIS_ANGLE':'rotation_axis_angle'}.get(obj.rotation_mode,'rotation_euler')):
                            obj.keyframe_insert(data_path=path)
                    if len(ad.action.slots)!=1:raise ValueError('Use an action with one slot.')
                    entry=entries.add()
                    entry.name='Auto'
                    entry.action=ad.action
                else:
                    act=ad.action or entries[0].action
                    name=next('Clip'+str(i) for i in range(1,len(entries)+2) if 'Clip'+str(i) not in entries)
                    entry=entries.add()
                    entry.name=name
                    entry.action=act.copy()
                    entry.action.name=obj.name+' '+name
                assign(obj,entry.action)
            elif op=='REMOVE':
                entry=entries[self.index]
                if entry.action:entry.action.use_fake_user=True
                entries.remove(self.index)
                if entries:entries[0].name='Auto'
                assign(obj,entries[0].action if entries else None)
            elif op=='EDIT':
                assign(obj,entries[self.index].action)
            scene.frame_set(scene.frame_current)
        except (ValueError,RuntimeError,IndexError) as error:
            self.report({'WARNING'},str(error))
            return {'CANCELLED'}
        return {'FINISHED'}


def draw(layout,ctx):
    ui=section(layout,'custom_motion','08  Animations',True)
    if not ui:return
    def button(row,op,text,i=0):
        act=row.operator('gassar.course_motion',text=text)
        act.operation=op
        act.index=i
    scene=ctx.scene
    obj=ctx.active_object
    from . import motion_keys
    motion_keys.manager(ui,scene)
    ui.prop(scene,'gssar_show_hitboxes',icon='CUBE')
    ui.label(text='Playback range',icon='TIME')
    row=ui.row(align=True)
    row.prop(scene,'frame_start',text='Start')
    row.prop(scene,'frame_end',text='End')
    box=ui.box()
    box.label(text='Track Intro',icon='CAMERA_DATA')
    button(box,'CAMERA','Add Shot from View')
    if obj and obj.type=='CAMERA' and not obj.get('gssar_intro'):button(box,'USE','Use Selected Camera')
    for i,cam in enumerate(shots(scene)):
        row=box.row(align=True)
        button(row,'VIEW',cam.name,i)
        button(row,'SHOTKEY','Key',i)
        button(row,'UNLINK','Remove',i)
    view=ctx.space_data
    if view and view.type=='VIEW_3D' and view.use_local_camera and view.camera and view.camera.get('gssar_intro'):
        box.prop(view,'lock_camera',text='Lock Shot to View')
    box=ui.box()
    box.label(text='Scenery Clips',icon='ACTION')
    row=box.row(align=True)
    row.prop(scene,'gssar_motion_target',text='Find')
    button(row,'PICK','Select')
    if not eligible(scene,obj):
        box.label(text='Choose a road, barrier, prop or rig.')
        box.label(text='Assign a visible role in 02 Surfaces.')
        texture_controls(ui,None,button)
        return
    box.label(text='Active object  '+obj.name)
    motion_keys.draw(box,obj)
    button(box,'SNAP','Snap to Object')
    if obj.type=='MESH':
        box.prop(obj,'gassar_motion')
        if obj.gassar_motion!='STATIC' and (not has_collision(obj) or obj.gssar_moving_box):
            box.prop(obj,'gssar_collision_mode',text='Collision')
            if obj.gssar_collision_mode=='SOLID_WALL':
                axis='XY'[wall_axis(obj)]
                box.prop(obj,'gssar_wall_thickness',text='Wall thickness (local '+axis+')')
                box.label(text='Rising gate 25% / Sliding door 100%',icon='INFO')
                box.label(text='Keep the closed box down to the road.')
            elif obj.gssar_collision_mode=='PLATFORM':
                box.label(text='Auto anchor for lifts and drawbridges.',icon='INFO')
                box.label(text='Sideways motion will not carry cars.',icon='ERROR')
            elif obj.gssar_collision_mode=='BUMPER':
                box.label(text='Bounces cars away. Works in Time Trial.',icon='INFO')
            elif obj.gssar_moving_box:
                box.label(text='Single Race hit hazard. Hidden in Time Trial.',icon='INFO')
            if obj.gssar_moving_box:
                for i,settings in enumerate((obj,*obj.gssar_extra_boxes)):
                    controls=box.box()
                    row=controls.row()
                    row.label(text=f'Hitbox {i+1}')
                    if i:row.operator('gassar.hitbox',text='Remove',icon='REMOVE').index=i-1
                    controls.prop(settings,'gssar_box_scale')
                    controls.prop(settings,'gssar_box_offset')
                box.operator('gassar.hitbox',text='Duplicate Last Hitbox',icon='ADD').index=-1
                box.label(text='Local axes. Scale 1 and offset 0 reset the box.')
        if has_collision(obj) and obj.gassar_motion!='STATIC':
            box.label(text='Visual motion only',icon='INFO')
            box.label(text='Route collision stays fixed.' if scene.gassar_route_collision else 'Collision stays at the Auto start pose.')
        if obj.gassar_motion=='STATIC':
            box.label(text='Select Auto or Bake to animate.')
            texture_controls(ui,obj,button)
            return
    box.prop(obj,'gssar_custom_range')
    if obj.gssar_custom_range:
        row=box.row(align=True)
        row.prop(obj,'gssar_start')
        row.prop(obj,'gssar_end')
        box.prop(obj,'gssar_speed')
    try:
        rig=obj.find_armature() if obj.type=='MESH' else None
        start,end,n=timing(scene,obj,rig)
        box.label(text=f'Export {start} to {end}  /  {(n-1)/30:.2f} seconds')
    except ValueError:box.label(text='Check start, end and speed.',icon='ERROR')
    if obj.type=='MESH' and any(m.type=='ARMATURE' for m in obj.modifiers):
        box.label(text='Select the armature to edit its clips.')
    else:button(box,'ADD','Add Clip' if obj.gssar_actions else 'Use Current Motion as Auto')
    for i,entry in enumerate(obj.gssar_actions):
        row=box.row(align=True)
        if i:row.prop(entry,'name',text='')
        else:row.label(text='Auto')
        button(row,'EDIT','Edit',i)
        button(row,'REMOVE','Remove',i)
        active=obj.animation_data and obj.animation_data.action==entry.action
        box.prop(entry,'action',text='Active' if active else 'Action')
    texture_controls(ui,obj,button)


def eligible(scene,obj):
    if not obj or obj.name not in scene.objects:return False
    if obj.type=='ARMATURE':return True
    if obj.type=='EMPTY':return bool(obj.children)
    return (obj.type=='MESH' and visual(obj)
            and not obj.get('gassar_path') and not obj.get('gassar_wall_proxy'))


def texture_controls(ui,obj,button):
    box=ui.box()
    box.label(text='Texture Motion',icon='TEXTURE')
    if not obj or obj.type!='MESH':
        box.label(text='Select a scenery mesh with a texture.')
        return
    if obj.gassar_motion=='STATIC':
        box.label(text='Static scenery exports a single frame.')
        return
    mat=obj.active_material
    if not mat:
        box.label(text='Assign a material with a diffuse image.')
        return
    if not mat.gssar_uv:button(box,'UV','Animate Texture')
    else:
        box.prop(mat,'gssar_uv',text='Export UV animation')
        try:node=mapping(mat)
        except ValueError:node=None
        if node:
            for sock in list(node.inputs)[1:]:box.prop(sock,'default_value',text=sock.name)
            button(box,'UVKEY','Key Texture Transform')
        else:box.label(text='Connect a Point Mapping node.',icon='ERROR')


class GSSAR_Hitbox(bpy.types.PropertyGroup):
    gssar_box_scale:bpy.props.FloatVectorProperty(name='Hitbox scale',default=(1,1,1),
        min=.001,soft_max=3,subtype='XYZ',options=set())
    gssar_box_offset:bpy.props.FloatVectorProperty(name='Hitbox offset',default=(0,0,0),
        subtype='TRANSLATION',options=set())


class GSSAR_OT_hitbox(bpy.types.Operator):
    bl_idname='gassar.hitbox'
    bl_label='Edit Hitboxes'
    bl_options={'UNDO'}
    index:bpy.props.IntProperty(default=-1)

    def execute(self,context):
        obj=context.active_object
        if not obj or obj.type!='MESH' or not obj.gssar_moving_box:return {'CANCELLED'}
        extras=obj.gssar_extra_boxes
        if self.index==-1:
            source=extras[-1] if extras else obj
            scale,offset=tuple(source.gssar_box_scale),tuple(source.gssar_box_offset)
            new=extras.add()
            new.gssar_box_scale=scale
            new.gssar_box_offset=offset
        elif 0<=self.index<len(extras):extras.remove(self.index)
        else:return {'CANCELLED'}
        return {'FINISHED'}


def register():
    from . import motion_keys
    motion_keys.register()
    bpy.utils.register_class(GSSAR_Hitbox)
    bpy.utils.register_class(GSSAR_OT_hitbox)
    bpy.types.Object.gssar_extra_boxes=bpy.props.CollectionProperty(type=GSSAR_Hitbox)
    bpy.utils.register_class(GSSAR_SceneryClip)
    bpy.utils.register_class(GSSAR_OT_course_motion)
    o=bpy.types.Object
    o.gssar_start=bpy.props.IntProperty(name='Start',default=1,min=0,max=1048574,options=set())
    o.gssar_end=bpy.props.IntProperty(name='End',default=250,min=1,max=1048574,options=set())
    o.gssar_speed=bpy.props.FloatProperty(name='Export speed',default=1,min=.01,max=100,options=set(),
        description='2 plays twice as fast in the exported track. Blender keyframes stay in place')
    o.gssar_custom_range=bpy.props.BoolProperty(name='Custom timing for this object',update=init_range,options=set(),
        description='Use this range for all exported clips on this object, independent of the scene timeline')
    bpy.types.Object.gssar_actions=bpy.props.CollectionProperty(type=GSSAR_SceneryClip)
    bpy.types.Scene.gssar_motion_target=bpy.props.PointerProperty(type=bpy.types.Object,poll=eligible)
    bpy.types.Material.gssar_uv=bpy.props.BoolProperty(default=False)


def unregister():
    from . import motion_keys
    motion_keys.unregister()
    del bpy.types.Object.gssar_extra_boxes
    bpy.utils.unregister_class(GSSAR_OT_hitbox)
    bpy.utils.unregister_class(GSSAR_Hitbox)
    o=bpy.types.Object
    del o.gssar_start,o.gssar_end,o.gssar_speed,o.gssar_custom_range
    del bpy.types.Scene.gssar_motion_target
    del bpy.types.Material.gssar_uv,bpy.types.Object.gssar_actions
    bpy.utils.unregister_class(GSSAR_OT_course_motion)
    bpy.utils.unregister_class(GSSAR_SceneryClip)


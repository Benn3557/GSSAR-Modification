"""Blender-only lighting and water for standalone projects."""
import bpy
import hashlib
import numpy as np

TAG='gassar_render_preview'


def sky(scene,night,brightness):
    custom=None
    if scene.gssar_sky_source!='AUTO':
        from .skybox import preview_image
        custom=preview_image(scene)
    world=scene.world
    if not world or not world.get(TAG):
        if world:scene['gassar_previous_world']=world
        world=bpy.data.worlds.new('Gassar preview sky')
        world[TAG]=True
        scene.world=world
    elif world.users>1:
        scene.world=world=world.copy()
    world.use_nodes=True
    nodes=world.node_tree.nodes
    nodes.clear()
    link=world.node_tree.links.new
    def node(kind,x,y):
        n=nodes.new('ShaderNode'+kind)
        n.location=(x,y)
        return n
    if custom:
        env=node('TexEnvironment',-200,0)
        env.image=custom
        bg=node('Background',100,0)
        link(env.outputs['Color'],bg.inputs['Color'])
        link(bg.outputs[0],node('OutputWorld',350,0).inputs['Surface'])
        return
    coord=node('TexCoord',-1000,0).outputs['Normal']
    split=node('SeparateXYZ',-800,150)
    link(coord,split.inputs[0])
    elevation=node('Math',-600,150)
    elevation.operation='MULTIPLY'
    elevation.inputs[1].default_value=-2
    link(split.outputs['Z'],elevation.inputs[0])
    gradient=node('ValToRGB',-400,180)
    link(elevation.outputs[0],gradient.inputs[0])
    low,high=gradient.color_ramp.elements
    low.color=(.12,.14,.29,1) if night else (.68,.86,1,1)
    high.color=(.015,.026,.10,1) if night else (.085,.30,.78,1)
    noise=node('TexNoise',-780,-120)
    noise.inputs['Scale'].default_value=6
    noise.inputs['Detail'].default_value=5
    link(coord,noise.inputs[0])
    clouds=node('ValToRGB',-400,-130)
    clouds.color_ramp.elements[0].position=.52
    clouds.color_ramp.elements[1].position=.68
    link(noise.outputs['Fac'],clouds.inputs[0])
    mix=node('MixRGB',-70,50)
    link(clouds.outputs[0],mix.inputs[0])
    link(gradient.outputs[0],mix.inputs[1])
    mix.inputs[2].default_value=(.14,.16,.28,1) if night else (1,1,.98,1)
    bg=node('Background',160,50)
    link(mix.outputs[0],bg.inputs['Color'])
    bg.inputs['Strength'].default_value=brightness
    link(bg.outputs[0],node('OutputWorld',400,50).inputs['Surface'])


def water_group(role):
    # Assign only on evaluated geometry. Removing the modifier restores every slot.
    for group in bpy.data.node_groups:
        if group.get(TAG)==role:return group
    name='Gassar preview '+role.lower()
    mat=bpy.data.materials.new(name)
    mat.use_nodes=True
    nodes=mat.node_tree.nodes
    link=mat.node_tree.links.new
    shader=nodes.get('Principled BSDF')
    shader.inputs['Base Color'].default_value=(.015,.22,.46,1) if role=='OCEAN' else (.02,.54,.67,1)
    shader.inputs['Roughness'].default_value=.18
    shader.inputs['IOR'].default_value=1.333
    position=nodes.new('ShaderNodeNewGeometry')
    position.location=(-900,0)
    ripple=nodes.new('ShaderNodeTexNoise')
    ripple.location=(-650,0)
    ripple.inputs['Scale'].default_value=.55
    link(position.outputs['Position'],ripple.inputs[0])
    bump=nodes.new('ShaderNodeBump')
    bump.location=(-380,0)
    bump.inputs['Strength'].default_value=.32
    bump.inputs['Distance'].default_value=.16
    link(ripple.outputs['Fac'],bump.inputs['Height'])
    link(bump.outputs[0],shader.inputs['Normal'])
    group=bpy.data.node_groups.new(name,'GeometryNodeTree')
    group[TAG]=role
    for io in ('INPUT','OUTPUT'):
        group.interface.new_socket(name='Geometry',in_out=io,socket_type='NodeSocketGeometry')
    src=group.nodes.new('NodeGroupInput')
    dst=group.nodes.new('NodeGroupOutput')
    src.location=(-250,0)
    dst.location=(250,0)
    put=group.nodes.new('GeometryNodeSetMaterial')
    put.inputs['Material'].default_value=mat
    group.links.new(src.outputs[0],put.inputs[0])
    group.links.new(put.outputs[0],dst.inputs[0])
    return group


def water(obj,enabled):
    if obj.type!='MESH' or not obj.is_editable:return
    role=obj.get('gassar_role')
    current=next((m for m in obj.modifiers if m.type=='NODES' and m.node_group and m.node_group.get(TAG)),None)
    if enabled and role in ('OCEAN','POOL'):
        mod=current or obj.modifiers.new('Gassar preview water','NODES')
        mod.node_group=water_group(role)
    elif current:obj.modifiers.remove(current)


def preview_duplicates(scene,enabled):
    """Hide only redundant scenery in this view layer. Preserve collision owners."""
    layer=bpy.context.view_layer
    if bpy.context.scene!=scene:return 0
    hidden='gassar_hidden_copies'
    for obj in list(layer.objects):
        if obj.get(hidden)==layer.name:
            obj.hide_set(False,view_layer=layer)
            del obj[hidden]
    if not enabled:return 0
    def fingerprint(obj):
        mesh=obj.data
        h=hashlib.sha256(np.asarray(obj.matrix_world,'f').tobytes())
        def field(items,key,dtype,width):
            buf=np.empty(len(items)*width,dtype)
            items.foreach_get(key,buf)
            h.update(buf)
        field(mesh.vertices,'co','f',3)
        field(mesh.loops,'vertex_index','i',1)
        field(mesh.polygons,'loop_start','i',1)
        field(mesh.polygons,'material_index','i',1)
        field(mesh.polygons,'use_smooth','?',1)
        for uv in mesh.uv_layers:field(uv.data,'uv','f',2)
        for attr in mesh.color_attributes:field(attr.data,'color','f',4)
        return (h.digest(),tuple(s.material for s in obj.material_slots))
    groups={}
    for obj in list(layer.objects):
        if obj.type!='MESH' or not obj.is_editable or obj.mode!='OBJECT' or not obj.visible_get():continue
        role=obj.get('gassar_role','VISUAL')
        if role in ('IGNORE','RESET','COLLISION','WALL_COLLISION','SHADOW_ONLY') or obj.get('gassar_path'):continue
        if obj.data.shape_keys or obj.animation_data or not obj.data.polygons:continue
        if any(m.type!='NODES' or not m.node_group or not m.node_group.get(TAG) for m in obj.modifiers):continue
        groups.setdefault(fingerprint(obj),[]).append(obj)
    count=0
    for group in groups.values():
        if len(group)<2:continue
        group.sort(key=lambda o:(o.get('gassar_role','VISUAL')=='VISUAL',not o.select_get()))
        for obj in group[1:]:
            if obj.get('gassar_role','VISUAL')!='VISUAL' or obj.select_get():continue
            obj.hide_set(True,view_layer=layer)
            obj[hidden]=layer.name
            count+=1
    return count


def sync(scene,remove=False):
    lights=[o for o in scene.objects if o.type=='LIGHT' and o.get(TAG)]
    sun=next((o for o in lights if o.get(TAG)!='fill'),None)
    fill=next((o for o in lights if o.get(TAG)=='fill'),None)
    for obj in scene.objects:water(obj,not remove)
    if remove:
        preview_duplicates(scene,False)
        for sun in lights:
            data=sun.data
            if len(sun.users_scene)==1:bpy.data.objects.remove(sun,do_unlink=True)
            elif sun.name in scene.collection.objects:scene.collection.objects.unlink(sun)
            if not data.users:bpy.data.lights.remove(data)
        if scene.world and scene.world.get(TAG):
            world=scene.world
            scene.world=scene.get('gassar_previous_world')
            if not world.users:bpy.data.worlds.remove(world)
        for key in (TAG,'gassar_previous_world'):
            if key in scene:del scene[key]
        return
    scene[TAG]=True
    night=scene.gassar_night
    exposure=2**(scene.gassar_exposure*.32+scene.gassar_preview_ev)
    sky_ev=scene.gassar_sky_ev if scene.gassar_cloud_sky and not scene.gassar_sea_sky else 0
    sky(scene,night,(1.6 if night else 1.15)*2**(sky_ev*.35)*exposure)
    if not sun:
        sun=bpy.data.objects.new('Gassar preview sun',bpy.data.lights.new('Gassar preview sun','SUN'))
        scene.collection.objects.link(sun)
        sun[TAG]=True
        sun.hide_select=True
    if sun.data.type!='SUN':sun.data.type='SUN'
    sun.rotation_euler=(.48,-.52,-.35)
    sun.data.angle=.12
    sun.data.color=(.56,.69,1) if night else (1,.945,.84)
    sun.data.energy=(6.0 if night else 4.0)*scene.gassar_daylight_strength*exposure
    sun.data.use_shadow=scene.gassar_preview_shadows and not any(k[0]==scene.session_uid for k in _stable_views)
    if not fill:
        fill=bpy.data.objects.new('Gassar preview fill',bpy.data.lights.new('Gassar preview fill','SUN'))
        scene.collection.objects.link(fill)
        fill[TAG]='fill'
        fill.hide_select=True
    if fill.data.type!='SUN':fill.data.type='SUN'
    fill.rotation_euler=(-.32,.42,0)
    fill.data.use_shadow=False
    fill.data.color=(.56,.72,1) if night else (.78,.89,1)
    fill.data.energy=(.8 if night else .62)*exposure
    return preview_duplicates(scene,scene.gassar_hide_copies)


_stable_views={}
_lighting_views={}
_preview_modes={}
_focus_clips={}


def focus_view(context):
    view=context.space_data
    if view.clip_end>50000 and view.clip_start<50000:
        _focus_clips.setdefault((context.scene.session_uid,view.as_pointer()),view.clip_end)
        view.clip_end=50000
    context.area.tag_redraw()


_navigation_views={}
_flat_views={}


def flat_view(view,enable,studio=False):
    key=view.as_pointer()
    s=view.shading
    fields=('light','color_type','show_shadows','show_cavity','show_specular_highlight','use_world_space_lighting')
    if enable:
        if key in _flat_views:return
        mode=s.type
        s.type='SOLID'
        _flat_views[key]=(mode,tuple(getattr(s,f) for f in fields))
        s.light='STUDIO' if studio else 'FLAT'
        if studio:s.use_world_space_lighting=True
        s.color_type='TEXTURE'
        s.show_shadows=False
        s.show_cavity=False
        s.show_specular_highlight=False
    elif key in _flat_views:
        mode,values=_flat_views.pop(key)
        s.type='SOLID'
        for field,value in zip(fields,values):setattr(s,field,value)
        s.type=mode


class GASSAR_OT_flat_view(bpy.types.Operator):
    bl_idname='gassar.flat_view'
    bl_label='Toggle Unlit Textures'
    bl_description='Show active image textures with fixed studio lighting or no lighting. Complex materials may look different'
    studio:bpy.props.BoolProperty(default=False,options={'SKIP_SAVE'})

    @classmethod
    def poll(cls,context):
        return context.area and context.area.type=='VIEW_3D'

    def execute(self,context):
        view=context.space_data
        flat_view(view,view.as_pointer() not in _flat_views,self.studio)
        return {'FINISHED'}


def stable_view(scene,view,enable,views=_stable_views):
    key=(scene.session_uid,view.as_pointer())
    shading=view.shading
    if enable:
        views.setdefault(key,(view.clip_start,shading.type,shading.use_scene_world,
                                      shading.use_scene_lights,shading.show_shadows))
        # Increase depth precision on large courses without changing the camera.
        if view.clip_end>10:view.clip_start=max(view.clip_start,.25)
        shading.type='MATERIAL'
        shading.use_scene_world=True
        shading.use_scene_lights=True
        shading.show_shadows=False
    elif key in views:
        clip,mode,world,lights,shadows=views.pop(key)
        view.clip_start=clip
        shading.use_scene_world=world
        shading.use_scene_lights=lights
        shading.show_shadows=shadows
        shading.type=mode


class GASSAR_OT_navigation_view(bpy.types.Operator):
    bl_idname='gassar.navigation_view'
    bl_label='Stable View (Keep Lights)'
    bl_description='Switch to Material Preview without rebuilding the world, changing lights or disabling sun shadows. Click again to restore the viewport'

    @classmethod
    def poll(cls,context):
        return context.area and context.area.type=='VIEW_3D'

    def execute(self,context):
        view=context.space_data
        flat_view(view,False)
        key=(context.scene.session_uid,view.as_pointer())
        stable_view(context.scene,view,key not in _navigation_views,_navigation_views)
        return {'FINISHED'}


class GASSAR_OT_preview_light(bpy.types.Operator):
    bl_idname='gassar.preview_light'
    bl_label='Sync render preview'
    bl_description='Preview export settings with a Blender sky, sun and water. Existing lights stay active'
    bl_options={'REGISTER','UNDO'}
    custom_sky:bpy.props.BoolProperty(default=False,options={"SKIP_SAVE"})
    remove:bpy.props.BoolProperty(default=False,options={'SKIP_SAVE'})
    stable:bpy.props.BoolProperty(default=False,options={'SKIP_SAVE'},description='Use Material Preview with improved depth precision and no Gassar sun shadows')

    def execute(self,context):
        if context.area and context.area.type=='VIEW_3D':
            flat_view(context.space_data,False)
            stable_view(context.scene,context.space_data,False,_navigation_views)
        if not self.stable or self.remove:
            for screen in bpy.data.screens:
                for area in screen.areas:
                    if area.type!='VIEW_3D':continue
                    view=area.spaces.active
                    stable_view(context.scene,view,False,_navigation_views)
                    stable_view(context.scene,view,False)
                    key=(context.scene.session_uid,view.as_pointer())
                    if self.remove and key in _lighting_views:
                        s=view.shading
                        far=_focus_clips.pop(key,None)
                        if far and view.clip_end==50000:view.clip_end=far
                        mode=_preview_modes.pop(key,None)
                        if mode and s.type=='MATERIAL':s.type=mode
                        (s.use_scene_world_render,s.use_scene_lights_render,
                         s.use_scene_world,s.use_scene_lights,s.studiolight_background_alpha,
                         s.studiolight_background_blur)=_lighting_views.pop(key)
        try:count=sync(context.scene,self.remove)
        except ValueError as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        if self.custom_sky:
            from . import weather_view
            weather_view.stop(context.scene,context)
        if self.stable and not self.remove:
            for obj in context.scene.objects:
                if obj.type=='LIGHT' and obj.get(TAG):obj.data.use_shadow=False
            if context.area and context.area.type=='VIEW_3D':
                stable_view(context.scene,context.space_data,True)
        if count:self.report({'INFO'},f'Hidden duplicate scenery in this view layer: {count}')
        if not self.remove and not self.stable and context.area and context.area.type=='VIEW_3D':
            view=context.space_data
            s=view.shading
            _lighting_views.setdefault((context.scene.session_uid,view.as_pointer()),
                                       (s.use_scene_world_render,s.use_scene_lights_render,
                                        s.use_scene_world,s.use_scene_lights,
                                        s.studiolight_background_alpha,s.studiolight_background_blur))
            if s.type in {'SOLID','WIREFRAME'} or (self.custom_sky and s.type!='MATERIAL'):
                _preview_modes.setdefault((context.scene.session_uid,view.as_pointer()),s.type)
                s.type='MATERIAL'
            s.use_scene_world=True
            s.use_scene_lights=True
            view.shading.use_scene_world_render=True
            view.shading.use_scene_lights_render=True
            if context.scene.gssar_sky_source!='AUTO':
                s.studiolight_background_alpha=1
                s.studiolight_background_blur=0
            context.area.tag_redraw()
            if self.custom_sky:self.report({'INFO'},'Custom sky visible in Material Preview. Weather preview off')
        return {'FINISHED'}

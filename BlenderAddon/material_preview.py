"""Temporary shader inputs for the selected course material."""
import bpy
from . import scenery, material_motion as mm
from .material_effects import layers

_active = None
_TAG = '_gssar_preview164'


def problem(obj, mat):
    if 'MAPS' in layers(mat):
        if not obj.data.uv_layers:
            return 'Add a UV map for surface maps.'
        if not mat.gssar_normal_map:
            return 'Choose a tangent-space normal map.'
        for image in (mat.gssar_normal_map, mat.gssar_specular_map):
            if image and not image.colorspace_settings.is_data:
                return 'Set ' + image.name + ' to Non-Color.'
    if not scenery.preset(mat):
        return ''
    if obj.gassar_motion == 'STATIC':
        return 'Set Visual animation to Auto for texture motion.'
    if not obj.data.uv_layers:
        return 'Add a UV map for texture motion.'
    from .CourseTexture import surface_color
    try:
        image, _ = surface_color(mat)
    except ValueError as exc:
        return str(exc)
    if mm.animated(mat) and mat.gssar_uv:
        return 'Disable manual UV animation for animated glow.'
    if mm.animated(mat) and 'MAPS' in layers(mat):
        return 'Disable Normal for animated glow.'
    if mm.uv_mode(mat)=='NONE':
        return ''
    if not image:
        return 'Connect a base image for texture motion.'
    if mm.uv_mode(mat)=='FRAMES':
        cols,rows=mm.grid(mat)
        if rows>mat.gssar_frame_count or image.size[0]%cols or image.size[1]%rows:
            return 'Image must divide evenly into the frame grid.'
    return ''


def controls(layout, obj, mat):
    if _active:
        layout.operator('gassar.material_preview', text='Stop Material Preview', icon='CANCEL')
        layout.label(text='Previewing ' + _active[1].name)
        if 'Unpack' in _active[-1]:
            layout.label(text='DXT5nm active (Alpha + Green)')
    if not obj or obj.type != 'MESH' or not mat:
        return
    warning = problem(obj, mat)
    if warning:
        layout.label(text=warning, icon='ERROR')
    elif not _active and (scenery.preset(mat) or layers(mat) & {'METAL','GLOW','MAPS'}):
        layout.operator('gassar.material_preview', text='Preview Material', icon='SHADING_TEXTURE')
    if scenery.preset(mat):
        layout.label(text='Play or scrub the timeline in Material Preview.')


def clear(tree):
    for node in list(tree.nodes):
        if node.get(_TAG):
            tree.nodes.remove(node)


def stop(*args):
    global _active
    if _active:
        state, _active = _active, None
        try:
            clear(state[1].node_tree)
        except (ReferenceError, AttributeError):
            pass
    if bpy.app.timers.is_registered(tick):
        bpy.app.timers.unregister(tick)


def after_undo(*args):
    # Undo can bring temporary nodes back after the session ended.
    for mat in bpy.data.materials:
        if mat.is_editable and mat.node_tree:
            clear(mat.node_tree)


def assign(socket, value):
    current = socket.default_value
    if isinstance(value, tuple):
        if all(abs(a-b)<1e-6 for a,b in zip(current,value)):
            return
    elif abs(current-value)<1e-6:
        return
    socket.default_value = value


def signature(mat):
    return (layers(mat), mm.uv_mode(mat)!='NONE', bool(mat.gssar_specular_map),
            mat.gssar_normal_channels,mat.gssar_normal_map)


def update():
    obj, mat, scene, kind, nodes = _active
    if obj.active_material != mat:
        raise ValueError('Material changed')
    if kind != signature(mat):
        clear(mat.node_tree)
        setup(obj,mat,scene)
        return
    active, motion, mask = kind[:3]
    t=0.
    if motion or mm.animated(mat):
        a,b,count = scenery.timing(scene,obj,obj.find_armature())
        i = round((scene.frame_current_final-a)*(count-1)/(b-a))
        t=max(0,min(i,count-1))/30
    if motion:
        sample = scenery.preset_sample(mat,t)
        mapping = nodes['Mapping']
        assign(mapping.inputs['Location'], (*sample[:2],0))
        cols,rows=mm.grid(mat) if mm.uv_mode(mat)=='FRAMES' else (1,1)
        assign(mapping.inputs['Rotation'], (0,0,sample[2]))
        assign(mapping.inputs['Scale'], (sample[3]/cols,sample[4]/rows,1))
    if 'MAPS' in active:
        if problem(obj,mat):
            raise ValueError('Check surface maps')
        if nodes['Normal Image'].image != mat.gssar_normal_map:
            nodes['Normal Image'].image = mat.gssar_normal_map
        flip = mat.gssar_flip_green
        assign(nodes['Green'].inputs[1], (1,-1 if flip else 1,1))
        assign(nodes['Green'].inputs[2], (0,1 if flip else 0,0))
        if 'Mask' in nodes:
            if nodes['Mask'].image != mat.gssar_specular_map:
                nodes['Mask'].image = mat.gssar_specular_map
            assign(nodes['Roughness'].outputs[0], (2/(mat.gssar_shininess+2))**.25)
    if 'GLOW' in active:
        mix = nodes['Tint']
        rgb,power=mm.glow_sample(mat,t)
        assign(mix.inputs[2], (*rgb,1))
        assign(nodes['Emission Strength'].outputs[0], power)
    if 'METAL' in active:
        assign(nodes['Specular Tint'].outputs[0], (*mat.gssar_specular_color,1))
        if 'Mask' not in nodes:
            assign(nodes['Specular IOR Level'].outputs[0], 1)
        assign(nodes['Roughness'].outputs[0], (2/(mat.gssar_shininess+2))**.25)


def tick():
    if not _active:
        return None
    try:
        update()
    except (ReferenceError, AttributeError, ValueError, KeyError, RuntimeError):
        stop()
        return None
    return .033


def setup(obj, mat, scene):
    global _active
    error = problem(obj,mat)
    if error:
        raise ValueError(error)
    tree = mat.node_tree
    if not tree or not mat.is_editable:
        raise ValueError('Use a local node material.')
    output = tree.get_output_node('ALL')
    links = output.inputs['Surface'].links if output else []
    shader = links[0].from_node if links else None
    if not shader or shader.type != 'BSDF_PRINCIPLED':
        raise ValueError('Preview needs a Principled BSDF connected to Surface.')
    base = shader.inputs['Base Color']
    nodes = {}
    kind = signature(mat)
    active, motion, mask = kind[:3]
    _active = obj,mat,scene,kind,nodes

    def add(key, node_type, target):
        if target.is_linked:
            raise ValueError(target.name + ' already connected. Preview skipped.')
        node = tree.nodes.new('ShaderNode'+node_type)
        nodes[key] = node
        node[_TAG] = True
        node.label = 'GSSAR Preview'
        node.select = False
        node.location = (target.node.location.x-340,target.node.location.y-300*len(nodes))
        tree.links.new(node.outputs[0],target)
        return node

    if motion:
        tex = base.links[0].from_node if base.links else None
        if not tex or tex.type != 'TEX_IMAGE':
            raise ValueError('Connect Image Texture directly to Base Color.')
        mapping = add('Mapping','Mapping',tex.inputs['Vector'])
        add('UV','UVMap',mapping.inputs['Vector'])
    if 'GLOW' in active:
        mix = add('Tint','MixRGB',shader.inputs['Emission Color'])
        mix.blend_type = 'MULTIPLY'
        mix.inputs[0].default_value = 1
        if base.links:
            tree.links.new(base.links[0].from_socket,mix.inputs[1])
        else:
            mix.inputs[1].default_value = base.default_value
        add('Emission Strength','Value',shader.inputs['Emission Strength'])
    if 'MAPS' in active:
        normal = add('Normal','NormalMap',shader.inputs['Normal'])
        green = add('Green','VectorMath',normal.inputs['Color'])
        green.operation = 'MULTIPLY_ADD'
        from .SurfaceMaps import packed_normal
        if packed_normal(mat):
            # Native PC normal DDS files already carry X in alpha.
            xyz = add('Unpack','CombineXYZ',green.inputs[0])
            split = add('Channels','SeparateXYZ',xyz.inputs['Y'])
            image = add('Normal Image','TexImage',split.inputs[0])
            tree.links.new(image.outputs['Alpha'],xyz.inputs['X'])
            tree.links.new(split.outputs['Y'],xyz.inputs['Y'])
            tree.links.new(split.outputs['Z'],xyz.inputs['Z'])
        else:
            add('Normal Image','TexImage',green.inputs[0])
        if mat.gssar_specular_map:
            add('Mask','TexImage',shader.inputs['Specular IOR Level'])
            add('Roughness','Value',shader.inputs['Roughness'])
        if motion:
            for name in ('Normal Image','Mask'):
                if name in nodes:
                    tree.links.new(mapping.outputs[0],nodes[name].inputs['Vector'])
    if 'METAL' in active:
        add('Specular Tint','RGB',shader.inputs['Specular Tint'])
        if 'Mask' not in nodes:
            add('Specular IOR Level','Value',shader.inputs['Specular IOR Level'])
            add('Roughness','Value',shader.inputs['Roughness'])
    if not nodes:
        raise ValueError('Choose a material layer or texture preset.')
    update()


class Preview(bpy.types.Operator):
    bl_idname = 'gassar.material_preview'
    bl_label = 'Toggle Material Preview'
    bl_description = 'Temporary approximation in Material Preview shading. Stops on save, undo or course export'

    def execute(self, context):
        if _active:
            stop()
            return {'FINISHED'}
        try:
            obj = context.active_object
            setup(obj,obj.active_material,context.scene)
            bpy.app.timers.register(tick)
            for area in context.screen.areas:
                if area.type == 'VIEW_3D' and area.spaces.active.shading.type in {'SOLID','WIREFRAME'}:
                    area.spaces.active.shading.type = 'MATERIAL'
        except Exception as exc:
            stop()
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def handlers():
    h = bpy.app.handlers
    return [(h.save_pre,stop),(h.load_pre,stop),(h.render_pre,stop),
            (h.undo_pre,stop),(h.redo_pre,stop),(h.undo_post,after_undo),(h.redo_post,after_undo)]


def register():
    bpy.utils.register_class(Preview)
    for group,fn in handlers():
        group.append(bpy.app.handlers.persistent(fn))


def unregister():
    stop()
    for group,fn in handlers():
        group.remove(fn)
    bpy.utils.unregister_class(Preview)


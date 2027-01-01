"""Native PC surface settings for custom courses."""
import bpy
from . import material_motion
from bpy.props import EnumProperty, FloatProperty, FloatVectorProperty


class GSSAR_MATERIAL_PT_effects(bpy.types.Panel):
    bl_label = "GSSAR Material Effects"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'material'

    @classmethod
    def poll(cls, context):
        return context.material is not None

    def draw(self, context):
        m = context.material
        layout = self.layout
        draw_effects(layout, context, m)


def layers(m):
    if m.gssar_effect != 'COMBINE':
        return {m.gssar_effect} - {'NONE'}
    return {key for key in ('MAPS','METAL','GLOW') if getattr(m,'gssar_use_'+key.lower())}


def draw_effects(layout, context, m):
    layout.use_property_split = True
    layout.prop(m, 'gssar_effect')
    combined = m.gssar_effect == 'COMBINE'
    active = layers(m)
    if combined:
        row = layout.row(align=True)
        for key in ('maps','metal','glow'):
            row.prop(m, 'gssar_use_'+key, toggle=True)
        if {'GLOW','MAPS'} <= active:
            layout.label(text='Glow tint baked into base colour', icon='INFO')
            layout.label(text='Surface still responds to light.')
        if active and (m.gssar_texture_motion != 'NONE' or {'GLOW','METAL'} <= active):
            layout.label(text='Experimental PC export. Test in game.', icon='INFO')
    if 'GLOW' in active:
        layout.prop(m, 'gssar_glow_color')
        layout.prop(m, 'gssar_glow_strength', slider=True)
        material_motion.draw_glow(layout,m)
    if 'METAL' in active:
        layout.prop(m, 'gssar_specular_color')
        layout.prop(m, 'gssar_shininess')
    if 'MAPS' in active:
        layout.label(text="Normal map (Non-Color)")
        layout.template_ID(m, 'gssar_normal_map', open="image.open")
        layout.prop(m, 'gssar_normal_channels')
        layout.prop(m, 'gssar_flip_green')
        layout.label(text="Optional specular map (Non-Color)")
        layout.template_ID(m, 'gssar_specular_map', open="image.open")
        if m.gssar_specular_map and 'METAL' not in active:
            layout.prop(m, 'gssar_shininess')
        for image in (m.gssar_normal_map, m.gssar_specular_map):
            if image and not image.colorspace_settings.is_data:
                layout.prop(image.colorspace_settings, 'name', text=image.name)
    if m.gssar_effect == 'GLASS':
        layout.prop(m, 'gssar_reflection_strength', slider=True)
        layout.label(text="Static glass • sky and horizon cubemap")
    elif active:
        layout.label(text="Custom course export • opaque surfaces")
        layout.label(text="Base colour or texture affects the result.")


    if combined or m.gssar_effect == 'NONE':
        material_motion.draw_motion(layout,m)

    from . import material_preview
    material_preview.controls(layout, context.active_object, m)


def register():
    from . import material_preview
    material_preview.register()
    material_motion.register()
    m = bpy.types.Material
    m.gssar_effect = EnumProperty(name="Effect", items=[
        ('NONE', "Standard", "Use the usual course material"),
        ('GLOW', "Glow", "Self-lit windows and signs. Does not light nearby objects"),
        ('METAL', "Metal", "Specular highlights on metal surfaces"),
        ('MAPS', "Normal + Specular", "Tangent-space detail with optional gloss mask"),
        ('GLASS', "Reflective Glass", "Static pane with a fixed sky and horizon reflection"),
        ('COMBINE', "Combine", "Choose individual layers and preview them together")])
    m.gssar_use_maps = bpy.props.BoolProperty(name="Normal")
    m.gssar_use_metal = bpy.props.BoolProperty(name="Metal")
    m.gssar_use_glow = bpy.props.BoolProperty(name="Glow")
    m.gssar_reflection_strength = FloatProperty(name="Reflection Strength", subtype='PERCENTAGE',
        min=0, max=100, default=100, description="Brightness of the built-in reflection cubemap")
    m.gssar_texture_motion = EnumProperty(name="Texture Motion", items=[
        ('NONE', "No Preset", "Keep existing Mapping node animation settings"),
        ('SCROLL', "Scroll", "Move a repeating texture"),
        ('FRAMES', "Frames", "Play a strip or grid from the top left"),
        ('ROTATE',"Rotate","Rotate around a UV pivot with optional scroll"),
        ('SWAY',"Oscillate","Slide back and forth along one axis"),
        ('ZOOM',"Zoom","Animate magnification around a UV pivot")])
    m.gssar_direction = EnumProperty(name="Direction", items=[
        ('RIGHT',"Right","Positive U"),('LEFT',"Left","Negative U"),
        ('UP',"Up","Positive V"),('DOWN',"Down","Negative V")])
    m.gssar_scroll_speed = FloatProperty(name="Tiles per Second", min=0, max=30, default=.5)
    m.gssar_frame_count = bpy.props.IntProperty(name="Frame Count", min=2, max=256, default=4)
    m.gssar_frame_rate = FloatProperty(name="Frames per Second", min=.1, max=30, default=2)
    m.gssar_normal_map = bpy.props.PointerProperty(type=bpy.types.Image, name="Normal Map")
    m.gssar_specular_map = bpy.props.PointerProperty(type=bpy.types.Image, name="Specular Map")
    m.gssar_normal_channels = EnumProperty(name='Normal Channels', items=[
        ('AUTO','Auto','Detect packed DDS normal maps by channel values'),
        ('RGB','RGB','Tangent X in red and Y in green'),
        ('AG','DXT5nm (Alpha + Green)','Tangent X in alpha and Y in green')])
    m.gssar_flip_green = bpy.props.BoolProperty(name="Flip Green")
    m.gssar_glow_color = FloatVectorProperty(name="Glow Colour", subtype='COLOR',
        min=0, max=1, default=(1, .85, .45))
    m.gssar_glow_strength = FloatProperty(name="Intensity", subtype='PERCENTAGE',
        min=0, max=100, default=40)
    m.gssar_specular_color = FloatVectorProperty(name="Specular Colour", subtype='COLOR',
        min=0, max=1, default=(.85, .9, 1))
    m.gssar_shininess = FloatProperty(name="Shininess", min=1, max=128, default=18)
    bpy.utils.register_class(GSSAR_MATERIAL_PT_effects)


def unregister():
    from . import material_preview
    material_preview.unregister()
    material_motion.unregister()
    bpy.utils.unregister_class(GSSAR_MATERIAL_PT_effects)
    for prop in ('normal_channels','use_maps','use_metal','use_glow','texture_motion','direction','scroll_speed','frame_count','frame_rate','reflection_strength','normal_map', 'specular_map', 'flip_green', 'effect', 'glow_color', 'glow_strength', 'specular_color', 'shininess'):
        delattr(bpy.types.Material, 'gssar_' + prop)

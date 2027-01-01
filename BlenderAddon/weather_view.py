"""Temporary Blender compositor for standalone course previews."""
import bpy

TAG='gssar_weather_preview'

def active(scene):
    tree=scene.compositing_node_group
    return bool(tree and tree.get(TAG))

def update(prop,context):
    scene=prop.id_data
    if not active(scene):return
    w=scene.gssar_weather
    nodes=scene.compositing_node_group.nodes
    if 'Snow mix' not in nodes:return
    from .NativeCourse import atmosphere_mix
    zones=[]
    for z in w.zones:
        length=z.end-z.start
        keys=[key for key in ('fog','bloom','exposure','snow') if getattr(w,key)=='ZONE' and getattr(z,key)]
        zones.append((z.start,length if length>=0 else length+100,z.fade,keys,z.preset))
    mix=atmosphere_mix(w.progress,zones)
    def blend(effect,k):
        f,index=mix[effect]
        return getattr(w.base,k)*(1-f)+getattr((w.base,w.zone,w.zone2,w.zone3)[index],k)*f
    fog=nodes['Distance'].inputs
    fog[1].default_value=blend('fog','start')
    fog[2].default_value=max(fog[1].default_value+.01,blend('fog','end'))
    fog[3].default_value=blend('fog','near')
    fog[4].default_value=blend('fog','far')
    nodes['Fog mix'].inputs[7].default_value=(*blend('fog','colour'),1.)
    nodes['Fog mix'].mute=w.fog=='OFF'
    for title,key in [('Dim','dim'),('Bright','bright')]:
        node=nodes[title]
        node.inputs['Threshold'].default_value=blend('bloom',key)
        node.inputs['Strength'].default_value=blend('bloom',key+'_gain')
        node.mute=w.bloom=='OFF'
    nodes['Colour'].inputs['Saturation'].default_value=blend('exposure','saturation')
    nodes['Tone'].inputs['Brightness'].default_value=100*blend('exposure','brightness')
    nodes['Tone'].inputs['Contrast'].default_value=100*(blend('exposure','contrast')-1)
    for name in ('Colour','Tone'):nodes[name].mute=w.exposure=='OFF'
    snow=blend('snow','snowfall') if w.snow!='OFF' else 0
    nodes['Flakes'].inputs['Scale'].default_value=13*max(.001,snow)**.5
    nodes['Soft edges'].inputs[1].default_value=.038*max(.001,snow)**.5
    nodes['Soft edges'].inputs[2].default_value=.008*max(.001,snow)**.5
    nodes['Snow mix'].mute=snow<=0
    scene.compositing_node_group.update_tag()

def build(scene,layer):
    tree=bpy.data.node_groups.new('GSSAR weather preview','CompositorNodeTree')
    tree[TAG]=True
    if scene.compositing_node_group:tree['previous']=scene.compositing_node_group
    tree['layer']=layer.name
    tree['depth']=layer.use_pass_z
    scene.compositing_node_group=tree
    layer.use_pass_z=True
    tree.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
    def node(kind,name,x,y=0):
        n=tree.nodes.new(kind)
        n.name=name
        n.location=x,y
        return n
    link=tree.links.new
    render=node('CompositorNodeRLayers','Source',-1200)
    render.layer=layer.name
    fog=node('ShaderNodeMapRange','Distance',-960,-300)
    fog.clamp=True
    link(render.outputs['Depth'],fog.inputs[0])
    def mix(name,x,image,fac):
        n=node('ShaderNodeMix',name,x)
        n.data_type='RGBA'
        link(fac,n.inputs[0])
        link(image,n.inputs[6])
        n.inputs[7].default_value=(1,1,1,1)
        return n.outputs[2]
    image=mix('Fog mix',-720,render.outputs['Image'],fog.outputs[0])
    for i,name in enumerate(('Dim','Bright')):
        glow=node('CompositorNodeGlare',name,-500+i*220)
        glow.inputs['Type'].default_value='Fog Glow'
        link(image,glow.inputs['Image'])
        image=glow.outputs['Image']
    for kind,name,x in [('HueSat','Colour',0),('BrightContrast','Tone',220)]:
        n=node('CompositorNode'+kind,name,x)
        link(image,n.inputs['Image'])
        image=n.outputs[0]
    uv=node('CompositorNodeImageCoordinates','UV',-210,-600)
    link(render.outputs['Image'],uv.inputs['Image'])
    dots=node('ShaderNodeTexVoronoi','Flakes',20,-600)
    dots.voronoi_dimensions='2D'
    link(uv.outputs['Uniform'],dots.inputs[0])
    mask=node('ShaderNodeMapRange','Soft edges',260,-600)
    mask.clamp=True
    mask.inputs[1].default_value=.038
    mask.inputs[2].default_value=.008
    link(dots.outputs['Distance'],mask.inputs[0])
    image=mix('Snow mix',520,image,mask.outputs[0])
    link(image,node('NodeGroupOutput','Result',760).inputs[0])
    update(scene.gssar_weather,None)

@bpy.app.handlers.persistent
def before_save(*_):
    for scene in bpy.data.scenes:
        if scene.is_editable and active(scene):
            stop(scene)

def stop(scene,context=None):
    if not active(scene):return
    tree=scene.compositing_node_group
    # Blender tracks layer renames on the render node.
    source=tree.nodes.get('Source')
    layer=scene.view_layers.get(source.layer if source and source.type=='R_LAYERS' else tree['layer'])
    if layer:layer.use_pass_z=bool(tree['depth'])
    scene.compositing_node_group=tree.get('previous')
    # A saved space pointer becomes invalid after reopening the file.
    areas=[a for screen in bpy.data.screens for a in screen.areas if a.type=='VIEW_3D']
    area=next((a for a in areas if str(a.spaces.active.as_pointer())==tree.get('view')),None)
    if area is None and context and context.area and context.area.type=='VIEW_3D':
        area=context.area
    if area and 'mode' in tree:
        shading=area.spaces.active.shading
        shading.type=tree['mode']
        shading.use_compositor=tree['compositor'] if scene.compositing_node_group or any(
            e.node_group for e in getattr(scene,'compositor_effects',())) else 'DISABLED'
    for a in areas:a.tag_redraw()
    if not tree.users:bpy.data.node_groups.remove(tree)

class GSSAR_OT_weather_preview(bpy.types.Operator):
    bl_idname='gassar.weather_preview'
    bl_label='Weather Preview'
    bl_description='Temporarily use the scene compositor. Saving stops the preview. Stop it manually before rendering'
    def execute(self,context):
        scene=context.scene
        if active(scene):
            stop(scene,context)
            return {'FINISHED'}
        try:
            build(scene,context.view_layer)
            if context.area and context.area.type=='VIEW_3D':
                view=context.space_data
                tree=scene.compositing_node_group
                tree['view']=str(view.as_pointer())
                tree['mode']=view.shading.type
                tree['compositor']=view.shading.use_compositor
                if view.shading.type!='RENDERED':view.shading.type='MATERIAL'
                view.shading.use_compositor='ALWAYS'
        except Exception as exc:
            stop(scene,context)
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


"""Custom sky sources. Pixel rows are bottom-up until DDS encoding."""
import bpy
import numpy as np
from bpy.props import BoolProperty,FloatProperty,EnumProperty,PointerProperty

FACES=('Front +Y','Right +X','Back -Y','Left -X','Top +Z','Bottom -Z')
FIELDS=['gssar_panorama']+['gssar_face_'+str(i) for i in range(6)]


class GSSAR_OT_measure_reflections(bpy.types.Operator):
    bl_idname='gassar.measure_reflections'
    bl_label='Measure reflections'
    bl_description='Build the reflection pass in memory and count triangles, draws and uncompressed CPU and GPU data. Requires an exportable course'

    def execute(self,context):
        import struct
        from . import TrackBuilder,NativeCourse
        scene=context.scene
        scene.gssar_reflection_stats=''
        try:
            course,_=TrackBuilder.collect_course(context)
            cpu,gpu=NativeCourse.reflection_forest(course)
            def u(i):return struct.unpack_from('<I',cpu,i)[0]
            tree=u(u(4))
            mesh=u(u(u(tree+12))+20)
            draws=u(mesh+16)
            triangles=sum(u(u(u(mesh+20)+4*i)+140)//3 for i in range(draws))
            scene.gssar_reflection_stats=(f'{triangles:,} triangles, {draws:,} draws|'
                f'{(len(cpu)+len(gpu))/1048576:.2f} MiB including textures')
        except (ValueError,RuntimeError,OSError) as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


def clear_measurement(scene,context):
    scene.gssar_reflection_stats=''


def register():
    bpy.utils.register_class(GSSAR_OT_measure_reflections)
    s=bpy.types.Scene
    s.gssar_reflection_stats=bpy.props.StringProperty(options={'SKIP_SAVE'})
    # Older files do not store a mode. Preserve their per-object opt-ins.
    s.gssar_reflection_mode=EnumProperty(name='Coverage',items=[
        ('SKY','Sky Only','Reflect just the sky'),
        ('SELECTED','Selected Objects','Reflect the sky and meshes marked Include in reflections'),
        ('FULL','Full Track','Reflect the sky and static opaque course geometry including roads and barriers')],
        default='SELECTED',update=clear_measurement)
    s.gssar_reflection_radius=FloatProperty(name='Reflection dome radius',default=3800,min=1,max=100000,
        description='Game units. Affects generated and image skies in reflections only. Keep the entire route inside the dome')
    s.gssar_sky_source=EnumProperty(name='Sky source',items=[
        ('AUTO','Existing sky','Use the scene sky settings or a tagged sky mesh'),
        ('PANO','Panorama','Use one equirectangular image'),
        ('CUBE','Six faces','Six square images in Blender world directions')])
    for key in FIELDS:setattr(s,key,PointerProperty(type=bpy.types.Image))
    s.gssar_sky_turn=FloatProperty(name='Rotation',subtype='ANGLE',min=-6.28318531,max=6.28318531)
    s.gssar_custom_ev=FloatProperty(name='Sky exposure (EV)',min=-12,max=4)
    s.gssar_sky_flip_export=BoolProperty(name='Flip vertically in game',default=False,
        description='Reverse custom sky rows only on export if the game shows the sky upside down')
    s.gssar_reflection_ev=FloatProperty(name='Reflection brightness (EV)',min=-5,max=3,
        description='Adjust the reflection pass independently of the visible sky')
    bpy.types.Object.gssar_reflect=BoolProperty(name='Include in reflections',default=False,
        description='Include this static opaque mesh in the experimental reflection pass')


def unregister():
    bpy.utils.unregister_class(GSSAR_OT_measure_reflections)
    del bpy.types.Scene.gssar_sky_flip_export
    for key in FIELDS+['gssar_reflection_stats','gssar_reflection_mode','gssar_reflection_radius','gssar_sky_source','gssar_sky_turn','gssar_custom_ev','gssar_reflection_ev']:
        delattr(bpy.types.Scene,key)
    del bpy.types.Object.gssar_reflect


def draw(box,s,obj):
    box.prop(s,'gssar_sky_source')
    if s.gssar_sky_source!='AUTO':
        panel=box.box()
        if s.gssar_sky_source=='PANO':
            panel.label(text='2:1 equirectangular image')
            panel.template_ID(s,FIELDS[0],open='image.open')
        else:
            for label,key in zip(FACES,FIELDS[1:]):
                panel.label(text=label)
                panel.template_ID(s,key,open='image.open')
        panel.prop(s,'gssar_sky_turn')
        panel.prop(s,'gssar_custom_ev')
        panel.prop(s,'gssar_sky_flip_export')
        panel.operator('gassar.preview_light',text='Preview custom sky').custom_sky=True
    box.prop(s,'gssar_sky_reflections')
    if s.gssar_sky_reflections:
        panel=box.box()
        panel.prop(s,'gssar_reflection_mode')
        panel.prop(s,'gssar_reflection_ev',slider=True)
        panel.prop(s,'gssar_reflection_radius')
        if s.gssar_reflection_mode=='SELECTED':
            if obj and obj.type=='MESH':panel.prop(obj,'gssar_reflect')
            else:panel.label(text='Select a mesh to include it')
        if s.gssar_reflection_mode=='FULL':
            panel.label(text='Static opaque geometry only',icon='INFO')
        panel.operator('gassar.measure_reflections')
        if s.gssar_reflection_stats:
            panel.label(text='Last measurement')
            for line in s.gssar_reflection_stats.split('|'):panel.label(text=line)


def pixels(image,label):
    if not image:raise ValueError('Choose an image for '+label)
    w,h=image.size
    if not w or not h or w*h>33554432 or len(image.pixels)!=w*h*4:
        raise ValueError(f'{label}: use a readable RGB or RGBA image up to 32 megapixels')
    a=np.empty((h,w,4),'f')
    image.pixels.foreach_get(a.ravel())
    if not np.isfinite(a).all():raise ValueError('Invalid pixels in '+label)
    return a


def panorama(s):
    if s.gssar_sky_source=='PANO':
        a=pixels(s.gssar_panorama,'sky panorama')
        h,w=a.shape[:2]
        if w!=2*h:raise ValueError('Sky panorama must be 2:1, for example 2048 x 1024')
        if w>4096:a=a[::2,::2].copy()
    else:
        images=[getattr(s,key) for key in FIELDS[1:]]
        for name,im in zip(FACES,images):
            if not im:raise ValueError('Choose an image for '+name)
            if im.size[0]!=im.size[1] or tuple(im.size)!=tuple(images[0].size):
                raise ValueError('All six sky faces must be square and have the same size')
        n=images[0].size[0]
        w=min(4096,max(512,4*n))
        h=w//2
        a=np.ones((h,w,4),'f')
        # Blender equirectangular centre faces +X. Top and bottom share +X right.
        angle=(.5-(np.arange(w,dtype='f')+.5)/w)*(2*np.pi)
        lat=((np.arange(h,dtype='f')+.5)/h-.5)*np.pi
        x,y=np.cos(angle),np.sin(angle)
        for i,(name,im) in enumerate(zip(FACES,images)):
            face=pixels(im,name)
            for start in range(0,h,128):
                part=a[start:start+128]
                z=np.tan(lat[start:start+len(part)])[:,None]
                depth,u,v=((y,x,z),(x,-y,z),(-y,-x,z),(-x,y,z),(z,x,-y),(-z,x,y))[i]
                rows,cols=np.nonzero(depth>=np.maximum(np.maximum(abs(x),abs(y)),abs(z)))
                def index(t):return np.broadcast_to(t,part.shape[:2])[rows,cols]
                scale=(n*.5)/index(depth)
                def coord(t):return np.clip((index(t)*scale+n*.5).astype(int),0,n-1)
                part[rows,cols]=face[coord(v),coord(u)]
    a=np.roll(a,round(-s.gssar_sky_turn*a.shape[1]/(2*np.pi)),axis=1)
    a[:,:,:3]*=2**s.gssar_custom_ev
    a[:,:,3]=1
    return np.clip(a,0,1,out=a)


def export(s,course):
    from .CourseTexture import append_sky
    if any(m['role']=='SKY' for m in course['meshes']):
        raise ValueError('Choose Existing sky to keep the tagged Sky mesh, or untag it for a custom image')
    a=panorama(s)
    # Native sphere starts at +X. DDS rows run north to south.
    rows=a if s.gssar_sky_flip_export else a[::-1]
    append_sky(course,np.roll(rows,a.shape[1]//2,axis=1),'Custom skybox')


def preview_image(s):
    a=panorama(s)
    h,w=a.shape[:2]
    image=next((im for im in bpy.data.images if im.get('gssar_preview_sky') and not im.users),None)
    if image is None:
        image=bpy.data.images.new('GSSAR sky preview',width=w,height=h,float_buffer=True)
        image['gssar_preview_sky']=True
    elif tuple(image.size)!=(w,h):image.scale(w,h)
    image.pixels.foreach_set(a.ravel())
    image.update()
    return image

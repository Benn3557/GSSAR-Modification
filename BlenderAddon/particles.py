"""Track particle authoring and approximate timeline preview."""
import bpy, numpy as np
from bpy.props import BoolProperty,FloatProperty,IntProperty,EnumProperty,PointerProperty,FloatVectorProperty
from mathutils import Vector
from .NativeCourse import pack,particle_cuts

NATIVE={
    'SPARSESNOW_BILLYHATCHER': ('Snow', 'BillyHatcher_Easy', 58042988, 256, '0b08f7ea19da8c6ba750cb6c2a73e293b489b5882a283eac017a078b2d0df596', 2.5),
    'SPARKLE_3': ('Sparkle', 'BillyHatcher_Easy', 58392640, 64, 'c4218ad66294380dae71fda6248e426ca2c3a2a2b7efbdd2c558863063892628', 0.3),
    'BRAZIER_FLAME_02': ('Brazier flame 2', 'BillyHatcher_Hard', 74035612, 256, 'a872aa439920fc4b91ecfc2afd16a60f670e0e5737c3665aac500e737a19e93e', 0.75),
    'BRAZIER_FLAME_01': ('Brazier flame 1', 'BillyHatcher_Hard', 74309204, 256, 'a2e84dba66a119a47c72eef56e6d0c7426e0841cad228c5bc66f7ff6e8fdb84d', 3.0),
    'SMOKE_GREY_01': ('Grey smoke', 'BillyHatcher_Hard', 74396740, 256, 'e088fc6174ef75f85f987cfba07599e2a3ce0400a99c37068157af0ee9ed6b34', 6.0),
    'SPARK_RED': ('Red spark', 'BillyHatcher_Hard', 74489892, 64, 'e1675d5c8d10834ed221cf8769e665838a9b617186b02745db31509a9fe7638b', 12.0),
    'FIREWORKS_1': ('Fireworks 1', 'CasinoPark_Easy', 89038136, 256, '91794d7ef07229ec723b157ac929440dbe90a0e52daca50cf80a8124e6111699', 1.2),
    'FIREWORKS_2': ('Fireworks 2', 'CasinoPark_Easy', 89387788, 512, '420dbdff317d118f295d6383c84206e21882cee40dd27f5baa8d9c25a9524a3d', 0.125),
    'FIREWORKS_3': ('Fireworks 3', 'CasinoPark_Easy', 90786016, 256, '7d31368f7dc6df8fc904c9e7c63ee92909589ce34609dadcefbbd36f62da1935', 1.5),
    'SPARK_1': ('Spark', 'HouseOfTheDead_Hard', 87291980, 32, '51bccaa5d7cbf86e1271fa95850ee168bf83c2c48b9943b32c67e2a737df3b1a', 2.0),
    'STEAM_CLOUD_01': ('Steam cloud', 'JetSetRadio_Easy', 72726812, 256, '466215d72080349f12f43ad1fd24df7be33914d6d13a136a8f890634b62a76a3', 6.0),
    'BRAZIER_SMOKE_01': ('Brazier smoke', 'JetSetRadio_Easy', 87647868, 256, '9adf36046d09f2dffef37d4ab20bc964073f32a66879a92614b363991de04e23', 8.0),
    'DROPLET_1': ('Water droplet', 'SeasideHill_Easy', 46075692, 32, '8566af302f0cb3b7b759c773f6310476f4b0719b77cb6bb683f03db054f5ad11', 1.0),
    'LARGEWATERSPLASH': ('Large splash', 'SeasideHill_Easy', 46077212, 512, '41cf40d3de2b8484ccd4d0a1d950b10669a2c27cae3fc8f74925597686ce3934', 1.2),
    'ICEDUST_1': ('Ice dust', 'SeasideHill_Easy', 68522148, 256, '1b62a05ad8abbea0c76caf3ebce94c12f2507bc1b3f22c30afa228399f7ca47e', 2.0),
    'WATER_DRIP_02': ('Water drip', 'SeasideHill_Hard', 44787940, 32, '7be429570965b73427441366af3cab88e6506d3d24ea7ee69b155abaffd93bb1', 1.0),
    'SPRAY': ('Waterfall spray', 'SeasideHill_Hard', 88393344, 256, 'e4a6eb25de5cb145bdd226f2c971b119ebe8575c91ab400b1ad5fa50c797f528', 2.0),
    'WHITE_WITH_ALPHA': ('White with alpha', 'SMB_Hard', 87168268, 16, '0267e40154e53f080a0a6d6a612f9aff67e12656f25a18b0827078cefc2dfa12', 5.0),
    'DUST_CLOUD_BROWN_01': ('Brown dust', 'SMB_Medium', 27319068, 256, '1812d8299d81114ece47d9df7a183fb5e241dc69c3d4cedac28eaaeebd0b7be4', 8.0),
}

STYLES=[('MIST','Mist','Soft spray'),('STAR','Star','Hollow star'),('IMAGE','Custom image','Choose a PNG with alpha'),
        ('SPRAY','Waterfall spray','Native Seaside Hill spray')]
STYLES.extend((key,item[0],item[1]+'.zig') for key,item in NATIVE.items() if key!='SPRAY')

STYLES.append(('RAIN','Rain streak','Procedural raindrop'))

class ParticleSettings(bpy.types.PropertyGroup):
    enabled:BoolProperty(name='Export emitter',default=False)
    style:EnumProperty(name='Sprite',items=STYLES)
    source:bpy.props.StringProperty(name='Track file',subtype='FILE_PATH',description='Choose the original .zig file or another track in the same folder')
    image:PointerProperty(type=bpy.types.Image)
    color:FloatVectorProperty(name='Tint',size=3,subtype='COLOR',min=0,max=1,default=(.5,.8,1))
    opacity:FloatProperty(name='Opacity',default=.55,min=0,max=1)
    size:FloatProperty(name='Size',default=2,min=.01,max=200)
    variation:FloatProperty(name='Random size',default=.25,min=0,max=1)
    continuous:BoolProperty(name='Continuous emission',default=False,
        description='Reduce the exported and preview spawn rate when needed so new particles can replace expired ones')
    rate:FloatProperty(name='Spawn rate',default=6,min=.1,max=500)
    limit:IntProperty(name='Maximum particles',default=20,min=1,max=3000)
    life:FloatProperty(name='Lifetime',unit='TIME',default=1.5,min=.05,max=60)
    speed:FloatProperty(name='Speed',default=1,min=0,max=100)
    spread:FloatProperty(name='Spread',default=.25,min=0,max=1)
    spin:FloatProperty(name='Rotation speed',default=20,min=-720,max=720)
    area:BoolProperty(name='Area emitter',description='Distribute spawn points across local X and Y. Rotate the arrow to aim')
    width:FloatProperty(name='Width',unit='LENGTH',default=30,min=.1)
    depth:FloatProperty(name='Depth',unit='LENGTH',default=120,min=.1)
    jitter:FloatProperty(name='Height variation',unit='LENGTH',default=1,min=0)
    sky_fall:BoolProperty(name='Match speed to height variation',default=False,
        description='Adjust each point speed so particles finish at a common depth along the arrow')
    columns:IntProperty(name='Across',default=6,min=1,max=32)
    rows:IntProperty(name='Along',default=16,min=1,max=32)
    seed:IntProperty(name='Pattern seed',default=42,min=0)
    preview:BoolProperty(name='Preview on timeline',default=True)

class GASSAR_OT_particle(bpy.types.Operator):
    bl_idname='gassar.add_particle'
    bl_label='Add Particle Emitter'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        bpy.ops.object.empty_add(type='SINGLE_ARROW',location=context.scene.cursor.location)
        obj=context.object
        obj.name='Particle Emitter'
        obj.gassar_particles.enabled=True
        obj.gassar_particles.continuous=True
        obj.show_in_front=True
        return {'FINISHED'}

class GASSAR_OT_weather(bpy.types.Operator):
    bl_idname='gassar.add_weather'
    bl_label='Add weather above cursor'
    bl_description='Place a falling particle area above the 3D cursor'
    bl_options={'UNDO'}
    rain:BoolProperty(default=False)
    stars:BoolProperty(default=False)
    def execute(self,context):
        bpy.ops.gassar.add_particle()
        obj=context.object
        obj.location.z+=10
        obj.rotation_euler.x=np.pi
        obj.name='Rain Area' if self.rain else 'Snow Area'
        p=obj.gassar_particles
        p.area=True
        p.style='RAIN' if self.rain else 'SPARSESNOW_BILLYHATCHER'
        p.color=(.72,.87,1) if self.rain else (.85,.94,1)
        p.rate=4 if self.rain else 1
        p.limit=12
        p.speed=10 if self.rain else 2
        p.life=1.35 if self.rain else 6.5
        p.size=1.3 if self.rain else .95
        p.variation=.25
        p.opacity=.75 if self.rain else .85
        p.spin=0 if self.rain else 10
        p.spread=.08 if self.rain else .55
        if self.stars:
            obj.name='Sky Stars'
            obj.location.z=context.scene.cursor.location.z+53.5
            p.style='STAR'
            p.color=(.948,.986,.824)
            p.size,p.opacity,p.spin=1.56,1,6.52
            p.width,p.depth=96,85
            p.columns,p.rows=2,4
            p.jitter,p.sky_fall=11.5,True
            p.life,p.speed=8,59.5/8
            p.rate,p.limit=1.35*4.5/8,16
        return {'FINISHED'}

def effective_rate(p):
    # Reserve one slot for frame rounding. Account for the fastest area point
    # before jitter so the layout keeps its per-point rate differences.
    if not p.continuous:return p.rate
    budget=max(.95,p.limit-1)
    return min(p.rate,budget/(p.life*(1.35 if p.area else 1)))

def layout_points(obj):
    """One deterministic world-space layout for both the PC writer and the viewport."""
    p=obj.gassar_particles
    loc,rot,scale=obj.matrix_world.decompose()
    axes=np.asarray(rot.to_matrix())
    if not p.area:
        return (np.asarray(loc)[None,:],axes[:,2][None,:],np.array([effective_rate(p)]),
                np.array([p.speed]),np.array([p.size*max(map(abs,scale))]))
    rng=np.random.default_rng(p.seed)
    n=p.columns*p.rows
    j,i=np.indices((p.rows,p.columns)).reshape(2,-1)
    x=((i+rng.random(n))/p.columns-.5)*p.width*abs(scale.x)
    y=((j+rng.random(n))/p.rows-.5)*p.depth*abs(scale.y)
    offset=rng.uniform(-1,1,n)*p.jitter
    pos=np.asarray(loc)+np.c_[x,y,offset]@axes.T
    drift=rng.uniform(-.27,.27,(n,2))*p.spread
    direction=np.c_[drift,np.ones(n)]@axes.T
    direction/=np.linalg.norm(direction,axis=1)[:,None]
    rates=effective_rate(p)*rng.uniform(.65,1.35,n)
    speeds=p.speed*rng.uniform(.88,1.12,n)
    if p.sky_fall:
        speeds=np.clip((p.speed-offset/p.life)*np.sqrt(1+(drift**2).sum(axis=1)),0,100)
    return pos,direction,rates,speeds,p.size*rng.uniform(.75,1.25,n)


class GASSAR_OT_route_weather(bpy.types.Operator):
    bl_idname='gassar.route_weather'
    bl_label='Add weather along route'
    bl_description='Create editable weather areas around the closed main route. Existing areas stay in place'
    bl_options={'REGISTER','UNDO'}
    style:EnumProperty(name='Weather',items=[('STAR','Sky Stars',''),('RAIN','Rain',''),('SNOW','Snow','')])
    spacing:FloatProperty(name='Area spacing',default=85,min=10,max=300,unit='LENGTH')
    width:FloatProperty(name='Width',default=96,min=1,max=500,unit='LENGTH')
    def invoke(self,context,event):
        return context.window_manager.invoke_props_dialog(self)
    def execute(self,context):
        from .TrackBuilder import race_path,sampler
        scene=context.scene
        try:
            at,length=sampler(race_path(context))
        except ValueError as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        n=max(3,int(np.ceil(length/self.spacing)))
        existing=sum(p.columns*p.rows if p.area else 1 for o in scene.objects if o.type=='EMPTY'
                     for p in (o.gassar_particles,) if p.enabled)
        if existing+n*8>4094:
            self.report({'ERROR'},'Too many emitter points. Increase spacing or remove unused areas.')
            return {'CANCELLED'}
        t=np.arange(n)/n
        tangent=at(t+.25/n)-at(t-.25/n)
        bpy.ops.gassar.add_weather(stars=self.style=='STAR',rain=self.style=='RAIN')
        first=context.object
        height=first.location.z-scene.cursor.location.z
        p=first.gassar_particles
        p.columns,p.rows=2,4
        p.width,p.depth=self.width,length/n
        group=bpy.data.collections.new('Route Weather')
        scene.collection.children.link(group)
        group.objects.link(first)
        for owner in tuple(first.users_collection):
            if owner!=group:owner.objects.unlink(first)
        for i,(point,d) in enumerate(zip(at(t),tangent)):
            obj=first if i==0 else first.copy()
            if i:group.objects.link(obj)
            obj.location=point+[0,0,height]
            obj.rotation_euler.z=np.arctan2(-d[0],d[1])
            obj.gassar_particles.seed=42+i
        self.report({'INFO'},f'Added {n} areas with {8*n} points. Check the particle budget.')
        return {'FINISHED'}


def budget(scene):
    """Estimate steady load for each camera cell and return per-object cursor masks."""
    layouts={}
    loads=[]
    for obj in scene.objects:
        if obj.type!='EMPTY' or not obj.gassar_particles.enabled:continue
        p=obj.gassar_particles
        pos,_,rate,_,_=layout_points(obj)
        layouts[obj]=pos
        loads.append(np.minimum(rate*p.life,3*p.limit))
    if not loads:return None
    load=np.concatenate(loads)
    points=np.concatenate(list(layouts.values()))[:,:2]*[1,-1]
    cursor=np.array(scene.cursor.location[:2])*[1,-1]
    mode=scene.gassar_particle_visibility
    radius={'ALL':0,'NEAR':1,'FAR':2}[mode]
    cuts=[particle_cuts(a) if radius else [] for a in points.T]
    indices=np.array([np.searchsorted(c,a,side='right') for c,a in zip(cuts,points.T)])
    center=np.array([np.searchsorted(c,a,side='right') for c,a in zip(cuts,cursor)])
    active=(np.abs(indices-center[:,None])<=radius).all(axis=0)
    grid=np.zeros(tuple(len(c)+1 for c in cuts))
    np.add.at(grid,tuple(indices),load)
    windows=np.lib.stride_tricks.sliding_window_view(np.pad(grid,radius),(2*radius+1,)*2)
    masks={}
    offset=0
    for obj,pos in layouts.items():
        masks[obj]=active[offset:offset+len(pos)]
        offset+=len(pos)
    return dict(total=len(load),visible=int(active.sum()),current=load[active].sum(),
                peak=windows.sum(axis=(-2,-1)).max(),full=load.sum(),masks=masks)


def budget_level(peak):
    return ('Good','Moderate','High','At or over capacity')[int(np.searchsorted([6000,7500,9000],peak,side='right'))]


def draw(box,context):
    tools=box.box()
    tools.label(text='Add at cursor',icon='PIVOT_CURSOR')
    row=tools.row(align=True)
    row.operator('gassar.add_particle',text='Emitter',icon='ADD')
    row.operator('gassar.add_weather',text='Stars').stars=True
    row=tools.row(align=True)
    row.operator('gassar.add_weather',text='Snow').rain=False
    row.operator('gassar.add_weather',text='Rain').rain=True
    tools.operator('gassar.route_weather',icon='CURVE_PATH')
    panel=box.box()
    panel.label(text='Visibility & budget',icon='HIDE_OFF')
    panel.prop(context.scene,'gassar_particle_visibility',text='')
    if context.scene.gassar_particle_visibility!='ALL':
        panel.prop(context.scene,'gassar_preview_visibility')
        panel.label(text='Returning particles may restart.',icon='INFO')
    stats=budget(context.scene)
    if stats:
        peak=int(np.ceil(stats['peak']))
        panel.alert=peak>=7500
        panel.progress(factor=min(1.,peak/9000),text=f'{budget_level(peak)}  ·  {peak/90:.0f}%')
        panel.alert=False
        panel.label(text=f"Peak cell: {peak:,} / 9,000 shared")
        panel.label(text=f"Cursor: {stats['visible']:,} of {stats['total']:,} points")
        panel.label(text=f"Estimated live here: {stats['current']:,.0f}")
        reduction=1-stats['peak']/stats['full'] if stats['full'] else 0
        panel.label(text=f"All: {stats['full']:,.0f} • Peak reduction {reduction:.0%}")
        if peak>=6000:panel.label(text='Leave room for vehicle effects.')
        if peak>=7500:panel.label(text='Lower rate, lifetime or point count.')
        if peak>=9000:panel.label(text='New particles may stop spawning.',icon='ERROR')
    obj=context.active_object
    if not obj or obj.type!='EMPTY':
        box.label(text='Select an emitter to edit it.')
        return
    p=obj.gassar_particles
    box=box.box()
    box.label(text=obj.name,icon='EMPTY_DATA')
    box.prop(p,'enabled')
    if not p.enabled:return
    box.label(text='Rotate the arrow to aim. Shift D duplicates.')
    box.prop(p,'area')
    if p.area:
        for pair in [('width','depth'),('columns','rows'),('jitter','seed')]:
            row=box.row(align=True)
            for attr in pair:row.prop(p,attr)
        box.prop(p,'sky_fall')
        box.label(text=f'{p.rows*p.columns} points. Rate and limit per point.')
        box.label(text=f'Approx. travel {p.life*p.speed:.1f} m along arrow')
    box.prop(p,'style')
    if p.style in NATIVE:
        box.operator('gassar.particle_preset')
        box.prop(p,'source')
        box.label(text='Auto-detects '+NATIVE[p.style][1]+'.zig')
        try:native_pixels(context.scene,p)
        except ValueError as exc:box.label(text=str(exc),icon='ERROR')
    if p.style=='IMAGE':box.template_ID(p,'image',open='image.open')
    for label,keys in [('Appearance',('color','opacity','size','variation')),
                       ('Emission',('continuous','rate','limit','life')),
                       ('Motion',('speed','spread','spin','preview'))]:
        group=box.column(align=True)
        group.label(text=label)
        for key in keys:group.prop(p,key)
    if effective_rate(p)<p.rate:
        box.label(text=f'Rate reduced to {effective_rate(p):.3g}/s before variation',icon='INFO')
    rates=layout_points(obj)[2]
    box.label(text=f'{rates.sum():,.1f} particles/s across this emitter')
    if rates.max()*p.life>p.limit:
        box.label(text='Points can fill before particles expire.',icon='ERROR')
        box.label(text=f'For steady emission, set rate below {p.limit/p.life/(1.35 if p.area else 1):.3g}')
        box.label(text='or shorten lifetime. Timing is estimated.')
    if p.preview:
        count=int(np.minimum(p.limit,np.ceil(rates*p.life)).sum())
        box.label(text=f'Up to {count:,} live particles')
        if count>8192:box.label(text='Preview samples complete trails.')
        box.label(text='Play timeline for motion. Enable Overlays.')

from functools import lru_cache
from pathlib import Path
import zlib,hashlib

def decode_sprite(data,n):
    if data[84:88]!=b'DXT5':
        return np.frombuffer(data,'u1',n*n*4,128).reshape(n,n,4)[:,:,[2,1,0,3]]/255.
    # DXT5 stores alpha indices separately from the four RGB565 colors.
    blocks=np.frombuffer(data,'u1',n*n,128).reshape(-1,16).copy()
    a,b=blocks[:,:2].astype(float).T
    palette=[a,b]
    for j in range(1,7):
        palette.append(np.where(a>b,((7-j)*a+j*b)/7,((5-j)*a+j*b)/5 if j<5 else (j-5)*255))
    bits=blocks.view('<u8')[:,0]>>16
    indices=((bits[:,None]>>(3*np.arange(16,dtype='uint64')))&7).astype(int)
    row=np.arange(len(a))[:,None]
    alpha=np.stack(palette,1)[row,indices]/255
    words=blocks.view('<u2')[:,4:6]
    c=np.stack((words>>11,(words>>5)&63,words&31),2)/[31,63,31]
    x,y=c[:,0],c[:,1]
    colors=np.stack((x,y,(2*x+y)/3,(x+2*y)/3),1)
    rgb=colors[row,(blocks.view('<u4')[:,3,None]>>(2*np.arange(16,dtype='uint32')))&3]
    return np.dstack((rgb,alpha)).reshape(n//4,n//4,4,4,4).transpose(0,2,1,3,4).reshape(n,n,4)

@lru_cache(maxsize=32)
def load_native(path,stamp,key):
    label,track,start,n,digest,life=NATIVE[key]
    with path.open('rb') as f:
        decoder=zlib.decompressobj()
        pos=0
        data=bytearray()
        while pos<start+128+4*n*n:
            buf=f.read(65536)
            if not buf:break
            part=decoder.decompress(buf)
            data.extend(part[max(0,start-pos):])
            pos+=len(part)
    data=data[:128+n*n*(1 if data[84:88]==b'DXT5' else 4)]
    if hashlib.sha256(data).hexdigest()!=digest:raise ValueError('Unexpected PC texture')
    pixels=decode_sprite(data,n)
    idx=((np.arange(256)+.5)*n/256).astype(int)
    return pixels[idx[:,None],idx].astype('f')

def native_path(scene,p):
    from . import sources
    filename=NATIVE[p.style][1]+'.zig'
    if p.source:
        path=Path(bpy.path.abspath(p.source))
        yield path/filename if path.is_dir() else path.with_name(filename)
    if scene.gassar_item_source:yield Path(bpy.path.abspath(scene.gassar_item_source)).with_name(filename)
    for candidate in sources.candidates(scene,False):
        yield candidate.with_name(filename)

def native_pixels(scene,p):
    for path in native_path(scene,p):
        try:return load_native(path,path.stat().st_mtime_ns,p.style)
        except (ValueError,OSError,zlib.error):continue
    raise ValueError('Select original PC '+NATIVE[p.style][1]+'.zig')

class GASSAR_OT_native_preset(bpy.types.Operator):
    bl_idname='gassar.particle_preset'
    bl_label='Apply effect settings'
    bl_description='Set native average lifetime and suggested movement, size, tint and density'
    bl_options={'UNDO'}
    def execute(self,context):
        p=context.object.gassar_particles
        if p.style not in NATIVE:return {'CANCELLED'}
        p.life=NATIVE[p.style][-1]
        name=NATIVE[p.style][0].lower()
        small=any(k in name for k in ('spark','snow','drop','drip'))
        cloud=any(k in name for k in ('cloud','dust','smoke','spray'))
        p.size=.45 if small else 2.8 if cloud else 1.5
        p.color=(1,.38,.07) if 'flame' in name else (1,1,1)
        p.speed=.65 if cloud else 2
        p.opacity=.38 if cloud else .85
        p.rate=12 if small else 5
        p.limit=64
        p.spread=.55 if small else .25
        p.spin=0 if 'flame' in name else 25
        p.variation=.35
        return {'FINISHED'}


def sprite(p):
    y,x=(np.indices((256,256))+.5)/128-1
    if p.style=='IMAGE':
        im=p.image
        if not im or not all(im.size) or im.channels!=4:raise ValueError('Choose a readable RGBA particle image')
        w,h=im.size
        rgba=np.empty(w*h*4,'f')
        im.pixels.foreach_get(rgba)
        rgba=rgba.reshape(h,w,4)[((1-y)*h/2).astype(int),((1+x)*w/2).astype(int)]
        rgb=np.clip(rgba[:,:,:3],0,1)
        rgba[:,:,:3]=np.where(rgb<=.0031308,12.92*rgb,1.055*rgb**(1/2.4)-.055)
    else:
        rgba=np.ones((256,256,4),'f')
        radius=np.hypot(x,y)
        if p.style=='RAIN':
            rgba[:,:,3]=np.clip(1-abs(x)*24,0,1)*np.clip(1-abs(y),0,1)**.55
        elif p.style=='STAR':
            rgba[:,:,3]=np.clip((.115-abs(radius-.65-.22*np.cos(5*np.arctan2(y,x))))*26,0,1)
        else:
            rgba[:,:,3]=np.maximum(0,1-radius**2)**3*np.random.default_rng(42).uniform(.65,1,x.shape)
    return encode(rgba)

def encode(rgba):
    data=bytearray(b'DDS '+pack('31I',124,0xa1007,256,256,1024,0,9,*([0]*11),32,65,0,32,0xff0000,0xff00,255,0xff000000,0x401008,0,0,0,0))
    for n in (256,128,64,32,16,8,4,2,1):
        data.extend(np.rint(np.clip(rgba[:,:,[2,1,0,3]],0,1)*255).astype('u1').tobytes())
        if n>1:rgba=rgba.reshape(n//2,2,n//2,2,4).mean((1,3))
    return data.hex()

def collect(course,scene):
    sprites={}
    for obj in scene.objects:
        if obj.type!='EMPTY':continue
        p=obj.gassar_particles
        if not p.enabled:continue
        key=p.image.name_full if p.style=='IMAGE' and p.image else ''
        key=p.style+'_'+key
        if key not in sprites:sprites[key]=encode(native_pixels(scene,p)) if p.style in NATIVE else sprite(p)
        def pc(v):return (float(v[0]),float(v[2]),float(-v[1]))
        params={k:getattr(p,k) for k in ('opacity','variation','limit','life','spread','spin')}
        for loc,direction,rate,speed,size in zip(*layout_points(obj)):
            course.setdefault('particles',[]).append(dict(params,pos=pc(loc),direction=pc(direction),
                color=list(p.color),size=float(size),speed=float(speed),rate=float(rate),sprite=key))
    if sprites:
        course['particle_sprites']=sprites
        if scene.gassar_particle_visibility!='ALL':
            course['particle_visibility']=scene.gassar_particle_visibility

def billboards(obj,time,view,mask=None):
    p=obj.gassar_particles
    loc,direction,rate,speed,size=layout_points(obj)
    if mask is not None:
        if not mask.any():return np.empty((0,3),'f'),np.empty((0,4),'f')
        loc,direction,rate,speed,size=(values[mask] for values in (loc,direction,rate,speed,size))
    # Fixed birth cadence. Estimate a full emitter as waiting until slots free.
    # Preserve complete trails when sampling large areas.
    interval=1/rate
    cycle=np.maximum(p.life,p.limit*interval)
    capped=rate*p.life>p.limit
    phase=time*rate+.5
    first=phase%1
    counts=np.maximum(0,np.ceil(p.life*rate-first)).astype(int)
    start=np.zeros(len(rate),dtype=int)
    if capped.any():
        elapsed=(time+.5*interval)%cycle
        # The previous generation's remaining slots follow this generation.
        born=np.minimum(p.limit,np.floor(elapsed*rate).astype(int)+1)
        counts[capped]=p.limit
        start[capped]=born[capped]-1
    ends=np.cumsum(counts)
    if not ends[-1]:return np.empty((0,3),'f'),np.empty((0,4),'f')
    if ends[-1]>8192:
        order=np.random.default_rng(42).permutation(len(counts))
        counts[order[np.cumsum(counts[order])>8192]]=0
        ends=np.cumsum(counts)
    k=np.repeat(np.arange(len(counts)),counts)
    i=np.arange(len(k))-(ends-counts)[k]
    age=(i+first[k])*interval[k]
    if capped.any():
        mask=capped[k]
        slots=(start[k]-i)%p.limit
        age[mask]=((elapsed[k]-slots*interval[k])%cycle[k])[mask]
    t=age/p.life
    seed=np.floor(phase[k])-i+17*k
    center=loc[k]+direction[k]*(age*speed[k])[:,None]
    radius=.5*size[k]*(.75+.5*t)*(1+p.variation*np.sin(seed*17.31))
    angle=np.radians(p.spin)*age
    c,s=np.cos(angle)*radius,np.sin(angle)*radius
    right,up=np.asarray(view)[:2,:3]
    x=c[:,None]*right+s[:,None]*up
    y=c[:,None]*up-s[:,None]*right
    pos=np.stack([center-x-y,center+x-y,center+x+y,center-x+y],1)
    tint=np.tile((*p.color,1.),(len(t),1))
    tint[:,3]=p.opacity*np.minimum(1,np.minimum(5*t,2*(1-t)))
    return pos.reshape(-1,3).astype('f'),np.repeat(tint,4,0).astype('f')

@lru_cache(maxsize=1)
def billboard_shader():
    import gpu
    info=gpu.types.GPUShaderCreateInfo()
    info.push_constant('MAT4','mvp')
    info.sampler(0,'FLOAT_2D','spriteTex')
    interface=gpu.types.GPUStageInterfaceInfo('particle_varyings')
    interface.smooth('VEC2','texCoord')
    interface.smooth('VEC4','tint')
    info.vertex_in(0,'VEC3','pos')
    info.vertex_in(1,'VEC2','uv')
    info.vertex_in(2,'VEC4','col')
    info.vertex_out(interface)
    info.fragment_out(0,'VEC4','fragColor')
    info.vertex_source('void main(){gl_Position=mvp*vec4(pos,1.0);texCoord=uv;tint=col;}')
    info.fragment_source('void main(){fragColor=texture(spriteTex,texCoord)*tint;}')
    return gpu.shader.create_from_info(info)

@lru_cache(maxsize=32)
def texture(data):
    import gpu
    rgba=np.frombuffer(data,'u1',256*256*4,128).reshape(256,256,4)[::-1,:,[2,1,0,3]].astype('f')/255
    return gpu.types.GPUTexture((256,256),format='RGBA8',data=gpu.types.Buffer('FLOAT',rgba.size,rgba.flatten()))

@lru_cache(maxsize=32)
def builtin(style):
    from types import SimpleNamespace
    return bytes.fromhex(sprite(SimpleNamespace(style=style)))

@lru_cache(maxsize=24)
def native_texture(style,path,stamp):
    return bytes.fromhex(encode(load_native(path,stamp,style)))

def preview_texture(scene,p):
    import gpu
    if p.style=='IMAGE':
        if not p.image or not all(p.image.size):return None
        return gpu.texture.from_image(p.image)
    if p.style in NATIVE:
        for path in native_path(scene,p):
            try:return texture(native_texture(p.style,path,path.stat().st_mtime_ns))
            except (OSError,zlib.error,ValueError):continue
        return None
    return texture(builtin(p.style))

def preview():
    import gpu
    from gpu_extras.batch import batch_for_shader
    ctx=bpy.context
    if not ctx.space_data.overlay.show_overlays:return
    scene=ctx.scene
    time=scene.frame_current_final*scene.render.fps_base/scene.render.fps
    stats=budget(scene) if scene.gassar_preview_visibility and scene.gassar_particle_visibility!='ALL' else None
    for obj in ctx.visible_objects:
        if obj.type!='EMPTY':continue
        p=obj.gassar_particles
        if not p.enabled or not p.preview:continue
        if p.area and obj.select_get():
            outline=gpu.shader.from_builtin('UNIFORM_COLOR')
            corners=[obj.matrix_world @ Vector((x*p.width/2,y*p.depth/2,0))
                     for x,y in [(-1,-1),(1,-1),(1,1),(-1,1),(-1,-1)]]
            outline.bind()
            outline.uniform_float('color',(1,.55,.08,1))
            batch_for_shader(outline,'LINE_STRIP',{'pos':corners}).draw(outline)
        tex=preview_texture(scene,p)
        if tex is None:continue
        pos,col=billboards(obj,time,ctx.region_data.view_matrix,stats['masks'].get(obj) if stats else None)
        if not len(pos):continue
        n=len(pos)//4
        uv=np.tile(np.array([[0,0],[1,0],[1,1],[0,1]],'f'),(n,1))
        indices=(np.arange(n)[:,None]*4+[0,1,2,0,2,3]).reshape(-1,3).astype('i')
        shader=billboard_shader()
        batch=batch_for_shader(shader,'TRIS',{'pos':pos,'uv':uv,'col':col},indices=indices)
        blend,depth,mask=gpu.state.blend_get(),gpu.state.depth_test_get(),gpu.state.depth_mask_get()
        try:
            gpu.state.blend_set('ALPHA')
            gpu.state.depth_test_set('LESS_EQUAL')
            gpu.state.depth_mask_set(False)
            shader.bind()
            shader.uniform_float('mvp',ctx.region_data.perspective_matrix)
            shader.uniform_sampler('spriteTex',tex)
            batch.draw(shader)
        finally:
            gpu.state.depth_mask_set(mask)
            gpu.state.depth_test_set(depth)
            gpu.state.blend_set(blend)


def register():
    global handler
    bpy.utils.register_class(GASSAR_OT_route_weather)
    bpy.types.Scene.gassar_preview_visibility=BoolProperty(name='Preview from 3D cursor',
        description='Move the cursor to simulate camera visibility. This only filters the viewport')
    bpy.types.Scene.gassar_particle_visibility=EnumProperty(name='Particle visibility',
        description='Choose which emitters the PC track keeps visible around the camera',
        items=[('ALL','All','Keep all emitters visible'),
               ('NEAR','Near (180 m+)','Include one surrounding ring of cells for lower load'),
               ('FAR','Far (360 m+)','Include two surrounding rings so particles start earlier')],
        default='ALL')
    bpy.utils.register_class(GASSAR_OT_native_preset)
    bpy.utils.register_class(ParticleSettings)
    bpy.utils.register_class(GASSAR_OT_particle)
    bpy.types.Object.gassar_particles=PointerProperty(type=ParticleSettings)
    bpy.utils.register_class(GASSAR_OT_weather)
    handler=bpy.types.SpaceView3D.draw_handler_add(preview,(),'WINDOW','POST_VIEW')

def unregister():
    del bpy.types.Scene.gassar_preview_visibility
    bpy.utils.unregister_class(GASSAR_OT_route_weather)
    del bpy.types.Scene.gassar_particle_visibility
    bpy.types.SpaceView3D.draw_handler_remove(handler,'WINDOW')
    del bpy.types.Object.gassar_particles
    bpy.utils.unregister_class(GASSAR_OT_weather)
    bpy.utils.unregister_class(GASSAR_OT_particle)
    bpy.utils.unregister_class(ParticleSettings)
    bpy.utils.unregister_class(GASSAR_OT_native_preset)
    for cache in (texture,billboard_shader,native_texture,load_native,builtin):cache.cache_clear()

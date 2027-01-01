"""PC atmosphere presets and lap-distance zones."""
import bpy
from . import weather_view
from bpy.props import BoolProperty, CollectionProperty, EnumProperty, FloatProperty, FloatVectorProperty, PointerProperty, IntProperty

EFFECTS = ('fog', 'bloom', 'exposure', 'snow')
FIELDS = {
    'fog': ('start', 'end', 'near', 'far', 'colour'),
    'bloom': ('dim', 'bright', 'dim_gain', 'bright_gain'),
    'exposure': ('brightness', 'contrast', 'saturation'),
    'snow': ('snowfall',),
}

def number(name, default, low=0, high=1):
    return FloatProperty(name=name, default=default, min=low, max=high, precision=3, update=weather_view.update)

class GSSAR_PG_sky(bpy.types.PropertyGroup):
    start: number('Fog start', 18, 0, 10000)
    end: number('Fog end', 180, .01, 10000)
    near: number('Start density', 0)
    far: number('End density', .93)
    colour: FloatVectorProperty(name='Fog colour', subtype='COLOR', update=weather_view.update, min=0, max=1, default=(.55,.81,1))
    dim: number('Dim threshold', .8, 0, 2)
    bright: number('Bright threshold', 1.45, 0, 2)
    dim_gain: number('Dim multiplier', .14, 0, 2)
    bright_gain: number('Bright multiplier', .07, 0, 2)
    brightness: number('Brightness', -.15, -.5, .5)
    contrast: number('Contrast', .96, .1, 2)
    saturation: number('Saturation', .76, 0, 2)
    snowfall: number('Snow intensity', 1)

class GSSAR_PG_zone(bpy.types.PropertyGroup):
    preset: IntProperty(name='Atmosphere',min=1,max=3,default=1,update=weather_view.update)
    start: number('Start %', 12.5, 0, 100)
    end: number('End %', 37.5, 0, 100)
    fade: number('Fade each side %', 5, 0, 50)
    for effect in EFFECTS:
        __annotations__[effect] = BoolProperty(name=effect.title(), update=weather_view.update, default=True)

def initialise(w,context):
    if not w.enabled or w.get('initialised'):return
    w['initialised']=True
    p=w.base
    p.start,p.end,p.far=150,900,.4
    p.colour=(.53,.6,1)
    p.brightness,p.contrast,p.saturation=.01,1.08,1.08
    p.dim_gain,p.bright_gain=.21,.19
    w.bloom='OFF'
    w.snow='OFF'
    w.base.snowfall=1
    w.zone.snowfall=0

class GSSAR_PG_weather(bpy.types.PropertyGroup):
    enabled: BoolProperty(name='Export atmosphere',update=initialise)
    base: PointerProperty(type=GSSAR_PG_sky)
    editing: IntProperty(name='Edit atmosphere',min=1,max=3,default=1)
    zone2: PointerProperty(type=GSSAR_PG_sky)
    zone3: PointerProperty(type=GSSAR_PG_sky)
    zone: PointerProperty(type=GSSAR_PG_sky)
    zones: CollectionProperty(type=GSSAR_PG_zone)
    progress: number('Lap position %', 0, 0, 100)
    tab: EnumProperty(items=[(k,k.title(),'') for k in EFFECTS])
    for effect in EFFECTS:
        __annotations__[effect] = EnumProperty(name=effect.title(), update=weather_view.update, items=[
            ('OFF','Off' if effect=='snow' else 'Stock','Disable native snow' if effect=='snow' else 'Keep the loader default'),('FIXED','Fixed','Use one setting all lap'),
            ('ZONE','Zones','Blend between base and zone settings')])

class GSSAR_OT_weather_zone(bpy.types.Operator):
    bl_idname='gassar.weather_zone'
    bl_label='Edit Weather Zones'
    bl_options={'UNDO','REGISTER'}
    index: IntProperty(default=-1)
    def execute(self, context):
        zones=context.scene.gssar_weather.zones
        if self.index<0:
            z=zones.add()
            if len(zones)==2:
                z.start,z.end=62.5,87.5
        elif self.index<len(zones):
            zones.remove(self.index)
        weather_view.update(context.scene.gssar_weather,context)
        return {'FINISHED'}

class GSSAR_OT_no_glow(bpy.types.Operator):
    bl_idname='gassar.no_glow'
    bl_label='Zero Bloom Multipliers'
    bl_description='Use fixed bloom with both gains at zero to test glare without changing fog or exposure'
    bl_options={'UNDO'}
    def execute(self,context):
        w=context.scene.gssar_weather
        w.bloom='FIXED'
        w.base.dim_gain=w.base.bright_gain=0
        return {'FINISHED'}

class GSSAR_OT_fog_lap(bpy.types.Operator):
    bl_idname='gassar.fog_lap'
    bl_label='Add BayBlend Fog Zones'
    bl_description='Add two fog stretches with clear gaps using atmosphere 1'
    bl_options={'UNDO'}
    def execute(self,context):
        w=context.scene.gssar_weather
        w.fog='ZONE'
        w.tab='fog'
        w.editing=1
        for start in (12.5,62.5):
            z=w.zones.add()
            z.start,z.end,z.fade=start,start+25,100*8/240
            z.bloom=z.exposure=z.snow=False
        w.progress=25
        weather_view.update(w,context)
        return {'FINISHED'}

def snow_emitters(scene):
    return [o for o in scene.objects if o.type=='EMPTY' and o.gassar_particles.enabled
            and o.gassar_particles.style=='SPARSESNOW_BILLYHATCHER']

def draw(layout,scene):
    w=scene.gssar_weather
    layout.prop(w,'enabled')
    showing=weather_view.active(scene)
    if w.enabled or showing:
        layout.operator('gassar.weather_preview',text='Stop Preview' if showing else 'Preview Weather',icon='HIDE_OFF' if showing else 'HIDE_ON',depress=showing)
    if w.enabled:layout.prop(w,'progress',slider=True)
    if showing:
        layout.label(text='Approximate preview, static snow')
        layout.label(text='Stops on save. Stop before rendering.')
    if not w.enabled:return
    modes=layout.box()
    modes.label(text='Lap effects',icon='WORLD')
    for key in EFFECTS:
        row=modes.row(align=True)
        row.label(text=key.title())
        row.prop(w,key,text='')
        if key=='fog' and not any(z.fog for z in w.zones):
            modes.operator('gassar.fog_lap',icon='ADD')
    count=len(snow_emitters(scene))
    if count:modes.label(text=f'Particles also add snow ({count})',icon='ERROR')
    layout.prop(w,'tab',text='Edit effect')
    k=w.tab
    if getattr(w,k)!='OFF':
        for attr,title in [('base','Base'),('zone','Inside zones')]:
            if attr=='zone' and getattr(w,k)!='ZONE':continue
            box=layout.box()
            if attr=='zone':
                box.prop(w,'editing')
                attr=('zone','zone2','zone3')[w.editing-1]
            else:box.label(text='Base outside zones' if getattr(w,k)=='ZONE' else 'Entire lap')
            for key in FIELDS[k]:box.prop(getattr(w,attr),key,slider=key in ('snowfall','near','far'))
        if k=='bloom':layout.operator('gassar.no_glow')
    active=[k for k in EFFECTS if getattr(w,k)=='ZONE']
    if not active:return
    layout.label(text='Lap zones (%)',icon='CURVE_DATA')
    layout.label(text='Outside these ranges, Base applies.')
    for i,z in enumerate(w.zones):
        box=layout.box()
        row=box.row()
        row.label(text=f'Zone {i+1}')
        row.operator('gassar.weather_zone',text='',icon='X').index=i
        box.prop(z,'preset')
        row=box.row(align=True)
        row.prop(z,'start')
        row.prop(z,'end')
        box.prop(z,'fade')
        grid=box.grid_flow(columns=2,align=True)
        for key in active:grid.prop(z,key)
    layout.operator('gassar.weather_zone',text='Add Zone',icon='ADD').index=-1

def collect(course,scene):
    w=scene.gssar_weather
    if not w.enabled:return
    settings={}
    zoned=[k for k in EFFECTS if getattr(w,k)=='ZONE']
    zones=[]
    for z in w.zones:
        keys=[k for k in zoned if getattr(z,k)]
        if not keys:continue
        length=z.end-z.start
        if length<0:length+=100
        if length<=0 or 2*z.fade>length+1e-5:
            raise ValueError('Weather zone needs distinct ends and room for both fades')
        zones.append((z.start,length,z.fade,keys,z.preset))
    used={k:{preset for _,_,_,keys,preset in zones if k in keys} for k in zoned}
    for k in zoned:
        if not used[k]:raise ValueError('Add a weather zone for '+k)
    count=max((z[4] for z in zones),default=0)
    skies=(w.base,w.zone,w.zone2,w.zone3)[:count+1]
    for i,sky in enumerate(skies):
        def use(k):return k in zoned if i else getattr(w,k)!='OFF'
        # Navigation names contiguous slots for each zoned effect. Fill holes
        # with its base values, ignoring settings assigned to other effects.
        def preset(k):return sky if not i or i in used[k] else w.base
        if use('fog'):
            p=preset('fog')
            if p.end<=p.start:raise ValueError('Fog end must exceed fog start')
            values=dict(StartDistance=p.start,EndDistance=p.end,StartDensity=p.near,EndDensity=p.far,
                        Red=p.colour[0],Green=p.colour[1],Blue=p.colour[2])
            if i:values.update(InterpolationTime=1.,FarClipPlane=10000.)
            settings.update({f'Fog{i}_'+k:v for k,v in values.items()})
        if use('bloom'):
            p=preset('bloom')
            values=dict(DimThreshold=p.dim,BrightThreshold=p.bright,DimMultiplier=p.dim_gain,BrightMultiplier=p.bright_gain)
            settings.update({(f'Bloom{i}_' if i else '')+k:v for k,v in values.items()})
        if use('exposure'):
            p=preset('exposure')
            for key in FIELDS['exposure']:settings[f'FakeExposure{i}_'+key.title()]=getattr(p,key)
    snow=[0.]
    settings['EnableSnow']=False
    if w.snow!='OFF':
        snow=[w.base.snowfall]
        if w.snow=='ZONE':
            snow.extend(skies[i].snowfall if i in used['snow'] else 0. for i in range(1,count+1))
        settings['EnableSnow']=bool(max(snow))
    course['weather']=dict(settings=settings,zones=zones,count=count,zoned=zoned,snow=snow)

classes=(GSSAR_PG_sky,GSSAR_PG_zone,GSSAR_PG_weather,GSSAR_OT_weather_zone,GSSAR_OT_no_glow,GSSAR_OT_fog_lap,weather_view.GSSAR_OT_weather_preview)
def register():
    for cls in classes:bpy.utils.register_class(cls)
    bpy.types.Scene.gssar_weather=PointerProperty(type=GSSAR_PG_weather)
    bpy.app.handlers.save_pre.append(weather_view.before_save)
def unregister():
    bpy.app.handlers.save_pre.remove(weather_view.before_save)
    for scene in bpy.data.scenes:weather_view.stop(scene)
    del bpy.types.Scene.gssar_weather
    for cls in reversed(classes):bpy.utils.unregister_class(cls)


"""Shared material sampling for the viewport and PC course export."""
import math
from math import cos,sin,tau
import bpy
from bpy.props import BoolProperty,FloatProperty,FloatVectorProperty,IntProperty,EnumProperty

def props():
    return dict(
        spin=FloatProperty(name='Turns per Second',min=-8,max=8,default=.25),
        pivot=FloatVectorProperty(name='UV Pivot',size=2,default=(.5,.5),soft_min=0,soft_max=1),
        travel=FloatProperty(name='Travel (tiles)',min=0,max=32,default=.25),
        frequency=FloatProperty(name='Cycles per Second',min=.01,max=10,default=1),
        phase=FloatProperty(name='Phase (cycles)',min=0,max=1),
        zoom=FloatProperty(name='Peak Magnification',min=1,max=16,default=2),
        pingpong=BoolProperty(name='Ping Pong'),
        drift=BoolProperty(name='Add Scroll'),
        rows=IntProperty(name='Sheet Rows',min=1,max=256,default=1),
        glow_mode=EnumProperty(name='Glow Animation',items=[
            ('NONE','Steady','Constant emission'),('PULSE','Pulse','Smooth intensity cycle'),
            ('FLICKER','Flicker','Repeatable irregular light'),('FLASH','Warning Flash','On and off'),
            ('FADE','Colour Fade','Blend between two colours')]),
        glow_end=FloatVectorProperty(name='Second Colour',size=3,subtype='COLOR',min=0,max=1,default=(.04,.35,1)),
        glow_floor=FloatProperty(name='Minimum (% of peak)',min=0,max=100,default=10),
        glow_rate=FloatProperty(name='Glow Cycles / s',min=.05,max=5,default=1),
        glow_phase=FloatProperty(name='Glow Phase (cycles)',min=0,max=1),
        duty=FloatProperty(name='On Time (%)',min=5,max=95,default=50))

def register():
    for key,prop in props().items():setattr(bpy.types.Material,'gssar_'+key,prop)

def unregister():
    for key in props():delattr(bpy.types.Material,'gssar_'+key)

def animated(m):
    return m.gssar_glow_mode!='NONE' and (m.gssar_effect=='GLOW' or
        (m.gssar_effect=='COMBINE' and m.gssar_use_glow))

def uv_mode(m):
    return m.gssar_texture_motion if m.gssar_effect in ('NONE','COMBINE') else 'NONE'

def grid(m):
    rows=m.gssar_rows
    return (m.gssar_frame_count+rows-1)//rows,rows

def uv_sample(m,t):
    mode=uv_mode(m)
    if mode=='NONE':return [0,0,0,1,1]
    if mode=='FRAMES':
        n=m.gssar_frame_count
        cols,rows=grid(m)
        i=math.floor(t*m.gssar_frame_rate+1e-6)
        i=n-1-abs(i%(2*n-2)-(n-1)) if m.gssar_pingpong else i%n
        return [(i%cols)/cols,(rows-1-i//cols)/rows,0,1,1]
    x=y=angle=0.
    scale=1.
    phase=m.gssar_phase+t*m.gssar_frequency
    wave=.5-.5*cos(tau*phase)
    u,v={'RIGHT':(-1,0),'LEFT':(1,0),'UP':(0,-1),'DOWN':(0,1)}[m.gssar_direction]
    if mode=='SWAY':
        x,y=(k*m.gssar_travel*sin(tau*phase) for k in (u,v))
    if mode=='ROTATE':
        angle=-tau*m.gssar_spin*(wave/m.gssar_frequency if m.gssar_pingpong else t)
    if mode=='ZOOM':scale=1/(1+(m.gssar_zoom-1)*wave)
    if mode in ('ROTATE','ZOOM'):
        a,b=m.gssar_pivot
        x=a-scale*(a*cos(angle)-b*sin(angle))
        y=b-scale*(a*sin(angle)+b*cos(angle))
    if mode=='SCROLL' or (mode in ('ROTATE','ZOOM') and m.gssar_drift):
        distance=m.gssar_scroll_speed*(wave/m.gssar_frequency if mode=='SCROLL' and m.gssar_pingpong else t)
        x+=u*distance
        y+=v*distance
    return [x or 0.,y or 0.,angle,scale,scale]

def glow_sample(m,t):
    rgb=tuple(m.gssar_glow_color)
    peak=m.gssar_glow_strength/100
    if not animated(m):return rgb,peak
    phase=(t*m.gssar_glow_rate+m.gssar_glow_phase)%1
    wave=.5-.5*cos(tau*phase)
    mode=m.gssar_glow_mode
    if mode=='FADE':
        return tuple(a+(b-a)*wave for a,b in zip(rgb,m.gssar_glow_end)),peak
    if mode=='FLASH':wave=float(phase<m.gssar_duty/100)
    if mode=='FLICKER':wave=(1,.72,.95,.1,.85,1,.65,.92,1,.04,.12,.8,.67,1,.45,.9)[int(phase*16)]
    floor=m.gssar_glow_floor/100
    return rgb,peak*(floor+(1-floor)*wave)

def draw_glow(ui,m):
    ui.prop(m,'gssar_glow_mode')
    if not animated(m):return
    ui.prop(m,'gssar_glow_end' if m.gssar_glow_mode=='FADE' else 'gssar_glow_floor')
    if m.gssar_glow_mode=='FLASH':ui.prop(m,'gssar_duty')
    ui.prop(m,'gssar_glow_rate')
    ui.prop(m,'gssar_glow_phase')
    ui.label(text='Baked glow sheet • use UVs within 0–1',icon='INFO')

def draw_motion(ui,m):
    ui.prop(m,'gssar_texture_motion')
    mode=uv_mode(m)
    if mode=='NONE':return
    if animated(m):ui.label(text='Up to 64 baked frames per clip')
    if mode=='FRAMES':
        for k in ('frame_count','rows','frame_rate','pingpong'):ui.prop(m,'gssar_'+k)
        cols,rows=grid(m)
        ui.label(text=f'{cols} columns × {rows} rows, top left first')
        return
    if mode in ('ROTATE','ZOOM'):
        ui.prop(m,'gssar_spin' if mode=='ROTATE' else 'gssar_zoom')
        ui.prop(m,'gssar_pivot')
        ui.prop(m,'gssar_drift')
    if mode in ('SCROLL','SWAY') or m.gssar_drift:
        ui.prop(m,'gssar_direction')
        ui.prop(m,'gssar_travel' if mode=='SWAY' else 'gssar_scroll_speed')
    if mode in ('SCROLL','ROTATE'):ui.prop(m,'gssar_pingpong')
    if mode in ('SWAY','ZOOM') or m.gssar_pingpong:
        ui.prop(m,'gssar_frequency')
        ui.prop(m,'gssar_phase')

def bake_glow(m,mesh,clip_data,index,channel,textures,notes):
    """Reuse the emissive material and switch UV cells instead of changing shader constants."""
    import numpy as np
    from .CourseTexture import surface_color,encode_rgba
    image,_=surface_color(m)
    mode=uv_mode(m)
    clips=clip_data['clips']
    count=len(clips[0]['uv'])
    if any(len(c['uv'])!=count for c in clips):raise ValueError(m.name+': use equal clip lengths for glow')
    if mode=='NONE':
        # Sample one reusable cycle. Long playback ranges do not increase atlas size.
        cols,rows=8,4
        times=[j/(cols*rows*m.gssar_glow_rate) for j in range(cols*rows)]
        def cell(i):return math.floor(i/30*m.gssar_glow_rate*cols*rows+1e-6)%(cols*rows)
    else:
        cols=rows=8
        frames=min(count,cols*rows)
        times=[round(j*(count-1)/(frames-1))/30 for j in range(frames)]
        def cell(i):return round(i*(frames-1)/(count-1))
        if count>frames:notes.append(m.name+' sampled combined glow and motion at 64 frames per clip')
    side=256 if image else 16
    pad=4 if image else 1
    atlas=np.empty((rows*side,cols*side,4),'f')
    atlas[:,:,3]=1
    if image:
        w,h=image.size
        if not w or not h or w*h>16777216:raise ValueError(m.name+': check base image size')
        data=np.empty(w*h*4,'f')
        image.pixels.foreach_get(data)
        src=data.reshape(h,w,4)[:,:,:3]
        y,x=np.indices((side,side),dtype='f')
        u=np.clip((x+.5-pad)/(side-2*pad),0,1)
        v=np.clip(1-(y+.5-pad)/(side-2*pad),0,1)
    for j in range(cols*rows):
        t=times[min(j,len(times)-1)]
        rgb,power=glow_sample(m,t)
        if image:
            dx,dy,a,sx,sy=uv_sample(m,t)
            if mode=='FRAMES':
                nx,ny=grid(m)
                sx/=nx
                sy/=ny
            tx=dx+sx*u*cos(a)-sy*v*sin(a)
            ty=dy+sx*u*sin(a)+sy*v*cos(a)
            if mode in ('FRAMES','NONE'):
                tx=np.clip(tx,dx+.5/w,dx+sx-.5/w)
                ty=np.clip(ty,dy+.5/h,dy+sy-.5/h)
            px,py=tx*w-.5,ty*h-.5
            ix,iy=np.floor(px).astype(int),np.floor(py).astype(int)
            fx,fy=(px-ix)[...,None],(py-iy)[...,None]
            def line(k):return src[k%h,ix%w]*(1-fx)+src[k%h,(ix+1)%w]*fx
            base=line(iy)*(1-fy)+line(iy+1)*fy
        else:base=1.
        # Constant white emission multiplies the animated diffuse cells.
        row,col=divmod(j,cols)
        atlas[row*side:(row+1)*side,col*side:(col+1)*side,:3]=base*np.asarray(rgb)*power
    label='GSSAR_Glow_'+mesh['name']+'_'+str(index)
    while label in textures:label+='_'
    textures[label]=encode_rgba(atlas,False,False,label).hex()
    mesh['materials'][index]=label
    effect=mesh['effects'][index]
    if effect[0] not in ('GLOW','GLOW_METAL'):raise ValueError(m.name+': animated glow requires a glow surface')
    effect[1:4]=[1.,1.,1.]
    for tri,slot in zip(mesh['uv'],mesh['material_indices']):
        if slot!=index:continue
        for corner in tri:
            for k,n in enumerate((cols,rows)):
                if not -.0001<=corner[k]<=1.0001:raise ValueError(m.name+': keep animated glow UVs inside 0–1')
                corner[k]=(pad/side+corner[k]*(1-2*pad/side))/n
    for clip in clips:
        for i,sample in enumerate(clip['uv']):
            row,col=divmod(cell(i),cols)
            sample[channel]=[col/cols,(rows-1-row)/rows,0,1,1]
    notes.append(m.name+' baked animated glow into a texture sheet. Brightness and colour are approximate.')

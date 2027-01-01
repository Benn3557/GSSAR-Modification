"""BC1 and alpha-tested BC2 for standalone course materials. No Pillow or external converters."""
import struct
import numpy as np


def blocks(rgb,alpha4=None):
    h,w,_=rgb.shape
    padded=np.pad(rgb,((0,-h%4),(0,-w%4),(0,0)),mode='edge')
    tiles=padded.reshape((h+3)//4,4,(w+3)//4,4,3).transpose(0,2,1,3,4).reshape(-1,16,3)
    result=bytearray()
    for start in range(0,len(tiles),4096):
        pixels=tiles[start:start+4096]
        # Fit each palette to the line through two distant texels.
        ids=np.arange(len(pixels))
        def farthest(center):
            return pixels[ids,np.argmax(((pixels-center[:,None])**2).sum(2),axis=1)]
        a=farthest(pixels.mean(1))
        b=farthest(a)
        def rgb565(colors):
            c=np.rint(colors*[31,63,31]).astype(np.uint32)
            return c[:,0]*2048+c[:,1]*32+c[:,2]
        def expand(c):
            return np.stack((c>>11,(c>>5)&63,c&31),1)/[31,63,31]
        x,y=rgb565(a),rgb565(b)
        hi,lo=np.maximum(x,y),np.minimum(x,y)
        a,b=expand(hi),expand(lo)
        palette=np.stack((a,b,(2*a+b)/3,(a+2*b)/3),axis=1)
        error=((pixels[:,:,None]-palette[:,None])**2).sum(3)
        selectors=np.argmin(error,axis=2).astype(np.uint32)
        # Refit both endpoints to all texels using the first pass weights.
        # Keep the original block unless the quantized palette improves it.
        weight=np.array([1.,0.,2/3,1/3])[selectors]
        other=1-weight
        aa=(weight*weight).sum(1)
        ab=(weight*other).sum(1)
        bb=(other*other).sum(1)
        det=aa*bb-ab*ab
        fit=np.flatnonzero(det>1e-8)
        if len(fit):
            def project(w):
                return rgb565(np.clip(np.einsum('ij,ijk->ik',w[fit],pixels[fit])/det[fit,None],0,1))
            x=project(bb[:,None]*weight-ab[:,None]*other)
            y=project(aa[:,None]*other-ab[:,None]*weight)
            high,low=np.maximum(x,y),np.minimum(x,y)
            a,b=expand(high),expand(low)
            candidate=np.stack((a,b,(2*a+b)/3,(a+2*b)/3),axis=1)
            cost=((pixels[fit,:,None]-candidate[:,None])**2).sum(3)
            better=(high>low)&(cost.min(2).sum(1)<error[fit].min(2).sum(1))
            chosen=fit[better]
            hi[chosen],lo[chosen]=high[better],low[better]
            selectors[chosen]=cost[better].argmin(2)
        # Try a palette fitted only to visible colors on sparse BC2 tiles.
        # Keep edge padding for selector assignment and accept only a lower
        # alpha-weighted error after RGB565 quantization.
        if alpha4 is not None:
            opacity=alpha4[start:start+len(pixels)]
            mixed=np.flatnonzero((opacity.min(1)==0)&(opacity.max(1)>0))
            if len(mixed):
                q=opacity[mixed]
                source=pixels[mixed]
                seed=source[np.arange(len(q)),q.argmax(1)]
                filled=np.where(q[:,:,None]>0,source,seed[:,None])
                center=filled.mean(1)
                def distant(c):
                    return filled[np.arange(len(q)),((filled-c[:,None])**2).sum(2).argmax(1)]
                first=distant(center)
                x,y=rgb565(first),rgb565(distant(first))
                high,low=np.maximum(x,y),np.minimum(x,y)
                def score(h,l):
                    a,b=expand(h),expand(l)
                    colors=np.stack((a,b,(2*a+b)/3,(a+2*b)/3),axis=1)
                    cost=((source[:,:,None]-colors[:,None])**2).sum(3)
                    return (cost.min(2)*q**2).sum(1),cost.argmin(2)
                old,_=score(hi[mixed],lo[mixed])
                new,index=score(high,low)
                better=new<old
                chosen=mixed[better]
                hi[chosen],lo[chosen]=high[better],low[better]
                selectors[chosen]=index[better]
        selectors[hi==lo]=0
        packed=np.sum(selectors<<(2*np.arange(16,dtype=np.uint32)),axis=1,dtype=np.uint32)
        result.extend(np.stack((hi|(lo<<16),packed),axis=1).astype('<u4').tobytes())
    return result


def cutout_blocks(rgb,alpha):
    # BC2 stores four explicit alpha bits per texel before each color block.
    h,w=alpha.shape
    a=np.pad(alpha,((0,-h%4),(0,-w%4)),mode='edge')
    a=a.reshape((h+3)//4,4,(w+3)//4,4).transpose(0,2,1,3).reshape(-1,16)
    q=np.rint(a*15).astype('u1')
    out=np.empty((len(q),16),'u1')
    out[:,:8]=q[:,::2]|(q[:,1::2]<<4)
    out[:,8:]=np.frombuffer(blocks(rgb,q),'u1').reshape(-1,8)
    return out.tobytes()


def shared_uv(a,b):
    def source(node):
        links=node.inputs['Vector'].links
        return links[0].from_socket if links else None
    return (a.projection==b.projection=='FLAT' and a.extension==b.extension
            and source(a)==source(b))


def source_link(pin):
    seen=set()
    while pin.is_linked:
        link=pin.links[0]
        if link.from_node.type!='REROUTE':return link
        if link.from_node in seen:return
        seen.add(link.from_node)
        pin=link.from_node.inputs[0]


def image_mask(pin,base):
    link=source_link(pin)
    if not link:return
    node=link.from_node
    channel=link.from_socket.name
    if node.type=='SEPARATE_COLOR' and node.mode=='RGB':
        link=source_link(node.inputs[0])
        if not link or link.from_socket.name!='Color':return
        node=link.from_node
    if node.type=='TEX_IMAGE' and node.image and shared_uv(base,node):
        if channel in ('Alpha','Red','Green','Blue','Color'):return node.image,channel


def diffuse_layers(info):
    """Walk a chain of Mix Color nodes from the output back to the base."""
    shader=info.get('shader')
    base=info.get('texture')
    if not shader or not base or info.get('emission'):return ()
    link=source_link(shader.inputs['Base Color'])
    layers=[]
    seen=set()
    while link and link.from_node!=base:
        node=link.from_node
        if node in seen or node.type not in ('MIX','MIX_RGB'):return ()
        seen.add(node)
        if node.blend_type not in ('MIX','MULTIPLY','ADD','SCREEN','SUBTRACT','DIFFERENCE','OVERLAY'):return ()
        if getattr(node,'use_alpha',False):return ()
        pins=[p for p in node.inputs if p.enabled and p.type=='RGBA']
        if len(pins)!=2:return ()
        link,other=map(source_link,pins)
        if not other or other.from_socket.name!='Color':return ()
        b=other.from_node
        if b.type!='TEX_IMAGE' or not b.image or not shared_uv(base,b):return ()
        factor=node.inputs[0]
        if factor.is_linked:
            weight=image_mask(factor,base)
            if not weight:return ()
            if weight==(base.image,'Alpha'):weight='base'
            elif weight==(b.image,'Alpha'):weight='layer'
        else:
            weight=factor.default_value
            if not 0<=weight<=1:return ()
        clamp=getattr(node,'clamp_result',getattr(node,'use_clamp',False))
        layers.append((b.image,node.blend_type,weight,clamp))
    if not link or link.from_socket.name!='Color':return ()
    return tuple(reversed(layers))


def sampled_rows(image,w,h):
    # Bilinear sampling at base texel centers, in top-down DDS order.
    sw,sh=image.size
    if not sw or not sh or sw*sh>16777216:raise ValueError(f'Invalid layer size for {image.name}')
    data=np.empty(sw*sh*4,'f')
    image.pixels.foreach_get(data)
    src=data.reshape(sh,sw,4)[::-1]
    def axis(n,size):
        x=np.clip((np.arange(n,dtype='f')+.5)*(size/n)-.5,0,size-1)
        i=x.astype(np.int32)
        return i,np.minimum(i+1,size-1),(x-i).astype('f')
    x,X,u=axis(w,sw)
    y,Y,v=axis(h,sh)
    for start in range(0,h,64):
        rows=slice(start,start+64)
        if (sw,sh)==(w,h):
            yield rows,src[rows]
            continue
        def horizontal(j):
            k=j[rows,None]
            return src[k,x]*(1-u[:,None])+src[k,X]*u[:,None]
        t=v[rows,None,None]
        yield rows,horizontal(y)*(1-t)+horizontal(Y)*t


def mask_rows(mask,w,h):
    image,channel=mask
    for rows,sample in sampled_rows(image,w,h):
        if channel=='Color':
            value=sample[:,:,:3]@np.array([.2126,.7152,.0722],'f')
        else:value=sample[:,:,('Red','Green','Blue','Alpha').index(channel)]
        yield rows,np.clip(value,0,1)


def image_dds(image,cutout=False,*,force_bc2=False,emission=None,power=0.,opacity=1.,layers=(),coverage=None,glow_gain=None):
    w,h=image.size
    if not w or not h:raise ValueError(f'Cannot read image {image.name}. Pack it or restore its file.')
    if w*h>16777216:raise ValueError(f'Reduce {image.name} to 4096 x 4096 or smaller')
    pixels=np.empty(w*h*4,dtype=np.float32)
    image.pixels.foreach_get(pixels)
    # PC and GassarStudio sample at 1 - Blender V. DDS row zero must be the top.
    rgba=pixels.reshape(h,w,4)[::-1]
    for overlay,mode,weight,clamp in layers:
        masks=mask_rows(weight,w,h) if isinstance(weight,tuple) else None
        for rows,sample in sampled_rows(overlay,w,h):
            a,b=rgba[rows,:,:3],sample[:,:,:3]
            t=rgba[rows,:,3:] if weight=='base' else sample[:,:,3:] if weight=='layer' else weight
            if masks is not None:t=next(masks)[1][:,:,None]
            if mode=='MULTIPLY':b=a*b
            elif mode=='ADD':b=a+b
            elif mode=='SCREEN':b=1-(1-a)*(1-b)
            elif mode=='SUBTRACT':b=a-b
            elif mode=='DIFFERENCE':b=np.abs(a-b)
            elif mode=='OVERLAY':b=np.where(a<.5,2*a*b,1-2*(1-a)*(1-b))
            a[:]=a+(b-a)*t
            if clamp:np.clip(a,0,1,out=a)
    if coverage:
        for rows,mask in mask_rows(coverage,w,h):rgba[rows,:,3]=mask
        cutout=True
    if opacity<1:
        rgba[:,:,3]=rgba[:,:,3]*opacity if cutout else opacity
        cutout=True
    if emission is not None:
        for rows,sample in sampled_rows(emission,w,h):
            glow=sample[:,:,:3]*power
            rgb=rgba[rows,:,:3]
            rgb[:]=np.clip(.10*rgb+glow/(1+glow),0,1)
    if glow_gain is not None:
        rgba[:,:,:3]*=glow_gain
    return encode_rgba(rgba,cutout,force_bc2,image.name)


def encode_rgba(rgba,cutout,force_bc2,name):
    h,w=rgba.shape[:2]
    linear=np.clip(rgba[:,:,:3],0,1)
    if cutout:
        alpha=np.clip(rgba[:,:,3:4],0,1)
        if not np.isfinite(alpha).all():raise ValueError(f'Invalid alpha in {name}')
        if not force_bc2 and np.all(alpha==1):cutout=False
        else:linear=np.concatenate((linear*alpha,alpha),axis=2)
    if not np.isfinite(linear).all():raise ValueError(f'Non-finite pixels in {name}')
    def dimension(size):return min(4096,max(4,1<<int(round(np.log2(size)))))
    height,width=dimension(h),dimension(w)
    if (height,width)!=(h,w):
        # Resample at texel centers in premultiplied linear space.
        for axis,size in enumerate((height,width)):
            count=linear.shape[axis]
            if count==size:continue
            pos=np.clip((np.arange(size)+.5)*count/size-.5,0,count-1)
            lo=pos.astype(int)
            f=(pos-lo).astype('f').reshape((-1,1,1) if axis==0 else (1,-1,1))
            linear=np.take(linear,lo,axis)*(1-f)+np.take(linear,np.minimum(lo+1,count-1),axis)*f
    data=bytearray(128)
    levels=max(width,height).bit_length()
    struct.pack_into('<4s7I',data,0,b'DDS ',124,0xa1007,height,width,width*height//(1 if cutout else 2),0,levels)
    struct.pack_into('<II4s',data,76,32,4,b'DXT3' if cutout else b'DXT1')
    struct.pack_into('<I',data,108,0x401008)
    for i in range(levels):
        # Downsample premultiplied color to keep matte colors out of the edges.
        color=linear
        if cutout:
            alpha=linear[:,:,3]
            color=linear[:,:,:3]/np.maximum(alpha[:,:,None],1e-8)
            # Extend nearby colors into clear texels before BC compression.
            clear=alpha==0
            for axis,shift in ((0,1),(0,-1),(1,1),(1,-1)):
                take=clear & (np.roll(alpha,shift,axis)>0)
                color[take]=np.roll(color,shift,axis)[take]
                clear[take]=False
        rgb=np.where(color<=.0031308,12.92*color,1.055*color**(1/2.4)-.055)
        data.extend(cutout_blocks(rgb,alpha) if cutout else blocks(rgb))
        h,w=linear.shape[:2]
        if h>1:linear=(linear[::2]+linear[1::2])*.5
        if w>1:linear=(linear[:,::2]+linear[:,1::2])*.5
    return bytes(data)


def surface_color(material,details=None):
    # Follow the active Surface, skipping transparency, normals and masks.
    tree=material.node_tree if material else None
    if not tree:return None,None
    seen=set()
    def visit(socket):
        if not socket.is_linked:
            if socket.type=='RGBA':return None,socket.default_value[:3]
            return None,None
        node=socket.links[0].from_node
        if node in seen:return None,None
        seen.add(node)
        if node.type=='TEX_IMAGE':
            if not node.image:raise ValueError(f'{material.name}: missing image in {node.name}')
            if details is not None:details['texture']=node
            return node.image,None
        if node.type=='RGB':return None,node.outputs[0].default_value[:3]
        if node.type=='BSDF_PRINCIPLED':
            if details is not None:details['shader']=node
            base=visit(node.inputs['Base Color'])
            if base[0] is None and node.inputs['Emission Color'].is_linked and node.inputs['Emission Strength'].default_value>0:
                emission=visit(node.inputs['Emission Color'])
                if emission[0]:
                    if details is not None:details['emission']=True
                    return emission
            return base
        if node.type in ('EMISSION','BSDF_DIFFUSE','BSDF_GLOSSY'):return visit(node.inputs['Color'])
        if node.type=='REROUTE':return visit(node.inputs[0])
        fallback=None
        for pin in node.inputs:
            if pin.enabled and pin.is_linked and pin.type in ('SHADER','RGBA'):
                image,color=visit(pin)
                if image:return image,None
                if color is not None:fallback=color
        return None,fallback
    output=next((n for n in tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    return visit(output.inputs['Surface']) if output else (None,None)


def diffuse_image(material):
    return surface_color(material)[0]


def uses_cutout(material,image):
    """Only treat image alpha as coverage when connected to surface opacity."""
    if not material or not material.node_tree:return False
    seen=set()
    def linked(pin,mask=False):
        for link in pin.links:
            node=link.from_node
            key=(node,mask)
            if key in seen:continue
            seen.add(key)
            if node.type=='TEX_IMAGE':
                if mask and node.image==image and link.from_socket.name=='Alpha':return True
            elif mask:
                if any(linked(i,True) for i in node.inputs if i.is_linked):return True
            elif node.type=='BSDF_PRINCIPLED':
                if linked(node.inputs['Alpha'],True):return True
            elif node.type=='MIX_SHADER':
                if any(l.from_node.type=='BSDF_TRANSPARENT' for s in node.inputs[1:] for l in s.links):
                    if linked(node.inputs[0],True):return True
                if any(linked(i) for i in node.inputs[1:]):return True
            elif node.type in ('REROUTE','ADD_SHADER') and any(linked(i) for i in node.inputs):return True
        return False
    return any(linked(n.inputs['Surface']) for n in material.node_tree.nodes
               if n.type=='OUTPUT_MATERIAL' and n.is_active_output)


def texture_uv(material,mesh,loops,default):
    # Evaluate affine coordinates at corners before the game interpolates them.
    info={}
    surface_color(material,info)
    texture=info.get('texture')
    if not texture or texture.projection!='FLAT':return default
    def coords(pin,depth=0):
        if depth>16:return None
        if not pin.is_linked:
            if depth:return np.asarray(pin.default_value)
            return np.pad(default,[(0,0)]*(default.ndim-1)+[(0,1)])
        link=pin.links[0]
        node=link.from_node
        if node.type=='REROUTE':return coords(node.inputs[0],depth+1)
        if node.type=='UVMAP' or (node.type=='TEX_COORD' and link.from_socket.name=='UV'):
            name=getattr(node,'uv_map','')
            if not name:return np.pad(default,[(0,0)]*(default.ndim-1)+[(0,1)])
            layer=mesh.uv_layers.get(name)
            if not layer:raise ValueError(f'{material.name}: missing UV map {name} on {mesh.name}')
            data=np.empty((len(mesh.loops),2),'f')
            layer.data.foreach_get('uv',data.ravel())
            return np.column_stack((data,np.zeros(len(data))))[loops]
        if node.type=='MAPPING' and node.vector_type in ('POINT','TEXTURE','VECTOR'):
            from mathutils import Euler
            if any(p.is_linked for p in list(node.inputs)[1:]):return None
            v=coords(node.inputs[0],depth+1)
            if v is None:return None
            loc,rot,scale=[np.asarray(p.default_value) for p in list(node.inputs)[1:]]
            matrix=np.asarray(Euler(tuple(rot)).to_matrix())
            if node.vector_type=='TEXTURE':
                return ((v-loc)@matrix)/np.where(scale==0,1,scale)
            return (v*scale)@matrix.T+(loc if node.vector_type=='POINT' else 0)
        if node.type=='VECT_MATH' and node.operation in ('ADD','SUBTRACT','MULTIPLY','SCALE','MULTIPLY_ADD'):
            args=[coords(p,depth+1) for p in node.inputs if p.enabled]
            if any(a is None for a in args):return None
            a,b=args[:2]
            if node.operation=='ADD':return a+b
            if node.operation=='SUBTRACT':return a-b
            return a*b+(args[2] if node.operation=='MULTIPLY_ADD' else 0)
    if not texture.inputs['Vector'].is_linked:return default
    result=coords(texture.inputs['Vector'])
    if result is None:
        print(f'{material.name}: unsupported texture coordinates, using render UV')
        return default
    if not np.isfinite(result).all():raise ValueError(f'{material.name}: invalid texture coordinates')
    return result[...,:2]

    
def add_cloud_sky(course):
    if any(m['role']=='SKY' for m in course['meshes']):return
    from math import pi
    W,H=1024,512
    u=np.arange(W,dtype='f')[None,:]/W
    v=np.arange(H,dtype='f')[:,None]/H
    theta=u*2*pi
    phi=(v-.5)*pi
    y=np.sin(phi)
    mu=np.maximum(0,(np.cos(theta)*.42+np.sin(theta)*.34)*np.cos(phi)+.84*y)
    def ramp(t):
     t=np.clip(t,0,1)
     return t*t*(3-2*t)
    a=ramp((y+.05)/.84)
    rgb=(1-a[:,:,None])*[.80,.94,1]+a[:,:,None]*[.025,.235,.65]
    rgb=rgb+np.zeros((1,W,1),'f')
    rgb*=1-.47*ramp(-y[:,:,None]/.5)
    rng=np.random.default_rng(42)
    def noise(n):
     table=rng.random((n//2+2,n))
     x=u*n;t=v*(n//2)
     i=x.astype(int);j=t.astype(int)
     fx=ramp(x-i);fy=ramp(t-j)
     return (1-fy)*((1-fx)*table[j,i]+fx*table[j,(i+1)%n])+fy*((1-fx)*table[j+1,i]+fx*table[j+1,(i+1)%n])
    cloud=sum(noise(24<<k)*a for k,a in enumerate((.47,.26,.14,.08,.05)))
    cloud=ramp((cloud-.48)*5)*ramp((y+.035)*14)*ramp((.9-y)*3)
    mix=cloud[:,:,None]
    rgb=rgb*(1-mix)+mix*(np.array([.78,.86,.96])+mix*.18)
    rgb+=np.exp((mu-1)*12)[:,:,None]*[.35,.24,.1]
    rgb+=np.exp((mu-.9978)*1200)[:,:,None]*[.95,.8,.55]
    if course.get('night'):
        dusk=ramp((y+.03)/.32)[:,:,None]
        rgb=(1-dusk)*[.046,.031,.083]+dusk*[.003,.008,.032]
        rgb=rgb+cloud[:,:,None]*[.024,.033,.059]
        stars=(rng.random((H,W))>.99955)*ramp(y*6)
        rgb+=stars[:,:,None]*[.36,.41,.56]
    label='Generated night sky' if course.get('night') else 'Generated daylight sky'
    # NativeCourse flips sky V in the stream. DDS row zero is north.
    rgba=np.ones((H,W,4),'f')
    rgba[:,:,:3]=rgb[::-1]*2.**course.get('sky_ev',0.)
    append_sky(course,rgba,label)


def append_sky(course,rgba,label):
    from math import pi
    while label in course['textures']:label+='_'
    U,V=80,36
    vertices=[];faces=[];uv=[]
    for j in range(V+1):
     lat=(j/V-.5)*pi
     for i in range(U+1):
      angle=i*2*pi/U
      vertices.append([3800*np.cos(lat)*np.cos(angle),3800*np.sin(lat),3800*np.cos(lat)*np.sin(angle)])
      uv.append((i/U,.001+.998*j/V))
      if j<V and i<U:
       k=j*(U+1)+i
       faces.extend(((k,k+1,k+U+2),(k,k+U+2,k+U+1)))

    course['textures'][label]=encode_rgba(rgba,False,False,label).hex()
    course['meshes'].append(dict(name=label,role='SKY',dome_radius=3800.,vertices=vertices,
        triangles=faces,uv=np.asarray(uv)[faces].tolist(),materials=[label],
        material_indices=[0]*len(faces),solid_dxt1_blocks=['ffff000000000000']))

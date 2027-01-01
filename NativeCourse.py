"""Standalone PC course serializer. All offsets are local to their owning block."""
import struct
import zlib
from pathlib import Path
import numpy as np

# PC waypoint +0x74, as tested by the original game's navigation debug display.
WAYPOINT_FLAGS={
    0x01:'Sticky',0x20:'Weak Sticky',0x40:'Double Gravity',0x80:'Space Warp',
    0x02:'No Respawning',0x04:'Respawn Forward',0x08:'No Collision',
    0x1000000:'Disable Catch-up',0x2000000:'Disable Stunts',0x4000000:'Disable Boost',
    0x10:'Audio Reverb',0x100:'Ambience 1',0x200:'Ambience 2',0x400:'Ambience 3',0x800:'Snowing'}
WAYPOINT_MASK=sum(WAYPOINT_FLAGS)


def pack(fmt,*values):
    return struct.pack('<'+fmt,*values)


def name_hash(name):
    # SlUtil.hpp sumoHash, unsigned 32-bit Jenkins mix.
    mask=0xffffffff
    state=[0x9e3779b9,0x9e3779b9,0x4c11db7]
    raw=name.encode('utf8')
    for start in range(0,len(raw)+1,12):
        block=raw[start:start+12]
        if len(block)<12:
            state[2]+=len(raw)
            block=block[:8].ljust(8,b'\0')+b'\0'+block[8:].ljust(3,b'\0')
        for i,v in enumerate(struct.unpack('<III',block)):
            state[i]=(state[i]+v)&mask
        for j,shift in enumerate((-13,8,-13,-12,16,-5,-3,10,-15)):
            i=j%3
            x=state[i-1]
            state[i]=((state[i]-x-state[i-2])^(x<<shift if shift>0 else x>>-shift))&mask
    return state[2]


class Block(bytearray):
    def add(self,data,alignment=16):
        self.extend(bytes(-len(self)%alignment))
        offset=len(self)
        self.extend(data)
        return offset

    def put(self,offset,fmt,*args):
        struct.pack_into('<'+fmt,self,offset,*args)

    def string(self,s):
        return self.add(s.encode('utf8')+b'\0',1)

    def pointers(self,items):
        return self.add(pack(str(len(items))+'I',*items),4)


def chunk(tag,data,refs=()):
    def record(kind,body):
        size=(len(body)+143)&~127
        return pack('4sIII',kind,size,len(body),0x44332211)+bytes(body).ljust(size-16,b'\0')
    reloc=tag+b''.join(pack('II',1,i) for i in refs)+bytes(8)
    return record(tag,data)+record(b'RELO',reloc)


def bounds_padding(values):
    # Blender +/- X, Y, Z pairs to PC low/high distances (X, Z, -Y).
    pad=np.asarray(values,dtype=float)
    if pad.shape!=(6,) or not np.isfinite(pad).all() or np.any((pad<0)|(pad>500)):
        raise ValueError('Expected six bounds margins from 0 to 500')
    return pad[[0,4,3]],pad[[1,5,2]]


def drift_entries(nodes,routes,angle):
    """Find bend entries by distance along the racing line, independent of waypoint density."""
    if not 5<=angle<=90:raise ValueError('CPU drift angle must be 5 to 90 degrees')
    entries=[]
    main_count=len(routes[0])
    for r,route in enumerate(routes):
        p=nodes[route]
        lengths=np.linalg.norm(np.roll(p,-1,axis=0)-p,axis=1)
        arc=np.r_[0.,np.cumsum(lengths)]
        span=min(50.,arc[-1]/12)
        def sample(offset):
            d=(arc[:-1]+offset)%arc[-1]
            return np.column_stack([np.interp(d,arc,np.r_[p[:,i],p[0,i]]) for i in (0,2)])
        a=sample(0)-sample(-span)
        b=sample(span)-sample(0)
        turn=np.degrees(np.arctan2(a[:,0]*b[:,1]-a[:,1]*b[:,0],(a*b).sum(1)))
        bends=np.where(abs(turn)>=angle,np.sign(turn),0)
        last=-np.inf
        for j in np.flatnonzero((bends!=0)&(bends!=np.roll(bends,1))):
            k=max(0,int(np.searchsorted(arc,arc[j]-span*.45)))
            if r and route[k]<main_count:k=j
            if r and route[k]<main_count:continue
            if arc[k]<span or arc[-1]-arc[k]<span or arc[k]-last<span:continue
            entries.append((route[k],route[(k+1)%len(route)]))
            last=arc[k]
    return entries


def manual_entries(markers,nodes,outgoing,width):
    """Project onto real 3D racing links, including alternate routes and the lap seam."""
    if not markers:return []
    links=[(i,j) for i,edges in enumerate(outgoing) for j in edges]
    a,b=np.asarray(links).T
    delta=nodes[b]-nodes[a]
    squared=np.sum(delta*delta,axis=1)
    entries=[]
    used=set()
    for name,position in markers:
        p=np.asarray(position,float)
        if p.shape!=(3,) or not np.isfinite(p).all():raise ValueError(f'Invalid drift position for {name}')
        t=np.clip(np.sum((p-nodes[a])*delta,axis=1)/squared,0,1)
        error=np.linalg.norm(nodes[a]+delta*t[:,None]-p,axis=1)
        k=int(np.argmin(error))
        if error[k]>width:raise ValueError(f'Move {name} closer to the racing line')
        i,j=links[k]
        if t[k]>=1-1e-5:
            i=j
            j=next(iter(outgoing[i]))
            fraction=0.
        else:fraction=float(t[k]) if t[k]>1e-5 else 0.
        key=(i,j,round(fraction,5))
        if key in used:raise ValueError(f'Move or delete overlapping drift marker {name}')
        used.add(key)
        entries.append((i,j,fraction))
    return entries


def atmosphere_mix(progress,zones):
    mix={key:(0.,0) for key in ('fog','bloom','exposure','snow')}
    for zone in zones:
        begin,span,fade,keys=zone[:4]
        offset=(progress-begin)%100
        if offset>=span:continue
        factor=min(1.,offset/fade,(span-offset)/fade) if fade else 1.
        for key in keys:
            if factor>mix[key][0]:mix[key]=(factor,zone[4] if len(zone)>4 else 1)
    return mix

def navigation(course):
    points=np.asarray(course['route'],float)
    count=len(points)
    width=course['width']
    if not 3<=count<=65535 or points.shape!=(count,3) or not np.isfinite(points).all():
        raise ValueError('Provide a closed route with 3 to 65535 finite points')
    if not 0<width<=500:raise ValueError('Invalid route width')
    # PC v8 stores the link at its starting cross section. Offset 124
    # references the NEXT section in racing-line order, including at the seam.
    steps=np.roll(points,-1,axis=0)-points
    lengths=np.linalg.norm(steps,axis=1)
    if lengths.min()<1e-5:raise ValueError('Route contains overlapping waypoints')
    dirs=steps/lengths[:,None]
    normal=dirs+np.roll(dirs,1,axis=0)
    norm=np.linalg.norm(normal,axis=1)
    if norm.min()<1e-5:raise ValueError('Remove a reversing spike from the route')
    normal/=norm[:,None]
    right=np.cross(normal,[0,1,0])
    scale=np.linalg.norm(right,axis=1)
    if scale.min()<1e-5 or np.max(np.abs(dirs[:,1]))>.99999:
        raise ValueError('Vertical waypoint links are unsupported')
    right/=scale[:,None]
    up=np.cross(right,normal)
    dist=np.r_[0.,np.cumsum(lengths[:-1])]
    total=lengths.sum()
    # PC navigation extents enclose both link endpoints, including outer bends.
    widths=np.asarray(course.get('progress_widths',np.full(count,width)),float)
    if widths.shape!=(count,) or not np.isfinite(widths).all() or np.any((widths<=0)|(widths>500)):
        raise ValueError('Expected one valid tracking width per main waypoint')
    half_extent=np.abs(right)*(widths[:,None]*.5)
    lo,hi=(points-half_extent).min(0),(points+half_extent).max(0)
    branch=course.get('branch')
    routes=[list(range(count))]
    nodes=points
    distances=dist
    exclusions=[]
    for fork in ([branch,*branch.get('others',[])] if branch else []):
        split,merge=fork['split'],fork['merge']
        extra=np.asarray(fork['points'],float)
        if not (0<split<merge<count and len(extra) and extra.shape==(len(extra),3)
                and np.isfinite(extra).all() and len(extra)+len(nodes)<=65535):
            raise ValueError('Place each open alternate route between two main waypoints away from the finish')
        if any(split<=b and merge>=a for a,b in exclusions):
            raise ValueError('Alternate routes need separate split and merge sections on the main loop')
        exclusions.append((split,merge))
        base=len(nodes)
        nodes=np.vstack((nodes,extra))
        routes.append(list(range(split+1))+list(range(base,len(nodes)))+list(range(merge,count)))
        span=np.vstack((points[split],extra,points[merge]))
        cum=np.cumsum(np.linalg.norm(np.diff(span,axis=0),axis=1))
        if np.min(np.diff(np.r_[0.,cum]))<1e-5:raise ValueError('Duplicate alternate waypoint')
        distances=np.r_[distances,dist[split]+cum[:-1]/cum[-1]*(dist[merge]-dist[split])]
        lo=np.minimum(lo,extra.min(0)-[width/2,0,width/2])
        hi=np.maximum(hi,extra.max(0)+[width/2,0,width/2])
        if total-dist[merge]<min(20.,total/24.)*4:raise ValueError('Merge before the starting grid')
    physics=course.get('waypoint_physics',[0]*len(nodes))
    if len(physics)!=len(nodes) or any(not isinstance(flag,(int,np.integer)) or int(flag)&~WAYPOINT_MASK for flag in physics):
        raise ValueError('Invalid waypoint physics settings')
    b=Block(224)
    way=b.add(bytes(len(nodes)*176))
    line=b.add(bytes(32*len(routes)))
    b.put(0,'II',name_hash('track.NavData'),8)
    b.put(24,'II',len(nodes),len(routes))
    b.put(68,'II',way,line)
    b.put(100,'6fIf',total,lo[1],lo[0],lo[2],hi[0],hi[2],0,hi[1])
    for pos in (132,148,164):b.put(pos,"I",name_hash("Default"))
    weather=course.get('weather')
    effects=(('fog','Mist'),('bloom','Radiance'),('exposure','Eclipse'))
    if weather:
        for slot,(key,label) in enumerate(effects):
            if key in weather['zoned']:
                for index in range(1,weather.get('count',1)+1):
                    b.put(132+16*slot+4*index,'I',name_hash(label if index==1 else label+str(index)))
    incoming=[[] for _ in nodes]
    outgoing=[{} for _ in nodes]
    tables=[]
    for r,route in enumerate(routes):
        seg=b.add(bytes(64*len(route)))
        tables.append(seg)
        path=nodes[route]
        delta=np.roll(path,-1,axis=0)-path
        size=np.linalg.norm(delta,axis=1)
        direction=delta/size[:,None]
        tangent=direction+np.roll(direction,1,axis=0)
        if np.any(np.linalg.norm(tangent,axis=1)<1e-5):raise ValueError('Reversing spike on alternate route')
        tangent/=np.linalg.norm(tangent,axis=1)[:,None]
        side=np.cross(tangent,[0,1,0])
        if np.any(np.linalg.norm(side,axis=1)<1e-5):raise ValueError('Vertical alternate link')
        side/=np.linalg.norm(side,axis=1)[:,None]
        b.put(line+32*r,'4If',len(route),seg,1,15 if not r else 31,size.sum())
        for j,i in enumerate(route):
            dst=route[(j+1)%len(route)]
            edge=outgoing[i].setdefault(dst,(direction[j],tangent[j],side[j],size[j],[]))
            edge[-1].append((r,j))
    extra_widths=course.get('branch_widths')
    if extra_widths is not None:
        extra_widths=np.asarray(extra_widths,float)
        if extra_widths.shape!=(len(nodes)-count,) or not np.all((extra_widths>0)&(extra_widths<=500)):
            raise ValueError('Invalid alternate tracking widths')
    for i,edges in enumerate(outgoing):
        w=way+i*176
        start=b.add(bytes(160*len(edges)))
        point=nodes[i]
        b.put(w,'3f',*point)
        b.put(w+48,'64s',f'Waypoint{i}'.encode())
        b.put(w+112,'fI',distances[i],0x111000|int(physics[i]))
        b.put(w+124,'I4xI',len(edges),start)
        b.put(w+156,'III',255,255,255)
        if weather:
            progress=100*distances[i]/total
            mix=atmosphere_mix(progress,weather['zones'])
            for slot,(key,_) in enumerate(effects):
                factor,index=mix[key]
                level=round(255*factor)
                weights=[255-level,0,0,0]
                weights[index]+=level
                b.put(w+156+4*slot,'4B',*weights)
            if weather['snow'] is not None:
                levels=weather['snow']
                factor,index=mix['snow']
                amount=levels[0]*(1-factor)+levels[index]*factor
                flags=(0x111000|int(physics[i])) & ~0x800
                b.put(w+116,'I',flags | (0x800 if amount>=1 else 0))
                b.put(w+152,'f',amount)
        for k,(dst,(direction,tangent,side,size,refs)) in enumerate(edges.items()):
            if not k:b.put(w+16,'3f4x3f',*direction,*np.cross(side,tangent))
            link=start+k*160
            incoming[dst].append(link)
            span_width=widths[i] if i<count else (width if extra_widths is None else extra_widths[i-count])
            half=side*span_width/2
            low,high=course.get('ai_limits',{}).get(f'{i}/{dst}',(.2,.8))
            if not 0<=low<.5<high<=1:raise ValueError('Invalid AI lane limits')
            if branch and 'progress_widths' in course:
                lo=np.minimum(lo,point-np.abs(half))
                hi=np.maximum(hi,point+np.abs(half))
            for j,v in enumerate((direction,point+half,point-half,point+half*(2*low-1),point+half*(2*high-1),tangent)):
                b.put(link+16*j,'3f',*v)
            cross=b.add(b''.join(pack('3f4x',*(point+half*t)) for t in np.linspace(-1,1,6)))
            ref=b.add(b''.join(pack('II8x',line+32*r,j) for r,j in refs))
            b.put(link+96,'f12x2f2I2f6I',tangent@point,low,high,w,way+dst*176,size,span_width,6,cross,0,ref,len(refs),0)
            for r,j in refs:
                b.put(tables[r]+64*j,'3f4x3f4x2fIfI2f',*point,*point,.5,.5,link,size,0,0.,1.)
    if branch and 'progress_widths' in course:
        b.put(100,'6fIf',total,lo[1],lo[0],lo[2],hi[0],hi[2],0,hi[1])
    if 'nav_padding' in course or 'nav_extra' in course:
        down,upper_pad=bounds_padding(course.get('nav_padding',[0]*5+[course.get('nav_extra',0)]))
        low,high=lo-down,hi+upper_pad
        b.put(104,'5f',low[1],low[0],low[2],high[0],high[2])
        b.put(128,'f',high[1])
    for i,links in enumerate(incoming):
        b.put(way+i*176+120,'I',len(links))
        b.put(way+i*176+128,'I',b.pointers(links))
    # Type 1 line, eight staggered type 4 slots and ordered type 3 gates.
    # Marker offsets belong to the waypoint at the start of the segment.
    gates=int(course.get('checkpoints',3))
    if not 2<=gates<=5:raise ValueError('Use 2 to 5 checkpoint gates')
    specs=[(1,0,0.,0.)]
    spacing=min(20.,total/24.)
    for slot in range(8):
        offset=spacing*(.55+slot//2+.18*(slot%2))
        specs.append((4,slot+1,total-offset,(.2 if slot%2 else -.2)*width))
    blocked=[]
    for a,b_end in sorted(exclusions):
        lower,upper=dist[a-1],dist[min(count-1,b_end+1)]
        if blocked and lower<=blocked[-1][1]:blocked[-1]=(blocked[-1][0],upper)
        else:blocked.append((lower,upper))
    shared=total-sum(end-start for start,end in blocked)
    for k in range(1,gates+1):
        distance=shared*k/(gates+1)
        for start,end in blocked:
            if distance>=start:distance+=end-start
        specs.append((3,k,distance,0.))
    drift=[]
    if 'manual_drift' in course:
        drift=manual_entries(course['manual_drift'],nodes,outgoing,width)
    elif course.get('cpu_drift_angle'):
        drift=[(i,j,0.) for i,j in drift_entries(nodes,routes,course['cpu_drift_angle'])]
    markers=b.add(bytes((len(specs)+len(drift))*96))
    b.put(32,'I',len(specs)+len(drift))
    b.put(76,'I',markers)
    attached={}
    grid=course.get('start_grid')
    if grid is not None and len(grid)!=8:raise ValueError('Custom start grid needs exactly eight slots')
    for i,(kind,value,distance,lateral) in enumerate(specs):
        source=int(np.searchsorted(dist,distance,side='right'))-1
        dest=(source+1)%count
        t=(distance-dist[source])/lengths[source]
        # Interpolate both edges along the road, including elevation changes.
        side=(1-t)*right[source]+t*right[dest]
        side/=np.linalg.norm(side)
        direction=np.cross(up[source],side)
        direction/=np.linalg.norm(direction)
        point=points[source]+dirs[source]*(distance-dist[source])+side*lateral
        if kind==4 and grid is not None:
            point,direction=np.asarray(grid[value-1],float)
            if not np.isfinite([point,direction]).all() or np.linalg.norm(direction)<1e-6:
                raise ValueError(f'Invalid transform on grid slot {value}')
            direction=direction/np.linalg.norm(direction)
            # Project onto the nearest main link in 3D, including the closing link.
            along=np.clip(np.sum((point-points)*dirs,axis=1),0,lengths)
            source=int(np.argmin(np.linalg.norm(points+dirs*along[:,None]-point,axis=1)))
            distance=dist[source]+along[source]
            if distance>=total:source,distance=0,0.
            side=np.cross(direction,up[source])
            if np.linalg.norm(side)<1e-5:raise ValueError(f'Grid {value} points vertically. Rotate its arrow along the road.')
            side/=np.linalg.norm(side)
        if kind==4 and any(a<=source<end for a,end in exclusions):
            raise ValueError('Move the starting grid onto a shared road')
        w=way+source*176
        at=markers+i*96
        marker_width=width if kind==4 else (1-t)*widths[source]+t*widths[dest]
        b.put(at,'3f4x3f4x3f4xIfIIfIfI',*point,*direction,*np.cross(side,direction),
              kind,.75*marker_width,w,value,distance,0,.65,0)
        attached.setdefault(w,[]).append(at)
    for i,(source,dest,fraction) in enumerate(drift,len(specs)):
        direction,tangent,side,_,_=outgoing[source][dest]
        w=way+source*176
        at=markers+i*96
        position=nodes[source]+fraction*(nodes[dest]-nodes[source])
        distance=distances[source]+fraction*((distances[dest] if dest else total)-distances[source])
        b.put(at,'3f4x3f4x3f4xIfIIfIfI',*position,*direction,*np.cross(side,direction),
              5,.75*width,w,0,distance,0,.65,0)
        attached.setdefault(w,[]).append(at)
    for w,items in attached.items():
        b.put(w+144,'II',b.pointers(items),len(items))
    return b


def dds(block):
    header=Block(128)
    header.put(0,'4s5I',b'DDS ',124,0x81007,4,4,8)
    header.put(76,'II4s',32,4,b'DXT1')
    header.put(108,'I',0x1000)
    return header+block


def batches(course, effects=False):
    import hashlib
    seen=set()
    # Labels resolve to immutable DDS data for the duration of this export.
    textures=course.get('textures',{})
    decoded={}
    for mesh in course['meshes']:
        if mesh.get('environment'):
            from .Environment import draws
            yield from draws(mesh)
            continue
        if mesh['role'] in ('COLLISION','WALL_COLLISION','RESET'):continue
        xyz=np.asarray(mesh['vertices'])
        faces=np.asarray(mesh['triangles'])
        uv=np.asarray(mesh['uv']) if mesh['uv'] is not None else xyz[faces][:,:,[0,2]]/8
        if mesh['role']=='SKY':
            uv=uv.copy()
            uv[:,:,1]=1-uv[:,:,1]
        tints=np.frombuffer(bytes.fromhex(mesh['tints']),'u1').reshape(len(faces),3,3) if mesh.get('tints') else None
        corners=np.frombuffer(bytes.fromhex(mesh['corner_normals']),'<f2').reshape(len(faces),3,3) if mesh.get('corner_normals') else None
        mats=np.asarray(mesh['material_indices'])
        alpha=np.frombuffer(bytes.fromhex(mesh['alpha']),'u1').reshape(faces.shape) if mesh.get('alpha') else None
        for m in np.unique(mats):
            blend=m in mesh.get('blend_slots',())
            if blend and course.get('caster_pass'):continue
            indices=np.flatnonzero(mats==m)
            label=mesh['materials'][m]
            effect=None
            if effects and mesh.get('effects'):
                effect=mesh['effects'][m]
                if effect and blend:
                    raise ValueError(f'{label}: GSSAR material effects require an opaque material')
            image=textures.get(label)
            if image:
                if label not in decoded:
                    color=bytes.fromhex(image)
                    decoded[label]=(color,hashlib.sha256(color).digest())
                color,color_key=decoded[label]
            else:
                # Solid colors can differ between meshes with the same label.
                color=bytes(dds(bytes.fromhex(mesh['solid_dxt1_blocks'][m])))
                color_key=hashlib.sha256(color).digest()
            for start in range(0,len(indices),21845):
                ids=indices[start:start+21845]
                pts=xyz[faces[ids]]
                normals=np.cross(pts[:,1]-pts[:,0],pts[:,2]-pts[:,0])
                lengths=np.linalg.norm(normals,axis=1)
                valid=lengths>1e-8
                if blend:valid&=alpha[ids].any(axis=1)
                if not valid.any():continue
                normals=normals[valid]
                normals/=lengths[valid,None]
                shading=np.repeat(normals[:,None,:],3,1)
                if corners is not None:
                    source=corners[ids][valid]
                    lengths=np.linalg.norm(source.astype('f'),axis=2,keepdims=True)
                    shading=np.where(abs(lengths-1)<.01,source,shading)
                rows=np.concatenate((pts[valid],shading,uv[ids][valid]),axis=2)
                if tints is not None:rows=np.concatenate((rows,tints[ids][valid]),axis=2)
                if blend:
                    if tints is None:rows=np.concatenate((rows,np.full_like(shading,255)),axis=2)
                    rows=np.concatenate((rows,alpha[ids][valid,:,None]),axis=2)
                rows=rows.reshape(-1,rows.shape[-1]).astype('<f4')
                if not np.isfinite(rows).all():raise ValueError('Non-finite mesh data in '+mesh['name'])
                # Some imports contain coincident visible copies with different
                # collision roles. Only collapse identical draws within this tree.
                key=(rows.shape,hashlib.sha256(rows.tobytes()).digest(),color_key,tuple(effect or ()))
                if key in seen:continue
                seen.add(key)
                if course.get('motion_slots') is not None:
                    slots=course['motion_slots']
                    weights=None
                    if mesh.get('skin'):
                        packed=np.frombuffer(bytes.fromhex(mesh['skin']['weights']),'u1').reshape(-1,8)
                        weights=packed[faces[ids][valid]].reshape(-1,8)
                    yield rows,color,slots.index(int(m)) if int(m) in slots else 255,weights,effect
                elif effect:yield rows,color,effect
                else:yield rows,color


def apply_effect(cpu,material,effect):
    # PC window glow and single-texture specular layers. The diffuse DDS stays intact.
    kind,*params=effect
    if cpu[material+100]:
        raise ValueError('GSSAR material effects require opaque textures')
    if kind=='GLOW':
        shader,layers=0x10000a,[(1,1),(2,0x26)]
        values=(4.,0.,*params)
    elif kind=='GLOW_METAL':
        # PC opaque emissive/specular layout: colour at 3, specular at 6, exponent at 9.
        shader,layers=0x2020007,[(2,0x36),(4,0x96066)]
        values=(4.,0.,1.,*params,.8)
        cpu.put(material+68,'I',0xa6000)
    elif kind=='METAL':
        shader,layers=0x120003,[(4,0x66036)]
        values=(4.,0.,1.,*params)
    else:
        raise ValueError('Unknown GSSAR material effect')
    label=kind+'_%08x'%material
    cpu.put(material+4,'4I',shader,name_hash(label),len(values),cpu.add(pack(f'{len(values)}f',*values),4))
    cpu.put(material+124,'I',cpu.string(label))
    for slot,code in layers:
        cpu.put(material+20+4*slot,'I',1)
        cpu.put(material+44+4*slot,'I',cpu.add(pack('I',code),4))


def diffuse_material(cpu,gpu,color,resources,sky=False,tinted=False,blend=False):
    """PC single diffuse texture. Shader setup reads layer0[count-1] on load."""
    label=('SKY_%08x' if sky else 'Tint_%08x' if tinted else 'Diffuse_%08x')%zlib.crc32(color)
    # PC initialization mutates both the material and its texture binding.
    # Only the DDS resource is shared across primitives of the same color.
    resource_key=(bool(sky),color)
    if resource_key not in resources:
        resources[resource_key]=cpu.add(pack('4I',cpu.string(label+'.dds'),0,gpu.add(color),0))
    resource=resources[resource_key]
    texture=cpu.add(pack('4If',0x85,resource,0,0,1.))
    material=cpu.add(bytes(128))
    floats=cpu.add(pack('3f',4.,0.,1.),4)
    # Original PC tree cutouts use BC2, blend 1 and a 0x2001 diffuse layer.
    cutout=color[84:88]==b'DXT3'
    layer=cpu.add(pack('I',0x2001 if cutout or blend else 0x26001),4)
    cpu.put(material+100,'I',2 if blend else int(cutout))
    cpu.put(material+4,'5I',0x100002,name_hash(label),3,floats,1)
    cpu.put(material+44,'I',layer)
    cpu.put(material+68,'I',0x26000)
    cpu.put(material+80,'I',0x100)
    cpu.put(material+104,'I',0xa0000)
    cpu.put(material+116,'III',1,cpu.pointers([texture]),cpu.string(label))
    if sky:
        if cutout:raise ValueError('Use an opaque image on the sky dome')
        cpu.put(texture,'I',0x80)
        cpu.put(material+4,'II',0x10000a,0xb98ff3d4)
        cpu.put(material+24,'I',1)
        cpu.put(material+48,'I',cpu.add(pack('I',1),4))
        cpu.put(material+104,'I',0x10000)
    return material


def vertex_bytes(rows):
    # D3DDECLTYPE_FLOAT3, FLOAT16_4, D3DCOLOR, FLOAT16_2.
    if np.max(np.abs(rows[:,6:]))>65504:raise ValueError('UVs exceed PC half-float range')
    data=np.empty(len(rows),dtype=[('xyz','<3f4'),('normal','<4f2'),('color','<u4'),('uv','<2f2')])
    data['xyz']=rows[:,:3]
    data['normal'][:,:3]=rows[:,3:6]
    data['normal'][:,3]=1
    data['color']=0xffffffff
    if rows.shape[1]>=11:
        rgb=rows[:,8:11].astype('<u4')
        opacity=rows[:,11].astype('<u4')<<24 if rows.shape[1]==12 else 0xff000000
        data['color']=opacity|(rgb[:,0]<<16)|(rgb[:,1]<<8)|rgb[:,2]
    data['uv']=rows[:,6:8]
    return data.tobytes()


TREE_NAME='g_common_root_0'
STREAM_SIZE=0x38


def static_tree(cpu,name,mesh=True):
    # PC v8 has non-null offsets even for empty arrays. An offset of zero
    # redirects a relative pointer into the forest header during loading.
    tree=cpu.add(bytes(100),4)
    branch_table=cpu.add(bytes(4),4)
    branch=cpu.add(bytes(24 if mesh else 20),4)
    cpu.put(branch_table,'I',branch)
    cpu.put(tree,'7I',0,name_hash(name),1,branch_table,cpu.add(pack('4f',0,0,0,1)),
            cpu.add(pack('4f',0,0,0,1)),cpu.add(pack('4f',1,1,1,1)))
    empty=cpu.add(bytes(16))
    for k in (36,44,52,60,68,72,80,88,96):cpu.put(tree+k,'I',empty)
    cpu.put(branch,'4h3I',-1,-1,-1,8 if mesh else 0,name_hash(name),cpu.string(name),0)
    return tree,branch


SKY_NAME='g_skydome_root_0'


DAYLIGHT_ROTATION=(-.34,-.30,-.24,.86)


def offset_casters(rows,distance):
    # Translate the entire proxy along the assumed local -Z light axis.
    # Per-face offsets would open seams between neighboring triangles.
    if not distance:return rows
    if not np.isfinite(distance) or not 0<=distance<=1:
        raise ValueError('Shadow offset must be between zero and one game unit')
    q=np.asarray(DAYLIGHT_ROTATION)
    x,y,z,w=q/np.linalg.norm(q)
    axis=np.array([2*(x*z+w*y),2*(y*z-w*x),1-2*(x*x+y*y)])
    shifted=rows.copy()
    shifted[:,:3]-=distance*axis
    return shifted


def add_daylight(cpu,tree,root,strength=1.,lamps=()):
    # PC type 3 lights are children of the common root. Each 64-byte
    # record ends in an animation index, intensity and linear RGB.
    children=[root]
    lights=[]
    rotations=[0.,0.,0.,1.]
    cpu.put(root+2,'h',1)
    for i,(label,quat,power,tint) in enumerate((
        ('mainShadowLight',DAYLIGHT_ROTATION,.52,(1.,.945,.84)),
        ('normalMapDetail',(.54,.79,.17,.13),.18,(.78,.9,1.))),1):
        children.append(cpu.add(pack('4h3I',0,-1,2 if i==1 else -1,0,name_hash(label),cpu.string(label),0),4))
        rotations.extend(np.array(quat)/np.linalg.norm(quat))
        lights.append(cpu.add(pack('IffI4f4I4f',3,0.,0.,0,0.,0.,0.,1.,int(i==1),i,0,0,power*strength,*tint)))
    positions=bytearray(pack('4f',0,0,0,1)*3)
    for pos,color,power,radius in lamps:
        ix=len(children)
        label=f'lampPost_{ix}'
        cpu.put(children[-1]+4,'h',ix)
        children.append(cpu.add(pack('4h3I',0,-1,-1,0,name_hash(label),cpu.string(label),0),4))
        positions.extend(pack('4f',*pos,1))
        rotations.extend((0,0,0,1))
        lights.append(cpu.add(pack('IffI4f4I4f',5,radius,1/(.75*radius),1,0.,0.,0.,1.,0,ix,0,0,power,*color)))
    count=len(children)
    cpu.put(tree+8,'5I',count,cpu.pointers(children),cpu.add(positions),
            cpu.add(pack(f'{4*count}f',*rotations)),cpu.add(pack('4f',1,1,1,1)*count))
    cpu.put(tree+40,'2I',len(lights),cpu.pointers(lights))



def cluster_caster(rows,cell):
    # Approximate opaque silhouettes with a world-aligned grid. Using the
    # same grid across batches keeps their shared edges coincident.
    triangles=rows.reshape(-1,3,rows.shape[1]).copy()
    xyz=triangles[:,:,:3]
    xyz[:]=np.rint(xyz/cell)*cell
    a,b,c=xyz.transpose(1,0,2)
    normals=np.cross(b-a,c-a)
    lengths=np.linalg.norm(normals,axis=1)
    valid=lengths>1e-8
    if not valid.any():return rows
    triangles=triangles[valid]
    triangles[:,:,3:6]=(normals[valid]/lengths[valid,None])[:,None,:]
    return triangles.reshape(-1,rows.shape[1])


def caster_stream(cpu,gpu,resources,rows,color):
    # PC opaque casters use position, half normal and color. Cutouts
    # substitute UV for color and keep an independent alpha texture.
    alpha=color[84:88]==b'DXT3'
    tail=(15,5) if alpha else (4,10)
    decl=b''.join(pack('HH4B',*el) for el in [
        (0,0,2,0,0,0),(0,12,16,0,3,0),(0,20,tail[0],0,tail[1],0),(255,0,17,0,0,0)])
    packed=np.frombuffer(vertex_bytes(rows),'u1').reshape(-1,28)
    vertices=np.column_stack((packed[:,:20],packed[:,24:] if alpha else packed[:,20:24]))
    # Weld only identical complete vertices, retaining winding and UV seams.
    verts,ids=np.unique(vertices.view('V24').ravel(),return_inverse=True)
    ix=gpu.add(ids.astype('<u2').tobytes())
    stream=cpu.add(bytes(STREAM_SIZE),4)
    cpu.put(stream,'10I',cpu.add(decl,4),0,0,24,len(verts),gpu.add(verts.tobytes()),0,0,0,19 if alpha else 11)
    if alpha:
        mat=diffuse_material(cpu,gpu,color,resources)
        cpu.put(mat+4,'I',67)
        cpu.put(mat+12,'II',5,cpu.add(pack('5f',0,0,0,30.,1.),4))
        cpu.put(mat+36,'I',1)
        cpu.put(mat+60,'I',cpu.add(pack('I',0x36006),4))
        cpu.put(mat+68,'I',0x46000)
        cpu.put(mat+80,'I',0)
    else:
        mat=cpu.add(bytes(128))
        floats=cpu.add(pack('5f',4.,0.,1.,0.,0.),4)
        cpu.put(mat+4,'5I',0x2000052,name_hash('Caster'),5,floats,1)
        cpu.put(mat+44,'I',cpu.add(pack('I',0x26026),4))
        cpu.put(mat+80,'I',256)
        cpu.put(mat+120,'II',floats,cpu.string('Caster'))
    cpu.put(mat+104,'I',0x20a0000)
    return stream,ix,mat


def local_casters(course):
    # Bound the static caster set once, independently of camera position.
    # Preserve complete triangles and all attributes across partition edges.
    route=np.asarray(course['route'],float)
    if course.get('branch'):
        route=np.vstack([route,course['branch']['points']]+[f['points'] for f in course['branch'].get('others',[])])
    margin=max(300.,float(course.get('width',0))*4)
    low,high=route.min(0)-margin,route.max(0)+margin
    for rows,color in batches(course):
        tri=rows.reshape(-1,3,rows.shape[1])
        xyz=tri[:,:,:3]
        keep=np.all((xyz.max(1)>=low)&(xyz.min(1)<=high),axis=1)
        centers=xyz.mean(1)
        pending=[np.flatnonzero(keep)]
        while pending:
            ids=pending.pop()
            if not len(ids):continue
            span=np.ptp(centers[ids],axis=0)
            axis=int(span.argmax())
            if span[axis]>320 and len(ids)>32:
                mid=(centers[ids,axis].max()+centers[ids,axis].min())*.5
                left=centers[ids,axis]<mid
                if left.any() and not left.all():
                    pending.extend((ids[~left],ids[left]))
                    continue
            yield tri[ids].reshape(-1,rows.shape[1]),color


def motion_name(index):
    return f'GSSAR_prop_{index:04d}'

def animation(cpu,n,count,streams,scalar_count,uv=0,step_uv=()):
    # Type 1 uses a cubic per component and interval. A linear segment for
    # every frame reproduces Blender's evaluated curves at the PC sample rate.
    masks=[0]*(((count+uv)*4+scalar_count+31)//32)
    keys=pack('HH',n,n)+np.arange(1,n+1,dtype='<u2').tobytes()
    data=bytearray()
    directory=bytearray()
    for bit,values in sorted(streams.items()):
        if not np.isfinite(values).all():raise ValueError('Nonfinite animation key')
        masks[bit//32]|=1<<(bit%32)
        if values.ndim==1:
            directory.extend(pack('HH',n,len(values))+values.tobytes())
            continue
        directory.extend(keys)
        coeff=np.zeros((*values.shape,4),dtype='<f4')
        coeff[:,:,3]=values
        # Hold sheet offsets until the next sample to avoid sliding between cells.
        if bit<4*count or bit%4 or bit//4-count not in step_uv:
            coeff[:-1,:,2]=np.diff(values,axis=0)
        data.extend(coeff.tobytes())
    header=pack('6I',1,n,count,uv,scalar_count,0)+bytes(count*8)
    ptr=cpu.add(header+pack(str(len(masks))+'I',*masks)+directory)
    cpu.put(ptr+20,'I',cpu.add(data))
    return ptr


def write_skin(cpu,tree,branch,mesh,skin):
    names=skin['names']
    parents=skin['parents']
    count=len(names)
    children=[[] for _ in range(count+1)]
    for i,parent in enumerate(parents,1):children[parent].append(i)
    branches=[branch]
    for name in names:
        branches.append(cpu.add(pack('4h3I',0,-1,-1,0,name_hash(name),cpu.string(name),0),4))
    for parent,ids in enumerate(children):
        if ids:cpu.put(branches[parent]+2,'h',ids[0])
        for i,k in enumerate(ids):
            cpu.put(branches[k],'h',parent)
            cpu.put(branches[k]+4,'h',ids[i+1] if i+1<len(ids) else -1)
    bind=np.array([[0,0,0,0,0,0,1,1,1,1]]+skin['bind'],dtype='<f4')
    ones=np.ones((count+1,1),dtype='<f4')
    cpu.put(tree+8,'5I',count+1,cpu.pointers(branches),
            cpu.add(np.hstack((bind[:,:3],ones)).tobytes()),cpu.add(bind[:,3:7].tobytes()),
            cpu.add(np.hstack((bind[:,7:],ones)).tobytes()))
    cpu.put(mesh+24,'3I',count,cpu.pointers(list(range(1,count+1))),
            cpu.add(np.asarray(skin['inverse'],dtype='<f4').tobytes()))


def attach_boxes(cpu,tree,branch,prop,index):
    # All shapes are siblings under one animated root and one race locator.
    points=np.asarray(prop['vertices'],dtype='<f4')
    low,high=points.min(axis=0),points.max(axis=0)
    base_half=(high-low)*.5
    base_center=low+base_half
    settings=[prop,*prop.get('extra_boxes',[])]
    if len(settings)>32767:raise ValueError('Too many collision branches')
    children=[]
    shapes=[]
    poses=[]
    for i,box in enumerate(settings,1):
        scale=np.asarray(box.get('box_scale',[1,1,1]),dtype='<f4')
        offset=np.asarray(box.get('box_offset',[0,0,0]),dtype='<f4')
        if scale.shape!=(3,) or offset.shape!=(3,):
            raise ValueError(prop['name']+': expected three hitbox scale and offset values.')
        center=base_center+offset
        half=base_half*scale
        radius=float(np.linalg.norm(half))
        if prop.get('skin') or not np.isfinite(radius) or not np.isfinite(center).all() or min(half)<=0:
            raise ValueError(f"{prop['name']}: hitbox {i} needs positive thickness on all axes.")
        name=f'_collision_{index}' if i==1 else f'_collision_{index}_{i}'
        sibling=i+1 if i<len(settings) else -1
        children.append(cpu.add(pack('4h3I',0,-1,sibling,0,name_hash(name),cpu.string(name),0),4))
        shapes.append(pack('24fIHHII',*np.eye(4).ravel(),*half,1,*center,radius,0x556f6d98,2,i,0,0))
        poses.append(np.array([*center,0,0,0,1,1,1,1],dtype='<f4'))
    count=len(children)+1
    cpu.put(branch+2,'h',1)
    positions=pack('4f',0,0,0,1)+b''.join(pack('4f',*pose[:3],1) for pose in poses)
    cpu.put(tree+8,'5I',count,cpu.pointers([branch,*children]),cpu.add(positions),
            cpu.add(pack('4f',0,0,0,1)*count),cpu.add(pack('4f',1,1,1,1)*count))
    cpu.put(tree+32,'2I',len(shapes),cpu.pointers([cpu.add(shape) for shape in shapes]))
    return poses


def write_motion(cpu,tree,prop,boxes=()):
    clips=prop.get('clips') or [dict(name='Auto',motion=prop['motion'])]
    entries=bytearray()
    seen=set()
    uv_count=len(prop.get('uv_slots',[]))
    count=1+len(prop.get('skin',{}).get('names',[]))+len(boxes)
    for i,clip in enumerate(clips):
        name=clip['name']
        if not name or (not i and name!='Auto') or name_hash(name) in seen:
            raise ValueError('Expected Auto followed by unique named clips on '+prop['name'])
        seen.add(name_hash(name))
        samples=np.asarray(clip['motion'],dtype='<f4')
        n=len(samples)
        if not (2<=n<=20000 and samples.shape==(n,10) and np.isfinite(samples).all()
                and np.allclose(np.linalg.norm(samples[:,3:7],axis=1),1,atol=.0001)
                and (samples[:,7:]>0).all()):raise ValueError('Invalid scenery animation')
        streams={0:samples[:,:3],1:samples[:,3:7],2:samples[:,7:]}
        if len(clip.get('bones',[]))!=count-1-len(boxes):raise ValueError('Missing prop bone tracks')
        tracks=[np.tile(box,(n,1)) for box in boxes] if boxes else clip.get('bones',[])
        for k,track in enumerate(tracks,1):
            values=np.asarray(track,dtype='<f4')
            if values.shape!=(n,10):raise ValueError('Inconsistent pose samples')
            streams[4*k]=values[:,:3]
            streams[4*k+1]=values[:,3:7]
            streams[4*k+2]=values[:,7:]
        uv=np.asarray(clip.get('uv',[]),dtype='<f4')
        if uv_count:
            if uv.shape!=(n,uv_count,5) or uv_count>255:raise ValueError('Invalid texture motion')
            for j in range(uv_count):
                streams[4*count+j*4]=uv[:,j,:2]
                streams[4*count+1+j*4]=uv[:,j,2:3]
                streams[4*count+2+j*4]=uv[:,j,3:]
        if not i:
            for slot,begin,end in [(16,0,3),(20,3,7),(24,7,10)]:
                offset=struct.unpack_from('<I',cpu,tree+slot)[0]
                cpu.put(offset,str(end-begin)+'f',*samples[0,begin:end])
            if uv_count:
                cpu.put(tree+28,'I',uv_count)
                cpu.put(tree+72,'I',cpu.add(uv[0].tobytes()))
        ptr=animation(cpu,n,count,streams,0,uv_count,prop.get('step_uv',()))
        entries.extend(pack('3I',ptr,cpu.string(name),name_hash(name)))
    cpu.put(tree+76,'2I',len(clips),cpu.add(entries,4))


def camera_forest(shots):
    # The game's scenic camera group contains one root and a lens per child.
    cpu=Block(40)
    name='CameraAnim_150'
    tree,root=static_tree(cpu,name,False)
    cpu.put(root+2,'h',1)
    branches=[root]
    lenses=[]
    streams={}
    p=bytearray(pack('4f',0,0,0,1))
    q=bytearray(pack('4f',0,0,0,1))
    count=1+len(shots)
    n=len(shots[0]['motion'])
    if count>8192 or not 2<=n<=20000:raise ValueError('Invalid intro size')
    for i,shot in enumerate(shots,1):
        data=np.asarray(shot['motion'],dtype='<f4')
        fov=shot['fov']
        if data.shape!=(n,7) or not 1<fov<175:raise ValueError('Invalid shot or horizontal field of view')
        child='ScenicCam_'+str(i)
        branches.append(cpu.add(pack('4h3I',0,-1,i+1 if i+1<count else -1,0,
                             name_hash(child),cpu.string(child),0),4))
        lenses.append(cpu.add(pack('iifIf',i,0,fov,0,fov),4))
        streams[i*4]=data[:,:3]
        streams[i*4+1]=data[:,3:]
        p.extend(pack('4f',*data[0,:3],1))
        q.extend(data[0,3:].tobytes())
    cpu.put(tree+8,'5I',count,cpu.pointers(branches),cpu.add(p),cpu.add(q),cpu.add(pack('4f',1,1,1,1)*count))
    cpu.put(tree+48,'2I',len(lenses),cpu.pointers(lenses))
    ptr=animation(cpu,n,count,streams,0)
    cpu.put(tree+76,'2I',1,cpu.add(pack('3I',ptr,cpu.string('Auto'),name_hash('Auto')),4))
    names=cpu.pointers([name_hash(name)])
    group=cpu.add(pack('6I',4259473942,1,names,2514232532,0,names),4)
    cpu.put(0,'10I',1,36,0,group,2,group,0,group,0,tree)
    cpu.extend(bytes(-len(cpu)%4096))
    return cpu

def write_tree(cpu,gpu,resources,course,sky,shadow=False,motion=None):
    name=motion_name(motion) if motion is not None else SKY_NAME if sky else TREE_NAME
    tree,branch=static_tree(cpu,name)
    if motion is not None:
        prop=course['meshes'][0]
        boxes=attach_boxes(cpu,tree,branch,prop,motion) if prop.get('moving_box') else ()
        write_motion(cpu,tree,prop,boxes)
    elif not sky and not shadow and (course.get('daylight') or course.get('track_lamps')):
        add_daylight(cpu,tree,branch,course.get('daylight_strength',1.) if course.get('daylight') else 0.,course.get('track_lamps',()))
    mesh=cpu.add(bytes(48))
    cpu.put(branch+20,'I',mesh)
    declaration=b''.join(pack('HH4B',*el) for el in
        [(0,0,2,0,0,0),(0,12,16,0,3,0),(0,20,4,0,10,0),(0,24,15,0,5,0),(255,0,17,0,0,0)])
    primitives=[]
    bounds=[]
    draws=local_casters(course) if shadow and course.get('local_shadows') else batches(course,effects=not sky and not shadow)
    skin=course['meshes'][0].get('skin') if motion is not None else None
    if skin:
        declaration=declaration[:-8]+pack('HH4B',0,28,8,0,1,0)+pack('HH4B',0,32,5,0,2,0)+declaration[-8:]
    if motion is not None:
        draws=batches(dict(course,motion_slots=course['meshes'][0].get('uv_slots',[])),effects=True)
    for rows,color,*slot in draws:
        effect=slot.pop() if slot else None
        if skin and effect:raise ValueError('Surface effects require a rigid mesh')
        if shadow and course.get('shadow_grid') and color[84:88]!=b'DXT3':
            rows=cluster_caster(rows,course['shadow_grid'])
        if shadow:rows=offset_casters(rows,course.get('shadow_offset',0))
        # The PC loader writes stream+0x30 and +0x34. Reserve the complete
        # header before the declaration so those writes cannot touch an OBB.
        p=cpu.add(bytes(168))
        env=isinstance(color,str)
        mapped=effect and effect[0]=='MAPS'
        if effect and effect[0]=='GLASS':
            from .SurfaceMaps import glass
            stream=cpu.add(bytes(STREAM_SIZE),4)
            indices=gpu.add(np.arange(len(rows),dtype='<u2').tobytes())
            material=glass(cpu,gpu,resources,color,rows,stream,effect[1])
        elif env:
            from .Environment import write
            stream=cpu.add(bytes(STREAM_SIZE),4)
            indices=gpu.add(np.arange(len(rows),dtype='<u2').tobytes())
            material=write(cpu,gpu,resources,course,color,rows,stream)
        elif shadow:
            stream,indices,material=caster_stream(cpu,gpu,resources,rows,color)
        else:
            stream=cpu.add(bytes(STREAM_SIZE),4)
            if mapped:
                from .SurfaceMaps import tangent_stream,bind
                layout=declaration[:16]+b''.join(pack('HH4B',*el) for el in
                    [(0,20,16,0,6,0),(0,28,4,0,10,0),(0,32,15,0,5,0)])+declaration[-8:]
            else:layout=declaration
            decl=cpu.add(layout,4)
            indices=gpu.add(np.arange(len(rows),dtype='<u2').tobytes())
            data=vertex_bytes(rows)
            if mapped:data=tangent_stream(data,rows)
            if skin:
                data=np.hstack((np.frombuffer(data,'u1').reshape(-1,28),slot[1])).tobytes()
            cpu.put(stream,'10I',decl,0,0,36 if skin or mapped else 28,len(rows),gpu.add(data),0,0,0,539 if skin else 31 if mapped else 27)
            material=diffuse_material(cpu,gpu,color,resources,sky,rows.shape[1]>=11,rows.shape[1]==12)
            if mapped:bind(cpu,gpu,resources,material,effect,course["textures"])
            elif effect:apply_effect(cpu,material,effect)
        primitives.append(p)
        xyz=rows[:,:3]
        lo,hi=xyz.min(0),xyz.max(0)
        bounds.extend((lo,hi))
        center=(lo+hi)/2
        extent=(hi-lo)/2+.01
        radius=np.linalg.norm(extent)
        cpu.put(p,'16f',1,0,0,0,0,1,0,0,0,0,1,0,*center,1)
        cpu.put(p+64,'8f',*extent,radius,*center,radius)
        cpu[p+96:p+128]=bytes([255])*8+bytes(2)+bytes([255])*22
        if slot:cpu[p+96]=slot[0]
        animated_uv=slot and slot[0]!=255
        if animated_uv:
            cpu[p+106]=0
            table=struct.unpack_from('<I',cpu,material+120)[0]
            binding=struct.unpack_from('<I',cpu,table)[0]
            cpu.put(binding,'I',0x95)
        cpu.put(p+128,"II",49118037 if animated_uv else 0xe5e8ee5f,0xf277fa5b)
        if shadow and color[84:88]!=b'DXT3':
            cpu[p+96:p+128]=bytes([255])*32
            cpu.put(p+128,'II',3175731469,3888415210)
        cpu.put(p+136,'8I',material,len(rows),indices,0,stream,0xaa,1 if shadow or skin else 2,0xffffffff)
        if mapped:
            spec=len(effect)==4
            cpu.put(p+104,'II',16711680,65280 if spec else 4294967040)
            cpu.put(p+132,'I',2225399730 if spec else 163947059)
            cpu.put(p+160,'I',3)
            if animated_uv:
                # Restore the animated coordinate selector after writing the tangent layout.
                cpu[p+106]=0
        if skin:
            cpu.put(p+128,'II',3857247839,4067949147)
            cpu.put(material+4,'I',0x20012)
            cpu.put(material+68,'I',0)
        if env:
            if color=='POOL' and motion is not None:
                # Local UV matrices 0 and 1 drive the two PC pool normal layers.
                cpu[p+96:p+98]=bytes((0,1))
                cpu[p+104:p+110]=bytes((0,0,0,0,1,1))
            elif color=='POOL' and course.get('track_lamps'):
                # Both static ripple samplers read UV0 in the local light pass.
                cpu[p+107:p+109]=bytes(2)
            if course.get('track_lamps') and course['environment'][color]['flags']==0x801af:
                # Ocean shader texture coordinates used by the point light pass.
                cpu[p+104:p+116]=bytes.fromhex('0000ff010100010201010302')
            cpu.put(p+128,'II',*course['environment'][color]['keys'])
            cpu.put(p+156,'II',170 if sky else 120,4 if sky else 2)
    if not primitives:raise ValueError('Add at least one visible mesh with nonzero area')
    lo,hi=np.min(bounds,0),np.max(bounds,0)
    table=cpu.pointers(primitives)
    cpu.put(mesh,'4f6I',*((lo+hi)/2),np.linalg.norm(hi-lo)/2+.01,len(primitives),table,
            0,mesh+40,table,cpu.string(name))
    if skin:write_skin(cpu,tree,branch,mesh,skin)
    return tree


def reflection_brightness(gpu,offset,ev):
    """Adjust both RGB565 endpoints across all mip levels in the private reflection stream."""
    if not ev:return
    fmt=gpu[offset+84:offset+88]
    if fmt not in (b'DXT1',b'DXT3'):raise ValueError('Reflections need BC1 or BC2 textures')
    h,w,_,_,levels=struct.unpack_from('<5I',gpu,offset+12)
    stride=8 if fmt==b'DXT1' else 16
    count=sum(((max(1,h>>i)+3)//4)*((max(1,w>>i)+3)//4) for i in range(max(levels,1)))
    endpoints=np.ndarray((count,2),dtype='<u2',buffer=gpu,offset=offset+128+stride-8,strides=(stride,2))
    lut=np.arange(65536,dtype=np.uint32)
    result=np.zeros_like(lut)
    for shift,mask in ((11,31),(5,63),(0,31)):
        v=((lut>>shift)&mask)/mask
        linear=np.where(v<=.04045,v/12.92,((v+.055)/1.055)**2.4)*2**ev
        srgb=np.where(linear<=.0031308,12.92*linear,1.055*linear**(1/2.4)-.055)
        result|=np.rint(np.minimum(srgb,1)*mask).astype(np.uint32)<<shift
    scaled=result[endpoints]
    if stride==8:
        # Keep BC1 palette mode, including opaque blocks collapsed by clipping.
        four=endpoints[:,0]>endpoints[:,1]
        swap=((scaled[:,0]<scaled[:,1])&four) | ((scaled[:,0]>scaled[:,1])&~four)
        if swap.any():
            scaled[swap]=scaled[swap,::-1]
            indices=np.ndarray((count,),dtype='<u4',buffer=gpu,offset=offset+132,strides=(8,))
            indices[swap&four]^=0x55555555
            v=indices[swap&~four]
            indices[swap&~four]=v^((~v>>1)&0x55555555)
        equal=four&(scaled[:,0]==scaled[:,1])
        scaled[equal,0]=np.maximum(scaled[equal,0],1)
        scaled[equal,1]=scaled[equal,0]-1
    endpoints[:]=scaled


def reflection_forest(course):
    """Build the PC reflection pass from local sky geometry, independent of track lights."""
    from .CourseTexture import add_cloud_sky
    sky=dict(meshes=[m for m in course['meshes'] if m['role']=='SKY' and
                     not m.get('environment') and not m.get('motion')],
             textures=dict(course.get('textures',{})),night=course.get('night',False),
             sky_ev=course.get('sky_ev',0.))
    if not sky['meshes']:add_cloud_sky(sky)
    for i,mesh in enumerate(sky['meshes']):
        radius=mesh.get('dome_radius')
        if radius and course.get('reflection_radius',radius)!=radius:
            scale=course['reflection_radius']/radius
            sky['meshes'][i]=dict(mesh,vertices=np.asarray(mesh['vertices'])*scale)
    mode=course.get('reflection_mode','SELECTED')
    for mesh in course['meshes']:
        if mode=='SKY' or mesh['role']=='SKY':continue
        if mode=='SELECTED' and not mesh.get('reflect'):continue
        if mesh['role'] in ('RESET','COLLISION','WALL_COLLISION','IGNORE','SHADOW_ONLY','OCEAN','POOL') or any(
                mesh.get(k) for k in ('motion','skin','environment','blend_slots','moving_box')):
            if mode=='FULL':continue
            raise ValueError(mesh['name']+': reflections require static opaque geometry')
        sky['meshes'].append(dict(mesh,effects=None))
    capacity=sum(len(m['materials']) for m in sky['meshes'])
    cpu,gpu=Block(40+4*capacity),Block(16)
    group=cpu.add(bytes(12),4)
    resources={}
    tree=write_tree(cpu,gpu,resources,sky,False)
    cpu.put(group,'3I',name_hash('g_common'),1,cpu.pointers([name_hash(TREE_NAME)]))
    cpu.put(0,'10I',1,36,len(resources),40,1,group,0,40,0,tree)
    cpu.put(40,str(len(resources))+'I',*resources.values())
    def u(pos):return struct.unpack_from('<I',cpu,pos)[0]
    mesh=u(u(u(tree+12))+20)
    for resource in resources.values():
        reflection_brightness(gpu,u(resource+8),course.get('reflection_ev',0.))
    # The reflection pass uses the plain one-layer material and a 28-byte stream.
    for i in range(u(mesh+16)):
        prim=u(u(mesh+20)+4*i)
        mat=u(prim+136)
        cpu.put(prim+156,'2I',170,0)
        cpu.put(mat+4,'3I',0x12,499559659,2)
        cpu.put(mat+68,'I',0)
        cpu.put(mat+100,'I',1)
        cpu.put(u(mat+44),'I',0x2001)
        image=u(u(u(u(mat+120))+4)+8)
        if gpu[image:image+4]!=b'DDS ' or u(u(prim+152)+12)!=28:
            raise ValueError('Invalid reflection texture or vertex stream')
    cpu.extend(bytes(-len(cpu)%4096))
    gpu.extend(bytes(-len(gpu)%4096))
    return cpu,gpu


def caster_forest(course):
    meshes=[m for m in course['meshes'] if m['role'] not in
            ('SKY','COLLISION','WALL_COLLISION','RESET') and m.get('cast_shadow',True)]
    if course.get('shadow_proxy'):meshes=[course['shadow_proxy']]
    elif course.get('manual_casters'):meshes.append(course['manual_casters'])
    cpu=Block(40+4*sum(len(m['materials']) for m in meshes))
    gpu=Block(16)
    group=cpu.add(bytes(12),4)
    resources={}
    tree=write_tree(cpu,gpu,resources,dict(course,meshes=meshes,caster_pass=True),False,True)
    cpu.put(group,'3I',name_hash('g_common'),1,cpu.pointers([name_hash(TREE_NAME)]))
    cpu.put(0,'10I',1,36,len(resources),40,1,group,0,40,0,tree)
    cpu.put(40,str(len(resources))+'I',*resources.values())
    cpu.extend(bytes(-len(cpu)%4096))
    gpu.extend(bytes(-len(gpu)%4096))
    return cpu,gpu


def particle_tree(cpu,gpu,resources,course,p,index):
    # PC static type 4 emitter. Use the same root numbering as the PVD list.
    tree,root=static_tree(cpu,motion_name(index),False)
    cpu.put(root+2,'h',1)
    child=cpu.add(pack('4h3I',0,-1,-1,0,name_hash('SprayEmitter'),cpu.string('SprayEmitter'),0),4)
    identity=pack('4f',0,0,0,1)
    cpu.put(tree+8,'5I',2,cpu.pointers([root,child]),
            cpu.add(pack('4f',*p['pos'],1)+identity),cpu.add(identity*2),
            cpu.add(pack('8f',1,1,1,1,30,30,30,1)))
    a=cpu.add(bytes(416))
    cpu.put(tree+56,'2I',1,cpu.pointers([a]))
    cpu.put(a,'II4fIf',1,4,0,0,p['life'],p['life'],p['limit'],0)
    cpu.put(a+32,'6f',*p['direction'],0,p['spread'],100*p['speed'])
    cpu.put(a+64,'2f',1,.01)
    cpu.put(a+80,'If',0xffffffff,100)
    cpu.put(a+100,'f',2*np.pi)
    cpu.put(a+128,'ffII3f',2,p['spin'],0xffffffff,0,1,1,p['variation'])
    cpu.put(a+164,'I',170)
    # RGB and opacity ramp with a short fade in and a longer fade out.
    rgb=sum(round(c**(1/2.2)*255)<<shift for c,shift in zip(p['color'],(16,8,0)))
    t=np.linspace(0,1,128)
    alpha=np.rint(255*p['opacity']*np.minimum(1,np.minimum(5*t,2*(1-t)))).astype('<u4')
    tint=cpu.add(pack('I',24)+((alpha<<24)|rgb).astype('<u4').tobytes(),4)
    width=cpu.add(pack('I',24)+((.75+.5*t)*p['size']).astype('<f4').tobytes(),4)
    cpu.put(a+200,'7I',a+240,tint,width,width,0,a+240,a+384)
    cpu.put(a+228,'If',0,p['rate'])
    # Spray material, texture layer and BGRA sprite with the full mip chain.
    cpu.put(a+244,'5I',18,0xdf6ee4bb,2,a+372,1)
    cpu.put(a+284,'I',a+380)
    cpu.put(a+320,'If',256,20)
    cpu.put(a+340,'2I',2,327680)
    cpu.put(a+356,'4IfII',1,a+368,cpu.string('WaterfallBaseSpray'),a+384,4,0,8193)
    key=('particle',p['sprite'])
    if key not in resources:
        image=bytes.fromhex(course['particle_sprites'][p['sprite']])
        if len(image)!=349652 or image[:4]!=b'DDS ':raise ValueError('Invalid particle sprite')
        label=f'GSSAR_FX_{len(resources)}.TGA'
        resources[key]=cpu.add(pack('4I',cpu.string(label),0,gpu.add(image),0))
    cpu.put(a+384,'4If',133,resources[key],0,0,1)
    return tree


def forest(course):
    capacity=sum(len(m['materials']) for m in course['meshes'])
    capacity+=sum(e[0]=='GLASS' for mesh in course['meshes'] for e in mesh.get('effects') or () if e)
    capacity+=sum(len(e)-2 for mesh in course['meshes'] for e in mesh.get('effects') or () if e and e[0]=='MAPS')
    capacity+=sum(len(p['bindings']) for p in course.get('environment',{}).values())
    has_sky=any(m['role']=='SKY' for m in course['meshes'])
    animated=[m for m in course['meshes'] if m.get('motion')]
    particles=course.get('particles',[])
    capacity+=len(particles)
    if len(animated)+len(particles)>4094:raise ValueError('Too many moving scenery objects')
    offset=(44 if has_sky else 40)+4*(len(animated)+len(particles))
    cpu=Block(offset+4*capacity)
    gpu=Block(16)
    group=cpu.add(bytes(36 if has_sky else 24),4)
    resources={}
    roots=[]
    for sky in range(1+int(has_sky)):
        subset=[m for m in course['meshes'] if (m['role']=='SKY')==bool(sky) and not m.get('motion')]
        if not sky and animated and not any(m['role'] not in ('COLLISION','WALL_COLLISION','RESET') for m in subset):
            tree,branch=static_tree(cpu,TREE_NAME,False)
            if (course.get('daylight') or course.get('track_lamps')):
                add_daylight(cpu,tree,branch,course.get('daylight_strength',1.) if course.get('daylight') else 0.,course.get('track_lamps',()))
            roots.append(tree)
        else:roots.append(write_tree(cpu,gpu,resources,dict(course,meshes=subset),sky))
    common=[name_hash(TREE_NAME)]
    for i,mesh in enumerate(animated):
        roots.append(write_tree(cpu,gpu,resources,dict(course,meshes=[mesh]),False,motion=i))
        common.append(name_hash(motion_name(i)))
    for i,p in enumerate(particles,len(animated)):
        roots.append(particle_tree(cpu,gpu,resources,course,p,i))
        common.append(name_hash(motion_name(i)))
    if len(set(common))!=len(common):raise ValueError('Duplicate scenery tree hash')
    names=cpu.pointers(common)
    cpu.put(group,'6I',2109233808,0,names,name_hash('g_common'),len(common),names)
    if has_sky:cpu.put(group+24,'3I',name_hash('g_skydome'),1,cpu.pointers([name_hash(SKY_NAME)]))
    cpu.put(0,'9I',len(roots),36,len(resources),offset,2+int(has_sky),group,0,offset,0)
    cpu.put(36,str(len(roots))+'I',*roots)
    cpu.put(offset,str(len(resources))+'I',*resources.values())
    # PC forest buffers occupy whole 4 KiB pages after the entry table.
    # Forest names follow the last CPU page, outside its pointer space.
    cpu.extend(bytes(-len(cpu)%4096))
    gpu.extend(bytes(-len(gpu)%4096))
    entries=[('track.Forest',cpu,0)]
    if course.get('native_shadows'):
        shadow,streams=caster_forest(course)
        entries.append(('track_shadow.Forest',shadow,len(gpu)))
        gpu.extend(streams)
    if course.get('intro_shots'):
        entries.append(('cameras.Forest',camera_forest(course['intro_shots']),len(gpu)))
        gpu.extend(bytes(4096))
    library=Block(4+16*len(entries))
    library.put(0,'I',len(entries))
    starts=[library.add(data) for _,data,_ in entries]
    for i,((name,data,offset),start) in enumerate(zip(entries,starts)):
        library.put(4+16*i,'4I',name_hash(name),library.string(name),start,offset)
    return library,gpu


def particle_cuts(values):
    """Shared internal cell boundaries for PC export and Blender preview."""
    a,b=values.min(),values.max()
    n=min(12,int((b-a)//180)+1)
    step=max(180.,(b-a)/n)
    return [(a+b)/2+(i-n/2)*step for i in range(1,n)]


def particle_visibility(collision,sky,moving,particles,mode):
    """Keep scenery in every cell and group particle root IDs by horizontal position."""
    total=moving+len(particles)
    if not particles or mode=='ALL':
        return visibility(collision,sky,total)
    radius={'NEAR':1,'FAR':2}[mode]
    points=np.asarray([p['pos'] for p in particles],dtype=float)
    if not np.isfinite(points).all():raise ValueError('Invalid particle position')
    bounds=np.array(struct.unpack_from('<6f',collision,24)).reshape(2,3)
    low=np.minimum(bounds[0],points.min(axis=0))-5000
    high=np.maximum(bounds[1],points.max(axis=0))+5000
    # Bound the table size on large maps by widening cells, never shrinking them.
    def edges(axis):
        return [low[axis]]+particle_cuts(points[:,axis])+[high[axis]]
    xs,zs=edges(0),edges(2)
    if max(len(xs),len(zs))<=radius+2:
        return visibility(collision,sky,total)
    cells=[(x,z) for z in range(len(zs)-1) for x in range(len(xs)-1)]
    groups={c:[] for c in cells}
    for i,(x,_,z) in enumerate(points):
        key=(np.searchsorted(xs,x,side='right')-1,np.searchsorted(zs,z,side='right')-1)
        groups[key].append(name_hash(motion_name(moving+i)))
    roots=[name_hash(TREE_NAME)]
    if sky:roots.append(name_hash(SKY_NAME))
    roots.extend(name_hash(motion_name(i)) for i in range(moving))
    fixed=len(roots)
    for group in groups.values():roots.extend(group)
    def box(x,z,region):
        a=np.array([xs[x],low[1],zs[z]])
        b=np.array([xs[x+1],high[1],zs[z+1]])
        return pack('20f',1,0,0,0,0,1,0,0,0,0,1,0,*((a+b)/2),
                    np.linalg.norm(b-a) if region else 1,*((b-a)/2),1)
    v=Block(48)
    n=len(cells)
    cameras=v.add(b''.join(box(x,z,False) for x,z in cells))
    regions=v.add(b''.join(box(x,z,True) for x,z in cells))
    records=v.add(bytes(16*(n+1)))
    empty=v.add(pack('HH',0x8000,0),4)
    all_regions=v.add(pack('4H',0,n,0xffff,0),4)
    for j,cell in enumerate([None]+cells):
        # Each pair skips hidden IDs, then includes consecutive visible IDs.
        runs=[0,fixed]
        skip=0
        for (x,z),group in groups.items():
            if not group:continue
            if cell is None or max(abs(x-cell[0]),abs(z-cell[1]))<=radius:
                if skip:runs.extend((skip,0))
                runs[-1]+=len(group)
                skip=0
            else:skip+=len(group)
        run=v.add(pack(f'{len(runs)+2}H',*runs,0xffff,0),4)
        v.put(records+j*16,'4I',empty,empty,run,all_regions)
    names=v.pointers(roots)
    v.put(0,'10I',0,0,len(roots),len(roots),records,names,n,cameras,n,regions)
    return v


def visibility(collision,sky=False,moving=0):
    # A single whole-tree entry (third PVD category) and one enclosing cell.
    # Both the fallback and in-cell records include the same tree and cell.
    bounds=np.array(struct.unpack_from('<6f',collision,24)).reshape(2,3)
    center=bounds.mean(0)
    # Keep off-course objects inside the single PVD4 region. The game can
    # loop indefinitely when its region lookup misses the only box.
    extents=(bounds[1]-bounds[0])/2+5000
    box=pack('20f',1,0,0,0,0,1,0,0,0,0,1,0,*center,1,*extents,1)
    b=Block(48)
    cell=b.add(box)
    # PC PVD4 region center.w stores the full box diagonal. Camera cells keep w=1.
    region=b.add(box)
    region_extent=np.asarray(extents,dtype='<f4')
    b.put(region+60,'f',2*np.linalg.norm(region_extent))
    records=b.add(bytes(32))
    empty=b.add(pack('HH',0x8000,0),4)
    roots=[name_hash(TREE_NAME)]
    if sky:roots.append(name_hash(SKY_NAME))
    roots.extend(name_hash(motion_name(i)) for i in range(moving))
    run=b.add(pack('4H',0,len(roots),0xffff,0),4)
    # The fourth list indexes regions, independent of the number of tree roots.
    regions=run if len(roots)==1 else b.add(pack('4H',0,1,0xffff,0),4)
    names=b.pointers(roots)
    b.put(0,'10I',0,0,len(roots),len(roots),records,names,1,cell,1,region)
    for pos in (records,records+16):b.put(pos,'4I',empty,empty,run,regions)
    return b


RACE_OBJECTS={'Gadgets':'Item Box','Zipper':'Boost Pad','Sunflower':'Breakable Sunflower'}


def center_platform(mesh,clips):
    """Rebase on the local box center, preserving world poses at every sample."""
    points=np.asarray(mesh['vertices'],dtype=float)
    center=(points.min(axis=0)+points.max(axis=0))*.5
    if np.max(np.abs(center))<1e-6:return mesh,clips
    # Keep the original planar mapping for meshes without explicit UVs.
    uv=mesh['uv']
    if uv is None:uv=points[np.asarray(mesh['triangles'])][:,:,[0,2]]/8
    rebased=[]
    for clip in clips:
        poses=np.array(clip['motion'],dtype=float)
        # PC quaternions are XYZW. Transform the offset by scale then rotation.
        q=poses[:,3:7]
        q=q/np.linalg.norm(q,axis=1,keepdims=True)
        delta=poses[:,7:10]*center
        cross=2*np.cross(q[:,:3],delta)
        poses[:,:3]+=delta+q[:,3:4]*cross+np.cross(q[:,:3],cross)
        rebased.append(dict(clip,motion=poses))
    return dict(mesh,vertices=points-center,uv=uv),rebased


def platform_anchor_height(clips):
    """PC Y locator for the centered platform, shared by every clip."""
    poses=np.vstack([clip['motion'] for clip in clips])
    heights=poses[:,1]
    q=poses[:,3:7]
    x,y,z,w=(q/np.linalg.norm(q,axis=1,keepdims=True)).T
    # World up in local coordinates ignores quaternion sign and world yaw.
    up=np.column_stack((2*(x*y+w*z),1-2*(x*x+z*z),2*(y*z-w*x)))
    if np.max(np.ptp(up,axis=0))>1e-4:
        # Anchor30 and Anchor45 both used 1.5 m above the lowest center.
        return min(heights.max(),heights.min()+1.5)
    return heights.max()


def hazard_page(cpu,streams,hazards,logic,ids):
    # Extend the item forest in place. All existing pointers stay page-relative.
    def u(p):return struct.unpack_from('<I',cpu,p)[0]
    def array(p):return list(struct.unpack_from('<%dI'%u(p),cpu,u(p+4)))
    roots,bindings=array(0),array(8)
    group=next(p for p in range(u(20),u(20)+12*u(16),12) if u(p)==name_hash('g_common'))
    names=array(group+4)
    resources={}
    for i,mesh in enumerate(hazards):
        if mesh.get('skin') or mesh['role']!='VISUAL' or not mesh.get('motion'):
            raise ValueError(mesh['name']+': Moving collision needs animated rigid Scenery.')
        # Use a common origin across clips. PC Y is vertical. Preserve
        # world poses when changing the locator for a lift or drawbridge.
        source_clips=mesh.get('clips') or [dict(name='Auto',motion=mesh['motion'])]
        origin=np.array(mesh['motion'][0][:3],dtype=float)
        if mesh.get('collision_mode') in ('PLATFORM','SOLID_WALL'):
            mesh,source_clips=center_platform(mesh,source_clips)
            origin=np.array(source_clips[0]['motion'][0][:3],dtype=float)
            origin[1]=platform_anchor_height(source_clips)
        clips=[]
        for clip in source_clips:
            samples=np.array(clip['motion'],dtype=float)
            samples[:,:3]-=origin
            clips.append(dict(clip,motion=samples))
        for name in ('Hit','Start'):
            if not any(c['name']==name for c in clips):
                clips.append(dict(clips[0],name=name))
        prop=dict(mesh,clips=clips,motion=clips[0]['motion'])
        # Separate namespace from regular scenery roots.
        index=4096+i
        root=write_tree(cpu,streams,resources,dict(meshes=[prop],textures=mesh['hazard_textures']),False,motion=index)
        roots.append(root)
        names.append(u(root+4))
        key=name_hash('GSSAR_hazard_'+mesh['name'])
        if key in ids:raise ValueError('Duplicate hazard ID. Rename '+mesh['name'])
        ids.add(key)
        # Keep each tested locator profile intact while assigning the new model.
        mode=mesh.get('collision_mode','HAZARD')
        if mode=='BUMPER':
            group_name,profile='l_Hazards',0x6F8499E9
            fields=(name_hash('Shunter'),0,0x7212E470,0xC10,0,0,0,0x3f800000)
        elif mode in ('PLATFORM','SOLID_WALL'):
            # Tested Top150 combination of RouletteTest dummy and hazard group.
            group_name,profile='l_Hazards',0x26E6CA5E
            fields=(name_hash('Dummy_Drivable'),0,0xD3F77803,0x10,0,0,0,0x3f800000)
        elif mode=='HAZARD':
            group_name,profile='l_Baddies',0x69F86A0D
            fields=(name_hash('AnimTrackObject_Loop'),0,0xD3F77803,0xC90,0,0,0x3f800000,0x3f800000)
        else:raise ValueError('Unknown moving collision mode: '+str(mode))
        logic.extend(pack('12I8f',name_hash(group_name),key,profile,u(root+4),*fields,*origin,1,0,0,0,1))
    bindings.extend(resources.values())
    for slot,values in ((0,roots),(8,bindings),(group+4,names)):
        cpu.put(slot,'2I',len(values),cpu.pointers(values))
    cpu.extend(bytes(-len(cpu)%4096))
    streams.extend(bytes(-len(streams)%4096))
    logic.put(12,'I',len(ids))


def race_data(source,objects,library,gpu,hazards=()):
    if not objects:
        cpu=Block(60)
        cpu.put(0,'9I',0,36,0,36,2,36,0,36,0)
        cpu.put(36,'6I',2109233808,0,60,name_hash('g_common'),0,60)
        streams=Block(16)
        logic=Block(pack('8I',name_hash('track.LogicData'),65538,0,0,32,32,32,0))
        hazard_page(cpu,streams,hazards,logic,set())
        return append_items(library,gpu,cpu,streams),logic
    return stock_items(source,objects,library,gpu,hazards)


def stock_items(source,objects,library,gpu,hazards):
    """Reuse the local PC item library as an intact pair of relative-addressed pages."""
    import hashlib
    path=Path(source)
    def read(file,*digests):
        raw=file.read_bytes()
        if hashlib.sha256(raw).hexdigest() not in digests:
            raise ValueError(f'Expected the original PC SeasideHill_Easy pair. Check {file.name}')
        return zlib.decompress(raw)[4:]
    cpu=read(path,'cc441dc883f51b5c215992ae64e97633f6d1db73292d1897016f1013cee6c702')
    # Both verified PC pairs contain identical item.Forest pages.
    streams=read(path.with_suffix('.zig'),
                 'cc74f0df5260701baeff4e1a4a42ab3a129051cd968d5498cadc31660d4d84f4',
                 '0438930294a08efed15d7d031297f638b83f6abaa95b47ecff211db6361331d3')
    chunks={}
    offset=0
    while offset<len(cpu):
        tag,size,n=struct.unpack_from('<4sII',cpu,offset)
        chunks[tag]=cpu[offset+16:offset+16+n]
        offset+=size
    fore=chunks[b'FORE']
    entries=[struct.unpack_from('<4I',fore,4+16*i) for i in range(struct.unpack_from('<I',fore)[0])]
    index=next(i for i,e in enumerate(entries) if e[0]==name_hash('item.Forest'))
    _,_,page_start,gstart=entries[index]
    _,_,stop,gstop=entries[index+1]
    if gstop>len(streams) or len(gpu)%4096:raise ValueError('Invalid item stream boundary')
    original=chunks[b'LOGC']
    total,_,_,start=struct.unpack_from('<4I',original,12)
    if start<32 or start+80*total!=len(original):
        raise ValueError('Invalid race object library locator table')
    templates={}
    for j in range(start,start+80*total,80):
        templates.setdefault(struct.unpack_from('<I',original,j+12)[0],original[j:j+80])
    logic=Block(pack('8I',name_hash('track.LogicData'),65538,0,len(objects),32,32,32,0))
    ids=set()
    for obj in objects:
        key=name_hash('Gassar_'+obj['name'])
        if key in ids:raise ValueError('Duplicate locator hash. Rename '+obj['name'])
        ids.add(key)
        pos=logic.add(templates[name_hash(obj['kind'])])
        logic.put(pos+4,'I',key)
        logic.put(pos+48,'8f',*obj['position'],1,*obj['rotation'])
    cpu=Block(fore[page_start:stop])
    page=Block(streams[gstart:gstop])
    if hazards:hazard_page(cpu,page,hazards,logic,ids)
    return append_items(library,gpu,cpu,page),logic


def append_items(library,gpu,cpu,streams,label='item.Forest'):
    # Rebuild the table so all names remain after the final CPU page.
    count,_,end=struct.unpack_from('<3I',library)
    result=Block(4+16*(count+1))
    result.put(0,'I',count+1)
    first=struct.unpack_from('<I',library,12)[0]
    base=result.add(library[first:end])
    item=result.add(cpu)
    for i in range(count):
        key,name,pos,stream=struct.unpack_from('<4I',library,4+16*i)
        result.put(4+16*i,'4I',key,result.string(library[name:library.index(0,name)].decode()),base+pos-first,stream)
    result.put(4+16*count,'4I',name_hash(label),result.string(label),item,len(gpu))
    gpu.extend(streams)

    return result


def checked_assets(course):
    hazards=[dict(m,hazard_textures=course.get('textures',{})) for m in course['meshes'] if m.get('moving_box')]
    if hazards:course=dict(course,meshes=[m for m in course['meshes'] if not m.get('moving_box')])
    library,gpu=forest(course)
    check_forest(library,gpu)
    logic=pack('8I',name_hash('track.LogicData'),65538,0,0,32,32,32,0)
    objects=course.get('race_objects') or []
    if objects or hazards:
        library,logic=race_data(course.get('item_source'),objects,library,gpu,hazards)
    if course.get('sky_reflections'):
        library=append_items(library,gpu,*reflection_forest(course),label='envmap.Forest')
    expected=len(objects)+len(hazards)
    if struct.unpack_from('<6I',logic,4)!=(65538,0,expected,32,32,32) or len(logic)!=32+80*expected:
        raise ValueError('Custom track LOGC does not match the race object count')
    return course,library,gpu,logic


def encode(course,collision):
    if collision[:4]==b'GC32' or course.get('collision_format')=='GC32':
        raise ValueError('GC32 collision is for the editor and course source only. The PC game requires 16-bit collision.')
    course,library,gpu,logic=checked_assets(course)
    coli=Block(collision)
    coli.put(0,'I',name_hash('track.CollisionData'))
    coli.extend(b'track.CollisionData')
    nav=navigation(course)
    check_navigation(nav)
    refs=[4+16*i+k for i in range(struct.unpack_from('<I',library)[0]) for k in (4,8)]
    cpu=chunk(b'TRAK',nav)+chunk(b'FORE',library,refs)
    cpu+=chunk(b'PVD4',particle_visibility(collision,any(m['role']=='SKY' for m in course['meshes']),
        sum(bool(m.get('motion')) for m in course['meshes']),course.get('particles',[]),
        course.get('particle_visibility','ALL')))
    cpu+=chunk(b'COLI',coli,range(48,72,4))
    cpu+=chunk(b'LOGC',logic,(16,20,24))
    return tuple(zlib.compress(pack('I',len(buf))+buf) for buf in (cpu,gpu))


def lighting_pair(course):
    """PC SH01 companion with three neutral irradiance samples per waypoint."""
    nav=navigation(course)
    count=struct.unpack_from('<I',nav,24)[0]
    start=struct.unpack_from('<I',nav,68)[0]
    sh=Block(8+8*count)
    sh.put(0,'II',count,8)
    # Three RGB bands of nine coefficients. Only the constant is lit.
    sample=np.zeros((3,36),dtype='<f4')
    sample[:,[0,9,18]]=.45
    sample[:,27:29]=.65
    sample[:,35]=1.
    if course.get('daylight'):
        # A warm key over cooler ambient sky, in three RGB blocks of nine.
        for channel,ambient in enumerate((.71,.76,.83)):
            sample[:,9*channel:9*channel+9]=[ambient,.16-.025*channel,.04,-.075,-.03,.045,-.025,-.04,.012]
        sample[:,27:29]=(.8,.71)
    if 'environment_sh' in course:sample[:,:32]=course['environment_sh']
    if course.get('night') and not course.get('night_sh'):
        # Median PC HouseOfTheDead_Easy lighting, including directional bands.
        sample[:,:29]=[.21255,.10442,-.05052,-.03285,-.0123,-.09702,.00044,.03174,.02529,
                       .16339,.07723,-.04715,-.03218,-.02409,-.0908,.00467,.02738,.02896,
                       .15149,.09156,-.04192,-.03186,-.0312,-.08354,.00031,.01833,.01436,.20512,.10874]
    ambient=sample[:,[0,9,18]].copy()
    def xyz(pos):return np.array(struct.unpack_from('<3f',nav,pos))
    for i in range(count):
        w=start+176*i
        link=struct.unpack_from('<I',nav,w+132)[0]
        right=(xyz(link+16)-xyz(link+32))*.5
        length=np.linalg.norm(right)
        right*=max(.5,1.-3./length)
        center=xyz(w)+3*xyz(w+32)
        sample[:,32:35]=[center,center-right,center+right]
        if course.get('track_lamps'):
            sample[:,[0,9,18]]=ambient
            for pos,color,power,radius in course['track_lamps']:
                distance=np.linalg.norm(sample[:,32:35]-pos,axis=1)
                weight=np.maximum(0.,1.-distance/radius)**2
                sample[:,[0,9,18]]+=weight[:,None]*power*np.asarray(color)
        sh.put(8+i*8,'II',sh.add(sample.tobytes()),3)
    logic=pack('8I',name_hash(''),65538,0,0,32,32,32,0)
    cpu=chunk(b'SH01',sh)+chunk(b'FORE',bytes(4))+chunk(b'LOGC',logic,(16,20,24))
    return zlib.compress(pack('I',len(cpu))+cpu),zlib.compress(bytes(4))


def save_pair(path,course,collision,lighting=False):
    path=Path(path)
    if path.suffix.lower()!='.zif':raise ValueError('Choose a .zif filename')
    cpu,gpu=encode(course,collision)
    files=[]
    if lighting or 'environment_sh' in course:
        light_cpu,light_gpu=lighting_pair(course)
        prefix=path.stem+'_PCRT_SH_Data'
        files.extend([(path.with_name(prefix+'.zig'),light_gpu),(path.with_name(prefix+'.zif'),light_cpu)])
    if 'weather' in course:
        import json
        files.append((path.with_suffix('.atmosphere.json'),json.dumps(course['weather']['settings'],indent=2,allow_nan=False).encode()))
    files.extend([(path.with_suffix('.zig'),gpu),(path,cpu)])
    for target,_ in files:
        if target.exists():raise FileExistsError(f'{target.name} exists. Choose a new folder.')
    created=[]
    try:
        for target,blob in files:
            with target.open('xb') as f:
                created.append(target)
                f.write(blob)
    except Exception:
        for target in created:target.unlink()
        raise



def check_forest(library,gpu):
    """Read the serialized buffers, including the shader access seen in the PC dump."""
    count,_,end,base,_=struct.unpack_from('<5I',library)
    if count in (2,3) and struct.unpack_from('<I',library,4+16*(count-1))[0]==name_hash('cameras.Forest'):
        _,name,start,offset=struct.unpack_from('<4I',library,4+16*(count-1))
        if not (base<start<end<=len(library) and 0<offset<len(gpu) and
                library[name:name+15]==b'cameras.Forest\0' and
                struct.unpack_from('<I',library,start)[0]==1):raise ValueError('Invalid camera page')
        end=start
        gpu=memoryview(gpu)[:offset]
        count-=1
    if count not in (1,2):raise ValueError('Unexpected forest count')
    if count==2:
        key,name,start,offset=struct.unpack_from('<4I',library,20)
        if key!=name_hash('track_shadow.Forest') or library[name:name+20]!=b'track_shadow.Forest\0':
            raise ValueError('Invalid shadow forest entry')
        if not (base<start<end<=len(library) and 0<offset<len(gpu)) or (start-base)%4096 or offset%4096:
            raise ValueError('Invalid shadow page boundary')
        check_casters(memoryview(library)[start:end],memoryview(gpu)[offset:])
        end=start
        gpu=memoryview(gpu)[:offset]
    cpu=memoryview(library)[base:end]
    def u(pos):
        if pos<0 or pos+4>len(cpu):raise ValueError('Forest pointer outside CPU block')
        return struct.unpack_from('<I',cpu,pos)[0]
    if not 1<=u(0)<=4096 or u(16) not in (2,3):raise ValueError('Invalid scenery groups')
    bindings=set()
    sky=u(16)==3
    for i in range(u(0)):
        tree=u(u(4)+4*i)
        idx=i-1-int(sky)
        if idx>=0 and u(tree+56):
            a=u(u(tree+60))
            if (u(tree+4)!=name_hash(motion_name(idx)) or u(tree+56)!=1 or u(tree+8)!=2
                    or u(a)!=1 or u(a+4)!=4 or u(a+228)!=0 or u(a+220)!=a+240
                    or u(a+224)!=a+384 or u(u(a+388)+8)+349652>len(gpu)):
                raise ValueError('Invalid particle tree')
            continue
        if idx>=0:
            entry=u(tree+80)
            if not u(tree+76) or u(entry+8)!=name_hash('Auto'):raise ValueError('Missing Auto clip')
            for j in range(u(tree+76)):
                anim=u(entry+12*j)
                n=u(anim+4)
                uv=u(tree+28)
                bones=u(tree+8)
                if (u(anim)!=1 or u(anim+8)!=bones or u(anim+12)!=uv or not 2<=n<=20000 or
                    u(anim+24+8*bones)&15!=7 or u(anim+20)+(160*bones+80*uv)*n>len(cpu)):
                    raise ValueError('Invalid scenery clip')
        check_tree(cpu,gpu,u,tree,bindings,sky and i==1,idx)


def check_tree(cpu,gpu,u,tree,bindings,sky,idx=-1):
    if u(tree+4)!=name_hash(motion_name(idx) if idx>=0 else SKY_NAME if sky else TREE_NAME):raise ValueError('Unexpected root')
    if u(tree+40):
        if sky or u(tree+40)<2 or u(tree+8)!=u(tree+40)+1:raise ValueError('Incomplete daylight rig')
        for i in range(2,u(tree+40)):
            light=u(u(tree+44)+4*i)
            if u(light)!=5 or u(light+36)!=i+1:raise ValueError('Invalid track light branch')
        for i in range(2):
            light=u(u(tree+44)+4*i)
            if u(light)!=3 or u(light+36)!=i+1 or u(light+32)!=1-i:raise ValueError('Invalid daylight branch')
    if u(4)!=36 or not u(28) or not all(u(tree+k) for k in (36,44,52,60,68,72,80,88,96)):
        raise ValueError('Missing PC forest array storage')
    branch=u(u(tree+12))
    if idx<0 and not sky and not u(branch+4)&(8<<16):return
    mesh=u(branch+20)
    if not u(mesh+16):raise ValueError('Empty render mesh')
    for i in range(u(mesh+16)):
        prim=u(u(mesh+20)+4*i)
        mat=u(prim+136)
        glass=u(mat+4)==0x20a09cf
        if glass:
            parameter=u(mat+96)
            if (not parameter or u(parameter)!=0 or u(mat+92)!=1 or u(mat+12)!=14
                    or u(mat+100)!=2 or u(mat+116)!=2 or u(prim+160)!=2):
                raise ValueError('Invalid glass material or dynamic parameter')
            cube=u(u(mat+120)+4)
            offset=u(u(cube+4)+8)
            if (u(cube)!=1408 or gpu[offset+84:offset+88]!=b'DXT1' or
                    offset+16592>len(gpu) or struct.unpack_from('<I',gpu,offset+112)[0]!=0xfe00):
                raise ValueError('Incomplete glass reflection cubemap')
        special={0x20a09cf:(24,2),0x1ab:(36,3),0x801af:(40,5),0x12:(24,1)}.get(u(mat+4))
        if special:
            stride,num=special
            stream=u(prim+152)
            n=u(stream+16)
            if stride==24 and u(mat+8)==0xab9352c4:stride=28
            if (sky!=(stride in (24,28) and not glass) or u(mat+116)!=num or not u(mat+16) or
                not u(mat+20) or not u(mat+44) or stream!=prim+168 or
                u(stream)!=stream+STREAM_SIZE or u(stream+12)!=stride or
                not n or n!=u(prim+140) or n%3 or u(stream+20)+n*stride>len(gpu) or
                u(prim+144)+2*n>len(gpu) or np.frombuffer(gpu,'<u2',n,u(prim+144)).max()>=n):
                raise ValueError('Invalid PC environment primitive')
            for j in range(num):
                binding=u(u(mat+120)+4*j)
                image=u(u(binding+4)+8)
                if binding in bindings or gpu[image:image+4]!=b'DDS ':
                    raise ValueError('Invalid PC environment texture')
                bindings.add(binding)
            continue
        count=u(mat+0x14)
        table=u(mat+0x2c)
        mode=u(mat+100)
        layer={0:0x26001,1:0x2001,2:0x2001}.get(mode)
        if not count or not table or u(table+4*(count-1))!=layer:
            raise ValueError(f'Primitive {i} has no valid diffuse shader layer')
        shader=u(mat+4)
        floats=3
        layers=()
        mapped=shader in (0x32,0x100063)
        if mapped:
            spec=shader==0x100063
            floats=4 if spec else 3
            layers=((5,0x11),(4,0x36021)) if spec else ((5,0x11),)
            if sky or u(prim+160)!=3 or u(u(prim+152)+36)!=31:
                raise ValueError('Invalid mapped primitive')
            for j,fmt in enumerate((b'DXT5',b'DXT1') if spec else (b'DXT5',),1):
                binding=u(u(mat+120)+4*j)
                offset=u(u(binding+4)+8)
                if (binding in bindings or u(binding)!=(389 if j==1 else 517)
                        or gpu[offset:offset+4]!=b'DDS ' or gpu[offset+84:offset+88]!=fmt):
                    raise ValueError('Invalid surface map')
                bindings.add(binding)
                h,w=struct.unpack_from('<II',gpu,offset+12)
                levels=max(w,h).bit_length()
                size=sum(((max(1,w>>k)+3)//4)*((max(1,h>>k)+3)//4)*(16 if j==1 else 8) for k in range(levels))
                if not w or not h or struct.unpack_from('<I',gpu,offset+28)[0]!=levels or offset+128+size>len(gpu):
                    raise ValueError('Invalid surface map mip chain')
        elif shader==0x10000a and not sky:
            floats,layers=5,((1,1),(2,0x26))
        elif shader==0x2020007:
            floats,layers=11,((2,0x36),(4,0x96066))
            if u(mat+68)!=0xa6000:raise ValueError('Invalid glow and metal parameters')
        elif shader==0x120003:
            floats,layers=7,((4,0x66036),)
        for slot,code in layers:
            ptr=u(mat+44+4*slot)
            if mode or u(mat+20+4*slot)!=1 or not ptr or u(ptr)!=code:
                raise ValueError(f'Primitive {i} has invalid effect layer {slot}')
        if u(mat+116)!={0x32:2,0x100063:3}.get(shader,1) or not u(mat+120) or u(mat+12)!=floats or not u(mat+16):
            raise ValueError(f'Primitive {i} has incomplete shader bindings')
        texture=u(u(mat+120))
        if sky and (mode or u(texture)!=0x80 or u(mat+24)!=1 or u(u(mat+48))!=1):
            raise ValueError('Invalid sky texture binding')
        for ptr in (mat,u(mat+16),table,u(mat+120),texture):
            if ptr in bindings:raise ValueError(f'Shared mutable material data on primitive {i}')
            bindings.add(ptr)
        resource=u(texture+4)
        image=u(resource+8)
        formats=(b'DXT1',b'DXT3') if mode==2 else (b'DXT3' if mode else b'DXT1',)
        if not image or gpu[image:image+4]!=b'DDS ' or gpu[image+84:image+88] not in formats:
            raise ValueError(f'Primitive {i} has a missing or mismatched diffuse texture')
        height,width=struct.unpack_from('<II',gpu,image+12)
        levels=max(1,struct.unpack_from('<I',gpu,image+28)[0])
        if not width or not height or levels>max(width,height).bit_length():
            raise ValueError('Invalid texture dimensions')
        size=sum(((max(1,width>>m)+3)//4)*((max(1,height>>m)+3)//4)*(16 if mode else 8) for m in range(levels))
        if image+128+size>len(gpu):raise ValueError('Truncated texture')
        stream=u(prim+152)
        if stream!=prim+168 or u(stream)!=stream+STREAM_SIZE or any(cpu[stream+40:stream+56]):
            raise ValueError(f'Overlapping or incomplete vertex stream on primitive {i}')
        n=u(stream+16)
        ix=u(prim+144)
        count=u(prim+140)
        stride=36 if mapped or u(mesh+24) else 28
        if not n or not count or count%3 or u(stream+12)!=stride or u(stream+20)+n*stride>len(gpu):
            raise ValueError(f'Invalid vertex stream on primitive {i}')
        if ix+2*count>len(gpu) or np.frombuffer(gpu,'<u2',count,ix).max()>=n:
            raise ValueError(f'Invalid index buffer on primitive {i}')


def check_navigation(data):
    def u(offset):return struct.unpack_from('<I',data,offset)[0]
    def xyz(offset):return np.array(struct.unpack_from('<3f',data,offset))
    count=u(24)
    line=u(72)
    way=u(68)
    if not 1<=u(28)<=count:raise ValueError('Invalid racing line count')
    nodes={way+i*176 for i in range(count)}
    used=set()
    for r in range(u(28)):
        row=line+32*r
        size=u(row)
        if not 3<=size<=count or not u(row+8):raise ValueError('Missing closed racing line')
        seg=u(row+4)
        visited=set()
        for i in range(size):
            link=u(seg+64*i+40)
            w,nxt=u(link+120),u(link+124)
            if w not in nodes or nxt not in nodes or w in visited:raise ValueError('Invalid racing line node')
            visited.add(w)
            used.add(link)
            if (nxt!=u(u(seg+64*((i+1)%size)+40)+120) or
                link not in [u(w+132)+160*j for j in range(u(w+124))] or
                link not in [u(u(nxt+128)+4*j) for j in range(u(nxt+120))] or
                (row,i) not in [(u(u(link+148)+16*j),u(u(link+148)+16*j+4)) for j in range(u(link+152))]):
                raise ValueError(f'Broken racing link on line {r+1}, segment {i+1}')
            if not np.dot(xyz(link),xyz(nxt)-xyz(w))>0:raise ValueError('Invalid driving direction')
    if used!={u(w+132)+160*j for w in nodes for j in range(u(w+124))}:
        raise ValueError('Unused navigation link')
    for i in range(u(32)):
        marker=u(76)+96*i
        w=u(marker+56)
        if marker not in [u(u(w+144)+j*4) for j in range(u(w+148))]:
            raise ValueError(f'Unattached race marker {i}')
        if not np.isfinite(xyz(marker)).all() or not np.isfinite(xyz(marker+16)).all():
            raise ValueError(f'Invalid orientation at marker {i}')


def check_casters(cpu,gpu):
    def u(pos):
        if pos<0 or pos+4>len(cpu):raise ValueError('Caster pointer outside CPU pages')
        return struct.unpack_from('<I',cpu,pos)[0]
    tree=u(u(4))
    group=u(20)
    if (u(0)!=1 or u(tree+4)!=name_hash(TREE_NAME) or u(group)!=name_hash('g_common')
        or u(group+4)!=1 or u(u(group+8))!=u(tree+4)):
        raise ValueError('Invalid caster root')
    mesh=u(u(u(tree+12))+20)
    if not u(mesh+16):raise ValueError('Missing shadow geometry')
    for i in range(u(mesh+16)):
        prim=u(u(mesh+20)+4*i)
        m=u(prim+136)
        s=u(prim+152)
        count,offset=u(prim+140),u(prim+144)
        n=u(s+16)
        if (not n or not count or count%3 or u(s+12)!=24 or u(s+20)+24*n>len(gpu)
            or offset+count*2>len(gpu) or np.frombuffer(gpu,'<u2',count,offset).max()>=n):
            raise ValueError('Invalid caster stream')
        alpha=u(m+100)
        if (alpha not in (0,1) or u(m+116)!=alpha or u(m+20)!=1 or u(m+12)!=5
            or u(u(m+44))!=(0x2001 if alpha else 0x26026) or u(s+36)!=(19 if alpha else 11)
            or u(m+104)!=0x20a0000 or u(m+4)!=(67 if alpha else 0x2000052)):
            raise ValueError('Invalid caster shader')
        if alpha:
            tex=u(u(m+120))
            image=u(u(tex+4)+8)
            if (u(m+36)!=1 or u(u(m+60))!=0x36006 or gpu[image:image+4]!=b'DDS '
                or gpu[image+84:image+88]!=b'DXT3'):
                raise ValueError('Invalid caster cutout')

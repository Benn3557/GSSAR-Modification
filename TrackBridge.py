"""Original PC track arrays. Always derive offsets from the verified source pair."""
import struct
from types import SimpleNamespace
import numpy as np


def locator_count(logic):
    """Recover only a complete final locator array in the PC v65538 layout."""
    _,version,triggers,count,first,links,start,_=struct.unpack_from('<8I',logic)
    if start+80*count<=len(logic):
        return count
    available,remainder=divmod(len(logic)-start,80)
    if (version!=65538 or first!=32 or links!=first+112*triggers
            or start<links+4*triggers or start%16 or available<=0 or remainder):
        raise ValueError('Invalid LOGC locator table. Check the original track files.')
    return available


def tables(pair):
    raw=pair.raw[0]
    result=[]
    def select(tag):
        nonlocal base,size
        base,size=pair.chunks.get(tag,(0,0))
        return size
    base=size=0
    def check(offset,n):
        if offset<0 or offset+n>size:
            raise ValueError(f'Track array outside chunk at {offset}')
        return base+offset
    def u(o):
        return struct.unpack_from('<I',raw,check(o,4))[0]
    def offsets(start,count,step):
        if count and not start:raise ValueError('Missing track pointer')
        check(start,count*step)
        return range(start,start+count*step,step)
    def add(name,addresses,edges=(),faces=(),fields=(),color=(0.2,0.8,1,1)):
        if not len(addresses):return
        absolute=np.array([check(o,12) for o in addresses])
        xyz=np.array([struct.unpack_from('<3f',raw,k) for k in absolute],dtype='f')
        if not np.isfinite(xyz).all():raise ValueError('Invalid coordinates in '+name)
        result.append(SimpleNamespace(name=name,offsets=absolute,xyz=xyz,edges=edges,
                                      faces=faces,fields=fields,color=color))
    if select(b'TRAK') and size>=112 and u(4) in (8,9):
        modern=u(4)>=9
        ptr=0x4c if modern else 0x44
        way=offsets(u(ptr),u(24),176)
        lines=offsets(u(ptr+4),u(28),32)
        markers=offsets(u(ptr+8),u(32),96)
        # PC v8 stores outgoing links inline and incoming links via pointers.
        target={}
        for i,w in enumerate(way):
            for link in offsets(u(w+132),u(w+124),160):
                target[link]=i
        edges=set()
        for i,w in enumerate(way):
            for ref in offsets(u(w+128),u(w+120),4):
                j=target.get(u(ref))
                if j is not None and j!=i:edges.add(tuple(sorted((i,j))))
        add('Waypoints',way,sorted(edges),fields=[('Target speed',136,'f'),('Flags',116,'i')])
        link_points=[link+j for link in target for j in (16,32)]
        add('Link boundaries',link_points,[(j,j+1) for j in range(0,len(link_points),2)])
        for i,line in enumerate(lines):
            seg=offsets(u(line+4),u(line),64)
            edges=[(j,j+1) for j in range(len(seg)-1)]
            if u(line+8) and len(seg)>2:edges.append((len(seg)-1,0))
            add(f'Racing line {i+1}',seg,edges,color=(1,0.35,0.05,1))
            add(f'Safe line {i+1}',[k+16 for k in seg],edges,color=(0.1,1,0.2,1))
        add('Track markers',markers,fields=[('Type',48,'i'),('Radius',52,'f'),('Value',60,'i'),
                                            ('Jump speed',72,'f'),('Flags',76,'i')],color=(1,0.8,0.1,1))
    if select(b'LOGC') and size>=32 and u(4)==65538:
        count=locator_count(memoryview(raw)[base:base+size])
        if count!=u(12):
            message=f'LOGC declares {u(12)} locators. Using {count} complete records and preserving the source header.'
            print(message)
            pair.locator_warning=message
        loc=offsets(u(24),count,80)
        add('Locators',[k+48 for k in loc],fields=[('Group hash',-48,'i'),('Locator hash',-44,'i'),
            ('Tree hash',-36,'i'),('Flags',-20,'i'),('Health',-16,'i')],color=(1,0.2,0.6,1))
        triggers=offsets(u(16),u(8),112)
        add('Trigger centers',[k+16 for k in triggers],color=(1,0.4,0.1,1))
    if select(b'COLI') and size>=72:
        vertices=offsets(u(48),u(8),16)
        tris=offsets(u(52),u(12),12)
        faces=[]
        seen=set()
        for o in tris:
            face=struct.unpack_from('<3H',raw,base+o)
            key=tuple(sorted(face))
            if max(face)>=len(vertices) or len(set(face))<3 or key in seen:continue
            seen.add(key)
            faces.append(face)
        add('Collision',vertices,faces=faces,color=(0.8,0.3,1,1))
    return result


def export_track(pair, missing_only=False):
    import bpy
    records=tables(pair)
    if not records:return
    scene=bpy.context.scene
    if missing_only:
        present={o.get('gassar_track') for o in scene.objects}
        records=[t for t in records if t.name not in present and t.name!='Collision']
        if not records:return
    col=bpy.data.collections.new('PC track data')
    scene.collection.children.link(col)
    col.hide_render=True
    scene['gassar_track_data']=True
    for t in records:
        mesh=bpy.data.meshes.new(t.name)
        xyz=t.xyz[:,[0,2,1]].copy()
        xyz[:,1]*=-1
        mesh.from_pydata(xyz.tolist(),list(t.edges),list(t.faces))
        mesh.update()
        obj=bpy.data.objects.new(t.name,mesh)
        col.objects.link(obj)
        obj['gassar_track']=t.name
        obj.show_in_front=True
        obj.display_type='WIRE'
        obj.color=t.color
        obj.hide_render=True
        obj.hide_set(t.name!='Waypoints')
        for label,offset,fmt in t.fields:
            attr=mesh.attributes.new(label,'FLOAT' if fmt=='f' else 'INT','POINT')
            values=[struct.unpack_from('<'+fmt,pair.raw[0],k+offset)[0] for k in t.offsets]
            attr.data.foreach_set('value',np.array(values,'f' if fmt=='f' else 'i'))


def import_track(pair):
    import bpy
    if not bpy.context.scene.get('gassar_track_data'):return
    objects=[o for o in bpy.context.scene.objects if 'gassar_track' in o]
    indexed={o['gassar_track']:o for o in objects}
    records=tables(pair)
    if bpy.context.scene.get('gassar_replace') and 'Collision' not in indexed:
        records=[t for t in records if t.name!='Collision']
    if len(objects)!=len(records) or set(indexed)!={t.name for t in records}:
        missing=', '.join(sorted({t.name for t in records}-set(indexed)))
        raise ValueError('Missing '+missing+'. Fit Route to Loop to rebuild navigation.' if missing else 'Duplicate or unknown track data layer')
    for t in records:
        obj=indexed[t.name]
        mesh=obj.data
        if len(mesh.vertices)!=len(t.xyz) or len(mesh.polygons)!=len(t.faces):
            raise ValueError(t.name+': keep original point counts and order')
        if t.faces:
            ids=np.empty(len(mesh.loops),'i')
            mesh.loops.foreach_get('vertex_index',ids)
            if not np.array_equal(ids,np.asarray(t.faces).ravel()):
                raise ValueError('Keep original collision triangle indices and surface assignments')
        else:
            actual={tuple(sorted(e.vertices)) for e in mesh.edges}
            if actual!={tuple(sorted(e)) for e in t.edges}:
                raise ValueError(t.name+': keep original links')
        co=np.empty((len(t.xyz),3),'f')
        mesh.vertices.foreach_get('co',co.ravel())
        matrix=np.array(obj.matrix_world if obj.parent else obj.matrix_basis)
        co=co @ matrix[:3,:3].T+matrix[:3,3]
        co=co[:,[0,2,1]].astype('f')
        co[:,2]*=-1
        if not np.isfinite(co).all():raise ValueError('Invalid position in '+t.name)
        changed=np.flatnonzero(np.any(co!=t.xyz,axis=1))
        for i in changed:
            k=t.offsets[i]
            struct.pack_into('<3f',pair.out[0],k,*co[i])
            if t.name=='Trigger centers':
                for offset in (32,48,64,80):
                    old=struct.unpack_from('<3f',pair.raw[0],k+offset)
                    struct.pack_into('<3f',pair.out[0],k+offset,*(np.array(old)+(co[i]-t.xyz[i])))
        if len(changed):pair.edits.append(f'{t.name}: moved {len(changed)} points')
        for label,offset,fmt in t.fields:
            attr=mesh.attributes.get(label)
            if not attr:raise ValueError('Missing attribute '+label)
            for i,k in enumerate(t.offsets):
                old=struct.unpack_from('<'+fmt,pair.raw[0],k+offset)[0]
                value=attr.data[i].value
                if value==old:continue
                if not np.isfinite(value):raise ValueError('Invalid '+label)
                struct.pack_into('<'+fmt,pair.out[0],k+offset,value)
                pair.edits.append(f'{t.name} {i} {label}')


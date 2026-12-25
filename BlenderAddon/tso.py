"""Independent, scene-local PC TSO markers. Never included in the track mesh."""
import base64
import math
import json
from pathlib import Path
import re
import secrets
import struct
import bpy
from mathutils import Euler, Quaternion, Vector
from bpy.props import StringProperty, BoolProperty, CollectionProperty, IntProperty
from bpy_extras.io_utils import ImportHelper, ExportHelper
from .NativeCourse import name_hash
from .TsoFormat import parse_tso, rebuild, LOC
from . import missions,tracks
from .sections import section

OBJECTS=json.loads(Path(__file__).with_name('objects.json').read_text())
NAMES={int(k):v for k,v in OBJECTS['names'].items()}


def model_key(obj,rows):
    if obj.get('tso_line_model'):return int(obj['tso_line_model'],16)
    if obj.get('library_row'):return unpack(obj['library_row'])[3]
    return rows[obj['tso_index']][3]


def unpack(data):
    return LOC.unpack(base64.b64decode(data,validate=True))


KNOWN=['Ring','Robo02','CrabMeat','Gadgets','Zipper','Sunflower','Enemy_Wander','CrabMeat_Enemy',
       'MISSION1_CollectItems','MISSION1_HitItems','MISSION1_AvoidItems']


LIBRARY=Path(__file__).with_name('MissionModels.blend')
STANDINS={'Robo02':'Robo03','Fruit':'Apple','NORMAL_GATE':'Mission_Gate_Yellow',
          **{color.upper()+'_GATE':'Mission_Gate_'+color for color in ('Red','Blue','Green','Yellow')}}
MODEL_NAMES={}
# The EMERALD parent turns from X=180 in bind to identity in Auto.
# Yellow uses a separate Crystal rig. Only adjust the static preview.
EMERALD_FLIP={'MISSION_Chaos_Emerald'}|{'MISSION_Emeralds_'+c for c in
    ('Blue','Green','Grey','Orange','Purple','Red')}


def model_names():
    if not MODEL_NAMES and LIBRARY.is_file():
        with bpy.data.libraries.load(str(LIBRARY),link=False) as (src,dst):
            names=[n[4:] for n in src.collections if n.startswith('TSO ')]
        MODEL_NAMES.update({name_hash(n):n for n in names+list(STANDINS)})
    return MODEL_NAMES


def display_models(objects,rows,show):
    names=model_names() if show else {}
    targets={}
    for obj in objects:
        key=model_key(obj,rows)
        name=names.get(key)
        if name:targets[obj]=STANDINS.get(name,name)
        elif obj.instance_collection and obj.instance_collection.get('gassar_mission'):
            obj.instance_type='NONE'
            obj.instance_collection=None
            obj.empty_display_type='CIRCLE' if key==name_hash('Ring') else 'ARROWS'
            obj.empty_display_size=1
            obj.pop('tso_standin',None)
    models={c['gassar_mission']:c for c in bpy.data.collections if 'gassar_mission' in c}
    missing=set(targets.values())-models.keys()
    if missing:
        with bpy.data.libraries.load(str(LIBRARY),link=False) as (src,dst):
            dst.collections=['TSO '+n for n in sorted(missing) if 'TSO '+n in src.collections]
        models.update({c['gassar_mission']:c for c in dst.collections if c})
    count=0
    # Pot bind meshes extend below the origin. Native upright locators use identity.
    for name in set(targets.values()) & (EMERALD_FLIP|{'SDA_Pot_Breakable_BLUE','SDA_Pot_Breakable_RED'}):
        if name in models:
            for part in models[name].objects:
                part.rotation_euler.x=math.pi
    for obj,name in targets.items():
        if name not in models:continue
        obj.instance_type='COLLECTION'
        obj.instance_collection=models[name]
        obj.empty_display_type='PLAIN_AXES'
        obj.empty_display_size=.35
        if not obj.get('tso_line_model') and names[model_key(obj,rows)] in STANDINS:obj['tso_standin']=name
        count+=1
    return count


class GASSAR_OT_tso_models(bpy.types.Operator):
    bl_idname='gassar.tso_models'
    bl_label='Update TSO Models'
    bl_options={'UNDO'}
    show:BoolProperty(default=True)

    def execute(self,context):
        s=context.scene
        objects=markers(s)
        count=display_models(objects,parse_tso(source(s))['items'],self.show)
        s['tso_show_models']=self.show
        if self.show:self.report({'INFO'},f'Showing models for {count} of {len(objects)} placements')
        return {'FINISHED'}


def labels(folder):
    words=set(KNOWN)
    for filename in ('Groups.txt','ItemDefaults.txt'):
        path=folder/filename
        if path.is_file():
            for line in path.read_text(errors='replace').splitlines():
                words.update(re.findall('[A-Za-z0-9_]+',line.split('//')[0]))
    return {name_hash(s):s for w in sorted(words) for s in (w,w.lower(),w.upper())}|NAMES|model_names()


def mission_layer(context):
    col=context.scene.gassar_tso_collection
    if col:
        return next((layer for layer in context.view_layer.layer_collection.children
                     if layer.collection==col),None)


def layer_hidden(scene,view_layer):
    col=scene.gassar_tso_collection
    return any(c.collection==col and c.hide_viewport for c in view_layer.layer_collection.children)


_visibility={}


def sync_visibility(context):
    # Older projects can open with only the original collection hidden.
    scene=context.scene
    if not scene or 'tso_source' not in scene:return
    layer=mission_layer(context)
    if not layer:return
    key=(scene.session_uid,context.view_layer.name)
    current=(layer.hide_viewport,len(scene.objects))
    previous=_visibility.get(key)
    if previous==current:return
    _visibility[key]=current
    if current[0] or (previous and previous[0]):missions.refresh(scene,context)


class GASSAR_OT_toggle_tso(bpy.types.Operator):
    bl_idname='gassar.toggle_tso'
    bl_label='Show Mission Items (TSO)'
    bl_description='Toggle all TSO placements in this view layer, including pasted objects'
    bl_options={'UNDO'}

    def execute(self,context):
        layer=mission_layer(context)
        if layer is None:return {'CANCELLED'}
        layer.hide_viewport=not layer.hide_viewport
        context.view_layer.update()
        missions.refresh(context.scene,context)
        return {'FINISHED'}


def visibility_control(layout,context):
    layer=mission_layer(context)
    if layer is None:return True
    layout.operator('gassar.toggle_tso',icon='CHECKBOX_DEHLT' if layer.hide_viewport else 'CHECKBOX_HLT')
    return not layer.hide_viewport


def markers(scene):
    return [o for o in scene.objects if 'tso_index' in o]


def source(scene):
    return base64.b64decode(scene['tso_source'],validate=True)


class GASSAR_PG_tso_choice(bpy.types.PropertyGroup):
    index:IntProperty(default=-1)
    data:StringProperty()
    group:StringProperty()


def library(scene):
    names=NAMES|model_names()
    def label(k):return names.get(k,f'0x{k:08X}')
    rows=parse_tso(source(scene))['items']
    templates=scene.gassar_tso_templates
    selected=templates.get(scene.gassar_tso_template)
    local=set()
    for entry in templates:
        if entry.index<0:continue
        row=rows[entry.index]
        local.add((row[0],*row[2:12]))
        entry.name=f'{label(row[3])} / {label(row[0])} / {label(row[4])} #{entry.index}'
    if selected:scene.gassar_tso_template=selected.name
    for n,(track,data) in enumerate(OBJECTS['items']):
        row=unpack(data)
        if (row[0],*row[2:12]) in local:continue
        group=label(row[0])
        if group not in scene.gassar_tso_groups:
            scene.gassar_tso_groups.add().name=group
        entry=templates.add()
        entry.name=f'{label(row[3])} / {group} / {label(row[4])} [{track} {n}]'
        entry.data=data
        entry.group=group
    for obj in markers(scene):
        if obj.name.startswith('TSO 0x'):
            key=model_key(obj,rows)
            if key in names:obj.name='TSO '+names[key]
    scene['object_library_version']=50


class GASSAR_OT_object_library(bpy.types.Operator):
    bl_idname='gassar.object_library'
    bl_label='Load All Track Objects'
    bl_options={'UNDO'}

    def execute(self,context):
        s=context.scene
        if s.get('object_library_version')!=50:library(s)
        return {'FINISHED'}


class GASSAR_PG_tso_owner(bpy.types.PropertyGroup):
    marker:bpy.props.PointerProperty(type=bpy.types.Object)


def remember(scene,obj):
    entry=scene.gassar_tso_owners.add()
    entry.name=obj['tso_id']
    entry.marker=obj


def marker(scene,i,row,label,group,added=False,key=None):
    obj=bpy.data.objects.new('TSO '+label,None)
    scene.gassar_tso_collection.objects.link(obj)
    obj['tso_index']=i
    obj['tso_added']=added
    if key is None:key=secrets.randbits(32) if added else row[1]
    obj['tso_id']=f'{key:08X}'
    obj.gassar_tso_group=group
    obj.rotation_mode='QUATERNION'
    obj.location=(row[12],-row[14],row[13])
    obj.rotation_quaternion=(row[19],row[16],-row[18],row[17])
    obj.lock_scale=(True,)*3
    obj.empty_display_type='CIRCLE' if label=='Ring' else 'ARROWS'
    obj.empty_display_size=1
    obj.show_in_front=True
    obj.hide_render=True
    remember(scene,obj)
    return obj


def load(scene,path,fresh):
    if 'tso_source' in scene or markers(scene):raise ValueError('Clear the current TSO first')
    raw=path.read_bytes()
    parsed=parse_tso(raw)
    names=labels(path.parent)
    def label(key):return names.get(key,f'0x{key:08X}')
    linked={t['key'] for t in parsed['triggers']}
    col=bpy.data.collections.new('TSO - '+path.stem)
    scene.collection.children.link(col)
    scene.gassar_tso_collection=col
    scene['tso_source']=base64.b64encode(raw).decode()
    scene['tso_filename']=path.name
    if path.stem.lower() in tracks.slots():scene.gassar_track_picker=path.stem.lower()
    if not tracks.project(scene).gassar_missions:
        for params in (path.parent.parent/'MissionParams.dat',missions.DEFAULT):
            if params.is_file():
                try:missions.load(scene,params)
                except (ValueError,OSError) as exc:print('Mission settings unavailable:',exc)
                else:break
    else:
        scene.gassar_mission=next((r.name for r in tracks.project(scene).gassar_missions if r.track==path.stem.lower()),scene.gassar_mission)
    scene['tso_fresh']=fresh
    groups=scene.gassar_tso_groups
    templates=scene.gassar_tso_templates
    seen=set()
    for i,row in enumerate(parsed['items']):
        group=label(row[0])
        model=label(row[3])
        if group not in groups:
            entry=groups.add()
            entry.name=group
            entry.index=i
        if not fresh:
            obj=marker(scene,i,row,model,group)
            if row[1] in linked:
                obj['tso_linked']=True
                obj.lock_location=obj.lock_rotation=(True,)*3
                obj.lock_rotation_w=True
        key=(row[0],*row[2:5])
        if row[1] not in linked and key not in seen:
            seen.add(key)
            choice=templates.add()
            choice.name=f'{model} / {group} / {label(row[4])} #{i}'
            choice.index=i
    group_file=path.parent/'Groups.txt'
    if group_file.is_file():
        for line in group_file.read_text(errors='replace').splitlines():
            match=re.match(r'\s*(\w+)\s*:[01]',line)
            if match and match[1] not in groups:groups.add().name=match[1]
    library(scene)
    scene.gassar_tso_template=next((x.name for x in templates if x.name.startswith('Ring / ')),
                                    templates[0].name if templates else '')
    scene['tso_show_models']=True
    if not fresh:
        prepare_lines(scene,parsed)
        display_models(markers(scene),parsed['items'],True)
        if scene.gassar_only_mission:
            bpy.context.view_layer.update()
            missions.refresh(scene,bpy.context)


def scaled(obj):
    return any(abs(v-1)>1e-5 for v in (*obj.scale,*obj.delta_scale))


def rotation(obj):
    mode=obj.rotation_mode
    if mode=='QUATERNION':
        q=obj.rotation_quaternion.copy()
        delta=obj.delta_rotation_quaternion
        if tuple(delta)!=(1,0,0,0):q=delta @ q
    elif mode=='AXIS_ANGLE':
        angle,*axis=obj.rotation_axis_angle
        q=Quaternion(axis,angle)
    else:
        q=obj.rotation_euler.to_quaternion()
        if any(obj.delta_rotation_euler):q=obj.delta_rotation_euler.to_quaternion() @ q
    return q


def get_angles(obj):
    return tuple(obj.rotation_quaternion.normalized().to_euler('XYZ'))


def set_angles(obj,angles):
    obj.rotation_quaternion=Euler(angles,'XYZ').to_quaternion()


class GASSAR_OT_tso_reset_scale(bpy.types.Operator):
    bl_idname='gassar.tso_reset_scale'
    bl_label='Reset Selected TSO Scale'
    bl_options={'UNDO'}

    def execute(self,context):
        for obj in context.selected_objects:
            if 'tso_index' in obj:
                obj.scale=(1,1,1)
                obj.delta_scale=(1,1,1)
        return {'FINISHED'}


def encode(scene,pending=None):
    raw=source(scene)
    parsed=parse_tso(raw)
    rows=parsed['items']
    linked={t['key'] for t in parsed['triggers']}
    owners={e.name:e.marker for e in scene.gassar_tso_owners}
    objects=markers(scene)
    reserved={r[1] for r in rows}|linked|{int(o['tso_id'],16) for o in objects}|{0,0xffffffff}
    used=linked|{r[1] for r in rows}
    changes={}
    additions=[]
    lines=[]
    line_sources={}
    object_sources={}
    for obj in objects:
        i=obj['tso_index']
        if obj.get('tso_line_data'):
            data=base64.b64decode(obj['tso_line_data'])
            row=parse_tso(data)['items'][0]
            line_sources[int(obj['tso_id'],16)]=(data,0)
        elif obj.get('library_row'):row=unpack(obj['library_row'])
        elif not 0<=i<len(rows):raise ValueError('Invalid TSO marker index')
        else:row=rows[i]
        if obj.get('tso_collect_line') and not obj.get('tso_line_data'):
            data,j,row,_=collect_template(obj['tso_line'])
            line_sources[int(obj['tso_id'],16)]=(data,j)
        group=scene.gassar_tso_groups.get(obj.gassar_tso_group)
        if group is None:raise ValueError('Select a valid group for '+obj.name)
        if group.index>=0:group_id=rows[group.index][0]
        elif re.fullmatch(r'0x[0-9A-Fa-f]{8}',group.name):group_id=int(group.name,16)
        else:group_id=name_hash(group.name)
        if obj.parent or obj.constraints or obj.animation_data:
            raise ValueError(obj.name+': use unparented static markers')
        x,y,z=obj.location+obj.delta_location
        xyz=(x,z,-y)
        q=rotation(obj)
        rot=(q.x,q.z,-q.y,q.w)
        if rot==row[16:20]:
            rot=None
        elif not math.isfinite(q.magnitude) or q.magnitude<1e-6:
            raise ValueError('Invalid rotation on '+obj.name)
        else:
            rot=tuple(v/q.magnitude for v in rot)
        # Scene references survive renaming and reordering. For 1.9.38
        # projects without references the first instance keeps the ID.
        original=f'{row[1]:08X}'
        if obj.get('tso_new_line'):
            key=int(obj['tso_id'],16)
            if owners.get(obj['tso_id'],obj)!=obj or any(line[1]==key for line in lines):
                raise ValueError('Use Add Start or Add End instead of duplicating a trigger-linked line')
            lines.append((i,key,group_id,xyz,rot))
            continue
        if not obj['tso_added'] and i not in changes and owners.get(original,obj)==obj:
            changes[i]=(group_id,xyz,rot)
            continue
        if not obj.get('library_row') and row[1] in linked:
            raise ValueError(obj.name+': cannot duplicate a trigger-linked placement')
        key=int(obj['tso_id'],16)
        if key in used or owners.get(obj['tso_id'],obj)!=obj:
            key=secrets.randbits(32)
            while key in reserved:key=secrets.randbits(32)
            reserved.add(key)
            if pending is not None:pending.append((obj,key))
        used.add(key)
        if obj.get('library_row'):object_sources[key]=LOC.pack(*row)
        additions.append((i,key,group_id,xyz,rot))
    data=rebuild(raw,changes,additions,scene['tso_fresh'],move_line,lines,line_sources,object_sources)
    sizes={int(o['tso_id'],16):(o.gassar_line_width,o.gassar_line_depth) for o in objects
           if o.get('tso_line') and (o.gassar_line_width!=1 or o.gassar_line_depth!=0)}
    if not sizes:return data
    result=bytearray(data)
    for trigger in parse_tso(data)['triggers']:
        if trigger['key'] not in sizes:continue
        width,depth=sizes[trigger['key']]
        at=trigger['offset']
        for j,point in sized_corners(data,at,width,depth).items():
            struct.pack_into('<3f',result,at+j,*point)
        if depth:
            y=struct.unpack_from('<f',data,at+20)[0]
            struct.pack_into('<f',result,at+20,y-depth)
    return bytes(result)


def sized_corners(data,at,width,depth):
    corners={}
    for left,right in ((32,48),(80,64)):
        a,b=[Vector(struct.unpack_from('<3f',data,at+j)) for j in (left,right)]
        center=(a+b)*.5
        for j,v in ((left,a),(right,b)):
            point=center+(v-center)*width
            if left==32:point.y-=depth
            corners[j]=point
    return corners


LINE_SCRIPTS={name_hash('MISSION_Start_Line'):'Start',name_hash('MISSION_End_Line'):'End'}
AMY_GROUP=name_hash('MISSION1_Checkpoints')
COLLECT_LINES=Path(__file__).with_name('CollectLines.tso')


def collect_template(kind,trigger_kind=9):
    data=COLLECT_LINES.read_bytes()
    for i,row,ts in line_info(parse_tso(data)):
        if LINE_SCRIPTS[row[4]]==kind and len(ts)==1 and ts[0]['kind']==trigger_kind:
            return data,i,row,ts[0]
    raise ValueError('Missing Mission 13 line template')


def selected_mission(s):
    r=tracks.project(s).gassar_missions.get(s.gassar_mission)
    if r and r.track==Path(s.get('tso_filename','')).stem.lower():return r


def mission_line_options(s,p):
    r=selected_mission(s)
    options=list(available_lines(p))
    if not r:return [] if tracks.project(s).gassar_missions else options
    group=missions.line_group(s,r)
    if not group:return []
    key=name_hash(group)
    result=[(i,row,ts[0]) for i,row,ts in line_info(p)
            if row[0]==key and len(ts)==1 and ts[0]['kind'] in (1,9)]
    if COLLECT_LINES.is_file():
        for index,kind in [(-1,'Start'),(-2,'End')]:
            if any(LINE_SCRIPTS[row[4]]==kind for _,row,_ in result):continue
            trigger_kind=result[0][2]['kind'] if result else (9 if (r.preset or r.number)==13 else 1)
            data,j,row,t=collect_template(kind,trigger_kind)
            result.append((index,(key,*row[1:]),t))
    return result


def line_source(obj,p):
    if obj.get('tso_line_data'):
        data=parse_tso(base64.b64decode(obj['tso_line_data']))
        return data['items'][0],data['triggers']
    if obj.get('tso_collect_line'):
        _,_,row,t=collect_template(obj['tso_line'])
        return row,[t]
    row=p['items'][obj['tso_index']]
    return row,[t for t in p['triggers'] if t['key']==row[1]]


def line_delta(row,rotation_xyzw):
    if rotation_xyzw is None:return Quaternion()
    def quat(values):
        x,y,z,w=values
        q=Quaternion((w,x,y,z))
        if q.magnitude<1e-6:raise ValueError('Invalid mission line rotation')
        return q.normalized()
    return quat(rotation_xyzw) @ quat(row[16:]).inverted()


def move_line(row,xyz,rot,trigger,tail,offset):
    if row[4] not in LINE_SCRIPTS or trigger['kind'] not in (1,9):
        raise ValueError('Only mission start/end lines with type 1 or 9 linked triggers can move')
    delta=line_delta(row,rot)
    # Anchor, four world-space corners and a direction vector. Preserve W and extra data.
    for j in (16,32,48,64,80,96):
        if j==96 and rot is None:continue
        point=Vector(struct.unpack_from('<3f',tail,offset+j))
        moved=delta @ point if j==96 else Vector(xyz)+delta @ (point-Vector(row[12:15]))
        if not all(math.isfinite(v) for v in moved):raise ValueError('Invalid trigger geometry')
        struct.pack_into('<3f',tail,offset+j,*moved)


def line_info(parsed):
    by_id={}
    for t in parsed['triggers']:by_id.setdefault(t['key'],[]).append(t)
    for i,row in enumerate(parsed['items']):
        if row[4] in LINE_SCRIPTS:yield i,row,by_id.get(row[1],[])


def available_lines(parsed):
    for i,row,ts in line_info(parsed):
        if len(ts)==1 and ts[0]['kind']==1 and row[0]!=name_hash('MISSION1_Checkpoints2'):
            yield i,row,ts[0]


def place_line(scene,obj,row,trigger):
    q=rotation(obj).normalized()
    delta=line_delta(row,(q.x,q.z,-q.y,q.w))
    x,y,z=delta @ (Vector(trigger['center'])-Vector(row[12:15]))
    obj.location=scene.cursor.location-Vector((x,-z,y))-obj.delta_location


def add_line(context,index,copy=None):
    s=context.scene
    p=parse_tso(source(s))
    choice=next((v for v in mission_line_options(s,p) if v[0]==index),None)
    if not choice:raise ValueError('No matching start or end trigger template')
    i,row,trigger=choice
    group=next((g.name for g in s.gassar_tso_groups if g.index>=0 and p['items'][g.index][0]==row[0]),None)
    if not group and selected_mission(s):
        group=missions.line_group(s,selected_mission(s))
        if group not in s.gassar_tso_groups:s.gassar_tso_groups.add().name=group
    if not group or not s.gassar_tso_collection:raise ValueError('Missing TSO group or collection')
    occupied={int(o['tso_id'],16) for o in markers(s)}
    key=row[1]
    if not s['tso_fresh'] or key in occupied or copy or i<0:
        reserved=occupied|{r[1] for r in p['items']}|{t['key'] for t in p['triggers']}|{0,0xffffffff}
        reserved.add(key)
        while key in reserved:key=secrets.randbits(32)
    kind=LINE_SCRIPTS[row[4]]
    if copy is not None:
        obj=copy
        obj['tso_index']=i
        obj['tso_added']=True
        obj['tso_id']=f'{key:08X}'
        obj.gassar_tso_group=group
        remember(s,obj)
    else:obj=marker(s,i,row,kind+' Line',group,True,key)
    for prop in ('tso_line_data','tso_line_model','tso_collect_line'):
        if prop in obj:del obj[prop]
    if i<0:
        data,j,original,t=collect_template(kind,trigger['kind'])
        at=t['offset']
        size=112+len(bytes.fromhex(t['extra']))
        single=bytearray(struct.pack('<5H',203,0,1,0,1)+b'\xaa'*6+data[16+j*80:96+j*80]+data[at:at+size])
        struct.pack_into('<I',single,16,row[0])
        obj['tso_line_data']=base64.b64encode(single).decode()
        obj['tso_line_model']=f'{row[3]:08X}'
    obj['tso_linked']=True
    obj['tso_new_line']=True
    obj['tso_line']=kind
    if copy is None:
        if s.gassar_tso_cursor_rotation:obj.rotation_quaternion=s.cursor.matrix.to_quaternion()
        else:obj.rotation_quaternion=(1,0,0,0)
        place_line(s,obj,row,trigger)
    if s.get('tso_show_models',True):display_models([obj],p['items'],True)
    context.view_layer.update()
    if obj.name in context.view_layer.objects:
        for other in context.selected_objects:other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active=obj
    return obj


def pasted_lines(s):
    owners={e.name:e.marker for e in s.gassar_tso_owners}
    return [o for o in markers(s) if o.get('tso_line') and owners.get(o['tso_id']) is not None
            and owners[o['tso_id']]!=o]


def prepare_lines(scene,parsed):
    objs={o['tso_index']:o for o in markers(scene) if not o['tso_added']}
    for i,row,triggers in line_info(parsed):
        if i not in objs or not triggers or any(t['kind'] not in (1,9) for t in triggers):continue
        obj=objs[i]
        obj['tso_line']=LINE_SCRIPTS[row[4]]
        obj.lock_location=obj.lock_rotation=(False,)*3
        obj.lock_rotation_w=False


def restore(scene):
    if not scene.get('tso_fresh'):raise ValueError('Use this on an empty-template project')
    if any(o.get('tso_new_line') for o in markers(scene)):
        raise ValueError('Remove added lines before restoring all original missions')
    parsed=parse_tso(source(scene))
    groups={parsed['items'][g.index][0]:g.name for g in scene.gassar_tso_groups if g.index>=0}
    linked={t['key'] for t in parsed['triggers']}
    if any(r[0] not in groups for r in parsed['items']):raise ValueError('Template groups missing')
    if not scene.gassar_tso_collection:raise ValueError('Restore the TSO collection first')
    for i,row in enumerate(parsed['items']):
        label=model_names().get(row[3],f'0x{row[3]:08X}')
        obj=marker(scene,i,row,label,groups[row[0]])
        if row[1] in linked:
            obj['tso_linked']=True
            obj.lock_location=obj.lock_rotation=(True,)*3
            obj.lock_rotation_w=True
    scene['tso_fresh']=False
    prepare_lines(scene,parsed)
    if scene.get('tso_show_models',True):display_models(markers(scene),parsed['items'],True)


def mission_report(scene,context):
    p=parse_tso(encode(scene))
    current=selected_mission(scene)
    if not current:return ['Select a mission on the loaded track']
    group=missions.line_group(scene,current)
    if not group:return ['No start/end scripts for this mission']
    lines=[(r,ts) for i,r,ts in line_info(p) if r[0]==name_hash(group)]
    notes=[]
    for script,kind in LINE_SCRIPTS.items():
        subset=[ts for r,ts in lines if r[4]==script]
        if not subset:notes.append('Missing '+kind+' in '+group)
        if any(len(ts)!=1 or ts[0]['kind'] not in (1,9) for ts in subset):notes.append(kind+' trigger mismatch')
    if not p['n']:notes.append('Original first table absent')
    if lines:
        try:
            from .TrackBuilder import race_path
            from mathutils.kdtree import KDTree
            points=race_path(context)
            tree=KDTree(len(points))
            for i,v in enumerate(points):tree.insert(v,i)
            tree.balance()
            for row,ts in lines:
                for t in ts:
                    x,y,z=t['center']
                    distance=tree.find((x,-z,y))[2]
                    if distance>50:notes.append(f"{LINE_SCRIPTS[row[4]]} {row[1]:08X}: {distance:.0f} units from waypoint")
        except (ValueError,RuntimeError,IndexError):
            notes.append('No custom route for proximity check')
    return notes


class GASSAR_OT_tso_mission(bpy.types.Operator):
    bl_idname='gassar.tso_mission'
    bl_label='Mission Tools'
    bl_options={'UNDO'}
    action:StringProperty()
    index:IntProperty(default=-1)
    locator:StringProperty(options={'SKIP_SAVE'})

    def invoke(self,context,event):
        if self.action=='RESTORE':return context.window_manager.invoke_confirm(self,event,title='Add all original template placements and triggers?')
        return self.execute(context)

    def execute(self,context):
        s=context.scene
        try:
            if self.action=='ADD_LINE':add_line(context,self.index)
            elif self.action=='ASSIGN':
                options=mission_line_options(s,parse_tso(source(s)))
                indices={LINE_SCRIPTS[row[4]]:i for i,row,t in reversed(options)}
                copies=pasted_lines(s)
                selected=[o for o in copies if o.select_get()]
                if not selected and len(copies)==1:selected=copies
                if not selected:raise ValueError('Select the pasted lines first')
                if any(o['tso_line'] not in indices for o in selected):
                    raise ValueError('This mission has no matching line script')
                for o in selected:add_line(context,indices[o['tso_line']],copy=o)
                missions.refresh(s,context)
            elif self.action=='RESTORE':restore(s)
            elif self.action=='CHECK':
                notes=mission_report(s,context)
                self.report({'WARNING'} if notes else {'INFO'},' | '.join(notes) or 'Start and end triggers found in the selected group. Gameplay untested.')
            elif self.action=='RESET':
                for o in context.selected_objects:
                    if 'tso_index' not in o or (o.get('tso_linked') and not o.get('tso_line')):continue
                    o.rotation_quaternion=(1,0,0,0)
                    o.rotation_euler=(0,0,0)
                    o.rotation_axis_angle=(0,0,0,1)
                    o.delta_rotation_euler=(0,0,0)
                    o.delta_rotation_quaternion=(1,0,0,0)
            elif self.action=='PREPARE':
                prepare_lines(s,parse_tso(source(s)))
            elif self.action=='SELECT':
                obj=next((o for o in markers(s) if o.get('tso_line') and o['tso_index']==self.index and
                          (o['tso_id']==self.locator if self.locator else not o['tso_added'])),None)
                if not obj or obj.name not in context.view_layer.objects:raise ValueError('Show the TSO collection first')
                for other in context.selected_objects:other.select_set(False)
                obj.hide_set(False)
                obj.select_set(True)
                context.view_layer.objects.active=obj
            elif self.action=='PLACE':
                obj=context.active_object
                p=parse_tso(source(s))
                row,ts=line_source(obj,p)
                if not obj.get('tso_line') or len(ts)!=1:raise ValueError('Select a single linked line')
                place_line(s,obj,row,ts[0])
            else:raise ValueError('Unknown mission action')
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}



class GASSAR_OT_tso_load(bpy.types.Operator,ImportHelper):
    bl_idname='gassar.tso_load'
    bl_label='Choose PC TSO'
    bl_options={'UNDO'}
    filename_ext='.tso'
    filter_glob:StringProperty(default='*.tso',options={'HIDDEN'})
    fresh:BoolProperty(default=False,options={'HIDDEN'})

    def execute(self,context):
        try:
            path=Path(bpy.path.abspath(self.filepath))
            s=context.scene
            if s.get('gassar_reference') and path.stem.lower()!=s['gassar_reference']:
                raise ValueError('Use Open Track to change the collision preview')
            if any(tracks.slot(other)==path.stem.lower() for other in tracks.layouts(s)):
                raise ValueError('This TSO is already open in the project')
            load(s,path,self.fresh)
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class GASSAR_OT_tso_add(bpy.types.Operator):
    bl_idname='gassar.tso_add'
    bl_label='Add at Cursor'
    pot:StringProperty(options={'SKIP_SAVE'})
    bl_options={'UNDO'}

    def execute(self,context):
        scene=context.scene
        if self.pot:
            if scene.get('object_library_version')!=50:library(scene)
            prefix='SDA_Pot_Breakable_'+self.pot+' / MISSION1_AvoidItems'
            scene.gassar_tso_template=next((x.name for x in scene.gassar_tso_templates if x.name.startswith(prefix)),'')
        choice=scene.gassar_tso_templates.get(scene.gassar_tso_template)
        if not choice or not scene.gassar_tso_collection:
            self.report({'ERROR'},'Choose a template and keep the TSO collection')
            return {'CANCELLED'}
        i=choice.index
        rows=parse_tso(source(scene))['items']
        row=unpack(choice.data) if choice.data else rows[i]
        group=choice.group or next(x.name for x in scene.gassar_tso_groups if x.index>=0 and rows[x.index][0]==row[0])
        target=selected_mission(scene)
        if target:
            group=missions.placement_group(scene,target,group)
            if group not in scene.gassar_tso_groups:scene.gassar_tso_groups.add().name=group
        if scene.gassar_use_group:
            group=scene.gassar_add_group
            if group not in scene.gassar_tso_groups:
                self.report({'WARNING'},'Choose a placement group')
                return {'CANCELLED'}
        focus=missions.focused(scene)
        if focus and group not in focus.groups.split():
            self.report({'WARNING'},'Choose a template for this mission or turn off Show Only Selected Mission')
            return {'CANCELLED'}
        obj=marker(scene,i,row,choice.name.split(' / ')[0],group,True)
        if choice.data:obj['library_row']=choice.data
        if scene.get('tso_show_models',True):display_models([obj],rows,True)
        if scene.gassar_tso_cursor_rotation:obj.matrix_world=scene.cursor.matrix
        else:
            obj.location=scene.cursor.location
            obj.rotation_quaternion=(1,0,0,0)
        for other in context.selected_objects:other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active=obj
        return {'FINISHED'}


class GASSAR_OT_tso_save(bpy.types.Operator,ExportHelper):
    bl_idname='gassar.tso_save'
    bl_label='Export TSO (placements only)'
    filename_ext='.tso'
    filter_glob:StringProperty(default='*.tso',options={'HIDDEN'})

    def execute(self,context):
        try:
            scene=context.scene
            pending=[]
            data=encode(scene,pending)
            path=Path(bpy.path.abspath(self.filepath))
            if path.suffix.lower()!='.tso':raise ValueError('Choose a .tso filename')
            with path.open('xb') as f:f.write(data)
            # Commit IDs only after validation and exclusive file creation.
            for obj,key in pending:
                obj['tso_id']=f'{key:08X}'
                obj['tso_added']=True
            scene.gassar_tso_owners.clear()
            for obj in markers(scene):remember(scene,obj)
        except FileExistsError:
            self.report({'ERROR'},'Choose a new file. Existing TSO files are protected.')
            return {'CANCELLED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        ignored=sum(scaled(o) for o in markers(scene))
        if ignored:self.report({'WARNING'},f'Saved {path.name}. TSO uses game size. Ignored scale on {ignored} markers.')
        else:self.report({'INFO'},f'Saved {len(markers(scene))} placements to {path.name}, {len(pending)} new IDs')
        return {'FINISHED'}


class GASSAR_OT_tso_clear(bpy.types.Operator):
    bl_idname='gassar.tso_clear'
    bl_label='Clear TSO markers and unsaved TSO edits'
    bl_options={'UNDO'}

    def invoke(self,context,event):return context.window_manager.invoke_confirm(self,event)

    def execute(self,context):
        s=context.scene
        col=s.gassar_tso_collection
        objects=markers(s)
        if any(len(obj.users_scene)>1 or len(obj.users_collection)!=1 for obj in objects):
            self.report({'ERROR'},'Unlink shared TSO markers from other scenes or collections first')
            return {'CANCELLED'}
        s.gassar_tso_owners.clear()
        for obj in objects:bpy.data.objects.remove(obj,do_unlink=True)
        s.gassar_tso_collection=None
        if col and not col.objects and not col.children and col.users==1:bpy.data.collections.remove(col)
        s.gassar_tso_groups.clear()
        s.pop('object_library_version',None)
        s.gassar_use_group=False
        s.gassar_tso_templates.clear()
        s.gassar_tso_template=''
        for key in ('tso_source','tso_filename','tso_fresh','tso_show_models'):
            if key in s:del s[key]
        return {'FINISHED'}


class GASSAR_PT_tso(bpy.types.Panel):
    bl_label='Track Objects & Missions'
    bl_idname='GASSAR_PT_tso'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='TSO'

    def draw(self,context):
        s=context.scene
        ui=self.layout
        if context.mode!='OBJECT':
            ui.label(text='Switch to Object Mode')
            return
        tracks.draw(ui,s)
        if 'tso_source' not in s:
            ui.operator('gassar.tso_load',text='Import TSO').fresh=False
            ui.operator('gassar.tso_load',text='New TSO (Empty from Template)').fresh=True
            ui.label(text='Import keeps original missions.')
            return
        ui.label(text=('Template: ' if s['tso_fresh'] else 'Source: ')+s['tso_filename'])
        ui.label(text=f'{len(markers(s))} placements')
        visibility_control(ui,context)
        missions.draw(ui,s)
        focus=missions.focused(s)
        allowed={o for group in missions.members(s,focus).values() for o in group} if focus else None
        root=ui
        ui=section(root,'objects','Objects',False)
        if ui:
            showing=s.get('tso_show_models',True)
            ui.operator('gassar.tso_models',text='Markers Only' if showing else 'Show Models').show=not showing
            if s.get('object_library_version')!=50:
                ui.operator('gassar.object_library',icon='IMPORT')
            ui.prop_search(s,'gassar_tso_template',s,'gassar_tso_templates',text='Object')
            choice=s.gassar_tso_templates.get(s.gassar_tso_template)
            if choice:
                row=unpack(choice.data) if choice.data else parse_tso(source(s))['items'][choice.index]
                names=NAMES|model_names()
                ui.label(text='Model: '+names.get(row[3],f'0x{row[3]:08X}'))
                ui.label(text='Script: '+names.get(row[4],f'0x{row[4]:08X}'))
            if choice and choice.data:ui.label(text='Other track template. Check assets.',icon='INFO')
            ui.prop(s,'gassar_use_group',text='Override Placement Group')
            if s.gassar_use_group:ui.prop_search(s,'gassar_add_group',s,'gassar_tso_groups',text='Group')
            ui.prop(s,'gassar_tso_cursor_rotation')
            ui.operator('gassar.tso_add').pot=''
            target=selected_mission(s)
            if target and missions.active_rule(s,target)==15:
                pots=ui.row(align=True)
                for color in ('Blue','Red'):
                    pots.operator('gassar.tso_add',text='Add '+color+' Pot').pot=color.upper()
            ui.label(text='Shift+D / Alt+D: new IDs on export')
            obj=context.active_object
            if obj and 'tso_index' in obj and (allowed is None or obj in allowed):
                box=ui.box()
                box.label(text=obj.name+' / '+obj['tso_id'])
                if obj.get('tso_standin'):box.label(text='Preview stand-in: '+obj['tso_standin'])
                if obj.get('tso_linked') and not obj.get('tso_line'):box.label(text='Linked trigger - locked')
                else:
                    if obj.get('tso_line'):
                        box.label(text=obj['tso_line']+' line and trigger')
                        box.prop(obj,'gassar_line_width')
                        box.prop(obj,'gassar_line_depth')
                        from . import measure
                        measure.line_panel(box,context,obj)
                        box.operator('gassar.tso_mission',text='Place Trigger at Cursor').action='PLACE'
                    else:box.prop_search(obj,'gassar_tso_group',s,'gassar_tso_groups',text='Group')
                    box.prop(obj,'location')
                    prop={'QUATERNION':'gassar_tso_angles','AXIS_ANGLE':'rotation_axis_angle'}.get(obj.rotation_mode,'rotation_euler')
                    box.prop(obj,prop,text='Rotation')
                    box.operator('gassar.tso_mission',text='Reset Rotation').action='RESET'
                if scaled(obj):box.label(text='Scale is preview only',icon='INFO')
                if scaled(obj):box.operator('gassar.tso_reset_scale')
            ui.label(text='Mission groups may be hidden in races.')
            ui.label(text='Requires matching game assets.')
        mission=section(root,'triggers','Triggers')
        if mission:
            self.draw_triggers(mission,s,allowed)
        export=section(root,'tso_export','Export',False)
        if export and tracks.project(s).gassar_missions:
            export.operator('gassar.mission_bundle',icon='EXPORT').filepath='//Missions.zip'
            export.label(text='Main, active and edited TSOs included.')
        advanced=section(root,'tso_advanced','Individual Files & Advanced')
        if advanced:
            if tracks.project(s).gassar_missions:missions.draw_exports(advanced,s)
            advanced.operator('gassar.tso_save').filepath='//'+s['tso_filename']
            advanced.operator('gassar.tso_clear',text='Clear TSO')

    def draw_triggers(self,mission,s,allowed):
        if tracks.project(s).gassar_missions.get(s.gassar_mission) and not selected_mission(s):
            mission.label(text='Load the selected track to edit lines.')
            return
        lines=[o for o in markers(s) if o.get('tso_line') and (allowed is None or o in allowed)]
        current=selected_mission(s)
        templates=mission_line_options(s,parse_tso(source(s)))
        if current:mission.label(text=f'Target: Mission {current.number:02d}')
        if current and (current.preset or current.number)==13:
            mission.label(text='Experimental: keep a Test D backup',icon='ERROR')
        copies=pasted_lines(s)
        if copies:
            mission.label(text=f'{len(copies)} pasted lines need new IDs',icon='INFO')
            if templates:mission.operator('gassar.tso_mission',text='Assign Pasted Lines to Mission').action='ASSIGN'
        if templates:
            mission.label(text='Add at road cursor')
            for i,row,t in templates:
                suffix='' if i<0 else f' #{i}'
                button=mission.operator('gassar.tso_mission',text=f'Add {LINE_SCRIPTS[row[4]]}'+suffix,icon='ADD')
                button.action='ADD_LINE'
                button.index=i
        elif current and 'GrandPrix' in missions.catalog(missions.snapshot(s,current))[0][current.preset or current.number][3]:
            mission.label(text='Grand Prix uses the track finish')
            if s.get('gassar_scratch'):
                mission.label(text='Shared across races on this track')
                mission.label(text='Set the start in Gassar Map > Starting Grid.')
        else:mission.label(text='No compatible line templates')
        if s['tso_fresh'] and not lines and not focus:
            mission.operator('gassar.tso_mission',text='Restore Template Missions').action='RESTORE'
        elif not lines and not focus and any(o.get('tso_linked') and not o.get('tso_line') and
                model_key(o,parse_tso(source(s))['items']) in (name_hash('MISSION_StartFlag'),name_hash('MISSION_EndFlag'))
                for o in markers(s)):
            mission.operator('gassar.tso_mission',text='Find Mission Lines').action='PREPARE'
        if lines:mission.label(text='Select existing line')
        for o in sorted(lines,key=lambda o:o['tso_index']):
            label=o['tso_line']+' '+o.gassar_tso_group+' '+o['tso_id']
            button=mission.operator('gassar.tso_mission',text=label)
            button.action='SELECT'
            button.index=o['tso_index']
            button.locator=o['tso_id']
        if current and missions.line_group(s,current):
            mission.operator('gassar.tso_mission',text=f'Check Mission {current.number:02d} Lines').action='CHECK'


classes=(GASSAR_OT_toggle_tso,GASSAR_OT_object_library,GASSAR_PG_tso_choice,GASSAR_PG_tso_owner,GASSAR_OT_tso_models,GASSAR_OT_tso_load,GASSAR_OT_tso_add,GASSAR_OT_tso_save,GASSAR_OT_tso_clear,GASSAR_OT_tso_reset_scale,GASSAR_OT_tso_mission,GASSAR_PT_tso)


def register():
    for cls in classes:bpy.utils.register_class(cls)
    bpy.types.Scene.gassar_tso_collection=bpy.props.PointerProperty(type=bpy.types.Collection)
    bpy.types.Scene.gassar_tso_groups=CollectionProperty(type=GASSAR_PG_tso_choice)
    bpy.types.Scene.gassar_tso_owners=CollectionProperty(type=GASSAR_PG_tso_owner)
    bpy.types.Scene.gassar_tso_templates=CollectionProperty(type=GASSAR_PG_tso_choice)
    bpy.types.Scene.gassar_tso_template=StringProperty()
    bpy.types.Object.gassar_line_width=bpy.props.FloatProperty(name='Trigger Width Factor',default=1,min=.1,max=10)
    bpy.types.Object.gassar_line_depth=bpy.props.FloatProperty(name='Extend Below Road',default=0,min=0,max=50)
    bpy.types.Scene.gassar_use_group=BoolProperty()
    bpy.types.Scene.gassar_add_group=StringProperty()
    bpy.types.Scene.gassar_tso_cursor_rotation=BoolProperty(name='Use Cursor Rotation',default=False)
    bpy.types.Object.gassar_tso_group=StringProperty()
    bpy.types.Object.gassar_tso_angles=bpy.props.FloatVectorProperty(
        name='Rotation',size=3,subtype='EULER',unit='ROTATION',get=get_angles,set=set_angles)


def unregister():
    del bpy.types.Scene.gassar_tso_cursor_rotation
    del bpy.types.Object.gassar_tso_angles
    del bpy.types.Scene.gassar_tso_owners
    del bpy.types.Object.gassar_tso_group
    del bpy.types.Object.gassar_line_width
    del bpy.types.Object.gassar_line_depth
    del bpy.types.Scene.gassar_use_group
    del bpy.types.Scene.gassar_add_group
    del bpy.types.Scene.gassar_tso_template
    del bpy.types.Scene.gassar_tso_groups
    del bpy.types.Scene.gassar_tso_templates
    del bpy.types.Scene.gassar_tso_collection
    for cls in reversed(classes):bpy.utils.unregister_class(cls)


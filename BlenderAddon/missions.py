"""PC MissionParams SSRT reader, rule presets and timer export."""
import base64
from functools import lru_cache
from pathlib import Path
import re
import struct
import bpy
from . import grandprix,tracks
from .tracks import project
from .sections import section
from bpy.props import IntProperty, StringProperty, CollectionProperty
from bpy_extras.io_utils import ImportHelper, ExportHelper
from .NativeCourse import name_hash

TIME=name_hash('TimeLimit')
INT=name_hash('int')
STRING=0xb7459825
GROUPS=(0x0722c6c7,0x3a8b0495,0x411788b8,0x05ec9e85,0xb5b850ad,0xef512daa)
DEFAULT=Path('C:/Program Files (x86)/Steam/steamapps/common/Sonic and SEGA All Stars Racing/Resource/MissionParams.dat')


# The MISSION_nn key selects the in-race speech bubble. Copy it with the rules.
HUD_OBJECTIVE=0xd9a2ea9b
IDENTITY={0x1d7fbe5d,0x86d9c325,0xe7e79220,0xa51691c8,0xd82ef44c}


def parse(data,catalog=None):
    def u(pos):
        if pos+4>len(data):raise ValueError('Truncated MissionParams.dat')
        return struct.unpack_from('<I',data,pos)[0]
    def text(pos,limit=256):
        end=data.find(b'\0',pos,pos+limit)
        if end<0:raise ValueError('Invalid mission string')
        return data[pos:end].decode('ascii')
    def offsets(pos):
        count=u(pos)
        if count>4096:raise ValueError('Unsupported PC table')
        return [u(pos+4+4*i) for i in range(count)]
    if data[:4]!=b'SSRT':raise ValueError('Expected PC MissionParams.dat')
    sheets=[s for s in offsets(4) if text(s+4,64)=='MissionParams']
    if len(sheets)!=1:raise ValueError('Missing or duplicate MissionParams sheet')
    result={}
    for row in offsets(sheets[0]+68):
        name=text(row+8,64)
        if not re.fullmatch('Mission_[0-9]{2}',name):continue
        number=int(name[-2:])
        if not 1<=number<=64:continue
        if number in result or u(row)>512:raise ValueError('Invalid mission row')
        fields={}
        for i in range(u(row)):
            at=row+72+i*12
            key=u(at)
            if key in fields:raise ValueError('Duplicate mission field')
            fields[key]=(u(at+4),u(at+8),at+8)
        def string(key):
            kind,v,_=fields.get(key,(STRING,0,0))
            if kind!=STRING:raise ValueError('Unexpected mission field type')
            return text(v) if v else ''
        kind,seconds,pos=fields.get(TIME,(0,0,0))
        if kind!=INT or seconds>2147483647 or fields.get(0xe7e79220,())[1:2]!=(number,):
            raise ValueError('Unexpected timer or mission number in '+name)
        groups=[string(k) for k in GROUPS if string(k) not in ('','NONE','DEFAULT_GROUPS')]
        title=re.sub(r'^Mission_\d+_','',string(0x37d3b29d))
        if catalog is not None:
            catalog[number]=(fields,string(0x7ff14281).split(),string(GROUPS[0]))
        result[number]=(pos,seconds,string(0xa51691c8),title,groups)
    if len(result)!=64 or len({v[0] for v in result.values()})!=64:
        raise ValueError('Expected 64 distinct PC missions')
    return result


PLAYER=0x4830a586
OPPONENTS=0x4703a099
CAST=dict(zip(
    'aiai alexkidd samba amy bdjoe beat bigthecat billyhatcher bonanzabrothers chuchurocket eggman houseofthedead jackybryant knuckles opaopa ryobike shadow soniccar tails ulala'.split(),
    ['AiAi','Alex Kidd','Amigo','Amy','B.D. Joe','Beat','Big the Cat','Billy Hatcher',
     'Bonanza Bros.','ChuChus','Dr. Eggman','Zobio and Zobiko','Jacky and Akira',
     'Knuckles','Opa-Opa','Ryo Hazuki','Shadow','Sonic','Tails','Ulala']))
RACERS=[(key,label,key) for key,label in CAST.items()]


@lru_cache(maxsize=256)
def roster(snapshot,n):
    fields=catalog(snapshot)[1][n][0]
    raw=base64.b64decode(snapshot)
    def value(key):
        kind,pos,_=fields[key]
        if kind!=STRING:raise ValueError('Unexpected racer field')
        return raw[pos:raw.index(b'\0',pos)].decode('ascii')
    opponents=value(OPPONENTS)
    return value(PLAYER),([] if opponents=='ALL_RACERS' else opponents.split())


def write_racers(scene,r,raw,fields):
    player,opponents=roster(snapshot(scene,r),r.preset or r.number)
    selected=[getattr(r,f'cpu_{i}') for i in range(len(opponents))]
    if len(set([r.driver]+selected))!=1+len(selected):
        raise ValueError(f'Mission {r.number:02d}: choose distinct racers')
    for key,old,new in [(PLAYER,player,r.driver),(OPPONENTS,' '.join(opponents),' '.join(selected))]:
        if new==old:continue
        text=new.encode('ascii')+b'\0'
        pos=raw.find(b'\0'+text)+1
        if not pos:
            if not raw.endswith(grandprix.END):raise ValueError('Unsupported SSRT footer')
            del raw[-4:]
            raw.extend(bytes(-len(raw)%4))
            pos=len(raw)
            raw.extend(text+grandprix.END)
        struct.pack_into('<I',raw,fields[key][2],pos)


class GASSAR_PG_mission(bpy.types.PropertyGroup):
    number:IntProperty()
    track:StringProperty()
    groups:StringProperty()
    original:IntProperty()
    seconds:IntProperty(name='Time limit (seconds)',min=0,soft_max=600)
    preset:IntProperty()
    stock_preset:bpy.props.BoolProperty()
    separate_group:StringProperty()
    edit_cast:bpy.props.BoolProperty()
    driver:bpy.props.EnumProperty(items=RACERS)
    for i in range(7):
        __annotations__[f'cpu_{i}']=bpy.props.EnumProperty(items=RACERS)
    edit_items:bpy.props.BoolProperty()
    item_scripts:StringProperty(name='Scripts',maxlen=255)
    item_scores:StringProperty(name='Scores',maxlen=255)


ITEM_SCRIPTS=0x7ff14281
ITEM_SCORES=0xb8cbd86f


def item_values(scene,r):
    fields=catalog(snapshot(scene,r))[1][r.preset or r.number][0]
    raw=base64.b64decode(snapshot(scene,r))
    def string(key):
        kind,pos,_=fields[key]
        if kind!=STRING:raise ValueError('Expected mission string')
        return raw[pos:raw.index(b'\0',pos)].decode('ascii') if pos else ''
    return string(ITEM_SCRIPTS),string(ITEM_SCORES)


def write_items(scene,r,raw,fields):
    original=item_values(scene,r)
    for k,value,old in zip((ITEM_SCRIPTS,ITEM_SCORES),(r.item_scripts,r.item_scores),original):
        if value==old:continue
        value=' '.join(value.split())
        if not re.fullmatch(r'[A-Za-z0-9_ -]{1,254}',value):
            raise ValueError(f'Mission {r.number}: check object names and values')
        if k==ITEM_SCORES and value!='NONE':
            tokens=value.split()
            if len(tokens)%2 or any(not re.fullmatch(r'-?[0-9]+',v) or not -2147483648<=int(v)<=2147483647 for v in tokens[1::2]):
                raise ValueError('Scores need name and integer pairs')
        if not raw.endswith(grandprix.END):raise ValueError('Unsupported SSRT footer')
        del raw[-4:]
        raw.extend(bytes(-len(raw)%4))
        struct.pack_into('<I',raw,fields[k][2],len(raw))
        raw.extend(value.encode('ascii')+b'\0'+grandprix.END)



@lru_cache(maxsize=3)
def catalog(encoded):
    data=base64.b64decode(encoded,validate=True)
    details={}
    return parse(data,details),details


STOCK_BYTES=Path(__file__).with_name('OriginalMissions.dat').read_bytes()
STOCK=base64.b64encode(STOCK_BYTES).decode()


def snapshot(scene,r):
    # Older projects may have intentionally used a modified donor.
    return STOCK if r.preset and r.stock_preset else project(scene)['mission_params_data']


def rebase_string(raw,pos):
    if not pos:return 0
    data=STOCK_BYTES[pos:STOCK_BYTES.index(b'\0',pos)+1]
    if raw[pos:pos+len(data)]==data:return pos
    found=raw.find(b'\0'+data)+1
    if found:return found
    if not raw.endswith(grandprix.END):raise ValueError('Unsupported mission string table')
    del raw[-4:]
    raw.extend(bytes(-len(raw)%4))
    pos=len(raw)
    raw.extend(data+grandprix.END)
    return pos


def title(text):
    return re.sub(r'(?<=[a-z])(?=[A-Z])',' ',text.replace('_',' '))


def group_names(s,r):
    return catalog(snapshot(s,r))[0][r.preset or r.number][4]


def placement_group(s,r,group):
    # The model picker uses the original template's group, including after DAT reload.
    names=group_names(s,r)
    routes=dict(zip(names,r.groups.split()))
    if group in routes:return routes[group]
    original=catalog(STOCK)[0].get(active_rule(s,r))
    if original and len(original[4])==len(names):
        for old,new in zip(original[4],r.groups.split()):
            if old==group and old.startswith('MISSION1_') and new.startswith('MISSION1_'):return new
    return group


def isolated_groups(s,r,key,groups):
    from . import tso
    layout=next((v for v in tracks.layouts(s) if tracks.slot(v)==key),None)
    if not layout:raise ValueError('Open the destination map before assigning the mission')
    busy={g for other in project(s).gassar_missions if other.track==key and other.number!=r.number
          for g in other.groups.split()}
    used={name_hash(o.gassar_tso_group) for o in tso.markers(layout)}
    raw=base64.b64decode(project(s)['mission_params_data'])
    options=['Boost','OrderedGates','AT_Gates','BA_Health','BA_Gadgets','Drift','HitItems',
             'AvoidItems','Gates','TG_Gates','Checkpoints2','Checkpoints','CollectItems']
    free=[g for suffix in options for g in ['MISSION1_'+suffix]
          if g not in busy and g not in groups and name_hash(g) not in used
          and b'\0'+g.encode()+b'\0' in raw]
    result=[]
    for group in groups:
        if group.startswith('MISSION1_') and (group in busy or name_hash(group) in used):
            if not free:raise ValueError('No unused mission group available on '+key)
            group=free.pop(0)
        result.append(group)
    return result


def map_groups(s,r,key,repair=False):
    base=group_names(s,r)
    previous='groups_'+r.track
    saved=r.get('groups_'+key)
    original=catalog(project(s)['mission_params_data'])[0][r.number][2]
    if saved and not repair:
        result=saved.split()
        busy={g for other in project(s).gassar_missions if other.track==key and other.number!=r.number
              for g in other.groups.split()}
        if key!=original and any(g.startswith('MISSION1_') and g in busy for g in result):
            raise ValueError('A saved group is now shared. Move the other mission first.')
    elif key==original and not repair:result=base
    else:result=isolated_groups(s,r,key,base)
    if not repair:r[previous]=r.groups
    r.groups=' '.join(result)
    r.separate_group=''
    if result!=base or repair:r['groups_'+key]=r.groups


def line_group(s,r):
    if not r:return ''
    _,details=catalog(snapshot(s,r))
    fields,scripts,group=details[r.preset or r.number]
    if r.edit_items:scripts=r.item_scripts.split()
    if 'MISSION_Start_Line' not in scripts or 'MISSION_End_Line' not in scripts:return ''
    return dict(zip(group_names(s,r),r.groups.split())).get(group,r.separate_group or group)


def apply_rules(s,r,number):
    records,details=catalog(STOCK if number else project(s)['mission_params_data'])
    donor=number or r.number
    fields,scripts,group=details[donor]
    groups=records[donor][4].copy()
    separate=''
    moved=r.track!=catalog(project(s)['mission_params_data'])[0][r.number][2]
    if moved:
        groups=isolated_groups(s,r,r.track,groups)
    elif number and number!=r.number and s.gassar_private_lines and 'MISSION_Start_Line' in scripts:
        used={g for other in project(s).gassar_missions if other.track==r.track and other.number!=r.number
              for g in other.groups.split()}
        if group in used:
            from . import tso
            taken={name_hash(g) for g in used|set(groups)}
            if 'tso_source' in s and r.track==Path(s['tso_filename']).stem.lower():
                taken.update(row[0] for row in tso.parse_tso(tso.source(s))['items'])
                taken.update(name_hash(o.gassar_tso_group) for o in tso.markers(s))
            raw=base64.b64decode(project(s)['mission_params_data'])
            separate=next((g for g in ('MISSION1_Drift','MISSION1_Boost','MISSION1_OrderedGates','MISSION1_AT_Gates',
                                         'MISSION1_BA_Health','MISSION1_BA_Gadgets')
                           if name_hash(g) not in taken and g.encode()+b'\0' in raw),'')
            if not separate:raise ValueError('No free line group found. Disable Separate Lines to share.')
            groups[groups.index(group)]=separate
    for key in list(r.keys()):
        if key.startswith('groups_'):del r[key]
    r.edit_cast=False
    r.edit_items=False
    r.preset=number
    r.stock_preset=bool(number)
    r.separate_group=separate
    r.groups=' '.join(groups)
    r.original=r.seconds=records[donor][1]
    selection_changed(s,bpy.context)


def load(scene,path):
    raw=path.read_bytes()
    records=parse(raw)
    grandprix.reset(project(scene))
    project(scene)['mission_params_data']=base64.b64encode(raw).decode()
    rows=project(scene).gassar_missions
    rows.clear()
    slot=Path(scene.get('tso_filename','')).stem.lower()
    for n,(pos,seconds,track,title,groups) in sorted(records.items()):
        r=rows.add()
        r.number=n
        r.name=f'{n:02d} {title} ({track})'
        r.track=track
        r.groups=' '.join(groups)
        r.seconds=r.original=seconds
    for other in set(tracks.layouts(scene)+[scene,project(scene)]):
        other.gassar_mission=next((r.name for r in rows if r.track==tracks.slot(other)),rows[0].name)


def encode(scene):
    raw=bytearray(base64.b64decode(project(scene)['mission_params_data'],validate=True))
    records,details=catalog(project(scene)['mission_params_data'])
    if {r.number for r in project(scene).gassar_missions}!=set(records):raise ValueError('Reload MissionParams.dat')
    for r in project(scene).gassar_missions:
        pos=records[r.number][0]
        source_records,source_details=catalog(snapshot(scene,r))
        seconds=source_records[r.preset or r.number][1]
        if r.preset:
            target=details[r.number][0]
            donor=source_details[r.preset][0]
            if target.keys()!=donor.keys():raise ValueError('Incompatible mission fields')
            for key,(kind,value,_) in donor.items():
                if key in IDENTITY:continue
                if target[key][0]!=kind:raise ValueError('Incompatible mission field type')
                if r.stock_preset and kind==STRING:value=rebase_string(raw,value)
                if key==GROUPS[0] and r.separate_group:
                    value=raw.index(r.separate_group.encode()+b'\0')
                struct.pack_into('<I',raw,target[key][2],value)
        base=source_records[r.preset or r.number][4]
        if r.groups.split()!=base:
            if len(base)!=len(r.groups.split()):raise ValueError('Inconsistent mission groups')
            routes=dict(zip(base,r.groups.split()))
            source=base64.b64decode(snapshot(scene,r))
            for key in GROUPS:
                kind,at,_=source_details[r.preset or r.number][0][key]
                if not at:continue
                name=source[at:source.index(b'\0',at)].decode('ascii')
                if name in routes and routes[name]!=name:
                    if kind!=STRING or not name.startswith('MISSION1_'):raise ValueError('Invalid mission group')
                    value=raw.index(b'\0'+routes[name].encode()+b'\0')+1
                    struct.pack_into('<I',raw,details[r.number][0][key][2],value)
        if r.track!=records[r.number][2]:
            if r.track not in tracks.slots():raise ValueError('Unknown mission track')
            kind,_,where=details[r.number][0][0xa51691c8]
            if kind!=STRING:raise ValueError('Unexpected track field')
            value=raw.find(b'\0'+r.track.encode('ascii')+b'\0')+1
            if not value:
                donor=next(n for n,entry in catalog(STOCK)[0].items() if entry[2]==r.track)
                value=rebase_string(raw,catalog(STOCK)[1][donor][0][0xa51691c8][1])
            struct.pack_into('<I',raw,where,value)
        if r.edit_cast:write_racers(scene,r,raw,details[r.number][0])
        if r.edit_items:write_items(scene,r,raw,details[r.number][0])
        if seconds!=r.seconds:
            if not seconds or not r.seconds:raise ValueError('Keep untimed missions unchanged and use positive timer values')
            struct.pack_into('<I',raw,pos,r.seconds)
    grandprix.encode(project(scene),raw)
    parse(raw)
    return bytes(raw)


def members(scene,r):
    from . import tso
    groups={name_hash(g):g for g in r.groups.split()}
    result={g:[] for g in groups.values()}
    rows=tso.parse_tso(tso.source(scene))['items']
    for obj in tso.markers(scene):
        group=scene.gassar_tso_groups.get(obj.gassar_tso_group)
        if group is None:continue
        key=rows[group.index][0] if group.index>=0 else name_hash(group.name)
        if key in groups:result[groups[key]].append(obj)
    return result


def focused(scene):
    if scene.gassar_only_mission and 'tso_source' in scene:
        r=project(scene).gassar_missions.get(scene.gassar_mission)
        if r and r.track==Path(scene.get('tso_filename','')).stem.lower():return r
    return None


RULE_TYPES = [(1,'Rival Race - Amy'),(14,'Rival Race - Tails'),
        (30,'Rival Race - B.D. Joe'),(47,'Rival Race - Shadow'),(59,'Rival Race - Amigo'),(9,'Time Gates'),
        (42,'Score Gates'),(13,'Collect'),(2,'Drift'),(7,'Boost'),(15,'Avoid'),(6,'Hit'),
        (12,'Revenge'),(3,'Knockout'),(5,'Race'),(25,'Battle Race'),(8,'Grand Prix'),(64,'Finale')]
RULE_KEYS = {label.replace(' ',''):n for n,label in RULE_TYPES}


def active_rule(scene,r):
    records,details=catalog(snapshot(scene,r))
    source=r.preset or r.number
    kind=records[source][3].split('_')[0].replace(' ','').removesuffix('Contest')
    if kind=='RivalRace':
        # Read the opponent even when a conversion has been exported and reloaded.
        offset=details[source][0][0x4830a586][1]
        data=base64.b64decode(snapshot(scene,r))
        rival=data[offset:data.index(b'\0',offset)]
        return {b'amy':1,b'tails':14,b'bdjoe':30,b'shadow':47,b'samba':59}.get(rival,1)
    return RULE_KEYS.get(kind,source if source in RULE_KEYS.values() else 1)


def get_rule(scene):
    r=project(scene).gassar_missions.get(scene.gassar_mission)
    if not r or 'mission_params_data' not in project(scene):return 1
    return scene.get('gassar_pending_rule') or active_rule(scene,r)


def set_rule(scene,value):
    scene['gassar_pending_rule']=value


def selection_changed(scene,context):
    if 'gassar_pending_rule' in scene:del scene['gassar_pending_rule']
    refresh(scene,context)


def track_missions(scene):
    r=project(scene).gassar_missions.get(scene.gassar_mission)
    return [other for other in project(scene).gassar_missions if other.track==r.track] if r else []


def refresh(scene,context):
    from . import tso
    if 'tso_source' not in scene:return
    r=focused(scene)
    keep={o for group in members(scene,r).values() for o in group} if r else None
    # Only restore hides made by this filter. Leave manual hides alone.
    for layer in scene.view_layers:
        hidden=tso.layer_hidden(scene,layer)
        tag='gassar_focus_%08x'%name_hash(layer.name)
        for obj in tso.markers(scene):
            if obj.name not in layer.objects:continue
            if hidden or (keep is not None and obj not in keep):
                if layer.objects.active==obj:layer.objects.active=None
                if not obj.hide_get(view_layer=layer):
                    obj[tag]=True
                    obj.hide_set(True,view_layer=layer)
            elif obj.get(tag):
                obj.hide_set(False,view_layer=layer)
                del obj[tag]


class GASSAR_OT_mission_load(bpy.types.Operator,ImportHelper):
    bl_idname='gassar.mission_load'
    bl_label='Load MissionParams.dat'
    bl_options={'UNDO'}
    filename_ext='.dat'
    filter_glob:StringProperty(default='*.dat',options={'HIDDEN'})

    def execute(self,context):
        try:load(context.scene,Path(bpy.path.abspath(self.filepath)))
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}


class GASSAR_OT_mission_export(bpy.types.Operator,ExportHelper):
    bl_idname='gassar.mission_export'
    bl_label='Export MissionParams.dat'
    filename_ext='.dat'
    filter_glob:StringProperty(default='*.dat',options={'HIDDEN'})

    def execute(self,context):
        try:
            path=Path(bpy.path.abspath(self.filepath))
            if path.suffix.lower()!='.dat':raise ValueError('Choose a .dat file')
            data=encode(context.scene)
            with path.open('xb') as f:f.write(data)
        except FileExistsError:
            self.report({'ERROR'},'Use an empty folder. Existing files are protected.')
            return {'CANCELLED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        self.report({'INFO'},'Saved '+path.name)
        return {'FINISHED'}


def select_mission(scene,number):
    row=next((r for r in project(scene).gassar_missions if r.number==number),None)
    if row is None:return {'CANCELLED'}
    scene.gassar_mission=row.name
    return {'FINISHED'}


class GASSAR_OT_mission_select(bpy.types.Operator):
    bl_idname='gassar.mission_select'
    bl_label='Switch Mission'
    bl_description='Switch missions and keep the edits made to each mission'
    bl_options={'UNDO'}
    number:IntProperty(options={'SKIP_SAVE'})

    def execute(self,context):
        return select_mission(context.scene,self.number)


class GASSAR_OT_mission_pick(bpy.types.Operator):
    bl_idname='gassar.mission_pick'
    bl_label='Select Mission'
    bl_options={'UNDO'}
    number:IntProperty(options={'SKIP_SAVE'})
    action:StringProperty(default='PICK',options={'SKIP_SAVE'})

    def invoke(self,context,event):
        s=context.scene
        r=project(s).gassar_missions.get(s.gassar_mission)
        if r and self.action in ('RULES','ORIGINAL'):
            if self.action=='RULES' and int(s.gassar_rule_type)==active_rule(s,r):
                return self.execute(context)
            return context.window_manager.invoke_confirm(self,event,
                title='Replace mission rules?',message='This replaces characters, timer and object rules. Placements stay in the scene.')
        return self.execute(context)

    def execute(self,context):
        s=context.scene
        if self.action=='PICK':
            return select_mission(s,self.number)
        r=project(s).gassar_missions.get(s.gassar_mission)
        if not r:return {'CANCELLED'}
        if self.action in ('RULES','ORIGINAL'):
            if self.action=='RULES' and int(s.gassar_rule_type)==active_rule(s,r):
                self.report({'INFO'},'Already active. Kept custom settings.')
                return {'FINISHED'}
            try:apply_rules(s,r,int(s.gassar_rule_type) if self.action=='RULES' else 0)
            except ValueError as exc:
                self.report({'ERROR'},str(exc))
                return {'CANCELLED'}
            return {'FINISHED'}
        if self.action=='CAST':
            if not r.edit_cast:
                driver,cpu=roster(snapshot(s,r),r.preset or r.number)
                if len(cpu)>7 or any(c not in CAST for c in [driver]+cpu):
                    self.report({'ERROR'},'Unsupported custom roster')
                    return {'CANCELLED'}
                r.driver=driver
                for i,c in enumerate(cpu):setattr(r,f'cpu_{i}',c)
            r.edit_cast=True
            return {'FINISHED'}
        if self.action=='RESET_CAST':
            r.edit_cast=False
            return {'FINISHED'}
        if self.action=='ITEMS':
            if not r.edit_items:r.item_scripts,r.item_scores=item_values(s,r)
            r.edit_items=not r.edit_items
            return {'FINISHED'}
        if self.action=='RESET':
            r.seconds=r.original
            return {'FINISHED'}
        objs=[o for group in members(s,r).values() for o in group if o.visible_get()]
        if not objs:
            self.report({'WARNING'},'No visible markers match this mission')
            return {'CANCELLED'}
        for o in context.selected_objects:o.select_set(False)
        for o in objs:o.select_set(True)
        context.view_layer.objects.active=objs[0]
        self.report({'INFO'},f'Selected {len(objs)} markers')
        return {'FINISHED'}


def draw(ui,s):
    rows=project(s).gassar_missions
    if not rows:
        ui.operator('gassar.mission_load').filepath=str(DEFAULT)
        return
    r=rows.get(s.gassar_mission)
    slot=Path(s.get('tso_filename','')).stem.lower()
    matches=track_missions(s)
    box=section(ui,'mission','Mission Settings',False)
    if box:
        box.prop_search(s,'gassar_mission',project(s),'gassar_missions',text='All 64')
        if matches:box.label(text='Missions on '+matches[0].track)
        if matches:
            row=box.row(align=True)
            for match in matches:
                row.operator('gassar.mission_select',text=f'{match.number:02d}',depress=match.name==s.gassar_mission).number=match.number
        if matches and matches[0].track==slot:
            box.prop(s,'gassar_only_mission',text='Show Only Selected Mission')
    if not r:return
    records,_=catalog(snapshot(s,r))
    if box:
        box.label(text=f'{r.number:02d} - '+title(records[r.preset or r.number][3]))
        tracks.assignment(box,s,r)
        box.prop(s,'gassar_rule_type',text='Mission Type')
        box.prop(s,'gassar_private_lines',text='Separate Lines if Shared')
        action=box.row()
        action.enabled=int(s.gassar_rule_type)!=active_rule(s,r)
        action.operator('gassar.mission_pick',text='Apply Mission Type').action='RULES'
        if r.preset:
            box.label(text=f'Experimental rules from {r.preset:02d}',icon='INFO')
            box.label(text='HUD objective follows the preset.')
            if r.separate_group:box.label(text='Lines: '+r.separate_group)
            box.operator('gassar.mission_pick',text='Restore Loaded Rules').action='ORIGINAL'
        if r.original:
            box.prop(r,'seconds')
            box.operator('gassar.mission_pick',text=f'Reset to {r.original} seconds').action='RESET'
        else:box.label(text='No fixed TimeLimit')

        if r.track!=slot:box.label(text='Settings only. Loaded track: '+slot,icon='INFO')
    cast=section(ui,'cast','Characters')
    if cast:
        driver,cpu=roster(snapshot(s,r),r.preset or r.number)
        cast.label(text=f'Mission {r.number:02d}')
        if r.edit_cast:
            cast.prop(r,'driver',text='Player')
            for i in range(len(cpu)):cast.prop(r,f'cpu_{i}',text=f'CPU {i+1}')
            cast.operator('gassar.mission_pick',text='Reset Characters',icon='LOOP_BACK').action='RESET_CAST'
        else:
            cast.operator('gassar.mission_pick',text='Edit Characters').action='CAST'
            cast.label(text='Player: '+CAST.get(driver,driver))
            if len(cpu)==1:cast.label(text='CPU: '+CAST.get(cpu[0],cpu[0]))
    box=section(ui,'groups','Object Rules & Groups')
    if box:
        if records[r.preset or r.number][3] in ('Avoid','Collect','Hit','Hit Contest'):
            box.operator('gassar.mission_pick',text='Reset Object Rules' if r.edit_items else 'Edit Object Rules').action='ITEMS'
            if r.edit_items:
                box.prop(r,'item_scripts')
                box.prop(r,'item_scores')
                box.label(text='Scores use name and value pairs.')
                box.label(text='Keep line scripts for start and end.')
        if r.track==slot:
            groups=members(s,r)
            for name,objs in groups.items():
                if objs or name.startswith('MISSION'):
                    box.label(text=f'{name}: {len(objs)}')
                    shared=[str(other.number) for other in matches if other.number!=r.number and name in other.groups.split()]
                    if objs and shared:box.label(text='Shared with '+', '.join(shared),icon='INFO')
            if (r.preset or r.number)==13:
                if groups.get('MISSION1_Checkpoints2'):
                    box.label(text='DS crash risk: Checkpoints2 present',icon='ERROR')
                else:box.label(text='No Mission 13 line (DS Test D)')
            if any(groups.values()):box.operator('gassar.mission_pick',text='Select Mission Markers').action='MARKERS'
            else:box.label(text='No matching TSO placements')
        else:box.label(text='Settings only. Loaded track: '+slot,icon='INFO')


def draw_exports(box,s):
    rows=project(s).gassar_missions
    if tracks.changed(s):box.label(text='Mission map assignments changed')
    changed=[str(r.number) for r in rows if r.seconds!=r.original]
    if changed:box.label(text='Edited timers: '+', '.join(changed))
    box.operator('gassar.mission_export').filepath='//MissionParams.dat'
    rules=[str(r.number) for r in rows if r.preset]
    if rules:box.label(text='Changed rules: '+', '.join(rules))
    if not tracks.changed(s) and not changed and not rules and not any(r.edit_items or r.edit_cast for r in rows) and not any("gp_"+k in project(s) for k,_,_ in grandprix.CUPS):box.operator('gassar.mission_load',text='Load Different MissionParams.dat')


class GASSAR_OT_mission_bundle(bpy.types.Operator,ExportHelper):
    bl_idname='gassar.mission_bundle'
    bl_label='Export Missions + TSO (.zip)'
    filename_ext='.zip'
    filter_glob:StringProperty(default='*.zip',options={'HIDDEN'})

    def execute(self,context):
        from . import tso
        import io,zipfile
        s=context.scene
        try:
            path=Path(bpy.path.abspath(self.filepath))
            slot=Path(s['tso_filename']).name
            if path.suffix.lower()!='.zip' or not slot.lower().endswith('.tso'):
                raise ValueError('Expected ZIP output and a loaded TSO')
            batches=[]
            names=set()
            buf=io.BytesIO()
            with zipfile.ZipFile(buf,'w',zipfile.ZIP_DEFLATED) as z:
                z.writestr('Resource/MissionParams.dat',encode(s))
                for layout in tracks.layouts(s):
                    name=Path(layout['tso_filename']).name
                    if name.lower() in names or not name.lower().endswith('.tso'):
                        raise ValueError('Duplicate or invalid TSO filename: '+name)
                    names.add(name.lower())
                    pending=[]
                    data=tso.encode(layout,pending)
                    if layout!=s and layout!=project(s) and data==tso.source(layout):continue
                    z.writestr('Resource/TSOData/'+name,data)
                    batches.append((layout,pending))
            with path.open('xb') as f:f.write(buf.getvalue())
            for layout,pending in batches:
                for obj,key in pending:
                    obj['tso_id']=f'{key:08X}'
                    obj['tso_added']=True
                layout.gassar_tso_owners.clear()
                for obj in tso.markers(layout):tso.remember(layout,obj)
        except FileExistsError:
            self.report({'ERROR'},'Choose a new ZIP filename')
            return {'CANCELLED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        self.report({'INFO'},f'Saved MissionParams.dat and {len(batches)} track layouts')
        return {'FINISHED'}


classes=(GASSAR_PG_mission,GASSAR_OT_mission_bundle,GASSAR_OT_mission_load,GASSAR_OT_mission_export,GASSAR_OT_mission_select,GASSAR_OT_mission_pick)
def register():
    for cls in classes:bpy.utils.register_class(cls)
    bpy.types.Scene.gassar_missions=CollectionProperty(type=GASSAR_PG_mission)
    bpy.types.Scene.gassar_only_mission=bpy.props.BoolProperty(default=False,update=refresh,
        description='Filter TSO markers and line controls by group. All placements still export')
    bpy.types.Scene.gassar_mission=StringProperty(update=selection_changed)
    bpy.types.Scene.gassar_private_lines=bpy.props.BoolProperty(default=True)
    bpy.types.Scene.gassar_rule_type=bpy.props.EnumProperty(items=[
        (str(n),label,'Use the rules, racers, scoring, timer and groups from mission %02d'%n,n)
        for n,label in RULE_TYPES],get=get_rule,set=set_rule,options=set())


    tracks.register()
    grandprix.register()


def unregister():
    grandprix.unregister()
    tracks.unregister()
    del bpy.types.Scene.gassar_rule_type
    del bpy.types.Scene.gassar_private_lines
    del bpy.types.Scene.gassar_only_mission
    del bpy.types.Scene.gassar_mission
    del bpy.types.Scene.gassar_missions
    for cls in reversed(classes):bpy.utils.unregister_class(cls)

"""PC Grand Prix lists share the mission snapshot and exporter."""
import base64
import struct
from functools import lru_cache

import bpy
from . import tracks
from bpy.props import EnumProperty, IntProperty

STANDARD = ('SG1000', 'MasterSystem', 'Genesis', 'SegaCD', 'GameGear', '32x')
MISSIONS = {59:'08 Seaside', 61:'16 Blizzard', 67:'24 Tokyo-To', 63:'32 Carnival',
            65:'40 Casino', 69:'48 Horrible', 71:'56 Super Monkey', 73:'63 Final'}
CUPS = [(key, f'Cup {i} - {key}', key) for i,key in enumerate(STANDARD,1)]
CUPS += [(f'MISSION_{n}_GP', 'Mission '+label, f'MISSION_{n}_GP')
         for n,label in MISSIONS.items()]
TRACKS = [world+'_'+level for world in ('billyhatcher','casinopark','finalfortress',
          'houseofthedead','jetsetradio','samba','seasidehill','smb')
          for level in ('easy','medium','hard')]
END = bytes.fromhex('efbeadde')


@lru_cache(maxsize=3)
def read(snapshot):
    data = base64.b64decode(snapshot, validate=True)
    def u(p):
        return struct.unpack_from('<I',data,p)[0]
    def offsets(p):
        if u(p)>4096:
            raise ValueError('Invalid SSRT count')
        return [u(p+4+i*4) for i in range(u(p))]
    def name(p):
        return data[p:data.index(b'\0',p,p+64)]
    if not data.startswith(b'SSRT') or not data.endswith(END):
        raise ValueError('Expected PC MissionParams.dat')
    sheet, = [p for p in offsets(4) if name(p+4)==b'TournamentParams']
    expected = {key for key,_,_ in CUPS}
    result = {}
    for row in offsets(sheet+68):
        key = name(row+8).decode('ascii')
        if key not in expected:
            continue
        if key in result or u(row)>512:
            raise ValueError('Invalid tournament row')
        field, = [p for p in range(row+72,row+72+12*u(row),12)
                  if u(p)==0x5ea3c0f6 and u(p+4)==0xb7459825]
        start = u(field+8)
        courses = data[start:data.index(b'\0',start,start+256)].decode('ascii').split()
        if len(courses)!=(4 if key in STANDARD else 3) or not set(courses)<=set(TRACKS):
            raise ValueError('Unsupported course list in '+key)
        result[key] = field+8, courses
    if set(result)!=expected:
        raise ValueError('Missing PC Grand Prix cups')
    return result


def current(scene):
    key = scene.gassar_cup
    original = read(scene['mission_params_data'])[key][1]
    return scene.get('gp_'+key,' '.join(original)).split()


def save(scene, courses):
    key = scene.gassar_cup
    if courses==read(scene['mission_params_data'])[key][1]:
        if 'gp_'+key in scene:
            del scene['gp_'+key]
    else:
        scene['gp_'+key] = ' '.join(courses)


def reset(scene):
    for key,_,_ in CUPS:
        if 'gp_'+key in scene:
            del scene['gp_'+key]


def encode(scene, raw):
    edits = {k:scene['gp_'+k].split() for k,_,_ in CUPS if 'gp_'+k in scene}
    if not edits:
        return
    table = read(scene['mission_params_data'])
    for key,courses in edits.items():
        pos, original = table[key]
        if courses==original:
            continue
        if len(courses)!=len(original) or not set(courses)<=set(TRACKS):
            raise ValueError('Invalid courses for '+key)
        # SSRT strings may be shared. Append aligned strings before the sentinel.
        del raw[-4:]
        raw.extend(bytes(-len(raw)%4))
        struct.pack_into('<I',raw,pos,len(raw))
        raw.extend(' '.join(courses).encode('ascii')+b'\0'+END)
    check = read(base64.b64encode(raw).decode())
    if any(check[k][1]!=edits.get(k,v[1]) for k,v in table.items()):
        raise ValueError('Grand Prix export verification failed')


class GASSAR_OT_gp_order(bpy.types.Operator):
    bl_idname = 'gassar.gp_order'
    bl_label = 'Change Race Order'
    bl_options = {'UNDO'}
    index: IntProperty(default=-1)

    def execute(self, context):
        scene = tracks.project(context.scene)
        i = self.index
        if i==-1:
            key = 'gp_'+scene.gassar_cup
            if key in scene:
                del scene[key]
        else:
            courses = current(scene)
            if not 0<=i<len(courses)-1:
                return {'CANCELLED'}
            courses[i],courses[i+1] = courses[i+1],courses[i]
            save(scene,courses)
        return {'FINISHED'}


class GASSAR_PT_grandprix(bpy.types.Panel):
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'Grand Prix'
    bl_label = 'Cups & Race Order'

    def draw(self, context):
        from .missions import DEFAULT
        ui = self.layout
        s = tracks.project(context.scene)
        if not s.gassar_missions:
            ui.operator('gassar.mission_load').filepath = str(DEFAULT)
            return
        try:
            table = read(s['mission_params_data'])
        except (ValueError, KeyError, struct.error):
            ui.label(text='Unsupported tournament data',icon='ERROR')
            ui.operator('gassar.mission_load').filepath = str(DEFAULT)
            return
        from .sections import section
        root=ui
        ui=section(root,'cup','Cup Selection',False)
        if ui:ui.prop(s,'gassar_cup',text='')
        ui=section(root,'order','Race Order',False)
        if ui:
            original = table[s.gassar_cup][1]
            courses = current(s)
            for i in range(len(original)):
                row = ui.row(align=True)
                row.prop(s,f'gassar_race_{i}',text=str(i+1))
                for j,icon in [(i-1,'TRIA_UP'),(i,'TRIA_DOWN')]:
                    cell = row.row(align=True)
                    cell.enabled = 0<=j<len(original)-1
                    cell.operator('gassar.gp_order',text='',icon=icon).index=j
            for key,label,_ in CUPS:
                if 'gp_'+key in s and s['gp_'+key].split()!=table[key][1]:
                    ui.label(text='Edited '+label,icon='CHECKMARK')
            if courses!=original:
                box = ui.box()
                box.label(text='Loaded order')
                for i,track in enumerate(original,1):
                    box.label(text=f'{i}. {track}')
                box.operator('gassar.gp_order',text='Restore This Cup').index=-1
            if s.gassar_cup not in STANDARD:
                ui.label(text='Missions using this cup share edits.')
        ui=section(root,'cup_export','Export',False)
        if ui:
            if not tracks.changed(s) and not any('gp_'+k in s for k,_,_ in CUPS) and not any(
                    r.preset or r.seconds!=r.original or r.edit_cast or r.edit_items or r.separate_group for r in s.gassar_missions):
                ui.operator('gassar.mission_load',text='Load Different MissionParams.dat').filepath=str(DEFAULT)
            ui.label(text='Export includes all PC mission edits.')
            ui.operator('gassar.mission_export').filepath='MissionParams.dat'


def race(i):
    def get(scene):
        try:
            courses = current(scene)
        except (KeyError, ValueError, struct.error):
            return 0
        return TRACKS.index(courses[i]) if i<len(courses) else 0
    def set_course(scene,value):
        if "mission_params_data" not in scene:return
        courses = current(scene)
        if i<len(courses):
            courses[i] = TRACKS[value]
            save(scene,courses)
    return EnumProperty(items=[(t,t,t,n) for n,t in enumerate(TRACKS)],
                        get=get,set=set_course,options=set())


def register():
    bpy.types.Scene.gassar_cup = EnumProperty(items=CUPS)
    for i in range(4):
        setattr(bpy.types.Scene,f'gassar_race_{i}',race(i))
    bpy.utils.register_class(GASSAR_OT_gp_order)
    bpy.utils.register_class(GASSAR_PT_grandprix)


def unregister():
    bpy.utils.unregister_class(GASSAR_PT_grandprix)
    bpy.utils.unregister_class(GASSAR_OT_gp_order)
    for i in range(4):
        delattr(bpy.types.Scene,f'gassar_race_{i}')
    del bpy.types.Scene.gassar_cup

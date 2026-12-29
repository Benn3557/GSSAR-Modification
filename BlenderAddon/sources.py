"""Resolve local PC resources without storing machine paths in shared blends."""
from pathlib import Path
from functools import lru_cache
import os,hashlib
import bpy

MAIN='SeasideHill_Easy.zif'
@lru_cache(maxsize=32)
def digest(path,size,stamp):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def verified(path):
    try:
        for p,expected in [(path,('cc441dc883f51b5c215992ae64e97633f6d1db73292d1897016f1013cee6c702',)),
                           (path.with_suffix('.zig'),('cc74f0df5260701baeff4e1a4a42ab3a129051cd968d5498cadc31660d4d84f4',
                                                   '0438930294a08efed15d7d031297f638b83f6abaa95b47ecff211db6361331d3'))]:
            stat=p.stat()
            if digest(p,stat.st_size,stat.st_mtime_ns) not in expected:return False
        return True
    except OSError:return False

def locations():
    home=Path.home()
    if bpy.data.filepath:yield Path(bpy.data.filepath).parent
    for p in Path(__file__).resolve().parents:
        if p.name=='Gassar Editor':yield p
    yield home/'Desktop/STZ-Workbench/Gassar Editor'
    yield home/'Documents/GSSAR'
    yield home/'Desktop/GSSAR'

def candidates(scene,env):
    if env and scene.gassar_item_source:
        yield Path(bpy.path.abspath(scene.gassar_item_source)).parent.parent/'Scene.blend'
    if not env and scene.gassar_environment:
        selected=Path(bpy.path.abspath(scene.gassar_environment))
        yield selected if selected.suffix.lower()=='.zif' else selected.parent/'Source'/MAIN
    for root in dict.fromkeys(locations()):
        if not env:
            yield root.parent/'ASR Loose/Resource/Tracks'/MAIN
            yield root/'Resource/Tracks'/MAIN
        for sub in ('build/PCRT32','PCRT32','SeasideHill_Easy_Blender','build/SeasideHill_Easy_Blender',''):
            folder=root/sub
            yield folder/'Scene.blend' if env else folder/'Source'/MAIN
    if not env:
        steam=Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Steam'
        import re
        libraries=[steam]
        try:
            text=(steam/'steamapps/libraryfolders.vdf').read_text(encoding='utf8')
            libraries.extend(Path(x) for x in re.findall(r'"path"\s+"([^"]+)"',text))
        except OSError:pass
        for library in libraries:
            yield library/'steamapps/common/Sonic and SEGA All Stars Racing/Resource/Tracks'/MAIN

def resolve(scene,env=False):
    override=scene.gassar_environment if env else scene.gassar_item_source
    if env:
        if override:
            p=Path(bpy.path.abspath(override))
            if p.suffix.lower()!='.zif':p=p.parent/'Source'/MAIN
            if verified(p):return p
        item=resolve(scene)
        if item:return item
        paths=candidates(scene,False)
    else:
        paths=[Path(bpy.path.abspath(override))] if override else candidates(scene,False)
    for p in paths:
        if verified(p):return p
    return None

def require(scene,env=False):
    path=resolve(scene,env)
    if path:return path
    if env:raise ValueError('Original sky, Ocean and adapted lighting need SeasideHill_Easy.zif and .zig. For standalone pools, disable Original midday sky and Adapt racer lighting and use Pool instead of Ocean.')
    raise ValueError('Race Objects > Advanced source settings: choose the original SeasideHill_Easy.zif with its matching .zig.')

def draw(box,scene,env):
    key='gassar_environment' if env else 'gassar_item_source'
    path=resolve(scene,env)
    override=getattr(scene,key)
    if path:box.label(text='Verified PC track source',icon='CHECKMARK')
    elif env:box.label(text='Built-in pool water available',icon='INFO')
    else:box.label(text='Check selected source' if override else 'Select a source below',icon='ERROR')
    header,body=box.panel('GSSAR_source_'+key,default_closed=bool(path) or env)
    header.label(text='Advanced source settings')
    if body:
        body.label(text='Optional for pools: Seaside Hill Easy' if env else 'Original Seaside Hill Easy pair')
        body.prop(scene,key,text='ZIF file')
        if override:body.label(text='Clear the path for automatic detection')
        elif path:body.label(text=str(path),icon='FILE_TICK')
        body.label(text='PC export is experimental',icon='INFO')

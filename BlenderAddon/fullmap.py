"""Textured map references for mission layouts. Never open a file over the user's scene."""
from pathlib import Path
import subprocess
import tempfile
import bpy
from bpy_extras.io_utils import ImportHelper


def studio():
    # Resolve the local installation independently of untrusted project data.
    import os
    exe=Path(os.environ.get('GSSAR_EXE') or Path.home()/'Desktop/STZ-Workbench/Gassar Editor/build/GSSAR.exe')
    if not exe.is_file():
        raise ValueError('Set GSSAR_EXE to the path of GSSAR.exe. Choose a .blend map instead.')
    return exe


def run(args,folder,stage):
    try:
        job=subprocess.run(args,cwd=folder,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),
                           timeout=240,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    except subprocess.TimeoutExpired as exc:
        raise ValueError(stage+' timed out') from exc
    if job.returncode:
        print(job.stdout[-3000:].decode(errors='replace'))
        raise ValueError(stage+' failed. Check the source files and Blender console.')


def native(path,folder):
    zif=path.with_suffix('.zif')
    if not zif.is_file() or not zif.with_suffix('.zig').is_file():
        raise ValueError('Keep the matching .zif and .zig together in one folder.')
    root=folder/'map'
    run([studio(),'--smoke',zif,'bridge',root],folder,'PC map conversion')
    if not (root/'scene.bin').is_file():raise ValueError('Missing converted scene')
    # The bridge resets Blender before building the map. Only run it in a child.
    run([bpy.app.binary_path,'--background','--factory-startup','--disable-autoexec',
         '--threads','3','--python-exit-code','1','--python',Path(__file__).with_name('BlenderBridge.py'),
         '--','export',root],folder,'Blender map conversion')
    return root/'Scene.blend'


def append_map(path,key,pack):
    if bpy.data.filepath and path==Path(bpy.data.filepath).resolve():
        raise ValueError('Choose a separate map project, not the current .blend.')
    previous=set(bpy.data.scenes)
    images=set(bpy.data.images)
    with bpy.data.libraries.load(str(path),link=False) as (source,dest):
        names=list(source.scenes)
        if not names:raise ValueError('No Blender scene found in this map')
        dest.scenes=names
    try:
        # A custom course often shares its file with Blender's default cube scene.
        def score(scene):
            layer=scene.view_layers[0]
            count=sum(len(o.data.polygons) for o in scene.objects if o.type=='MESH'
                      and 'tso_index' not in o and not o.get('gassar_track')
                      and o.name in layer.objects and o.visible_get(view_layer=layer))
            matched=scene.name.lower().split('.')[0] in (key,'tso - '+key) or scene.get('gassar_reference')==key
            return (bool(count),matched,not scene.name.startswith('TSO - '),count)
        scenes=[scene for scene in dest.scenes if scene is not None]
        if not scenes:raise ValueError('Could not read the chosen scene')
        scene=max(scenes,key=score)
        preferred=scene.name
        layer=scene.view_layers[0]
        objects=[o for o in scene.objects if o.type in {'MESH','CURVE','SURFACE','FONT','ARMATURE','EMPTY'}
                 and 'tso_index' not in o and not o.get('gassar_track') and not o.get('gassar_path')
                 and not o.get('gassar_branch') and not o.get('gassar_race_object')
                 and not o.hide_viewport and o.name in layer.objects and o.visible_get(view_layer=layer)]
        if not any(o.type=='MESH' for o in objects):
            raise ValueError('No visible track meshes in '+preferred)
        if pack:
            for image in set(bpy.data.images)-images:
                if image.source=='FILE' and not image.packed_file:
                    image.pack()
                    if not image.packed_file:raise ValueError('Could not embed '+image.name)
        collection=bpy.data.collections.new('Full map - '+key)
        collection.hide_select=True
        for obj in objects:
            collection.objects.link(obj)
        return collection
    finally:
        for scene in set(bpy.data.scenes)-previous:
            bpy.data.scenes.remove(scene)


def load_map(path,key):
    path=path.resolve()
    if not path.is_file():raise ValueError('Missing map file: '+path.name)
    if path.suffix.lower()=='.blend':return append_map(path,key,False)
    if path.suffix.lower() not in ('.zif','.zig'):raise ValueError('Choose .blend, .zif or .zig')
    with tempfile.TemporaryDirectory(prefix='gassar-map-') as tmp:
        return append_map(native(path,Path(tmp)),key,True)


def attach(scene,path,key):
    collection=load_map(path,key)
    old=scene.gassar_full_map
    scene.collection.children.link(collection)
    scene.gassar_full_map=collection
    if old and old.name in scene.collection.children:scene.collection.children.unlink(old)
    for o in list(scene.collection.objects):
        if o.name.startswith('Reference - ') and o.get('gassar_role')=='IGNORE' and o.hide_select:
            scene.collection.objects.unlink(o)
    scene['gassar_reference']=key
    scene['gassar_visual_path']=str(path)


class GASSAR_OT_full_map(bpy.types.Operator,ImportHelper):
    bl_idname='gassar.full_map'
    bl_label='Open Map File'
    bl_description='Choose a Blender map or either half of a matching PC ZIF and ZIG pair'
    filter_glob:bpy.props.StringProperty(default='*.blend;*.zif;*.zig',options={'HIDDEN'})
    key:bpy.props.StringProperty(options={'SKIP_SAVE','HIDDEN'})

    def execute(self,context):
        from . import tracks
        path=Path(bpy.path.abspath(self.filepath))
        key=self.key or context.scene.gassar_track_picker
        try:
            tracks.switch(context,key,visual=path)
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return {'FINISHED'}

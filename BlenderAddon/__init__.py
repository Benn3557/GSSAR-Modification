bl_info = {
    "name": "GSSAR PC ZIF / ZIG Export",
    "author": "GSSAR",
    "version": (1, 69, 2),
    "blender": (5, 3, 0),
    "location": "3D View > Sidebar > GSSAR Map, TSO, Grand Prix | File > Export",
    "description": "Export standalone PC courses, CPU race files and GSSAR projects",
    "category": "Import-Export",
}

from pathlib import Path
import shutil
import tempfile
import traceback

import bpy
from bpy.props import StringProperty
from bpy_extras.io_utils import ExportHelper
from . import material_effects, BlenderBridge, panel, tso, missions, particles, weather, skybox


def project_root():
    if not bpy.data.filepath or not bpy.context.scene.get("gassar_id"):
        raise ValueError("Open a Scene.blend exported by GSSAR first")
    root = Path(bpy.data.filepath).parent
    for name in ("scene.bin", "Source", "Textures"):
        if not (root / name).exists():
            raise ValueError(f"Missing {name}. Keep the .blend beside the exported project files")
    return root


def write_pair(root, target, messages=None):
    if target.suffix.lower() != ".zif":
        raise ValueError("Choose a .zif filename. The companion .zig is created automatically")
    if not target.parent.is_dir():
        raise ValueError("Choose an existing destination folder")
    if target.resolve().is_relative_to((root / "Source").resolve()):
        raise ValueError("Choose a destination outside the original Source folder")
    gpu = target.with_suffix(".zig")
    for path in (target, gpu):
        if path.exists():
            raise FileExistsError(f"{path.name} already exists. Choose a new name or folder")

    scene = BlenderBridge.parse(root / "scene.bin")
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".gassar-") as work:
        stage = Path(work) / "pair"
        pair = BlenderBridge.export_current_scene(scene, root, stage)
        outputs=[(pair.files[1],gpu)]
        if pair.has_lighting:
            outputs.extend(zip(BlenderBridge.pcrt_paths(pair.files[0]),BlenderBridge.pcrt_paths(target)))
        if messages is not None and pair.light_warning:messages.append(pair.light_warning)
        outputs.append((pair.files[0],target))
        for _,path in outputs:
            if path.exists():raise FileExistsError(f"{path.name} already exists. Choose a new name or folder")
        # Publish the ZIF last. Exclusive creation also protects against a race
        # with another exporter after the initial filename check.
        created = []
        try:
            for source, path in outputs:
                with (stage / source.name).open("rb") as src, path.open("xb") as dst:
                    created.append(path)
                    shutil.copyfileobj(src, dst, 1024 * 1024)
        except Exception:
            for path in reversed(created):
                path.unlink(missing_ok=True)
            raise
        return len(pair.edits)


class GASSAR_OT_export_pair(bpy.types.Operator, ExportHelper):
    bl_idname = "export_scene.gassar_pc"
    bl_label = "Export ZIF + ZIG"
    bl_description = "Export the PC pair and automatically include matching original track PCRT lighting"
    filename_ext = ".zif"
    filter_glob: StringProperty(default="*.zif;*.zig", options={'HIDDEN'})

    def invoke(self, context, event):
        try:
            root = project_root()
            original = next((root / "Source").glob("*.zif"), None)
            if not original:
                raise ValueError("Missing original ZIF in Source")
            path = root / original.name
            number = 1
            while any(p.exists() for p in (path,path.with_suffix(".zig"),*BlenderBridge.pcrt_paths(path))):
                path = root / f"{original.stem}_{number:03d}.zif"
                number += 1
            self.filepath = str(path)
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        return ExportHelper.invoke(self, context, event)

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="Exports the whole PC scene", icon='SCENE_DATA')
        col.label(text="Matching track PCRT included automatically")
        col.label(text="Choose unused filenames")
        col.label(text="Uses DDS files from Textures")

    def execute(self, context):
        restore_edit = False
        if context.window:
            context.window.cursor_modal_set('WAIT')
        try:
            root = project_root()
            # Mesh attribute arrays are empty in Edit Mode even after
            # update_from_editmode(). Flush all edited meshes together.
            if context.mode == 'EDIT_MESH':
                if bpy.ops.object.mode_set(mode='OBJECT') != {'FINISHED'}:
                    raise ValueError("Switch to Object Mode before exporting")
                restore_edit = True
            context.view_layer.update()
            path = Path(bpy.path.abspath(self.filepath))
            messages=[]
            changes = write_pair(root, path, messages)
        except Exception as exc:
            traceback.print_exc()
            self.report({'ERROR'}, f"Gassar export failed: {exc}")
            return {'CANCELLED'}
        finally:
            if context.window:
                context.window.cursor_modal_restore()
            if restore_edit:
                bpy.ops.object.mode_set(mode='EDIT')
        if messages:self.report({'WARNING'},messages[0])
        else:
            extra=" + PCRT lighting" if all(p.exists() for p in BlenderBridge.pcrt_paths(path)) else ""
            self.report({'INFO'}, f"Exported {path.name} and {path.stem}.zig{extra} ({changes} changes)")
        return {'FINISHED'}


def menu_export(self, context):
    if context.scene.get('gassar_scratch'):
        self.layout.operator('gassar.native_course',text='Gassar CPU Race (4 files)').cpu_race=True
        self.layout.operator('gassar.native_course').cpu_race=False
        self.layout.operator('gassar.package')
        return
    self.layout.operator(GASSAR_OT_export_pair.bl_idname, text="GSSAR PC (.zif + .zig)")


def register():
    bpy.utils.register_class(GASSAR_OT_export_pair)
    material_effects.register()
    weather.register()
    skybox.register()
    particles.register()
    panel.register()
    tso.register()
    missions.register()
    bpy.types.TOPBAR_MT_file_export.append(menu_export)


def unregister():
    missions.unregister()
    tso.unregister()
    panel.unregister()
    particles.unregister()
    skybox.unregister()
    weather.unregister()
    material_effects.unregister()
    bpy.types.TOPBAR_MT_file_export.remove(menu_export)
    bpy.utils.unregister_class(GASSAR_OT_export_pair)

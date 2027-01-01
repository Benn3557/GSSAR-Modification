import bpy
from pathlib import Path
from .sections import section

MANUAL_URL=Path(__file__).resolve().with_name('GSSAR Quick Manual.html').as_uri()
from . import sources,clips,scenery
import numpy as np
from mathutils import Vector
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from . import BlenderBridge, TrackBuilder, TrackBridge, NativeCourse, preview


from bpy_extras.io_utils import ExportHelper


class GASSAR_OT_drift_guide(bpy.types.Operator):
    bl_idname='gassar.drift_guide'
    bl_label='Shape Drift Guide'
    bl_description='Select one straight wall and its matching road edge in Edit Mode. Moves only selected vertices. Check the return and clearance'
    bl_options={'REGISTER','UNDO'}
    angle: FloatProperty(name='Peak slope (degrees)',default=3,min=.1,max=6)
    limit: FloatProperty(name='Maximum offset',subtype='DISTANCE',default=5,min=.001)
    flip: BoolProperty(name='Flip side',default=False)

    @classmethod
    def poll(cls,ctx):
        return ctx.mode=='EDIT_MESH' and not getattr(ctx.scene,'gassar_route_collision',False)

    def invoke(self,ctx,event):
        return ctx.window_manager.invoke_props_dialog(self,width=360)

    def draw(self,ctx):
        col=self.layout.column()
        col.label(text='Select one wall and its road edge together.')
        col.label(text='Ends stay fixed. Check direction with F9.')
        for key in ('angle','limit','flip'):col.prop(self,key)

    def execute(self,ctx):
        import bmesh
        rows=[]
        meshes=[]
        for obj in ctx.objects_in_mode_unique_data:
            bm=bmesh.from_edit_mesh(obj.data)
            verts=[v for v in bm.verts if v.select and not v.hide]
            if not verts:continue
            mat=obj.matrix_world
            if obj.data.users>1 or abs(mat.to_3x3().determinant())<1e-12:
                self.report({'WARNING'},'Make meshes single-user and check object scale first')
                return {'CANCELLED'}
            inv=mat.to_3x3().inverted()
            meshes.append((obj.data,bm))
            rows.extend((v,inv,tuple(mat@v.co)) for v in verts)
        if len(rows)<5:
            self.report({'WARNING'},'Select at least five sections along a straight wall')
            return {'CANCELLED'}
        xy=np.array([r[2][:2] for r in rows])
        xy-=xy.mean(axis=0)
        axis=np.linalg.eigh(xy.T@xy)[1][:,-1]
        if axis[np.argmax(abs(axis))]<0:axis=-axis
        normal=np.array([-axis[1],axis[0]])
        s=xy@axis
        span=np.ptp(s)
        if span<1e-5 or np.ptp(xy@normal)>.12*span or np.diff(np.sort(s)).max()>.26*span:
            self.report({'WARNING'},'Use a narrow, straight strip with evenly spaced subdivisions')
            return {'CANCELLED'}
        # Smooth joins at both ends. Peak derivative of sin²(pi*x/L) is pi/L.
        height=min(self.limit,span*np.tan(np.radians(self.angle))/np.pi)
        offsets=height*np.sin(np.pi*(s-s.min())/span)**2
        if self.flip:normal=-normal
        direction=Vector((*normal,0.))
        for (v,inv,_),offset in zip(rows,offsets):
            if offset>height*1e-10:v.co+=(inv@direction)*float(offset)
        for data,bm in meshes:
            bm.normal_update()
            bmesh.update_edit_mesh(data,destructive=False)
        self.report({'INFO'},f'Drift Guide moved up to {max(offsets):.3f} units. F9 to flip side. Check road seams and collision.')
        return {'FINISHED'}


class GASSAR_OT_scratch(bpy.types.Operator):
    bl_idname='gassar.scratch'
    bl_label='New Course from Scratch'
    bl_options={'REGISTER','UNDO'}
    current: BoolProperty(default=False)

    def execute(self,context):
        if not self.current:
            context.window.scene=bpy.data.scenes.new('Custom Course')
        if not context.scene.get('gassar_scratch') and not context.scene.is_property_set('gssar_reflection_mode'):
            context.scene.gssar_reflection_mode='FULL'
        context.scene['gassar_scratch']=True
        if not self.current:preview.sync(context.scene)
        return {'FINISHED'}


class GASSAR_OT_start(bpy.types.Operator):
    bl_idname='gassar.set_start'
    bl_label='Set Start Near Cursor'
    bl_description='Choose the nearest path point as the start and finish line'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        scene=context.scene
        try:
            paths=[o for o in scene.objects if o.get('gassar_path')]
            if len(paths)!=1:raise ValueError('Fit a closed path first')
            points=TrackBuilder.path_points(paths[0],context)
            i=int(np.argmin(np.linalg.norm(points-scene.cursor.location[:],axis=1)))
            paths[0]['gassar_start_index']=(-i)%len(points) if scene.gassar_reverse else i
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        return bpy.ops.gassar.preview_grid()


class GASSAR_OT_edit_grid(bpy.types.Operator):
    bl_idname='gassar.edit_grid'
    bl_label='Edit start grid'
    bl_description='Keep existing Grid 1–8 preview arrows as editable race starts, or create them from the route'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        scene=context.scene
        def find():
            slots={}
            for o in scene.objects:
                if o.type!='EMPTY':continue
                slot=o.get('gassar_grid_slot')
                if slot is None and o.get('gassar_race_preview'):
                    name=o.name.split('.')[0]
                    slot=o.get('gassar_preview_slot') or next((i for i in range(1,9) if name==f'Grid {i}'),None)
                if slot is None:continue
                if slot in slots:raise ValueError(f'Duplicate Grid {slot}. Remove the duplicate arrow.')
                slots[slot]=o
            return slots
        try:
            slots=find()
            if not slots:
                if bpy.ops.gassar.preview_grid()!= {'FINISHED'}:return {'CANCELLED'}
                slots=find()
            if set(slots)!=set(range(1,9)):raise ValueError('Expected Grid 1 through Grid 8. Restore the missing arrows first.')
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        for slot,o in slots.items():
            if 'gassar_race_preview' in o:del o['gassar_race_preview']
            o['gassar_grid_slot']=slot
            o.hide_select=False
            o.hide_set(False)
        scene.gassar_custom_grid=True
        return {'FINISHED'}


class GASSAR_OT_snap_grid(bpy.types.Operator):
    bl_idname='gassar.snap_grid'
    bl_label='Snap grid to road'
    bl_description='Move the eight starts vertically to nearby road collision, keeping their horizontal positions and rotations'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        import struct
        from mathutils.bvhtree import BVHTree
        try:
            course,col=TrackBuilder.collect_course(context,route_only=True)
            n,m=struct.unpack_from('<2I',col,8)
            v0,f0=struct.unpack_from('<2I',col,48)
            v=np.frombuffer(col,'<f4',n*4,v0).reshape(-1,4)[:,:3]
            f=np.frombuffer(col,TrackBuilder.collision_dtype(col),m*6,f0).reshape(-1,6)
            road=f[f[:,3]==32769,:3]
            if not len(road):raise ValueError('No road collision for grid snapping')
            tree=BVHTree.FromPolygons(v.tolist(),road.tolist(),all_triangles=True)
            targets=[]
            for i,((x,y,z),_) in enumerate(course['start_grid'],1):
                hits=[]
                for sign in (-1,1):
                    point,normal,_,_=tree.ray_cast((x,y-.01*sign,z),(0,sign,0),8.01)
                    if point is not None and normal.y>.1:hits.append(point.y)
                if not hits:raise ValueError(f'Grid {i} has no upward road within 8 units. Move it closer first.')
                targets.append(min(hits,key=lambda h:abs(h-y))+.12)
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        for obj in context.scene.objects:
            if obj.type=='EMPTY' and 'gassar_grid_slot' in obj:
                matrix=obj.matrix_world.copy()
                matrix.translation.z=targets[obj['gassar_grid_slot']-1]
                obj.matrix_world=matrix
        context.view_layer.update()
        return {'FINISHED'}


class GASSAR_OT_drift_marker(bpy.types.Operator):
    bl_idname='gassar.drift_marker'
    bl_label='Add Drift at Cursor'
    bl_options={'REGISTER','UNDO'}
    convert:BoolProperty(default=False,options={'SKIP_SAVE'})

    def execute(self,context):
        import struct
        scene=context.scene
        positions=[scene.cursor.location.copy()]
        if self.convert:
            if any(o.get('gassar_drift_entry') for o in scene.objects):
                self.report({'WARNING'},'Manual markers exist. Enable Manual Drift Markers to edit them.')
                return {'CANCELLED'}
            try:
                course,_=TrackBuilder.collect_course(context,route_only=True)
                course.pop('manual_drift',None)
                course['cpu_drift_angle']=scene.gassar_cpu_drift_angle
                nav=NativeCourse.navigation(course)
                start=struct.unpack_from('<I',nav,76)[0]
                positions=[]
                for i in range(struct.unpack_from('<I',nav,32)[0]):
                    at=start+96*i
                    if struct.unpack_from('<I',nav,at+48)[0]==5:
                        x,y,z=struct.unpack_from('<3f',nav,at)
                        positions.append(Vector((x,-z,y)))
            except Exception as exc:
                self.report({'ERROR'},str(exc))
                return {'CANCELLED'}
            if not positions:
                self.report({'WARNING'},'No automatic markers found. Lower Minimum bend or start manually.')
                return {'CANCELLED'}
        for obj in list(scene.collection.objects):
            if obj.get('gassar_race_preview') and obj.name.startswith('CPU Drift'):
                scene.collection.objects.unlink(obj)
                if not obj.users:bpy.data.objects.remove(obj)
        scene.gassar_manual_drift=True
        scene.gassar_cpu_drift=True
        for obj in context.selected_objects:obj.select_set(False)
        for pos in positions:
            obj=bpy.data.objects.new('Drift Entry',None)
            obj['gassar_drift_entry']=True
            obj.location=pos
            obj.empty_display_type='SPHERE'
            obj.empty_display_size=max(.5,scene.gassar_width*.08)
            obj.show_name=True
            obj.show_in_front=True
            scene.collection.objects.link(obj)
        obj.select_set(True)
        context.view_layer.objects.active=obj
        self.report({'INFO'},f'Created {len(positions)} editable drift markers')
        return {'FINISHED'}


def ai_junctions(course):
    forks=TrackBuilder.branches(course.get('branch'))
    for i,branch in enumerate(forks):
        for name,pos,direction in junction(course,branch):
            yield (name if len(forks)==1 else f'{name} {i+1}'),pos,direction


def junction(course,branch):
    points=np.asarray(course['route'])
    split,merge=branch['split'],branch['merge']
    def blender(p):return Vector((p[0],-p[2],p[1]))
    start=points[split]
    for label,target in [('Main',points[split+1]),('Alternate',branch['points'][0])]:
        direction=blender(target-start).normalized()
        yield 'AI Split - '+label,blender(start)+direction*course['width']*.15,direction
    yield 'AI Merge',blender(points[merge]),blender(points[(merge+1)%len(points)]-points[merge])


class GASSAR_OT_preview_grid(bpy.types.Operator):
    bl_idname='gassar.preview_grid'
    bl_label='Preview Race Markers'
    bl_description='Show the actual exported directions, grid and numbered checkpoints as non-exported arrows'
    bl_options={'REGISTER','UNDO'}
    clear: BoolProperty(default=False,options={'SKIP_SAVE'})

    def execute(self,context):
        from . import NativeCourse
        from mathutils import Vector
        import struct
        scene=context.scene
        markers=[]
        try:
            if not self.clear:
                points=TrackBuilder.race_path(context)
                main,dense=TrackBuilder.prepare_route(TrackBuilder.game_coords(points),scene.gassar_auto_route,[])
                if dense or scene.gassar_corner_limit or scene.gassar_fit_progress or scene.gassar_custom_grid:
                    course,_=TrackBuilder.collect_course(context,route_only=True)
                else:
                    course=dict(route=main,width=scene.gassar_width,checkpoints=scene.gassar_checkpoints,
                                branch=TrackBuilder.alternate_route(context,main))
                TrackBuilder.drift_settings(scene,course)
                nav=NativeCourse.navigation(course)
                NativeCourse.check_navigation(nav)
                markers.extend(ai_junctions(course))
                count=struct.unpack_from('<I',nav,32)[0]
                start=struct.unpack_from('<I',nav,76)[0]
                for i in range(count):
                    at=start+96*i
                    def vector(offset):
                        x,y,z=struct.unpack_from('<3f',nav,at+offset)
                        return Vector((x,-z,y))
                    kind,_,_,value=struct.unpack_from('<4I',nav,at+48)
                    name={1:'Finish',3:f'Gate {value}',4:f'Grid {value}',5:'CPU Drift'}[kind]
                    markers.append((name,vector(0),vector(16)))
                if scene.gassar_cpu_drift:
                    total=sum(name=='CPU Drift' for name,_,_ in markers)
                    if total:self.report({'INFO'},f'{total} CPU drift markers')
                    elif scene.gassar_manual_drift:self.report({'INFO'},'No manual drift markers placed')
                    else:self.report({'WARNING'},'No CPU drift markers. Lower Minimum bend or check waypoint spacing.')
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        for obj in list(scene.objects):
            if obj.type=='EMPTY' and obj.get('gassar_race_preview'):
                if obj.name in scene.collection.objects:scene.collection.objects.unlink(obj)
                if not obj.users:bpy.data.objects.remove(obj)
        for name,position,direction in markers:
            if name.startswith('Grid ') and any('gassar_grid_slot' in o for o in scene.objects):continue
            obj=bpy.data.objects.new(name,None)
            if name.startswith('Grid '):obj['gassar_preview_slot']=int(name.split()[1])
            obj['gassar_race_preview']=True
            obj.location=position
            obj.empty_display_type='SINGLE_ARROW'
            obj.empty_display_size=scene.gassar_width*.28
            obj.rotation_euler=direction.to_track_quat('Z','Y').to_euler()
            obj.show_name=True
            obj.show_in_front=True
            obj.hide_select=True
            scene.collection.objects.link(obj)
        return {'FINISHED'}


def attach_item_source(scene,course):
    if course.get('race_objects'):
        course['item_source']=str(sources.require(scene))


def report_course(operator,notes):
    for note in notes:
        info=note.startswith(('32-bit source collision','Track physics enabled','Skipped duplicate water surface',
            'Baked emission into','Racer lighting adapted','PC environment from',
            'Removed ')) or ' baked color layers using ' in note or ' baked opacity from ' in note
        operator.report({'INFO'} if info else {'WARNING'},note)


def texture_issues(objects):
    import os
    cache={}
    def inspect(mat):
        issues=set()
        maps=set()
        pending=[link.from_node for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output
                 for link in n.inputs['Surface'].links]
        seen=set()
        while pending:
            node=pending.pop()
            if node in seen:continue
            seen.add(node)
            pending.extend(link.from_node for pin in node.inputs if pin.enabled for link in pin.links)
            if node.type=='UVMAP':maps.add(node.uv_map)
            if node.type!='TEX_IMAGE':continue
            if not node.inputs['Vector'].is_linked:maps.add('')
            image=node.image
            if image is None:
                issues.add('Empty image node '+node.name)
            elif image.source=='FILE' and not image.packed_file:
                path=bpy.path.abspath(image.filepath,library=image.library)
                if not os.path.isfile(path):issues.add('Missing file '+(image.filepath or image.name))
        return issues,maps
    for obj in objects:
        if obj.type!='MESH' or not obj.material_slots:continue
        indices=np.empty(len(obj.data.polygons),dtype=np.int32)
        obj.data.polygons.foreach_get('material_index',indices)
        for i in np.unique(indices):
            if i>=len(obj.material_slots):continue
            mat=obj.material_slots[int(i)].material
            if not mat or not mat.node_tree:continue
            if mat not in cache:cache[mat]=inspect(mat)
            issues,maps=cache[mat]
            layers=obj.data.uv_layers
            missing={'Missing UV map '+(name or '(default)') for name in maps
                     if (name not in layers if name else len(layers)==0)}
            for issue in sorted(issues|missing):
                yield obj,f'{obj.name} / {mat.name} - {issue}'


class GASSAR_OT_texture_issues(bpy.types.Operator):
    bl_idname='gassar.texture_issues'
    bl_label='Find Texture Issues'
    bl_description='Check visible meshes in Object Mode. Select affected objects and list details in the Info editor. Checks top-level surface nodes only'
    bl_options={'UNDO'}

    @classmethod
    def poll(cls,context):
        return context.mode=='OBJECT'

    def execute(self,context):
        findings=list(texture_issues(context.visible_objects))
        if not findings:
            self.report({'INFO'},'No texture issues found on visible meshes in top-level surface nodes')
            return {'FINISHED'}
        affected={obj for obj,_ in findings}
        targets=[obj for obj in context.selectable_objects if obj in affected]
        if targets:
            for obj in list(context.selected_objects):obj.select_set(False)
            for obj in targets:obj.select_set(True)
            context.view_layer.objects.active=targets[0]
        for _,message in findings:self.report({'INFO'},message)
        self.report({'WARNING'},f'{len(findings)} issues on {len(affected)} meshes, {len(targets)} selected. See Info editor. First issue: {findings[0][1]}')
        return {'FINISHED'}


class GASSAR_OT_check_course(bpy.types.Operator):
    bl_idname='gassar.check_course'
    bl_label='Check Course'
    route_only: BoolProperty(default=False,options={'SKIP_SAVE'})

    @classmethod
    def description(cls,context,properties):
        if properties.route_only:return 'Check navigation, grid and collision without textures, lighting or race objects'
        return 'Check the full course including visual geometry, textures and race objects'

    def execute(self,context):
        from . import NativeCourse
        from time import perf_counter
        start=perf_counter()
        try:
            course,collision=TrackBuilder.collect_course(context,route_only=self.route_only)
            if not self.route_only:
                attach_item_source(context.scene,course)
                NativeCourse.checked_assets(course)
            from . import measure
            notes=course['notes']+measure.refresh(context,course,collision)
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        report_course(self,notes)
        weak=sum(bool(int(flag)&32) for flag in course.get('waypoint_physics',[]))
        total=len(course['route'])+TrackBuilder.branch_count(course)
        label='Route check' if self.route_only else 'Full check'
        self.report({'INFO'},f'{label} in {perf_counter()-start:.1f}s. Weak Sticky on {weak}/{total} waypoints.')
        if self.route_only:return {'FINISHED'}
        if not notes:
            self.report({'INFO'},f"{len(course['route'])+TrackBuilder.branch_count(course)} waypoints and 8 starts on road. Shader and route checks passed.")
        return {'FINISHED'}


class GASSAR_OT_native(bpy.types.Operator,ExportHelper):
    bl_idname='gassar.native_course'
    bl_label='Export Standalone ZIF + ZIG (Experimental)'
    filename_ext='.zif'
    filter_glob: StringProperty(default='*.zif',options={'HIDDEN'})

    cpu_race: BoolProperty(default=False,options={'HIDDEN','SKIP_SAVE'})
    lighting: BoolProperty(name='Include PC waypoint lighting',default=False,
        description='Create matching _PCRT_SH_Data.zif and .zig with neutral lighting for the new route')

    def invoke(self,context,event):
        if self.cpu_race:
            from pathlib import Path
            self.filepath=str(Path(bpy.data.filepath).with_name('SeasideHill_Easy.zif')) if bpy.data.filepath else 'SeasideHill_Easy.zif'
        return ExportHelper.invoke(self,context,event)

    def draw(self,context):
        if self.cpu_race:
            self.layout.label(text='CPU Race: course + lighting',icon='MARKER')
            self.layout.label(text='Four files, including PCRT')
            self.layout.label(text='Use matching files from this export')
        else:
            if context.scene.gassar_sea_lighting:self.layout.label(text='Environment includes PCRT (4 files)')
            else:self.layout.prop(self,'lighting')
            self.layout.label(text='Experimental PC export',icon='INFO')
        if context.scene.gssar_weather.enabled:self.layout.label(text='Also saves atmosphere JSON')
        self.layout.prop(context.scene,'gassar_auto_route')
        self.layout.label(text='Reusing a slot? Old ghosts may crash loading.',icon='ERROR')
        self.layout.label(text='Back up incompatible ghosts before moving them.')
        self.layout.label(text='Choose an empty export folder')

    def execute(self,context):
        from . import NativeCourse
        try:
            if context.scene.gassar_collision32:
                raise ValueError('32-bit collision is for Export Course Source. Disable it in Advanced Collision & Recovery for PC export.')
            if not context.scene.get('gassar_scratch') or context.mode!='OBJECT':
                raise ValueError('Use Object Mode in a standalone GSSAR course')
            from time import perf_counter
            start=perf_counter()
            course,collision=TrackBuilder.collect_course(context)
            built=perf_counter()
            course['notes'].extend(TrackBuilder.race_warnings(course,collision))
            attach_item_source(context.scene,course)
            include_lighting=self.cpu_race or self.lighting or 'environment_sh' in course
            checked=perf_counter()
            NativeCourse.save_pair(self.filepath,course,collision,lighting=include_lighting)
            self.report({'INFO'},f'Build {built-start:.1f}s, route checks {checked-built:.1f}s, encode and save {perf_counter()-checked:.1f}s')
            report_course(self,course['notes'])
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        self.report({'INFO'},f"Saved {(4 if include_lighting else 2)+int('weather' in course)} files with {len(course['route'])+TrackBuilder.branch_count(course)} waypoints")
        return {'FINISHED'}


class GASSAR_OT_package(bpy.types.Operator,ExportHelper):
    bl_idname='gassar.package'
    bl_label='Export Course Source (.zip)'
    filename_ext='.zip'
    filter_glob: StringProperty(default='*.zip',options={'HIDDEN'})

    def execute(self,context):
        try:
            TrackBuilder.write_course(context,self.filepath)
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        self.report({'INFO'},'Saved course source for development')
        return {'FINISHED'}


class GASSAR_OT_new_course(bpy.types.Operator):
    bl_idname='gassar.new_course'
    bl_label='New Course'
    bl_description='Create a separate scene without template geometry. Keep imported objects and the source project'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        from . import project_root
        old=context.scene
        try:
            pair=BlenderBridge.Pair(project_root())
            if b'TRAK' not in pair.chunks:raise ValueError('Open a PC track project')
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        scene=bpy.data.scenes.new('New Course')
        for key in ('gassar_id','gassar_zif','gassar_zig','gassar_native_uv'):
            if key in old:scene[key]=old[key]
        scene['gassar_replace']=True
        scene['gassar_new_course']=True
        scene['gassar_solid']=True
        scene['gassar_full_visibility']=pair.chunks.get(b'PVD4',(0,0))[1]==95940
        copies={}
        for o in old.objects:
            if 'gassar_track' in o or 'gassar_rig' in o:continue
            if 'gassar_part' in o and not o.get('gassar_role'):continue
            if o.type not in ('MESH','CURVE','EMPTY'):continue
            copy=o.copy()
            if o.data:copy.data=o.data.copy()
            scene.collection.objects.link(copy)
            copies[o]=copy
        for o,copy in copies.items():
            if o.parent:
                copy.parent=copies.get(o.parent)
                if not copy.parent:copy.matrix_world=o.matrix_world.copy()
        context.window.scene=scene
        self.report({'INFO'},'New course created. Place waypoints in driving order or select a closed loop.')
        return {'FINISHED'}


def branch_endpoint(context):
    scene=context.scene
    paths=[o for o in scene.objects if o.get('gassar_path')]
    if len(paths)!=1:raise ValueError('Fit one closed main path first')
    obj=paths[0]
    if context.mode=='OBJECT':
        points=TrackBuilder.race_path(context)
        dist=np.linalg.norm(points-scene.cursor.location[:],axis=1)
        if dist.min()>scene.gassar_width:raise ValueError('Move the cursor closer to the main path')
        return points[dist.argmin()]
    if context.edit_object!=obj:raise ValueError('Select a point on the main path in Edit Mode')
    obj.update_from_editmode()
    if obj.type=='MESH':
        selected=[v.co for v in obj.data.vertices if v.select]
    else:
        selected=[p.co.xyz for s in obj.data.splines for p in s.points if p.select]
        selected.extend(p.co for s in obj.data.splines for p in s.bezier_points if p.select_control_point)
    if len(selected)!=1:raise ValueError('Select exactly one main waypoint')
    return np.array(obj.matrix_world @ selected[0])


class GASSAR_OT_draw_branch(bpy.types.Operator):
    bl_idname='gassar.draw_branch'
    bl_label='Draw Alternate Route'
    bl_options={'REGISTER','UNDO'}
    action:StringProperty()

    def execute(self,context):
        scene=context.scene
        drafts=[o for o in scene.objects if o.get('gassar_branch_draft')]
        try:
            if self.action not in {'START','ADD','CONNECT','CANCEL'}:
                raise ValueError('Choose an alternate route action in the GSSAR Map tab')
            if self.action=='START':
                if drafts:
                    raise ValueError('Finish the current alternate route first')
                start=branch_endpoint(context)
                main,_=TrackBuilder.prepare_route(TrackBuilder.game_coords(TrackBuilder.race_path(context)),scene.gassar_auto_route,[])
                if np.argmin(np.linalg.norm(main-TrackBuilder.game_coords(start),axis=1))==0:
                    raise ValueError('Choose a split after the finish waypoint')
                data=bpy.data.curves.new('Alternate route','CURVE')
                data.dimensions='3D'
                spline=data.splines.new('POLY')
                spline.points[0].co=(0,0,0,1)
                obj=bpy.data.objects.new('Alternate route',data)
                obj.location=start
                obj.show_in_front=True
                obj.show_name=True
                obj['gassar_branch_draft']=True
                scene.collection.objects.link(obj)
                return {'FINISHED'}
            if len(drafts)!=1:raise ValueError('Start one alternate route first')
            obj=drafts[0]
            if context.edit_object==obj:raise ValueError('Leave Edit Mode on the alternate curve first')
            if self.action=='CANCEL':
                for collection in list(obj.users_collection):
                    if collection==scene.collection or collection in scene.collection.children_recursive:
                        collection.objects.unlink(obj)
                if not obj.users:bpy.data.objects.remove(obj)
                return {'FINISHED'}
            if len(obj.data.splines)!=1 or obj.data.splines[0].type!='POLY':
                raise ValueError('Keep one open poly spline for the alternate route')
            spline=obj.data.splines[0]
            connect=self.action=='CONNECT'
            target=branch_endpoint(context) if connect else np.array(scene.cursor.location)
            coords=np.array([tuple(obj.matrix_world @ p.co.xyz) for p in spline.points])
            if np.linalg.norm(coords-target,axis=1).min()<1e-5:
                raise ValueError('Choose a different point. Connect directly at the merge without adding it twice.')
            if connect:
                if len(coords)<2:raise ValueError('Add at least one intermediate waypoint at the cursor')
                main,_=TrackBuilder.prepare_route(TrackBuilder.game_coords(TrackBuilder.race_path(context)),scene.gassar_auto_route,[])
                points=TrackBuilder.game_coords(np.vstack((coords,target)))
                if np.argmin(np.linalg.norm(main-points[0],axis=1))>=np.argmin(np.linalg.norm(main-points[-1],axis=1)):
                    raise ValueError('Choose a merge farther along the lap, before the finish')
                branch=TrackBuilder.branch_points(scene,main,points)
                existing=[TrackBuilder.read_branch(context,main,o) for o in scene.objects if o.get('gassar_branch')]
                NativeCourse.navigation(dict(route=main,width=scene.gassar_width,branch=TrackBuilder.combine_branches(existing+[branch]),checkpoints=scene.gassar_checkpoints))
            local=obj.matrix_world.inverted() @ Vector(target)
            spline.points.add(1)
            spline.points[-1].co=(*local,1)
            spline.use_cyclic_u=False
            if connect:
                del obj['gassar_branch_draft']
                obj['gassar_branch']=True
                self.report({'INFO'},f"Connected waypoints {branch['split']+1} and {branch['merge']+1}")
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}


def branch_panel(layout,context):
    scene=context.scene
    draft=next((o for o in scene.objects if o.get('gassar_branch_draft')),None)
    paths=[o for o in scene.objects if o.get('gassar_branch')]
    box=layout.box()
    box.label(text='Alternate route',icon='CURVE_DATA')
    if paths:box.label(text='Separate splits only (experimental)')
    for alt in paths:
        remove=box.operator('gassar.alternate_route',text='Remove: '+alt.name)
        remove.clear=True
        remove.target=alt.name
    box.label(text='Select one main waypoint' if context.mode!='OBJECT' else 'Endpoints snap near the 3D cursor')
    if draft:
        box.label(text='Place intermediate points with the 3D cursor')
        box.label(text=f'{len(draft.data.splines[0].points)-1} intermediate points' if draft.data.splines else 'Empty draft')
    for action,label in [('START','Start Alternate Route'),('ADD','Add Alternate Waypoint'),('CONNECT','Connect to Main Route')]:
        row=box.row()
        row.enabled=(draft is None)==(action=='START')
        row.operator('gassar.draw_branch',text=label).action=action
    if draft:
        box.operator('gassar.draw_branch',text='Cancel Alternate Route').action='CANCEL'
    elif context.mode=='OBJECT':box.operator('gassar.alternate_route')


class GASSAR_OT_branch(bpy.types.Operator):
    bl_idname='gassar.alternate_route'
    bl_label='Use Selected Open Curve as Alternate'
    bl_options={'REGISTER','UNDO'}
    clear: BoolProperty(default=False,options={'SKIP_SAVE'})

    target:StringProperty(options={'SKIP_SAVE'})

    def execute(self,context):
        scene=context.scene
        paths=[o for o in scene.objects if o.get('gassar_branch')]
        if self.clear:
            for o in paths:
                if o.name==self.target or (not self.target and len(paths)==1):del o['gassar_branch']
            return {'FINISHED'}
        obj=context.active_object
        if not obj or obj.type!='CURVE' or obj.get('gassar_path'):
            self.report({'ERROR'},'Select a separate open curve from split to merge')
            return {'CANCELLED'}
        if obj in paths:
            self.report({'INFO'},'Already an alternate route')
            return {'CANCELLED'}
        obj['gassar_branch']=True
        try:
            main,_=TrackBuilder.prepare_route(TrackBuilder.game_coords(TrackBuilder.race_path(context)),scene.gassar_auto_route,[])
            forks=TrackBuilder.alternate_route(context,main)
            NativeCourse.navigation(dict(route=main,width=scene.gassar_width,branch=forks,checkpoints=scene.gassar_checkpoints))
            branch=next(f for f in TrackBuilder.branches(forks) if f['object']==obj.name)
        except Exception as exc:
            del obj['gassar_branch']
            for o in paths:o['gassar_branch']=True
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        obj.show_in_front=True
        self.report({'INFO'},f"Split {branch['split']+1}, merge {branch['merge']+1}, {len(branch['points'])} extra waypoints")
        return {'FINISHED'}


def waypoint_role(obj):
    if obj and obj.type in {'MESH','CURVE'}:
        if obj.get('gassar_path'):return 'Main route'
        if obj.get('gassar_branch'):return 'Alternate route'
        if obj.get('gassar_track')=='Waypoints':return 'PC Waypoints'


class GASSAR_OT_edit_route(bpy.types.Operator):
    bl_idname='gassar.edit_route'
    bl_label='Edit Route Waypoints'
    bl_options={'UNDO'}
    target:StringProperty(options={'SKIP_SAVE'})

    def execute(self,context):
        obj=context.view_layer.objects.get(self.target)
        if not waypoint_role(obj) or obj.hide_select or not obj.is_editable:
            self.report({'ERROR'},'Enable the route collection and allow selection first')
            return {'CANCELLED'}
        obj.hide_viewport=False
        obj.hide_set(False)
        if not obj.visible_get():
            self.report({'ERROR'},'Show the route collection and exit Local View first')
            return {'CANCELLED'}
        if context.mode!='OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        context.view_layer.objects.active=obj
        return bpy.ops.object.mode_set(mode='EDIT')


class GASSAR_OT_physics(bpy.types.Operator):
    bl_idname='gassar.waypoint_physics'
    bl_label='Set Waypoint Physics'
    bl_description='Edit selected outgoing waypoint sections. On and Off preserve unrelated flags. Select finds points with this flag'
    bl_options={'REGISTER','UNDO'}
    value:IntProperty(default=0,options={'SKIP_SAVE'})
    flag:IntProperty(default=0,options={'SKIP_SAVE'})
    enable:BoolProperty(default=True,options={'SKIP_SAVE'})
    select_only:BoolProperty(default=False,options={'SKIP_SAVE'})
    clear_all:BoolProperty(default=False,options={'SKIP_SAVE'})

    def execute(self,context):
        obj=context.edit_object
        native=obj and obj.get('gassar_track')=='Waypoints'
        if not obj or not (native or obj.get('gassar_path') or obj.get('gassar_branch')):
            self.report({'ERROR'},'Edit the main route, connected alternate or PC Waypoints')
            return {'CANCELLED'}
        if not native and self.clear_all:
            if 'gassar_physics' in obj:del obj['gassar_physics']
            return {'FINISHED'}
        if self.value not in TrackBuilder.PHYSICS or (self.flag and self.flag not in NativeCourse.WAYPOINT_FLAGS):return {'CANCELLED'}
        if obj.type=='MESH':
            import bmesh
            bm=bmesh.from_edit_mesh(obj.data)
            bm.verts.index_update()
            points=list(bm.verts)
            layer=bm.verts.layers.int.get('Flags') if native else None
            if native and layer is None:
                self.report({'ERROR'},'Missing native Flags attribute')
                return {'CANCELLED'}
        else:
            points=TrackBuilder.physics_points(obj)
        flags=[p[layer] for p in points] if native else list(obj.get('gassar_physics',[0]*len(points)))
        if len(flags)!=len(points):
            self.report({'ERROR'},'Waypoint count changed. Clear all physics and reassign sections.')
            return {'CANCELLED'}
        if self.select_only:
            if obj.type=='MESH':
                for face in bm.faces:face.select_set(False)
                for edge in bm.edges:edge.select_set(False)
                for p in points:p.select_set(False)
            else:bpy.ops.curve.select_all(action='DESELECT')
            for p,f in zip(points,flags):
                if f&(self.flag or NativeCourse.WAYPOINT_MASK) and not p.hide:
                    if obj.type=='MESH':p.select_set(True)
                    elif hasattr(p,'select_control_point'):p.select_control_point=True
                    else:p.select=True
        else:
            indices=[i for i,p in enumerate(points) if not p.hide and getattr(p,'select_control_point',getattr(p,'select',False))]
            if not indices:
                self.report({'ERROR'},'Select one or more waypoints first')
                return {'CANCELLED'}
            if obj.get('gassar_branch'):
                indices=[i for i in indices if 0<i<len(points)-1]
                if not indices:
                    self.report({'ERROR'},'Set shared endpoints on the main path')
                    return {'CANCELLED'}
            mask=self.flag or 0xe1
            bits=self.value
            if self.flag:
                bits=self.flag if self.enable else 0
                if self.enable and self.flag in (1,32):mask=0x21
                if self.enable and self.flag in (256,512,1024):mask=0x700
            for i in indices:
                flags[i]=(flags[i]&~mask)|bits
                if native:points[i][layer]=flags[i]
            if not native:obj['gassar_physics']=flags
            label=NativeCourse.WAYPOINT_FLAGS[self.flag]+(' enabled' if self.enable else ' disabled') if self.flag else TrackBuilder.PHYSICS[self.value]
            self.report({'INFO'},f'{label} on {len(indices)} waypoints')
        if obj.type=='MESH':bmesh.update_edit_mesh(obj.data,destructive=False)
        return {'FINISHED'}


def physics_panel(layout,obj):
    box=layout.box()
    box.label(text='Waypoint physics (experimental)')
    box.operator('gassar.waypoint_physics',text='Normal grip and gravity').value=0
    box.operator('gassar.waypoint_physics',text='Sticky + Double Gravity').value=65
    box.operator('gassar.waypoint_physics',text='Select all flagged points').select_only=True
    for bit,label in NativeCourse.WAYPOINT_FLAGS.items():
        if bit in (1,2,0x1000000,16):
            box=layout.box()
            box.label(text={1:'Grip and gravity',2:'Recovery and navigation',0x1000000:'Race restrictions',16:'Audio and weather'}[bit])
        row=box.row(align=True)
        row.label(text=label)
        for enabled in (True,False):
            op=row.operator('gassar.waypoint_physics',text='On' if enabled else 'Off')
            op.flag=bit
            op.enable=enabled
        op=row.operator('gassar.waypoint_physics',text='',icon='RESTRICT_SELECT_OFF')
        op.flag=bit
        op.select_only=True
    box=layout.box()
    if obj.get('gassar_branch'):box.label(text='Set shared endpoints on main route')
    if 'gassar_physics' in obj:
        box.label(text=f"{sum(bool(f) for f in obj['gassar_physics'])} marked control points")
        box.operator('gassar.waypoint_physics',text='Clear all physics on path').clear_all=True


class GASSAR_OT_resample(bpy.types.Operator):
    bl_idname='gassar.auto_waypoints'
    bl_label='Auto Space Waypoints'
    bl_description='Generate a closed editable route from the fitted path or selected edge loop. Keeps the source object'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        scene=context.scene
        try:
            if context.mode!='OBJECT':raise ValueError('Switch to Object Mode first')
            source=next((o for o in scene.objects if o.get('gassar_path')),None)
            if source:
                points=TrackBuilder.race_path(context)
            else:
                source=context.active_object
                if not source or source.type not in ('MESH','CURVE'):raise ValueError('Select a closed edge loop or curve')
                points=TrackBuilder.path_points(source,context)
            sample,length=TrackBuilder.sampler(points)
            count=max(8,int(np.ceil(length/scene.gassar_spacing)))
            if count>65535:raise ValueError('Increase waypoint spacing')
            points=sample(np.arange(count)/count)
            for _ in range(scene.gassar_smoothing):
                points=(np.roll(points,1,0)+2*points+np.roll(points,-1,0))*.25
            sample,length=TrackBuilder.sampler(points)
            points=sample(np.arange(count)/count)
            if scene.gassar_reverse:points=points[(-np.arange(count))%count]
            flags=TrackBuilder.physics_for(source,TrackBuilder.game_coords(points)) if 'gassar_physics' in source else None
            widths=TrackBuilder.physics_for(source,TrackBuilder.game_coords(points),'gassar_widths') if 'gassar_widths' in source else None
            data=bpy.data.curves.new('Even waypoints','CURVE')
            data.dimensions='3D'
            spline=data.splines.new('POLY')
            spline.points.add(count-1)
            spline.points.foreach_set('co',np.column_stack([points,np.ones(count)]).astype('f').ravel())
            spline.use_cyclic_u=True
            obj=bpy.data.objects.new('Even waypoints',data)
            scene.collection.objects.link(obj)
            obj['gassar_path']=True
            obj.show_in_front=True
            if flags is not None:obj['gassar_physics']=flags
            if widths is not None:obj['gassar_widths']=widths
            if 'gassar_path' in source:del source['gassar_path']
            if source.type=='MESH':source['gassar_role']='IGNORE'
            source.hide_set(True)
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            context.view_layer.objects.active=obj
            scene['gassar_route_length']=length
            self.report({'INFO'},f'{count} waypoints. Previous loop hidden in Outliner.')
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}


class GASSAR_OT_waypoint(bpy.types.Operator):
    bl_idname='gassar.add_waypoint'
    bl_label='Add Waypoint at Cursor'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        scene=context.scene
        if any(o.get('gassar_branch_draft') for o in scene.objects):
            self.report({'ERROR'},'Use Add Alternate Waypoint while drawing a branch')
            return {'CANCELLED'}
        obj=next((o for o in scene.objects if o.type=='CURVE' and o.get('gassar_path')),None)
        if obj is None:
            data=bpy.data.curves.new('Course path','CURVE')
            data.dimensions='3D'
            spline=data.splines.new('POLY')
            obj=bpy.data.objects.new('Course path',data)
            scene.collection.objects.link(obj)
            obj['gassar_path']=True
            obj.show_in_front=True
        else:
            if len(obj.data.splines)!=1 or obj.data.splines[0].type!='POLY':
                self.report({'ERROR'},'Use one poly spline for the course path')
                return {'CANCELLED'}
            spline=obj.data.splines[0]
            if any((obj.matrix_world @ p.co.xyz-scene.cursor.location).length<1e-5 for p in spline.points):
                self.report({'ERROR'},'Move the cursor first. The last point connects to the first automatically.')
                return {'CANCELLED'}
            spline.points.add(1)
        spline.points[-1].co=(*(obj.matrix_world.inverted_safe() @ scene.cursor.location),1)
        spline.use_cyclic_u=len(spline.points)>=3
        for o in context.selected_objects:o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active=obj
        if 'gassar_route_length' in scene:del scene['gassar_route_length']
        self.report({'INFO'},f'{len(spline.points)} control points. Fit the route when finished.')
        return {'FINISHED'}


def surface_label(role):
    if role not in TrackBuilder.GROUND_PRESETS:return role
    name,speed,_,_,seen=TrackBuilder.GROUND_PRESETS[role]
    label=name.replace('_',' ')
    if speed is not None:label+=f' ({speed:.2f}x)'
    return label if seen else label+' *'


def nearest_ground(role,slowdown,lock):
    presets=TrackBuilder.GROUND_PRESETS
    event=presets[role][3]
    options=[k for k,(_,speed,_,audio,seen) in presets.items()
             if speed is not None and (seen or k==role) and (not lock or audio==event)]
    if not options:return None
    def rank(k):
        name,speed,_,audio,_=presets[k]
        family=set(presets[role][0].split('_'))-{'track','offtrack'}
        return (abs(round(100*speed)-(100-slowdown)),k!=role,audio!=event,
                not family.intersection(name.split('_')))
    return min(options,key=rank)


# Explicit ground events in the PC definitions plus named AllSurfaces audio
# entries. A surface identifier alone does not establish an audio event.
GROUND_AUDIO=[
    ('ORIGINAL','Original surface audio','Keep the audio setting from the source file'),
    ('track_asphalt','Asphalt (recommended)','Use the same audio event as the standard road'),
    ('track_sand','Sand'),('track_grass','Grass'),('track_long_grass','Long grass'),
    ('track_wet_sand','Wet sand'),('offtrack_sand_water','Sand in water'),
    ('track_ice','Ice'),('track_hard_snow','Hard snow'),('track_deep_snow','Deep snow'),
    ('track_stone','Stone'),('offtrack_stone_water','Stone in water'),
    ('track_stone_crumbling','Crumbling stone'),('track_castle_cobbles','Castle cobbles'),
    ('track_wooden_boards','Wooden boards'),('track_rickety_wooden_boards','Rickety boards'),
    ('track_carpet','Carpet'),('track_metal','Metal'),('track_mud','Mud'),
]
GROUND_AUDIO=[(item[0],item[1],item[-1] if len(item)==3 else item[0]) for item in GROUND_AUDIO]


def tune_definition(raw,name,slowdown=None,audio='ORIGINAL'):
    import re
    # Latin-1 round trips arbitrary bytes, including comments and CRLF.
    text=raw.decode('latin1')
    pattern=r'(?ms)^[ \t]*'+re.escape(name)+r'\s*\{(.*?)^[ \t]*\}'
    matches=list(re.finditer(pattern,text))
    if len(matches)!=1:raise ValueError('Expected one definition for '+name)
    m=matches[0]
    body=m[1]
    newline='\r\n' if '\r\n' in body else '\n'
    changes={}
    if slowdown is not None:changes['g_speed']=f'{(100-slowdown)/100:.2f}'
    if audio not in {item[0] for item in GROUND_AUDIO}:raise ValueError('Unknown surface audio event')
    if audio!='ORIGINAL':changes['g_audioEventName']=audio
    for key,value in changes.items():
        body,count=re.subn(r'(?m)^([ \t]*'+key+r'[ \t]+)\S+',lambda x:x[1]+value,body)
        if count>1:raise ValueError('Duplicate '+key)
        if not count:body+=newline+'\t'+key+' '+value+newline
    return (text[:m.start(1)]+body+text[m.end(1):]).encode('latin1')


class GASSAR_OT_surface_copy(bpy.types.Operator,ExportHelper):
    bl_idname='gassar.surface_copy'
    bl_label='Export Surface Definition Copy'
    filename_ext='.def'
    filter_glob:StringProperty(default='*.def',options={'HIDDEN'})

    def execute(self,context):
        from pathlib import Path
        s=context.scene
        try:
            role=context.active_object.get('gassar_role')
            name=TrackBuilder.GROUND_PRESETS[role][0]
            source=Path(bpy.path.abspath(s.gassar_surface_source))
            slowdown=s.gassar_slowdown if s.gassar_override_speed else None
            data=tune_definition(source.read_bytes(),name,slowdown,s.gassar_audio_override)
            with open(self.filepath,'xb') as out:out.write(data)
        except FileExistsError:
            self.report({'ERROR'},'Choose a new file. Existing definitions are protected.')
            return {'CANCELLED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        self.report({'INFO'},'Saved separate definition for '+name)
        return {'FINISHED'}


class GASSAR_MT_ground(bpy.types.Menu):
    bl_label='Ground surface'
    bl_idname='GASSAR_MT_ground'

    def draw(self,context):
        self.layout.label(text='* Definition only, unseen in scanned PC tracks')
        row=self.layout.row()
        for i,role in enumerate(sorted(TrackBuilder.GROUND_PRESETS,key=surface_label)):
            if i%17==0:col=row.column()
            col.operator('gassar.tag',text=surface_label(role)).role=role


class GASSAR_OT_reset_zone(bpy.types.Operator):
    bl_idname='gassar.reset_zone'
    bl_label='Add Reset Zone at Cursor'
    bl_description='Place reset surfaces at the cursor. Scale across the shortcut and keep clear of the legal road'
    bl_options={'REGISTER','UNDO'}
    shape: EnumProperty(name='Shape',items=[('BOX','Box','Six reset faces'),('FLOOR','Floor','Catch falls from above')])

    @classmethod
    def poll(cls,context):
        return context.mode=='OBJECT' and bool(context.scene.get('gassar_scratch'))

    def execute(self,context):
        scene=context.scene
        create=bpy.ops.mesh.primitive_cube_add if self.shape=='BOX' else bpy.ops.mesh.primitive_plane_add
        create(size=scene.gassar_width,location=scene.cursor.location,align='WORLD',enter_editmode=False)
        obj=context.object
        obj.name='Gassar Reset '+self.shape.title()
        obj['gassar_role']='RESET'
        obj.display_type='WIRE'
        obj.hide_render=True
        obj.show_name=True
        return {'FINISHED'}


class GASSAR_OT_tag(bpy.types.Operator):
    bl_idname='gassar.tag'
    bl_label='Assign Track Role'
    bl_options={'REGISTER','UNDO'}
    role: StringProperty()

    def execute(self,context):
        objects=[o for o in context.selected_objects if o.type=='MESH' and 'gassar_track' not in o]
        if not objects:
            self.report({'ERROR'},'Select an imported mesh or a duplicate')
            return {'CANCELLED'}
        for obj in objects:
            obj['gassar_role']=self.role
            obj['gassar_material']=context.scene.gassar_slot.strip()
            if context.scene.get(preview.TAG):preview.water(obj,True)
        self.report({'INFO'},f'{len(objects)} meshes assigned to {self.role}')
        return {'FINISHED'}


class GASSAR_OT_route(bpy.types.Operator):
    bl_idname='gassar.route'
    bl_label='Fit Route to Loop'
    bl_options={'REGISTER','UNDO'}
    make_road: BoolProperty(default=False)

    def execute(self,context):
        from . import project_root
        obj=context.active_object
        if not obj or obj.type not in ('CURVE','MESH') or 'gassar_track' in obj or 'gassar_part' in obj:
            self.report({'ERROR'},'Select a new cyclic curve or closed mesh edge loop')
            return {'CANCELLED'}
        scene=context.scene
        try:
            path=TrackBuilder.path_points(obj,context)
            width=scene.gassar_width
            _,length=TrackBuilder.sampler(path)
            if scene.get('gassar_scratch'):
                n=len(path)
                scene['gassar_route_length']=float(length)
            else:
                pair=BlenderBridge.Pair(project_root())
                TrackBridge.export_track(pair,missing_only=True)
                n=TrackBuilder.fit_route(pair,scene,path,width)
            for other in scene.objects:
                if 'gassar_path' in other:del other['gassar_path']
            obj['gassar_path']=True
            if obj.type=='MESH':obj['gassar_role']='IGNORE'
            if self.make_road:
                tangent=TrackBuilder.unit(np.roll(path,-1,axis=0)-np.roll(path,1,axis=0))
                side=TrackBuilder.unit(np.cross(tangent,[0.,0.,1.]))*width/2
                vertices=np.stack([path-side,path+side],axis=1).reshape(-1,3)
                total=len(vertices)
                quads=[(i,i+1,(i+3)%total,(i+2)%total) for i in range(0,total,2)]
                mesh=bpy.data.meshes.new('Custom road')
                mesh.from_pydata(vertices.tolist(),[],quads)
                mesh.update()
                uv=mesh.uv_layers.new(name='UVMap')
                for i in range(len(path)):
                    for j,xy in enumerate(((0,i),(1,i),(1,i+1),(0,i+1))):
                        uv.data[4*i+j].uv=xy
                road=bpy.data.objects.new('Custom road',mesh)
                scene.collection.objects.link(road)
                road['gassar_role']='ROAD'
                road['gassar_material']=scene.gassar_slot.strip()
                obj.select_set(False)
                road.select_set(True)
                context.view_layer.objects.active=road
            self.report({'INFO'},f'Closed loop with {n} points, length {length:.1f}' if scene.get('gassar_scratch') else f'Fitted {n} waypoints, racing lines and placements')
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}


def show_race_model(obj):
    from pathlib import Path
    kind=obj['gassar_race_object']
    model=next((c for c in bpy.data.collections if c.get('gassar_model')==kind),None)
    if model is None:
        path=Path(__file__).with_name('RaceModels.blend')
        if not path.is_file():return False
        with bpy.data.libraries.load(str(path),link=False) as (src,dst):
            dst.collections=['Gassar '+kind]
        model=dst.collections[0]
        if model is None:return False
    # Only the empty is linked into the course, so export still emits one locator.
    obj.instance_type='COLLECTION'
    obj.instance_collection=model
    obj.empty_display_type='PLAIN_AXES'
    obj.empty_display_size=.3
    obj.show_name=False
    return True


class GASSAR_OT_show_models(bpy.types.Operator):
    bl_idname='gassar.show_models'
    bl_label='Show Models on Existing Markers'
    bl_options={'UNDO'}

    def execute(self,context):
        count=0
        for obj in context.scene.objects:
            if obj.type=='EMPTY' and obj.get('gassar_race_object') in NativeCourse.RACE_OBJECTS:
                if not show_race_model(obj):
                    self.report({'ERROR'},'This build has no local RaceModels.blend library')
                    return {'CANCELLED'}
                count+=1
        self.report({'INFO'},f'Showing {count} race models')
        return {'FINISHED'}


class GASSAR_OT_race_object(bpy.types.Operator):
    bl_idname='gassar.race_object'
    bl_label='Place Race Object at Cursor'
    bl_options={'REGISTER','UNDO'}
    kind: StringProperty()

    def execute(self,context):
        scene=context.scene
        if context.mode!='OBJECT' or not scene.get('gassar_scratch'):return {'CANCELLED'}
        obj=bpy.data.objects.new(NativeCourse.RACE_OBJECTS[self.kind],None)
        scene.collection.objects.link(obj)
        obj['gassar_race_object']=self.kind
        obj.empty_display_type={'Gadgets':'CUBE','Zipper':'ARROWS','Sunflower':'SPHERE'}[self.kind]
        obj.empty_display_size=2 if self.kind=='Zipper' else 1
        obj.show_name=True
        show_race_model(obj)
        obj.matrix_world=scene.cursor.matrix
        for other in context.selected_objects:other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active=obj
        return {'FINISHED'}


class GASSAR_OT_item(bpy.types.Operator):
    bl_idname='gassar.place_item'
    bl_label='Move Item Box to Cursor'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        scene=context.scene
        obj=next((o for o in scene.objects if o.get('gassar_track')=='Locators'),None)
        if not obj or 'Tree hash' not in obj.data.attributes:
            self.report({'ERROR'},'This track has no locator data')
            return {'CANCELLED'}
        ids=[i for i,x in enumerate(obj.data.attributes['Tree hash'].data) if x.value==1518607642]
        if not ids or scene.gassar_item>=len(ids):
            self.report({'ERROR'},f'This template has {len(ids)} item box locators, starting at index 0')
            return {'CANCELLED'}
        v=obj.data.vertices[ids[scene.gassar_item]]
        v.co=obj.matrix_world.inverted_safe() @ scene.cursor.location
        obj.data.update()
        obj.hide_set(False)
        scene.gassar_item=(scene.gassar_item+1)%len(ids)
        self.report({'INFO'},f'Moved locator {v.index}. Advanced to the next item box.')
        return {'FINISHED'}


class GASSAR_OT_soft_light(bpy.types.Operator):
    bl_idname='gassar.soft_light'
    bl_label='Apply soft daylight'
    bl_description='Set exposure, daylight, cloud sky fallback, compact local shadows and ambient occlusion'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=context.scene
        s.gassar_native_shadows=s.gassar_shadow_proxy=s.gassar_local_shadows=True
        s.gassar_shadow_offset=s.gassar_shadow_grid=0
        s.gassar_cloud_sky=True
        s.gassar_night=False
        s.gassar_daylight_strength=.85
        s.gassar_exposure=-.95
        s.gassar_sky_ev=-1.25
        s.gassar_ambient=.32
        if s.get(preview.TAG):preview.sync(s)
        return {'FINISHED'}


class GASSAR_OT_night(bpy.types.Operator):
    bl_idname='gassar.night'
    bl_label='Apply city night'
    bl_description='Dim directional lighting, darken the course and use a night sky fallback with baked emission'
    bl_options={'REGISTER','UNDO'}
    def execute(self,context):
        s=context.scene
        s.gassar_native_shadows=s.gassar_local_shadows=True
        s.gassar_cloud_sky=s.gassar_night=True
        s.gassar_sea_sky=False
        s.gassar_opacity=True
        s.gassar_daylight_strength=.18
        s.gassar_exposure=-3.5
        s.gassar_sky_ev=-1.
        s.gassar_ambient=.15
        if s.get(preview.TAG):preview.sync(s)
        return {'FINISHED'}


class GASSAR_PT_builder(bpy.types.Panel):
    bl_idname='GASSAR_PT_builder'
    bl_label='Track Builder'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='GSSAR Map'

    def draw(self,context):
        layout=self.layout
        scene=context.scene
        layout.operator('wm.url_open',text='Help - Quick Manual',icon='HELP').url=MANUAL_URL
        if scene.gassar_map_project:
            layout.label(text='TSO reference scene',icon='INFO')
            layout.label(text='Return to your main scene for map editing.')
            return
        scratch=scene.get('gassar_scratch')
        editing=context.mode in ('EDIT_CURVE','EDIT_MESH')
        def waypoint_settings():
            obj=context.edit_object
            routes=[o for o in scene.objects if waypoint_role(o)]
            if routes or editing:
                box=section(layout,'flags','Waypoint Flags',not editing)
                if box:
                    if editing:
                        box.label(text='Editing '+obj.name)
                        if not waypoint_role(obj):
                            box.label(text='Choose a route below' if routes else 'No waypoint route found')
                    for route in routes:
                        if route!=obj:
                            box.operator('gassar.edit_route',text='Edit '+waypoint_role(route)+' ('+route.name+')').target=route.name
        if editing:
            obj=context.edit_object
            waypoint_settings()
            if scratch and context.mode=='EDIT_MESH' and not waypoint_role(obj):
                if scene.gassar_route_collision:
                    layout.label(text='Route collision is on',icon='INFO')
                    layout.prop(scene,'gassar_route_collision')
                else:
                    layout.operator('gassar.drift_guide')
            if waypoint_role(obj):
                physics_panel(layout,obj)
            if scratch:
                branch_panel(layout,context)
            return
        layout.enabled=context.mode=='OBJECT'
        if scratch:
            layout.label(text='Standalone course',icon='CURVE_DATA')
        elif not scene.get('gassar_id'):
            if context.mode=='OBJECT':waypoint_settings()
            layout.operator('gassar.scratch',icon='ADD')
            layout.operator('gassar.scratch',text='Use Current Scene').current=True
            return
        else:
            if scene.get('gassar_new_course'):
                layout.label(text='New course • template geometry excluded')
            else:
                layout.operator('gassar.new_course',icon='ADD')
                layout.prop(scene,'gassar_replace',text='Replace original course')
            layout.label(text='Uses template items and game data' if scene.gassar_replace else 'Adds meshes to the original course')
            if scene.gassar_replace:
                layout.prop(scene,'gassar_solid')
                if scene.gassar_solid:
                    layout.label(text='Solid colors only ? no sky or DDS files')
                else:layout.prop(scene,'gassar_keep_sky')
            if scene.gassar_replace:layout.prop(scene,'gassar_full_visibility')
        obj=context.active_object
        box=section(layout,'route','01  Route & Waypoints',True)
        if box:
            box.label(text='Closed path',icon='CURVE_DATA')
            if not any(o.get('gassar_branch_draft') for o in scene.objects):
                box.operator('gassar.add_waypoint',icon='ADD')
            box.label(text='Place 3+ points, then fit the loop')
            box.prop(scene,'gassar_width')
            box.prop(scene,'gassar_reverse')
            box.operator('gassar.route',text='Fit Route to Loop').make_road=False
            box.operator('gassar.route',text='Create Road and Fit Route').make_road=True
            if scratch:
                box.prop(scene,'gassar_spacing')
                box.prop(scene,'gassar_auto_route')
                box.prop(scene,'gassar_smoothing')
                box.operator('gassar.auto_waypoints')
                branch_panel(box,context)
        if context.mode=='OBJECT':waypoint_settings()
        box=section(layout,'surfaces','02  Surfaces',True)
        if box:
            box.label(text='Selected meshes',icon='MESH_DATA')
            obj=context.active_object
            if obj and obj.type=='MESH':
                box.label(text='Role: '+surface_label(obj.get('gassar_role','Original' if obj.get('gassar_part') else 'Scenery')))
            if not scratch:box.prop(scene,'gassar_slot',text='Material')
            for row in ((('ROAD','Road'),('WALL','Barrier')),(('VISUAL','Scenery'),('SAND','Sand')),
                        (('COLLISION','Collision only'),('IGNORE','Ignore'))):
                line=box.row(align=True)
                for role,label in row:line.operator('gassar.tag',text=label).role=role
            box.menu('GASSAR_MT_ground',text='Ground surface / slowdown')
            if scratch:
                options=section(box,'material_options','Material export settings',icon='SETTINGS')
                if options:
                    options.prop(scene,'gassar_opacity')
                    options.prop(scene,'gassar_source_normals')
                    if obj and obj.type=='MESH' and obj.active_material:
                        options.label(text='Material: '+obj.active_material.name)
                        options.prop(obj.active_material,'gassar_black_tint')
            from . import material_preview, material_effects
            effects=box.box()
            effects.label(text='Material Effects and Texture Motion',icon='MATERIAL')
            if obj and obj.type=='MESH' and obj.active_material:
                mat=obj.active_material
                effects.label(text=mat.name)
                material_effects.draw_effects(effects,context,mat)
            else:
                effects.label(text='Select a mesh with a material.')
                material_preview.controls(effects,obj,None)

            role=obj.get('gassar_role') if obj and obj.type=='MESH' else None
            if role in TrackBuilder.GROUND_PRESETS:
                name,speed,_,audio,_=TrackBuilder.GROUND_PRESETS[role]
                box.label(text='Audio event: '+audio)
                box.prop(scene,'gassar_slowdown',slider=True)
                box.prop(scene,'gassar_lock_audio')
                target=nearest_ground(role,scene.gassar_slowdown,scene.gassar_lock_audio)
                if target:
                    box.label(text='Nearest: '+surface_label(target))
                    if TrackBuilder.GROUND_PRESETS[target][3]!=audio:
                        box.label(text='Changes surface audio',icon='INFO')
                    box.operator('gassar.tag',text='Apply preset to selected meshes').role=target
                else:box.label(text='No matching speed preset')
                box.prop(scene,'gassar_exact_surface')
                if scene.gassar_exact_surface:
                    box.label(text='Editing '+name)
                    box.label(text='Global across tracks when installed',icon='ERROR')
                    box.prop(scene,'gassar_surface_source')
                    box.prop(scene,'gassar_audio_override')
                    box.prop(scene,'gassar_override_speed')
                    if scene.gassar_override_speed:
                        box.label(text=f'Speed {(100-scene.gassar_slowdown)/100:.2f}x')
                    else:box.label(text='Source speed preserved')
                    box.operator('gassar.surface_copy',text='Export separate .def copy')
            if scratch and scene.gassar_route_collision:
                box.label(text='Route collision overrides surfaces',icon='INFO')
            if scratch:
                box.operator('gassar.tag',text='Sky dome (opaque)').role='SKY'
                box.operator('gassar.tag',text='Barrier collision only').role='WALL_COLLISION'
                box.operator('gassar.tag',text='Shadow only (native)').role='SHADOW_ONLY'
                if obj and obj.type=='MESH' and obj.get('gassar_role')!='SHADOW_ONLY':
                    box.prop(obj,'visible_shadow',text='Cast shadows')
                    if obj.visible_shadow and obj.get('gassar_role') in TrackBuilder.GROUND_PRESETS:
                        box.prop(obj,'gssar_road_shadow')
                        if obj.gssar_road_shadow!='FULL':
                            box.prop(obj,'gssar_road_recess')
                            if not scene.gassar_native_shadows:box.label(text='Enable Native PC shadows in 07',icon='INFO')
                    if scenery.visual(obj):
                        box.prop(obj,'gassar_motion')
                        if obj.gassar_motion!='STATIC':
                            box.label(text='Animation sampled at 30 fps',icon='INFO')
        if not scratch:clips.draw(layout,scene)
        if scratch:
            box=section(layout,'collision','03  Collision & Recovery',True)
            if box:
                box.prop(scene,'gassar_auto_reset')
                if scene.gassar_auto_reset:
                    box.prop(scene,'gassar_reset_drop')
                    box.label(text='Automatic recovery is experimental',icon='INFO')
                box.label(text='Manual out-of-bounds')
                row=box.row(align=True)
                row.operator('gassar.reset_zone',text='Add Box').shape='BOX'
                row.operator('gassar.reset_zone',text='Add Floor').shape='FLOOR'
                box.operator('gassar.tag',text='Use Selected as Reset Surface').role='RESET'
                box.prop(scene,'gassar_collision32')
                if scene.gassar_collision32:box.label(text='Full detail for preview and source only',icon='INFO')
                box.prop(scene,'gassar_clean_roads')
                box.prop(scene,'gassar_route_collision')
                if not scene.gassar_collision32:
                    box.prop(scene,'gassar_wall_angle')
                    if scene.gassar_wall_angle:
                        box.label(text='Experimental, test both sides in race direction',icon='INFO')
                if not scene.gassar_route_collision:
                    box.label(text='Shape Drift Guide in mesh Edit Mode',icon='INFO')
                    if not scene.gassar_collision32:box.prop(scene,'gassar_reduce_walls')
                    box.prop(scene,'gassar_resolve_ground')
                    box.prop(scene,'gassar_smooth_grass')
                if scene.gassar_route_collision:
                    box.prop(scene,'gassar_wall_height')
                    box.label(text='Keeps only reset meshes',icon='INFO')
            box=section(layout,'grid','04  Grid & Checkpoints',True)
            if box:
                box.operator('gassar.set_start',icon='CURSOR')
                row=box.row(align=True)
                row.operator('gassar.preview_grid',text='Grid & AI Splits').clear=False
                row.operator('gassar.preview_grid',text='Clear Grid Preview').clear=True
                box.operator('gassar.edit_grid')
                box.prop(scene,'gassar_custom_grid')
                if scene.gassar_custom_grid:
                    box.label(text='Move or rotate Grid 1–8 in Object Mode')
                    box.operator('gassar.snap_grid')
                box.prop(scene,'gassar_checkpoints')
                box.prop(scene,'gassar_cpu_drift')
                box.prop(scene,'gassar_ai_pavement')
                if scene.gassar_cpu_drift:
                    box.prop(scene,'gassar_manual_drift')
                    if scene.gassar_manual_drift:
                        box.operator('gassar.drift_marker',text='Add Drift at Cursor').convert=False
                        box.label(text='Move G / Duplicate Shift+D / Delete X')
                    else:
                        box.prop(scene,'gassar_cpu_drift_angle')
                        box.operator('gassar.drift_marker',text='Make Auto Drifts Editable').convert=True
                    box.label(text='Refresh Grid & AI Splits to inspect')
                box.prop(scene,'gassar_fit_progress')
                if scene.gassar_fit_progress:
                    box.prop(scene,'gassar_progress_limit')
                    box.label(text='Check hairpins and crossings',icon='INFO')
            box=section(layout,'race','05  Race Objects',True)
            if box:
                box.label(text='Place pickups, boost pads and flowers')
                sources.draw(box,scene,False)
                for kind,label in NativeCourse.RACE_OBJECTS.items():
                    box.operator('gassar.race_object',text='Add '+label+' at Cursor').kind=kind
                box.operator('gassar.show_models')
                box.label(text='Material Preview shows textures')
                box.label(text='Move, rotate or duplicate. Keep scale 1.')
            area=section(layout,'environment','06  Sky & Water',True)
            if area:
                sources.draw(area,scene,True)
                box=section(area,'sky','Sky & reflections',True,icon='WORLD')
                if box:
                    from . import skybox
                    skybox.draw(box,scene,obj)
                    if scene.gssar_sky_source=='AUTO':box.prop(scene,'gassar_sea_sky')
                    if not scene.gassar_sea_sky and scene.gssar_sky_source=='AUTO':
                        box.prop(scene,'gassar_cloud_sky')
                        if scene.gassar_cloud_sky:box.prop(scene,'gassar_sky_ev')
                area.label(text='Assign selected plane',icon='MESH_PLANE')
                row=area.row(align=True)
                row.operator('gassar.tag',text='Ocean').role='OCEAN'
                row.operator('gassar.tag',text='Pool').role='POOL'
                if any(o.get('gassar_role')=='POOL' for o in scene.objects):
                    area.label(text='Presets for all pools',icon='PRESET')
                    grid=area.grid_flow(columns=2,align=True)
                    for key,style in POOL_STYLES.items():
                        grid.operator('gassar.pool_style',text=style[0]).action=key
                    box=section(area,'pool_shader','Tint & opacity',False,icon='COLOR')
                    if box:
                        row=box.row(align=True)
                        row.operator('gassar.pool_style',text='Night Lagoon').action='NIGHT'
                        row.operator('gassar.pool_style',text='Original').action='ORIGINAL'
                        box.prop(scene,'gassar_pool_tint')
                        box.prop(scene,'gassar_pool_brightness',slider=True)
                        box.prop(scene,'gassar_pool_alpha',slider=True)
                        box.label(text='Shader tint appears in game',icon='INFO')
                    box=section(area,'pool_motion','Waves & motion',icon='MOD_WAVE')
                    if box:
                        box.prop(scene,'gassar_pool_ripples')
                        box.prop(scene,'gassar_pool_tile',text='Wave size')
                        box.prop(scene,'gassar_pool_speed')
                        if scene.gassar_pool_speed:
                            box.prop(scene,'gassar_pool_direction')
                            box.label(text='Experimental motion in game only')
                            if not scene.gassar_pool_ripples:box.label(text='Raise ripple strength to see motion')
                        box.prop(scene,'gassar_pool_subdivide')
                    box=section(area,'pool_reflections','Pool reflections',icon='TEXTURE')
                    if box:
                        box.label(text='Place cursor above water',icon='PIVOT_CURSOR')
                        box.operator('gassar.capture_pool',icon='CAMERA_DATA')
                        box.prop(scene,'gassar_pool_capture',text='Cubemap')
                        row=box.row(align=True)
                        row.operator('gassar.pool_style',text='Lagoon').action='LAGOON'
                        row.operator('gassar.pool_style',text='Turquoise').action='TURQUOISE'
                        row.operator('gassar.pool_style',text='Reset').action='RESET'
                        box.prop(scene,'gassar_pool_strength',slider=True)
                        color=box.row()
                        color.enabled=scene.gassar_pool_strength<1
                        color.prop(scene,'gassar_pool_color',text='Mix color')
                        if not color.enabled:box.label(text='Lower reflection to mix color',icon='INFO')
                        box.prop(scene,'gassar_pool_saturation',slider=True)
                        box.prop(scene,'gassar_pool_lagoon')
                        box.operator('gassar.pool_style',text='Preview Cubemap',icon='IMAGE_DATA').action='PREVIEW'
                        box.label(text='Shift F5 returns to 3D View')
            area=section(layout,'lights','07  Lighting & Shadows',True)
            if area:
                box=section(area,'lighting','Track lighting',False,icon='LIGHT_SUN')
                if box:
                    box.operator('gassar.soft_light')
                    box.operator('gassar.night')
                    box.prop(scene,'gassar_night')
                    if not scene.gassar_native_shadows:box.prop(scene,'gassar_daylight')
                    if scene.gassar_daylight or scene.gassar_native_shadows:
                        box.prop(scene,'gassar_daylight_strength')
                    box.prop(scene,'gassar_exposure')
                    box.prop(scene,'gassar_ambient')
                    box.prop(scene,'gassar_sea_lighting')
                box=section(area,'lamps','Track lamps',True,icon='LIGHT_POINT')
                if box:
                    draw_track_lamps(box,context)
                box=section(area,'shadows','Shadows',True,icon='SHADING_SOLID')
                if box:
                    box.prop(scene,'gassar_native_shadows',text='Native PC shadows')
                    if scene.gassar_native_shadows:
                        box.prop(scene,'gassar_shadow_details',toggle=True)
                        if scene.gassar_shadow_details:
                            box.prop(scene,'gassar_shadow_proxy',text='Compact shadow proxies')
                            box.prop(scene,'gassar_local_shadows',text='Local shadow groups')
                            box.prop(scene,'gassar_shadow_grid')
                            box.prop(scene,'gassar_shadow_offset')
                            box.label(text='Directional lights on, shadow bake off')
                    else:box.prop(scene,'gassar_bake_shadow')
                box=section(area,'light_preview','Viewport preview',True,icon='HIDE_OFF')
                if box:
                    flat=context.space_data.as_pointer() in preview._flat_views if context.area and context.area.type=='VIEW_3D' else False
                    if flat:box.operator('gassar.flat_view',text='Restore View')
                    else:
                        box.operator('gassar.flat_view',text='Fixed Studio Lighting',icon='LIGHT_SUN').studio=True
                        box.operator('gassar.flat_view',text='Unlit Textures',icon='TEXTURE').studio=False
                    box.prop(scene,'gassar_preview_ev')
                    box.prop(scene,'gassar_preview_shadows')
                    box.prop(scene,'gassar_hide_copies')
                    enabled=bool(scene.get(preview.TAG))
                    nav=context.area and context.area.type=='VIEW_3D' and (scene.session_uid,context.space_data.as_pointer()) in preview._navigation_views
                    box.operator('gassar.navigation_view',text='Restore Previous View' if nav else 'Stable View (Keep Lights)')
                    box.operator('gassar.preview_light',text='Stable Preview',icon='LIGHT_SUN').stable=True
                    box.operator('gassar.preview_light',text='Refresh Preview' if enabled else 'Preview Lighting')
                    if enabled:box.operator('gassar.preview_light',text='Remove Preview Lighting').remove=True
            scenery.draw(layout,context)
            box=section(layout,'particles','09  Particles',True)
            if box:
                from . import particles
                particles.draw(box,context)
            box=section(layout,'weather','10  Weather & Atmosphere',True)
            if box:
                from . import weather
                weather.draw(box,scene)
            box=section(layout,'map_export','11  Checks & Export',False)
            if box:
                box.label(text='Preflight checks',icon='CHECKMARK')
                box.operator('gassar.texture_issues',icon='IMAGE_DATA')
                box.operator('gassar.check_course',text='Quick Route Check',icon='CURVE_DATA').route_only=True
                box.operator('gassar.check_course',icon='CHECKMARK').route_only=False
                box.separator()
                box.label(text='PC export',icon='EXPORT')
                if scene.gssar_weather.enabled:box.label(text='Keep atmosphere JSON with ZIF',icon='INFO')
                native=box.column(align=True)
                native.enabled=not scene.gassar_collision32
                if scene.gassar_collision32:box.label(text='32-bit source only. PC requires 16-bit.',icon='INFO')
                native.operator('gassar.native_course',text='Export CPU Race (5 files)' if scene.gssar_weather.enabled else 'Export CPU Race (4 files)',icon='EXPORT').cpu_race=True
                native.operator('gassar.native_course',text='Export Standalone ZIF + ZIG',icon='EXPORT').cpu_race=False
                box.operator('gassar.package',icon='EXPORT')
                box.label(text='Old ghosts can conflict with new layouts',icon='INFO')
            return
        box=layout.box()
        box.prop(scene,'gassar_item')
        box.operator('gassar.place_item')
        layout.operator('export_scene.gassar_pc',icon='EXPORT')


class GASSAR_OT_pool_capture(bpy.types.Operator):
    bl_idname='gassar.capture_pool'
    bl_label='Capture Pool Reflection'
    bl_description='Bake visible track meshes around the 3D cursor for all Pool surfaces'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        from .Environment import capture_pool
        try:capture_pool(context)
        except (ValueError,RuntimeError) as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        self.report({'INFO'},'Pool reflection packed. Save the Blender project to keep it.')
        return {'FINISHED'}


# Linear RGB, reflection mix, saturation, opacity, normal amplitude, repeat distance.
POOL_STYLES={
    'SEA':('Ocean',(.006,.16,.29),.65,1.25,204,.65,52),
    'LAKE':('Lake',(.026,.12,.095),.72,.92,185,.24,42),
    'SWIM':('Swimming pool',(.012,.43,.58),.42,1.15,155,.32,16),
    'MIRROR':('Mirror water',(.02,.05,.08),1.,1.,255,0.,34),
}

class GASSAR_OT_pool_style(bpy.types.Operator):
    bl_idname='gassar.pool_style'
    bl_label='Pool reflection settings'
    bl_options={'UNDO'}
    action:EnumProperty(items=[(k,v[0],'Set pool appearance and reset flow speed') for k,v in POOL_STYLES.items()]+[('LAGOON','Lagoon','Blue-green reflections with 73% pool opacity'),('TURQUOISE','Turquoise',''),('RESET','Reset',''),('PREVIEW','Preview',''),
        ('NIGHT','Night Lagoon','Use a turquoise shader tint and full opacity, keeping the current reflection'),
        ('ORIGINAL','Original','Reset shader tint and brightness only. Opacity and reflections stay unchanged')])

    def execute(self,context):
        scene=context.scene
        if self.action=='PREVIEW':
            from .Environment import preview_pool
            try:image=preview_pool(scene)
            except (ValueError,OSError,RuntimeError) as exc:
                self.report({'ERROR'},str(exc))
                return {'CANCELLED'}
            area=context.area
            area.type='IMAGE_EDITOR'
            area.spaces.active.image=image
        elif self.action in {'NIGHT','ORIGINAL'}:
            night=self.action=='NIGHT'
            scene.gassar_pool_tint=(.015,.29,.32) if night else (.1405,)*3
            scene.gassar_pool_brightness=1
            if night:scene.gassar_pool_alpha=1
        elif self.action in POOL_STYLES:
            _,rgb,mix,sat,alpha,ripples,tile=POOL_STYLES[self.action]
            scene.gassar_pool_color=rgb
            scene.gassar_pool_strength=mix
            scene.gassar_pool_saturation=sat
            scene.gassar_pool_alpha=alpha/255
            scene.gassar_pool_ripples=ripples
            scene.gassar_pool_tile=tile
            scene.gassar_pool_subdivide=True
            scene.gassar_pool_lagoon=False
            scene.gassar_pool_speed=0
        elif self.action=='LAGOON':
            scene.gassar_pool_color=(.058206707239151,.16511687636375427,.5399840474128723)
            scene.gassar_pool_strength=.35
            scene.gassar_pool_saturation=2
            scene.gassar_pool_alpha=185/255
            scene.gassar_pool_lagoon=True
        elif self.action=='RESET':
            for key in ('color','strength','saturation','lagoon'):scene.property_unset('gassar_pool_'+key)
        else:
            scene.gassar_pool_lagoon=False
            scene.gassar_pool_color=(.008,.46,.54)
            scene.gassar_pool_strength=.55
            scene.gassar_pool_saturation=1.35
        return {'FINISHED'}


classes=(GASSAR_OT_pool_style,GASSAR_OT_pool_capture,GASSAR_OT_reset_zone,GASSAR_OT_texture_issues,GASSAR_OT_drift_guide,GASSAR_OT_show_models,GASSAR_OT_race_object,GASSAR_OT_branch,GASSAR_OT_resample,GASSAR_OT_start,GASSAR_OT_preview_grid,GASSAR_OT_check_course,GASSAR_OT_native,GASSAR_OT_scratch,GASSAR_OT_package,GASSAR_OT_new_course,GASSAR_OT_waypoint,GASSAR_OT_tag,GASSAR_OT_route,GASSAR_OT_item,GASSAR_PT_builder)


class GSSAR_OT_track_lamp(bpy.types.Operator):
    bl_idname='gassar.track_lamp'
    bl_label='Add track light'
    bl_description='Place a combined scenery and racer light six units above the cursor'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        scene=context.scene
        data=bpy.data.lights.new('Track Light','POINT')
        data.color=(1,.32,.04)
        data.energy=950
        data.use_custom_distance=True
        data.cutoff_distance=40
        obj=bpy.data.objects.new('Track Light',data)
        scene.collection.objects.link(obj)
        obj.location=scene.cursor.location
        obj.location.z+=6
        obj.gssar_track_light=True
        for other in context.selected_objects:other.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active=obj
        return {'FINISHED'}


class GSSAR_OT_local_power(bpy.types.Operator):
    bl_idname='gassar.local_power'
    bl_label='Set 950 W'
    bl_description='Set local power to the reference track light strength. Also changes export intensity for enabled point lights'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,context):
        o=context.active_object
        return o and o.type=='LIGHT' and o.data.type!='SUN' and not o.get(preview.TAG)

    def execute(self,context):
        context.active_object.data.energy=950
        return {'FINISHED'}


class GSSAR_OT_focus_lamp(bpy.types.Operator):
    bl_idname='gassar.focus_lamp'
    bl_label='Reset light above cursor'
    bl_description='Move selected light 6 units above cursor, aim down and restore 950 W, zero exposure and 40 unit reach. Keeps colour and type. Limits viewport far clip to 50000 during preview'
    bl_options={'REGISTER','UNDO'}

    @classmethod
    def poll(cls,context):
        return GSSAR_OT_local_power.poll(context) and context.area and context.area.type=='VIEW_3D'

    def execute(self,context):
        obj=context.active_object
        if obj.data.users>1:obj.data=obj.data.copy()
        data=obj.data
        matrix=obj.matrix_world.copy()
        matrix.identity()
        matrix.translation=context.scene.cursor.location
        matrix.translation.z+=6
        obj.matrix_world=matrix
        data.energy=950
        data.exposure=0
        data.use_custom_distance=True
        data.cutoff_distance=40
        if data.type=='AREA':data.size=2
        else:data.shadow_soft_size=.25
        if data.type=='SPOT':data.spot_size=1.57
        bpy.ops.gassar.preview_light()
        preview.focus_view(context)
        return {'FINISHED'}


class GSSAR_OT_fit_spot(bpy.types.Operator):
    bl_idname='gassar.fit_spot'
    bl_label='Convert to fitted Point'
    bl_description='Replace this Spot with its PC point approximation for preview. Undo to restore the cone'
    bl_options={'REGISTER','UNDO'}

    def execute(self,context):
        obj=context.active_object
        if not obj or obj.type!='LIGHT' or obj.data.type!='SPOT':return {'CANCELLED'}
        try:position,radius,surface=TrackBuilder.spot_point(context,obj)
        except ValueError as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        if obj.data.users>1:obj.data=obj.data.copy()
        obj.data.type='POINT'
        obj.data.use_custom_distance=True
        obj.data.cutoff_distance=radius
        obj.data.shadow_soft_size=.25
        obj.data.exposure=0
        matrix=obj.matrix_world.copy()
        matrix.translation=position
        obj.matrix_world=matrix
        self.report({'INFO'},f'Point over {surface}, reach {radius:.1f}. Undo to restore Spot.')
        return {'FINISHED'}


def draw_track_lamps(box,context):
    row=box.row()
    row.operator('gassar.track_lamp',icon='LIGHT_POINT')
    row.enabled=context.mode=='OBJECT'
    obj=context.active_object
    if not obj or obj.type!='LIGHT':
        box.label(text='Places light 6 units above cursor')
        return
    if obj.get(preview.TAG):
        box.label(text='Preview sun controlled by GSSAR')
        return
    data=obj.data
    box.prop(data,'type',expand=True)
    box.prop(data,'color')
    box.prop(data,'energy')
    if data.type!='SUN':
        box.operator('gassar.local_power')
        box.operator('gassar.focus_lamp')
        box.prop(data,'exposure',text='Preview EV')
        if data.type!='AREA':box.prop(data,'shadow_soft_size',text='Source radius')
        if data.type in {'POINT','SPOT'} and obj.gssar_track_light:
            box.label(text='EV and source radius are preview only')
        box.prop(data,'use_custom_distance')
        if data.use_custom_distance or (data.type in {'POINT','SPOT'} and obj.gssar_track_light):
            box.prop(data,'cutoff_distance',text='Light reach' if data.use_custom_distance else 'Export reach')
    if data.type=='SPOT':
        box.prop(data,'spot_size')
        box.prop(data,'spot_blend')
    if data.type=='AREA':box.prop(data,'size')
    if data.type in {'POINT','SPOT'}:
        box.prop(obj,'gssar_track_light')
        if data.type=='SPOT' and obj.gssar_track_light:
            box.label(text='PC uses one point at beam hit',icon='INFO')
            box.operator('gassar.fit_spot')
        if obj.gssar_track_light:box.label(text='Export CPU Race for vehicle lighting')
    else:box.label(text='Preview only. Use Point or Spot.',icon='INFO')


def register():
    bpy.utils.register_class(GSSAR_OT_local_power)
    bpy.utils.register_class(GSSAR_OT_focus_lamp)
    bpy.utils.register_class(GSSAR_OT_fit_spot)
    bpy.utils.register_class(GSSAR_OT_track_lamp)
    bpy.types.Object.gssar_track_light=bpy.props.BoolProperty(name='Light track and racers',description='Export Point or approximate Spot unless disabled for rendering')
    from . import measure,CourseTools
    bpy.types.Object.gssar_moving_box=BoolProperty(name='Moving Hazard',
        description='Register a rigid animated Scenery mesh as a hit hazard in Single Race. Absent in Time Trial',default=False)
    # Retain the old Boolean as the enable switch for existing .blend files.
    def get_collision(obj):
        if not obj.gssar_moving_box:return 0
        if obj.get('gssar_solid_wall',False):return 4
        if obj.get('gssar_platform',False):return 3
        return 2 if obj.get('gssar_bumper',False) else 1

    def set_collision(obj,value):
        obj.gssar_moving_box=value!=0
        obj['gssar_bumper']=value==2
        obj['gssar_platform']=value==3
        obj['gssar_solid_wall']=value==4

    bpy.types.Object.gssar_road_shadow=EnumProperty(name='Road caster',items=[
        ('FULL','Existing settings','Keep the existing shadow and compact proxy settings'),
        ('SIDES','Steep sides only','Cast from faces steeper than 60 degrees. Flat road and sand can still receive shadows'),
        ('DECK','Recessed deck','Cast from steep sides and upward faces. Use on elevated roads and bridges')],default='FULL')
    bpy.types.Object.gssar_road_recess=FloatProperty(name='Lower caster',description='Lower the invisible shadow mesh in game units. Larger offsets can detach shadows',min=0,max=3,default=.25,precision=2)
    bpy.types.Object.gssar_collision_mode=EnumProperty(name='Collision behaviour',items=[
        ('VISUAL','Visual Only','Play the animation without a moving collider',0),
        ('HAZARD','Moving Hazard','Cause a hit in Single Race. Hidden in Time Trial',1),
        ('BUMPER','Moving Bumper','Bounce cars away without damage. Tested in Time Trial',2),
        ('PLATFORM','Rideable Platform','Support cars on lifts and tilting bridges. Sideways motion does not carry cars',3),
        ('SOLID_WALL','Moving Solid Wall','Block cars with a sliding door or rising gate',4)],
        get=get_collision,set=set_collision,options=set())
    bpy.types.Object.gssar_wall_thickness=bpy.props.FloatProperty(name='Wall thickness',
        description='Percentage of the thinner local X or Y dimension before Hitbox scale. Try 25 for rising gates and 100 for sliding doors',
        default=25,min=1,max=100,subtype='PERCENTAGE',options=set())
    bpy.types.Object.gssar_box_scale=bpy.props.FloatVectorProperty(name='Hitbox scale',
        description='Multiply local box dimensions independently around the mesh bounds center',
        default=(1,1,1),min=.001,soft_max=3,subtype='XYZ',options=set())
    bpy.types.Object.gssar_box_offset=bpy.props.FloatVectorProperty(name='Hitbox offset',
        description='Move the box center along local axes without moving the visible mesh',
        default=(0,0,0),subtype='TRANSLATION',options=set())
    bpy.types.Object.gassar_motion=EnumProperty(name='Visual animation',items=[
        ('AUTO','Auto','Bake object or parent animation over the scene frame range'),
        ('BAKE','Bake motion','Sample world transforms including constraints'),
        ('STATIC','Static','Use only the current frame')],default='AUTO')
    clips.register()
    scenery.register()
    measure.register()
    CourseTools.register()
    bpy.utils.register_class(preview.GASSAR_OT_preview_light)
    bpy.utils.register_class(preview.GASSAR_OT_navigation_view)
    bpy.utils.register_class(preview.GASSAR_OT_flat_view)
    bpy.utils.register_class(GASSAR_OT_drift_marker)
    bpy.utils.register_class(GASSAR_OT_edit_grid)
    bpy.utils.register_class(GASSAR_OT_draw_branch)
    bpy.types.Scene.gassar_collision32=BoolProperty(name='32-bit Collision (Editor & Source)',description='Preserve full wall detail with 32-bit indices. Disables native PC export while active',default=False)
    bpy.types.Scene.gassar_reduce_walls=BoolProperty(name='Simplify wall collision to fit',description='Reduce oversized wall collision on standalone export. Small barriers may disappear. Check for gaps',default=False)
    s=bpy.types.Scene
    s.gassar_slowdown=IntProperty(name='Target slowdown',subtype='PERCENTAGE',min=0,max=90,default=20,description='Preview a preset or export an exact speed setting. Does not change meshes until applied')
    s.gassar_lock_audio=BoolProperty(name='Keep same audio event',default=True,description='Restrict preset matching to surfaces sharing the active audio event')
    s.gassar_smooth_grass=BoolProperty(name='Smooth grass edges',default=False,description='Experimental. Ease grass collision within 10 game units of asphalt by up to 0.4 units vertically. Visible terrain stays unchanged')
    s.gassar_wall_angle=FloatProperty(name='Wall angle (degrees)',default=0.,min=0.,max=4.,precision=2,
        description='Experimental PC export. Aim barrier contact normals slightly forward along the race route. Zero disables it. May cause clipping or harder impacts in reverse')
    s.gassar_resolve_ground=BoolProperty(name='Resolve duplicate ground collision',default=False,description='Keep only the slower built-in preset on identical ground triangles with matching winding. Ties keep the first. Visible meshes stay intact')
    s.gassar_exact_surface=BoolProperty(name='Audio and speed via separate .def',default=False)
    s.gassar_surface_source=StringProperty(name='Source .def',subtype='FILE_PATH')
    s.gassar_audio_override=EnumProperty(name='Audio Override',items=GROUND_AUDIO,default='ORIGINAL',description='Change the active surface sound in the exported definition copy, including skid and road sounds')
    s.gassar_override_speed=BoolProperty(name='Also apply target slowdown',default=False,description='Write the slider value to the definition copy instead of preserving the source speed')
    bpy.utils.register_class(GASSAR_OT_surface_copy)
    bpy.utils.register_class(GASSAR_MT_ground)
    bpy.utils.register_class(GASSAR_OT_edit_route)
    bpy.utils.register_class(GASSAR_OT_physics)
    bpy.types.Scene.gassar_corner_limit=BoolProperty(name='Limit width on bends',description='Cap tracking after road fitting and manual edits. Can narrow below road width. Does not move the route or change collision',default=False)
    bpy.types.Scene.gassar_straight_width=FloatProperty(name='Straight width',description='Requested tracking width before corner limits. Zero uses road width. Selected widths take priority',default=0,min=0,max=500)
    bpy.types.Scene.gassar_fit_progress=BoolProperty(name='Fit race tracking to road',description='Widen main navigation links, finish and checkpoints using nearby road collision. Keeps the grid and collision unchanged',default=False)
    bpy.types.Scene.gassar_progress_limit=FloatProperty(name='Maximum tracking width',description='Full width in game units. Reduce near parallel sections. Road width is the minimum',min=1,max=500,default=80)
    bpy.utils.register_class(GASSAR_OT_snap_grid)
    bpy.types.Scene.gassar_custom_grid=BoolProperty(name='Use custom grid',description='Export eight edited start arrows. Turn off to restore automatic race starts without losing edits',default=False)
    bpy.utils.register_class(GASSAR_OT_soft_light)
    bpy.utils.register_class(GASSAR_OT_night)
    bpy.types.Scene.gassar_opacity=BoolProperty(name='Material and vertex opacity',description='Export multiplied texture, vertex and material alpha with PC blending. Fully transparent faces remain in collision',default=False)
    bpy.types.Scene.gssar_sky_reflections=BoolProperty(name='Sky reflections',description='Embed a reflection mesh from your static Sky or a generated day or night dome. Skips the loader reflection donor',default=True)
    bpy.types.Scene.gassar_night=BoolProperty(name='Night sky and baked emission',description='Change the generated sky and approximate compatible emission maps in the diffuse texture',default=False)
    bpy.types.Scene.gassar_source_normals=BoolProperty(name='Use Blender normals',description='Preserve smooth shading, custom normals and sharp edges. Disable for flat triangle shading',default=True)
    bpy.types.Material.gassar_black_tint=BoolProperty(name='Ignore black vertex tint',description='For textured materials only. Replace pure black vertex multipliers with white on export. Affects all users of this material',default=False)
    bpy.types.Scene.gassar_ambient=FloatProperty(name='Ambient occlusion',description='Bake soft nearby shade into track vertex colors during export. Works with native shadows. Adds export time',min=0,max=1,default=0,subtype='FACTOR')
    for cls in classes:bpy.utils.register_class(cls)
    s=bpy.types.Scene
    s.gassar_auto_route=BoolProperty(name='Auto-correct race route on export',description='Resample dense main loops above 600 points averaging under 6 units to about 10 units. Fit nearby road heights and skip isolated long closing spikes. Leaves Blender curves unchanged',default=True)
    s.gassar_spacing=FloatProperty(name='Waypoint spacing',default=8,min=.01,max=500)
    s.gassar_smoothing=IntProperty(name='Smooth passes',default=2,min=0,max=100)
    s.gassar_auto_reset=BoolProperty(name='Out-of-bounds reset (test)',description='Place a reset surface below the course and above generated barriers. Game respawn behavior is experimental',default=False)
    s.gassar_reset_drop=FloatProperty(name='Below lowest waypoint',default=15,min=2,max=500)
    s.gassar_cloud_sky=BoolProperty(name='Cloud sky if missing',description='Generate an original daytime sky on export unless a Sky mesh exists',default=False)
    s.gassar_daylight_strength=FloatProperty(name='Daylight strength',description='Scale the two directional lights without changing waypoint lighting',min=.1,max=1,default=1,subtype='FACTOR')
    s.gassar_sky_ev=FloatProperty(name='Generated sky (EV)',description='Exposure for the generated cloud panorama only',min=-4,max=0,default=0)
    s.gassar_exposure=FloatProperty(name='Track exposure (EV)',description='Scale visible surface colors before PC texture modulation. Excludes sky and vehicles',min=-6,max=0,default=0)
    s.gassar_local_shadows=BoolProperty(name='Local shadow groups (experimental)',description='Group nearby casters and exclude triangles outside the route bounds plus at least 300 game units. Distant scenery stays visible',default=False)
    s.gassar_shadow_proxy=BoolProperty(name='Compact shadow proxies (experimental)',description='Cast from inset convex shapes for solid props. Skips terrain-sized objects, thin surfaces and cutouts. Can fill concave openings',default=False)
    s.gassar_shadow_offset=FloatProperty(name='Shadow offset (experimental)',description='Shift only shadow geometry along the estimated daylight direction in game units. Try 0.12 for striped surfaces. Large values may detach shadows',min=0,max=1,default=0,precision=3,step=1)
    s.gassar_shadow_grid=FloatProperty(name='Caster grid',description='Opaque shadow proxy grid in game units. Zero retains original triangles. Larger cells can remove thin details',min=0,max=2,default=0,precision=2,step=5)
    s.gassar_item_source=StringProperty(name='Object source',subtype='FILE_PATH',description='Original PC SeasideHill_Easy.zif with matching .zig')
    s.gassar_native_shadows=BoolProperty(name='Native PC shadows (experimental)',description='Write track_shadow.Forest from visible geometry. Disable object Shadow ray visibility to exclude a caster. Enables daylight and bypasses vertex shadow baking',default=False)
    s.gassar_clean_roads=BoolProperty(name='Filter overlapping roads',description='Keep only the denser of near-identical single-material roads within 0.1 game units. Leave off for intentional overlays',default=False)
    s.gassar_bake_shadow=FloatProperty(name='Baked shadow strength',description='Trace sunlight and local occlusion at vertices on export. Dense meshes give finer shadows',min=0,max=1,default=0)
    s.gassar_daylight=BoolProperty(name='Daylight lights (experimental)',description='Two directional lights and daylight coefficients for CPU Race. Sky and baked textures are separate meshes and materials',default=False)
    s.gassar_wall_height=FloatProperty(name='Barrier height',description='Height above each road edge. Zero uses automatic height. Check clearance under bridges',default=0,min=0,max=200)
    s.gassar_route_collision=BoolProperty(name='Road and walls from route',description='Replace road and wall mesh collision at export with a road of route width and invisible side walls. Check elevation and crossings first',default=False)
    s.gassar_full_visibility=BoolProperty(name='Full visibility (Seaside Easy test)',get=lambda scene:bool(scene.get('gassar_full_visibility')),set=lambda scene,value:scene.__setitem__('gassar_full_visibility',value))
    s.gassar_solid=BoolProperty(name='Use custom solid colors',description='Use Principled Base Color or viewport color. Ignore texture images and template sky',get=lambda scene:bool(scene.get('gassar_solid')),set=lambda scene,value:scene.__setitem__('gassar_solid',value))
    s.gassar_keep_sky=BoolProperty(name='Keep template sky',get=lambda scene:bool(scene.get('gassar_keep_sky')),set=lambda scene,value:scene.__setitem__('gassar_keep_sky',value))
    s.gassar_replace=BoolProperty(name='Replace course',description='Remove template track and shadow meshes at export. Supply road collision first',
        get=lambda scene:bool(scene.get('gassar_replace',False)),set=lambda scene,value:scene.__setitem__('gassar_replace',value))
    s.gassar_reverse=BoolProperty(name='Reverse direction',
        get=lambda scene:bool(scene.get('gassar_reverse',False)),set=lambda scene,value:scene.__setitem__('gassar_reverse',value))
    s.gassar_checkpoints=IntProperty(name="Checkpoints",description="Number of ordered type 3 gates around the closed loop",min=2,max=5,default=3)
    s.gassar_ai_pavement=BoolProperty(name='Limit AI near sand and grass',description='Experimental. Trim AI lateral limits at sand, grass and gaps. Does not reroute a line through sand',default=False)
    s.gassar_manual_drift=BoolProperty(name='Manual Drift Markers',description='Use only Drift Entry objects, including hidden ones. Turn off to use automatic placement without deleting your markers',default=False)
    s.gassar_cpu_drift=BoolProperty(name='CPU Drift (experimental)',description='Place type 5 markers before bends on main and alternate racing lines',default=False)
    s.gassar_cpu_drift_angle=FloatProperty(name='Minimum bend (degrees)',description='Lower for gentler bends. Measured using up to 50 units on each side',min=5,max=90,default=25)
    s.gassar_width=FloatProperty(name='Road width',default=18,min=1,max=500)
    s.gassar_item=IntProperty(name='Item box index',min=0,default=0)
    s.gassar_environment=StringProperty(name='Environment source',subtype='FILE_PATH',description='Choose SeasideHill_Easy.zif beside its .zig or a legacy Scene.blend. Pools work without either')

    s.gassar_preview_shadows=BoolProperty(name='Preview sun shadows',description='Enable Blender sun shadows on sync. Leave off to avoid Eevee shadow flicker while orbiting',default=False)
    s.gassar_hide_copies=BoolProperty(name='Hide duplicate scenery',description='Hide matching unselected scenery meshes in the current view layer on sync. Disable and sync to restore',default=True)
    s.gassar_sea_sky=BoolProperty(name='Original midday sky',description='Use the two original dome meshes instead of a generated sky')
    s.gassar_sea_lighting=BoolProperty(name='Adapt racer lighting (4 files)',description='Use original PCRT coefficients at your own waypoints with dimmer lighting at night')
    s.gassar_preview_ev=FloatProperty(name='Preview brightness (EV)',description='Blender only. Click Sync render preview to apply',min=-2,max=4,default=1)
    s.gassar_shadow_details=BoolProperty(name='Advanced shadows',default=False)
    s.gassar_pool_capture=bpy.props.PointerProperty(type=bpy.types.Image,name='Pool reflection',
        description='Packed 1536 x 256 reflection strip. Clear to restore Seaside Hill water reflections')
    s.gassar_pool_color=bpy.props.FloatVectorProperty(name='Water color',subtype='COLOR',
        size=3,default=(.008,.46,.54),min=0,max=1,description='Color mixed into the exported reflection at strengths below 100%')
    s.gassar_pool_strength=FloatProperty(name='Reflection strength',subtype='FACTOR',default=1,min=0,max=1,
        description='Mix water color at zero with the reflection at one. Does not change transparency')
    s.gassar_pool_saturation=FloatProperty(name='Reflection saturation',default=1,min=0,max=3,
        description='Zero for grayscale, one for original colors')
    s.gassar_pool_speed=FloatProperty(name='Flow speed',description='Texture repeats per second along each active axis, rounded to whole frames at 30 Hz. Zero disables animation',default=0,min=0,max=2,precision=3)
    s.gassar_pool_direction=EnumProperty(name='UV direction',items=[(k,k,'Texture offset direction') for k in ('+U','-U','+V','-V','+U +V','+U -V','-U +V','-U -V')])
    s.gassar_pool_details=BoolProperty(name='Advanced pool settings',default=False)
    s.gassar_pool_ripples=FloatProperty(name='Pool ripple strength',description='Reduce distortion in the two pool normal maps. 1 uses the original maps',subtype='FACTOR',min=0,max=1,default=.4)
    s.gassar_pool_tile=FloatProperty(name='Pool tile size',description='Game units per texture repeat. The previous exporter used 64',min=4,max=256,default=34)
    s.gassar_pool_subdivide=BoolProperty(name='Subdivide pools',description='Split long edges on export only. Keeps the surface height unchanged',default=True)
    s.gassar_pool_lagoon=BoolProperty(name='Lagoon tint',default=False,description='Apply a blue-green tint after mixing reflections')
    s.gassar_pool_tint=bpy.props.FloatVectorProperty(name='Water Tint',subtype='COLOR',
        description='Add colour to all Pool surfaces before fog. Independent of cubemap colour',
        min=0,max=1,default=(.1405,)*3)
    s.gassar_pool_brightness=FloatProperty(name='Water Brightness',
        description='Scale the shader tint only. Zero removes the added colour and keeps reflections',
        min=0,max=4,default=1)
    s.gassar_pool_alpha=FloatProperty(name='Pool opacity',description='Zero hides the pool surface. Higher values obscure geometry below the water',subtype='FACTOR',min=0,max=1,default=127/255)
    s.gassar_slot=StringProperty(name='Native material',description='Original mesh ID such as 4.1054, material or texture name. Leave blank for automatic matching')


def unregister():
    del bpy.types.Object.gssar_track_light
    bpy.utils.unregister_class(GSSAR_OT_local_power)
    bpy.utils.unregister_class(GSSAR_OT_focus_lamp)
    bpy.utils.unregister_class(GSSAR_OT_fit_spot)
    bpy.utils.unregister_class(GSSAR_OT_track_lamp)
    del bpy.types.Scene.gassar_ai_pavement
    del bpy.types.Scene.gassar_cpu_drift
    del bpy.types.Scene.gassar_manual_drift
    del bpy.types.Scene.gassar_cpu_drift_angle
    from . import measure,CourseTools
    CourseTools.unregister()
    del bpy.types.Object.gssar_box_scale,bpy.types.Object.gssar_box_offset
    del bpy.types.Object.gssar_wall_thickness
    del bpy.types.Object.gssar_road_shadow
    del bpy.types.Object.gssar_road_recess
    del bpy.types.Object.gssar_collision_mode
    del bpy.types.Object.gssar_moving_box
    del bpy.types.Object.gassar_motion
    scenery.unregister()
    clips.unregister()
    measure.unregister()
    del bpy.types.Scene.gassar_preview_shadows
    del bpy.types.Scene.gassar_hide_copies
    for prop in ('preview_ev','shadow_details','pool_capture','pool_strength','pool_color','pool_saturation','pool_details','pool_ripples','pool_tile','pool_subdivide','pool_alpha','pool_tint','pool_brightness','pool_speed','pool_direction','pool_lagoon'):
        delattr(bpy.types.Scene,'gassar_'+prop)
    bpy.utils.unregister_class(preview.GASSAR_OT_preview_light)
    bpy.utils.unregister_class(preview.GASSAR_OT_navigation_view)
    bpy.utils.unregister_class(preview.GASSAR_OT_flat_view)
    bpy.utils.unregister_class(GASSAR_OT_drift_marker)
    del bpy.types.Scene.gassar_environment
    del bpy.types.Scene.gassar_sea_sky
    del bpy.types.Scene.gassar_sea_lighting
    for name in ('gassar_item_source','gassar_auto_route','gassar_daylight_strength','gassar_sky_ev','gassar_shadow_proxy','gassar_shadow_offset','gassar_local_shadows','gassar_shadow_grid','gassar_native_shadows','gassar_clean_roads','gassar_cloud_sky','gassar_exposure','gassar_bake_shadow','gassar_auto_reset','gassar_reset_drop','gassar_wall_height','gassar_daylight','gassar_spacing','gassar_smoothing','gassar_route_collision','gassar_checkpoints','gassar_replace','gassar_reverse','gassar_width','gassar_item','gassar_slot','gassar_solid','gassar_keep_sky','gassar_full_visibility'):
        delattr(bpy.types.Scene,name)
    for cls in reversed(classes):bpy.utils.unregister_class(cls)
    del bpy.types.Scene.gassar_ambient
    del bpy.types.Scene.gassar_source_normals
    del bpy.types.Material.gassar_black_tint
    bpy.utils.unregister_class(GASSAR_OT_soft_light)
    bpy.utils.unregister_class(GASSAR_OT_night)
    bpy.utils.unregister_class(GASSAR_OT_edit_grid)
    bpy.utils.unregister_class(GASSAR_OT_draw_branch)
    bpy.utils.unregister_class(GASSAR_OT_physics)
    del bpy.types.Scene.gassar_collision32
    del bpy.types.Scene.gassar_reduce_walls
    del bpy.types.Scene.gassar_smooth_grass
    del bpy.types.Scene.gassar_wall_angle
    bpy.utils.unregister_class(GASSAR_MT_ground)
    bpy.utils.unregister_class(GASSAR_OT_surface_copy)
    for key in ('slowdown','lock_audio','exact_surface','surface_source','audio_override','override_speed','resolve_ground'):
        delattr(bpy.types.Scene,'gassar_'+key)
    bpy.utils.unregister_class(GASSAR_OT_edit_route)
    bpy.utils.unregister_class(GASSAR_OT_snap_grid)
    del bpy.types.Scene.gassar_custom_grid
    del bpy.types.Scene.gassar_corner_limit
    del bpy.types.Scene.gassar_straight_width
    del bpy.types.Scene.gassar_fit_progress
    del bpy.types.Scene.gassar_progress_limit
    del bpy.types.Scene.gssar_sky_reflections
    del bpy.types.Scene.gassar_night
    del bpy.types.Scene.gassar_opacity


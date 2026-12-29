"""Viewport measurements in game units. Preview data never enters the scene."""
import base64
import struct
import time
from functools import lru_cache
import bpy
import numpy as np
from mathutils import Vector
from . import NativeCourse, TrackBuilder as tb, tso

views={}
bounds={}
jumps={}
green=(.1,1,.28,1)
cyan=(.05,.8,1,1)
orange=(1,.55,.03,1)
red=(1,.05,.05,1)


def world(p):
    return Vector((p[0],-p[2],p[1]))


@lru_cache(maxsize=3)
def parsed(source):
    raw=base64.b64decode(source)
    return raw,tso.parse_tso(raw)


def rectangle(scene,obj):
    if obj.get('tso_line_data'):
        raw,p=parsed(obj['tso_line_data'])
        row=p['items'][0]
        triggers=p['triggers']
    elif obj.get('tso_collect_line'):
        raw,_,row,t=tso.collect_template(obj['tso_line'])
        triggers=[t]
    else:
        raw,p=parsed(scene['tso_source'])
        row,triggers=tso.line_source(obj,p)
    if len(triggers)!=1:raise ValueError('Expected one linked trigger')
    t=triggers[0]
    q=tso.rotation(obj).normalized()
    x,y,z=obj.location+obj.delta_location
    body=bytearray(raw[t['offset']:t['offset']+112])
    tso.move_line(row,(x,z,-y),(q.x,q.z,-q.y,q.w),t,body,0)
    corners=tso.sized_corners(body,0,obj.gassar_line_width,obj.gassar_line_depth)
    return [world(corners[j]) for j in (32,48,64,80)]


def line_panel(box,context,obj):
    box.prop(context.scene,'gassar_measure_line')
    try:a,b,c,d=rectangle(context.scene,obj)
    except (ValueError,KeyError,IndexError,struct.error) as exc:
        box.label(text=str(exc),icon='ERROR')
        return
    box.label(text=f'Width {(b-a).length:.2f}   Height {(d-a).length:.2f} units')
    box.label(text=f'Bottom {obj.gassar_line_depth:.2f} below original edge')
    box.label(text='Cyan = trigger   Orange = original base')


def labels():
    import blf
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    ctx=bpy.context
    obj=ctx.active_object
    state=views.get(ctx.scene.session_uid) if ctx.scene else None
    if state and ctx.space_data.overlay.show_overlays:
        a,b=nearest_span(ctx.scene,state)
        xy=location_3d_to_region_2d(ctx.region,ctx.region_data,(a+b)*.5)
        if xy is not None:
            blf.size(0,14*ctx.preferences.system.ui_scale)
            blf.color(0,*green)
            blf.position(0,xy.x+5,xy.y+5,0)
            blf.draw(0,f'Width {(b-a).length:.2f}')
    if not (ctx.scene and ctx.scene.gassar_measure_line and ctx.space_data.overlay.show_overlays
            and obj and obj.get('tso_line') and obj.visible_get()):return
    try:a,b,c,d=rectangle(ctx.scene,obj)
    except (ValueError,KeyError,IndexError,struct.error):return
    def label(point,text,color):
        xy=location_3d_to_region_2d(ctx.region,ctx.region_data,point)
        if xy is None:return
        blf.position(0,xy.x+5,xy.y+5,0)
        blf.color(0,*color)
        blf.draw(0,text)
    blf.size(0,14*ctx.preferences.system.ui_scale)
    blf.enable(0,blf.SHADOW)
    try:
        blf.shadow(0,3,0,0,0,1)
        label((c+d)*.5,f'Width {(b-a).length:.2f}',cyan)
        label((b+c)*.5,f'Height {(d-a).length:.2f}',cyan)
        if obj.gassar_line_depth:
            label((a+b)*.5,f'Down {obj.gassar_line_depth:.2f}',orange)
    finally:blf.disable(0,blf.SHADOW)


def hazard_lines(ctx):
    from .scenery import hitbox_scale
    # Blender orders the bounding corners in two rings along local X.
    edges=(0,1,1,2,2,3,3,0,4,5,5,6,6,7,7,4,0,4,1,5,2,6,3,7)
    lines=[]
    deps=ctx.evaluated_depsgraph_get()
    for obj in ctx.visible_objects:
        if (obj.type!='MESH' or not obj.gssar_moving_box or obj.gassar_motion=='STATIC'
                or obj.get('gassar_role','VISUAL')!='VISUAL' or obj.get('gassar_path')
                or obj.get('gassar_wall_proxy')):continue
        mesh=obj.evaluated_get(deps)
        if not mesh.data.vertices:continue
        matrix=mesh.matrix_world
        center=(Vector(mesh.bound_box[0])+Vector(mesh.bound_box[6]))*.5
        for settings in (obj,*obj.gssar_extra_boxes):
            offset=Vector(settings.gssar_box_offset)
            scale=Vector(hitbox_scale(obj,settings))
            corners=[matrix@(center+offset+(Vector(co)-center)*scale) for co in mesh.bound_box]
            lines.extend(corners[i] for i in edges)
    return lines


def draw():
    import gpu
    from gpu_extras.batch import batch_for_shader
    ctx=bpy.context
    scene=ctx.scene
    if not scene or not ctx.space_data.overlay.show_overlays:return
    state=views.get(scene.session_uid)
    lines=dict(state['lines']) if state else {}
    if state:lines[(1,1,1,1)]=list(nearest_span(scene,state))
    obj=ctx.active_object
    if scene.gassar_measure_line and obj and obj.get('tso_line') and obj.visible_get():
        try:
            a,b,c,d=rectangle(scene,obj)
            lines[cyan]=list(lines.get(cyan,[]))+[a,b,b,c,c,d,d,a,a,c,b,d]
            dz=Vector((0,0,obj.gassar_line_depth))
            if dz.length:lines[orange]=lines.get(orange,[])+[a+dz,b+dz]
        except (ValueError,KeyError,IndexError,struct.error):pass
    overlay=bounds.get(scene.session_uid)
    if overlay:
        for color,verts in bound_lines(scene,overlay).items():lines[color]=verts
    jump=jumps.get(scene.session_uid)
    if jump:lines.update(jump['lines'])
    if scene.get('gassar_scratch') and scene.gssar_show_hitboxes:
        lines[(1.,.075,.45,1.)]=hazard_lines(ctx)
    if not lines:return
    shader=gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    old=gpu.state.depth_test_get()
    try:
        gpu.state.depth_test_set('NONE')
        shader.bind()
        shader.uniform_float('viewportSize',gpu.state.viewport_get()[2:])
        shader.uniform_float('lineWidth',2.)
        for color,verts in lines.items():
            if len(verts):
                shader.uniform_float('color',color)
                if jump:shader.uniform_float('lineWidth',4. if color in jump['lines'] else 2.)
                owner=overlay if overlay and verts is overlay['lines'].get(color) else state
                if jump and verts is jump['lines'].get(color):owner=jump
                if owner and verts is owner['lines'].get(color):
                    cache=owner.setdefault('batches',{})
                    if color not in cache:cache[color]=batch_for_shader(shader,'LINES',{'pos':verts})
                    cache[color].draw(shader)
                else:batch_for_shader(shader,'LINES',{'pos':verts}).draw(shader)
    finally:gpu.state.depth_test_set(old)


def grass_steps(payload):
    """Sample grass boundaries against nearby non-grass driving edges."""
    n,m=struct.unpack_from('<2I',payload,8)
    vo,fo=struct.unpack_from('<2I',payload,48)
    v=np.frombuffer(payload,'<f4',n*4,vo).reshape(-1,4)[:,:3].astype(float)
    f=np.frombuffer(payload,tb.collision_dtype(payload),6*m,fo).reshape(-1,6)
    f=f[f[:,3]==32769]
    grass=np.isin(f[:,4].astype(np.int64)+65536*f[:,5].astype(np.int64),
                  [val[1] for key,val in tb.SURFACES.items() if 'GRASS' in key])
    def boundary(rows):
        tri=rows[:,:3]
        edges=np.concatenate([tri[:,[i,(i+1)%3]] for i in range(3)])
        unique,count=np.unique(np.sort(edges,axis=1),axis=0,return_counts=True)
        return v[unique[count==1]]
    road=boundary(f[~grass])
    if not len(road):return [],0
    start=road[:,0]
    delta=road[:,1]-start
    flat=delta[:,[0,2]]
    den=np.maximum((flat*flat).sum(1),1e-14)
    found=[]
    tested=0
    for edge in boundary(f[grass]):
        worst=None
        for g in (.75*edge[0]+.25*edge[1],edge.mean(0),.25*edge[0]+.75*edge[1]):
            t=(((g-start)[:,[0,2]]*flat).sum(1)/den).clip(0,1)
            diff=g-start-delta*t[:,None]
            gap=np.linalg.norm(diff[:,[0,2]],axis=1)
            gap[np.abs(diff[:,1])>3]=np.inf
            j=gap.argmin()
            if gap[j]>.5:continue
            tested+=1
            dy=diff[j,1]
            if abs(dy)>.1 and (worst is None or abs(dy)>abs(worst[0])):
                worst=(dy,g,g-diff[j],gap[j])
        if worst:found.append(worst)
    return sorted(found,key=lambda row:-abs(row[0])),tested


def refresh(ctx,course,collision,quick=False,inspect=False):
    issues=[]
    notes=[] if quick else tb.race_warnings(course,collision,issues)
    nav=NativeCourse.navigation(course)
    def uint(at):return struct.unpack_from('<I',nav,at)[0]
    def point(at):return world(struct.unpack_from('<3f',nav,at))
    lines={green:[],cyan:[],orange:[],red:[],(1,.18,1,1):[]}
    all_spans=[]
    crossed=set()
    steps=[]
    tested=0
    if inspect:
        steps,tested=grass_steps(collision)
        for dy,g,q,gap in steps:
            issues.append((f'Grass {dy:+.2f} / gap {gap:.2f}',g))
            lines[red].extend((world(g),world(q)))
    for r in range(uint(28)):
        table=uint(72)+32*r
        spans=[]
        links=[]
        out=lines[cyan if r else green]
        for j in range(uint(table)):
            link=uint(uint(table+4)+64*j+40)
            links.append(link)
            a,b=point(link+16),point(link+32)
            spans.append((a,b))
            all_spans.append((a,b))
            out.extend((a,b))
            if j%5==0:
                mid=(a+b)*.5
                tip=mid+point(link)*min(4,(a-b).length*.2)
                out.extend((mid.lerp(a,.14),tip,tip,mid.lerp(b,.14)))
        for (a,b),(c,d) in zip(spans,spans[1:]+spans[:1]):out.extend((a,c,b,d))
        xyz=tb.game_coords(np.asarray(spans,float).reshape(-1,3)).reshape(-1,2,3)
        p=xyz.mean(1)
        half=xyz[:,0]-p
        h=np.linalg.norm(half,axis=1)
        axes=half/h[:,None]
        left,right=tb.span_intersections(p,axes)
        hits=[(i,(i+1)%len(spans),left[i]) for i in np.flatnonzero((abs(left)<=h)&(abs(right)<=np.roll(h,-1)))]
        hits.extend((i,j,x) for i,j,x,_ in tb.distant_crossings(p,axes,h))
        for i,j,offset in hits:
            pair=(links[i],links[j])
            if pair in crossed:continue
            crossed.add(pair)
            ids=[(uint(link+120)-uint(68))//176 for link in pair]
            issues.append((f"Tracking crossing {ids[0]} / {ids[1]}",p[i]+offset*axes[i]))
            lines[red].extend((*spans[i],*spans[j]))
    for i in range(uint(32)):
        at=uint(76)+96*i
        if uint(at+48) not in (1,3):continue
        center=point(at)
        radius=struct.unpack_from('<f',nav,at+52)[0]
        side=point(at+16).cross(point(at+32)).normalized()*radius
        lines[orange if i else (1,.18,1,1)].extend((center-side,center+side))
    for _,pos in issues:
        p=world(pos)
        for v in (Vector((2,2,0)),Vector((2,-2,0)),Vector((0,0,3))):
            lines[red].extend((p-v,p+v))
    widths=[(b-a).length for a,b in all_spans]
    views[ctx.scene.session_uid]=dict(lines=lines,issues=issues,index=-1,spans=all_spans,
        summary=f'Width {min(widths):.1f} to {max(widths):.1f} units')
    state=views[ctx.scene.session_uid]
    state['crossings']=len(crossed)
    if inspect:state['grass']=f'{len(steps)} edges flagged / {tested} samples'
    state['course']=course
    state['collision']=collision
    state['signature']=settings(ctx.scene)
    redraw(ctx)
    return notes


def redraw(ctx):
    if ctx.screen:
        for area in ctx.screen.areas:
            if area.type=='VIEW_3D':area.tag_redraw()


class GASSAR_OT_measure(bpy.types.Operator):
    bl_idname='gassar.measure'
    bl_label='Track measurements'
    bl_options={'UNDO'}
    action:bpy.props.StringProperty()
    target:bpy.props.StringProperty()

    def execute(self,ctx):
        s=ctx.scene
        action=self.action
        try:
            if action=='LINE':
                obj=s.objects.get(self.target)
                if not obj or not obj.visible_get():raise ValueError('Line hidden by mission filter')
                bpy.ops.object.select_all(action='DESELECT')
                obj.select_set(True)
                ctx.view_layer.objects.active=obj
                s.gassar_measure_line=True
                ctx.space_data.overlay.show_overlays=True
                corners=rectangle(s,obj)
                view=ctx.space_data.region_3d
                view.view_location=sum(corners,Vector())/4
                view.view_distance=max(10,(corners[2]-corners[0]).length*1.6)
            elif action in ('NEXT','PREV'):
                state=views[s.session_uid]
                issues=state['issues']
                i=state['index']
                i=(i+1 if action=='NEXT' else max(i,0)-1)%len(issues)
                state['index']=i
                view=ctx.space_data.region_3d
                view.view_location=world(issues[i][1])
                view.view_distance=max(15,s.gassar_width*1.5)
            else:
                if action in ('HIDE','SHOW','NATIVE'):views.pop(s.session_uid,None)
                if action in ('SHOW','NATIVE') and ctx.area and ctx.area.type=='VIEW_3D':
                    ctx.space_data.overlay.show_overlays=True
                if action=='NATIVE':
                    native_preview(ctx)
                elif action in ('SHOW','GRASS'):
                    if ctx.area and ctx.area.type=='VIEW_3D':ctx.space_data.overlay.show_overlays=True
                    for note in refresh(ctx,*tb.collect_course(ctx,route_only=True),inspect=action=='GRASS'):
                        self.report({'WARNING'},note)
                elif action!='HIDE':
                    self.edit(ctx)
                    invalidate(s)
            redraw(ctx)
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}

    def edit(self,ctx):
        obj=ctx.edit_object
        s=ctx.scene
        if not obj or not obj.get('gassar_path'):raise ValueError('Edit the main course path')
        bpy.ops.object.mode_set(mode='OBJECT')
        try:
            if self.action=='RESET':
                if 'gassar_widths' in obj:del obj['gassar_widths']
                return
            points=tb.physics_points(obj)
            ids=[i for i,p in enumerate(points) if getattr(p,'select_control_point',getattr(p,'select',False))]
            if not ids:raise ValueError('Select waypoints first')
            if self.action=='SNAP':
                if s.gassar_route_collision:raise ValueError('Disable route-generated collision to snap to an independent road')
                _,payload=tb.collect_course(ctx,route_only=True)
                xyz=tb.game_coords(np.array([tuple(obj.matrix_world @ points[i].co.xyz) for i in ids]))
                hits=tb.fit_route_height(xyz,payload)
                inv=obj.matrix_world.inverted()
                for i,pos,hit in zip(ids,xyz,hits):
                    if hit:points[i].co.xyz=inv @ world(pos)
                self.report({'INFO'},f'Snapped {sum(hits)} of {len(ids)} within 8 units')
            else:
                widths=list(obj.get('gassar_widths',[0.]*len(points)))
                if len(widths)!=len(points):raise ValueError('Point count changed. Clear all widths first.')
                for i in ids:widths[i]=s.gassar_point_width if self.action=='SET' else 0.
                if any(widths):obj['gassar_widths']=widths
                elif 'gassar_widths' in obj:del obj['gassar_widths']
        finally:bpy.ops.object.mode_set(mode='EDIT')


def control_points(obj):
    if obj.type=='MESH' and obj.mode=='EDIT':
        import bmesh
        return list(bmesh.from_edit_mesh(obj.data).verts)
    return tb.physics_points(obj)


def selected(points):
    return [i for i,p in enumerate(points) if getattr(p,'select_control_point',getattr(p,'select',False))]


def apply_width(scene,ctx):
    obj=ctx.edit_object if ctx else None
    if not obj or not obj.get('gassar_path') or not scene.get('gassar_scratch'):return
    points=control_points(obj)
    ids=selected(points)
    values=list(obj.get('gassar_widths',[0.]*len(points)))
    if not ids or len(values)!=len(points):return
    for i in ids:values[i]=scene.gassar_point_width
    obj['gassar_widths']=values
    state=views.get(scene.session_uid)
    if state is not None:state['slider']=True
    invalidate(scene)


def native_preview(ctx):
    scene=ctx.scene
    obj=next((o for o in scene.objects if o.get('gassar_track')=='Link boundaries'),None)
    if not obj:raise ValueError('Missing PC link boundaries')
    matrix=obj.matrix_world
    if obj.mode=='EDIT':
        import bmesh
        bm=bmesh.from_edit_mesh(obj.data)
        spans=[tuple(matrix @ v.co for v in edge.verts) for edge in bm.edges]
    else:
        verts=[matrix @ v.co for v in obj.data.vertices]
        spans=[(verts[e.vertices[0]],verts[e.vertices[1]]) for e in obj.data.edges]
    if not spans:raise ValueError('No link boundaries')
    widths=[(b-a).length for a,b in spans]
    views[scene.session_uid]=dict(lines={green:[v for pair in spans for v in pair]},
        spans=spans,issues=[],index=-1,native=True,summary=f'Width {min(widths):.1f} to {max(widths):.1f} units')
    redraw(ctx)


def settings(s):
    return (s.gassar_corner_limit,s.gassar_straight_width,s.gassar_width,s.gassar_fit_progress,s.gassar_progress_limit,s.gassar_auto_route,
            s.gassar_reverse,s.gassar_checkpoints,s.gassar_route_collision,s.gassar_custom_grid)


def invalidate(scene):
    state=views.get(scene.session_uid)
    if state is not None:state['dirty']=True


@bpy.app.handlers.persistent
def changed(scene,depsgraph):
    state=views.get(scene.session_uid)
    if not state:return
    for update in depsgraph.updates:
        if not (update.is_updated_geometry or update.is_updated_transform):continue
        obj=update.id
        if not isinstance(obj,bpy.types.Object):continue
        if state.get('native'):
            if obj.get('gassar_track')=='Link boundaries':invalidate(scene)
        elif obj.get('gassar_path') or obj.get('gassar_branch'):
            invalidate(scene)
        elif obj.get('gassar_role') in tb.SURFACES:
            state['road_changed']=True


def fast_lines(course):
    # Compute cross sections directly without building serialized navigation.
    widths=np.r_[course['progress_widths'],course.get('branch_widths',[course['width']]*tb.branch_count(course))]
    lines={}
    spans=[]
    for r,(ids,points,side) in enumerate(tb.tracking_routes(course)):
        color=cyan if r else green
        w=widths[ids]
        half=side*(w[:,None]*.5)
        a=tb.blender_coords(points+half)
        b=tb.blender_coords(points-half)
        spans.extend(zip(map(Vector,a),map(Vector,b)))
        lines.setdefault(color,[]).append(np.stack((a,b,a,np.roll(a,-1,0),b,np.roll(b,-1,0)),axis=1).reshape(-1,3).astype('f'))
    lines={color:np.vstack(parts) for color,parts in lines.items()}
    return lines,spans


def live_update():
    ctx=bpy.context
    scene=ctx.scene
    if scene is None:return .3
    tso.sync_visibility(ctx)
    state=views.get(scene.session_uid)
    if state is None:return .2
    try:
        if not state.get('native') and state.get('signature')!=settings(scene):
            state['signature']=settings(scene)
            state['dirty']=True
            state['slider']=False
        if state.pop('dirty',False):
            if state.get('native'):
                native_preview(ctx)
                return .05
            path=next(o for o in scene.objects if o.get('gassar_path'))
            old=state['course']
            if state.pop('slider',False):
                main=np.asarray(old['route'])
                branch=old.get('branch')
            else:
                main,resampled=tb.prepare_route(tb.game_coords(tb.race_path(ctx)),scene.gassar_auto_route,[])
                previous=old['route']
                if resampled and not scene.gassar_route_collision and len(previous)==len(main):
                    main[:,1]=np.asarray(previous)[:,1]
                branch=tb.alternate_route(ctx,main)
                state['refit']=True
                state['resampled']=resampled
            course=dict(old,route=main,width=scene.gassar_width,
                        checkpoints=scene.gassar_checkpoints,branch=branch)
            course.pop('waypoint_physics',None)
            base=state.setdefault('base',old.get('progress_widths',[]))
            widths=np.full(len(main),scene.gassar_width,float)
            if scene.gassar_fit_progress and len(base)==len(main):widths[:]=base
            if 'gassar_widths' in path:
                override=np.asarray(tb.physics_for(path,main,'gassar_widths'))
                widths=np.where(override>0,override,widths)
            course.pop('branch_widths',None)
            if scene.gassar_corner_limit and not scene.gassar_fit_progress and scene.gassar_straight_width:
                widths=np.where(override>0,override,scene.gassar_straight_width) if 'gassar_widths' in path else np.full(len(main),scene.gassar_straight_width)
            course['progress_widths']=widths.tolist()
            if scene.gassar_corner_limit:
                tb.limit_corners(course)
                widths=np.asarray(course['progress_widths'])
            lines,spans=fast_lines(course)
            state.update(course=course,lines=lines,spans=spans,batches={},issues=[],index=-1,
                         due=time.monotonic()+.45,summary=f'Width {widths.min():.1f} to {widths.max():.1f} units')
            state.pop('error',None)
            state.pop('tree',None)
            redraw(ctx)
        elif 'due' in state and time.monotonic()>=state['due']:
            state.pop('due')
            course=state['course']
            main=course['route']
            collision=state['collision']
            if state.pop('refit',False):
                if scene.gassar_route_collision:state['road_changed']=True
                elif state.get('resampled'):tb.fit_route_height(main,collision)
                if scene.gassar_fit_progress and not state.get('road_changed'):
                    base=tb.progress_widths(main,collision,scene.gassar_width,scene.gassar_progress_limit)
                    state['base']=base
                    path=next(o for o in scene.objects if o.get('gassar_path'))
                    override=np.asarray(tb.physics_for(path,main,'gassar_widths'))
                    course['progress_widths']=np.where(override>0,override,base).tolist()
                    if scene.gassar_corner_limit:tb.limit_corners(course)
            refresh(ctx,course,collision,quick=True)
            views[scene.session_uid].update(base=state['base'],unchecked=True,road_changed=state.get('road_changed'))
    except Exception as exc:
        state['error']=str(exc) or 'Check the main route'
        redraw(ctx)
    return .04


def nearest_span(scene,state):
    cursor=scene.cursor.location
    obj=bpy.context.edit_object
    if obj and obj.get('gassar_path') and obj.type in ('CURVE','MESH'):
        points=control_points(obj)
        for p in points:
            if getattr(p,'select_control_point',getattr(p,'select',False)):
                cursor=obj.matrix_world @ p.co.xyz
                break
    if 'tree' not in state:
        from mathutils.kdtree import KDTree
        tree=KDTree(len(state['spans']))
        for i,(a,b) in enumerate(state['spans']):tree.insert((a+b)*.5,i)
        tree.balance()
        state['tree']=tree
    return state['spans'][state['tree'].find(cursor)[1]]


class GASSAR_OT_change_gates(bpy.types.Operator):
    bl_idname='gassar.change_gates'
    bl_label='Change race checkpoints'
    bl_description='Redistribute 2 to 5 numbered gates along the shared course and preview the grid'
    bl_options={'UNDO'}
    step:bpy.props.IntProperty()

    def execute(self,ctx):
        s=ctx.scene
        old=s.gassar_checkpoints
        if not s.get('gassar_scratch') or not 2<=old+self.step<=5:return {'CANCELLED'}
        s.gassar_checkpoints=old+self.step
        try:
            if bpy.ops.gassar.preview_grid(clear=False)!={'FINISHED'}:
                raise ValueError('Fit a closed course first')
        except (RuntimeError,ValueError) as exc:
            s.gassar_checkpoints=old
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        invalidate(s)
        self.report({'INFO'},f'{s.gassar_checkpoints} checkpoints spaced along shared road')
        redraw(ctx)
        return {'FINISHED'}


class GASSAR_PT_width(bpy.types.Panel):
    bl_idname='GASSAR_PT_width'
    bl_label='Width & Depth'
    bl_category='GSSAR Map'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_order=0

    def draw(self,ctx):
        layout=self.layout
        s=ctx.scene
        obj=ctx.active_object
        visible=tso.visibility_control(layout,ctx)
        if not ctx.space_data.overlay.show_overlays:
            layout.prop(ctx.space_data.overlay,'show_overlays',text='Show Overlays',icon='HIDE_OFF')
        if visible and ctx.mode=='OBJECT' and 'tso_source' in s:
            box=layout.box()
            box.label(text='TSO Start / End Lines')
            if obj and obj.get('tso_line') and obj.visible_get():
                box.prop(obj,'gassar_line_width')
                box.prop(obj,'gassar_line_depth')
                line_panel(box,ctx,obj)
            else:
                box.prop(s,'gassar_measure_line')
                box.label(text='Select a start or end line')
            if 'tso_source' in s:
                lines=[o for o in tso.markers(s) if o.get('tso_line') and o.visible_get()]
                if not lines:box.label(text='No visible lines for this mission')
                for line in lines:
                    op=box.operator('gassar.measure',text='Focus '+line.name,icon='VIEWZOOM')
                    op.action='LINE'
                    op.target=line.name
        if s.get('gassar_scratch'):
            if ctx.mode=='OBJECT':
                box=layout.box()
                box.label(text=f'Race Checkpoints  {s.gassar_checkpoints} / 5')
                for step,title in ((1,'Add Checkpoint'),(-1,'Remove Checkpoint')):
                    row=box.row()
                    row.enabled=2<=s.gassar_checkpoints+step<=5
                    row.operator('gassar.change_gates',text=title,icon='ADD' if step>0 else 'REMOVE').step=step
                box.operator('gassar.preview_grid',text='Preview Gates & Grid').clear=False
                box.operator('gassar.preview_grid',text='Hide Gates & Grid').clear=True
            box=layout.box()
            box.label(text='Race Tracking')
            if ctx.mode=='OBJECT' or (ctx.edit_object and ctx.edit_object.get('gassar_path')):
                panel(box,ctx,ctx.mode!='OBJECT')
            else:box.label(text='Edit the main path to set widths')
        elif any(o.get('gassar_track')=='Link boundaries' for o in s.objects):
            box=layout.box()
            box.label(text='PC Track Width')
            panel(box,ctx,False,True)
        elif ctx.mode!='OBJECT':
            layout.label(text='Switch to Object Mode for TSO lines')
        else:
            layout.label(text='Track widths need a course path')
            layout.label(text='or imported PC link boundaries.')


def panel(box,ctx,editing,native=False):
    def button(row,label,action):
        row.operator('gassar.measure',text=label).action=action
    state=views.get(ctx.scene.session_uid)
    row=box.row(align=True)
    if not native:
        box.prop(ctx.scene,'gassar_corner_limit')
        if ctx.scene.gassar_corner_limit:
            if not ctx.scene.gassar_fit_progress:box.prop(ctx.scene,'gassar_straight_width')
            box.label(text='Bends may narrow below road width')
        button(box,'Inspect Grass Edges','GRASS')
    button(row,'Show Track Width' if not state else 'Refresh Width','NATIVE' if native else 'SHOW')
    if state:button(row,'Hide','HIDE')
    if editing:
        obj=ctx.edit_object
        points=control_points(obj)
        ids=selected(points)
        values=obj.get('gassar_widths')
        if values is not None and len(values)!=len(points):
            box.label(text='Point count changed. Clear widths.',icon='ERROR')
        elif ids:
            widths={values[i] if values is not None else 0 for i in ids}
            w=next(iter(widths))
            label='Mixed' if len(widths)>1 else (f'{w:.2f}' if w else 'Automatic')
            box.label(text=f'{len(ids)} selected / {label}')
        else:box.label(text='Select one or more points')
        slider=box.row()
        slider.enabled=bool(ids)
        slider.prop(ctx.scene,'gassar_point_width',slider=True)
        row=box.row(align=True)
        button(row,'Set Selected','SET')
        button(row,'Clear Selected','CLEAR')
        button(box,'Clear All Widths','RESET')
        button(box,'Snap Selected to Road','SNAP')
    if state:
        if state.get('error'):box.label(text=state['error'],icon='ERROR')
        if 'due' in state:box.label(text='Preview / road fit pending')
        box.label(text=state['summary'])
        a,b=nearest_span(ctx.scene,state)
        target='First selected' if editing and ids else 'At 3D cursor'
        box.label(text=f'{target}: {(b-a).length:.2f} units')
        box.label(text='Shift + Right Click near a waypoint')
        if native:return
        if 'due' not in state:
            box.label(text=f"{state.get('crossings',0)} tracking crossings")
            if 'grass' in state:box.label(text=state['grass'])
        box.label(text='Green main / Cyan alternate')
        box.label(text='Pink finish / Orange gates')
        if state.get('road_changed'):box.label(text='Refresh Width to refit road',icon='INFO')
        if 'due' in state or (state.get('unchecked') and not state['issues']):
            box.label(text='Check Course for diagnostics')
            return
        issues=state['issues']
        box.label(text=f'{len(issues)} marked issues in red')
        if issues:
            if state['index']>=0:box.label(text=issues[state['index']][0])
            row=box.row(align=True)
            button(row,'Previous','PREV')
            button(row,'Next','NEXT')


@bpy.app.handlers.persistent
def clear(*args):
    views.clear()
    bounds.clear()
    jumps.clear()
    tso._visibility.clear()
    parsed.cache_clear()


def register():
    global handler,text_handler
    bpy.types.Scene.gssar_show_hitboxes=bpy.props.BoolProperty(name='Show Hazard Hitboxes',
        description='Draw pink boxes around visible hazards and bumpers at the current frame. Requires viewport overlays',
        default=False,options=set())
    bpy.types.Scene.gassar_jump_buffer=bpy.props.IntProperty(name='Landing Buffer',default=16,min=0,max=512,
        description='Additional exported waypoints after each selected section. Alternate routes stop at the merge')
    bpy.utils.register_class(GASSAR_OT_jump_zone)
    bpy.utils.register_class(GASSAR_PT_jump_zone)
    bpy.utils.register_class(GASSAR_OT_measure)
    bpy.utils.register_class(GASSAR_OT_change_gates)
    bpy.utils.register_class(GASSAR_OT_reset_margins)
    bpy.utils.register_class(GASSAR_OT_jump_guide)
    bpy.types.Scene.gassar_pad_target=bpy.props.EnumProperty(items=[('NAV','Navigation','Orange box'),('COL','Collision','Blue box')])
    for key,n in [('gassar_nav_pad',5),('gassar_col_pad',6)]:
        setattr(bpy.types.Scene,key,bpy.props.FloatVectorProperty(size=n,min=0,max=500,description='Extra space on this face in Blender units'))
    for key,label,value in [('width','Full width',35),('above','Above route',30),('below','Below route',10)]:
        setattr(bpy.types.Scene,'gassar_jump_'+key,bpy.props.FloatProperty(name=label,min=.1,max=500,default=value))
    bpy.utils.register_class(GASSAR_OT_bounds)
    bpy.utils.register_class(GASSAR_PT_bounds)
    bpy.utils.register_class(GASSAR_PT_width)
    bpy.types.Scene.gassar_nav_extra=bpy.props.FloatProperty(name='Extra Nav Height',min=0,max=500,default=0,
        description='Experimentally extend the upper navigation bound in game units. Game reset behavior is unknown')
    bpy.types.Scene.gassar_reset_rails=bpy.props.BoolProperty(name='Reset Above Barriers',default=True)
    bpy.types.Scene.gassar_bound_boxes=bpy.props.BoolProperty(name='Navigation and Collision Boxes',default=True)
    bpy.types.Scene.gassar_bound_flags=bpy.props.BoolProperty(name='Highlight Weak Sticky Off',default=True)
    bpy.types.Scene.gassar_measure_line=bpy.props.BoolProperty(name='Show Trigger Outline',default=True)
    bpy.types.Scene.gassar_point_width=bpy.props.FloatProperty(name='Full Width',min=.1,max=500,soft_max=150,default=30,update=apply_width,description='Drag to set the tracking width of selected main waypoints')
    handler=bpy.types.SpaceView3D.draw_handler_add(draw,(),'WINDOW','POST_VIEW')
    text_handler=bpy.types.SpaceView3D.draw_handler_add(labels,(),'WINDOW','POST_PIXEL')
    bpy.app.handlers.load_pre.append(clear)
    bpy.app.handlers.depsgraph_update_post.append(changed)
    bpy.app.timers.register(live_update,persistent=True)


def unregister():
    bpy.app.timers.unregister(live_update)
    del bpy.types.Scene.gssar_show_hitboxes
    bpy.app.handlers.depsgraph_update_post.remove(changed)
    bpy.app.handlers.load_pre.remove(clear)
    bpy.types.SpaceView3D.draw_handler_remove(text_handler,'WINDOW')
    bpy.types.SpaceView3D.draw_handler_remove(handler,'WINDOW')
    clear()
    del bpy.types.Scene.gassar_point_width,bpy.types.Scene.gassar_measure_line
    bpy.utils.unregister_class(GASSAR_PT_bounds)
    bpy.utils.unregister_class(GASSAR_OT_bounds)
    bpy.utils.unregister_class(GASSAR_OT_jump_guide)
    bpy.utils.unregister_class(GASSAR_OT_reset_margins)
    for key in ('pad_target','nav_pad','col_pad','jump_width','jump_above','jump_below'):
        delattr(bpy.types.Scene,'gassar_'+key)
    del bpy.types.Scene.gassar_nav_extra,bpy.types.Scene.gassar_reset_rails
    del bpy.types.Scene.gassar_bound_boxes,bpy.types.Scene.gassar_bound_flags
    bpy.utils.unregister_class(GASSAR_PT_width)
    bpy.utils.unregister_class(GASSAR_OT_change_gates)
    bpy.utils.unregister_class(GASSAR_PT_jump_zone)
    bpy.utils.unregister_class(GASSAR_OT_jump_zone)
    del bpy.types.Scene.gassar_jump_buffer
    bpy.utils.unregister_class(GASSAR_OT_measure)

reset_color=(1.,.04,.28,1.)
nav_color=(1.,.46,.06,1.)
collision_color=(.15,.42,1.,1.)
loose_color=(1.,.95,.05,1.)
guide_color=(.94,.85,1.,1.)


def wire_box(low,high):
    corners=[world([high[j] if i&(1<<j) else low[j] for j in range(3)]) for i in range(8)]
    return [corners[k] for i in range(8) for bit in (1,2,4) if not i&bit for k in (i,i|bit)]


def bounds_data(course,collision):
    nav=NativeCourse.navigation(course)
    _,bottom,x0,z0,x1,z1,_,top=struct.unpack_from('<6fIf',nav,100)
    low,high=np.array(struct.unpack_from('<6f',collision,24)).reshape(2,3)
    n,m=struct.unpack_from('<2I',collision,8)
    vo,fo=struct.unpack_from('<2I',collision,48)
    v=np.frombuffer(collision,'<f4',n*4,vo).reshape(-1,4)[:,:3]
    f=np.frombuffer(collision,tb.collision_dtype(collision),m*6,fo).reshape(-1,6)
    flag,h=tb.SURFACES['RESET']
    mask=(f[:,3]==flag)&(f[:,4]==h%65536)&(f[:,5]==h//65536)
    faces=f[mask,:3]
    edges=faces[:,[0,1,1,2,2,0]].ravel()
    lines={reset_color:tb.blender_coords(v[edges]).astype('f'),collision_color:wire_box(low,high),loose_color:[]}
    # Read the actual outgoing links, including both exits of a fork.
    count,=struct.unpack_from('<I',nav,24)
    start,=struct.unpack_from('<I',nav,68)
    route=[]
    for i in range(count):
        at=start+176*i
        pt=world(struct.unpack_from('<3f',nav,at))
        flags,links,offset=struct.unpack_from('<I4xI4xI',nav,at+116)
        route.append((pt,flags))
        if flags&32:continue
        for j in range(links):
            dest,=struct.unpack_from('<I',nav,offset+j*160+124)
            lines[loose_color].extend((pt,world(struct.unpack_from('<3f',nav,dest))))
    nd,nu=NativeCourse.bounds_padding(course.get('nav_padding',[0]*5+[course.get('nav_extra',0)]))
    cd,cu=NativeCourse.bounds_padding(course.get('collision_padding',[0]*6))
    return dict(lines=lines,route=route,low=np.array([x0,bottom,z0])+nd,high=np.array([x1,top,z1])-nu,
                count=len(faces),col_low=low+cd,col_high=high-cu,collision_top=high[1]-cu[1])


def bound_lines(scene,state):
    lines=state['lines'].copy()
    if not scene.gassar_bound_flags:lines.pop(loose_color)
    if scene.gassar_bound_boxes:
        nav,col=tb.margins(scene)
        nd,nu=NativeCourse.bounds_padding(nav)
        cd,cu=NativeCourse.bounds_padding(col)
        top=state['high'][1]+nu[1]
        lines[nav_color]=wire_box(state['low']-nd,state['high']+nu)
        lines[collision_color]=wire_box(state['col_low']-cd,state['col_high']+cu)
        p=scene.cursor.location
        lines[guide_color]=[p,Vector((p.x,p.y,top))]
    else:lines.pop(collision_color)
    return lines


class GASSAR_OT_bounds(bpy.types.Operator):
    bl_idname='gassar.bounds'
    bl_label='Preview Out of Bounds'
    hide:bpy.props.BoolProperty(default=False,options={'SKIP_SAVE'})

    def execute(self,ctx):
        key=ctx.scene.session_uid
        bounds.pop(key,None)
        if not self.hide:
            try:bounds[key]=bounds_data(*tb.collect_course(ctx,route_only=True))
            except Exception as exc:
                self.report({'ERROR'},str(exc))
                return {'CANCELLED'}
            if ctx.area and ctx.area.type=='VIEW_3D':ctx.space_data.overlay.show_overlays=True
        redraw(ctx)
        return {'FINISHED'}


class GASSAR_PT_bounds(bpy.types.Panel):
    bl_label='Out of Bounds'
    bl_category='GSSAR Map'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_order=1

    @classmethod
    def poll(cls,ctx):
        return bool(ctx.scene.get('gassar_scratch'))

    def draw(self,ctx):
        s=ctx.scene
        ui=self.layout
        state=bounds.get(s.session_uid)
        row=ui.row(align=True)
        row.operator('gassar.bounds',text='Refresh Bounds' if state else 'Show Bounds').hide=False
        if state:row.operator('gassar.bounds',text='Hide').hide=True
        if state:
            ui.label(text=f"Red reset triangles: {state['count']}")
            ui.prop(s,'gassar_bound_boxes')
            ui.prop(s,'gassar_bound_flags')
            if s.gassar_bound_boxes:
                top=state['high'][1]+s.gassar_nav_extra
                ui.label(text=f"Orange nav top: {top:.1f}")
                ui.label(text=f"Blue collision top: {state['collision_top']+s.gassar_col_pad[5]:.1f}")
                ui.label(text=f"Cursor to nav top: {top-s.cursor.location.z:.1f}")
            if s.gassar_bound_flags:
                ui.label(text='Yellow = Weak Sticky off')
                pt,flags=min(state['route'],key=lambda item:(item[0]-s.cursor.location).length_squared)
                ui.label(text='Nearest waypoint: Weak Sticky '+('on' if flags&32 else 'off'))
            ui.label(text='Refresh after mesh or flag edits')
        box=ui.box()
        box.label(text='Extra space in Blender axes')
        box.prop(s,'gassar_pad_target',expand=True)
        nav=s.gassar_pad_target=='NAV'
        key='gassar_nav_pad' if nav else 'gassar_col_pad'
        for i,axis in enumerate('XYZ'):
            row=box.row(align=True)
            row.prop(s,key,index=i*2,text='-'+axis)
            if nav and i==2:row.prop(s,'gassar_nav_extra',text='+Z Up')
            else:row.prop(s,key,index=i*2+1,text='+'+axis)
        box.operator('gassar.reset_margins',text='Clear XYZ Margins')
        if ctx.edit_object and (ctx.edit_object.get('gassar_path') or ctx.edit_object.get('gassar_branch')):
            jump=ui.box()
            jump.label(text='Selected jump section')
            jump.prop(s,'gassar_jump_width')
            jump.prop(s,'gassar_jump_above')
            jump.prop(s,'gassar_jump_below')
            jump.operator('gassar.jump_guide')
            jump.label(text='Guide only. Excluded from export.')
        elif ctx.mode=='OBJECT':
            ui.label(text='Edit a route to preview jump clearance')
        box.label(text='Experimental, not a confirmed reset limit')
        box.prop(s,'gassar_auto_reset',text='Generate Reset Floor')
        if s.gassar_auto_reset:
            box.prop(s,'gassar_reset_drop')
            if s.gassar_route_collision:box.prop(s,'gassar_reset_rails')
        if ctx.mode=='OBJECT':
            ui.operator('gassar.tag',text='Mark Selected Mesh as Reset').role='RESET'
            if ctx.active_object and ctx.active_object.get('gassar_role')=='RESET':
                ui.operator('gassar.tag',text='Ignore Selected Mesh on Export').role='IGNORE'


class GASSAR_OT_reset_margins(bpy.types.Operator):
    bl_idname='gassar.reset_margins'
    bl_label='Clear XYZ Margins'
    bl_options={'UNDO'}

    def execute(self,ctx):
        s=ctx.scene
        if s.gassar_pad_target=='NAV':
            s.gassar_nav_pad=(0,)*5
            s.gassar_nav_extra=0
        else:s.gassar_col_pad=(0,)*6
        redraw(ctx)
        return {'FINISHED'}


def jump_geometry(obj,width,above,below):
    points=control_points(obj)
    ids=set(selected(points))
    if not ids:raise ValueError('Select a section of the route first')
    coords=np.array([tuple(obj.matrix_world @ p.co.xyz) for p in points])
    if obj.type=='MESH':
        import bmesh
        bm=bmesh.from_edit_mesh(obj.data)
        bm.verts.index_update()
        edges=[tuple(v.index for v in e.verts) for e in bm.edges]
    else:
        edges=[(i,i+1) for i in range(len(points)-1)]
        if obj.data.splines[0].use_cyclic_u:edges.append((len(points)-1,0))
    adj=[[] for p in points]
    for i,j in edges:
        adj[i].append(j)
        adj[j].append(i)
    links=[(i,j) for i,j in edges if i in ids and j in ids]
    if not links:raise ValueError('Select at least two adjacent waypoints')
    verts=[]
    faces=[]
    rings={}
    for i,j in links:
        along=coords[j]-coords[i]
        for k in (i,j):
            if k in rings:continue
            if len(adj[k])>2:raise ValueError('Choose a path without forks')
            directions=tb.unit(coords[adj[k]]-coords[k])
            tangent=directions[-1]-directions[0] if len(directions)==2 else directions[0]
            if tangent@along<0:tangent=-tangent
            right=np.cross(tangent,[0,0,1.])
            if np.linalg.norm(right)<1e-6:raise ValueError('Check vertical or reversing points')
            side=right*(width*.5/np.linalg.norm(right))
            rings[k]=(len(verts),side)
            for sign,h in ((-1,-below),(1,-below),(1,above),(-1,above)):
                verts.append(tuple(coords[k]+side*sign+[0,0,h]))
        a,side=rings[i]
        b,other=rings[j]
        order=[0,1,2,3] if side@other>=0 else [1,0,3,2]
        for k in range(4):
            q=(k+1)%4
            faces.append((a+k,a+q,b+order[q],b+order[k]))
    return verts,faces


class GASSAR_OT_jump_guide(bpy.types.Operator):
    bl_idname='gassar.jump_guide'
    bl_label='Create Jump Guide'
    bl_description='Create an editable wire mesh along adjacent selected control points. No gameplay effect'
    bl_options={'UNDO'}

    def execute(self,ctx):
        s=ctx.scene
        try:verts,faces=jump_geometry(ctx.edit_object,s.gassar_jump_width,s.gassar_jump_above,s.gassar_jump_below)
        except (ValueError,IndexError) as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        data=bpy.data.meshes.new('Jump clearance')
        data.from_pydata(verts,[],faces)
        data.update()
        guide=bpy.data.objects.new('Jump guide',data)
        guide['gassar_role']='IGNORE'
        guide['gassar_jump_guide']=True
        guide.display_type='WIRE'
        guide.hide_render=True
        guide.show_in_front=True
        s.collection.objects.link(guide)
        self.report({'INFO'},'Created a separate wire guide. Edit or delete it in Object Mode.')
        return {'FINISHED'}


sticky_on=(.16,1.,.22,1.)
sticky_back=(1.,.35,.01,1.)


def jump_preview(course):
    nav=NativeCourse.navigation(course)
    count=struct.unpack_from('<I',nav,24)[0]
    start=struct.unpack_from('<I',nav,68)[0]
    lines={sticky_on:[],loose_color:[],sticky_back:[]}
    returns=set()
    off=[]
    for i in range(count):
        at=start+i*176
        pos=world(struct.unpack_from('<3f',nav,at))
        flags,n,links=struct.unpack_from('<I4xI4xI',nav,at+116)
        on=bool(flags&32)
        if not on:off.append(i+1)
        for k in range(n):
            dest=struct.unpack_from('<I',nav,links+k*160+124)[0]
            end=world(struct.unpack_from('<3f',nav,dest))
            lines[sticky_on if on else loose_color].extend((pos,end))
            if on or not struct.unpack_from('<I',nav,dest+116)[0]&32:continue
            returns.add((dest-start)//176+1)
            link=struct.unpack_from('<I',nav,dest+132)[0]
            a,b=[world(struct.unpack_from('<3f',nav,link+j)) for j in (16,32)]
            lines[sticky_back].extend((a,b,end,end+Vector((0,0,6))))
    return dict(lines=lines,off=off,returns=sorted(returns))


def jump_indices(obj,course,buffer):
    from mathutils.kdtree import KDTree
    points=control_points(obj)
    branch=obj.get('gassar_branch')
    ids={i for i in selected(points) if not points[i].hide}
    if branch:ids.difference_update((0,len(points)-1))
    if not ids:raise ValueError('Select route points first. Shared endpoints belong to the main path.')
    coords=tb.game_coords(np.array([tuple(obj.matrix_world @ p.co.xyz) for p in points]))
    if branch:
        fork=next((f for f in tb.branches(course.get('branch')) if f.get('object')==obj.name),None)
        if not fork:raise ValueError('Refresh the route after editing alternate curves')
    route=np.asarray(fork['points'] if branch else course['route'])
    def nearest(src,dst):
        tree=KDTree(len(src))
        for i,p in enumerate(src):tree.insert(p,i)
        tree.balance()
        return [tree.find(p)[1] for p in dst]
    controls=nearest(coords,route)
    targets=nearest(route,coords)
    chosen={i for i,j in enumerate(controls) if j in ids}
    if not chosen:chosen={targets[i] for i in ids}
    extra=set()
    for i in chosen:
        if i+1 in chosen:continue
        for step in range(1,min(buffer,len(route))+1):
            if branch and i+step>=len(route):break
            extra.add((i+step)%len(route))
    ids.update(i for i,j in enumerate(targets) if j in extra)
    ids.update(controls[j] for j in chosen|extra)
    if branch:ids.difference_update((0,len(points)-1))
    return ids,route,points,branch


class GASSAR_OT_jump_zone(bpy.types.Operator):
    bl_idname='gassar.jump_zone'
    bl_label='Jump Zone'
    bl_options={'UNDO'}
    action:bpy.props.StringProperty(default='SHOW')

    def execute(self,ctx):
        s=ctx.scene
        uid=s.session_uid
        if self.action=='HIDE':
            jumps.pop(uid,None)
            redraw(ctx)
            return {'FINISHED'}
        obj=ctx.edit_object
        old=None
        changed_flags=False
        try:
            course,_=tb.collect_course(ctx,route_only=True)
            if self.action in ('SET','RESTORE'):
                if not obj or not (obj.get('gassar_path') or obj.get('gassar_branch')):
                    raise ValueError('Edit the main or alternate path first')
                buffer=s.gassar_jump_buffer if self.action=='SET' else 0
                ids,route,points,branch=jump_indices(obj,course,buffer)
                old=list(obj['gassar_physics']) if 'gassar_physics' in obj else None
                values=old.copy() if old is not None else [0]*len(points)
                if len(values)!=len(points):raise ValueError('Waypoint count changed. Check physics assignments.')
                for i in ids:
                    if self.action=='SET':values[i]&=~32
                    elif not values[i]&1:values[i]|=32
                    else:raise ValueError('Disable regular Sticky before restoring Weak Sticky')
                obj['gassar_physics']=values
                changed_flags=True
                n=len(course['route'])
                total=n+tb.branch_count(course)
                flags=list(course.get('waypoint_physics',[0]*total))
                offset=n if branch else 0
                if branch:
                    for f in tb.branches(course.get('branch')):
                        if f.get('object')==obj.name:break
                        offset+=len(f['points'])
                flags[offset:offset+len(route)]=tb.physics_for(obj,route)
                course['waypoint_physics']=flags
            jumps[uid]=jump_preview(course)
            if uid in bounds:
                bounds[uid]['route']=[(p,flags) for (p,_),flags in zip(bounds[uid]['route'],course.get('waypoint_physics',[0]*len(bounds[uid]['route'])))]
                bounds[uid]['lines'][loose_color]=jumps[uid]['lines'][loose_color]
                bounds[uid].pop('batches',None)
            if ctx.area and ctx.area.type=='VIEW_3D':ctx.space_data.overlay.show_overlays=True
            redraw(ctx)
            return {'FINISHED'}
        except Exception as exc:
            if changed_flags:
                if old is None:del obj['gassar_physics']
                else:obj['gassar_physics']=old
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}


class GASSAR_PT_jump_zone(bpy.types.Panel):
    bl_label='Jump Zone'
    bl_category='GSSAR Map'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_order=1

    @classmethod
    def poll(cls,ctx):
        return bool(ctx.scene.get('gassar_scratch'))

    def draw(self,ctx):
        s=ctx.scene
        obj=ctx.edit_object
        ui=self.layout
        state=jumps.get(s.session_uid)
        row=ui.row(align=True)
        row.operator('gassar.jump_zone',text='Refresh Weak Sticky' if state else 'Show Weak Sticky').action='SHOW'
        if state:row.operator('gassar.jump_zone',text='Hide').action='HIDE'
        if obj and (obj.get('gassar_path') or obj.get('gassar_branch')):
            ui.prop(s,'gassar_jump_buffer')
            ui.label(text='Extra waypoints after selection')
            ui.operator('gassar.jump_zone',text='Apply Jump Zone').action='SET'
            ui.operator('gassar.jump_zone',text='Restore Weak Sticky on Selection').action='RESTORE'
        else:ui.label(text='Select route points in Edit Mode')
        if state:
            ui.label(text='Green enabled / Yellow disabled')
            ui.label(text='Orange = Weak Sticky resumes')
            ids=state['returns']
            ui.label(text='Resumes at '+(', '.join(map(str,ids[:6]))+(' ...' if len(ids)>6 else '') if ids else 'no transitions'))
            ui.label(text='Refresh after manual flag or path edits')

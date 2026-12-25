"""Standalone course collision tools and optional material baking."""
import time
import bpy
import bmesh
import numpy as np
from mathutils.bvhtree import BVHTree
from . import TrackBuilder as tb
from .sections import section

FACE_KEY='gassar_collision_face'
PAINT={-1:'No collision',0:'Object default',1:'Road',2:'Wall',3:'Reset'}
LIMIT=65535
budgets={}
pending={}
signatures={}


def active_proxy(scene):
    obj=scene.gassar_proxy_object
    if not scene.gassar_use_proxy or not obj or obj.name not in scene.objects:return None
    if not obj.get('gassar_wall_proxy'):return None
    return obj


def append_collision(batches,role,xyz,faces,paint,skip_walls):
    default='WALL' if role=='WALL_COLLISION' else role
    roles={0:default,1:'ROAD',2:'WALL',3:'RESET'}
    for code,kind in roles.items():
        if kind not in tb.SURFACES or (skip_walls and kind=='WALL'):continue
        if not paint and code:continue
        subset=faces[paint[0]==code] if paint else faces
        if not len(subset):continue
        if code==1:
            a,b,c=xyz[subset].transpose(1,0,2)
            down=np.cross(b-a,c-a)[:,1]<0
            subset[down]=subset[down,::-1]
        batches.append((kind,xyz,subset))


def compact(batches):
    # Share positions at export precision and omit degenerate faces.
    if not batches:return np.empty((0,3),'f'),np.empty((0,3),'i')
    triangles=np.vstack([np.asarray(v,'f')[f] for _,v,f in batches])
    a,b,c=triangles.transpose(1,0,2)
    valid=np.linalg.norm(np.cross(b-a,c-a),axis=1)>1e-8
    points=triangles[valid].reshape(-1,3)
    points[points==0]=0
    _,indices,remap=np.unique(points.view('V12').ravel(),return_index=True,return_inverse=True)
    return points[indices],remap.reshape(-1,3).astype('i')


def counts(batches):
    v,f=compact(batches)
    return len(v),len(f)


def measure(ctx):
    s=ctx.scene
    batches=tb.collect_course(ctx,collision_mode='BUDGET')
    vertices,faces=counts(batches)
    walls=sum(len(f) for k,v,f in batches if k=='WALL')
    if s.gassar_vertical_walls:
        for role,xyz,triangles in batches:
            if tb.SURFACES[role][0]!=32769:continue
            a,b,c=np.asarray(xyz,'f')[triangles].transpose(1,0,2)
            normal=np.cross(b-a,c-a)
            walls+=int(tb.vertical_faces(normal).sum())
    return vertices,faces,walls


def invalidate(scene):
    pending[scene.session_uid]=time.monotonic()+.65


@bpy.app.handlers.persistent
def changed(scene,depsgraph):
    if not getattr(scene,'gassar_live_budget',False):return
    for change in depsgraph.updates:
        if not (change.is_updated_geometry or change.is_updated_transform):continue
        obj=change.id
        if isinstance(obj,bpy.types.Object) and (obj.get('gassar_path') or obj.get('gassar_branch')
                or obj.get('gassar_role') in tb.SURFACES or obj.get('gassar_role')=='WALL_COLLISION'
                or (obj.type=='MESH' and FACE_KEY in obj.data.attributes)):
            invalidate(scene)
            return


def update_budget(ctx):
    key=ctx.scene.session_uid
    try:budgets[key]=measure(ctx)
    except Exception as exc:budgets[key]=str(exc)
    pending.pop(key,None)
    if ctx.screen:
        for area in ctx.screen.areas:
            if area.type=='VIEW_3D':area.tag_redraw()


def settings(scene):
    return (scene.gassar_auto_reset,scene.gassar_reset_drop,scene.gassar_reset_rails,
            scene.gassar_route_collision,scene.gassar_wall_height,scene.gassar_width,
            scene.gassar_resolve_ground,scene.gassar_auto_route,scene.gassar_spacing,
            scene.gassar_collision32,scene.gassar_use_proxy,
            tuple((o.session_uid,o.get('gassar_role'),len(o.data.polygons))
                  for o in scene.objects if o.type=='MESH'))


def tick():
    ctx=bpy.context
    s=ctx.scene
    if s and s.get('gassar_scratch') and getattr(s,'gassar_live_budget',False):
        key=s.session_uid
        signature=settings(s)
        if signatures.get(key)!=signature:
            signatures[key]=signature
            invalidate(s)
        if key in pending and time.monotonic()>=pending[key]:update_budget(ctx)
    return .35


@bpy.app.handlers.persistent
def clear(*args):
    budgets.clear()
    pending.clear()
    signatures.clear()


class GASSAR_OT_budget(bpy.types.Operator):
    bl_idname='gassar.collision_budget'
    bl_label='Update Budget'

    def execute(self,ctx):
        update_budget(ctx)
        return {'FINISHED'}


class GASSAR_OT_face_collision(bpy.types.Operator):
    bl_idname='gassar.face_collision'
    bl_label='Paint Collision'
    bl_options={'REGISTER','UNDO'}
    value:bpy.props.IntProperty(min=-1,max=3)
    find:bpy.props.BoolProperty(default=False,options={'SKIP_SAVE'})

    def execute(self,ctx):
        obj=ctx.edit_object
        if not obj or obj.type!='MESH':return {'CANCELLED'}
        bm=bmesh.from_edit_mesh(obj.data)
        layer=bm.faces.layers.int.get(FACE_KEY)
        if self.find:
            bpy.ops.mesh.select_mode(type='FACE')
            bpy.ops.mesh.select_all(action='DESELECT')
            for face in bm.faces:
                if not face.hide and (face[layer] if layer else 0)==self.value:face.select_set(True)
        else:
            if not any(face.select and not face.hide for face in bm.faces):
                self.report({'ERROR'},'Select faces to paint')
                return {'CANCELLED'}
            if layer is None:layer=bm.faces.layers.int.new(FACE_KEY)
            for face in bm.faces:
                if face.select and not face.hide:face[layer]=self.value
        bmesh.update_edit_mesh(obj.data,destructive=False)
        invalidate(ctx.scene)
        return {'FINISHED'}


def auto_walls(ctx,fixed,v,f,distance):
    """Keep connected walls together so reduction doesn't split a barrier at a distance cutoff."""
    nv,nf=counts(fixed)
    if max(nv,nf)>=LIMIT:
        raise ValueError(f'Ground and reset surfaces alone need {nf:,} triangles and {nv:,} vertices. Simplify those meshes first.')
    if max(counts(fixed+[('WALL',v,f)]))<=LIMIT:
        return v,f,len(f),len(f)
    parent=np.arange(len(v),dtype=np.int32)
    while True:
        roots=parent[f]
        low=roots.min(axis=1)
        if np.all(roots==low[:,None]):break
        np.minimum.at(parent,roots,low[:,None])
        parent=parent[parent]
    component=parent[f[:,0]]
    nearest=np.full(len(v),np.inf)
    np.minimum.at(nearest,component,distance)
    sizes=np.bincount(component,minlength=len(v))
    # Reserve room for reducing large connected walls, including those touching the road.
    budget=LIMIT-nf
    protect=np.zeros(len(v),bool)
    room=min(int(.35*budget),(LIMIT-nv)//3)
    for k in np.argsort(nearest):
        if nearest[k]>10:break
        if sizes[k]<=room:
            protect[k]=True
            room-=sizes[k]
    mask=protect[component]
    exact=f[mask]
    rest=compact([('WALL',v,f[~mask])])
    target=min(budget-len(exact),len(rest[1])-1)
    fixed_v,_=counts(fixed+[('WALL',v,exact)])
    for _ in range(7):
        if target<1:break
        reduced=tb.reduce_walls(ctx,[('WALL',*rest)],[],budget=target)
        xyz,faces=compact([('WALL',v,exact)]+reduced)
        vertices,triangles=counts(fixed+[('WALL',xyz,faces)])
        if max(vertices,triangles)<=LIMIT:
            return xyz,faces,len(exact),len(f)
        target=int(target*.96*(LIMIT-fixed_v)/max(1,vertices-fixed_v))
    raise ValueError('Could not fit both PC limits. Remove collision from decorative meshes and retry.')


def build_proxy(ctx,automatic=False):
    scene=ctx.scene
    if scene.gassar_route_collision:raise ValueError('Disable Road and walls from route to use painted walls')
    source=tb.collect_course(ctx,collision_mode='SOURCE')
    walls=[b for b in source if b[0]=='WALL']
    fixed=[b for b in source if b[0]!='WALL']
    roads=[b for b in fixed if b[0] in tb.GROUND_PRESETS or b[0]=='COLLISION']
    if not walls:raise ValueError('Mark barrier meshes or paint wall faces first')
    rv,rf=compact(roads)
    if not len(rf):raise ValueError('No drivable road for measuring distance')
    tree=BVHTree.FromPolygons(rv.tolist(),rf.tolist(),all_triangles=True)
    v,f=compact(walls)
    if not len(f):raise ValueError('No valid wall triangles')
    # Remove duplicate triangles of identical winding. Keep two-sided walls.
    canonical=np.take_along_axis(f,(f.argmin(1)[:,None]+np.arange(3))%3,axis=1)
    f=f[np.sort(np.unique(canonical,axis=0,return_index=True)[1])]
    triangles=v[f]
    centers=triangles.mean(1)
    radius=np.linalg.norm(triangles-centers[:,None],axis=2).max(1)
    distance=np.array([tree.find_nearest(p)[-1] for p in centers])-radius
    if automatic:return auto_walls(ctx,fixed,v,f,distance)
    near=scene.gassar_protect_distance
    far=scene.gassar_far_distance
    if far<=near:raise ValueError('Far distance must exceed the protected distance')
    exact=f[distance<=near]
    frozen=fixed+([('WALL',v,exact)] if len(exact) else [])
    verts,faces=counts(frozen)
    budget=min(scene.gassar_wall_target-len(exact),LIMIT-faces)
    if budget<0 or verts>LIMIT:
        raise ValueError(f'Protected geometry needs {faces:,} triangles and {verts:,} vertices. Lower protection or raise the wall target.')
    groups=[f[(distance>near)&(distance<=far)],f[distance>far]]
    # Allocate more of the remaining detail to the middle distance.
    for attempt in range(5):
        quota=int(budget*.9**attempt)
        weights=[len(groups[0]),len(groups[1])*scene.gassar_far_weight]
        middle=min(len(groups[0]),round(quota*weights[0]/max(sum(weights),1)))
        distant=min(len(groups[1]),quota-middle)
        middle=min(len(groups[0]),quota-distant)
        output=frozen[len(fixed):]
        for band,limit in zip(groups,(middle,distant)):
            if not len(band):continue
            if not limit:raise ValueError('No budget left for distant walls. Lower the protected distance.')
            if limit>=len(band):output.append(('WALL',v,band))
            else:
                bv,bf=compact([('WALL',v,band)])
                output+=tb.reduce_walls(ctx,[('WALL',bv,bf)],[],budget=limit)
        xyz,faces=compact(output)
        if len(faces) and max(counts(fixed+[('WALL',xyz,faces)]))<=LIMIT:
            return xyz,faces,len(exact),len(f)
    raise ValueError('Too many vertices. Lower the wall target or protected distance.')


class GASSAR_OT_proxy(bpy.types.Operator):
    bl_idname='gassar.build_wall_proxy'
    bl_label='Generate Wall Proxy'
    bl_description='Build an editable wall collision mesh from the source walls. Auto mode fits both PC limits and preserves ground and reset geometry'
    bl_options={'UNDO'}
    automatic:bpy.props.BoolProperty(default=False,options={'SKIP_SAVE'})

    def execute(self,ctx):
        s=ctx.scene
        try:
            v,f,protected,total=build_proxy(ctx,self.automatic)
        except Exception as exc:
            self.report({'ERROR'},str(exc))
            return {'CANCELLED'}
        data=bpy.data.meshes.new('Wall collision proxy')
        data.from_pydata(tb.blender_coords(v).tolist(),[],f.tolist())
        data.update()
        obj=bpy.data.objects.new('Wall collision proxy',data)
        obj['gassar_wall_proxy']=True
        obj['gassar_role']='WALL_COLLISION'
        obj['gassar_protected']=protected
        obj['gassar_source_walls']=total
        obj.display_type='WIRE'
        obj.hide_render=True
        s.collection.objects.link(obj)
        prior=active_proxy(s)
        if prior:prior.hide_set(True)
        s.gassar_proxy_object=obj
        s.gassar_use_proxy=True
        bpy.ops.object.select_all(action='DESELECT')
        obj.select_set(True)
        ctx.view_layer.objects.active=obj
        update_budget(ctx)
        self.report({'INFO'},f'{total:,} unique walls to {len(f):,}. Kept {protected:,} nearby triangles unchanged.')
        return {'FINISHED'}



def material_layers(material,layers):
    if not material or not material.gassar_finish or not material.gassar_detail:return layers
    return tuple(layers)+((material.gassar_detail,material.gassar_detail_mode,material.gassar_detail_amount,True),)


def bake_finish(xyz,faces,mats,names,shading,tints):
    """Bake a directional light and fixed-view panorama into PC vertex tints."""
    for i in np.unique(mats):
        if i>=len(names):continue
        material=bpy.data.materials.get(names[i])
        if not material or not material.gassar_finish:continue
        m=material
        ids=np.flatnonzero(mats==i)
        if tints is None:tints=np.full((*faces.shape,3),255,'u1')
        if shading:
            normals=tb.blender_coords(shading[0][ids].astype('f'))
        else:
            a,b,c=tb.blender_coords(xyz[faces[ids]]).transpose(1,0,2)
            normals=np.repeat(np.cross(b-a,c-a)[:,None,:],3,axis=1)
        normals=tb.unit(normals)
        direction=tb.unit(np.array(m.gassar_light_dir))
        light=np.maximum(0,normals@direction)[...,None]
        rgb=(tints[ids].astype('f')/255.)**2.2
        rgb*=1-m.gassar_light_mix+m.gassar_light_mix*(.25+.75*light)*np.array(m.gassar_light_color)
        env=m.gassar_panorama
        if env and m.gassar_reflect>0:
            w,h=env.size
            if not w or not h or w*h>16777216:raise ValueError('Check panorama size for '+m.name)
            pixels=np.empty(w*h*4,'f')
            env.pixels.foreach_get(pixels)
            sky=pixels.reshape(h,w,4)[:,:,:3]
            view=tb.unit(np.array(m.gassar_view_dir))
            dot=normals@view
            ray=2*dot[...,None]*normals-view
            x=np.floor((np.arctan2(ray[...,1],ray[...,0])/(2*np.pi)+.5)*w).astype('i')%w
            y=np.clip((np.arcsin(np.clip(ray[...,2],-1,1))/np.pi+.5)*h,0,h-1).astype('i')
            sampled=sky[y,x]
            weight=m.gassar_reflect*(.35+.65*(1-np.abs(dot))**5)[...,None]
            rgb=rgb*(1-weight)+np.maximum(sampled,0)*weight
        if not np.isfinite(rgb).all():raise ValueError('Check lighting or environment on '+m.name)
        tints[ids]=np.rint(255*np.clip(rgb,0,1)**(1/2.2))
    return tints


class GASSAR_OT_proxy_view(bpy.types.Operator):
    bl_idname='gassar.wall_proxy_view'
    bl_label='Show Wall Proxy'
    bl_options={'UNDO'}

    def execute(self,ctx):
        obj=ctx.scene.gassar_proxy_object
        if not obj or obj.name not in ctx.view_layer.objects:return {'CANCELLED'}
        if obj.hide_get():
            obj.hide_set(False)
            bpy.ops.object.select_all(action='DESELECT')
            obj.select_set(True)
            ctx.view_layer.objects.active=obj
        else:obj.hide_set(True)
        return {'FINISHED'}


class GASSAR_PT_collision_tools(bpy.types.Panel):
    bl_label='Collision Tools'
    bl_category='Gassar Map'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_order=2

    @classmethod
    def poll(cls,ctx):return bool(ctx.scene.get('gassar_scratch'))

    def draw(self,ctx):
        ui=self.layout
        s=ctx.scene
        obj=ctx.active_object
        key=s.session_uid
        box=ui.box()
        row=box.row(align=True)
        row.prop(s,'gassar_live_budget')
        row.operator('gassar.collision_budget',text='Update',icon='FILE_REFRESH')
        result=budgets.get(key)
        if isinstance(result,str):box.label(text=result,icon='ERROR')
        elif result:
            nv,nf,nw=result
            for label,n in [('Triangles',nf),('Vertices',nv)]:
                row=box.row()
                row.alert=n>LIMIT
                row.progress(factor=min(1.,n/LIMIT),text=f'{label} {n:,} / 65,535')
            box.label(text=f'{nw:,} wall triangles')
            if s.gassar_collision32:box.label(text='32-bit source / PC limits shown')
            if s.gassar_reduce_walls and not active_proxy(s) and not s.gassar_collision32:
                box.label(text='Before automatic wall reduction')
            if key in pending:box.label(text='Updating after edits...' if s.gassar_live_budget else 'Update after edits')
        row=ui.row()
        row.enabled=ctx.mode=='OBJECT' and not s.gassar_route_collision
        row.operator('gassar.build_wall_proxy',text='Auto Simplify Collision',icon='MOD_DECIM').automatic=True
        proxy=s.gassar_proxy_object
        if proxy and 'gassar_source_walls' in proxy and proxy.name in s.objects:
            if active_proxy(s):
                ui.label(text=f"Unique walls: {proxy['gassar_source_walls']:,} to {len(proxy.data.loop_triangles):,} triangles")
                ui.label(text='Rebuild after edits. Check barriers for gaps.',icon='INFO')
            ui.prop(s,'gassar_use_proxy')
        elif ctx.mode!='OBJECT':
            ui.label(text='Switch to Object Mode to simplify',icon='INFO')
        ui.prop(s,'gassar_vertical_walls')
        if s.gassar_vertical_walls:ui.label(text='Avoid on loops and wall rides',icon='INFO')
        if s.gassar_route_collision:
            ui.label(text='Route replaces painted roads and walls',icon='INFO')
        if obj and obj.type=='MESH' and ctx.mode=='EDIT_MESH':
            box=ui.box()
            box.label(text='Paint Selected Faces')
            if obj.get('gassar_role') in ('SKY','IGNORE','OCEAN','POOL','SHADOW_ONLY') or obj.get('gassar_path'):
                box.label(text='Choose a course mesh',icon='INFO')
            else:
                if obj.data.users>1:box.label(text='Shared mesh affects all copies',icon='INFO')
                for code,title in PAINT.items():
                    row=box.row(align=True)
                    op=row.operator('gassar.face_collision',text=title)
                    op.value=code
                    op.find=False
                    op=row.operator('gassar.face_collision',text='Select')
                    op.value=code
                    op.find=True
                if active_proxy(s) and obj!=active_proxy(s):
                    box.label(text='Regenerate proxy after wall edits')
        elif ctx.mode=='OBJECT':
            ui.label(text='Edit a mesh to paint face collision')
        box=section(ui,'wall_proxy','Wall Proxy',False)
        if box:
            box.prop(s,'gassar_protect_distance')
            box.prop(s,'gassar_far_distance')
            box.prop(s,'gassar_far_weight')
            box.prop(s,'gassar_wall_target')
            if s.gassar_proxy_object:
                box.prop(s,'gassar_use_proxy')
                box.prop(s,'gassar_proxy_object',text='Mesh')
                if active_proxy(s):box.label(text='Replaces all source walls on export')
                if ctx.mode=='OBJECT' and s.gassar_proxy_object.name in ctx.view_layer.objects:
                    box.operator('gassar.wall_proxy_view',text='Show Wall Proxy' if s.gassar_proxy_object.hide_get() else 'Hide Wall Proxy')
            row=box.row()
            row.enabled=ctx.mode=='OBJECT' and not s.gassar_route_collision
            row.operator('gassar.build_wall_proxy')
            box.label(text='Check simplified sections for gaps',icon='INFO')
        if obj and obj.type=='MESH' and obj.active_material:
            m=obj.active_material
            box=section(ui,'material_finish','Advanced Material',True)
            if box:
                box.label(text=m.name)
                box.prop(m,'gassar_finish')
                if m.gassar_finish:
                    box.label(text='Detail over Base Color image')
                    box.template_ID(m,'gassar_detail',open='image.open')
                    if m.gassar_detail:
                        box.prop(m,'gassar_detail_mode')
                        box.prop(m,'gassar_detail_amount')
                    box.prop(m,'gassar_light_mix')
                    if m.gassar_light_mix:
                        box.prop(m,'gassar_light_dir')
                        box.prop(m,'gassar_light_color')
                    box.label(text='Fixed-view environment tint')
                    box.template_ID(m,'gassar_panorama',open='image.open')
                    if m.gassar_panorama:
                        box.prop(m,'gassar_view_dir')
                        box.prop(m,'gassar_reflect')
                    box.label(text='Baked on export, shared by material')


classes=(GASSAR_OT_proxy_view,GASSAR_OT_budget,GASSAR_OT_face_collision,GASSAR_OT_proxy,GASSAR_PT_collision_tools)


def refresh_budget(self,ctx):invalidate(self)


def register():
    for cls in classes:bpy.utils.register_class(cls)
    p=bpy.props
    s=bpy.types.Scene
    s.gassar_vertical_walls=p.BoolProperty(name='Treat vertical ground as walls',default=False,update=refresh_budget,
        description='Export drivable faces steeper than 75.5 degrees as barriers. Includes painted road. Leave off for intentional wall rides')
    s.gassar_proxy_object=p.PointerProperty(type=bpy.types.Object,poll=lambda self,o:bool(o.get('gassar_wall_proxy')),update=refresh_budget)
    s.gassar_use_proxy=p.BoolProperty(name='Use Wall Proxy',update=refresh_budget)
    s.gassar_live_budget=p.BoolProperty(name='Live Budget',update=refresh_budget,description='Update the PC collision counts after editing pauses')
    s.gassar_wall_target=p.IntProperty(name='Wall triangle target',min=1,max=65535,default=48000)
    s.gassar_protect_distance=p.FloatProperty(name='Keep exact within',min=0,max=500,default=10)
    s.gassar_far_distance=p.FloatProperty(name='Far distance',min=.1,max=5000,default=35)
    s.gassar_far_weight=p.FloatProperty(name='Far detail weight',min=.01,max=1,default=.15,
        description='Relative triangle budget for distant walls compared to the middle distance')
    m=bpy.types.Material
    m.gassar_finish=p.BoolProperty(name='Bake Advanced Material')
    m.gassar_detail=p.PointerProperty(type=bpy.types.Image,name='Detail image')
    m.gassar_detail_mode=p.EnumProperty(name='Blend',items=[(k,k.title(),'') for k in ('MULTIPLY','OVERLAY','SCREEN','ADD','MIX')])
    m.gassar_detail_amount=p.FloatProperty(name='Detail strength',min=0,max=1,default=.4)
    m.gassar_light_mix=p.FloatProperty(name='Directional lighting',min=0,max=1,default=.25)
    m.gassar_light_dir=p.FloatVectorProperty(name='Light direction',subtype='DIRECTION',default=(.36,-.48,.8))
    m.gassar_light_color=p.FloatVectorProperty(name='Light tint',subtype='COLOR',default=(1,.96,.89),min=0,max=1)
    m.gassar_panorama=p.PointerProperty(type=bpy.types.Image,name='Equirectangular image')
    m.gassar_view_dir=p.FloatVectorProperty(name='View direction',subtype='DIRECTION',default=(0,-.8,.6))
    m.gassar_reflect=p.FloatProperty(name='Reflection strength',min=0,max=1,default=.35)
    bpy.app.handlers.depsgraph_update_post.append(changed)
    bpy.app.handlers.load_pre.append(clear)
    bpy.app.timers.register(tick,persistent=True)


def unregister():
    bpy.app.timers.unregister(tick)
    bpy.app.handlers.load_pre.remove(clear)
    bpy.app.handlers.depsgraph_update_post.remove(changed)
    clear()
    for name in ('vertical_walls','proxy_object','use_proxy','live_budget','wall_target','protect_distance','far_distance','far_weight'):
        delattr(bpy.types.Scene,'gassar_'+name)
    for name in ('finish','detail','detail_mode','detail_amount','light_mix','light_dir','light_color','panorama','view_dir','reflect'):
        delattr(bpy.types.Material,'gassar_'+name)
    for cls in reversed(classes):bpy.utils.unregister_class(cls)


import bpy, bmesh, math, sys, os
from math import radians as R

# blender -b -P sprites.py -- <rawdir>
RAW = sys.argv[sys.argv.index('--') + 1]
os.makedirs(RAW, exist_ok=True)
C, S = 2.0, 4.0
PXU = math.sqrt(2) * C * S
CARCOL = ['#e53935', '#fdd835', '#1e88e5', '#fafafa', '#43a047', '#fb8c00']
PEDCOL = ['#222222', '#c0392b', '#2980b9', '#f1c40f', '#ecf0f1', '#8e44ad', '#27ae60']
SKIN = ['#f1c27d', '#c68642', '#8d5524']


def lin(h):
    h = h.lstrip('#')
    return [(int(h[i:i + 2], 16) / 255) ** 2.2 for i in (0, 2, 4)] + [1]


bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = 'CYCLES'
sc.cycles.device = 'CPU'
sc.cycles.samples = 40
sc.cycles.use_denoising = False
sc.render.film_transparent = True
sc.render.image_settings.color_mode = 'RGBA'
sc.view_settings.view_transform = 'AgX'
for lk in ('AgX - Medium High Contrast', 'Medium High Contrast'):
    try:
        sc.view_settings.look = lk
        break
    except Exception:
        pass
sc.view_settings.exposure = -0.3

cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam'))
sc.collection.objects.link(cam)
cam.data.type = 'ORTHO'
cam.data.clip_end = 500
cam.rotation_euler = (R(60), 0, R(45))
cam.location = (0.612 * 50, -0.612 * 50, 0.5 * 50)
sc.camera = cam

sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN'))
sc.collection.objects.link(sun)
sun.rotation_euler = (R(42), 0, R(75))
lamp = bpy.data.objects.new('lamp', bpy.data.lights.new('lamp', 'POINT'))
sc.collection.objects.link(lamp)
lamp.location = (0, 0, 14)
lamp.data.shadow_soft_size = 2

world = bpy.data.worlds.new('w')
world.use_nodes = True
sc.world = world
bg = world.node_tree.nodes['Background']

bpy.ops.mesh.primitive_plane_add(size=120)
ground = bpy.context.object
ground.is_shadow_catcher = True


def mat(name, col, metal=0.0, rough=0.5, emit=None):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Base Color'].default_value = col
    b.inputs['Metallic'].default_value = metal
    b.inputs['Roughness'].default_value = rough
    if emit:
        b.inputs['Emission Color'].default_value = emit
        b.inputs['Emission Strength'].default_value = 0
    return m


PAINT = mat('paint', [1, 0, 0, 1], 0.35, 0.28)
GLASS = mat('glass', [0.02, 0.04, 0.07, 1], 0.2, 0.08)
TIRE = mat('tire', [0.015, 0.015, 0.015, 1], 0, 0.9)
HEAD = mat('head', [1, 0.95, 0.8, 1], 0, 0.3, [1, 0.95, 0.8, 1])
TAIL = mat('tail', [0.8, 0.02, 0.02, 1], 0, 0.3, [1, 0.05, 0.05, 1])
WHITE = mat('white', [0.8, 0.8, 0.8, 1], 0, 0.5)
SKINM = mat('skin', [0.8, 0.6, 0.4, 1], 0, 0.6)
PANTS = mat('pants', [0.05, 0.06, 0.12, 1], 0, 0.8)
HAIR = mat('hair', [0.03, 0.02, 0.02, 1], 0, 0.7)
SHIRT = mat('shirt', [1, 0, 0, 1], 0, 0.7)

root = bpy.data.objects.new('root', None)
sc.collection.objects.link(root)


def link(o, m):
    o.parent = root
    o.data.materials.append(m)
    sc.collection.objects.link(o) if o.name not in sc.collection.objects else None
    return o


def box(cx, cy, cz, sx, sy, sz, m, bev=0.18, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=(cx, cy, cz))
    o = bpy.context.object
    o.scale = (sx, sy, sz)
    o.rotation_euler = rot
    bpy.ops.object.transform_apply(scale=True)
    if bev:
        md = o.modifiers.new('b', 'BEVEL')
        md.width = bev
        md.segments = 2
    o.parent = root
    o.data.materials.append(m)
    return o


def cyl(cx, cy, cz, r, ln, m, axis='y'):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=ln, vertices=20, location=(cx, cy, cz),
                                        rotation=(R(90), 0, 0) if axis == 'y' else (0, 0, 0))
    o = bpy.context.object
    o.parent = root
    o.data.materials.append(m)
    return o


def ball(cx, cy, cz, r, m):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=(cx, cy, cz), segments=20, ring_count=12)
    o = bpy.context.object
    bpy.ops.object.shade_smooth()
    o.parent = root
    o.data.materials.append(m)
    return o


def frustum(cx, z0, z1, l0, w0, l1, w1, xo, m):
    me = bpy.data.meshes.new('f')
    v = [(cx - l0 / 2, -w0 / 2, z0), (cx + l0 / 2, -w0 / 2, z0), (cx + l0 / 2, w0 / 2, z0), (cx - l0 / 2, w0 / 2, z0),
         (cx + xo - l1 / 2, -w1 / 2, z1), (cx + xo + l1 / 2, -w1 / 2, z1), (cx + xo + l1 / 2, w1 / 2, z1), (cx + xo - l1 / 2, w1 / 2, z1)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me.from_pydata(v, [], f)
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    o = bpy.data.objects.new('f', me)
    sc.collection.objects.link(o)
    o.parent = root
    o.data.materials.append(m)
    return o


def clear():
    for o in list(root.children):
        bpy.data.objects.remove(o, do_unlink=True)


def car(kind):
    clear()
    if kind == 'sedan':
        L, W = 11.0, 4.8
        box(0, 0, 1.7, L, W, 1.5, PAINT, 0.35)
        frustum(-0.6, 2.4, 3.7, 6.2, W - 0.3, 4.0, W - 1.2, -0.3, GLASS)
        box(-0.9, 0, 3.72, 3.6, W - 1.5, 0.12, PAINT, 0.05)
        zc, rl = 1.2, 1.1
    elif kind == 'suv':
        L, W = 11.8, 5.1
        box(0, 0, 2.0, L, W, 1.9, PAINT, 0.4)
        frustum(-0.9, 2.9, 4.3, 8.6, W - 0.3, 7.4, W - 0.8, -0.2, GLASS)
        box(-0.9, 0, 4.33, 6.6, W - 1.0, 0.14, PAINT, 0.05)
        zc, rl = 1.35, 1.25
    else:
        L, W = 20.0, 5.6
        box(0, 0, 3.4, L, W, 5.0, PAINT, 0.5)
        box(0, 0, 4.1, L - 1.0, W + 0.12, 1.5, GLASS, 0.1)
        box(0, 0, 5.95, L - 0.6, W - 0.4, 0.2, WHITE, 0.08)
        zc, rl = 1.4, 1.3
        L = 20.0
    xs = (L * 0.32, -L * 0.32) if kind != 'bus' else (L * 0.34, -L * 0.30)
    for x in xs:
        for sgn in (-1, 1):
            cyl(x, sgn * (W / 2 - 0.15), zc, rl, 0.9, TIRE)
    for sgn in (-1, 1):
        box(L / 2 - 0.05, sgn * (W / 2 - 0.9), 2.2 if kind != 'bus' else 2.6, 0.2, 1.1, 0.6, HEAD, 0.05)
        box(-L / 2 + 0.05, sgn * (W / 2 - 0.9), 2.2 if kind != 'bus' else 2.6, 0.2, 1.1, 0.6, TAIL, 0.05)


def ped(frame):
    clear()
    sw = 0.7 if frame == 0 else -0.7
    for sgn, sg in ((-1, sw), (1, -sw)):
        box(sg * 0.5, sgn * 0.45, 0.95, 0.65, 0.65, 1.9, PANTS, 0.12, rot=(0, R(sg * 14), 0))
        box(sg * 0.45, sgn * 0.45, 0.12, 1.0, 0.7, 0.3, TIRE, 0.1)
    box(0, 0, 3.0, 0.9, 1.7, 2.1, SHIRT, 0.25)
    for sgn, sg in ((-1, -sw), (1, sw)):
        box(sg * 0.5, sgn * 1.15, 3.0, 0.55, 0.55, 1.8, SHIRT, 0.12, rot=(0, R(sg * 12), 0))
    ball(0, 0, 4.55, 0.62, SKINM)
    ball(-0.12, 0, 4.78, 0.62, HAIR)


def setcol(m, rgba):
    m.node_tree.nodes['Principled BSDF'].inputs['Base Color'].default_value = rgba


def mode(night):
    sun.data.energy = 0.5 if night else 4.5
    sun.data.color = (0.6, 0.7, 1.0) if night else (1.0, 0.96, 0.9)
    lamp.data.energy = 1800 if night else 0
    lamp.data.color = (1.0, 0.8, 0.5)
    bg.inputs['Color'].default_value = (0.01, 0.015, 0.05, 1) if night else (0.55, 0.62, 0.75, 1)
    bg.inputs['Strength'].default_value = 1.0 if night else 0.9
    for m, v in ((HEAD, 40 if night else 0.6), (TAIL, 14 if night else 0.8)):
        m.node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = v


def shoot(name, res):
    sc.render.resolution_x = sc.render.resolution_y = int(res)
    cam.data.ortho_scale = res / PXU
    sc.render.filepath = os.path.join(RAW, name + '.png')
    bpy.ops.render.render(write_still=True)


# logic dir index -> blender yaw (blender y = -logic y)
DIRS = [(1, 0), (0, 1), (-1, 0), (0, -1)]
YAW = [math.atan2(-dy, dx) for dx, dy in DIRS]

for night in (False, True):
    tag = 'night' if night else 'day'
    mode(night)
    for kind in ('sedan', 'suv', 'bus'):
        car(kind)
        for ci, col in enumerate(CARCOL):
            setcol(PAINT, lin(col))
            for d in range(4):
                root.rotation_euler = (0, 0, YAW[d])
                root.scale = (0.5, 0.5, 0.5)
                shoot(f'car_{kind}_{ci}_{d}_{tag}', 128)
    for f in (0, 1):
        ped(f)
        for pi, col in enumerate(PEDCOL):
            setcol(SHIRT, lin(col))
            setcol(SKINM, lin(SKIN[pi % 3]))
            for d in range(4):
                root.rotation_euler = (0, 0, YAW[d])
                root.scale = (0.65, 0.65, 0.65)
                shoot(f'ped_{pi}_{d}_{f}_{tag}', 96)
print('SPRITES_DONE')

"""Blender (Cycles) ile scene.json -> city.png / occ.png / preview.png.
Çalıştır: blender -b -P tools/render.py -- [preview|full] [örnek sayısı]
Ortografik kamera, gen.js'teki 2:1 izdüşümle birebir örtüşür (azimut 45, yükseklik 30)."""
import bpy, bmesh, json, math, os, random, subprocess, sys
from mathutils import Vector

D = os.environ.get('MC_DIR') or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
A = sys.argv[sys.argv.index('--') + 1:] if '--' in sys.argv else []
MODE = A[0] if A else 'preview'          # preview | mid | full | mask
SAMPLES = int(A[1]) if len(A) > 1 else 32
PHASE = A[2] if len(A) > 2 else 'noon'    # night sunrise morning noon afternoon sunset
NIGHT = PHASE == 'night'
WX = A[3] if len(A) > 3 else 'clear'   # clear cloudy rain snow wind
FR = int(A[4]) if len(A) > 4 else 0     # trees modu: sallanma karesi 0/1/2
SNOW, WET = WX == 'snow', WX == 'rain'
S = json.load(open(D + '/scene.json'))
try: PRM = json.load(open(D + '/params.json'))
except Exception: PRM = {}
SEASON = PRM.get('season', 'summer')   # spring summer autumn
_TG = {'winter': (1.8, 0.98, 2.0), 'summer': (1.0, 1.0, 1.0), 'spring': (1.08, 1.18, 0.95), 'autumn': (1.75, 0.95, 0.75)}.get(SEASON, (1.0, 1.0, 1.0))
def tint(c): return tuple(min(1.0, v * k) for v, k in zip(c, _TG))
TCOLS = {'winter': ((0.20, 0.15, 0.11), (0.16, 0.13, 0.10), (0.24, 0.19, 0.14), (0.18, 0.16, 0.13)),
         'summer': ((0.10, 0.28, 0.07), (0.07, 0.20, 0.06), (0.16, 0.32, 0.08), (0.22, 0.30, 0.08)),
         'spring': ((0.22, 0.46, 0.13), (0.32, 0.52, 0.18), (0.80, 0.50, 0.62), (0.18, 0.40, 0.11)),
         'autumn': ((0.55, 0.24, 0.05), (0.66, 0.40, 0.07), (0.42, 0.17, 0.05), (0.26, 0.30, 0.08))}.get(SEASON)
C, W, H, RW, SW, LW = S['C'], S['W'], S['H'], S['RW'], S['SW'], S['LW']
rng = random.Random(7)
GLASS_FAC1 = False  # Brick Fac = 1 tuğlada (pencere), 0 harçta (çerçeve)

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene

# ---------- malzemeler ----------
_mc = {}
def mat_base(name):
    m = bpy.data.materials.new(name); m.use_nodes = True
    nt = m.node_tree; nt.nodes.clear()
    return m, nt, nt.nodes.new('ShaderNodeOutputMaterial')

def bsdf(nt, rgb, rough, metal=0.0):
    b = nt.nodes.new('ShaderNodeBsdfPrincipled')
    b.inputs['Base Color'].default_value = (*rgb, 1)
    b.inputs['Roughness'].default_value = rough
    b.inputs['Metallic'].default_value = metal
    return b

def surf(rgb, rough=0.9, var=0.1, scale=0.4, bump=0.25, metal=0.0):
    if WET and metal < 0.2:
        rgb = tuple(c * 0.78 for c in rgb); rough = rough * 0.3
    key = ('s', tuple(rgb), rough, var, scale, bump, metal, SNOW)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('s%d' % len(_mc))
    tc = nt.nodes.new('ShaderNodeTexCoord'); no = nt.nodes.new('ShaderNodeTexNoise')
    no.inputs['Scale'].default_value = scale; no.inputs['Detail'].default_value = 6
    ramp = nt.nodes.new('ShaderNodeValToRGB')
    ramp.color_ramp.elements[0].color = (*[min(1, c * (1 - var)) for c in rgb], 1)
    ramp.color_ramp.elements[1].color = (*[min(1, c * (1 + var)) for c in rgb], 1)
    bp = nt.nodes.new('ShaderNodeBump'); bp.inputs['Strength'].default_value = bump
    b = bsdf(nt, rgb, rough, metal)
    L = nt.links.new
    L(tc.outputs['Object'], no.inputs['Vector']); L(no.outputs['Fac'], ramp.inputs['Fac'])
    L(no.outputs['Fac'], bp.inputs['Height'])
    if SNOW and metal < 0.2:   # yukarı bakan yüzeyler kar kaplı (koyu zemin/yol: yarı kaplı)
        cover = 0.55 if max(rgb) < 0.15 else 1.0
        gn = nt.nodes.new('ShaderNodeNewGeometry'); dt = nt.nodes.new('ShaderNodeVectorMath'); dt.operation = 'DOT_PRODUCT'
        dt.inputs[1].default_value = (0, 0, 1); L(gn.outputs['Normal'], dt.inputs[0])
        sr = nt.nodes.new('ShaderNodeValToRGB'); sr.color_ramp.elements[0].position = 0.5; sr.color_ramp.elements[1].position = 0.8
        sr.color_ramp.elements[1].color = (cover, cover, cover, 1); L(dt.outputs['Value'], sr.inputs['Fac'])
        mx = nt.nodes.new('ShaderNodeMixRGB'); mx.inputs['Color2'].default_value = (0.88, 0.91, 0.95, 1)
        L(sr.outputs['Color'], mx.inputs['Fac']); L(ramp.outputs['Color'], mx.inputs['Color1']); L(mx.outputs['Color'], b.inputs['Base Color'])
        b.inputs['Roughness'].default_value = min(1.0, rough + 0.1)
    else:
        L(ramp.outputs['Color'], b.inputs['Base Color'])
    L(bp.outputs['Normal'], b.inputs['Normal']); L(b.outputs['BSDF'], out.inputs['Surface'])
    _mc[key] = m
    return m

def water(rgb=(0.04, 0.45, 0.55)):
    if SNOW: rgb = (0.45, 0.58, 0.66)
    key = ('w', rgb)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('w%d' % len(_mc))
    nt.links.new(bsdf(nt, rgb, 0.04).outputs['BSDF'], out.inputs['Surface'])
    _mc[key] = m
    return m

def facade(wall, pitch, fh, ms, glass):
    key = ('f', tuple(wall), pitch, fh, ms, tuple(glass))
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('f%d' % len(_mc))
    tc = nt.nodes.new('ShaderNodeTexCoord'); br = nt.nodes.new('ShaderNodeTexBrick')
    br.offset = 0.0
    for k, v in (('Scale', 1), ('Brick Width', pitch), ('Row Height', fh), ('Mortar Size', ms), ('Mortar Smooth', 0), ('Bias', 0)):
        br.inputs[k].default_value = v
    frame = bsdf(nt, wall, 0.75); gl = bsdf(nt, glass, 0.04, 0.0)
    mix = nt.nodes.new('ShaderNodeMixShader')
    L = nt.links.new
    L(tc.outputs['UV'], br.inputs['Vector']); L(br.outputs['Fac'], mix.inputs[0])
    L((gl if not GLASS_FAC1 else frame).outputs['BSDF'], mix.inputs[1])
    L((frame if not GLASS_FAC1 else gl).outputs['BSDF'], mix.inputs[2])
    if NIGHT:
        br.inputs['Color1'].default_value = (0, 0, 0, 1); br.inputs['Color2'].default_value = (1, 1, 1, 1)
        bw = nt.nodes.new('ShaderNodeRGBToBW'); rp = nt.nodes.new('ShaderNodeValToRGB')
        rp.color_ramp.elements[0].position = 0.82; rp.color_ramp.elements[1].position = 0.83
        em = nt.nodes.new('ShaderNodeEmission'); em.inputs['Color'].default_value = (1, 0.75, 0.4, 1); em.inputs['Strength'].default_value = 3.5
        m2 = nt.nodes.new('ShaderNodeMixShader')
        L(br.outputs['Color'], bw.inputs['Color']); L(bw.outputs['Val'], rp.inputs['Fac']); L(rp.outputs['Color'], m2.inputs[0])
        L(gl.outputs['BSDF'], m2.inputs[1]); L(em.outputs['Emission'], m2.inputs[2]); L(m2.outputs['Shader'], mix.inputs[1])
    L(mix.outputs['Shader'], out.inputs['Surface'])
    _mc[key] = m
    return m

# ---------- mesh yardımcıları (mantık uzayı: x, y; Blender: x, -y) ----------
class MB:
    def __init__(s): s.v = []; s.f = []; s.uv = []
    def add(s, pts, out=None, uv=None):
        P = [(p[0], -p[1], p[2]) for p in pts]
        if out is not None:
            a, b, c = (Vector(q) for q in P[:3])
            if (b - a).cross(c - a).dot(Vector((out[0], -out[1], out[2]))) < 0:
                P.reverse()
                if uv: uv = uv[::-1]
        base = len(s.v); s.v.extend(P); s.f.append(tuple(range(base, base + len(P))))
        s.uv.append(uv or [(q[0], q[1]) for q in P])
    def build(s, name, mat):
        me = bpy.data.meshes.new(name); me.from_pydata(s.v, [], s.f); me.update()
        uvl = me.uv_layers.new(name='UV')
        for pi, poly in enumerate(me.polygons):
            for k, li in enumerate(poly.loop_indices): uvl.data[li].uv = s.uv[pi][k]
        me.materials.append(mat)
        ob = bpy.data.objects.new(name, me); sc.collection.objects.link(ob)
        return ob

MBS = {}
def mbf(mat, hold=False):
    if mat.name not in MBS: MBS[mat.name] = (MB(), mat, hold)
    return MBS[mat.name][0]

def up(mb, x0, y0, x1, y1, z): mb.add([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], out=(0, 0, 1))
def disc(mb, cx, cy, r, z, n=28): mb.add([(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n), z) for i in range(n)], out=(0, 0, 1))
FOOT, FOOTC = [], []   # bina ayak izleri (ağaç yerleşimini filtrelemek için)
def walls(mb, x0, y0, x1, y1, z0, z1):
    if z1 - z0 > 2.5: FOOT.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    mb.add([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], out=(0, 1, 0), uv=[(x0, z0), (x1, z0), (x1, z1), (x0, z1)])
    mb.add([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], out=(0, -1, 0), uv=[(x0, z0), (x1, z0), (x1, z1), (x0, z1)])
    mb.add([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], out=(1, 0, 0), uv=[(y0, z0), (y1, z0), (y1, z1), (y0, z1)])
    mb.add([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], out=(-1, 0, 0), uv=[(y0, z0), (y1, z0), (y1, z1), (y0, z1)])

# ---------- zemin ----------
GRASS = surf(tint((0.20, 0.36, 0.12)), 0.95, 0.18, 0.5, 0.5)
WALK = surf((0.55, 0.55, 0.52), 0.9, 0.06, 0.8, 0.2)
ROAD = surf((0.09, 0.09, 0.10), 0.85, 0.12, 1.2, 0.3)
PAVE = surf((0.50, 0.50, 0.47), 0.9, 0.07, 0.7, 0.2)
PAVES = [surf(c, 0.9, 0.07, 0.7, 0.2) for c in ((0.50, 0.50, 0.47), (0.55, 0.52, 0.45), (0.44, 0.46, 0.46), (0.58, 0.56, 0.52))]
PARK = surf(tint((0.17, 0.34, 0.10)), 0.95, 0.2, 0.6, 0.5)
GARD = surf(tint((0.24, 0.42, 0.14)), 0.95, 0.2, 0.7, 0.5)
LOT = surf((0.20, 0.20, 0.21), 0.9, 0.08, 1.0, 0.3)
STONE = surf((0.62, 0.58, 0.50), 0.8, 0.06, 0.9, 0.2)
LINEY = surf((0.75, 0.6, 0.15), 0.7, 0.0, 1, 0)
LINEW = surf((0.85, 0.85, 0.82), 0.7, 0.0, 1, 0)
SAND = surf((0.62, 0.55, 0.38), 0.9, 0.05, 1, 0.1)
WATER = water()

up(mbf(GRASS, True), -200, -200, LW + 200, LW + 200, 0.0)
nodes = S['nodes']
used = set()
for a, b in S['edges']:
    used.add(a); used.add(b)
    (ax, ay), (bx, by) = nodes[a], nodes[b]
    hor = ay == by
    for mb, half, z, tr in ((mbf(WALK, True), RW + SW, 0.05, RW + SW), (mbf(ROAD, True), RW, 0.10, RW)):
        if hor: up(mb, min(ax, bx) + tr, ay - half, max(ax, bx) - tr, ay + half, z)
        else: up(mb, ax - half, min(ay, by) + tr, ax + half, max(ay, by) - tr, z)
    yl, wl = mbf(LINEY, True), mbf(LINEW, True)
    if hor:
        x = ax + RW + 3
        while x + 5 < bx - RW - 3: up(yl, x, ay - 0.3, x + 5, ay + 0.3, 0.13); x += 10
        for k in range(5):
            o = -RW + 2 + k * 3.6
            up(wl, ax + RW + 1.5, ay + o, ax + RW + 4.5, ay + o + 1.8, 0.13); up(wl, bx - RW - 4.5, ay + o, bx - RW - 1.5, ay + o + 1.8, 0.13)
    else:
        y = ay + RW + 3
        while y + 5 < by - RW - 3: up(yl, ax - 0.3, y, ax + 0.3, y + 5, 0.13); y += 10
        for k in range(5):
            o = -RW + 2 + k * 3.6
            up(wl, ax + o, ay + RW + 1.5, ax + o + 1.8, ay + RW + 4.5, 0.13); up(wl, ax + o, by - RW - 4.5, ax + o + 1.8, by - RW - 1.5, 0.13)
for n in used:
    x, y = nodes[n]
    up(mbf(WALK, True), x - RW - SW, y - RW - SW, x + RW + SW, y + RW + SW, 0.05); up(mbf(ROAD, True), x - RW, y - RW, x + RW, y + RW, 0.10)

for b in S['blocks']:
    x, y, w, h, k = b['x'], b['y'], b['w'], b['h'], b['k']
    if k in ('bld', 'villa'): up(mbf(PAVES[int(x + y) % 4], True), x, y, x + w, y + h, 0.06)
    elif k == 'park':
        up(mbf(PARK, True), x, y, x + w, y + h, 0.06)
        if b['pond']:
            disc(mbf(SAND, True), x + w / 2, y + h / 2, min(w, h) * 0.2, 0.08); disc(mbf(WATER, True), x + w / 2, y + h / 2, min(w, h) * 0.17, 0.10)
    elif k == 'lot':
        up(mbf(LOT, True), x, y, x + w, y + h, 0.06)
        for px in range(int(x) + 6, int(x + w) - 2, 12):
            up(mbf(LINEW, True), px, y + 4, px + 0.5, y + h * 0.4, 0.08); up(mbf(LINEW, True), px, y + h * 0.6, px + 0.5, y + h - 4, 0.08)
    elif k in ('lake', 'fair', 'mall', 'market', 'school', 'mosque', 'stadium'):
        up(mbf(PARK if k == 'lake' else PAVE, True), x, y, x + w, y + h, 0.06)
    else:
        up(mbf(STONE, True), x, y, x + w, y + h, 0.06)
        r = min(w, h) * 0.22
        disc(mbf(SAND, True), x + w / 2, y + h / 2, r, 0.08); disc(mbf(WATER, True), x + w / 2, y + h / 2, r * 0.75, 0.30)
for l in S['lots']:
    up(mbf(GARD, True), l['x'], l['y'], l['x'] + l['w'], l['y'] + l['h'], 0.08)
    if l['pool']:
        a, b, c, d = l['pool']
        up(mbf(STONE, True), a - 1.5, b - 1.5, c + 1.5, d + 1.5, 0.10); up(mbf(WATER, True), a, b, c, d, 0.12)

# ---------- binalar ----------
ROOF = surf((0.16, 0.16, 0.17), 0.9, 0.12, 0.8, 0.4)
EQUIP = surf((0.45, 0.46, 0.48), 0.6, 0.1, 1, 0.1, 0.5)
MAST = surf((0.8, 0.1, 0.1), 0.5, 0, 1, 0)
ROOFG = surf((0.15, 0.30, 0.10), 0.95, 0.3, 0.8, 0.5)
TANKM = surf((0.45, 0.30, 0.18), 0.7, 0.1, 1, 0.2)
PYR = surf((0.08, 0.16, 0.26), 0.12, 0, 1, 0, 0.7)
HELI = surf((0.85, 0.85, 0.82), 0.7, 0, 1, 0)
GLASSC = {True: (0.03, 0.06, 0.10), False: (0.05, 0.07, 0.09)}
STY = [((0.55, 0.60, 0.65), 3.2, 3.6, 0.35, (0.03, 0.08, 0.14)), ((0.10, 0.11, 0.13), 3.8, 3.6, 0.40, (0.05, 0.10, 0.11)),
       ((0.65, 0.58, 0.46), 5.5, 3.8, 1.2, (0.04, 0.06, 0.08)), ((0.85, 0.85, 0.83), 9.0, 3.6, 0.9, (0.03, 0.06, 0.10)),
       ((0.40, 0.40, 0.40), 4.5, 3.6, 1.0, (0.04, 0.06, 0.08)), ((0.30, 0.40, 0.38), 3.5, 3.6, 0.45, (0.05, 0.14, 0.12)),
       ((0.35, 0.25, 0.15), 4.0, 3.6, 0.5, (0.06, 0.05, 0.04))]
MID = [((0.45, 0.20, 0.15), 4.8, 3.6, 1.1, GLASSC[False]), ((0.70, 0.62, 0.50), 4.8, 3.6, 1.1, GLASSC[False]),
       ((0.80, 0.76, 0.68), 5.2, 3.6, 1.2, GLASSC[False]), ((0.35, 0.36, 0.38), 4.5, 3.6, 1.0, GLASSC[False]),
       ((0.70, 0.55, 0.30), 5.0, 3.6, 1.1, GLASSC[False]), ((0.55, 0.28, 0.22), 4.6, 3.6, 1.0, GLASSC[False]),
       ((0.62, 0.66, 0.60), 5.0, 3.6, 1.2, GLASSC[False])]
SHOP = facade((0.14, 0.14, 0.16), 6.0, 4.5, 0.5, (0.12, 0.18, 0.24))
VWALL = [(0.85, 0.80, 0.70), (0.90, 0.88, 0.82), (0.75, 0.60, 0.45), (0.65, 0.68, 0.70), (0.55, 0.25, 0.20), (0.80, 0.70, 0.50)]
VROOF = [(0.28, 0.27, 0.27), (0.45, 0.20, 0.15), (0.55, 0.30, 0.18), (0.20, 0.22, 0.28), (0.35, 0.30, 0.25)]

def cyl(mb, cx, cy, r, z0, z1, n=12):
    if z1 - z0 > 2.5 and r > 1.5: FOOTC.append((cx, cy, r))
    pts = [(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]
    for i in range(n):
        (xa, ya), (xb, yb) = pts[i], pts[i + 1]
        mb.add([(xa, ya, z0), (xb, yb, z0), (xb, yb, z1), (xa, ya, z1)], out=((xa + xb) / 2 - cx, (ya + yb) / 2 - cy, 0))
    disc(mb, cx, cy, r, z1)

def hip(mb, x0, y0, x1, y1, z, h, ins):
    a, b, c, d = x0 + ins, y0 + ins, x1 - ins, y1 - ins; zt = z + h
    mb.add([(x0, y1, z), (x1, y1, z), (c, d, zt), (a, d, zt)], out=(0, 1, 1))
    mb.add([(x0, y0, z), (x1, y0, z), (c, b, zt), (a, b, zt)], out=(0, -1, 1))
    mb.add([(x1, y0, z), (x1, y1, z), (c, d, zt), (c, b, zt)], out=(1, 0, 1))
    mb.add([(x0, y0, z), (x0, y1, z), (a, d, zt), (a, b, zt)], out=(-1, 0, 1))
    up(mb, a, b, c, d, zt)

for o in S['objs']:
    if o['k'] == 'b':
        r2 = random.Random(o['seed'] * 7 + 3); cool = o['cool']; sty = o.get('style', o['seed'])
        tiers = o['tiers']; t0 = tiers[0]; BH = tiers[-1]['z1']
        X0, Y0, X1, Y1 = t0['x0'], t0['y0'], t0['x1'], t0['y1']; w, d = X1 - X0, Y1 - Y0
        fm = facade(*(STY[sty % len(STY)] if cool else MID[sty % len(MID)]))
        fm2 = facade(*STY[(sty + r2.randint(1, 3)) % len(STY)])
        rmat = ROOF if cool else surf([c * 0.8 for c in o['roof']], 0.85, 0.15, 1.0, 0.5)
        kind = r2.choice([0, 0, 1, 2, 3, 4, 5, 6]) if cool else r2.choice([0, 0, 0, 2, 3, 1])
        if BH < 30 and kind in (4, 5, 6): kind = 0
        if min(w, d) < 30 and kind in (2, 3, 5, 6): kind = 0
        def box(x0, y0, x1, y1, z0, z1, f=fm, extra=True):
            walls(mbf(f), x0, y0, x1, y1, z0, z1); up(mbf(rmat), x0, y0, x1, y1, z1)
            if extra and x1 - x0 > 12 and y1 - y0 > 12:
                for _ in range(r2.randint(1, 2)):
                    ew, eh = r2.uniform(3, 5), r2.uniform(2, 4)
                    ex, ey = r2.uniform(x0 + 3, x1 - ew - 3), r2.uniform(y0 + 3, y1 - ew - 3)
                    walls(mbf(EQUIP), ex, ey, ex + ew, ey + ew, z1, z1 + eh); up(mbf(EQUIP), ex, ey, ex + ew, ey + ew, z1 + eh)
                if not cool and r2.random() < 0.3: cyl(mbf(TANKM), (x0 + x1) / 2, (y0 + y1) / 2, 2.5, z1, z1 + 4)
        def cylw(mb, cx, cy, r, z0, z1, n=28):
            for k in range(n):
                a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
                xa, ya, xb, yb = cx + r * math.cos(a0), cy + r * math.sin(a0), cx + r * math.cos(a1), cy + r * math.sin(a1)
                mb.add([(xa, ya, z0), (xb, yb, z0), (xb, yb, z1), (xa, ya, z1)], out=((xa + xb) / 2 - cx, (ya + yb) / 2 - cy, 0), uv=[(r * a0, z0), (r * a1, z0), (r * a1, z1), (r * a0, z1)])
        xm, ym = X0 + w * r2.uniform(0.4, 0.6), Y0 + d * r2.uniform(0.4, 0.6)
        if kind == 1:
            cx, cy, r = (X0 + X1) / 2, (Y0 + Y1) / 2, min(w, d) / 2 - 1.5
            h1 = BH * r2.uniform(0.55, 0.8)
            cylw(mbf(fm), cx, cy, r, 0, h1); disc(mbf(rmat), cx, cy, r, h1)
            cylw(mbf(fm2), cx, cy, r * 0.68, h1, BH); disc(mbf(rmat), cx, cy, r * 0.68, BH)
            if BH > 100: walls(mbf(MAST), cx - 0.4, cy - 0.4, cx + 0.4, cy + 0.4, BH, BH + 14)
        elif kind == 2:
            box(X0, Y0, X1, ym, 0, BH); box(X0, ym, xm, Y1, 0, BH * r2.uniform(0.55, 1.1), fm2)
        elif kind == 3:
            aw, bd = w * 0.3, d * 0.3
            box(X0, Y0, X0 + aw, Y1, 0, BH); box(X1 - aw, Y0, X1, Y1, 0, BH * 0.9); box(X0 + aw, Y0, X1 - aw, Y0 + bd, 0, BH * 0.7, fm2)
        elif kind == 4:
            ins = min(w, d) * 0.28; a, b, c, e = X0 + ins, Y0 + ins, X1 - ins, Y1 - ins
            mbw = mbf(fm)
            mbw.add([(X0, Y1, 0), (X1, Y1, 0), (c, e, BH), (a, e, BH)], out=(0, 1, 0.5), uv=[(X0, 0), (X1, 0), (c, BH), (a, BH)])
            mbw.add([(X0, Y0, 0), (X1, Y0, 0), (c, b, BH), (a, b, BH)], out=(0, -1, 0.5), uv=[(X0, 0), (X1, 0), (c, BH), (a, BH)])
            mbw.add([(X1, Y0, 0), (X1, Y1, 0), (c, e, BH), (c, b, BH)], out=(1, 0, 0.5), uv=[(Y0, 0), (Y1, 0), (e, BH), (b, BH)])
            mbw.add([(X0, Y0, 0), (X0, Y1, 0), (a, e, BH), (a, b, BH)], out=(-1, 0, 0.5), uv=[(Y0, 0), (Y1, 0), (e, BH), (b, BH)])
            up(mbf(rmat), a, b, c, e, BH)
        elif kind == 5:
            ph = min(10, BH * 0.2); box(X0, Y0, X1, Y1, 0, ph, fm2, False)
            if w >= d: box(X0 + 3, Y0 + 3, xm - 2, Y1 - 3, ph, BH); box(xm + 2, Y0 + 3, X1 - 3, Y1 - 3, ph, BH * 0.78)
            else: box(X0 + 3, Y0 + 3, X1 - 3, ym - 2, ph, BH); box(X0 + 3, ym + 2, X1 - 3, Y1 - 3, ph, BH * 0.78)
        elif kind == 6:
            for k, f in enumerate((1.0, 0.65, 0.35)):
                if w >= d: box(X0 + w * k / 3, Y0, X0 + w * (k + 1) / 3, Y1, 0, BH * f, fm if k % 2 == 0 else fm2)
                else: box(X0, Y0 + d * k / 3, X1, Y0 + d * (k + 1) / 3, 0, BH * f, fm if k % 2 == 0 else fm2)
        else:
            for q, t in enumerate(tiers):
                f = facade(*STY[(sty + (q if r2.random() < 0.5 else 0)) % len(STY)]) if cool else fm
                if q == 0 and t['z1'] > 20:
                    walls(mbf(SHOP), t['x0'], t['y0'], t['x1'], t['y1'], 0, 4.5); walls(mbf(f), t['x0'], t['y0'], t['x1'], t['y1'], 4.5, t['z1'])
                else:
                    walls(mbf(f), t['x0'], t['y0'], t['x1'], t['y1'], t['z0'], t['z1'])
                last = q == len(tiers) - 1
                rm2 = ROOFG if (cool and last and r2.random() < 0.2) else rmat
                if last and not cool and r2.random() < 0.45:
                    hip(mbf(rm2), t['x0'], t['y0'], t['x1'], t['y1'], t['z1'], 5.0, min(t['x1'] - t['x0'], t['y1'] - t['y0']) * 0.3)
                else:
                    up(mbf(rm2), t['x0'], t['y0'], t['x1'], t['y1'], t['z1'])
                    if last:
                        for _ in range(r2.randint(1, 3)):
                            ew, eh = r2.uniform(3, 6), r2.uniform(2, 4)
                            if t['x1'] - t['x0'] < ew + 6 or t['y1'] - t['y0'] < ew + 6: continue
                            ex, ey = r2.uniform(t['x0'] + 3, t['x1'] - ew - 3), r2.uniform(t['y0'] + 3, t['y1'] - ew - 3)
                            walls(mbf(EQUIP), ex, ey, ex + ew, ey + ew, t['z1'], t['z1'] + eh); up(mbf(EQUIP), ex, ey, ex + ew, ey + ew, t['z1'] + eh)
                        cx, cy = (t['x0'] + t['x1']) / 2, (t['y0'] + t['y1']) / 2
                        rr = r2.random(); ww = min(t['x1'] - t['x0'], t['y1'] - t['y0'])
                        if t['z1'] > 110 and rr < 0.35: hip(mbf(PYR), t['x0'] + 2, t['y0'] + 2, t['x1'] - 2, t['y1'] - 2, t['z1'], 12, ww * 0.42)
                        elif t['z1'] > 110 and rr < 0.75: walls(mbf(MAST), cx - 0.4, cy - 0.4, cx + 0.4, cy + 0.4, t['z1'], t['z1'] + 16)
                        elif not cool and rr < 0.3 and ww > 16: cyl(mbf(TANKM), cx, cy, 2.5, t['z1'], t['z1'] + 4)
    elif o['k'] == 'h':
        x0, y0, x1, y1, z1, rh = o['x0'], o['y0'], o['x1'], o['y1'], o['z1'], 4.0
        r2 = random.Random(int(x0 * 7 + y0 * 3)); xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
        wm = facade(r2.choice(VWALL), r2.uniform(4.5, 6.5), 4.2, r2.uniform(1.0, 1.6), GLASSC[False])
        rm = surf(r2.choice(VROOF), 0.85, 0.15, 1.5, 0.6)
        walls(mbf(wm), x0, y0, x1, y1, 0, z1)
        mw, mr = mbf(wm), mbf(rm)
        if r2.random() < 0.3:
            hip(mr, x0, y0, x1, y1, z1, rh, min(x1 - x0, y1 - y0) * 0.35)
        elif o['rx']:
            mw.add([(x1, y0, z1), (x1, y1, z1), (x1, ym, z1 + rh)], out=(1, 0, 0)); mw.add([(x0, y0, z1), (x0, y1, z1), (x0, ym, z1 + rh)], out=(-1, 0, 0))
            mr.add([(x0, y1, z1), (x1, y1, z1), (x1, ym, z1 + rh), (x0, ym, z1 + rh)], out=(0, 1, 1)); mr.add([(x0, y0, z1), (x1, y0, z1), (x1, ym, z1 + rh), (x0, ym, z1 + rh)], out=(0, -1, 1))
        else:
            mw.add([(x0, y1, z1), (x1, y1, z1), (xm, y1, z1 + rh)], out=(0, 1, 0)); mw.add([(x0, y0, z1), (x1, y0, z1), (xm, y0, z1 + rh)], out=(0, -1, 0))
            mr.add([(x1, y0, z1), (x1, y1, z1), (xm, y1, z1 + rh), (xm, y0, z1 + rh)], out=(1, 0, 1)); mr.add([(x0, y0, z1), (x0, y1, z1), (xm, y1, z1 + rh), (xm, y0, z1 + rh)], out=(-1, 0, 1))
        if r2.random() < 0.55:  # yan kanat / garaj
            ww, wd = (x1 - x0) * r2.uniform(0.35, 0.5), (y1 - y0) * r2.uniform(0.4, 0.6)
            wx0 = x0 + 1 if r2.random() < 0.5 else x1 - ww - 1
            walls(mw, wx0, y1, wx0 + ww, y1 + wd, 0, z1 * 0.75); hip(mr, wx0, y1, wx0 + ww, y1 + wd, z1 * 0.75, 2.5, min(ww, wd) * 0.3)

CARCOL = [(0.55, 0.05, 0.05), (0.85, 0.85, 0.85), (0.05, 0.05, 0.06), (0.1, 0.2, 0.5), (0.4, 0.4, 0.42), (0.75, 0.6, 0.1), (0.1, 0.35, 0.2)]
CARM = [surf(c, 0.3, 0.0, 1, 0, 0.6) for c in CARCOL]
CARG = surf((0.02, 0.03, 0.04), 0.1, 0, 1, 0)
rc = random.Random(11)
for a, b in S['edges']:
    (ax, ay), (bx, by) = nodes[a], nodes[b]
    hor = ay == by
    t = (ax if hor else ay) + RW + SW + 3
    end = (bx if hor else by) - RW - SW - 8
    while t < end:
        t += rc.uniform(6, 14)
        if rc.random() < 0.35:
            side = rc.choice((-1, 1)); off = side * (RW - 1.5); m = CARM[rc.randrange(len(CARM))]
            cg = mbf(CARG); cb = mbf(m)
            if hor: bx0, by0, bx1, by1 = t, ay + off - 0.95, t + 4.4, ay + off + 0.95; cx0, cy0, cx1, cy1 = t + 1.0, by0 + 0.1, t + 3.2, by1 - 0.1
            else: bx0, by0, bx1, by1 = ax + off - 0.95, t, ax + off + 0.95, t + 4.4; cx0, cy0, cx1, cy1 = bx0 + 0.1, t + 1.0, bx1 - 0.1, t + 3.2
            walls(cb, bx0, by0, bx1, by1, 0.25, 1.2); up(cb, bx0, by0, bx1, by1, 1.2)
            walls(cg, cx0, cy0, cx1, cy1, 1.2, 1.95); up(cb, cx0, cy0, cx1, cy1, 1.95)

# ---------- özel alanlar: göl parkı, lunapark, AVM, market, okul ----------
def paint(rgb, rough=0.35, metal=0.3): return surf(rgb, rough, 0.0, 1, 0, metal)
P_RED, P_WHITE, P_BLUE, P_YEL = paint((0.75, 0.08, 0.06)), paint((0.85, 0.85, 0.82)), paint((0.08, 0.2, 0.6)), paint((0.9, 0.7, 0.05))
P_PINK, P_GREEN, P_ORG = paint((0.85, 0.3, 0.5)), paint((0.1, 0.55, 0.2)), paint((0.9, 0.4, 0.05))
PAINTS = [P_RED, P_YEL, P_BLUE, P_PINK, P_GREEN, P_ORG, P_WHITE]
PATHM = surf((0.70, 0.66, 0.55), 0.9, 0.05, 1.0, 0.2); WOODD = surf((0.35, 0.22, 0.12), 0.8, 0.11, 2, 0.3)
WOOD = surf((0.32, 0.20, 0.11), 0.8, 0.1, 2, 0.3); FLOORF = surf((0.58, 0.52, 0.46), 0.9, 0.07, 1.0, 0.2)
FLB = [surf(c, 0.9, 0.2, 3, 0.3) for c in ((0.8, 0.1, 0.15), (0.9, 0.75, 0.1), (0.55, 0.2, 0.7), (0.9, 0.5, 0.6))]
TRACK = surf((0.6, 0.2, 0.14), 0.9, 0.08, 1.0, 0.3); PITCH = surf((0.18, 0.5, 0.14), 0.95, 0.15, 0.8, 0.4)
RUBBER = surf((0.25, 0.45, 0.7), 0.9, 0.05, 1.0, 0.2); ROOFR = surf((0.6, 0.2, 0.15), 0.8, 0.1, 1.5, 0.5)
BRICK = facade((0.55, 0.25, 0.18), 4.8, 3.6, 1.0, (0.06, 0.08, 0.1))

def beam(mb, p0, p1, t=0.5):
    p0, p1 = Vector(p0), Vector(p1); dv = p1 - p0
    if dv.length < 1e-6: return
    dn = dv.normalized(); a = Vector((0, 0, 1)) if abs(dn.z) < 0.9 else Vector((1, 0, 0))
    u = dn.cross(a).normalized() * t; v = dn.cross(u).normalized() * t
    c = [p0 + u + v, p0 - u + v, p0 - u - v, p0 + u - v]; e = [q + dv for q in c]
    for i in range(4):
        j = (i + 1) % 4; mb.add([tuple(c[i]), tuple(c[j]), tuple(e[j]), tuple(e[i])])

def cone(mb, cx, cy, r, z0, z1, n=16):
    for i in range(n):
        a0, a1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        mb.add([(cx + r * math.cos(a0), cy + r * math.sin(a0), z0), (cx + r * math.cos(a1), cy + r * math.sin(a1), z0), (cx, cy, z1)], out=(math.cos(a0 + 0.2), math.sin(a0 + 0.2), 0.5))

def ell(mb, cx, cy, a, b, z, k0=0.0, k1=1.0, n=40):
    for i in range(n):
        t0, t1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        P0 = lambda t, k: (cx + a * k * math.cos(t), cy + b * k * math.sin(t), z)
        mb.add([P0(t0, k0), P0(t0, k1), P0(t1, k1), P0(t1, k0)] if k0 > 0 else [P0(t0, k1), P0(t1, k1), (cx, cy, z)], out=(0, 0, 1))

def pcar(x, y, hor, r):
    m = CARM[r.randrange(len(CARM))]; cb = mbf(m); cg = mbf(CARG)
    lx, ly = (2.2, 0.95) if hor else (0.95, 2.2); cx, cy = (1.1, 0.85) if hor else (0.85, 1.1)
    walls(cb, x - lx, y - ly, x + lx, y + ly, 0.25, 1.2); up(cb, x - lx, y - ly, x + lx, y + ly, 1.2)
    walls(cg, x - cx, y - cy, x + cx, y + cy, 1.2, 1.95); up(cb, x - cx, y - cy, x + cx, y + cy, 1.95)

def parking(x0, y0, x1, y1, dens, r):
    up(mbf(LOT, True), x0, y0, x1, y1, 0.07)
    yy = y0 + 3
    while yy + 19 < y1:
        for k in range(int((x1 - x0 - 4) / 5.2)):
            xx = x0 + 3 + k * 5.2
            up(mbf(LINEW, True), xx, yy, xx + 0.35, yy + 9, 0.09); up(mbf(LINEW, True), xx, yy + 10, xx + 0.35, yy + 19, 0.09)
            if r.random() < dens: pcar(xx + 2.6, yy + 4.5, False, r)
            if r.random() < dens: pcar(xx + 2.6, yy + 14.5, False, r)
        yy += 22

def tree_at(x, y, r): S['objs'].append({'k': 't', 'x': x, 'y': y, 'r': r})
def lamp_at(x, y): S['objs'].append({'k': 'p', 'x': x, 'y': y})
def rbox(mat, x0, y0, x1, y1, z0, z1): walls(mbf(mat), x0, y0, x1, y1, z0, z1); up(mbf(mat), x0, y0, x1, y1, z1)

def do_lake(b, r):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx, cy = x + w / 2, y + h / 2
    R = min(w, h) * 0.30; ph = r.uniform(0, 6); SX = 1.25
    rr = lambda th, k=1.0: R * k * (1 + 0.18 * math.sin(3 * th + ph) + 0.10 * math.sin(5 * th + 2 * ph))
    pt = lambda th, k, z: (cx + rr(th, k) * math.cos(th) * SX, cy + rr(th, k) * math.sin(th), z)
    N = 44
    for i in range(N):
        a0, a1 = 2 * math.pi * i / N, 2 * math.pi * (i + 1) / N
        mbf(SAND, True).add([(cx, cy, 0.08), pt(a0, 1.14, 0.08), pt(a1, 1.14, 0.08)], out=(0, 0, 1))
        mbf(WATER, True).add([(cx, cy, 0.10), pt(a0, 1.0, 0.10), pt(a1, 1.0, 0.10)], out=(0, 0, 1))
        mbf(PATHM, True).add([pt(a0, 1.22, 0.09), pt(a0, 1.22 + 3.0 / R, 0.09), pt(a1, 1.22 + 3.0 / R, 0.09), pt(a1, 1.22, 0.09)], out=(0, 0, 1))
    pm = mbf(PATHM, True)
    up(pm, cx + R * 1.5 * SX, cy - 1.5, x + w - 1, cy + 1.5, 0.092); up(pm, x + 1, cy - 1.5, cx - R * 1.5 * SX, cy + 1.5, 0.092)
    up(pm, cx - 1.5, cy + R * 1.5, cx + 1.5, y + h - 1, 0.092); up(pm, cx - 1.5, y + 1, cx + 1.5, cy - R * 1.5, 0.092)
    up(mbf(WOODD, True), cx - R * SX * 1.0, cy - 1.2, cx - R * SX * 1.25, cy + 1.2, 0.13)  # iskele
    up(mbf(WOODD, True), cx - R * SX * 0.55, cy - 1.2, cx - R * SX * 1.0, cy + 1.2, 0.13)
    gx, gy = x + w * 0.80, y + h * 0.22   # köşk
    disc(mbf(FLOORF, True), gx, gy, 5.5, 0.2)
    for k in range(6):
        a = k * math.pi / 3; px, py = gx + 4.6 * math.cos(a), gy + 4.6 * math.sin(a)
        walls(mbf(P_WHITE), px - 0.3, py - 0.3, px + 0.3, py + 0.3, 0.2, 4.5)
    cone(mbf(ROOFR), gx, gy, 6.8, 4.5, 8.5, 12)
    for k in range(10):    # bank + lamba + çiçeklik
        a = (k + 0.5) * 2 * math.pi / 10; bx, by = cx + (rr(a, 1.22) + 5.0) * math.cos(a) * SX, cy + (rr(a, 1.22) + 5.0) * math.sin(a)
        rbox(WOOD, bx - 1.2, by - 0.5, bx + 1.2, by + 0.5, 0.1, 1.1)
        lamp_at(cx + (rr(a + 0.3, 1.22) + 1.6) * math.cos(a + 0.3) * SX, cy + (rr(a + 0.3, 1.22) + 1.6) * math.sin(a + 0.3))
        fx, fy = cx + (rr(a + 0.15, 1.22) + 12) * math.cos(a + 0.15) * SX, cy + (rr(a + 0.15, 1.22) + 12) * math.sin(a + 0.15)
        if x + 5 < fx < x + w - 5 and y + 5 < fy < y + h - 5:
            up(mbf(FLB[k % 4], True), fx - 3, fy - 2, fx + 3, fy + 2, 0.12)
    for _ in range(int(w * h / 120)):
        px, py = r.uniform(x + 4, x + w - 4), r.uniform(y + 4, y + h - 4)
        th = math.atan2(py - cy, (px - cx) / SX)
        if math.hypot((px - cx) / SX, py - cy) < rr(th, 1.5): continue
        if abs(px - cx) < 5 or abs(py - cy) < 5 or math.hypot(px - gx, py - gy) < 9: continue
        tree_at(px, py, r.uniform(3.5, 7))

def do_fair(b, r):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
    wx, wy, WR, WZ = x + w * 0.27, y + h * 0.30, 24, 28   # dönme dolap
    pts = [(wx + WR * math.cos(2 * math.pi * i / 36), wy, WZ + WR * math.sin(2 * math.pi * i / 36)) for i in range(37)]
    for i in range(36): beam(mbf(P_WHITE), pts[i], pts[i + 1], 0.45)
    for i in range(12):
        a = 2 * math.pi * i / 12; beam(mbf(P_WHITE), (wx, wy, WZ), (wx + WR * math.cos(a), wy, WZ + WR * math.sin(a)), 0.25)
    for i in range(16):
        a = 2 * math.pi * i / 16; gx, gz = wx + WR * math.cos(a), WZ + WR * math.sin(a)
        m = PAINTS[i % 6]; walls(mbf(m), gx - 1.3, wy - 1.0, gx + 1.3, wy + 1.0, gz - 3.2, gz - 0.8); up(mbf(m), gx - 1.3, wy - 1.0, gx + 1.3, wy + 1.0, gz - 0.8)
    for sy in (-4, 4):
        for sx in (-12, 12): beam(mbf(P_BLUE), (wx, wy + sy * 0.2, WZ), (wx + sx, wy + sy, 0), 0.7)
    mx, my = x + w * 0.65, y + h * 0.30        # atlıkarınca
    cyl(mbf(P_PINK), mx, my, 9, 0.1, 1.3); cone(mbf(P_RED), mx, my, 11.5, 7.5, 12.5, 16); cyl(mbf(P_WHITE), mx, my, 0.9, 1.3, 7.5, 8)
    for k in range(8):
        a = k * math.pi / 4; beam(mbf(P_YEL), (mx + 7 * math.cos(a), my + 7 * math.sin(a), 1.3), (mx + 7 * math.cos(a), my + 7 * math.sin(a), 7.5), 0.3)
    tx, ty = x + w * 0.88, y + h * 0.5        # serbest düşüş kulesi
    rbox(P_BLUE, tx - 1.3, ty - 1.3, tx + 1.3, ty + 1.3, 0, 42); rbox(P_RED, tx - 3, ty - 3, tx + 3, ty + 3, 30, 32)
    ccx, ccy, A, Bb = x + w * 0.45, y + h * 0.72, w * 0.32, h * 0.17   # hız treni
    N = 90; pp = []
    for i in range(N + 1):
        t = 2 * math.pi * i / N
        pp.append((ccx + A * math.cos(t), ccy + Bb * math.sin(t), 5 + 13 * abs(math.sin(2 * t + 0.5)) + 3 * (1 + math.cos(3 * t))))
    for i in range(N):
        p0, p1 = pp[i], pp[i + 1]; dx, dy = p1[0] - p0[0], p1[1] - p0[1]; L = math.hypot(dx, dy) or 1; nx, ny = -dy / L * 0.9, dx / L * 0.9
        for sgn in (-1, 1): beam(mbf(P_RED), (p0[0] + sgn * nx, p0[1] + sgn * ny, p0[2]), (p1[0] + sgn * nx, p1[1] + sgn * ny, p1[2]), 0.3)
        beam(mbf(P_WHITE), (p0[0], p0[1], p0[2] - 0.6), (p1[0], p1[1], p1[2] - 0.6), 0.25)
        if i % 3 == 0: beam(mbf(P_WHITE), (p0[0], p0[1], 0.1), (p0[0], p0[1], p0[2] - 0.6), 0.4)
    for k in range(6):      # büfeler
        bx, by = x + 10 + k * (w - 20) / 5.0, y + h - 14
        rbox(PAINTS[k % 6], bx - 2.5, by - 2, bx + 2.5, by + 2, 0, 3.5); hip(mbf(P_WHITE if k % 2 else P_RED), bx - 3.2, by - 2.7, bx + 3.2, by + 2.7, 3.5, 2.5, 1.5)
    for sx in (x + w / 2 - 8, x + w / 2 + 8): rbox(P_YEL, sx - 0.8, y + h - 5, sx + 0.8, y + h - 3.4, 0, 9)
    rbox(P_RED, x + w / 2 - 9, y + h - 5.5, x + w / 2 + 9, y + h - 3, 9, 11)
    for k in range(int((w + h) / 9)):
        tt = k * 9.0; px, py = (x + 4 + tt, y + 4) if tt < w - 8 else (x + w - 4, y + 4 + tt - (w - 8))
        if py < y + h - 20: tree_at(px, py, r.uniform(3.5, 5))
    for lx, ly in ((x + 12, y + h * 0.55), (x + w - 12, y + h * 0.7), (x + w * 0.5, y + h * 0.5)): lamp_at(lx, ly)

def do_mall(b, r, market=False):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx = x + w / 2
    if market:
        bx0, by0, bx1, by1, BH = x + 4, y + 4, x + w * 0.82, y + h * 0.42, 14
        wm = facade((0.9, 0.9, 0.88), 14.0, 5.0, 3.0, (0.05, 0.08, 0.12))
    else:
        bx0, by0, bx1, by1, BH = x + 4, y + 4, x + w - 4, y + h * 0.5, 22
        wm = facade((0.78, 0.76, 0.70), 8.0, 5.5, 0.8, (0.05, 0.08, 0.12))
    walls(mbf(wm), bx0, by0, bx1, by1, 0, BH); up(mbf(ROOF), bx0, by0, bx1, by1, BH)
    for _ in range(7):
        ew = r.uniform(3, 7); ex, ey = r.uniform(bx0 + 4, bx1 - ew - 4), r.uniform(by0 + 4, by1 - ew - 4)
        rbox(EQUIP, ex, ey, ex + ew, ey + ew, BH, BH + r.uniform(2, 4))
    if market:
        walls(mbf(P_RED), bx0 - 0.3, by0 - 0.3, bx1 + 0.3, by1 + 0.3, 9, 13)
        rbox(P_RED, bx0 + 8, by1 - 0.5, bx0 + 30, by1 + 1.2, 15, 21)
        rbox(P_WHITE, bx0 + 4, by1, bx0 + 34, by1 + 6, 8, 8.8)
        for k in range(8): rbox(P_GREEN, bx0 + 38 + k * 2.2, by1 + 2, bx0 + 39.6 + k * 2.2, by1 + 4.5, 0.1, 1.2)
    else:
        hip(mbf(PYR), cx - 16, by0 + 8, cx + 16, by1 - 8, BH, 11, 10)
        rbox(P_BLUE, cx - 22, by1 - 0.5, cx + 22, by1 + 1.0, 14, 20)
        rbox(P_WHITE, cx - 20, by1, cx + 20, by1 + 9, 9, 9.8)
        for sx in (cx - 18, cx - 6, cx + 6, cx + 18): walls(mbf(P_WHITE), sx - 0.4, by1 + 8, sx + 0.4, by1 + 8.8, 0, 9)
    parking(x + 4, by1 + (12 if market else 12), x + w - 4, y + h - 4, 0.55, r)
    for k in range(int(w / 14)): tree_at(x + 7 + k * 14, y + h - 2.5, r.uniform(3, 4.5))
    for k in range(4): lamp_at(x + w * (0.15 + 0.23 * k), by1 + 14)

def do_school(b, r):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx = x + w / 2
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
    BH = 14
    for (a0, b0, a1, b1) in ((x + 6, y + 6, x + w - 6, y + 24), (x + 6, y + 24, x + 26, y + h * 0.5), (x + w - 26, y + 24, x + w - 6, y + h * 0.5)):
        walls(mbf(BRICK), a0, b0, a1, b1, 0, BH); up(mbf(ROOF), a0, b0, a1, b1, BH)
        rbox(EQUIP, (a0 + a1) / 2 - 2, (b0 + b1) / 2 - 2, (a0 + a1) / 2 + 2, (b0 + b1) / 2 + 2, BH, BH + 2.5)
    walls(mbf(BRICK), cx - 4.5, y + 24, cx + 4.5, y + 33, 0, 30); hip(mbf(ROOFR), cx - 5, y + 23.5, cx + 5, y + 33.5, 30, 9, 3.5)
    rbox(P_WHITE, cx - 4.7, y + 33.1, cx + 4.7, y + 33.4, 22, 27)
    gx0, gy0, gx1, gy1 = x + w - 38, y + h * 0.58, x + w - 8, y + h * 0.9   # spor salonu
    walls(mbf(facade((0.75, 0.75, 0.72), 12, 5, 2.5, (0.05, 0.08, 0.1))), gx0, gy0, gx1, gy1, 0, 12); hip(mbf(ROOF), gx0, gy0, gx1, gy1, 12, 3, 5)
    fx, fy, fa, fb = x + w * 0.36, y + h * 0.74, w * 0.26, h * 0.15       # saha ve koşu pisti
    ell(mbf(TRACK, True), fx, fy, fa, fb, 0.08, 0.78, 1.0); ell(mbf(PITCH, True), fx, fy, fa, fb, 0.085, 0.0, 0.78)
    wl = mbf(LINEW, True); fa2, fb2 = fa * 0.6, fb * 0.6
    up(wl, fx - fa2, fy - fb2, fx + fa2, fy - fb2 + 0.4, 0.11); up(wl, fx - fa2, fy + fb2 - 0.4, fx + fa2, fy + fb2, 0.11)
    up(wl, fx - fa2, fy - fb2, fx - fa2 + 0.4, fy + fb2, 0.11); up(wl, fx + fa2 - 0.4, fy - fb2, fx + fa2, fy + fb2, 0.11); up(wl, fx - 0.2, fy - fb2, fx + 0.2, fy + fb2, 0.11)
    for sx in (-1, 1): rbox(P_WHITE, fx + sx * fa2 - 0.3, fy - 2, fx + sx * fa2 + 0.3, fy + 2, 0, 2.6)
    px, py = x + w * 0.74, y + h * 0.56          # oyun parkı
    up(mbf(RUBBER, True), px, py, px + 20, py + 14, 0.08)
    rbox(P_RED, px + 2, py + 2, px + 6, py + 6, 0, 5); beam(mbf(P_YEL), (px + 6, py + 4, 4.5), (px + 12, py + 4, 0.4), 0.8)
    for sx in (px + 12, px + 18):
        beam(mbf(P_BLUE), (sx, py + 9, 0), (sx, py + 10.5, 5.5), 0.25); beam(mbf(P_BLUE), (sx, py + 12, 0), (sx, py + 10.5, 5.5), 0.25)
    beam(mbf(P_BLUE), (px + 12, py + 10.5, 5.5), (px + 18, py + 10.5, 5.5), 0.25)
    for k in range(2):  # servis otobüsleri
        bx = x + 12 + k * 16; rbox(P_YEL, bx, y + h - 8, bx + 11, y + h - 5.2, 0.6, 3.6)
    for k in range(int(w / 12)):
        tree_at(x + 6 + k * 12, y + h - 2.2, r.uniform(3, 4.5))
    for k in range(4): lamp_at(x + w * (0.2 + 0.2 * k), y + 40)


# ---------- camiler ve fütüristik stadyum ----------
def glow(rgb, st_day, st_night):
    key = ('g', tuple(rgb), NIGHT)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('g%d' % len(_mc)); ee = nt.nodes.new('ShaderNodeEmission')
    ee.inputs['Color'].default_value = (*rgb, 1); ee.inputs['Strength'].default_value = st_night if NIGHT else st_day
    nt.links.new(ee.outputs['Emission'], out.inputs['Surface']); _mc[key] = m
    return m

LIME = surf((0.84, 0.80, 0.70), 0.85, 0.05, 0.8, 0.15); WARMST = surf((0.66, 0.52, 0.37), 0.85, 0.07, 0.9, 0.2)
LEAD = surf((0.34, 0.38, 0.40), 0.45, 0.08, 1.0, 0.1, 0.5); TURQ = surf((0.08, 0.52, 0.52), 0.35, 0.08, 1.0, 0.1, 0.3)
GOLDM = surf((0.85, 0.65, 0.15), 0.3, 0.0, 1, 0, 0.9); CONC = surf((0.88, 0.88, 0.86), 0.7, 0.04, 0.8, 0.1)
DARKM = surf((0.10, 0.10, 0.11), 0.5, 0.05, 1, 0.1); SGLASS = surf((0.10, 0.20, 0.30), 0.12, 0.05, 1, 0.05, 0.85)
SEATB = surf((0.10, 0.30, 0.75), 0.8, 0.05, 1.2, 0.1); SEATW = surf((0.85, 0.87, 0.9), 0.8, 0.05, 1.2, 0.1)
WHITEM = surf((0.93, 0.94, 0.95), 0.35, 0.02, 1.0, 0.05, 0.2)

def dome(mb, cx, cy, r, z0, n=24, rings=7, sz=1.0):
    for j in range(rings):
        a0, a1 = (math.pi / 2) * j / rings, (math.pi / 2) * (j + 1) / rings
        r0, r1, h0, h1 = r * math.cos(a0), r * math.cos(a1), z0 + r * sz * math.sin(a0), z0 + r * sz * math.sin(a1)
        for i in range(n):
            t0, t1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
            p = [(cx + r0 * math.cos(t0), cy + r0 * math.sin(t0), h0), (cx + r0 * math.cos(t1), cy + r0 * math.sin(t1), h0),
                 (cx + r1 * math.cos(t1), cy + r1 * math.sin(t1), h1), (cx + r1 * math.cos(t0), cy + r1 * math.sin(t0), h1)]
            if j == rings - 1: p = p[:3]
            mb.add(p, out=(math.cos((t0 + t1) / 2), math.sin((t0 + t1) / 2), 0.6))

def minaret(shaft, cap, cx, cy, r, H, tip=None):
    cyl(mbf(shaft), cx, cy, r, 0, H * 0.72, 12)
    cyl(mbf(shaft), cx, cy, r * 1.7, H * 0.72, H * 0.72 + 0.9, 12)
    cyl(mbf(shaft), cx, cy, r * 0.8, H * 0.72 + 0.9, H, 12)
    cone(mbf(cap), cx, cy, r * 1.0, H, H + r * 5, 12)
    beam(mbf(GOLDM), (cx, cy, H + r * 5), (cx, cy, H + r * 5 + 2.2), 0.18)
    if tip: cyl(mbf(tip), cx, cy, r * 0.9, H * 0.72 + 0.9, H * 0.72 + 1.8, 12)

def loft(mb, cx, cy, a0, b0, z0, a1, b1, z1, s, nz, n=56):
    for i in range(n):
        t0, t1 = 2 * math.pi * i / n, 2 * math.pi * (i + 1) / n
        p = [(cx + a0 * math.cos(t0), cy + b0 * math.sin(t0), z0), (cx + a0 * math.cos(t1), cy + b0 * math.sin(t1), z0),
             (cx + a1 * math.cos(t1), cy + b1 * math.sin(t1), z1), (cx + a1 * math.cos(t0), cy + b1 * math.sin(t0), z1)]
        tm = (t0 + t1) / 2
        mb.add(p, out=(s * math.cos(tm), s * math.sin(tm), nz))

def courtyard(b, r, fy0, fount=True):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
    if fount:
        fx, fy = x + w / 2, (fy0 + y + h) / 2
        cyl(mbf(STONE), fx, fy, 3.4, 0.08, 1.0, 14); disc(mbf(WATER), fx, fy, 2.7, 0.95)
    for k in range(int(w / 10)):
        tree_at(x + 6 + k * 10, y + h - 2.5, r.uniform(3, 4.2)); tree_at(x + 6 + k * 10, y + 3, r.uniform(3, 4.2))
    for lx, ly in ((x + 10, y + h * 0.5), (x + w - 10, y + h * 0.5), (x + w / 2, y + h - 8)): lamp_at(lx, ly)

def do_mosque(b, r, var):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; mx = x + w / 2
    if var == 0:      # klasik Osmanlı: büyük kubbe, yarım kubbeler, 4 ince minare
        my = y + h * 0.40; a = min(w, h) * 0.17
        wm = facade((0.84, 0.80, 0.70), 7.0, 6.0, 1.6, (0.04, 0.07, 0.1))
        walls(mbf(wm), mx - a, my - a, mx + a, my + a, 0, 14); up(mbf(LIME), mx - a, my - a, mx + a, my + a, 14)
        cyl(mbf(LIME), mx, my, a * 0.85, 14, 19, 24); dome(mbf(LEAD), mx, my, a * 0.85, 19, 28, 8, 1.0)
        beam(mbf(GOLDM), (mx, my, 19 + a * 0.85), (mx, my, 19 + a * 0.85 + 4), 0.25)
        for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1)): dome(mbf(LEAD), mx + sx * a * 0.95, my + sy * a * 0.95, a * 0.55, 13, 18, 6, 0.9)
        for sx in (-1, 1):
            for sy in (-1, 1):
                dome(mbf(LEAD), mx + sx * a * 0.98, my + sy * a * 0.98, a * 0.28, 14, 14, 5, 1.0)
                minaret(LIME, LEAD, mx + sx * (a + 4.5), my + sy * (a + 4.5), 1.35, 46, None)
        fy0 = my + a + 8
        rbox(LIME, x + 6, fy0, x + w - 6, fy0 + 1.2, 0, 4.6); rbox(LIME, x + 6, y + h - 7, x + w - 6, y + h - 5.8, 0, 4.6)
        rbox(LIME, x + 6, fy0, x + 7.2, y + h - 5.8, 0, 4.6); rbox(LIME, x + w - 7.2, fy0, x + w - 6, y + h - 5.8, 0, 4.6)
        for k in range(int((w - 12) / 8)):
            dome(mbf(LEAD), x + 10 + k * 8, fy0 + 0.6, 2.4, 4.6, 12, 4, 1.0); dome(mbf(LEAD), x + 10 + k * 8, y + h - 6.4, 2.4, 4.6, 12, 4, 1.0)
        courtyard(b, r, fy0 + 2)
    elif var == 1:    # Selçuklu/Anadolu: dikdörtgen taş hacim, kubbe, taç kapı, ikiz firuze minare
        hx0, hx1, hy0, hy1 = x + w * 0.16, x + w * 0.84, y + h * 0.14, y + h * 0.52
        wm = facade((0.66, 0.52, 0.37), 7.5, 5.5, 1.8, (0.04, 0.07, 0.1))
        walls(mbf(wm), hx0, hy0, hx1, hy1, 0, 12); hip(mbf(LEAD), hx0, hy0, hx1, hy1, 12, 3, 6)
        dr = min(hx1 - hx0, hy1 - hy0) * 0.30
        cyl(mbf(WARMST), mx, (hy0 + hy1) / 2, dr, 12, 17, 20); dome(mbf(TURQ), mx, (hy0 + hy1) / 2, dr, 17, 24, 7, 0.9)
        rbox(WARMST, mx - 7, hy1, mx + 7, hy1 + 2.5, 0, 22); rbox(DARKM, mx - 3.2, hy1 + 2.5, mx + 3.2, hy1 + 2.8, 0, 14)
        rbox(DARKM, mx - 2.2, hy1 + 2.5, mx + 2.2, hy1 + 2.85, 14, 16.5); rbox(GOLDM, mx - 7.3, hy1, mx + 7.3, hy1 + 2.6, 22, 23)
        for sx in (-1, 1): minaret(TURQ, LEAD, mx + sx * 11.5, hy1 + 1.5, 1.7, 40, None)
        fy0 = hy1 + 6
        for k in range(int((hx1 - hx0) / 6)):
            rbox(LIME, hx0 + 1 + k * 6, fy0, hx0 + 1.8 + k * 6, fy0 + 0.8, 0, 3.4)
        rbox(LIME, hx0, fy0 + 0.0, hx1, fy0 + 0.3, 3.2, 3.6)
        courtyard(b, r, fy0 + 2)
    else:             # modern: dairesel salon, kademeli konik çatı, tek ince minare
        my = y + h * 0.42; R = min(w, h) * 0.30
        wm = facade((0.88, 0.88, 0.86), 6.0, 7.0, 3.0, (0.06, 0.1, 0.14))
        cyl(mbf(wm), mx, my, R, 0, 11, 28); cone(mbf(CONC), mx, my, R * 1.15, 11, 18, 40)
        cone(mbf(WHITEM), mx, my, R * 0.62, 18, 27, 32); beam(mbf(GOLDM), (mx, my, 27), (mx, my, 33), 0.25)
        cyl(mbf(DARKM), mx, my, R * 1.15, 10.6, 11, 40)
        gz = glow((0.3, 1.0, 0.55), 2.0, 14)
        minaret(CONC, WHITEM, x + w - 14, y + 14, 1.15, 62, gz)
        cyl(mbf(gz), x + w - 14, y + 14, 1.0, 62, 66, 12)
        up(mbf(WATER, True), x + 8, my + R + 5, x + w - 8, my + R + 14, 0.12)
        up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
        fy0 = my + R + 6
        for k in range(int(w / 10)):
            tree_at(x + 6 + k * 10, y + h - 2.5, r.uniform(3, 4.2))
        for lx, ly in ((x + 10, y + h * 0.5), (x + w - 10, y + h * 0.7), (mx, y + h - 8)): lamp_at(lx, ly)

def do_stadium(b, r):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx, cy = x + w / 2, y + h / 2
    A, B = w * 0.43, h * 0.40
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
    ell(mbf(PITCH, True), cx, cy, 0.5 * A, 0.5 * B, 0.12, 0.0, 1.0)
    wl = mbf(LINEW, True); fa, fb = 0.42 * A, 0.42 * B
    up(wl, cx - fa, cy - fb, cx + fa, cy - fb + 0.4, 0.14); up(wl, cx - fa, cy + fb - 0.4, cx + fa, cy + fb, 0.14)
    up(wl, cx - fa, cy - fb, cx - fa + 0.4, cy + fb, 0.14); up(wl, cx + fa - 0.4, cy - fb, cx + fa, cy + fb, 0.14); up(wl, cx - 0.2, cy - fb, cx + 0.2, cy + fb, 0.14)
    loft(mbf(SEATB), cx, cy, 0.52 * A, 0.52 * B, 0.8, 0.70 * A, 0.70 * B, 8, -1, 0.8)
    ell(mbf(CONC), cx, cy, 0.72 * A, 0.72 * B, 8.1, 0.70, 1.0)
    loft(mbf(SEATW), cx, cy, 0.72 * A, 0.72 * B, 8.1, 0.88 * A, 0.88 * B, 16, -1, 0.8)
    loft(mbf(SGLASS), cx, cy, 0.98 * A, 0.98 * B, 0, 1.07 * A, 1.07 * B, 22, 1, -0.3)
    loft(mbf(SGLASS), cx, cy, 0.88 * A, 0.88 * B, 16, 0.98 * A, 0.98 * B, 16.0, 1, 0.0, 56)
    gl = glow((0.25, 0.9, 1.0), 2.5, 18)
    # halka çatı: dışta alçak, içe doğru yükselen beyaz kanat + parlayan kenar şeritleri
    loft(mbf(WHITEM), cx, cy, 1.10 * A, 1.10 * B, 22.2, 0.64 * A, 0.64 * B, 29, 0, 1.0)
    loft(mbf(WHITEM), cx, cy, 1.10 * A, 1.10 * B, 21.0, 0.64 * A, 0.64 * B, 27.8, 0, -1.0)
    loft(mbf(WHITEM), cx, cy, 0.64 * A, 0.64 * B, 27.8, 0.64 * A, 0.64 * B, 29, -1, 0.0)
    loft(mbf(WHITEM), cx, cy, 1.10 * A, 1.10 * B, 21.0, 1.10 * A, 1.10 * B, 22.2, 1, 0.0)
    loft(mbf(gl), cx, cy, 0.645 * A, 0.645 * B, 27.9, 0.645 * A, 0.645 * B, 28.9, -1, 0.0)
    loft(mbf(gl), cx, cy, 1.115 * A, 1.115 * B, 21.2, 1.115 * A, 1.115 * B, 22.0, 1, 0.0)
    loft(mbf(gl), cx, cy, 0.98 * A, 0.98 * B, 15.2, 0.98 * A, 0.98 * B, 15.8, 1, 0.0)
    for i in range(12):   # eğik destek kolonları
        t = 2 * math.pi * (i + 0.5) / 12; c, s_ = math.cos(t), math.sin(t)
        beam(mbf(WHITEM), (cx + 1.22 * A * c, cy + 1.22 * B * s_, 0), (cx + 1.08 * A * c, cy + 1.08 * B * s_, 21.5), 0.65)
    for i in range(4):    # ışıklı kuleler
        t = math.pi / 4 + i * math.pi / 2; px, py = cx + 1.28 * A * math.cos(t), cy + 1.28 * B * math.sin(t)
        beam(mbf(WHITEM), (px, py, 0), (px, py, 46), 0.8); cone(mbf(gl), px, py, 1.6, 46, 52, 10)
    for k in range(int((w + h) / 11)):
        tt = k * 11.0; px, py = (x + 5 + tt, y + 4) if tt < w - 10 else (x + w - 5, y + 4 + tt - (w - 10))
        if py < y + h - 8: tree_at(px, py, r.uniform(3, 4.4))
    for lx, ly in ((x + 10, y + h - 8), (x + w - 10, y + h - 8), (x + w / 2, y + h - 6)): lamp_at(lx, ly)

for bi, b in enumerate(S['blocks']):
    rr_ = random.Random(1000 + bi)
    if b['k'] == 'lake': do_lake(b, rr_)
    elif b['k'] == 'fair': do_fair(b, rr_)
    elif b['k'] == 'mall': do_mall(b, rr_)
    elif b['k'] == 'market': do_mall(b, rr_, True)
    elif b['k'] == 'school': do_school(b, rr_)
    elif b['k'] == 'mosque': do_mosque(b, rr_, b.get('v') or 0)
    elif b['k'] == 'stadium': do_stadium(b, rr_)

for mb, mat, hold in MBS.values():
    ob = mb.build(mat.name, mat)
    ob['hold'] = hold

# ---------- ağaç ve direk (bağlı kopyalar) ----------
TRUNK = surf((0.22, 0.15, 0.09), 0.9, 0.1, 2, 0.3)
CROWN = surf((0.10, 0.28, 0.07), 0.9, 0.35, 0.9, 0.8)
BARE = SEASON == 'winter'   # kışın yapraksız: küçük, seyrek taç
def make_tree(crown, k):
    bm = bmesh.new()
    r = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=6, radius1=0.35, radius2=0.25, depth=3.0)
    bmesh.ops.translate(bm, verts=r['verts'], vec=(0, 0, 1.5))
    for f in bm.faces: f.material_index = 0
    for (vx, vy, vz, rad) in ((0, 0, 4.4, 2.3), (1.4, 0.6, 3.8, 1.6), (-1.2, -0.7, 4.0, 1.5), (0.3, -1.3, 5.3, 1.3)):
        r = bmesh.ops.create_icosphere(bm, subdivisions=2, radius=rad * (0.5 if BARE else 1.0))
        bmesh.ops.translate(bm, verts=r['verts'], vec=(vx, vy, vz))
        for f in {f for v in r['verts'] for f in v.link_faces}: f.material_index = 1
    me = bpy.data.meshes.new('tree%d' % k); bm.to_mesh(me); bm.free()
    me.materials.append(TRUNK); me.materials.append(crown)
    return me
TREES = [make_tree(surf(c, 0.9, 0.35, 0.9, 0.8), k) for k, c in enumerate(TCOLS)]
bm = bmesh.new()
r = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=6, radius1=0.3, radius2=0.2, depth=7.0)
bmesh.ops.translate(bm, verts=r['verts'], vec=(0, 0, 3.5))
pole = bpy.data.meshes.new('pole'); bm.to_mesh(pole); bm.free(); pole.materials.append(EQUIP)
def _water_polys():
    out = []
    for mat in (WATER, SAND):
        ent = MBS.get(mat.name)
        if not ent: continue
        mb = ent[0]
        for f in mb.f: out.append([(mb.v[i][0], -mb.v[i][1]) for i in f])
    return out
WPOLY = _water_polys()
def _in_poly(px, py, poly):
    inside = False; n = len(poly)
    for i in range(n):
        (xa, ya), (xb, yb) = poly[i], poly[(i + 1) % n]
        if (ya > py) != (yb > py) and px < (xb - xa) * (py - ya) / (yb - ya) + xa: inside = not inside
    return inside
def tree_blocked(o):
    x, y, m = o['x'], o['y'], o['r'] * 0.6
    for (x0, y0, x1, y1) in FOOT:
        if x0 - m < x < x1 + m and y0 - m < y < y1 + m: return True
    for (cx, cy, r) in FOOTC:
        if (x - cx) ** 2 + (y - cy) ** 2 < (r + m) ** 2: return True
    for p in WPOLY:
        xs = [q[0] for q in p]; ys = [q[1] for q in p]
        if min(xs) - 1 < x < max(xs) + 1 and min(ys) - 1 < y < max(ys) + 1 and _in_poly(x, y, p): return True
    return False
_nt0 = sum(1 for o in S['objs'] if o['k'] == 't')
S['objs'] = [o for o in S['objs'] if o['k'] != 't' or not tree_blocked(o)]
print('TREES kept', sum(1 for o in S['objs'] if o['k'] == 't'), 'of', _nt0)
TREE_OBJS = []
for o in S['objs']:
    if o['k'] == 't':
        ob = bpy.data.objects.new('t', rng.choice(TREES)); s = o['r'] / 3.0 * rng.uniform(0.85, 1.2)
        ob.rotation_mode = 'ZYX'; ob.scale = (s, s, s * rng.uniform(0.9, 1.15)); ob.rotation_euler[2] = rng.uniform(0, 6.28)
        ob['wm'] = rng.uniform(0.5, 1.2); TREE_OBJS.append(ob)
    elif o['k'] == 'p':
        ob = bpy.data.objects.new('p', pole)
    else:
        continue
    ob.location = (o['x'], -o['y'], 0.1); sc.collection.objects.link(ob)

# ---------- ışık, gökyüzü, kamera ----------
PHS = {  # yükselti, azimut (ekranda sağ eksenden; 180-360 = kameraya bakan yarı), renk, enerji, dünya gücü
    'sunrise': (8, 190, (1.0, 0.60, 0.35), 3.0, 0.25), 'morning': (38, 215, (1.0, 0.93, 0.80), 4.0, 0.30),
    'noon': (62, 250, (1.0, 0.97, 0.90), 4.5, 0.35), 'afternoon': (38, 305, (1.0, 0.90, 0.72), 4.0, 0.30),
    'sunset': (6, 350, (1.0, 0.45, 0.20), 4.0, 0.30), 'night': (40, 215, (0.55, 0.65, 1.0), 0.5, 1.0)}
el_d, az_d, scol, sE, ws = PHS[PHASE]
OVC = {'cloudy': ((0.64, 0.67, 0.72), 0.12, 20, 1.7), 'rain': ((0.46, 0.50, 0.57), 0.06, 25, 1.35), 'snow': ((0.80, 0.84, 0.90), 0.10, 20, 0.62)}.get(WX)
OVS = {'sunrise': 0.55, 'morning': 0.85, 'noon': 1.0, 'afternoon': 0.85, 'sunset': 0.5}
if OVC:
    sE = sE * OVC[1] * (1 if not NIGHT else 2); scol = tuple(0.5 * c + 0.5 for c in scol)
en, az = math.radians(el_d), math.radians(az_d)
hd = Vector((1, 1, 0)).normalized() * math.cos(az) + Vector((-1, 1, 0)).normalized() * math.sin(az)
toward = Vector((hd.x * math.cos(en), hd.y * math.cos(en), math.sin(en)))
sun = bpy.data.lights.new('sun', 'SUN'); sun.energy = sE; sun.angle = math.radians((OVC[2] if OVC else 1.5) if not NIGHT else 3); sun.color = scol
so = bpy.data.objects.new('sun', sun); sc.collection.objects.link(so)
so.rotation_euler = (-toward).to_track_quat('-Z', 'Y').to_euler()
w = bpy.data.worlds.new('w'); w.use_nodes = True; sc.world = w
bg = w.node_tree.nodes['Background']; bg.inputs['Strength'].default_value = ws
if NIGHT:
    bg.inputs['Color'].default_value = (0.015, 0.025, 0.06, 1) if WX in ('clear', 'wind') else ((0.012, 0.018, 0.04, 1) if WX != 'snow' else (0.03, 0.04, 0.07, 1))
elif OVC:
    bg.inputs['Color'].default_value = (*OVC[0], 1); bg.inputs['Strength'].default_value = OVC[3] * OVS[PHASE]
else:
    try:
        sky = w.node_tree.nodes.new('ShaderNodeTexSky')
        for t in ('MULTIPLE_SCATTERING', 'NISHITA'):
            try: sky.sky_type = t; break
            except Exception: pass
        sky.sun_disc = False; sky.sun_elevation = en
        w.node_tree.links.new(sky.outputs['Color'], bg.inputs['Color'])
    except Exception as ex:
        print('sky fallback', ex); bg.inputs['Color'].default_value = (0.5, 0.65, 0.9, 1)

if NIGHT:  # sokak lambaları: parlak başlık + nokta ışık
    em = bpy.data.materials.new('lampem'); em.use_nodes = True; nt = em.node_tree; nt.nodes.clear()
    oo = nt.nodes.new('ShaderNodeOutputMaterial'); ee = nt.nodes.new('ShaderNodeEmission')
    ee.inputs['Color'].default_value = (1, 0.78, 0.45, 1); ee.inputs['Strength'].default_value = 40
    nt.links.new(ee.outputs['Emission'], oo.inputs['Surface'])
    bm = bmesh.new(); bmesh.ops.create_icosphere(bm, subdivisions=1, radius=0.7)
    head = bpy.data.meshes.new('head'); bm.to_mesh(head); bm.free(); head.materials.append(em)
    for o in S['objs']:
        if o['k'] != 'p': continue
        ob = bpy.data.objects.new('h', head); ob.location = (o['x'], -o['y'], 7.3); sc.collection.objects.link(ob)
        lt = bpy.data.lights.new('l', 'POINT'); lt.energy = 2500; lt.color = (1, 0.78, 0.45); lt.shadow_soft_size = 0.7
        lo = bpy.data.objects.new('l', lt); lo.location = (o['x'], -o['y'], 7.0); sc.collection.objects.link(lo)

cam = bpy.data.cameras.new('cam'); cam.type = 'ORTHO'; cam.ortho_scale = W / (math.sqrt(2) * C); cam.clip_end = 30000
co = bpy.data.objects.new('cam', cam); sc.collection.objects.link(co); sc.camera = co
co.rotation_euler = (math.radians(60), 0, math.radians(45))
tgt = Vector((LW / 2, -LW / 2, 0)); co.location = tgt + Vector((0.612, -0.612, 0.5)) * 5000

sc.render.engine = 'CYCLES'
cy = sc.cycles; cy.device = 'CPU'; cy.samples = SAMPLES; cy.use_denoising = True
try: cy.denoiser = 'OPENIMAGEDENOISE'
except Exception: pass
cy.max_bounces = 4; cy.diffuse_bounces = 3; cy.glossy_bounces = 3
for vt in ('AgX', 'Filmic', 'Standard'):
    try: sc.view_settings.view_transform = vt; break
    except Exception: pass
for lk in ('AgX - Medium High Contrast', 'Medium High Contrast', 'Medium Contrast'):
    try: sc.view_settings.look = lk; break
    except Exception: pass
sc.view_settings.exposure = 0.8 if NIGHT else -0.3
sc.render.resolution_x, sc.render.resolution_y = (1920, 540) if MODE == 'preview' else (W, H)
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'

def go(path, alpha):
    sc.render.film_transparent = alpha
    sc.render.image_settings.color_mode = 'RGBA' if alpha else 'RGB'
    sc.render.filepath = path
    bpy.ops.render.render(write_still=True)

tag = '' if WX == 'clear' else WX + '_'
if WX == 'wind' and MODE != 'trees':   # ağaçlar ayrı katmanda sallanır: ana resimde kamera görmesin
    for ob in TREE_OBJS: ob.visible_camera = False
if MODE == 'trees':   # yalnız ağaçlar: diğer her şey holdout (bina arkasındaki ağaç doğru kesilir)
    for ob in sc.objects:
        if ob.type == 'MESH' and ob not in TREE_OBJS: ob.is_holdout = True
    amp = (0.0, 0.30, -0.26)[FR]
    for ob in TREE_OBJS:
        ob.rotation_euler[1] = amp * ob['wm']; ob.rotation_euler[0] = 0.4 * amp * ob['wm']
    sc.render.resolution_x, sc.render.resolution_y = W // 2, H // 2
    cy.samples = SAMPLES
    go(D + '/trees_%s_%d.png' % (PHASE, FR), True)
elif MODE == 'mask':
    for ob in sc.objects:
        if ob.get('hold'): ob.is_holdout = True
    if WX == 'wind':
        for ob in TREE_OBJS: ob.is_holdout = True
    cy.samples = 24; cy.use_denoising = False
    go(D + ('/occ_mask_wind.png' if WX == 'wind' else '/occ_mask.png'), True)
else:
    go(D + {'preview': '/preview_%s%s.png', 'mid': '/mid_%s%s.png', 'full': '/city_%s%s.png'}[MODE] % (tag, PHASE), False)
print('RENDER_DONE')

import bpy, bmesh, math, sys, os, json
from mathutils import Vector, Matrix

# blender -b -P sprites.py -- <rawdir> <tags,virgülle> [car,ped] [quick]
# Her etiket için bütün araçlar ve bütün insanlar tek büyük ızgarada çizilir (3x); paket.py keser, küçültür, sprites/ altına yazar.
# Etiketler: sunrise morning noon afternoon sunset (güneşte), aynısı + 's' (bina gölgesinde), ov (kapalı hava), night. İnsanlarda ayrıca rov rnight (şemsiye), sov snight (kışlık).
A = sys.argv[sys.argv.index('--') + 1:]
RAW, TAGS = A[0], A[1].split(',')
WHAT = A[2].split(',') if len(A) > 2 else ['car', 'ped']
QUICK = len(A) > 3
os.makedirs(RAW, exist_ok=True)
SS, PPU = 3, 2 * math.sqrt(2)          # süper örnekleme, ekran px / birim (render.py C=2)
CELL = {'car': 64, 'ped': 44}          # son çözünürlükte kare kutu
KCAR, KPED = 1.06, 1.45                # park etmiş araçlarla aynı boy; insan ~6-7 px görünsün diye büyütülmüş
lin = lambda c: tuple(v ** 2.2 for v in c)

# ---------- renkler (sRGB) ----------
PAINTS = [(0.69, 0.69, 0.67), (0.13, 0.125, 0.12), (0.41, 0.41, 0.40), (0.54, 0.54, 0.53), (0.22, 0.26, 0.33), (0.42, 0.18, 0.16), (0.62, 0.57, 0.48), (0.24, 0.28, 0.24)]
KINDS = {'sedan': PAINTS, 'hatch': PAINTS, 'suv': PAINTS,
         'taxi': [(0.76, 0.54, 0.12), (0.38, 0.48, 0.48), (0.13, 0.125, 0.12)],
         'van': [(0.70, 0.70, 0.64), (0.59, 0.59, 0.58), (0.36, 0.36, 0.35)],
         'minibus': [(0.70, 0.70, 0.63), (0.22, 0.22, 0.21), (0.48, 0.52, 0.53)],
         'bus': [(0.45, 0.20, 0.18), (0.36, 0.43, 0.44), (0.70, 0.69, 0.65)],
         'truck': [(0.70, 0.70, 0.64), (0.27, 0.32, 0.38), (0.45, 0.24, 0.20)],
         'moto': [(0.14, 0.14, 0.14), (0.64, 0.64, 0.63), (0.42, 0.18, 0.16)]}

bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = 'CYCLES'; cy = sc.cycles; cy.device = 'CPU'
cy.samples = 8 if QUICK else 20; cy.use_denoising = False; cy.filter_width = 1.5; cy.max_bounces = 4; cy.sample_clamp_indirect = 10
sc.render.film_transparent = True
sc.render.image_settings.file_format = 'PNG'; sc.render.image_settings.color_mode = 'RGBA'
sc.view_settings.view_transform = 'AgX'


# ---------- malzemeler ----------
GLOW = {}   # malzeme adı -> (gece, kapalı hava, gündüz) ışıma gücü


def mat(name, col=None, rough=0.5, metal=0.0, coat=0.0, glow=None, gcol=None):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes['Principled BSDF']
    b.inputs['Roughness'].default_value = rough; b.inputs['Metallic'].default_value = metal
    b.inputs['Coat Weight'].default_value = coat; b.inputs['Coat Roughness'].default_value = 0.06
    if col: b.inputs['Base Color'].default_value = (*lin(col), 1)
    else:   # boya: renk nesneden gelir
        oi = m.node_tree.nodes.new('ShaderNodeObjectInfo'); m.node_tree.links.new(oi.outputs['Color'], b.inputs['Base Color'])
    if glow: b.inputs['Emission Color'].default_value = (*(gcol or (1, 1, 1)), 1); GLOW[name] = glow
    return m


PAINT = mat('paint', None, 0.36, 0.0, 0.12)
GLASS = mat('glass', (0.07, 0.085, 0.10), 0.16, 0, 0)
BGLASS = mat('bglass', (0.08, 0.095, 0.11), 0.15, 0, 0.3, (1.1, 0.12, 0), (1.0, 0.82, 0.55))
DARK = mat('dark', (0.10, 0.10, 0.10), 0.8)
RIM = mat('rim', (0.50, 0.51, 0.53), 0.4, 0.5)
HEAD = mat('head', (0.85, 0.85, 0.82), 0.15, 0, 0, (45, 1.2, 0.2), (1, 0.93, 0.80))
TAIL = mat('tail', (0.42, 0.05, 0.04), 0.25, 0, 0, (14, 0.8, 0.1), (1, 0.05, 0.03))
SIGN = mat('sign', (0.85, 0.80, 0.55), 0.4, 0, 0, (4, 0.2, 0), (1, 0.75, 0.30))
WHITE = mat('white', (0.78, 0.78, 0.76), 0.5)
GREY = mat('grey', (0.55, 0.56, 0.57), 0.6)
CLOTH = {}


def cloth(c):
    if c not in CLOTH: CLOTH[c] = mat('c%d' % len(CLOTH), c, 0.85)
    return CLOTH[c]


# ---------- örgü kurucu ----------
class Mesh:
    def __init__(s): s.bm, s.mats = bmesh.new(), []

    def add(s, geom, m, smooth=False):
        if m not in s.mats: s.mats.append(m)
        i = s.mats.index(m)
        for f in {f for v in geom for f in v.link_faces}: f.material_index = i; f.smooth = smooth

    def box(s, cx, cy, cz, sx, sy, sz, m):
        s.add(bmesh.ops.create_cube(s.bm, matrix=Matrix.Translation((cx, cy, cz)) @ Matrix.Diagonal((sx, sy, sz, 1)))['verts'], m)

    def prism(s, prof, w0, w1, m, bev=0.05):
        """Yan profil (x, z) enine uzatılır; yarı genişlik altta w0, üstte w1."""
        z0, z1 = min(p[1] for p in prof), max(p[1] for p in prof); W = lambda z: w0 + (w1 - w0) * (z - z0) / (z1 - z0)
        a, b = [[s.bm.verts.new((x, sg * W(z), z)) for x, z in prof] for sg in (-1, 1)]
        fs = [s.bm.faces.new(a), s.bm.faces.new(b[::-1])] + [s.bm.faces.new((a[i], b[i], b[i - 1], a[i - 1])) for i in range(len(a))]
        bmesh.ops.recalc_face_normals(s.bm, faces=fs)
        if bev: r = bmesh.ops.bevel(s.bm, geom=list({e for f in fs for e in f.edges}), offset=bev, segments=2, affect='EDGES', profile=0.6); a, b = r['verts'], []
        s.add(a + b, m)

    def limb(s, p0, p1, r0, r1, m, n=8):
        a, b = Vector(p0), Vector(p1); d = b - a
        s.add(bmesh.ops.create_cone(s.bm, cap_ends=True, segments=n, radius1=r0, radius2=r1, depth=d.length, matrix=Matrix.Translation((a + b) / 2) @ d.to_track_quat('Z', 'Y').to_matrix().to_4x4())['verts'], m, n > 8)

    def ball(s, c, r, m, sc3=(1, 1, 1)):
        s.add(bmesh.ops.create_uvsphere(s.bm, u_segments=12, v_segments=8, radius=r, matrix=Matrix.Translation(c) @ Matrix.Diagonal((*sc3, 1)))['verts'], m, True)

    def done(s, scale):
        me = bpy.data.meshes.new('m'); s.bm.transform(Matrix.Scale(scale, 4)); s.bm.to_mesh(me); s.bm.free()
        for m in s.mats: me.materials.append(m)
        return me


# ---------- araçlar (metre) ----------
def wheels(g, xs, W, r):
    for x in xs:
        for sg in (-1, 1):
            y = sg * W / 2
            g.limb((x, y - sg * 0.24, r), (x, y + sg * 0.012, r), r * 1.18, r * 1.18, DARK, 16)
            g.limb((x, y - sg * 0.1, r), (x, y + sg * 0.03, r), r * 0.62, r * 0.62, RIM, 12)


def lamps(g, L, W, zf, zr, hf=0.13, hr=0.14):
    for sg in (-1, 1):
        g.box(L / 2 - 0.07, sg * (W / 2 - 0.26), zf, 0.18, 0.38, hf, HEAD)
        g.box(-L / 2 + 0.06, sg * (W / 2 - 0.22), zr, 0.16, 0.34, hr, TAIL)
    g.box(L / 2 - 0.02, 0, zf - 0.12, 0.08, W * 0.42, 0.22, DARK); g.box(-L / 2 + 0.03, 0, zr - 0.18, 0.08, 0.5, 0.12, WHITE)


def cabin(g, prof, w0, w1, roof):
    g.prism(prof, w0, w1, GLASS, 0.03)
    x0, x1, z = roof
    g.prism([(x0, z - 0.03), (x0 + 0.06, z + 0.05), (x1 - 0.08, z + 0.05), (x1, z - 0.03)], w1 + 0.015, w1 - 0.05, PAINT, 0.015)
    xb = (x0 + x1) / 2; zb = min(p[1] for p in prof)
    for sg in (-1, 1): g.limb((xb, sg * w0, zb), (xb, sg * w1, z), 0.05, 0.04, PAINT, 4)


def car(k):
    g = Mesh()
    if k in ('sedan', 'taxi'):
        L, W = 4.6, 1.82
        g.prism([(-2.1, .20), (-2.29, .40), (-2.27, .86), (-2.12, .99), (-1.45, 1.03), (0.95, .97), (2.0, .80), (2.25, .64), (2.3, .40), (2.12, .20)], .90, .82, PAINT)
        cabin(g, [(-1.80, .99), (-1.02, 1.42), (0.22, 1.43), (1.18, .95)], .81, .60, (-1.08, 0.30, 1.42))
        wheels(g, (1.42, -1.36), W, .32); lamps(g, L, W, .66, .82)
        if k == 'taxi': g.box(-.35, 0, 1.56, .22, .62, .17, SIGN)
        for sg in (-1, 1): g.box(.72, sg * .98, 1.0, .16, .16, .12, PAINT)
    elif k == 'hatch':
        L, W = 4.0, 1.76
        g.prism([(-1.85, .20), (-1.99, .42), (-1.97, .95), (-1.75, 1.03), (0.95, .97), (1.72, .82), (1.95, .64), (2.0, .40), (1.82, .20)], .87, .80, PAINT)
        cabin(g, [(-1.88, .99), (-1.50, 1.44), (0.10, 1.47), (1.08, .95)], .79, .60, (-1.62, 0.18, 1.45))
        wheels(g, (1.25, -1.22), W, .31); lamps(g, L, W, .68, .92)
        for sg in (-1, 1): g.box(.65, sg * .95, 1.0, .16, .16, .12, PAINT)
    elif k == 'suv':
        L, W = 4.6, 1.90
        g.prism([(-2.12, .28), (-2.29, .48), (-2.27, 1.06), (-2.08, 1.16), (0.95, 1.12), (1.98, .98), (2.25, .80), (2.3, .48), (2.12, .28)], .94, .87, PAINT)
        cabin(g, [(-2.16, 1.12), (-1.80, 1.62), (0.22, 1.66), (1.12, 1.10)], .86, .68, (-1.98, 0.30, 1.64))
        wheels(g, (1.42, -1.38), W, .37); lamps(g, L, W, .82, 1.02)
        for sg in (-1, 1): g.box(-.8, sg * .60, 1.73, 1.9, .05, .05, DARK); g.box(.78, sg * 1.02, 1.15, .16, .16, .14, PAINT)
    elif k in ('van', 'minibus'):
        L, W = 5.2, 1.96
        g.prism([(-2.5, .26), (-2.6, .45), (-2.56, 2.05), (-2.42, 2.18), (1.15, 2.18), (1.40, 2.08), (2.02, 1.18), (2.52, 1.00), (2.6, .50), (2.45, .26)], .97, .88, PAINT, .06)
        g.prism([(1.36, 2.02), (1.46, 2.06), (2.06, 1.22), (1.95, 1.20)], .84, .76, GLASS, 0)
        for sg in (-1, 1):
            g.box(1.15, sg * .915, 1.55, .72, .06, .55, GLASS); g.box(1.75, sg * 1.02, 1.35, .16, .2, .25, DARK)
            if k == 'minibus': g.box(-.95, sg * .915, 1.60, 2.9, .06, .56, BGLASS)
        g.box(-2.57, 0, 1.6, .06, 1.35, .55, GLASS)
        wheels(g, (1.62, -1.55), W, .34); lamps(g, L, W, .86, 1.0, .18, .34)
    elif k == 'bus':
        L, W = 12.0, 2.5
        g.prism([(-5.9, .30), (-6.0, .5), (-5.97, 2.85), (-5.85, 3.0), (5.80, 3.0), (5.95, 2.8), (6.0, 1.2), (5.95, .30)], 1.25, 1.22, PAINT, .06)
        g.box(0, 0, 3.02, 11.4, 2.2, .06, WHITE)
        for x, l in ((3.3, 1.7), (-2.6, 2.3)): g.box(x, 0, 3.15, l, 1.5, .24, GREY)
        for sg in (-1, 1):
            g.box(-.15, sg * 1.225, 2.05, 11.2, .06, .95, BGLASS)
            for q in range(7): g.box(-4.6 + q * 1.5, sg * 1.235, 2.05, .10, .06, .97, DARK)
            g.box(5.98, sg * .9, .75, .08, .42, .24, HEAD); g.box(-5.98, sg * 1.0, .95, .08, .26, .42, TAIL)
        for x in (4.6, .2): g.box(x, 1.24, 1.55, 1.2, .05, 2.0, BGLASS)
        g.box(5.97, 0, 1.95, .10, 2.25, 1.35, BGLASS); g.box(5.99, 0, 2.78, .06, 1.5, .22, SIGN); g.box(-5.98, 0, 2.1, .06, 1.9, .8, GLASS)
        wheels(g, (3.55, -3.0), W, .48)
    elif k == 'truck':
        L, W = 5.7, 2.0
        g.box(-.2, 0, .55, 5.0, .9, .22, DARK)
        g.prism([(1.05, .45), (1.05, 1.95), (1.25, 2.06), (2.05, 2.0), (2.55, 1.28), (2.82, 1.05), (2.85, .45)], .95, .86, PAINT, .06)
        g.prism([(2.02, 1.92), (2.12, 1.94), (2.62, 1.28), (2.52, 1.25)], .82, .76, GLASS, 0)
        for sg in (-1, 1): g.box(1.75, sg * .90, 1.55, .72, .08, .52, GLASS); g.box(2.35, sg * 1.06, 1.5, .14, .2, .3, DARK)
        g.prism([(-2.85, .78), (-2.85, 2.55), (.92, 2.55), (.92, .78)], 1.02, 1.02, WHITE, .03)
        g.box(-1, 0, .74, 3.8, 2.06, .08, GREY)
        wheels(g, (1.95, -1.75), W, .38); lamps(g, L, W, .75, .7, .18, .14)
    else:   # scooter + sürücü
        K = cloth((0.16, 0.17, 0.20)); g.limb((-.62, -.06, .27), (-.62, .06, .27), .27, .27, DARK, 14); g.limb((.66, -.05, .27), (.66, .05, .27), .27, .27, DARK, 14)
        g.prism([(-.92, .55), (-.85, .82), (-.05, .78), (.05, .42), (.42, .40), (.58, .98), (.72, .95), (.55, .28), (-.4, .28)], .19, .15, PAINT, .03)
        g.box(-.45, 0, .85, .75, .28, .10, DARK); g.limb((.5, -.33, 1.05), (.5, .33, 1.05), .03, .03, DARK)
        g.box(.70, 0, .88, .10, .20, .14, HEAD); g.box(-.93, 0, .68, .06, .22, .10, TAIL); g.box(-.92, 0, 1.05, .40, .42, .36, DARK)
        for sg in (-1, 1): g.limb((-.35, sg * .13, .92), (.12, sg * .20, .82), .10, .08, K); g.limb((.12, sg * .20, .82), (.10, sg * .16, .42), .08, .06, K); g.limb((-.22, sg * .22, 1.36), (.42, sg * .28, 1.08), .07, .05, K)
        g.limb((-.38, 0, .88), (-.22, 0, 1.46), .20, .21, K, 10); g.ball((-.15, 0, 1.64), .15, WHITE)
        return g.done(KCAR * 1.2)
    return g.done(KCAR)


# ---------- insanlar (metre) ----------
SK = [(0.80, 0.62, 0.50), (0.70, 0.52, 0.40), (0.48, 0.34, 0.26)]
HR = [(0.13, 0.10, 0.08), (0.30, 0.20, 0.13), (0.55, 0.42, 0.26), (0.60, 0.59, 0.57)]
# üst, alt, saç, ten, boy, en, ekler
PED = [((.17, .18, .21), (.24, .29, .37), 0, 0, 1.78, 1.05, ''), ((.62, .55, .43), (.20, .20, .22), 1, 0, 1.66, .95, 'long bag coat'),
       ((.76, .75, .72), (.19, .22, .29), 0, 1, 1.80, 1.0, ''), ((.45, .23, .21), (.16, .16, .18), 0, 0, 1.63, .92, 'long bag'),
       ((.42, .43, .45), (.23, .27, .34), 1, 0, 1.70, .95, 'pack'), ((.38, .30, .23), (.37, .36, .34), 3, 0, 1.70, 1.15, ''),
       ((.33, .38, .45), (.30, .34, .40), 0, 0, 1.62, 1.08, 'scarf coat'), ((.52, .60, .68), (.55, .50, .41), 1, 0, 1.82, 1.0, ''),
       ((.31, .33, .24), (.18, .18, .19), 0, 2, 1.76, 1.05, 'pack'), ((.72, .68, .62), (.31, .37, .46), 2, 0, 1.68, .92, 'long pack'),
       ((.12, .12, .14), (.12, .12, .14), 0, 1, 1.79, 1.05, 'case'), ((.28, .35, .42), (.22, .23, .27), 1, 0, 1.70, .98, 'long child'),
       ((.22, .24, .28), (.27, .31, .38), 0, 0, 1.78, 1.05, 'pair'), ((.48, .42, .33), (.24, .27, .32), 3, 0, 1.72, 1.0, 'dog'),
       ((.60, .44, .42), (.22, .25, .32), 1, 0, 1.67, .95, 'long pram'), ((.24, .36, .36), (.18, .18, .20), 0, 1, 1.75, 1.0, 'bike')]
UMB = [(.10, .10, .12), (.16, .20, .30), (.10, .10, .12), (.42, .16, .16), (.10, .10, .12), (.30, .31, .32), (.24, .32, .30), (.10, .10, .12)]


def person(g, ox, oy, ph, top, bot, hair, skin, H, wd, ex, wx, i):
    """ph: 4 adım karesi (sağ önde, geçiş, sol önde, geçiş)."""
    k = H / 1.75; T, B, S = cloth(top), cloth(bot), cloth(SK[skin]); D = cloth((.12, .11, .10))
    P = lambda x, y, z: (ox + x * k, oy + y * k, z * k)
    if wx == 's': wd *= 1.18
    s = (1, 0, -1, 0)[ph]; lift = (0, 1, 0, -1)[ph]
    for sd in (-1, 1):
        a = 0.46 * s * sd; up = lift * sd > 0
        kx, kz = math.sin(a) * .42 + (.16 if up else 0), .90 - math.cos(a) * .42
        fx, fz = (kx - .18, .20) if up else (math.sin(a) * .84 - (.05 if a < 0 else 0), .07 + (.08 if a < 0 else 0))
        g.limb(P(0, sd * .10, .92), P(kx, sd * .10, kz), .10 * wd, .075, B); g.limb(P(kx, sd * .10, kz), P(fx, sd * .10, fz), .075, .05, B)
        g.box(*P(fx + .06, sd * .10, max(.05, fz - .02)), .26, .10, .09, D)
        b = -.5 * s * sd * (.2 if ('pram' in ex or 'U' in ex) else 1); hx = .42 if 'pram' in ex else math.sin(b) * .5
        g.limb(P(0, sd * .22 * wd, 1.42), P(hx * .5, sd * .26 * wd, 1.16), .065, .055, T); g.limb(P(hx * .5, sd * .26 * wd, 1.16), P(hx, sd * .25 * wd, .92 + abs(hx) * .15), .055, .045, T if wx else S)
    if 'coat' in ex or wx == 's': g.limb(P(0, 0, .55), P(0, 0, 1.0), .21 * wd, .17 * wd, T, 10)
    g.limb(P(0, 0, .88), P(.01, 0, 1.30), .155 * wd, .19 * wd, T, 10); g.limb(P(.01, 0, 1.30), P(.01, 0, 1.50), .19 * wd, .09, T, 10)
    g.limb(P(.02, 0, 1.46), P(.03, 0, 1.58), .055, .055, S)
    g.ball(P(.04, 0, 1.65), .112 * k, S, (1, .88, 1.15))
    hm = T if 'scarf' in ex or wx == 'r' else cloth(((.36, .14, .13), (.20, .24, .32), (.55, .53, .49), (.14, .14, .15))[i % 4]) if wx == 's' else cloth(HR[hair])
    g.ball(P(-.02, 0, 1.69), .125 * k, hm, (1, .95, 1.0))
    if 'long' in ex and wx != 's': g.ball(P(-.07, 0, 1.55), .10 * k, hm, (.7, 1.05, 1.5))
    if 'pack' in ex: g.box(*P(-.24, 0, 1.24), .20, .30, .42, cloth(((.20, .22, .26), (.34, .20, .17))[i % 2]))
    if 'bag' in ex: g.box(*P(.02, .32, .92), .30, .10, .24, cloth((.30, .20, .14)))
    if 'case' in ex: g.box(*P(.0, .30, .62), .42, .10, .30, D)
    if 'U' in ex:
        U = cloth(UMB[i % 8]); g.limb(P(.12, .12, 1.2), P(.05, .05, 2.05), .015, .015, D); g.limb(P(.05, .05, 1.90), P(.05, .05, 2.12), .58, .04, U, 10)


def ped(i, ph, wx):
    g = Mesh(); top, bot, hair, skin, H, wd, ex = PED[i]
    if wx == 's': top = tuple(c * .8 for c in top)
    if wx == 'r' and i not in (4, 8, 13, 14, 15): ex += ' U'
    a = lambda x, y, e, p=ph, h=H, t=top, b=bot, hr=hair, j=i: person(g, x, y, p, t, b, hr, skin, h, wd, e, wx, j)
    if 'child' in ex: a(0, -.22, ex); a(.05, .32, 'long', (ph + 1) % 4, 1.15, (.55, .36, .30), (.30, .33, .40), 2)
    elif 'pair' in ex: a(0, -.27, ex); a(-.04, .29, 'long bag', (ph + 2) % 4, 1.65, (.58, .50, .44), (.18, .18, .20), 1, 1)
    elif 'dog' in ex:
        a(0, 0, ex); F = cloth((.42, .30, .19)); g.limb((.80, .35, .38), (1.32, .35, .40), .12, .13, F); g.ball((1.48, .35, .54), .12, F, (1.3, .9, 1)); g.limb((.82, .35, .42), (.66, .35, .60), .03, .02, F)
        for q, x in enumerate((.86, .94, 1.24, 1.32)): g.limb((x, .30 + .1 * (q % 2), .32), (x + (.10, -.10)[(q + ph // 2) % 2], .30 + .1 * (q % 2), .02), .035, .03, F)
        g.limb((.15, .25, .95), (1.38, .35, .55), .012, .012, DARK)
    elif 'pram' in ex:
        a(-.35, 0, ex); K = cloth((.20, .23, .30)); g.prism([(.35, .50), (.28, .85), (.95, .72), (.90, .48)], .22, .24, K, .02); g.ball((.45, 0, .82), .26, K, (1, .95, 1))
        g.limb((-.0, -.2, .95), (.35, -.2, .6), .02, .02, DARK); g.limb((-.0, .2, .95), (.35, .2, .6), .02, .02, DARK)
        for x in (.30, .92):
            for y in (-.24, .24): g.limb((x, y - .02, .11), (x, y + .02, .11), .11, .11, DARK, 10)
    elif 'bike' in ex:
        T, B, S = cloth(top), cloth(bot), cloth(SK[skin]); R = cloth((.40, .42, .44))
        for x in (-.52, .54): g.limb((x, -.02, .34), (x, .02, .34), .34, .34, DARK, 16); g.limb((x, -.025, .34), (x, .025, .34), .28, .28, GREY, 16)
        for p, q in (((-.52, 0, .34), (-.05, 0, .30)), ((-.05, 0, .30), (-.18, 0, .88)), ((-.18, 0, .80), (.40, 0, .82)), ((-.05, 0, .30), (.40, 0, .78)), ((.40, 0, .95), (.54, 0, .34)), ((.42, -.26, 1.0), (.42, .26, 1.0))): g.limb(p, q, .025, .025, R)
        for sd in (-1, 1):
            t = ph * math.pi / 2 + (0 if sd > 0 else math.pi); f = (-.05 + .17 * math.cos(t), sd * .1, .32 + .17 * math.sin(t)); n = (.20 + .05 * math.cos(t), sd * .1, .72 + .07 * math.sin(t))
            g.limb((-.18, sd * .09, .95), n, .10, .07, B); g.limb(n, f, .07, .045, B); g.limb((.10, sd * .2, 1.38), (.40, sd * .24, 1.03), .06, .045, T)
        g.limb((-.18, 0, .92), (.08, 0, 1.45), .17, .18, T, 10); g.ball((.16, 0, 1.62), .115, S); g.ball((.12, 0, 1.67), .13, cloth((.62, .62, .60)) if i % 2 else D)
    else: a(0, 0, ex)
    return g.done(KPED)


# ---------- sahne: ızgara, kamera, ışık (render.py MC_STYLE=med değerleri) ----------
cam = bpy.data.objects.new('cam', bpy.data.cameras.new('cam')); sc.collection.objects.link(cam); sc.camera = cam
cam.data.type = 'ORTHO'; cam.data.sensor_fit = 'HORIZONTAL'; cam.data.clip_end = 30000; cam.rotation_euler = (math.radians(60), 0, math.radians(45)); cam.location = (0.612 * 5000, -0.612 * 5000, 0.5 * 5000)
sun = bpy.data.objects.new('sun', bpy.data.lights.new('sun', 'SUN')); sc.collection.objects.link(sun)
world = bpy.data.worlds.new('w'); world.use_nodes = True; sc.world = world
bg = world.node_tree.nodes['Background']; sky = world.node_tree.nodes.new('ShaderNodeTexSky'); sky.sky_type = 'MULTIPLE_SCATTERING'; sky.sun_disc = False; sky.aerosol_density = 1.6
gm = bpy.data.meshes.new('g'); R_ = 4000; gm.from_pydata([(-R_, -R_, 0), (R_, -R_, 0), (R_, R_, 0), (-R_, R_, 0)], [], [(0, 1, 2, 3)]); gm.materials.append(mat('asfalt', (0.31, 0.31, 0.32), 0.9))
gr = bpy.data.objects.new('g', gm); sc.collection.objects.link(gr); gr.is_shadow_catcher = True
# yükselti, azimut, güneş rengi, enerji, gök gücü, pozlama (render.py PHS + MPH; doğuş/batış güneşi sonradan orada artırıldı, sokak gölgede olduğundan etkisiz)
PHS = {'sunrise': (8, 190, (1.0, 0.62, 0.38), 7.0, 0.22, 0.75), 'morning': (38, 215, (1.0, 0.90, 0.75), 6.2, 0.13, 0.1), 'noon': (37, 205, (1.0, 0.92, 0.80), 7.0, 0.10, 0.0),
       'afternoon': (38, 305, (1.0, 0.86, 0.64), 6.4, 0.13, 0.1), 'sunset': (6, 350, (1.0, 0.50, 0.24), 8.0, 0.24, 0.75), 'night': (78, 215, (1.0, 0.54, 0.21), 1.4, 1.0, 0.8)}   # gece: güneş yerine tepeden sokak lambası


def light(tag):
    """tag: 'noon', 'noons' (bina gölgesi), 'ov', 'night'."""
    night, ov = tag == 'night', tag == 'ov'
    shade = not night and not ov and tag[:-1] in PHS
    ph = tag[:-1] if shade else 'noon' if ov else tag
    el, az, col, E, ws, ex = PHS[ph]
    for l in list(bg.inputs['Color'].links): world.node_tree.links.remove(l)
    if night: bg.inputs['Color'].default_value = (0.05, 0.085, 0.20, 1)
    elif ov: bg.inputs['Color'].default_value = (0.55, 0.585, 0.645, 1); ws = 1.5; E *= 0.09
    else: sky.sun_elevation = math.radians(el); world.node_tree.links.new(sky.outputs['Color'], bg.inputs['Color'])
    if shade: E, ws = 0, ws * 0.75   # doğrudan güneş yok, göğün bir kısmını da binalar kapatır
    bg.inputs['Strength'].default_value = ws
    en, a = math.radians(max(el, 24)), math.radians(az)   # çok alçak güneşte gölge kutudan taşar
    hd = Vector((1, 1, 0)).normalized() * math.cos(a) + Vector((-1, 1, 0)).normalized() * math.sin(a)
    sun.rotation_euler = (-Vector((hd.x * math.cos(en), hd.y * math.cos(en), math.sin(en)))).to_track_quat('-Z', 'Y').to_euler()
    sun.data.energy = E; sun.data.color = col; sun.data.angle = math.radians(22 if ov else 30 if night else 1.2)
    sc.view_settings.look = 'AgX - Medium High Contrast' if night or ov else 'AgX - High Contrast'
    sc.view_settings.exposure = 0.55 if ov else ex
    for n, v in GLOW.items(): bpy.data.materials[n].node_tree.nodes['Principled BSDF'].inputs['Emission Strength'].default_value = v[0 if night else 1 if ov else 2]


def grid(cells, box, path):
    """cells: [(örgü, renk, yön açısı)] satır satır; her hücre zeminde kutu merkezine oturur."""
    cols = 16 if box == CELL['car'] else 32; rows = -(-len(cells) // cols); W, H = cols * box, rows * box
    obs = []
    for n, (me, col, th) in enumerate(cells):
        u = ((n % cols + 0.5) * box - W / 2) / PPU; v = (H / 2 - (n // cols + 0.5) * box) / PPU
        s, d = u * math.sqrt(2), v * 2 * math.sqrt(2)      # X+Y, Y-X
        o = bpy.data.objects.new('i', me); o.location = ((s - d) / 2, (s + d) / 2, 0); o.rotation_euler = (0, 0, -th); o.color = (*lin(col), 1); sc.collection.objects.link(o); obs.append(o)
    sc.render.resolution_x, sc.render.resolution_y = W * SS, H * SS; cam.data.ortho_scale = W / PPU; sc.render.filepath = path
    bpy.ops.render.render(write_still=True)
    for o in obs: bpy.data.objects.remove(o)


cars = []
if 'car' in WHAT:
    ms = {k: car(k) for k in KINDS}
    cars = [(ms[k], c, i * math.pi / 8) for k in KINDS for c in KINDS[k] for i in range(16)]
peds = {}
json.dump({'kinds': {k: len(v) for k, v in KINDS.items()}, 'ped': len(PED), 'cell': CELL, 'ss': SS, 'kcar': KCAR}, open(RAW + '/meta.json', 'w'))
for tag in TAGS:
    wx = tag[0] if tag in ('rov', 'rnight', 'sov', 'snight') else ''
    light(tag[1:] if wx else tag)
    if cars and not wx: grid(cars, CELL['car'], f'{RAW}/car_{tag}.png')
    if 'ped' in WHAT:
        if wx not in peds: peds[wx] = [[ped(i, f, wx) for f in range(4)] for i in range(len(PED))]
        grid([(peds[wx][i][f], (1, 1, 1), y * math.pi / 4) for i in range(len(PED)) for y in range(8) for f in range(4)], CELL['ped'], f'{RAW}/ped_{tag}.png')
print('SPRITES_DONE')

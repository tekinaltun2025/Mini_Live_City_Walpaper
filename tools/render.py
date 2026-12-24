"""Blender (Cycles) ile scene.json -> city.png / occ.png / preview.png.
Çalıştır: blender -b -P tools/render.py -- [preview|full] [örnek sayısı]
Ortografik kamera, gen.js'teki 2:1 izdüşümle birebir örtüşür (azimut 45, yükseklik 30)."""
import bpy, bmesh, hashlib, json, math, os, random, subprocess, sys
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

REAL = os.environ.get('MC_REAL', '1') == '1'
STYLE = os.environ.get('MC_STYLE', 'med')   # med (varsayılan: gerçekçi Akdeniz kenti) | vivid | real
MED = STYLE == 'med'
if MED and SEASON == 'winter': _TG = (1.16, 1.0, 0.98)   # kışın çim soluk saman rengi
DENSE = MED and os.environ.get('MC_DENSE', '1') == '1'   # alçak bloklar ve villalar bitişik nizam mahalleye dönüşür
VIVID = STYLE == 'vivid'   # canlı/parlak mod: desat ve karartma yok, aynamsı cam
def lin(c): return tuple(v ** 2.2 for v in c)   # sRGB -> doğrusal (paletleri göze göre yazmak için)
def desat(rgb, k=0.20):
    l = 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]
    return tuple(max(0.0, c + (l - c) * k) for c in rgb)
def tinted(nt, col):   # renk x (1 + yüzün 'mct' farkı): bina başına ton; niteliği olmayan mesh 0 okur, değişmez
    at = nt.nodes.new('ShaderNodeAttribute'); at.attribute_name = 'mct'
    ad = nt.nodes.new('ShaderNodeVectorMath'); ad.operation = 'ADD'; ad.inputs[1].default_value = (1, 1, 1)
    mu = nt.nodes.new('ShaderNodeVectorMath'); mu.operation = 'MULTIPLY'
    nt.links.new(at.outputs['Vector'], ad.inputs[0]); nt.links.new(ad.outputs['Vector'], mu.inputs[0]); nt.links.new(col, mu.inputs[1])
    return mu.outputs['Vector']
TINT = [(0.0, 0.0, 0.0)]
WB = (0.5, 0.5, 0.5)   # boyanabilir malzemelerin nötr tabanı
def paintas(c=None, base=WB): TINT[0] = (0.0, 0.0, 0.0) if c is None else tuple(a / b - 1 for a, b in zip(lin(c), base))
def surf(rgb, rough=0.9, var=0.1, scale=0.4, bump=0.25, metal=0.0, macro=0.14):
    if REAL and not VIVID and not MED and metal < 0.2: rgb = desat(rgb)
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
    rc = ramp.outputs['Color']
    if REAL and metal < 0.2:   # büyük ölçekli leke/aşınma + nesne başına ton farkı
        n2 = nt.nodes.new('ShaderNodeTexNoise'); n2.inputs['Scale'].default_value = 0.035; n2.inputs['Detail'].default_value = 4
        L(tc.outputs['Object'], n2.inputs['Vector'])
        r2 = nt.nodes.new('ShaderNodeMapRange'); r2.inputs['To Min'].default_value = 1 - macro; r2.inputs['To Max'].default_value = 1 + macro * 0.8
        r2.inputs['From Min'].default_value = 0.3; r2.inputs['From Max'].default_value = 0.7; L(n2.outputs['Fac'], r2.inputs['Value'])
        oi = nt.nodes.new('ShaderNodeObjectInfo'); r3 = nt.nodes.new('ShaderNodeMapRange'); r3.inputs['To Min'].default_value = 0.88; r3.inputs['To Max'].default_value = 1.10
        L(oi.outputs['Random'], r3.inputs['Value'])
        m1 = nt.nodes.new('ShaderNodeMixRGB'); m1.blend_type = 'MULTIPLY'; m1.inputs['Fac'].default_value = 1.0
        L(rc, m1.inputs['Color1']); L(r2.outputs['Result'], m1.inputs['Color2'])
        m2_ = nt.nodes.new('ShaderNodeMixRGB'); m2_.blend_type = 'MULTIPLY'; m2_.inputs['Fac'].default_value = 1.0
        L(m1.outputs['Color'], m2_.inputs['Color1']); L(r3.outputs['Result'], m2_.inputs['Color2'])
        rc = m2_.outputs['Color']
        if MED: rc = tinted(nt, rc)
    if SNOW and metal < 0.2:   # yukarı bakan yüzeyler kar kaplı (koyu zemin/yol: yarı kaplı)
        cover = 0.55 if max(rgb) < 0.15 else 1.0
        gn = nt.nodes.new('ShaderNodeNewGeometry'); dt = nt.nodes.new('ShaderNodeVectorMath'); dt.operation = 'DOT_PRODUCT'
        dt.inputs[1].default_value = (0, 0, 1); L(gn.outputs['Normal'], dt.inputs[0])
        sr = nt.nodes.new('ShaderNodeValToRGB'); sr.color_ramp.elements[0].position = 0.5; sr.color_ramp.elements[1].position = 0.8
        sr.color_ramp.elements[1].color = (cover, cover, cover, 1); L(dt.outputs['Value'], sr.inputs['Fac'])
        mx = nt.nodes.new('ShaderNodeMixRGB'); mx.inputs['Color2'].default_value = (0.88, 0.91, 0.95, 1)
        L(sr.outputs['Color'], mx.inputs['Fac']); L(rc, mx.inputs['Color1']); L(mx.outputs['Color'], b.inputs['Base Color'])
        b.inputs['Roughness'].default_value = min(1.0, rough + 0.1)
    else:
        L(rc, b.inputs['Base Color'])
    L(bp.outputs['Normal'], b.inputs['Normal']); L(b.outputs['BSDF'], out.inputs['Surface'])
    _mc[key] = m
    return m

def water(rgb=(0.04, 0.45, 0.55)):
    if REAL and not SNOW and not VIVID: rgb = (0.042, 0.062, 0.046) if MED else (0.02, 0.075, 0.085)
    if SNOW: rgb = (0.45, 0.58, 0.66)
    key = ('w', rgb)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('w%d' % len(_mc))
    wb = bsdf(nt, rgb, 0.12 if MED else 0.04); nt.links.new(wb.outputs['BSDF'], out.inputs['Surface'])
    if MED and not SNOW:   # derinlik lekesi + dalgacık
        N, L = nt.nodes.new, nt.links.new; tc = N('ShaderNodeTexCoord'); n = N('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = 0.05; n.inputs['Detail'].default_value = 6; L(tc.outputs['Object'], n.inputs['Vector'])
        cr = N('ShaderNodeValToRGB'); cr.color_ramp.elements[0].position = 0.35; cr.color_ramp.elements[1].position = 0.7; cr.color_ramp.elements[0].color = (*(c * 0.6 for c in rgb), 1); cr.color_ramp.elements[1].color = (*(c * 1.6 for c in rgb), 1); L(n.outputs[0], cr.inputs[0]); L(cr.outputs[0], wb.inputs['Base Color'])
        n2 = N('ShaderNodeTexNoise'); n2.inputs['Scale'].default_value = 0.7; n2.inputs['Detail'].default_value = 3; L(tc.outputs['Object'], n2.inputs['Vector']); bp = N('ShaderNodeBump'); bp.inputs['Strength'].default_value = 0.35; bp.inputs['Distance'].default_value = 0.25; L(n2.outputs[0], bp.inputs['Height']); L(bp.outputs[0], wb.inputs['Normal'])
    _mc[key] = m
    return m

def facade_med(wall, pitch, fh, ms, glass, st):
    """st: 'grid' tek tek pencere | 'rib' düşey ayak + koyu parapet | 'band' şerit pencere | 'cw' giydirme cam.
    Zemin kat vitrin, kulelerde lobi ve ara tesisat katları, her camın eğimi/tonu ayrı, denizlik, kayıt, kir."""
    key = ('fm', tuple(wall), pitch, fh, ms, tuple(glass), st)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('f%d' % len(_mc)); L = nt.links.new; N = nt.nodes.new
    m['pitch'], m['fh'], m['st'] = pitch, fh, st
    apt = st == 'apt'; st = 'grid' if apt else st   # apartman: panjur, perde, tente, klima, balkon kapısı hücre hücre değişir
    def M(op, a, b=0.0, c=0.0):
        n = N('ShaderNodeMath'); n.operation = op
        for i, v in enumerate((a, b, c)):
            if hasattr(v, 'node'): L(v, n.inputs[i])
            else: n.inputs[i].default_value = v
        return n.outputs[0]
    def mix(f, a, b, bt='MIX'):
        n = N('ShaderNodeMixRGB'); n.blend_type = bt
        for i, v in enumerate((f, a, b)):
            if hasattr(v, 'node'): L(v, n.inputs[i])
            else: n.inputs[i].default_value = v if i == 0 else (*v, 1)
        return n.outputs[0]
    AND = lambda *q: q[0] if len(q) == 1 else M('MULTIPLY', q[0], AND(*q[1:]))
    btw = lambda x, a, b: M('MULTIPLY', M('GREATER_THAN', x, a), M('LESS_THAN', x, b))
    sel = lambda c, a, b: M('ADD', M('MULTIPLY', c, a), M('MULTIPLY', M('SUBTRACT', 1.0, c), b))
    tall = st != 'grid'
    tc = N('ShaderNodeTexCoord'); su = N('ShaderNodeSeparateXYZ'); L(tc.outputs['UV'], su.inputs[0])
    u, v = M('DIVIDE', su.outputs[0], pitch), M('DIVIDE', su.outputs[1], fh)
    fu, fv, fl = M('ABSOLUTE', M('SUBTRACT', M('FRACT', u), 0.5)), M('FRACT', v), M('FLOOR', v)
    wh = (1 - ms / pitch) / 2; v0, v1 = {'grid': (0.20, 0.78), 'rib': (0.30, 0.97), 'band': (0.36, 0.90), 'cw': (0.27, 0.97)}[st]
    ww = wh if st != 'band' else 0.47
    if st == 'grid':   # sütun sütun farklı pencere eni
        cw = N('ShaderNodeTexWhiteNoise'); cw.noise_dimensions = '1D'; L(M('FLOOR', u), cw.inputs['W']); ww = M('MULTIPLY', M('MULTIPLY_ADD', cw.outputs['Value'], 0.62, 0.56), wh)
    if apt:   # bazı sütunlar sağır, bazıları balkon kapısı (yere kadar)
        c2 = N('ShaderNodeTexWhiteNoise'); c2.noise_dimensions = '1D'; L(M('ADD', M('FLOOR', u), 37.5), c2.inputs['W']); c2 = c2.outputs['Value']
        ww = M('MULTIPLY', ww, M('GREATER_THAN', c2, 0.09)); v0 = M('SUBTRACT', v0, M('MULTIPLY', M('GREATER_THAN', c2, 0.60), 0.15))
    low = M('LESS_THAN', fl, 1.5 if tall else 0.5)   # vitrin / lobi
    ww = sel(low, 0.45, ww); va = sel(low, 0.06, v0); vb = sel(low, 0.98 if tall else 0.74, v1)
    win = AND(M('LESS_THAN', fu, ww), M('GREATER_THAN', fv, va), M('LESS_THAN', fv, vb))
    cb = N('ShaderNodeCombineXYZ'); L(M('FLOOR', u), cb.inputs[0]); L(fl, cb.inputs[1])
    wn = N('ShaderNodeTexWhiteNoise'); wn.noise_dimensions = '3D'; L(cb.outputs[0], wn.inputs['Vector'])
    rn = wn.outputs['Value']; sc_ = N('ShaderNodeSeparateColor'); L(wn.outputs['Color'], sc_.inputs[0]); rn2 = sc_.outputs[1]
    # duvar: leke + yağmur izi + zemine yakın kir
    n1 = N('ShaderNodeTexNoise'); n1.inputs['Scale'].default_value = 0.09; n1.inputs['Detail'].default_value = 6; L(tc.outputs['Object'], n1.inputs['Vector'])
    mp = N('ShaderNodeMapping'); mp.inputs['Scale'].default_value = (0.9, 0.9, 0.05); L(tc.outputs['Object'], mp.inputs['Vector'])
    n2 = N('ShaderNodeTexNoise'); n2.inputs['Scale'].default_value = 1.0; n2.inputs['Detail'].default_value = 4; L(mp.outputs[0], n2.inputs['Vector'])
    so_ = N('ShaderNodeSeparateXYZ'); L(tc.outputs['Object'], so_.inputs[0])
    dirt = M('MULTIPLY', M('MULTIPLY_ADD', n1.outputs[0], 0.7, 0.66), M('MULTIPLY_ADD', n2.outputs[0], 0.7, 0.65))
    dirt = M('MULTIPLY', dirt, M('MINIMUM', M('MULTIPLY_ADD', so_.outputs[2], 0.03, 0.80), 1.0))
    if st != 'cw': dirt = M('MULTIPLY', dirt, M('SUBTRACT', 1.0, M('MULTIPLY', M('LESS_THAN', fv, 0.05), 0.22)))   # kat silmesi gölgesi
    if tall:   # taş/panel kaplama derzi ve panel panel ton
        dirt = M('MULTIPLY', dirt, M('MULTIPLY_ADD', rn2, 0.16, 0.90))
    wc = mix(1.0, wall, dirt, 'MULTIPLY')
    if st == 'grid':
        sill = AND(M('SUBTRACT', 1.0, low), M('LESS_THAN', fu, M('ADD', ww, 0.04)), btw(fv, M('SUBTRACT', v0, 0.055), v0)); wc = mix(sill, wc, tuple(min(1, c * 1.5) for c in wall))   # denizlik
        fas = AND(low, btw(fv, 0.76, 0.94), M('GREATER_THAN', rn2, 0.35)); wc = mix(fas, wc, mix(rn, (0.16, 0.10, 0.07), (0.10, 0.13, 0.13)))   # dükkân alınlığı
    if apt:   # klima dış ünitesi + tente
        wc = mix(AND(M('SUBTRACT', 1.0, low), M('GREATER_THAN', sc_.outputs[0], 0.74), M('GREATER_THAN', fu, 0.33), btw(fv, 0.26, 0.52)), wc, (0.52, 0.52, 0.50))
        tn = AND(M('SUBTRACT', 1.0, low), M('GREATER_THAN', sc_.outputs[2], 0.88), M('LESS_THAN', fu, M('ADD', ww, 0.07)), btw(fv, 0.52, 0.84)); win = M('MULTIPLY', win, M('SUBTRACT', 1.0, tn))
        wc = mix(tn, wc, mix(M('GREATER_THAN', rn, 0.5), (0.36, 0.13, 0.07), mix(M('GREATER_THAN', rn, 0.75), (0.10, 0.18, 0.12), (0.46, 0.38, 0.24))))
    if st == 'rib': wc = mix(AND(M('LESS_THAN', fu, wh), M('LESS_THAN', fv, v0)), wc, tuple(c * 0.34 for c in wall))
    if st == 'cw': wc = mix(M('LESS_THAN', fv, v0), mix(rn2, tuple(c * 1.0 for c in glass), tuple(c * 0.5 + 0.03 for c in glass)), wall); wc = mix(M('GREATER_THAN', fu, wh), wc, wall)
    mech = M('MULTIPLY', M('COMPARE', M('FLOORED_MODULO', fl, 17.0), 15.0, 0.6), 1.0) if tall else 0.0   # tesisat katı: panjur
    if tall: wc = mix(mech, wc, mix(M('GREATER_THAN', M('FRACT', M('MULTIPLY', fv, 5.0)), 0.45), (0.045, 0.047, 0.05), (0.14, 0.14, 0.14))); win = M('MULTIPLY', win, M('SUBTRACT', 1.0, mech))
    fr = bsdf(nt, wall, 0.45 if st == 'cw' else 0.85); L(tinted(nt, wc), fr.inputs['Base Color'])
    gc = mix(rn, tuple(c * 0.55 for c in glass), tuple(min(1, c * 1.45) for c in glass))
    kay = M('LESS_THAN', M('ABSOLUTE', M('SUBTRACT', M('FRACT', u), 0.5)), 0.035) if st == 'grid' else M('LESS_THAN', M('ABSOLUTE', M('SUBTRACT', fv, 0.62)), 0.018)
    gl = bsdf(nt, glass, 0.06); L(mix(kay, gc, (0.30, 0.29, 0.27) if st == 'grid' else tuple(c * 1.6 + 0.02 for c in glass)), gl.inputs['Base Color']); gl.inputs['Specular IOR Level'].default_value = 0.5 if st == 'grid' else 1.0
    if tall: gl.inputs['Metallic'].default_value = 0.35
    ge = N('ShaderNodeNewGeometry'); vs = N('ShaderNodeVectorMath'); vs.operation = 'SUBTRACT'; vs.inputs[1].default_value = (0.5,) * 3; L(wn.outputs['Color'], vs.inputs[0])
    vm = N('ShaderNodeVectorMath'); vm.operation = 'SCALE'; vm.inputs['Scale'].default_value = 0.07; L(vs.outputs[0], vm.inputs[0])
    va_ = N('ShaderNodeVectorMath'); va_.operation = 'ADD'; L(ge.outputs['Normal'], va_.inputs[0]); L(vm.outputs[0], va_.inputs[1])
    vn = N('ShaderNodeVectorMath'); vn.operation = 'NORMALIZE'; L(va_.outputs[0], vn.inputs[0]); L(vn.outputs[0], gl.inputs['Normal'])   # her cam biraz ayrı yansıtır
    cu = bsdf(nt, WB, 0.8); L(mix(M('GREATER_THAN', sc_.outputs[0], 0.62), mix(rn2, (0.60, 0.57, 0.50), (0.38, 0.33, 0.25)), mix(M('GREATER_THAN', c2, 0.5), (0.17, 0.10, 0.06), (0.12, 0.17, 0.12))) if apt else mix(rn2, (0.42, 0.38, 0.31), (0.16, 0.12, 0.08)) if st == 'grid' else mix(rn2, tuple(c * 1.2 + 0.05 for c in glass), (0.30, 0.29, 0.26)), cu.inputs['Base Color'])   # perde / panjur
    ms1 = N('ShaderNodeMixShader'); L(AND(M('SUBTRACT', 1.0, low), M('GREATER_THAN', rn, 0.46 if apt else 0.66 if st == 'grid' else 0.80), M('GREATER_THAN', fv, M('MULTIPLY_ADD', rn2, 0.5, M('SUBTRACT', v0, 0.1)))), ms1.inputs[0]); L(gl.outputs[0], ms1.inputs[1]); L(cu.outputs[0], ms1.inputs[2])
    sh = ms1.outputs[0]
    if NIGHT and fh > 2:
        em = N('ShaderNodeEmission'); L(M('MULTIPLY_ADD', M('MULTIPLY', rn, rn), sel(low, 0.30, 0.55), 0.10), em.inputs['Strength']); L(mix(sc_.outputs[2], (1, 0.50, 0.20), mix(low, (1, 0.80, 0.52), (1, 0.62, 0.30))), em.inputs['Color'])
        m2 = N('ShaderNodeMixShader'); L(M('GREATER_THAN', rn2, sel(low, 0.50, 0.80)), m2.inputs[0]); L(sh, m2.inputs[1]); L(em.outputs[0], m2.inputs[2]); sh = m2.outputs[0]
    bp = N('ShaderNodeBump'); bp.inputs['Strength'].default_value = 0.8; bp.inputs['Distance'].default_value = 0.3; L(M('SUBTRACT', 1.0, win), bp.inputs['Height'])
    L(bp.outputs[0], fr.inputs['Normal'])
    mx = N('ShaderNodeMixShader'); L(win, mx.inputs[0]); L(fr.outputs[0], mx.inputs[1]); L(sh, mx.inputs[2]); L(mx.outputs[0], out.inputs['Surface'])
    if NIGHT and st == 'cw' and max(wall) < 0.3:   # siyah cam kule: iki yüzde farklı, hafif gece ışıması (sol yüz daha açık)
        sn = N('ShaderNodeSeparateXYZ'); L(ge.outputs['Normal'], sn.inputs[0]); gw = N('ShaderNodeEmission'); gw.inputs['Color'].default_value = (0.50, 0.66, 1.0, 1)
        L(M('MULTIPLY_ADD', M('MAXIMUM', M('MULTIPLY', sn.outputs[1], -1.0), 0.0), 0.045, 0.012), gw.inputs['Strength'])
        ad = N('ShaderNodeAddShader'); L(mx.outputs[0], ad.inputs[0]); L(gw.outputs[0], ad.inputs[1]); L(ad.outputs[0], out.inputs['Surface'])
    _mc[key] = m
    return m

def facade(wall, pitch, fh, ms, glass, st='grid'):
    if MED: return facade_med(wall, pitch, fh, ms, glass, st)
    if VIVID: glass = tuple(c * 0.45 / max(glass) for c in glass)   # cam: renk tonu kalsın, parlak ve doygun olsun
    elif REAL: wall = tuple(c * 0.78 for c in desat(wall, 0.15)); glass = tuple(c * 0.55 for c in desat(glass, 0.6))
    key = ('f', tuple(wall), pitch, fh, ms, tuple(glass))
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('f%d' % len(_mc))
    L = nt.links.new
    tc = nt.nodes.new('ShaderNodeTexCoord'); br = nt.nodes.new('ShaderNodeTexBrick')
    br.offset = 0.0
    for k, v in (('Scale', 1), ('Brick Width', pitch), ('Row Height', fh), ('Mortar Size', ms), ('Mortar Smooth', 0), ('Bias', 0)):
        br.inputs[k].default_value = v
    br.inputs['Color1'].default_value = (0, 0, 0, 1); br.inputs['Color2'].default_value = (1, 1, 1, 1)
    L(tc.outputs['UV'], br.inputs['Vector'])
    # çerçeve rengi: gürültü + alt kısımda kir
    no = nt.nodes.new('ShaderNodeTexNoise'); no.inputs['Scale'].default_value = 0.35; no.inputs['Detail'].default_value = 5
    L(tc.outputs['Object'], no.inputs['Vector'])
    fr = nt.nodes.new('ShaderNodeValToRGB')
    fr.color_ramp.elements[0].color = (*[c * 0.86 for c in wall], 1); fr.color_ramp.elements[1].color = (*[min(1, c * 1.1) for c in wall], 1)
    L(no.outputs['Fac'], fr.inputs['Fac'])
    sp = nt.nodes.new('ShaderNodeSeparateXYZ'); L(tc.outputs['Object'], sp.inputs['Vector'])
    dz = nt.nodes.new('ShaderNodeValToRGB')
    dz.color_ramp.elements[0].position = 0.0; dz.color_ramp.elements[0].color = (0.62, 0.62, 0.62, 1)
    dz.color_ramp.elements[1].position = 14.0 / 1.0 if False else 0.12; dz.color_ramp.elements[1].color = (1, 1, 1, 1)
    sc_z = nt.nodes.new('ShaderNodeMath'); sc_z.operation = 'DIVIDE'; sc_z.inputs[1].default_value = 80.0
    L(sp.outputs['Z'], sc_z.inputs[0]); L(sc_z.outputs['Value'], dz.inputs['Fac'])
    mxd = nt.nodes.new('ShaderNodeMixRGB'); mxd.blend_type = 'MULTIPLY'; mxd.inputs['Fac'].default_value = 1.0
    L(fr.outputs['Color'], mxd.inputs['Color1']); L(dz.outputs['Color'], mxd.inputs['Color2'])
    frame = bsdf(nt, wall, 0.5 if VIVID else 0.78); L(mxd.outputs['Color'], frame.inputs['Base Color'])
    # pencere: her pencere kendi rastgele değerine göre ton/yansıma alır
    bw = nt.nodes.new('ShaderNodeRGBToBW'); L(br.outputs['Color'], bw.inputs['Color'])
    gr = nt.nodes.new('ShaderNodeValToRGB')
    gr.color_ramp.elements[0].color = (*[c * 0.55 for c in glass], 1); gr.color_ramp.elements[1].color = (*[min(1, c * 1.8 + 0.012) for c in glass], 1)
    L(bw.outputs['Val'], gr.inputs['Fac'])
    gl = bsdf(nt, glass, 0.025 if VIVID else 0.03, 0.8 if VIVID else 0.0); L(gr.outputs['Color'], gl.inputs['Base Color'])
    if VIVID:   # aynamsı cam: üstte berrak vernik tabakası
        gl.inputs['Coat Weight'].default_value = 0.6; gl.inputs['Coat Roughness'].default_value = 0.01
    curt = bsdf(nt, (0.40, 0.37, 0.32), 0.85)
    cp = nt.nodes.new('ShaderNodeValToRGB'); cp.color_ramp.interpolation = 'CONSTANT'
    cp.color_ramp.elements[0].position = 0.0; cp.color_ramp.elements[1].position = 0.93
    cp.color_ramp.elements[0].color = (0, 0, 0, 1); cp.color_ramp.elements[1].color = (1, 1, 1, 1)
    L(bw.outputs['Val'], cp.inputs['Fac'])
    mc = nt.nodes.new('ShaderNodeMixShader'); L(cp.outputs['Color'], mc.inputs[0]); L(gl.outputs['BSDF'], mc.inputs[1]); L(curt.outputs['BSDF'], mc.inputs[2])
    glass_sh = mc
    if NIGHT:
        rp = nt.nodes.new('ShaderNodeValToRGB')
        rp.color_ramp.elements[0].position = 0.80; rp.color_ramp.elements[1].position = 0.81
        em = nt.nodes.new('ShaderNodeEmission'); em.inputs['Strength'].default_value = 3.5
        wc = nt.nodes.new('ShaderNodeValToRGB')   # sıcak/soğuk ışık çeşitliliği
        wc.color_ramp.elements[0].color = (1, 0.62, 0.30, 1); wc.color_ramp.elements[1].color = (1, 0.88, 0.62, 1)
        L(bw.outputs['Val'], wc.inputs['Fac']); L(wc.outputs['Color'], em.inputs['Color'])
        m2 = nt.nodes.new('ShaderNodeMixShader')
        L(bw.outputs['Val'], rp.inputs['Fac']); L(rp.outputs['Color'], m2.inputs[0])
        L(gl.outputs['BSDF'], m2.inputs[1]); L(em.outputs['Emission'], m2.inputs[2])
        glass_sh = m2
    # girinti: çerçeve yüksek, cam alçak
    bp = nt.nodes.new('ShaderNodeBump'); bp.inputs['Strength'].default_value = 0.9; bp.inputs['Distance'].default_value = 0.35
    inv = nt.nodes.new('ShaderNodeMath'); inv.operation = 'SUBTRACT'; inv.inputs[0].default_value = 1.0
    L(br.outputs['Fac'], inv.inputs[1]); L(inv.outputs['Value'], bp.inputs['Height'])
    L(bp.outputs['Normal'], frame.inputs['Normal']); L(bp.outputs['Normal'], gl.inputs['Normal'])
    mix = nt.nodes.new('ShaderNodeMixShader')
    L(br.outputs['Fac'], mix.inputs[0])
    L(glass_sh.outputs['Shader'], mix.inputs[1]); L(frame.outputs['BSDF'], mix.inputs[2])
    L(mix.outputs['Shader'], out.inputs['Surface'])
    _mc[key] = m
    return m

# ---------- mesh yardımcıları (mantık uzayı: x, y; Blender: x, -y) ----------
XF = [None]   # yerel -> dünya (x, y) dönüşümü: UV ve pencere ölçüsü yerelde kalır, yalnız köşe noktaları döner
class MB:
    def __init__(s): s.v = []; s.f = []; s.uv = []; s.c = []
    def add(s, pts, out=None, uv=None):
        P = [(p[0], -p[1], p[2]) for p in pts]
        if out is not None:
            a, b, c = (Vector(q) for q in P[:3])
            if (b - a).cross(c - a).dot(Vector((out[0], -out[1], out[2]))) < 0:
                P.reverse()
                if uv: uv = uv[::-1]
        base = len(s.v); s.v.extend(P if XF[0] is None else [(a, -b, q[2]) for q in P for a, b in (XF[0](q[0], -q[1]),)]); s.f.append(tuple(range(base, base + len(P)))); s.c.append(TINT[0])
        s.uv.append(uv or [(q[0], q[1]) for q in P])
    def build(s, name, mat):
        me = bpy.data.meshes.new(name); me.from_pydata(s.v, [], s.f); me.update()
        uvl = me.uv_layers.new(name='UV')
        for pi, poly in enumerate(me.polygons):
            for k, li in enumerate(poly.loop_indices): uvl.data[li].uv = s.uv[pi][k]
        if MED: me.attributes.new('mct', 'FLOAT_VECTOR', 'FACE').data.foreach_set('vector', [q for c in s.c for q in c])
        me.materials.append(mat)
        ob = bpy.data.objects.new(name, me); sc.collection.objects.link(ob)
        return ob

MBS = {}
def mbf(mat, hold=False):
    if mat.name not in MBS: MBS[mat.name] = (MB(), mat, hold); MBS[mat.name][0].fit = (mat['pitch'], mat['fh']) if 'pitch' in mat else None
    return MBS[mat.name][0]

def up(mb, x0, y0, x1, y1, z): mb.add([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], out=(0, 0, 1))
def disc(mb, cx, cy, r, z, n=28): mb.add([(cx + r * math.cos(2 * math.pi * i / n), cy + r * math.sin(2 * math.pi * i / n), z) for i in range(n)], out=(0, 0, 1))
FOOT, FOOTC = [], []   # bina ayak izleri (ağaç yerleşimini filtrelemek için)
FOOTP = []   # dönük/pahlı ayak izleri: (sınır kutusu, çokgen)
def footp(p): FOOTP.append(((min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)), p))
def warp(f, fn, *a):
    """fn'i eksene paralel yerel koordinatta kurar; bütün köşeler, ayak izleri ve avlu ağaçları f ile dünyaya taşınır."""
    n1, n2, n3 = len(FOOT), len(FOOTC), len(COURT); XF[0] = f; fn(*a); XF[0] = None
    for x0, y0, x1, y1 in FOOT[n1:]: footp([f(x0 - 1, y0 - 1), f(x1 + 1, y0 - 1), f(x1 + 1, y1 + 1), f(x0 - 1, y1 + 1)])
    del FOOT[n1:]; FOOTC[n2:] = [(*f(x, y), r) for x, y, r in FOOTC[n2:]]; COURT[n3:] = [(*f(x, y), *q) for x, y, *q in COURT[n3:]]
def walls(mb, x0, y0, x1, y1, z0, z1):
    if z1 - z0 > 2.5: FOOT.append((min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)))
    if MED and getattr(mb, 'fit', None):   # pencereler köşede kesilmesin: UV tam sayıda açıklığa oturur
        p, q = mb.fit; k = (int(x0 * 7 + y0 * 13) % 97) * p; V0, V1 = round(z0 / q) * q, max(1, round((z1 - z0) / q)) * q + round(z0 / q) * q
        U, T = k + max(1, round((x1 - x0) / p)) * p, k + 41 * p + max(1, round((y1 - y0) / p)) * p; j = k + 41 * p
        for yy, o in ((y1, 1), (y0, -1)): mb.add([(x0, yy, z0), (x1, yy, z0), (x1, yy, z1), (x0, yy, z1)], out=(0, o, 0), uv=[(k, V0), (U, V0), (U, V1), (k, V1)])
        for xx, o in ((x1, 1), (x0, -1)): mb.add([(xx, y0, z0), (xx, y1, z0), (xx, y1, z1), (xx, y0, z1)], out=(o, 0, 0), uv=[(j, V0), (T, V0), (T, V1), (j, V1)])
        return
    mb.add([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], out=(0, 1, 0), uv=[(x0, z0), (x1, z0), (x1, z1), (x0, z1)])
    mb.add([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], out=(0, -1, 0), uv=[(x0, z0), (x1, z0), (x1, z1), (x0, z1)])
    mb.add([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], out=(1, 0, 0), uv=[(y0, z0), (y1, z0), (y1, z1), (y0, z1)])
    mb.add([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], out=(-1, 0, 0), uv=[(y0, z0), (y1, z0), (y1, z1), (y0, z1)])

# ---------- zemin ----------
GRASS = surf(tint((0.15, 0.36, 0.06) if VIVID else (0.19, 0.27, 0.085)), 0.95, 0.20, 0.5, 0.5, macro=0.22)
WALK = surf((0.40, 0.39, 0.37), 0.9, 0.08, 0.8, 0.25, macro=0.2)
ROAD = surf((0.105, 0.10, 0.095), 0.82, 0.14, 1.2, 0.3, macro=0.28)
PAVE = surf((0.36, 0.35, 0.33), 0.9, 0.09, 0.7, 0.25, macro=0.2)
PAVES = [surf(c, 0.9, 0.09, 0.7, 0.25, macro=0.2) for c in ((0.36, 0.35, 0.33), (0.40, 0.37, 0.32), (0.32, 0.33, 0.33), (0.42, 0.40, 0.37))]
PARK = surf(tint((0.12, 0.34, 0.05) if VIVID else (0.16, 0.25, 0.072)), 0.95, 0.22, 0.6, 0.5, macro=0.25)
GARD = surf(tint((0.17, 0.38, 0.06) if VIVID else (0.21, 0.29, 0.09)), 0.95, 0.22, 0.7, 0.5, macro=0.25)
LOT = surf((0.20, 0.20, 0.21), 0.9, 0.08, 1.0, 0.3)
STONE = surf((0.38, 0.35, 0.30), 0.8, 0.08, 0.9, 0.25, macro=0.2)
LINEY = surf((0.55, 0.42, 0.09), 0.7, 0.10, 1, 0, macro=0.3)
LINEW = surf((0.62, 0.62, 0.59), 0.7, 0.10, 1, 0, macro=0.3)
SAND = surf((0.62, 0.55, 0.38), 0.9, 0.05, 1, 0.1)
if MED:   # yamalı koyu asfalt, bej kaldırım, zeytin-okr çim, solgun şeritler
    GRASS, PARK, GARD = (surf(tint(lin(c)), 0.97, 0.34, 0.16, 0.5, macro=0.42) for c in ((0.42, 0.42, 0.26), (0.36, 0.40, 0.22), (0.43, 0.43, 0.27)))
    WALK = surf(lin((0.60, 0.57, 0.52)), 0.92, 0.14, 0.5, 0.2, macro=0.26); ROAD = surf(lin((0.31, 0.31, 0.32)), 0.88, 0.24, 0.22, 0.2, macro=0.36)
    PAVE = surf(lin((0.58, 0.55, 0.50)), 0.92, 0.16, 0.4, 0.2, macro=0.3); PAVES = [surf(lin(c), 0.92, 0.18, 0.4, 0.2, macro=0.32) for c in ((0.50, 0.48, 0.44), (0.54, 0.50, 0.44), (0.46, 0.45, 0.43), (0.52, 0.49, 0.46))]
    LOT = surf(lin((0.36, 0.36, 0.36)), 0.9, 0.22, 0.25, 0.2, macro=0.34); STONE = surf(lin((0.66, 0.62, 0.55)), 0.85, 0.12, 0.6, 0.2, macro=0.25)
    LINEY = surf(lin((0.62, 0.60, 0.54)), 0.8, 0.3, 0.6, 0, macro=0.4); LINEW = surf(lin((0.68, 0.67, 0.64)), 0.8, 0.3, 0.6, 0, macro=0.4); SAND = surf(lin((0.66, 0.59, 0.46)), 0.95, 0.12, 0.6, 0.1)
WATER = water()

up(mbf(GRASS, True), -200, -200, LW + 200, LW + 200, 0.0)
nodes = S['nodes']
EDG0, LIVE, YAYA, DAR = S['edges'], set(), [], []   # bütün kenarlar | canlı trafik | yaya sokağı | dar-eğri sokak
_ek = lambda e: frozenset((tuple(nodes[e[0]]), tuple(nodes[e[1]]))); live = lambda e: _ek(e) in LIVE
if DENSE:
    try: _cj = json.load(open(D + '/city.json')); _cn = [tuple(q) for q in _cj['nodes']]; LIVE = {frozenset((_cn[i], _cn[j])) for i, l in enumerate(_cj['adj']) for j in l}
    except (OSError, KeyError, ValueError): LIVE = {_ek(e) for e in EDG0}   # trafik bilgisi yok: her yol canlı sayılır
KAPALI = {73, 118, 120, 185, 238}   # sahne kenar sırası: üstüne eski şehir kurulur (OLDT)
OZEL = DENSE and hashlib.md5(open(D + '/scene.json', 'rb').read()).hexdigest()[:8] == 'f79df341' and not any(live(EDG0[i]) for i in KAPALI)   # elle seçilen blok/kenar numaraları yalnız bu düzende geçerli
print('DUZEN', 'ozel' if OZEL else 'genel')
if OZEL:
    YAYA = [e for i, e in enumerate(EDG0) if i in {20, 37, 119, 131, 156, 178, 188, 213, 215, 216} and not live(e)]
    DAR = [e for i, e in enumerate(EDG0) if i in {27, 28, 53, 63, 72, 74, 84, 108, 116, 132, 141, 154, 155, 163, 196, 197, 205, 208, 223, 226, 229, 240} and not live(e)]
    S['edges'] = [e for i, e in enumerate(EDG0) if e not in YAYA and e not in DAR and (i not in KAPALI)]
def edge_(e):   # -> yatay mı, sabit koordinat, uçlar
    (ax, ay), (bx, by) = nodes[e[0]], nodes[e[1]]
    return (True, ay, min(ax, bx), max(ax, bx)) if ay == by else (False, ax, min(ay, by), max(ay, by))
def lane(e):
    """Dar sokak ekseni: uçta kavşak genişliği, ortada daralan ve kıvrılan yol. t -> (kayma, yarı genişlik)"""
    hor, c, e0, e1 = edge_(e); q = random.Random(int(c * 7 + e0)); am, two = q.choice((-1, 1)) * q.uniform(2.6, 4.2), q.random() < 0.5; hw = q.uniform(4.2, 5.4)
    def f(t):
        s_ = max(0.0, min(1.0, (min(t - e0, e1 - t) - RW - 6) / 16)); s_ = s_ * s_ * (3 - 2 * s_); u = (t - e0) / (e1 - e0)
        return am * s_ * math.sin(math.pi * u * (2 if two else 1)), RW + (hw - RW) * s_
    return f
LIVR = [(min(a[0], b[0]) - 14, min(a[1], b[1]) - 14, max(a[0], b[0]) + 14, max(a[1], b[1]) + 14) for a, b in map(tuple, LIVE)]   # canlı trafik koridorları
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
BOUL = {('h', 992), ('h', 1536), ('h', 2016), ('v', 1200), ('v', 1712), ('v', 2176)}   # orta refüjlü bulvarlar
MEDT = []   # refüj ağaçları
if MED:
    KERB = surf(lin((0.70, 0.68, 0.63)), 0.9, 0.12, 0.8, 0.1); PARKL = surf(lin((0.37, 0.36, 0.35)), 0.92, 0.26, 0.3, 0.2, macro=0.36); PAVEB = surf(lin((0.60, 0.50, 0.43)), 0.92, 0.2, 0.7, 0.2, macro=0.3)
    _br = random.Random(808)
    for a, b in S['edges']:
        (ax, ay), (bx, by) = nodes[a], nodes[b]; hor = ay == by; c = ay if hor else ax; e0, e1 = (min(ax, bx), max(ax, bx)) if hor else (min(ay, by), max(ay, by))
        e0 += RW + SW; e1 -= RW + SW
        S_ = (lambda m_, o0, o1, a0, a1, z: up(mbf(m_, True), a0, c + o0, a1, c + o1, z)) if hor else (lambda m_, o0, o1, a0, a1, z: up(mbf(m_, True), c + o0, a0, c + o1, a1, z))
        for sg in (-1, 1):
            S_(KERB, *sorted((sg * RW, sg * (RW + 0.45))), e0, e1, 0.11)
            if ('h' if hor else 'v', c) not in BOUL or sg > 0: S_(PARKL, *sorted((sg * (RW - 2.7), sg * RW)), e0 + 5, e1 - 5, 0.105)
            if _br.random() < 0.3: S_(PAVEB, *sorted((sg * (RW + 0.45), sg * (RW + SW))), e0, e1, 0.055)
        if ('h' if hor else 'v', c) in BOUL:
            S_(KERB, -1.5, 1.5, e0 + 7, e1 - 7, 0.14); S_(GARD, -1.1, 1.1, e0 + 7.4, e1 - 7.4, 0.16)
            t = e0 + 10
            while t < e1 - 9: MEDT.append((t, c) if hor else (c, t)); t += _br.uniform(8, 11)
for e in DAR:   # dar, hafif eğri sokak: geniş kaldırım, orta çizgi yok
    used.update(e); hor, c, e0, e1 = edge_(e); f = lane(e); G = (lambda t, o, z: (t, c + o, z)) if hor else (lambda t, o, z: (c + o, t, z)); n_ = 18
    up(mbf(WALK, True), *((e0 + RW + SW, c - RW - SW, e1 - RW - SW, c + RW + SW) if hor else (c - RW - SW, e0 + RW + SW, c + RW + SW, e1 - RW - SW)), 0.05)
    for k in range(n_):
        t0, t1 = (e0 + RW + (e1 - e0 - 2 * RW) * q / n_ for q in (k, k + 1)); (o0, h0), (o1, h1) = f(t0), f(t1)
        mbf(ROAD, True).add([G(t0, o0 - h0, 0.10), G(t1, o1 - h1, 0.10), G(t1, o1 + h1, 0.10), G(t0, o0 + h0, 0.10)], out=(0, 0, 1))
        for sg in (-1, 1): mbf(KERB, True).add([G(t0, o0 + sg * h0, 0.11), G(t1, o1 + sg * h1, 0.11), G(t1, o1 + sg * (h1 + 0.5), 0.11), G(t0, o0 + sg * (h0 + 0.5), 0.11)], out=(0, 0, 1))
    for t in (e0 + RW + 1.5, e1 - RW - 4.5):
        for k in range(5): o = -RW + 2 + k * 3.6; mbf(LINEW, True).add([G(t, o, 0.13), G(t + 3, o, 0.13), G(t + 3, o + 1.8, 0.13), G(t, o + 1.8, 0.13)], out=(0, 0, 1))
for e in YAYA:   # yaya sokağı: baştan başa döşeme, ortada açık bant, enine derzler
    hor, c, e0, e1 = edge_(e); e0 += RW + SW; e1 -= RW + SW; B_ = lambda m_, o0, o1, a0, a1, z: up(mbf(m_, True), *((a0, c + o0, a1, c + o1) if hor else (c + o0, a0, c + o1, a1)), z)
    B_(PAVEB, -RW - SW, RW + SW, e0, e1, 0.05); B_(PAVES[1], -3.4, 3.4, e0, e1, 0.07)
    for k in range(int((e1 - e0) / 13)): B_(PAVES[2], -RW - SW, RW + SW, e0 + 6 + k * 13, e0 + 7.2 + k * 13, 0.08)
for n in {n for e in YAYA for n in e} - used:   # yalnız yaya sokaklarının buluştuğu kavşak: küçük meydan
    x, y = nodes[n]; up(mbf(PAVEB, True), x - RW - SW, y - RW - SW, x + RW + SW, y + RW + SW, 0.05); disc(mbf(PAVES[1], True), x, y, 10, 0.07); disc(mbf(GARD, True), x, y, 4.2, 0.09)
for n in used:
    x, y = nodes[n]
    up(mbf(WALK, True), x - RW - SW, y - RW - SW, x + RW + SW, y + RW + SW, 0.05); up(mbf(ROAD, True), x - RW, y - RW, x + RW, y + RW, 0.10)

for b in S['blocks']:
    x, y, w, h, k = b['x'], b['y'], b['w'], b['h'], b['k']
    if DENSE and k == 'villa': up(mbf(GARD, True), x, y, x + w, y + h, 0.06)
    elif k in ('bld', 'villa'): up(mbf(PAVES[int(x + y) % 4], True), x, y, x + w, y + h, 0.06)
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
        r = min(w, h) * (0.10 if MED else 0.22)
        disc(mbf(SAND, True), x + w / 2, y + h / 2, r, 0.08); disc(mbf(WATER, True), x + w / 2, y + h / 2, r * 0.75, 0.30)
for l in S['lots'] if not DENSE else ():
    up(mbf(GARD, True), l['x'], l['y'], l['x'] + l['w'], l['y'] + l['h'], 0.08)
    if l['pool']:
        a, b, c, d = l['pool']
        up(mbf(STONE, True), a - 1.5, b - 1.5, c + 1.5, d + 1.5, 0.10); up(mbf(WATER, True), a, b, c, d, 0.12)

# ---------- binalar ----------
ROOF = surf((0.17, 0.18, 0.20) if VIVID else (0.16, 0.16, 0.17), 0.9, 0.12, 0.8, 0.4)
EQUIP = surf((0.45, 0.46, 0.48), 0.6, 0.1, 1, 0.1, 0.5)
MAST = surf((0.8, 0.1, 0.1), 0.5, 0, 1, 0)
ROOFG = surf((0.11, 0.15, 0.065) if MED else (0.11, 0.19, 0.075), 0.95, 0.3, 0.8, 0.5)
TANKM = surf((0.45, 0.30, 0.18), 0.7, 0.1, 1, 0.2)
PYR = surf((0.04, 0.07, 0.10), 0.12, 0, 1, 0, 0.7)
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
def vp(wall, pitch, fh, ms, glass): return (lin(wall), pitch, fh, ms * 1.8, lin(glass))   # sRGB girişli canlı palet satırı
if VIVID:   # (duvar sRGB, pencere aralığı, kat, harç, cam sRGB): her satır = ayrı malzeme = ayrı bina rengi
    STY = [vp((0.10, 0.78, 0.78), 3.4, 3.6, 0.35, (0.10, 0.50, 0.95)), vp((0.93, 0.27, 0.24), 4.0, 3.6, 0.45, (0.95, 0.65, 0.28)),
           vp((0.14, 0.32, 0.90), 3.2, 3.6, 0.35, (0.35, 0.90, 1.00)), vp((0.98, 0.77, 0.12), 4.5, 3.6, 0.9, (0.15, 0.45, 0.95)),
           vp((0.08, 0.68, 0.40), 3.6, 3.6, 0.45, (0.12, 0.90, 0.70)), vp((0.55, 0.26, 0.88), 3.5, 3.6, 0.40, (0.78, 0.45, 1.00)),
           vp((0.98, 0.52, 0.12), 5.5, 3.8, 1.2, (0.18, 0.55, 0.90)), vp((0.96, 0.42, 0.63), 4.5, 3.6, 0.9, (0.50, 0.65, 1.00)),
           vp((0.93, 0.82, 0.60), 9.0, 3.6, 0.9, (0.95, 0.60, 0.22)), vp((0.14, 0.15, 0.19), 3.8, 3.6, 0.40, (0.10, 0.85, 0.98)),
           vp((0.96, 0.96, 0.98), 4.5, 3.6, 1.0, (0.18, 0.62, 1.00)), vp((0.64, 0.86, 0.18), 3.5, 3.6, 0.45, (0.10, 0.65, 0.55)),
           vp((0.86, 0.14, 0.56), 4.0, 3.6, 0.5, (0.96, 0.50, 0.92)), vp((0.36, 0.66, 0.96), 3.2, 3.6, 0.35, (0.10, 0.92, 0.88)),
           vp((0.05, 0.46, 0.52), 4.8, 3.6, 1.0, (0.98, 0.78, 0.25)), vp((0.72, 0.10, 0.22), 4.0, 3.6, 0.5, (0.95, 0.76, 0.40))]
    MID = [vp((0.88, 0.38, 0.26), 4.8, 3.6, 1.1, (0.30, 0.65, 0.95)), vp((0.98, 0.80, 0.30), 4.8, 3.6, 1.1, (0.20, 0.55, 0.90)),
           vp((0.99, 0.90, 0.70), 5.2, 3.6, 1.2, (0.95, 0.65, 0.30)), vp((0.30, 0.55, 0.85), 4.5, 3.6, 1.0, (0.45, 0.85, 1.00)),
           vp((0.96, 0.55, 0.40), 5.0, 3.6, 1.1, (0.25, 0.70, 0.95)), vp((0.80, 0.22, 0.20), 4.6, 3.6, 1.0, (0.95, 0.70, 0.35)),
           vp((0.55, 0.82, 0.58), 5.0, 3.6, 1.2, (0.20, 0.80, 0.80)), vp((0.65, 0.50, 0.92), 4.8, 3.6, 1.1, (0.80, 0.55, 1.00)),
           vp((0.98, 0.68, 0.74), 5.0, 3.6, 1.1, (0.45, 0.65, 1.00)), vp((0.30, 0.80, 0.78), 4.8, 3.6, 1.0, (0.95, 0.80, 0.35)),
           vp((0.95, 0.62, 0.15), 5.2, 3.6, 1.2, (0.15, 0.55, 0.90)), vp((0.78, 0.88, 0.40), 4.6, 3.6, 1.0, (0.20, 0.70, 0.75)),
           vp((0.55, 0.72, 0.98), 4.8, 3.6, 1.1, (0.30, 0.90, 0.95)), vp((0.90, 0.30, 0.45), 4.6, 3.6, 1.0, (0.50, 0.80, 1.00)),
           vp((0.20, 0.62, 0.50), 5.0, 3.6, 1.2, (0.95, 0.72, 0.30)), vp((0.99, 0.95, 0.85), 5.0, 3.6, 1.1, (0.35, 0.70, 1.00))]
if MED:
    STY = [(lin(w_), p_, 3.6, m_, lin(g_), st_) for w_, p_, m_, g_, st_ in (
        ((0.40, 0.44, 0.46), 1.9, 0.22, (0.29, 0.34, 0.36), 'cw'), ((0.71, 0.65, 0.55), 2.4, 0.95, (0.17, 0.20, 0.22), 'rib'), ((0.24, 0.25, 0.26), 2.1, 0.24, (0.17, 0.21, 0.23), 'cw'),
        ((0.62, 0.60, 0.56), 2.0, 0.2, (0.18, 0.22, 0.24), 'band'), ((0.66, 0.60, 0.51), 2.9, 1.3, (0.17, 0.20, 0.22), 'rib'), ((0.42, 0.47, 0.46), 1.7, 0.22, (0.27, 0.32, 0.31), 'cw'),
        ((0.55, 0.43, 0.35), 2.6, 1.1, (0.15, 0.17, 0.18), 'rib'), ((0.55, 0.54, 0.51), 2.4, 0.2, (0.20, 0.24, 0.26), 'band'))]
SHOP = facade(lin((0.58, 0.55, 0.50)), 3.6, 4.5, 0.8, lin((0.20, 0.23, 0.25))) if MED else facade((0.14, 0.14, 0.16), 6.0, 4.5, 0.5, (0.12, 0.18, 0.24))
VWALL = [(0.85, 0.80, 0.70), (0.90, 0.88, 0.82), (0.75, 0.60, 0.45), (0.65, 0.68, 0.70), (0.55, 0.25, 0.20), (0.80, 0.70, 0.50)]
VROOF = [(0.28, 0.27, 0.27), (0.45, 0.20, 0.15), (0.55, 0.30, 0.18), (0.20, 0.22, 0.28), (0.35, 0.30, 0.25)]

if MED:
    ROOF, EQUIP, MAST = surf(lin((0.50, 0.48, 0.45)), 0.95, 0.2, 0.3, 0.3, macro=0.3), surf(lin((0.64, 0.64, 0.62)), 0.6, 0.12, 1, 0.1), surf(lin((0.55, 0.42, 0.40)), 0.6, 0.0, 1, 0)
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


# ---------- ayrıntı katmanı: yerleşimi değiştirmez, yalnızca yüzeylere ekler ----------
def dbox(mb, x0, y0, x1, y1, z0, z1, top=True):
    n = len(FOOT); walls(mb, x0, y0, x1, y1, z0, z1); del FOOT[n:]   # ağaç filtresini etkileme
    if top: up(mb, x0, y0, x1, y1, z1)

def ring(mb, x0, y0, x1, y1, z0, z1, t, grow=0.0):
    X0, Y0, X1, Y1 = x0 - grow, y0 - grow, x1 + grow, y1 + grow
    dbox(mb, X0, Y0, X1, Y0 + t, z0, z1); dbox(mb, X0, Y1 - t, X1, Y1, z0, z1)
    dbox(mb, X0, Y0 + t, X0 + t, Y1 - t, z0, z1); dbox(mb, X1 - t, Y0 + t, X1, Y1 - t, z0, z1)

def onscr(x, y, z=0, mg=260):
    sx = S['SX0'] + (x - y) * C; sy = S['SY0'] + (x + y) * C / 2 - z
    return -mg < sx < W + mg and -z - mg < sy < H + mg

def litm():
    key = ('lit',)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('lit'); em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (1, 0.74, 0.40, 1); em.inputs['Strength'].default_value = 3.0
    if MED:   # sıcak, kısık; pencereden pencereye değişen ışık
        no = nt.nodes.new('ShaderNodeTexNoise'); no.inputs['Scale'].default_value = 0.45; mr = nt.nodes.new('ShaderNodeMapRange'); em.inputs['Color'].default_value = (1, 0.56, 0.24, 1)
        for k, v in (('From Min', 0.3), ('From Max', 0.7), ('To Min', 0.12), ('To Max', 0.5)): mr.inputs[k].default_value = v
        nt.links.new(nt.nodes.new('ShaderNodeNewGeometry').outputs['Position'], no.inputs['Vector']); nt.links.new(no.outputs[0], mr.inputs['Value']); nt.links.new(mr.outputs[0], em.inputs['Strength'])
    nt.links.new(em.outputs['Emission'], out.inputs['Surface']); _mc[key] = m
    return m

def tiles(rgb, rot=False):
    if SNOW: return surf(rgb, 0.85, 0.15, 1.5, 0.6)
    key = ('tl', tuple(rgb), rot, WET)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('tl%d' % len(_mc)); L = nt.links.new
    tc = nt.nodes.new('ShaderNodeTexCoord'); mp = nt.nodes.new('ShaderNodeMapping')
    if rot: mp.inputs['Rotation'].default_value = (0, 0, math.pi / 2)
    br = nt.nodes.new('ShaderNodeTexBrick'); br.offset = 0.5
    for k, v in (('Scale', 1), ('Brick Width', 1.5), ('Row Height', 0.8), ('Mortar Size', 0.07), ('Mortar Smooth', 0.1), ('Bias', 0)):
        br.inputs[k].default_value = v
    br.inputs['Color1'].default_value = (*[c * 0.80 for c in rgb], 1); br.inputs['Color2'].default_value = (*[min(1, c * 1.15) for c in rgb], 1)
    br.inputs['Mortar'].default_value = (*[c * 0.42 for c in rgb], 1)
    L(tc.outputs['UV'], mp.inputs['Vector']); L(mp.outputs['Vector'], br.inputs['Vector'])
    bp = nt.nodes.new('ShaderNodeBump'); bp.inputs['Strength'].default_value = 0.9; bp.inputs['Distance'].default_value = 0.1
    L(br.outputs['Fac'], bp.inputs['Height'])
    col = br.outputs['Color']
    if MED:   # yaşlanma: yosun/is lekesi + bina başına ton
        no = nt.nodes.new('ShaderNodeTexNoise'); no.inputs['Scale'].default_value = 0.22; no.inputs['Detail'].default_value = 6; L(tc.outputs['Object'], no.inputs['Vector'])
        mr = nt.nodes.new('ShaderNodeMapRange'); L(no.outputs[0], mr.inputs['Value'])
        for k, v in (('From Min', 0.3), ('From Max', 0.7), ('To Min', 0.58), ('To Max', 1.22)): mr.inputs[k].default_value = v
        mm = nt.nodes.new('ShaderNodeMixRGB'); mm.blend_type = 'MULTIPLY'; mm.inputs[0].default_value = 1.0; L(col, mm.inputs[1]); L(mr.outputs[0], mm.inputs[2]); col = tinted(nt, mm.outputs[0])
    b = bsdf(nt, rgb, 0.45 if WET else 0.8); L(col, b.inputs['Base Color']); L(bp.outputs['Normal'], b.inputs['Normal'])
    L(b.outputs['BSDF'], out.inputs['Surface']); _mc[key] = m
    return m

TRIM = surf((0.90, 0.90, 0.87), 0.55, 0.04, 1.0, 0.1)
CONCB = surf(lin((0.67, 0.65, 0.61)) if MED else (0.60, 0.60, 0.58), 0.9, 0.10, 0.7, 0.3)
CONCD = surf((0.30, 0.30, 0.30), 0.9, 0.08, 1.0, 0.2)
DMET = surf((0.07, 0.07, 0.08), 0.4, 0.0, 1.0, 0.05, 0.7)
FINM = surf((0.55, 0.57, 0.60), 0.35, 0.05, 1.0, 0.1, 0.6)
DG = surf((0.05, 0.09, 0.13), 0.05, 0.0, 1.0, 0.0)
EQ2 = surf((0.64, 0.65, 0.67), 0.5, 0.08, 1.0, 0.1, 0.5)
HEDGE = surf(tint((0.10, 0.27, 0.07)), 0.95, 0.3, 2.5, 0.9)
BRICKC = surf((0.52, 0.24, 0.17), 0.9, 0.15, 3.0, 0.5)
DRIVE = surf((0.52, 0.52, 0.50), 0.9, 0.07, 0.7, 0.2)
GARAGE = surf((0.80, 0.80, 0.77), 0.6, 0.03, 1.0, 0.1)
AWNC = [surf(c, 0.7, 0.05, 1.0, 0.1) for c in ((0.65, 0.12, 0.10), (0.10, 0.25, 0.50), (0.12, 0.40, 0.20), (0.75, 0.62, 0.20))]
DOORC = [surf(c, 0.5, 0.1, 1.0, 0.2) for c in ((0.35, 0.18, 0.10), (0.10, 0.22, 0.35), (0.45, 0.10, 0.10), (0.15, 0.30, 0.18), (0.80, 0.78, 0.72))]
FLRC = [surf(tint(c), 0.8, 0.05, 1.0, 0.1) for c in ((0.85, 0.15, 0.20), (0.95, 0.80, 0.15), (0.90, 0.45, 0.65), (0.95, 0.95, 0.95))]
BEDC = surf((0.22, 0.14, 0.09), 0.95, 0.15, 2.0, 0.5)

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
def fbx(face, bb, mb, a0, a1, o0, o1, z0, z1, top=True):
    x0, y0, x1, y1 = bb
    if face == 'y': dbox(mb, a0, y1 + o0, a1, y1 + o1, z0, z1, top)
    else: dbox(mb, x1 + o0, a0, x1 + o1, a1, z0, z1, top)

if MED:
    AWNC = [surf(lin(c), 0.8, 0.12, 0.8, 0.1) for c in ((0.60, 0.30, 0.24), (0.36, 0.44, 0.38), (0.74, 0.68, 0.56), (0.62, 0.48, 0.30))]
    L_ZINC = surf(lin((0.36, 0.36, 0.36)), 0.6, 0.15, 0.6, 0.15, macro=0.25); PATHM = surf(lin((0.66, 0.58, 0.46)), 0.95, 0.16, 0.5, 0.2, macro=0.28)
    LOUV = facade(lin((0.40, 0.40, 0.39)), 0.8, 1.1, 0.25, lin((0.17, 0.18, 0.18)), 'band')
    WALLP, ROOFP = surf(WB, 0.9, 0.14, 0.3, 0.2, macro=0.24), surf(WB, 0.94, 0.20, 0.28, 0.25, macro=0.34)   # boyanabilir sıva / düz çatı
    TILEX, TILEY = tiles(WB), tiles(WB, True); RAIL = surf((0.05, 0.05, 0.05), 0.6, 0.0, 1, 0, 0.4); PANEL = surf((0.015, 0.025, 0.055), 0.15, 0.0, 1, 0, 0.3)
    MGL = lin((0.20, 0.22, 0.23))
    MASON = [facade(WB, p_, 3.2, m_, MGL, 'apt') for p_, m_ in ((2.6, 1.45), (3.0, 1.8), (2.3, 1.25), (3.4, 1.7), (2.8, 1.2))]
    MASONT = [facade(WB, 3.6, 3.2, 1.1, MGL), facade(WB, 4.4, 3.2, 1.3, MGL), facade(WB, 3.2, 3.2, 0.2, MGL, 'band'), facade(WB, 3.0, 3.2, 1.0, MGL, 'rib')]   # yüksek apartmanlar
    APTF = [facade(WB, p_, f_, m_, MGL, 'apt') for p_, f_, m_ in ((2.5, 2.9, 1.2), (3.1, 2.9, 1.5), (3.8, 3.1, 1.5), (4.6, 3.2, 1.7), (2.9, 3.5, 1.4), (5.4, 3.4, 2.2))]; GLZB = facade(WB, 1.1, 2.9, 0.18, MGL, 'cw')   # apartman cepheleri, kapatılmış cam balkon
WALLC = [(0.84, 0.77, 0.65), (0.80, 0.71, 0.57), (0.79, 0.65, 0.42), (0.72, 0.53, 0.38), (0.80, 0.66, 0.53), (0.83, 0.81, 0.76), (0.86, 0.83, 0.77), (0.68, 0.66, 0.62), (0.60, 0.58, 0.55),
         (0.56, 0.41, 0.34), (0.77, 0.66, 0.57), (0.73, 0.71, 0.60), (0.82, 0.74, 0.64), (0.79, 0.76, 0.70), (0.70, 0.60, 0.50)]
FLATC = [(0.61, 0.44, 0.33), (0.56, 0.42, 0.33), (0.65, 0.52, 0.40), (0.56, 0.53, 0.49), (0.63, 0.60, 0.56), (0.70, 0.68, 0.64), (0.42, 0.40, 0.38), (0.52, 0.47, 0.42)]
TILEC = [(0.57, 0.35, 0.25), (0.52, 0.31, 0.23), (0.62, 0.43, 0.31), (0.45, 0.31, 0.25), (0.56, 0.40, 0.31), (0.50, 0.36, 0.28), (0.58, 0.37, 0.25)]
ESKIC = [(0.66, 0.39, 0.27), (0.62, 0.35, 0.25), (0.69, 0.45, 0.32), (0.57, 0.35, 0.25), (0.50, 0.31, 0.23), (0.72, 0.56, 0.46), (0.76, 0.62, 0.50), (0.67, 0.50, 0.42), (0.45, 0.40, 0.33), (0.40, 0.355, 0.30), (0.50, 0.42, 0.36), (0.56, 0.58, 0.59)]   # yeni turuncu, solmuş pembe-bej, yosunlu, sac
def jit(c, r, k=0.05):
    f = 1 + r.uniform(-k, k) * 1.9; g = sum(c) / 3; q = r.uniform(0.62, 0.9); return tuple(min(1, max(0.02, (g + (v - g) * q) * f + r.uniform(-k, k) * 0.12)) for v in c)   # doygunluk da oynar

def roofkit(x0, y0, x1, y1, z, r, wall=(0.7, 0.67, 0.62), dens=1.0):
    """Düz çatı kalabalığı: merdiven kulesi, depo, klima, baca, panel, anten. Sayı alanla orantılı."""
    w, d = x1 - x0, y1 - y0
    if min(w, d) < 5: return
    P = lambda s, t: (r.uniform(x0 + 0.8, x1 - 0.8 - s), r.uniform(y0 + 0.8, y1 - 0.8 - t))
    if min(w, d) > 7:
        s, t = r.uniform(2.6, 4.2), r.uniform(2.6, 3.8); a, b = P(s, t); h = r.uniform(2.4, 3.4)
        paintas(jit(wall, r)); dbox(mbf(WALLP), a, b, a + s, b + t, z, z + h, False); paintas(r.choice(FLATC)); up(mbf(ROOFP), a - 0.2, b - 0.2, a + s + 0.2, b + t + 0.2, z + h); paintas()
        dbox(mbf(RAIL), a + s * 0.3, b + t, a + s * 0.3 + 1.0, b + t + 0.08, z, z + 2.0, False)
    for _ in range(max(2, min(34, int(w * d / 42 * dens)))):
        q = r.random()
        if q < 0.34:
            s = r.uniform(0.9, 1.7); a, b = P(s, s); dbox(mbf(EQ2), a, b, a + s, b + s * 0.7, z + 0.2, z + r.uniform(1.0, 1.5))
        elif q < 0.48:
            a, b = P(2, 2); cyl(mbf(r.choice((EQUIP, CONCB, TANKM))), a + 1, b + 1, r.uniform(0.7, 1.1), z + 0.4, z + r.uniform(1.8, 2.5), 9)
        elif q < 0.66:
            n_ = r.randint(1, 4); a, b = P(1.2 * n_, 0.8); paintas(jit(r.choice(((0.62, 0.42, 0.34), (0.74, 0.70, 0.63))), r)); dbox(mbf(WALLP), a, b, a + 0.9 * n_, b + 0.7, z, z + r.uniform(1.3, 2.4)); paintas()
        elif q < 0.76 and w > 9 and d > 8:
            a, b = P(5, 3.4)
            for k in range(2): mbf(PANEL).add([(a, b + k * 1.8 + 1.4, z + 0.3), (a + 4.8, b + k * 1.8 + 1.4, z + 0.3), (a + 4.8, b + k * 1.8, z + 1.1), (a, b + k * 1.8, z + 1.1)], out=(0, 1, 1))
        elif q < 0.88:
            a, b = P(0.2, 0.2); h = r.uniform(2.5, 5); dbox(mbf(RAIL), a, b, a + 0.14, b + 0.14, z, z + h); dbox(mbf(RAIL), a - 0.7, b, a + 0.8, b + 0.1, z + h - 0.5, z + h - 0.38)
        else:
            s, t = r.uniform(2, 4), r.uniform(1.5, 3); a, b = P(s, t); paintas(jit(r.choice(FLATC), r)); dbox(mbf(ROOFP), a, b, a + s, b + t, z, z + r.uniform(0.25, 2.2)); paintas()

COURT = []   # avlu/bahçe ağaçları
# mahalle türleri: (duvarlar, düz çatılar, kiremit oranı, parsel eni, avlu derinliği, kat farkı)
DIST = [([(0.79, 0.65, 0.42), (0.72, 0.53, 0.38), (0.80, 0.71, 0.57), (0.76, 0.60, 0.48), (0.84, 0.77, 0.65), (0.64, 0.45, 0.34)], FLATC[:3], 0.86, 12, 24, 0),
        ([(0.83, 0.81, 0.76), (0.86, 0.83, 0.77), (0.77, 0.74, 0.68), (0.77, 0.69, 0.57), (0.68, 0.66, 0.62), (0.74, 0.60, 0.46)], FLATC[2:7], 0.10, 17, 18, 1),
        ([(0.62, 0.55, 0.46), (0.56, 0.50, 0.43), (0.66, 0.60, 0.51), (0.52, 0.47, 0.42), (0.70, 0.62, 0.50), (0.50, 0.38, 0.32)], [(0.42, 0.40, 0.38), (0.48, 0.45, 0.41), (0.52, 0.47, 0.42)], 0.52, 10.5, 16, -1),
        (WALLC, FLATC, 0.38, 15, 17, 1)]
def gable(x0, y0, x1, y1, z, rh, wc, tc, e=0.55, m_=None):
    rx = x1 - x0 >= y1 - y0; mr, mw = mbf(m_ or (TILEX if rx else TILEY)), mbf(WALLP); xm, ym = (x0 + x1) / 2, (y0 + y1) / 2; a, b, c, f = x0 - e, y0 - e, x1 + e, y1 + e
    paintas(tc)
    if rx:
        for yy, o in ((f, 1), (b, -1)): mr.add([(a, yy, z - 0.2), (c, yy, z - 0.2), (c, ym, z + rh), (a, ym, z + rh)], out=(0, o, 1))
        paintas(wc)
        for xx, o in ((x1, 1), (x0, -1)): mw.add([(xx, y0, z), (xx, y1, z), (xx, ym, z + rh)], out=(o, 0, 0))
    else:
        for xx, o in ((c, 1), (a, -1)): mr.add([(xx, b, z - 0.2), (xx, f, z - 0.2), (xm, f, z + rh), (xm, b, z + rh)], out=(o, 0, 1))
        paintas(wc)
        for yy, o in ((y1, 1), (y0, -1)): mw.add([(x0, yy, z), (x1, yy, z), (xm, yy, z + rh)], out=(0, o, 0))
    paintas()

def yard(x0, y0, x1, y1, r):
    """Avlu gözü: bahçe/taş zemin, bahçe duvarı, eğik çatılı baraka, sundurma, çamaşır ipi, ağaç."""
    w, d = x1 - x0, y1 - y0; up(mbf(r.choice((GARD, GARD, PATHM, PAVES[0], PAVES[3])), True), x0, y0, x1, y1, 0.075)
    wc = jit(r.choice(WALLC), r)
    if r.random() < 0.7: paintas(jit((0.60, 0.55, 0.48), r)); ring(mbf(WALLP), x0, y0, x1, y1, 0, r.uniform(1.0, 1.7), 0.3); paintas()
    if min(w, d) > 6 and r.random() < 0.62:
        bw, bd = w * r.uniform(0.35, 0.62), d * r.uniform(0.35, 0.62); a = x0 + 0.4 if r.random() < 0.5 else x1 - bw - 0.4; b = y0 + 0.4 if r.random() < 0.5 else y1 - bd - 0.4; h = r.uniform(2.6, 5.4)
        paintas(wc); dbox(mbf(MASON[1]), a, b, a + bw, b + bd, 0, h, False); FOOT.append((a, b, a + bw, b + bd))
        if r.random() < 0.72: gable(a, b, a + bw, b + bd, h, min(bw, bd) * r.uniform(0.2, 0.32), wc, jit(r.choice(TILEC), r, 0.08), 0.4)
        else:   # tek yöne eğimli sac çatı
            paintas(jit(r.choice(FLATC[3:]), r)); mbf(ROOFP).add([(a - 0.3, b - 0.3, h + 1.1), (a + bw + 0.3, b - 0.3, h + 1.1), (a + bw + 0.3, b + bd + 0.4, h), (a - 0.3, b + bd + 0.4, h)], out=(0, 0, 1))
        paintas(jit((0.62, 0.45, 0.36), r)); dbox(mbf(WALLP), a + bw * 0.3, b + bd * 0.4, a + bw * 0.3 + 0.8, b + bd * 0.4 + 0.7, h, h + 2.4)
        q = b + bd + 0.2
        if q + 2.6 < y1: paintas(jit(r.choice(FLATC), r)); mbf(ROOFP).add([(a, q, 2.7), (a + bw * 0.7, q, 2.7), (a + bw * 0.7, q + 2.4, 2.1), (a, q + 2.4, 2.1)], out=(0, 0, 1))
        paintas()
    if r.random() < 0.45:
        a, b = r.uniform(x0 + 1, x1 - 5), r.uniform(y0 + 1, y1 - 1); beam(mbf(RAIL), (a, b, 0), (a, b, 2.2), 0.12); beam(mbf(RAIL), (a + 4, b, 0), (a + 4, b, 2.2), 0.12)
        for k in range(5): paintas(jit(r.choice(((0.85, 0.84, 0.80), (0.55, 0.62, 0.68), (0.70, 0.45, 0.40), (0.82, 0.78, 0.66))), r)); fbx('y', (a, b, a, b), mbf(WALLP), a + 0.2 + k * 0.75, a + 0.8 + k * 0.75, 0, 0.06, 1.1, 2.1)
        paintas()
    if r.random() < 0.3: a, b = r.uniform(x0 + 1, x1 - 4), r.uniform(y0 + 1, y1 - 3); dbox(mbf(r.choice(AWNC)), a, b, a + 2.8, b + 2.2, 2.3, 2.42)
    COURT.extend((r.uniform(x0 + 1, x1 - 1), r.uniform(y0 + 1, y1 - 1), r.uniform(2.2, 4.6), None) for _ in range(r.randint(1, 5)))

def lampcap(x0, y0, x1, y1, fl):
    """Canlı lamba ışığı (z 17) kameradan görünsün: görüş çizgisini kesen binanın kat sınırı."""
    if XF[0]: q = [XF[0](a, b) for a in (x0, x1) for b in (y0, y1)]; x0, y0, x1, y1 = min(a for a, _ in q), min(b for _, b in q), max(a for a, _ in q), max(b for _, b in q)
    for a, b in LAMPS:
        t = max(x0 - a, y0 - b, 0)
        if t < min(x1 - a, y1 - b): fl = min(fl, max(2, int((12.5 + 0.82 * t) / 3.2)))
    return fl

def catiust(x0, y0, x1, y1, z, gx, gy, wc):
    """Büyük köşe çatısı: merdiven kulesi, güneş paneli sıraları, teras bahçesi, klima grubu. Pahın olmadığı üç çeyreğe dağılır."""
    r = random.Random(int(x0 * 97 + y0 * 31)); w, d = (x1 - x0) / 2 - 1.2, (y1 - y0) / 2 - 1.2; X, Y = (x0 + 1, x0 + 1.4 + w)[::gx], (y0 + 1, y0 + 1.4 + d)[::gy]
    a, b = X[0], Y[0]; s, t, h = min(w, r.uniform(4.2, 6)), min(d, r.uniform(3.8, 5)), r.uniform(3.0, 4.2)
    paintas(jit(wc, r)); dbox(mbf(WALLP), a, b, a + s, b + t, z, z + h, False); paintas(jit(r.choice(FLATC), r)); dbox(mbf(ROOFP), a - 0.3, b - 0.3, a + s + 0.3, b + t + 0.3, z + h, z + h + 0.35); paintas(); dbox(mbf(RAIL), a + 1, b + t, a + 2.1, b + t + 0.1, z, z + 2.2, False)
    for (a, b), k in zip(((X[1], Y[0]), (X[0], Y[1])), r.sample(('panel', 'bahce', 'bahce', 'klima'), 2)):
        if k == 'panel':
            for q in range(int(d / 2.5)): c = b + q * 2.5; mbf(PANEL).add([(a, c + 1.9, z + 0.3), (a + w, c + 1.9, z + 0.3), (a + w, c, z + 1.3), (a, c, z + 1.3)], out=(0, 1, 1))
        elif k == 'bahce':
            paintas(r.choice(((0.55, 0.42, 0.31), (0.66, 0.55, 0.46)))); dbox(mbf(WALLP), a, b, a + w, b + d, z, z + 0.3); paintas(); up(mbf(GARD), a + 0.5, b + 0.5, a + w * r.uniform(0.45, 0.7), b + d - 0.5, z + 0.42)
            for _ in range(r.randint(4, 7)): u, v, q = r.uniform(a + 0.8, a + w - 0.8), r.uniform(b + 0.8, b + d - 0.8), r.uniform(0.5, 1.0); paintas(r.choice(((0.31, 0.37, 0.22), (0.37, 0.41, 0.25), (0.26, 0.32, 0.20)))); cyl(mbf(WALLP), u, v, q, z + 0.3, z + 0.3 + q * 1.7, 7); paintas()
            q = a + w * 0.55; dbox(mbf(r.choice(AWNC)), q, b + 1, a + w - 0.3, b + d * 0.6, z + 2.4, z + 2.55)
        else:
            for q in range(int(w / 2.4)):
                for c in (b + 0.6, b + 3.4): dbox(mbf(EQ2), a + q * 2.4, c, a + q * 2.4 + 1.7, c + 1.5, z + 0.3, z + r.uniform(1.3, 1.9))
            dbox(mbf(TANKM), a, b + 5.6, a + w * 0.8, b + 6.4, z + 0.4, z + 1.1)

def corner(x0, y0, x1, y1, fl, r, ch, gx, gy, D):
    """Eixample köşesi: pahlı köşe binası. gx/gy: pahın baktığı yön (+1/-1)."""
    fl = lampcap(x0, y0, x1, y1, fl)
    H_ = fl * 3.2 + 0.4; wc = jit(r.choice(D[0]), r); fm = r.choice(MASON if fl < 9 else MASONT[:2]); p_ = fm['pitch']
    X, Y = (x0, x1)[::gx], (y0, y1)[::gy]   # [arka, ön]
    P = [(X[0], Y[0]), (X[1], Y[0]), (X[1], Y[1] - gy * ch), (X[1] - gx * ch, Y[1]), (X[0], Y[1])]; cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    FOOT.append((x0, y0, x1, y1)) if ch < 10 else footp(P)
    def skin(mb, g, z0, z1, uv=True):
        for i in range(5):
            (xa, ya), (xb, yb) = P[i], P[(i + 1) % 5]; ln = math.hypot(xb - xa, yb - ya); nx, ny = yb - ya, xa - xb
            if nx * ((xa + xb) / 2 - cx) + ny * ((ya + yb) / 2 - cy) < 0: nx, ny = -nx, -ny
            q = g / ln; U = max(1, round(ln / p_)) * p_; k = i * 41 * p_
            mb.add([(xa + nx * q, ya + ny * q, z0), (xb + nx * q, yb + ny * q, z0), (xb + nx * q, yb + ny * q, z1), (xa + nx * q, ya + ny * q, z1)], out=(nx, ny, 0), uv=[(k, 0), (k + U, 0), (k + U, fl * 3.2), (k, fl * 3.2)])
    paintas(wc); skin(mbf(fm), 0, 0, H_)
    paintas(tuple(min(1, v * 1.05) for v in wc))
    for z0, z1, g in [(H_ - 0.6, H_ + 0.9, 0.35), (3.3, 3.7, 0.25)]: skin(mbf(WALLP), g, z0, z1); mbf(WALLP).add([(a + (0.35 if a > cx else -0.35), b + (0.35 if b > cy else -0.35), z1) for a, b in P], out=(0, 0, 1)) if z0 < 5 else None
    paintas(jit(r.choice(D[1]), r)); mbf(ROOFP).add([(a, b, H_ + 0.55) for a, b in P], out=(0, 0, 1)); paintas()
    for f in range(1, fl):   # pah cephesinde balkonlar
        (xa, ya), (xb, yb) = P[2], P[3]; o = 0.8; z = f * 3.2 + 0.25; q = [(xa * u + xb * (1 - u) + gx * v, ya * u + yb * (1 - u) + gy * v) for u, v in ((0.82, 0), (0.82, o), (0.18, o), (0.18, 0))]
        paintas(tuple(v * 0.9 for v in wc)); mbf(WALLP).add([(*c, z + 0.25) for c in q], out=(0, 0, 1)); mbf(WALLP).add([(*q[1], z), (*q[2], z), (*q[2], z + 0.25), (*q[1], z + 0.25)], out=(gx, gy, 0)); paintas()
        mbf(RAIL).add([(*q[1], z + 0.25), (*q[2], z + 0.25), (*q[2], z + 1.1), (*q[1], z + 1.1)], out=(gx, gy, 0))
        for face, on, A0, A1 in (('y', gy > 0, x0 if gx > 0 else x0 + ch, x1 - ch if gx > 0 else x1), ('x', gx > 0, y0 if gy > 0 else y0 + ch, y1 - ch if gy > 0 else y1)):
            for u in (0.25, 0.75) if on else ():
                c = A0 + (A1 - A0) * u; paintas(tuple(v * 0.9 for v in wc)); fbx(face, (x0, y0, x1, y1), mbf(WALLP), c - 1.4, c + 1.4, 0, 1.0, z, z + 0.25); paintas(); fbx(face, (x0, y0, x1, y1), mbf(RAIL), c - 1.4, c + 1.4, 0.9, 0.98, z + 0.25, z + 1.1, False)
    paintas()
    if r.random() < 0.13:   # köşe kubbesi
        a, b = X[1] - gx * ch * 0.75, Y[1] - gy * ch * 0.75; paintas(wc); cyl(mbf(WALLP), a, b, 2.6, H_, H_ + 3.4, 12); paintas(); cone(mbf(L_ZINC), a, b, 3.0, H_ + 3.4, H_ + 7.5, 12)
    k = ch * 0.55; ax, bx = (x0 + 0.5, x1 - 0.5 - k) if gx > 0 else (x0 + 0.5 + k, x1 - 0.5); ay, by = (y0 + 0.5, y1 - 0.5 - k) if gy > 0 else (y0 + 0.5 + k, y1 - 0.5)
    roofkit(ax, ay, bx, by, H_ + 0.5, r, wc)
    if min(x1 - x0, y1 - y0) > 13: catiust(x0, y0, x1, y1, H_ + 0.55, gx, gy, wc)

def parcel(x0, y0, x1, y1, fl, r, ptile, sx, sy, D):
    """Bitişik nizam tek bina. sx/sy: +x / +y cephesi sokağa bakıyor."""
    fl = lampcap(x0, y0, x1, y1, fl); H_ = fl * 3.2 + 0.4; wc = jit(r.choice(D[0]), r, 0.065); fm = r.choice(MASON if fl < 9 else MASONT); w, d = x1 - x0, y1 - y0; bb = (x0, y0, x1, y1)
    paintas(wc); walls(mbf(fm), x0, y0, x1, y1, 0, H_)
    if r.random() < ptile:
        rh = min(w, d) * r.uniform(0.18, 0.30); tc = jit(r.choice(TILEC), r, 0.09)
        paintas(tuple(min(1, v * 1.06) for v in wc)); ring(mbf(WALLP), x0, y0, x1, y1, H_ - 0.7, H_ - 0.2, 0.3, 0.35)   # saçak silmesi
        if len(D) > 6: q = random.Random(int(x0 * 97 + y0 * 31)); f = q.uniform(0.9, 1.1); tc = tuple(v * f for v in q.choices(D[6], (3, 2, 2, 3, 2, 3, 2, 3, 3, 2, 2, 1))[0])
        if r.random() < 0.45: paintas(tc); hip(mbf(TILEX if w >= d else TILEY), x0 - 0.55, y0 - 0.55, x1 + 0.55, y1 + 0.55, H_, rh, min(w, d) * 0.5)
        else: gable(x0, y0, x1, y1, H_, rh, wc, tc)
        paintas(jit((0.66, 0.50, 0.42), r))
        for _ in range(r.randint(1, 3)):
            a, b = r.uniform(x0 + 1, x1 - 2), r.uniform(y0 + 1, y1 - 2); dbox(mbf(WALLP), a, b, a + 1.0, b + 0.8, H_, H_ + rh + r.uniform(0.6, 1.4))
        paintas()
    else:
        paintas(jit(r.choice(D[1]), r)); up(mbf(ROOFP), x0, y0, x1, y1, H_); paintas(tuple(min(1, v * 1.04) for v in wc))
        ring(mbf(WALLP), x0, y0, x1, y1, H_ - 0.5, H_ + r.uniform(0.6, 1.3), 0.35, r.choice((0.12, 0.3, 0.45)))
        if sx or sy: ring(mbf(WALLP), x0, y0, x1, y1, 3.35, 3.65, 0.3, 0.22)   # zemin kat silmesi
        paintas()
        if r.random() < 0.35 and min(w, d) > 9:   # çekme kat
            i = 2.4; paintas(jit(wc, r)); dbox(mbf(fm), x0 + 0.4, y0 + 0.4, x1 - i, y1 - i, H_, H_ + 3.2, False); paintas(jit(r.choice(FLATC), r)); up(mbf(ROOFP), x0 + 0.2, y0 + 0.2, x1 - i + 0.4, y1 - i + 0.4, H_ + 3.2); paintas()
            roofkit(x0 + 1, y0 + 1, x1 - i, y1 - i, H_ + 3.2, r, wc)
        else: roofkit(x0, y0, x1, y1, H_, r, wc)
    bal = r.random(); am = r.choice(AWNC)
    for face, on, A0, L_ in (('y', sy, x0, w), ('x', sx, y0, d)):
        if not on: continue
        if bal < 0.65:
            for f in range(1, fl):
                spans = [(A0 + 1.0, A0 + L_ - 1.0)] if bal < 0.25 else [(A0 + L_ * k - 1.5, A0 + L_ * k + 1.5) for k in ((0.27, 0.73) if L_ > 9 else (0.5,))]
                for a, b in spans:
                    paintas(tuple(v * 0.92 for v in wc)); fbx(face, bb, mbf(WALLP), a, b, 0, 1.1, f * 3.2 + 0.2, f * 3.2 + 0.45); paintas()
                    fbx(face, bb, mbf(RAIL), a, b, 1.0, 1.08, f * 3.2 + 0.45, f * 3.2 + 1.3, False)
                    if r.random() < 0.12: fbx(face, bb, mbf(am), a, b, 0, 1.3, f * 3.2 + 2.5, f * 3.2 + 2.65)
        if r.random() < 0.6: fbx(face, bb, mbf(am), A0 + 0.8, A0 + L_ - 0.8, 0, 1.9, 3.0, 3.2)

def urban(x0, y0, x1, y1, H_, seed, gap=0.0, cut2=True, pah=0):
    """Taban alanını parsellere böler: çevrede bitişik binalar, içte avlu. Doku mahalleye göre değişir (DIST)."""
    r = random.Random(seed); mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    if not onscr(mx, my, 0, 420): return
    if cut2 and max(x1 - x0, y1 - y0) > 70 and r.random() < 0.5:   # yan sokak / çıkmaz
        t, g = r.uniform(0.34, 0.66), r.uniform(2.6, 3.6)
        if x1 - x0 > y1 - y0: q = x0 + (x1 - x0) * t; A, B, G = (x0, y0, q - g, y1), (q + g, y0, x1, y1), (q - g, y0, q + g, y1)
        else: q = y0 + (y1 - y0) * t; A, B, G = (x0, y0, x1, q - g), (x0, q + g, x1, y1), (x0, q - g, x1, q + g)
        up(mbf(PAVEB if r.random() < 0.5 else PARKL, True), *G, 0.08); urban(*A, H_, seed + 1, gap, False); urban(*B, max(9, H_ * r.choice((0.75, 1, 1.25))), seed + 2, gap, False); return
    n_ = math.sin(mx * 0.0043 + 1.3) + math.sin(my * 0.0051 - 0.4) + 0.5 * math.sin((mx - my) * 0.0032) + r.uniform(-0.55, 0.55)
    D = DIST[3 if H_ > 34 else 0 if n_ > 0.55 else 2 if n_ > -0.15 else 3 if n_ > -0.75 else 1]
    pw, depth = D[3] * r.uniform(0.85, 1.2) * (1.35 if H_ > 30 else 1), D[4] * r.uniform(0.85, 1.2); ptile = D[2] if H_ < 30 else 0.08; gap *= r.uniform(0.3, 1.7)
    base = max(2, round(H_ / 3.2) + D[5]); ch = r.uniform(4.5, 7) if D is not DIST[2] and H_ > 10.6 and r.random() < 0.75 else 0
    def cut(a, b, c, e):
        w, d = c - a, e - b
        if max(w, d) > pw * r.uniform(1.15, 1.95):
            t = r.uniform(0.34, 0.66)
            if w > d: cut(a, b, a + w * t, e); cut(a + w * t, b, c, e)
            else: cut(a, b, c, b + d * t); cut(a, b + d * t, c, e)
            return
        cx, cy = (a + c) / 2, (b + e) / 2; ed = min(cx - x0, x1 - cx, cy - y0, y1 - cy)
        if ed > depth or r.random() < gap: yard(a, b, c, e, r); return
        X_, Y_ = c > x1 - 0.1 or a < x0 + 0.1, e > y1 - 0.1 or b < y0 + 0.1
        fl = max(2, base + r.choice((-2, -1, -1, 0, 0, 0, 1, 1, 2)) + (r.choice((-3, 0, 2, 4)) if base > 9 else 0))
        q = r.random()
        if q < 0.05: fl = r.choice((1, 1, 2))
        elif q > 0.965: fl = max(fl, r.randint(8, 10))
        if ch and X_ and Y_ and min(w, d) > ch + 5: corner(a, b, c, e, max(3, fl + 1), r, ch, 1 if c > x1 - 0.1 else -1, 1 if e > y1 - 0.1 else -1, D); return
        s = r.uniform(0, 1.8) if gap else r.choice((0, 0, 0, 0.7)); t = r.uniform(0, 1.8) if gap else r.choice((0, 0, 0, 0.7))   # cephe hattı kırıkları
        parcel(a, b, c - s, e - t, fl, r, ptile, x1 - c < 1.0 or s > 1.1, y1 - e < 1.0 or t > 1.1, D)
    if pah:   # Eixample: blok ölçeğinde pahlı dört köşe, önünde küçük köşe meydanı
        g = pah + r.uniform(5.5, 8.5)
        for gx in (-1, 1):
            for gy in (-1, 1):
                X, Y = (x1 if gx > 0 else x0), (y1 if gy > 0 else y0); a, b, c, e = min(X, X - gx * g), min(Y, Y - gy * g), max(X, X - gx * g), max(Y, Y - gy * g)
                corner(a, b, c, e, max(3, base + r.choice((0, 0, 1))), r, pah, gx, gy, D); kose(X, Y, gx, gy, pah, r)
        for q in ((x0 + g, y0, x1 - g, y0 + g), (x0 + g, y1 - g, x1 - g, y1), (x0, y0 + g, x1, y1 - g)): cut(*q)
        return
    cut(x0, y0, x1, y1)

def kose(X, Y, gx, gy, ch, r):
    """Pahın önündeki üçgen meydan: ayrı döşeme, bir-iki ağaç, bank, bazen büfe ya da kafe."""
    Q = lambda a, b: (X - gx * a, Y - gy * b); mbf(r.choice((PAVEB, PAVES[1])), True).add([(*q, 0.08) for q in (Q(-5, -5), Q(ch, -5), Q(ch, 0), Q(0, ch), Q(-5, ch))], out=(0, 0, 1))
    sp = r.choice(('plane', 'plane', 'acacia', 'pine', 'slim'))
    for a, b in r.choice((((3, 3),), ((1.5, 6.5), (6.5, 1.5)), ((2, 2), (0, 8.5), (8.5, 0)))): COURT.append((*Q(a, b), r.uniform(2.8, 4.6), sp))
    if r.random() < 0.5: (a, b) = Q(1, 11); dbox(mbf(WALLP), a - 1.2, b - 1.2, a + 1.2, b + 1.2, 0, 2.6); dbox(mbf(r.choice(AWNC)), a - 1.8, b - 1.8, a + 1.8, b + 1.8, 2.6, 2.8)
    for k in range(r.choice((0, 3, 4))): (a, b) = Q(9.5 - k * 2.6, 2.0 + k * 2.6); dbox(mbf(AWNC[k % 4]), a - 1.0, b - 1.0, a + 1.0, b + 1.0, 2.2, 2.35)

LAMPS = [(o['x'], o['y']) for o in S['objs'] if o['k'] == 'p']
def oldtown(x0, y0, x1, y1, seed):
    """Eski şehir: özyineli bölünen küçük adalar, dar ara sokaklar, düzensiz meydanlar. warp ile bükülür: tabanlar ve mahyalar 5-20 derece döner."""
    r = random.Random(seed); D = (*DIST[0], ESKIC); T = XF[0]; n = 14
    for i in range(n):
        for j in range(n): a, b, c, e = x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * j / n, x0 + (x1 - x0) * (i + 1) / n, y0 + (y1 - y0) * (j + 1) / n; up(mbf(PAVES[1], True), a, b, c, e, 0.065)
    sq = [(r.uniform(x0 + 40, x1 - 40), r.uniform(y0 + 30, y1 - 30)) for _ in range(max(2, int((x1 - x0) * (y1 - y0) / 16000)))]
    def isle(X0, Y0, X1, Y1):
        cx, cy = (X0 + X1) / 2, (Y0 + Y1) / 2
        if any(X0 <= a <= X1 and Y0 <= b <= Y1 for a, b in sq):   # meydan: çeşme, birkaç ağaç, kafe tenteleri
            up(mbf(PAVEB, True), X0 - 1, Y0 - 1, X1 + 1, Y1 + 1, 0.075); cyl(mbf(WALLP), cx, cy, 1.6, 0, 1.0, 10); cyl(mbf(WALLP), cx, cy, 0.5, 1.0, 2.6, 8); sp = r.choice(('plane', 'pine', 'acacia'))
            COURT.extend((r.uniform(X0 + 2, X1 - 2), r.uniform(Y0 + 2, Y1 - 2), r.uniform(2.6, 5.4), sp) for _ in range(r.randint(3, 6)))
            for _ in range(r.randint(2, 5)): a, b = r.uniform(X0 + 2, X1 - 3), r.uniform(Y0 + 1, Y1 - 3); dbox(mbf(r.choice(AWNC)), a, b, a + 2.2, b + 2.2, 2.2, 2.35)
            return
        pw, base = r.uniform(8.5, 12.5), r.choice((2, 2, 3, 3, 4))
        def cut(a, b, c, e):
            w, d = c - a, e - b
            if max(w, d) > pw * r.uniform(1.1, 1.8):
                t = r.uniform(0.32, 0.68)
                if w > d: cut(a, b, a + w * t, e); cut(a + w * t, b, c, e)
                else: cut(a, b, c, b + d * t); cut(a, b + d * t, c, e)
                return
            q = [T(a, b), T(c, b), T(c, e), T(a, e)]; lo = [min(v[k] for v in q) - 2 for k in (0, 1)]; hi = [max(v[k] for v in q) + 2 for k in (0, 1)]
            if any(lo[0] < u < hi[0] and lo[1] < v < hi[1] for u, v in LAMPS): COURT.append(((a + c) / 2, (b + e) / 2, 3.0, 'young')); return
            if min(a - X0, X1 - c, b - Y0, Y1 - e) > 5 or r.random() < 0.09: yard(a, b, c, e, r); return
            parcel(a, b, c - r.choice((0, 0, 0.6, 1.4)), e - r.choice((0, 0, 0.6, 1.4)), max(1, base + r.choice((-1, 0, 0, 0, 1))), r, 0.80, r.random() < 0.5 or X1 - c < 1, Y1 - e < 1, D)
        cut(X0, Y0, X1, Y1)
    def split(a, b, c, e, lv):
        w, d = c - a, e - b
        if max(w, d) > r.uniform(34, 56):
            t, g = r.uniform(0.34, 0.66), r.uniform(1.9, 3.3) if lv else 3.6
            if w > d: q = a + w * t; split(a, b, q - g, e, lv + 1); split(q + g, b, c, e, lv + 1)
            else: q = b + d * t; split(a, b, c, q - g, lv + 1); split(a, q + g, c, e, lv + 1)
        else: isle(a, b, c, e)
    split(x0, y0, x1, y1, 0)
def bend(x0, y0, x1, y1, seed):   # kenarda sıfırlanan düzgün bükülme (yollar yerinde kalır)
    r = random.Random(seed); (p1, p2, p3, p4), (l1, l2) = [r.uniform(0, 6.28) for _ in range(4)], [r.uniform(105, 135) for _ in range(2)]
    def f(x, y):
        t = max(0.0, min(1.0, min(x - x0, x1 - x, y - y0, y1 - y) / 26)); t = t * t * (3 - 2 * t)
        return x + 6.6 * t * math.sin(6.283 * y / l1 + p1 + 0.7 * math.sin(x / 47 + p3)), y + 6.6 * t * math.sin(6.283 * x / l2 + p2 + 0.7 * math.sin(y / 53 + p4))
    return f
BVX = lambda y: 1552 + (y - 1726) * 0.488   # çapraz yaya bulvarı ekseni (y eksenine 26 derece), 113 ve 126. bloklardan geçer
def bulvar():
    r = random.Random(2626); hw = 16.5; ya, yb = 1726, 2002
    P = lambda y0, y1, o0, o1, z, m_: mbf(m_, True).add([(BVX(y0) + o0, y0, z), (BVX(y0) + o1, y0, z), (BVX(y1) + o1, y1, z), (BVX(y1) + o0, y1, z)], out=(0, 0, 1))
    for y0, y1, w0, e1 in ((1726, 1842, 1534, 1698), (1870, 2002, 1506, 1698)):
        up(mbf(PAVES[1], True), w0, y0, e1, y1, 0.061)
        P(y0, y1, -hw, min(hw, e1 - BVX(y1)), 0.075, PAVEB); P(y0, y1, -8.5, 8.5, 0.085, PAVE)
        n = round((y1 - y0 - 6) / 30); s_ = (y1 - y0 - 7.5) / n
        for k in range(n):
            a, b = y0 + 4.5 + k * s_, y0 + 4.5 + (k + 1) * s_; m = (a + b) / 2; xw, xe = w0 + 4.5, e1 - 4.5; Hs = r.choice((9, 11, 13)) if y0 < 1800 else r.choice((7.5, 9, 10))
            if BVX(a) - hw - xw > 9: L_ = BVX(m) - hw; warp(lambda x, y, L_=L_: (xw + (x - xw) * (BVX(y) - hw - xw) / (L_ - xw), y), urban, xw, a, L_, b, Hs, 7000 + k + y0, 0.10, False)
            else: COURT.extend((r.uniform(xw, xw + 9), r.uniform(a, b), r.uniform(2.6, 4.4), 'slim') for _ in range(3))
            if xe - BVX(b) - hw > 9: L_ = BVX(m) + hw; warp(lambda x, y, L_=L_: (xe - (xe - x) * (xe - BVX(y) - hw) / (xe - L_), y), urban, L_, a, xe, b, Hs, 7500 + k + y0, 0.10, False)
            else: COURT.extend((r.uniform(xe - 9, xe), r.uniform(a, b), r.uniform(2.6, 4.4), 'acacia') for _ in range(3))
        for sg in (-1, 1):   # iki sıra ağaç: çınar ağırlıklı, boşluklu
            y = y0 + 3
            while y < y1 - 2:
                if r.random() < 0.86: COURT.append((BVX(y) + sg * 10.5 + r.uniform(-0.8, 0.8), y, r.uniform(2.1, 3.3), 'plane' if r.random() < 0.7 else 'slim'))
                y += r.uniform(6, 12)
        for _ in range(int((y1 - y0) / 7)):
            y, q = r.uniform(y0 + 6, y1 - 6), r.choice((-1, 1)); x = BVX(y) + q * r.uniform(5.5, 8); dbox(mbf(r.choice(AWNC)), x - 1.1, y - 1.1, x + 1.1, y + 1.1, 2.2, 2.35)
        for k in range(int((y1 - y0) / 12)): P(y0 + 5 + k * 12, y0 + 6.4 + k * 12, -8.5, 8.5, 0.09, PAVEB)   # enine tuğla bantlar
    P(1697, ya, -hw, hw, 0.075, PAVEB); P(1697, ya, -8.5, 8.5, 0.085, PAVE)   # meydana bağlanan ağız (arada yol yok, yeşil şerit)
    for y, w in ((1856, 7),):   # araç yolunu kestiği yerde geniş yaya geçidi
        x = BVX(y); up(mbf(ROAD, True), x - w - 1, y - RW, x + w + 1, y + RW, 0.135)
        for k in range(5): up(mbf(LINEW, True), x - w, y - RW + 1.2 + k * 3.5, x + w, y - RW + 3.0 + k * 3.5, 0.15)

APTC = [(0.86, 0.84, 0.80), (0.84, 0.78, 0.68), (0.72, 0.70, 0.67), (0.78, 0.62, 0.46), (0.62, 0.44, 0.35), (0.70, 0.70, 0.62), (0.80, 0.69, 0.60), (0.66, 0.65, 0.61), (0.83, 0.75, 0.58), (0.66, 0.54, 0.46)]
def amass(x0, y0, x1, y1, z0, nf, fm, wc, tc, bs, blind, r, roof=True, kose_=True):
    """Apartman kütlesi. bs: 0 sürekli şerit, 1 tek tek, 2 köşe, 3 loca, 4 kapatılmış cam balkon, 5 karma, 6 yok. blind: sağır cephe ('x', 'y' ya da None). tc: balkon/silme rengi."""
    p, fh = fm['pitch'], fm['fh']; z1 = z0 + nf * fh; bb = (x0, y0, x1, y1); f0 = 1 if z0 < 1 else 0
    paintas(wc); walls(mbf(fm), x0, y0, x1, y1, z0, z1)
    if roof:
        paintas(jit(r.choice(FLATC), r)); up(mbf(ROOFP), x0, y0, x1, y1, z1); paintas(tc); ring(mbf(WALLP), x0, y0, x1, y1, z1 - 0.5, z1 + r.uniform(0.7, 1.4), 0.35, r.choice((0.1, 0.3, 0.6)))
        roofkit(x0 + 0.4, y0 + 0.4, x1 - 0.4, y1 - 0.4, z1, r, wc)
    slab = lambda face, a, b, z, o=1.35: (paintas(tc), fbx(face, bb, mbf(WALLP), a, b, 0, o, z - 0.1, z + 0.15))
    def bal(face, a, b, z, o=1.35, solid=False):
        slab(face, a, b, z, o); paintas(tc if solid else None); fbx(face, bb, mbf(WALLP if solid else RAIL), a, b, o - 0.09, o, z + 0.15, z + 1.05, False)
    sol = r.random() < 0.45
    for face, A0, L_ in (('y', x0, x1 - x0), ('x', y0, y1 - y0)):
        n = max(1, round(L_ / p)); q = L_ / n
        if face == blind:   # sağır yan duvar: yalnız küçük servis pencereleri
            paintas(jit(wc, r, 0.03)); fbx(face, bb, mbf(WALLP), A0, A0 + L_, 0, 0.12, z0, z1, False); paintas(); k = A0 + L_ * r.choice((0.3, 0.5, 0.7))
            if r.random() < 0.7: [fbx(face, bb, mbf(RAIL), k - 0.5, k + 0.5, 0.12, 0.16, z0 + f * fh + 1.2, z0 + f * fh + 2.1, False) for f in range(f0, nf)]
            continue
        cols = [k for k in range(n) if r.random() < 0.55] or [0]
        for f in range(f0, nf):
            z = z0 + f * fh + 0.1
            if bs == 0: bal(face, A0 + 0.3, A0 + L_ + (1.35 if face == 'y' and kose_ else 0), z, 1.35, sol)
            elif bs == 1: [bal(face, A0 + k * q + q * 0.12, A0 + k * q + q * 0.88, z, 1.1, sol) for k in range(n) if (k + (f if sol else 0)) % 2 == 0]
            elif bs == 2: bal(face, A0 + L_ - max(4.5, L_ * 0.3), A0 + L_ + (1.6 if face == 'y' and kose_ else 0), z, 1.6, sol); L_ > 18 and bal(face, A0 + 0.3, A0 + 4.2, z, 1.1, sol)
            elif bs == 3: slab(face, A0, A0 + L_, z, 1.5); sol and bal(face, A0 + 0.2, A0 + L_ - 0.2, z, 1.4)
            elif bs in (4, 5):
                for k in cols:
                    a, b = A0 + k * q + 0.15, A0 + (k + 1) * q - 0.15
                    if r.random() < (0.72 if bs == 4 else 0.35): paintas(jit(tc, r, 0.08)); fbx(face, bb, mbf(GLZB), a, b, 0, 1.4, z, z + fh - 0.25)
                    else: bal(face, a, b, z, 1.4, r.random() < 0.4)
        if bs == 3: paintas(tc); [fbx(face, bb, mbf(WALLP), A0 + k * q * 2 - 0.22, A0 + k * q * 2 + 0.22, 0, 1.6, z0 + f0 * fh, z1) for k in range(int(n / 2 + 0.01) + 1)]
    paintas()
def apt(x0, y0, x1, y1, H_, seed, t, bs, fm, wc):
    """Yüksek konut: t = 0 ince levha, 1 nokta blok, 2 kademeli, 3 L plan, 4 çekme katlı ada, 5 ikiz blok, 6 avlulu U."""
    r = random.Random(seed); w, d = x1 - x0, y1 - y0; fh = fm['fh']; n = max(8, round(H_ / fh)); wc = jit(wc, r); tc = r.choice((tuple(min(1, v * 1.12) for v in wc), (0.86, 0.85, 0.82), tuple(v * 0.72 for v in wc)))
    A = lambda a, b, c, e, z0, nf, bs_=bs, bl=None, roof=True, ks=True: amass(a, b, c, e, z0, nf, fm, wc, tc, bs_, bl, r, roof, ks)
    up(mbf(r.choice((GARD, PAVES[1], PAVES[3])), True), x0, y0, x1, y1, 0.075); COURT.extend((r.uniform(x0 + 2, x1 - 2), r.uniform(y0 + 2, y1 - 2), r.uniform(2.6, 5.4), None) for _ in range(16))
    if t == 0:   # levha: arkada, önü bahçe
        k = r.uniform(13, 15.5)
        if w > d or (w == d and seed % 2): b = y0 + (d - k) * r.uniform(0.1, 0.5); A(x0, b, x1, b + k, 0, round(n * 1.15), bs, 'x')
        else: a = x0 + (w - k) * r.uniform(0.1, 0.5); A(a, y0, a + k, y1, 0, round(n * 1.15), bs, 'y')
    elif t == 1:   # nokta: haç plan, köşeler boşaltılmış
        k = min(w, d, 34) * 0.76; g = k * 0.2; cx, cy = x0 + w * 0.48, y0 + d * 0.48; N_ = round(n * 1.3); A(cx - k / 2, cy - k / 2 + g, cx + k / 2, cy + k / 2 - g, 0, N_, bs); A(cx - k / 2 + g, cy - k / 2, cx + k / 2 - g, cy + k / 2, 0, N_ + 1, bs)
    elif t == 2:   # kademeli: kameraya doğru alçalan teraslar
        m = 4; ax = w > d or (w == d and seed % 2)
        for k in range(m):
            q = [x0 + w * k / m, y0 + 4, x0 + w * (k + 1) / m, y1 - 6] if ax else [x0 + 4, y0 + d * k / m, x1 - 6, y0 + d * (k + 1) / m]; nf = max(3, round(n * (1.2, 0.92, 0.64, 0.36)[k])); A(*q, 0, nf, bs, None, True, not ax or k == m - 1)
            z = nf * fh; up(mbf(ROOFG), q[0] + 1.2, q[1] + 1.2, q[2] - 1.2, q[3] - 1.2, z + 0.05) if k and r.random() < 0.6 else None
    elif t == 3:   # L: iki kol ayrı yükseklikte
        k = r.uniform(14, 17); A(x0, y0, x1, y0 + k, 0, n, bs, 'x' if r.random() < 0.6 else None); A(x0, y0 + k, x0 + k, y1, 0, round(n * r.choice((0.7, 1.25))), (bs + 3) % 7, 'y' if r.random() < 0.5 else None)
    elif t == 4:   # ada: üstte iki kez geri çekilen katlar
        i = r.uniform(3, 6); m = max(5, n - 4); A(x0 + i, y0 + i, x1 - i, y1 - i, 0, m, bs, None, False); paintas(jit(r.choice(FLATC), r)); up(mbf(ROOFP), x0 + i, y0 + i, x1 - i, y1 - i, m * fh)
        A(x0 + i + 3, y0 + i + 3, x1 - i - 3.4, y1 - i - 3.4, m * fh, 2, 0); A(x0 + i + 7, y0 + i + 7, x1 - i - 8, y1 - i - 8, (m + 2) * fh, 2, 6)
    elif t == 5:   # ikiz: alçak dükkân tabanı üstünde kaydırılmış iki kütle
        paintas(wc); walls(mbf(MASON[1]), x0 + 1, y0 + 1, x1 - 1, y1 - 1, 0, 6.4); paintas(jit(r.choice(FLATC), r)); up(mbf(ROOFP), x0 + 1, y0 + 1, x1 - 1, y1 - 1, 6.4); paintas(); roofkit(x0 + 2, y0 + 2, x1 - 2, y1 - 2, 6.4, r, wc, 0.5)
        z = 2 * fh; k = 0.36; A(x0 + 2, y0 + 2, x0 + 2 + w * 0.62, y0 + 2 + d * k, z, n - 1, bs, 'x'); A(x0 + w * 0.34, y1 - 2 - d * k, x1 - 2, y1 - 2, z, round(n * 0.78), bs, None)
    else:   # U: avlu kameraya açık
        k = min(15, w * 0.31); A(x0, y0, x1, y0 + 13, 0, n, bs); A(x0, y0 + 13, x0 + k, y1, 0, n - 1, bs, 'y'); A(x1 - k, y0 + 13, x1, y1, 0, n - 2, (bs + 1) % 6)

def hall(x0, y0, x1, y1, z, seed):
    """Alçak büyük yapı: kapalıçarşı/atölye gibi yan yana beşik çatılar."""
    r = random.Random(seed); n = max(2, round((y1 - y0) / 11)); s = (y1 - y0) / n; wc = jit(r.choice(WALLC), r); tl = r.random() < 0.6
    paintas(wc); walls(mbf(MASON[1]), x0, y0, x1, y1, 0, z)
    for k in range(n):
        a = y0 + k * s; paintas(wc)
        for xx, o in ((x1, 1), (x0, -1)): mbf(WALLP).add([(xx, a, z), (xx, a + s, z), (xx, a + s / 2, z + 2.6)], out=(o, 0, 0))
        paintas(jit(r.choice(TILEC) if tl else r.choice(FLATC[3:6]), r, 0.07)); mr = mbf(TILEX if tl else ROOFP)
        for yy, o in ((a + s, 1), (a, -1)): mr.add([(x0 - 0.4, yy, z), (x1 + 0.4, yy, z), (x1 + 0.4, a + s / 2, z + 2.6), (x0 - 0.4, a + s / 2, z + 2.6)], out=(0, o, 1))
        paintas()
        for _ in range(int((x1 - x0) / 13)):
            b = r.uniform(x0 + 2, x1 - 5)
            if r.random() < 0.6: mbf(PANEL if r.random() < 0.4 else EQ2).add([(b, a + s * 0.86, z + 0.85), (b + 3, a + s * 0.86, z + 0.85), (b + 3, a + s * 0.62, z + 2.1), (b, a + s * 0.62, z + 2.1)], out=(0, 1, 1))
            else: dbox(mbf(EQUIP), b, a + s * 0.45, b + 1.2, a + s * 0.55, z + 2.2, z + 3.6)
    ring(mbf(WALLP), x0, y0, x1, y1, z - 0.4, z + 0.3, 0.4, 0.2)

def cylf(mb, cx, cy, r, z0, z1, n=40, a0=0.0):   # silindir cephe, dikişsiz UV
    p, q = getattr(mb, 'fit', None) or (1, 1); U = max(4, round(2 * math.pi * r / p)) * p
    for k in range(n):
        a, b = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        mb.add([(cx + r * math.cos(a), cy + r * math.sin(a), z0), (cx + r * math.cos(b), cy + r * math.sin(b), z0), (cx + r * math.cos(b), cy + r * math.sin(b), z1), (cx + r * math.cos(a), cy + r * math.sin(a), z1)], out=(math.cos((a + b) / 2), math.sin((a + b) / 2), 0), uv=[(U * k / n, z0), (U * (k + 1) / n, z0), (U * (k + 1) / n, z1), (U * k / n, z1)])
def relief(fm, x0, y0, x1, y1, z0, z1, wc):
    """Kule cephesine gerçek çıkıntı: düşey ayaklar ('rib'), kat silmeleri ('band'), ince kayıtlar ('cw')."""
    st, p, q = fm['st'], fm['pitch'], fm['fh']; m_ = mbf(WALLP); paintas(wc)
    if st == 'band':
        z = z0 + q
        while z < z1 - 1: ring(m_, x0, y0, x1, y1, z - 0.25, z + 0.35, 0.3, 0.42); z += q
    else:
        t, o = (0.34, 0.5) if st == 'rib' else (0.12, 0.26); step = p * (1 if st == 'rib' else 2)
        for face, A, L_ in (('y', x0, x1 - x0), ('x', y0, y1 - y0)):
            n = max(1, round(L_ / p)); s_ = L_ / n * (step / p)
            for k in range(int(L_ / s_ + 0.01) + 1): fbx(face, (x0, y0, x1, y1), m_, A + k * s_ - t, A + k * s_ + t, 0, o, z0, z1)
    paintas()
def crown(x0, y0, x1, y1, z, wc, r):
    """Kule tepesi: geri çekilmiş teknik kat, panjur, perde duvar, soğutma kuleleri, vinç kolu, anten."""
    w, d = x1 - x0, y1 - y0; ring(mbf(CONCB), x0, y0, x1, y1, z - 0.5, z + r.uniform(1.4, 3.6), 0.45, 0.3)
    i = min(w, d) * r.uniform(0.16, 0.24); a, b, c, e = x0 + i, y0 + i, x1 - i, y1 - i; h = r.uniform(4, 8)
    paintas(wc); dbox(mbf(LOUV), a, b, c, e, z, z + h, False); up(mbf(ROOF), a, b, c, e, z + h); ring(mbf(WALLP), a, b, c, e, z + h - 0.7, z + h + 0.9, 0.4, 0.2); paintas()
    for k in range(int((c - a) // 4.5)):
        q = a + 2.2 + k * 4.5
        if q < c - 2: cyl(mbf(EQUIP), q, b + (e - b) * 0.7, 1.5, z + h, z + h + 1.9, 12); cyl(mbf(DMET), q, b + (e - b) * 0.7, 1.1, z + h + 1.9, z + h + 2.0, 12)
    roofkit(a, b, c, b + (e - b) * 0.55, z + h, r, (0.6, 0.6, 0.58)); roofkit(x0 + 0.6, y0 + 0.6, x1 - 0.6, y0 + i, z, r); roofkit(x0 + 0.6, e, x1 - 0.6, y1 - 0.6, z, r)
    k = r.uniform(0.2, 0.8); beam(mbf(EQ2), (a + w * 0.3 * k, e, z + h + 1), (a + w * 0.3 * k + 2, y1 + 1.6, z + h + 4), 0.45)
    if r.random() < 0.6: beam(mbf(EQUIP), ((a + c) / 2, (b + e) / 2, z + h), ((a + c) / 2, (b + e) / 2, z + h + r.uniform(8, 18)), 0.35)
def bdetail(x0, y0, x1, y1, z0, z1, cool, sty, dr, ground=True, top=True):
    if MED:   # kule: ince korniş, parapet, yoğun teknik çatı
        if min(x1 - x0, y1 - y0) < 6 or not onscr((x0 + x1) / 2, (y0 + y1) / 2, z1): return
        if min(x1 - x0, y1 - y0) > 16 and z1 > 40 and top: crown(x0, y0, x1, y1, z1, (0.60, 0.58, 0.54), dr); return
        ring(mbf(CONCB), x0, y0, x1, y1, z1 - 0.6, z1 + 1.3, 0.45, 0.15)
        if top: roofkit(x0 + 1, y0 + 1, x1 - 1, y1 - 1, z1, dr, (0.62, 0.61, 0.58), 1.1)
        return
    w, d, BH = x1 - x0, y1 - y0, z1 - z0
    if w < 8 or d < 8 or BH < 8 or not onscr((x0 + x1) / 2, (y0 + y1) / 2, z1): return
    bb = (x0, y0, x1, y1); bm = mbf(CONCB if cool else TRIM)
    ring(bm, x0, y0, x1, y1, z1 - 0.8, z1 + 0.05, 0.8, 0.35)               # korniş
    ring(mbf(CONCB), x0, y0, x1, y1, z1, z1 + 1.0, 0.45)                    # parapet
    if ground and z0 < 0.5: ring(mbf(CONCB), x0, y0, x1, y1, 0, 1.3, 0.6, 0.25)   # kaide
    step = 4 if cool else 1
    zz = z0 + 3.6 * step
    while zz < z1 - 3.0:
        ring(bm, x0, y0, x1, y1, zz - 0.2, zz + 0.25, 0.6, 0.2 if cool else 0.12); zz += 3.6 * step
    if cool and sty % 7 in (0, 1, 2, 5):   # dikey kanatlar
        for face, Ld, A0 in (('y', w, x0), ('x', d, y0)):
            sp = max(5.0, Ld / max(1, int(Ld / 6.5)))
            a = A0 + sp / 2
            while a < A0 + Ld:
                fbx(face, bb, mbf(FINM), a - 0.22, a + 0.22, -0.05, 0.5, max(z0, 4.5) if ground else z0, z1 - 0.8); a += sp
    if not cool:   # balkonlar
        for face, Ld, A0 in (('y', w, x0), ('x', d, y0)):
            nb = int((Ld - 4) // 6.2)
            for k in range(nb):
                c = A0 + Ld * (k + 0.5) / nb; fz = max(z0, 3.6) + 3.6
                while fz < z1 - 3.4:
                    if dr.random() > 0.22:
                        fbx(face, bb, mbf(CONCB), c - 1.5, c + 1.5, -0.05, 1.5, fz, fz + 0.3)
                        fbx(face, bb, mbf(DG), c - 1.5, c + 1.5, 1.3, 1.45, fz + 0.3, fz + 1.3)
                        fbx(face, bb, mbf(DG), c - 1.5, c - 1.35, -0.05, 1.45, fz + 0.3, fz + 1.3)
                        fbx(face, bb, mbf(DG), c + 1.35, c + 1.5, -0.05, 1.45, fz + 0.3, fz + 1.3)
                    fz += 3.6
    if ground and z0 < 0.5:   # giriş: cam kapı + saçak
        for face, Ld, A0 in (('y', w, x0), ('x', d, y0)):
            if Ld < 18: continue
            c = A0 + Ld * dr.uniform(0.3, 0.7); am = AWNC[dr.randrange(4)]
            fbx(face, bb, mbf(DG), c - 2.3, c + 2.3, -0.05, 0.2, 0.3, 3.5)
            fbx(face, bb, mbf(FINM), c - 2.5, c + 2.5, -0.05, 0.3, 3.5, 3.8)
            fbx(face, bb, mbf(am), c - 3.6, c + 3.6, -0.05, 2.6, 3.9, 4.2)
            for sgn in (-1, 1): fbx(face, bb, mbf(FINM), c + sgn * 3.4 - 0.15, c + sgn * 3.4 + 0.15, 2.3, 2.6, 0.3, 3.9)
    if top and w > 14 and d > 14:   # çatı: klima, merdiven kulesi
        for _ in range(dr.randint(2, 4)):
            ex, ey = dr.uniform(x0 + 2, x1 - 4), dr.uniform(y0 + 2, y1 - 4)
            dbox(mbf(EQ2), ex, ey, ex + 1.9, ey + 1.9, z1, z1 + 1.3)
            disc(mbf(DMET), ex + 0.95, ey + 0.95, 0.65, z1 + 1.32, 14)
        if dr.random() < 0.6:
            bx, by = dr.uniform(x0 + 3, x1 - 8), dr.uniform(y0 + 3, y1 - 7)
            dbox(mbf(CONCB), bx, by, bx + 4.5, by + 3.5, z1, z1 + 3.2)
            dbox(mbf(DMET), bx + 1.4, by + 3.45, bx + 2.7, by + 3.6, z1, z1 + 2.2, False)

def hdetail(x0, y0, x1, y1, z1, rh, rk, wing):
    cxm, cym = (x0 + x1) / 2, (y0 + y1) / 2
    if not onscr(cxm, cym, z1 + 8): return
    hr = random.Random(int(x0 * 11 + y0 * 5) + 77)
    w, d = x1 - x0, y1 - y0; bb = (x0, y0, x1, y1)
    nf = 2 if z1 > 5.0 else 1; fh = z1 / nf
    ring(mbf(CONCB), x0, y0, x1, y1, 0, 0.7, 0.5, 0.12)
    dface = 'y' if ((w >= d) != (hr.random() < 0.25)) else 'x'
    Ld = w if dface == 'y' else d; A0 = x0 if dface == 'y' else y0
    dc = A0 + Ld * hr.uniform(0.3, 0.7)
    shut = hr.random() < 0.45; sm = AWNC[hr.randrange(4)]
    def window(face, c, zb, ww, wh):
        fbx(face, bb, mbf(TRIM), c - ww / 2 - 0.2, c + ww / 2 + 0.2, -0.05, 0.22, zb - 0.2, zb + wh + 0.2)
        pane = litm() if (NIGHT and hr.random() < 0.4) else DG
        fbx(face, bb, mbf(pane), c - ww / 2, c + ww / 2, 0.18, 0.27, zb, zb + wh)
        fbx(face, bb, mbf(TRIM), c - 0.06, c + 0.06, 0.2, 0.32, zb, zb + wh)
        fbx(face, bb, mbf(TRIM), c - ww / 2, c + ww / 2, 0.2, 0.32, zb + wh / 2 - 0.05, zb + wh / 2 + 0.05)
        fbx(face, bb, mbf(TRIM), c - ww / 2 - 0.4, c + ww / 2 + 0.4, -0.05, 0.6, zb - 0.38, zb - 0.18)
        if shut:
            for sg in (-1, 1): fbx(face, bb, mbf(sm), c + sg * (ww / 2 + 0.55) - 0.3, c + sg * (ww / 2 + 0.55) + 0.3, -0.05, 0.2, zb - 0.1, zb + wh + 0.1)
    for face, Lf, Af in (('y', w, x0), ('x', d, y0)):
        n = max(1, int((Lf - 3) // 4.6))
        for k in range(n):
            c = Af + Lf * (k + 0.5) / n
            for f in range(nf):
                if f == 0 and face == dface and abs(c - dc) < 2.8: continue
                window(face, c, f * fh + (1.0 if f == 0 else 0.9), 1.5, 1.7)
    dm = mbf(DOORC[hr.randrange(len(DOORC))])
    fbx(dface, bb, mbf(TRIM), dc - 0.85, dc + 0.85, -0.05, 0.22, 0.3, 2.95)
    fbx(dface, bb, dm, dc - 0.65, dc + 0.65, 0.2, 0.3, 0.35, 2.75)
    fbx(dface, bb, mbf(DG), dc - 0.4, dc + 0.4, 0.28, 0.34, 1.7, 2.5)
    fbx(dface, bb, mbf(CONCB), dc - 1.6, dc + 1.6, -0.05, 1.8, 0, 0.35)
    fbx(dface, bb, mbf(TRIM), dc - 1.8, dc + 1.8, -0.05, 2.1, 3.0, 3.22)
    for sg in (-1, 1): fbx(dface, bb, mbf(TRIM), dc + sg * 1.6 - 0.1, dc + sg * 1.6 + 0.1, 1.8, 2.0, 0.35, 3.0)
    for sg in (-1, 1):   # çiçeklik
        fb = FLRC[hr.randrange(4)]; a = dc + sg * 2.6
        fbx(dface, bb, mbf(BEDC), a - 0.9, a + 0.9, -0.05, 0.9, 0, 0.4); fbx(dface, bb, mbf(fb), a - 0.8, a + 0.8, 0.05, 0.8, 0.4, 0.7)
    # çatı: mahya, baca
    if rk == 'gx':
        dbox(mbf(CONCD), x0, cym - 0.2, x1, cym + 0.2, z1 + rh - 0.05, z1 + rh + 0.25)
        bx, by = x0 + w * hr.choice((0.2, 0.8)), cym + 0.8
    elif rk == 'gy':
        dbox(mbf(CONCD), cxm - 0.2, y0, cxm + 0.2, y1, z1 + rh - 0.05, z1 + rh + 0.25)
        bx, by = cxm + 0.8, y0 + d * hr.choice((0.2, 0.8))
    else:
        bx, by = cxm - 0.7, cym - 0.7
    dbox(mbf(BRICKC), bx - 0.7, by - 0.7, bx + 0.7, by + 0.7, z1 + 0.4, z1 + rh + 1.6)
    dbox(mbf(CONCB), bx - 0.9, by - 0.9, bx + 0.9, by + 0.9, z1 + rh + 1.6, z1 + rh + 1.85)
    if wing:
        wx0, ww, wd = wing; gy = y1 + wd
        dbox(mbf(GARAGE), wx0 + ww * 0.12, gy - 0.05, wx0 + ww * 0.88, gy + 0.12, 0.1, 2.7)
        for gz in (0.8, 1.5, 2.2): dbox(mbf(CONCD), wx0 + ww * 0.12, gy + 0.1, wx0 + ww * 0.88, gy + 0.18, gz, gz + 0.07, False)
        up(mbf(DRIVE, True), wx0 + ww * 0.12, gy, wx0 + ww * 0.88, gy + 9, 0.11)
    for l in S['lots']:   # bahçe sınırı: arka kenarlarda çit-çalı, öne beyaz çit
        if l['x'] <= cxm <= l['x'] + l['w'] and l['y'] <= cym <= l['y'] + l['h']:
            lx0, ly0, lx1, ly1 = l['x'] + 0.4, l['y'] + 0.4, l['x'] + l['w'] - 0.4, l['y'] + l['h'] - 0.4
            dbox(mbf(HEDGE), lx0, ly0, lx1, ly0 + 0.9, 0, 1.4); dbox(mbf(HEDGE), lx0, ly0 + 0.9, lx0 + 0.9, ly1, 0, 1.4)
            fz = mbf(TRIM); k = lx0
            while k < lx1: dbox(fz, k, ly1 - 0.15, k + 0.2, ly1 + 0.05, 0, 0.95); k += 1.3
            k = ly0
            while k < ly1: dbox(fz, lx1 - 0.15, k, lx1 + 0.05, k + 0.2, 0, 0.95); k += 1.3
            dbox(fz, lx0, ly1 - 0.1, lx1, ly1, 0.55, 0.7); dbox(fz, lx1 - 0.1, ly0, lx1, ly1, 0.55, 0.7)
            break

_pr = random.Random(4242); _pc = []   # canlı mod: bina başına palet indeksi (ayrı akış; yakın komşulardan farklı)
for o in S['objs']:
    if o['k'] != 'b': continue
    t_ = o['tiers'][0]; c_ = ((t_['x0'] + t_['x1']) / 2, (t_['y0'] + t_['y1']) / 2)
    near = {i for (cx_, cy_, i) in _pc if (cx_ - c_[0]) ** 2 + (cy_ - c_[1]) ** 2 < 170 ** 2}
    ok = [i for i in range(len(STY if o['cool'] else MID)) if i not in near] or list(range(len(STY)))
    o['ci'] = _pr.choice(ok) if VIVID or MED else o.get('style', o['seed']); _pc.append((c_[0], c_[1], o['ci']))
OLDT = [(894, 1278, 1186, 1522), (526, 1726, 690, 2002), (1214, 1006, 1330, 1250), (1054, 2190, 1186, 2498)]   # eski şehir kümeleri (aradaki kapalı yolla birleşik)
EIX, BULV = {31, 42, 54, 68, 69, 72, 81, 85, 95, 97, 114, 115, 122, 125, 127, 136, 145}, {113, 126}   # tek seferde kurulan pahlı bloklar | bulvarın geçtiği bloklar
def bidx(x, y): return next((i for i, b in enumerate(S['blocks']) if b['x'] <= x <= b['x'] + b['w'] and b['y'] <= y <= b['y'] + b['h']), -1)
def inold(b): return any(x0 <= b['x'] < x1 and y0 <= b['y'] < y1 for x0, y0, x1, y1 in OLDT)
if not OZEL:   # başka düzen: tek bloktan taşmayan genel seçim
    _hi = {bidx((o['tiers'][0]['x0'] + o['tiers'][0]['x1']) / 2, (o['tiers'][0]['y0'] + o['tiers'][0]['y1']) / 2) for o in S['objs'] if o['k'] == 'b' and o['tiers'][-1]['z1'] >= 34}
    OLDT = [(b['x'], b['y'], b['x'] + b['w'], b['y'] + b['h']) for b in S['blocks'] if b['k'] == 'villa' and min(b['w'], b['h']) > 95][::2] * DENSE
    EIX, BULV = {i for i, b in enumerate(S['blocks']) if b['k'] == 'bld' and min(b['w'], b['h']) > 70 and i not in _hi}, set()
EIXH, _ap = {}, []
if DENSE:   # apartman türü, balkonu, cephesi, rengi: yakın komşularla aynı olmaz
    _ar = random.Random(909)
    for o in S['objs']:
        if o['k'] != 'b' or not 34 <= o['tiers'][-1]['z1'] < 62: continue
        t_ = o['tiers'][0]; c_ = ((t_['x0'] + t_['x1']) / 2, (t_['y0'] + t_['y1']) / 2); near = [q for (a, b, q) in _ap if (a - c_[0]) ** 2 + (b - c_[1]) ** 2 < 82 ** 2]
        o['ap'] = tuple(_ar.choice([i for i in range(n_) if i not in {q[j] for q in near}] or range(n_)) for j, n_ in enumerate((7, 6, len(APTF), len(APTC)))); _ap.append((*c_, o['ap']))
for o in S['objs']:
    if o['k'] == 'b':
        r2 = random.Random(o['seed'] * 7 + 3); cool = o['cool']; sty = o.get('style', o['seed'])
        tiers = o['tiers']; t0 = tiers[0]; BH = tiers[-1]['z1']
        X0, Y0, X1, Y1 = t0['x0'], t0['y0'], t0['x1'], t0['y1']; w, d = X1 - X0, Y1 - Y0
        dr = random.Random(int(o['seed'] * 13 + X0 * 7 + Y0 * 3))
        ci = o['ci']
        if DENSE and BH < 62:   # alçak/orta yapı: bitişik nizam parseller
            sd = int(o['seed'] * 31 + X0 * 3 + Y0); bi_ = bidx((X0 + X1) / 2, (Y0 + Y1) / 2)
            if bi_ in EIX: EIXH.setdefault(bi_, []).append(max(BH, 11)); continue
            if bi_ in BULV or bi_ >= 0 and inold(S['blocks'][bi_]): continue
            if 'ap' in o: apt(X0, Y0, X1, Y1, BH, sd, o['ap'][0], o['ap'][1], APTF[o['ap'][2]], APTC[o['ap'][3]]); continue
            if BH < 9.5 and w > 60 and sd % 3: hall(X0, Y0, X1, Y1, BH, sd)
            else: urban(X0, Y0, X1, Y1, max(BH, 11), sd)
            continue
        fm = facade(*(STY[ci % len(STY)] if cool or MED else MID[ci % len(MID)]))
        if MED: RELC = {facade(*q).name: tuple(v ** (1 / 2.2) * 0.98 for v in q[0]) for q in STY}
        fm2 = facade(*STY[(ci + r2.randint(1, 3)) % len(STY)])
        rmat = ROOF if cool else surf([c * 0.8 for c in o['roof']], 0.85, 0.15, 1.0, 0.5)
        kind = r2.choice([0, 0, 1, 2, 3, 4, 5, 6]) if cool else r2.choice([0, 0, 0, 2, 3, 1])
        if BH < 30 and kind in (4, 5, 6): kind = 0
        if MED and (kind == 4 or kind == 1 and BH < 100): kind = 2
        if min(w, d) < 30 and kind in (2, 3, 5, 6): kind = 0
        def box(x0, y0, x1, y1, z0, z1, f=fm, extra=True):
            if MED:
                if z0 < 0.5 and z1 > 60 and min(x1 - x0, y1 - y0) > 26:   # podyum, kule geri çekilir
                    ph = dr.choice((9.4, 13.0, 16.6)); walls(mbf(SHOP), x0, y0, x1, y1, 0, 4.5); walls(mbf(facade(*STY[3 if f['st'] == 'cw' else 1])), x0, y0, x1, y1, 4.5, ph); up(mbf(ROOFG if dr.random() < 0.4 else ROOF), x0, y0, x1, y1, ph)
                    ring(mbf(CONCB), x0, y0, x1, y1, ph - 0.5, ph + 1.1, 0.4, 0.25); ring(mbf(CONCB), x0, y0, x1, y1, 4.3, 4.9, 0.5, 0.9); roofkit(x1 - 3.4, y0, x1, y1, ph, dr) if x1 - x0 > 40 else None
                    x0 += 3.4; y0 += 3.4; x1 -= 3.4; y1 -= 3.4; z0 = ph
                walls(mbf(f), x0, y0, x1, y1, z0, z1); up(mbf(rmat), x0, y0, x1, y1, z1)
                if onscr((x0 + x1) / 2, (y0 + y1) / 2, z1): relief(f, x0, y0, x1, y1, max(z0, 5.0), z1, RELC[f.name])
                bdetail(x0, y0, x1, y1, z0, z1, cool, sty, dr, False, extra); return
            walls(mbf(f), x0, y0, x1, y1, z0, z1); up(mbf(rmat), x0, y0, x1, y1, z1)
            if extra and x1 - x0 > 12 and y1 - y0 > 12:
                for _ in range(r2.randint(1, 2)):
                    ew, eh = r2.uniform(3, 5), r2.uniform(2, 4)
                    ex, ey = r2.uniform(x0 + 3, x1 - ew - 3), r2.uniform(y0 + 3, y1 - ew - 3)
                    walls(mbf(EQUIP), ex, ey, ex + ew, ey + ew, z1, z1 + eh); up(mbf(EQUIP), ex, ey, ex + ew, ey + ew, z1 + eh)
                if not cool and r2.random() < 0.3: cyl(mbf(TANKM), (x0 + x1) / 2, (y0 + y1) / 2, 2.5, z1, z1 + 4)
            bdetail(x0, y0, x1, y1, z0, z1, cool, sty, dr, z0 < 0.5, extra)
        def cylw(mb, cx, cy, r, z0, z1, n=28):
            for k in range(n):
                a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
                xa, ya, xb, yb = cx + r * math.cos(a0), cy + r * math.sin(a0), cx + r * math.cos(a1), cy + r * math.sin(a1)
                mb.add([(xa, ya, z0), (xb, yb, z0), (xb, yb, z1), (xa, ya, z1)], out=((xa + xb) / 2 - cx, (ya + yb) / 2 - cy, 0), uv=[(r * a0, z0), (r * a1, z0), (r * a1, z1), (r * a0, z1)])
        xm, ym = X0 + w * r2.uniform(0.4, 0.6), Y0 + d * r2.uniform(0.4, 0.6)
        if kind == 1 and MED:   # silindir kule: podyum, düşey ayak ya da kat silmesi, tesisat bandı, geri çekilen tepe
            cx, cy, r = (X0 + X1) / 2, (Y0 + Y1) / 2, min(w, d) / 2 - 3.5; h1 = BH * r2.uniform(0.62, 0.8); f1 = facade(*STY[(1, 4, 3, 7)[ci % 4]]); f3 = facade(*STY[(0, 5)[ci % 2]])
            walls(mbf(SHOP), X0 + 1, Y0 + 1, X1 - 1, Y1 - 1, 0, 4.5); walls(mbf(facade(*STY[3])), X0 + 1, Y0 + 1, X1 - 1, Y1 - 1, 4.5, 11.7); up(mbf(ROOF), X0 + 1, Y0 + 1, X1 - 1, Y1 - 1, 11.7); ring(mbf(CONCB), X0 + 1, Y0 + 1, X1 - 1, Y1 - 1, 11.2, 12.8, 0.4, 0.3)
            for q in ((X0 + 1, Y0 + 1, X1 - 1, cy - r), (X0 + 1, cy + r, X1 - 1, Y1 - 1)): roofkit(*q, 11.7, dr)
            FOOTC.append((cx, cy, r))
            for f_, rr_, za, zb in ((f1, r, 11.7, h1), (f3, r * 0.80, h1, BH), (LOUV, r * 0.55, BH, BH + 7)):
                cylf(mbf(f_), cx, cy, rr_, za, zb, 48); disc(mbf(ROOF), cx, cy, rr_, zb, 48); wl_ = mbf(WALLP); paintas(RELC.get(f_.name, (0.55, 0.55, 0.53)))
                cylf(wl_, cx, cy, rr_ + 0.35, zb - 0.8, zb + 1.4, 48)
                if f_['st'] == 'rib' or f_ is f3:
                    nr = max(12, round(2 * math.pi * rr_ / f_['pitch'] / (1 if f_ is f1 else 2)))
                    for k in range(nr):
                        t = 2 * math.pi * k / nr; c, s_ = math.cos(t), math.sin(t)
                        if c + s_ > -0.25: q = 0.3 if f_ is f1 else 0.14; wl_.add([(cx + rr_ * c + 0.45 * c - q * s_, cy + rr_ * s_ + 0.45 * s_ + q * c, za), (cx + rr_ * c + 0.45 * c + q * s_, cy + rr_ * s_ + 0.45 * s_ - q * c, za), (cx + rr_ * c + 0.45 * c + q * s_, cy + rr_ * s_ + 0.45 * s_ - q * c, zb), (cx + rr_ * c + 0.45 * c - q * s_, cy + rr_ * s_ + 0.45 * s_ + q * c, zb)], out=(c, s_, 0)); [wl_.add([(cx + (rr_ + o_) * c - g * q * s_, cy + (rr_ + o_) * s_ + g * q * c, zz) for o_, zz in ((0, za), (0.45, za), (0.45, zb), (0, zb))], out=(-g * s_, g * c, 0)) for g in (-1, 1)]
                elif f_ is not LOUV:
                    zz = za + 3.6
                    while zz < zb - 2: cylf(wl_, cx, cy, rr_ + 0.42, zz - 0.25, zz + 0.4, 48); wl_.add([(cx + (rr_ + 0.42) * math.cos(6.2832 * k / 48), cy + (rr_ + 0.42) * math.sin(6.2832 * k / 48), zz + 0.4) for k in range(48)], out=(0, 0, 1)); zz += 3.6
                paintas()
            for k in range(6): t = k * 1.047 + 0.3; dbox(mbf(EQ2), cx + r * 0.68 * math.cos(t) - 1, cy + r * 0.68 * math.sin(t) - 0.8, cx + r * 0.68 * math.cos(t) + 1, cy + r * 0.68 * math.sin(t) + 0.8, BH, BH + 1.6)
            beam(mbf(EQUIP), (cx, cy, BH + 7), (cx, cy, BH + 22), 0.5); beam(mbf(EQUIP), (cx, cy, BH + 22), (cx, cy, BH + 30), 0.22)
        elif kind == 1:
            cx, cy, r = (X0 + X1) / 2, (Y0 + Y1) / 2, min(w, d) / 2 - 1.5
            h1 = BH * r2.uniform(0.55, 0.8)
            cylw(mbf(fm), cx, cy, r, 0, h1); disc(mbf(rmat), cx, cy, r, h1)
            cylw(mbf(fm2), cx, cy, r * 0.68, h1, BH); disc(mbf(rmat), cx, cy, r * 0.68, BH)
            if BH > 100: walls(mbf(MAST), cx - 0.4, cy - 0.4, cx + 0.4, cy + 0.4, BH, BH + 14)
            if onscr(cx, cy, BH):
                cm = mbf(CONCB)
                zz = 14.4
                while zz < h1 - 2: cylw(cm, cx, cy, r + 0.22, zz, zz + 0.5); zz += 14.4
                zz = h1 + 10.8
                while zz < BH - 2: cylw(cm, cx, cy, r * 0.68 + 0.2, zz, zz + 0.5); zz += 10.8
                cylw(cm, cx, cy, r + 0.3, h1 - 0.7, h1); cylw(cm, cx, cy, r * 0.68 + 0.3, BH - 0.7, BH)
                cylw(cm, cx, cy, r + 0.25, 0, 1.3)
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
            if MED:
                for q, t in enumerate(tiers): box(t['x0'], t['y0'], t['x1'], t['y1'], t['z0'], t['z1'], facade(*STY[(ci + (q if r2.random() < 0.3 else 0)) % len(STY)]), q == len(tiers) - 1)
                continue
            for q, t in enumerate(tiers):
                f = facade(*STY[(ci + (q if r2.random() < 0.5 else 0)) % len(STY)]) if cool else fm
                if q == 0 and t['z1'] > 20:
                    walls(mbf(SHOP), t['x0'], t['y0'], t['x1'], t['y1'], 0, 4.5); walls(mbf(f), t['x0'], t['y0'], t['x1'], t['y1'], 4.5, t['z1'])
                else:
                    walls(mbf(f), t['x0'], t['y0'], t['x1'], t['y1'], t['z0'], t['z1'])
                bdetail(t['x0'], t['y0'], t['x1'], t['y1'], t['z0'], t['z1'], cool, sty, dr, q == 0, q == len(tiers) - 1)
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
    elif o['k'] == 'h' and not DENSE:
        x0, y0, x1, y1, z1, rh = o['x0'], o['y0'], o['x1'], o['y1'], o['z1'], 4.0
        r2 = random.Random(int(x0 * 7 + y0 * 3)); xm, ym = (x0 + x1) / 2, (y0 + y1) / 2
        _vc = r2.choice(VWALL); r2.uniform(4.5, 6.5); r2.uniform(1.0, 1.6)
        wm = surf(_vc, 0.9, 0.05, 2.0, 0.25)
        rm = tiles(r2.choice(VROOF), o['rx'])
        rk = 'gx' if o['rx'] else 'gy'; wing = None
        walls(mbf(wm), x0, y0, x1, y1, 0, z1)
        mw, mr = mbf(wm), mbf(rm)
        if r2.random() < 0.3:
            hip(mr, x0, y0, x1, y1, z1, rh, min(x1 - x0, y1 - y0) * 0.35); rk = 'hip'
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
            wing = (wx0, ww, wd)
        hdetail(x0, y0, x1, y1, z1, rh, rk, wing)

def bins(b, m, lv=4.6):   # blok içi sınır: canlı yola bakan kenarda ağaç sırasına yer kalsın
    x0, y0, x1, y1 = b['x'], b['y'], b['x'] + b['w'], b['y'] + b['h']; L = lambda x, y: lv if any(a < x < c and d < y < e for a, d, c, e in LIVR) else m
    xm, ym = (x0 + x1) / 2, (y0 + y1) / 2; return x0 + L(x0 - 1, ym), y0 + L(xm, y0 - 1), x1 - L(x1 + 1, ym), y1 - L(xm, y1 + 1)
for i_, h_ in EIXH.items(): urban(*bins(S['blocks'][i_], 3, 5.5), min(20, sum(h_) / len(h_)), 5000 + i_, 0.05, False, random.Random(i_).uniform(11.5, 14.5))
for q in OLDT: q = (q[0] + 2, q[1] + 2, q[2] - 2, q[3] - 2); warp(bend(*q, int(q[0])), oldtown, *q, int(q[0] + q[1]))
if OZEL: bulvar()
if DENSE:   # villa blokları -> kırmızı çatılı mahalle
    for b in S['blocks']:
        if b['k'] == 'villa' and not inold(b) and S['blocks'].index(b) not in BULV: urban(*bins(b, 1.5), random.Random(b['x'] * 3 + b['y']).choice((7.5, 10, 10, 12.5)), int(b['x'] * 5 + b['y']), 0.13)

CARCOL = [(0.55, 0.05, 0.05), (0.85, 0.85, 0.85), (0.05, 0.05, 0.06), (0.1, 0.2, 0.5), (0.4, 0.4, 0.42), (0.75, 0.6, 0.1), (0.1, 0.35, 0.2)]
if MED: CARCOL = [lin(c) for c in ((0.85, 0.85, 0.84), (0.80, 0.80, 0.80), (0.14, 0.14, 0.15), (0.45, 0.46, 0.48), (0.62, 0.63, 0.65), (0.20, 0.24, 0.32), (0.70, 0.71, 0.72), (0.30, 0.31, 0.33), (0.10, 0.10, 0.11), (0.78, 0.77, 0.74), (0.50, 0.50, 0.49), (0.42, 0.18, 0.16), (0.82, 0.66, 0.20))]
CARM = [surf(c, 0.3, 0.0, 1, 0, 0.6) for c in CARCOL]
CARG = surf((0.02, 0.03, 0.04), 0.1, 0, 1, 0)
CARU = [m.copy() for m in CARM + [CARG]]   # ekranda üst kenardaki park araçları: maskeye girmez, yoksa önlerinden geçen araçları örterler
rc = random.Random(11)
for a, b in S['edges']:
    (ax, ay), (bx, by) = nodes[a], nodes[b]
    hor = ay == by
    t = (ax if hor else ay) + RW + SW + 3
    end = (bx if hor else by) - RW - SW - 8
    if MED and ('h' if hor else 'v', ay if hor else ax) in BOUL: end = t
    while t < end:
        t += rc.uniform(2.6, 6.5) if MED else rc.uniform(6, 14)
        if rc.random() < (0.86 if MED else 0.35):
            side = rc.choice((-1, 1)); off = side * (RW - 1.5); u = side < 0; m = (CARU if u else CARM)[rc.randrange(len(CARM))]
            cg = mbf(CARU[-1] if u else CARG, u); cb = mbf(m, u)
            if hor: bx0, by0, bx1, by1 = t, ay + off - 0.95, t + 4.4, ay + off + 0.95; cx0, cy0, cx1, cy1 = t + 1.0, by0 + 0.1, t + 3.2, by1 - 0.1
            else: bx0, by0, bx1, by1 = ax + off - 0.95, t, ax + off + 0.95, t + 4.4; cx0, cy0, cx1, cy1 = bx0 + 0.1, t + 1.0, bx1 - 0.1, t + 3.2
            walls(cb, bx0, by0, bx1, by1, 0.25, 1.2); up(cb, bx0, by0, bx1, by1, 1.2)
            walls(cg, cx0, cy0, cx1, cy1, 1.2, 1.95); up(cb, cx0, cy0, cx1, cy1, 1.95)

# ---------- özel alanlar: göl parkı, lunapark, AVM, market, okul ----------
def paint(rgb, rough=0.35, metal=0.3):
    if MED: rgb = tuple(c * 0.72 for c in desat(rgb, 0.5)); rough = max(rough, 0.45)
    return surf(rgb, rough, 0.0, 1, 0, metal)
P_RED, P_WHITE, P_BLUE, P_YEL = paint((0.75, 0.08, 0.06)), paint((0.85, 0.85, 0.82)), paint((0.08, 0.2, 0.6)), paint((0.9, 0.7, 0.05))
P_PINK, P_GREEN, P_ORG = paint((0.85, 0.3, 0.5)), paint((0.1, 0.55, 0.2)), paint((0.9, 0.4, 0.05))
PAINTS = [P_RED, P_YEL, P_BLUE, P_PINK, P_GREEN, P_ORG, P_WHITE]
PATHM = surf((0.70, 0.66, 0.55), 0.9, 0.05, 1.0, 0.2); WOODD = surf((0.35, 0.22, 0.12), 0.8, 0.11, 2, 0.3)
WOOD = surf((0.32, 0.20, 0.11), 0.8, 0.1, 2, 0.3); FLOORF = surf((0.58, 0.52, 0.46), 0.9, 0.07, 1.0, 0.2)
FLB = [surf(c, 0.9, 0.2, 3, 0.3) for c in ((0.8, 0.1, 0.15), (0.9, 0.75, 0.1), (0.55, 0.2, 0.7), (0.9, 0.5, 0.6))]
TRACK = surf((0.6, 0.2, 0.14), 0.9, 0.08, 1.0, 0.3); PITCH = surf((0.18, 0.5, 0.14), 0.95, 0.15, 0.8, 0.4)
RUBBER = surf((0.25, 0.45, 0.7), 0.9, 0.05, 1.0, 0.2); ROOFR = surf((0.6, 0.2, 0.15), 0.8, 0.1, 1.5, 0.5)
BRICK = facade((0.55, 0.25, 0.18), 4.8, 3.6, 1.0, (0.06, 0.08, 0.1))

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

def crowd(x0, y0, x1, y1, n, r):   # insan noktaları
    for _ in range(n):
        a, b = r.uniform(x0, x1), r.uniform(y0, y1); paintas(jit(r.choice(((0.20, 0.21, 0.25), (0.78, 0.76, 0.72), (0.46, 0.22, 0.20), (0.30, 0.38, 0.48), (0.62, 0.55, 0.42), (0.13, 0.13, 0.14))), r))
        dbox(mbf(WALLP), a, b, a + 0.5, b + 0.42, 0.1, 1.75)
    paintas()
def cloudm(name, cols, scale, seed=0.0):   # hücre hücre rastgele renk: tribün kalabalığı, mozaik
    m, nt, out = mat_base(name); N = nt.nodes.new; L = nt.links.new; tc, vo, cr = N('ShaderNodeTexCoord'), N('ShaderNodeTexVoronoi'), N('ShaderNodeValToRGB'); vo.inputs['Scale'].default_value = scale
    L(tc.outputs['Object'], vo.inputs['Vector']); sp = N('ShaderNodeSeparateColor'); L(vo.outputs['Color'], sp.inputs[0]); L(sp.outputs[0], cr.inputs[0]); cr.color_ramp.interpolation = 'CONSTANT'
    while len(cr.color_ramp.elements) < len(cols): cr.color_ramp.elements.new(0.5)
    for i, c in enumerate(cols): cr.color_ramp.elements[i].position = i / len(cols); cr.color_ramp.elements[i].color = (*lin(c), 1)
    b = bsdf(nt, WB, 0.8); L(cr.outputs[0], b.inputs['Base Color']); L(b.outputs[0], out.inputs['Surface']); return m
def tree_at(x, y, r): S['objs'].append({'k': 't', 'x': x, 'y': y, 'r': r})
def lamp_at(x, y): S['objs'].append({'k': 'p', 'x': x, 'y': y})
def rbox(mat, x0, y0, x1, y1, z0, z1): walls(mbf(mat), x0, y0, x1, y1, z0, z1); up(mbf(mat), x0, y0, x1, y1, z1)

def do_lot(b, r):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']
    parking(x + 5, y + 3, x + w - 5, y + h - 3, 0.84, r)
    for k in range(int(w / 9)):
        for yy in (y + 2, y + h - 2, y + 3 + 20.5 + 22 * r.randrange(max(1, int(h / 22) - 1))): tree_at(x + 5 + k * 9, yy, r.uniform(2.8, 4.0))
def stall(px, py, r, s=1.7):
    dbox(mbf(WOODD), px - s * 0.8, py - s * 0.5, px + s * 0.8, py + s * 0.5, 0, 1.0); hip(mbf(AWNC[r.randrange(4)] if r.random() < 0.6 else CONCB), px - s, py - s, px + s, py + s, 2.3, 0.9, s * 0.9)
    for a in (-1, 1): dbox(mbf(RAIL), px + a * s * 0.92 - 0.06, py + s * 0.9, px + a * s * 0.92 + 0.06, py + s * 0.9 + 0.12, 0, 2.3)
def do_plaza(b, r):
    """Taksim/Gezi düzeni: derzli taş zemin, çiçek halkası, parter bahçeler, çift sıra ağaç, pazar ve kafe."""
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx, cy = x + w / 2, y + h / 2; R = min(w, h) * 0.10
    jm = mbf(PAVES[2], True)
    for k in range(1, int(w / 6)): up(jm, x + k * 6, y, x + k * 6 + 0.4, y + h, 0.075)
    for k in range(1, int(h / 6)): up(jm, x, y + k * 6, x + w, y + k * 6 + 0.4, 0.075)
    cyl(mbf(L_MARB), cx, cy, R * 0.22, 0.3, 3.2, 14)
    for i in range(64):                                   # çiçek halkası (4 geçit)
        if i % 16 in (0, 15): continue
        a0, a1 = 2 * math.pi * (i - 0.5) / 64, 2 * math.pi * (i + 0.5) / 64; Q = lambda k, a, z: (cx + k * math.cos(a), cy + k * math.sin(a), z)
        for k0, k1, m_, z in ((R + 9, R + 16, GARD, 0.09), (R + 11, R + 14, FLRC[(i // 4) % 4], 0.12)): mbf(m_, True).add([Q(k0, a0, z), Q(k1, a0, z), Q(k1, a1, z), Q(k0, a1, z)], out=(0, 0, 1))
        if i % 4 == 2: tree_at(*Q(R + 15, a0, 0)[:2], r.uniform(2.4, 3.2))
    for sx in (-1, 1):                                    # parter bahçeler
        for sy in (-1, 1):
            for k in range(2):
                gx, gy = cx + sx * (R + 24 + k * 17), cy + sy * (R + 20); up(mbf(GARD, True), gx - 7, gy - 12, gx + 7, gy + 12, 0.09); up(mbf(FLRC[(k + (sx > 0)) % 4], True), gx - 2.5, gy - 7, gx + 2.5, gy + 7, 0.12)
                ring(mbf(HEDGE), gx - 7, gy - 12, gx + 7, gy + 12, 0, 0.8, 0.7)
                for q in (-1, 1): tree_at(gx + q * 5, gy + q * 9, r.uniform(2.6, 3.8)); tree_at(gx - q * 5, gy + q * 9, r.uniform(2.6, 3.8))
    for hx, cc, L0, L1 in ((1, y + 9, x + 8, x + w - 8), (1, y + h - 9, x + 8, x + w - 8), (0, x + 9, y + 8, y + h - 8), (0, x + w - 9, y + 8, y + h - 8)):   # kenar korulukları: düzensiz çim adaları, tür tür kümeler, arada açıklık
        t = L0 + r.uniform(0, 14)
        while t < L1 - 6:
            R_ = r.uniform(7, 15); t += R_; sp = r.choice(('plane', 'plane', 'pine', 'cypress', 'acacia', 'slim')); ph = r.uniform(0, 6); G = lambda a, k: ((t + R_ * k * (1 + 0.22 * math.sin(3 * a + ph)) * math.cos(a), cc + 6.8 * k * (1 + 0.2 * math.sin(2 * a + ph)) * math.sin(a)))[::1 if hx else -1]
            mbf(PARK, True).add([(*G(2 * math.pi * i / 22, 1), 0.085) for i in range(22)], out=(0, 0, 1))
            for _ in range(int(R_ * r.uniform(0.45, 0.85))): S['objs'].append({'k': 't', 'x': 0, 'y': 0, 'r': r.uniform(2.6, 5.4), 'sp': sp if r.random() < 0.75 else None}); S['objs'][-1]['x'], S['objs'][-1]['y'] = G(r.uniform(0, 6.283), r.uniform(0, 0.9) ** 0.6)
            t += R_ + r.uniform(5, 26)
    for k in range(9):
        for yy in (cy - 5, cy + 5): stall(x + 20 + k * 4.2, yy, r); stall(x + w - 20 - k * 4.2, yy, r)
    crowd(cx - w * 0.33, cy - h * 0.3, cx + w * 0.33, cy + h * 0.3, 170, r)
    for k in range(6):
        for yy in (y + 19, y + h - 19): bench(cx - 30 + k * 12, yy, 'y', 1 if yy > cy else -1)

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
    cone(mbf(L_COPPER if MED else ROOFR), gx, gy, 6.8, 4.5, 8.5, 12)
    for k in range(10):    # bank + lamba + çiçeklik
        a = (k + 0.5) * 2 * math.pi / 10; bx, by = cx + (rr(a, 1.22) + 5.0) * math.cos(a) * SX, cy + (rr(a, 1.22) + 5.0) * math.sin(a)
        if not MED or x + 2 < bx < x + w - 2 and y + 2 < by < y + h - 2: rbox(WOOD, bx - 1.2, by - 0.5, bx + 1.2, by + 0.5, 0.1, 1.1)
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

TRK_R = surf(lin((0.56, 0.33, 0.28)), 0.5, 0.0, 1, 0, 0.21) if MED else paint((0.751, 0.08, 0.06)); TRK_W = surf(lin((0.66, 0.66, 0.64)), 0.5, 0.0, 1, 0, 0.21) if MED else paint((0.851, 0.85, 0.82))   # hız treni rayları: engel katmanında değil, vagonlar üstlerinden görünsün

def do_fair(b, r):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
    bulb = K_bulb if MED else globals()['bulb']
    wx, wy, WR, WZ = x + w * 0.27, y + h * 0.30, 24, 28   # dönme dolap
    FAIR['wheel'] = (wx, wy, WR, WZ)   # dönen çark ayrı karelerle çizilir (wheel modu); tabanda yalnız ayaklar ve aks kalır
    beam(mbf(P_WHITE), (wx, wy - 1.6, WZ), (wx, wy + 1.6, WZ), 0.75)
    for sy in (-4, 4):
        for sx in (-12, 12): beam(mbf(P_BLUE), (wx, wy + sy * 0.2, WZ), (wx + sx, wy + sy, 0), 0.5 if MED else 0.7)
    mx, my = x + w * 0.65, y + h * 0.30        # atlıkarınca
    if MED: K_carousel(mx, my)
    else: cyl(mbf(P_PINK), mx, my, 9, 0.1, 1.3); cone(mbf(P_RED), mx, my, 11.5, 7.5, 12.5, 16); cyl(mbf(P_WHITE), mx, my, 0.9, 1.3, 7.5, 8)
    for k in range(0 if MED else 8):
        a = k * math.pi / 4; beam(mbf(P_YEL), (mx + 7 * math.cos(a), my + 7 * math.sin(a), 1.3), (mx + 7 * math.cos(a), my + 7 * math.sin(a), 7.5), 0.3)
    tx, ty = x + w * 0.88, y + h * 0.5        # serbest düşüş kulesi
    if MED: K_drop(tx, ty)
    else: rbox(P_BLUE, tx - 1.3, ty - 1.3, tx + 1.3, ty + 1.3, 0, 42); rbox(P_RED, tx - 3, ty - 3, tx + 3, ty + 3, 30, 32)
    ccx, ccy, A, Bb = x + w * 0.56, y + h * 0.65, w * 0.28, h * 0.17   # hız treni (kuleler önünde kalmasın diye doğuya kaydırıldı)
    N = 90; pp = []
    for i in range(N + 1):
        t = 2 * math.pi * i / N
        pp.append((ccx + A * math.cos(t), ccy + Bb * math.sin(t), 5 + 13 * abs(math.sin(2 * t + 0.5)) + 3 * (1 + math.cos(3 * t))))
    FAIR['coaster'] = pp
    for i in range(N):
        p0, p1 = pp[i], pp[i + 1]; dx, dy = p1[0] - p0[0], p1[1] - p0[1]; L = math.hypot(dx, dy) or 1; nx, ny = -dy / L * 0.9, dx / L * 0.9
        for sgn in (-1, 1): beam(mbf(TRK_R, True), (p0[0] + sgn * nx, p0[1] + sgn * ny, p0[2]), (p1[0] + sgn * nx, p1[1] + sgn * ny, p1[2]), 0.3)
        beam(mbf(TRK_W, True), (p0[0], p0[1], p0[2] - 0.6), (p1[0], p1[1], p1[2] - 0.6), 0.25)
        if i % 3 == 0: beam(mbf(TRK_W, True), (p0[0], p0[1], 0.1), (p0[0], p0[1], p0[2] - 0.6), 0.4)
    for k in range(6):      # büfeler
        bx, by = x + 10 + k * (w - 20) / 5.0, y + h - 14
        rbox(PAINTS[k % 6], bx - 2.5, by - 2, bx + 2.5, by + 2, 0, 3.5); hip(mbf(P_WHITE if k % 2 else P_RED), bx - 3.2, by - 2.7, bx + 3.2, by + 2.7, 3.5, 2.5, 1.5)
    for sx in (x + w / 2 - 8, x + w / 2 + 8): rbox(P_YEL, sx - 0.8, y + h - 5, sx + 0.8, y + h - 3.4, 0, 9)
    rbox(P_RED, x + w / 2 - 9, y + h - 5.5, x + w / 2 + 9, y + h - 3, 9, 11)
    for k in range(int((w + h) / 9)):
        tt = k * 9.0; px, py = (x + 4 + tt, y + 4) if tt < w - 8 else (x + w - 4, y + 4 + tt - (w - 8))
        if py < y + h - 20: tree_at(px, py, r.uniform(3.5, 5))
    for lx, ly in ((x + 12, y + h * 0.55), (x + w - 12, y + h * 0.7), (x + w * 0.5, y + h * 0.5)): lamp_at(lx, ly)
    if MED:   # çadır, tezgâh, çim adaları, çit, kalabalık
        for px, py, pr in ((0.47, 0.13, 6.5), (0.85, 0.14, 7.5), (0.10, 0.62, 5), (0.93, 0.80, 5.5), (0.50, 0.40, 4.5)):
            px, py = x + w * px, y + h * py; cyl(mbf(L_TENT), px, py, pr * 0.9, 0, 3.0, 16)
            for k in range(16):
                a0, a1 = math.pi * k / 8, math.pi * (k + 1) / 8; mbf(L_TENT if k % 2 else AWNC[int(px) % 2]).add([(px + pr * math.cos(a0), py + pr * math.sin(a0), 2.9), (px + pr * math.cos(a1), py + pr * math.sin(a1), 2.9), (px, py, 3 + pr * 0.75)], out=(math.cos(a0), math.sin(a0), 1))
        for k in range(26): stall(x + w * (0.12 + 0.033 * k) + r.uniform(-1, 1), y + h * (0.52 if k % 2 else 0.91) + r.uniform(-1.5, 1.5), r, 1.5)
        for px, py, pw, pd in ((0.56, 0.65, 30, 9), (0.27, 0.30, 11, 9), (0.42, 0.86, 13, 4), (0.75, 0.88, 13, 4)):
            px, py = x + w * px, y + h * py; up(mbf(GARD, True), px - pw, py - pd, px + pw, py + pd, 0.09); ring(mbf(HEDGE), px - pw, py - pd, px + pw, py + pd, 0, 0.7, 0.6)
            for _ in range(int(pw * pd / 13)): tree_at(px + r.uniform(-pw, pw) * 0.85, py + r.uniform(-pd, pd) * 0.8, r.uniform(2.2, 3.8))
        for k in range(int(w / 8)): tree_at(x + 4 + k * 8, y + h - 2, r.uniform(2.8, 4)) if abs(k * 8 + 4 - w / 2) > 12 else None
        fence(x + 2, y + 2, x + w - 2, y + h - 1, 1.6, 3.2); crowd(x + 10, y + 10, x + w - 10, y + h - 8, 330, r)
        rbox(CONCB, tx - 5, ty - 4, tx + 5, ty + 4, 0, 1.0); rbox(EQUIP, wx - 7, wy + 3, wx + 7, wy + 8, 0, 3.0)
    # ışıklar (geceleri yanar, gündüz renkli ampul)
    for k in range(16):
        a = 2 * math.pi * k / 16; bulb(mx + 11.0 * math.cos(a), my + 11.0 * math.sin(a), 7.4, k, 0.22) if MED else bulb(mx + 11.2 * math.cos(a), my + 11.2 * math.sin(a), 7.7, k, 0.3); bulb(mx + 9.0 * math.cos(a), my + 9.0 * math.sin(a), 1.7, k + 2, 0.25)
    for k in range(8):
        a = k * math.pi / 4
        for zz in (3.0, 5.0, 7.0): bulb(mx + 7 * math.cos(a), my + 7 * math.sin(a), zz, k + zz, 0.22)
    for zz in range(3, 43, 4):
        for (qa, qb) in ((-1.5, -1.5), (-1.5, 1.5), (1.5, -1.5), (1.5, 1.5)): bulb(tx + qa, ty + qb, zz, zz // 4, 0.28)
    for i in range(0, N, 2): bulb(pp[i][0] + 1.2, pp[i][1] + 1.2, pp[i][2] - 0.3, i // 2, 0.25)
    for i in range(0, N, 6): bulb(pp[i][0], pp[i][1], 0.5, i, 0.25)
    for k in range(6):
        bx, by = x + 10 + k * (w - 20) / 5.0, y + h - 14
        for sa in (-1, 1):
            for sb in (-1, 1): bulb(bx + sa * 3.2, by + sb * 2.7, 3.6, k + sa, 0.22)
    for j in range(10): bulb(x + w / 2 - 9 + j * 2, y + h - 4.6, 11.4, j, 0.3)
    for k in range(int((w - 16) / 6)): bulb(x + 8 + k * 6, y + 4, 4.0, k, 0.22)
    # kalabalık için yürüyüş alanı + ışık telleri ve lambalar
    FAIR['fair_walk'] = {'x': x + 10, 'y': y + 10, 'w': w - 20, 'h': h - 30}
    for (lx, ly) in ((x + 14, y + h * 0.42), (x + w - 14, y + h * 0.40), (x + w * 0.30, y + h * 0.62), (x + w * 0.74, y + h * 0.80), (x + w * 0.20, y + h * 0.82), (x + w * 0.50, y + h * 0.85), (x + w - 14, y + h * 0.86), (x + 14, y + h - 22)):
        lamp_at(lx, ly)
    def festoon(p0, p1, n=14, z=7.0, sag=1.2):
        for k in range(n + 1):
            t = k / n; bulb(p0[0] + (p1[0] - p0[0]) * t, p0[1] + (p1[1] - p0[1]) * t, z - sag * 4 * t * (1 - t), k, 0.2)
    festoon((x + 12, y + h * 0.44), (x + w * 0.36, y + h * 0.60)); festoon((x + w * 0.36, y + h * 0.60), (x + w * 0.62, y + h * 0.86), 16)
    festoon((x + w - 14, y + h * 0.42), (x + w * 0.74, y + h * 0.82)); festoon((x + w * 0.20, y + h * 0.82), (x + w * 0.50, y + h * 0.88), 12)
    for (px_, py_) in ((x + 12, y + h * 0.44), (x + w * 0.36, y + h * 0.60), (x + w * 0.62, y + h * 0.86), (x + w - 14, y + h * 0.42), (x + w * 0.74, y + h * 0.82), (x + w * 0.20, y + h * 0.82), (x + w * 0.50, y + h * 0.88)):
        dbox(mbf(DMET), px_ - 0.2, py_ - 0.2, px_ + 0.2, py_ + 0.2, 0, 7.0)

def do_mall(b, r, market=False):
    """AVM: Galleria Vittorio Emanuele (haç planlı cam tonoz, kubbe) + Burj Khalifa kulesi. Market: Santa Caterina (dalgalı renkli çatı)."""
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx = x + w / 2
    if market:
        bx0, by0, bx1, by1, BH = x + 4, y + 4, x + w * 0.82, y + h * 0.42, 14
        wm = facade(lin((0.78, 0.68, 0.52)), 5.0, 5.0, 2.2, MGL) if MED else facade((0.95, 0.72, 0.18), 14.0, 5.0, 3.0, (0.03, 0.20, 0.35))
    else:
        bx0, by0, bx1, by1, BH = x + 4, y + 4, x + w - 4, y + h * 0.5, 22
        wm = facade(lin((0.77, 0.70, 0.59)), 4.0, 5.5, 1.6, MGL) if MED else facade((0.90, 0.78, 0.52), 8.0, 5.5, 0.8, (0.02, 0.18, 0.38))
    vy, tx, ty = by0 + 32, bx0 + 17, by0 + 11   # tonoz ekseni, kule merkezi
    walls(mbf(wm), bx0, by0, bx1, by1, 0, BH); up(mbf(ROOF if MED else WHITEM), bx0, by0, bx1, by1, BH)
    if MED and not market:
        for q in ((bx0 + 36, by0 + 2, bx1 - 2, vy - 13), (bx0 + 2, vy + 13, cx - 15, by1 - 2), (cx + 15, vy + 13, bx1 - 2, by1 - 2)): roofkit(*q, BH, r)
    for _ in range(7):
        ew = r.uniform(3, 7); ex, ey = r.uniform(bx0 + 4, bx1 - ew - 4), r.uniform(by0 + 4, by1 - ew - 4); eh = r.uniform(2, 4)
        if not market and ey + ew < vy - 14 and ex > tx + 14: rbox(EQUIP, ex, ey, ex + ew, ey + ew, BH, BH + eh)
    bb = (bx0, by0, bx1, by1)
    if market:
        nx, ny = (96, 26) if MED else (40, 7); dx, dy = (bx1 - bx0 + 4) / nx, (by1 - by0 + 4) / ny
        zw = lambda i: BH + 4.2 + 3.0 * math.sin(i * 2 * math.pi * 3.5 / nx)
        cr = random.Random(21)
        for i in range(nx):
            xa, xb = bx0 - 2 + i * dx, bx0 - 2 + (i + 1) * dx
            for j in range(ny):
                ya = by0 - 2 + j * dy; m_ = MOSA[min(len(MOSA) - 1, int((math.sin(i * 0.13 + j * 0.21) + math.sin(j * 0.34 - i * 0.05) + 2 + cr.uniform(-1, 1)) * len(MOSA) / 4.4))] if MED else L_VIVID[(i // 3 + j * 2 + cr.randrange(2)) % len(L_VIVID)]
                mbf(m_).add([(xa, ya, zw(i)), (xb, ya, zw(i + 1)), (xb, ya + dy, zw(i + 1)), (xa, ya + dy, zw(i))], out=(0, 0, 1))
            mbf(WHITEM).add([(xa, by1 + 2, zw(i) - 1.2), (xb, by1 + 2, zw(i + 1) - 1.2), (xb, by1 + 2, zw(i + 1)), (xa, by1 + 2, zw(i))], out=(0, 1, 0))
            mbf(L_GLASS).add([(xa, by1, BH), (xb, by1, BH), (xb, by1, zw(i + 1)), (xa, by1, zw(i))], out=(0, 1, 0))
        dbox(mbf(WHITEM), bx1 + 1.4, by0 - 2, bx1 + 2, by1 + 2, zw(nx) - 1.2, zw(nx)); dbox(mbf(L_GLASS), bx1 - 0.2, by0, bx1, by1, BH, zw(nx) - 0.2)
        ring(mbf(L_ORG if MED else L_lit((0.85, 0.03, 0.03), 0.8)), bx0, by0, bx1, by1, 10, 13, 0.5, 0.3)
        fbx('y', bb, mbf(L_BRK if MED else L_lit((0.95, 0.60, 0.02), 1.2)), bx0 + 8, bx0 + 30, 0.3, 1.2, 9, 14)
        for k in range(int((bx1 - bx0 - 40) / 6)): fbx('y', bb, mbf(L_VIVID[k % len(L_VIVID)]), bx0 + 37 + k * 6, bx0 + 42 + k * 6, 0, 4.5, 5.6, 6.1)
        if MED:
            for k in range(20): stall(bx0 + 8 + k * 6.2, by1 + 6.5 + (k % 2) * 3, r, 1.9)
            crowd(bx0 + 4, by1 + 4, bx1, by1 + 12, 120, r)
        for k in range(8): rbox(P_GREEN, bx0 + 38 + k * 2.2, by1 + 2, bx0 + 39.6 + k * 2.2, by1 + 4.5, 0.1, 1.2)
    else:
        gd = K_STD if MED else GOLDM
        ring(mbf(gd), bx0, by0, bx1, by1, BH - 1, BH + 1.2, 0.8, 0.4)
        gm = [L_GLASS, L_lit((1.0, 0.55, 0.16), 0.9)] if NIGHT else [L_GLASS]
        if MED: gm = [K_GLS]; K_mallroof(bx0 + 31, bx1 - 2, by0 + 1.5, vy - 13, vy + 13, by1 - 1.5, BH)
        vf = K_vault if MED else L_vault; vf(gm, 'x', bx0 + 2, bx1, vy, 12, BH); vf(gm, 'y', vy, by1 + 3, cx, 12, BH)
        cyl(mbf(K_STN if MED else WHITEM), cx, vy, 15, BH, BH + 9, 32); cyl(mbf(gd), cx, vy, 15.5, BH + 8, BH + 9.4, 32)
        dome(mbf(gm[0]), cx, vy, 14.5, BH + 9.4, *((56, 13) if MED else (24, 7)), 0.9)
        if MED: K_drumwin(cx, vy, 15, BH + 2, BH + 7.4, 26, 1.1)
        for k in range(12):
            t = math.pi * k / 6; q = [(cx + 14.7 * math.cos(p) * math.cos(t), vy + 14.7 * math.cos(p) * math.sin(t), BH + 9.4 + 13.3 * math.sin(p)) for p in (0, 0.4, 0.8, 1.2, 1.57)]
            for i in range(4): beam(mbf(K_STL if MED else WHITEM), q[i], q[i + 1], 0.2 if MED else 0.3)
        L_finial(cx, vy, BH + 22, 5)
        rbox(K_STN if MED else WHITEM, cx - 14, by1, cx + 14, by1 + 3, 0, BH)          # zafer takı girişi
        eb = (cx - 14, by1, cx + 14, by1 + 3)
        L_win('y', eb, cx, 7, 0, 19, gd, gm[-1]); dbox(mbf(gd), cx - 14.4, by1, cx + 14.4, by1 + 3.4, BH - 1, BH + 0.4)
        for sg in (-1, 1): L_win('y', eb, cx + sg * 10.8, 1.6, 0, 11, gd, L_GLASS)
        n = 6                                                        # renkli tabela panoları
        for sg in (-1, 1):
            for k in range(n):
                a = cx + sg * (19 + k * 8.6); fbx('y', bb, mbf(L_VIVID[(k * 2 + (sg > 0)) % len(L_VIVID)]), a - 3.4, a + 3.4, 0.1, 0.9, 11, 19)
                fbx('y', bb, mbf(L_VIVID[(k * 2 + 3) % len(L_VIVID)]), a - 3.4, a + 3.4, 0, 3, 5, 5.5)
        for k in range(6): fbx('x', bb, mbf(L_VIVID[(k + 2) % len(L_VIVID)]), by0 + 5 + k * 8, by0 + 11 + k * 8, 0.1, 0.9, 11, 19)
        for sg in (-1, 1): hip(mbf(K_GLS if MED else L_GLASS), cx + sg * 32 - 4.5, by1 + 1.5, cx + sg * 32 + 4.5, by1 + 10.5, 0.1, 6.5, 4.4)
        lb = L_lit((0.10, 0.70, 1.0), 1.5) if NIGHT else WHITEM        # kademeli kule
        parts = [(0, 0, 4.2, 112)] + [((3.6 + 2.5 * i) * math.cos(j * 2.0944 + 0.785), (3.6 + 2.5 * i) * math.sin(j * 2.0944 + 0.785), 3.5 - 0.4 * i, 98 - 26 * i - 8 * j) for i in range(3) for j in range(3)]
        if MED:   # taş podyum + üç kanatlı, sık kademeli çelik-cam kule
            tf = facade(lin((0.50, 0.52, 0.53)), 1.3, 3.6, 0.3, lin((0.27, 0.32, 0.35)), 'cw'); rbox(WHITEM, tx - 13, ty - 9.5, tx + 13, ty + 11.5, BH, BH + 5); ring(mbf(CONCB), tx - 13, ty - 9.5, tx + 13, ty + 11.5, BH + 4.6, BH + 6, 0.4, 0.3)
            parts = [(0, 0, 3.6, 114)] + [((2.6 + 1.75 * i) * math.cos(j * 2.0944 + 0.785), (2.6 + 1.75 * i) * math.sin(j * 2.0944 + 0.785), 2.7 - 0.22 * i, 104 - 15.5 * i - 5.2 * j) for i in range(5) for j in range(3)]
            for (ox, oy, rad, H_) in parts:
                cylf(mbf(tf), tx + ox, ty + oy, rad, BH + 5, H_, 18); disc(mbf(ROOF), tx + ox, ty + oy, rad, H_, 18); cylf(mbf(EQ2), tx + ox, ty + oy, rad + 0.12, H_ - 0.5, H_ + 0.7, 18)
                for k in range(9): t = 2 * math.pi * k / 9; beam(mbf(STEEL), (tx + ox + (rad + 0.1) * math.cos(t), ty + oy + (rad + 0.1) * math.sin(t), BH + 5), (tx + ox + (rad + 0.1) * math.cos(t), ty + oy + (rad + 0.1) * math.sin(t), H_), 0.13)
            cyl(mbf(EQ2), tx, ty, 1.7, 114, 124, 12); cone(mbf(EQ2), tx, ty, 1.0, 124, 143, 8); parts = []
        for (ox, oy, rad, H_) in parts:
            cyl(mbf(L_GLASS), tx + ox, ty + oy, rad, BH, H_, 14); cyl(mbf(lb), tx + ox, ty + oy, rad + 0.25, H_ - 1, H_ + 0.3, 14)
            for zz in range(BH + 8, int(H_) - 4, 9): cyl(mbf(lb), tx + ox, ty + oy, rad + 0.2, zz, zz + 0.9, 14)
        if not MED: cyl(mbf(WHITEM), tx, ty, 2.2, 112, 122, 12); cone(mbf(GOLDM), tx, ty, 1.5, 122, 142, 10)
    if MED and not market: crowd(cx - 40, by1 + 4, cx + 40, by1 + 11, 90, r)
    parking(x + 4, by1 + (12 if market else 12), x + w - 4, y + h - 4, 0.82 if MED else 0.55, r)
    for k in range(int(w / 14)): tree_at(x + 7 + k * 14, y + h - 2.5, r.uniform(3, 4.5))
    for k in range(4): lamp_at(x + w * (0.15 + 0.23 * k), by1 + 14)

# canlı/parlak ortak malzeme ve yardımcılar (metal >= 0.2: surf() rengi soldurmaz)
def L_lit(rgb, st): return glow(rgb, 0, st) if NIGHT else paint(rgb, 0.2, 0.3)   # gündüz parlak boya, gece ışık
L_GLASS = paint((0.03, 0.42, 0.78), 0.08, 0.75)
def L_arch(mb, face, bb, c, hw, z0, z1, o):
    """+y / +x cephesine sivri kemerli yüzey."""
    zs = z1 - 1.3 * hw; zm = zs + 0.62 * (z1 - zs)
    P = [(c - hw, z0), (c + hw, z0), (c + hw, zs), (c + 0.72 * hw, zm), (c, z1), (c - 0.72 * hw, zm), (c - hw, zs)]
    mb.add([(a, bb[3] + o, z) if face == 'y' else (bb[2] + o, a, z) for a, z in P], out=(0, 1, 0) if face == 'y' else (1, 0, 0))
def L_win(face, bb, c, hw, z0, z1, frame, pane, t=0.6):
    L_arch(mbf(frame), face, bb, c, hw + t, z0, z1 + t * 1.4, 0.12); L_arch(mbf(pane), face, bb, c, hw, z0, z1, 0.25)
def L_wins(bb, z0, z1, step, hw, frame, seed=5):
    """Görünen iki cepheye eşit aralıklı kemerli pencere dizisi (gece bir kısmı ışıklı)."""
    wr = random.Random(seed)
    for face, A0, A1 in (('y', bb[0], bb[2]), ('x', bb[1], bb[3])):
        n = max(1, int((A1 - A0) / step))
        for k in range(n): L_win(face, bb, A0 + (A1 - A0) * (k + 0.5) / n, hw, z0, z1, frame, litm() if NIGHT and wr.random() < 0.6 else L_PANE, 0.4)
def L_finial(cx, cy, z, hgt):
    beam(mbf(GOLDM), (cx, cy, z - 0.5), (cx, cy, z + hgt), 0.22); cyl(mbf(GOLDM), cx, cy, 0.7, z + hgt * 0.3, z + hgt * 0.55, 8)
def L_vault(gm, ax, a0, a1, c, rad, z0, bay=8.0, n=12):
    """Beşik tonoz: cam yüzey + beyaz kaburga + a1 ucunda cam alın."""
    P = lambda a, t: (a, c + rad * math.cos(t), z0 + rad * math.sin(t)) if ax == 'x' else (c + rad * math.cos(t), a, z0 + rad * math.sin(t))
    N = round((a1 - a0) / bay); T = [math.pi * k / n for k in range(n + 1)]; A_ = [a0 + (a1 - a0) * i / N for i in range(N + 1)]
    for k in range(n):
        co_, si = math.cos((T[k] + T[k + 1]) / 2), math.sin((T[k] + T[k + 1]) / 2)
        for i in range(N): mbf(gm[i % len(gm)]).add([P(A_[i], T[k]), P(A_[i + 1], T[k]), P(A_[i + 1], T[k + 1]), P(A_[i], T[k + 1])], out=(0, co_, si) if ax == 'x' else (co_, 0, si))
        for a in A_: beam(mbf(WHITEM), P(a, T[k]), P(a, T[k + 1]), 0.35)
    for k in (3, 6, 9): beam(mbf(WHITEM), P(a0, T[k]), P(a1, T[k]), 0.25)
    mbf(gm[-1]).add([P(a1, t) for t in T], out=(1, 0, 0) if ax == 'x' else (0, 1, 0))
def L_gable(wall, roof, x0, y0, x1, y1, z, rh, ax, ov=0.6):
    """Beşik çatı; ax = mahya yönü."""
    Q = (lambda a, c, zz: (a, c, zz)) if ax == 'x' else (lambda a, c, zz: (c, a, zz))
    a0, a1, c0, c1 = (x0, x1, y0, y1) if ax == 'x' else (y0, y1, x0, x1); cm = (c0 + c1) / 2; e = ov * rh / (cm - c0)
    for a, s_ in ((a0, -1), (a1, 1)): mbf(wall).add([Q(a, c0, z), Q(a, c1, z), Q(a, cm, z + rh)], out=Q(s_, 0, 0))
    for c, s_ in ((c0 - ov, -1), (c1 + ov, 1)): mbf(roof).add([Q(a0 - ov, c, z - e), Q(a1 + ov, c, z - e), Q(a1 + ov, cm, z + rh), Q(a0 - ov, cm, z + rh)], out=Q(0, s_, 1))
L_PANE = paint((0.02, 0.14, 0.32), 0.06, 0.5)

L_BRK = surf((0.50, 0.035, 0.022), 0.38, 0.12, 2.0, 0.15, 0.22)
L_COPPER = paint((0.01, 0.34, 0.20), 0.22, 0.45)
L_ORG = paint((0.98, 0.42, 0.06), 0.25, 0.3)
def L_pinnacle(cx, cy, s, z0, z1, zt):
    dbox(mbf(L_BRK), cx - s, cy - s, cx + s, cy + s, z0, z1); cone(mbf(L_COPPER), cx, cy, s * 1.5, z1, zt, 8)
def L_clock(face, bb, c, z, rad):
    Q = lambda a, zz, o: (a, bb[3] + o, zz) if face == 'y' else (bb[2] + o, a, zz)
    for m_, k, o in ((GOLDM, 1.2, 0.3), (L_lit((1.0, 0.95, 0.80), 2.5), 1.0, 0.45)):
        mbf(m_).add([Q(c + rad * k * math.cos(t * math.pi / 12), z + rad * k * math.sin(t * math.pi / 12), o) for t in range(24)], out=(0, 1, 0) if face == 'y' else (1, 0, 0))
    for da, dz in ((0, 0.8), (0.55, 0.2)): beam(mbf(DMET), Q(c, z, 0.6), Q(c + rad * da, z + rad * dz, 0.6), 0.25)

def do_school(b, r):
    """Collegiate Gothic (Harvard / Oxford / Hogwarts): kırmızı tuğla, dik yeşil bakır çatı, saat kulesi, avlu."""
    if MED: K_school(b, r); return
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx = x + w / 2
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
    BH = 15
    for bb, ax in (((x + 8, y + 7, x + w - 8, y + 24), 'x'), ((x + 6, y + 6, x + 26, y + h * 0.5), 'y'), ((x + w - 26, y + 6, x + w - 6, y + h * 0.5), 'y')):
        walls(mbf(L_BRK), *bb, 0, BH); L_gable(L_BRK, L_COPPER, *bb, BH, 13, ax)
        ring(mbf(L_ORG), *bb, BH - 1.2, BH - 0.2, 0.5, 0.35); ring(mbf(L_ORG), *bb, 7.2, 7.8, 0.5, 0.25)
        L_wins(bb, 1.5, 6.4, 5.2, 1.3, L_ORG, 5); L_wins(bb, 8.6, 13.2, 5.2, 1.3, L_ORG, 6)
        if ax == 'y':
            L_win('y', bb, (bb[0] + bb[2]) / 2, 2.6, BH + 0.3, BH + 7.5, L_ORG, L_PANE)
            for px in (bb[0], bb[2]): L_pinnacle(px, bb[3], 1.3, 0, BH + 4, BH + 12)
            for py in range(int(bb[1]) + 26, int(bb[3]) - 4, 10): L_pinnacle(bb[2], py, 0.7, 0, BH + 1, BH + 5)
        else:
            for k in range(8): L_pinnacle(x + 32 + k * (w - 64) / 7, y + 24, 0.7, 0, BH + 1, BH + 5)
    T0 = (cx - 7.5, y + 20, cx + 7.5, y + 35); TH = 44                    # saat kulesi
    walls(mbf(L_BRK), *T0, 0, TH); hip(mbf(L_COPPER), T0[0] - 0.8, T0[1] - 0.8, T0[2] + 0.8, T0[3] + 0.8, TH, 26, 8.2)
    for zz in (15, 27, TH - 1.4): ring(mbf(L_ORG), *T0, zz, zz + 1.2, 0.6, 0.45)
    L_win('y', T0, cx, 3.2, 0, 12, L_ORG, L_PANE)
    for face, c in (('y', cx), ('x', y + 27.5)):
        L_clock(face, T0, c, 35.5, 4.2)
        for q in (-3.2, 3.2): L_win(face, T0, c + q, 1.5, 17.5, 25.5, L_ORG, litm() if NIGHT else L_PANE)
    for px in (T0[0], T0[2]):
        for py in (T0[1], T0[3]): L_pinnacle(px, py, 1.5, 0, TH + 3, TH + 13)
    L_finial(cx, y + 27.5, TH + 26, 5)
    for sg in (-1, 1):                                                   # avlu çimi
        gx = cx + sg * 27; up(mbf(PARK, True), gx - 22, y + 40, gx + 22, y + h * 0.5, 0.09)
        for k, q in enumerate((-14, 0, 14)): dbox(mbf(HEDGE), gx + q - 5, y + 48, gx + q + 5, y + 58, 0, 1.0); dbox(mbf(FLRC[k]), gx + q - 3.8, y + 49.2, gx + q + 3.8, y + 56.8, 1.0, 1.5)
    G = (x + w - 38, y + h * 0.58, x + w - 8, y + h * 0.9)               # büyük salon (spor salonu)
    walls(mbf(L_BRK), *G, 0, 12); L_gable(L_BRK, L_COPPER, *G, 12, 16, 'x'); ring(mbf(L_ORG), *G, 10.8, 11.8, 0.5, 0.35)
    L_wins(G, 1.5, 9.6, 6, 1.7, L_ORG, 7); L_win('x', G, (G[1] + G[3]) / 2, 3.2, 12.3, 20, L_ORG, litm() if NIGHT else L_PANE)
    for px in (G[0], G[2]):
        for py in (G[1], G[3]): L_pinnacle(px, py, 1.1, 0, 15, 22)
    fx, fy, fa, fb = x + w * 0.36, y + h * 0.74, w * 0.26, h * 0.15       # saha ve koşu pisti
    ell(mbf(TRACK, True), fx, fy, fa, fb, 0.08, 0.78, 1.0); ell(mbf(PITCH, True), fx, fy, fa, fb, 0.085, 0.0, 0.78)
    wl = mbf(LINEW, True); fa2, fb2 = fa * 0.6, fb * 0.6
    up(wl, fx - fa2, fy - fb2, fx + fa2, fy - fb2 + 0.4, 0.11); up(wl, fx - fa2, fy + fb2 - 0.4, fx + fa2, fy + fb2, 0.11)
    up(wl, fx - fa2, fy - fb2, fx - fa2 + 0.4, fy + fb2, 0.11); up(wl, fx + fa2 - 0.4, fy - fb2, fx + fa2, fy + fb2, 0.11); up(wl, fx - 0.2, fy - fb2, fx + 0.2, fy + fb2, 0.11)
    for sx in (-1, 1): rbox(P_WHITE, fx + sx * fa2 - 0.3, fy - 2, fx + sx * fa2 + 0.3, fy + 2, 0, 2.6)
    px, py = x + w * 0.63, y + h * 0.60          # oyun parkı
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

def dome(mb, cx, cy, r, z0, n=24, rings=7, sz=1.0, T0=0.0, T1=2 * math.pi):
    for j in range(rings):
        a0, a1 = (math.pi / 2) * j / rings, (math.pi / 2) * (j + 1) / rings
        r0, r1, h0, h1 = r * math.cos(a0), r * math.cos(a1), z0 + r * sz * math.sin(a0), z0 + r * sz * math.sin(a1)
        for i in range(n):
            t0, t1 = T0 + (T1 - T0) * i / n, T0 + (T1 - T0) * (i + 1) / n
            p = [(cx + r0 * math.cos(t0), cy + r0 * math.sin(t0), h0), (cx + r0 * math.cos(t1), cy + r0 * math.sin(t1), h0),
                 (cx + r1 * math.cos(t1), cy + r1 * math.sin(t1), h1), (cx + r1 * math.cos(t0), cy + r1 * math.sin(t0), h1)]
            if j == rings - 1: p = p[:3]
            u = 1.0 if n < 28 else 0.5   # UV: dilim ve kuşak = levha hücresi (kurşun dikişi, cam kaydı)
            mb.add(p, out=(math.cos((t0 + t1) / 2), math.sin((t0 + t1) / 2), 0.6), uv=[(i * u, j), ((i + 1) * u, j), ((i + 1) * u, j + 1), (i * u, j + 1)][:len(p)] if MED else None)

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

L_MARB = surf((0.95, 0.94, 0.90), 0.22, 0.02, 1.0, 0.03, 0.2)
L_COBALT, L_FIRUZE, L_LAPIS = paint((0.01, 0.14, 0.72), 0.16, 0.45), paint((0.0, 0.50, 0.58), 0.16, 0.45), paint((0.015, 0.05, 0.42), 0.2, 0.35)
L_GOLD = paint((0.98, 0.62, 0.06), 0.16, 0.85)
L_RIM = glow((1.0, 0.58, 0.12), 0, 1.6) if NIGHT else L_GOLD   # kubbe ve şerefe kuşağı: gece ışıklı
def L_dome(mat, cx, cy, rad, z, drum, wall, n=36, sz=1.0, fin=3.0):
    """Kasnak + altın kuşak + kubbe + alem."""
    if MED: K_dome(cx, cy, rad, z, drum, sz * 0.9 if mat is not L_MARB else sz, fin, max(6, int(rad * 2.3)) if drum > 2 else 0, mat, wall if mat is L_MARB else None, pier=0.3 if rad > 8 else 0.0); return
    cyl(mbf(wall), cx, cy, rad, z, z + drum, n); cyl(mbf(L_RIM), cx, cy, rad * 1.04, z + drum - 0.6, z + drum, n)
    dome(mbf(mat), cx, cy, rad, z + drum, n, max(4, n // 4), sz)
    if fin: L_finial(cx, cy, z + drum + rad * sz, fin)
def L_minaret(shaft, cap, cx, cy, rad, H_, bands=()):
    if MED: K_minaret(shaft, cap, cx, cy, rad * 0.9, H_, 3 if H_ > 50 else 2); return
    minaret(shaft, cap, cx, cy, rad, H_)
    dbox(mbf(shaft), cx - rad * 1.5, cy - rad * 1.5, cx + rad * 1.5, cy + rad * 1.5, 0, H_ * 0.16)
    for q in (0.42, 0.57, 0.72): cyl(mbf(shaft), cx, cy, rad * 1.7, H_ * q, H_ * q + 0.9, 12); cyl(mbf(L_RIM), cx, cy, rad * 1.8, H_ * q + 0.9, H_ * q + 1.3, 12)
    for m_, z0, z1 in bands: cyl(mbf(m_), cx, cy, rad * 1.08, H_ * z0, H_ * z1, 12)

def do_mosque(b, r, var):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; mx = x + w / 2
    if var == 0:      # Sultanahmet: kademeli mavi kubbeler, 6 minare, revaklı avlu
        my = y + h * 0.36; a = min(w, h) * 0.20; bb = (mx - a, my - a, mx + a, my + a); q = a * 0.62; b2 = (mx - q, my - q, mx + q, my + q)
        walls(mbf(L_MARB), *bb, 0, 14); up(mbf(L_MARB), *bb, 14); L_wins(bb, 2, 6.5, 5.5, 1.3, L_COBALT, 3); L_wins(bb, 8, 12, 5.5, 1.3, L_FIRUZE, 4)
        ring(mbf(L_COBALT), *bb, 12.8, 14.4, 0.6, 0.4)
        walls(mbf(L_MARB), *b2, 14, 23); up(mbf(L_MARB), *b2, 23); ring(mbf(L_COBALT), *b2, 21.8, 23.2, 0.6, 0.35)
        L_dome(L_COBALT, mx, my, a * 0.60, 23, 4.5, L_MARB, 44, 0.95, 6)
        for sx, sy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            L_dome(L_FIRUZE, mx + sx * q, my + sy * q, a * 0.46, 14, 2.5, L_MARB, 32, 0.9, 0)
            for s_ in (-1, 1): L_dome(L_COBALT, mx + sx * a * 0.86 + sy * s_ * a * 0.42, my + sy * a * 0.86 + sx * s_ * a * 0.42, a * 0.17, 14, 1.5, L_MARB, 16, 0.9, 0)
        for sx in (-1, 1):
            for sy in (-1, 1):
                L_dome(L_FIRUZE, mx + sx * a * 0.80, my + sy * a * 0.80, a * 0.17, 14, 3, L_MARB, 16, 1.0, 2)
                L_dome(L_COBALT, mx + sx * q, my + sy * q, a * 0.09, 14, 12, L_MARB, 12, 1.1, 1.5)
                L_minaret(L_MARB, L_COBALT, mx + sx * (a + 3.5), my + sy * (a + 3.5), 1.5, 58)
        fy0 = my + a + 8; Y1 = y + h - 7
        if MED: K_court(mx - a, my + a, mx + a, my + a + 36, 7.5, 6.0, 6.6); fy0 = my + a + 34; q = random.Random(41); [(tree_at(x + w - 7 - 9 * (k % 2), y + 8 + k * 7.6, q.uniform(2.8, 4.6)), tree_at(x + 7, y + 6 + k * 7.6, q.uniform(2.6, 4.2))) for k in range(17)]; crowd(mx + a + 5, my - a, x + w - 12, my + a + 40, 34, q)
        for q0 in () if MED else ((x + 6, fy0, x + w - 6, fy0 + 1.6), (x + 6, Y1, x + w - 6, Y1 + 1.6), (x + 6, fy0, x + 7.6, Y1), (x + w - 7.6, fy0, x + w - 6, Y1)): rbox(L_MARB, *q0, 0, 4.6)
        nk = int((w - 12) / 8)
        for k in range(0 if MED else nk + 1):
            for yy in (fy0 + 0.8, Y1 + 0.8): dome(mbf(L_COBALT), x + 7 + k * (w - 14) / nk, yy, 2.4, 4.6, 12, 4, 1.0)
        for k in range(1, 1 if MED else 7):
            for xx in (x + 6.8, x + w - 6.8): dome(mbf(L_COBALT), xx, fy0 + k * (Y1 - fy0) / 7, 2.4, 4.6, 12, 4, 1.0)
        for xx in (mx - a, mx + a) if MED else (x + 7, x + w - 7): L_minaret(L_MARB, L_COBALT, xx, fy0 + 1 if MED else Y1 + 0.5, 1.35, 46)
        courtyard(b, r, fy0 + 2, not MED)
    elif var == 1 and MED: fy0 = K_suleymaniye(b, r)
    elif var == 1:    # Selçuklu / Konya: altın kubbe, çini taç kapı, ikiz firuze minare, Mevlana kümbeti
        hx0, hx1, hy0, hy1 = x + w * 0.16, x + w * 0.84, y + h * 0.12, y + h * 0.50; my = (hy0 + hy1) / 2; bb = (hx0, hy0, hx1, hy1)
        walls(mbf(L_SAND), *bb, 0, 13); hip(mbf(L_LAPIS), *bb, 13, 3, 6)
        ring(mbf(L_FIRUZE), *bb, 9.6, 12, 0.6, 0.3); ring(mbf(L_GOLD), *bb, 12, 13.2, 0.8, 0.5); L_wins(bb, 1.5, 8.2, 7, 1.7, L_FIRUZE, 8)
        dr = min(hx1 - hx0, hy1 - hy0) * 0.32
        L_dome(L_GOLD, mx, my, dr, 14, 7, L_FIRUZE, 40, 1.0, 5); cyl(mbf(L_LAPIS), mx, my, dr * 1.02, 17, 19, 40)
        for sx in (-1, 1):
            for sy in (-1, 1): L_dome(L_GOLD, mx + sx * (hx1 - hx0) * 0.40, my + sy * (hy1 - hy0) * 0.36, 4.2, 13, 3, L_FIRUZE, 18, 1.0, 2)
        P_ = (mx - 8, hy1, mx + 8, hy1 + 3)                                # taç kapı
        rbox(L_LAPIS, *P_, 0, 27); L_arch(mbf(L_GOLD), 'y', P_, mx, 6.4, 0, 24, 0.1); L_arch(mbf(L_FIRUZE), 'y', P_, mx, 5.5, 0, 22.5, 0.2); L_win('y', P_, mx, 3.0, 0, 13, L_MARB, litm() if NIGHT else L_LAPIS)
        dbox(mbf(L_GOLD), P_[0] - 0.4, P_[1], P_[2] + 0.4, P_[3] + 0.4, 26, 27.6)
        for sx in (-1, 1): L_minaret(L_FIRUZE, L_GOLD, mx + sx * 11.5, hy1 + 1.5, 1.9, 48, ((L_LAPIS, 0.2, 0.26), (L_LAPIS, 0.32, 0.38), (L_LAPIS, 0.48, 0.54), (L_LAPIS, 0.63, 0.69)))
        kx, ky = hx1 - 9, hy1 + 2                                         # dilimli firuze külahlı türbe
        cyl(mbf(L_SAND), kx, ky, 6.5, 0, 14, 16); cyl(mbf(L_LAPIS), kx, ky, 6.2, 14, 22, 16); cyl(mbf(L_GOLD), kx, ky, 6.7, 21.2, 22.2, 16); cone(mbf(L_FIRUZE), kx, ky, 6.8, 22.2, 38, 16); L_finial(kx, ky, 38, 3.5)
        fy0 = hy1 + 6
        for k in range(int((hx1 - hx0) / 6)):
            rbox(LIME, hx0 + 1 + k * 6, fy0, hx0 + 1.8 + k * 6, fy0 + 0.8, 0, 3.4)
        rbox(LIME, hx0, fy0 + 0.0, hx1, fy0 + 0.3, 3.2, 3.6)
        courtyard(b, r, fy0 + 2)
    else:             # Şeyh Zayed: parlak beyaz mermer, onlarca beyaz kubbe, altın, yansıma havuzu
        up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07); up(mbf(L_PLAZA, True), x + 11, y + 6, x + w - 11, y + h - 13, 0.09)
        H0 = (x + 14, y + 9, x + w - 14, y + 37); my = y + 23; fy0 = y + 66
        walls(mbf(L_MARB), *H0, 0, 12); up(mbf(L_MARB), *H0, 12); ring(mbf(L_GOLD), *H0, 11.2, 12.4, 0.6, 0.4); L_wins(H0, 0.5, 9, 5.2, 1.7, L_GOLD, 9)
        L_dome(L_MARB, mx, my, 10.5, 12, 8, L_MARB, 40, 1.15, 6)
        for sx in (-1, 1):
            L_dome(L_MARB, mx + sx * 21, my, 7.2, 12, 5, L_MARB, 32, 1.15, 4)
            for k in range(3): L_dome(L_MARB, mx + sx * (12.5 + k * 9), H0[3] - 3.6, 2.7, 12, 1.5, L_MARB, 14, 1.15, 1.8); L_dome(L_MARB, mx + sx * (12.5 + k * 9), H0[1] + 3.6, 2.7, 12, 1.5, L_MARB, 14, 1.15, 1.8)
            W0 = (mx - 36, H0[3], mx - 29, y + 66) if sx < 0 else (mx + 29, H0[3], mx + 36, y + 66)      # revak kanatları
            walls(mbf(L_MARB), *W0, 0, 7.5); up(mbf(L_MARB), *W0, 7.5); ring(mbf(L_GOLD), *W0, 6.9, 7.8, 0.5, 0.3); L_wins(W0, 0.4, 5.8, 4.6, 1.4, L_GOLD, 10)
            for k in range(4): L_dome(L_MARB, (W0[0] + W0[2]) / 2, W0[1] + 4 + k * 7, 2.7, 7.5, 1.2, L_MARB, 14, 1.15, 1.8)
            for yy in (y + 7, y + 70): L_minaret(L_MARB, L_GOLD, mx + sx * 41, yy, 1.45, 54)
        up(mbf(L_GOLD), mx - 24.8, y + 42.2, mx + 24.8, y + 64.8, 0.12); up(mbf(WATER if SNOW else L_POOL, True), mx - 24, y + 43, mx + 24, y + 64, 0.16)
        for k in range(int(w / 10)):
            tree_at(x + 6 + k * 10, y + h - 2.5, r.uniform(3, 4.2))
        for lx, ly in ((x + 10, y + h * 0.5), (x + w - 10, y + h * 0.7), (mx, y + h - 8)): lamp_at(lx, ly)
    mosque_garden(b, r, fy0)
L_SAND = surf((0.86, 0.58, 0.30), 0.35, 0.06, 0.9, 0.1, 0.2)
L_PLAZA = surf((0.88, 0.86, 0.80), 0.15, 0.03, 1.0, 0.0, 0.2)
L_POOL = paint((0.02, 0.36, 0.55), 0.03, 0.7)
L_VIVID = [L_lit(c, 0.6) for c in ((0.85, 0.02, 0.04), (0.98, 0.55, 0.01), (0.01, 0.38, 0.80), (0.80, 0.03, 0.42), (0.02, 0.60, 0.22), (0.98, 0.24, 0.01), (0.01, 0.58, 0.62), (0.36, 0.05, 0.70))]

L_ST_R, L_ST_B, L_ST_W = L_lit((0.90, 0.015, 0.025), 0.7), L_lit((0.01, 0.16, 0.90), 0.8), L_lit((0.92, 0.94, 0.98), 0.6)
L_TURF2 = surf((0.10, 0.62, 0.10), 0.6, 0.08, 1.0, 0.2, 0.2)

def do_stadium(b, r):
    """Allianz Arena: şişkin baklava yastıklardan kırmızı / beyaz / mavi dış kabuk."""
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; cx, cy = x + w / 2, y + h / 2
    A, B = w * 0.41, h * 0.40
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07)
    ell(mbf(PITCH, True), cx, cy, 0.5 * A, 0.5 * B, 0.12, 0.0, 1.0)
    wl = mbf(LINEW, True); fa, fb = 0.36 * A, 0.30 * B
    for k in range(0, 10, 2): up(mbf(L_TURF2, True), cx - fa + k * fa / 5, cy - fb, cx - fa + (k + 1) * fa / 5, cy + fb, 0.13)
    up(wl, cx - fa, cy - fb, cx + fa, cy - fb + 0.4, 0.14); up(wl, cx - fa, cy + fb - 0.4, cx + fa, cy + fb, 0.14)
    up(wl, cx - fa, cy - fb, cx - fa + 0.4, cy + fb, 0.14); up(wl, cx + fa - 0.4, cy - fb, cx + fa, cy + fb, 0.14); up(wl, cx - 0.2, cy - fb, cx + 0.2, cy + fb, 0.14)
    loft(mbf(SEATA if MED else P_RED), cx, cy, 0.52 * A, 0.52 * B, 0.8, 0.70 * A, 0.70 * B, 9, -1, 0.8)
    ell(mbf(WHITEM), cx, cy, 0.73 * A, 0.73 * B, 9.1, 0.95, 1.0)
    loft(mbf(SEATB if MED else P_BLUE), cx, cy, 0.73 * A, 0.73 * B, 9.1, 0.90 * A, 0.90 * B, 20, -1, 0.8)
    if MED: K_shell(cx, cy, A, B); K_stadsite(cx, cy, w, h)
    else:
        N, M = 42, 11                                                        # kabuk: N x M baklava
        def pt(i, j, o=0.0):
            t = 2 * math.pi * i / N; p = math.radians(-45 + 135 * j / M); k = 0.80 + 0.29 * math.cos(p)
            return Vector((cx + (A * k + o * math.cos(p)) * math.cos(t), cy + (B * k + o * math.cos(p)) * math.sin(t), 12.2 + (17 + o) * math.sin(p)))
        base = mbf(WHITEM)
        for j in range(M):
            for i in range(N): base.add([tuple(pt(i + di, j + dj, -0.5)) for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1))], out=(math.cos(2 * math.pi * (i + 0.5) / N), math.sin(2 * math.pi * (i + 0.5) / N), 0.3))
        for j in range(1, M):
            for i in range(N):
                ii = i + 0.5 * (j % 2); c = pt(ii, j, 0.9); q = [c + (pt(ii + di, j + dj) - c) * 0.90 for di, dj in ((-0.5, 0), (0, -1), (0.5, 0), (0, 1))]
                s_ = int(2 * ii - j) % 28 // 2; m_ = mbf(L_ST_W if s_ in (0, 7) else L_ST_R if s_ < 7 else L_ST_B); t = 2 * math.pi * ii / N
                for e in range(4): m_.add([tuple(q[e]), tuple(q[(e + 1) % 4]), tuple(c)], out=(math.cos(t), math.sin(t), 0.4))
        # çatı halkası: içe eğimli beyaz membran, makaslar ve ışıklı iç kenar
        loft(mbf(WHITEM), cx, cy, 0.80 * A, 0.80 * B, 29.2, 0.58 * A, 0.58 * B, 27.5, 0, 1.0); loft(mbf(WHITEM), cx, cy, 0.80 * A, 0.80 * B, 27.5, 0.58 * A, 0.58 * B, 26.4, 0, -1.0)
        for i in range(28):
            t = 2 * math.pi * i / 28; c, s_ = math.cos(t), math.sin(t)
            beam(mbf((L_ST_R, L_ST_B)[i % 2]), (cx + 0.80 * A * c, cy + 0.80 * B * s_, 29.6), (cx + 0.58 * A * c, cy + 0.58 * B * s_, 27.9), 0.45)
    gl = EQ2 if MED and not NIGHT else L_lit((0.25, 0.9, 1.0), 8)
    loft(mbf(gl), cx, cy, 0.58 * A, 0.58 * B, 26.2, 0.58 * A, 0.58 * B, 27.9, -1, 0.0)
    if MED:   # merdiven aralıkları, giriş rampaları, turnikeler, köşe otoparkları, kalabalık
        for i in range(36):
            t = 2 * math.pi * i / 36; c, s_ = math.cos(t), math.sin(t); beam(mbf(CONCB), (cx + 0.53 * A * c, cy + 0.53 * B * s_, 1.3), (cx + 0.70 * A * c, cy + 0.70 * B * s_, 9.2), 0.35); beam(mbf(CONCB), (cx + 0.74 * A * c, cy + 0.74 * B * s_, 9.5), (cx + 0.90 * A * c, cy + 0.90 * B * s_, 20.2), 0.35)
        for i in range(12):
            t = 2 * math.pi * (i + 0.5) / 12; c, s_ = math.cos(t), math.sin(t); p0, p1 = Vector((cx + 1.03 * A * c, cy + 1.03 * B * s_, 4.4)), Vector((cx + 1.25 * A * c, cy + 1.25 * B * s_, 0.2)); n = Vector((-s_, c, 0)) * 2.6
            if max(abs(p1.x - cx), abs(p1.y - cy)) < w / 2 - 4:
                mbf(CONCB).add([tuple(p0 + n), tuple(p0 - n), tuple(p1 - n), tuple(p1 + n)], out=(0, 0, 1)); mbf(EQ2).add([tuple(p0 + n), tuple(p1 + n), tuple(p1 + n + Vector((0, 0, 1))), tuple(p0 + n + Vector((0, 0, 1)))], out=tuple(n)); mbf(EQ2).add([tuple(p0 - n), tuple(p1 - n), tuple(p1 - n + Vector((0, 0, 1))), tuple(p0 - n + Vector((0, 0, 1)))], out=tuple(-n))
        for i in range(40):
            t = 2 * math.pi * i / 40; px, py = cx + 1.13 * A * math.cos(t), cy + 1.13 * B * math.sin(t)
            if i % 3 == 0: rbox(CONCB, px - 1.2, py - 0.9, px + 1.2, py + 0.9, 0, 2.8)
        for sx in (-1, 1):
            for sy in (-1, 1):
                up(mbf(GARD, True), *sorted((cx + sx * (w / 2 - 24), cx + sx * (w / 2 - 3)))[:1], *sorted((cy + sy * (h / 2 - 9), cy + sy * (h / 2 - 3)))[:1], max(cx + sx * (w / 2 - 24), cx + sx * (w / 2 - 3)), max(cy + sy * (h / 2 - 9), cy + sy * (h / 2 - 3)), 0.09)
                for _ in range(5): tree_at(cx + sx * r.uniform(w / 2 - 24, w / 2 - 4), cy + sy * r.uniform(h / 2 - 9, h / 2 - 4), r.uniform(2.6, 4))
                if (sx, sy) != (1, 1): continue
        for k in range(18): pcar(cx + w / 2 - 6, cy - 40 + k * 3.0, True, r)
        for _ in range(420):
            t, k = r.uniform(0, 6.283), r.uniform(1.12, 1.30); px, py = cx + A * k * math.cos(t), cy + B * k * math.sin(t)
            if abs(px - cx) < w / 2 - 3 and abs(py - cy) < h / 2 - 3: crowd(px, py, px + 0.1, py + 0.1, 1, r)
    for sx, sy in ((-1, -1), (-1, 1), (1, -1)):    # ışıklı kuleler (öndeki köşe boş: kabuğu kapatmasın)
        px, py = cx + sx * (w / 2 - 11), cy + sy * (h / 2 - 11)
        beam(mbf(EQUIP if MED else WHITEM), (px, py, 0), (px, py, 44), 0.45 if MED else 0.7); beam(mbf(WHITEM), (px - 3, py + 3, 46), (px + 3, py - 3, 46), 1.1 if MED else 1.6)
        beam(mbf(K_flood() if MED and NIGHT else L_lit((1.0, 0.97, 0.85), 10)), (px - 2.4, py + 3.6, 46), (px + 3.6, py - 2.4, 46), 1.2)
    for k in range(int((w + h) / 11)):
        tt = k * 11.0; px, py = (x + 5 + tt, y + 4) if tt < w - 10 else (x + w - 5, y + 4 + tt - (w - 10))
        if py < y + h - 8: tree_at(px, py, r.uniform(3, 4.4))
    for lx, ly in ((x + 10, y + h - 8), (x + w - 10, y + h - 8), (x + w / 2, y + h - 6)): lamp_at(lx, ly)


# ---------- özel yapılar, gerçekçi sürüm (yalnız MED): K_ yardımcıları ----------
def K_aged(rgb, rough=0.8, seam=0.0, panel=0.0, blot=0.25, streak=0.0, grime=0.0, metal=0.0, sky=None, stain=0.0, cell=(1.0, 1.0), sw=0.07):
    """Yaşlanmış kaplama. UV hücresi = levha/panel: dikiş çizgisi, levha başına ton, leke, akıntı, zemine yakın kir, üstte gök yansıması."""
    if SNOW and not sky: return surf(rgb, rough, 0.1, 0.6, 0.1, metal)   # cam kar tutmaz
    if WET: rgb, rough = tuple(c * 0.78 for c in rgb), rough * 0.4
    key = ('ka', tuple(rgb), rough, seam, panel, blot, streak, grime, metal, sky, stain, cell, sw)
    if key in _mc: return _mc[key]
    m, nt, out = mat_base('ka%d' % len(_mc)); N, L = nt.nodes.new, nt.links.new
    def M(op, *q):
        n = N('ShaderNodeMath'); n.operation = op
        for i, v in enumerate(q):
            if hasattr(v, 'node'): L(v, n.inputs[i])
            else: n.inputs[i].default_value = v
        return n.outputs[0]
    def noise(scl, lo, hi, det=5):   # nesne uzayında gürültü -> [lo, hi] çarpanı
        mp = N('ShaderNodeMapping'); mp.inputs['Scale'].default_value = scl; L(tc.outputs['Object'], mp.inputs['Vector'])
        n = N('ShaderNodeTexNoise'); n.inputs['Scale'].default_value = 1.0; n.inputs['Detail'].default_value = det; L(mp.outputs[0], n.inputs['Vector'])
        r_ = N('ShaderNodeMapRange'); L(n.outputs[0], r_.inputs['Value'])
        for k, v in (('From Min', 0.32), ('From Max', 0.68), ('To Min', lo), ('To Max', hi)): r_.inputs[k].default_value = v
        return r_.outputs[0]
    tc = N('ShaderNodeTexCoord'); su, so_ = N('ShaderNodeSeparateXYZ'), N('ShaderNodeSeparateXYZ'); L(tc.outputs['UV'], su.inputs[0]); L(tc.outputs['Object'], so_.inputs[0])
    u, v = M('DIVIDE', su.outputs[0], cell[0]), M('DIVIDE', su.outputs[1], cell[1]); fu, fv = M('FRACT', u), M('FRACT', v)
    f = M('MULTIPLY', noise((0.22,) * 3, 1 - blot, 1 + blot * 0.7), noise((0.045,) * 3, 1 - blot * 0.7, 1 + blot * 0.5))
    if streak: f = M('MULTIPLY', f, noise((1.0, 1.0, 0.07), 1 - streak, 1 + streak * 0.35, 3))
    if panel:
        cb = N('ShaderNodeCombineXYZ'); L(M('FLOOR', u), cb.inputs[0]); L(M('FLOOR', v), cb.inputs[1]); wn = N('ShaderNodeTexWhiteNoise'); wn.noise_dimensions = '3D'; L(cb.outputs[0], wn.inputs['Vector'])
        f = M('MULTIPLY', f, M('MULTIPLY_ADD', wn.outputs['Value'], 2 * panel, 1 - panel))
    if stain: f = M('MULTIPLY', f, M('SUBTRACT', 1.0, M('MULTIPLY', M('MULTIPLY', fv, fv), noise((0.9, 0.9, 0.05), 0.0, stain, 2))))   # dikiş altından süzülen kir
    if seam: f = M('MULTIPLY', f, M('SUBTRACT', 1.0, M('MULTIPLY', M('MAXIMUM', M('GREATER_THAN', M('ABSOLUTE', M('SUBTRACT', fu, 0.5)), 0.5 - sw), M('GREATER_THAN', M('ABSOLUTE', M('SUBTRACT', fv, 0.5)), 0.5 - sw * 0.8)), seam)))
    if grime: f = M('MULTIPLY', f, M('MINIMUM', M('MULTIPLY_ADD', so_.outputs[2], grime / 7, 1 - grime), 1.0))
    mu = N('ShaderNodeVectorMath'); mu.operation = 'SCALE'; mu.inputs[0].default_value = rgb; L(f, mu.inputs['Scale']); col = tinted(nt, mu.outputs[0])
    if sky:
        ge, sn = N('ShaderNodeNewGeometry'), N('ShaderNodeSeparateXYZ'); L(ge.outputs['Normal'], sn.inputs[0]); mx = N('ShaderNodeMixRGB'); mx.blend_type = 'ADD'
        L(M('MULTIPLY', M('POWER', M('MAXIMUM', sn.outputs[2], 0.0), 1.6), f), mx.inputs[0]); L(col, mx.inputs[1]); mx.inputs[2].default_value = (*sky, 1); col = mx.outputs[0]
    b = bsdf(nt, rgb, rough, metal); L(col, b.inputs['Base Color'])
    if sky and NIGHT:   # içeriden süzülen ışık, bölmeden bölmeye değişir
        em = N('ShaderNodeVectorMath'); em.operation = 'SCALE'; em.inputs[0].default_value = (0.62, 0.40, 0.20); L(M('MULTIPLY', M('POWER', f, 3.0), 0.55), em.inputs['Scale']); L(em.outputs[0], b.inputs['Emission Color']); b.inputs['Emission Strength'].default_value = 1.0
    L(b.outputs[0], out.inputs['Surface']); _mc[key] = m
    return m

if MED:
    K_STN = K_aged(lin((0.73, 0.67, 0.57)), 0.88, 0.10, 0.15, 0.24, 0.20, 0.34, cell=(2.6, 1.3)); K_STD = K_aged(lin((0.62, 0.57, 0.49)), 0.9, 0.0, 0.0, 0.2, 0.24, 0.3)
    K_LEAD = K_aged(lin((0.485, 0.49, 0.48)), 0.6, 0.34, 0.11, 0.30, 0.14); K_LEAD2 = K_aged(lin((0.52, 0.52, 0.50)), 0.65, 0.30, 0.12, 0.30, 0.12); K_LEAD3 = K_aged(lin((0.43, 0.44, 0.435)), 0.65, 0.30, 0.12, 0.30, 0.12)
    K_SHD = surf(lin((0.20, 0.17, 0.14)), 0.95, 0.1, 1, 0); K_WIN = surf(lin((0.17, 0.18, 0.19)), 0.3, 0.0, 1, 0)
    K_YARD = surf(lin((0.61, 0.57, 0.50)), 0.92, 0.12, 0.5, 0.1, macro=0.28)
def K_flood():
    """Gece projektör yüzü: koyu kasa içinde iki sıra ayrı lamba."""
    m = glow((1.0, 0.93, 0.78), 0, 3.501); nt = m.node_tree; N, L = nt.nodes.new, nt.links.new; em = next(n for n in nt.nodes if n.type == 'EMISSION')
    if em.inputs['Strength'].links: return m
    def M(op, *a):
        n = N('ShaderNodeMath'); n.operation = op
        for i, v in enumerate(a): L(v, n.inputs[i]) if hasattr(v, 'links') else setattr(n.inputs[i], 'default_value', v)
        return n.outputs[0]
    sp = N('ShaderNodeSeparateXYZ'); L(N('ShaderNodeNewGeometry').outputs['Position'], sp.inputs[0])
    d = [M('SUBTRACT', M('FRACT', v), 0.5) for v in (M('MULTIPLY', M('ADD', sp.outputs[0], sp.outputs[1]), 0.416), M('DIVIDE', M('SUBTRACT', sp.outputs[2], 44.8), 1.2))]
    L(M('MULTIPLY_ADD', M('LESS_THAN', M('ADD', M('MULTIPLY', d[0], d[0]), M('MULTIPLY', d[1], d[1])), 0.08), 2.2, 0.02), em.inputs['Strength'])
    return m
def K_win(): return litm() if NIGHT else K_WIN
def K_up(mb, x0, y0, x1, y1, z, q=1.6): mb.add([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], out=(0, 0, 1), uv=[(x0 / q, y0 / q / 2.5), (x1 / q, y0 / q / 2.5), (x1 / q, y1 / q / 2.5), (x0 / q, y1 / q / 2.5)])
def K_drumwin(cx, cy, rad, z0, z1, n, hw, t0=0.0, t1=2 * math.pi, pier=0.0):
    """Kasnak pencereleri; pier > 0 ise aralarına payanda."""
    for k in range(n):
        t = t0 + (t1 - t0) * (k + 0.5) / n; c, s, R = math.cos(t), math.sin(t), rad + 0.1; Q = lambda q, z: (cx + R * c - q * s, cy + R * s + q * c, z)
        mbf(K_win()).add([Q(-hw, z0), Q(hw, z0), Q(hw, z1 - hw), Q(0, z1), Q(-hw, z1 - hw)], out=(c, s, 0))
        if pier: t += (t1 - t0) / n / 2; beam(mbf(K_STN), (cx + (rad + pier * 0.5) * math.cos(t), cy + (rad + pier * 0.5) * math.sin(t), z0 - 0.8), (cx + (rad + pier * 0.5) * math.cos(t), cy + (rad + pier * 0.5) * math.sin(t), z1 + 0.5), pier)
def K_dome(cx, cy, rad, z, drum, sz=0.8, fin=1.4, nw=0, mat=None, wall=None, half=None, pier=0.0):
    """Kasnak + pencere + saçak + dikişli kurşun kubbe. half = (t0, t1): yarım kubbe."""
    n = max(12, min(64, int(rad * 5) // 4 * 4)); T0, T1 = half or (0.0, 2 * math.pi); n = n // 2 if half else n; wm = mbf(wall or K_STN)
    for (r_, a, c) in ((rad, z, z + drum), (rad * 1.05, z + drum - 0.35, z + drum + 0.05)):
        for i in range(n):
            t0, t1 = T0 + (T1 - T0) * i / n, T0 + (T1 - T0) * (i + 1) / n; wm.add([(cx + r_ * math.cos(t0), cy + r_ * math.sin(t0), a), (cx + r_ * math.cos(t1), cy + r_ * math.sin(t1), a), (cx + r_ * math.cos(t1), cy + r_ * math.sin(t1), c), (cx + r_ * math.cos(t0), cy + r_ * math.sin(t0), c)], out=(math.cos((t0 + t1) / 2), math.sin((t0 + t1) / 2), 0), uv=[(t0 * r_, a), (t1 * r_, a), (t1 * r_, c), (t0 * r_, c)])
    if nw: K_drumwin(cx, cy, rad, z + drum * 0.25, z + drum - 0.5, nw, min(0.62, math.pi * rad / nw * 0.42 * (T1 - T0) / 6.283), T0, T1, pier)
    dome(mbf(mat or K_LEAD), cx, cy, rad * 1.02, z + drum, n, max(4, n // 5), sz, T0, T1)
    if fin: L_finial(cx, cy, z + drum + rad * sz, fin)
def K_minaret(shaft, cap, cx, cy, rad, H_, nb=3):
    """Kare kaide, pabuç, incelen gövde, mukarnas altlıklı şerefeler, sivri kurşun külah."""
    sm = mbf(shaft); zb = H_ * 0.15; q = rad * 1.45; dbox(sm, cx - q, cy - q, cx + q, cy + q, 0, zb); FOOT.append((cx - q, cy - q, cx + q, cy + q)); loft(sm, cx, cy, q, q, zb, rad, rad, zb + rad * 2.2, 1, 0.4, 12)
    zz = [zb + rad * 2.2] + [H_ * (0.80 - 0.17 * (nb - 1 - k)) for k in range(nb)] + [H_]; rr = rad
    for k in range(nb + 1):
        loft(sm, cx, cy, rr, rr, zz[k], rr * 0.95, rr * 0.95, zz[k + 1], 1, 0, 12); rr *= 0.95
        if k < nb: z = zz[k + 1]; loft(sm, cx, cy, rr, rr, z - 1.5, rr * 1.85, rr * 1.85, z, 1, -0.5, 12); cyl(mbf(K_STD), cx, cy, rr * 1.9, z, z + 0.25, 12); loft(sm, cx, cy, rr * 1.9, rr * 1.9, z + 0.25, rr * 1.9, rr * 1.9, z + 1.15, 1, 0, 12); rr *= 0.90
        if k < nb and NIGHT: cyl(mbf(L_RIM), cx, cy, rr * 1.95, z + 0.9, z + 1.2, 12)
    loft(mbf(cap), cx, cy, rr * 1.25, rr * 1.25, H_ - 0.2, 0.05, 0.05, H_ + rad * 6.5, 1, 0.2, 12); L_finial(cx, cy, H_ + rad * 6.5, 1.8)
def K_court(x0, y0, x1, y1, H_=8.0, d=6.0, step=6.4, portal=True):
    """Revaklı avlu: dört kanat, kubbecikler, iç yüzde kemer dizisi, dışta pencere, taç kapı, şadırvan."""
    up(mbf(K_YARD, True), x0, y0, x1, y1, 0.10); W_ = [(x0, y0, x1, y0 + d), (x0, y1 - d, x1, y1), (x0, y0 + d, x0 + d, y1 - d), (x1 - d, y0 + d, x1, y1 - d)]
    for q in W_: walls(mbf(K_STN), *q, 0, H_); K_up(mbf(K_LEAD2), *q, H_)
    ring(mbf(K_STD), x0, y0, x1, y1, H_ - 0.5, H_ + 0.7, 0.5, 0.25); nx, ny = max(3, round((x1 - x0 - d) / step)), max(2, round((y1 - y0 - d) / step))
    for k in range(nx + 1):
        for yy in (y0 + d / 2, y1 - d / 2): K_dome(x0 + d / 2 + k * (x1 - x0 - d) / nx, yy, 2.45, H_, 0.7, 0.8, 0.8)
    for k in range(1, ny):
        for xx in (x0 + d / 2, x1 - d / 2): K_dome(xx, y0 + d / 2 + k * (y1 - y0 - d) / ny, 2.45, H_, 0.7, 0.8, 0.8)
    for face, bb, a0, a1, n in (('y', W_[0], x0 + d, x1 - d, nx - 1), ('x', W_[2], y0 + d, y1 - d, ny - 1)):
        for k in range(n): L_win(face, bb, a0 + (a1 - a0) * (k + 0.5) / n, (a1 - a0) / n * 0.38, 0, H_ - 1.6, K_STD, K_SHD, 0.35)
    bb = (x0, y0, x1, y1); L_wins(bb, 1.2, 3.4, step * 0.7, 0.55, K_STD, 21); L_wins(bb, 4.7, 6.6, step * 0.7, 0.5, K_STD, 22); mx, my = (x0 + x1) / 2, (y0 + y1) / 2
    if portal: P_ = (mx - 4, y1 - 2, mx + 4, y1 + 1.4); walls(mbf(K_STN), *P_, 0, H_ + 4.5); K_up(mbf(K_LEAD2), *P_, H_ + 4.5); ring(mbf(K_STD), *P_, H_ + 3.9, H_ + 5, 0.4, 0.25); L_win('y', P_, mx, 1.7, 0, 8, K_STD, K_SHD, 0.7)
    cyl(mbf(K_STD), mx, my, 2.3, 0.1, 1.2, 8); cyl(mbf(K_SHD), mx, my, 1.9, 1.2, 3.2, 8)   # şadırvan
    for k in range(8): t = math.pi * k / 4; beam(mbf(K_STN), (mx + 3 * math.cos(t), my + 3 * math.sin(t), 0), (mx + 3 * math.cos(t), my + 3 * math.sin(t), 3.4), 0.18)
    loft(mbf(K_LEAD3), mx, my, 3.9, 3.9, 3.3, 1.7, 1.7, 4.6, 1, 1, 8); K_dome(mx, my, 1.7, 4.6, 0.3, 0.9, 1.0)

def K_suleymaniye(b, r):
    """Ön cami: iki yarım kubbe + yanlarda kemerli alınlık, ağırlık kuleleri, kademeli payandalar, küçük kubbe sıraları, revaklı avlu, dört minare."""
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; mx = x + w / 2; S_ = 27.0; y0 = y + 13; my, y1 = y0 + S_, y0 + 2 * S_; st, ld = mbf(K_STN), mbf(K_LEAD); yc = y1 + 40
    courtyard(b, r, yc, False); up(mbf(K_YARD, True), mx - 40, y0 - 6, mx + 40, yc + 5, 0.085)
    bb = (mx - S_, y0, mx + S_, y1); walls(st, *bb, 0, 14); K_up(ld, *bb, 14); ring(mbf(K_STD), *bb, 13.2, 14.7, 0.6, 0.35); ring(mbf(K_STD), *bb, 6.4, 6.8, 0.4, 0.2)
    L_wins(bb, 1.6, 5.4, 4.5, 0.95, K_STD, 31); L_wins(bb, 7.8, 12, 4.5, 1.0, K_STD, 32)
    walls(st, mx - 15.5, y0 + 0.8, mx + 15.5, y1 - 0.8, 14, 19); K_up(ld, mx - 15.5, y0 + 0.8, mx + 15.5, y1 - 0.8, 19); L_wins((mx - 15.5, y0 + 0.8, mx + 15.5, y1 - 0.8), 15.2, 18, 3.4, 0.6, K_STD, 33)
    cb = (mx - 14, my - 14, mx + 14, my + 14); walls(st, *cb, 14, 31); K_up(ld, *cb, 31); ring(mbf(K_STD), *cb, 30.2, 31.5, 0.6, 0.35)
    for q, m_, o in ((12.4, K_STD, 0.12), (11.3, K_STN, 0.24)):   # +x alınlığı: büyük askı kemeri ve pencere sıraları
        mbf(m_).add([(cb[2] + o, my + q * math.cos(t), 18.2 + q * math.sin(t)) for t in [math.pi * k / 20 for k in range(21)]], out=(1, 0, 0), uv=[(q * math.cos(math.pi * k / 20), q * math.sin(math.pi * k / 20)) for k in range(21)])
    for z0, n in ((19.2, 7), (22.6, 5), (25.9, 3)):
        for k in range(n): L_arch(mbf(K_win()), 'x', cb, my + (k - (n - 1) / 2) * 2.7, 0.72, z0, z0 + 2.5, 0.36)
    for sg in (-1, 1):
        t0 = 0.0 if sg > 0 else math.pi; K_dome(mx, my + sg * 13.6, 12.4, 19, 5.2, 0.52, 0, 13, half=(t0, t0 + math.pi), pier=0.35)
        for q in (-1, 1): K_dome(mx + q * 10.2, my + sg * 21.2, 4.7, 19, 1.4, 0.7, 0, 9)
        for q in (-1, 1):
            K_dome(mx + q * 21.2, my + sg * 21.2, 4.9, 14, 2.4, 0.78, 1.5, 12); K_dome(mx + q * 21.2, my + sg * 8.6, 3.2, 14, 1.4, 0.8, 1.2, 8)
            tx, ty = mx + q * 15.2, my + sg * 15.2; cyl(st, tx, ty, 2.7, 14, 34.5, 8); K_dome(tx, ty, 2.7, 34.5, 1.8, 0.95, 1.4, 8)   # ağırlık kulesi
            for k, (a, zt) in enumerate(((14, 27.5), (18.5, 22.5), (23, 17.5))):   # kademeli payanda
                xa, xb = sorted((mx + q * a, mx + q * (a + 4.6 + (k == 2) * 1.2))); dbox(st, xa, ty - 1.5, xb, ty + 1.5, 0 if k == 2 else 14, zt); K_up(mbf(K_LEAD3), xa - 0.1, ty - 1.7, xb + 0.1, ty + 1.7, zt + 0.05)
        K_dome(mx + sg * 21.2, my, 4.0, 14, 1.6, 0.8, 1.3, 9)
        K_minaret(K_STN, K_LEAD3, mx + sg * 27.4, y1 + 1.2, 1.35, 62, 3); K_minaret(K_STN, K_LEAD3, mx + sg * 25.6, yc - 0.6, 1.2, 47, 2)
    K_dome(mx, my, 13.0, 31, 4.6, 0.80, 4.2, 30, pier=0.42)
    K_court(mx - 25, y1, mx + 25, yc)
    q = (x + 5, y + 24, x + 15, y + h - 16); walls(st, *q, 0, 5.5); K_up(mbf(K_LEAD2), *q, 5.5); L_wins(q, 1.2, 3.8, 5, 0.8, K_STD, 34)   # medrese kanadı
    for k in range(17): K_dome(x + 7.6 + 4.8 * (k % 2), q[1] + 3 + k * (q[3] - q[1] - 6) / 16, 2.3, 5.5, 0.6, 0.8, 0.7)
    for k in range(4): dbox(st, x + 5.6, q[1] + 12 + k * 26, x + 6.6, q[1] + 13 + k * 26, 5.5, 9)
    qx, qy = x + w - 14, y + 30; cyl(st, qx, qy, 4.6, 0, 6.5, 8); L_wins((qx - 3.2, qy - 3.2, qx + 4.3, qy + 4.3), 1.5, 4.5, 3.2, 0.6, K_STD, 35); K_dome(qx, qy, 4.0, 6.5, 1.8, 0.85, 1.6, 8)   # türbe
    ring(mbf(K_STD), x + 2.5, y + 2.5, x + w - 2.5, y + h - 2.5, 0, 1.7, 0.6)
    tr = random.Random(77)
    for k in range(34):   # dış avlu ağaçları
        sg = tr.choice((-1, 1)); tree_at(mx + sg * tr.uniform(33, 40) if sg < 0 else mx + tr.uniform(36, 52), y + 12 + k * 3.9, tr.uniform(2.6, 4.4))
    crowd(mx - 18, y1 + 8, mx + 18, yc - 8, 26, tr); crowd(mx - 6, yc + 4, mx + 6, y + h - 6, 24, tr); crowd(mx + 29, y0, mx + 34, yc, 14, tr)
    return yc

def K_vault(gm, ax, a0, a1, c, rad, z0, n=16, bay=2.6):
    """Cam tonoz: bölmeler gölgelendiricide (UV tam sayı = kayıt), taşıyıcı kaburga ince koyu çelik."""
    P = lambda a, t, o=0.0: (a, c + (rad + o) * math.cos(t), z0 + (rad + o) * math.sin(t)) if ax == 'x' else (c + (rad + o) * math.cos(t), a, z0 + (rad + o) * math.sin(t))
    N = round((a1 - a0) / bay); T = [math.pi * k / n for k in range(n + 1)]; A_ = [a0 + (a1 - a0) * i / N for i in range(N + 1)]
    for k in range(n):
        co_, si = math.cos((T[k] + T[k + 1]) / 2), math.sin((T[k] + T[k + 1]) / 2)
        for i in range(N): mbf(gm[0]).add([P(A_[i], T[k]), P(A_[i + 1], T[k]), P(A_[i + 1], T[k + 1]), P(A_[i], T[k + 1])], out=(0, co_, si) if ax == 'x' else (co_, 0, si), uv=[(i, k), (i + 1, k), (i + 1, k + 1), (i, k + 1)])
        for a in A_[::4]: beam(mbf(K_STL), P(a, T[k], 0.1), P(a, T[k + 1], 0.1), 0.24)
    for t, q in ((T[n // 2], 0.42), (T[n // 4], 0.15), (T[-1 - n // 4], 0.15), (T[1], 0.3), (T[-2], 0.3)): beam(mbf(EQ2 if q > 0.4 else K_STL), P(a0, t, 0.2), P(a1, t, 0.2), q)   # mahya yürüyüş yolu, aşıklar, dere
    pts = [P(a1, t) for t in T]; mbf(gm[-1]).add(pts, out=(1, 0, 0) if ax == 'x' else (0, 1, 0), uv=[(q[1 if ax == 'x' else 0] / bay, q[2] / bay) for q in pts])
    for k in range(n): beam(mbf(K_STL), pts[k], pts[k + 1], 0.35)
if MED:
    K_STL = surf(lin((0.27, 0.29, 0.30)), 0.5, 0.06, 1, 0, 0.3); K_GLS = K_aged(lin((0.27, 0.31, 0.32)), 0.16, 0.55, 0.26, 0.20, 0.0, 0.0, 0.25, lin((0.38, 0.40, 0.40)), sw=0.05); K_ZN = K_aged(lin((0.60, 0.61, 0.60)), 0.55, 0.22, 0.08, 0.22)
def K_mallroof(x0, x1, y0, y1, yf0, yf1, z):
    """AVM düz çatısı: yamalı membran, tesisat katı, soğutma grupları, kanallar, ışıklık, ek yapı."""
    q = random.Random(4242)
    for ya, yb, n in ((y0, y1, 16), (yf0, yf1, 14)):
        for _ in range(n): s, t = q.uniform(7, 20), q.uniform(3, min(9, yb - ya)); a, c = q.uniform(x0, x1 - s), q.uniform(ya, yb - t); paintas(jit(q.choice(FLATC[3:]), q)); up(mbf(ROOFP), a, c, a + s, c + t, z + 0.04 + _ * 0.004)
    paintas(jit((0.66, 0.63, 0.58), q)); dbox(mbf(WALLP), x0 + 6, y0 + 1, x0 + 30, y0 + 10, z, z + 5.5, False); paintas(FLATC[4]); up(mbf(ROOFP), x0 + 6, y0 + 1, x0 + 30, y0 + 10, z + 5.5); paintas(); ring(mbf(CONCB), x0 + 6, y0 + 1, x0 + 30, y0 + 10, z + 5.3, z + 6.1, 0.35, 0.1)
    dbox(mbf(LOUV), x0 + 36, y0 + 1, x0 + 52, y0 + 8, z, z + 4.2); a = x0 + 33
    for k in range(9): c = x0 + 7.5 + k * 2.5; dbox(mbf(EQ2), c, y0 + 3 + 3 * (k % 2), c + 1.7, y0 + 5 + 3 * (k % 2), z + 5.5, z + 6.8)
    for k in range(6):   # soğutma grubu + fanlar
        c = x0 + 55 + k * 5.2; dbox(mbf(EQUIP), c, y0 + 1.5, c + 4, y0 + 7.5, z + 0.5, z + 3)
        for s in range(3): cyl(mbf(DMET), c + 2, y0 + 2.6 + s * 1.9, 0.8, z + 3, z + 3.25, 10)
    for ya, xa, xb in ((y1 - 2.4, x0 + 4, x1 - 4), (y0 + 10.6, x0 + 34, x1 - 12)): dbox(mbf(EQ2), xa, ya, xb, ya + 1.1, z + 0.5, z + 1.5); [dbox(mbf(CONCD), xa + k * 6, ya, xa + k * 6 + 0.3, ya + 1.1, z, z + 0.5) for k in range(int((xb - xa) / 6))]
    for k in range(5): c = x0 + 56 + k * 7; dbox(mbf(CONCB), c, y0 + 12.4, c + 5, y0 + 14.6, z, z + 0.6); hip(mbf(K_GLS), c + 0.2, y0 + 12.6, c + 4.8, y0 + 14.4, z + 0.6, 0.8, 0.8)
    xm = (x0 + x1 - 29) / 2   # ön şeritler: ışıklık, kanal, küçük üniteler
    for sg in (-1, 1):
        a = xm + sg * 40; dbox(mbf(EQ2), a - 22, yf0 + 0.6, a + 22, yf0 + 1.5, z + 0.5, z + 1.3)
        for k in range(5): c = a - 20 + k * 9; hip(mbf(K_GLS), c, yf1 - 3.4, c + 4.4, yf1 - 1.4, z + 0.3, 0.7, 0.8); dbox(mbf(EQUIP), c + 5.4, yf1 - 3.6, c + 7.4, yf1 - 1.8, z + 0.3, z + 1.9)

def K_bulb(x, y, z, i=0, s_=0.32):   # gündüz sönük, küçük ampul; gece eskisi gibi
    if NIGHT: bulb(x, y, z, i, s_)
    else: dbox(mbf(L_TENT), x - s_ * 0.5, y - s_ * 0.5, x + s_ * 0.5, y + s_ * 0.5, z - s_ * 0.5, z + s_ * 0.5)
def K_drop(tx, ty):
    """Serbest düşüş kulesi: çelik kafes direk, koltuk halkası, tepe makarası."""
    q = 1.2; H_ = 42; C_ = [(-q, -q), (q, -q), (q, q), (-q, q)]; FOOT.append((tx - 3, ty - 3, tx + 3, ty + 3))
    for k, (a, c) in enumerate(C_):
        a2, c2 = C_[(k + 1) % 4]; beam(mbf(P_BLUE), (tx + a, ty + c, 0), (tx + a, ty + c, H_), 0.22)
        for j in range(14): z = 3.0 * j; s = j % 2; beam(mbf(EQ2), (tx + (a2 if s else a), ty + (c2 if s else c), z), (tx + (a if s else a2), ty + (c if s else c2), z + 3), 0.1); beam(mbf(EQ2), (tx + a, ty + c, z + 3), (tx + a2, ty + c2, z + 3), 0.09)
    dbox(mbf(P_WHITE), tx - 1.7, ty - 1.7, tx + 1.7, ty + 1.7, H_, H_ + 1.6); ring(mbf(P_RED), tx - 2.7, ty - 2.7, tx + 2.7, ty + 2.7, 30, 31.0, 0.9); ring(mbf(K_SHD), tx - 2.9, ty - 2.9, tx + 2.9, ty + 2.9, 29.0, 30, 0.6)
def K_wheel(ang):
    """Dönen çark: kafes çift çember, gergi telleri, göbek, dik asılı camlı kabinler. 30 derecede kendini yineler (döngü dikişsiz), o yüzden kabinlerin hepsi aynı dört tonda."""
    wx, wy, WR, WZ = FAIR['wheel']; mbs = {}; n0 = len(FOOT)
    def M(m): return mbs.setdefault(m.name, (MB(), m))[0]
    P = lambda R, t, dy: (wx + R * math.cos(ang + t), wy + dy, WZ + R * math.sin(ang + t)); st = 2 * math.pi / 48; W_, E_ = M(P_WHITE), M(EQ2)
    for i in range(48):
        t0, t1 = i * st, (i + 1) * st
        for dy in (-1.3, 1.3): beam(W_, P(WR, t0, dy), P(WR, t1, dy), 0.2); beam(E_, P(WR - 2, t0, 0) if i % 2 else P(WR, t0, dy), P(WR, t1, dy) if i % 2 else P(WR - 2, t1, 0), 0.08)
        beam(W_, P(WR - 2, t0, 0), P(WR - 2, t1, 0), 0.17)
        if i % 2 == 0: beam(E_, P(WR, t0, -1.3), P(WR, t0, 1.3), 0.09)
        if NIGHT: x, y, z = P(WR + 0.25, t0, 1.45); dbox(M(K_RIML), x - 0.2, y - 0.2, x + 0.2, y + 0.2, z - 0.2, z + 0.2)
    for i in range(24):   # gergi telleri: göbeğe teğet, dönüşümlü
        for dy in (-1, 1): beam(M(DMET), P(1.3, i * 2 * st + (0.9 if i % 2 else -0.9), dy * 1.7), P(WR - 2, i * 2 * st, 0), 0.055)
    for s in (-1.9, 1.5): D_ = [[P(1.5, k * math.pi / 6, dy) for k in range(12)] for dy in (s, s + 0.4)]; W_.add(D_[1], out=(0, 1, 0)); [W_.add([D_[0][k], D_[0][k - 1], D_[1][k - 1], D_[1][k]], out=(math.cos(ang + (k - 0.5) * math.pi / 6), 0, math.sin(ang + (k - 0.5) * math.pi / 6))) for k in range(12)]
    beam(M(DMET), (wx, wy - 2.2, WZ), (wx, wy + 2.2, WZ), 0.6)
    for i in range(12):   # kabin: askı, tavan, cam, alt gövde
        gx, _, gz = P(WR, i * math.pi / 6, 0); beam(M(DMET), (gx, wy - 1.3, gz), (gx, wy + 1.3, gz), 0.14)
        for dy in (-1, 1): beam(M(DMET), (gx, wy + dy, gz), (gx, wy + dy * 0.7, gz - 0.9), 0.07)
        dbox(M(K_CAB[2]), gx - 1.25, wy - 1.0, gx + 1.25, wy + 1.0, gz - 1.05, gz - 0.8); dbox(M(K_CAB[2]), gx - 0.8, wy - 0.65, gx + 0.8, wy + 0.65, gz - 0.8, gz - 0.6)
        dbox(M(K_CAB[3]), gx - 1.3, wy - 1.05, gx + 1.3, wy + 1.05, gz - 2.35, gz - 1.05); [dbox(M(K_CAB[0]), gx + a - 0.09, wy - 1.1, gx + a + 0.09, wy + 1.1, gz - 2.35, gz - 1.05) for a in (-1.27, 0, 1.27)]
        dbox(M(K_CAB[0]), gx - 1.4, wy - 1.15, gx + 1.4, wy + 1.15, gz - 3.0, gz - 2.35); dbox(M(K_CAB[1]), gx - 1.2, wy - 0.95, gx + 1.2, wy + 0.95, gz - 3.4, gz - 3.0)
    del FOOT[n0:]
    return [mb.build('wh', m) for mb, m in mbs.values()]

def K_shell(cx, cy, A, B):
    """Stadyum kabuğu: panel panel yaşlanmış ETFE yastıklar, zemin açıklığı ve V ayaklar, kat hattı, çelik kafesli çatı halkası."""
    q = random.Random(909); N, M_ = 84, 14; el = lambda k, t, z: (cx + A * k * math.cos(t), cy + B * k * math.sin(t), z)
    def pt(i, j, o=0.0):
        t = 2 * math.pi * i / N; p = math.radians(-14 + 104 * j / M_); k = 0.80 + 0.27 * math.cos(p); return Vector((cx + (A * k + o * math.cos(p)) * math.cos(t), cy + (B * k + o * math.cos(p)) * math.sin(t), 12.4 + (16.6 + o) * math.sin(p)))
    base = mbf(K_JNT); zb = pt(0, 0).z; kb = 0.80 + 0.27 * math.cos(math.radians(14))
    for j in range(M_):
        for i in range(N): base.add([tuple(pt(i + di, j + dj, -0.35)) for di, dj in ((0, 0), (1, 0), (1, 1), (0, 1))], out=(math.cos(2 * math.pi * (i + 0.5) / N), math.sin(2 * math.pi * (i + 0.5) / N), 0.3))
    ph = [q.uniform(0, 6.28) for _ in range(4)]
    for j in range(1, M_):
        for i in range(N):
            ii = i + 0.5 * (j % 2); c = pt(ii, j, 0.42); e_ = [pt(ii + di, j + dj, 0.0) for di, dj in ((-0.5, 0), (0, -1), (0.5, 0), (0, 1))]; e_ = [c + (v - c) * 0.93 for v in e_]; t = 2 * math.pi * ii / N
            f = 0.95 + 0.035 * math.sin(2 * t + ph[0]) + 0.03 * math.sin(5 * t + j * 0.5 + ph[1]) + q.uniform(-0.055, 0.055); u_ = q.random(); wm = q.uniform(-0.012, 0.012) - 0.004 * (M_ - j) / M_
            f = f * q.uniform(1.14, 1.24) if u_ < 0.08 else f * q.uniform(0.62, 0.84) if u_ < 0.22 else f; f *= 0.80 + 0.20 * min(1, (j - 1) / 5)
            paintas(tuple(min(0.95, v * f) for v in (0.72 + wm, 0.70, 0.66 - wm))); uvc = (i + 0.5, j + 0.5); uve = ((i + 0.02, j + 0.5), (i + 0.5, j + 0.02), (i + 0.98, j + 0.5), (i + 0.5, j + 0.98))
            for e in range(4): mbf(K_ETFE).add([tuple(e_[e]), tuple(e_[(e + 1) % 4]), tuple(c)], out=(math.cos(t), math.sin(t), 0.4), uv=[uve[e], uve[(e + 1) % 4], uvc])
    paintas()
    for i in range(N):   # etek kirişi, kat hattı, üst oluk
        for j, o, th, m_ in ((0, 0.1, 0.5, CONCB), (5, 0.45, 0.3, K_STL), (M_, 0.3, 0.45, EQ2)): beam(mbf(m_), tuple(pt(i, j, o)), tuple(pt(i + 1, j, o)), th)
    nb = 72
    for i in range(nb):   # içeri çekilmiş zemin kat: gişe açıklıkları, cam, beton ayaklar
        t0, t1 = 2 * math.pi * i / nb, 2 * math.pi * (i + 1) / nb; o = (math.cos(t0), math.sin(t0), 0); k = q.random()
        mbf(K_SHD if i % 3 == 0 else K_win() if NIGHT and k < 0.6 else L_PANE if k < 0.55 else CONCB).add([el(0.95, t0, 0), el(0.95, t1, 0), el(0.95, t1, zb + 0.6), el(0.95, t0, zb + 0.6)], out=o); mbf(CONCD).add([el(0.95, t0, zb), el(0.95, t1, zb), el(kb, t1, zb), el(kb, t0, zb)], out=(0, 0, -1))
        if i % 2 == 0:
            for s in (-0.035, 0.035): beam(mbf(CONCB), el(1.01, t0, 0), el(kb - 0.005, t0 + s, zb), 0.42)
    nr = 60; z = lambda k: 27.6 + (k - 0.58) / 0.22 * 1.7   # çatı halkası: radyal panel, üstünde kafes makas + çember kabloları
    for i in range(nr):
        t0, t1 = 2 * math.pi * i / nr, 2 * math.pi * (i + 1) / nr
        for k0, k1, c in ((0.58, 0.635, (0.60, 0.63, 0.64)), (0.635, 0.72, (0.72, 0.71, 0.68)), (0.72, 0.81, (0.69, 0.68, 0.65))): paintas(jit(c, q, 0.035)); mbf(K_ETFE).add([el(k0, t0, z(k0)), el(k0, t1, z(k0)), el(k1, t1, z(k1)), el(k1, t0, z(k1))], out=(0, 0, 1), uv=[(i + 0.02, 0.9), (i + 0.98, 0.9), (i + 0.98, 0.1), (i + 0.02, 0.1)])
        paintas(); mbf(K_JNT).add([el(0.58, t0, 26.6), el(0.58, t1, 26.6), el(0.81, t1, 28), el(0.81, t0, 28)], out=(0, 0, -1))
        for k_, z_, th in ((0.585, 30.2, 0.16), (0.70, 30.2, 0.13), (0.585, 27.7, 0.3)): beam(mbf(K_STL), el(k_, t0, z_), el(k_, t1, z_), th)
        if i % 2 == 0:
            beam(mbf(EQ2), el(0.585, t0, 30.2), el(0.80, t0, 30.2), 0.2); beam(mbf(EQ2), el(0.585, t0, 27.8), el(0.585, t0, 30.2), 0.16)   # düz üst başlık + dikme + çapraz
            for a in range(4): k_ = 0.585 + a * 0.054; beam(mbf(EQ2), el(k_, t0, z(k_) if a % 2 else 30.2), el(k_ + 0.054, t0, 30.2 if a % 2 else z(k_ + 0.054)), 0.1)
            beam(mbf(EQ2), el(0.60, t0 + 0.02, z(0.6) + 0.4), el(0.60, t0 + 0.07, z(0.6) + 0.4), 0.3)
def K_stadsite(cx, cy, w, h):
    """Çevre: gişe kulübeleri, turnike sıraları, bariyer, servis alanı (kamyon, konteyner)."""
    q = random.Random(515)
    for a in (28, 62, 118, 152, 208, 242, 298, 332):
        t = math.radians(a); px, py = cx + math.cos(t) * w * 0.49, cy + math.sin(t) * h * 0.485
        for k in range(-3, 4): sx_, sy_ = px - math.sin(t) * k * 1.9, py + math.cos(t) * k * 1.9; dbox(mbf(DMET), sx_ - 0.25, sy_ - 0.25, sx_ + 0.25, sy_ + 0.25, 0, 1.2)
        for k in (-1, 1): sx_, sy_ = px - math.sin(t) * k * 8.5, py + math.cos(t) * k * 8.5; paintas(jit((0.70, 0.67, 0.61), q)); dbox(mbf(WALLP), sx_ - 1.6, sy_ - 1.6, sx_ + 1.6, sy_ + 1.6, 0, 2.8, False); paintas(); dbox(mbf(EQ2), sx_ - 2.1, sy_ - 2.1, sx_ + 2.1, sy_ + 2.1, 2.8, 3.1); fbx('y', (sx_ - 1.6, sy_ - 1.6, sx_ + 1.6, sy_ + 1.6), mbf(K_win()), sx_ - 1.1, sx_ + 1.1, 0, 0.08, 1.1, 2.1)
    ax, ay = cx + w / 2 - 20, cy + h / 2 - 24; up(mbf(K_ASPH, True), ax, ay, ax + 17, ay + 14, 0.085); NOTREE.append((ax - 2, ay - 2, ax + 19, ay + 16))
    for k in range(3): a = ax + 1.5 + k * 5; dbox(mbf(P_WHITE if k != 1 else EQ2), a, ay + 1, a + 2.6, ay + 8, 0.7, 3.7); dbox(mbf(CARM[k]), a + 0.1, ay + 8.3, a + 2.5, ay + 10.2, 0.5, 2.7); dbox(mbf(DMET), a + 0.2, ay + 1.4, a + 2.4, ay + 9.6, 0.1, 0.7)
    for k in range(3): dbox(mbf((P_BLUE, P_ORG, P_GREEN)[k]), ax + 1 + k * 5, ay + 11.6, ax + 5.2 + k * 5, ay + 13.4, 0.1, 2.3)
if MED:
    K_ASPH = surf(lin((0.395, 0.385, 0.37)), 0.92, 0.26, 0.24, 0.2, macro=0.40); K_TURF = surf(lin((0.36, 0.43, 0.25)), 0.95, 0.2, 0.3, 0.1, macro=0.4); K_ASP2, K_ASP3 = surf(lin((0.335, 0.33, 0.325)), 0.92, 0.2, 0.3, 0.1, macro=0.3), surf(lin((0.44, 0.43, 0.41)), 0.92, 0.2, 0.3, 0.1, macro=0.3); K_JNT = surf(lin((0.46, 0.46, 0.45)), 0.7, 0.14, 0.4, 0, macro=0.3); K_ETFE = K_aged(WB, 0.55, 0.0, 0.0, 0.16, 0.24, stain=0.48)

def K_carousel(mx, my):
    """Atlıkarınca: basamaklı platform, aynalı orta gövde, iki sıra at, konik dilimli çadır, saçak eteği, alem."""
    q = random.Random(66); el = lambda r_, t, z: (mx + r_ * math.cos(t), my + r_ * math.sin(t), z); n = 24; C0, C1 = K_TNA, K_TNB
    cyl(mbf(CONCB), mx, my, 10.4, 0.1, 0.6, 24); cyl(mbf(WOODD), mx, my, 9.4, 0.6, 1.2, 24); cyl(mbf(P_YEL), mx, my, 2.6, 1.2, 7.4, 12)
    for k in range(12): t = math.pi * k / 6; K = [el(2.65, t + s * 0.17, z) for s, z in ((-1, 2.2), (1, 2.2), (1, 5.8), (-1, 5.8))]; mbf((L_PANE, P_RED)[k % 2]).add(K, out=(math.cos(t), math.sin(t), 0))
    for k in range(n):
        t0, t1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n; o = (math.cos((t0 + t1) / 2), math.sin((t0 + t1) / 2)); m_ = mbf((C0, C1)[k % 2]); mv = mbf((C1, C0)[k % 2])
        for r0, z0, r1, z1 in ((10.8, 7.3, 6.0, 10.6), (6.0, 10.6, 2.1, 14.2), (2.5, 16.0, 0.0, 19.6)): m_.add([el(r0, t0, z0), el(r0, t1, z0), el(r1, t1, z1), el(r1, t0, z1)] if r1 else [el(r0, t0, z0), el(r0, t1, z0), (mx, my, z1)], out=(*o, 0.7))
        mbf(P_YEL if k % 2 else C0).add([el(2.1, t0, 14.0), el(2.1, t1, 14.0), el(2.1, t1, 16.1), el(2.1, t0, 16.1)], out=(*o, 0))   # fener
        mv.add([el(10.8, t0, 7.3), el(10.8, t1, 7.3), el(10.8, t1, 6.2), el(10.8, (t0 + t1) / 2, 5.6), el(10.8, t0, 6.2)], out=(*o, 0)); mbf(K_SHD).add([el(10.7, t0, 7.2), el(10.7, t1, 7.2), (mx, my, 7.4)], out=(0, 0, -1))
    beam(mbf(GOLDM), (mx, my, 19.4), (mx, my, 22), 0.2); dbox(mbf(P_RED), mx, my - 0.05, mx + 1.6, my + 0.05, 21, 22)
    for k in range(20):   # atlar
        t = 2 * math.pi * k / 20; r_ = 8.3 if k % 2 else 5.9; zz = 2.4 + 0.7 * math.sin(k * 2.1); px, py, _ = el(r_, t, 0); c, s = -math.sin(t), math.cos(t); m_ = mbf(q.choice((P_WHITE, WOODD, P_WHITE, DMET, P_ORG)))
        beam(mbf(GOLDM), (px, py, 1.2), (px, py, 7.3), 0.1); beam(m_, (px - c * 0.9, py - s * 0.9, zz), (px + c * 0.8, py + s * 0.8, zz), 0.36); beam(m_, (px + c * 0.7, py + s * 0.7, zz), (px + c * 1.3, py + s * 1.3, zz + 1.0), 0.24)
        for a in (-0.7, 0.6): beam(m_, (px + c * a, py + s * a, zz), (px + c * (a + 0.25), py + s * (a + 0.25), zz - 1.0), 0.13)
    for k in range(24):   # çevre korkuluğu
        if k % 8: a, c = el(12.6, 2 * math.pi * k / 24, 1.1), el(12.6, 2 * math.pi * (k + 1) / 24, 1.1); beam(mbf(EQ2), a, c, 0.08); beam(mbf(EQ2), (a[0], a[1], 0), a, 0.08)
if MED: K_CAB = (surf(lin((0.78, 0.75, 0.68)), 0.5, 0.05, 1, 0), surf(lin((0.47, 0.55, 0.57)), 0.5, 0.05, 1, 0), surf(lin((0.66, 0.40, 0.33)), 0.55, 0.05, 1, 0), glow((1.0, 0.72, 0.42), 0, 1.2) if NIGHT else surf(lin((0.27, 0.32, 0.35)), 0.15, 0, 1, 0, 0.3)); K_RIML = L_lit((1.0, 0.70, 0.38), 5)
if MED: K_TNA, K_TNB = surf(lin((0.74, 0.70, 0.62)), 0.88, 0.14, 0.5, 0.1, macro=0.3), surf(lin((0.62, 0.42, 0.36)), 0.88, 0.16, 0.5, 0.1, macro=0.3)

# okul
if MED:
    K_BRW = [facade(WB, p_, 4.2, m_, MGL) for p_, m_ in ((3.2, 1.7), (4.4, 1.6), (2.7, 1.5))]; K_BRP = K_aged(WB, 0.9, 0.0, 0.0, 0.18, 0.16, 0.1); K_PAT = K_aged(WB, 0.75, 0.24, 0.11, 0.34, 0.12, cell=(1.5, 5.0))
K_PATC = ((0.43, 0.49, 0.44), (0.47, 0.51, 0.45), (0.40, 0.45, 0.42), (0.50, 0.53, 0.46), (0.41, 0.43, 0.40))
def K_wing(x0, y0, x1, y1, fl, q, wc, roof='x', rh=6.0, hipk=0.0, fw=0, dorm=0, bays=3, kalkan=False):
    """Okul kanadı: taş subasman, tuğla cephe, silme; çatı göz göz ayrı patina. roof: 'x'/'y' mahya yönü, None = düz."""
    zt = 2.4 + 4.2 * fl; bb = (x0, y0, x1, y1); walls(mbf(K_STN), x0 - 0.15, y0 - 0.15, x1 + 0.15, y1 + 0.15, 0, 2.4); ring(mbf(K_STD), *bb, 2.2, 2.5, 0.3, 0.2); wc = jit(wc, q, 0.035); paintas(wc); walls(mbf(K_BRW[fw]), *bb, 2.4, zt); paintas()
    ring(mbf(K_STD), *bb, zt - 0.5, zt + 0.15, 0.5, 0.3); ring(mbf(K_STD), *bb, 6.35, 6.65, 0.3, 0.12)
    if roof is None:
        paintas(jit(FLATC[4], q)); up(mbf(ROOFP), *bb, zt); paintas(wc); ring(mbf(WALLP), *bb, zt, zt + 1.0, 0.45, 0.0); paintas(); roofkit(x0 + 1, y0 + 1, x1 - 1, y1 - 1, zt, q, (0.66, 0.62, 0.56), 1.3); return zt
    Q = (lambda a, c, z: (a, c, z)) if roof == 'x' else (lambda a, c, z: (c, a, z)); a0, a1, c0, c1 = (x0, x1, y0, y1) if roof == 'x' else (y0, y1, x0, x1); cm, ov = (c0 + c1) / 2, 0.7; e = ov * rh / (cm - c0); sl = math.hypot(cm - c0 + ov, rh + e); A0, A1 = a0 - ov, a1 + ov
    for s in (-1, 1):
        c = c0 - ov if s < 0 else c1 + ov
        for k in range(bays):
            t0, t1 = k / bays, (k + 1) / bays; b0, b1 = A0 + (A1 - A0) * t0, A0 + (A1 - A0) * t1; h0, h1 = A0 + hipk + (A1 - A0 - 2 * hipk) * t0, A0 + hipk + (A1 - A0 - 2 * hipk) * t1
            paintas(jit(q.choice(K_PATC), q, 0.04)); mbf(K_PAT).add([Q(b0, c, zt - e), Q(b1, c, zt - e), Q(h1, cm, zt + rh), Q(h0, cm, zt + rh)], out=Q(0, s, 1), uv=[(b0, 0), (b1, 0), (h1, sl), (h0, sl)])
        a, h_ = (A0, A0 + hipk) if s < 0 else (A1, A1 - hipk)
        if hipk: paintas(jit(q.choice(K_PATC), q, 0.04)); mbf(K_PAT).add([Q(a, c0 - ov, zt - e), Q(a, c1 + ov, zt - e), Q(h_, cm, zt + rh)], out=Q(s, 0, 0.8), uv=[(c0, 0), (c1, 0), (cm, sl)])
        else: paintas(wc); a = a0 if s < 0 else a1; mbf(K_BRP).add([Q(a, c0, zt), Q(a, c1, zt), Q(a, cm, zt + rh)], out=Q(s, 0, 0))
    paintas(); beam(mbf(K_STD), Q(A0 + hipk, cm, zt + rh), Q(A1 - hipk, cm, zt + rh), 0.22)
    if kalkan:   # çatıyı aşan yangın / kalkan duvarları
        for a in (a0, a1):
            for d_, s in ((-0.45, -1), (0.45, 1)): paintas(wc); mbf(K_BRP).add([Q(a + d_, c0 - 0.4, zt - 0.6), Q(a + d_, c1 + 0.4, zt - 0.6), Q(a + d_, c1 + 0.4, zt + 1.4), Q(a + d_, cm + 1.2, zt + rh + 1.5), Q(a + d_, cm - 1.2, zt + rh + 1.5), Q(a + d_, c0 - 0.4, zt + 1.4)], out=Q(s, 0, 0))
            paintas()
            for p, z_ in (((c0 - 0.4, zt + 1.4, cm - 1.2, zt + rh + 1.5), -1), ((cm - 1.2, zt + rh + 1.5, cm + 1.2, zt + rh + 1.5), 0), ((cm + 1.2, zt + rh + 1.5, c1 + 0.4, zt + 1.4), 1)): mbf(K_STD).add([Q(a - 0.6, p[0], p[1]), Q(a + 0.6, p[0], p[1]), Q(a + 0.6, p[2], p[3]), Q(a - 0.6, p[2], p[3])], out=Q(0, z_ * 0.5, 1))
    for k in range(dorm):   # çatı pencereleri (görünen +c yamacı)
        a = a0 + hipk * 0.6 + (a1 - a0 - 1.2 * hipk) * (k + 0.5) / dorm; cf = c1 - (c1 - cm) * 0.22; zf = zt + rh * (c1 - cf) / (c1 - cm); hh = min(2.5, zt + rh - zf - 0.4)
        (xa, ya, _), (xb, yb, _) = Q(a - 1.05, cm, 0), Q(a + 1.05, cf, 0); paintas((0.72, 0.68, 0.60)); dbox(mbf(WALLP), xa, ya, xb, yb, zf - 0.3, zf + hh, False); paintas(jit(q.choice(K_PATC), q)); g = 0.25; dbox(mbf(K_PAT), xa - g, ya - g, xb + g, yb + g, zf + hh, zf + hh + 0.3); paintas()
        fbx('y' if roof == 'x' else 'x', (xa, ya, xb, yb), mbf(K_win()), a - 0.65, a + 0.65, 0.0, 0.07, zf + 0.35, zf + hh - 0.3)
    for k in range(max(1, int((a1 - a0) / 13))):   # bacalar
        a = a0 + hipk + q.uniform(1.5, max(1.6, a1 - a0 - 2 * hipk - 1.5)); c = cm + q.choice((-1, 1)) * q.uniform(1.0, 2.6); (xa, ya, _) = Q(a, c, 0); hz = zt + rh + q.uniform(0.8, 2.4); paintas(jit((0.56, 0.40, 0.33), q)); dbox(mbf(K_BRP), xa - 0.6, ya - 0.9, xa + 0.6, ya + 0.9, zt, hz); paintas(); dbox(mbf(K_STD), xa - 0.8, ya - 1.1, xa + 0.8, ya + 1.1, hz, hz + 0.3)
        for s in (-0.5, 0.3): dbox(mbf(BRICKC), xa - 0.2, ya + s, xa + 0.2, ya + s + 0.4, hz + 0.3, hz + 1.0)
    return zt

def K_net(x0, y0, x1, y1, H_=3.4):
    """Saha teli: ince koyu direk ve iki yatay boru."""
    P = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]; m_ = mbf(K_STL)
    for (ax, ay), (cx, cy) in zip(P, P[1:] + P[:1]):
        n = int(max(abs(cx - ax), abs(cy - ay)) / 4); [beam(m_, (ax, ay, z), (cx, cy, z), 0.05) for z in (0.5, H_ / 2, H_)]
        for k in range(n): a, c = ax + (cx - ax) * k / n, ay + (cy - ay) * k / n; beam(m_, (a, c, 0), (a, c, H_), 0.07)
def K_school(b, r):
    """Eski tuğla lise: farklı yükseklikte kanatlar, kuleli orta pavyon, sonradan eklenmiş modern blok, spor salonu, asfalt avlu."""
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; q = random.Random(1907); B1, B2, B3 = (0.60, 0.455, 0.365), (0.56, 0.435, 0.36), (0.64, 0.505, 0.41); R = lambda a, c, d, e: (x + a, y + c, x + d, y + e)
    up(mbf(FLOORF, True), x + 3, y + 3, x + w - 3, y + h - 3, 0.07); up(mbf(K_ASPH, True), *R(25, 25, 141, 79), 0.085)
    for k in range(15): a, c, s, t = q.uniform(27, 122), q.uniform(34, 72), q.uniform(3, 14), q.uniform(1.2, 5); up(mbf((K_ASP2, K_ASP3)[k % 2], True), *R(a, c, a + s, c + t), 0.09 + k * 0.0005)   # asfalt yamaları
    K_wing(*R(24, 8, 48, 24), 3, q, B1, 'x', 6.6, 0, 0, 4, 3, True); K_wing(*R(48, 9, 66, 23), 2, q, B2, 'x', 5.2, 0, 1, 3, 2); K_wing(*R(98, 8, 122, 23), 3, q, B3, 'x', 6.0, 0, 0, 4, 3, True); K_wing(*R(122, 9, 142, 22), 2, q, B2, None, fw=1)
    zt = K_wing(*R(66, 6, 98, 27), 3, q, B1, 'x', 8.0, 7.0, 2, 0, 3); K_wing(*R(75, 20, 89, 31), 3, q, B3, 'y', 6.6, 0, 2, 0, 2)   # orta pavyon + üçgen alınlıklı çıkma
    bb = R(75, 20, 89, 31); L_win('y', bb, x + 82, 1.3, zt + 0.8, zt + 4.4, K_STD, K_win(), 0.4); P_ = R(77.5, 31, 86.5, 34.2); dbox(mbf(K_STN), *P_, 4.8, 6.0); [dbox(mbf(K_STN), x + a - 0.4, y + 33.2, x + a + 0.4, y + 34, 0, 4.8) for a in (78, 80.7, 83.3, 86)]; L_arch(mbf(K_SHD), 'y', bb, x + 82, 1.8, 0, 4.6, 0.3); dbox(mbf(K_STD), *R(76.5, 31, 87.5, 36), 0, 0.5)
    K_wing(*R(6, 7, 23, 33), 2, q, B2, 'y', 6.2, 0, 1, 4, 3); K_wing(*R(5, 33, 25, 52), 3, q, B1, 'y', 6.4, 6.0, 0, 2, 2)   # sol kanat + köşe pavyonu
    K_wing(*R(141, 6, 159, 25), 3, q, B1, 'y', 6.4, 6.0, 0, 2, 2); K_wing(*R(142, 25, 158, 46), 3, q, B3, 'y', 5.2, 0, 2, 4, 3, True); K_wing(*R(142, 46, 157, 68), 2, q, B2, 'y', 5.8, 0, 1, 4, 3)
    T = R(98, 19, 107, 28); zt = 34.8; walls(mbf(K_STN), *T, 0, 3); paintas(jit(B1, q, 0.02)); walls(mbf(K_BRP), *T, 3, zt); paintas(); [ring(mbf(K_STD), *T, z, z + 0.7, 0.5, 0.3) for z in (15.2, 25.0, zt - 0.6)]   # saat kulesi
    for f, c in (('y', x + 102.5), ('x', y + 23.5)): L_clock(f, T, c, 22, 1.7); [L_win(f, T, c + a, 0.8, 26.8, 32.6, K_STD, K_SHD, 0.3) for a in (-2.4, 0, 2.4)]; [L_win(f, T, c, 0.6, z, z + 2.4, K_STD, K_win(), 0.3) for z in (5.5, 10.5, 16.8)]
    paintas(K_PATC[1]); hip(mbf(K_PAT), T[0] - 0.7, T[1] - 0.7, T[2] + 0.7, T[3] + 0.7, zt, 5.5, 5.1); paintas(); L_finial(x + 102.5, y + 23.5, zt + 5.2, 4)
    A_ = R(9, 60, 33, 82); paintas((0.74, 0.71, 0.65)); walls(mbf(K_MOD), *A_, 2.2, 10.2); walls(mbf(WALLP), *A_, 0, 2.2); paintas(FLATC[4]); up(mbf(ROOFP), *A_, 10.2); paintas((0.70, 0.67, 0.62)); ring(mbf(WALLP), *A_, 10.2, 11.1, 0.4, 0.1); paintas(); roofkit(A_[0] + 1, A_[1] + 1, A_[2] - 1, A_[3] - 1, 10.2, q, (0.7, 0.67, 0.62), 1.6)   # modern ek
    dbox(mbf(K_GLS), *R(13, 52, 18, 60), 0, 6.2); dbox(mbf(EQ2), *R(12.6, 52, 18.4, 60), 6.2, 6.6); dbox(mbf(AWNC[0]), *R(33, 66, 36, 74), 3.0, 3.3)
    G = R(116, 84, 155, 112); walls(mbf(K_STN), *G, 0, 1.6); paintas(jit(B2, q)); walls(mbf(K_BRP), *G, 1.6, 9); paintas(); ring(mbf(K_STD), *G, 8.6, 9.5, 0.6, 0.25); n = 10; gc, gr = (G[1] + G[3]) / 2, (G[3] - G[1]) / 2 - 0.4; gz = lambda k: 9 + 5.6 * math.sin(math.pi * k / n); gy_ = lambda k: gc - gr * math.cos(math.pi * k / n)   # spor salonu: basık tonoz çinko çatı
    for k in range(n):
        for j in range(3): paintas((1 + 0.06 * ((j * 7 + k * 3) % 5 - 2),) * 3, (1.0,) * 3); a0, a1 = G[0] - 0.3 + j * 13.2, G[0] - 0.3 + (j + 1) * 13.2; mbf(K_ZN).add([(a0, gy_(k), gz(k)), (a1, gy_(k), gz(k)), (a1, gy_(k + 1), gz(k + 1)), (a0, gy_(k + 1), gz(k + 1))], out=(0, (k + 0.5) / n - 0.5, 0.5), uv=[(a0 / 1.6, k / 5), (a1 / 1.6, k / 5), (a1 / 1.6, (k + 1) / 5), (a0 / 1.6, (k + 1) / 5)])
    paintas(jit(B2, q)); mbf(K_BRP).add([(G[2], gy_(k), gz(k)) for k in range(n + 1)], out=(1, 0, 0)); paintas()
    for k in range(5): a = G[0] + 4 + k * 7; mbf(K_GLS).add([(a, gy_(6.2), gz(6.2) + 0.15), (a + 3, gy_(6.2), gz(6.2) + 0.15), (a + 3, gy_(7.6), gz(7.6) + 0.15), (a, gy_(7.6), gz(7.6) + 0.15)], out=(0, 0.5, 1)); fbx('y', G, mbf(K_win()), a, a + 4.6, 0, 0.1, 5, 7.8); fbx('y', G, mbf(K_STN), a - 1.5, a - 0.7, 0, 0.7, 0, 8.6)
    for k in range(4): fbx('x', G, mbf(K_win()), G[1] + 2.5 + k * 6.3, G[1] + 6.8 + k * 6.3, 0, 0.1, 5, 7.8)
    E_ = R(118, 112, 142, 118); paintas((0.70, 0.66, 0.60)); walls(mbf(MASON[1]), *E_, 0, 4.2); paintas(FLATC[4]); up(mbf(ROOFP), *E_, 4.2); paintas(); [dbox(mbf(EQ2), E_[0] + 2 + k * 4.5, y + 114, E_[0] + 4 + k * 4.5, y + 116, 4.2, 5.4) for k in range(5)]
    lw = mbf(LINEW, True); fr_ = lambda a, c, d, e, t=0.3: [up(lw, *p, 0.12) for p in ((a, c, d, c + t), (a, e - t, d, e), (a, c, a + t, e), (d - t, c, d, e))]
    for ox in (40, 78):   # avlu sahaları
        a, c = x + ox, y + 44; up(mbf(COURTO if ox == 40 else COURTB, True), a, c, a + 28, c + 15, 0.10); fr_(a + 1, c + 1, a + 27, c + 14); up(lw, a + 13.9, c + 1, a + 14.1, c + 14, 0.12); circle_line(lw, a + 14, c + 7.5, 2.4, 0.12, 0.13); [fr_(a + s, c + 4.8, a + s + 5, c + 10.2) for s in (1, 22)]
        for s in (0.6, 27.4): beam(mbf(DMET), (a + s, c + 7.5, 0), (a + s, c + 7.5, 3.6), 0.14); dbox(mbf(P_WHITE), a + s - 0.08, c + 6.4, a + s + 0.08, c + 8.6, 2.9, 4.2)
    for k in range(9): up(lw, x + 44 + k * 7, y + 64, x + 44.3 + k * 7, y + 71, 0.12)   # sıra çizgileri
    p = R(40, 84, 104, 113); up(mbf(PATHM, True), p[0] - 2, p[1] - 2, p[2] + 2, p[3] + 2, 0.08); up(mbf(K_TURF, True), *p, 0.10); fr_(p[0] + 1, p[1] + 1, p[2] - 1, p[3] - 1); up(lw, (p[0] + p[2]) / 2 - 0.15, p[1] + 1, (p[0] + p[2]) / 2 + 0.15, p[3] - 1, 0.12); circle_line(lw, (p[0] + p[2]) / 2, (p[1] + p[3]) / 2, 4.4, 0.12, 0.15)
    for s, g in ((p[0] + 1, 1), (p[2] - 1, -1)):   # ceza sahası, aşınmış kale önü, kale
        fr_(*sorted((s, s + g * 8))[:1], p[1] + 7, max(s, s + g * 8), p[3] - 7); ell(mbf(PATHM, True), s + g * 3.2, (p[1] + p[3]) / 2, 2.6, 3.6, 0.115, n=14); [beam(mbf(P_WHITE), (s, (p[1] + p[3]) / 2 + d, 0), (s, (p[1] + p[3]) / 2 + d, 2.4), 0.12) for d in (-2.6, 2.6)]; beam(mbf(P_WHITE), (s, (p[1] + p[3]) / 2 - 2.6, 2.4), (s, (p[1] + p[3]) / 2 + 2.6, 2.4), 0.12)
    K_net(p[0] - 2, p[1] - 2, p[2] + 2, p[3] + 2); NOTREE.append((x + 25, y + 34, x + 108, y + 116)); up(mbf(TRACK, True), *R(36, 117, 108, 123), 0.08); [up(lw, x + 36, y + 117 + k * 1.5, x + 108, y + 117.2 + k * 1.5, 0.11) for k in range(5)]
    for k in range(2):   # bisiklet park yeri: sundurma + bisikletler
        a, c = x + 44 + k * 13, y + 75; dbox(mbf(EQ2), a, c, a + 11, c + 2.0, 2.5, 2.7); [beam(mbf(DMET), (a + s, c + 0.3, 0), (a + s, c + 0.3, 2.5), 0.1) for s in (0.3, 5.5, 10.7)]
        for i in range(12): a2 = a + 0.5 + i * 0.88; beam(mbf(q.choice((P_RED, P_BLUE, DMET, P_WHITE, P_GREEN))), (a2, c + 1.8, 0.6), (a2 + 0.2, c + 3.9, 0.7), 0.13)
    for k in range(7): pcar(x + 10 + k * 3.4, y + h - 14, False, q)
    dbox(mbf(P_WHITE), *R(12, 116, 21, 119), 0.6, 3.6); dbox(mbf(DG), *R(11.95, 115.95, 20, 119.05), 2.0, 3.0, False); up(mbf(K_ASPH, True), *R(8, 86, 36, 124), 0.085)
    for a, c, n in ((34, 38, 1), (72, 38, 1), (110, 38, 3), (110, 52, 3), (126, 40, 2), (126, 56, 3), (36, 70, 2), (134, 72, 2), (112, 100, 1), (12, 88, 3), (24, 104, 2)):   # gölge ağaçları, saksı ve bank
        up(mbf(GARD, True), x + a - 3, y + c - 3, x + a + 3, y + c + 3, 0.105); ring(mbf(K_STD), x + a - 3, y + c - 3, x + a + 3, y + c + 3, 0, 0.6, 0.4); bench(x + a, y + c + 4.2)
        for k in range(n): tree_at(x + a + q.uniform(-1.6, 1.6), y + c + q.uniform(-1.6, 1.6), q.uniform(2.8, 4.4))
    for k in range(int(w / 9)): tree_at(x + 6 + k * 9, y + h - 2.2, q.uniform(2.8, 4.6))
    for k in range(11): tree_at(x + w - 4, y + 12 + k * 10, q.uniform(2.8, 4.2)); tree_at(x + 6 + k * 5, y + 57 + (k % 2), q.uniform(2.4, 3.6)) if k > 3 else None
    fence(x + 2, y + 2, x + w - 2, y + h - 1, 1.8, 3.2); crowd(*R(30, 36, 106, 78), 46, q); crowd(p[0], p[1], p[2], p[3], 14, q)
    for k in range(4): lamp_at(x + w * (0.2 + 0.2 * k), y + 40)
if MED: K_MOD = facade(WB, 3.4, 4.0, 0.2, MGL, 'band')


def K_gap(R_, x, y): return min((math.hypot(max(a - x, 0, x - c), max(d - y, 0, y - e)) for a, d, c, e in R_), default=99)
def K_lamps(gap=3.0):
    """Özel yapıların bahçe direkleri: yapıya gap'ten yakın düşen direk, blok içindeki en yakın boş yere kayar (her düzende)."""
    B_ = [b for b in S['blocks'] if b['k'] in ('mosque', 'school', 'stadium', 'fair', 'mall', 'market')]; R_ = [[] for _ in B_]
    for mb, _, _ in MBS.values():
        for f in mb.f:
            if max(mb.v[i][2] for i in f) < 2.6: continue
            X, Y = [mb.v[i][0] for i in f], [-mb.v[i][1] for i in f]
            for b, q in zip(B_, R_):
                if b['x'] < X[0] < b['x'] + b['w'] and b['y'] < Y[0] < b['y'] + b['h']: q.append((min(X), min(Y), max(X), max(Y)))
    for b, q in zip(B_, R_):
        x, y, w, h = b['x'], b['y'], b['w'], b['h']; T_ = [(o['x'], o['y']) * 2 for o in S['objs'] if o['k'] == 't' and x < o['x'] < x + w and y < o['y'] < y + h]
        for o in S['objs']:
            if o['k'] != 'p' or not (x < o['x'] < x + w and y < o['y'] < y + h) or K_gap(q, o['x'], o['y']) >= gap: continue
            p = (o['x'], o['y']); c = sorted((math.hypot(i + 4 + x - p[0], j + 4 + y - p[1]), x + 4 + i, y + 4 + j) for i in range(int(w) - 7) for j in range(int(h) - 7))
            s = next((k for k in c if K_gap(q, *k[1:]) >= gap and K_gap(T_, *k[1:]) >= 1.8), None)
            if s: o['x'], o['y'] = s[1:]; print('LAMBA', b['k'], b.get('v'), p, '->', s[1:])
            else: o['k'] = '-'; print('LAMBA yer yok', b['k'], p)

# ================= v3: park donatıları, cami bahçeleri, açık AVM, lunapark =================
NOTREE = []
FAIR = {}
def bulbm(i):
    i = int(i)
    cols = ((1, 0.85, 0.5), (1, 0.3, 0.3), (0.4, 0.8, 1), (0.5, 1, 0.5), (1, 0.55, 0.9))
    c = cols[i % len(cols)]
    key = ('bulb', i % len(cols), NIGHT)
    if key in _mc: return _mc[key]
    if not NIGHT: return surf(tuple(0.55 + 0.4 * v for v in c), 0.4, 0, 1, 0)
    m, nt, out = mat_base('bulb%d' % len(_mc)); em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*c, 1); em.inputs['Strength'].default_value = 14.0
    nt.links.new(em.outputs['Emission'], out.inputs['Surface']); _mc[key] = m
    return m
def bulb(x, y, z, i=0, s_=0.32): dbox(mbf(bulbm(i)), x - s_, y - s_, x + s_, y + s_, z - s_, z + s_)
def signm(i):
    cols = ((0.85, 0.15, 0.15), (0.12, 0.35, 0.75), (0.95, 0.75, 0.15), (0.15, 0.6, 0.3), (0.85, 0.35, 0.65), (0.95, 0.95, 0.9))
    c = cols[i % len(cols)]; key = ('sign', i % len(cols), NIGHT)
    if key in _mc: return _mc[key]
    if not NIGHT: return surf(lin(((0.58, 0.38, 0.32), (0.38, 0.44, 0.48), (0.68, 0.60, 0.44), (0.42, 0.48, 0.40), (0.60, 0.50, 0.46), (0.78, 0.76, 0.71))[i % 6]), 0.7, 0.08, 1, 0.05) if MED else surf(c, 0.5, 0.03, 1, 0.05)
    m, nt, out = mat_base('sign%d' % len(_mc)); em = nt.nodes.new('ShaderNodeEmission')
    em.inputs['Color'].default_value = (*[min(1, v * 1.15) for v in c], 1); em.inputs['Strength'].default_value = 4.0
    nt.links.new(em.outputs['Emission'], out.inputs['Surface']); _mc[key] = m
    return m

RUBR = surf((0.55, 0.20, 0.14), 0.9, 0.06, 1.0, 0.2); RUBB = surf((0.15, 0.32, 0.62), 0.9, 0.06, 1.0, 0.2)
TURF = surf(tint((0.13, 0.46, 0.15)), 0.95, 0.12, 0.8, 0.4); COURTB = surf((0.12, 0.30, 0.58), 0.85, 0.04, 1.0, 0.1)
COURTO = surf((0.72, 0.30, 0.10), 0.85, 0.04, 1.0, 0.1); TRACKM = surf((0.62, 0.22, 0.15), 0.85, 0.06, 1.0, 0.15)
PEBBLE = surf((0.66, 0.62, 0.54), 0.95, 0.08, 2.0, 0.3)

def bench(x, y, ax='y', sg=1):
    wd = mbf(WOODD); mt = mbf(DMET)
    if ax == 'y':   # uzun kenar x boyunca, arkalık y yönünde
        dbox(wd, x - 1.6, y - 0.45, x + 1.6, y + 0.45, 0.55, 0.72); dbox(wd, x - 1.6, y - sg * 0.55 - 0.08, x + 1.6, y - sg * 0.55 + 0.08, 0.72, 1.4)
        for q in (-1.3, 1.3): dbox(mt, x + q - 0.1, y - 0.35, x + q + 0.1, y + 0.35, 0, 0.55)
    else:
        dbox(wd, x - 0.45, y - 1.6, x + 0.45, y + 1.6, 0.55, 0.72); dbox(wd, x - sg * 0.55 - 0.08, y - 1.6, x - sg * 0.55 + 0.08, y + 1.6, 0.72, 1.4)
        for q in (-1.3, 1.3): dbox(mt, x - 0.35, y + q - 0.1, x + 0.35, y + q + 0.1, 0, 0.55)

def trash(x, y): dbox(mbf(P_GREEN), x - 0.4, y - 0.4, x + 0.4, y + 0.4, 0, 1.0)

def rrect_pts(x0, y0, x1, y1, rad, n=6):
    pts = []
    for (cx, cy, a0) in ((x1 - rad, y0 + rad, -90), (x1 - rad, y1 - rad, 0), (x0 + rad, y1 - rad, 90), (x0 + rad, y0 + rad, 180)):
        for i in range(n + 1):
            a = math.radians(a0 + 90.0 * i / n); pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts

def band(mb, x0, y0, x1, y1, rad, wd, z):
    o = rrect_pts(x0, y0, x1, y1, rad); i = rrect_pts(x0 + wd, y0 + wd, x1 - wd, y1 - wd, max(1.0, rad - wd))
    for k in range(len(o)):
        k2 = (k + 1) % len(o)
        mb.add([(o[k][0], o[k][1], z), (o[k2][0], o[k2][1], z), (i[k2][0], i[k2][1], z), (i[k][0], i[k][1], z)], out=(0, 0, 1))

def circle_line(mb, cx, cy, r, z, wd=0.2, n=28):
    for k in range(n):
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        mb.add([(cx + (r - wd) * math.cos(a0), cy + (r - wd) * math.sin(a0), z), (cx + (r + wd) * math.cos(a0), cy + (r + wd) * math.sin(a0), z),
                (cx + (r + wd) * math.cos(a1), cy + (r + wd) * math.sin(a1), z), (cx + (r - wd) * math.cos(a1), cy + (r - wd) * math.sin(a1), z)], out=(0, 0, 1))

def fence(x0, y0, x1, y1, hgt=1.0, step=1.8, gap=None):
    mt = mbf(TRIM); k = x0
    while k <= x1:
        for yy in (y0, y1): dbox(mt, k - 0.08, yy - 0.08, k + 0.08, yy + 0.08, 0, hgt)
        k += step
    k = y0
    while k <= y1:
        for xx in (x0, x1): dbox(mt, xx - 0.08, k - 0.08, xx + 0.08, k + 0.08, 0, hgt)
        k += step
    for z in (hgt * 0.45, hgt):
        dbox(mt, x0, y0 - 0.05, x1, y0 + 0.05, z - 0.05, z + 0.05, False); dbox(mt, x0, y1 - 0.05, x1, y1 + 0.05, z - 0.05, z + 0.05, False)
        dbox(mt, x0 - 0.05, y0, x0 + 0.05, y1, z - 0.05, z + 0.05, False); dbox(mt, x1 - 0.05, y0, x1 + 0.05, y1, z - 0.05, z + 0.05, False)

def playground(zx, zy, zw, zh, r):
    up(mbf(RUBR, True), zx, zy, zx + zw, zy + zh, 0.09); up(mbf(RUBB, True), zx + 2, zy + 2, zx + zw * 0.55, zy + zh * 0.55, 0.10)
    fence(zx - 0.5, zy - 0.5, zx + zw + 0.5, zy + zh + 0.5, 1.0)
    sx0, sy = zx + zw * 0.27, zy + zh * 0.28; mt = mbf(P_RED)
    for sx in (-3.4, 3.4):
        beam(mt, (sx0 + sx, sy - 1.4, 0), (sx0 + sx, sy, 4.6), 0.2); beam(mt, (sx0 + sx, sy + 1.4, 0), (sx0 + sx, sy, 4.6), 0.2)
    beam(mt, (sx0 - 3.4, sy, 4.6), (sx0 + 3.4, sy, 4.6), 0.22)
    for q, c in ((-1.3, 1), (1.3, 3)):
        beam(mbf(DMET), (sx0 + q - 0.45, sy, 4.5), (sx0 + q - 0.45, sy, 1.0), 0.04); beam(mbf(DMET), (sx0 + q + 0.45, sy, 4.5), (sx0 + q + 0.45, sy, 1.0), 0.04)
        dbox(mbf(PAINTS[c]), sx0 + q - 0.6, sy - 0.3, sx0 + q + 0.6, sy + 0.3, 0.8, 1.0)
    px, py = zx + zw * 0.72, zy + zh * 0.30
    dbox(mbf(WOODD), px - 1.1, py - 1.1, px + 1.1, py + 1.1, 2.4, 2.6)
    for a_, b_ in ((-1, -1), (-1, 1), (1, -1), (1, 1)): dbox(mbf(P_YEL), px + a_ * 1.0 - 0.1, py + b_ * 1.0 - 0.1, px + a_ * 1.0 + 0.1, py + b_ * 1.0 + 0.1, 0, 2.4)
    cone(mbf(P_RED), px, py, 1.9, 4.4, 5.8, 8)
    for a_, b_ in ((-1, -1), (-1, 1), (1, -1), (1, 1)): dbox(mbf(P_RED), px + a_ * 1.0 - 0.07, py + b_ * 1.0 - 0.07, px + a_ * 1.0 + 0.07, py + b_ * 1.0 + 0.07, 2.6, 4.4)
    for k in range(5): dbox(mbf(DMET), px - 1.1 - 0.7 * 0.0, py - 1.1 - 0.5 - 0.0 + 0.0, px + 1.1, py - 1.1 - 0.1, 0.5 * k, 0.5 * k + 0.12, False)
    mbf(P_BLUE).add([(px + 1.1, py - 0.7, 2.5), (px + 1.1, py + 0.7, 2.5), (px + 6.2, py + 0.7, 0.35), (px + 6.2, py - 0.7, 0.35)], out=(0, 0, 1))
    for sg in (-1, 1): mbf(P_BLUE).add([(px + 1.1, py + sg * 0.7, 2.5), (px + 6.2, py + sg * 0.7, 0.35), (px + 6.2, py + sg * 0.7, 0.9), (px + 1.1, py + sg * 0.7, 3.0)], out=(0, sg, 0))
    qx, qy = zx + zw * 0.32, zy + zh * 0.74
    cone(mbf(DMET), qx, qy, 0.5, 0.0, 0.9, 6); beam(mbf(P_GREEN), (qx - 3.2, qy, 1.7), (qx + 3.2, qy, 0.5), 0.3)
    dbox(mbf(P_YEL), qx - 3.6, qy - 0.4, qx - 2.9, qy + 0.4, 1.3, 2.1); dbox(mbf(P_YEL), qx + 2.9, qy - 0.4, qx + 3.6, qy + 0.4, 0.3, 0.9)
    bx, by = zx + zw * 0.72, zy + zh * 0.74; wd = mbf(WOODD)
    for (a0, b0, a1, b1) in ((-2.2, -2.2, 2.2, -1.8), (-2.2, 1.8, 2.2, 2.2), (-2.2, -1.8, -1.8, 1.8), (1.8, -1.8, 2.2, 1.8)): dbox(wd, bx + a0, by + b0, bx + a1, by + b1, 0, 0.5)
    up(mbf(SAND), bx - 1.8, by - 1.8, bx + 1.8, by + 1.8, 0.42)
    for c, (a_, b_) in zip((1, 3), ((0.1, 0.86), (0.4, 0.9))):
        cx_, cy_ = zx + zw * a_, zy + zh * b_ if b_ < 0.95 else zy + zh * 0.9
        beam(mbf(PAINTS[c]), (cx_, cy_, 0.1), (cx_, cy_, 1.4), 0.3); dbox(mbf(PAINTS[c]), cx_ - 0.7, cy_ - 0.35, cx_ + 0.7, cy_ + 0.35, 1.3, 1.9)
    bench(zx + zw * 0.5, zy + zh + 1.8, 'y', -1); bench(zx - 1.8, zy + zh * 0.5, 'x', 1); trash(zx + zw + 1.4, zy + zh + 1.4)
    NOTREE.append((zx - 2, zy - 2, zx + zw + 2, zy + zh + 2))

def basketball(zx, zy, zw, zh, r):
    cw, ch = min(zw - 4, 28.0), min(zh - 4, 15.0); x0, y0 = zx + (zw - cw) / 2, zy + (zh - ch) / 2; x1, y1 = x0 + cw, y0 + ch
    up(mbf(COURTB, True), zx, zy, zx + zw, zy + zh, 0.09); up(mbf(COURTB, True), x0, y0, x1, y1, 0.10)
    up(mbf(COURTO, True), x0, y0 + ch * 0.28, x0 + cw * 0.19, y1 - ch * 0.28, 0.11); up(mbf(COURTO, True), x1 - cw * 0.19, y0 + ch * 0.28, x1, y1 - ch * 0.28, 0.11)
    lw = mbf(LINEW, True)
    for (a0, b0, a1, b1) in ((x0, y0, x1, y0 + 0.25), (x0, y1 - 0.25, x1, y1), (x0, y0, x0 + 0.25, y1), (x1 - 0.25, y0, x1, y1), ((x0 + x1) / 2 - 0.12, y0, (x0 + x1) / 2 + 0.12, y1)):
        up(lw, a0, b0, a1, b1, 0.12)
    circle_line(lw, (x0 + x1) / 2, (y0 + y1) / 2, min(2.6, ch * 0.18), 0.12)
    for sg in (-1, 1):
        hx = x0 + 0.8 if sg < 0 else x1 - 0.8; ym = (y0 + y1) / 2
        dbox(mbf(DMET), hx - 0.12, ym - 0.12, hx + 0.12, ym + 0.12, 0, 3.4); dbox(mbf(P_WHITE), hx + sg * 0.5 - 0.08, ym - 1.2, hx + sg * 0.5 + 0.08, ym + 1.2, 2.9, 4.1)
        dbox(mbf(P_ORG), hx + sg * 0.9 - 0.3, ym - 0.3, hx + sg * 0.9 + 0.3, ym + 0.3, 3.1, 3.2)
    fence(zx + 0.3, zy + 0.3, zx + zw - 0.3, zy + zh - 0.3, 2.4, 2.4)
    NOTREE.append((zx - 2, zy - 2, zx + zw + 2, zy + zh + 2))

def minipitch(zx, zy, zw, zh, r):
    up(mbf(TURF, True), zx, zy, zx + zw, zy + zh, 0.09); lw = mbf(LINEW, True)
    for (a0, b0, a1, b1) in ((zx + 1, zy + 1, zx + zw - 1, zy + 1.25), (zx + 1, zy + zh - 1.25, zx + zw - 1, zy + zh - 1), (zx + 1, zy + 1, zx + 1.25, zy + zh - 1), (zx + zw - 1.25, zy + 1, zx + zw - 1, zy + zh - 1), (zx + zw / 2 - 0.12, zy + 1, zx + zw / 2 + 0.12, zy + zh - 1)):
        up(lw, a0, b0, a1, b1, 0.10)
    circle_line(lw, zx + zw / 2, zy + zh / 2, min(zh * 0.2, 3.2), 0.10)
    for sg in (-1, 1):
        gx = zx + 1 if sg < 0 else zx + zw - 1; ym = zy + zh / 2; mt = mbf(P_WHITE)
        dbox(mt, gx - 0.1, ym - 2.2, gx + 0.1, ym - 2.0, 0, 2.2); dbox(mt, gx - 0.1, ym + 2.0, gx + 0.1, ym + 2.2, 0, 2.2); dbox(mt, gx - 0.1, ym - 2.2, gx + 0.1, ym + 2.2, 2.1, 2.3)
    NOTREE.append((zx - 2, zy - 2, zx + zw + 2, zy + zh + 2))

def tennis(zx, zy, zw, zh, r):
    up(mbf(TURF if False else COURTB, True), zx, zy, zx + zw, zy + zh, 0.09)
    cw, ch = min(zw - 4, 24.0), min(zh - 4, 12.0); x0, y0 = zx + (zw - cw) / 2, zy + (zh - ch) / 2; lw = mbf(LINEW, True)
    up(mbf(PITCH, True), x0, y0, x0 + cw, y0 + ch, 0.10)
    for (a0, b0, a1, b1) in ((x0, y0, x0 + cw, y0 + 0.2), (x0, y0 + ch - 0.2, x0 + cw, y0 + ch), (x0, y0, x0 + 0.2, y0 + ch), (x0 + cw - 0.2, y0, x0 + cw, y0 + ch), (x0 + cw * 0.25, y0 + ch * 0.2, x0 + cw * 0.75, y0 + ch * 0.2 + 0.15), (x0 + cw * 0.25, y0 + ch * 0.8 - 0.15, x0 + cw * 0.75, y0 + ch * 0.8)):
        up(lw, a0, b0, a1, b1, 0.11)
    dbox(mbf(DMET), x0 + cw / 2 - 0.05, y0 - 0.5, x0 + cw / 2 + 0.05, y0 + ch + 0.5, 0.6, 1.1, False)
    fence(zx + 0.3, zy + 0.3, zx + zw - 0.3, zy + zh - 0.3, 2.4, 2.4)
    NOTREE.append((zx - 2, zy - 2, zx + zw + 2, zy + zh + 2))

def gym(zx, zy, zw, zh, r):
    up(mbf(RUBB, True), zx, zy, zx + zw, zy + zh, 0.09); mt = mbf(P_ORG)
    n = max(2, int(zw / 8))
    for k in range(n):
        gx, gy = zx + 4 + k * (zw - 8) / max(1, n - 1), zy + zh * (0.3 if k % 2 == 0 else 0.7)
        if k % 3 == 0:
            for sg in (-1, 1): beam(mt, (gx + sg * 1.6, gy, 0), (gx + sg * 1.6, gy, 3.0), 0.12)
            beam(mt, (gx - 1.6, gy, 3.0), (gx + 1.6, gy, 3.0), 0.12)
        elif k % 3 == 1:
            for sg in (-1, 1):
                for q in (-1.4, 1.4): beam(mt, (gx + q, gy + sg * 0.5, 0), (gx + q, gy + sg * 0.5, 1.3), 0.1)
                beam(mt, (gx - 1.4, gy + sg * 0.5, 1.3), (gx + 1.4, gy + sg * 0.5, 1.3), 0.1)
        else:
            dbox(mbf(P_BLUE), gx - 1.4, gy - 0.5, gx + 1.4, gy + 0.5, 0.6, 0.8); dbox(mt, gx - 1.3, gy - 0.1, gx - 1.1, gy + 0.1, 0, 0.6)
            dbox(mt, gx + 1.1, gy - 0.1, gx + 1.3, gy + 0.1, 0, 0.6)
    bench(zx + zw / 2, zy + zh + 1.5, 'y', -1)
    NOTREE.append((zx - 2, zy - 2, zx + zw + 2, zy + zh + 2))

def pavilion(zx, zy, zw, zh, r):
    cx, cy = zx + zw * 0.32, zy + zh * 0.45; R = min(zw, zh) * 0.22
    up(mbf(PATHM, True), cx - R - 2, cy - R - 2, cx + R + 2, cy + R + 2, 0.09); disc(mbf(STONE), cx, cy, R + 1, 0.3)
    for k in range(6):
        a = 2 * math.pi * k / 6; beam(mbf(WOODD), (cx + R * math.cos(a), cy + R * math.sin(a), 0.3), (cx + R * math.cos(a), cy + R * math.sin(a), 3.6), 0.18)
    cone(mbf(ROOFR), cx, cy, R * 1.35, 3.6, 5.8, 6); disc(mbf(ROOFR), cx, cy, R * 1.35, 3.6, 6)
    for k in range(3):
        px, py = zx + zw * 0.72, zy + zh * (0.2 + 0.28 * k)
        dbox(mbf(WOODD), px - 1.6, py - 0.6, px + 1.6, py + 0.6, 0.85, 1.0); dbox(mbf(WOODD), px - 1.6, py - 1.5, px + 1.6, py - 0.8, 0.5, 0.62); dbox(mbf(WOODD), px - 1.6, py + 0.8, px + 1.6, py + 1.5, 0.5, 0.62)
        for q in (-1.2, 1.2): dbox(mbf(WOODD), px + q - 0.1, py - 0.5, px + q + 0.1, py + 0.5, 0, 0.85)
    for k in range(4):
        fx, fy = zx + zw * (0.12 + 0.25 * k), zy + zh * 0.9
        dbox(mbf(BEDC), fx - 1.4, fy - 0.8, fx + 1.4, fy + 0.8, 0, 0.4); dbox(mbf(FLRC[k % 4]), fx - 1.2, fy - 0.6, fx + 1.2, fy + 0.6, 0.4, 0.7)
    NOTREE.append((zx - 2, zy - 2, zx + zw + 2, zy + zh + 2))

PARK_COMBOS = [('play', 'court'), ('jog',), ('play', 'jog'), ('sport', 'gym'), ('jog', 'pavilion'), ('play', 'pavilion'), ('gym', 'court'), ('jog',)]
_pk = [0]
def do_park(b, r):
    if MED:   # çapraz toprak patikalar
        x, y, w, h = b['x'], b['y'], b['w'], b['h']
        for sg in (-1, 1):
            q = [(x + 3 + (w - 6) * t, y + h / 2 + sg * (h / 2 - 4) * math.cos(math.pi * t) + 5 * math.sin(7 * t)) for t in (k / 24 for k in range(25))]
            for (xa, ya), (xb, yb) in zip(q, q[1:]):
                mbf(PATHM, True).add([(xa, ya - 1.5, 0.085), (xb, yb - 1.5, 0.085), (xb, yb + 1.5, 0.085), (xa, ya + 1.5, 0.085)], out=(0, 0, 1)); NOTREE.append((xa, min(ya, yb) - 1, xb, max(ya, yb) + 1))
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; i = _pk[0]; _pk[0] += 1
    if w < 60 or h < 60: return
    combo = PARK_COMBOS[i % len(PARK_COMBOS)]; pond = bool(b.get('pond'))
    jog = 'jog' in combo
    if jog:
        band(mbf(TRACKM, True), x + 6.5, y + 6.5, x + w - 6.5, y + h - 6.5, 12.0, 3.2, 0.09)
        band(mbf(LINEW, True), x + 8.0, y + 8.0, x + w - 8.0, y + h - 8.0, 10.5, 0.16, 0.10)
        NOTREE.extend([(x + 4, y + 4, x + w - 4, y + 12.5), (x + 4, y + h - 12.5, x + w - 4, y + h - 4), (x + 4, y + 4, x + 12.5, y + h - 4), (x + w - 12.5, y + 4, x + w - 4, y + h - 4)])
        for k in range(3):
            bench(x + w * (0.25 + 0.25 * k), y + 4.2, 'y', -1); bench(x + w * (0.25 + 0.25 * k), y + h - 4.2, 'y', 1)
        trash(x + 4, y + 4)
    zw, zh = min(34.0, w * 0.30), min(25.0, h * 0.30)
    inset = 15 if jog else 6
    if jog and pond: return
    zones = [(x + inset, y + inset), (x + w - inset - zw, y + h - inset - zh), (x + w - inset - zw, y + inset), (x + inset, y + h - inset - zh)]
    zi = 0
    for kind in combo:
        if kind == 'jog': continue
        zx, zy = zones[zi]; zi += 1
        if kind == 'play': playground(zx, zy, zw, zh, r)
        elif kind == 'court': (basketball if r.random() < 0.5 else minipitch)(zx, zy, zw, zh, r)
        elif kind == 'sport': (tennis if r.random() < 0.5 else minipitch)(zx, zy, zw, zh, r)
        elif kind == 'gym': gym(zx, zy, zw, zh, r)
        elif kind == 'pavilion': pavilion(zx, zy, zw, zh, r)

def mosque_garden(b, r, fy0):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; fx = x + w / 2; top = fy0 + 5.0; bot = y + h - 8.0
    if bot - top < 14: return
    for sgn in (-1, 1):
        lx0, lx1 = (x + 12.0, fx - 9.0) if sgn < 0 else (fx + 9.0, x + w - 12.0)
        if lx1 - lx0 < 9: continue
        up(mbf(GARD, True), lx0, top, lx1, bot, 0.09)
        hm = mbf(HEDGE)
        dbox(hm, lx0, top, lx1, top + 0.7, 0, 0.9); dbox(hm, lx0, bot - 0.7, lx1, bot, 0, 0.9); dbox(hm, lx0, top + 0.7, lx0 + 0.7, bot - 0.7, 0, 0.9); dbox(hm, lx1 - 0.7, top + 0.7, lx1, bot - 0.7, 0, 0.9)
        n = max(1, int((lx1 - lx0) / 11))
        for k in range(n):
            tree_at(lx0 + (k + 0.5) * (lx1 - lx0) / n, top + (bot - top) * (0.35 if k % 2 == 0 else 0.65), r.uniform(3.2, 4.6))
        bench((lx0 + lx1) / 2, top + 1.7, 'y', -1); bench((lx0 + lx1) / 2, bot - 1.7, 'y', 1)
        for k in range(3):
            ax = lx0 + (lx1 - lx0) * (0.2 + 0.3 * k); fz = FLRC[(k + (0 if sgn < 0 else 1)) % 4]
            dbox(mbf(BEDC), ax - 1.4, (top + bot) / 2 - 0.9, ax + 1.4, (top + bot) / 2 + 0.9, 0, 0.35); dbox(mbf(fz), ax - 1.2, (top + bot) / 2 - 0.7, ax + 1.2, (top + bot) / 2 + 0.7, 0.35, 0.65)
    for k in range(3):
        yy = top + (bot - top) * (0.25 + 0.25 * k)
        bench(fx - 8.0, yy, 'x', 1); bench(fx + 8.0, yy, 'x', -1)
    trash(fx - 8.0, bot); trash(fx + 8.0, bot)

def openmall(b, r):
    x, y, w, h = b['x'], b['y'], b['w'], b['h']; fx = x + w / 2
    up(mbf(FLOORF, True), x + 2, y + 2, x + w - 2, y + h - 2, 0.10)
    up(mbf(PEBBLE, True), x + 30, y + 34, x + w - 30, y + h - 36, 0.11)
    for k in range(7): up(mbf(FLOORF, True), x + 31 + k * ((w - 62) / 7), y + 34, x + 31 + k * ((w - 62) / 7) + 0.5, y + h - 36, 0.12)
    PASTEL = [(0.86, 0.78, 0.62), (0.78, 0.84, 0.90), (0.90, 0.72, 0.70), (0.74, 0.86, 0.76), (0.92, 0.88, 0.70), (0.80, 0.74, 0.88)]
    if MED: PASTEL = [lin(c) for c in ((0.74, 0.70, 0.62), (0.68, 0.63, 0.55), (0.70, 0.69, 0.66), (0.66, 0.59, 0.51), (0.76, 0.73, 0.67), (0.60, 0.57, 0.53))]
    ay0, ay1 = y + 6, y + 31
    am = facade(lin((0.72, 0.69, 0.63)), 3.4, 4.5, 1.2, MGL) if MED else facade((0.62, 0.66, 0.72), 5.5, 4.5, 0.9, (0.04, 0.08, 0.12))
    walls(mbf(am), x + 6, ay0, x + w - 6, ay1, 0, 19); up(mbf(ROOF), x + 6, ay0, x + w - 6, ay1, 19)
    bdetail(x + 6, ay0, x + w - 6, ay1, 0, 19, True, 1, random.Random(5), True, True)
    bb = (x + 6, ay0, x + w - 6, ay1)
    fbx('y', bb, mbf(DG), fx - 12, fx + 12, -0.05, 0.3, 0.3, 11.5); fbx('y', bb, mbf(FINM), fx - 12.4, fx + 12.4, -0.05, 0.5, 11.5, 12.2); fbx('y', bb, mbf(FINM), fx - 12.4, fx + 12.4, -0.05, 6.0, 12.2, 12.6)
    for sg in (-1, 1):
        for q in (0, 8): fbx('y', bb, mbf(FINM), fx + sg * (12.0 - q) - 0.25, fx + sg * (12.0 - q) + 0.25, 0, 0.5, 0.3, 11.5)
    fbx('y', bb, mbf(signm(1)), fx - 9, fx + 9, 0.0, 0.5, 14.0, 17.0)
    for k in range(8): fbx('y', bb, mbf(DG), x + 12 + k * ((w - 24) / 7) - 1.5, x + 12 + k * ((w - 24) / 7) + 1.5, 0.0, 0.2, 13.5, 16.5) if abs(x + 12 + k * ((w - 24) / 7) - fx) > 11 else None
    def unit(ux0, uy0, ux1, uy1, ci, face):
        wmt = surf(PASTEL[ci % 6], 0.85, 0.05, 1.5, 0.2); hgt = 9.5
        walls(mbf(wmt), ux0, uy0, ux1, uy1, 0, hgt); up(mbf(ROOF), ux0, uy0, ux1, uy1, hgt)
        if MED: roofkit(ux0 + 1, uy0 + 1, ux1 - 1, uy1 - 1, hgt, r, WALLC[ci % 6])
        ring(mbf(CONCB), ux0, uy0, ux1, uy1, hgt - 0.6, hgt + 0.05, 0.7, 0.3); ring(mbf(CONCB), ux0, uy0, ux1, uy1, hgt, hgt + 0.9, 0.4)
        bbu = (ux0, uy0, ux1, uy1); L = (uy1 - uy0) if face == 'x' else (ux1 - ux0); A0 = uy0 if face == 'x' else ux0
        fbx(face, bbu, mbf(DG), A0 + 1.2, A0 + L - 1.2, -0.05, 0.2, 0.4, 3.9); fbx(face, bbu, mbf(FINM), A0 + 1.0, A0 + L - 1.0, -0.05, 0.3, 3.9, 4.3)
        fbx(face, bbu, mbf(DG), A0 + L / 2 - 1.0, A0 + L / 2 + 1.0, 0.0, 0.3, 0.4, 3.0)
        sc1, sc2 = AWNC[ci % 4], AWNC[(ci + 2) % 4]
        k = 0; a = A0 + 0.6
        while a < A0 + L - 1.6:
            m_ = mbf(sc1 if k % 2 == 0 else sc2)
            if face == 'x': m_.add([(ux1, a, 4.7), (ux1, a + 1.2, 4.7), (ux1 + 2.6, a + 1.2, 3.8), (ux1 + 2.6, a, 3.8)], out=(1, 0, 1))
            else: m_.add([(a, uy1, 4.7), (a + 1.2, uy1, 4.7), (a + 1.2, uy1 + 2.6, 3.8), (a, uy1 + 2.6, 3.8)], out=(0, 1, 1))
            a += 1.2; k += 1
        fbx(face, bbu, mbf(signm(ci)), A0 + 1.5, A0 + L - 1.5, -0.05, 0.5, 5.0, 6.4)
        for q in (0.3, 0.7):
            c = A0 + L * q
            fbx(face, bbu, mbf(TRIM), c - 1.0, c + 1.0, -0.05, 0.2, 6.9, 8.9); fbx(face, bbu, mbf(DG), c - 0.8, c + 0.8, 0.15, 0.3, 7.1, 8.7)
        if ci % 3 == 0: dbox(mbf(signm(ci + 3)), (ux0 + ux1) / 2 - 0.2, (uy0 + uy1) / 2 - 3, (ux0 + ux1) / 2 + 0.2, (uy0 + uy1) / 2 + 3, hgt + 1, hgt + 4)
    n = 4; ru0, ru1 = y + 34, y + h - 36; step = (ru1 - ru0) / n
    for k in range(n):
        unit(x + 6, ru0 + k * step + 0.4, x + 28, ru0 + (k + 1) * step - 0.4, k, 'x')
        unit(x + w - 28, ru0 + k * step + 0.4, x + w - 6, ru0 + (k + 1) * step - 0.4, k + 2, 'x')
    cy0 = (ru0 + ru1) / 2
    cyl(mbf(STONE), fx, cy0, 5.0, 0.1, 1.1, 18); disc(mbf(WATER), fx, cy0, 4.2, 1.05)
    beam(mbf(CONC), (fx, cy0, 1.0), (fx, cy0, 3.2), 0.35); disc(mbf(WATER), fx, cy0, 0.9, 3.3, 10)
    for k in range(3):
        for sg in (-1, 1):
            yy = ru0 + 6 + k * (ru1 - ru0 - 12) / 2
            if abs(yy - cy0) < 8: continue
            tree_at(fx + sg * 14, yy, r.uniform(3.0, 4.0)); dbox(mbf(STONE), fx + sg * 14 - 2.2, yy - 2.2, fx + sg * 14 + 2.2, yy + 2.2, 0, 0.5)
            bench(fx + sg * 21, yy, 'x', -sg); lamp_at(fx + sg * 10, yy + 5)
    for k, (ux, uy) in enumerate(((-9, -12), (9, -14), (-8, 13), (10, 11))):
        px, py = fx + ux, cy0 + uy; beam(mbf(DMET), (px, py, 0), (px, py, 2.6), 0.08)
        m_ = mbf(AWNC[k % 4])
        for j in range(8):
            a0, a1 = 2 * math.pi * j / 8, 2 * math.pi * (j + 1) / 8
            m_.add([(px + 3.0 * math.cos(a0), py + 3.0 * math.sin(a0), 2.3), (px + 3.0 * math.cos(a1), py + 3.0 * math.sin(a1), 2.3), (px, py, 3.4)], out=(0, 0, 1))
        for q in (-1, 1): dbox(mbf(WOODD), px + q * 1.7 - 0.5, py - 0.5, px + q * 1.7 + 0.5, py + 0.5, 0, 0.9)
    for sg in (-1, 1):
        kx, ky = fx + sg * 5, ru0 + 3
        dbox(mbf(WOODD), kx - 2, ky - 1.5, kx + 2, ky + 1.5, 0, 2.6); hip(mbf(AWNC[(sg + 2) % 4]), kx - 2.6, ky - 2.1, kx + 2.6, ky + 2.1, 2.6, 1.5, 1.0)
    # kapı: iki kule + ışıklı tabela, altında park
    gy = y + h - 36
    for sg in (-1, 1): rbox(CONC, fx + sg * 26 - 1.4, gy - 1.4, fx + sg * 26 + 1.4, gy + 1.4, 0, 12); dbox(mbf(signm(2)), fx + sg * 26 - 1.1, gy - 1.1, fx + sg * 26 + 1.1, gy + 1.1, 12, 13.2)
    dbox(mbf(CONC), fx - 26, gy - 0.8, fx + 26, gy + 0.8, 11, 14); dbox(mbf(signm(0)), fx - 14, gy + 0.8, fx + 14, gy + 1.05, 11.4, 13.6)
    for k in range(14): bulb(fx - 24 + k * 48 / 13, gy + 1.2, 10.7, k)
    parking(x + 6, y + h - 30, x + w - 6, y + h - 4, 0.82 if MED else 0.6, r)
    if MED: crowd(x + 32, ru0, x + w - 32, ru1 + 6, 130, r); [stall(fx - 22 + k * 6.3, ru1 - 1, r) for k in range(8)]; [tree_at(fx + sg * (24 + 3 * (k % 2)), ru0 + 3 + k * 7, r.uniform(2.6, 3.8)) for k in range(int((ru1 - ru0) / 7)) for sg in (-1, 1)]
    for k in range(int(w / 14)): tree_at(x + 7 + k * 14, y + h - 2.5, r.uniform(3, 4.2))
    for sg in (-1, 1): lamp_at(fx + sg * 20, gy + 6)
    for k in range(10):   # ışık telleri
        for sg in (-1, 1): bulb(fx + sg * 17, ru0 + 4 + k * (ru1 - ru0 - 8) / 9, 5.0, k, 0.25)
    FAIR['mall_walk'] = {'x': x + 22, 'y': ru0 - 8, 'w': w - 44, 'h': (ru1 - ru0) + 16}

_stb = [q for q in S['blocks'] if q['k'] == 'stadium']
_lots = [q for q in S['blocks'] if q['k'] == 'lot']
MALL_LOT = None
if _stb and _lots:
    _sc = (_stb[0]['x'] + _stb[0]['w'] / 2, _stb[0]['y'] + _stb[0]['h'] / 2)
    MALL_LOT = min(_lots, key=lambda q: (q['x'] + q['w'] / 2 - _sc[0]) ** 2 + (q['y'] + q['h'] / 2 - _sc[1]) ** 2)

WF = 12
def wheel_bbox():
    wx, wy, WR, WZ = FAIR['wheel']; xs = []; ys = []
    for dx in (-WR - 2.5, WR + 2.5):
        for dy in (-2.4, 2.4):
            for z in (WZ - WR - 6, WZ + WR + 3):
                X, Y = wx + dx, wy + dy; xs.append(S['SX0'] + (X - Y) * C); ys.append(S['SY0'] + (X + Y) * C / 2 - z * 2.45)
    return int(max(0, min(xs) - 6)), int(max(0, min(ys) - 6)), int(min(W, max(xs) + 6)), int(min(H, max(ys) + 6))

def wheel_geo(ang):
    if MED: return K_wheel(ang)
    wx, wy, WR, WZ = FAIR['wheel']; mbs = {}
    def M(m):
        if m.name not in mbs: mbs[m.name] = (MB(), m)
        return mbs[m.name][0]
    for dy in (-1.3, 1.3):
        pts = [(wx + WR * math.cos(ang + 2 * math.pi * i / 36), wy + dy, WZ + WR * math.sin(ang + 2 * math.pi * i / 36)) for i in range(37)]
        for i in range(36): beam(M(P_WHITE), pts[i], pts[i + 1], 0.42)
        for i in range(12):
            a = ang + 2 * math.pi * i / 12; beam(M(P_WHITE), (wx, wy + dy, WZ), (wx + WR * math.cos(a), wy + dy, WZ + WR * math.sin(a)), 0.24)
        if NIGHT:
            for i in range(24):
                a = ang + 2 * math.pi * i / 24; bx_, bz_ = wx + (WR + 0.3) * math.cos(a), WZ + (WR + 0.3) * math.sin(a)
                dbox(M(bulbm(i)), bx_ - 0.32, wy + dy - 0.32, bx_ + 0.32, wy + dy + 0.32, bz_ - 0.32, bz_ + 0.32)
    beam(M(P_WHITE), (wx, wy - 1.6, WZ), (wx, wy + 1.6, WZ), 0.75)
    for i in range(12):
        a = ang + 2 * math.pi * i / 12; gx, gz = wx + WR * math.cos(a), WZ + WR * math.sin(a); m = PAINTS[i % 6]
        for dy in (-1.3, 1.3): beam(M(DMET), (gx, wy + dy, gz), (gx, wy + dy * 0.85, gz - 0.9), 0.07)
        mb = M(m); n0 = len(FOOT)
        walls(mb, gx - 1.4, wy - 1.15, gx + 1.4, wy + 1.15, gz - 3.6, gz - 0.9); up(mb, gx - 1.4, wy - 1.15, gx + 1.4, wy + 1.15, gz - 0.9)
        del FOOT[n0:]
        dbox(M(DG), gx - 1.45, wy - 0.9, gx + 1.45, wy + 0.9, gz - 2.7, gz - 1.6, False)
        dbox(M(P_WHITE), gx - 1.5, wy - 1.2, gx + 1.5, wy + 1.2, gz - 0.95, gz - 0.8)
        if NIGHT: dbox(M(bulbm(i + 1)), gx - 0.3, wy - 0.3, gx + 0.3, wy + 0.3, gz - 0.7, gz - 0.4)
    return [mb.build('wh', m) for mb, m in mbs.values()]
if MED:   # özel yapılar: geometri aynı, renkler taş / kurşun / patina
    L_MARB = surf(lin((0.76, 0.72, 0.64)), 0.8, 0.12, 0.5, 0.15, macro=0.24); L_SAND = surf(lin((0.72, 0.62, 0.48)), 0.85, 0.14, 0.5, 0.15, macro=0.24)
    L_COBALT = surf(lin((0.50, 0.53, 0.56)), 0.55, 0.14, 0.6, 0.15, macro=0.24); L_FIRUZE = surf(lin((0.56, 0.59, 0.61)), 0.55, 0.14, 0.6, 0.15, macro=0.24); HEDGE = surf(tint(lin((0.27, 0.34, 0.18))), 0.95, 0.35, 1.6, 0.8); L_LAPIS = surf(lin((0.50, 0.49, 0.46)), 0.6, 0.12, 0.6, 0.15, macro=0.2)
    L_COBALT, L_FIRUZE, L_LAPIS = K_LEAD, K_LEAD2, K_LEAD3
    L_GOLD = surf(lin((0.57, 0.58, 0.56)), 0.6, 0.14, 0.6, 0.15, macro=0.25); GOLDM = surf(lin((0.58, 0.50, 0.36)), 0.55, 0.05, 1, 0, 0.4)
    if not NIGHT: L_RIM = surf(lin((0.64, 0.60, 0.52)), 0.8, 0.1, 0.6, 0.1)
    WHITEM = surf(lin((0.78, 0.77, 0.74)), 0.7, 0.08, 0.6, 0.08, macro=0.18); CONC = surf(lin((0.70, 0.68, 0.64)), 0.85, 0.1, 0.6, 0.1)
    L_BRK = surf(lin((0.55, 0.37, 0.29)), 0.85, 0.2, 0.7, 0.3, macro=0.24); L_COPPER = surf(lin((0.37, 0.42, 0.38)), 0.85, 0.24, 0.4, 0.15, macro=0.3); L_ORG = surf(lin((0.74, 0.68, 0.57)), 0.85, 0.08, 0.8, 0.1)
    L_GLASS = surf(lin((0.33, 0.37, 0.38)), 0.22, 0.14, 0.5, 0.0, 0.3); L_PANE = surf(lin((0.16, 0.18, 0.20)), 0.15, 0, 1, 0, 0.3)
    FLOORF = surf(lin((0.60, 0.56, 0.50)), 0.92, 0.16, 0.5, 0.2, macro=0.3); L_PLAZA = surf(lin((0.70, 0.66, 0.59)), 0.8, 0.1, 0.5, 0.05, macro=0.2); L_POOL = surf((0.045, 0.095, 0.095), 0.10, 0.1, 0.6, 0.1, 0.21)
    L_VIVID = [L_lit(lin(c), 0.5) for c in ((0.56, 0.42, 0.36), (0.66, 0.58, 0.46), (0.44, 0.47, 0.49), (0.62, 0.52, 0.46), (0.50, 0.50, 0.44), (0.62, 0.50, 0.40), (0.70, 0.66, 0.58), (0.50, 0.45, 0.42))]
    if not NIGHT: L_ST_W = surf(lin((0.79, 0.78, 0.75)), 0.5, 0.08, 0.6, 0.05)
    L_TURF2, PITCH, TURF = (surf(tint(lin(c)), 0.95, 0.18, 0.4, 0.3, macro=0.25) for c in ((0.33, 0.39, 0.22), (0.30, 0.37, 0.21), (0.31, 0.38, 0.22)))
    TRACK = TRACKM = surf(lin((0.58, 0.37, 0.30)), 0.92, 0.14, 0.6, 0.15, macro=0.25); COURTB, COURTO, RUBB, RUBR, RUBBER = (surf(lin(c), 0.9, 0.12, 0.5, 0.1, macro=0.22) for c in ((0.33, 0.39, 0.33), (0.60, 0.43, 0.33), (0.40, 0.44, 0.42), (0.57, 0.39, 0.33), (0.40, 0.48, 0.50)))
    STEEL = surf(lin((0.47, 0.49, 0.50)), 0.45, 0.06, 1, 0, 0.4); PEBBLE = surf(lin((0.55, 0.51, 0.46)), 0.93, 0.2, 0.5, 0.2, macro=0.3)
    L_TENT = surf(lin((0.80, 0.77, 0.70)), 0.85, 0.08, 0.6, 0.1, macro=0.2)
    P_RED, P_WHITE, P_BLUE, P_YEL, P_PINK, P_GREEN, P_ORG = (surf(lin(c), 0.6, 0.1, 0.7, 0.05, macro=0.2) for c in ((0.58, 0.34, 0.29), (0.76, 0.74, 0.70), (0.46, 0.50, 0.53), (0.70, 0.61, 0.43), (0.64, 0.49, 0.46), (0.40, 0.47, 0.38), (0.66, 0.50, 0.37)))
    PAINTS = [P_RED, P_YEL, P_BLUE, P_PINK, P_GREEN, P_ORG, P_WHITE]
    MOSA = [surf(lin(c), 0.55, 0.1, 0.8, 0.05, macro=0.2) for c in ((0.62, 0.42, 0.32), (0.70, 0.56, 0.38), (0.74, 0.67, 0.52), (0.60, 0.60, 0.48), (0.50, 0.54, 0.45), (0.66, 0.60, 0.50), (0.58, 0.50, 0.44))]
    ETFE = [surf(lin(c), 0.42, 0.16, 0.25, 0.0, macro=0.34) for c in ((0.70, 0.70, 0.68), (0.66, 0.66, 0.65), (0.73, 0.72, 0.69), (0.60, 0.61, 0.61), (0.68, 0.67, 0.63))]
    if not NIGHT: L_ST_R = L_ST_B = surf(lin((0.60, 0.61, 0.61)), 0.5, 0.08, 0.6, 0.05)
    _pp = ((0.20, 0.21, 0.24), (0.74, 0.72, 0.68), (0.45, 0.30, 0.27), (0.62, 0.55, 0.46), (0.33, 0.37, 0.43))
    SEATA, SEATB = cloudm('seata', ((0.40, 0.42, 0.45),) * 4 + _pp, 1.25), cloudm('seatb', ((0.52, 0.53, 0.54),) * 6 + _pp, 1.25)
    PATHM = surf(lin((0.66, 0.58, 0.46)), 0.95, 0.16, 0.5, 0.2, macro=0.28); FLRC = [surf(tint(lin(c)), 0.85, 0.35, 1.4, 0.3) for c in ((0.62, 0.30, 0.28), (0.72, 0.60, 0.28), (0.66, 0.44, 0.48), (0.74, 0.72, 0.66))]
for bi, b in enumerate(S['blocks']):
    rr_ = random.Random(1000 + bi)
    if b is MALL_LOT: openmall(b, rr_)
    elif b['k'] == 'park': do_park(b, rr_)
    elif MED and b['k'] == 'lot': do_lot(b, rr_)
    elif MED and b['k'] == 'plaza': do_plaza(b, rr_)
    elif b['k'] == 'lake': do_lake(b, rr_)
    elif b['k'] == 'fair': do_fair(b, rr_)
    elif b['k'] == 'mall': do_mall(b, rr_)
    elif b['k'] == 'market': do_mall(b, rr_, True)
    elif b['k'] == 'school': do_school(b, rr_)
    elif b['k'] == 'mosque': do_mosque(b, rr_, b.get('v') or 0)
    elif b['k'] == 'stadium': do_stadium(b, rr_)
if MED: K_lamps()

if MED:   # sokak mobilyası: direk, tabela, çöp, bank, durak, büfe, trafik ışığı, kafe masaları
    fr_ = random.Random(515)
    for a, b in S['edges']:
        (ax, ay), (bx, by) = nodes[a], nodes[b]; hor = ay == by; c = ay if hor else ax; t, e1 = (min(ax, bx), max(ax, bx)) if hor else (min(ay, by), max(ay, by)); t += RW + SW + 2; e1 -= RW + SW + 4
        if not onscr((ax + bx) / 2, (ay + by) / 2, 0, 300): continue
        def bx_(m_, u0, u1, v0, v1, z0, z1):   # yol boyunca u, enine v
            v0, v1 = sorted((v0, v1)); dbox(mbf(m_), *((u0, c + v0, u1, c + v1) if hor else (c + v0, u0, c + v1, u1)), z0, z1)
        while t < e1:
            sg = fr_.choice((-1, 1)); q = fr_.random(); v = sg * (RW + 0.9)
            if q >= 0.54 and live((a, b)): t += fr_.uniform(5, 11); continue   # canlı koridorda bank/durak/büfe/masa yok
            if q < 0.42: bx_(EQUIP, t, t + 0.22, v, v + sg * 0.22, 0, 7.5); bx_(EQUIP, t, t + 0.18, v - sg * 2.4, v, 7.4, 7.6)
            elif q < 0.54: bx_(DMET, t, t + 0.15, v, v + sg * 0.15, 0, 3.0); bx_(EQ2, t - 0.4, t + 0.5, v, v + sg * 0.1, 2.2, 3.1)
            elif q < 0.66: bx_(P_GREEN, t, t + 1.5, v, v + sg * 1.0, 0, 1.3)
            elif q < 0.74: bx_(WOODD, t, t + 2.0, v, v + sg * 0.6, 0.3, 0.6)
            elif q < 0.80: bx_(L_GLASS, t, t + 4.5, v + sg * 1.2, v + sg * 1.35, 0.3, 2.5); bx_(DMET, t - 0.2, t + 4.7, v, v + sg * 1.6, 2.5, 2.7)
            elif q < 0.85: bx_(WALLP, t, t + 2.6, v, v + sg * 1.9, 0, 2.6); bx_(AWNC[fr_.randrange(4)], t - 0.4, t + 3.0, v - sg * 0.3, v + sg * 2.3, 2.6, 2.8)
            else:
                m_ = AWNC[fr_.randrange(4)]
                for k in range(3): bx_(WOODD, t + k * 2.4, t + k * 2.4 + 0.9, sg * (RW + 3.3), sg * (RW + 4.2), 0, 0.8); bx_(m_, t + k * 2.4 - 0.5, t + k * 2.4 + 1.4, sg * (RW + 2.8), sg * (RW + 4.7), 2.2, 2.35)
            t += fr_.uniform(5, 11)
    for e in YAYA:   # yaya sokağı: tenteler, banklar, büfe, insanlar
        hor, c, e0, e1 = edge_(e); t = e0 + RW + SW + 3; g = lambda u0, u1, v0, v1: (u0, c + v0, u1, c + v1) if hor else (c + v0, u0, c + v1, u1)
        while t < e1 - RW - SW - 6:
            sg = fr_.choice((-1, 1)); q = fr_.random(); v = sg * fr_.uniform(8.6, 11.4)
            if q < 0.55: [dbox(mbf(AWNC[int(q * 7)]), *g(t + k * 2.8, t + k * 2.8 + 2.2, v - 1.1, v + 1.1), 2.2, 2.35) for k in range(fr_.randint(1, 4))]
            elif q < 0.85: dbox(mbf(WOODD), *g(t, t + 2.4, sg * 4.2 - 0.4, sg * 4.2 + 0.4), 0.3, 0.6)
            else: dbox(mbf(WALLP), *g(t, t + 2.8, v - 1.2, v + 1.2), 0, 2.6); dbox(mbf(AWNC[fr_.randrange(4)]), *g(t - 0.6, t + 3.4, v - 1.8, v + 1.8), 2.6, 2.8)
            t += fr_.uniform(4, 10)
        crowd(*g(e0 + 14, e1 - 14, -7, 7), int((e1 - e0) / 5), fr_)
    for e in DAR:   # dar sokak: tek yanda park etmiş araçlar, direkler
        hor, c, e0, e1 = edge_(e); f = lane(e); t = e0 + 34; sg = fr_.choice((-1, 1))
        while t < e1 - 34:
            o_, h_ = f(t); v = c + o_ + sg * (h_ - 1.2)
            if fr_.random() < 0.8: pcar(*((t, v) if hor else (v, t)), hor, fr_)
            if fr_.random() < 0.2: v = c + o_ - sg * (h_ + 1); dbox(mbf(EQUIP), *((t, v, t + 0.22, v + 0.22) if hor else (v, t, v + 0.22, t + 0.22)), 0, 7)
            t += fr_.uniform(5.2, 9)
    for n in used:
        x, y = nodes[n]
        if onscr(x, y): [dbox(mbf(DMET), x + a * (RW + 0.8), y + b * (RW + 0.8), x + a * (RW + 0.8) + 0.22, y + b * (RW + 0.8) + 0.22, 0, 4.6) or dbox(mbf(DMET), x + a * (RW + 0.8) - 0.15, y + b * (RW + 0.8) - 0.15, x + a * (RW + 0.8) + 0.4, y + b * (RW + 0.8) + 0.4, 3.4, 4.7) for a in (-1, 1) for b in (-1, 1)]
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
BIRCHT = surf((0.86, 0.85, 0.80), 0.8, 0.12, 3, 0.4)
_KB = 0.5 if BARE else 1.0
def _ell(bm, cx, cy, cz, rx, ry, rz, mi=1, sub=2):
    r = bmesh.ops.create_icosphere(bm, subdivisions=sub, radius=1.0)
    for v in r['verts']: v.co = (cx + v.co.x * rx, cy + v.co.y * ry, cz + v.co.z * rz)
    for f in {f for v in r['verts'] for f in v.link_faces}: f.material_index = mi
def _tr(bm, h, r0, r1, bx=0.0):
    r = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=6, radius1=r0, radius2=r1, depth=h)
    for v in r['verts']: v.co = (v.co.x + bx * (v.co.z + h / 2) / h, v.co.y, v.co.z + h / 2)
    for f in bm.faces: f.material_index = 0
def _cn(bm, cz, rad, h, seg=9):
    r = bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=True, segments=seg, radius1=rad, radius2=0.0, depth=h)
    bmesh.ops.translate(bm, verts=r['verts'], vec=(0, 0, cz + h / 2))
    for f in {f for v in r['verts'] for f in v.link_faces}: f.material_index = 1
def _fin(bm, name, trunk, crown):
    me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free(); me.materials.append(trunk); me.materials.append(crown); return me
def sp_oak(c, k):
    bm = bmesh.new(); _tr(bm, 3.4, 0.55, 0.38)
    for (x, y, z, a, b, cc) in ((0, 0, 4.9, 2.7, 2.7, 1.9), (2.0, 0.9, 4.2, 1.7, 1.6, 1.3), (-1.8, -1.0, 4.3, 1.7, 1.7, 1.3), (0.4, -1.8, 4.1, 1.5, 1.5, 1.2), (0.0, 0.2, 6.3, 1.7, 1.7, 1.2)):
        _ell(bm, x * _KB, y * _KB, 3.0 + (z - 3.0) * (0.7 if _KB < 1 else 1), a * _KB, b * _KB, cc * _KB)
    return _fin(bm, 'oak%d' % k, TRUNK, c)
def sp_linden(c, k):
    bm = bmesh.new(); _tr(bm, 3.0, 0.38, 0.25)
    _ell(bm, 0, 0, 5.1, 1.9 * _KB, 1.9 * _KB, 2.9 * _KB); _ell(bm, 0.6, 0.3, 3.9, 1.5 * _KB, 1.4 * _KB, 1.4 * _KB)
    return _fin(bm, 'lin%d' % k, TRUNK, c)
def sp_birch(c, k):
    bm = bmesh.new(); _tr(bm, 4.6, 0.26, 0.16, 0.5)
    for (x, y, z, a, b) in ((0.5, 0.0, 5.6, 1.5, 1.8), (-0.7, 0.5, 4.5, 1.3, 1.5), (0.9, -0.6, 6.6, 1.1, 1.4), (-0.2, -0.8, 3.7, 1.0, 1.1)):
        _ell(bm, x * _KB, y * _KB, 3.0 + (z - 3.0) * (0.75 if _KB < 1 else 1), a * _KB, a * _KB, b * _KB)
    return _fin(bm, 'bir%d' % k, BIRCHT, c)
def sp_spruce(c, k):
    bm = bmesh.new(); _tr(bm, 1.8, 0.35, 0.28)
    for (z, rad, h) in ((1.0, 2.3, 3.2), (2.6, 1.9, 3.0), (4.0, 1.5, 2.7), (5.3, 1.1, 2.4), (6.5, 0.7, 2.2)): _cn(bm, z, rad, h)
    return _fin(bm, 'spr%d' % k, TRUNK, c)
def sp_cypress(c, k):
    bm = bmesh.new(); _tr(bm, 1.2, 0.3, 0.25); _ell(bm, 0, 0, 4.4, 0.95, 0.95, 3.5); _ell(bm, 0, 0, 7.4, 0.55, 0.55, 1.6)
    return _fin(bm, 'cyp%d' % k, TRUNK, c)
def sp_poplar(c, k):
    bm = bmesh.new(); _tr(bm, 1.6, 0.3, 0.2); _ell(bm, 0, 0, 5.6, 1.15 * _KB + 0.2, 1.15 * _KB + 0.2, 4.4 * (0.8 if _KB < 1 else 1))
    return _fin(bm, 'pop%d' % k, TRUNK, c)
def sp_pine(c, k):
    bm = bmesh.new(); _tr(bm, 5.2, 0.42, 0.3, 0.9); _ell(bm, 0.9, 0, 6.2, 3.1, 3.1, 1.0); _ell(bm, 2.2, 0.6, 5.7, 1.6, 1.5, 0.7); _ell(bm, -0.7, -0.6, 5.8, 1.7, 1.6, 0.75)
    return _fin(bm, 'pin%d' % k, TRUNK, c)
_CG = [surf(tint(c), 0.9, 0.3, 0.9, 0.8) for c in ((0.05, 0.17, 0.07), (0.06, 0.20, 0.09))]
_CBI = [surf(c, 0.9, 0.3, 0.9, 0.8) for c in (tuple(min(1, v * 1.0) for v in TCOLS[2]), TCOLS[3], TCOLS[0], TCOLS[1])]
SPECIES = {'round': TREES,
           'oak': [sp_oak(surf(c, 0.9, 0.35, 0.9, 0.8), k) for k, c in enumerate(TCOLS)],
           'linden': [sp_linden(surf(c, 0.9, 0.35, 0.9, 0.8), k) for k, c in enumerate(TCOLS)],
           'birch': [sp_birch(m, k) for k, m in enumerate(_CBI)],
           'spruce': [sp_spruce(m, k) for k, m in enumerate(_CG)],
           'cypress': [sp_cypress(m, k) for k, m in enumerate(_CG)],
           'poplar': [sp_poplar(surf(TCOLS[1] if SEASON != 'winter' else TCOLS[0], 0.9, 0.3, 0.9, 0.8), 0)],
           'pine': [sp_pine(m, k) for k, m in enumerate(_CG)]}
SPW = [('round', 28), ('oak', 14), ('linden', 14), ('birch', 9), ('pine', 6), ('spruce', 11), ('cypress', 9), ('poplar', 9)]
SPS = {'round': 1.0, 'oak': 1.0, 'linden': 1.0, 'birch': 1.0, 'pine': 1.0, 'spruce': 1.0, 'cypress': 0.9, 'poplar': 0.85}
SPM = {'spruce': 0.55, 'cypress': 0.45, 'poplar': 0.7, 'pine': 0.7}
def leafm(cs, k):
    if SNOW: return surf(cs[0], 0.9, 0.35, 0.9, 0.8)
    m, nt, out = mat_base('leaf%d' % k); N = nt.nodes.new; L = nt.links.new
    oi, ge = N('ShaderNodeObjectInfo'), N('ShaderNodeNewGeometry'); rp = N('ShaderNodeValToRGB'); L(oi.outputs['Random'], rp.inputs[0])
    while len(rp.color_ramp.elements) < len(cs): rp.color_ramp.elements.new(0.5)
    for i, c in enumerate(cs): rp.color_ramp.elements[i].position = i / (len(cs) - 1); rp.color_ramp.elements[i].color = (*c, 1)
    mr = N('ShaderNodeMapRange'); L(ge.outputs['Random Per Island'], mr.inputs[0]); mr.inputs['To Min'].default_value = 0.55; mr.inputs['To Max'].default_value = 1.5
    mm = N('ShaderNodeMixRGB'); mm.blend_type = 'MULTIPLY'; mm.inputs[0].default_value = 1.0; L(rp.outputs[0], mm.inputs[1]); L(mr.outputs[0], mm.inputs[2])
    b = bsdf(nt, cs[0], 0.7); L(mm.outputs[0], b.inputs['Base Color']); tr = N('ShaderNodeBsdfTranslucent'); L(mm.outputs[0], tr.inputs['Color'])
    mx = N('ShaderNodeMixShader'); mx.inputs[0].default_value = 0.22; L(b.outputs[0], mx.inputs[1]); L(tr.outputs[0], mx.inputs[2]); L(mx.outputs[0], out.inputs['Surface'])
    return m
def sp_leafy(name, k, crown, lobes, trunk_h, leaves=170, size=0.42):
    """Örtüşen yaprak kümeleri: koyu iç hacim + yüzeyde rastgele yönlü küçük yaprak dörtgenleri."""
    r = random.Random(500 + k); bm = bmesh.new(); _tr(bm, trunk_h, 0.32, 0.2); dal = BARE and crown is not LEAFB   # kışın iğne yapraklılar yeşil, ötekiler çıplak dal
    for (x, y, z, a, h) in lobes:
        if not dal: _ell(bm, x, y, z, a * 0.80, a * 0.80, h * 0.80, 1, 1)
        for i in range(int(leaves * (0.5 if dal else 1) * a * max(a, h) / 2.2)):
            n = Vector((r.gauss(0, 1), r.gauss(0, 1), r.gauss(0.25, 1))).normalized(); q = r.uniform(0.80, 1.10)
            c = Vector((x + n.x * a * q, y + n.y * a * q, z + n.z * h * q)); m_ = (n + Vector((r.gauss(0, 0.5), r.gauss(0, 0.5), r.gauss(0.2, 0.5)))).normalized()
            if dal:   # kalın dal gövdeden, ince dallar lob içinden dışa
                p0 = Vector((0, 0, trunk_h * 0.85)) if i < 5 else Vector((x, y, z)) + (c - Vector((x, y, z))) * r.uniform(0.1, 0.5); v = (c - p0).cross(Vector((r.gauss(0, 1), r.gauss(0, 1), r.gauss(0, 1)))).normalized() * (0.13 if i < 5 else r.uniform(0.05, 0.09))
                bm.faces.new([bm.verts.new(q_) for q_ in (p0 - v, p0 + v, c + v * 0.5, c - v * 0.5)]).material_index = 1; continue
            u = m_.orthogonal().normalized(); v = m_.cross(u); t = r.uniform(0, 3.14); u, v = u * math.cos(t) + v * math.sin(t), v * math.cos(t) - u * math.sin(t); s_ = size * r.uniform(0.6, 1.3)
            f = bm.faces.new([bm.verts.new(c + u * s_), bm.verts.new(c + v * s_ * 0.8), bm.verts.new(c - u * s_), bm.verts.new(c - v * s_ * 0.8)]); f.material_index = 1
    return _fin(bm, name + str(k), TRUNK, crown)
if MED:
    _gr = random.Random(77)
    _lc = [lin(c) for c in ((0.25, 0.33, 0.17), (0.31, 0.37, 0.19), (0.22, 0.30, 0.18), (0.38, 0.42, 0.22), (0.28, 0.35, 0.20), (0.42, 0.43, 0.24))] if SEASON == 'summer' else [tint(c) if SEASON == 'spring' else c for c in TCOLS]
    LEAFA, LEAFB = leafm(_lc, 0), leafm([lin(c) for c in ((0.18, 0.26, 0.17), (0.24, 0.31, 0.19))], 1)
    LEAFC, LEAFD = (LEAFA, LEAFA) if SEASON != 'summer' else (leafm([lin(c) for c in ((0.44, 0.50, 0.22), (0.38, 0.45, 0.24), (0.52, 0.52, 0.28), (0.34, 0.43, 0.18))], 2), leafm([lin(c) for c in ((0.20, 0.30, 0.13), (0.33, 0.44, 0.17), (0.36, 0.39, 0.26), (0.19, 0.28, 0.16), (0.47, 0.50, 0.24), (0.27, 0.38, 0.15), (0.42, 0.40, 0.22))], 3))
    def _ring(n, R, z, dz, a0, a1, k):   # merkez çevresinde düzensiz lob halkası; k: basıklık (yükseklik/en)
        out = []
        for i in range(n): t, q, a = 6.283 * i / n + _gr.uniform(-0.5, 0.5), R * _gr.uniform(0.7, 1.15), _gr.uniform(a0, a1); out.append((q * math.cos(t), q * math.sin(t), z + _gr.uniform(-dz, dz), a, a * k))
        return out
    SPECIES = {'plane': [sp_leafy('pl', k, LEAFD, [(0, 0, 6.0, 2.3, 1.7)] + _ring(_gr.randint(5, 7), 2.9, 4.9, 0.8, 1.1, 1.9, 0.72), 4.0, 150) for k in range(6)],   # yayvan çınar
               'slim': [sp_leafy('sl', 10 + k, LEAFA, [(0, 0, 5.4, 1.7, 2.6), *_ring(3, 0.9, 4.2, 0.6, 1.0, 1.5, 1.2)], 3.2) for k in range(3)],   # dik ıhlamur
               'cypress': [sp_leafy('cy', 20 + k, LEAFB, [(0, 0, 3.4, 0.95, 2.8), (0.1, 0, 6.6, 0.78, 2.9), (0, 0.1, 9.6, 0.42, 1.9)], 1.2, 260, 0.3) for k in range(2)],   # servi
               'pine': [sp_leafy('pi', 30 + k, LEAFB, [(0.5, 0, 8.0, 2.5, 1.0)] + _ring(5, 2.4, 7.5, 0.25, 1.1, 1.6, 0.42), 7.2, 190) for k in range(3)],   # fıstık çamı: uzun gövde, düz şemsiye
               'acacia': [sp_leafy('ac', 40 + k, LEAFC, _ring(6, 1.9, 5.2, 1.5, 0.7, 1.25, 0.62) + [(_gr.uniform(-0.6, 0.6), 0.3, 6.6, 1.1, 0.8)], 4.2, 105, 0.36) for k in range(4)],   # seyrek, boşluklu akasya
               'young': [sp_leafy('yo', 50 + k, LEAFC if k else LEAFA, [(0, 0, 3.7, 1.0, 1.3), (0.3, 0.2, 4.7, 0.6, 0.8)], 2.8, 200, 0.3) for k in range(2)]}   # yeni dikilmiş fidan
    SPW = [('plane', 38), ('slim', 18), ('cypress', 8), ('pine', 12), ('acacia', 17), ('young', 7)]; SPS = {**dict.fromkeys(SPECIES, 1.0), 'pine': 0.74, 'cypress': 0.9}
def pick_species(o):
    tr = random.Random(int(o['x'] * 13 + o['y'] * 7) + 5)
    if MED:   # baskın tür: ağacın kendi 'sp' etiketi, yoksa bölgenin türü
        zn = math.sin(o['x'] * 0.031 + 1) + math.sin(o['y'] * 0.037 - o['x'] * 0.012); n = o.get('sp') or ('pine' if zn > 1.25 else 'acacia' if zn < -1.2 else 'cypress' if 0.42 < zn < 0.52 else 'plane')
        if tr.random() < 0.68: return n, tr.choice(SPECIES[n])
    t = tr.random() * sum(w for _, w in SPW)
    for n, w in SPW:
        t -= w
        if t <= 0: break
    return n, tr.choice(SPECIES[n])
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
    for (x0, y0, x1, y1) in LIVR:   # canlı trafik koridorunda gövde olmaz
        if x0 < x < x1 and y0 < y < y1: return True
    for (x0, y0, x1, y1), p in FOOTP:
        if x0 < x < x1 and y0 < y < y1 and _in_poly(x, y, p): return True
    for (x0, y0, x1, y1) in FOOT:
        if x0 - m < x < x1 + m and y0 - m < y < y1 + m: return True
    for (cx, cy, r) in FOOTC:
        if (x - cx) ** 2 + (y - cy) ** 2 < (r + m) ** 2: return True
    for (x0, y0, x1, y1) in NOTREE:
        if x0 - m < x < x1 + m and y0 - m < y < y1 + m: return True
    for p in WPOLY:
        xs = [q[0] for q in p]; ys = [q[1] for q in p]
        if min(xs) - 1 < x < max(xs) + 1 and min(ys) - 1 < y < max(ys) + 1 and _in_poly(x, y, p): return True
    return False
if DENSE:   # sokak ağaçları: sokak başına baskın tür, düzensiz aralık, boşluklar; canlı yolda sıra blok kenarında (koridor dışı)
    _sr = random.Random(99); _pz = next((b for b in S['blocks'] if b['k'] == 'plaza'), None)
    for e in S['edges'] + DAR + YAYA:
        hor_, c_, L0, L1 = edge_(e); dom = _sr.choice(('plane', 'plane', 'plane', 'slim', 'slim', 'acacia', 'acacia', 'pine', 'cypress')); lv, ya_ = live(e), e in YAYA; f = lane(e) if e in DAR else None
        for side in (-1, 1):
            t_ = L0 + RW + SW + 4 + _sr.uniform(0, 8); r0 = _sr.uniform(2.6, 4.2)
            while t_ < L1 - RW - SW - 4:
                v_ = side * (_sr.uniform(14.7, 15.8) if lv else _sr.uniform(5.2, 7.2) if ya_ else 11.5) if not f else f(t_)[0] + side * (f(t_)[1] + _sr.uniform(2.2, 3.6))
                x, y = (t_, c_ + v_) if hor_ else (c_ + v_, t_); q = _sr.random()
                if q < 0.87 and not (_pz and _pz['x'] - 2 < x < _pz['x'] + _pz['w'] + 2 and _pz['y'] - 2 < y < _pz['y'] + _pz['h'] + 2) and not any(abs(x - a) < 2 and abs(y - b) < 2 for a, b in LAMPS): S['objs'].append({'k': 't', 'x': x, 'y': y, 'r': r0 * _sr.uniform(0.8, 1.25), 'sp': dom if q > 0.07 else 'young'})
                t_ += _sr.uniform(5, 11.5) if _sr.random() < 0.93 else _sr.uniform(14, 24)
elif REAL:   # sokak ağaçları: kaldırım şeridinde, kavşaklardan uzak, düzensiz aralıklı
    _sr = random.Random(99); _off = RW + SW * 0.5; _ex = RW + SW + 4
    for a_, b_ in S['edges']:
        (ax_, ay_), (bx_, by_) = nodes[a_], nodes[b_]
        hor_ = ay_ == by_; L0, L1 = (min(ax_, bx_), max(ax_, bx_)) if hor_ else (min(ay_, by_), max(ay_, by_))
        for side in (-1, 1):
            t_ = L0 + _ex + _sr.uniform(0, 8)
            while t_ < L1 - _ex:
                if _sr.random() < 0.85:
                    S['objs'].append({'k': 't', 'x': t_ if hor_ else ax_ + side * _off, 'y': ay_ + side * _off if hor_ else t_, 'r': _sr.uniform(3.0, 4.2) if MED else _sr.uniform(2.4, 3.4)})
                t_ += _sr.uniform(7.5, 11) if MED else _sr.uniform(13, 21)
if MED:   # orman dokusu: parklar, yolsuz yeşil koridorlar, avlular
    _mr = random.Random(321); _cell = {}
    def _free(x, y, md):
        i, j = int(x // 6), int(y // 6)
        if any((x - a) ** 2 + (y - b) ** 2 < md * md for di in (-1, 0, 1) for dj in (-1, 0, 1) for a, b in _cell.get((i + di, j + dj), ())): return False
        _cell.setdefault((i, j), []).append((x, y)); return True
    def _acik(x, y): return math.sin(x * 0.21 + 0.09 * y) + math.sin(y * 0.24 - 0.07 * x + 2) > -0.7   # küçük çim açıklıkları
    def _put(x, y, r_, sp=None): S['objs'].append({'k': 't', 'x': x, 'y': y, 'r': r_, 'sp': sp})
    for b in S['blocks']:
        if b['k'] in ('park', 'lake') and onscr(b['x'] + b['w'] / 2, b['y'] + b['h'] / 2):
            for _ in range(int(b['w'] * b['h'] / 9)):
                x, y = _mr.uniform(b['x'] + 2, b['x'] + b['w'] - 2), _mr.uniform(b['y'] + 2, b['y'] + b['h'] - 2)
                if math.sin(x * 0.075 + b['y']) + math.sin(y * 0.09 + b['x']) > -0.4 and _acik(x, y) and _free(x, y, 4.9): _put(x, y, _mr.triangular(1.9, 5.8, 3.6))
    _roads = [(min(nodes[a][0], nodes[b][0]) - RW - SW, min(nodes[a][1], nodes[b][1]) - RW - SW, max(nodes[a][0], nodes[b][0]) + RW + SW, max(nodes[a][1], nodes[b][1]) + RW + SW) for a, b in EDG0] + OLDT + [(1506, 1842, 1698, 2002), (1521, 1698, 1569, 1726)] * OZEL
    _solid = _roads + [(b['x'], b['y'], b['x'] + b['w'], b['y'] + b['h']) for b in S['blocks']]
    for _ in range(90000):
        x, y = _mr.uniform(0, LW), _mr.uniform(0, LW)
        if onscr(x, y, 0, 60) and not any(a < x < c and b < y < d for a, b, c, d in _solid) and _acik(x, y) and _free(x, y, 5.2): _put(x, y, _mr.triangular(1.9, 5.6, 3.5))
    for x, y, r_, *sp in COURT:   # avlu kütlesi: açıklıklar, boy farkı
        if sp and sp[0] or _acik(x, y): _put(x, y, r_ * (1 if sp and sp[0] else _mr.uniform(0.6, 1.3)), *sp)
    for x, y in MEDT: _put(x, y, _mr.uniform(2.6, 3.5))
_nt0 = sum(1 for o in S['objs'] if o['k'] == 't')
S['objs'] = [o for o in S['objs'] if o['k'] != 't' or not tree_blocked(o)]
print('TREES kept', sum(1 for o in S['objs'] if o['k'] == 't'), 'of', _nt0)
TREE_OBJS = []
for o in S['objs']:
    if o['k'] == 't':
        rng.choice(TREES); _sn, _sm = pick_species(o)
        ob = bpy.data.objects.new('t', _sm); s = o['r'] / 3.0 * rng.uniform(0.85, 1.2) * SPS[_sn]
        if MED: s = min(2.0, s * random.Random(int(o['x'] * 31 + o['y'] * 17)).triangular(0.62, 1.4, 0.9))   # boy farkı
        ob.rotation_mode = 'ZYX'; ob.scale = (s, s, s * rng.uniform(0.9, 1.15)); ob.rotation_euler[2] = rng.uniform(0, 6.28)
        ob['wm'] = rng.uniform(0.5, 1.2) * SPM.get(_sn, 1.0); TREE_OBJS.append(ob)
    elif o['k'] == 'p':
        ob = bpy.data.objects.new('p', pole)
    else:
        continue
    ob.location = (o['x'], -o['y'], 0.1); sc.collection.objects.link(ob)

# ---------- ışık, gökyüzü, kamera ----------
PHS = {  # yükselti, azimut (ekranda sağ eksenden; 180-360 = kameraya bakan yarı), renk, enerji, dünya gücü
    'sunrise': (8, 190, (1.0, 0.60, 0.35), 3.0, 0.25), 'morning': (38, 215, (1.0, 0.93, 0.80), 4.0, 0.30),
    'noon': (42, 205, (1.0, 0.95, 0.86), 5.4, 0.16), 'afternoon': (38, 305, (1.0, 0.90, 0.72), 4.0, 0.30),
    'sunset': (6, 350, (1.0, 0.45, 0.20), 4.0, 0.30), 'night': (40, 215, (0.62, 0.72, 1.0), 1.0, 1.0)}
el_d, az_d, scol, sE, ws = PHS[PHASE]
if VIVID and not NIGHT: ws *= float(os.environ.get('MC_WS', '1.4'))   # gökyüzü cam yansımasında görünsün
if MED and PHASE == 'noon': el_d, scol, sE, ws = 37, (1.0, 0.92, 0.80), float(os.environ.get('MC_SUN', '7.0')), float(os.environ.get('MC_WS', '0.10'))
MPH = {'sunrise': ((1.0, 0.56, 0.31), 8.0, 0.22, 0.75, (0.60, 0.50, 0.44)), 'morning': ((1.0, 0.90, 0.75), 6.2, 0.13, 0.1, (0.60, 0.65, 0.70)),   # güneş rengi, enerji, gök, pozlama farkı, pus
       'afternoon': ((1.0, 0.86, 0.64), 6.4, 0.13, 0.1, (0.64, 0.64, 0.62)), 'sunset': ((1.0, 0.50, 0.24), 10.0, 0.24, 0.75, (0.58, 0.44, 0.38))} if MED else {}
if PHASE in MPH: scol, sE, ws = MPH[PHASE][:3]
OVC = {'cloudy': ((0.64, 0.67, 0.72), 0.12, 20, 1.7), 'rain': ((0.46, 0.50, 0.57), 0.06, 25, 1.35), 'snow': ((0.80, 0.84, 0.90), 0.10, 20, 0.62)}.get(WX)
OVS = {'sunrise': 0.55, 'morning': 0.85, 'noon': 1.0, 'afternoon': 0.85, 'sunset': 0.5}
if OVC:
    sE = sE * OVC[1] * (1 if not NIGHT else 2); scol = tuple(0.5 * c + 0.5 for c in scol)
en, az = math.radians(el_d), math.radians(az_d)
hd = Vector((1, 1, 0)).normalized() * math.cos(az) + Vector((-1, 1, 0)).normalized() * math.sin(az)
toward = Vector((hd.x * math.cos(en), hd.y * math.cos(en), math.sin(en)))
sun = bpy.data.lights.new('sun', 'SUN'); sun.energy = sE; sun.angle = math.radians((OVC[2] if OVC else 1.2 if MED else 0.6) if not NIGHT else 3); sun.color = scol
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
        try: sky.aerosol_density = 1.6
        except Exception: pass
        w.node_tree.links.new(sky.outputs['Color'], bg.inputs['Color'])
        if VIVID:   # yalnız yansıma ışınlarında gökyüzü parlak: camlar/su aynamsı görünür, aydınlatma ve gölge değişmez
            nl = w.node_tree.nodes; lp = nl.new('ShaderNodeLightPath'); gm = nl.new('ShaderNodeMath'); gm.operation = 'MULTIPLY_ADD'
            gm.inputs[1].default_value = float(os.environ.get('MC_GLOSS', '6')); gm.inputs[2].default_value = 1.0
            w.node_tree.links.new(lp.outputs['Is Glossy Ray'], gm.inputs[0])
            gs = nl.new('ShaderNodeMath'); gs.operation = 'MULTIPLY'; gs.inputs[1].default_value = ws
            w.node_tree.links.new(gm.outputs['Value'], gs.inputs[0]); w.node_tree.links.new(gs.outputs['Value'], bg.inputs['Strength'])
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
        lt = bpy.data.lights.new('l', 'POINT'); lt.energy = 6000 if MED and WX == 'rain' else 2500; lt.color = (1, 0.78, 0.45); lt.shadow_soft_size = 0.7
        lo = bpy.data.objects.new('l', lt); lo.location = (o['x'], -o['y'], 7.0); sc.collection.objects.link(lo)
        if MED: ob.visible_shadow = False   # başlık kendi ışığını kesmesin
    GS = 1.4   # gece gök gücü
    if MED:   # sokak ve meydan aydınlatması: aşağı bakan sıcak spotlar, dört ortak ışık verisi (son: meydan/otopark)
        bg.inputs['Color'].default_value = {'snow': (0.045, 0.065, 0.13, 1), 'rain': (0.050, 0.080, 0.17, 1), 'cloudy': (0.050, 0.080, 0.17, 1)}.get(WX, (0.05, 0.085, 0.20, 1))
        GS *= {'rain': 1.6, 'cloudy': 1.6, 'snow': 0.9}.get(WX, 1); nl = w.node_tree.nodes; lp = nl.new('ShaderNodeLightPath'); gm = nl.new('ShaderNodeMath'); gm.operation = 'MULTIPLY_ADD'
        gm.inputs[1].default_value = GS * (0.3 if WET else 2); gm.inputs[2].default_value = GS   # cam yansımasında gök daha parlak: kule yüzleri okunur
        w.node_tree.links.new(lp.outputs['Is Glossy Ray'], gm.inputs[0]); w.node_tree.links.new(gm.outputs[0], bg.inputs['Strength'])
        s2 = bpy.data.lights.new('sun2', 'SUN'); s2.energy = 0.35; s2.angle = 0.6; s2.color = (1.0, 0.80, 0.62)   # ay almayan sağ yüzlere sıcak şehir ışıması
        t2 = Vector((1, 1, 0)).normalized() * math.cos(math.radians(325)) + Vector((-1, 1, 0)).normalized() * math.sin(math.radians(325)); s2o = bpy.data.objects.new('sun2', s2); sc.collection.objects.link(s2o)
        s2o.rotation_euler = (-Vector((t2.x, t2.y, 0.45))).to_track_quat('-Z', 'Y').to_euler()
        sc.cycles.adaptive_threshold = 0.10   # aydınlık gece daha çok örnek ister; bu eşik süreyi eski düzeyde tutar
        SL = []
        for c, e in (((1.0, 0.44, 0.13), 11000), ((1.0, 0.54, 0.21), 11000), ((1.0, 0.66, 0.34), 9000), ((1.0, 0.56, 0.24), 5000)):
            lt = bpy.data.lights.new('sl', 'SPOT'); lt.energy = e * (0.45 if SNOW else 1) * 0.8; lt.color = c; lt.spot_size = 2.6; lt.spot_blend = 0.9; lt.shadow_soft_size = 0.5; SL.append(lt)
        pts = []; m_ = RW + SW + 3
        for a, b in S['edges'] + DAR + YAYA:
            (ax, ay), (bx, by) = nodes[a], nodes[b]; L_ = abs(bx - ax) + abs(by - ay); n = max(1, round((L_ - 2 * m_) / 36))
            for k in range(n + 1):
                t = (m_ + (L_ - 2 * m_) * k / n) / L_; q = 5 if k % 2 else -5
                pts.append((ax + (bx - ax) * t + (q if ax == bx else 0), ay + (by - ay) * t + (q if ay == by else 0), (a + b) % 3))
        for b in S['blocks']:
            if b['k'] in ('bld', 'villa', 'park', 'lake'): continue
            nx, ny = round(b['w'] / 38), round(b['h'] / 38)
            pts += [(b['x'] + b['w'] * (i + 0.5) / nx, b['y'] + b['h'] * (j + 0.5) / ny, 3) for i in range(nx) for j in range(ny)]
        pts = [p for p in pts if onscr(p[0], p[1], 0, 40) and not any(x0 < p[0] < x1 and y0 < p[1] < y1 for x0, y0, x1, y1 in FOOT)]
        for x, y, k in pts: lo = bpy.data.objects.new('sl', SL[k]); lo.location = (x, -y, 9.0); sc.collection.objects.link(lo)
        print('LAMPS', len(pts))
        pl = bpy.data.lights.new('pl', 'POINT'); pl.energy = 3800 * (0.5 if SNOW else 1); pl.color = (1.0, 0.72, 0.46); pl.shadow_soft_size = 0.5; n = 0
        for b in S['blocks']:   # park patikaları: direkli fener, her yöne ışık (ağaçların altı ve yanları görünsün)
            if b['k'] != 'park': continue
            K = max(6, round(b['w'] / 15))
            for sg in (-1, 1):
                for k in range(K):
                    t = (k + 0.5) / K; x = b['x'] + 3 + (b['w'] - 6) * t; y = b['y'] + b['h'] / 2 + sg * (b['h'] / 2 - 4) * math.cos(math.pi * t) + 5 * math.sin(7 * t) + 2.2 * (1 if k % 2 else -1)
                    for x0, y0, x1, y1 in NOTREE:   # saha ya da oyun alanına düşen direk en yakın kenara
                        if 14 < x1 - x0 < 40 and 14 < y1 - y0 < 40 and x0 < x < x1 and y0 < y < y1:
                            q = min(x - x0, x1 - x, y - y0, y1 - y)
                            if q == x - x0: x = x0
                            elif q == x1 - x: x = x1
                            elif q == y - y0: y = y0
                            else: y = y1
                    if b.get('pond'):   # gölete düşen direk kıyıya
                        px, py = b['x'] + b['w'] / 2, b['y'] + b['h'] / 2; q, e = math.hypot(x - px, y - py), min(b['w'], b['h']) * 0.2 + 2
                        if q < e: x, y = px + (x - px) * e / q, py + (y - py) * e / q
                    if not onscr(x, y, 0, 40): continue
                    n += 1
                    for me, z in ((pole, 0.1), (head, 7.3), (pl, 7.0)):
                        o = bpy.data.objects.new('pl', me); o.location = (x, -y, z); sc.collection.objects.link(o)
                        if me is head: o.visible_shadow = False
        print('PARK LAMPS', n)

cam = bpy.data.cameras.new('cam'); cam.type = 'ORTHO'; cam.ortho_scale = W / (math.sqrt(2) * C); cam.clip_end = 30000
co = bpy.data.objects.new('cam', cam); sc.collection.objects.link(co); sc.camera = co
co.rotation_euler = (math.radians(60), 0, math.radians(45))
tgt = Vector((LW / 2, -LW / 2, 0)); co.location = tgt + Vector((0.612, -0.612, 0.5)) * 5000

sc.render.engine = 'CYCLES'
cy = sc.cycles; cy.device = 'CPU'
cy.samples = SAMPLES; cy.use_denoising = True
try: cy.denoiser = 'OPENIMAGEDENOISE'
except Exception: pass
cy.max_bounces = 8; cy.diffuse_bounces = 4; cy.glossy_bounces = 4; cy.sample_clamp_indirect = 10; cy.filter_width = 1.15 if MED else 1.5
try: cy.denoising_input_passes = 'RGB_ALBEDO_NORMAL'
except Exception: pass
for vt in ('AgX', 'Filmic', 'Standard'):
    try: sc.view_settings.view_transform = vt; break
    except Exception: pass
for lk in ((os.environ.get('MC_LOOK', 'AgX - Punchy'),) if VIVID and not NIGHT else (os.environ.get('MC_LOOK', 'AgX - High Contrast'),) if MED and not NIGHT else ()) + ('AgX - Medium High Contrast', 'Medium High Contrast', 'Medium Contrast'):
    try: sc.view_settings.look = lk; break
    except Exception: pass
sc.view_settings.exposure = 0.8 if NIGHT else float(os.environ.get('MC_EXP', '-0.25' if VIVID else ('0.7' if WX in ('rain', 'cloudy') else '0.0') if MED else '-0.35'))
if MED and not NIGHT: sc.view_settings.exposure += (MPH[PHASE][3] if PHASE in MPH else 0) * (0.8 if OVC else 1) + (0.4 if SNOW else 0)
sc.render.resolution_x, sc.render.resolution_y = (1920, 540) if MODE == 'preview' else (W, H)
sc.render.resolution_percentage = 100
_BD = os.environ.get('MC_BORDER')
if _BD:
    _b = [float(v) for v in _BD.split(',')]
    sc.render.use_border = True; sc.render.use_crop_to_border = True
    sc.render.border_min_x, sc.render.border_min_y, sc.render.border_max_x, sc.render.border_max_y = _b[0], 1 - _b[3], _b[2], 1 - _b[1]
sc.render.image_settings.file_format = 'PNG'

HZ = float(os.environ.get('MC_HAZE', '0.17'))
if MED and not NIGHT and HZ > 0:   # mesafe pusu: kamera derinliğine göre her malzemeye soluk mavi-gri karışır (hacim yok, gürültü yok)
    hc = tuple(v * 0.56 * OVS[PHASE] for v in OVC[0]) if OVC else MPH[PHASE][4] if PHASE in MPH else (0.60, 0.66, 0.72)
    for m in bpy.data.materials:
        nt = m.node_tree; o_ = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
        if not o_ or not o_.inputs['Surface'].links: continue
        N, L = nt.nodes.new, nt.links.new
        cd, lp, mr, mu, em, mx = N('ShaderNodeCameraData'), N('ShaderNodeLightPath'), N('ShaderNodeMapRange'), N('ShaderNodeMath'), N('ShaderNodeEmission'), N('ShaderNodeMixShader')
        for k, v in (('From Min', 4600), ('From Max', 5450), ('To Min', 0.0), ('To Max', HZ)): mr.inputs[k].default_value = v
        mu.operation = 'MULTIPLY'; em.inputs['Color'].default_value = (*hc, 1); em.inputs['Strength'].default_value = float(os.environ.get('MC_HAZEL', '0.8'))
        L(cd.outputs['View Z Depth'], mr.inputs['Value']); L(mr.outputs[0], mu.inputs[0]); L(lp.outputs['Is Camera Ray'], mu.inputs[1]); L(mu.outputs[0], mx.inputs[0])
        L(o_.inputs['Surface'].links[0].from_socket, mx.inputs[1]); L(em.outputs[0], mx.inputs[2]); L(mx.outputs[0], o_.inputs['Surface'])
print('FACES', sum(len(o.data.polygons) for o in sc.objects if o.type == 'MESH' and o.data.users == 1), 'instanced', sum(len(o.data.polygons) for o in sc.objects if o.type == 'MESH' and o.data.users > 1))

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
elif MODE == 'wheel':   # dönen çarkın kareleri: her şey holdout, yalnız çark görünür; kırpılmış, şeffaf
    for ob in sc.objects:
        if ob.type == 'MESH': ob.is_holdout = True
    bx0, by0, bx1, by1 = wheel_bbox()
    sc.render.use_border = True; sc.render.use_crop_to_border = True
    sc.render.border_min_x, sc.render.border_max_x = (bx0 + 0.25) / W, (bx1 + 0.25) / W   # çeyrek piksel: kare boyu yuvarlamada kutudan kısa kalmasın
    sc.render.border_min_y, sc.render.border_max_y = 1 - (by1 - 0.25) / H, 1 - (by0 - 0.25) / H
    wtag = 'ov' if (WX in ('cloudy', 'rain', 'snow') and not NIGHT) else PHASE
    os.makedirs(D + '/fair', exist_ok=True); cy.samples = SAMPLES
    for k in range(WF):
        objs = wheel_geo(math.radians(k * 30.0 / WF))
        go(D + '/fair/wheel_%s_%d.png' % (wtag, k), True)
        for o_ in objs: bpy.data.objects.remove(o_, do_unlink=True)
elif MODE == 'mask':
    for ob in sc.objects:
        if ob.get('hold'): ob.is_holdout = True
    if WX == 'wind':
        for ob in TREE_OBJS: ob.is_holdout = True
    cy.samples = 24; cy.use_denoising = False
    go(D + ('/occ_mask_wind.png' if WX == 'wind' else '/occ_mask.png'), True)
else:
    go(D + {'preview': '/preview_%s%s.png', 'mid': '/mid_%s%s.png', 'full': '/city_%s%s.png'}[MODE] % (tag, PHASE), False)
if MODE in ('full', 'mid') and 'wheel' in FAIR:
    try:
        json.dump({'wheel': {'c': list(FAIR['wheel']), 'bbox': list(wheel_bbox()), 'frames': WF, 'period': 30.0},
                   }, open(D + '/fair.json', 'w'))
        mw = FAIR.get('mall_walk'); cj = json.load(open(D + '/city.json')); cj['parks'] = [q for q in cj.get('parks', []) if not q.get('mall')]
        if mw and onscr(mw['x'] + mw['w'] / 2, mw['y'] + mw['h'] / 2, 0, -40):
            cj['parks'].append({'k': 'plaza', 'x': round(mw['x']), 'y': round(mw['y']), 'w': round(mw['w']), 'h': round(mw['h']), 'mall': True})
        fw = FAIR.get('fair_walk')
        cj['parks'] = [q for q in cj['parks'] if not q.get('fair')]
        if fw and onscr(fw['x'] + fw['w'] / 2, fw['y'] + fw['h'] / 2, 0, -40):
            cj['parks'].append({'k': 'plaza', 'x': round(fw['x']), 'y': round(fw['y']), 'w': round(fw['w']), 'h': round(fw['h']), 'fair': True, 'crowd': 50})
        json.dump(cj, open(D + '/city.json', 'w'))
    except Exception as ex: print('fair/city json:', ex)
print('RENDER_DONE')

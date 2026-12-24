#!/usr/bin/env python3
"""Mini City Studio: yerel (127.0.0.1) web arayüzü. Şehri ayarlar, önizler, render eder, eklentiye uygular.
Yalnızca standart kütüphane kullanır. Çalıştır: python3 studio/server.py"""
import copy, hashlib, json, os, re, shutil, signal, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

EXT = Path(__file__).resolve().parent.parent
ST = EXT / 'studio'
BUILD, PREV, PROF = ST / 'build', ST / 'preview', ST / 'profiles'
BLENDER = Path.home() / '.local/opt/blender-5.0.1-linux-x64/blender'
UUID = 'minicity@tekinaltun'
PORT = int(os.environ.get('MC_PORT', '8765'))
PHASES = ['sunrise', 'morning', 'noon', 'afternoon', 'sunset', 'night']
WEATHERS = ['clear', 'cloudy', 'rain', 'snow', 'wind']
QUAL = {'draft': 32, 'normal': 64, 'high': 96}
LMK = ['mosque', 'stadium', 'lake', 'fair', 'mall', 'market', 'school']
LAYOUT_KEYS = ['seed', 'green', 'houses', 'buildings', 'height', 'season', 'landmarks']

DEFAULT = {
    'seed': 7, 'green': 50, 'houses': 50, 'buildings': 50, 'height': 50, 'season': 'summer',
    'landmarks': {k: True for k in LMK},
    'cars': 54, 'people': 60, 'speed': 50, 'parkPeople': True, 'pauseOnBattery': True, 'lockScreen': True,
    'timeOfDay': True, 'fixedPhase': 'noon', 'motion': 'balanced', 'weather': 'auto', 'lat': 41.008, 'lon': 28.978,
    'quality': 'normal', 'renderWeathers': ['clear', 'cloudy', 'rain', 'snow', 'wind'],
}
RANGES = {'green': (0, 100), 'houses': (0, 100), 'buildings': (0, 100), 'height': (0, 100), 'cars': (0, 180),
          'people': (0, 225), 'speed': (0, 100), 'seed': (1, 99999), 'lat': (-85, 85), 'lon': (-180, 180)}
ENUMS = {'motion': ['eco', 'balanced', 'smooth'], 'season': ['spring', 'summer', 'autumn', 'winter'], 'fixedPhase': PHASES, 'quality': list(QUAL),
         'weather': ['auto', 'off'] + WEATHERS}
BOOLS = ['parkPeople', 'pauseOnBattery', 'lockScreen', 'timeOfDay']
LIVE_KEYS = ['motion', 'cars', 'people', 'speed', 'parkPeople', 'pauseOnBattery', 'lockScreen', 'timeOfDay', 'fixedPhase', 'weather', 'lat', 'lon']

PRESETS = {
    'Dengeli': {'green': 50, 'houses': 50, 'buildings': 50, 'height': 50, 'season': 'summer', 'cars': 54, 'people': 60},
    'Yeşil mahalle': {'green': 95, 'houses': 80, 'buildings': 25, 'height': 40, 'season': 'spring', 'cars': 39, 'people': 90},
    'Metropol': {'green': 20, 'houses': 10, 'buildings': 95, 'height': 95, 'season': 'summer', 'cars': 105, 'people': 105},
    'Sakin kasaba': {'green': 70, 'houses': 92, 'buildings': 8, 'height': 25, 'season': 'summer', 'cars': 24, 'people': 45},
    'Sonbahar': {'green': 65, 'houses': 55, 'buildings': 45, 'height': 50, 'season': 'autumn'},
}

LOCK = threading.Lock()
JOB = {'kind': None, 'status': 'idle', 'step': 0, 'total': 0, 'label': '', 'started': 0, 'eta': 0, 'error': '', 'done_at': 0}
PROC = {'p': None, 'cancel': False}
LOGF = ST / 'job.log'


def jread(p, d):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return d


def jwrite(p, o):
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(str(p) + '.tmp')
    tmp.write_text(json.dumps(o, ensure_ascii=False, indent=1))
    tmp.replace(p)


def sanitize(patch, base=None):
    """Bilinmeyen anahtarları atar, aralıkları ve türleri düzeltir."""
    out = {}
    for k, v in (patch or {}).items():
        try:
            if k in RANGES:
                lo, hi = RANGES[k]
                out[k] = max(lo, min(hi, float(v) if k in ('lat', 'lon') else int(round(float(v)))))
            elif k in ENUMS:
                if v in ENUMS[k]: out[k] = v
            elif k in BOOLS:
                out[k] = bool(v)
            elif k == 'landmarks' and isinstance(v, dict):
                cur = dict((base or DEFAULT)['landmarks'])
                for kk, vv in v.items():
                    if kk in LMK: cur[kk] = bool(vv)
                out[k] = cur
            elif k == 'renderWeathers' and isinstance(v, list):
                ws = [w for w in WEATHERS if w in v]
                if 'clear' not in ws: ws.insert(0, 'clear')
                out[k] = ws
        except (TypeError, ValueError):
            pass
    return out


def state_load():
    s = jread(ST / 'state.json', {})
    p = copy.deepcopy(DEFAULT)
    p.update(sanitize(s.get('params', {}), p))
    return p, s.get('installed', {})


def state_save(params, installed):
    jwrite(ST / 'state.json', {'params': params, 'installed': installed})


def layout_hash(p):
    return hashlib.sha1(json.dumps({k: p[k] for k in LAYOUT_KEYS}, sort_keys=True).encode()).hexdigest()[:10]


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def reload_extension():
    sh(['gnome-extensions', 'disable', UUID]); time.sleep(1.2); sh(['gnome-extensions', 'enable', UUID])


def apply_live(p):
    """config.json'a canlı ayarları yazar ve eklentiyi yeniden yükler (render gerekmez)."""
    cfgp = EXT / 'config.json'
    c = jread(cfgp, {})
    k = 0.4 + p['speed'] / 100 * 1.2
    c.update({'tickMs': {'eco': 400, 'balanced': 200, 'smooth': 100}[p['motion']], 'cars': p['cars'], 'people': p['people'], 'speed': [round(1.5 * k, 2), round(3 * k, 2)],
              'pedSpeed': [round(0.3 * k, 2), round(0.7 * k, 2)], 'parkPeople': p['parkPeople'],
              'pauseOnBattery': p['pauseOnBattery'], 'lockScreen': p['lockScreen'], 'timeOfDay': p['timeOfDay'],
              'fixedPhase': p['fixedPhase'], 'weather': p['weather'], 'lat': p['lat'], 'lon': p['lon']})
    jwrite(cfgp, c)
    reload_extension()


# ---------------- süre tahmini ----------------
def est_full(samples): return 40 + 3.0 * samples
def est_trees(samples): return 30 + 0.9 * samples
def est_wheel(samples): return 14 + 0.5 * samples


def plan(p, weathers=None, phases=None):
    weathers = [w for w in WEATHERS if w in (weathers or p['renderWeathers'])]
    if 'clear' not in weathers: weathers.insert(0, 'clear')
    phases = phases or (PHASES if p['timeOfDay'] else [p['fixedPhase']])
    return weathers, phases


def build_steps(p, weathers, phases, quality):
    S = QUAL[quality]
    steps = [('Şehir düzeni üretiliyor', ['gjs', '-m', str(EXT / 'tools/gen.js'), '5120', '1440', str(p['seed'])], 5)]
    R = lambda *a: ['nice', '-n', '10', str(BLENDER), '-b', '--python-exit-code', '1', '-P', str(EXT / 'tools/render.py'), '--', *a]
    steps.append(('Engel maskesi', R('mask', '24', 'noon', 'clear'), 40))
    if 'wind' in weathers: steps.append(('Rüzgâr maskesi', R('mask', '24', 'noon', 'wind'), 40))
    for w in weathers:
        tag = '' if w == 'clear' else w + '_'
        mask = 'occ_mask_wind.png' if w == 'wind' else 'occ_mask.png'
        for ph in phases:
            steps.append((f'{w} / {ph}', R('full', str(S), ph, w), est_full(S)))
            steps.append((f'{w} / {ph} katman', ['magick', str(BUILD / f'city_{tag}{ph}.png'), '(', str(BUILD / mask), '-alpha', 'extract', ')',
                                                '-compose', 'CopyOpacity', '-composite', str(BUILD / f'occ_{tag}{ph}.png')], 8))
            if w == 'wind':
                for k in range(3):
                    steps.append((f'wind / {ph} ağaç {k + 1}/3', R('trees', str(max(24, S * 3 // 4)), ph, 'wind', str(k)), est_trees(S)))
    for ph in [x for x in phases if x != 'night']:   # araçların bina gölgesinde koyulaşması için (açık hava + engel maskesinden)
        steps.append((f'gölge maskesi / {ph}', [sys.executable, str(EXT / 'tools/golge.py'), str(BUILD / f'city_{ph}.png'),
                                                str(BUILD / 'occ_mask.png'), str(BUILD / f'golge_{ph}.png')], 5))
    wheel = phases if p['landmarks']['fair'] else []   # lunapark kapalıysa çark yok (render.py hata verir)
    for ph in wheel:   # lunapark dönme dolap kareleri: her ışık için bir set, kapalı hava için bir set
        steps.append((f'lunapark çarkı / {ph}', R('wheel', str(max(24, S // 2)), ph, 'clear'), est_wheel(S)))
    if any(w in weathers for w in ('cloudy', 'rain', 'snow')) and 'noon' in wheel:
        steps.append(('lunapark çarkı / kapalı hava', R('wheel', str(max(24, S // 2)), 'noon', 'cloudy'), est_wheel(S)))
    return steps


def estimate(p, weathers=None, quality=None, phases=None):
    weathers, phases = plan(p, weathers, phases)
    steps = build_steps(p, weathers, phases, quality or p['quality'])
    return {'seconds': int(sum(s[2] for s in steps)), 'images': len(weathers) * len(phases), 'weathers': weathers, 'phases': phases}


# ---------------- iş çalıştırma ----------------
def log(msg):
    ST.mkdir(exist_ok=True)
    with open(LOGF, 'a') as f: f.write(msg + '\n')


def run_cmd(cmd, env):
    with open(LOGF, 'a') as lf:
        lf.write('$ ' + ' '.join(cmd) + '\n')
        p = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env, start_new_session=True)
        PROC['p'] = p
        rc = p.wait()
        PROC['p'] = None
    return rc


def set_job(**kw):
    with LOCK: JOB.update(kw)


def render_job(p, weathers, phases, quality):
    try:
        BUILD.mkdir(parents=True, exist_ok=True)
        for f in BUILD.glob('*.png'): f.unlink()
        (BUILD / 'fair').mkdir(exist_ok=True)
        for f in (BUILD / 'fair').glob('*.png'): f.unlink()
        jwrite(BUILD / 'params.json', p)
        env = dict(os.environ, MC_DIR=str(BUILD), MC_PARAMS=str(BUILD / 'params.json'))
        steps = build_steps(p, weathers, phases, quality)
        total_est = sum(s[2] for s in steps); done_est = 0.0; ratio = 1.0
        set_job(kind='render', status='running', total=len(steps), step=0, started=time.time(), error='', label=steps[0][0])
        log(f'=== RENDER {time.strftime("%H:%M:%S")} hava={weathers} saatler={phases} kalite={quality} ===')
        for i, (label, cmd, est) in enumerate(steps):
            if PROC['cancel']: raise RuntimeError('iptal edildi')
            set_job(step=i, label=label, eta=int((total_est - done_est) * ratio))
            t0 = time.time()
            rc = run_cmd(cmd, env)
            if PROC['cancel']: raise RuntimeError('iptal edildi')
            if rc != 0: raise RuntimeError(f'{label}: komut hata verdi (kod {rc}); job.log dosyasına bak')
            dt = time.time() - t0
            if est >= 30: ratio = 0.6 * ratio + 0.4 * (dt / est)
            done_est += est
        set_job(label='Eklentiye kopyalanıyor', step=len(steps), eta=0)
        install(p, weathers, phases)
        set_job(status='done', label='Bitti', done_at=time.time())
    except Exception as e:
        log(f'HATA: {e}')
        set_job(status='error', error=str(e), label='Hata')
    finally:
        PROC['cancel'] = False


def install(p, weathers, phases):
    """BUILD içindeki sonuçları atomik olarak eklenti klasörüne taşır, eski/uyumsuz dosyaları temizler."""
    params, inst = state_load()
    h = layout_hash(p)
    new = [f for f in BUILD.glob('*.png') if re.match(r'(city|occ|trees|golge)_', f.name) and not f.name.startswith('occ_mask')]
    if inst.get('hash') != h:
        for f in EXT.glob('*.png'):
            if re.match(r'(city|occ|trees|golge)_', f.name) and not f.name.startswith('occ_mask'): f.unlink()
        have = {'weathers': [], 'phases': []}
    else:
        have = {'weathers': list(inst.get('weathers', [])), 'phases': list(inst.get('phases', []))}
    for f in new:
        tmp = EXT / (f.name + '.new'); shutil.copy2(f, tmp); tmp.replace(EXT / f.name)
    (EXT / 'fair').mkdir(exist_ok=True)
    if inst.get('hash') != h:
        for f in (EXT / 'fair').glob('*.png'): f.unlink()
    for f in (BUILD / 'fair').glob('*.png'):
        tmp = EXT / 'fair' / (f.name + '.new'); shutil.copy2(f, tmp); tmp.replace(EXT / 'fair' / f.name)
    for name in ('city.json', 'scene.json', 'fair.json'):
        if not (BUILD / name).exists(): continue
        tmp = EXT / (name + '.new'); shutil.copy2(BUILD / name, tmp); tmp.replace(EXT / name)
    ph0 = phases[0] if not p['timeOfDay'] else 'noon'
    src = EXT / f'city_{ph0}.png'
    if src.exists(): shutil.copy2(src, EXT / 'city.png')
    have['weathers'] = sorted(set(have['weathers']) | set(weathers), key=WEATHERS.index)
    have['phases'] = sorted(set(have['phases']) | set(phases), key=PHASES.index)
    state_save(params, {'hash': h, 'weathers': have['weathers'], 'phases': have['phases'], 'time': int(time.time())})
    apply_live(params)


def preview_job(p, phase, weather):
    try:
        PREV.mkdir(parents=True, exist_ok=True)
        for f in PREV.glob('*.png'): f.unlink()
        jwrite(PREV / 'params.json', p)
        env = dict(os.environ, MC_DIR=str(PREV), MC_PARAMS=str(PREV / 'params.json'))
        set_job(kind='preview', status='running', step=0, total=2, started=time.time(), error='', label='Düzen üretiliyor', eta=25)
        if run_cmd(['gjs', '-m', str(EXT / 'tools/gen.js'), '5120', '1440', str(p['seed'])], env) != 0: raise RuntimeError('gen.js hata verdi')
        set_job(step=1, label='Önizleme render ediliyor', eta=20)
        if run_cmd(['nice', '-n', '10', str(BLENDER), '-b', '--python-exit-code', '1', '-P', str(EXT / 'tools/render.py'), '--', 'preview', '24', phase, weather], env) != 0:
            raise RuntimeError('Blender hata verdi')
        png = next(PREV.glob('preview_*.png'))
        sh(['magick', str(png), '-resize', '1600x', '-quality', '90', str(PREV / 'preview.jpg')])
        set_job(status='done', label='Önizleme hazır', step=2, done_at=time.time())
    except Exception as e:
        log(f'HATA: {e}')
        set_job(status='error', error=str(e), label='Hata')


def start(kind, fn, *args):
    with LOCK:
        if JOB['status'] == 'running': return False
        JOB.update(kind=kind, status='running', label='Başlıyor', step=0, total=1, error='')
    threading.Thread(target=fn, args=args, daemon=True).start()
    return True


# ---------------- doğal dil (claude CLI) ----------------
SCHEMA = """Sen bir izometrik mini şehir duvar kağıdı ayar yorumlayıcısısın. Kullanıcının isteğini aşağıdaki JSON ayarlarına çevir.
Yalnızca DEĞİŞMESİ GEREKEN anahtarları ver. Yanıtın SADECE tek bir JSON nesnesi olsun, başka metin yazma.
Anahtarlar: green(0-100 yeşillik/ağaç/park), houses(0-100 villa/ev sayısı), buildings(0-100 bina yoğunluğu, şehir merkezi büyüklüğü),
height(0-100 gökdelen yüksekliği), cars(0-120), people(0-150), speed(0-100 trafik/yaya hızı), motion(eco|balanced|smooth; akıcılık, eco en az işlemci), season(spring|summer|autumn|winter),
weather(auto|off|clear|cloudy|rain|snow|wind; auto=internetten gerçek hava, off=hava efekti yok, diğerleri sabit hava),
timeOfDay(true=gerçek güneşe göre gün döngüsü, false=sabit saat), fixedPhase(sunrise|morning|noon|afternoon|sunset|night; timeOfDay=false iken),
landmarks(nesne: mosque,stadium,lake,fair,mall,market,school -> true/false), parkPeople(bool), seed(1-99999 farklı rastgele şehir).
Mevcut ayarlar: __CUR__
Çıktı biçimi: {"params": {...}, "notes": "Türkçe tek cümle özet", "unsupported": ["desteklenmeyen istekler"]}
Kullanıcı isteği: """


def heuristic(text, cur):
    t = text.lower(); d = {}
    more = any(w in t for w in ('daha çok', 'daha fazla', 'arttır', 'artır', 'bol')); less = any(w in t for w in ('daha az', 'azalt', 'az '))
    step = 25 if more else -25 if less else 0
    for kw, key in (('yeşil', 'green'), ('orman', 'green'), ('ağaç', 'green'), ('villa', 'houses'), (' ev', 'houses'), ('bina', 'buildings'), ('gökdelen', 'height'),
                    ('araba', 'cars'), ('trafik', 'cars'), ('insan', 'people'), ('yaya', 'people')):
        if kw in t and step: d[key] = cur.get(key, 50) + step * (2 if key in ('cars', 'people') else 1)
    for kw, v in (('kar', 'snow'), ('yağmur', 'rain'), ('bulut', 'cloudy'), ('rüzgar', 'wind'), ('rüzgâr', 'wind'), ('güneşli', 'clear')):
        if kw in t: d['weather'] = v
    for kw, v in (('gece', 'night'), ('gün batımı', 'sunset'), ('gündoğumu', 'sunrise'), ('gün doğumu', 'sunrise'), ('öğle', 'noon'), ('sabah', 'morning'), ('ikindi', 'afternoon')):
        if kw in t: d['timeOfDay'] = False; d['fixedPhase'] = v
    for kw, v in (('kış', 'winter'), ('sonbahar', 'autumn'), ('ilkbahar', 'spring'), ('bahar', 'spring'), ('yaz', 'summer')):
        if kw in t: d['season'] = v; break
    return {'params': d, 'notes': 'Yapay zekâ yanıt vermedi; anahtar kelimelerle yorumlandı.', 'unsupported': []}


def interpret(text, cur):
    prompt = SCHEMA.replace('__CUR__', json.dumps({k: cur[k] for k in cur if k not in ('quality', 'renderWeathers', 'lat', 'lon')}, ensure_ascii=False)) + text.strip()[:600]
    for extra in (['--model', 'haiku'], []):
        try:
            r = subprocess.run(['claude', '-p', prompt, *extra], capture_output=True, text=True, timeout=120, cwd=str(ST))
            m = re.search(r'\{.*\}', r.stdout, re.S)
            if r.returncode == 0 and m:
                o = json.loads(m.group(0))
                return {'params': sanitize(o.get('params', {}), cur), 'notes': str(o.get('notes', ''))[:300],
                        'unsupported': [str(x)[:120] for x in o.get('unsupported', [])][:6], 'ai': True}
        except Exception as e:
            log(f'claude hata: {e}')
    h = heuristic(text, cur); h['params'] = sanitize(h['params'], cur); h['ai'] = False
    return h


# ---------------- HTTP ----------------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, body, ctype='application/json'):
        b = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', ctype + ('; charset=utf-8' if ctype.startswith('text') or ctype == 'application/json' else ''))
        self.send_header('Content-Length', str(len(b))); self.send_header('Cache-Control', 'no-store')
        self.end_headers(); self.wfile.write(b)

    def _ok_origin(self):
        host = self.headers.get('Host', '')
        if host.split(':')[0] not in ('127.0.0.1', 'localhost'): return False
        o = self.headers.get('Origin')
        return o is None or urlparse(o).hostname in ('127.0.0.1', 'localhost')

    def do_GET(self):
        if not self._ok_origin(): return self._send(403, {'error': 'yasak'})
        u = urlparse(self.path)
        if u.path in ('/', '/index.html'): return self._send(200, (ST / 'index.html').read_bytes(), 'text/html')
        if u.path == '/preview.jpg':
            f = PREV / 'preview.jpg'
            return self._send(200, f.read_bytes(), 'image/jpeg') if f.exists() else self._send(404, {'error': 'yok'})
        if u.path == '/api/state':
            p, inst = state_load()
            with LOCK: job = dict(JOB)
            if job['status'] == 'running' and job['kind'] == 'render':
                job['elapsed'] = int(time.time() - job['started'])
            return self._send(200, {'params': p, 'installed': inst, 'dirty': layout_hash(p) != inst.get('hash'), 'job': job, 'presets': PRESETS, 'profiles': sorted(f.stem for f in PROF.glob('*.json')),
                                    'estimate': estimate(p), 'defaults': DEFAULT})
        if u.path == '/api/estimate':
            q = parse_qs(u.query); p, _ = state_load()
            ws = [w for w in q.get('w', [''])[0].split(',') if w] or None
            return self._send(200, estimate(p, ws, q.get('q', [None])[0] if q.get('q', [None])[0] in QUAL else None))
        if u.path == '/api/log':
            try: txt = LOGF.read_text()[-4000:]
            except Exception: txt = ''
            return self._send(200, {'log': txt})
        if u.path == '/api/ping': return self._send(200, {'ok': True})
        self._send(404, {'error': 'yok'})

    def do_POST(self):
        if not self._ok_origin(): return self._send(403, {'error': 'yasak'})
        n = int(self.headers.get('Content-Length') or 0)
        try: body = json.loads(self.rfile.read(n) or b'{}')
        except Exception: return self._send(400, {'error': 'geçersiz JSON'})
        path = urlparse(self.path).path
        p, inst = state_load()
        if path == '/api/params':
            p.update(sanitize(body.get('params', {}), p)); state_save(p, inst)
            return self._send(200, {'params': p, 'estimate': estimate(p), 'dirty': layout_hash(p) != inst.get('hash')})
        if path == '/api/live':
            apply_live(p); return self._send(200, {'ok': True})
        if path == '/api/preview':
            ph = body.get('phase') if body.get('phase') in PHASES else 'noon'
            w = body.get('weather') if body.get('weather') in WEATHERS else 'clear'
            return self._send(200, {'started': start('preview', preview_job, copy.deepcopy(p), ph, w)})
        if path == '/api/render':
            ws, phs = plan(p, body.get('weathers'), None)
            q = body.get('quality') if body.get('quality') in QUAL else p['quality']
            return self._send(200, {'started': start('render', render_job, copy.deepcopy(p), ws, phs, q)})
        if path == '/api/cancel':
            PROC['cancel'] = True
            pr = PROC['p']
            if pr:
                try: os.killpg(pr.pid, signal.SIGTERM)
                except Exception: pass
            return self._send(200, {'ok': True})
        if path == '/api/prompt':
            return self._send(200, interpret(str(body.get('text', '')), p))
        if path == '/api/reset':
            state_save(copy.deepcopy(DEFAULT), inst); return self._send(200, {'params': DEFAULT})
        if path in ('/api/profile/save', '/api/profile/load', '/api/profile/delete'):
            name = re.sub(r'[^\w\- çğıöşüÇĞİÖŞÜ]', '', str(body.get('name', '')))[:40].strip()
            if not name: return self._send(400, {'error': 'ad gerekli'})
            f = PROF / f'{name}.json'
            if path.endswith('save'): jwrite(f, p)
            elif path.endswith('delete'): f.unlink(missing_ok=True)
            else:
                if not f.exists(): return self._send(404, {'error': 'profil yok'})
                p.update(sanitize(jread(f, {}), p)); state_save(p, inst)
            return self._send(200, {'params': p, 'profiles': sorted(x.stem for x in PROF.glob('*.json'))})
        self._send(404, {'error': 'yok'})


def main():
    ST.mkdir(exist_ok=True); PROF.mkdir(exist_ok=True)
    srv = ThreadingHTTPServer(('127.0.0.1', PORT), H)
    print(f'Mini City Studio: http://127.0.0.1:{PORT}', flush=True)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == '__main__':
    main()

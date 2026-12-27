import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import UPowerGlib from 'gi://UPowerGlib';
import Soup from 'gi://Soup?version=3.0';
import Cogl from 'gi://Cogl';
import GdkPixbuf from 'gi://GdkPixbuf';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const DEF = {lockBlur: 0.25, timeOfDay: true, fixedPhase: 'noon', parkPeople: true, weather: 'auto', weatherMin: 20, fxRain: 110, fxSnow: 150, lat: 41.008, lon: 28.978, lockScreen: true, tickMs: 100, cars: 54, people: 60, pedSpeed: [0.3, 0.7], speed: [1.5, 3], carLen: 8, carWid: 4, pauseOnBattery: true};
// tür: [ağırlık, yarı boy (birim), renk ağırlıkları]. Boya sırası: beyaz, siyah, gri, gümüş, mavi, kırmızı, bej, yeşil
const PAINT = [28, 20, 18, 13, 8, 7, 3, 3];
const KIND = {sedan: [27, 2.5, PAINT], hatch: [24, 2.2, PAINT], suv: [20, 2.5, PAINT], taxi: [9, 2.5, [6, 2, 1]], van: [6, 2.8, [5, 3, 2]],
    minibus: [3, 2.8, [2, 1, 1]], bus: [4, 6.4, [1, 1, 1]], truck: [3, 3.1, [3, 1, 1]], moto: [4, 1.3, [2, 1, 1]]};
const NPED = 16, NODE = 14;   // insan görünümü sayısı; kavşak yarıçapı (yaya geçidi dahil)
// Hız birimi/100 ms: sollama yok, fren ivmesi BRK/2, dönüşte ve düz geçişte üst hız
const BRK = 0.08, ACC = 0.035, VTURN = 0.65, VCROSS = 1.25;
const CLOUD = {w: 960, h: 480, scale: 6.67, dark: 0.44, vx: 3.8, vy: 1.1};   // doku boyu, büyütme, koyuluk, 100 ms'de kayma (px)
const pick = (w, u) => { let s = u * w.reduce((a, b) => a + b), i = 0; while (i < w.length - 1 && (s -= w[i]) >= 0) i++; return i; };
const DIR = '/minicity@tekinaltun/', PNG = `${DIR}city.png`;
const LOCK = `${GLib.get_user_config_dir()}/minicity-kilit.json`;   // kilit ekranının eklentiden önceki görseli
// Gerçek güneş doğuş/batış saatleri (SunCalc algoritması, internet gerekmez).
const RAD = Math.PI / 180, DAYMS = 86400000, J1970 = 2440588, J2000 = 2451545;
function sunTimes(date, lat, lng) {
    const lw = RAD * -lng, phi = RAD * lat;
    const d = date.valueOf() / DAYMS - 0.5 + J1970 - J2000;
    const n = Math.round(d - 0.0009 - lw / (2 * Math.PI)), ds = 0.0009 + lw / (2 * Math.PI) + n;
    const M = RAD * (357.5291 + 0.98560028 * ds);
    const L = M + RAD * (1.9148 * Math.sin(M) + 0.02 * Math.sin(2 * M) + 0.0003 * Math.sin(3 * M)) + RAD * 102.9372 + Math.PI;
    const dec = Math.asin(Math.sin(RAD * 23.4397) * Math.sin(L));
    const Jn = J2000 + ds + 0.0053 * Math.sin(M) - 0.0069 * Math.sin(2 * L);
    const w = Math.acos((Math.sin(RAD * -0.833) - Math.sin(phi) * Math.sin(dec)) / (Math.cos(phi) * Math.cos(dec)));
    const a = 0.0009 + (w + lw) / (2 * Math.PI) + n;
    const Js = J2000 + a + 0.0053 * Math.sin(M) - 0.0069 * Math.sin(2 * L);
    const fromJ = j => new Date((j + 0.5 - J1970) * DAYMS);
    return {rise: fromJ(Jn - (Js - Jn)), noon: fromJ(Jn), set: fromJ(Js)};
}
const hrs = d => d.getHours() + d.getMinutes() / 60 + d.getSeconds() / 3600;
const fmt = h => `${String(Math.floor(h)).padStart(2, '0')}:${String(Math.round((h % 1) * 60) % 60).padStart(2, '0')}`;

export class Impl {
    constructor(path) { this.path = path; }

    _read(name) {
        const [, bytes] = Gio.File.new_for_path(`${this.path}/${name}`).load_contents(null);
        return JSON.parse(new TextDecoder().decode(bytes));
    }

    enable() {
        this._city = this._read('city.json');
        let c = {};
        try { c = this._read('config.json'); } catch (e) { console.warn(`minicity: config.json: ${e.message}`); }
        this._cfg = {...DEF, ...c};
        this._tid = 0;
        this._nid = 0;
        this._a = this._b = null;
        this._bg = new Gio.Settings({schema_id: 'org.gnome.desktop.background'});
        this._ifs = new Gio.Settings({schema_id: 'org.gnome.desktop.interface'});
        this._ss = new Gio.Settings({schema_id: 'org.gnome.desktop.screensaver'});
        this._up = UPowerGlib.Client.new();

        const W = () => new St.Widget({reactive: false});
        this._layer = new Clutter.Actor({clip_to_allocation: true});
        this._imgA = W(); this._imgB = W();
        this._carsG = new Clutter.Actor();
        this._occA = W(); this._occB = W();
        this._trA = [W(), W(), W()]; this._trB = [W(), W(), W()];
        this._fx = new Clutter.Actor(); this._fxp = []; this._fxk = '';
        this._cl = new Clutter.Actor({content_repeat: Clutter.ContentRepeat.BOTH}); this._cl.set_pivot_point(0, 0); this._cl.set_content(this._img('bulut')?.[0] ?? null);
        for (const a of [this._imgA, this._imgB, this._carsG, ...this._trA, ...this._trB, this._occA, this._occB, this._cl, this._fx]) this._layer.add_child(a);
        this._wx = 'clear';
        this._http = new Soup.Session({timeout: 15, user_agent: 'minicity-wallpaper/1.0'});
        this._cancel = new Gio.Cancellable();
        Main.layoutManager._backgroundGroup.add_child(this._layer);

        this._cars = [];
        const {adj, nodes} = this._city, kinds = Object.keys(KIND);
        this._nod = nodes.map(() => ({key: -1, n: 0}));   // kavşak kilidi: aynı anda tek geçiş yönü
        this._edg = new Map();                            // yön başına şerit: en arkadaki araç
        adj.forEach((l, a) => l.forEach(b => this._edg.set(a * 1000 + b, {last: null})));
        const total = this._cfg.cars + this._cfg.people;
        for (let i = 0; i < total; i++) {
            const ped = i >= this._cfg.cars, [lo, hi] = ped ? this._cfg.pedSpeed : this._cfg.speed;
            const c = {ped, v: 0, vm: lo + Math.random() * (hi - lo), d: 0, f: 0, r0: 0, beg: 0, hold: null, a: new Clutter.Actor({reactive: false})};
            if (ped) this._pedInit(c, i - this._cfg.cars, (Math.random() < 0.5 ? 1 : -1) * ((this._city.meta.plane || 18.5) + Math.random() * 2 - 1));
            else {
                c.kind = kinds[pick(kinds.map(k => KIND[k][0]), (i + Math.random()) / this._cfg.cars)];
                c.hl = KIND[c.kind][1]; c.col = pick(KIND[c.kind][2], (i * 0.618 + 0.3) % 1); c.lane = this._city.meta.lane;
            }
            for (let t = 0; t < 40; t++) {   // boş yer: şeritte son aracın arkası
                c.from = Math.floor(Math.random() * nodes.length);
                c.to = adj[c.from][Math.floor(Math.random() * adj[c.from].length)];
                this._aim(c);
                const l = c.e.last;
                c.pos = !ped && l ? l.pos - l.hl - c.hl - 6 - Math.random() * 20 : 24 + Math.random() * (c.len - 48);
                if (c.pos > 23) break;
            }
            if (c.pos < 23) continue;
            if (!ped) { c.lead = c.e.last; c.e.last = c; }
            this._where(c);
            this._carsG.add_child(c.a);
            this._cars.push(c);
        }

        let pc = 0;
        for (const p of (this._cfg.parkPeople === false ? [] : (this._city.parks || []))) {
            const n = p.crowd || Math.min(7, Math.max(3, Math.round((p.w + p.h) / 47)));
            for (let j = 0; j < n; j++) {
                const ins = p.k === 'plaza' && !p.mall ? 16 + Math.random() * 10 : 8 + (j % 2) * 7 + Math.random() * 2 - 1, [lo, hi] = this._cfg.pedSpeed;
                const x0 = p.x + ins, y0 = p.y + ins, x1 = p.x + p.w - ins, y1 = p.y + p.h - ins;
                const c = {ring: {x0, y0, x1, y1, per: 2 * ((x1 - x0) + (y1 - y0))}, rev: j % 3 === 1, ped: true, d: 0, f: 0, x: x0, y: y0,
                    vm: lo + Math.random() * (hi - lo), a: new Clutter.Actor({reactive: false})};
                this._pedInit(c, pc++, 0);
                c.s = Math.random() * c.ring.per;
                this._ring(c);
                this._carsG.add_child(c.a);
                this._cars.push(c);
            }
        }

        this._fairInit();

        const sync = () => this._sync();
        const replace = () => { this._place(); this._sync(); };
        global.display.connectObject('in-fullscreen-changed', sync, this);
        Main.overview.connectObject('showing', sync, 'hidden', sync, this);
        this._up.connectObject('notify::on-battery', sync, this);
        this._bg.connectObject('changed::picture-uri', replace, 'changed::picture-uri-dark', replace, this);
        this._ifs.connectObject('changed::color-scheme', sync, this);
        Main.layoutManager.connectObject('monitors-changed', replace, this);

        this._place();
        this._phase();
        this._nid = GLib.timeout_add_seconds(GLib.PRIORITY_LOW, 60, () => { this._phase(); return GLib.SOURCE_CONTINUE; });
        this._fetchWeather();
        Main.screenShield?.connectObject('active-changed', () => { if (!Main.screenShield.active) this._lockDetach(); this._lockWatch(); this._sync(); }, this);
        this._lockWatch();   // kilitlenirken yeniden başlatıldıysa 'active-changed' kaçmıştır
        this._wid = this._cfg.weather === 'auto' ? GLib.timeout_add_seconds(GLib.PRIORITY_LOW, Math.max(5, this._cfg.weatherMin) * 60, () => { this._fetchWeather(); return GLib.SOURCE_CONTINUE; }) : 0;
        this._sync();
        console.log(`minicity: cars=${this._cfg.cars} people=${this._cfg.people} tick=${this._cfg.tickMs}ms`);
    }

    _pedInit(c, i, lane) {
        c.col = (i * 7 + 3) % NPED; c.lane = lane; c.wait = 0; c.ph = Math.random() * 6.28; c.g = 0;
    }

    // Kenar ve bir sonraki dönüş. Şerit çizgileri köşede kesişir: kesişme bu kenarda pos=end, sonrakinde pos=beg.
    _aim(c) {
        const {nodes, adj} = this._city, [fx, fy] = nodes[c.from], [tx, ty] = nodes[c.to], o = adj[c.to];
        c.fx = fx; c.fy = fy;
        c.len = Math.abs(tx - fx) + Math.abs(ty - fy);
        c.dx = Math.sign(tx - fx); c.dy = Math.sign(ty - fy);
        do c.nxt = o[Math.floor(Math.random() * o.length)]; while (c.nxt === c.from && o.length > 1);
        c.ex = Math.sign(nodes[c.nxt][0] - tx); c.ey = Math.sign(nodes[c.nxt][1] - ty);
        c.cut = (c.dx * c.ey - c.dy * c.ex) * c.lane;   // sağa dönüş +, sola -, düz 0
        c.end = c.len - c.cut;
        c.r1 = !c.cut ? 0 : c.ped ? 1.5 : c.cut > 0 ? 6 : 9;
        c.e = this._edg.get(c.from * 1000 + c.to); c.ne = this._edg.get(c.to * 1000 + c.nxt);
    }

    // Sprite'lar bir kez Clutter.Image içeriğine yüklenir; aktörler yalnızca içeriği paylaşır (St CSS boyama maliyeti yok).
    // Dosya n karelik yatay şerittir; kare dizisi döner.
    _img(name, n = 1) {
        if (!this._imgs) this._imgs = new Map();
        let im = this._imgs.get(name);
        if (im !== undefined) return im;
        try {
            const pb = GdkPixbuf.Pixbuf.new_from_file(`${this.path}/${name.startsWith('fair/') ? name : 'sprites/' + name}.png`);
            const ch = pb.get_n_channels(), w = pb.get_width() / n, h = pb.get_height(), rs = pb.get_rowstride(), src = pb.get_pixels();
            const ctx = global.stage.context.get_backend().get_cogl_context();
            im = [];
            im.w = w; im.h = h;
            for (let i = 0; i < n; i++) {
                const dst = new Uint8Array(w * h * 4);
                for (let y = 0; y < h; y++)
                    for (let x = 0; x < w; x++) {
                        const si = y * rs + (i * w + x) * ch, di = (y * w + x) * 4, a = ch === 4 ? src[si + 3] : 255;
                        if (!a) continue;
                        dst[di] = src[si] * a / 255 | 0; dst[di + 1] = src[si + 1] * a / 255 | 0; dst[di + 2] = src[si + 2] * a / 255 | 0; dst[di + 3] = a;
                    }
                im[i] = new St.ImageContent({preferred_width: w, preferred_height: h});
                im[i].set_data(ctx, dst, Cogl.PixelFormat.RGBA_8888_PRE, w, h, w * 4);
            }
        } catch (e) {
            console.warn(`minicity: sprite ${name}: ${e.message}`);
            im = null;
        }
        this._imgs.set(name, im);
        return im;
    }

    // Işığa ve havaya göre şerit seçer: lit güneşte, dim bina gölgesinde. Eksik dosyada noon kullanılır.
    _skin(c) {
        const t = this._stag;
        if (!t || !this._k) return;
        const b = c.ped ? `ped_${c.col}_` : `car_${c.kind}_${c.col}_`, n = c.ped ? 32 : 16;
        const w = c.ped && (t === 'ov' || t === 'night') ? {rain: 'r', snow: 's'}[this._wx] ?? '' : '';
        const get = x => this._hasC(`sprites/${b}${x}.png`) ? this._img(b + x, n) : null;
        c.lit = get(w + t) ?? get(t) ?? get('noon');
        c.dim = this._gol && get(`${t}s`) || c.lit;
        if (!c.lit) return;
        c.w = Math.round(c.lit.w * this._k); c.px = NaN;
        c.a.set_size(c.w, c.w);
        this._put(c);
    }

    // Araç: önündekine takip mesafesi, kavşakta kilit boşalana dek durma, dönüşte yavaşlama.
    _drive(c, sp) {
        let v = Math.min(c.vm, c.v + ACC * sp), max = 1e9, l = c.lead, gap = 0;
        if (l && l.e === c.e && l.pos > c.pos) gap = l.pos - c.pos;
        else if ((l = c.ne.last) && l !== c && l.e === c.ne) gap = c.end - c.pos + l.pos - c.cut;
        else l = null;
        if (l) {
            gap -= c.hl + l.hl + 2;
            v = Math.min(v, Math.sqrt(Math.max(0, l.v * l.v + BRK * (gap - 7 * c.v))));
            max = Math.max(0, gap);
        }
        if (c.hold && c.hold === this._nod[c.from]) {
            if (c.r0 && c.pos < c.beg + c.r0) v = Math.min(v, VTURN);
            if (c.pos > NODE + c.hl) { c.hold.n--; c.hold = null; }
        }
        const stop = c.len - NODE - 0.5 - c.hl - c.pos;
        if (!c.hold && stop < 36 && (l && l.e === c.e && !l.hold || !this._lock(c, c.from * 1000 + c.nxt))) {   // öndeki geçiş almadan arkadaki isteyemez
            v = Math.min(v, Math.sqrt(BRK * Math.max(0, stop)));
            max = Math.min(max, Math.max(0, stop));
        }
        v = Math.min(v, c.cut ? Math.sqrt(VTURN * VTURN + BRK * Math.max(0, c.end - c.r1 - c.pos)) : Math.sqrt(VCROSS * VCROSS + BRK * Math.max(0, stop)));
        c.v = Math.min(v, max / sp);
        c.pos += c.v * sp;
        if (c.pos >= c.end) { this._turn(c); c.lead = c.e.last === c ? null : c.e.last; c.e.last = c; }
    }

    // Kavşak: aynı girişten aynı çıkışa gidenler ya da yalnızca yayalar aynı anda geçer. Araç, çıkışta yer yoksa girmez.
    _lock(c, key) {
        const n = this._nod[c.to];
        if (n.n && n.key !== key) return false;
        const l = c.ped ? null : c.ne.last;
        if (l && l !== c && l.e === c.ne && l.pos < NODE + 2 * c.hl + l.hl + 3) return false;
        n.key = key; n.n++; c.hold = n;
        return true;
    }

    // Yaya: ara sıra durur; karşıya geçecekse kavşak boşalana dek kaldırımda bekler.
    _walk(c, sp) {
        if (c.wait > 0) { c.wait--; c.f = 1; return; }
        if (!c.hold && Math.random() < 0.003 * sp) { c.wait = 5 + Math.random() * 90 / sp | 0; return; }
        const st = c.vm * sp;
        if (c.ring) { c.s = (c.s + st) % c.ring.per; this._ring(c); } else {
            if (c.hold && c.hold === this._nod[c.from] && c.pos > 10) { c.hold.n--; c.hold = null; }
            if (c.cut <= 0 && !c.hold && c.pos + st > c.len - 10 && !this._lock(c, -2)) { c.f = 1; return; }
            c.pos += st;
            if (c.pos >= c.end) this._turn(c);
        }
        c.g += Math.min(1.3, st * 1.5);
        c.f = c.g & 3;
    }

    _turn(c) {
        c.pos += c.cut - c.end; c.beg = c.cut; c.r0 = c.r1; c.qx = c.dx; c.qy = c.dy;
        c.from = c.to; c.to = c.nxt;
        this._aim(c);
    }

    // Yol üstündeki yer ve yön: düz şerit; köşede iki şeridi bağlayan yay (ikinci derece Bezier).
    _where(c) {
        const p = c.pos, N = c.ped ? 4 : 8;
        let t = 2, k = p, r, ax, ay, bx, by;
        if (c.r1 && p > c.end - c.r1) { r = c.r1; t = (p - c.end + r) / (2 * r); k = c.end; ax = c.dx; ay = c.dy; bx = c.ex; by = c.ey; }
        else if (c.r0 && p < c.beg + c.r0) { r = c.r0; t = 0.5 + (p - c.beg) / (2 * r); k = c.beg; ax = c.qx; ay = c.qy; bx = c.dx; by = c.dy; }
        let o = c.lane;
        if (t < 2) {
            const u = r * (1 - t) * (1 - t), w = r * t * t;
            c.x = c.fx + c.dx * k - c.dy * o - ax * u + bx * w; c.y = c.fy + c.dy * k + c.dx * o - ay * u + by * w;
            c.d = Math.round(Math.atan2(ay * (1 - t) + by * t, ax * (1 - t) + bx * t) * N / Math.PI) & (2 * N - 1);
            return;
        }
        if (c.ped) o += Math.sin(p * 0.06 + c.ph) * Math.max(0, Math.min(1, (p - c.beg - 3) / 12, (c.end - p - 3) / 12));
        c.x = c.fx + c.dx * p - c.dy * o; c.y = c.fy + c.dy * p + c.dx * o;
        c.d = (c.dx ? 1 - c.dx : 2 - c.dy) * N / 2;
    }

    _put(c) {
        if (!c.lit) return;
        const m = this._city.meta, k = this._k, u = m.sx0 + (c.x - c.y) * m.c, v = m.sy0 + (c.x + c.y) * m.c / 2, g = this._gol;
        const im = (g && g.d[(v >> 3) * g.rs + (u >> 3) * g.n] < 128 ? c.dim : c.lit)[c.ped ? c.d * 4 + c.f : c.d];
        if (im !== c.im) { c.im = im; c.a.set_content(im); }
        const px = Math.round(u * k - c.w / 2), py = Math.round(v * k - c.w / 2);
        if (px === c.px && py === c.py) return;
        c.px = px; c.py = py;
        c.a.translation_x = px; c.a.translation_y = py;
    }

    // ---- lunapark: dönen dönme dolap (hazır kareler) ve hız treni (sprite vagonlar) ----
    _hasC(f) {
        if (!this._hc) this._hc = new Map();
        let v = this._hc.get(f);
        if (v === undefined) { v = this._has(f); this._hc.set(f, v); }
        return v;
    }

    _fairInit() {
        this._fair = null;
        let F;
        try { F = this._read('fair.json'); } catch (e) { return; }
        if (!F.wheel || !F.wheel.bbox) return;
        this._fair = {F};
        this._wheelA = new Clutter.Actor({reactive: false}); this._wheelB = new Clutter.Actor({reactive: false});
        this._layer.insert_child_above(this._wheelA, this._occB);   // kareler derinliğe göre zaten kesik: bina katmanının üstünde
        this._layer.insert_child_above(this._wheelB, this._wheelA);
        this._wf = -1; this._wt = '';
        this._fairPlace();
    }

    _fairPlace() {
        const f = this._fair;
        if (!f) return;
        const k = this._k || 1, [x0, y0, x1, y1] = f.F.wheel.bbox;
        for (const a of [this._wheelA, this._wheelB]) {
            a.set_size(Math.round((x1 - x0) * k), Math.round((y1 - y0) * k));
            a.translation_x = Math.round(x0 * k);
            a.translation_y = Math.round(y0 * k);
        }
    }

    // Ardışık iki kare: yenisi eskinin üstünde belirir, sonra eskisi söner (örtü hiç düşmez). Tick yokken (pil) tek durağan kare.
    _fairTick() {
        const f = this._fair;
        if (!f) return;
        const n = f.F.wheel.frames, p = GLib.get_monotonic_time() / 5e5, fr = Math.floor(p) % n, u = this._tid ? p % 1 : 0, tag = this._stag || 'noon';
        this._wheelA.opacity = Math.min(255, Math.round(510 * (1 - u)));
        this._wheelB.opacity = Math.min(255, Math.round(510 * u));
        if (fr === this._wf && tag === this._wt) return;
        this._wf = fr; this._wt = tag;
        [this._wheelA, this._wheelB].forEach((a, i) => {
            const k = (fr + i) % n, nm = `fair/wheel_${tag}_${k}`;
            a.set_content(this._img(this._hasC(`${nm}.png`) ? nm : `fair/wheel_noon_${k}`)?.[0] ?? null);
        });
    }

    _tick() {
        const sp = this._cfg.tickMs / 100;
        this._t = (this._t || 0) + 0.1 * sp * 2.2;
        this._sway(this._t); this._fxTick(this._t); this._clTick(sp); this._fairTick();
        for (const c of this._cars) {
            if (c.ped) this._walk(c, sp); else this._drive(c, sp);
            if (!c.ring) this._where(c);
            this._put(c);
        }
        return GLib.SOURCE_CONTINUE;
    }

    // Park yürüyüş yolu: dikdörtgen halka üzerinde saat yönünde ya da tersine yürüyen yaya.
    _ring(c) {
        const r = c.ring, wd = r.x1 - r.x0, ht = r.y1 - r.y0;
        const s = c.rev ? r.per - c.s : c.s;
        let x, y, d;
        if (s < wd) { x = r.x0 + s; y = r.y0; d = 0; }
        else if (s < wd + ht) { x = r.x1; y = r.y0 + (s - wd); d = 1; }
        else if (s < 2 * wd + ht) { x = r.x1 - (s - wd - ht); y = r.y1; d = 2; }
        else { x = r.x0; y = r.y1 - (s - 2 * wd - ht); d = 3; }
        if (c.rev) d = (d + 2) % 4;
        c.x = x; c.y = y; c.d = d * 2;
    }

    // Kilit ekranında GNOME'un arka plan bulanıklığını (ve kararmasını) azaltır; her 250 ms yeniden uygular çünkü kabuk geçişlerde sıfırlar.
    _lockWatch() {
        if (this._lw) { GLib.source_remove(this._lw); this._lw = 0; }
        if (!Main.screenShield?.active || this._cfg.lockBlur === false || this._cfg.lockScreen === false) return;
        let n = 0;
        this._lw = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 250, () => {
            try { this._lockBlur(n++ === 0); this._lockAttach(); } catch (e) { console.warn(`minicity: kilit bulanikligi: ${e.message}`); }
            if (Main.screenShield.active) return GLib.SOURCE_CONTINUE;
            this._lockDetach();
            this._lw = 0;
            return GLib.SOURCE_REMOVE;
        });
    }

    // Kilit ekranında hareketli katmanı göstermek için, bulanık arka planın hemen üstüne katmanın bir klonu konur.
    _lockAttach() {
        if (this._clone || !this._lockBg || !this._mon) return;
        const p = this._lockBg.get_parent();
        if (!p) return;
        const c = new Clutter.Clone({source: this._layer});
        c.set_position(this._mon.x, this._mon.y);
        p.insert_child_above(c, this._lockBg);
        c.connect('destroy', () => { if (this._clone === c) this._clone = null; });
        try { c.add_effect(new Clutter.BrightnessContrastEffect()); c.get_effects()[0].set_brightness(-0.22); } catch (e) { console.warn(`minicity: kilit karartma: ${e.message}`); }
        this._clone = c;
        console.log(`minicity lock: klon eklendi (ebeveyn ${p.constructor.name} ${p.x},${p.y} ${p.width}x${p.height})`);
    }

    _lockDetach() {
        const c = this._clone;
        this._clone = null; this._lockBg = null;
        if (c) c.destroy();
    }

    _lockBlur(log) {
        const f = this._cfg.lockBlur;
        const walk = (a, d) => {
            const fx = a.get_effects?.() ?? [];
            if (log && fx.length) console.log(`minicity lock: d=${d} ${a.constructor.name} efektler=${fx.map(e => e.constructor.name).join(',')}`);
            for (const e of fx) {
                if (!/Blur/i.test(e.constructor.name)) continue;
                this._lockBg = a;
                if (log) console.log(`minicity lock: ${e.constructor.name} radius=${e.radius} sigma=${e.sigma} brightness=${e.brightness}`);
                // yazdığımız değer duruyorsa dokunma: yoksa her turda yeniden f ile çarpılıp 0'a iner
                for (const p of ['radius', 'sigma'])
                    try { if (p in e && e[p] !== e[`_mc_${p}`]) e[`_mc_${p}`] = e[p] = Math.round(e[p] * f); } catch (x) { /* yok */ }
                try { if ('brightness' in e) e.brightness = Math.max(e.brightness, 0.85); } catch (x) { /* yok */ }
            }
            for (const c of a.get_children()) walk(c, d + 1);
        };
        walk(Main.layoutManager.screenShieldGroup, 0);
    }

    _has(f) { return GLib.file_test(`${this.path}/${f}`, GLib.FileTest.EXISTS); }

    // Hava durumuna ait render varsa onu, yoksa güneşli olanı kullanır.
    _pick(kind, ph) {
        const w = this._wx !== 'partly' ? this._wx : ph === 'night' ? 'cloudy' : 'clear';
        const f = w === 'clear' ? '' : `${kind}_${w}_${ph}.png`;
        return f && this._has(f) ? f : `${kind}_${ph}.png`;
    }

    _styles() {
        const m = this._mon;
        if (!m) return;
        const st = f => `background-image: url("file://${this.path}/${f}"); background-size: ${m.width}px ${m.height}px;`;
        const side = (ph, img, occ, tr) => {
            if (!ph) return;
            img.set_style(st(this._pick('city', ph))); occ.set_style(st(this._pick('occ', ph)));
            const wind = this._wx === 'wind' && this._has(`trees_${ph}_0.png`) && this._has(`city_wind_${ph}.png`);
            tr.forEach((a, k) => { a.visible = wind; if (wind) a.set_style(st(`trees_${ph}_${k}.png`)); });
            return wind;
        };
        this._windA = side(this._a, this._imgA, this._occA, this._trA);
        this._windB = side(this._b, this._imgB, this._occB, this._trB);
        this._trOn = !!(this._windA || this._windB);
        if (!this._trOn) this._sway(0);
        this._fxSet(); this._clSet();
    }

    // Ağaç sallanması: 3 kare (sol/orta/sağ) arasında opaklık geçişi.
    _sway(t) {
        if (!this._trOn) return;
        const s = Math.sin(t), l = Math.round(Math.max(0, -s) * 255), r = Math.round(Math.max(0, s) * 255);
        for (const g of [this._trA, this._trB]) { g[0].opacity = 255; g[1].opacity = l; g[2].opacity = r; }
        const op = this._imgB.opacity;
        for (const a of this._trB) a.opacity = Math.round(a.opacity * op / 255);
    }

    // Gündüz parçalı bulutluyken yere düşen bulut gölgeleri: döşenen yumuşak doku rüzgârla kayar. Gölge kendisi çizildiği için zemin güneşli render'dır.
    _clSet() {
        const m = this._mon, on = this._wx === 'partly' && m, n = (this._a !== 'night' ? 255 - this._imgB.opacity : 0) + (this._b !== 'night' ? this._imgB.opacity : 0);
        this._cl.visible = !!on && n > 0;
        if (!this._cl.visible) return;
        const s = CLOUD.scale * this._k;
        this._cl.set_scale(s, s);
        this._cl.set_size(m.width / s + CLOUD.w, m.height / s + CLOUD.h);
        this._cl.opacity = Math.round(n * CLOUD.dark);
        this._clTick(0);
    }

    _clTick(sp) {
        if (!this._cl.visible) return;
        const c = this._clp ??= {x: 0, y: 0}, s = CLOUD.scale * this._k;
        c.x = (c.x + CLOUD.vx * sp / CLOUD.scale) % CLOUD.w; c.y = (c.y + CLOUD.vy * sp / CLOUD.scale) % CLOUD.h;
        this._cl.translation_x = (c.x - CLOUD.w) * s; this._cl.translation_y = (c.y - CLOUD.h) * s;
    }

    // Yağmur / kar parçacıkları
    _fxSet() {
        const m = this._mon, k = this._wx === 'rain' || this._wx === 'snow' ? this._wx : '';
        const sig = `${k}@${m ? m.width : 0}`;
        if (sig === this._fxk) return;
        this._fxk = sig;
        for (const p of this._fxp) p.a.destroy();
        this._fxp = [];
        if (!k || !m) return;
        const n = k === 'rain' ? this._cfg.fxRain : this._cfg.fxSnow, sc = this._k || 1;
        for (let i = 0; i < n; i++) {
            // hazır tutam sprite'ı (birkaç çizgi/tane); 0 uzak: küçük, soluk, yavaş ... 2 yakın
            const rain = k === 'rain', d = [0, 1, 0, 1, 2][i % 5], im = this._img(`${rain ? 'yagmur' : 'kar'}_${d}`);
            if (!im) return;
            const a = new Clutter.Actor({reactive: false}), q = 0.85 + Math.random() * 0.3, vy = (rain ? 30 + 14 * d : 1.3 + 1.1 * d) * q * sc;
            a.set_size(Math.round(im.w * sc), Math.round(im.h * sc));
            a.set_content(im[0]);
            this._fx.add_child(a);
            this._fxp.push({a, h: im.h * sc, w: im.w * sc, x: Math.random() * (m.width + im.w * sc) - im.w * sc, y: Math.random() * m.height, vy, vx: rain ? -0.19 * vy : 0, sw: rain ? 0 : (0.4 + 0.4 * d) * sc, ph: Math.random() * 6.28});
        }
    }

    _fxTick(t) {
        const m = this._mon, sp = this._cfg.tickMs / 100;
        if (!m) return;
        for (const p of this._fxp) {
            p.y += p.vy * sp; p.x += (p.vx + Math.sin(t * 0.7 + p.ph) * p.sw) * sp;
            if (p.y > m.height) { p.y = -p.h; p.x = Math.random() * (m.width + p.w) - p.w; }
            if (p.x < -p.w) p.x += m.width + p.w;
            p.a.translation_x = p.x | 0; p.a.translation_y = p.y | 0;
        }
    }

    // ---- hava durumu (Open-Meteo, anahtar gerektirmez) ----
    _classify(c) {
        const code = c.weather_code, cloud = c.cloud_cover ?? 0, wind = c.wind_speed_10m ?? 0;
        if ([71, 73, 75, 77, 85, 86].includes(code)) return 'snow';
        if ([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99].includes(code)) return 'rain';
        if (code === 45 || code === 48 || cloud >= 90) return 'cloudy';   // kod 3 %75'ten başlıyor, arada güneş var
        if (cloud >= 50) return 'partly';
        return wind >= 8 ? 'wind' : 'clear';
    }

    _setWeather(w) {
        if (w === this._wx) return;
        this._wx = w;
        this._retag();
        this._styles();
    }

    // Sprite ışığı: saat dilimi, bulutlu/yağmurlu/karlıda kapalı hava ('ov'), geceleri 'night'.
    _retag() {
        const ph = this._sph || 'noon';
        const t = ph === 'night' ? 'night' : (['cloudy', 'rain', 'snow'].includes(this._wx) ? 'ov' : ph);
        if (`${t}${this._wx}` === this._ssig) return;
        this._ssig = `${t}${this._wx}`;
        this._stag = t;
        this._gol = t === 'night' || t === 'ov' ? null : this._golge(t);
        this._fairTick();
        this._queue();
    }

    // Dokular aynı anda değil, sırayla yüklenir; bitince kullanılmayanlar bırakılır.
    _queue() {
        this._qi = 0;
        this._sid ||= GLib.timeout_add(GLib.PRIORITY_LOW, 20, () => {
            if (this._qi < this._cars.length) this._skin(this._cars[this._qi++]);
            if (this._qi < this._cars.length) return GLib.SOURCE_CONTINUE;
            const used = new Set(this._cars.flatMap(c => [c.lit, c.dim]));
            for (const [k, v] of this._imgs) if (/^(car|ped)_/.test(k) && !used.has(v)) this._imgs.delete(k);
            this._sid = 0;
            return GLib.SOURCE_REMOVE;
        });
    }

    // Bina gölgesi maskesi (golge.py üretir, 8 px'e bir nokta). Yoksa herkes güneşte sayılır.
    _golge(ph) {
        if (!this._has(`golge_${ph}.png`)) return null;
        const pb = GdkPixbuf.Pixbuf.new_from_file(`${this.path}/golge_${ph}.png`);
        return {d: pb.get_pixels(), rs: pb.get_rowstride(), n: pb.get_n_channels()};
    }

    _fetchWeather() {
        if (this._cfg.weather !== 'auto') { this._setWeather(this._cfg.weather === 'off' ? 'clear' : this._cfg.weather); return; }
        const {lat, lon} = this._cfg;
        const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat}&longitude=${lon}&current=weather_code,cloud_cover,wind_speed_10m&wind_speed_unit=ms`;
        const msg = Soup.Message.new('GET', url);
        this._http.send_and_read_async(msg, GLib.PRIORITY_LOW, this._cancel, (sess, res) => {
            try {
                const bytes = sess.send_and_read_finish(res);
                if (msg.status_code !== 200) throw new Error(`HTTP ${msg.status_code}`);
                const cur = JSON.parse(new TextDecoder().decode(bytes.get_data())).current;
                const w = this._classify(cur);
                console.log(`minicity: hava kod=${cur.weather_code} bulut=${cur.cloud_cover}% ruzgar=${cur.wind_speed_10m}m/s -> ${w}`);
                this._setWeather(w);
            } catch (e) {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED)) console.warn(`minicity: hava durumu alinamadi: ${e.message}`);
            }
        });
    }

    _phase() {
        const d = new Date(), h = hrs(d), cfg = this._cfg;
        const t = sunTimes(d, cfg.lat, cfg.lon), sr = hrs(t.rise), no = hrs(t.noon), ss = hrs(t.set);
        const PH = [[sr - 0.75, 'night'], [sr + 0.3, 'sunrise'], [(sr + no) / 2, 'morning'], [no, 'noon'],
            [(no + ss) / 2, 'afternoon'], [ss - 0.4, 'sunset'], [ss + 0.75, 'night']];
        const day = d.toDateString();
        if (day !== this._day) {
            this._day = day;
            console.log(`minicity: ${day} dogus=${fmt(sr)} ogle=${fmt(no)} batis=${fmt(ss)}`);
        }
        let a = 'night', b = 'night', f = 0;
        if (h >= PH[0][0] && h < PH[6][0]) {
            for (let i = 0; i < PH.length - 1; i++)
                if (h >= PH[i][0] && h < PH[i + 1][0]) { a = PH[i][1]; b = PH[i + 1][1]; f = (h - PH[i][0]) / (PH[i + 1][0] - PH[i][0]); break; }
        }
        let night = h < sr - 0.4 || h > ss + 0.4;
        if (cfg.timeOfDay === false) { a = b = cfg.fixedPhase || 'noon'; f = 0; night = a === 'night'; }
        this._sph = f < 0.5 ? a : b;
        this._retag();
        if (a !== this._a || b !== this._b) { this._a = a; this._b = b; this._styles(); }
        const op = Math.round(f * 255), on = a !== b && f > 0.01;
        this._imgB.opacity = this._occB.opacity = op;
        this._imgB.visible = this._occB.visible = on;
        this._clSet();
        if (this._windB) for (const a of this._trB) a.visible = on;
        this._sway(this._t || 0);
        if (cfg.lockScreen) {
            const ph = f < 0.5 ? a : b;
            if (ph !== this._lockPh) {
                this._lockPh = ph;
                const uri = `file://${this.path}/city_${ph}.png`;
                try {
                    const old = this._ss.get_string('picture-uri');
                    if (!old.includes(DIR)) GLib.file_set_contents(LOCK, JSON.stringify([old, this._ss.get_string('picture-options')]));
                    if (old !== uri) this._ss.set_string('picture-uri', uri);
                    if (this._ss.get_string('picture-options') !== 'zoom') this._ss.set_string('picture-options', 'zoom');
                } catch (e) { console.warn(`minicity: kilit ekrani: ${e.message}`); }
            }
        }
    }

    _place() {
        const m = Main.layoutManager.primaryMonitor;
        if (!m) return;
        this._mon = m;
        const l = this._layer;
        l.set_position(m.x, m.y);
        l.set_size(m.width, m.height);
        for (const a of [this._imgA, this._imgB, this._occA, this._occB, ...this._trA, ...this._trB]) a.set_size(m.width, m.height);
        this._fx.set_size(m.width, m.height);
        this._fxk = '';
        this._k = m.width / this._city.meta.w;
        this._styles();
        this._fit = Math.abs(m.height / this._city.meta.h - this._k) < 0.01;
        if (!this._fit) console.log(`minicity: monitor ${m.width}x${m.height} does not match city ${this._city.meta.w}x${this._city.meta.h}; layer hidden`);
        this._queue();
        this._fairPlace();
        Main.layoutManager._backgroundGroup.set_child_above_sibling(l, null);
    }

    _sync() {
        const cfg = this._cfg;
        const full = global.display.get_monitor_in_fullscreen(Main.layoutManager.primaryIndex);
        const ov = Main.overview.visible;
        const bat = cfg.pauseOnBattery && this._up.on_battery;
        const dark = this._ifs.get_string('color-scheme') === 'prefer-dark';
        const uri = this._bg.get_string(dark ? 'picture-uri-dark' : 'picture-uri');
        this._layer.visible = uri.endsWith(PNG) && this._fit;
        const run = this._layer.visible && !full && !ov && !bat;
        if (run && !this._tid)
            this._tid = GLib.timeout_add(GLib.PRIORITY_LOW, cfg.tickMs, () => this._tick());
        else if (!run && this._tid) {
            GLib.source_remove(this._tid);
            this._tid = 0;
            this._fairTick();   // yarım geçişte donmasın
        }
    }

    // Kilit ekranı görselini geri koyar. Kilitliyken dokunmaz: GNOME kilitlenirken eklentileri kapatıp açabiliyor.
    _lockRestore() {
        try {
            if (!this._cfg.lockScreen || Main.sessionMode?.isLocked || !this._ss.get_string('picture-uri').includes(DIR)) return;
            const old = GLib.file_test(LOCK, GLib.FileTest.EXISTS) ? JSON.parse(new TextDecoder().decode(GLib.file_get_contents(LOCK)[1])) : null;
            ['picture-uri', 'picture-options'].forEach((k, i) => old ? this._ss.set_string(k, old[i]) : this._ss.reset(k));
        } catch (e) { console.warn(`minicity: kilit ekrani: ${e.message}`); }
    }

    disable() {
        if (this._tid) GLib.source_remove(this._tid);
        if (this._nid) GLib.source_remove(this._nid);
        if (this._wid) GLib.source_remove(this._wid);
        if (this._lw) GLib.source_remove(this._lw);
        if (this._sid) GLib.source_remove(this._sid);
        this._lockDetach();
        this._lockRestore();
        Main.screenShield?.disconnectObject(this);
        this._cancel?.cancel();
        global.display.disconnectObject(this);
        Main.overview.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);
        this._up?.disconnectObject(this);
        this._bg?.disconnectObject(this);
        this._ifs?.disconnectObject(this);
        this._layer?.destroy();
        this._layer = this._carsG = this._imgA = this._imgB = this._occA = this._occB = this._fx = this._cl = this._clp = this._http = this._cancel = null;
        this._trA = this._trB = this._fxp = null;
        this._cars = this._city = this._cfg = this._imgs = this._fair = this._wheelA = this._wheelB = null;
        this._bg = this._ifs = this._up = this._ss = null;
        this._ssig = this._stag = this._gol = this._nod = this._edg = this._hc = null;
        this._tid = this._nid = this._wid = this._lw = this._sid = 0;
    }
}

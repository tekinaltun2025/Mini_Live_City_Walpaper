import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import St from 'gi://St';
import Clutter from 'gi://Clutter';
import UPowerGlib from 'gi://UPowerGlib';
import Soup from 'gi://Soup?version=3.0';
import Cogl from 'gi://Cogl';
import GdkPixbuf from 'gi://GdkPixbuf';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const DEF = {lockBlur: 0.25, timeOfDay: true, fixedPhase: 'noon', parkPeople: true, weather: 'auto', weatherMin: 20, fxRain: 110, fxSnow: 150, lat: 41.008, lon: 28.978, lockScreen: true, tickMs: 100, cars: 36, people: 40, pedSpeed: [0.3, 0.7], speed: [1.5, 3], carLen: 8, carWid: 4, pauseOnBattery: true};
const COLORS = ['#e53935', '#fdd835', '#1e88e5', '#fafafa', '#43a047', '#fb8c00'];
const KIND = {1: 'sedan', 1.2: 'suv', 1.7: 'bus'};
const PNG = '/minicity@tekinaltun/city.png';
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
        for (const a of [this._imgA, this._imgB, this._carsG, ...this._trA, ...this._trB, this._occA, this._occB, this._fx]) this._layer.add_child(a);
        this._wx = 'clear';
        this._http = new Soup.Session({timeout: 15, user_agent: 'minicity-wallpaper/1.0'});
        this._cancel = new Gio.Cancellable();
        Main.layoutManager._backgroundGroup.add_child(this._layer);

        this._cars = [];
        const {adj, nodes} = this._city;
        const LF = [1, 1, 1.2, 1.7], PCOL = ['#222222', '#c0392b', '#2980b9', '#f1c40f', '#ecf0f1', '#8e44ad', '#27ae60'];
        const total = this._cfg.cars + this._cfg.people;
        for (let i = 0; i < total; i++) {
            const ped = i >= this._cfg.cars;
            const from = Math.floor(Math.random() * nodes.length);
            const to = adj[from][Math.floor(Math.random() * adj[from].length)];
            const [lo, hi] = ped ? this._cfg.pedSpeed : this._cfg.speed;
            const lane = ped ? (Math.random() < 0.5 ? 1 : -1) * (this._city.meta.plane || 18.5) : this._city.meta.lane;
            const lf = LF[i % LF.length];
            const car = {from, to, pos: 0, len: 1, dx: 0, dy: 0, w: 0, h: 0, ped, lane, lf, speed: lo + Math.random() * (hi - lo),
                kind: ped ? 'ped' : KIND[lf], col: ped ? (i - this._cfg.cars) % 7 : i % 6, d: 0, f: 0, sig: '',
                a: new Clutter.Actor({reactive: false})};
            if (ped) car.b = new Clutter.Actor({reactive: false});
            this._aim(car);
            car.pos = Math.random() * car.len;
            this._carsG.add_child(car.a);
            if (car.b) { this._carsG.add_child(car.b); car.b.visible = false; }
            this._cars.push(car);
        }

        let pc = 0;
        for (const p of (this._cfg.parkPeople === false ? [] : (this._city.parks || []))) {
            const n = Math.min(5, Math.max(2, Math.round((p.w + p.h) / 70)));
            for (let j = 0; j < n; j++) {
                const ins = 8 + (j % 2) * 7, [lo, hi] = this._cfg.pedSpeed;
                const x0 = p.x + ins, y0 = p.y + ins, x1 = p.x + p.w - ins, y1 = p.y + p.h - ins;
                const c = {ring: {x0, y0, x1, y1, per: 2 * ((x1 - x0) + (y1 - y0))}, rev: j % 3 === 1, ped: true, kind: 'ped', col: pc++ % 7,
                    d: 0, f: 0, sig: '', w: 0, h: 0, x: x0, y: y0, pos: 0, len: 1, speed: lo + Math.random() * (hi - lo), a: new Clutter.Actor({reactive: false})};
                c.s = Math.random() * c.ring.per;
                c.b = new Clutter.Actor({reactive: false});
                this._ring(c); this._size(c);
                this._carsG.add_child(c.a); this._carsG.add_child(c.b); c.b.visible = false;
                this._cars.push(c);
            }
        }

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
        this._wid = this._cfg.weather === 'auto' ? GLib.timeout_add_seconds(GLib.PRIORITY_LOW, Math.max(5, this._cfg.weatherMin) * 60, () => { this._fetchWeather(); return GLib.SOURCE_CONTINUE; }) : 0;
        this._sync();
        console.log(`minicity: cars=${this._cfg.cars} people=${this._cfg.people} tick=${this._cfg.tickMs}ms`);
    }

    _aim(c) {
        const [fx, fy] = this._city.nodes[c.from], [tx, ty] = this._city.nodes[c.to];
        c.len = Math.abs(tx - fx) + Math.abs(ty - fy);
        c.dx = Math.sign(tx - fx);
        c.dy = Math.sign(ty - fy);
        c.d = c.dx === 1 ? 0 : c.dy === 1 ? 1 : c.dx === -1 ? 2 : 3;
        this._size(c);
    }

    _size(c) {
        const k = this._k || 1;
        c.w = c.h = Math.max(8, Math.round((c.ped ? 24 : 32) * k));
        c.a.set_size(c.w, c.h);
        if (c.b) c.b.set_size(c.w, c.h);
        this._skin(c);
    }

    // Sprite'lar bir kez Clutter.Image içeriğine yüklenir; aktörler yalnızca içeriği paylaşır (St CSS boyama maliyeti yok).
    _img(name) {
        if (!this._imgs) this._imgs = new Map();
        let im = this._imgs.get(name);
        if (im !== undefined) return im;
        try {
            const pb = GdkPixbuf.Pixbuf.new_from_file(`${this.path}/sprites/${name}.png`);
            const n = pb.get_n_channels(), w = pb.get_width(), h = pb.get_height(), rs = pb.get_rowstride(), src = pb.get_pixels();
            const dst = new Uint8Array(w * h * 4);
            for (let y = 0; y < h; y++)
                for (let x = 0; x < w; x++) {
                    const si = y * rs + x * n, di = (y * w + x) * 4, a = n === 4 ? src[si + 3] : 255;
                    dst[di] = src[si] * a / 255 | 0; dst[di + 1] = src[si + 1] * a / 255 | 0; dst[di + 2] = src[si + 2] * a / 255 | 0; dst[di + 3] = a;
                }
            im = new St.ImageContent({preferred_width: w, preferred_height: h});
            const ctx = global.stage.context.get_backend().get_cogl_context();
            im.set_data(ctx, dst, Cogl.PixelFormat.RGBA_8888_PRE, w, h, w * 4);
        } catch (e) {
            console.warn(`minicity: sprite ${name}: ${e.message}`);
            im = null;
        }
        this._imgs.set(name, im);
        return im;
    }

    _skin(c) {
        const t = this._night ? 'night' : 'day';
        const base = c.ped ? `ped_${c.col}_${c.d}` : `car_${c.kind}_${c.col}_${c.d}`;
        const sig = `${base}_${t}@${c.w}`;
        if (sig === c.sig) return;
        c.sig = sig;
        if (c.ped) { c.a.set_content(this._img(`${base}_0_${t}`)); c.b.set_content(this._img(`${base}_1_${t}`)); }
        else c.a.set_content(this._img(`${base}_${t}`));
    }

    _frame(c, f) {
        c.f = f;
        c.a.visible = !f; c.b.visible = !!f;
    }

    _turn(c) {
        const opts = this._city.adj[c.to].filter(n => n !== c.from);
        const next = opts.length ? opts[Math.floor(Math.random() * opts.length)] : c.from;
        c.pos -= c.len;
        c.from = c.to;
        c.to = next;
        this._aim(c);
    }

    _put(c) {
        const m = this._city.meta, k = this._k;
        let x, y;
        if (c.ring) { x = c.x; y = c.y; } else {
            const [fx, fy] = this._city.nodes[c.from];
            x = fx + c.dx * c.pos - c.dy * c.lane; y = fy + c.dy * c.pos + c.dx * c.lane;
        }
        const px = ((m.sx0 + (x - y) * m.c) * k - c.w / 2) | 0, py = ((m.sy0 + (x + y) * m.c / 2) * k - c.h / 2) | 0;
        if (px === c.px && py === c.py) return;
        c.px = px; c.py = py;
        c.a.translation_x = px; c.a.translation_y = py;
        if (c.b) { c.b.translation_x = px; c.b.translation_y = py; }
    }

    _tick() {
        const sp = this._cfg.tickMs / 100;
        this._t = (this._t || 0) + 0.1 * sp * 2.2;
        this._sway(this._t); this._fxTick(this._t);
        for (const c of this._cars) {
            if (c.ring) {
                c.s = (c.s + c.speed * sp) % c.ring.per;
                this._ring(c);
                const f = (c.s / 3 | 0) & 1;
                if (f !== c.f) this._frame(c, f);
                this._put(c);
                continue;
            }
            c.pos += c.speed * sp;
            while (c.pos >= c.len) this._turn(c);
            if (c.ped) {
                const f = (c.pos / 3 | 0) & 1;
                if (f !== c.f) this._frame(c, f);
            }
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
        c.x = x; c.y = y;
        if (d !== c.d) { c.d = d; this._skin(c); }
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
                try { if ('radius' in e) e.radius = Math.round(e.radius * f); } catch (x) { /* yok */ }
                try { if ('sigma' in e) e.sigma = Math.round(e.sigma * f); } catch (x) { /* yok */ }
                try { if ('brightness' in e) e.brightness = Math.max(e.brightness, 0.85); } catch (x) { /* yok */ }
            }
            for (const c of a.get_children()) walk(c, d + 1);
        };
        walk(Main.layoutManager.screenShieldGroup, 0);
    }

    _has(f) { return GLib.file_test(`${this.path}/${f}`, GLib.FileTest.EXISTS); }

    // Hava durumuna ait render varsa onu, yoksa güneşli olanı kullanır.
    _pick(kind, ph) {
        const w = this._wx;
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
        this._fxSet();
    }

    // Ağaç sallanması: 3 kare (sol/orta/sağ) arasında opaklık geçişi.
    _sway(t) {
        if (!this._trOn) return;
        const s = Math.sin(t), l = Math.round(Math.max(0, -s) * 255), r = Math.round(Math.max(0, s) * 255);
        for (const g of [this._trA, this._trB]) { g[0].opacity = 255; g[1].opacity = l; g[2].opacity = r; }
        const op = this._imgB.opacity;
        for (const a of this._trB) a.opacity = Math.round(a.opacity * op / 255);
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
            const rain = k === 'rain';
            const a = new St.Widget({reactive: false, style: rain
                ? 'background-color: rgba(205,220,240,0.5);'
                : 'background-color: rgba(255,255,255,0.9); border-radius: 3px;'});
            a.set_size(rain ? Math.max(1, Math.round(sc)) : Math.max(2, Math.round(3 * sc * (0.6 + Math.random() * 0.8))), rain ? Math.round(16 * sc) : Math.max(2, Math.round(3 * sc)));
            if (rain) { a.set_pivot_point(0.5, 0); a.rotation_angle_z = 12; }
            const p = {a, x: Math.random() * m.width, y: Math.random() * m.height, vy: (rain ? 26 : 3 + Math.random() * 3) * sc, vx: rain ? -5 * sc : 0, ph: Math.random() * 6.28};
            this._fx.add_child(a);
            this._fxp.push(p);
        }
    }

    _fxTick(t) {
        const m = this._mon;
        if (!m || !this._fxp.length) return;
        const snow = this._wx === 'snow';
        for (const p of this._fxp) {
            p.y += p.vy; p.x += p.vx + (snow ? Math.sin(t * 0.7 + p.ph) * 1.2 : 0);
            if (p.y > m.height) { p.y = -20; p.x = Math.random() * m.width; }
            if (p.x < -10) p.x += m.width + 20;
            p.a.set_position(p.x | 0, p.y | 0);
        }
    }

    // ---- hava durumu (Open-Meteo, anahtar gerektirmez) ----
    _classify(c) {
        const code = c.weather_code, cloud = c.cloud_cover ?? 0, wind = c.wind_speed_10m ?? 0;
        if ([71, 73, 75, 77, 85, 86].includes(code)) return 'snow';
        if ([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99].includes(code)) return 'rain';
        if (code === 45 || code === 48 || code === 3 || cloud >= 70 || (code === 2 && cloud >= 50)) return 'cloudy';
        return wind >= 8 ? 'wind' : 'clear';
    }

    _setWeather(w) {
        if (w === this._wx) return;
        this._wx = w;
        this._styles();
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
        if (night !== this._night) { this._night = night; for (const c of this._cars) this._skin(c); }
        if (a !== this._a || b !== this._b) { this._a = a; this._b = b; this._styles(); }
        const op = Math.round(f * 255), on = a !== b && f > 0.01;
        this._imgB.opacity = this._occB.opacity = op;
        this._imgB.visible = this._occB.visible = on;
        if (this._windB) for (const a of this._trB) a.visible = on;
        this._sway(this._t || 0);
        if (cfg.lockScreen) {
            const ph = f < 0.5 ? a : b;
            if (ph !== this._lockPh) {
                this._lockPh = ph;
                const uri = `file://${this.path}/city_${ph}.png`;
                try {
                    if (this._ss.get_string('picture-uri') !== uri) this._ss.set_string('picture-uri', uri);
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
        this._styles();
        this._k = m.width / this._city.meta.w;
        this._fit = Math.abs(m.height / this._city.meta.h - this._k) < 0.01;
        if (!this._fit) console.log(`minicity: monitor ${m.width}x${m.height} does not match city ${this._city.meta.w}x${this._city.meta.h}; layer hidden`);
        for (const c of this._cars) { this._size(c); this._put(c); }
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
        }
    }

    disable() {
        if (this._tid) GLib.source_remove(this._tid);
        if (this._nid) GLib.source_remove(this._nid);
        if (this._wid) GLib.source_remove(this._wid);
        if (this._lw) GLib.source_remove(this._lw);
        this._lockDetach();
        Main.screenShield?.disconnectObject(this);
        this._cancel?.cancel();
        global.display.disconnectObject(this);
        Main.overview.disconnectObject(this);
        Main.layoutManager.disconnectObject(this);
        this._up?.disconnectObject(this);
        this._bg?.disconnectObject(this);
        this._ifs?.disconnectObject(this);
        this._layer?.destroy();
        this._layer = this._carsG = this._imgA = this._imgB = this._occA = this._occB = this._fx = this._http = this._cancel = null;
        this._trA = this._trB = this._fxp = null;
        this._cars = this._city = this._cfg = this._imgs = null;
        this._bg = this._ifs = this._up = this._ss = null;
        this._tid = this._nid = this._wid = this._lw = 0;
    }
}

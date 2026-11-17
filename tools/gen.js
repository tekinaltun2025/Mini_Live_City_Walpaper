import Cairo from 'cairo';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import System from 'system';

// İzometrik (2:1) mini şehir. Mantık uzayı: eksen hizalı ızgara (T px karo). Ekran: sx=(x-y)*C, sy=(x+y)*C/2-z.
const T = 16, C = 2, LW = 3008, N = LW / T, RW = 9, SW = 5, ZS = Math.SQRT2 * C * Math.sqrt(3) / 2;
const [W, H, SEED] = [5120, 1440, 7].map((d, i) => +System.programArgs[i] || d);
const DIR = GLib.getenv('MC_DIR') || Gio.File.new_for_uri(import.meta.url).get_parent().get_parent().get_path();
// Studio parametreleri (MC_PARAMS=params.json). Varsayılanlar eski görünümle birebir aynıdır.
let PRM = {};
{
    const pf = GLib.getenv('MC_PARAMS');
    if (pf) try { PRM = JSON.parse(new TextDecoder().decode(GLib.file_get_contents(pf)[1])); } catch (e) { print(`params: ${e.message}`); }
}
const pn = (k, d) => (PRM[k] === undefined || PRM[k] === null || !Number.isFinite(+PRM[k])) ? d : +PRM[k];
const GREEN = pn('green', 50) / 100, HOUSES = pn('houses', 50) / 100, BLDS = pn('buildings', 50) / 100, HGT = pn('height', 50) / 100;
const parkP = 0.02 + GREEN * 0.2, treeMul = 0.25 + GREEN * 1.5, villaD = 1.05 - HOUSES * 0.5, dScale = 0.5 + BLDS, hMul = 0.5 + HGT;
const LM = {mosque: true, stadium: true, lake: true, fair: true, mall: true, market: true, school: true, ...(PRM.landmarks || {})};
const SX0 = W / 2, SY0 = H / 2 - LW * C / 2;
const P = (x, y, z = 0) => [SX0 + (x - y) * C, SY0 + (x + y) * C / 2 - z];
const vis = (x, y, m) => { const [sx, sy] = P(x, y); return sx > -m && sx < W + m && sy > -m && sy < H + m; };

function mulberry32(a) {
    return () => {
        a |= 0; a = a + 0x6D2B79F5 | 0;
        let t = Math.imul(a ^ a >>> 15, 1 | a);
        t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
        return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
}
const rnd = mulberry32(SEED);
const ri = (a, b) => a + Math.floor(rnd() * (b - a + 1));
const pick = a => a[Math.floor(rnd() * a.length)];
const hex = s => { const n = parseInt(s.slice(1), 16); return [n >> 16 & 255, n >> 8 & 255, n & 255]; };
const shade = (c, f) => c.map(v => Math.max(0, Math.min(255, Math.round(v * f))));

// ---- yol ızgarası ----
function axis(n, lo, hi) {
    const a = [2];
    for (;;) {
        const nx = a[a.length - 1] + ri(lo, hi);
        if (nx > n - 4 - lo) break;
        a.push(nx);
    }
    a.push(n - 4);
    return a;
}
const xs = axis(N, 8, 13), ys = axis(N, 7, 11);
const NX = xs.length, NY = ys.length;
const nodes = [];
for (let j = 0; j < NY; j++) for (let i = 0; i < NX; i++) nodes.push([(xs[i] + 1) * T, (ys[j] + 1) * T]);
const id = (i, j) => j * NX + i;

let edges = [];
for (let j = 0; j < NY; j++)
    for (let i = 0; i < NX; i++) {
        if (i < NX - 1) edges.push({a: id(i, j), b: id(i + 1, j), inner: j > 0 && j < NY - 1});
        if (j < NY - 1) edges.push({a: id(i, j), b: id(i, j + 1), inner: i > 0 && i < NX - 1});
    }
const adjOf = es => {
    const adj = nodes.map(() => new Set());
    for (const e of es) { adj[e.a].add(e.b); adj[e.b].add(e.a); }
    return adj;
};
const conn = adj => {
    const seen = new Set([0]), q = [0];
    while (q.length) for (const n of adj[q.pop()]) if (!seen.has(n)) { seen.add(n); q.push(n); }
    return seen.size === adj.length;
};
{
    const cand = edges.filter(e => e.inner);
    for (let i = cand.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [cand[i], cand[j]] = [cand[j], cand[i]]; }
    let target = Math.floor(cand.length * 0.15);
    for (const e of cand) {
        if (target <= 0) break;
        const adj = adjOf(edges);
        if (adj[e.a].size < 3 || adj[e.b].size < 3) continue;
        const rest = edges.filter(x => x !== e);
        if (!conn(adjOf(rest))) continue;
        edges = rest; target--;
    }
}
const adj = adjOf(edges);

// ---- araba grafı: yalnız ekranda görünen kısım, çıkmaz yok, tek bileşen ----
let cn, cadj;
{
    const keep = new Set();
    nodes.forEach((n, i) => { const [sx, sy] = P(n[0], n[1]); if (sx > 40 && sx < W - 40 && sy > 40 && sy < H - 40) keep.add(i); });
    for (let ch = true; ch;) {
        ch = false;
        for (const n of [...keep]) {
            let d = 0;
            for (const m of adj[n]) if (keep.has(m)) d++;
            if (d < 2) { keep.delete(n); ch = true; }
        }
    }
    let best = [];
    const left = new Set(keep);
    while (left.size) {
        const s = left.values().next().value, comp = [s], seen = new Set([s]);
        for (let q = 0; q < comp.length; q++) for (const m of adj[comp[q]]) if (keep.has(m) && !seen.has(m)) { seen.add(m); comp.push(m); }
        comp.forEach(c => left.delete(c));
        if (comp.length > best.length) best = comp;
    }
    const map = new Map(best.map((o, i) => [o, i]));
    cn = best.map(o => nodes[o]);
    cadj = best.map(o => [...adj[o]].filter(m => map.has(m)).map(m => map.get(m)));
}

// ---- lambalar ve sokak ağaçları ----
let lamps = [];
const strees = [];
edges.forEach((e, k) => {
    const [ax, ay] = nodes[e.a], [bx, by] = nodes[e.b];
    const len = Math.abs(bx - ax) + Math.abs(by - ay), dx = Math.sign(bx - ax), dy = Math.sign(by - ay);
    let n = 0;
    for (let d = T * 2.5; d <= len - T * 1.5; d += T * 5, n++) {
        const off = (RW + SW - 1) * ((n + k) % 2 ? 1 : -1), x = ax + dx * d - dy * off, y = ay + dy * d + dx * off;
        const [sx, sy] = P(x, y, 7 * ZS);
        if (sx > 0 && sx < W && sy > 0 && sy < H) lamps.push({x, y, s: [Math.round(sx), Math.round(sy)]});
    }
    for (let d = T * 2; d <= len - T * 1.5; d += T * 2.5 / treeMul)
        for (const s of [1, -1]) {
            const x = ax + dx * d - dy * (RW + SW * 0.6) * s, y = ay + dy * d + dx * (T + 4) * s;
            if (vis(x, y, 80)) strees.push({x, y, r: 3.5 + rnd() * 1.5});
        }
});
if (lamps.length > 150) { const st = lamps.length / 150; lamps = Array.from({length: 150}, (_, i) => lamps[Math.floor(i * st)]); }

// ---- bloklar ve binalar ----
const COOLW = ['#7f93ad', '#8aa0b8', '#6f87a3', '#9aa8bb', '#a7b1be'].map(hex);
const WARMW = ['#eadfc8', '#f0e6d2', '#e3cfb0', '#efd9c0', '#dccbb4'].map(hex);
const WARMR = ['#b5523b', '#a8453a', '#8a5a44', '#c06a45', '#7d4b3a', '#6b6f78', '#5a606b'].map(hex);
const CEN = [[0.22, 0.55], [0.5, 0.55], [0.8, 0.55]];
const blocks = [], objs = [], lots = [];
let bestD = 1e9, plaza = 0;
for (let j = 0; j < NY - 1; j++)
    for (let i = 0; i < NX - 1; i++) {
        const e = RW + SW, x = (xs[i] + 1) * T + e, y = (ys[j] + 1) * T + e, w = (xs[i + 1] - xs[i]) * T - 2 * e, h = (ys[j + 1] - ys[j]) * T - 2 * e;
        const [sx, sy] = P(x + w / 2, y + h / 2);
        const d = Math.min(1, Math.min(...CEN.map(([cx, cy]) => Math.hypot((sx - W * cx) / (W * 0.2), (sy - H * cy) / (H * 0.6)))) / dScale);
        const r = rnd();
        const b = {x, y, w, h, kind: r < parkP ? 'park' : r < parkP + 0.05 ? 'lot' : 'bld', pond: rnd() < 0.4};
        const pd = Math.hypot(sx - W / 2, sy - H * 0.55);
        if (pd < bestD) { bestD = pd; plaza = blocks.length; }
        b.d = d; b.on = vis(x + w / 2, y + h / 2, 500);
        if (d > villaD && b.kind === 'bld') b.kind = 'villa';
        blocks.push(b);
    }
blocks[plaza].kind = 'plaza';
{
    const SP = ['lake', 'fair', 'mall', 'market', 'school', 'mosque', 'stadium'];
    const anchors = {stadium: [0.17, 0.8], mosque0: [0.3, 0.3], mosque1: [0.58, 0.72], mosque2: [0.93, 0.25], lake: [0.1, 0.42], fair: [0.88, 0.5], mall: [0.38, 0.75], market: [0.66, 0.3], school: [0.78, 0.8]};
    for (const k of Object.keys(anchors)) if (LM[k.replace(/\d+$/, '')] === false) delete anchors[k];
    const need = {fair: [110, 100], lake: [100, 90], stadium: [120, 100]};
    for (const [kind0, [ax, ay]] of Object.entries(anchors)) {
        const kind = kind0.replace(/\d+$/, '');
        let best = -1, bd = 1e9;
        const [nw, nh] = need[kind] || [90, 80];
        blocks.forEach((b, i) => {
            if (b.kind === 'plaza' || SP.includes(b.kind) || b.w < nw || b.h < nh) return;
            if (kind === 'lake' && b.d < 0.65) return;
            const [sx, sy] = P(b.x + b.w / 2, b.y + b.h / 2);
            if (sx < 250 || sx > W - 250 || sy < 200 || sy > H - 200) return;
            const dd = Math.hypot(sx - W * ax, sy - H * ay);
            if (dd < bd) { bd = dd; best = i; }
        });
        if (best >= 0) { blocks[best].kind = kind; if (kind === 'mosque') blocks[best].v = +kind0.slice(6); print(`${kind0} -> block ${best} ${Math.round(blocks[best].w)}x${Math.round(blocks[best].h)} screen ${P(blocks[best].x + blocks[best].w / 2, blocks[best].y + blocks[best].h / 2).map(Math.round)}`); }
        else print(`${kind0} -> NO BLOCK`);
    }
}
for (const b of blocks) {
    const {x, y, w, h, d} = b;
    if (b.kind === 'park' || b.kind === 'plaza') {
        const n = b.kind === 'park' ? Math.floor(w * h / 260 * treeMul) : 4;
        for (let k = 0; k < n; k++) {
            const r = 4 + rnd() * 3;
            objs.push(b.kind === 'park'
                ? {k: 't', x: x + r + rnd() * (w - 2 * r), y: y + r + rnd() * (h - 2 * r), r}
                : {k: 't', x: x + 10 + (k % 2) * (w - 20), y: y + 10 + (k >> 1) * (h - 20), r: 5});
        }
    } else if (b.kind === 'villa') {
        const nx = Math.max(1, Math.floor(w / 46)), ny = Math.max(1, Math.floor(h / 44));
        const lw = (w - 8) / nx, lh = (h - 8) / ny;
        for (let cy = 0; cy < ny; cy++)
            for (let cx = 0; cx < nx; cx++) {
                const lx = x + 4 + cx * lw + 1, ly = y + 4 + cy * lh + 1, w2 = lw - 2, h2 = lh - 2;
                const hw = w2 * (0.42 + rnd() * 0.15), hh = h2 * (0.35 + rnd() * 0.12);
                const hx = lx + 4 + rnd() * (w2 - hw - 8) * 0.5, hy = ly + 4 + rnd() * (h2 - hh - 8) * 0.5;
                let pool = null;
                if (rnd() < 0.4) {
                    const pw = 16, ph = 9, px = lx + w2 - pw - 4, py = ly + h2 - ph - 4;
                    if (px > hx + hw + 2 || py > hy + hh + 2) pool = [px, py, px + pw, py + ph];
                }
                lots.push({x: lx, y: ly, w: w2, h: h2, pool, on: b.on});
                const z1 = 5 + rnd() * 3;
                objs.push({k: 'h', x0: hx, y0: hy, x1: hx + hw, y1: hy + hh, z1, hg: z1 + 4, wall: pick(WARMW), roof: pick(WARMR), seed: ri(0, 50), rx: hw >= hh});
                for (let t = Math.round(ri(1, 3) * treeMul); t > 0; t--) objs.push({k: 't', x: lx + 4 + rnd() * (w2 - 8), y: ly + h2 - 4 - rnd() * 8, r: 4 + rnd() * 2});
            }
    } else if (b.kind === 'bld') {
        const m = 5, nx = d < 0.45 ? Math.max(1, Math.round(w / 55)) : ri(1, 3), ny = d < 0.45 ? Math.max(1, Math.round(h / 55)) : ri(1, 2);
        const cw = (w - 2 * m) / nx, ch = (h - 2 * m) / ny;
        for (let cy = 0; cy < ny; cy++)
            for (let cx = 0; cx < nx; cx++) {
                const g = ri(2, 3);
                const x0 = Math.round(x + m + cx * cw + g), y0 = Math.round(y + m + cy * ch + g);
                const x1 = Math.round(x + m + (cx + 1) * cw - g), y1 = Math.round(y + m + (cy + 1) * ch - g);
                const cool = d < 0.45 || (d < 0.8 && rnd() < 0.5);
                const hg = d < 0.45 ? (35 + (1 - d / 0.45) * 130 * (0.3 + rnd() * 0.9)) * hMul : 6 + rnd() * 20;
                const tiers = [{x0, y0, x1, y1, z0: 0, z1: hg}];
                let cur = {x0, y0, x1, y1}, zc = hg;
                for (let q = hg > 110 ? ri(1, 3) : hg > 55 ? ri(0, 2) : 0; q > 0 && cur.x1 - cur.x0 > 26 && cur.y1 - cur.y0 > 26; q--) {
                    const wx = cur.x1 - cur.x0, wy = cur.y1 - cur.y0, f = () => (0.08 + rnd() * 0.28) * (rnd() < 0.5 ? 1 : 0.3);
                    const nx = {x0: cur.x0 + wx * f(), x1: cur.x1 - wx * f(), y0: cur.y0 + wy * f(), y1: cur.y1 - wy * f()};
                    const z1 = zc * (1.12 + rnd() * 0.4);
                    tiers.push({...nx, z0: zc, z1});
                    cur = nx; zc = z1;
                }
                objs.push({
                    k: 'b', tiers, hg: tiers[tiers.length - 1].z1, x0, y0, x1, y1,
                    wall: cool ? pick(COOLW) : pick(WARMW), roof: cool ? shade(pick(COOLW), 1.25) : pick(WARMR),
                    seed: ri(0, 50), u: [rnd(), rnd()], cool, style: ri(0, 6),
                });
            }
    }
}
for (const t of strees) objs.push({k: 't', x: t.x, y: t.y, r: t.r});
for (const l of lamps) objs.push({k: 'p', x: l.x, y: l.y});
for (const o of objs) {
    if (o.x0 === undefined) { o.x0 = o.x1 = o.x; o.y0 = o.y1 = o.y; }
    o.key = (o.x0 + o.x1 + o.y0 + o.y1) / 2;
}
objs.sort((a, b) => a.key - b.key);

// ---- çizim ----
const col = (ctx, c, a = 1) => ctx.setSourceRGBA(c[0] / 255, c[1] / 255, c[2] / 255, a);
const poly = (ctx, pts, c, a = 1) => { col(ctx, c, a); ctx.moveTo(...pts[0]); for (let i = 1; i < pts.length; i++) ctx.lineTo(...pts[i]); ctx.closePath(); ctx.fill(); };
const rectP = (x0, y0, x1, y1, z = 0) => [P(x0, y0, z), P(x1, y0, z), P(x1, y1, z), P(x0, y1, z)];
const disc = (ctx, c, x, y, r) => { col(ctx, c); ctx.arc(x, y, r, 0, 2 * Math.PI); ctx.fill(); };
const hull = pts => {
    pts = [...pts].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    const cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lo = [], up = [];
    for (const p of pts) { while (lo.length > 1 && cr(lo[lo.length - 2], lo[lo.length - 1], p) <= 0) lo.pop(); lo.push(p); }
    for (const p of [...pts].reverse()) { while (up.length > 1 && cr(up[up.length - 2], up[up.length - 1], p) <= 0) up.pop(); up.push(p); }
    return lo.slice(0, -1).concat(up.slice(0, -1));
};
const GRASS = hex('#6aa957'), PAVE = hex('#b9bdb0'), PARK = hex('#4f8f45'), TREE = hex('#2f6b35'), TREE2 = hex('#4a9446'),
    LOT = hex('#6b6f73'), WALK = hex('#c8c8c0'), ROAD = hex('#43474d'), LINE = hex('#e8d27a'), POLE = hex('#555a60'),
    STONE = hex('#d8d2c0'), FOUNT = hex('#cdbf9f'), WATER = hex('#4aa3c7'), LIT = hex('#f2d98a'), TRUNK = hex('#5b4330');

function ellipse(ctx, c, x, y, rl) {
    const rx = rl * C * 1.414;
    ctx.save(); ctx.translate(...P(x, y)); ctx.scale(1, 0.5); disc(ctx, c, 0, 0, rx); ctx.restore();
}

function ground(ctx) {
    col(ctx, GRASS); ctx.rectangle(0, 0, W, H); ctx.fill();
    for (const b of blocks) {
        if (!b.on) continue;
        const {x, y, w, h} = b, pts = rectP(x, y, x + w, y + h);
        if (b.kind === 'bld' || b.kind === 'villa') poly(ctx, pts, PAVE);
        else if (b.kind === 'park') {
            poly(ctx, pts, PARK);
            if (b.pond) { ellipse(ctx, hex('#d9c98f'), x + w / 2, y + h / 2, Math.min(w, h) * 0.22); ellipse(ctx, WATER, x + w / 2, y + h / 2, Math.min(w, h) * 0.18); }
        } else if (b.kind === 'lot') {
            poly(ctx, pts, LOT);
            col(ctx, [255, 255, 255], 0.6); ctx.setLineWidth(1);
            for (let px = x + 6; px < x + w - 2; px += 12) { ctx.moveTo(...P(px, y + 4)); ctx.lineTo(...P(px, y + h * 0.4)); ctx.moveTo(...P(px, y + h * 0.6)); ctx.lineTo(...P(px, y + h - 4)); }
            ctx.stroke();
        } else {
            poly(ctx, pts, STONE);
            const r = Math.min(w, h) * 0.22;
            ellipse(ctx, FOUNT, x + w / 2, y + h / 2, r); ellipse(ctx, WATER, x + w / 2, y + h / 2, r * 0.7);
        }
    }
    for (const l of lots) {
        if (!l.on) continue;
        poly(ctx, rectP(l.x, l.y, l.x + l.w, l.y + l.h), hex('#7cb860'));
        if (l.pool) {
            const [a, b, c, d] = l.pool;
            poly(ctx, rectP(a - 1.5, b - 1.5, c + 1.5, d + 1.5), hex('#e9e3d0')); poly(ctx, rectP(a, b, c, d), hex('#3fb6d8'));
        }
        col(ctx, hex('#3f7a3a')); ctx.setLineWidth(1.5);
        const q = rectP(l.x, l.y, l.x + l.w, l.y + l.h);
        ctx.moveTo(...q[0]); for (let i = 1; i < 4; i++) ctx.lineTo(...q[i]); ctx.closePath(); ctx.stroke();
    }
    for (const o of objs) {
        if (!o.hg || !vis((o.x0 + o.x1) / 2, (o.y0 + o.y1) / 2, 500)) continue;
        const dx = o.hg * 0.55, dy = o.hg * 0.2, base = rectP(o.x0, o.y0, o.x1, o.y1);
        poly(ctx, hull([...base, ...base.map(([sx, sy]) => [sx + dx, sy + dy])]), [0, 0, 0], 0.28);
    }
    const seg = (pad, c) => {
        for (const e of edges) {
            const [ax, ay] = nodes[e.a], [bx, by] = nodes[e.b];
            if (!vis((ax + bx) / 2, (ay + by) / 2, 500)) continue;
            poly(ctx, ax === bx ? rectP(ax - T - pad, Math.min(ay, by), ax + T + pad, Math.max(ay, by))
                : rectP(Math.min(ax, bx), ay - T - pad, Math.max(ax, bx), ay + T + pad), c);
        }
        for (const [nx, ny] of nodes) if (vis(nx, ny, 300)) poly(ctx, rectP(nx - T - pad, ny - T - pad, nx + T + pad, ny + T + pad), c);
    };
    seg(5, WALK); seg(0, ROAD);
    col(ctx, LINE); ctx.setLineWidth(2); ctx.setDash([12, 12], 0);
    for (const e of edges) {
        const [ax, ay] = nodes[e.a], [bx, by] = nodes[e.b], dx = Math.sign(bx - ax), dy = Math.sign(by - ay);
        if (!vis((ax + bx) / 2, (ay + by) / 2, 500)) continue;
        ctx.moveTo(...P(ax + dx * T, ay + dy * T)); ctx.lineTo(...P(bx - dx * T, by - dy * T));
    }
    ctx.stroke(); ctx.setDash([], 0);
    const ZB = [235, 235, 235];
    for (const e of edges) {
        const [ax, ay] = nodes[e.a], [bx, by] = nodes[e.b];
        if (!vis((ax + bx) / 2, (ay + by) / 2, 500)) continue;
        for (let k = 0; k < 5; k++) {
            const o = -12 + k * 6;
            if (ax === bx) {
                poly(ctx, rectP(ax + o, ay + T + 2, ax + o + 3, ay + T + 7), ZB, 0.85);
                poly(ctx, rectP(ax + o, by - T - 7, ax + o + 3, by - T - 2), ZB, 0.85);
            } else {
                poly(ctx, rectP(ax + T + 2, ay + o, ax + T + 7, ay + o + 3), ZB, 0.85);
                poly(ctx, rectP(bx - T - 7, by + o, bx - T - 2, by + o + 3), ZB, 0.85);
            }
        }
    }
}

function wall_(...a) { return wall(...a); }
function wall(ctx, ax, ay, bx, by, z0, z1, c, seed) {
    poly(ctx, [P(ax, ay, z0), P(bx, by, z0), P(bx, by, z1), P(ax, ay, z1)], c);
    const n = Math.floor(Math.hypot(bx - ax, by - ay) / 9), fl = Math.floor((z1 - z0) / 9);
    const glass = shade(c, 0.45);
    for (let i = 0; i < n; i++)
        for (let j = 0; j < fl; j++) {
            const t0 = (i + 0.2) / n, t1 = (i + 0.8) / n, z = z0 + j * 9 + 3;
            const x0 = ax + (bx - ax) * t0, y0 = ay + (by - ay) * t0, x1 = ax + (bx - ax) * t1, y1 = ay + (by - ay) * t1;
            poly(ctx, [P(x0, y0, z), P(x1, y1, z), P(x1, y1, z + 4), P(x0, y0, z + 4)], (i * 7 + j * 13 + seed) % 11 === 0 ? LIT : glass);
        }
}

function draw3d(ctx) {
    for (const o of objs) {
        if (!vis((o.x0 + o.x1) / 2, (o.y0 + o.y1) / 2, 400)) continue;
        if (o.k === 'h') {
            const {x0, y0, x1, y1, z1, wall, roof} = o, rh = 8, xm = (x0 + x1) / 2, ym = (y0 + y1) / 2;
            wall_(ctx, x0, y1, x1, y1, 0, z1, shade(wall, 0.85), o.seed);
            wall_(ctx, x1, y0, x1, y1, 0, z1, shade(wall, 0.62), o.seed + 3);
            if (o.rx) {
                poly(ctx, [P(x1, y0, z1), P(x1, y1, z1), P(x1, ym, z1 + rh)], shade(wall, 0.62));
                poly(ctx, [P(x0, y0, z1), P(x1, y0, z1), P(x1, ym, z1 + rh), P(x0, ym, z1 + rh)], shade(roof, 0.8));
                poly(ctx, [P(x0, y1, z1), P(x1, y1, z1), P(x1, ym, z1 + rh), P(x0, ym, z1 + rh)], roof);
            } else {
                poly(ctx, [P(x0, y1, z1), P(x1, y1, z1), P(xm, y1, z1 + rh)], shade(wall, 0.85));
                poly(ctx, [P(x0, y0, z1), P(x0, y1, z1), P(xm, y1, z1 + rh), P(xm, y0, z1 + rh)], shade(roof, 0.9));
                poly(ctx, [P(x1, y0, z1), P(x1, y1, z1), P(xm, y1, z1 + rh), P(xm, y0, z1 + rh)], shade(roof, 0.7));
            }
        } else if (o.k === 'b') {
            for (const t of o.tiers) {
                wall(ctx, t.x0, t.y1, t.x1, t.y1, t.z0, t.z1, shade(o.wall, 0.85), o.seed);
                wall(ctx, t.x1, t.y0, t.x1, t.y1, t.z0, t.z1, shade(o.wall, 0.62), o.seed + 3);
                const rp = rectP(t.x0, t.y0, t.x1, t.y1, t.z1);
                poly(ctx, rp, o.roof);
                poly(ctx, rectP(t.x0 + 3, t.y0 + 3, t.x1 - 3, t.y1 - 3, t.z1), shade(o.roof, 1.08));
                col(ctx, shade(o.roof, 0.55)); ctx.setLineWidth(1);
                ctx.moveTo(...rp[0]); for (let i = 1; i < 4; i++) ctx.lineTo(...rp[i]); ctx.closePath(); ctx.stroke();
            }
            const t = o.tiers[o.tiers.length - 1];
            if (o.hg > 150) {
                const [ax, ay] = P((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2, t.z1), [tx, ty] = P((t.x0 + t.x1) / 2, (t.y0 + t.y1) / 2, t.z1 + 28);
                col(ctx, POLE); ctx.setLineWidth(1.5); ctx.moveTo(ax, ay); ctx.lineTo(tx, ty); ctx.stroke(); disc(ctx, [230, 40, 40], tx, ty, 2);
            } else if (t.x1 - t.x0 > 30 && t.y1 - t.y0 > 30) {
                const ux = t.x0 + 6 + o.u[0] * (t.x1 - t.x0 - 20), uy = t.y0 + 6 + o.u[1] * (t.y1 - t.y0 - 20), z = t.z1;
                poly(ctx, [P(ux, uy + 8, z), P(ux + 8, uy + 8, z), P(ux + 8, uy + 8, z + 3), P(ux, uy + 8, z + 3)], shade(o.roof, 0.6));
                poly(ctx, [P(ux + 8, uy, z), P(ux + 8, uy + 8, z), P(ux + 8, uy + 8, z + 3), P(ux + 8, uy, z + 3)], shade(o.roof, 0.45));
                poly(ctx, rectP(ux, uy, ux + 8, uy + 8, z + 3), shade(o.roof, 0.85));
            }
        } else if (o.k === 't') {
            const [bx, by] = P(o.x, o.y), [cx, cy] = P(o.x, o.y, o.r * 1.8);
            col(ctx, TRUNK); ctx.setLineWidth(1.5); ctx.moveTo(bx, by); ctx.lineTo(cx, cy); ctx.stroke();
            disc(ctx, TREE, cx, cy, o.r * 1.15); disc(ctx, TREE2, cx - o.r * 0.3, cy - o.r * 0.3, o.r * 0.6);
        } else {
            const [bx, by] = P(o.x, o.y), [hx, hy] = P(o.x, o.y, 13);
            col(ctx, POLE); ctx.setLineWidth(1.5); ctx.moveTo(bx, by); ctx.lineTo(hx, hy); ctx.stroke(); disc(ctx, POLE, hx, hy, 2);
        }
    }
}

function render(path, sw, sh, scale, fn) {
    const surf = new Cairo.ImageSurface(Cairo.Format.ARGB32, sw, sh);
    const ctx = new Cairo.Context(surf);
    ctx.scale(scale, scale);
    fn(ctx);
    surf.writeToPNG(path);
    ctx.$dispose(); surf.finish();
}
if (System.programArgs[3] === 'cairo') {
    render(`${DIR}/city.png`, W, H, 1, c => { ground(c); draw3d(c); });
    render(`${DIR}/occ.png`, W, H, 1, draw3d);
    render(`${DIR}/preview.png`, Math.round(W * 0.375), Math.round(H * 0.375), 0.375, c => { ground(c); draw3d(c); });
}
const rgb = c => c.map(v => +(v / 255).toFixed(3));
const mid = o => vis((o.x0 + o.x1) / 2, (o.y0 + o.y1) / 2, 450);
GLib.file_set_contents(`${DIR}/scene.json`, JSON.stringify({
    C, W, H, SX0, SY0, LW, T, RW, SW, nodes,
    edges: edges.filter(e => vis((nodes[e.a][0] + nodes[e.b][0]) / 2, (nodes[e.a][1] + nodes[e.b][1]) / 2, 450)).map(e => [e.a, e.b]),
    blocks: blocks.filter(b => b.on).map(b => ({k: b.kind, x: b.x, y: b.y, w: b.w, h: b.h, pond: b.pond, v: b.v})),
    lots: lots.filter(l => l.on),
    objs: objs.filter(mid).map(o => o.k === 'b' ? {k: 'b', tiers: o.tiers, wall: rgb(o.wall), roof: rgb(o.roof), cool: o.cool, seed: o.seed, u: o.u, style: o.style}
        : o.k === 'h' ? {k: 'h', x0: o.x0, y0: o.y0, x1: o.x1, y1: o.y1, z1: o.z1, wall: rgb(o.wall), roof: rgb(o.roof), rx: o.rx}
        : {k: o.k, x: o.x, y: o.y, r: o.r}),
}));
GLib.file_set_contents(`${DIR}/city.json`, JSON.stringify({
    meta: {w: W, h: H, t: T, seed: SEED, lane: RW / 2, plane: RW + SW / 2, c: C, sx0: SX0, sy0: SY0},
    parks: blocks.filter(b => b.on && (b.kind === 'park' || b.kind === 'plaza') && b.w > 36 && b.h > 36).map(b => ({k: b.kind, x: Math.round(b.x), y: Math.round(b.y), w: Math.round(b.w), h: Math.round(b.h)})).filter(p => { const [sx, sy] = P(p.x + p.w / 2, p.y + p.h / 2); return sx > 20 && sx < W - 20 && sy > 20 && sy < H - 20; }),
    nodes: cn, adj: cadj, lamps: lamps.map(l => l.s),
}));

const minDeg = Math.min(...cadj.map(a => a.length)), ok = conn(cadj);
print(`nodes=${cn.length} edges=${cadj.reduce((s, a) => s + a.length, 0) / 2} lamps=${lamps.length} minDeg=${minDeg} connected=${ok}`);
if (minDeg < 2 || !ok) System.exit(1);

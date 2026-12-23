/* Generated from slassgear-vi-motion-lab by tools/export-app.mjs. Do not edit by hand. */
const SGVI = {};
const scope = { SGVI };
(root => {
  const V = (root.SGVI = root.SGVI || {});

  V.STEEL = { edge: '#0b0d11', base: '#14171d', shade: '#252a34', body: '#323946', hi: '#434c5e', steel: '#6b7a91', pale: '#9fb0c7', rivet: '#b4c2d6', glass: '#1c2632', glint: '#7b8fa6' };
  V.AGENT = { claude: '#f28c5c', codex: '#b5bfcb', agy: '#7da3ff' };
  V.RED = '#ef4444';

  // c 信号色，h 高光，d 熄灭时的暗色
  V.UNITS = [
    { id: '00', name: 'Magi Dock', word: 'magi dock', zh: '代理指挥台', c: '#f59e0b', h: '#fde68a', d: '#4a3410', hull: '全高实心交换塔', core: '三代理 · 琥珀供能底座', act: '休眠棺依次开合', lore: '三具休眠棺，平时只醒一具。第三盏灯为谁留的，记录里没有写。', en: { role: 'Agent command deck', hull: 'Full-height switching tower', core: 'Three agents, one amber bus', lore: 'Three pods, one awake at a time. No record says who the third light is for.' } },
    { id: '01', name: 'Rift Frame', word: 'rift frame', zh: '像素角色工坊', c: '#f43f5e', h: '#fda4af', d: '#4a1622', hull: '双足 · 八向罗盘背环', core: '错位双帧 · 八向指针', act: '背环八向步进一周', lore: '它绕着同一个人走了八步，才肯说认识他。', en: { role: 'Pixel character workshop', hull: 'Biped, eight-way compass ring', core: 'Offset frames, 8-way needle', lore: 'It circled one person for eight steps before it admitted it knew them.' } },
    { id: '02', name: 'Null Matte', word: 'null matte', zh: '序列帧抠图工坊', c: '#22d3ee', h: '#a5f3fc', d: '#0d3f4a', hull: '贯通画框 · 刮刀与双触手', core: '斜向激光 · 透明棋盘', act: '刮刀扫切画框', lore: '刮刀落下以后，背景不是被擦掉的，是从未存在过。', en: { role: 'Sprite matting workshop', hull: 'Open frame, blade, two arms', core: 'Diagonal laser, clear grid', lore: 'When the blade fell, the background was not erased. It never existed.' } },
    { id: '03', name: 'Tape Deck', word: 'tape deck', zh: '本地作曲工坊', c: '#4ade80', h: '#bbf7d0', d: '#174527', hull: '履带双开盘 · 方号角', core: '双卷盘 · 三根电平', act: '卷盘起转，号角发声', lore: '废墟里最后一段旋律还锁在 B 面，卡销从里面扣着。', en: { role: 'Local music workshop', hull: 'Tracked twin-reel deck, horn', core: 'Twin reels, three level bars', lore: 'The last tune in the ruins is still locked on side B, from the inside.' } },
    { id: '04', name: 'Shot Rail', word: 'shot rail', zh: '视频导演台', c: '#a855f7', h: '#d8b4fe', d: '#351a52', hull: '硬折面导演控制台', core: '首尾帧 · 轨道基线', act: '全息骨骼由首帧跑到尾帧', lore: '它只记得开头和结尾，中间的路是自己走出来的。', en: { role: "Video director's desk", hull: 'Hard-edged director console', core: 'First and last frame on rails', lore: 'It remembers only the start and the end. It walked the rest itself.' } },
    { id: '05', name: 'The Silent Cartographer', word: 'silent cartographer', zh: '安静制图机', c: '#3b82f6', h: '#93c5fd', d: '#152c55', hull: '倾转涵道 VTOL', core: '棱镜 · 三道光谱', act: '倾转升空，扫描地形', lore: '地图画完的那天，海面上已经没有需要地图的人。', en: { role: 'Local image workshop', hull: 'Tilt-duct VTOL', core: 'Prism, three spectral rays', lore: 'The day the map was finished, no one at sea needed a map any more.' } },
    { id: '06', name: 'Beat Cel', word: 'beat cel', zh: '像素动画节拍台', c: '#f472b6', h: '#fbb6d8', d: '#4d2039', hull: '八角节拍机芯 · 赛璐珞叠片架', core: '四根节拍柱 · 基线', act: '抽一张赛璐珞，合拢，再敲一轮', lore: '抽走一帧，动作反而有了重量。', en: { role: 'Pixel animation beat bench', hull: 'Octagonal movement, cel rack', core: 'Four beat bars on a baseline', lore: 'Take one frame away, and the move gains weight.' } },
  ];
  V.unit = id => V.UNITS.find(u => u.id === id);

  const f = n => +(+n).toFixed(2);
  V.f = f;
  V.pts = a => a.map(p => p.map(f).join(',')).join(' ');
  V.poly = (a, attrs = '') => `<polygon points="${V.pts(a)}" ${attrs}/>`;
  V.rect = (x, y, w, h, attrs = '') => `<rect x="${f(x)}" y="${f(y)}" width="${f(w)}" height="${f(h)}" ${attrs}/>`;
  V.polar = (r, deg, cx = 0, cy = 0) => { const t = (deg * Math.PI) / 180; return [cx + r * Math.cos(t), cy + r * Math.sin(t)]; };
  V.ngon = (n, r, off = 0, cx = 0, cy = 0) => Array.from({ length: n }, (_, i) => V.polar(r, (i * 360) / n + off, cx, cy));
  /* 母徽同款梯形齿；默认八齿，八重对称，拨 45° 循环无缝 */
  V.gear = (r0, r1, n = 8, cx = 0, cy = 0) => {
    const out = [], s = 360 / n;
    for (let i = 0; i < n; i++) for (const [r, d] of [[r0, -.311], [r1, -.189], [r1, .189], [r0, .311]]) out.push(V.polar(r, (i + d) * s, cx, cy));
    return out;
  };
  /* 倒角矩形，四角倒角可分别给（左上、右上、右下、左下） */
  V.chamfer = (x0, y0, x1, y1, c) => {
    const [a, b, d, e] = Array.isArray(c) ? c : [c, c, c, c];
    return [[x0 + a, y0], [x1 - b, y0], [x1, y0 + b], [x1, y1 - d], [x1 - d, y1], [x0 + e, y1], [x0, y1 - e], [x0, y0 + a]];
  };
  let n = 0;
  V.uid = () => 'sg' + (++n).toString(36);

  /* ---- 像素点阵：同色横向合并成一条，连续相同的行再纵向合并 ---- */
  V.pixelRuns = (grid, pal) => {
    const out = [];
    let above = new Map();
    grid.forEach((row, y) => {
      const here = new Map();
      for (let x = 0; x < row.length;) {
        let e = x + 1;
        while (e < row.length && row[e] === row[x]) e++;
        const fill = pal[row[x]];
        if (fill) {
          const k = `${x}:${e}:${fill}`, p = above.get(k);
          if (p) { p.h++; here.set(k, p); } else { const r = { x, y, w: e - x, h: 1, fill }; out.push(r); here.set(k, r); }
        }
        x = e;
      }
      above = here;
    });
    return out;
  };
  // 每种颜色并成一条路径，相邻格子之间不会露出抗锯齿细缝
  V.pixelPaths = (grid, pal, x = 0, y = 0, s = 1) => {
    const by = new Map();
    for (const r of V.pixelRuns(grid, pal)) by.set(r.fill, (by.get(r.fill) || '') + `M${f(x + r.x * s)} ${f(y + r.y * s)}h${f(r.w * s)}v${f(r.h * s)}h${f(-r.w * s)}Z`);
    return [...by].map(([fill, d]) => `<path d="${d}" fill="${fill}"/>`).join('');
  };
  V.pixels = (grid, pal, x, y, s, attrs = '') => `<g ${attrs}>${V.pixelPaths(grid, pal, x, y, s)}</g>`;

  // 三代理点阵，和 magi-dock 的 Logo.tsx 逐格一致
  V.GRID = {
    claude: ['CCCCC', 'C.C.C', 'CCCCC', 'CCCCC', '.C.C.'],
    codex: ['XXXXX', 'XoXXX', 'XXoXX', 'XoXoX', 'XXXXX'],
    agy: ['.AA.', 'A..A', 'AAAA', 'A..A', 'A..A'],
  };

  /* 7 行高小写字标，沿用 Magi Dock 的字形，补齐另外六台要用的字母 */
  const G = {
    ' ': ['..', '..', '..', '..', '..', '..', '..'], '.': ['..', '..', '..', '..', '..', '##', '##'],
    a: ['....', '....', '.##.', '...#', '.###', '#..#', '.###'], b: ['#...', '#...', '###.', '#..#', '#..#', '#..#', '###.'],
    c: ['....', '....', '.###', '#...', '#...', '#...', '.###'], d: ['...#', '...#', '.###', '#..#', '#..#', '#..#', '.###'],
    e: ['....', '....', '.##.', '#..#', '####', '#...', '.###'], f: ['.##', '#..', '###', '#..', '#..', '#..', '#..'],
    g: ['....', '....', '.##.', '#..#', '.###', '...#', '.##.'], h: ['#...', '#...', '###.', '#..#', '#..#', '#..#', '#..#'],
    i: ['#', '.', '#', '#', '#', '#', '#'], k: ['#...', '#...', '#..#', '#.#.', '##..', '#.#.', '#..#'], l: ['#.', '#.', '#.', '#.', '#.', '#.', '.#'],
    m: ['.....', '.....', '##.##', '#.#.#', '#.#.#', '#...#', '#...#'], n: ['....', '....', '###.', '#..#', '#..#', '#..#', '#..#'],
    o: ['....', '....', '.##.', '#..#', '#..#', '#..#', '.##.'], p: ['....', '....', '###.', '#..#', '#..#', '#..#', '###.', '#...', '#...'],
    r: ['....', '....', '#.##', '##..', '#...', '#...', '#...'], s: ['....', '....', '.###', '#...', '.##.', '...#', '###.'],
    t: ['.#.', '.#.', '###', '.#.', '.#.', '.#.', '..#'], u: ['....', '....', '#..#', '#..#', '#..#', '#..#', '.###'],
  };
  V.wordmark = (word, x, y, s, fill, dot) => {
    let at = 0, out = '';
    for (const ch of word) { out += V.pixels(G[ch], { '#': fill }, x + at * s, y, s); at += G[ch][0].length + 1; }
    if (dot) { out += V.rect(x + at * s, y + 5 * s, 2 * s, 2 * s, `fill="${dot}"`); at += 2; } else at -= 1;
    return { svg: out, w: at * s };
  };
  const D = {
    0: ['#####', '##.##', '##.##', '##.##', '##.##', '##.##', '#####'], 1: ['.###.', '..##.', '..##.', '..##.', '..##.', '..##.', '.####'],
    2: ['#####', '...##', '...##', '#####', '##...', '##...', '#####'], 3: ['#####', '...##', '...##', '.####', '...##', '...##', '#####'],
    4: ['##.##', '##.##', '##.##', '#####', '...##', '...##', '...##'], 5: ['#####', '##...', '##...', '#####', '...##', '...##', '#####'],
    6: ['#####', '##...', '##...', '#####', '##.##', '##.##', '#####'], S: ['#####', '##...', '##...', '#####', '...##', '...##', '#####'],
    G: ['#####', '##...', '##...', '##.##', '##.##', '##.##', '#####'], '-': ['...', '...', '...', '###', '...', '...', '...'],
  };
  V.digits = (text, x, y, s, fill) => {
    let at = 0, out = '';
    for (const ch of text) { out += V.pixels(D[ch], { '#': fill }, x + at * s, y, s); at += D[ch][0].length + 1; }
    return { svg: out, w: (at - 1) * s };
  };
})(scope);
(root => {
  const V = root.SGVI, { poly, rect, f } = V, K = V.STEEL;
  const E = `stroke="${K.edge}" stroke-linejoin="round"`;

  /* ---- 核心图形：以 (0,0) 为中心，约 ±24 × ±18 ---- */
  const agent = (grid, pal, s, x, y, extra = '') => {
    const runs = V.pixelRuns(grid, pal);
    const W = grid[0].length * s;
    // 先整体描一圈黑边，再填色；顶边一线亮，平移时方向不变，所以能跟着走
    return `<g ${E} stroke-width="1.8" fill="${K.edge}">${runs.map(r => rect(x + r.x * s, y + r.y * s, r.w * s, r.h * s)).join('')}</g>`
      + V.pixelPaths(grid, pal, x, y, s)
      + (grid === V.GRID.agy ? rect(x + s, y, s * 2, .7, 'fill="#fff" opacity=".45"') : rect(x, y, W, .7, 'fill="#fff" opacity=".45"')) + extra;
  };

  const CORE = {
    '00': u => {
      const s = 2.8, y = -13;
      const seat = (i, x, w, body) => `<g class="c00-lamp" style="--i:${i}">${rect(x - .4, 4.6, w + .8, 4, `fill="${u.h}"`)}</g><g class="c00-kick" style="--i:${i}"><g class="c00-seat" style="--i:${i}">${body}</g></g>`;
      const G = V.GRID, A = V.AGENT;
      return `${rect(-24, 3.6, 48, 6, `fill="${u.c}" ${E} stroke-width="1.8"`)}${rect(-21, 9.6, 4.4, 6.6, `fill="${u.c}" ${E} stroke-width="1.6"`)}${rect(16.6, 9.6, 4.4, 6.6, `fill="${u.c}" ${E} stroke-width="1.6"`)}${rect(-23, 8, 46, 1.1, 'fill="#b45309"')}
${seat(0, -22.4, 14, agent(G.claude, { C: A.claude }, s, -22.4, y))}
${seat(1, -5.6 - 1.4, 14, agent(G.codex, { X: A.codex }, s, -7, y, rect(-7 + 3 * s, y + 3 * s, s, s, `class="c00-cursor" fill="${A.codex}"`)))}
${seat(2, 11.2, 11.2, agent(G.agy, { A: A.agy }, s, 11.2, y))}`;
    },
    '01': u => {
      const L = 'fill="none" stroke-linecap="butt"';
      const ticks = Array.from({ length: 8 }, (_, i) => { const [a, b] = V.polar(9.3, i * 45), [c, d] = V.polar(11, i * 45); return `M${f(a)} ${f(b)}L${f(c)} ${f(d)}`; }).join('');
      const back = 'M-21 -4V-15H-9M-3 -15H9V-9M-21 2V9H-15';
      return `<g class="c01-ghost-kick"><g class="c01-ghost"><path d="${back}" ${L} stroke="${K.edge}" stroke-width="6.4"/><path d="${back}" ${L} stroke="${u.c}" stroke-width="3.6" opacity=".72"/></g></g>
${poly(V.chamfer(-9, -10, 22, 16, 2), `fill="${K.base}" ${E} stroke-width="7"`)}${poly(V.chamfer(-9, -10, 22, 16, 2), `fill="${K.base}" stroke="${u.c}" stroke-width="4"`)}
<path d="M-9 -11.2H20.6" stroke="${u.h}" stroke-width=".9" opacity=".7"/>
<g transform="translate(6.5 3)"><path d="${ticks}" stroke="${K.steel}" stroke-width="1.5"/><g class="c01-kick"><g class="c01-step"><g class="c01-tick"><path d="M0 -8.6 4.6 3.4 0 .6 -4.6 3.4Z" fill="${u.h}" ${E} stroke-width="1"/></g></g></g><circle r="1.3" fill="${K.edge}"/></g>`;
    },
    '02': (u, id) => {
      const n = 6, s = 5.6, o = -(n * s) / 2;
      let ck = '';
      for (let y = 0; y < n; y++) for (let x = 0; x < n; x++) if ((x + y) % 2) ck += `M${f(o + x * s)} ${f(o + y * s)}h${s}v${s}h-${s}Z`;
      return `<clipPath id="${id}-sq">${rect(o, o, n * s, n * s)}</clipPath>
${rect(o - 1.5, o - 1.5, n * s + 3, n * s + 3, `fill="${K.edge}"`)}${rect(o, o, n * s, n * s, `fill="${K.base}"`)}<path d="${ck}" fill="${u.c}" opacity=".8"/>
<g clip-path="url(#${id}-sq)"><g class="c02-kick"><g class="c02-wipe"><polygon points="-60,20 -60,-60 20,-60 40,-40 -40,40" fill="${u.c}"/><path d="M-40 40 40 -40" stroke="${K.edge}" stroke-width="5"/></g></g></g>
<g class="c02-kick"><g class="c02-wipe"><path d="M-20.5 20.5 20.5 -20.5" stroke="${K.edge}" stroke-width="5.6"/><path d="M-20.5 20.5 20.5 -20.5" stroke="${u.h}" stroke-width="2.6"/><path class="c02-hot" d="M-20.5 20.5 20.5 -20.5" stroke="#fff" stroke-width="1.6"/></g></g>`;
    },
    '03': u => {
      const reel = (x, i) => `<g transform="translate(${x} -5.5)"><g class="c03-kick"><g class="c03-reel" style="--i:${i}">${poly(V.gear(8.6, 11.6), `fill="${u.c}" ${E} stroke-width="1.8"`)}${V.ngon(8, 6.7, 22.5).map(p => rect(p[0] - .7, p[1] - .7, 1.4, 1.4, `fill="${K.edge}"`)).join('')}${poly(V.ngon(8, 4.6, 22.5), `fill="${K.edge}"`)}</g></g><circle r="2" fill="${K.steel}"/><path d="M-1.1 -.3A1.2 1.2 0 0 1 -.2 -1.2" stroke="${K.rivet}" stroke-width=".7" fill="none"/></g>`;
      const bar = (x, i, h) => `<g transform="translate(${x} 17)">${rect(-3.4, -h - 1, 6.8, h + 2, `fill="${K.edge}"`)}${rect(-2.5, -h, 5, h, `fill="${u.d}"`)}<g class="c03-bar" style="--i:${i}">${rect(-2.5, -h, 5, h, `fill="${u.c}"`)}${rect(-2.5, -h, 5, 1.4, `fill="${u.h}"`)}</g></g>`;
      return `<path d="M-12 6.4H12" stroke="${K.steel}" stroke-width="1.3"/>${reel(-12.2, 0)}${reel(12.2, 1)}${bar(-8, 0, 7)}${bar(0, 1, 12)}${bar(8, 2, 9)}`;
    },
    '04': u => {
      const fr = (x, cls, col) => `<g class="${cls}">${poly(V.chamfer(x - 8.6, -14.6, x + 8.6, 4, 1.2), `fill="${K.base}" ${E} stroke-width="5.4"`)}${poly(V.chamfer(x - 8.6, -14.6, x + 8.6, 4, 1.2), `fill="${K.base}" stroke="${col}" stroke-width="2.8"`)}</g>`;
      const truck = x => `<g transform="translate(${x} 10.6)"><g class="c04-kick"><g class="c04-gear">${poly(V.gear(3, 4.5), `fill="${u.c}" ${E} stroke-width="1.4"`)}</g></g><circle r="1.4" fill="${K.edge}"/></g>`;
      return `${rect(-24, 13.6, 48, 3.6, `fill="${u.c}" ${E} stroke-width="1.6"`)}<path d="M-18 13.6v3.6M-12 13.6v3.6M-6 13.6v3.6M0 13.6v3.6M6 13.6v3.6M12 13.6v3.6M18 13.6v3.6" stroke="${K.edge}" stroke-width=".9" opacity=".55"/>
${truck(-13.4)}${truck(13.4)}${fr(-13.4, 'c04-a', u.c)}${fr(13.4, 'c04-b', u.c)}
<g class="c04-ride-kick"><g class="c04-ride">${rect(-18.4, -10.4, 10, 10.2, `fill="${u.h}" ${E} stroke-width="1.4"`)}<path d="M-13.4 -.2V3.4" stroke="${u.h}" stroke-width="1.6"/></g></g>
<path class="c04-flash" d="M4.8 -14.6H22V4H4.8Z" fill="none" stroke="#fff" stroke-width="1.6"/>`;
    },
    '05': u => {
      const tri = 'M-3 -16 13 11H-19Z';
      const ray = (d, i) => `<path d="${d}" stroke="${K.edge}" stroke-width="5"/><path d="${d}" stroke="${u.c}" stroke-width="2.8" opacity=".5"/><path class="c05-ray" style="--i:${i}" pathLength="1" d="${d}" stroke="${i === 1 ? '#fff' : u.h}" stroke-width="2.8"/>`;
      return `<g fill="none"><path d="M-25 2 -8 -3" stroke="${K.edge}" stroke-width="5"/><path d="M-25 2 -8 -3" stroke="${u.c}" stroke-width="2.6" opacity=".55"/><path class="c05-in" pathLength="1" d="M-25 2 -8 -3" stroke="#fff" stroke-width="2.6"/>
${ray('M2 -5 11 -11H25', 0)}${ray('M3 -2H25', 1)}${ray('M4 1 11 7H25', 2)}</g>
<g class="c05-kick"><path d="${tri}" fill="${K.glass}" ${E} stroke-width="7.4"/><path d="${tri}" fill="${K.glass}" stroke="${u.c}" stroke-width="4" stroke-linejoin="miter"/></g>
<path d="M-4.4 -13 -17 8.6" stroke="${u.h}" stroke-width="1" opacity=".85"/><path class="c05-core" d="M-3 -8 6.6 8H-12.6Z" fill="${u.h}"/>
<g transform="translate(-3 13.4)"><g class="c05-gear">${poly(V.gear(3.5, 5.3), `fill="${u.c}" ${E} stroke-width="1.5"`)}</g><circle r="1.6" fill="${K.edge}"/></g>`;
    },
    '06': u => {
      const H = [22, 11, 22, 11];
      const bars = H.map((h, i) => { const x = -21 + i * 11, y = 10 - h; return `<g class="c06-kick" style="--i:${i}"><g class="c06-bar c06-b${i}">${rect(x, y, 8.4, h, `fill="${u.c}" ${E} stroke-width="1.8"`)}${rect(x, y, 8.4, 2.6, `fill="${u.h}"`)}<rect class="c06-lit c06-l${i}" x="${x}" y="${f(y)}" width="8.4" height="${h}" fill="#fff"/></g></g>`; }).join('');
      return `<g>${bars}</g>${rect(-24, 11, 48, 4, `fill="${u.c}" ${E} stroke-width="1.8"`)}<g class="c06-head"><path d="M-20.4 16.4h7.2l-3.6 -4.6Z" fill="${u.h}" ${E} stroke-width="1"/></g>`;
    },
  };
  V.CORE = CORE;

  V.agentGlyph = agent;

  const leds = (u, x, y, s, gap) => [0, 1, 2].map(i => `<rect class="sg-led" style="--i:${i}" x="${x + i * gap}" y="${y}" width="${s}" height="${s * 1.35}" fill="${u.c}"/>`).join('');
  const halo = (u, id, cx, cy, rx, ry) => `<radialGradient id="${id}-h"><stop offset=".25" stop-color="${u.c}" stop-opacity=".42"/><stop offset="1" stop-color="${u.c}" stop-opacity="0"/></radialGradient>|<ellipse class="sg-halo" cx="${cx}" cy="${cy}" rx="${rx}" ry="${ry}" fill="url(#${id}-h)" clip-path="url(#${id}-g)"/>`.split('|');

  V.logo = (id, o = {}) => {
    const u = V.unit(id), k = V.uid(), size = o.size || 64;
    const vars = `--c:${u.c};--h:${u.h};--d:${u.d}`;
    let body;
    if (o.compact) {
      const shell = V.chamfer(1, 1, 63, 63, [15, 5, 5, 5]), inner = V.chamfer(2.6, 2.6, 61.4, 61.4, [14.2, 4, 4, 4]);
      const panel = V.chamfer(5.5, 13.5, 58.5, 56, [6, 2, 2, 2]);
      const [def, glow] = halo(u, k, 32, 35, 33, 25);
      body = `<defs><clipPath id="${k}-g">${poly(panel)}</clipPath>${def}</defs>
${poly(shell, `fill="${K.edge}"`)}${poly(inner, `fill="${K.body}"`)}
<path d="M3.6 57V17.2L17.2 3.6H57" fill="none" stroke="${K.hi}" stroke-width="1.8"/><path d="M60.4 7v50.4l-3 3H7" fill="none" stroke="${K.shade}" stroke-width="1.8"/>
${poly(panel, `fill="${K.base}" stroke="${K.edge}" stroke-width="1.8"`)}
<g clip-path="url(#${k}-g)"><path d="M5 13H31L5 39Z" fill="${K.glass}"/><path d="M25 13 5 33M31 13 5 39" stroke="${K.glint}" stroke-width="1" opacity=".5"/></g>
${glow}<g clip-path="url(#${k}-g)"><g transform="translate(32 35)">${CORE[id](u, k)}</g></g>
<g clip-path="url(#${k}-g)"><path class="sg-glint" d="M-8 20 12 0h8L-8 28Z" fill="#fff"/></g>
${rect(36, 4.4, 21.6, 7, `fill="${K.edge}"`)}${leds(u, 38.6, 5.6, 3.6, 6.2)}
<path d="M20 6.6H32M18 9.6H32" stroke="${K.edge}" stroke-width="1.4"/>
${[0, 1, 2, 3, 4, 5].map(i => rect(13 + i * 6.6, 58, 4, 3.6, `fill="${K.glint}"`)).join('')}`;
    } else {
      const shell = V.chamfer(7, 1.6, 57, 62.4, [13, 5, 4, 4]), inner = V.chamfer(8.5, 3.1, 55.5, 60.9, [12.3, 4.2, 3.2, 3.2]);
      const panel = V.chamfer(12, 15.4, 52.4, 46.6, [4.4, 4.4, 1.5, 1.5]);
      const [def, glow] = halo(u, k, 32, 30, 25, 19);
      const num = V.digits(id, 37.6, 49.2, 1.42, K.rivet);
      body = `<defs><clipPath id="${k}-g">${poly(panel)}</clipPath>${def}</defs>
${poly(shell, `fill="${K.edge}"`)}${poly(inner, `fill="${K.body}"`)}
<path d="M9.4 57V16L21.4 4H51" fill="none" stroke="${K.steel}" stroke-width="1.1"/><path d="M10.6 56V16.6L22 5.2H51" fill="none" stroke="${K.hi}" stroke-width="1.2"/><path d="M54.7 8v49.4l-2.7 2.7H12" fill="none" stroke="${K.shade}" stroke-width="1.4"/>
<path d="M22 6.8H36M21 9.4H36M19.6 12H36" stroke="${K.edge}" stroke-width="1.3"/>
${rect(39, 5.2, 14, 7, `fill="${K.edge}"`)}${leds(u, 40.6, 6.6, 3, 4.1)}
${poly(panel, `fill="${K.base}" stroke="${K.edge}" stroke-width="1.8"`)}
<g clip-path="url(#${k}-g)"><path d="M12 15H33L12 36Z" fill="${K.glass}"/><path d="M27 15 12 30M31 15 12 34" stroke="${K.glint}" stroke-width=".8" opacity=".55"/></g>
${glow}<g clip-path="url(#${k}-g)"><g transform="translate(32.2 30.6) scale(.76)">${CORE[id](u, k)}</g></g>
<g clip-path="url(#${k}-g)"><path class="sg-glint" d="M0 22 22 0h7L0 29Z" fill="#fff"/></g>
<path d="M34 60.4V50.6L36.8 47.8H54.6" fill="none" stroke="${K.steel}" stroke-width=".9"/>${poly([[34.6, 60], [34.6, 51], [37, 48.6], [54, 48.6], [54, 57.6], [51.6, 60]], `fill="${K.base}"`)}${num.svg}
<g transform="translate(18.6 49.6)"><g class="sg-cog">${poly(V.gear(4.6, 6.6), `fill="${K.steel}" ${E} stroke-width="1.6"`)}<circle r="3.4" fill="none" stroke="${K.pale}" stroke-width=".8"/></g><circle r="2" fill="${K.edge}"/></g>
${[0, 1, 2].map(i => rect(13.4 + i * 6, 58.2, 4, 2.6, `fill="${K.glint}"`)).join('')}`;
    }
    const a11y = o.label ? `role="img" aria-label="SG-${id} ${u.name}"` : 'aria-hidden="true" focusable="false"';
    return `<svg xmlns="http://www.w3.org/2000/svg" class="sgvi sg-logo u${id}" viewBox="0 0 64 64" width="${size}" height="${size}" style="${vars}" ${a11y}>${body}</svg>`.replace(/\n/g, '');
  };

  /* 顶栏一体标：卡带 + 像素字标 + 低对比编号 */
  V.word = (id, s = 2) => {
    const u = V.unit(id), w = V.wordmark(u.word, 0, 0, s, 'currentColor', u.c);
    return `<svg class="sg-word" viewBox="0 0 ${w.w} ${7 * s}" width="${w.w}" height="${7 * s}" shape-rendering="crispEdges" aria-hidden="true">${w.svg}</svg>`;
  };
})(scope);
(root => {
  const V = root.SGVI, { poly, rect, f } = V, K = V.STEEL;
  const E = `stroke="${K.edge}" stroke-linejoin="round"`;

  /* ---- 核心：以 (0,0) 为中心，玻璃窗约 ±31 × ±25 ---- */
  const L = {
    // 八向罗盘：指针一拍一格，走到哪格亮哪格
    '01': u => {
      const o = V.ngon(8, 23, 22.5), i8 = V.ngon(8, 17, 22.5);
      const pads = Array.from({ length: 8 }, (_, i) => { const a = i * 45 - 90; const p = [V.polar(21.6, a - 13), V.polar(21.6, a + 13), V.polar(17.6, a + 12), V.polar(17.6, a - 12)]; return poly(p, `fill="${u.d}"`) + poly(p, `class="l01-pad" style="--i:${i}" fill="${u.c}"`); }).join('');
      const man = ['.HH.', '.HH.', 'BBBB', '.BB.', '.BB.', 'B..B'];
      return `${poly(o, `fill="${K.shade}" ${E} stroke-width="1.8"`)}${pads}${poly(i8, `fill="${K.base}" stroke="${K.edge}" stroke-width="1.4"`)}
<g class="l01-step"><g class="sg-l-tick"><path d="M-3.4 -12.4 0 -16.2 3.4 -12.4Z" fill="${u.h}"/><path d="M0 -12V-9" stroke="${u.h}" stroke-width="1.3"/></g></g>
${V.pixels(man, { H: K.pale, B: K.steel }, -4.8, -7.2, 2.4)}<path d="M-6 8.6H6" stroke="${u.c}" stroke-width="1.2" opacity=".7"/>`;
    },
  };

  V.loading = (id, o = {}) => {
    const u = V.unit(id), k = V.uid(), w = o.size || 120;
    const shell = V.chamfer(19, 4, 101, 108, [20, 7, 5, 5]), inner = V.chamfer(20.8, 5.8, 99.2, 106, [19, 6, 4, 4]);
    const panel = V.chamfer(26, 29, 94, 85, [6, 3, 3, 3]);
    const led = i => { const at = `x="${72.4 + i * 7}" y="11.4" width="4.6" height="6.6"`; return `<rect ${at} fill="${u.d}"/><rect class="sg-l-led" style="--i:${i}" ${at} fill="${u.c}"/><rect class="sg-l-red" ${at} fill="${V.RED}"/>`; };
    return `<svg xmlns="http://www.w3.org/2000/svg" class="sgvi sg-loading u${id}${o.error ? ' is-error' : ''}" viewBox="0 0 120 132" width="${w}" height="${f(w * 1.1)}" style="--c:${u.c};--h:${u.h};--d:${u.d}" ${o.decorative ? 'aria-hidden="true"' : `role="img" aria-label="${o.error ? '连接中断' : `${u.name} 正在加载`}"`}>
<defs><clipPath id="${k}-g">${poly(panel)}</clipPath><clipPath id="${k}-cut">${rect(0, -40, 120, 145)}</clipPath><radialGradient id="${k}-h"><stop offset=".2" stop-color="${u.c}" stop-opacity=".34"/><stop offset="1" stop-color="${u.c}" stop-opacity="0"/></radialGradient></defs>
${poly(V.chamfer(6, 92, 114, 122, [4, 4, 8, 8]), `fill="${K.edge}"`)}${rect(17, 94, 86, 14, `fill="${K.base}"`)}
<g clip-path="url(#${k}-cut)"><g class="sg-l-cart">
${poly(shell, `fill="${K.edge}"`)}${poly(inner, `fill="${K.body}"`)}<path d="M22 100V25L40 7H93" fill="none" stroke="${K.steel}" stroke-width="1.4"/><path d="M23.6 100V25.6L40.6 8.6H93" fill="none" stroke="${K.hi}" stroke-width="1.8"/><path d="M98 12V101" stroke="${K.shade}" stroke-width="2"/>
<path d="M42 12H64M39 16.4H64M35 20.8H64" stroke="${K.edge}" stroke-width="2"/>${rect(70, 9, 23.4, 11.4, `fill="${K.edge}"`)}${[0, 1, 2].map(led).join('')}
${poly(panel, `fill="${K.base}" stroke="${K.edge}" stroke-width="2.4"`)}<g clip-path="url(#${k}-g)"><path d="M26 28H58L26 60Z" fill="${K.glass}"/><path d="M50 28 26 52M56 28 26 58" stroke="${K.glint}" stroke-width="1" opacity=".5"/></g>
<g class="sg-l-core"><ellipse class="sg-l-halo" cx="60" cy="57" rx="36" ry="29" fill="url(#${k}-h)" clip-path="url(#${k}-g)"/><g clip-path="url(#${k}-g)"><g transform="translate(60 57)">${L[id](u, k)}</g></g></g>
<g clip-path="url(#${k}-g)"><path class="sg-l-glint" d="M0 44 44 0h12L0 56Z" fill="#fff"/></g>
<path d="M30 90H90" stroke="${K.shade}" stroke-width="2"/></g></g>
${poly(V.chamfer(7.6, 101, 112.4, 120.4, [3, 3, 7, 7]), `fill="${K.body}"`)}<path d="M9 104.4 11.4 102H109" fill="none" stroke="${K.steel}" stroke-width="1.4"/>${rect(17, 100.4, 86, 2.4, `fill="${K.edge}"`)}
${rect(26, 108, 68, 6, `fill="${K.edge}"`)}${rect(27.4, 109.4, 65.2, 3.2, `fill="${u.d}"`)}${rect(27.4, 109.4, 65.2, 3.2, `class="sg-l-power" fill="${u.c}"`)}
${rect(12.6, 108.4, 5, 5, `fill="${K.edge}"`)}${rect(102.4, 108.4, 5, 5, `fill="${K.edge}"`)}${rect(14.1, 109.9, 2, 2, `fill="${K.glint}"`)}${rect(103.9, 109.9, 2, 2, `fill="${K.glint}"`)}
<path class="sg-l-spark" d="M17 99 11 95M17 102H9M103 99l6 -4M103 102h8" stroke="${u.h}" stroke-width="1.8"/></svg>`.replace(/\n/g, '');
  };
})(scope);

export const UNIT = '01';
export const UNITS = SGVI.UNITS;
export const logo = SGVI.logo;
export const word = SGVI.word;
export const loading = options => SGVI.loading(UNIT, { ...options, decorative: true });
export { SGVI };

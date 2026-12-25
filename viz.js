/* DJ Visualizer —— 像素风频响曲线（v2.0 重做）
 *
 * v1.x 被判定「太丑 / 50 块钱特效」的根因：黑胶 + 环形频谱 + 透视网格 + 辉光各画各的，
 * 青与品红对撞，辉光把边缘糊成一团，看不出哪段频率在响。
 *
 * v2.0 的做法（一个主体 + 一层地面 + 像素化 + 单一色相）：
 *   主体 = 一条横贯画面的频响曲线：对数频率轴 20Hz–20kHz（左低右高，跟耳机频响图一个量程），
 *          下方抖动填充，顶边一条白线 + 上方 3px 抖动光晕（读成发光，不是一根硬线）。
 *          每个频段挂一根欠阻尼弹簧，瞬态来时给一记冲量 —— 所以是「弹」，不是「涨」。
 *          低频有鼓点就弹左边，高频有镲片就弹右边，一眼能分清哪段在响。
 *   地面 = 基线 + 频率刻度（20/100/1K/10K/20K）+ 没标字的频率也给小刻度
 *          + 三个分区读数（LOW/MID/HIGH 各带能量条）
 *   网格 = 对数频率竖线（30/50/100/200/500/1K/2K/5K/10K）+ 三条 dB 参考线，
 *          只在曲线上方的空白里露出来（主体画在网格之后）
 *   峰值 = 每个频段一个峰值保持点，连成一条点线（频谱仪的 max hold）
 *   截止 = 曲子高频被砍掉的位置，一条虚线 + CUT 字样（v2.2.0）
 *   像素 = 整张画面先画进 1/3 分辨率的缓冲，所有形状落在整数像素上，
 *          渐变一律用 4x4 Bayer 有序抖动，再用 image-rendering: pixelated 放大
 *   配色 = 白紫单色相 7 级（ink/d1/d2/d3/d4/l1/wh），只有峰值保持点用一点粉
 *   鼓点 = 整屏底色抬一级 + 曲线整体上跳 2px + 顶边加粗 + 四角准星变亮，重拍再叠一层
 *   瞬态 = 哪一段刚被敲了一下，那一段顶边下面就亮一条（比撒随机火花干净）
 */
(function () {
  /* ---------- 调色板（0xRRGGBB） ---------- */
  const HEX = {
    ink: 0x07040f, d1: 0x150c2c, d2: 0x2a1a5c, d3: 0x4f33c4,
    d4: 0x8a63ff, l1: 0xc9b6ff, wh: 0xf6f1ff, hot: 0xff7ae0,
  };
  function rgb(h) {
    return ((255 << 24) | ((h & 255) << 16) | (((h >> 8) & 255) << 8) | ((h >> 16) & 255)) >>> 0;
  }
  function mixHex(a, b, t) {
    const ar = a >> 16, ag = (a >> 8) & 255, ab = a & 255;
    const br = b >> 16, bg = (b >> 8) & 255, bb = b & 255;
    return (Math.round(ar + (br - ar) * t) << 16) |
           (Math.round(ag + (bg - ag) * t) << 8) |
            Math.round(ab + (bb - ab) * t);
  }
  const C = {};
  for (const k in HEX) C[k] = rgb(HEX[k]);
  const RAMP = [C.ink, rgb(mixHex(HEX.ink, HEX.d1, 0.5)), C.d1, rgb(mixHex(HEX.d1, HEX.d2, 0.6))];
  const BODY = [C.d1, C.d2, C.d3, C.d4];
  /* 地图用的 10 级色阶：ink → d1 → d2 → d3 → d4 → l1 → wh 之间线性插值。
   * 仍然是白紫单色相，只是级数多两级 —— 频谱图是连续的能量场，7 级会糊成一片。 */
  const MAPRAMP = (() => {
    const stops = [HEX.ink, HEX.d1, HEX.d2, HEX.d3, HEX.d4, HEX.l1, HEX.wh];
    const out = [];
    for (let i = 0; i < 10; i++) {
      const f = i / 9 * (stops.length - 1);
      const a = Math.min(stops.length - 2, Math.floor(f));
      out.push(rgb(mixHex(stops[a], stops[a + 1], f - a)));
    }
    return out;
  })();

  /* ---------- 3x5 像素字（只收用得到的字形） ---------- */
  const FONT = {
    "0": "111101101101111", "1": "010110010010111", "2": "111001111100111",
    "3": "111001111001111", "4": "101101111001001", "5": "111100111001111",
    "6": "111100111101111", "7": "111001001001001", "8": "111101111101111",
    "9": "111101111001111",
    A: "111101111101101", B: "110101110101110", C: "111100100100111",
    D: "110101101101110", E: "111100111100111", G: "111100101101111",
    H: "101101111101101", I: "111010010010111", K: "101101110101101",
    L: "100100100100111", M: "101111111101101", O: "111101101101111",
    R: "110101110101101", T: "111010010010010", U: "101101101101111",
    W: "101101111111101", Z: "111001010100111",
    "-": "000000111000000", ".": "000000000000010", "/": "001001010100100",
    "%": "101001010100101", ":": "000010000010000",
    " ": "000000000000000",
  };

  /* ---------- 4x4 Bayer 有序抖动阈值 ---------- */
  const BAYER = new Float32Array(16);
  [0, 8, 2, 10, 12, 4, 14, 6, 3, 11, 1, 9, 15, 7, 13, 5]
    .forEach((v, i) => { BAYER[i] = (v + 0.5) / 16; });

  /* ---------- 状态 ---------- */
  const NB = 64;                                  // 频段数
  const pos = new Float32Array(NB), vel = new Float32Array(NB);
  const pk = new Float32Array(NB), raw = new Float32Array(NB), prev = new Float32Array(NB);
  const hit = new Float32Array(NB);               // 该频段刚被敲了一下（瞬态高亮）
  const seen = new Float32Array(NB);              // 该频段最近 20 秒内有没有信号（慢衰减峰值）
  let cutEst = -1;                                // 低通截止频段（慢平均），-1 = 还没测出来
  const colH = new Float32Array(4096), colS = new Float32Array(4096);
  const GRID = [30, 50, 100, 200, 500, 1000, 2000, 5000, 10000];   // 网格竖线频率
  let cv = null, ctx = null, img = null, buf = null, W = 0, H = 0, PX = 3;
  let last = 0, frame = 0, insetS = 0, bottomS = 0, lastStyle = "curve";

  function px(x, y, c) { if (x >= 0 && y >= 0 && x < W && y < H) buf[y * W + x] = c; }
  function rect(x, y, w, h, c) {
    const xa = x < 0 ? 0 : x, ya = y < 0 ? 0 : y;
    const xb = Math.min(W, x + w), yb = Math.min(H, y + h);
    for (let yy = ya; yy < yb; yy++) {
      const o = yy * W;
      for (let xx = xa; xx < xb; xx++) buf[o + xx] = c;
    }
  }
  function text(x, y, s, c) {
    s = String(s).toUpperCase();
    for (let i = 0; i < s.length; i++) {
      const g = FONT[s[i]] || FONT[" "];
      for (let r = 0; r < 5; r++) {
        for (let q = 0; q < 3; q++) {
          if (g.charCodeAt(r * 3 + q) === 49) px(x + i * 4 + q, y + r, c);
        }
      }
    }
  }

  /* ---------- 山脉（v2.4.0）：把频谱的历史往后滚成一片层叠的山 ----------
   * 主体仍然只有一个：一片往远处退的山。
   *   最前面一行 = 「此刻」的频响（和曲线版共用同一套弹簧，所以手感一样）
   *   后面每一行 = 55ms 前的快照，越往后越窄、越高、越暗
   * 隐藏线画法：每一行先把山体用最暗的 ink 填实（挡住更远的行），再描一条顶边线 ——
   * 所以读出来是「一层压一层」的山，而不是一堆线叠成一团。
   * 鼓点来时最前几行往上顶 2px 并变白。
   */
  const NH = 34, PUSH_MS = 55;
  const hist = [];
  for (let r = 0; r < NH; r++) hist.push(new Float32Array(NB));
  let lastPush = -1e9;

  /** 基线 + 对数频率刻度（20Hz–20kHz），曲线版和山脉版共用 */
  function drawAxis(x0, x1, cw, yB, pulse) {
    rect(x0, yB, cw, 1, pulse > 0.5 ? C.l1 : C.d3);
    const FR = 1000;
    const AX = [[20, "20"], [30, "30"], [50, "50"], [100, "100"], [200, "200"], [500, "500"],
                [1000, "1K"], [2000, "2K"], [5000, "5K"], [10000, "10K"], [20000, "20K"]];
    for (let q = 0; q < AX.length; q++) {
      const f = AX[q][0], s = AX[q][1];
      const x = x0 + Math.round(cw * Math.log(f / 20) / Math.log(FR));
      const major = f === 20 || f === 100 || f === 1000 || f === 10000 || f === 20000;
      rect(x, yB + 1, 1, major ? 3 : 2, major ? C.d3 : C.d2);
      const tw = s.length * 4 - 1;
      text(Math.max(x0, Math.min(x1 - tw, x - (tw >> 1))), yB + 6, s, major ? C.d4 : C.d3);
    }
  }

  /** LOW / MID / HIGH 三段电平表 */
  function drawZones(x0, x1, cw, yB) {
    const ZN = [["LOW", 0, 21], ["MID", 21, 43], ["HIGH", 43, NB]];
    for (let q = 0; q < ZN.length; q++) {
      const nm = ZN[q][0], a = ZN[q][1], b = ZN[q][2];
      let e = 0;
      for (let i = a; i < b; i++) e += pos[i];
      e /= b - a;
      const tw = nm.length * 4 - 1;
      const cx = x0 + Math.round(cw * (a + b) / 2 / NB);
      const tx = Math.max(x0, Math.min(x1 - tw - 38, cx - (tw >> 1)));
      const lv = e > 0.7 ? C.wh : e > 0.4 ? C.l1 : C.d4;
      text(tx, yB + 14, nm, lv);
      const lit = Math.round(Math.min(1, e * 1.1) * 10);
      for (let k = 0; k < 10; k++) {
        rect(tx + tw + 5 + k * 3, yB + 15, 2, 3, k < lit ? lv : C.d2);
      }
    }
  }

  /** 四角准星：重拍变白 */
  function drawCorners(x0, x1, yTop, yB, pulse, down) {
    const fx0 = x0 - 5, fx1 = x1 + 4, fy0 = yTop - 6, fy1 = yB + 22;
    const fc = down > 0.35 ? C.wh : pulse > 0.4 ? C.l1 : C.d3;
    const CN = [[fx0, fy0, 1, 1], [fx1, fy0, -1, 1], [fx0, fy1, 1, -1], [fx1, fy1, -1, -1]];
    for (let q = 0; q < CN.length; q++) {
      const cx = CN[q][0], cy = CN[q][1], sx = CN[q][2], sy = CN[q][3];
      for (let i = 0; i < 7; i++) { px(cx + sx * i, cy, fc); px(cx, cy + sy * i, fc); }
    }
  }

  /** 低通截止标记：一条虚线 + CUT 字样，标出曲子高频被砍在哪 */
  function drawCut(x0, x1, yTop, yB, bw) {
    if (cutEst < 0 || cutEst >= NB - 2.5) return;
    const cx = x0 + Math.round((cutEst + 1) * bw);
    if (cx <= x0 + 6 || cx >= x1 - 2) return;
    for (let y = yTop + 9; y < yB; y += 4) { px(cx, y, C.d4); px(cx, y + 1, C.d4); }
    text(Math.max(x0, Math.min(x1 - 11, cx - 13)), yTop + 1, "CUT", C.d4);
  }

  /* ---------- 整首频谱图（v2.6.0）：时间 × 频率 × 能量 ----------
   * 主画面从「仪表」换成「地图」：整首歌摊开，播放头在上面走。
   *   横轴 = 时间（整首），纵轴 = 频率（低在下、高在上，对数 20Hz–20kHz，与曲线版同一根轴）
   *   亮度 = 能量，走 10 级白紫色阶 + 4x4 Bayer 抖动（和曲线版同一套像素质感）
   *   已播部分全亮、未播部分压暗 —— 一眼看得出现在在哪、后面还有什么
   *   还没算出来的列画成稀疏的点（正在「显影」），不假装有内容
   * 数据不在这算：index.html 的 MAP 模块按分片解码后把 cols（nCols × nB，0..255）交进来。
   */
  let mapFull = null, mapDim = null, mapCW = 0, mapCH = 0, mapKey = "";
  /* 观感旋钮的默认值（2026-12-25 实测四组对比图挑的）：
   *   gamma 1.5 —— DJ 混音的原始字节中位数在 70%，直接铺会糊成一片亮紫；压一下中间调，层次才出来
   *   dither 0.5 —— 标准有序抖动（1.0）在整屏二维图上就是噪点，减半后还留着像素质感但不脏 */
  let mapGamma = 1.5, mapDither = 0.5;
  const MAP_DIM = 5;              // 未播部分压到 5/9 亮度：既一眼看得出进度，又还看得见后面有什么
  let lay = { x0: 0, x1: 0, cw: 0, yTop: 0, yBase: 0, ch: 0 };

  /** 地图的观感旋钮（调参用，改完把 mapKey 清空强制重建）：
   *  gamma  >1 压暗中间调、拉开层次；dither = 抖动幅度占一级的比例，1 是标准有序抖动，0 是纯色阶。 */
  function tuneMap(gamma, dither) {
    mapGamma = gamma > 0 ? gamma : 1;
    mapDither = dither >= 0 ? dither : 1;
    mapKey = "";
  }

  /** 把 cols 画成 cw × ch 的两张图：已播（全亮）与未播（压暗）。
   *  只在数据变了 / 画布尺寸变了的时候重建，平时每帧只是把两张图按播放头切开贴上去。 */
  function buildMap(m, cw, ch) {
    if (!mapFull || mapCW !== cw || mapCH !== ch) {
      mapFull = new Uint32Array(cw * ch);
      mapDim = new Uint32Array(cw * ch);
      mapCW = cw; mapCH = ch;
    }
    const nCols = m.nCols, nB = m.nB, cols = m.cols, done = m.done;
    const per = nCols / cw;
    for (let x = 0; x < cw; x++) {
      const c0 = Math.floor(x * per), c1 = Math.max(c0 + 1, Math.floor((x + 1) * per));
      const ok = c0 < done;
      for (let y = 0; y < ch; y++) {
        const b0 = Math.floor((ch - 1 - y) / ch * nB);
        const b1 = Math.min(nB, Math.max(b0 + 1, Math.floor((ch - y) / ch * nB)));
        let v = 0;
        if (ok) {
          for (let c = c0; c < c1 && c < done; c++) {
            const o = c * nB;
            for (let b = b0; b < b1; b++) { const q = cols[o + b]; if (q > v) v = q; }
          }
          v /= 255;
        }
        const th = BAYER[((y & 3) << 2) | (x & 3)];
        const blank = th < 0.12 ? C.d1 : C.ink;
        const vv = mapGamma === 1 ? v : Math.pow(v, mapGamma);
        let a = vv * 9 + (th - 0.5) * mapDither;
        a = a < 0 ? 0 : a > 9 ? 9 : a | 0;
        mapFull[y * cw + x] = ok ? MAPRAMP[a] : blank;
        let d = vv * MAP_DIM + (th - 0.5) * mapDither;
        d = d < 0 ? 0 : d > 9 ? 9 : d | 0;
        mapDim[y * cw + x] = ok ? MAPRAMP[d] : blank;
      }
    }
  }

  function drawMap(o, x0, yTop, yBase, pulse) {
    const m = o.map;
    const x1 = W - 22;                        // 右边给频率刻度留出字宽（3 个字 11px，再留几像素别贴边）
    const cw = Math.max(64, x1 - x0);
    const ch = Math.max(40, yBase - yTop);
    lay = { x0, x1, cw, yTop, yBase, ch };
    rect(0, 0, W, H, C.ink);
    if (!m) { text(x0 + 2, yTop + 2, "NO MAP", C.d3); return; }

    const key = m.bvid + "|" + m.done + "|" + cw + "|" + ch;
    if (key !== mapKey) { buildMap(m, cw, ch); mapKey = key; }

    const dur = o.dur || m.seconds || 1;
    const head = Math.max(0, Math.min(cw, Math.round((o.t || 0) / dur * cw)));
    for (let y = 0; y < ch; y++) {
      const d = (yTop + y) * W + x0, s = y * cw;
      buf.set(mapFull.subarray(s, s + head), d);
      buf.set(mapDim.subarray(s + head, s + cw), d + head);
    }

    /* 播放头：一条白线 + 顶上一个小三角；鼓点来时加粗一下 */
    const hx = x0 + head;
    const thick = pulse > 0.5 && hx + 1 < x1;
    for (let y = yTop; y < yBase; y++) { px(hx, y, C.wh); if (thick) px(hx + 1, y, C.wh); }
    for (let k = 0; k < 4; k++) for (let q = -k; q <= k; q++) px(hx + q, yTop - 4 + k, C.wh);

    /* 频率刻度：左缘一个点、右侧标字（100 / 1K / 10K） */
    const lf = Math.log(1000);
    const AXF = [[100, "100"], [1000, "1K"], [10000, "10K"]];
    for (let q = 0; q < AXF.length; q++) {
      const y = yBase - Math.round(ch * Math.log(AXF[q][0] / 20) / lf);
      rect(x0, y, 2, 1, C.d3);
      rect(x1 + 1, y, 2, 1, C.d3);
      text(x1 + 6, y - 2, AXF[q][1], C.d3);
    }

    /* 时间刻度：挑一个间隔，让相邻刻度至少隔 44px（3x5 像素字，一格 4px） */
    rect(x0, yBase, cw, 1, C.d3);
    const STEPS = [10, 30, 60, 120, 300, 600, 900, 1800, 3600];
    let st = STEPS[STEPS.length - 1];
    for (let q = 0; q < STEPS.length; q++) if (cw / (dur / STEPS[q]) >= 44) { st = STEPS[q]; break; }
    for (let t = 0; t <= dur + 0.01; t += st) {
      const x = x0 + Math.round(t / dur * cw);
      rect(x, yBase + 1, 1, 2, C.d3);
      const lab = st >= 60 ? Math.round(t / 60) + "M" : Math.round(t) + "S";
      const tw = lab.length * 4 - 1;
      text(Math.max(x0, Math.min(x0 + cw - tw, x - (tw >> 1))), yBase + 5, lab, C.d3);
    }

    /* 进度 / 出错：左上角一行小字，压一块墨底才读得清 */
    const msg = m.err ? "MAP ERR" : (!m.ready ? "MAP " + Math.round(m.done / m.nCols * 100) + "%" : "");
    if (msg) {
      rect(x0, yTop, msg.length * 4 + 3, 7, C.ink);
      text(x0 + 2, yTop + 1, msg, m.err ? C.hot : C.d4);
    }
  }

  /** 曲库行里的小频谱图：同一套色阶和抖动，画进一个很小的 canvas。
   *  frac = 当前播放进度（0..1），给了就按进度分「已播 / 未播」两半。 */
  function thumb(cv, m, frac) {
    const g = cv.getContext("2d"), w = cv.width, h = cv.height;
    const img = g.createImageData(w, h), b = new Uint32Array(img.data.buffer);
    if (!m || !m.done) {                       // 没算出来：一条暗基线，不假装有内容
      b.fill(C.ink);
      for (let x = 0; x < w; x += 4) b[(h - 1) * w + x] = C.d2;
      g.putImageData(img, 0, 0);
      return;
    }
    const nCols = m.nCols, nB = m.nB, cols = m.cols, done = m.done;
    const per = nCols / w;
    const split = frac == null ? w : Math.max(0, Math.min(w, Math.round(frac * w)));
    for (let x = 0; x < w; x++) {
      const c0 = Math.floor(x * per), c1 = Math.max(c0 + 1, Math.floor((x + 1) * per));
      for (let y = 0; y < h; y++) {
        const b0 = Math.floor((h - 1 - y) / h * nB);
        const b1 = Math.min(nB, Math.max(b0 + 1, Math.floor((h - y) / h * nB)));
        let v = 0;
        for (let c = c0; c < c1 && c < done; c++) {
          const o = c * nB;
          for (let q = b0; q < b1; q++) { const s = cols[o + q]; if (s > v) v = s; }
        }
        v /= 255;
        const th = BAYER[((y & 3) << 2) | (x & 3)];
        const vv = mapGamma === 1 ? v : Math.pow(v, mapGamma);
        let l = vv * (x < split ? 9 : MAP_DIM) + (th - 0.5) * mapDither;
        l = l < 0 ? 0 : l > 9 ? 9 : l | 0;
        b[y * w + x] = MAPRAMP[l];
      }
    }
    g.putImageData(img, 0, 0);
  }

  function ridge(g) {
    const { x0, x1, cw, bw, yBase, yTop, chartH, pulse, down, power, now } = g;
    const xc = x0 + cw / 2;
    const rowStep = Math.max(2, Math.round((yBase - yTop) * 0.58 / NH));
    const hF = chartH * 0.62;

    /* 背景：比曲线版更沉 —— 山要靠暗底托出亮线 */
    const NL = RAMP.length;
    const lift = pulse * 0.3 + down * 0.14;
    for (let y = 0; y < H; y++) {
      const base = ((y / H) * 0.42 + lift) * NL - 0.5;
      const row = (y & 3) << 2, o2 = y * W;
      for (let x = 0; x < W; x++) {
        let v = base + BAYER[row + (x & 3)];
        v = v < 0 ? 0 : v >= NL ? NL - 1 : v | 0;
        buf[o2 + x] = RAMP[v];
      }
    }

    /* 推一帧历史（55ms 一行，34 行 ≈ 1.9 秒的山） */
    if (now - lastPush >= PUSH_MS) {
      lastPush = now;
      const rec = hist.pop();
      rec.set(pos);
      hist.unshift(rec);
    }

    const jy = Math.round(pulse * 2 * power);
    for (let r = NH - 1; r >= 0; r--) {                 // 从最远一行画到最近一行
      const s = 1 / (1 + r * 0.032);                    // 越远越窄
      const yb = yBase - r * rowStep - (r < 6 ? jy : 0);
      const hs = hF * s;
      const row = hist[r];
      const xa = Math.max(0, Math.round(xc - (xc - x0) * s));
      const xb = Math.min(W, Math.round(xc + (x1 - xc) * s));
      const line = r === 0 ? C.wh
                 : r < 4 ? (pulse > 0.5 ? C.wh : C.l1)
                 : r < 12 ? C.l1 : r < 22 ? C.d4 : C.d3;
      let pt = yb - 1;
      for (let x = xa; x < xb; x++) {
        const cu = (x - xc) / s + xc - x0;              // 这一列对应「最前一行」的哪一列
        if (cu < 0 || cu >= cw) continue;
        const f = (cu + 0.5) / bw - 0.5;
        const i = f < 0 ? 0 : f > NB - 1 ? NB - 1 : f | 0;
        const j = i + 1 > NB - 1 ? NB - 1 : i + 1;
        const t = f < 0 ? 0 : f > NB - 1 ? 1 : f - i;
        const h = row[i] + (row[j] - row[i]) * t;
        let top = yb - Math.round(h * hs);
        if (top < 1) top = 1;
        if (top >= yb) { px(x, yb - 1, line); pt = yb - 1; continue; }
        // 山体：最前一行顶上留 3px 亮边（读成「此刻」），其余用 ink 填实挡住后面的行
        const o2 = top * W + x;
        for (let y = top + 1; y < yb; y++) buf[o2 + (y - top - 1) * W] = (r === 0 && y - top <= 3) ? C.d3 : C.ink;
        px(x, top, line);
        if (Math.abs(top - pt) > 1 && x > xa) {         // 相邻列落差大时补竖线，线不能断
          const a = Math.min(top, pt), b = Math.max(top, pt);
          for (let y = a; y <= b; y++) px(x, y, line);
        }
        pt = top;
      }
    }

    drawCut(x0, x1, yTop, yBase, bw);
    drawAxis(x0, x1, cw, yBase, pulse);
    drawZones(x0, x1, cw, yBase);
    drawCorners(x0, x1, yTop, yBase, pulse, down);
  }

  function init(canvas) {
    cv = canvas;
    ctx = cv.getContext("2d", { alpha: false });
    if (!ctx) return false;
    last = performance.now();
    return true;
  }

  /** cw/ch 是 CSS 像素。缓冲按 1/PX 缩小，CSS 尺寸再放大回整数倍，保证像素方块一样大。 */
  function resize(cw, ch) {
    PX = Math.max(2, Math.min(6, Math.round(ch / 300)));
    W = Math.max(160, Math.ceil(cw / PX));
    H = Math.max(90, Math.ceil(ch / PX));
    cv.width = W; cv.height = H;
    cv.style.width = W * PX + "px";
    cv.style.height = H * PX + "px";
    img = ctx.createImageData(W, H);
    buf = new Uint32Array(img.data.buffer);
  }

  /** o: {freq, sr, fft, bass, mid, high, level, pulse, down, sens, power, smooth, inset, bottom} */
  function draw(o) {
    if (!buf) return;
    const now = performance.now();
    const dt = Math.min(0.05, Math.max(0.001, (now - last) / 1000));
    last = now; frame++;

    const freq = o.freq, nb = freq.length;
    const hz = (o.sr || 48000) / (o.fft || 2048);          // 一个 bin 多少赫兹
    const gain = 0.72 + 0.78 * (o.sens == null ? 0.5 : o.sens);
    const power = o.power == null ? 1 : o.power;
    const pulse = Math.max(0, Math.min(1, o.pulse || 0));
    const down = Math.max(0, Math.min(1, o.down || 0));

    /* ---- 布局：左边让开曲库面板，底部让开播放条 ---- */
    const k = 1 - Math.exp(-dt * 12);
    insetS += ((o.inset || 0) - insetS) * k;
    bottomS += ((o.bottom || 0) - bottomS) * k;
    const x0 = Math.round(insetS / PX) + 8;
    const x1 = W - 8;
    const cw = Math.max(64, x1 - x0);
    const yBase = Math.min(H - 30, Math.round(bottomS / PX) - 27);
    const yTop = 60;
    const chartH = Math.max(40, yBase - yTop);
    const bw = cw / NB;

    /* ---- 整首频谱图（v2.6.0）：地图画法不碰弹簧，直接贴缓存好的整张图 ---- */
    if (o.style === "map") {
      lastStyle = "map";
      drawMap(o, x0, yTop, yBase, pulse);
      ctx.putImageData(img, 0, 0);
      return;
    }

    /* ---- 频段取值：对数频率轴 20Hz–20kHz，每段取段内最大 bin ----
     * 映射用软拐点（1-exp），不硬夹：以前硬夹在 1.1，响的曲子整条低频段会顶成一条平顶墙，
     * 形状全没了。软拐点既保住动态，又让每一段都还有高低差。
     * 幅度压在 0.94 / 1.15：响的曲子顶到七成高就停，上面留出三成给网格、峰值点线
     * 和鼓点上跳 —— 频响曲线图要有留白才读得出形状，填满就成了一面墙。 */
    const FR = 1000;                                   // 20Hz × 1000 = 20kHz（耳机频响图的标准量程）
    for (let i = 0; i < NB; i++) {
      const a = 20 * Math.pow(FR, i / NB), b = 20 * Math.pow(FR, (i + 1) / NB);
      let lo = a / hz, hi = b / hz;
      if (hi - lo < 1) { const m = (lo + hi) * 0.5; lo = m - 0.5; hi = m + 0.5; }
      const i0 = Math.max(1, Math.floor(lo)), i1 = Math.min(nb - 1, Math.ceil(hi));
      let m = 0;
      for (let q = i0; q <= i1; q++) if (freq[q] > m) m = freq[q];
      raw[i] = 0.94 * (1 - Math.exp(-1.15 * Math.pow(m / 255, 1.35) * gain));
    }

    /* ---- 低通截止在哪：曲子高频被砍掉的那一刀 ----
     * 不能直接看当前帧 —— 一段安静的间奏就能把「最上面还有信号的频段」拽到很低，
     * 标记会跟着满屏乱跑。所以先取每个频段 20 秒内的峰值，再做一次慢平均。 */
    let live = -1;
    for (let i = 0; i < NB; i++) {
      if (raw[i] > seen[i]) seen[i] = raw[i];
      else seen[i] = Math.max(0, seen[i] - dt * 0.05);
      if (seen[i] > 0.04) live = i;
    }
    if (live >= 0) cutEst = cutEst < 0 ? live : cutEst * 0.97 + live * 0.03;

    /* ---- 弹簧：欠阻尼 + 瞬态冲量，这是「弹」的来源 ---- */
    const K = 230, D = 11 + 18 * (o.smooth == null ? 0.6 : o.smooth);
    for (let i = 0; i < NB; i++) {
      const rise = raw[i] - prev[i];
      if (rise > 0.05) vel[i] += rise * 30 * power;
      if (rise > 0.06) hit[i] = 1;
      else hit[i] = Math.max(0, hit[i] - dt * 5);
      prev[i] = raw[i];
      vel[i] += ((raw[i] - pos[i]) * K - vel[i] * D) * dt;
      pos[i] += vel[i] * dt;
      if (pos[i] < 0) { pos[i] = 0; if (vel[i] < 0) vel[i] = 0; }
      else if (pos[i] > 1.15) { pos[i] = 1.15; if (vel[i] > 0) vel[i] *= 0.25; }
      if (pos[i] > pk[i]) pk[i] = pos[i];
      else pk[i] = Math.max(pos[i], pk[i] - dt * 0.13);
    }

    /* ---- 每一列的曲线高度（频段之间线性插值，曲线才连续） ---- */
    for (let x = 0; x < cw; x++) {
      const f = (x + 0.5) / bw - 0.5;
      const i = f < 0 ? 0 : f > NB - 1 ? NB - 1 : f | 0;
      const j = i + 1 > NB - 1 ? NB - 1 : i + 1;
      const t = f < 0 ? 0 : f > NB - 1 ? 1 : f - i;
      colH[x] = pos[i] + (pos[j] - pos[i]) * t;
    }
    /* 列间 3 抽头平滑：磨掉 1px 的台阶，读成一条连续曲线（频响曲线图本来就是平滑的）。
     * 3 列远小于一个频段的宽度（约 5 列），所以只磨像素毛刺，不会把窄峰抹平。 */
    for (let x = 1; x < cw - 1; x++) colS[x] = (colH[x - 1] + colH[x] * 2 + colH[x + 1]) / 4;
    for (let x = 1; x < cw - 1; x++) colH[x] = colS[x];

    /* ---- 山脉版（v2.4.0）：同一套弹簧、同一条频率轴，只换画法 ---- */
    if (o.style === "ridge") {
      lastStyle = "ridge";
      ridge({ x0, x1, cw, bw, yBase, yTop, chartH, pulse, down, power, now });
      ctx.putImageData(img, 0, 0);
      return;
    }
    lastStyle = "curve";

    /* ---- 1) 背景：竖向抖动渐变，鼓点把整屏抬亮 ---- */
    const NL = RAMP.length;
    const lift = pulse * 0.5 + down * 0.22;
    for (let y = 0; y < H; y++) {
      const base = ((y / H) * 0.5 + lift) * NL - 0.5;
      const row = (y & 3) << 2, o2 = y * W;
      for (let x = 0; x < W; x++) {
        let v = base + BAYER[row + (x & 3)];
        v = v < 0 ? 0 : v >= NL ? NL - 1 : v | 0;
        buf[o2 + x] = RAMP[v];
      }
    }

    /* ---- 2) 网格：三条 dB 参考线 + 对数频率竖线 ----
     * 竖线按对数刻度排（30/50/100/200/500/1K/2K/5K/10K），跟耳机频响曲线图一个读法：
     * 整十倍频（100/1K/10K）用 d3，其余用 d2 —— 网格要看得见才叫网格，太暗就成了噪点。
     * 主体画在网格之后，所以网格只在曲线上方的空白里露出来，不会把曲线搅乱。 */
    for (let g = 1; g <= 3; g++) {
      const y = yBase - Math.round(chartH * g / 4);
      const c = pulse > 0.55 ? C.d3 : C.d2;
      for (let x = x0; x < x1; x += 4) { px(x, y, c); px(x + 1, y, c); }
    }
    const lf = Math.log(FR);
    for (let q = 0; q < GRID.length; q++) {
      const f = GRID[q];
      const x = x0 + Math.round(cw * Math.log(f / 20) / lf);
      if (x <= x0 + 1 || x >= x1 - 1) continue;
      const c = (f === 100 || f === 1000 || f === 10000) ? C.d3 : C.d2;
      for (let y = yTop; y < yBase; y += 4) px(x, y, c);
    }

    /* ---- 3) 曲线主体：越靠近顶边越亮，Bayer 抖动在 4 级里选 ----
     * 渐变只铺在顶边往下 130px 内，再往下是暗的 —— 曲线读成「一条亮脊」，
     * 不是一整面墙；墙会把形状吃掉。 */
    const jy = Math.round(pulse * 2 * power);
    const yB = yBase - jy;
    for (let x = 0; x < cw; x++) {
      const h = colH[x];
      const top = yB - Math.round(h * chartH);
      if (top >= yB - 1) continue;
      const span = yB - top, gd = span < 130 ? span : 130;
      const bias = h * 0.2, col = (x0 + x) & 3;
      // 这一列属于哪个频段、该频段刚被敲得多重 —— 瞬态高亮直接画在主体里，
      // 跟着曲线走；单独画矩形会从斜坡上支棱出去，像贴了块白胶布。
      const f = (x + 0.5) / bw - 0.5;
      const bi = f < 0 ? 0 : f > NB - 1 ? NB - 1 : f | 0;
      const hh = Math.round(hit[bi] * 4);
      for (let y = top + 1; y < yB; y++) {
        const rel = (y - top) / gd;
        let v = ((1 - (rel > 1 ? 1 : rel)) * 0.82 + bias) * 4 - 0.5 + BAYER[((y & 3) << 2) | col];
        v = v < 0 ? 0 : v > 3 ? 3 : v | 0;
        buf[y * W + x0 + x] = (y - top <= hh) ? C.l1 : BODY[v];
      }
    }

    /* ---- 4) 顶边白线 + 上方 3px 抖动光晕 ----
     * 相邻列落差大于 1px 时补竖线，曲线不断。但落差大的时候（曲子低通截止那一刀）
     * 整条都画白会变成一根竖白柱，像渲染出错 —— 所以只有贴着新顶边的 2px 是实的，
     * 再往下按抖动渐稀渐暗（l1→d4→d3），读成一条向下淡出的边。
     * 光晕让白线读成「发光」而不是一根硬线：越往上越稀（l1 六成 / d4 三成 / d3 一成四），
     * 安静的地方不画，否则基线上会留一条鬼影。 */
    const thick = pulse > 0.6 || down > 0.5;
    let pt = 0;
    for (let x = 0; x < cw; x++) {
      const top = yB - Math.round(colH[x] * chartH);
      const yy = top > yB - 1 ? yB - 1 : top;
      if (x > 0 && Math.abs(yy - pt) > 1) {
        const a = Math.min(yy, pt), b = Math.max(yy, pt), up = yy < pt;
        const col = (x0 + x) & 3;
        for (let y = a; y <= b; y++) {
          const k = up ? y - a : b - y;                 // 离新顶边多远
          if (k < 2) px(x0 + x, y, C.wh);
          else if (BAYER[((y & 3) << 2) | col] < (k < 6 ? 0.6 : k < 14 ? 0.35 : 0.16))
            px(x0 + x, y, k < 6 ? C.l1 : k < 14 ? C.d4 : C.d3);
        }
      } else px(x0 + x, yy, C.wh);
      if (thick && yy + 1 < yB) px(x0 + x, yy + 1, C.l1);
      if (colH[x] * chartH >= 4) {
        const col = (x0 + x) & 3;
        for (let g = 1; g <= 3; g++) {
          const y = yy - g;
          if (y < yTop - 8) break;
          const th = g === 1 ? 0.6 : g === 2 ? 0.32 : 0.14;
          if (BAYER[((y & 3) << 2) | col] < th) px(x0 + x, y, g === 1 ? C.l1 : g === 2 ? C.d4 : C.d3);
        }
      }
      pt = yy;
    }

    /* ---- 5) 峰值保持点线（max hold） ---- */
    for (let x = 0; x < cw; x++) {
      if ((x & 3) > 1) continue;
      const f = (x + 0.5) / bw - 0.5;
      const i = f < 0 ? 0 : f > NB - 1 ? NB - 1 : f | 0;
      const y = yB - Math.round(pk[i] * chartH) - 3;
      if (y > yTop - 8) px(x0 + x, y, pk[i] > 0.8 ? C.hot : C.l1);
    }

    /* ---- 5b) 瞬态高亮已并进上面的主体填充（跟着曲线走，不单独贴块） ---- */

    /* ---- 5c) 低通截止标记（虚线 + CUT 字样） ---- */
    drawCut(x0, x1, yTop, yB, bw);

    /* ---- 6) 基线 + 频率刻度（轴是 20Hz–20kHz 对数轴） ---- */
    drawAxis(x0, x1, cw, yB, pulse);

    /* ---- 7) 分区读数：LOW / MID / HIGH 各带一条 10 格电平表 ---- */
    drawZones(x0, x1, cw, yB);

    /* ---- 8) 四角准星：重拍变白 ---- */
    drawCorners(x0, x1, yTop, yB, pulse, down);

    ctx.putImageData(img, 0, 0);
  }

  window.VIZ = {
    init, resize, draw, thumb, tuneMap,
    info: () => ({ W, H, PX, NB, style: lastStyle, rows: NH, lay, ramp: MAPRAMP.length }),
  };
})();

/* DJ Studio Visualizer —— v3.0 哑光监听室风格
 *
 * 视觉原则：哑光暖炭黑基底 + 单一暖琥珀强调色 + 高 DPI 平滑抗锯齿 + 柔和阻尼衰减。
 * 五种模式：
 *   wave   — 极简细线声波（默认，最耐看、不抢眼）
 *   bars   — 监听频谱条（48 段细条 + 缓降峰值点）
 *   vinyl  — 黑胶唱片与微光呼吸环
 *   map    — 整首频谱地图（支持点图跳播）
 *   silent — 静默纯享（关闭动画）
 */
(function () {
  "use strict";

  const NB = 48;
  const F_MIN = 28;
  const F_MAX = 15000;

  let cv = null;
  let ctx = null;
  let W = 1;
  let H = 1;
  let DPR = 1;
  let lastStyle = "wave";
  let lay = null; // 频谱地图布局区域（供点图跳播换算）

  // 平滑状态数组
  const band = new Float32Array(NB);
  const peak = new Float32Array(NB);
  const prev = new Float32Array(NB);
  let phase = 0;
  let discAngle = 0;
  let smoothEnergy = 0;
  let smoothBass = 0;
  let smoothPulse = 0;

  // 频谱地图离屏缓存
  let mapCanvas = null;
  let mapCtx = null;
  let mapKey = "";
  let mapColsDrawn = -1;
  let mapCfg = { gamma: 1.05, floor: 0.04 };

  // 暖炭黑 -> 暗铜 -> 暖琥珀 -> 柔白（256 级查找表，供频谱地图使用）
  const MAP_LUT = (() => {
    const stops = [
      [0.00, 13, 14, 17],
      [0.22, 26, 25, 28],
      [0.48, 84, 59, 36],
      [0.74, 186, 130, 74],
      [0.92, 224, 178, 122],
      [1.00, 240, 236, 226],
    ];
    const lut = new Uint8Array(256 * 3);
    for (let i = 0; i < 256; i++) {
      const t = i / 255;
      let a = stops[0], b = stops[stops.length - 1];
      for (let k = 0; k < stops.length - 1; k++) {
        if (t >= stops[k][0] && t <= stops[k + 1][0]) {
          a = stops[k];
          b = stops[k + 1];
          break;
        }
      }
      const f = b[0] === a[0] ? 0 : (t - a[0]) / (b[0] - a[0]);
      lut[i * 3] = Math.round(a[1] + (b[1] - a[1]) * f);
      lut[i * 3 + 1] = Math.round(a[2] + (b[2] - a[2]) * f);
      lut[i * 3 + 2] = Math.round(a[3] + (b[3] - a[3]) * f);
    }
    return lut;
  })();

  function init(canvas) {
    if (!canvas) return false;
    cv = canvas;
    ctx = cv.getContext("2d", { alpha: true });
    if (!ctx) return false;
    resize(canvas.clientWidth || window.innerWidth, canvas.clientHeight || window.innerHeight);
    return true;
  }

  function resize(w, h) {
    if (!cv || !ctx) return;
    W = Math.max(1, Math.round(w));
    H = Math.max(1, Math.round(h));
    DPR = Math.min(window.devicePixelRatio || 1, 2);
    cv.width = Math.round(W * DPR);
    cv.height = Math.round(H * DPR);
    cv.style.width = W + "px";
    cv.style.height = H + "px";
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
  }

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function extractBands(freq, sr, fft, sens, power, smooth, dt) {
    const hasFreq = freq && freq.length > 0;
    const nyq = (sr || 48000) / 2;
    const nBins = hasFreq ? freq.length : 1024;
    const df = nyq / nBins;
    const sm = clamp(smooth == null ? 0.78 : smooth, 0.2, 0.96);
    const atkRate = 1 - Math.exp(-dt * (16 - sm * 10));
    const relRate = 1 - Math.exp(-dt * (5.5 - sm * 3.8));
    const pkDecay = dt * (0.28 - sm * 0.14);
    const gain = (sens == null ? 1.15 : sens) * (0.55 + (power == null ? 1.0 : power) * 0.45);

    let sum = 0;
    let bassSum = 0;
    const logMin = Math.log(F_MIN);
    const logSpan = Math.log(F_MAX / F_MIN);

    for (let i = 0; i < NB; i++) {
      let target = 0;
      if (hasFreq) {
        const f0 = Math.exp(logMin + (i / NB) * logSpan);
        const f1 = Math.exp(logMin + ((i + 1) / NB) * logSpan);
        const b0 = clamp(Math.floor(f0 / df), 0, nBins - 1);
        const b1 = clamp(Math.max(b0, Math.floor(f1 / df)), 0, nBins - 1);
        let acc = 0;
        let mx = 0;
        for (let b = b0; b <= b1; b++) {
          const val = freq[b] / 255;
          acc += val;
          if (val > mx) mx = val;
        }
        const avg = acc / (b1 - b0 + 1);
        const raw = avg * 0.55 + mx * 0.45;
        // 轻微柔和压缩，避免高频过尖、低频爆顶
        target = Math.pow(clamp(raw * gain, 0, 1.35), 1.15);
        target = clamp(target, 0, 1);
      }

      const cur = band[i];
      const rate = target > cur ? atkRate : relRate;
      const next = cur + (target - cur) * rate;
      prev[i] = cur;
      band[i] = next;

      if (next > peak[i]) peak[i] = next;
      else peak[i] = Math.max(0, peak[i] - pkDecay);

      sum += next;
      if (i < 10) bassSum += next;
    }

    // 空间微平滑：让相邻频段过渡自然，不锯齿
    for (let i = 1; i < NB - 1; i++) {
      band[i] = band[i - 1] * 0.12 + band[i] * 0.76 + band[i + 1] * 0.12;
    }

    const avgE = sum / NB;
    const avgB = bassSum / 10;
    smoothEnergy += (avgE - smoothEnergy) * (1 - Math.exp(-dt * 4.5));
    smoothBass += (avgB - smoothBass) * (1 - Math.exp(-dt * 6.0));
  }

  function drawStageGround(cx, cy, radius) {
    // 哑光暖炭黑基底 + 极克制的微暖中心晕光
    ctx.fillStyle = "#0d0e11";
    ctx.fillRect(0, 0, W, H);

    const glowAlpha = 0.045 + smoothEnergy * 0.065 + smoothPulse * 0.03;
    const g = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius);
    g.addColorStop(0, "rgba(212, 154, 90, " + glowAlpha.toFixed(4) + ")");
    g.addColorStop(0.55, "rgba(38, 34, 30, 0.08)");
    g.addColorStop(1, "rgba(13, 14, 17, 0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, W, H);
  }

  /* ---------- 模式 1：极简细线声波（默认） ---------- */
  function drawWave(area) {
    const { x, y, w, h } = area;
    const cy = y + h * 0.54;
    const ampBase = Math.min(h * 0.28, 130);

    // 中轴参考细线
    ctx.save();
    ctx.strokeStyle = "rgba(236, 235, 230, 0.06)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, cy);
    ctx.lineTo(x + w, cy);
    ctx.stroke();

    const layers = [
      { color: "rgba(212, 154, 90, 0.16)", width: 1.0, scale: 0.65, speed: 0.55, offset: 1.9, fill: false },
      { color: "rgba(236, 235, 230, 0.34)", width: 1.2, scale: 0.85, speed: 0.82, offset: 0.8, fill: false },
      { color: "rgba(212, 154, 90, 0.92)", width: 1.75, scale: 1.0, speed: 1.0, offset: 0.0, fill: true },
    ];

    const ptsCount = 96;
    for (const L of layers) {
      const pts = new Array(ptsCount + 1);
      for (let i = 0; i <= ptsCount; i++) {
        const u = i / ptsCount;
        // 两端自然收拢的汉宁窗包络
        const win = Math.sin(u * Math.PI);
        const env = Math.pow(win, 1.35);

        // 对称映射到频段：中心低频沉稳，两侧中高频舒展
        const sym = Math.abs(u - 0.5) * 2;
        const bi = clamp(Math.floor(sym * (NB - 1)), 0, NB - 1);
        const bVal = band[bi];

        // 柔和呼吸正弦 + 频段调制
        const breath =
          Math.sin(u * Math.PI * 3.0 + phase * L.speed + L.offset) * 0.55 +
          Math.sin(u * Math.PI * 6.0 - phase * L.speed * 0.7 + L.offset * 1.4) * 0.25 +
          Math.cos(u * Math.PI * 1.5 + phase * 0.4) * 0.2;

        const idleAmp = 8 + smoothEnergy * 10;
        const activeAmp = bVal * ampBase * (0.72 + smoothPulse * 0.18);
        const dy = breath * (idleAmp + activeAmp) * env * L.scale;
        pts[i] = [x + u * w, cy + dy];
      }

      // 主线条下方极浅暖琥珀垂影
      if (L.fill) {
        const grad = ctx.createLinearGradient(0, cy - ampBase * 0.6, 0, cy + ampBase * 0.85);
        grad.addColorStop(0, "rgba(212, 154, 90, 0.10)");
        grad.addColorStop(0.5, "rgba(212, 154, 90, 0.03)");
        grad.addColorStop(1, "rgba(212, 154, 90, 0)");
        ctx.beginPath();
        ctx.moveTo(pts[0][0], cy);
        for (let i = 0; i < pts.length - 1; i++) {
          const mx = (pts[i][0] + pts[i + 1][0]) * 0.5;
          const my = (pts[i][1] + pts[i + 1][1]) * 0.5;
          ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
        }
        ctx.lineTo(pts[pts.length - 1][0], cy);
        ctx.closePath();
        ctx.fillStyle = grad;
        ctx.fill();
      }

      ctx.beginPath();
      ctx.moveTo(pts[0][0], pts[0][1]);
      for (let i = 1; i < pts.length - 1; i++) {
        const mx = (pts[i][0] + pts[i + 1][0]) * 0.5;
        const my = (pts[i][1] + pts[i + 1][1]) * 0.5;
        ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
      }
      ctx.lineTo(pts[pts.length - 1][0], pts[pts.length - 1][1]);
      ctx.strokeStyle = L.color;
      ctx.lineWidth = L.width;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.stroke();
    }
    ctx.restore();
  }

  /* ---------- 模式 2：监听频谱条 ---------- */
  function drawBars(area) {
    const { x, y, w, h } = area;
    const baseY = y + h * 0.78;
    const maxH = Math.min(h * 0.54, 280);
    const step = w / NB;
    const barW = clamp(step * 0.48, 2, 10);

    ctx.save();
    // 极简基线
    ctx.strokeStyle = "rgba(236, 235, 230, 0.10)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, baseY + 0.5);
    ctx.lineTo(x + w, baseY + 0.5);
    ctx.stroke();

    for (let i = 0; i < NB; i++) {
      const idle = 0.025 + 0.015 * Math.sin(phase * 1.1 + i * 0.28);
      const val = Math.max(idle, band[i]);
      const bh = Math.max(2, val * maxH);
      const bx = x + i * step + (step - barW) * 0.5;
      const by = baseY - bh;

      const grad = ctx.createLinearGradient(0, baseY, 0, by);
      grad.addColorStop(0, "rgba(212, 154, 90, 0.18)");
      grad.addColorStop(0.7, "rgba(212, 154, 90, 0.78)");
      grad.addColorStop(1, "rgba(236, 235, 230, 0.90)");
      ctx.fillStyle = grad;

      const r = Math.min(barW * 0.5, 3);
      ctx.beginPath();
      ctx.roundRect(bx, by, barW, bh, [r, r, 0, 0]);
      ctx.fill();

      // 缓降峰值细点
      const pkH = peak[i] * maxH;
      if (pkH > bh + 3) {
        ctx.fillStyle = "rgba(236, 235, 230, 0.45)";
        ctx.fillRect(bx, baseY - pkH - 2, barW, 1.5);
      }
    }

    // 柔和频率参考刻度（仅 5 个点，不喧宾夺主）
    const ticks = [
      { f: 60, label: "60Hz" },
      { f: 250, label: "250Hz" },
      { f: 1000, label: "1kHz" },
      { f: 4000, label: "4kHz" },
      { f: 12000, label: "12kHz" },
    ];
    const logMin = Math.log(F_MIN);
    const logSpan = Math.log(F_MAX / F_MIN);
    ctx.font = '10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
    ctx.fillStyle = "rgba(154, 152, 144, 0.55)";
    ctx.textAlign = "center";
    for (const tk of ticks) {
      const u = (Math.log(tk.f) - logMin) / logSpan;
      if (u < 0.04 || u > 0.96) continue;
      const tx = x + u * w;
      ctx.fillText(tk.label, tx, baseY + 18);
    }
    ctx.restore();
  }

  /* ---------- 模式 3：黑胶唱片与微光呼吸环 ---------- */
  function drawVinyl(area) {
    const { x, y, w, h } = area;
    const cx = x + w * 0.5;
    const cy = y + h * 0.52;
    const R = Math.min(w * 0.34, h * 0.36, 168);

    ctx.save();

    // 外圈呼吸声波环（柔和响应低中频）
    const ringR = R + 16 + smoothBass * 14 + Math.sin(phase * 1.1) * 2.5;
    ctx.beginPath();
    const segs = 96;
    for (let i = 0; i <= segs; i++) {
      const a = (i / segs) * Math.PI * 2;
      const bi = Math.floor((Math.abs(Math.sin(a * 2)) * 0.75 + 0.1) * (NB - 1));
      const bump = band[bi] * 14 + Math.sin(a * 3 + phase) * 2;
      const rr = ringR + bump;
      const px = cx + Math.cos(a) * rr;
      const py = cy + Math.sin(a) * rr;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.strokeStyle = "rgba(212, 154, 90, " + (0.28 + smoothEnergy * 0.35).toFixed(3) + ")";
    ctx.lineWidth = 1.25;
    ctx.stroke();

    // 第二层更克制的外晕细环
    ctx.beginPath();
    ctx.arc(cx, cy, ringR + 12 + smoothPulse * 6, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(236, 235, 230, 0.06)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // 唱片本体（哑光黑胶）
    ctx.translate(cx, cy);
    ctx.rotate(discAngle);

    const discGrad = ctx.createRadialGradient(0, 0, R * 0.25, 0, 0, R);
    discGrad.addColorStop(0, "#191b20");
    discGrad.addColorStop(0.55, "#111317");
    discGrad.addColorStop(0.95, "#16181e");
    discGrad.addColorStop(1, "#22252d");
    ctx.beginPath();
    ctx.arc(0, 0, R, 0, Math.PI * 2);
    ctx.fillStyle = discGrad;
    ctx.fill();
    ctx.strokeStyle = "rgba(255, 250, 240, 0.09)";
    ctx.lineWidth = 1;
    ctx.stroke();

    // 细腻同心纹路
    for (let r = R * 0.42; r < R * 0.94; r += 5.5) {
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(255, 250, 240, 0.032)";
      ctx.lineWidth = 0.8;
      ctx.stroke();
    }

    // 极轻的对角高光扇区（模拟监听室顶灯反光）
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, R * 0.96, -0.55, -0.15);
    ctx.closePath();
    ctx.fillStyle = "rgba(255, 250, 240, 0.028)";
    ctx.fill();

    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, R * 0.96, Math.PI - 0.55, Math.PI - 0.15);
    ctx.closePath();
    ctx.fill();

    // 中心纸标与黄铜细环
    const lblR = R * 0.34;
    ctx.beginPath();
    ctx.arc(0, 0, lblR, 0, Math.PI * 2);
    ctx.fillStyle = "#1c1a17";
    ctx.fill();
    ctx.strokeStyle = "rgba(212, 154, 90, 0.55)";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    // 旋转参考刻度点
    ctx.beginPath();
    ctx.arc(lblR * 0.62, 0, 2.2, 0, Math.PI * 2);
    ctx.fillStyle = "rgba(212, 154, 90, 0.85)";
    ctx.fill();

    // 中心主轴
    ctx.beginPath();
    ctx.arc(0, 0, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = "#d49a5a";
    ctx.fill();
    ctx.beginPath();
    ctx.arc(0, 0, 2, 0, Math.PI * 2);
    ctx.fillStyle = "#0d0e11";
    ctx.fill();

    ctx.restore();
  }

  /* ---------- 模式 4：整首频谱地图（支持点击跳播） ---------- */
  function ensureMapBitmap(map) {
    if (!map || !map.data || !map.cols || !map.nb) return null;
    const key = (map.bvid || "") + ":" + map.cols + ":" + map.nb;
    if (mapKey !== key) {
      mapCanvas = document.createElement("canvas");
      mapCanvas.width = map.cols;
      mapCanvas.height = map.nb;
      mapCtx = mapCanvas.getContext("2d");
      mapKey = key;
      mapColsDrawn = -1;
    }
    const ready = map.done ? map.cols : (map.filled || 0);
    if (ready === mapColsDrawn) return mapCanvas;

    const img = mapCtx.createImageData(map.cols, map.nb);
    const d = img.data;
    const src = map.data;
    const nb = map.nb;
    const cols = map.cols;
    for (let x = 0; x < cols; x++) {
      for (let b = 0; b < nb; b++) {
        const raw = src[x * nb + b] / 255;
        let v = raw <= mapCfg.floor ? 0 : (raw - mapCfg.floor) / (1 - mapCfg.floor);
        v = Math.pow(clamp(v, 0, 1), mapCfg.gamma);
        const li = Math.min(255, Math.floor(v * 255)) * 3;
        const y = nb - 1 - b;
        const idx = (y * cols + x) * 4;
        d[idx] = MAP_LUT[li];
        d[idx + 1] = MAP_LUT[li + 1];
        d[idx + 2] = MAP_LUT[li + 2];
        d[idx + 3] = 255;
      }
    }
    mapCtx.putImageData(img, 0, 0);
    mapColsDrawn = ready;
    return mapCanvas;
  }

  function fmtMin(sec) {
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return m + ":" + (s < 10 ? "0" + s : s);
  }

  function drawMap(area, map, t, dur) {
    const { x, y, w, h } = area;
    const mx = Math.round(x + 8);
    const my = Math.round(y + h * 0.16);
    const mw = Math.max(40, Math.round(w - 16));
    const mh = Math.max(60, Math.round(h * 0.64));
    lay = { x0: mx, x1: mx + mw, y0: my, y1: my + mh, cw: mw, ch: mh };

    ctx.save();
    // 地图容器底框
    ctx.fillStyle = "#111318";
    ctx.strokeStyle = "rgba(255, 250, 240, 0.08)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.roundRect(mx, my, mw, mh, 8);
    ctx.fill();
    ctx.stroke();

    ctx.save();
    ctx.beginPath();
    ctx.roundRect(mx + 1, my + 1, mw - 2, mh - 2, 7);
    ctx.clip();

    const bmp = ensureMapBitmap(map);
    if (bmp) {
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(bmp, mx, my, mw, mh);
    } else {
      // 地图尚未生成完成时的优雅提示
      ctx.fillStyle = "rgba(154, 152, 144, 0.5)";
      ctx.font = '12px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
      ctx.textAlign = "center";
      const pct = map && map.cols ? Math.round(((map.filled || 0) / map.cols) * 100) : 0;
      ctx.fillText(pct > 0 ? "正在绘制整首频谱地图 · " + pct + "%" : "点击播放后自动绘制整首频谱地图", mx + mw / 2, my + mh / 2);
    }

    // 播放头
    if (dur > 0 && t >= 0) {
      const frac = clamp(t / dur, 0, 1);
      const px = mx + frac * mw;
      ctx.fillStyle = "rgba(212, 154, 90, 0.08)";
      ctx.fillRect(mx, my, px - mx, mh);
      ctx.strokeStyle = "#d49a5a";
      ctx.lineWidth = 1.5;
      ctx.beginPath();
      ctx.moveTo(px, my);
      ctx.lineTo(px, my + mh);
      ctx.stroke();
    }
    ctx.restore();

    // 简洁时间刻度
    if (dur > 0) {
      const stepSec = dur > 1800 ? 300 : dur > 600 ? 120 : 60;
      ctx.font = '10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
      ctx.fillStyle = "rgba(154, 152, 144, 0.55)";
      ctx.textAlign = "center";
      for (let s = 0; s <= dur; s += stepSec) {
        const u = s / dur;
        const tx = mx + u * mw;
        if (tx < mx + 18 || tx > mx + mw - 18) continue;
        ctx.fillText(fmtMin(s), tx, my + mh + 18);
      }
    }
    ctx.restore();
  }

  function draw(opts) {
    if (!ctx) return;
    const o = opts || {};
    const dt = clamp(o.dt || 0.016, 0.001, 0.08);
    const style = o.style || "wave";
    lastStyle = style;

    // 兼容旧版样式名映射
    const mode = style === "curve" ? "wave" : style === "ridge" ? "bars" : style;

    const p = clamp(o.pulse || 0, 0, 1);
    smoothPulse += (p - smoothPulse) * (1 - Math.exp(-dt * 7));

    if (mode !== "silent") {
      extractBands(o.freq, o.sr, o.fft, o.sens, o.power, o.smooth, dt);
      const speed = 0.65 + smoothEnergy * 1.1;
      phase += dt * speed;
      if (o.playing !== false && smoothEnergy > 0.015) {
        discAngle += dt * 0.55;
      } else {
        discAngle += dt * 0.08;
      }
    }

    const leftPad = Math.max(24, (o.inset || 0) + 36);
    const rightPad = 36;
    const topPad = 148;
    const bottomPad = Math.max(96, (o.bottom || 80) + 28);
    const area = {
      x: leftPad,
      y: topPad,
      w: Math.max(120, W - leftPad - rightPad),
      h: Math.max(140, H - topPad - bottomPad),
    };

    const cx = area.x + area.w * 0.5;
    const cy = area.y + area.h * 0.52;
    drawStageGround(cx, cy, Math.max(area.w, area.h) * 0.72);

    lay = null;
    if (mode === "silent") return;
    if (mode === "bars") drawBars(area);
    else if (mode === "vinyl") drawVinyl(area);
    else if (mode === "map") drawMap(area, o.map, o.t || 0, o.dur || 0);
    else drawWave(area);
  }

  function thumb(canvas, map, frac) {
    if (!canvas) return;
    const c = canvas.getContext("2d");
    if (!c) return;
    const w = canvas.width;
    const h = canvas.height;
    c.clearRect(0, 0, w, h);
    if (!map || !map.data) return;
    const bmp = ensureMapBitmap(map);
    if (bmp) {
      c.drawImage(bmp, 0, 0, w, h);
      if (frac > 0 && frac <= 1) {
        c.fillStyle = "#d49a5a";
        c.fillRect(Math.round(frac * w), 0, 1.5, h);
      }
    }
  }

  function tuneMap(o) {
    if (!o) return;
    if (typeof o.gamma === "number") mapCfg.gamma = o.gamma;
    if (typeof o.floor === "number") mapCfg.floor = o.floor;
    mapColsDrawn = -1;
  }

  window.VIZ = {
    init,
    resize,
    draw,
    thumb,
    tuneMap,
    info: () => ({ W, H, PX: 1, NB, style: lastStyle, rows: 1, lay, ramp: 256 }),
  };
})();

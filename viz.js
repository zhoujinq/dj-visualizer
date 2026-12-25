/* DJ Cyber Cockpit Visualizer —— v4.0 冷静高级赛博朋克音律舱
 *
 * 视觉纪律：90% 深空黑曜石留黑 + 10% 锐利冰青信号光 (#38f2ff) + 峰值绯橙 (#ff5c39)。
 * 高 DPI 抗锯齿 + 解析式弹簧阻尼衰减，待机态亦有精密缓慢呼吸的雕塑感。
 * 五种模式：
 *   halo    — 星环反应堆（默认：多层精密同心仪表环 + 径向频谱光丝 + 旋转瞄准弧）
 *   horizon — 全息声海（3D 透视感多层发光地形声波带 + 远景坐标地平线）
 *   matrix  — 精密矩阵（刀锋级分段 LED 频谱柱 + 重力峰值保持点）
 *   vinyl   — 全息黑胶（精密加工赛博唱盘 + 激光刻度环 + 几何唱臂遥测）
 *   stealth — 静默舱（极简深空微光呼吸，零干扰专注听歌）
 */
(function () {
  "use strict";

  const NB = 64;
  const F_MIN = 28;
  const F_MAX = 15500;

  let cv = null;
  let ctx = null;
  let W = 1;
  let H = 1;
  let DPR = 1;
  let lastStyle = "halo";
  let lay = null;

  // 弹簧阻尼频段状态
  const band = new Float32Array(NB);
  const vel = new Float32Array(NB);
  const peak = new Float32Array(NB);
  // 全息声海历史缓冲（10 层纵深）
  const HIST_N = 10;
  const hist = Array.from({ length: HIST_N }, () => new Float32Array(NB));
  let histAccum = 0;

  let phase = 0;
  let rotA = 0;
  let rotB = 0;
  let discAngle = 0;
  let smoothEnergy = 0;
  let smoothBass = 0;
  let smoothHigh = 0;
  let smoothPulse = 0;

  // 外部演示/实测频谱注入钩子（默认 null，不影响真实播放）
  let demoFreq = null;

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

  function extractBands(freq, sr, sens, power, smooth, dt, playing) {
    const src = demoFreq || freq;
    const hasLive = !!(src && src.length > 0 && (demoFreq || playing));
    const nyq = (sr || 48000) / 2;
    const nBins = hasLive ? src.length : 1024;
    const df = nyq / nBins;
    const sm = clamp(smooth == null ? 0.76 : smooth, 0.2, 0.95);
    // 弹簧阻尼参数：平滑值越高阻尼越柔
    const stiffness = 115 - sm * 68;
    const damping = 14 - sm * 4.5;
    const pkDecay = dt * (0.34 - sm * 0.16);
    const gain = (sens == null ? 1.18 : sens) * (0.58 + (power == null ? 1.0 : power) * 0.45);

    let sum = 0;
    let bassSum = 0;
    let highSum = 0;
    const logMin = Math.log(F_MIN);
    const logSpan = Math.log(F_MAX / F_MIN);

    for (let i = 0; i < NB; i++) {
      let target = 0;
      if (hasLive) {
        const f0 = Math.exp(logMin + (i / NB) * logSpan);
        const f1 = Math.exp(logMin + ((i + 1) / NB) * logSpan);
        const b0 = clamp(Math.floor(f0 / df), 0, nBins - 1);
        const b1 = clamp(Math.max(b0, Math.floor(f1 / df)), 0, nBins - 1);
        let acc = 0;
        let mx = 0;
        for (let b = b0; b <= b1; b++) {
          const v = src[b] / 255;
          acc += v;
          if (v > mx) mx = v;
        }
        const raw = (acc / (b1 - b0 + 1)) * 0.52 + mx * 0.48;
        target = clamp(Math.pow(clamp(raw * gain, 0, 1.35), 1.12), 0, 1);
      } else {
        // 待机态：极其精致的缓动星波呼吸（绝非死线，也绝不躁动）
        const u = i / NB;
        const w1 = 0.5 + 0.5 * Math.sin(u * Math.PI * 4 + phase * 0.9);
        const w2 = 0.5 + 0.5 * Math.cos(u * Math.PI * 8 - phase * 0.55);
        const w3 = 0.5 + 0.5 * Math.sin(u * Math.PI * 2 + phase * 0.35);
        target = 0.065 + (w1 * 0.075 + w2 * 0.045 + w3 * 0.035);
      }

      // 二阶弹簧积分（保留速度，手感丝滑有弹性）
      const force = (target - band[i]) * stiffness - vel[i] * damping;
      vel[i] += force * dt;
      band[i] = clamp(band[i] + vel[i] * dt, 0, 1);

      if (band[i] > peak[i]) peak[i] = band[i];
      else peak[i] = Math.max(0, peak[i] - pkDecay);

      sum += band[i];
      if (i < 14) bassSum += band[i];
      if (i >= NB - 16) highSum += band[i];
    }

    // 轻微空间平滑，让曲线顺滑但不糊
    for (let i = 1; i < NB - 1; i++) {
      band[i] = band[i - 1] * 0.1 + band[i] * 0.8 + band[i + 1] * 0.1;
    }

    const avgE = sum / NB;
    const avgB = bassSum / 14;
    const avgH = highSum / 16;
    smoothEnergy += (avgE - smoothEnergy) * (1 - Math.exp(-dt * 5.2));
    smoothBass += (avgB - smoothBass) * (1 - Math.exp(-dt * 6.8));
    smoothHigh += (avgH - smoothHigh) * (1 - Math.exp(-dt * 6.0));

    // 推进声海历史帧（约每秒 14 层）
    histAccum += dt;
    if (histAccum >= 0.07) {
      histAccum = 0;
      for (let k = HIST_N - 1; k > 0; k--) {
        hist[k].set(hist[k - 1]);
      }
      hist[0].set(band);
    }
  }

  /* ---------- 深空黑曜石背景 + 极克制工业 HUD 坐标刻度 ---------- */
  function drawStageGround(cx, cy, area) {
    // 1) 深空基底纵深渐变
    const bg = ctx.createLinearGradient(0, 0, 0, H);
    bg.addColorStop(0, "#04060b");
    bg.addColorStop(0.55, "#070b13");
    bg.addColorStop(1, "#04060a");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // 2) 中心体积光晕（随低频呼吸，绝不刺眼）
    const glowR = Math.max(area.w, area.h) * 0.62;
    const glowA = 0.055 + smoothBass * 0.095 + smoothPulse * 0.04;
    const rg = ctx.createRadialGradient(cx, cy, 0, cx, cy, glowR);
    rg.addColorStop(0, "rgba(56, 242, 255, " + glowA.toFixed(4) + ")");
    rg.addColorStop(0.38, "rgba(18, 62, 98, " + (glowA * 0.65).toFixed(4) + ")");
    rg.addColorStop(0.72, "rgba(8, 16, 30, 0.08)");
    rg.addColorStop(1, "rgba(4, 6, 11, 0)");
    ctx.fillStyle = rg;
    ctx.fillRect(0, 0, W, H);

    // 3) 极淡工业三分参考线与四角精密准星（借鉴 YHMX / 鹰角克制 HUD）
    ctx.save();
    ctx.strokeStyle = "rgba(190, 224, 245, 0.032)";
    ctx.lineWidth = 1;
    // 中央细十字（仅在光环外淡淡可见）
    ctx.beginPath();
    ctx.moveTo(area.x + 12, Math.round(cy) + 0.5);
    ctx.lineTo(area.x + area.w - 12, Math.round(cy) + 0.5);
    ctx.moveTo(Math.round(cx) + 0.5, area.y + 12);
    ctx.lineTo(Math.round(cx) + 0.5, area.y + area.h - 12);
    ctx.stroke();

    // 四角 L 形精密框线
    const bx0 = area.x + 10;
    const by0 = area.y + 10;
    const bx1 = area.x + area.w - 10;
    const by1 = area.y + area.h - 10;
    const arm = 14;
    ctx.strokeStyle = "rgba(56, 242, 255, 0.22)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    // TL
    ctx.moveTo(bx0, by0 + arm); ctx.lineTo(bx0, by0); ctx.lineTo(bx0 + arm, by0);
    // TR
    ctx.moveTo(bx1 - arm, by0); ctx.lineTo(bx1, by0); ctx.lineTo(bx1, by0 + arm);
    // BL
    ctx.moveTo(bx0, by1 - arm); ctx.lineTo(bx0, by1); ctx.lineTo(bx0 + arm, by1);
    // BR
    ctx.moveTo(bx1 - arm, by1); ctx.lineTo(bx1, by1); ctx.lineTo(bx1, by1 - arm);
    ctx.stroke();

    // 右上/右下极细遥测标签（大屏显示，移动端保持极简）
    if (area.w > 460) {
      ctx.font = '9.5px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
      ctx.fillStyle = "rgba(158, 188, 214, 0.48)";
      ctx.textAlign = "right";
      const db = Math.round(-48 + smoothEnergy * 48);
      ctx.fillText("CH.64 // " + (db >= 0 ? "+" : "") + db + " dBFS", bx1 - 6, by0 + 11);
      ctx.fillText("SYNC " + (smoothBass > 0.28 ? "LOCKED" : "STANDBY"), bx1 - 6, by1 - 6);
    }
    ctx.restore();
  }

  /* ---------- 模式 1：星环反应堆 / HALO（默认主视觉） ---------- */
  function drawHalo(area) {
    const cx = area.x + area.w * 0.5;
    const cy = area.y + area.h * 0.51;
    const baseR = clamp(Math.min(area.w, area.h) * 0.275, 86, 176);
    const maxRay = baseR * 0.62;

    ctx.save();

    // 1) 最外圈精密机械刻度环（72 道微刻度 + 4 方位角度标）
    const tickR0 = baseR + maxRay * 0.68 + 14;
    ctx.save();
    ctx.translate(cx, cy);
    for (let i = 0; i < 72; i++) {
      const a = (i / 72) * Math.PI * 2 - Math.PI / 2;
      const major = i % 6 === 0;
      const len = major ? 8 : 3.5;
      const c = Math.cos(a), s = Math.sin(a);
      ctx.beginPath();
      ctx.moveTo(c * tickR0, s * tickR0);
      ctx.lineTo(c * (tickR0 + len), s * (tickR0 + len));
      ctx.strokeStyle = major ? "rgba(56, 242, 255, 0.34)" : "rgba(190, 224, 245, 0.11)";
      ctx.lineWidth = major ? 1.2 : 0.8;
      ctx.stroke();
    }

    // 反向缓转的外层分段瞄准弧
    ctx.rotate(rotA);
    ctx.strokeStyle = "rgba(56, 242, 255, 0.28)";
    ctx.lineWidth = 1.2;
    for (let k = 0; k < 3; k++) {
      const start = k * ((Math.PI * 2) / 3) + 0.18;
      ctx.beginPath();
      ctx.arc(0, 0, tickR0 - 6, start, start + 0.72);
      ctx.stroke();
    }
    ctx.restore();


    // 3) 径向频谱包络闭合光膜（雕塑体积感核心）
    const tipPts = new Array(NB);
    for (let i = 0; i < NB; i++) {
      // 对称映射：让左右星环视觉平衡且富于张力
      const bi = i < NB / 2 ? i * 2 : (NB - 1 - i) * 2 + 1;
      const val = band[clamp(bi, 0, NB - 1)];
      const a = (i / NB) * Math.PI * 2 - Math.PI / 2;
      const r = baseR + 4 + val * maxRay * (0.88 + smoothPulse * 0.18);
      tipPts[i] = [cx + Math.cos(a) * r, cy + Math.sin(a) * r, val, a, r];
    }

    ctx.beginPath();
    for (let i = 0; i < NB; i++) {
      const p0 = tipPts[i];
      const p1 = tipPts[(i + 1) % NB];
      const mx = (p0[0] + p1[0]) * 0.5;
      const my = (p0[1] + p1[1]) * 0.5;
      if (i === 0) ctx.moveTo(mx, my);
      else ctx.quadraticCurveTo(p0[0], p0[1], mx, my);
    }
    ctx.closePath();
    const haloFill = ctx.createRadialGradient(cx, cy, baseR * 0.85, cx, cy, baseR + maxRay);
    haloFill.addColorStop(0, "rgba(56, 242, 255, 0.02)");
    haloFill.addColorStop(0.55, "rgba(56, 242, 255, 0.09)");
    haloFill.addColorStop(1, "rgba(238, 244, 251, 0.03)");
    ctx.fillStyle = haloFill;
    ctx.fill();
    ctx.strokeStyle = "rgba(56, 242, 255, 0.42)";
    ctx.lineWidth = 1.1;
    ctx.stroke();

    // 4) 64 根精密径向频率光丝（峰值触顶闪绯橙 #ff5c39）
    for (let i = 0; i < NB; i++) {
      const [, , val, a, rOut] = tipPts[i];
      const rIn = baseR - 3 - val * 12;
      const c = Math.cos(a), s = Math.sin(a);
      const hot = val > 0.72;

      const grad = ctx.createLinearGradient(cx + c * rIn, cy + s * rIn, cx + c * rOut, cy + s * rOut);
      grad.addColorStop(0, "rgba(56, 242, 255, 0.14)");
      grad.addColorStop(0.62, hot ? "rgba(56, 242, 255, 0.88)" : "rgba(56, 242, 255, 0.72)");
      grad.addColorStop(1, hot ? "#ff5c39" : "#eef4fb");

      ctx.beginPath();
      ctx.moveTo(cx + c * rIn, cy + s * rIn);
      ctx.lineTo(cx + c * rOut, cy + s * rOut);
      ctx.strokeStyle = grad;
      ctx.lineWidth = hot ? 2.1 : 1.5;
      ctx.lineCap = "round";
      ctx.stroke();

      // 峰值微光点
      const bi = i < NB / 2 ? i * 2 : (NB - 1 - i) * 2 + 1;
      const pk = peak[clamp(bi, 0, NB - 1)];
      if (pk > val + 0.05 && pk > 0.18) {
        const rPk = baseR + 6 + pk * maxRay;
        ctx.fillStyle = pk > 0.72 ? "rgba(255, 92, 57, 0.85)" : "rgba(238, 244, 251, 0.55)";
        ctx.beginPath();
        ctx.arc(cx + c * rPk, cy + s * rPk, 1.3, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // 5) 核心反应堆哑光内环 + 呼吸核心
    const coreR = baseR * 0.58;
    const coreGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, coreR);
    coreGrad.addColorStop(0, "rgba(18, 36, 54, " + (0.34 + smoothBass * 0.28).toFixed(3) + ")");
    coreGrad.addColorStop(0.75, "rgba(6, 10, 18, 0.88)");
    coreGrad.addColorStop(1, "rgba(4, 6, 11, 0.96)");
    ctx.beginPath();
    ctx.arc(cx, cy, baseR - 2, 0, Math.PI * 2);
    ctx.fillStyle = coreGrad;
    ctx.fill();
    ctx.strokeStyle = "rgba(56, 242, 255, 0.36)";
    ctx.lineWidth = 1.25;
    ctx.stroke();

    // 内腔反向旋转精密轨道环 + 双色信号卫星点
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-rotB);
    const orbitR = baseR * 0.78;
    ctx.strokeStyle = "rgba(56, 242, 255, 0.16)";
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 7]);
    ctx.beginPath();
    ctx.arc(0, 0, orbitR, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.strokeStyle = "rgba(56, 242, 255, 0.44)";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.arc(0, 0, orbitR, -0.35, 0.35);
    ctx.stroke();
    ctx.fillStyle = "#38f2ff";
    ctx.beginPath();
    ctx.arc(orbitR, 0, 2.4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ff5c39";
    ctx.beginPath();
    ctx.arc(-orbitR, 0, 2.2, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // 内核精密能量环
    const innerR = coreR * (0.68 + smoothBass * 0.12);
    ctx.beginPath();
    ctx.arc(cx, cy, innerR, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(56, 242, 255, " + (0.18 + smoothEnergy * 0.35).toFixed(3) + ")";
    ctx.lineWidth = 1;
    ctx.stroke();

    // 内核中心遥测标识（极简、克制）
    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(238, 244, 251, 0.82)";
    ctx.font = '600 11px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    ctx.fillText("HALO // 04", cx, cy - 3);
    ctx.fillStyle = "rgba(56, 242, 255, 0.68)";
    ctx.font = '9.5px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    const pct = Math.min(100, Math.round(smoothEnergy * 135));
    ctx.fillText("FLUX " + String(pct).padStart(3, "0") + "%", cx, cy + 12);

    ctx.restore();
  }

  /* ---------- 模式 2：全息声海 / HORIZON（3D 透视地形波浪带） ---------- */
  function drawHorizon(area) {
    const { x, y, w, h } = area;
    const horizonY = y + h * 0.30;
    const frontY = y + h * 0.82;
    const maxAmp = Math.min(h * 0.28, 155);

    ctx.save();

    // 1) 远景透视地平线与汇聚放射网格（极淡，烘托 3D 空间纵深）
    ctx.strokeStyle = "rgba(56, 242, 255, 0.10)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x + 12, horizonY);
    ctx.lineTo(x + w - 12, horizonY);
    ctx.stroke();

    const cx = x + w * 0.5;
    ctx.strokeStyle = "rgba(56, 242, 255, 0.045)";
    for (let i = -6; i <= 6; i++) {
      const topX = cx + i * (w * 0.055);
      const botX = cx + i * (w * 0.14);
      ctx.beginPath();
      ctx.moveTo(topX, horizonY);
      ctx.lineTo(botX, frontY + 26);
      ctx.stroke();
    }

    // 2) 由远及近绘制 10 层半透明声波地形带
    for (let k = HIST_N - 1; k >= 0; k--) {
      const depth = k / (HIST_N - 1); // 0 = 最近, 1 = 最远
      const persp = 1 - depth * 0.42;
      const rowY = frontY - depth * (frontY - horizonY);
      const rowW = (w - 36) * persp;
      const rowX = cx - rowW * 0.5;
      const rowAmp = maxAmp * (1 - depth * 0.58);
      const arr = hist[k];

      const pts = new Array(NB);
      for (let i = 0; i < NB; i++) {
        const u = i / (NB - 1);
        const env = Math.pow(Math.sin(u * Math.PI), 0.72);
        const val = arr[i] * env;
        pts[i] = [rowX + u * rowW, rowY - val * rowAmp, val];
      }

      // 半透明遮挡暗面（产生真实 3D 层叠立体感）
      ctx.beginPath();
      ctx.moveTo(pts[0][0], rowY + 14);
      ctx.lineTo(pts[0][0], pts[0][1]);
      for (let i = 0; i < NB - 1; i++) {
        const mx = (pts[i][0] + pts[i + 1][0]) * 0.5;
        const my = (pts[i][1] + pts[i + 1][1]) * 0.5;
        ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
      }
      ctx.lineTo(pts[NB - 1][0], pts[NB - 1][1]);
      ctx.lineTo(pts[NB - 1][0], rowY + 14);
      ctx.closePath();

      const fillG = ctx.createLinearGradient(0, rowY - rowAmp, 0, rowY + 12);
      const fa = (1 - depth) * 0.16 + 0.02;
      fillG.addColorStop(0, "rgba(56, 242, 255, " + fa.toFixed(3) + ")");
      fillG.addColorStop(0.75, "rgba(6, 11, 20, 0.82)");
      fillG.addColorStop(1, "rgba(4, 6, 11, 0.94)");
      ctx.fillStyle = fillG;
      ctx.fill();

      // 脊线高亮
      ctx.beginPath();
      ctx.moveTo(pts[0][0], pts[0][1]);
      for (let i = 0; i < NB - 1; i++) {
        const mx = (pts[i][0] + pts[i + 1][0]) * 0.5;
        const my = (pts[i][1] + pts[i + 1][1]) * 0.5;
        ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
      }
      ctx.lineTo(pts[NB - 1][0], pts[NB - 1][1]);
      const sa = k === 0 ? 0.95 : (1 - depth) * 0.52 + 0.1;
      ctx.strokeStyle = k === 0 ? "#38f2ff" : "rgba(56, 242, 255, " + sa.toFixed(3) + ")";
      ctx.lineWidth = k === 0 ? 1.9 : 1.0;
      ctx.stroke();

      // 最近一层的能量峰值点用绯橙点亮
      if (k === 0) {
        for (let i = 2; i < NB - 2; i += 2) {
          if (pts[i][2] > 0.62) {
            ctx.fillStyle = "#ff5c39";
            ctx.beginPath();
            ctx.arc(pts[i][0], pts[i][1], 2.2, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }
    }
    ctx.restore();
  }

  /* ---------- 模式 3：精密矩阵 / MATRIX（分段 LED 刀锋频谱） ---------- */
  function drawMatrix(area) {
    const { x, y, w, h } = area;
    const padX = 28;
    const left = x + padX;
    const cw = Math.max(120, w - padX * 2);
    const baseY = y + h * 0.79;
    const maxH = Math.min(h * 0.54, 290);
    const cols = cw < 420 ? 32 : 48;
    const step = cw / cols;
    const barW = clamp(step * 0.58, 3, 12);
    const cellH = 3.5;
    const cellGap = 2.5;
    const cellPitch = cellH + cellGap;

    ctx.save();

    // 精密基线
    ctx.strokeStyle = "rgba(56, 242, 255, 0.24)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(left, baseY + 1.5);
    ctx.lineTo(left + cw, baseY + 1.5);
    ctx.stroke();

    for (let i = 0; i < cols; i++) {
      const bi = clamp(Math.floor((i / cols) * NB), 0, NB - 1);
      const val = band[bi];
      const pk = peak[bi];
      const bx = left + i * step + (step - barW) * 0.5;
      const totalCells = Math.max(1, Math.floor((val * maxH) / cellPitch));

      for (let c = 0; c < totalCells; c++) {
        const frac = c / Math.max(1, Math.floor(maxH / cellPitch));
        const cy = baseY - (c + 1) * cellPitch + cellGap;
        if (frac > 0.78) ctx.fillStyle = "#ff5c39";
        else if (frac > 0.55) ctx.fillStyle = "#eef4fb";
        else ctx.fillStyle = "rgba(56, 242, 255, " + (0.34 + frac * 0.66).toFixed(3) + ")";
        ctx.fillRect(bx, cy, barW, cellH);
      }

      // 重力峰值保持块
      const pkY = baseY - Math.round((pk * maxH) / cellPitch) * cellPitch - 2;
      if (pk > 0.08 && pkY < baseY - totalCells * cellPitch) {
        ctx.fillStyle = pk > 0.7 ? "#ff5c39" : "rgba(238, 244, 251, 0.78)";
        ctx.fillRect(bx, pkY, barW, 2);
      }
    }

    // 频率参考刻度
    const ticks = [
      { f: 60, label: "60HZ" },
      { f: 250, label: "250HZ" },
      { f: 1000, label: "1KHZ" },
      { f: 4000, label: "4KHZ" },
      { f: 12000, label: "12KHZ" },
    ];
    const logMin = Math.log(F_MIN);
    const logSpan = Math.log(F_MAX / F_MIN);
    ctx.font = '9.5px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    ctx.fillStyle = "rgba(148, 174, 198, 0.55)";
    ctx.textAlign = "center";
    for (const tk of ticks) {
      const u = (Math.log(tk.f) - logMin) / logSpan;
      if (u < 0.04 || u > 0.96) continue;
      ctx.fillText(tk.label, left + u * cw, baseY + 19);
    }
    ctx.restore();
  }

  /* ---------- 模式 4：全息黑胶 / VINYL（赛博精密唱盘） ---------- */
  function drawVinyl(area) {
    const cx = area.x + area.w * 0.5;
    const cy = area.y + area.h * 0.51;
    const R = clamp(Math.min(area.w, area.h) * 0.31, 96, 176);

    ctx.save();

    // 外圈激光刻度呼吸环
    const ringR = R + 18 + smoothBass * 12;
    ctx.beginPath();
    for (let i = 0; i <= 96; i++) {
      const a = (i / 96) * Math.PI * 2;
      const bi = Math.floor((Math.abs(Math.sin(a * 2)) * 0.8 + 0.08) * (NB - 1));
      const rr = ringR + band[bi] * 18;
      const px = cx + Math.cos(a) * rr;
      const py = cy + Math.sin(a) * rr;
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.strokeStyle = "rgba(56, 242, 255, " + (0.34 + smoothEnergy * 0.42).toFixed(3) + ")";
    ctx.lineWidth = 1.3;
    ctx.stroke();

    // 旋转唱盘本体
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(discAngle);

    const dg = ctx.createRadialGradient(0, 0, R * 0.22, 0, 0, R);
    dg.addColorStop(0, "#111826");
    dg.addColorStop(0.55, "#070b12");
    dg.addColorStop(0.94, "#0d1420");
    dg.addColorStop(1, "#1c2b3d");
    ctx.beginPath();
    ctx.arc(0, 0, R, 0, Math.PI * 2);
    ctx.fillStyle = dg;
    ctx.fill();
    ctx.strokeStyle = "rgba(56, 242, 255, 0.32)";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    // 细密同心微纹
    for (let r = R * 0.38; r < R * 0.94; r += 4.8) {
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(190, 224, 245, 0.045)";
      ctx.lineWidth = 0.75;
      ctx.stroke();
    }

    // 冰青顶灯对角反光带
    ctx.fillStyle = "rgba(56, 242, 255, 0.055)";
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, R * 0.96, -0.62, -0.18);
    ctx.closePath();
    ctx.fill();
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.arc(0, 0, R * 0.96, Math.PI - 0.62, Math.PI - 0.18);
    ctx.closePath();
    ctx.fill();

    // 精密金属中枢标
    const lblR = R * 0.31;
    ctx.beginPath();
    ctx.arc(0, 0, lblR, 0, Math.PI * 2);
    ctx.fillStyle = "#0a1019";
    ctx.fill();
    ctx.strokeStyle = "rgba(56, 242, 255, 0.65)";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    // 绯橙转速参考点
    ctx.beginPath();
    ctx.arc(lblR * 0.64, 0, 2.6, 0, Math.PI * 2);
    ctx.fillStyle = "#ff5c39";
    ctx.fill();

    // 主轴
    ctx.beginPath();
    ctx.arc(0, 0, 4.5, 0, Math.PI * 2);
    ctx.fillStyle = "#eef4fb";
    ctx.fill();
    ctx.beginPath();
    ctx.arc(0, 0, 2, 0, Math.PI * 2);
    ctx.fillStyle = "#04060b";
    ctx.fill();
    ctx.restore();

    // 右上角极简几何唱臂遥测
    const pivX = cx + R * 0.96;
    const pivY = cy - R * 0.72;
    const tipX = cx + R * 0.52;
    const tipY = cy + R * 0.28;
    ctx.strokeStyle = "rgba(238, 244, 251, 0.45)";
    ctx.lineWidth = 1.6;
    ctx.lineCap = "round";
    ctx.beginPath();
    ctx.moveTo(pivX, pivY);
    ctx.lineTo(pivX - 6, pivY + R * 0.52);
    ctx.lineTo(tipX, tipY);
    ctx.stroke();

    ctx.fillStyle = "#0d1420";
    ctx.strokeStyle = "#38f2ff";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.arc(pivX, pivY, 7, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#ff5c39";
    ctx.beginPath();
    ctx.arc(tipX, tipY, 2.8, 0, Math.PI * 2);
    ctx.fill();

    ctx.restore();
  }

  function draw(opts) {
    if (!ctx) return;
    const o = opts || {};
    const dt = clamp(o.dt || 0.016, 0.001, 0.08);
    const style = o.style || "halo";
    lastStyle = style;

    // 兼容旧版样式名
    const mode =
      style === "wave" || style === "curve" ? "halo" :
      style === "ridge" ? "horizon" :
      style === "bars" || style === "map" ? "matrix" :
      style === "silent" ? "stealth" : style;

    const p = clamp(o.pulse || 0, 0, 1);
    smoothPulse += (p - smoothPulse) * (1 - Math.exp(-dt * 8));

    if (mode !== "stealth") {
      extractBands(o.freq, o.sr, o.sens, o.power, o.smooth, dt, o.playing !== false);
      const sp = 0.72 + smoothEnergy * 1.15;
      phase += dt * sp;
      rotA += dt * (0.14 + smoothEnergy * 0.25);
      rotB += dt * (0.22 + smoothHigh * 0.35);
      discAngle += dt * (o.playing !== false && smoothEnergy > 0.08 ? 0.72 : 0.14);
    } else {
      smoothEnergy *= 0.94;
      smoothBass *= 0.94;
    }

    const leftPad = Math.max(20, (o.inset || 0) + 24);
    const rightPad = 24;
    const topPad = 68;
    const bottomPad = Math.max(96, (o.bottom || 88) + 20);
    const area = {
      x: leftPad,
      y: topPad,
      w: Math.max(140, W - leftPad - rightPad),
      h: Math.max(160, H - topPad - bottomPad),
    };

    const cx = area.x + area.w * 0.5;
    const cy = area.y + area.h * 0.51;
    drawStageGround(cx, cy, area);

    lay = null;
    if (mode === "stealth") return;
    if (mode === "horizon") drawHorizon(area);
    else if (mode === "matrix") drawMatrix(area);
    else if (mode === "vinyl") drawVinyl(area);
    else drawHalo(area);
  }

  function thumb(canvas) {
    if (!canvas) return;
    const c = canvas.getContext("2d");
    if (c) c.clearRect(0, 0, canvas.width, canvas.height);
  }

  function tuneMap() {}

  function setDemoFreq(arr) {
    demoFreq = arr || null;
  }

  window.VIZ = {
    init,
    resize,
    draw,
    thumb,
    tuneMap,
    setDemoFreq,
    info: () => ({ W, H, PX: 1, NB, style: lastStyle, rows: HIST_N, lay, ramp: 256 }),
  };
})();

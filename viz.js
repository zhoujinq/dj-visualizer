/* DJ Cyber Cockpit Visualizer —— v4.1
 *
 * 视觉配色（单一高级赛博配色，无换肤冗余）：
 *   夜之城子夜蓝黑 (#040712 / #091124)
 *   + 钛银柔白 (#f2f0eb)
 *   + 通透水青 (#00e5ff / #22d3ee) 主体光 + 边缘行者酸黄 (#fcee0a) 峰值点缀 + 霓虹洋红 (#ff2a85) 重拍折射
 *   + 极淡午夜蓝紫 (#5865f2) 深空空间微光
 *
 * 三频道氛围分工：
 *   dj        — 全视口赛博音律舱（星环 / 声海 / 矩阵 / 黑胶 / 静默）+ 低频鼓点微光与内核脉冲波纹
 *   lofi      — 透明叠层：柔和漂浮暖光微尘/光斑 + 极轻低频暖光呼吸（陪衬 Lofi 背景）
 *   classical — 透明叠层：极轻盈暖金/月白细线声波（阿尔卑斯雪山风景为主角）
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

  // 二阶弹簧阻尼频段状态
  const band = new Float32Array(NB);
  const vel = new Float32Array(NB);
  const peak = new Float32Array(NB);

  // 声海 10 层纵深历史
  const HIST_N = 10;
  const hist = Array.from({ length: HIST_N }, () => new Float32Array(NB));
  let histAccum = 0;

  // 动画与节拍低频状态
  let phase = 0;
  let rotA = 0;
  let rotB = 0;
  let discAngle = 0;
  let smoothEnergy = 0;
  let smoothSubBass = 0;
  let smoothHigh = 0;
  let bassAvg = 0.08;
  let beatGlow = 0;
  let beatCooldown = 0;
  // 星环内腔节拍微光脉冲波纹队列
  const ripples = [];

  // Lofi 柔和漂浮暖光微尘粒子（28 颗，极低饱和度、慢速漂浮）
  const MOTES = Array.from({ length: 28 }, (_, i) => ({
    x: (i * 0.371 + 0.13) % 1,
    y: (i * 0.619 + 0.07) % 1,
    r: 1.2 + (i % 5) * 0.85,
    vx: ((i % 7) - 3) * 0.0022,
    vy: -(0.0045 + (i % 4) * 0.0024),
    a: 0.07 + (i % 4) * 0.045,
    ph: i * 1.17,
  }));

  // 外部实测/演示频谱注入钩子（默认 null）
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

  function pushRipple(strength) {
    if (ripples.length >= 4) ripples.shift();
    ripples.push({ p: 0, s: clamp(strength, 0.35, 1) });
  }

  function extractBands(freq, sr, sens, power, smooth, dt, playing, extPulse, extDown) {
    const src = demoFreq || freq;
    const hasLive = !!(src && src.length > 0 && (demoFreq || playing));
    const nyq = (sr || 48000) / 2;
    const nBins = hasLive ? src.length : 1024;
    const df = nyq / nBins;
    const sm = clamp(smooth == null ? 0.76 : smooth, 0.2, 0.95);
    const stiffness = 112 - sm * 64;
    const damping = 14.5 - sm * 4.5;
    const pkDecay = dt * (0.32 - sm * 0.15);
    const gain = (sens == null ? 1.18 : sens) * (0.58 + (power == null ? 1.0 : power) * 0.45);

    let sum = 0;
    let subSum = 0;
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
        // 待机态：缓慢优雅的呼吸星波
        const u = i / NB;
        const w1 = 0.5 + 0.5 * Math.sin(u * Math.PI * 4 + phase * 0.85);
        const w2 = 0.5 + 0.5 * Math.cos(u * Math.PI * 8 - phase * 0.5);
        const w3 = 0.5 + 0.5 * Math.sin(u * Math.PI * 2 + phase * 0.32);
        target = 0.065 + (w1 * 0.072 + w2 * 0.042 + w3 * 0.032);
      }

      const force = (target - band[i]) * stiffness - vel[i] * damping;
      vel[i] += force * dt;
      band[i] = clamp(band[i] + vel[i] * dt, 0, 1);

      if (band[i] > peak[i]) peak[i] = band[i];
      else peak[i] = Math.max(0, peak[i] - pkDecay);

      sum += band[i];
      if (i < 10) subSum += band[i]; // 约 28–110Hz 重低音区
      if (i >= NB - 16) highSum += band[i];
    }

    for (let i = 1; i < NB - 1; i++) {
      band[i] = band[i - 1] * 0.1 + band[i] * 0.8 + band[i + 1] * 0.1;
    }

    const avgE = sum / NB;
    const subNow = subSum / 10;
    const highNow = highSum / 16;

    smoothEnergy += (avgE - smoothEnergy) * (1 - Math.exp(-dt * 5.0));
    smoothSubBass += (subNow - smoothSubBass) * (1 - Math.exp(-dt * 8.5));
    smoothHigh += (highNow - smoothHigh) * (1 - Math.exp(-dt * 6.0));

    // 低频瞬态鼓点检测 + 外部拍点融合（柔和指数衰减，绝不刺眼频闪）
    bassAvg += (subNow - bassAvg) * (1 - Math.exp(-dt * 1.8));
    const bassFlux = Math.max(0, subNow - bassAvg * 1.18);
    beatCooldown = Math.max(0, beatCooldown - dt);

    const extHit = Math.max(extPulse || 0, (extDown || 0) * 1.1);
    const hitStrength = Math.max(bassFlux * 2.4, extHit);
    if (hitStrength > 0.24 && beatCooldown <= 0 && hasLive) {
      beatGlow = Math.min(1, Math.max(beatGlow, hitStrength));
      pushRipple(hitStrength);
      beatCooldown = 0.26;
    } else if (demoFreq && beatCooldown <= 0) {
      // 演示频谱注入时也展示细腻的脉冲波纹层次
      beatGlow = Math.max(beatGlow, 0.65);
      pushRipple(0.75);
      beatCooldown = 0.65;
    }
    beatGlow *= Math.exp(-dt * 4.2);

    // 推进内核脉冲波纹
    for (let i = ripples.length - 1; i >= 0; i--) {
      ripples[i].p += dt * 1.15;
      if (ripples[i].p >= 1) ripples.splice(i, 1);
    }

    // 推进声海历史层
    histAccum += dt;
    if (histAccum >= 0.07) {
      histAccum = 0;
      for (let k = HIST_N - 1; k > 0; k--) hist[k].set(hist[k - 1]);
      hist[0].set(band);
    }
  }

  /* ---------- DJ 频道：深空石墨黑曜石 + 低频体积微光 + 工业 HUD ---------- */
  function drawStageGround(cx, cy, area) {
    // 1) 深空石墨黑曜石底色
    const bg = ctx.createLinearGradient(0, 0, 0, H);
    bg.addColorStop(0, "#040712");
    bg.addColorStop(0.52, "#091124");
    bg.addColorStop(1, "#050814");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);

    // 2) 外层极淡午夜蓝紫空间纵深微光（冷暖对比，电影感核心）
    const deepR = Math.max(area.w, area.h) * 0.85;
    const indigoA = 0.055 + smoothEnergy * 0.045;
    const ig = ctx.createRadialGradient(cx + area.w * 0.14, cy - area.h * 0.12, 0, cx, cy, deepR);
    ig.addColorStop(0, "rgba(88, 101, 242, " + indigoA.toFixed(4) + ")");
    ig.addColorStop(0.55, "rgba(42, 48, 108, " + (indigoA * 0.45).toFixed(4) + ")");
    ig.addColorStop(1, "rgba(5, 6, 10, 0)");
    ctx.fillStyle = ig;
    ctx.fillRect(0, 0, W, H);

    // 3) 中心随重低音与鼓点柔和呼吸的熔金暖琥珀体积光晕
    const warmR = Math.max(area.w, area.h) * (0.48 + smoothSubBass * 0.12 + beatGlow * 0.08);
    const warmA = 0.055 + smoothSubBass * 0.11 + beatGlow * 0.085;
    const wg = ctx.createRadialGradient(cx, cy, 0, cx, cy, warmR);
    wg.addColorStop(0, "rgba(0, 229, 255, " + warmA.toFixed(4) + ")");
    wg.addColorStop(0.32, "rgba(252, 238, 10, " + (warmA * 0.42).toFixed(4) + ")");
    wg.addColorStop(0.68, "rgba(8, 28, 48, 0.08)");
    wg.addColorStop(1, "rgba(5, 6, 10, 0)");
    ctx.fillStyle = wg;
    ctx.fillRect(0, 0, W, H);

    drawWaterCaustics(cx, cy, area);

    // 4) 极克制工业三分参考十字与四角准星
    ctx.save();
    ctx.strokeStyle = "rgba(242, 240, 235, 0.032)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(area.x + 12, Math.round(cy) + 0.5);
    ctx.lineTo(area.x + area.w - 12, Math.round(cy) + 0.5);
    ctx.moveTo(Math.round(cx) + 0.5, area.y + 12);
    ctx.lineTo(Math.round(cx) + 0.5, area.y + area.h - 12);
    ctx.stroke();

    const bx0 = area.x + 10, by0 = area.y + 10;
    const bx1 = area.x + area.w - 10, by1 = area.y + area.h - 10;
    const arm = 14;
    ctx.strokeStyle = "rgba(0, 229, 255, " + (0.22 + beatGlow * 0.18).toFixed(3) + ")";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(bx0, by0 + arm); ctx.lineTo(bx0, by0); ctx.lineTo(bx0 + arm, by0);
    ctx.moveTo(bx1 - arm, by0); ctx.lineTo(bx1, by0); ctx.lineTo(bx1, by0 + arm);
    ctx.moveTo(bx0, by1 - arm); ctx.lineTo(bx0, by1); ctx.lineTo(bx0 + arm, by1);
    ctx.moveTo(bx1 - arm, by1); ctx.lineTo(bx1, by1); ctx.lineTo(bx1, by1 - arm);
    ctx.stroke();

    if (area.w > 460) {
      ctx.font = '9.5px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
      ctx.fillStyle = "rgba(180, 178, 172, 0.46)";
      ctx.textAlign = "right";
      const db = Math.round(-48 + smoothEnergy * 48);
      ctx.fillText("CH.64 // " + (db >= 0 ? "+" : "") + db + " dBFS", bx1 - 6, by0 + 11);
      ctx.fillText("SUB " + Math.round(smoothSubBass * 100) + "% · " + (smoothSubBass > 0.25 ? "LOCKED" : "STANDBY"), bx1 - 6, by1 - 6);
    }
    ctx.restore();
  }


  function drawWaterCaustics(cx, cy, area) {
    ctx.save();
    const t = phase;
    const amp = 7 + smoothSubBass * 16 + beatGlow * 10;
    // 背景流动水纹：多层正弦焦散，随低频起伏
    for (let k = 0; k < 5; k++) {
      const yBase = area.y + area.h * (0.18 + k * 0.16);
      ctx.beginPath();
      const steps = 72;
      for (let i = 0; i <= steps; i++) {
        const u = i / steps;
        const x = area.x + u * area.w;
        const y = yBase
          + Math.sin(u * Math.PI * 3.2 + t * (0.55 + k * 0.12) + k) * amp
          + Math.sin(u * Math.PI * 7.4 - t * 0.42 + k * 1.7) * amp * 0.38;
        if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      const a = 0.11 + smoothSubBass * 0.10 + (k === 2 ? 0.04 : 0);
      ctx.strokeStyle = k % 2 === 0
        ? "rgba(34, 211, 238, " + a.toFixed(3) + ")"
        : "rgba(56, 189, 248, " + (a * 0.8).toFixed(3) + ")";
      ctx.lineWidth = k === 2 ? 1.35 : 0.9;
      ctx.stroke();
    }

    // 星环周围液态涟漪：鼓点时向外扩散的波纹，边缘带一点洋红折射
    const rings = 3;
    for (let i = 0; i < rings; i++) {
      const p = ((t * 0.18 + i / rings) % 1);
      const rr = Math.min(area.w, area.h) * (0.16 + p * 0.34) * (1 + smoothSubBass * 0.08);
      const alpha = (1 - p) * (0.22 + beatGlow * 0.22 + smoothSubBass * 0.12);
      ctx.beginPath();
      const segs = 90;
      for (let s = 0; s <= segs; s++) {
        const a = (s / segs) * Math.PI * 2;
        const wob = Math.sin(a * 5 + t * 1.3 + i) * (2.2 + smoothSubBass * 5) + Math.sin(a * 9 - t) * 1.4;
        const x = cx + Math.cos(a) * (rr + wob);
        const y = cy + Math.sin(a) * (rr + wob) * 0.92;
        if (s === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
      }
      ctx.closePath();
      ctx.strokeStyle = "rgba(0, 229, 255, " + alpha.toFixed(3) + ")";
      ctx.lineWidth = 1.15;
      ctx.stroke();
      if (beatGlow > 0.18) {
        ctx.strokeStyle = "rgba(255, 42, 133, " + (alpha * 0.45 * beatGlow).toFixed(3) + ")";
        ctx.lineWidth = 0.8;
        ctx.beginPath();
        ctx.arc(cx + 1.6, cy - 1.1, rr + 2.4, 0, Math.PI * 2);
        ctx.stroke();
      }
    }
    ctx.restore();
  }

  /* ---------- 模式 1：星环反应堆 / HALO（熔金琥珀 + 鼓点内核脉冲波纹） ---------- */
  function drawHalo(area) {
    const cx = area.x + area.w * 0.5;
    const cy = area.y + area.h * 0.51;
    const baseR = clamp(Math.min(area.w, area.h) * 0.275, 86, 176);
    const maxRay = baseR * 0.62;

    ctx.save();

    // 1) 最外圈 72 道精密刻度 + 缓转分段瞄准弧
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
      ctx.strokeStyle = major
        ? "rgba(0, 229, 255, " + (0.36 + beatGlow * 0.22).toFixed(3) + ")"
        : "rgba(242, 240, 235, 0.11)";
      ctx.lineWidth = major ? 1.2 : 0.8;
      ctx.stroke();
    }

    ctx.rotate(rotA);
    ctx.strokeStyle = "rgba(0, 229, 255, 0.30)";
    ctx.lineWidth = 1.2;
    for (let k = 0; k < 3; k++) {
      const start = k * ((Math.PI * 2) / 3) + 0.18;
      ctx.beginPath();
      ctx.arc(0, 0, tickR0 - 6, start, start + 0.72);
      ctx.stroke();
    }
    ctx.restore();

    // 2) 径向频谱包络闭合光膜
    const tipPts = new Array(NB);
    for (let i = 0; i < NB; i++) {
      const bi = i < NB / 2 ? i * 2 : (NB - 1 - i) * 2 + 1;
      const val = band[clamp(bi, 0, NB - 1)];
      const a = (i / NB) * Math.PI * 2 - Math.PI / 2;
      const r = baseR + 4 + val * maxRay * (0.88 + beatGlow * 0.16);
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
    haloFill.addColorStop(0, "rgba(0, 229, 255, 0.02)");
    haloFill.addColorStop(0.55, "rgba(0, 229, 255, " + (0.085 + beatGlow * 0.045).toFixed(3) + ")");
    haloFill.addColorStop(1, "rgba(252, 238, 10, 0.03)");
    ctx.fillStyle = haloFill;
    ctx.fill();
    ctx.strokeStyle = "rgba(0, 229, 255, 0.44)";
    ctx.lineWidth = 1.1;
    ctx.stroke();

    // 3) 64 根径向频率光丝（熔金琥珀 -> 钛银柔白 -> 高能峰值电光铜橙）
    for (let i = 0; i < NB; i++) {
      const [, , val, a, rOut] = tipPts[i];
      const rIn = baseR - 3 - val * 11;
      const c = Math.cos(a), s = Math.sin(a);
      const hot = val > 0.7;

      const grad = ctx.createLinearGradient(cx + c * rIn, cy + s * rIn, cx + c * rOut, cy + s * rOut);
      grad.addColorStop(0, "rgba(0, 229, 255, 0.14)");
      grad.addColorStop(0.62, hot ? "rgba(0, 229, 255, 0.92)" : "rgba(0, 229, 255, 0.72)");
      grad.addColorStop(1, hot ? "#fcee0a" : "#f2f0eb");

      ctx.beginPath();
      ctx.moveTo(cx + c * rIn, cy + s * rIn);
      ctx.lineTo(cx + c * rOut, cy + s * rOut);
      ctx.strokeStyle = grad;
      ctx.lineWidth = hot ? 2.1 : 1.5;
      ctx.lineCap = "round";
      ctx.stroke();

      const bi = i < NB / 2 ? i * 2 : (NB - 1 - i) * 2 + 1;
      const pk = peak[clamp(bi, 0, NB - 1)];
      if (pk > val + 0.05 && pk > 0.18) {
        const rPk = baseR + 6 + pk * maxRay;
        ctx.fillStyle = pk > 0.7 ? "rgba(252, 238, 10, 0.88)" : "rgba(242, 240, 235, 0.56)";
        ctx.beginPath();
        ctx.arc(cx + c * rPk, cy + s * rPk, 1.3, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    // 4) 核心反应堆哑光内腔（带低频微光呼吸）
    const coreR = baseR * 0.62;
    const coreGrad = ctx.createRadialGradient(cx, cy, 0, cx, cy, baseR);
    coreGrad.addColorStop(0, "rgba(0, 229, 255, " + (0.08 + smoothSubBass * 0.16 + beatGlow * 0.14).toFixed(3) + ")");
    coreGrad.addColorStop(0.38, "rgba(22, 19, 28, 0.86)");
    coreGrad.addColorStop(0.78, "rgba(9, 10, 16, 0.94)");
    coreGrad.addColorStop(1, "rgba(6, 7, 11, 0.98)");
    ctx.beginPath();
    ctx.arc(cx, cy, baseR - 2, 0, Math.PI * 2);
    ctx.fillStyle = coreGrad;
    ctx.fill();
    ctx.strokeStyle = "rgba(0, 229, 255, " + (0.36 + beatGlow * 0.28).toFixed(3) + ")";
    ctx.lineWidth = 1.25;
    ctx.stroke();

    // 5) 内腔节拍微光脉冲波纹（鼓点命中时向外绽放消散）
    for (const rp of ripples) {
      const rr = coreR * 0.45 + rp.p * (baseR - coreR * 0.45 - 4);
      const alpha = (1 - rp.p) * (1 - rp.p) * 0.52 * rp.s;
      ctx.beginPath();
      ctx.arc(cx, cy, rr, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(34, 211, 238, " + alpha.toFixed(3) + ")";
      ctx.lineWidth = 1.4 * (1 - rp.p * 0.5);
      ctx.stroke();
    }

    // 6) 内腔反向旋转精密轨道环 + 双色信号卫星点
    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(-rotB);
    const orbitR = baseR * 0.78;
    ctx.strokeStyle = "rgba(242, 240, 235, 0.14)";
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 7]);
    ctx.beginPath();
    ctx.arc(0, 0, orbitR, 0, Math.PI * 2);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.strokeStyle = "rgba(0, 229, 255, 0.48)";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.arc(0, 0, orbitR, -0.36, 0.36);
    ctx.stroke();
    ctx.fillStyle = "#00e5ff";
    ctx.beginPath();
    ctx.arc(orbitR, 0, 2.4, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#ff2a85";
    ctx.beginPath();
    ctx.arc(-orbitR, 0, 2.2, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();

    // 7) 内核精密能量环 + 遥测读数
    const innerR = coreR * (0.64 + smoothSubBass * 0.11 + beatGlow * 0.06);
    ctx.beginPath();
    ctx.arc(cx, cy, innerR, 0, Math.PI * 2);
    ctx.strokeStyle = "rgba(0, 229, 255, " + (0.22 + smoothEnergy * 0.32 + beatGlow * 0.25).toFixed(3) + ")";
    ctx.lineWidth = 1.1;
    ctx.stroke();

    ctx.textAlign = "center";
    ctx.fillStyle = "rgba(242, 240, 235, 0.86)";
    ctx.font = '600 11px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    ctx.fillText("HALO // 04", cx, cy - 3);
    ctx.fillStyle = "rgba(0, 229, 255, 0.78)";
    ctx.font = '9.5px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    const pct = Math.min(100, Math.round(smoothEnergy * 135));
    ctx.fillText("FLUX " + String(pct).padStart(3, "0") + "%", cx, cy + 12);

    ctx.restore();
  }

  /* ---------- 模式 2：全息声海 / HORIZON（熔金暖琥珀 3D 地形波浪） ---------- */
  function drawHorizon(area) {
    const { x, y, w, h } = area;
    const horizonY = y + h * 0.30;
    const frontY = y + h * 0.82;
    const maxAmp = Math.min(h * 0.28, 155);
    const cx = x + w * 0.5;

    ctx.save();
    ctx.strokeStyle = "rgba(0, 229, 255, 0.12)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x + 12, horizonY);
    ctx.lineTo(x + w - 12, horizonY);
    ctx.stroke();

    ctx.strokeStyle = "rgba(109, 124, 255, 0.055)";
    for (let i = -6; i <= 6; i++) {
      ctx.beginPath();
      ctx.moveTo(cx + i * (w * 0.055), horizonY);
      ctx.lineTo(cx + i * (w * 0.14), frontY + 26);
      ctx.stroke();
    }

    for (let k = HIST_N - 1; k >= 0; k--) {
      const depth = k / (HIST_N - 1);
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
      fillG.addColorStop(0, "rgba(0, 229, 255, " + fa.toFixed(3) + ")");
      fillG.addColorStop(0.75, "rgba(10, 12, 18, 0.84)");
      fillG.addColorStop(1, "rgba(6, 7, 11, 0.95)");
      ctx.fillStyle = fillG;
      ctx.fill();

      ctx.beginPath();
      ctx.moveTo(pts[0][0], pts[0][1]);
      for (let i = 0; i < NB - 1; i++) {
        const mx = (pts[i][0] + pts[i + 1][0]) * 0.5;
        const my = (pts[i][1] + pts[i + 1][1]) * 0.5;
        ctx.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
      }
      ctx.lineTo(pts[NB - 1][0], pts[NB - 1][1]);
      const sa = k === 0 ? 0.95 : (1 - depth) * 0.5 + 0.1;
      ctx.strokeStyle = k === 0 ? "#00e5ff" : "rgba(0, 229, 255, " + sa.toFixed(3) + ")";
      ctx.lineWidth = k === 0 ? 1.9 : 1.0;
      ctx.stroke();

      if (k === 0) {
        for (let i = 2; i < NB - 2; i += 2) {
          if (pts[i][2] > 0.6) {
            ctx.fillStyle = "#fcee0a";
            ctx.beginPath();
            ctx.arc(pts[i][0], pts[i][1], 2.2, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      }
    }
    ctx.restore();
  }

  /* ---------- 模式 3：精密矩阵 / MATRIX（分段 LED 频谱） ---------- */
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
    ctx.strokeStyle = "rgba(0, 229, 255, 0.28)";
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
        if (frac > 0.78) ctx.fillStyle = "#fcee0a";
        else if (frac > 0.56) ctx.fillStyle = "#f2f0eb";
        else ctx.fillStyle = "rgba(0, 229, 255, " + (0.36 + frac * 0.64).toFixed(3) + ")";
        ctx.fillRect(bx, cy, barW, cellH);
      }

      const pkY = baseY - Math.round((pk * maxH) / cellPitch) * cellPitch - 2;
      if (pk > 0.08 && pkY < baseY - totalCells * cellPitch) {
        ctx.fillStyle = pk > 0.7 ? "#fcee0a" : "rgba(242, 240, 235, 0.78)";
        ctx.fillRect(bx, pkY, barW, 2);
      }
    }

    const ticks = [
      { f: 60, label: "60HZ" }, { f: 250, label: "250HZ" },
      { f: 1000, label: "1KHZ" }, { f: 4000, label: "4KHZ" }, { f: 12000, label: "12KHZ" },
    ];
    const logMin = Math.log(F_MIN);
    const logSpan = Math.log(F_MAX / F_MIN);
    ctx.font = '9.5px ui-monospace, "SF Mono", Menlo, Consolas, monospace';
    ctx.fillStyle = "rgba(180, 178, 172, 0.55)";
    ctx.textAlign = "center";
    for (const tk of ticks) {
      const u = (Math.log(tk.f) - logMin) / logSpan;
      if (u < 0.04 || u > 0.96) continue;
      ctx.fillText(tk.label, left + u * cw, baseY + 19);
    }
    ctx.restore();
  }

  /* ---------- 模式 4：全息黑胶 / VINYL ---------- */
  function drawVinyl(area) {
    const cx = area.x + area.w * 0.5;
    const cy = area.y + area.h * 0.51;
    const R = clamp(Math.min(area.w, area.h) * 0.31, 96, 176);

    ctx.save();
    const ringR = R + 18 + smoothSubBass * 14 + beatGlow * 6;
    ctx.beginPath();
    for (let i = 0; i <= 96; i++) {
      const a = (i / 96) * Math.PI * 2;
      const bi = Math.floor((Math.abs(Math.sin(a * 2)) * 0.8 + 0.08) * (NB - 1));
      const rr = ringR + band[bi] * 18;
      const px = cx + Math.cos(a) * rr;
      const py = cy + Math.sin(a) * rr;
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.closePath();
    ctx.strokeStyle = "rgba(0, 229, 255, " + (0.36 + smoothEnergy * 0.4).toFixed(3) + ")";
    ctx.lineWidth = 1.3;
    ctx.stroke();

    ctx.save();
    ctx.translate(cx, cy);
    ctx.rotate(discAngle);
    const dg = ctx.createRadialGradient(0, 0, R * 0.22, 0, 0, R);
    dg.addColorStop(0, "#191b22");
    dg.addColorStop(0.55, "#0a0b10");
    dg.addColorStop(0.94, "#14161e");
    dg.addColorStop(1, "#262834");
    ctx.beginPath();
    ctx.arc(0, 0, R, 0, Math.PI * 2);
    ctx.fillStyle = dg;
    ctx.fill();
    ctx.strokeStyle = "rgba(0, 229, 255, 0.34)";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    for (let r = R * 0.38; r < R * 0.94; r += 4.8) {
      ctx.beginPath();
      ctx.arc(0, 0, r, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(242, 240, 235, 0.042)";
      ctx.lineWidth = 0.75;
      ctx.stroke();
    }

    ctx.fillStyle = "rgba(0, 229, 255, 0.05)";
    ctx.beginPath(); ctx.moveTo(0, 0); ctx.arc(0, 0, R * 0.96, -0.62, -0.18); ctx.closePath(); ctx.fill();
    ctx.beginPath(); ctx.moveTo(0, 0); ctx.arc(0, 0, R * 0.96, Math.PI - 0.62, Math.PI - 0.18); ctx.closePath(); ctx.fill();

    const lblR = R * 0.31;
    ctx.beginPath();
    ctx.arc(0, 0, lblR, 0, Math.PI * 2);
    ctx.fillStyle = "#141210";
    ctx.fill();
    ctx.strokeStyle = "rgba(0, 229, 255, 0.65)";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.beginPath(); ctx.arc(lblR * 0.64, 0, 2.6, 0, Math.PI * 2); ctx.fillStyle = "#fcee0a"; ctx.fill();
    ctx.beginPath(); ctx.arc(0, 0, 4.5, 0, Math.PI * 2); ctx.fillStyle = "#f2f0eb"; ctx.fill();
    ctx.beginPath(); ctx.arc(0, 0, 2, 0, Math.PI * 2); ctx.fillStyle = "#06070b"; ctx.fill();
    ctx.restore();

    const pivX = cx + R * 0.96, pivY = cy - R * 0.72;
    const tipX = cx + R * 0.52, tipY = cy + R * 0.28;
    ctx.strokeStyle = "rgba(242, 240, 235, 0.48)";
    ctx.lineWidth = 1.6;
    ctx.lineCap = "round";
    ctx.beginPath(); ctx.moveTo(pivX, pivY); ctx.lineTo(pivX - 6, pivY + R * 0.52); ctx.lineTo(tipX, tipY); ctx.stroke();
    ctx.fillStyle = "#14161e"; ctx.strokeStyle = "#00e5ff"; ctx.lineWidth = 1.2;
    ctx.beginPath(); ctx.arc(pivX, pivY, 7, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#fcee0a";
    ctx.beginPath(); ctx.arc(tipX, tipY, 2.8, 0, Math.PI * 2); ctx.fill();
    ctx.restore();
  }

  /* ---------- 古典频道透明叠层：雪山为主角，仅留极轻盈暖金/月白细线声波 ---------- */
  function drawClassicalOverlay(area) {
    ctx.clearRect(0, 0, W, H);
    const { x, y, w, h } = area;
    const baseY = y + h * 0.86;
    const amp = Math.min(34, h * 0.06);

    ctx.save();
    const layers = [
      { color: "rgba(242, 240, 235, 0.24)", lw: 1.0, sc: 0.72, spd: 0.65, off: 1.2 },
      { color: "rgba(245, 204, 128, 0.62)", lw: 1.35, sc: 1.0, spd: 0.9, off: 0.0 },
    ];
    const N = 84;
    for (const L of layers) {
      ctx.beginPath();
      for (let i = 0; i <= N; i++) {
        const u = i / N;
        const env = Math.pow(Math.sin(u * Math.PI), 1.6);
        const bi = clamp(Math.floor(Math.abs(u - 0.5) * 2 * (NB - 1)), 0, NB - 1);
        const dy = (Math.sin(u * Math.PI * 3.5 + phase * L.spd + L.off) * 0.65 +
          Math.cos(u * Math.PI * 6.0 - phase * L.spd * 0.5) * 0.35) *
          (4 + band[bi] * amp) * env * L.sc;
        const px = x + u * w;
        const py = baseY + dy;
        if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.strokeStyle = L.color;
      ctx.lineWidth = L.lw;
      ctx.lineCap = "round";
      ctx.stroke();
    }
    ctx.restore();
  }

  /* ---------- Lofi 频道透明叠层：柔和漂浮暖光微尘 + 极轻低频暖光呼吸 ---------- */
  function drawLofiOverlay(area, dt) {
    ctx.clearRect(0, 0, W, H);
    ctx.save();

    // 极轻低频暖光氛围晕（随重低音轻柔起伏，营造窗边台灯感）
    const glowA = 0.045 + smoothSubBass * 0.085 + beatGlow * 0.04;
    const gx = area.x + area.w * 0.68;
    const gy = area.y + area.h * 0.38;
    const gr = Math.max(area.w, area.h) * 0.55;
    const lg = ctx.createRadialGradient(gx, gy, 0, gx, gy, gr);
    lg.addColorStop(0, "rgba(255, 190, 118, " + glowA.toFixed(4) + ")");
    lg.addColorStop(0.55, "rgba(0, 229, 255, " + (glowA * 0.3).toFixed(4) + ")");
    lg.addColorStop(1, "rgba(0, 0, 0, 0)");
    ctx.fillStyle = lg;
    ctx.fillRect(0, 0, W, H);

    // 28 颗缓慢漂浮的暖光微尘 / 窗外微雨散景光斑
    for (const m of MOTES) {
      m.x = (m.x + m.vx * dt + 1) % 1;
      m.y = (m.y + m.vy * dt + 1) % 1;
      const px = m.x * W;
      const py = m.y * H;
      const twinkle = 0.65 + 0.35 * Math.sin(phase * 1.1 + m.ph);
      const rad = m.r * (1 + smoothSubBass * 0.35);
      const alpha = m.a * twinkle * (0.9 + smoothEnergy * 0.45);
      const mg = ctx.createRadialGradient(px, py, 0, px, py, rad * 3.2);
      mg.addColorStop(0, "rgba(255, 224, 178, " + alpha.toFixed(3) + ")");
      mg.addColorStop(0.5, "rgba(245, 178, 96, " + (alpha * 0.4).toFixed(3) + ")");
      mg.addColorStop(1, "rgba(0, 229, 255, 0)");
      ctx.fillStyle = mg;
      ctx.beginPath();
      ctx.arc(px, py, rad * 3.2, 0, Math.PI * 2);
      ctx.fill();
    }

    // 底部极细暖琥珀微光丝线
    const { x, y, w, h } = area;
    const baseY = y + h * 0.88;
    ctx.beginPath();
    const N = 72;
    for (let i = 0; i <= N; i++) {
      const u = i / N;
      const env = Math.pow(Math.sin(u * Math.PI), 1.5);
      const bi = clamp(Math.floor(Math.abs(u - 0.5) * 2 * (NB - 1)), 0, NB - 1);
      const dy = Math.sin(u * Math.PI * 3 + phase * 0.75) * (3 + band[bi] * 22) * env;
      const px = x + u * w;
      const py = baseY + dy;
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = "rgba(245, 178, 96, 0.46)";
    ctx.lineWidth = 1.2;
    ctx.stroke();

    ctx.restore();
  }

  function draw(opts) {
    if (!ctx) return;
    const o = opts || {};
    const dt = clamp(o.dt || 0.016, 0.001, 0.08);
    const theme = o.theme || "dj";
    const style = o.style || "halo";
    lastStyle = style;

    const mode =
      style === "wave" || style === "curve" ? "halo" :
      style === "ridge" ? "horizon" :
      style === "bars" || style === "map" ? "matrix" :
      style === "silent" ? "stealth" : style;

    if (mode !== "stealth" || theme !== "dj") {
      extractBands(o.freq, o.sr, o.sens, o.power, o.smooth, dt, o.playing !== false, o.pulse, o.down);
      const sp = 0.7 + smoothEnergy * 1.1;
      phase += dt * sp;
      rotA += dt * (0.14 + smoothEnergy * 0.25);
      rotB += dt * (0.22 + smoothHigh * 0.35);
      discAngle += dt * (o.playing !== false && smoothEnergy > 0.08 ? 0.72 : 0.14);
    } else {
      smoothEnergy *= 0.94;
      smoothSubBass *= 0.94;
      beatGlow *= 0.92;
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

    lay = null;

    // 古典 / Lofi 频道：透明叠层，让阿尔卑斯雪山与 Lofi 氛围背景成为主角
    if (theme === "classical") {
      if (mode === "stealth") { ctx.clearRect(0, 0, W, H); return; }
      drawClassicalOverlay(area);
      return;
    }
    if (theme === "lofi") {
      if (mode === "stealth") { ctx.clearRect(0, 0, W, H); return; }
      drawLofiOverlay(area, dt);
      return;
    }

    // DJ 频道：全视口赛博音律舱
    const cx = area.x + area.w * 0.5;
    const cy = area.y + area.h * 0.51;
    drawStageGround(cx, cy, area);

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
  function setDemoFreq(arr) { demoFreq = arr || null; }

  window.VIZ = {
    init, resize, draw, thumb, tuneMap, setDemoFreq,
    info: () => ({ W, H, PX: 1, NB, style: lastStyle, rows: HIST_N, lay, ramp: 256 }),
  };
})();

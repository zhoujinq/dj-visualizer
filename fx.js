/* v4.5.0 听感：原声 / 黑胶 / 低音 / 音乐厅
 * 音频链路：MediaElementSource -> 低通 -> 高频搁架 -> 中频峰值 -> 低频搁架 -> 干声 + 混响湿声
 *   -> 叠加黑胶底噪 -> 峰值保护 -> 频谱分析器 -> 输出
 * 黑胶底噪是独立的循环噪声源，直接进总输出总线，所以不经过 MediaElementSource 的跨域电台也能听到。
 */
(() => {
  const B = window.DJBridge;
  if (!B) return;
  const MODES = ["flat", "vinyl", "bass", "hall"];
  const KEY = "dj.sound";
  let mode = MODES.includes(B.lsGet(KEY)) ? B.lsGet(KEY) : "flat";
  const FX = { installed: false };

  function makeHall(ctx) {
    const sr = ctx.sampleRate;
    const len = Math.floor(sr * 2.6);
    const buf = ctx.createBuffer(2, len, sr);
    for (let c = 0; c < 2; c++) {
      const d = buf.getChannelData(c);
      for (let i = 0; i < len; i++) {
        const t = i / len;
        const attack = Math.min(1, i / (sr * 0.015));
        d[i] = (Math.random() * 2 - 1) * Math.pow(1 - t, 2.4) * attack;
      }
    }
    return buf;
  }

  function makeCrackle(ctx) {
    const sr = ctx.sampleRate;
    const len = sr * 7;
    const buf = ctx.createBuffer(1, len, sr);
    const d = buf.getChannelData(0);
    // 唱片表面的细沙底噪：轻度低通的白噪声
    let lp = 0;
    for (let i = 0; i < len; i++) {
      lp = lp * 0.72 + (Math.random() * 2 - 1) * 0.28;
      d[i] = lp * 0.16;
    }
    // 低频隆隆声（转盘 rumble）
    let rl = 0;
    for (let i = 0; i < len; i++) {
      rl = rl * 0.995 + (Math.random() * 2 - 1) * 0.005;
      d[i] += rl * 1.6;
    }
    // 噼啪声：随机位置的短促衰减脉冲，少量更响的爆点
    const clicks = 7 * 16;
    for (let k = 0; k < clicks; k++) {
      const at = Math.floor(Math.random() * (len - 600));
      const pop = Math.random() < 0.1;
      const amp = (pop ? 0.9 : 0.32) * (0.45 + Math.random() * 0.55);
      const sign = Math.random() < 0.5 ? -1 : 1;
      const decay = pop ? 60 + Math.random() * 90 : 10 + Math.random() * 36;
      for (let j = 0; j < 500 && at + j < len; j++) {
        d[at + j] += sign * amp * Math.exp(-j / decay) * Math.cos(j * 0.9);
      }
    }
    return buf;
  }

  // WaveShaper 只接受 [-1, 1]；先缩小输入，曲线内再还原，覆盖放大后的峰值。
  const SAFETY_RANGE = 8;
  function makeSafetyLimiter(ctx, input, threshold, ceiling) {
    const scale = ctx.createGain();
    scale.gain.value = 1 / SAFETY_RANGE;
    const shaper = ctx.createWaveShaper();
    const size = 32769;
    const curve = new Float32Array(size);
    for (let i = 0; i < size; i++) {
      const x = (2 * i / (size - 1) - 1) * SAFETY_RANGE;
      const a = Math.abs(x);
      // 阈值以下保持线性；超过阈值平滑逼近上限，不硬切波形。
      const y = a <= threshold ? a : threshold + (ceiling - threshold) * Math.tanh((a - threshold) / (ceiling - threshold));
      curve[i] = Math.sign(x) * y;
    }
    shaper.curve = curve;
    shaper.oversample = "none";
    const level = ctx.createGain();
    input.connect(scale);
    scale.connect(shaper);
    shaper.connect(level);
    return level;
  }

  function install() {
    const A = B.A;
    if (FX.installed || !A.ctx || !A.src) return;
    const ctx = A.ctx;
    FX.lp = ctx.createBiquadFilter(); FX.lp.type = "lowpass"; FX.lp.frequency.value = 22000; FX.lp.Q.value = 0.707;
    FX.hs = ctx.createBiquadFilter(); FX.hs.type = "highshelf"; FX.hs.frequency.value = 5000; FX.hs.gain.value = 0;
    FX.mid = ctx.createBiquadFilter(); FX.mid.type = "peaking"; FX.mid.frequency.value = 450; FX.mid.Q.value = 0.8; FX.mid.gain.value = 0;
    FX.bass = ctx.createBiquadFilter(); FX.bass.type = "lowshelf"; FX.bass.frequency.value = 130; FX.bass.gain.value = 0;
    FX.hp = ctx.createBiquadFilter(); FX.hp.type = "highpass"; FX.hp.frequency.value = 20; FX.hp.Q.value = 0.707;
    FX.dry = ctx.createGain(); FX.dry.gain.value = 1;
    FX.wet = ctx.createGain(); FX.wet.gain.value = 0;
    FX.conv = ctx.createConvolver(); FX.conv.buffer = makeHall(ctx);
    FX.out = ctx.createGain(); FX.out.gain.value = 1;

    A.src.disconnect();
    A.src.connect(FX.hp);
    FX.hp.connect(FX.lp);
    FX.lp.connect(FX.hs);
    FX.hs.connect(FX.mid);
    FX.mid.connect(FX.bass);
    FX.bass.connect(FX.dry);
    FX.dry.connect(FX.out);
    FX.bass.connect(FX.conv);
    FX.conv.connect(FX.wet);
    FX.wet.connect(FX.out);
    // 节拍分析仍直接读原始信号，鼓点检测不受听感影响
    A.src.connect(A.ban);

    FX.crackle = ctx.createBufferSource();
    FX.crackle.buffer = makeCrackle(ctx);
    FX.crackle.loop = true;
    FX.crackleTone = ctx.createBiquadFilter();
    FX.crackleTone.type = "bandpass";
    FX.crackleTone.frequency.value = 3200;
    FX.crackleTone.Q.value = 0.45;
    FX.crackleGain = ctx.createGain();
    FX.crackleGain.gain.value = 0;
    FX.crackle.connect(FX.crackleTone);
    FX.crackleTone.connect(FX.crackleGain);
    // 音乐和唱片底噪先混合，再统一限制峰值；原声只处理接近满刻度的尖峰。
    FX.mix = ctx.createGain();
    FX.mix.channelCount = 2;
    FX.mix.channelCountMode = "explicit";
    FX.mix.channelInterpretation = "speakers";
    FX.out.connect(FX.mix);
    FX.crackleGain.connect(FX.mix);
    FX.originalMix = makeSafetyLimiter(ctx, FX.mix, 0.94, 0.995);
    FX.protectedMix = makeSafetyLimiter(ctx, FX.mix, 0.70, 0.97);
    FX.originalMix.gain.value = mode === "flat" ? 1 : 0;
    FX.protectedMix.gain.value = mode === "flat" ? 0 : 1;
    FX.originalMix.connect(A.an);
    FX.protectedMix.connect(A.an);
    FX.crackle.start();
    FX.installed = true;
  }

  function ramp(param, value) {
    const A = B.A;
    if (!param || !A.ctx) return;
    param.setTargetAtTime(value, A.ctx.currentTime, 0.04);
  }

  function activeMedia() { return B.au(); }

  function syncCrackle() {
    if (!FX.installed) return;
    const m = activeMedia();
    const playing = m && !m.paused && !m.ended;
    const vol = m ? (m.muted ? 0 : m.volume) : 0;
    const target = mode === "vinyl" && playing ? 0.42 * vol : 0;
    ramp(FX.crackleGain.gain, target);
  }

  function applyTone() {
    if (!FX.installed) return;
    const eq = B.au() === B.graphAudio; // 跨域电台不经过音频图，均衡对它无效
    const m = eq ? mode : "flat";
    const set = {
      flat:  { hp: 20,  lp: 22000, hs: 0,  mid: 0,   bass: 0, dry: 1,    wet: 0 },
      vinyl: { hp: 90,  lp: 5200,  hs: -9, mid: 4.5, bass: 2, dry: 0.82, wet: 0 },
      bass:  { hp: 20,  lp: 22000, hs: 0,  mid: -1,  bass: 10, dry: 0.58, wet: 0 },
      hall:  { hp: 20,  lp: 22000, hs: 0,  mid: 0,   bass: 0, dry: 0.78, wet: 0.62 },
    }[m];
    ramp(FX.hp.frequency, set.hp);
    ramp(FX.lp.frequency, set.lp);
    ramp(FX.hs.gain, set.hs);
    ramp(FX.mid.gain, set.mid);
    ramp(FX.bass.gain, set.bass);
    ramp(FX.dry.gain, set.dry);
    ramp(FX.wet.gain, set.wet);
    ramp(FX.originalMix.gain, mode === "flat" ? 1 : 0);
    ramp(FX.protectedMix.gain, mode === "flat" ? 0 : 1);
  }

  function renderNote() {
    const note = document.getElementById("fxNote");
    if (!note) return;
    const remote = B.au() !== B.graphAudio;
    if (remote && mode !== "flat") {
      note.hidden = false;
      note.textContent = mode === "vinyl"
        ? "这组电台的音频不能做均衡，黑胶的唱片底噪和噼啪声仍会叠加上去。"
        : "这组电台的音频不能做均衡，这个听感只对曲库里的 DJ、Lofi、古典曲目生效。";
    } else {
      note.hidden = true;
      note.textContent = "";
    }
  }

  function renderButtons() {
    document.querySelectorAll("#soundFx .sfx").forEach((b) => {
      const on = b.dataset.sound === mode;
      b.classList.toggle("on", on);
      b.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }

  function refresh() {
    applyTone();
    syncCrackle();
    renderNote();
    renderButtons();
  }

  function setMode(next, save) {
    if (!MODES.includes(next)) next = "flat";
    mode = next;
    if (save !== false) B.lsSet(KEY, mode);
    if (mode !== "flat" || FX.installed) {
      B.initAudio();
      if (B.A.ctx && B.A.ctx.state === "suspended") B.A.ctx.resume().catch(() => {});
      install();
    }
    refresh();
  }

  document.querySelectorAll("#soundFx .sfx").forEach((b) => {
    b.addEventListener("click", () => setMode(b.dataset.sound));
  });

  // 播放、暂停、切歌、音量变化后同步底噪
  for (const el of [B.graphAudio, ...B.slots]) {
    for (const ev of ["play", "playing", "pause", "ended", "emptied", "volumechange"]) {
      el.addEventListener(ev, () => setTimeout(refresh, 0));
    }
  }
  const vol = document.getElementById("vol");
  if (vol) vol.addEventListener("input", () => setTimeout(syncCrackle, 0));

  // 播放开始时音频上下文才创建；initAudio 末尾会调用这里把效果链接进去
  window.DJFxInstall = () => { install(); refresh(); };

  renderButtons();
  window.DJSound = {
    set: setMode,
    state: () => ({
      mode,
      installed: FX.installed,
      remote: B.au() !== B.graphAudio,
      params: FX.installed ? {
        hp: FX.hp.frequency.value, lp: FX.lp.frequency.value, hs: FX.hs.gain.value,
        mid: FX.mid.gain.value, bass: FX.bass.gain.value, dry: FX.dry.gain.value, wet: FX.wet.gain.value,
        crackle: FX.crackleGain.gain.value,
      } : null,
      crackleNode: FX.crackleGain || null,
      outNode: FX.out || null,
      ctx: B.A.ctx,
    }),
  };
})();

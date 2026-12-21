/* DJ Visualizer —— WebGL 音频反应渲染器（v1.0 重做）
 *
 * v0.3 被判定「太丑」的根因：元素堆砌。细密放射柱像刺猬、白色峰值帽散成噪点、
 * 内圈波形是乱麻线、中心一坨白雾、外层还有几道残留圆弧 —— 每个元素都在抢注意力。
 *
 * v1.0 的做法（一个主体 + 一层地面 + 真实辉光 + 两色克制）：
 *   主体 = 一张黑胶唱片（会转，有反光，有中心标签）+ 一圈粗环形频谱（留缝、渐变、带辉光）
 *   背景 = 只有一层透视网格地面 + 地平线，亮度跟着低频走
 *   动感 = 唱片转 + 频谱跳 + 网格冲 + 鼓点能量环 + 镜头呼吸推近
 *   配色 = 青 #00F0FF / 品红 #FF2BD6 两个主色，底色近黑，白色只用于极少量高光
 *   删掉 = 峰值帽、内圈波形环、中心雾团、放射线、扫描线、颗粒噪点
 */
(function () {
  const VS = `
attribute vec2 aPos;
void main(){ gl_Position = vec4(aPos, 0.0, 1.0); }`;

  const FS = `
precision highp float;
uniform vec2 uRes;
uniform float uTime, uBass, uMid, uHigh, uLevel, uPulse, uDown, uPower, uScroll, uSpin, uCx;
uniform sampler2D uFreq;

const float TAU = 6.2831853;
const vec3 CYAN = vec3(0.00, 0.94, 1.00);
const vec3 MAG  = vec3(1.00, 0.17, 0.84);
const vec3 VIO  = vec3(0.48, 0.17, 1.00);
const vec3 INK  = vec3(0.016, 0.008, 0.042);

#ifdef GL_OES_standard_derivatives
  #define AA(x) fwidth(x)
#else
  #define AA(x) 0.004
#endif

float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }

float spec(float x){ return texture2D(uFreq, vec2(clamp(x, 0.0, 1.0), 0.5)).r; }

/* 抗锯齿细线：d = 到线心的距离，w = 线宽 */
float thin(float d, float w){ return 1.0 - smoothstep(w, w + AA(d) * 1.5, abs(d)); }

/* ---------- 背景：天空渐变 + 透视网格地面 + 地平线 ---------- */
vec3 ground(vec2 p, float hz, out float haze){
  vec3 col = vec3(0.0);
  haze = 0.0;
  if (p.y < hz) {
    float d = hz - p.y;                    // 离地平线多远
    float z = 1.0 / (d + 0.010);
    vec2 g = vec2(p.x * z * 1.55, z * 1.05 + uScroll);
    vec2 f = abs(fract(g) - 0.5);
    vec2 aa = AA(g) * 1.3;
    float line = max(1.0 - smoothstep(0.0, aa.x, f.x), 1.0 - smoothstep(0.0, aa.y, f.y));
    float fade = smoothstep(0.0, 0.04, d) * exp(-d * 1.05);
    vec3 tint = mix(MAG, CYAN, smoothstep(0.0, 0.55, d));   // 近处青、远处品红
    col += tint * line * fade * (0.10 + 0.30 * uBass);
    haze = exp(-d * 5.0);
  }
  /* 地平线：一条细亮线 + 一条很窄的辉光（不做成雾墙）。鼓点时一起亮一下 */
  col += MAG * thin(p.y - hz, 0.0014) * (0.55 + 0.45 * uBass + 0.90 * uPulse);
  col += MAG * exp(-abs(p.y - hz) * 34.0) * (0.10 + 0.22 * uBass + 0.45 * uPulse);
  return col;
}

/* ---------- 主体：黑胶唱片 ---------- */
vec3 vinyl(vec2 p, float r, float a, float R0){
  vec3 col = vec3(0.0);
  float edge = 1.0 - smoothstep(R0 - 0.002, R0 + 0.002, r);
  if (edge <= 0.0) return col;

  /* 盘面：近黑 + 极细同心纹（只在反光方向显形） */
  float groove = 0.5 + 0.5 * sin(r * 1150.0);
  float rr = (r - R0 * 0.36) / (R0 * 0.64);            // 0 = 标签外沿，1 = 盘外沿
  float band = smoothstep(0.0, 0.06, rr) * (1.0 - smoothstep(0.94, 1.0, rr));

  /* 反光：两道固定方向的扇形高光（真实唱片就是这样，不随盘转） */
  float sh = pow(abs(cos(a - 0.62)), 10.0) + 0.55 * pow(abs(cos(a - 0.62 - 1.5708)), 16.0);
  float shine = sh * smoothstep(0.0, 1.0, rr) * (0.35 + 0.65 * groove);

  vec3 disc = vec3(0.012, 0.011, 0.020) + vec3(0.08, 0.09, 0.13) * shine * 0.42;
  disc += mix(CYAN, MAG, 0.5 + 0.5 * sin(a * 1.0 + r * 6.0)) * 0.022 * groove * band;
  disc *= band * 0.85 + 0.15;

  /* 中心标签：深色渐变圆盘，上面有一个随盘转的缺口 —— 转没转一眼看得见 */
  float lr = R0 * 0.36;
  float lab = 1.0 - smoothstep(lr - 0.003, lr + 0.003, r);
  float sa = a - uSpin;
  vec3 labc = mix(vec3(0.05, 0.16, 0.22), vec3(0.22, 0.05, 0.24), smoothstep(-lr, lr, p.y));
  labc = mix(labc, mix(CYAN, MAG, 0.5 + 0.5 * cos(sa)), 0.34);
  labc += mix(CYAN, MAG, 0.5) * 0.10 * (0.5 + 0.5 * cos(sa * 2.0));
  /* 缺口：标签边缘的一道弧形刻痕 */
  float notch = smoothstep(0.10, 0.16, abs(fract(sa / TAU) - 0.5)) *
                smoothstep(lr * 0.42, lr * 0.50, r) * (1.0 - smoothstep(lr * 0.82, lr * 0.92, r));
  labc = mix(labc, vec3(0.02, 0.01, 0.04), notch * 0.92);
  /* 中心轴孔 */
  float hole = 1.0 - smoothstep(R0 * 0.035, R0 * 0.045, r);

  col += mix(disc, labc, lab);
  col = mix(col, vec3(0.01, 0.008, 0.02), hole);
  /* 盘外沿一道细高光，把主体从背景里"抠"出来。鼓点时外沿闪一下 */
  col += mix(CYAN, MAG, 0.5) * thin(r - R0, 0.0016) * (0.35 + 0.45 * uBass + 1.50 * uPulse);
  return col * edge;
}

/* ---------- 外圈：粗环形频谱（带辉光） ---------- */
vec3 bars(vec2 p, float r, float a, float R0, float len){
  float am = abs(fract(a / TAU + 0.25) * 2.0 - 1.0);     // 0 = 正下方（低频），1 = 正上方（高频）
  float N = 30.0;
  float bi = floor(am * N), bf = fract(am * N);
  float xi = (bi + 0.5) / N;
  float v = spec(xi);
  float edge = 0.5 - abs(bf - 0.5);
  float bar = smoothstep(0.26, 0.30, edge);              // 柱占约 48%，缝隙留足才不显乱
  float hgt = 0.012 + v * len;
  float base = R0 + 0.006;
  float top = base + hgt;

  /* 青 → 紫 → 品红三段插值：中间那截直接混会发灰，所以走一个饱和的紫 */
  vec3 bc = am < 0.5 ? mix(CYAN, VIO, am * 2.0) : mix(VIO, MAG, am * 2.0 - 1.0);
  float body = bar * smoothstep(base, base + 0.003, r) * (1.0 - smoothstep(top, top + 0.004, r));
  float tip = smoothstep(0.45, 1.0, (r - base) / max(hgt, 0.001));

  vec3 col = bc * body * (0.72 + 0.30 * tip);
  col += vec3(1.0) * body * tip * tip * 0.12;                        // 柱顶少量提亮（不是白色帽子）
  /* 辉光：柱顶之上的一小段柔光，越高越淡 */
  col += bc * bar * step(top, r) * exp(-(r - top) * 46.0) * 0.26 * (0.4 + 0.6 * v);
  return col;
}

/* 鼓点冲击环：从盘沿向外扩的一圈粗环。刚砸下时最粗最亮，越扩越细越淡。
 * v1.3.0：原来只有 1.8px 的细线，1440 宽屏幕上几乎看不见，改成随脉冲变粗。 */
float shock(float r, float R0, float amp, float w0){
  float t = 1.0 - uPulse;                      // 0 = 刚砸下，1 = 快散完
  float sr = R0 + 0.012 + t * amp;
  return thin(r - sr, w0 + 0.0075 * uPulse) * uPulse;
}

void main(){
  vec2 q = (gl_FragCoord.xy - 0.5 * uRes) / uRes.y;
  q.x -= uCx;                                                  // 主体中心跟着曲库开合左右挪
  /* 镜头：鼓点推近 —— 这是「一眼看得见鼓点」的主要手势。
   * v1.2.0 只有 4%（1440 宽屏上就是几个像素），用户反馈完全看不出鼓点；
   * v1.3.0 提到 10.5%，重拍再叠 3.5%。 */
  q *= 1.0 - (0.105 * uPulse + 0.035 * uDown + 0.012 * uBass) * uPower;
  /* 轻微倾斜：整体随低频晃一下，动感来自这里 */
  float tilt = 0.016 * uBass * uPower * sin(uTime * 0.9);
  q = mat2(cos(tilt), -sin(tilt), sin(tilt), cos(tilt)) * q;

  vec2 qg = q;                                                  // 地面用原坐标：地平线留在可视区
  q.y += 0.048;                                                // 主体整体上移，柱子不被底部 DJ 台挡
  float r = length(q), a = atan(q.y, q.x);
  float hz = -0.250;

  /* 背景底色：纯黑（v1.2.0 用户要求）。地平线附近留一点极淡的墨色过渡，
     只为让透视网格有落脚点，不改变「底是纯黑」的观感。 */
  vec3 col = mix(vec3(0.0), INK * 0.9, smoothstep(0.85, hz, qg.y));
  float haze;
  col += ground(qg, hz, haze);

  float R0 = 0.200 + 0.010 * uBass + 0.042 * uPulse * uPower;

  /* 主体背后一圈很淡的光晕，把唱片从地面上"托"起来（克制，不是雾团） */
  col += mix(CYAN, MAG, 0.5) * exp(-max(r - R0, 0.0) * 7.0) * (0.045 + 0.085 * uBass);

  col += bars(q, r, a, R0, 0.185 + 0.030 * uPulse);
  col += vinyl(q, r, a, R0);
  /* 每拍一圈冲击环；重拍再叠第二圈、更远更粗 */
  col += mix(CYAN, MAG, 0.5 + 0.5 * sin(a * 2.0)) * shock(r, R0, 0.24, 0.0030) * 1.15 * uPower;
  col += mix(MAG, CYAN, 0.5 + 0.5 * sin(a * 3.0)) * shock(r, R0, 0.34, 0.0022) * 0.90 * uDown * uPower;

  col *= 1.0 + 0.16 * uPulse * uPower;                     // 整屏随拍提亮一下
  col = 1.0 - exp(-col * 1.10);                                // 色调映射：压住高光，暗部更沉
  col = pow(max(col, 0.0), vec3(0.94));
  float l = dot(col, vec3(0.299, 0.587, 0.114));
  col = mix(vec3(l), col, 1.16);
  col *= 1.0 - 0.28 * smoothstep(0.46, 1.12, length(q));       // 暗角
  col += (hash(gl_FragCoord.xy + fract(uTime) * 91.7) - 0.5) * 0.010;   // 抖动防色带

  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}`;

  let gl = null, prog = null, U = {}, texF = null;
  let W = 1, H = 1, t0 = 0, last = 0, scroll = 0, spin = 0;
  const N = 512;
  const dF = new Uint8Array(N * 4), sm = new Float32Array(N);

  function shader(type, src) {
    const s = gl.createShader(type);
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      throw new Error("着色器编译失败：" + gl.getShaderInfoLog(s));
    }
    return s;
  }

  function init(cv) {
    gl = cv.getContext("webgl", { antialias: false, alpha: false, preserveDrawingBuffer: false });
    if (!gl) return false;
    const ext = gl.getExtension("OES_standard_derivatives");
    const fs = (ext ? "#extension GL_OES_standard_derivatives : enable\n" : "") + FS;
    prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, fs));
    gl.bindAttribLocation(prog, 0, "aPos");
    gl.linkProgram(prog);
    if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
      throw new Error("着色器链接失败：" + gl.getProgramInfoLog(prog));
    }
    gl.useProgram(prog);
    const buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, buf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);

    ["uRes", "uTime", "uBass", "uMid", "uHigh", "uLevel", "uPulse", "uDown", "uPower",
      "uScroll", "uSpin", "uCx", "uFreq"].forEach((n) => { U[n] = gl.getUniformLocation(prog, n); });

    texF = gl.createTexture();
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texF);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    gl.uniform1i(U.uFreq, 0);
    t0 = last = performance.now();
    return true;
  }

  function resize(w, h) { W = w; H = h; if (gl) gl.viewport(0, 0, w, h); }

  /** o: {freq, bass, mid, high, level, pulse, down, sens, power, smooth, cx} */
  function draw(o) {
    if (!gl) return;
    const now = performance.now();
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    const freq = o.freq;
    const gain = 0.68 + 0.58 * (o.sens == null ? 0.5 : o.sens);

    /* 网格滚动按低频积分：鼓点一来地面往前冲 */
    scroll = (scroll + dt * (0.45 + 1.8 * o.bass)) % 1.0;
    /* 唱片转角：恒速 + 鼓点加速 */
    spin = (spin + dt * (1.05 + 1.6 * o.bass)) % (Math.PI * 2);

    /* 频谱：线性 bin → 对数频率轴重采样 + 时间平滑
     * 跟随速度由「平滑」参数决定（只影响柱子的视觉阻尼，绝不影响鼓点检测） */
    const sm0 = o.smooth == null ? 0.72 : o.smooth;
    const k = 1 - Math.exp(-dt * (6 + (1 - sm0) * 44));
    for (let i = 0; i < N; i++) {
      const x = i / (N - 1);
      const b = Math.min(1023, Math.floor(Math.pow(x, 2.2) * 420) + 1);
      const v = Math.min(255, Math.pow(freq[b] / 255, 2.0) * 255 * gain);
      sm[i] += (v - sm[i]) * k;
      dF[i * 4] = sm[i];
      dF[i * 4 + 3] = 255;
    }
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texF);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, N, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, dF);

    gl.uniform2f(U.uRes, W, H);
    gl.uniform1f(U.uTime, (now - t0) / 1000);
    gl.uniform1f(U.uBass, o.bass);
    gl.uniform1f(U.uMid, o.mid);
    gl.uniform1f(U.uHigh, o.high);
    gl.uniform1f(U.uLevel, o.level);
    gl.uniform1f(U.uPulse, o.pulse);
    gl.uniform1f(U.uDown, o.down || 0);
    gl.uniform1f(U.uPower, o.power == null ? 1 : o.power);
    gl.uniform1f(U.uScroll, scroll);
    gl.uniform1f(U.uSpin, spin);
    gl.uniform1f(U.uCx, o.cx || 0);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  window.VIZ = { init, resize, draw };
})();

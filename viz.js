/* DJ Visualizer —— WebGL 音频反应渲染器
 * 单全屏四边形 + 片元着色器；频谱 / 波形以纹理喂入。
 * 主题：0 赛博朋克 / 1 悠扬 / 2 高能
 * 频谱纹理 R = 平滑后的幅度（对数频率轴），G = 峰值帽高度
 *
 * v0.3 审美重做：从「到处发光」改成「一个主体 + 一个背景层」。
 *   - 主体：中央圆形频谱（左右对称、低频在下），实心锐利柱 + 白色峰值帽
 *   - 背景：只有一层透视网格地面 + 地平线，亮度由低频驱动
 *   - 配色：青 #00F0FF + 品红 #FF2BD6 两主色，底色近黑，不再四色循环
 *   - 删掉：隧道环、辐条、飞散光点、扫描线、颗粒噪点
 *   - 线条全部走 fwidth 抗锯齿，不同分辨率下线宽一致
 */
(function () {
  const VS = `
attribute vec2 aPos;
void main(){ gl_Position = vec4(aPos, 0.0, 1.0); }`;

  const FS = `
precision highp float;
uniform vec2 uRes;
uniform float uTime, uBass, uMid, uHigh, uLevel, uPulse, uPower, uScroll;
uniform int uTheme;
uniform sampler2D uFreq, uWave;

const float TAU = 6.2831853;
const vec3 CYAN = vec3(0.0, 0.94, 1.0);
const vec3 MAG  = vec3(1.0, 0.17, 0.84);
const vec3 VIO  = vec3(0.48, 0.17, 1.0);

#ifdef GL_OES_standard_derivatives
  #define AA(x) fwidth(x)
#else
  #define AA(x) 0.004
#endif

float hash(vec2 p){ return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453); }
float noise(vec2 p){
  vec2 i = floor(p), f = fract(p); f = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), f.x),
             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), f.x), f.y);
}
float fbm(vec2 p){
  float a = 0.5, s = 0.0;
  for (int i = 0; i < 5; i++) { s += a * noise(p); p = p * 2.02 + vec2(1.7, 9.2); a *= 0.5; }
  return s;
}

float spec(float x){ return texture2D(uFreq, vec2(clamp(x, 0.0, 1.0), 0.5)).r; }
float peak(float x){ return texture2D(uFreq, vec2(clamp(x, 0.0, 1.0), 0.5)).g; }
float wave(float x){ return texture2D(uWave, vec2(fract(x), 0.5)).r * 2.0 - 1.0; }

/* 抗锯齿细线：d 到线心的距离，w 线宽 */
float thin(float d, float w){ return 1.0 - smoothstep(w, w + AA(d) * 1.5, abs(d)); }

/* 中央圆形频谱：左右对称、低频在下 */
void ring(vec2 p, float r, float a, float N, float R0, float len,
          out vec3 bc, out float m, out float bar, out float hgt){
  float am = abs(fract(a / TAU + 0.25) * 2.0 - 1.0);     // 0 = 正下方，1 = 正上方
  float bi = floor(am * N);
  float bf = fract(am * N);
  float xi = (bi + 0.5) / N;
  float v = spec(xi);
  float edge = 0.5 - abs(bf - 0.5);                       // 柱内到缝的距离
  bar = smoothstep(0.34, 0.38, edge);                      // 柱占约 72%，留一道窄缝
  hgt = 0.010 + v * len;
  float radial = smoothstep(R0, R0 + 0.002, r) * (1.0 - smoothstep(R0 + hgt, R0 + hgt + 0.004, r));
  m = bar * radial;
  bc = mix(CYAN, MAG, smoothstep(0.05, 0.95, am));
  float tip = smoothstep(0.50, 1.0, (r - R0) / max(hgt, 0.001));
  bc = mix(bc, vec3(1.0), 0.22 * tip);                     // 柱顶提亮，拉开层次
}

/* 峰值帽：白色小段，挂在柱顶上方 */
float cap(float r, float a, float N, float R0, float len){
  float am = abs(fract(a / TAU + 0.25) * 2.0 - 1.0);
  float bf = fract(am * N);
  float xi = (floor(am * N) + 0.5) / N;
  float edge = 0.5 - abs(bf - 0.5);
  float bar = smoothstep(0.34, 0.38, edge);
  float cr = R0 + 0.016 + peak(xi) * len;
  return bar * thin(r - cr, 0.003);
}

/* 透视网格地面：唯一背景层。uScroll 在 JS 里按低频积分，速度跟着鼓点冲 */
vec3 ground(vec2 p, float hz, vec3 tint){
  vec3 col = vec3(0.0);
  if (p.y < hz) {
    float d = hz - p.y;
    float z = 1.0 / (d + 0.012);
    vec2 g = vec2(p.x * z * 1.4, z * 0.9 + uScroll);
    vec2 f = abs(fract(g) - 0.5);
    vec2 aa = AA(g) * 1.4;
    float line = max(1.0 - smoothstep(0.0, aa.x, f.x), 1.0 - smoothstep(0.0, aa.y, f.y));
    float fade = smoothstep(0.0, 0.05, d) * exp(-d * 1.1);
    col += tint * line * fade * (0.16 + 0.46 * uBass);
  }
  col += MAG * exp(-abs(p.y - hz) * 60.0) * (0.25 + 0.45 * uBass);   // 地平线亮线
  return col;
}

/* 鼓点冲击环：uPulse 每次被触发就向外扩一圈并淡出 */
float shock(float r, float R0, float amp){
  float sr = R0 + 0.03 + (1.0 - uPulse) * amp;
  return thin(r - sr, 0.0022) * uPulse;
}

/* ---------- 0 赛博朋克：圆形频谱 + 透视网格地面 ---------- */
vec3 cyber(vec2 p, float r, float a){
  float hz = -0.24;                                        // 地平线
  vec3 col = mix(vec3(0.010, 0.005, 0.030), vec3(0.050, 0.010, 0.105), smoothstep(0.80, hz, p.y));
  col += VIO * 0.09 * exp(-abs(p.y - hz) * 5.0);
  col += ground(p, hz, CYAN);

  float R0 = 0.175 + 0.012 * uBass + 0.024 * uPulse * uPower;
  vec3 bc; float m, bar, hgt;
  ring(p, r, a, 48.0, R0, 0.25, bc, m, bar, hgt);
  col += bc * m * 0.95;
  col += bc * bar * exp(-max(r - (R0 + hgt), 0.0) * 34.0) * step(R0, r) * 0.22;   // 柱顶短辉光
  col += cap(r, a, 48.0, R0, 0.25) * vec3(1.0) * 0.85;
  col += bc * shock(r, R0, 0.24) * 0.55 * uPower;

  // 内圈波形环 + 基线环
  float wr = R0 - 0.048 + wave(a / TAU) * 0.026;
  col += vec3(0.82, 0.97, 1.0) * thin(r - wr, 0.0018) * 0.80;
  col += bc * thin(r - R0, 0.0016) * 0.45;

  // 中心：干净的细环 + 一个小光点，不铺雾
  col += bc * thin(r - 0.046, 0.0016) * 0.45;
  col += vec3(1.0) * exp(-r * r * 9000.0) * (0.35 + 0.65 * uBass);
  return col;
}

/* ---------- 1 悠扬：极光 + 底部频谱柱 + 一条波形线 ---------- */
vec3 serene(vec2 p, float r, float a){
  vec3 col = mix(vec3(0.008, 0.022, 0.045), vec3(0.030, 0.060, 0.100), smoothstep(1.0, 0.0, r));
  float t = uTime * 0.05;
  float n1 = fbm(vec2(p.x * 1.3 + t, p.y * 2.0 - t * 0.6));
  float n2 = fbm(vec2(p.x * 1.9 - t * 0.7, p.y * 1.5 + t * 0.4) + n1 * 1.1);
  float band = smoothstep(0.50, 0.78, n2) * smoothstep(0.62, 0.0, abs(p.y - 0.10));
  vec3 c1 = vec3(0.05, 0.90, 0.72), c2 = vec3(0.42, 0.34, 1.0);
  vec3 aur = mix(c1, c2, smoothstep(0.30, 0.75, n1));
  col += aur * band * (0.42 + 0.55 * uLevel);

  // 底部频谱柱
  float x = p.x * 0.5 + 0.5;
  float N = 48.0;
  float bf = fract(x * N);
  float xi = (floor(x * N) + 0.5) / N;
  float v = spec(xi);
  float base = -0.36;
  float hgt = v * 0.24;
  float edge = 0.5 - abs(bf - 0.5);
  float bar = smoothstep(0.28, 0.32, edge);
  float body = bar * smoothstep(base, base + 0.003, p.y) * (1.0 - smoothstep(base + hgt, base + hgt + 0.006, p.y));
  col += mix(c1, c2, x) * body * 0.80;

  // 波形线
  float ry = base + 0.035 + wave(x * 1.5 + uTime * 0.02) * 0.028 + v * 0.045;
  col += vec3(0.80, 0.95, 1.0) * thin(p.y - ry, 0.0018) * 0.55;
  return col;
}

/* ---------- 2 高能：放射光 + 网格地面 + 冲击波 + 密频谱 ---------- */
vec3 rave(vec2 p, float r, float a){
  float hz = -0.26;
  vec3 col = mix(vec3(0.014, 0.004, 0.030), vec3(0.060, 0.008, 0.085), smoothstep(0.85, hz, p.y));
  // 放射光：只在低频上来时显形
  float n = noise(vec2(a * 3.0, uTime * 0.4));
  col += MAG * pow(n, 3.0) * smoothstep(0.15, 0.95, r) * (0.10 + 0.45 * uBass);
  col += ground(p, hz, MAG);

  for (int i = 0; i < 2; i++) {
    float ph = fract(uTime * 0.30 + float(i) * 0.5);
    float rr = 0.27 + ph * 0.70;
    col += mix(MAG, CYAN, ph) * thin(r - rr, 0.0022) * (1.0 - ph) * (1.0 - ph) * 0.55;
  }

  float R0 = 0.155 + 0.014 * uBass + 0.028 * uPulse * uPower;
  vec3 bc; float m, bar, hgt;
  ring(p, r, a, 56.0, R0, 0.22, bc, m, bar, hgt);
  col += bc * m * 1.0;
  col += bc * bar * exp(-max(r - (R0 + hgt), 0.0) * 32.0) * step(R0, r) * 0.24;
  col += cap(r, a, 56.0, R0, 0.22) * vec3(1.0) * 0.85;
  col += bc * shock(r, R0, 0.30) * 0.65 * uPower;

  float wr = R0 - 0.040 + wave(a / TAU) * 0.022;
  col += vec3(1.0, 0.90, 0.98) * thin(r - wr, 0.0016) * 0.70;
  col += MAG * thin(r - 0.040, 0.0016) * 0.45;
  col += vec3(1.0, 0.85, 0.95) * exp(-r * r * 9000.0) * (0.35 + 0.80 * uPulse);
  return col;
}

void main(){
  vec2 p = (gl_FragCoord.xy - 0.5 * uRes) / uRes.y;
  p *= 1.0 - (0.045 * uPulse + 0.015 * uBass) * uPower;   // 鼓点推近镜头
  float r = length(p), a = atan(p.y, p.x);

  vec3 col;
  if (uTheme == 1) col = serene(p, r, a);
  else if (uTheme == 2) col = rave(p, r, a);
  else col = cyber(p, r, a);

  col = 1.0 - exp(-col * 1.25);                            // 色调映射：压住高光，避免过曝
  col = pow(max(col, 0.0), vec3(0.95));
  float l = dot(col, vec3(0.299, 0.587, 0.114));
  col = mix(vec3(l), col, 1.20);                           // 饱和度克制在 1.2
  col *= 1.0 - 0.25 * smoothstep(0.50, 1.15, r);           // 暗角
  col += (hash(gl_FragCoord.xy + fract(uTime) * 91.7) - 0.5) * 0.012;   // 轻微抖动，防色带

  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}`;

  let gl = null, prog = null, U = {}, texF = null, texW = null;
  let W = 1, H = 1, t0 = 0, last = 0, scroll = 0;
  const N = 512, NW = 1024;
  const dF = new Uint8Array(N * 4), dW = new Uint8Array(NW * 4);
  const sm = new Float32Array(N), pk = new Float32Array(N);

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
    // fwidth 抗锯齿需要这个扩展；拿不到就退回固定线宽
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

    ["uRes", "uTime", "uBass", "uMid", "uHigh", "uLevel", "uPulse", "uPower", "uScroll", "uTheme",
      "uFreq", "uWave"].forEach((n) => { U[n] = gl.getUniformLocation(prog, n); });

    function mkTex(unit) {
      const t = gl.createTexture();
      gl.activeTexture(gl.TEXTURE0 + unit);
      gl.bindTexture(gl.TEXTURE_2D, t);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
      gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
      return t;
    }
    texF = mkTex(0); texW = mkTex(1);
    gl.uniform1i(U.uFreq, 0);
    gl.uniform1i(U.uWave, 1);
    t0 = last = performance.now();
    return true;
  }

  function resize(w, h) {
    W = w; H = h;
    if (gl) gl.viewport(0, 0, w, h);
  }

  function draw(o) {
    if (!gl) return;
    const now = performance.now();
    const dt = Math.min(0.1, (now - last) / 1000); last = now;
    const freq = o.freq, wave = o.time || o.wave;
    const gain = 0.85 + 0.75 * (o.sens || 0.5);
    const THEME = { cyber: 0, serene: 1, rave: 2 };
    const theme = typeof o.theme === "string" ? (THEME[o.theme] || 0) : (o.theme | 0);

    // 网格滚动位移按低频积分：鼓点一来地面就往前冲，动感来自这里
    scroll = (scroll + dt * (0.55 + 1.9 * o.bass)) % 1.0;

    // 时间平滑按 dt 算（原来固定 0.38/帧，帧率一变手感就变）
    const k = 1 - Math.exp(-dt * 18);
    for (let i = 0; i < N; i++) {
      const x = i / (N - 1);
      const b = Math.min(1023, Math.floor(Math.pow(x, 2.2) * 420) + 1);
      const v = Math.min(255, Math.pow(freq[b] / 255, 2.0) * 255 * gain);
      sm[i] += (v - sm[i]) * k;
      pk[i] = sm[i] > pk[i] ? sm[i] : Math.max(sm[i], pk[i] - dt * 140);
      dF[i * 4] = sm[i];
      dF[i * 4 + 1] = pk[i];
      dF[i * 4 + 3] = 255;
    }
    for (let i = 0; i < NW; i++) {
      dW[i * 4] = wave[i % wave.length];
      dW[i * 4 + 3] = 255;
    }

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, texF);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, N, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, dF);
    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, texW);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, NW, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, dW);

    gl.uniform2f(U.uRes, W, H);
    gl.uniform1f(U.uTime, (now - t0) / 1000);
    gl.uniform1f(U.uBass, o.bass);
    gl.uniform1f(U.uMid, o.mid);
    gl.uniform1f(U.uHigh, o.high);
    gl.uniform1f(U.uLevel, o.level);
    gl.uniform1f(U.uPulse, o.pulse);
    gl.uniform1f(U.uPower, o.power == null ? 1 : o.power);
    gl.uniform1f(U.uScroll, scroll);
    gl.uniform1i(U.uTheme, theme);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  window.VIZ = { init, resize, draw };
})();

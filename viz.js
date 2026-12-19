/* DJ Visualizer —— WebGL 音频反应渲染器
 * 单全屏四边形 + 片元着色器；频谱 / 波形以纹理喂入。
 * 主题：0 赛博朋克 / 1 悠扬 / 2 高能
 * 频谱纹理 R = 平滑后的幅度（对数频率轴），G = 峰值帽高度
 */
(function () {
  const VS = `
attribute vec2 aPos;
void main(){ gl_Position = vec4(aPos, 0.0, 1.0); }`;

  const FS = `
precision highp float;
uniform vec2 uRes;
uniform float uTime, uBass, uMid, uHigh, uLevel, uPulse, uPower;
uniform int uTheme;
uniform sampler2D uFreq, uWave;

const float TAU = 6.2831853;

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

// 赛博霓虹：青 → 紫 → 品红 → 橙
vec3 neon(float t){
  vec3 c1 = vec3(0.0, 0.95, 1.0), c2 = vec3(0.55, 0.25, 1.0);
  vec3 c3 = vec3(1.0, 0.15, 0.75), c4 = vec3(1.0, 0.55, 0.1);
  float k = fract(t) * 4.0;
  if (k < 1.0) return mix(c1, c2, k);
  if (k < 2.0) return mix(c2, c3, k - 1.0);
  if (k < 3.0) return mix(c3, c4, k - 2.0);
  return mix(c4, c1, k - 3.0);
}

/* ---------- 0 赛博朋克：霓虹隧道 + 柱状频谱环 + 波形环 + 透视网格 ---------- */
vec3 cyber(vec2 p, float r, float a){
  vec3 col = mix(vec3(0.010, 0.0, 0.030), vec3(0.035, 0.0, 0.085), smoothstep(0.95, 0.0, r));

  // 隧道：向内流动的同心环 + 径向线
  float rr = 1.0 / (r + 0.08);
  float rings = smoothstep(0.40, 0.5, abs(fract(rr * 0.55 - uTime * 0.30) - 0.5) * 2.0);
  float spokes = smoothstep(0.45, 0.5, abs(fract(a / TAU * 20.0) - 0.5) * 2.0);
  col += vec3(0.40, 0.18, 1.0) * (rings * 0.08 + spokes * 0.05)
       * smoothstep(0.18, 0.75, r) * (0.45 + 0.9 * uLevel);

  // 透视网格地面
  float hz = -0.16;
  if (p.y < hz) {
    float z = 1.0 / (hz - p.y + 0.02);
    vec2 g = vec2(p.x * z * 1.3, z * 1.8 + uTime * 1.2);
    float lx = smoothstep(0.44, 0.5, abs(fract(g.x) - 0.5) * 2.0);
    float ly = smoothstep(0.44, 0.5, abs(fract(g.y) - 0.5) * 2.0);
    float fade = smoothstep(0.0, 0.35, hz - p.y);
    col += vec3(0.0, 0.85, 1.0) * max(lx, ly) * 0.6 * fade * (0.5 + 0.9 * uBass);
  }
  col += vec3(1.0, 0.2, 0.8) * exp(-abs(p.y - hz) * 90.0) * (0.35 + 0.7 * uBass);

  // 柱状频谱环（左右对称，低频在下）
  float N = 60.0;
  float am = abs(fract(a / TAU + 0.25) * 2.0 - 1.0);
  float bf = fract(am * N);
  float xi = (floor(am * N) + 0.5) / N;
  float v = spec(xi);
  float R0 = 0.165 + 0.02 * uBass;
  float hgt = 0.02 + v * 0.18;
  float inBar = smoothstep(0.06, 0.16, bf) * smoothstep(0.94, 0.84, bf);
  float body = inBar * smoothstep(R0 - 0.003, R0 + 0.003, r)
                      * smoothstep(R0 + hgt + 0.004, R0 + hgt - 0.004, r);
  vec3 bc = neon(am * 0.85 + uTime * 0.03);
  float grad = mix(1.0, 0.45, clamp((r - R0) / max(hgt, 0.001), 0.0, 1.0));
  col += bc * body * (0.55 + 0.60 * grad);

  // 峰值帽
  float capR = R0 + 0.030 + peak(xi) * 0.18;
  col += vec3(1.0) * inBar * smoothstep(0.006, 0.0, abs(r - capR)) * 0.7;

  // 柱外辉光 + 环带柔光
  col += bc * exp(-max(r - (R0 + hgt), 0.0) * 22.0) * inBar * 0.22 * step(R0, r);
  col += bc * exp(-abs(r - R0 - hgt * 0.5) * 7.0) * v * 0.10;

  // 内圈波形环
  float wr = R0 - 0.035 + wave(a / TAU * 2.0 + uTime * 0.04) * 0.035;
  col += vec3(0.80, 0.96, 1.0) * smoothstep(0.005, 0.0, abs(r - wr)) * 0.75;
  col += vec3(0.20, 0.70, 1.0) * exp(-abs(r - wr) * 40.0) * 0.18;

  // 中心光核 + 环线
  col += neon(uTime * 0.05 + 0.2) * exp(-r * r * 700.0) * (0.25 + 0.8 * uBass);
  col += bc * smoothstep(0.004, 0.0, abs(r - R0)) * 0.55;

  // 飞散光点
  vec2 q = p * 6.0;
  vec2 id = floor(q), f = fract(q) - 0.5;
  float hsh = hash(id);
  vec2 off = (vec2(hash(id + 3.1), hash(id + 7.7)) - 0.5) * 0.6;
  float dt = smoothstep(0.09, 0.0, length(f - off)) * step(0.82, hsh);
  col += vec3(0.6, 0.9, 1.0) * dt * (0.5 + 0.5 * sin(uTime * 3.0 + hsh * 40.0))
       * (0.3 + uHigh * 1.6) * smoothstep(0.25, 0.6, r);
  return col * mix(0.45, 1.0, smoothstep(0.0, 0.16, r));   // 圆盘内压暗，突出波形环
}

/* ---------- 1 悠扬：极光流体 + 呼吸光晕 + 频谱丝带 + 光尘（不闪） ---------- */
vec3 serene(vec2 p, float r, float a){
  vec3 col = mix(vec3(0.01, 0.03, 0.07), vec3(0.04, 0.08, 0.14), smoothstep(1.0, 0.0, r));
  float t = uTime * 0.06;
  float n1 = fbm(vec2(p.x * 1.4 + t, p.y * 2.2 - t * 0.6));
  float n2 = fbm(vec2(p.x * 2.1 - t * 0.7, p.y * 1.7 + t * 0.4) + n1 * 1.2);
  float band = smoothstep(0.46, 0.74, n2) * smoothstep(0.70, 0.0, abs(p.y - 0.08));
  vec3 c1 = vec3(0.05, 0.95, 0.75), c2 = vec3(0.45, 0.35, 1.0), c3 = vec3(1.0, 0.40, 0.75);
  vec3 aur = mix(mix(c1, c2, smoothstep(0.25, 0.75, n1)), c3, smoothstep(0.55, 0.95, n2) * 0.7);
  col += aur * band * (0.50 + 0.85 * uLevel);

  float br = 0.5 + 0.5 * sin(uTime * 0.9);
  col += vec3(0.55, 0.75, 1.0) * exp(-r * r * 9.0) * (0.10 + 0.22 * br + 0.40 * uBass);

  float x = p.x * 0.5 + 0.5;
  float N = 64.0;
  float bf = fract(x * N);
  float xi = (floor(x * N) + 0.5) / N;
  float v = spec(xi);
  float base = -0.30;
  float hgt = v * 0.17;
  float inBar = smoothstep(0.0, 0.25, bf) * smoothstep(1.0, 0.75, bf);
  float bar = inBar * smoothstep(base - 0.002, base + 0.002, p.y)
                    * smoothstep(base + hgt + 0.012, base + hgt - 0.012, p.y);
  col += mix(c1, c2, x) * bar * 0.6;

  float ry = base + 0.02 + wave(x * 1.5 + uTime * 0.02) * 0.03 + v * 0.05;
  col += vec3(0.80, 0.95, 1.0) * smoothstep(0.004, 0.0, abs(p.y - ry)) * 0.55;

  vec2 q = p * 5.0 + vec2(0.0, -uTime * 0.05);
  vec2 id = floor(q), f = fract(q) - 0.5;
  float hsh = hash(id);
  vec2 off = (vec2(hash(id + 2.3), hash(id + 5.9)) - 0.5) * 0.7;
  float d = smoothstep(0.07, 0.0, length(f - off)) * step(0.75, hsh);
  col += vec3(0.9, 0.95, 1.0) * d * (0.25 + 0.25 * sin(uTime * 1.3 + hsh * 30.0));
  return col;
}

/* ---------- 2 高能：放射光束 + 冲击波环 + 径向频谱 + 速度线 ---------- */
vec3 rave(vec2 p, float r, float a){
  vec3 col = vec3(0.012, 0.0, 0.03);
  float n = noise(vec2(a * 5.0, uTime * 0.6));
  float beams = pow(n, 4.0) * smoothstep(0.06, 0.90, r);
  vec3 bc = neon(a / TAU + uTime * 0.07);
  col += bc * beams * (0.30 + 0.75 * uBass);

  for (int i = 0; i < 3; i++) {
    float ph = fract(uTime * 0.32 + float(i) / 3.0);
    float rr2 = 0.12 + ph * 0.85;
    float ring = smoothstep(0.010, 0.0, abs(r - rr2)) * (1.0 - ph) * (1.0 - ph);
    col += mix(vec3(1.0, 0.30, 0.80), vec3(0.20, 0.90, 1.0), ph) * ring * (0.7 + 1.3 * uPulse);
  }

  float am = abs(fract(a / TAU + 0.25) * 2.0 - 1.0);
  float bf = fract(am * 90.0);
  float xi = (floor(am * 90.0) + 0.5) / 90.0;
  float v = spec(xi);
  float R0 = 0.10;
  float hgt = 0.015 + v * 0.15;
  float inBar = smoothstep(0.12, 0.26, bf) * smoothstep(0.88, 0.74, bf);
  float body = inBar * smoothstep(R0, R0 + 0.004, r)
                      * smoothstep(R0 + hgt + 0.004, R0 + hgt - 0.004, r);
  col += neon(am + 0.35) * body * 1.15;
  col += neon(am + 0.35) * exp(-max(r - R0 - hgt, 0.0) * 20.0) * inBar * 0.45 * step(R0, r);

  col += vec3(1.0, 0.45, 0.90) * exp(-r * r * 900.0) * (0.30 + 1.2 * uPulse);

  float sp = smoothstep(0.48, 0.5, abs(fract(a / TAU * 40.0 + uTime * 0.2) - 0.5) * 2.0);
  col += vec3(1.0) * sp * smoothstep(0.35, 1.0, r) * uHigh * 0.40;
  return col;
}

void main(){
  vec2 p = (gl_FragCoord.xy - 0.5 * uRes) / uRes.y;
  p *= 1.0 - 0.07 * uPulse * uPower;          // 鼓点推近镜头
  float r = length(p), a = atan(p.y, p.x);

  vec3 col;
  if (uTheme == 1) col = serene(p, r, a);
  else if (uTheme == 2) col = rave(p, r, a);
  else col = cyber(p, r, a);

  if (uTheme != 1) col += vec3(0.9, 0.5, 1.0) * uPulse * uPower * 0.05;
  col *= 0.94 + 0.06 * sin(gl_FragCoord.y * 1.6);          // 扫描线

  col = 1.0 - exp(-col * 1.45);                            // 色调映射
  col = pow(max(col, 0.0), vec3(0.92));
  float l = dot(col, vec3(0.299, 0.587, 0.114));
  col = mix(vec3(l), col, 1.50);                           // 提饱和
  col *= 1.0 - 0.22 * smoothstep(0.45, 1.10, r);           // 暗角
  col += (hash(gl_FragCoord.xy + fract(uTime) * 91.7) - 0.5) * 0.025;

  gl_FragColor = vec4(clamp(col, 0.0, 1.0), 1.0);
}`;

  let gl = null, prog = null, U = {}, texF = null, texW = null;
  let W = 1, H = 1, t0 = 0, last = 0;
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
    prog = gl.createProgram();
    gl.attachShader(prog, shader(gl.VERTEX_SHADER, VS));
    gl.attachShader(prog, shader(gl.FRAGMENT_SHADER, FS));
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

    ["uRes", "uTime", "uBass", "uMid", "uHigh", "uLevel", "uPulse", "uPower", "uTheme",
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
    const freq = o.freq, wave = o.wave || o.time;
    const gain = 0.75 + 0.7 * (o.sens || 0.5);
    const THEME = { cyber: 0, serene: 1, rave: 2 };
    const theme = typeof o.theme === "string" ? (THEME[o.theme] || 0) : (o.theme | 0);

    // 对数频率轴重采样 + 压缩 + 时间平滑 + 峰值帽
    for (let i = 0; i < N; i++) {
      const x = i / (N - 1);
      const b = Math.min(1023, Math.floor(Math.pow(x, 2.2) * 420) + 1);
      const v = Math.min(255, Math.pow(freq[b] / 255, 2.2) * 255 * gain);
      sm[i] += (v - sm[i]) * 0.38;
      pk[i] = sm[i] > pk[i] ? sm[i] : Math.max(sm[i], pk[i] - dt * 150);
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
    gl.uniform1i(U.uTheme, theme);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }

  window.VIZ = { init, resize, draw };
})();

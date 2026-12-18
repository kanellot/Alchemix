// Pass 1: Geological Rock Height & Chip Map (Alchemix BG2 procedural stone)
// Migrated from pruebas de diseño UI/bg2-svg-defs.js (ADR-011)
precision highp float;
uniform vec2 u_res;
uniform float u_dpr;
uniform float u_seedOffset;

vec2 hash22(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.xx + p3.yz) * p3.zy);
}

float hash21(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}

float vnoise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  float a = hash21(i);
  float b = hash21(i + vec2(1.0, 0.0));
  float c = hash21(i + vec2(0.0, 1.0));
  float d = hash21(i + vec2(1.0, 1.0));
  return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

float fbm(vec2 p) {
  float v = 0.0;
  float a = 0.5;
  mat2 rot = mat2(0.80, 0.60, -0.60, 0.80);
  v += a * vnoise(p); p = rot * p * 2.04 + vec2(13.1, 7.7); a *= 0.5;
  v += a * vnoise(p); p = rot * p * 2.04 + vec2(13.1, 7.7); a *= 0.5;
  v += a * vnoise(p); p = rot * p * 2.04 + vec2(13.1, 7.7); a *= 0.5;
  v += a * vnoise(p);
  return v;
}

float ridgedFbm(vec2 p) {
  float v = 0.0;
  float a = 0.5;
  mat2 rot = mat2(0.80, 0.60, -0.60, 0.80);
  float n;
  n = 1.0 - abs(vnoise(p) * 2.0 - 1.0); v += a * n * n; p = rot * p * 2.12 + vec2(5.9, 17.3); a *= 0.5;
  n = 1.0 - abs(vnoise(p) * 2.0 - 1.0); v += a * n * n; p = rot * p * 2.12 + vec2(5.9, 17.3); a *= 0.5;
  n = 1.0 - abs(vnoise(p) * 2.0 - 1.0); v += a * n * n; p = rot * p * 2.12 + vec2(5.9, 17.3); a *= 0.5;
  n = 1.0 - abs(vnoise(p) * 2.0 - 1.0); v += a * n * n;
  return v;
}

vec3 voronoiRock(vec2 p) {
  vec2 n = floor(p);
  vec2 f = fract(p);
  float md1 = 8.0;
  float md2 = 8.0;
  vec2 mr = vec2(0.0);
  vec2 bestId = vec2(0.0);

  for (int j = -1; j <= 1; j++) {
    for (int i = -1; i <= 1; i++) {
      vec2 g = vec2(float(i), float(j));
      vec2 o = hash22(n + g);
      vec2 r = g + (0.12 + 0.76 * o) - f;
      float d = dot(r, r);
      if (d < md1) {
        md2 = md1;
        md1 = d;
        mr = r;
        bestId = n + g;
      } else if (d < md2) {
        md2 = d;
      }
    }
  }
  float edge = sqrt(md2) - sqrt(md1);
  vec2 tilt = hash22(bestId + 19.1) - 0.5;
  return vec3(edge, hash21(bestId + 47.7), dot(mr, tilt));
}

void main() {
  vec2 p0 = vec2(gl_FragCoord.x / u_dpr, (u_res.y * u_dpr - gl_FragCoord.y) / u_dpr);
  vec2 p = p0 + vec2(u_seedOffset * 97.0, u_seedOffset * 61.0);

  vec2 warpLow = vec2(fbm(p * 0.017), fbm(p * 0.017 + vec2(29.3, 14.7))) * 22.0;
  vec2 warpHigh = vec2(fbm(p * 0.075 + 5.2), fbm(p * 0.075 + vec2(43.1, 19.8))) * 6.8;
  vec2 pw = p + warpLow + warpHigh;

  float ridgeField = ridgedFbm(p * 0.036 + warpHigh * 0.05);
  float dentField = fbm(p * 0.048 + warpLow * 0.03 + 17.4);
  float craters = smoothstep(0.54, 0.76, dentField) * 0.48;
  float ridges = pow(ridgeField, 1.7) * 0.36;

  float pit1 = vnoise(p * 0.095 + warpHigh * 0.08) * vnoise(p * 0.21 + 11.4);
  float pockmarks = smoothstep(0.42, 0.64, pit1) * 0.38;

  float grain = (ridgedFbm(p * 0.17) - 0.45) * 0.15
    + (vnoise(p * 0.55) - 0.5) * 0.09
    + (vnoise(p * 1.2) - 0.5) * 0.045;

  float mask1 = smoothstep(0.47, 0.70, fbm(p * 0.009 + 41.2));
  float mask2 = smoothstep(0.50, 0.74, fbm(p * 0.022 + 83.7));

  vec3 v1 = voronoiRock(pw * 0.0125);
  float crack1 = (1.0 - smoothstep(0.0, 0.038, v1.x)) * mask1;

  vec3 v2 = voronoiRock((p + warpHigh * 1.3) * 0.030);
  float crack2 = (1.0 - smoothstep(0.0, 0.048, v2.x)) * mask2;

  float shelves = (v1.z * 0.22 + (v1.y - 0.5) * 0.14) * mask1;

  float hBase = ridges - craters - pockmarks + grain + shelves;
  float cracks = crack1 * 0.90 + crack2 * 0.46;
  float hRock = hBase - cracks;

  vec2 ps = p0 + vec2(u_seedOffset * 37.0, u_seedOffset * 23.0);
  float fineC = (vnoise(ps * 0.22) - 0.5) * 1.55 + (vnoise(ps * 0.07) - 0.5) * 0.85;
  float bigBite = smoothstep(0.76, 0.92, ridgedFbm(ps * 0.026 + 3.1)) * 6.8;
  float edgeC = fineC + bigBite;

  float minCloud = fbm(p * 0.021 + 6.4);
  float medMottle = fbm(p * 0.072 + 21.8);
  float darkBlotch = smoothstep(0.56, 0.82, fbm(p * 0.045 + 39.1));
  float alb = mix(0.22, 0.62, smoothstep(0.18, 0.64, minCloud));
  alb = mix(alb, 0.92, smoothstep(0.54, 0.88, medMottle) * 0.55);
  alb *= (1.0 - darkBlotch * 0.26);
  alb *= (0.89 + 0.22 * vnoise(p * 0.75));

  gl_FragColor = vec4(
    clamp((hRock + 1.6) / 2.8, 0.0, 1.0),
    clamp((edgeC + 4.0) / 14.0, 0.0, 1.0),
    clamp((fineC + 3.0) / 6.0, 0.0, 1.0),
    clamp(alb, 0.0, 1.0)
  );
}

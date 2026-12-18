// Pass 3: Final Lighting, Self-Shadowing & Cavity AO Composite (Alchemix BG2)
// Migrated from pruebas de diseño UI/bg2-svg-defs.js (ADR-011)
precision highp float;
uniform vec2 u_res;
uniform float u_dpr;
uniform float u_isModal;
uniform sampler2D u_rockTex;
uniform sampler2D u_uiTex;

float sampleFullH(vec2 uv) {
  vec4 rk = texture2D(u_rockTex, uv);
  vec4 ui = texture2D(u_uiTex, uv);
  return (ui.r * 5.0 - 2.5) + (rk.r * 2.8 - 1.6) * ui.b;
}

float sampleUiH(vec2 uv) {
  return texture2D(u_uiTex, uv).r * 5.0 - 2.5;
}

void main() {
  vec2 pxSize = 1.0 / u_res;
  vec2 uv = gl_FragCoord.xy / (u_res * u_dpr);

  vec4 uiC = texture2D(u_uiTex, uv);
  if (u_isModal > 0.5 && uiC.a <= 0.01) {
    gl_FragColor = vec4(0.0, 0.0, 0.0, 0.0);
    return;
  }

  vec4 rkC = texture2D(u_rockTex, uv);
  float uiH = uiC.r * 5.0 - 2.5;
  float hC = uiH + (rkC.r * 2.8 - 1.6) * uiC.b;
  float mat = uiC.g * 2.0;

  float eps = 0.9;
  float hRight = sampleFullH(uv + vec2(eps * pxSize.x, 0.0));
  float hDown  = sampleFullH(uv - vec2(0.0, eps * pxSize.y));

  vec3 N = normalize(vec3(-(hRight - hC) / eps, -(hDown - hC) / eps, 0.58));
  vec3 L = normalize(vec3(-0.65, -0.68, 0.55));
  vec3 Hvec = normalize(L + vec3(0.0, 0.0, 1.0));

  float diff = max(dot(N, L), 0.0);
  float spec = pow(max(dot(N, Hvec), 0.0), 15.0);

  vec2 uvLightStep = normalize(vec2(-0.65, 0.68)) * pxSize;
  float shadow = 1.0;
  for (int s = 1; s <= 6; s++) {
    float dist = float(s) * 2.4;
    float shUi = sampleUiH(uv + uvLightStep * dist);
    float rayH = uiH + dist * 0.115;
    if (shUi > rayH) shadow -= (shUi - rayH) * 0.60;
  }
  float hUpLeft = sampleFullH(uv + uvLightStep * 1.5);
  if (hUpLeft > hC + 0.14) shadow -= (hUpLeft - hC - 0.14) * 0.62;
  shadow = clamp(shadow, 0.10, 1.0);

  float cavityAO = smoothstep(-2.05, 0.18, hC);

  vec3 deepSlate = vec3(0.11, 0.15, 0.16);
  vec3 brightSlate = vec3(0.49, 0.58, 0.59);
  vec3 rockAlbedo = mix(deepSlate, brightSlate, rkC.a);

  if (mat < 0.64) {
    rockAlbedo *= mix(0.84, 1.14, clamp(mat * 1.8, 0.0, 1.0));
  } else if (mat < 0.82) {
    rockAlbedo *= 0.64;
    cavityAO = max(cavityAO, 0.72);
  } else if (mat < 1.5) {
    rockAlbedo = mix(rockAlbedo, vec3(0.030, 0.044, 0.046), clamp(mat, 0.0, 0.96));
  } else {
    rockAlbedo = mix(rockAlbedo, vec3(0.062, 0.084, 0.088), clamp(mat - 1.0, 0.0, 0.92));
  }

  vec3 col = rockAlbedo * ((0.26 + 1.16 * diff * shadow) * cavityAO);

  float bevelHighlight = smoothstep(0.55, 0.93, diff) * shadow * cavityAO;
  if (mat < 0.85) {
    col += vec3(0.36, 0.42, 0.42) * bevelHighlight * (0.52 + 0.48 * spec);
    col += vec3(0.40, 0.45, 0.45) * spec * shadow * cavityAO * 0.40;
  }

  if (mat > 1.08 && mat < 1.88) {
    col += vec3(0.34, 0.39, 0.38) * 0.62;
  }

  col *= (1.0 - dot(uv - 0.5, uv - 0.5) * 0.18);
  col = pow(clamp(col, 0.0, 1.0), vec3(0.95));

  gl_FragColor = vec4(col, u_isModal > 0.5 ? uiC.a : 1.0);
}

// Pass 2: Per-Element UI Sculpting Shader (Alchemix BG2 procedural stone)
// Migrated from pruebas de diseño UI/bg2-svg-defs.js (ADR-011)
precision highp float;
uniform vec2 u_res;
uniform float u_dpr;
uniform sampler2D u_rockTex;
uniform vec4 u_elemRect;
uniform vec4 u_elemMeta;

float sdBox(vec2 p, vec2 b) {
  vec2 d = abs(p) - b;
  return length(max(d, 0.0)) + min(max(d.x, d.y), 0.0);
}

float sdChamferBox(vec2 p, vec2 b, float ch) {
  vec2 d = abs(p) - b;
  return max(max(d.x, d.y), (d.x + d.y + ch) * 0.70710678);
}

float sdReturnGuard(vec2 lp, vec2 b) {
  vec2 outerB = b + vec2(14.0, 11.5);
  float mainFrame = sdChamferBox(lp, outerB, 3.2);
  float topStep = sdChamferBox(lp - vec2(-b.x * 0.18, -outerB.y - 2.0), vec2(b.x * 0.64, 4.8), 4.4);
  float footL = sdChamferBox(lp - vec2(-b.x * 0.62, outerB.y + 1.9), vec2(b.x * 0.36, 4.4), 4.0);
  float footR = sdChamferBox(lp - vec2( b.x * 0.52, outerB.y + 1.9), vec2(b.x * 0.46, 4.4), 4.0);
  float botNotch = sdChamferBox(lp - vec2(-b.x * 0.06, outerB.y + 1.7), vec2(b.x * 0.32, 5.0), 4.0);
  return max(min(mainFrame, min(topStep, min(footL, footR))), -botNotch);
}

void main() {
  vec2 uv = gl_FragCoord.xy / (u_res * u_dpr);
  vec2 p = vec2(gl_FragCoord.x / u_dpr, (u_res.y * u_dpr - gl_FragCoord.y) / u_dpr);

  vec4 rk = texture2D(u_rockTex, uv);
  float chip = rk.g * 14.0 - 4.0;
  float fineChip = rk.b * 6.0 - 3.0;

  float t = u_elemMeta.x;
  float press = u_elemMeta.y;
  float isModal = u_elemMeta.z;

  if (t < 0.5) {
    float h = 0.0;
    float mat = isModal > 0.5 ? 0.38 : 0.0;
    float alpha = 1.0;
    vec2 winHalf = u_res * 0.5;
    if (isModal > 0.5) {
      float dMod = sdBox(p - winHalf, winHalf - vec2(10.0)) + chip * 1.35;
      alpha = 1.0 - smoothstep(-0.4, 0.8, dMod);
      if (dMod > -8.0) h -= smoothstep(-8.0, 0.5, dMod) * 1.75;
    } else {
      float dWin = sdBox(p - winHalf, winHalf - vec2(5.0)) + chip * 0.85;
      if (dWin > -7.0) h -= smoothstep(-7.0, 1.0, dWin) * 1.40;
    }
    gl_FragColor = vec4((h + 2.5) / 5.0, mat / 2.0, 1.0, alpha);
    return;
  }

  vec2 halfS = u_elemRect.zw * 0.5;
  vec2 center = u_elemRect.xy + halfS;
  vec2 lp = p - center;

  float h = 0.0;
  float mat = -1.0;
  float rockScale = 1.0;
  bool touched = false;

  if (t < 1.5) {
    float d = sdBox(lp, halfS) + chip * 0.45;
    if (d < 5.0) {
      touched = true;
      float groove = 1.0 - smoothstep(0.0, 2.8, abs(d));
      h = smoothstep(2.5, -3.5, d) * 0.36 - groove * 1.30;
      if (d < 0.0) mat = 0.32;
    }
  } else if (t < 2.5) {
    float d = sdBox(lp, halfS) + chip * 0.65;
    if (d < 6.0) {
      touched = true;
      if (d >= -0.3 && d < 3.8) {
        float g = 1.0 - abs((d - 1.75) / 2.05);
        h -= clamp(g, 0.0, 1.0) * 1.40;
      }
      if (d < 0.0) {
        float bevel = smoothstep(0.0, -5.0, d);
        float innerGroove = 1.0 - smoothstep(0.0, 1.4, abs(d + 6.5));
        h += bevel * 0.72 - innerGroove * 0.40;
        mat = 0.44;
        rockScale = 0.82;
      }
    }
  } else if (t < 3.5) {
    float d = sdBox(lp, halfS) + fineChip * 0.85;
    if (d < 5.0) {
      touched = true;
      if (d >= 0.0) {
        h = (1.0 - d / 5.0) * 0.24;
      } else {
        float sink = smoothstep(0.0, -3.8, d);
        h = -1.75 * sink;
        mat = smoothstep(-1.0, -3.8, d);
        rockScale = mix(1.0, 0.16, sink);
      }
    }
  } else if (t < 4.5) {
    float d = sdBox(lp, halfS) + fineChip * 0.92 + (chip - fineChip) * 0.34;
    if (d < 6.5) {
      touched = true;
      if (d >= -0.5 && d < 4.5) {
        float tr = clamp(1.0 - abs((d - 2.0) / 2.5), 0.0, 1.0);
        h = -tr * 2.15;
        if (d > 0.15 && d < 3.8) mat = 0.95;
      }
      if (d < 0.0) {
        float targetZ = mix(0.84, -0.80, press);
        float edgeBevel = smoothstep(0.0, -3.6, d);
        float innerGroove = 1.0 - smoothstep(0.0, 1.3, abs(d + 4.8));
        float innerLip = 1.0 - smoothstep(0.0, 1.4, abs(d + 6.6));
        h = mix(-1.85, targetZ, edgeBevel) - innerGroove * 0.62 + innerLip * 0.18;
        mat = mix(0.56, 0.20, press);
        rockScale = 0.68;
      }
    }
  } else if (t < 5.5) {
    float dGuard = sdReturnGuard(lp, halfS) + chip * 0.68;
    float dBtn = sdBox(lp, halfS) + fineChip * 0.92;
    if (dGuard < 6.5) {
      touched = true;
      if (dGuard < 0.0 && dBtn >= 3.8) {
        float outerBevel = smoothstep(0.0, -5.4, dGuard);
        float innerBevel = smoothstep(3.8, 7.5, dBtn);
        float collarGroove = (1.0 - smoothstep(0.0, 1.3, abs(dGuard + 5.6))) * 0.30;
        h = outerBevel * (1.25 + 0.62 * innerBevel) - collarGroove;
        mat = 0.58;
        rockScale = 0.76;
      }
      if (dBtn >= -0.5 && dBtn < 4.2) {
        float tr = clamp(1.0 - abs((dBtn - 1.85) / 2.35), 0.0, 1.0);
        h = min(h, -2.15 * tr);
        if (dBtn > 0.15 && dBtn < 3.6) mat = 0.96;
      }
      if (dBtn < 0.0) {
        float targetZ = mix(0.92, -0.82, press);
        float edgeBevel = smoothstep(0.0, -3.6, dBtn);
        float innerGroove = 1.0 - smoothstep(0.0, 1.3, abs(dBtn + 4.8));
        float innerLip = 1.0 - smoothstep(0.0, 1.4, abs(dBtn + 6.6));
        h = mix(-1.90, targetZ, edgeBevel) - innerGroove * 0.62 + innerLip * 0.18;
        mat = mix(0.56, 0.20, press);
        rockScale = 0.68;
      }
    }
  } else if (t < 6.5) {
    float d = sdBox(lp, halfS) + chip * 0.85;
    if (d < 5.5) {
      touched = true;
      if (d >= -0.3 && d < 3.8) {
        float tr = clamp(1.0 - abs((d - 1.75) / 2.05), 0.0, 1.0);
        h = -tr * 1.45;
      }
      if (d < 0.0) {
        float bevel = smoothstep(0.0, -5.0, d);
        float innerTrench = 1.0 - smoothstep(0.0, 1.6, abs(d + 6.2));
        float innerFace = smoothstep(-6.5, -8.5, d);
        h = bevel * 1.18 - innerTrench * 0.75 - innerFace * 0.18;
        mat = 0.52;
        rockScale = mix(0.75, 0.44, innerFace);
      }
    }
  } else if (t < 7.5) {
    float rad = min(halfS.x, halfS.y);
    float d = (length(lp) - rad) + fineChip * 0.78;
    if (d < 5.5) {
      touched = true;
      if (d >= -0.5 && d < 4.0) {
        float tr = clamp(1.0 - abs((d - 1.75) / 2.25), 0.0, 1.0);
        h = -tr * 2.0;
        if (d > 0.15 && d < 3.3) mat = 0.95;
      }
      if (d < 0.0) {
        float targetZ = mix(0.82, -0.75, press);
        float bevel = smoothstep(0.0, -3.2, d);
        float ringGroove = 1.0 - smoothstep(0.0, 1.2, abs(d + 4.6));
        h = mix(-1.80, targetZ, bevel) - ringGroove * 0.52;
        mat = mix(0.56, 0.20, press);
        rockScale = 0.55;
      }
    }
  } else if (t < 8.5) {
    float d = sdBox(lp, halfS) + fineChip * 0.35;
    if (d < 3.0) {
      touched = true;
      float sink = smoothstep(2.2, -1.8, d);
      h = -sink * 1.55;
      mat = sink * 0.94;
      rockScale = mix(1.0, 0.18, sink);
    }
  } else if (t < 9.5) {
    float dOuter = sdBox(lp, halfS + vec2(6.5, 5.5)) + chip * 0.95;
    float dInner = sdBox(lp, halfS) + fineChip * 0.45;
    if (dOuter < 4.0) {
      touched = true;
      if (dOuter < 0.0 && dInner >= 0.0) {
        float ob = smoothstep(0.0, -3.8, dOuter);
        float ib = smoothstep(0.0, 2.8, dInner);
        h = ob * (0.95 + 0.36 * ib);
        mat = 0.55;
        rockScale = 0.68;
      } else if (dInner < 0.0) {
        float sink = smoothstep(0.0, -2.5, dInner);
        h = mix(0.7, -1.20, sink);
        mat = mix(0.55, 2.0, smoothstep(-0.8, -2.6, dInner));
        rockScale = 0.22;
      }
    }
  } else if (t < 10.5) {
    float d = sdBox(lp, halfS) + fineChip * 0.55;
    if (d < 0.5) {
      touched = true;
      float sink = smoothstep(0.0, -2.5, d);
      h = -1.25 * sink;
      mat = 0.92 * smoothstep(-0.6, -2.5, d);
      rockScale = 0.25;
    }
  } else if (t < 11.5) {
    float d = sdBox(lp, halfS) + chip * 0.62;
    if (d < 5.0) {
      touched = true;
      if (d >= 0.0) {
        h = (1.0 - d / 5.0) * 0.22;
        mat = 0.25;
      } else {
        float sink = smoothstep(0.0, -5.5, d);
        float innerGroove = 1.0 - smoothstep(0.0, 1.6, abs(d + 2.2));
        h = -1.15 * sink - innerGroove * 0.35;
        mat = mix(0.25, 0.72, sink);
        rockScale = 0.85;
      }
    }
  }

  if (!touched) discard;
  if (mat < 0.0) mat = isModal > 0.5 ? 0.38 : 0.0;
  gl_FragColor = vec4(
    clamp((h + 2.5) / 5.0, 0.0, 1.0),
    clamp(mat / 2.0, 0.0, 1.0),
    rockScale,
    1.0
  );
}

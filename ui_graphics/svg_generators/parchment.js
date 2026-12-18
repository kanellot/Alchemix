/**
 * Alchemix BG2 procedural antique vellum parchment SVG generator (ADR-011).
 * Migrated from pruebas de diseño UI/bg2-svg-defs.js for build-time baking.
 */

export const SVG_NS = "http://www.w3.org/2000/svg";

export function buildAuthenticBG2ScrollPath(w, h, m, seed, isRow = false) {
  let s = seed * 1664525 + 1013904223;
  const rand = () => {
    s = (s * 1664525 + 1013904223) % 4294967296;
    return s / 4294967296;
  };

  const pts = [];
  const stepsX = 34;
  const stepsY = isRow ? 9 : 22;
  const waveAmp = isRow ? 2.8 : 4.6;
  const phase1 = rand() * 6.28;
  const phase2 = rand() * 6.28;

  const cTL = 2.0 + rand() * (isRow ? 3.5 : 7.0);
  const cTR = 2.0 + rand() * (isRow ? 4.0 : 8.0);
  const cBR = 2.0 + rand() * (isRow ? 3.5 : 7.5);
  const cBL = 2.0 + rand() * (isRow ? 4.0 : 8.0);

  pts.push([m + cTL * 0.4, m + cTL]);
  for (let i = 1; i < stepsX; i++) {
    const t = i / stepsX;
    const x = m + t * (w - 2 * m);
    let dy =
      Math.sin(t * 7.5 + phase1) * (waveAmp * 0.65) +
      (rand() - 0.5) * (waveAmp * 0.9);
    if (i > 3 && i < stepsX - 3 && rand() > 0.83) {
      dy += isRow ? 5.5 : 11.0;
    }
    pts.push([x, m + dy]);
  }
  pts.push([w - m - cTR * 0.4, m + cTR * 0.7]);

  for (let i = 1; i < stepsY; i++) {
    const t = i / stepsY;
    const y = m + t * (h - 2 * m);
    let dx =
      Math.cos(t * 6.2 + phase2) * (waveAmp * 0.55) +
      (rand() - 0.5) * (waveAmp * 0.9);
    if (!isRow && i > 2 && i < stepsY - 2 && rand() > 0.80) {
      dx -= 9.5;
    }
    pts.push([w - m + dx, y]);
  }
  pts.push([w - m - cBR * 0.5, h - m - cBR * 0.6]);

  for (let i = 1; i < stepsX; i++) {
    const t = i / stepsX;
    const x = w - m - t * (w - 2 * m);
    let dy =
      Math.sin(t * 8.1 + phase2) * (waveAmp * 0.65) +
      (rand() - 0.5) * (waveAmp * 0.9);
    if (i > 3 && i < stepsX - 3 && rand() > 0.83) {
      dy -= isRow ? 5.5 : 10.5;
    }
    pts.push([x, h - m + dy]);
  }
  pts.push([m + cBL * 0.6, h - m - cBL * 0.5]);

  for (let i = 1; i < stepsY; i++) {
    const t = i / stepsY;
    const y = h - m - t * (h - 2 * m);
    let dx =
      Math.sin(t * 5.8 + phase1) * (waveAmp * 0.55) +
      (rand() - 0.5) * (waveAmp * 0.9);
    if (!isRow && i > 2 && i < stepsY - 2 && rand() > 0.80) {
      dx += 9.5;
    }
    pts.push([m + dx, y]);
  }

  return "M " + pts.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" L ") + " Z";
}

export function buildParchmentSVG({
  idx = 0,
  isRow = false,
  noRod = false,
  selected = false,
  width = 420,
  height = isRow ? 100 : 232,
} = {}) {
  const m = 13;
  const seed = 47 + idx * 37;
  const fidTex = `bg2-parch-tex-${idx}`;
  const fidEdge = `bg2-parch-edge-${idx}`;
  const gradId = `bg2-parch-grad-${idx}`;
  const rodGrad = `bg2-parch-rod-${idx}`;
  const clipId = `bg2-parch-clip-${idx}`;
  const sheetPath = buildAuthenticBG2ScrollPath(width, height, m, seed, isRow);

  let rightDecor = "";
  let selFrame = "";
  if (!isRow && !noRod) {
    const rx = width - m - 24;
    const topY = m + 17;
    const botY = height - m - 17;
    let diamonds = "";
    for (let y = topY + 6; y < botY - 10; y += 12) {
      diamonds += `<path d="M ${rx + 10} ${y} L ${rx + 14} ${y + 6} L ${rx + 10} ${y + 12} L ${rx + 6} ${y + 6} Z"/>`;
    }
    rightDecor = `
      <g>
        <g stroke="#5c2b12" stroke-width="1.05" fill="none" stroke-opacity="0.58">
          <line x1="${rx + 5}" y1="${topY}" x2="${rx + 5}" y2="${botY}"/>
          ${diamonds}
        </g>
        <rect x="${rx - 1}" y="${topY}" width="5.2" height="${botY - topY}" fill="#261104" fill-opacity="0.58"/>
        <rect x="${rx - 3.2}" y="${topY + 4}" width="4.4" height="${botY - topY - 8}" fill="url(#${rodGrad})" stroke="#381a06" stroke-width="0.75"/>
        <path d="M ${rx - 5.2} ${topY + 5} L ${rx + 3.2} ${topY + 5} L ${rx + 1.2} ${topY - 3} L ${rx - 3.2} ${topY - 3} Z" fill="#9c6c34" stroke="#341806" stroke-width="1"/>
        <circle cx="${rx - 1}" cy="${topY - 4.6}" r="2.7" fill="#caa060" stroke="#341806" stroke-width="0.9"/>
        <path d="M ${rx - 5.2} ${botY - 5} L ${rx + 3.2} ${botY - 5} L ${rx + 1.2} ${botY + 3} L ${rx - 3.2} ${botY + 3} Z" fill="#9c6c34" stroke="#341806" stroke-width="1"/>
        <circle cx="${rx - 1}" cy="${botY + 4.6}" r="2.7" fill="#caa060" stroke="#341806" stroke-width="0.9"/>
      </g>
    `;
    if (selected) {
      selFrame = `
        <g stroke="#6b1d0f" fill="none">
          <rect x="${m + 9}" y="${m + 9}" width="${rx - m - 15}" height="${height - 2 * m - 18}" stroke-width="1.6" stroke-opacity="0.75"/>
          <rect x="${m + 12}" y="${m + 12}" width="${rx - m - 21}" height="${height - 2 * m - 24}" stroke-width="0.85" stroke-opacity="0.48"/>
        </g>
      `;
    }
  } else {
    rightDecor = `
      <g stroke="#5c2b12" stroke-width="1.05" fill="none" stroke-opacity="0.46">
        <line x1="${m + 12}" y1="${m + 8}" x2="${width - m - 12}" y2="${m + 8}"/>
        <line x1="${m + 12}" y1="${height - m - 8}" x2="${width - m - 12}" y2="${height - m - 8}"/>
      </g>
    `;
    if (selected) {
      selFrame = `
        <g stroke="#6b1d0f" fill="none">
          <rect x="${m + 8}" y="${m + 9}" width="${width - 2 * m - 16}" height="${height - 2 * m - 18}" stroke-width="1.7" stroke-opacity="0.78"/>
          <rect x="${m + 11}" y="${m + 12}" width="${width - 2 * m - 22}" height="${height - 2 * m - 24}" stroke-width="0.85" stroke-opacity="0.48"/>
        </g>
      `;
    }
  }

  return `
    <svg xmlns="${SVG_NS}" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" preserveAspectRatio="none">
      <defs>
        <linearGradient id="${rodGrad}" x1="0" y1="0" x2="1" y2="0">
          <stop offset="0%" stop-color="#4e2b0d"/>
          <stop offset="38%" stop-color="#dbb272"/>
          <stop offset="70%" stop-color="#875824"/>
          <stop offset="100%" stop-color="#351906"/>
        </linearGradient>
        <filter id="${fidTex}" x="-5%" y="-5%" width="110%" height="110%" color-interpolation-filters="sRGB">
          <feTurbulence type="fractalNoise" baseFrequency="0.013 0.018" numOctaves="4" seed="${seed}" result="rawStain"/>
          <feColorMatrix in="rawStain" type="matrix" values="1 0 0 0 0  1 0 0 0 0  1 0 0 0 0  0 0 0 0 1" result="monoStain"/>
          <feTurbulence type="turbulence" baseFrequency="0.038 0.048" numOctaves="3" seed="${seed + 11}" result="rawCrease"/>
          <feColorMatrix in="rawCrease" type="matrix" values="1 0 0 0 0  1 0 0 0 0  1 0 0 0 0  0 0 0 0 1" result="monoCrease"/>
          <feTurbulence type="fractalNoise" baseFrequency="0.13 0.16" numOctaves="4" seed="${seed + 23}" result="rawPore"/>
          <feColorMatrix in="rawPore" type="matrix" values="1 0 0 0 0  1 0 0 0 0  1 0 0 0 0  0 0 0 0 1" result="monoPore"/>
          <feComposite in="monoStain" in2="monoCrease" operator="arithmetic" k1="0" k2="0.52" k3="0.48" k4="0" result="sc"/>
          <feComposite in="sc" in2="monoPore" operator="arithmetic" k1="0" k2="0.62" k3="0.38" k4="0" result="roughMap"/>
          <feDiffuseLighting in="roughMap" surfaceScale="4.1" diffuseConstant="1.10" lighting-color="#f6e0b8" result="paperLit">
            <feDistantLight azimuth="225" elevation="47"/>
          </feDiffuseLighting>
          <feComponentTransfer in="monoStain" result="contrastStain">
            <feFuncR type="table" tableValues="0.46 0.60 0.74 0.84 0.92"/>
            <feFuncG type="table" tableValues="0.33 0.46 0.59 0.69 0.78"/>
            <feFuncB type="table" tableValues="0.18 0.28 0.38 0.46 0.54"/>
          </feComponentTransfer>
          <feBlend in="contrastStain" in2="paperLit" mode="multiply"/>
        </filter>
        <filter id="${fidEdge}" x="-8%" y="-12%" width="116%" height="124%">
          <feTurbulence type="fractalNoise" baseFrequency="0.036" numOctaves="4" seed="${seed + 9}" result="coarseEdge"/>
          <feDisplacementMap in="SourceGraphic" in2="coarseEdge" scale="7.5" xChannelSelector="R" yChannelSelector="G" result="warped1"/>
          <feTurbulence type="turbulence" baseFrequency="0.16" numOctaves="2" seed="${seed + 19}" result="fineFray"/>
          <feDisplacementMap in="warped1" in2="fineFray" scale="2.2" xChannelSelector="R" yChannelSelector="G"/>
        </filter>
        <clipPath id="${clipId}"><path d="${sheetPath}"/></clipPath>
        <radialGradient id="${gradId}" cx="46%" cy="46%" r="64%">
          <stop offset="0%" stop-color="#f4deb8" stop-opacity="0.18"/>
          <stop offset="58%" stop-color="#b38750" stop-opacity="0.22"/>
          <stop offset="86%" stop-color="#613b16" stop-opacity="0.62"/>
          <stop offset="100%" stop-color="#2a1404" stop-opacity="0.92"/>
        </radialGradient>
      </defs>
      <g filter="url(#${fidEdge})">
        <g clip-path="url(#${clipId})">
          <rect x="0" y="0" width="${width}" height="${height}" filter="url(#${fidTex})"/>
          <rect x="0" y="0" width="${width}" height="${height}" fill="url(#${gradId})"/>
          ${selFrame}
          ${rightDecor}
        </g>
        <path d="${sheetPath}" fill="none" stroke="#2c1505" stroke-width="3.2" stroke-opacity="0.92"/>
        <path d="${sheetPath}" fill="none" stroke="#6e451d" stroke-width="1.6" stroke-opacity="0.55" transform="translate(-0.8,-0.8)"/>
        <path d="${sheetPath}" fill="none" stroke="#edd4aa" stroke-width="1.1" stroke-opacity="0.42" transform="translate(1.5,1.5)"/>
      </g>
    </svg>
  `;
}

/**
 * Live Vector SVG Renderer (late-90s RPG aesthetic).
 * Port of `buildParchmentSVG`, `#bg2-ink-bleed`, and `buildMarbleSVG` from
 * `pruebas de diseño UI/bg2-svg-defs.js` — 100% crisp vector SVG, zero raster PNG/WebP.
 */

const SVG_NS = "http://www.w3.org/2000/svg";

export type MarblePaletteKey = "red" | "blue" | "violet" | "emerald" | "cyan" | "amber";

interface MarblePalette {
  rM: number;
  rO: number;
  gM: number;
  gO: number;
  bM: number;
  bO: number;
  light: string;
  seed: number;
  compact: boolean;
}

const MARBLE_PALETTES: Record<MarblePaletteKey, MarblePalette> = {
  red: {
    rM: 0.42,
    rO: 0.30,
    gM: 0.08,
    gO: 0.04,
    bM: 0.08,
    bO: 0.04,
    light: "#ffd8d0",
    seed: 33,
    compact: false,
  },
  blue: {
    rM: 0.08,
    rO: 0.06,
    gM: 0.22,
    gO: 0.16,
    bM: 0.48,
    bO: 0.38,
    light: "#d6eaff",
    seed: 47,
    compact: false,
  },
  violet: {
    rM: 0.32,
    rO: 0.34,
    gM: 0.18,
    gO: 0.20,
    bM: 0.44,
    bO: 0.46,
    light: "#f4ecff",
    seed: 41,
    compact: true,
  },
  emerald: {
    rM: 0.10,
    rO: 0.14,
    gM: 0.40,
    gO: 0.38,
    bM: 0.26,
    bO: 0.24,
    light: "#e4fff0",
    seed: 53,
    compact: true,
  },
  cyan: {
    rM: 0.10,
    rO: 0.14,
    gM: 0.36,
    gO: 0.38,
    bM: 0.44,
    bO: 0.44,
    light: "#e6faff",
    seed: 67,
    compact: true,
  },
  amber: {
    rM: 0.46,
    rO: 0.44,
    gM: 0.32,
    gO: 0.30,
    bM: 0.10,
    bO: 0.10,
    light: "#fff5de",
    seed: 79,
    compact: true,
  },
};

let uidCounter = 0;

function nextUid(): number {
  uidCounter += 1;
  return uidCounter;
}

const registeredSharedDefs = new Set<string>();
const parchmentTemplateCache = new Map<string, string>();
const marbleSvgCache = new Map<MarblePaletteKey, string>();

function ensureSharedDefsHost(): SVGDefsElement {
  let svg = document.getElementById("bg2-shared-svg-defs") as SVGSVGElement | null;
  if (!svg) {
    svg = document.createElementNS(SVG_NS, "svg");
    svg.id = "bg2-shared-svg-defs";
    svg.setAttribute("width", "0");
    svg.setAttribute("height", "0");
    svg.setAttribute("aria-hidden", "true");
    svg.style.position = "absolute";
    svg.style.pointerEvents = "none";
    document.body.prepend(svg);
  }
  let defs = svg.querySelector("defs");
  if (!defs) {
    defs = document.createElementNS(SVG_NS, "defs");
    svg.appendChild(defs);
  }
  if (!registeredSharedDefs.has("bg2-ink-bleed")) {
    registeredSharedDefs.add("bg2-ink-bleed");
    defs.insertAdjacentHTML(
      "beforeend",
      `
      <filter id="bg2-ink-bleed" x="-4%" y="-8%" width="108%" height="116%">
        <feTurbulence type="fractalNoise" baseFrequency="0.14 0.16" numOctaves="3" seed="19" result="inkGrain"/>
        <feDisplacementMap in="SourceGraphic" in2="inkGrain" scale="1.15" xChannelSelector="R" yChannelSelector="G" result="feathered"/>
        <feColorMatrix in="inkGrain" type="matrix" values="
          0 0 0 0 1
          0 0 0 0 1
          0 0 0 0 1
          0.28 0 0 0 0.78
        " result="poreAlpha"/>
        <feComposite in="feathered" in2="poreAlpha" operator="in"/>
      </filter>
      `,
    );
  }
  return defs;
}

function registerSharedDefOnce(id: string, markup: string): void {
  const defs = ensureSharedDefsHost();
  if (registeredSharedDefs.has(id) || document.getElementById(id)) {
    registeredSharedDefs.add(id);
    return;
  }
  registeredSharedDefs.add(id);
  defs.insertAdjacentHTML("beforeend", markup);
}

/**
 * Inject the global `#bg2-ink-bleed` SVG filter once so iron-gall quill ink
 * text and drawings absorb naturally into the parchment paper fibers.
 */
export function injectGlobalSVGDefs(): void {
  ensureSharedDefsHost();
}

function buildScrollPath(w: number, h: number, m: number, seed: number, isRow: boolean): string {
  let s = seed * 1664525 + 1013904223;
  const rand = (): number => {
    s = (s * 1664525 + 1013904223) % 4294967296;
    return s / 4294967296;
  };

  const pts: Array<[number, number]> = [];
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
    let dy = Math.sin(t * 7.5 + phase1) * (waveAmp * 0.65) + (rand() - 0.5) * (waveAmp * 0.9);
    if (i > 3 && i < stepsX - 3 && rand() > 0.83) {
      dy += isRow ? 5.5 : 11.0;
    }
    pts.push([x, m + dy]);
  }
  pts.push([w - m - cTR * 0.4, m + cTR * 0.7]);

  for (let i = 1; i < stepsY; i++) {
    const t = i / stepsY;
    const y = m + t * (h - 2 * m);
    let dx = Math.cos(t * 6.2 + phase2) * (waveAmp * 0.55) + (rand() - 0.5) * (waveAmp * 0.9);
    if (!isRow && i > 2 && i < stepsY - 2 && rand() > 0.80) {
      dx -= 9.5;
    }
    pts.push([w - m + dx, y]);
  }
  pts.push([w - m - cBR * 0.5, h - m - cBR * 0.6]);

  for (let i = 1; i < stepsX; i++) {
    const t = i / stepsX;
    const x = w - m - t * (w - 2 * m);
    let dy = Math.sin(t * 8.1 + phase2) * (waveAmp * 0.65) + (rand() - 0.5) * (waveAmp * 0.9);
    if (i > 3 && i < stepsX - 3 && rand() > 0.83) {
      dy -= isRow ? 5.5 : 10.5;
    }
    pts.push([x, h - m + dy]);
  }
  pts.push([m + cBL * 0.6, h - m - cBL * 0.5]);

  for (let i = 1; i < stepsY; i++) {
    const t = i / stepsY;
    const y = h - m - t * (h - 2 * m);
    let dx = Math.sin(t * 5.8 + phase1) * (waveAmp * 0.55) + (rand() - 0.5) * (waveAmp * 0.9);
    if (!isRow && i > 2 && i < stepsY - 2 && rand() > 0.80) {
      dx += 9.5;
    }
    pts.push([m + dx, y]);
  }

  return `M ${pts.map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join(" L ")} Z`;
}

export interface ParchmentOptions {
  /** Selects one of the 3 distinct torn-edge parchment silhouettes (0, 1, 2). */
  idx?: number;
  isRow?: boolean;
  noRod?: boolean;
}

/**
 * Build a live, resolution-independent torn-edge antique vellum parchment SVG.
 * Uses unique filter/clip/gradient IDs per mount so simultaneous view + modal
 * parchments never collide in the DOM.
 */
export function buildParchmentSVG(options: ParchmentOptions = {}): string {
  const shapeIdx = options.idx ?? 0;
  const isRow = options.isRow ?? false;
  const noRod = options.noRod ?? false;

  const seed = 47 + shapeIdx * 37;
  const fidTex = `bg2-parch-tex-${seed}`;
  const fidEdge = `bg2-parch-edge-${seed}`;
  const gradId = "bg2-parch-grad";
  const rodGrad = "bg2-parch-rod";

  registerSharedDefOnce(
    rodGrad,
    `
    <linearGradient id="${rodGrad}" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#4e2b0d"/>
      <stop offset="38%" stop-color="#dbb272"/>
      <stop offset="70%" stop-color="#875824"/>
      <stop offset="100%" stop-color="#351906"/>
    </linearGradient>
    `,
  );

  registerSharedDefOnce(
    gradId,
    `
    <radialGradient id="${gradId}" cx="46%" cy="46%" r="64%">
      <stop offset="0%" stop-color="#f4deb8" stop-opacity="0.18"/>
      <stop offset="58%" stop-color="#b38750" stop-opacity="0.22"/>
      <stop offset="86%" stop-color="#613b16" stop-opacity="0.62"/>
      <stop offset="100%" stop-color="#2a1404" stop-opacity="0.92"/>
    </radialGradient>
    `,
  );

  registerSharedDefOnce(
    fidTex,
    `
    <filter id="${fidTex}" x="-5%" y="-5%" width="110%" height="110%" color-interpolation-filters="sRGB">
      <feTurbulence type="fractalNoise" baseFrequency="0.013 0.018" numOctaves="4" seed="${seed}" result="rawStain"/>
      <feColorMatrix in="rawStain" type="matrix" values="
        1 0 0 0 0
        1 0 0 0 0
        1 0 0 0 0
        0 0 0 0 1
      " result="monoStain"/>

      <feTurbulence type="turbulence" baseFrequency="0.038 0.048" numOctaves="3" seed="${seed + 11}" result="rawCrease"/>
      <feColorMatrix in="rawCrease" type="matrix" values="
        1 0 0 0 0
        1 0 0 0 0
        1 0 0 0 0
        0 0 0 0 1
      " result="monoCrease"/>

      <feTurbulence type="fractalNoise" baseFrequency="0.13 0.16" numOctaves="4" seed="${seed + 23}" result="rawPore"/>
      <feColorMatrix in="rawPore" type="matrix" values="
        1 0 0 0 0
        1 0 0 0 0
        1 0 0 0 0
        0 0 0 0 1
      " result="monoPore"/>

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
    `,
  );

  registerSharedDefOnce(
    fidEdge,
    `
    <filter id="${fidEdge}" x="-8%" y="-12%" width="116%" height="124%">
      <feTurbulence type="fractalNoise" baseFrequency="0.036" numOctaves="4" seed="${seed + 9}" result="coarseEdge"/>
      <feDisplacementMap in="SourceGraphic" in2="coarseEdge" scale="7.5" xChannelSelector="R" yChannelSelector="G" result="warped1"/>
      <feTurbulence type="turbulence" baseFrequency="0.16" numOctaves="2" seed="${seed + 19}" result="fineFray"/>
      <feDisplacementMap in="warped1" in2="fineFray" scale="2.2" xChannelSelector="R" yChannelSelector="G"/>
    </filter>
    `,
  );

  const cacheKey = `${shapeIdx}-${isRow ? "r" : "c"}-${noRod ? "nr" : "wd"}`;
  let template = parchmentTemplateCache.get(cacheKey);
  if (!template) {
    const vbW = 420;
    const vbH = isRow ? 100 : 232;
    const m = 13;
    const sheetPath = buildScrollPath(vbW, vbH, m, seed, isRow);

    let rightDecor = "";
    let selFrame = "";
    if (!isRow && !noRod) {
      const rx = vbW - m - 24;
      const topY = m + 17;
      const botY = vbH - m - 17;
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
      selFrame = `
        <g class="bg2-svg-sel-ink" stroke="#6b1d0f" fill="none">
          <rect x="${m + 9}" y="${m + 9}" width="${rx - m - 15}" height="${vbH - 2 * m - 18}" stroke-width="1.6" stroke-opacity="0.75"/>
          <rect x="${m + 12}" y="${m + 12}" width="${rx - m - 21}" height="${vbH - 2 * m - 24}" stroke-width="0.85" stroke-opacity="0.48"/>
        </g>
      `;
    } else {
      rightDecor = `
        <g stroke="#5c2b12" stroke-width="1.05" fill="none" stroke-opacity="0.46">
          <line x1="${m + 12}" y1="${m + 8}" x2="${vbW - m - 12}" y2="${m + 8}"/>
          <line x1="${m + 12}" y1="${vbH - m - 8}" x2="${vbW - m - 12}" y2="${vbH - m - 8}"/>
        </g>
      `;
      selFrame = `
        <g class="bg2-svg-sel-ink" stroke="#6b1d0f" fill="none">
          <rect x="${m + 8}" y="${m + 9}" width="${vbW - 2 * m - 16}" height="${vbH - 2 * m - 18}" stroke-width="1.7" stroke-opacity="0.78"/>
          <rect x="${m + 11}" y="${m + 12}" width="${vbW - 2 * m - 22}" height="${vbH - 2 * m - 24}" stroke-width="0.85" stroke-opacity="0.48"/>
        </g>
      `;
    }

    template = `
      <svg xmlns="${SVG_NS}" viewBox="0 0 ${vbW} ${vbH}" preserveAspectRatio="none">
        <defs>
          <clipPath id="__CLIP_ID__">
            <path d="${sheetPath}"/>
          </clipPath>
        </defs>

        <g filter="url(#${fidEdge})">
          <g clip-path="url(#__CLIP_ID__)">
            <rect x="0" y="0" width="${vbW}" height="${vbH}" filter="url(#${fidTex})"/>
            <rect x="0" y="0" width="${vbW}" height="${vbH}" fill="url(#${gradId})"/>
            ${selFrame}
            ${rightDecor}
          </g>
          <path d="${sheetPath}" fill="none" stroke="#2c1505" stroke-width="3.2" stroke-opacity="0.92"/>
          <path d="${sheetPath}" fill="none" stroke="#6e451d" stroke-width="1.6" stroke-opacity="0.55" transform="translate(-0.8,-0.8)"/>
          <path d="${sheetPath}" fill="none" stroke="#edd4aa" stroke-width="1.1" stroke-opacity="0.42" transform="translate(1.5,1.5)"/>
        </g>
      </svg>
    `;
    parchmentTemplateCache.set(cacheKey, template);
  }

  return template.replace(/__CLIP_ID__/g, `bg2-parch-clip-${nextUid()}`);
}

/**
 * Build a live vector SVG veined marble fill (red = extraction, blue = download).
 * Reuses shared `#bg2-shared-svg-defs` filters/gradients per palette key.
 */
export function buildMarbleSVG(paletteKey: MarblePaletteKey = "red"): string {
  const key: MarblePaletteKey = MARBLE_PALETTES[paletteKey] ? paletteKey : "red";
  const p = MARBLE_PALETTES[key];
  const fid = `bg2-veined-marble-${key}`;
  const bevelId = `${fid}-bevel`;
  const baseFreq = p.compact ? "0.065 0.14" : "0.025 0.06";
  const warpFreq = p.compact ? "0.095 0.20" : "0.036 0.085";
  const veinFreq = p.compact ? "0.075 0.17" : "0.024 0.060";
  const warpScale = p.compact ? "5.2" : "13";
  const diffConst = p.compact ? "1.34" : "1.15";
  const topSheen = p.compact ? "0.48" : "0.38";
  const botShade = p.compact ? "0.42" : "0.60";

  registerSharedDefOnce(
    fid,
    `
    <filter id="${fid}" x="0%" y="0%" width="100%" height="100%" color-interpolation-filters="sRGB">
      <feTurbulence type="fractalNoise" baseFrequency="${baseFreq}" numOctaves="4" seed="${p.seed}" result="rawBase"/>
      <feColorMatrix in="rawBase" type="matrix" values="
        1 0 0 0 0
        1 0 0 0 0
        1 0 0 0 0
        0 0 0 0 1
      " result="monoBase"/>
      <feColorMatrix in="monoBase" type="matrix" values="
        ${p.rM} 0 0 0 ${p.rO}
        ${p.gM} 0 0 0 ${p.gO}
        ${p.bM} 0 0 0 ${p.bO}
        0 0 0 0 1
      " result="coloredStone"/>

      <feDiffuseLighting in="monoBase" surfaceScale="1.7" diffuseConstant="${diffConst}" lighting-color="${p.light}" result="litBar">
        <feDistantLight azimuth="235" elevation="56"/>
      </feDiffuseLighting>
      <feBlend in="coloredStone" in2="litBar" mode="multiply" result="shadedStone"/>

      <feTurbulence type="turbulence" baseFrequency="${warpFreq}" numOctaves="3" seed="${p.seed + 58}" result="warpNoise"/>
      <feTurbulence type="fractalNoise" baseFrequency="${veinFreq}" numOctaves="4" seed="${p.seed + 24}" result="rawVein"/>
      <feDisplacementMap in="rawVein" in2="warpNoise" scale="${warpScale}" xChannelSelector="R" yChannelSelector="G" result="warpedVein"/>
      <feColorMatrix in="warpedVein" type="matrix" values="
        1 0 0 0 0
        1 0 0 0 0
        1 0 0 0 0
        0 0 0 0 1
      " result="monoVein"/>
      <feComponentTransfer in="monoVein" result="whiteVeins">
        <feFuncR type="table" tableValues="0 0 0.03 0.92 0.04 0 0.02 0.58 0"/>
        <feFuncG type="table" tableValues="0 0 0.03 0.90 0.04 0 0.02 0.55 0"/>
        <feFuncB type="table" tableValues="0 0 0.03 0.88 0.03 0 0.02 0.52 0"/>
      </feComponentTransfer>

      <feBlend in="shadedStone" in2="whiteVeins" mode="screen"/>
    </filter>
    `,
  );

  registerSharedDefOnce(
    bevelId,
    `
    <linearGradient id="${bevelId}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="${topSheen}"/>
      <stop offset="28%" stop-color="#ffffff" stop-opacity="0.06"/>
      <stop offset="78%" stop-color="#000000" stop-opacity="0.14"/>
      <stop offset="100%" stop-color="#000000" stop-opacity="${botShade}"/>
    </linearGradient>
    `,
  );

  let cached = marbleSvgCache.get(key);
  if (!cached) {
    cached = `
      <svg xmlns="${SVG_NS}" width="100%" height="100%" preserveAspectRatio="none" style="display:block;width:100%;height:100%;" aria-hidden="true">
        <rect width="100%" height="100%" filter="url(#${fid})"/>
        <rect width="100%" height="100%" fill="url(#${bevelId})"/>
      </svg>
    `;
    marbleSvgCache.set(key, cached);
  }
  return cached;
}

/**
 * Hydrate every `.bg2-parchment-card` inside `root` with live vector torn-edge SVG.
 * Uses `data-parchment-idx` if specified, otherwise cycles `0, 1, 2`.
 */
export function hydrateParchmentCards(root: ParentNode): void {
  const cards = root.querySelectorAll<HTMLElement>(".bg2-parchment-card");
  cards.forEach((card, i) => {
    if (card.querySelector(".bg2-parchment-bg")) return;
    const rawIdx = card.dataset.parchmentIdx;
    const idx = rawIdx !== undefined ? Number.parseInt(rawIdx, 10) || 0 : i % 3;
    const isRow = card.classList.contains("bg2-parchment-row");
    const noRod = card.classList.contains("bg2-parchment-norod");

    const bgDiv = document.createElement("div");
    bgDiv.className = "bg2-parchment-bg";
    bgDiv.setAttribute("aria-hidden", "true");
    bgDiv.innerHTML = buildParchmentSVG({ idx, isRow, noRod });
    card.prepend(bgDiv);
  });
}

/**
 * Hydrate every `.bg2-red-marble-fill` and `.bg2-blue-marble-fill` inside `root`
 * with live vector veined marble SVG.
 */
export function hydrateMarbleBars(root: ParentNode): void {
  root.querySelectorAll<HTMLElement>(".bg2-red-marble-fill").forEach((el) => {
    if (el.querySelector("svg")) return;
    const color = (el.dataset.marbleColor as MarblePaletteKey | undefined) ?? "red";
    el.innerHTML = buildMarbleSVG(color);
  });
  root.querySelectorAll<HTMLElement>(".bg2-blue-marble-fill").forEach((el) => {
    if (el.querySelector("svg")) return;
    el.innerHTML = buildMarbleSVG("blue");
  });
}

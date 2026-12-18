/**
 * Alchemix BG2 procedural veined marble SVG generator (ADR-011).
 * Migrated from pruebas de diseño UI/bg2-svg-defs.js:
 *  - red:  Task progress bar (View 04)
 *  - blue: Asset download progress bar (View 08)
 */

export const SVG_NS = "http://www.w3.org/2000/svg";

export const MARBLE_PALETTES = {
  red: {
    rM: 0.42, rO: 0.30, gM: 0.08, gO: 0.04, bM: 0.08, bO: 0.04,
    light: "#ffd8d0", seed: 33, compact: false,
  },
  blue: {
    rM: 0.08, rO: 0.06, gM: 0.22, gO: 0.16, bM: 0.48, bO: 0.38,
    light: "#d6eaff", seed: 47, compact: false,
  },
  violet: {
    rM: 0.32, rO: 0.34, gM: 0.18, gO: 0.20, bM: 0.44, bO: 0.46,
    light: "#f4ecff", seed: 41, compact: true,
  },
  emerald: {
    rM: 0.10, rO: 0.14, gM: 0.40, gO: 0.38, bM: 0.26, bO: 0.24,
    light: "#e4fff0", seed: 53, compact: true,
  },
  cyan: {
    rM: 0.10, rO: 0.14, gM: 0.36, gO: 0.38, bM: 0.44, bO: 0.44,
    light: "#e6faff", seed: 67, compact: true,
  },
  amber: {
    rM: 0.46, rO: 0.44, gM: 0.32, gO: 0.30, bM: 0.10, bO: 0.10,
    light: "#fff5de", seed: 79, compact: true,
  },
};

export function buildMarbleSVG(paletteKey = "red", { width = 512, height = 48 } = {}) {
  const p = MARBLE_PALETTES[paletteKey] || MARBLE_PALETTES.red;
  const fid = `bg2-veined-marble-${paletteKey}`;
  const baseFreq = p.compact ? "0.065 0.14" : "0.025 0.06";
  const warpFreq = p.compact ? "0.095 0.20" : "0.036 0.085";
  const veinFreq = p.compact ? "0.075 0.17" : "0.024 0.060";
  const warpScale = p.compact ? "5.2" : "13";
  const diffConst = p.compact ? "1.34" : "1.15";
  const topSheen = p.compact ? "0.48" : "0.38";
  const botShade = p.compact ? "0.42" : "0.60";

  return `
    <svg xmlns="${SVG_NS}" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}" preserveAspectRatio="none">
      <defs>
        <filter id="${fid}" x="0%" y="0%" width="100%" height="100%" color-interpolation-filters="sRGB">
          <feTurbulence type="fractalNoise" baseFrequency="${baseFreq}" numOctaves="4" seed="${p.seed}" result="rawBase"/>
          <feColorMatrix in="rawBase" type="matrix" values="1 0 0 0 0  1 0 0 0 0  1 0 0 0 0  0 0 0 0 1" result="monoBase"/>
          <feColorMatrix in="monoBase" type="matrix" values="${p.rM} 0 0 0 ${p.rO}  ${p.gM} 0 0 0 ${p.gO}  ${p.bM} 0 0 0 ${p.bO}  0 0 0 0 1" result="coloredStone"/>
          <feDiffuseLighting in="monoBase" surfaceScale="1.7" diffuseConstant="${diffConst}" lighting-color="${p.light}" result="litBar">
            <feDistantLight azimuth="235" elevation="56"/>
          </feDiffuseLighting>
          <feBlend in="coloredStone" in2="litBar" mode="multiply" result="shadedStone"/>
          <feTurbulence type="turbulence" baseFrequency="${warpFreq}" numOctaves="3" seed="${p.seed + 58}" result="warpNoise"/>
          <feTurbulence type="fractalNoise" baseFrequency="${veinFreq}" numOctaves="4" seed="${p.seed + 24}" result="rawVein"/>
          <feDisplacementMap in="rawVein" in2="warpNoise" scale="${warpScale}" xChannelSelector="R" yChannelSelector="G" result="warpedVein"/>
          <feColorMatrix in="warpedVein" type="matrix" values="1 0 0 0 0  1 0 0 0 0  1 0 0 0 0  0 0 0 0 1" result="monoVein"/>
          <feComponentTransfer in="monoVein" result="whiteVeins">
            <feFuncR type="table" tableValues="0 0 0.03 0.92 0.04 0 0.02 0.58 0"/>
            <feFuncG type="table" tableValues="0 0 0.03 0.90 0.04 0 0.02 0.55 0"/>
            <feFuncB type="table" tableValues="0 0 0.03 0.88 0.03 0 0.02 0.52 0"/>
          </feComponentTransfer>
          <feBlend in="shadedStone" in2="whiteVeins" mode="screen"/>
        </filter>
        <linearGradient id="${fid}-bevel" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="#ffffff" stop-opacity="${topSheen}"/>
          <stop offset="28%" stop-color="#ffffff" stop-opacity="0.06"/>
          <stop offset="78%" stop-color="#000000" stop-opacity="0.14"/>
          <stop offset="100%" stop-color="#000000" stop-opacity="${botShade}"/>
        </linearGradient>
      </defs>
      <rect width="100%" height="100%" filter="url(#${fid})"/>
      <rect width="100%" height="100%" fill="url(#${fid}-bevel)"/>
    </svg>
  `;
}

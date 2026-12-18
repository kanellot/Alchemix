/**
 * Alchemix BG2 pen-and-ink SVG icons, wax seal, cauldron emblem, and ornaments (ADR-011).
 * Exported during build-time baking to frontend/public/assets/ui/icons/.
 */

export const SVG_NS = "http://www.w3.org/2000/svg";

export const ICON_SVGS = {
  cauldron: `<svg xmlns="${SVG_NS}" viewBox="0 0 48 48" width="48" height="48" fill="none">
  <path d="M18 11c0-3 2-5 2-7M24 12c0-4 2.5-6 2-8.5M30 11c0-3 2-4.5 2-6.5" stroke="#d8a84e" stroke-width="2" stroke-linecap="round"/>
  <path d="M11 19h26l-1.5 14c-.6 5-5.5 8.5-11.5 8.5S13.1 38 12.5 33L11 19Z" fill="#2b2621" stroke="#c89e5a" stroke-width="2.2" stroke-linejoin="round"/>
  <ellipse cx="24" cy="19" rx="13" ry="3.2" fill="#3a2f24" stroke="#e4c27c" stroke-width="2"/>
  <path d="M17 41l-2.5 4M31 41l2.5 4" stroke="#c89e5a" stroke-width="2.4" stroke-linecap="round"/>
  <path d="M11 22c-3.5 0-5 2.5-5 4.8S7.5 31 11 31M37 22c3.5 0 5 2.5 5 4.8S40.5 31 37 31" stroke="#c89e5a" stroke-width="2" stroke-linecap="round"/>
</svg>`,

  "wax-seal": `<svg xmlns="${SVG_NS}" viewBox="0 0 48 48" width="48" height="48" fill="none">
  <path d="M24 4c4.2 0 7.2 2.4 10.6 3.7 3.3 1.3 6.2 4.1 7.1 7.6.9 3.4-.2 6.8-.2 8.7s1.1 5.3.2 8.7c-.9 3.5-3.8 6.3-7.1 7.6C31.2 41.6 28.2 44 24 44s-7.2-2.4-10.6-3.7c-3.3-1.3-6.2-4.1-7.1-7.6-.9-3.4.2-6.8.2-8.7s-1.1-5.3-.2-8.7c.9-3.5 3.8-6.3 7.1-7.6C16.8 6.4 19.8 4 24 4Z" fill="#7c1914" stroke="#420a07" stroke-width="2"/>
  <circle cx="24" cy="24" r="13.5" fill="#9a231c" stroke="#c84c3e" stroke-width="1.4"/>
  <path d="M24 14l2.4 6.6L33 23l-6.6 2.4L24 32l-2.4-6.6L15 23l6.6-2.4L24 14Z" fill="#e8c882"/>
</svg>`,

  acapella: `<svg xmlns="${SVG_NS}" viewBox="0 0 32 32" width="32" height="32" fill="none">
  <rect x="11.5" y="4" width="9" height="14" rx="4.5" stroke="#2c1808" stroke-width="2.2"/>
  <path d="M8 15c0 4.4 3.6 8 8 8s8-3.6 8-8M16 23v5M11.5 28h9" stroke="#2c1808" stroke-width="2.2" stroke-linecap="round"/>
</svg>`,

  instrumental: `<svg xmlns="${SVG_NS}" viewBox="0 0 32 32" width="32" height="32" fill="none">
  <path d="M12 24V8l13-3v16" stroke="#2c1808" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="9.5" cy="24" r="3" stroke="#2c1808" stroke-width="2"/>
  <circle cx="22.5" cy="21" r="3" stroke="#2c1808" stroke-width="2"/>
</svg>`,

  stems: `<svg xmlns="${SVG_NS}" viewBox="0 0 32 32" width="32" height="32" fill="none">
  <path d="M4 10h24M4 16h24M4 22h24" stroke="#2c1808" stroke-width="2" stroke-linecap="round"/>
  <circle cx="11" cy="10" r="2.6" fill="#2c1808"/>
  <circle cx="21" cy="16" r="2.6" fill="#2c1808"/>
  <circle cx="14" cy="22" r="2.6" fill="#2c1808"/>
</svg>`,

  lock: `<svg xmlns="${SVG_NS}" viewBox="0 0 24 24" width="24" height="24" fill="none">
  <rect x="5" y="11" width="14" height="10" rx="2" stroke="#5b3a1c" stroke-width="2" fill="#8b6938" fill-opacity="0.3"/>
  <path d="M8 11V8a4 4 0 0 1 8 0v3" stroke="#5b3a1c" stroke-width="2" stroke-linecap="round"/>
</svg>`,

  warning: `<svg xmlns="${SVG_NS}" viewBox="0 0 24 24" width="24" height="24" fill="none">
  <path d="M12 3L2 20h20L12 3Z" stroke="#6b1d0f" stroke-width="2" stroke-linejoin="round"/>
  <path d="M12 9v5M12 17h.01" stroke="#6b1d0f" stroke-width="2.2" stroke-linecap="round"/>
</svg>`,

  folder: `<svg xmlns="${SVG_NS}" viewBox="0 0 24 24" width="24" height="24" fill="none">
  <path d="M3 6h6l2 2h10v11H3V6Z" stroke="#d8c39b" stroke-width="1.8" stroke-linejoin="round"/>
</svg>`,

  settings: `<svg xmlns="${SVG_NS}" viewBox="0 0 24 24" width="24" height="24" fill="none">
  <circle cx="12" cy="12" r="3.2" stroke="#d8c39b" stroke-width="1.8"/>
  <path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1L7 17M17 7l2.1-2.1" stroke="#d8c39b" stroke-width="1.8" stroke-linecap="round"/>
</svg>`,

  download: `<svg xmlns="${SVG_NS}" viewBox="0 0 24 24" width="24" height="24" fill="none">
  <path d="M12 3v12m0 0l-4-4m4 4l4-4M4 19h16" stroke="#2c1808" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
</svg>`,

  "ornament-corner": `<svg xmlns="${SVG_NS}" viewBox="0 0 32 32" width="32" height="32" fill="none">
  <path d="M2 2h28M2 2v28M6 6h16M6 6v16" stroke="#c89e5a" stroke-width="1.6"/>
  <path d="M6 6l6 6-3 3-3-9Z" fill="#c89e5a" fill-opacity="0.7"/>
</svg>`,
};

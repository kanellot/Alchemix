/**
 * Reusable inline SVG icons & pen-and-ink illustrations matching DOC-DEV-UI v0.1.1.
 * Inline SVGs render immediately offline with inherited currentColor / Oro Luminoso.
 */

export function escapeHtml(value: string): string {
  return value
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

export const ICONS = {
  cauldron: `<svg class="bg2-icon" style="width:24px;height:24px;color:#ecc262;" viewBox="0 0 28 28" aria-hidden="true">
    <path d="M10.2 10.5c-1-2.2 1.4-3.4.4-5.8" stroke-width="1.7"/>
    <path d="M14.2 10.8c-1.2-2.8 1.8-4.4.4-8" stroke-width="1.8"/>
    <path d="M18.2 10.5c-.9-2.2 1.4-3.4.3-5.6" stroke-width="1.7"/>
    <ellipse cx="14" cy="13.5" rx="7.8" ry="2.1" stroke-width="1.9"/>
    <path d="M6.5 13.8C5.4 20 9.2 23.8 14 23.8c4.8 0 8.6-3.8 7.5-10" stroke-width="2"/>
    <path d="M6.1 16c-2.2 0-2.2 3 .3 3M21.9 16c2.2 0 2.2 3-.3 3" stroke-width="1.7"/>
    <path d="M9.8 23.2L8.2 26M18.2 23.2L19.8 26" stroke-width="2"/>
  </svg>`,

  layers: `<svg class="bg2-icon" viewBox="0 0 24 24" aria-hidden="true">
    <polygon points="12 2 2 7 12 12 22 7 12 2"/>
    <polyline points="2 12 12 17 22 12"/>
    <polyline points="2 17 12 22 22 17"/>
  </svg>`,

  gear: `<svg class="bg2-icon" viewBox="0 0 24 24" aria-hidden="true">
    <circle cx="12" cy="12" r="3"/>
    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.6.85 1 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>
  </svg>`,

  folder: `<svg class="bg2-icon" viewBox="0 0 24 24" aria-hidden="true">
    <path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>
  </svg>`,

  chip: `<svg class="bg2-icon" style="width:20px;height:20px;" viewBox="0 0 24 24" aria-hidden="true">
    <rect x="4" y="4" width="16" height="16" rx="2"/>
    <rect x="9" y="9" width="6" height="6"/>
    <line x1="9" y1="1" x2="9" y2="4"/><line x1="15" y1="1" x2="15" y2="4"/>
    <line x1="9" y1="20" x2="9" y2="23"/><line x1="15" y1="20" x2="15" y2="23"/>
    <line x1="20" y1="9" x2="23" y2="9"/><line x1="20" y1="14" x2="23" y2="14"/>
    <line x1="1" y1="9" x2="4" y2="9"/><line x1="1" y1="14" x2="4" y2="14"/>
  </svg>`,

  disk: `<svg class="bg2-icon" style="width:19px;height:19px;" viewBox="0 0 24 24" aria-hidden="true">
    <line x1="22" y1="12" x2="2" y2="12"/>
    <path d="M5.45 5.11L2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/>
    <line x1="6" y1="16" x2="6.01" y2="16"/><line x1="10" y1="16" x2="10.01" y2="16"/>
  </svg>`,

  close: `<svg class="bg2-icon" style="width:18px;height:18px;stroke-width:2.8;" viewBox="0 0 24 24" aria-hidden="true">
    <line x1="5" y1="5" x2="19" y2="19"/><line x1="19" y1="5" x2="5" y2="19"/>
  </svg>`,

  winMinimize: `<svg class="bg2-icon" viewBox="0 0 24 24" aria-hidden="true">
    <line x1="5" y1="18" x2="19" y2="18"/>
  </svg>`,

  winMaximize: `<svg class="bg2-icon" viewBox="0 0 24 24" aria-hidden="true">
    <rect x="5" y="5" width="14" height="14" rx="1"/>
  </svg>`,

  winRestore: `<svg class="bg2-icon" viewBox="0 0 24 24" aria-hidden="true">
    <rect x="5" y="9" width="11" height="11" rx="1"/>
    <path d="M9 9V6a1 1 0 0 1 1-1h8a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1h-3"/>
  </svg>`,

  winClose: `<svg class="bg2-icon" viewBox="0 0 24 24" aria-hidden="true">
    <line x1="6" y1="6" x2="18" y2="18"/><line x1="18" y1="6" x2="6" y2="18"/>
  </svg>`,

  lockSmall: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true">
    <rect x="4" y="11" width="16" height="10" rx="1.5"/>
    <path d="M8 11V7a4 4 0 0 1 8 0v4"/>
  </svg>`,

  lockInk: `<svg width="20" height="20" viewBox="0 0 24 24" stroke-width="2" aria-hidden="true">
    <rect x="4" y="11" width="16" height="10" rx="1.5"/>
    <path d="M8 11V7a4 4 0 0 1 8 0v4"/>
  </svg>`,

  play: `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <polygon points="7 4 20 12 7 20 7 4"/>
  </svg>`,

  pause: `<svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="6" y="4" width="4" height="16"/>
    <rect x="14" y="4" width="4" height="16"/>
  </svg>`,

  volume: `<svg class="bg2-icon" style="color:var(--bg2-text-carved-mid);" viewBox="0 0 24 24" aria-hidden="true">
    <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>
    <path d="M15.54 8.46a5 5 0 0 1 0 7.07"/>
  </svg>`,

  shieldCheck: `<svg width="20" height="20" viewBox="0 0 24 24" stroke-width="1.9" aria-hidden="true">
    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
    <polyline points="8.5 12 11 14.5 15.5 9.5"/>
  </svg>`,

  micInk: `<svg width="30" height="30" viewBox="0 0 28 28" stroke-width="1.8" aria-hidden="true">
    <path d="M14 3.5c-2.2 0-3.8 1.6-3.8 3.8v6.5c0 2.2 1.6 3.8 3.8 3.8s3.8-1.6 3.8-3.8V7.3c0-2.2-1.6-3.8-3.8-3.8z"/>
    <path d="M7.2 12.8c0 4 3 7.2 6.8 7.2s6.8-3.2 6.8-7.2"/>
    <path d="M14 20v4.5M9.5 24.5h9"/>
    <path d="M11.2 8.2h5.6M11.2 11.4h5.6" stroke-width="1.1"/>
  </svg>`,

  noteInk: `<svg width="30" height="30" viewBox="0 0 28 28" stroke-width="1.8" aria-hidden="true">
    <path d="M10.5 20.5V7.2l11-2.4v13.2"/>
    <path d="M10.5 10.4l11-2.4" stroke-width="1.3"/>
    <ellipse cx="7.6" cy="20.8" rx="3.1" ry="2.3" transform="rotate(-18 7.6 20.8)"/>
    <ellipse cx="18.6" cy="18.4" rx="3.1" ry="2.3" transform="rotate(-18 18.6 18.4)"/>
  </svg>`,

  stemsInk: `<svg width="30" height="30" viewBox="0 0 28 28" stroke-width="1.8" aria-hidden="true">
    <path d="M6 4v20M14 4v20M22 4v20"/>
    <path d="M3.2 16.5h5.6M11.2 9.5h5.6M19.2 18.5h5.6" stroke-width="2.4"/>
  </svg>`,

  errorDiskInk: `<svg width="34" height="34" viewBox="0 0 28 28" stroke-width="1.85" aria-hidden="true">
    <path d="M5.5 7l-3 7.5v6.5c0 1.2.9 2 2 2h19c1.1 0 2-.8 2-2v-6.5L22.5 7c-.4-.9-1.2-1.5-2.2-1.5H7.7c-1 0-1.8.6-2.2 1.5z"/>
    <path d="M2.8 14.5h22.4"/>
    <path d="M7 18.8h3M18.5 18.8h2.5" stroke-width="2.1"/>
    <path d="M4.5 25.5h19" stroke-width="1" stroke-dasharray="3 2"/>
  </svg>`,

  errorWarnInk: `<svg width="34" height="34" viewBox="0 0 28 28" stroke-width="1.85" aria-hidden="true">
    <path d="M14 3.5L2.5 22.5h23L14 3.5z"/>
    <path d="M14 10.5v6.2" stroke-width="2.2"/>
    <circle cx="14" cy="19.6" r="0.9" fill="currentColor"/>
    <path d="M4.5 25.2h19" stroke-width="1" stroke-dasharray="3 2"/>
  </svg>`,

  errorFileInk: `<svg width="34" height="34" viewBox="0 0 28 28" stroke-width="1.85" aria-hidden="true">
    <path d="M16.5 3H7.5c-1.1 0-2 .9-2 2v18c0 1.1.9 2 2 2h13c1.1 0 2-.9 2-2V8.5L16.5 3z"/>
    <path d="M16.5 3v5.5H22"/>
    <path d="M11 13.5l6 6M17 13.5l-6 6" stroke-width="2.1"/>
  </svg>`,

  errorHashInk: `<svg width="34" height="34" viewBox="0 0 28 28" stroke-width="1.85" aria-hidden="true">
    <path d="M14 3L4 7.2v6.6c0 6.2 4.3 10.7 10 12.2 5.7-1.5 10-6 10-12.2V7.2L14 3z"/>
    <path d="M10.5 10.5l7 7M17.5 10.5l-7 7" stroke-width="2.1"/>
  </svg>`,
} as const;

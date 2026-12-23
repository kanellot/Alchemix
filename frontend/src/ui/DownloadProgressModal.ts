/**
 * DownloadProgressModal — View 08 (DOC-DEV-UI v0.1.1 Rule 4).
 * Uses the BLUE veined marble progress bar exclusively for model downloads and
 * repairs (Onboarding 02, ↓ DESCARGAR, and REPARAR in 05).
 */

import type { ModeId } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { formatBytes, formatSpeed, t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface DownloadProgressState {
  stage: "downloading" | "verifying" | "completed" | "cancelled" | string;
  bytesDownloaded: number;
  totalBytes: number;
  speedBps: number;
  cancelling?: boolean;
}

export interface DownloadProgressModalProps {
  coordinator: AudioTransportCoordinator;
  mode: ModeId;
  isRepair: boolean;
  initialState: DownloadProgressState;
  onCancel: () => void;
}

export interface DownloadProgressModalHandle {
  element: HTMLElement;
  update: (next: DownloadProgressState) => void;
}

export function createDownloadProgressModal(
  props: DownloadProgressModalProps,
): DownloadProgressModalHandle {
  props.coordinator.stopAll();

  const backdrop = document.createElement("div");
  backdrop.className = "bg2-modal-backdrop";

  const modeLabel = t(`common.modeNames.${props.mode}`);
  const titleText = props.isRepair
    ? t("download.repairTitle", { mode: modeLabel })
    : t("download.title", { mode: modeLabel });

  backdrop.innerHTML = `
    <section class="bg2-modal-slab" role="dialog" aria-modal="true" aria-labelledby="bg2-dl-title" style="width:min(740px, 94vw);">
      <div class="bg2-modal-header">
        <div>
          <h1 id="bg2-dl-title" class="bg2-modal-title" style="font-size:17.5px;">${escapeHtml(titleText)}</h1>
          <p class="bg2-modal-subtitle" data-subtitle></p>
        </div>
        <button class="bg2-medallion-btn close-sm bg2-gold-btn" type="button" data-cancel aria-label="${escapeHtml(t("download.cancelDownload"))}">
          ${ICONS.close}
        </button>
      </div>

      <div style="margin-bottom:18px;">
        <div class="bg2-progress-row">
          <div class="bg2-stone-recessed bg2-progress-trench" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" data-bar-role>
            <div class="bg2-blue-marble-fill" style="width:0%;" data-fill></div>
          </div>
          <span class="bg2-timecode bg2-inset-box" style="font-size:14px;" data-pct>0%</span>
        </div>
        <div style="font-size:16px;color:var(--bg2-text-carved-mid);text-shadow:1.5px 2px 2px #000, -1px -1px 0 #000;" data-status-line></div>
      </div>

      <div class="bg2-parchment-card is-static">
        <div class="bg2-parchment-content">
          <div class="bg2-phase-list" data-phases>
            <div class="bg2-phase-item done">
              <span class="bg2-phase-glyph" aria-hidden="true">✓</span>
              <span class="bg2-phase-item-text">${escapeHtml(t("download.stageSpace"))}</span>
            </div>
            <div class="bg2-phase-item current-blue" data-phase="download">
              <span class="bg2-phase-glyph" aria-hidden="true" data-phase-glyph style="color:#1b3b6f;">✦</span>
              <span class="bg2-phase-item-text" data-phase-text></span>
            </div>
            <div class="bg2-phase-item pending" data-phase="verify">
              <span class="bg2-phase-glyph" aria-hidden="true" data-phase-glyph>○</span>
              <span class="bg2-phase-item-text">${escapeHtml(t("download.stageVerify"))}</span>
            </div>
          </div>
          <div class="bg2-parchment-notice">
            <span class="bg2-quill-drawing" style="margin-top:2px;">${ICONS.shieldCheck}</span>
            <span>${escapeHtml(t("download.cancelNotice"))}</span>
          </div>
        </div>
      </div>

      <div class="bg2-modal-footer" style="margin-top:18px;">
        <button class="bg2-btn bg2-gold-btn" type="button" data-cancel>
          <span>${escapeHtml(t("download.cancelDownload"))}</span>
        </button>
      </div>
    </section>
  `;

  const subtitleEl = backdrop.querySelector<HTMLElement>("[data-subtitle]");
  const fillEl = backdrop.querySelector<HTMLElement>("[data-fill]");
  const barEl = backdrop.querySelector<HTMLElement>("[data-bar-role]");
  const pctEl = backdrop.querySelector<HTMLElement>("[data-pct]");
  const statusEl = backdrop.querySelector<HTMLElement>("[data-status-line]");
  const dlRowEl = backdrop.querySelector<HTMLElement>('[data-phase="download"]');
  const dlGlyphEl = dlRowEl?.querySelector<HTMLElement>("[data-phase-glyph]") ?? null;
  const dlTextEl = dlRowEl?.querySelector<HTMLElement>("[data-phase-text]") ?? null;
  const verRowEl = backdrop.querySelector<HTMLElement>('[data-phase="verify"]');
  const verGlyphEl = verRowEl?.querySelector<HTMLElement>("[data-phase-glyph]") ?? null;
  const cancelBtns = backdrop.querySelectorAll<HTMLButtonElement>("[data-cancel]");

  let lastPct = -1;
  let lastSubtitle = "";
  let lastStatus = "";
  let lastDlState = "";
  let lastDlText = "";
  let lastVerState = "";
  let lastCancelDisabled: boolean | null = null;

  const update = (next: DownloadProgressState): void => {
    const total = Math.max(0, next.totalBytes);
    const downloaded = Math.max(0, next.bytesDownloaded);
    const pct =
      next.stage === "completed"
        ? 100
        : total > 0
          ? Math.max(0, Math.min(100, Math.round((downloaded / total) * 100)))
          : 0;

    if (pct !== lastPct) {
      lastPct = pct;
      if (fillEl) fillEl.style.width = `${pct}%`;
      if (barEl) barEl.setAttribute("aria-valuenow", String(pct));
      if (pctEl) pctEl.textContent = `${pct}%`;
    }

    const dlText = formatBytes(downloaded);
    const totalText = formatBytes(total);
    const nextSubtitle = t("download.subtitle", {
      downloaded: dlText,
      total: totalText,
      speed: formatSpeed(next.speedBps),
    });
    if (subtitleEl && nextSubtitle !== lastSubtitle) {
      lastSubtitle = nextSubtitle;
      subtitleEl.textContent = nextSubtitle;
    }

    const nextStatus =
      next.stage === "verifying"
        ? t("download.statusVerifying", { percent: pct })
        : next.stage === "completed"
          ? t("download.statusCompleted", { percent: pct })
          : t("download.statusDownloading", { percent: pct });
    if (statusEl && nextStatus !== lastStatus) {
      lastStatus = nextStatus;
      statusEl.textContent = nextStatus;
    }

    const verifying = next.stage === "verifying";
    const completed = next.stage === "completed";

    const dlState = verifying || completed ? "done" : "current-blue";
    if (dlState !== lastDlState) {
      lastDlState = dlState;
      if (dlRowEl) dlRowEl.className = `bg2-phase-item ${dlState}`;
      if (dlGlyphEl) {
        dlGlyphEl.textContent = dlState === "done" ? "✓" : "✦";
        dlGlyphEl.style.color = dlState === "current-blue" ? "#1b3b6f" : "";
      }
    }

    const nextDlText = t("download.stageDownload", {
      mode: modeLabel,
      downloaded: dlText,
      total: totalText,
    });
    if (dlTextEl && nextDlText !== lastDlText) {
      lastDlText = nextDlText;
      dlTextEl.textContent = nextDlText;
    }

    const verState = completed ? "done" : verifying ? "current-blue" : "pending";
    if (verState !== lastVerState) {
      lastVerState = verState;
      if (verRowEl) verRowEl.className = `bg2-phase-item ${verState}`;
      if (verGlyphEl) {
        verGlyphEl.textContent = completed ? "✓" : verifying ? "✦" : "○";
        verGlyphEl.style.color = verState === "current-blue" ? "#1b3b6f" : "";
      }
    }

    const nextDisabled = Boolean(next.cancelling) || completed;
    if (nextDisabled !== lastCancelDisabled) {
      lastCancelDisabled = nextDisabled;
      cancelBtns.forEach((btn) => {
        btn.disabled = nextDisabled;
      });
    }
  };

  cancelBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      props.coordinator.stopAll();
      btn.disabled = true;
      props.onCancel();
    });
  });

  update(props.initialState);

  return { element: backdrop, update };
}

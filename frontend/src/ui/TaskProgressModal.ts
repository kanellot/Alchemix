/**
 * TaskProgressModal — View 04 (DOC-DEV-UI v0.1.1 Rule 4).
 * Uses the RED veined marble progress bar exclusively for extraction/audio tasks,
 * parchment stage log, transactional cleanup note, and Cancel Task button.
 */

import type { ModeId, TaskType } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface TaskProgressState {
  progress: number;
  stage: string;
  cancelling?: boolean;
}

export interface TaskProgressModalProps {
  coordinator: AudioTransportCoordinator;
  filename: string;
  task: TaskType;
  mode: ModeId;
  backendLabel: string;
  initialState: TaskProgressState;
  onCancel: () => void;
}

export interface TaskProgressModalHandle {
  element: HTMLElement;
  update: (next: TaskProgressState) => void;
}

const ORDERED_STAGES: readonly string[] = ["preparing", "separating", "saving"];

function resolveStageIndex(stage: string): number {
  const lowered = stage.toLowerCase();
  if (lowered === "completed") return ORDERED_STAGES.length;
  if (lowered.includes("sav") || lowered.includes("commit") || lowered.includes("writ")) return 2;
  if (lowered.includes("separat") || lowered.includes("infer") || lowered.includes("run")) return 1;
  return 0;
}

export function createTaskProgressModal(props: TaskProgressModalProps): TaskProgressModalHandle {
  props.coordinator.stopAll();

  const backdrop = document.createElement("div");
  backdrop.className = "bg2-modal-backdrop";

  const taskLabel = t(`tasks.labels.${props.task}`);
  const modeLabel = t(`common.modeNames.${props.mode}`);

  backdrop.innerHTML = `
    <section class="bg2-modal-slab" role="dialog" aria-modal="true" aria-labelledby="bg2-job-title" style="width:640px;max-width:95vw;">
      <div class="bg2-modal-header">
        <div>
          <h1 id="bg2-job-title" class="bg2-modal-title" style="font-size:17.5px;">${escapeHtml(t("tasks.processingTitle", { task: taskLabel }))}</h1>
          <p class="bg2-modal-subtitle">${escapeHtml(t("tasks.processingSubtitle", { file: props.filename, mode: modeLabel, backend: props.backendLabel }))}</p>
        </div>
        <button class="bg2-medallion-btn close-sm bg2-gold-btn" type="button" data-cancel aria-label="${escapeHtml(t("tasks.cancelTask"))}">
          ${ICONS.close}
        </button>
      </div>

      <div style="margin-bottom:18px;">
        <div class="bg2-progress-row">
          <div class="bg2-stone-recessed bg2-progress-trench" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" data-bar-role>
            <div class="bg2-red-marble-fill" style="width:0%;" data-fill></div>
          </div>
          <span class="bg2-timecode bg2-inset-box" style="font-size:14px;" data-pct>0%</span>
        </div>
        <div style="font-size:16px;color:var(--bg2-text-carved-mid);text-shadow:1.5px 2px 2px #000, -1px -1px 0 #000;" data-status-line></div>
      </div>

      <div class="bg2-parchment-card is-static">
        <div class="bg2-parchment-content">
          <div class="bg2-phase-list" data-phases></div>
          <div class="bg2-parchment-notice">
            <span class="bg2-quill-drawing" style="margin-top:2px;">${ICONS.shieldCheck}</span>
            <span>${escapeHtml(t("tasks.cancelNotice"))}</span>
          </div>
        </div>
      </div>

      <div class="bg2-modal-footer" style="margin-top:18px;">
        <button class="bg2-btn bg2-gold-btn" type="button" data-cancel>
          <span>${escapeHtml(t("tasks.cancelTask"))}</span>
        </button>
      </div>
    </section>
  `;

  const fillEl = backdrop.querySelector<HTMLElement>("[data-fill]");
  const barEl = backdrop.querySelector<HTMLElement>("[data-bar-role]");
  const pctEl = backdrop.querySelector<HTMLElement>("[data-pct]");
  const statusEl = backdrop.querySelector<HTMLElement>("[data-status-line]");
  const phasesEl = backdrop.querySelector<HTMLElement>("[data-phases]");
  const cancelBtns = backdrop.querySelectorAll<HTMLButtonElement>("[data-cancel]");

  const update = (next: TaskProgressState): void => {
    const pct = Math.max(0, Math.min(100, Math.round(next.progress)));
    if (fillEl) fillEl.style.width = `${pct}%`;
    if (barEl) barEl.setAttribute("aria-valuenow", String(pct));
    if (pctEl) pctEl.textContent = `${pct}%`;

    const stageIdx = resolveStageIndex(next.stage);
    const knownKey = `tasks.stages.${next.stage}`;
    const localized = t(knownKey);
    const stageText = localized !== knownKey ? localized : t(`tasks.stages.${ORDERED_STAGES[Math.min(stageIdx, 2)] ?? "separating"}`);
    if (statusEl) {
      statusEl.textContent = t("tasks.progressLabel", { stage: stageText, percent: pct });
    }

    if (phasesEl) {
      phasesEl.innerHTML = ORDERED_STAGES.map((stageKey, idx) => {
        const cls = idx < stageIdx ? "done" : idx === stageIdx ? "current" : "pending";
        const glyph = idx < stageIdx ? "✓" : idx === stageIdx ? "✦" : "○";
        const glyphStyle = idx === stageIdx ? ' style="color:#7d180c;"' : "";
        return `
          <div class="bg2-phase-item ${cls}">
            <span${glyphStyle}>${glyph}</span>
            <span>${escapeHtml(t(`tasks.stages.${stageKey}`))}</span>
          </div>
        `;
      }).join("");
    }

    cancelBtns.forEach((btn) => {
      btn.disabled = Boolean(next.cancelling);
    });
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

/**
 * ExtractTaskModal — View 03 (DOC-DEV-UI v0.1.1).
 * All 3 tasks (Acapella, Instrumental, Stems) are always enabled when the active
 * mode is intact. Single selection via wax seal radio mark.
 */

import type { ModeId, TaskType } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface ExtractTaskModalProps {
  coordinator: AudioTransportCoordinator;
  filename: string;
  activeMode: ModeId;
  initialTask?: TaskType;
  onStart: (task: TaskType) => void;
  onClose: () => void;
  onDomUpdated?: () => void;
}

const TASK_OPTIONS: Array<{ id: TaskType; icon: string }> = [
  { id: "acapella", icon: ICONS.micInk },
  { id: "instrumental", icon: ICONS.noteInk },
  { id: "stems", icon: ICONS.stemsInk },
];

export function renderExtractTaskModal(props: ExtractTaskModalProps): HTMLElement {
  props.coordinator.stopAll();

  let selectedTask: TaskType = props.initialTask ?? "acapella";
  const modeLabel = t(`common.modeNames.${props.activeMode}`);

  const backdrop = document.createElement("div");
  backdrop.className = "bg2-modal-backdrop";

  const optionsHtml = TASK_OPTIONS.map((opt, idx) => {
    const isSelected = opt.id === selectedTask;
    return `
      <button type="button" class="bg2-parchment-card bg2-parchment-row bg2-extract-option ${isSelected ? "selected" : ""}" data-task="${opt.id}" data-parchment-idx="${idx % 3}" role="radio" aria-checked="${isSelected}" style="width:100%;text-align:left;">
        <div class="bg2-parchment-content">
          <span class="bg2-quill-drawing">${opt.icon}</span>
          <div>
            <h3 class="bg2-parchment-title" style="font-size:15px;margin-bottom:2px;">${escapeHtml(t(`tasks.${opt.id}.title`))}</h3>
            <p class="bg2-parchment-desc" style="font-size:15px;">${escapeHtml(t(`tasks.${opt.id}.desc`, { mode: modeLabel }))}</p>
          </div>
          <span class="bg2-seal-check" aria-hidden="true">✓</span>
        </div>
      </button>
    `;
  }).join("");

  backdrop.innerHTML = `
    <section class="bg2-modal-slab" role="dialog" aria-modal="true" aria-labelledby="bg2-extract-title" style="width:720px;max-width:95vw;">
      <div class="bg2-modal-header">
        <div>
          <div class="bg2-modal-kicker">${escapeHtml(t("tasks.modalKicker"))}</div>
          <h1 id="bg2-extract-title" class="bg2-modal-title">${escapeHtml(t("tasks.modalTitle", { file: props.filename }))}</h1>
        </div>
        <button class="bg2-medallion-btn close-sm bg2-gold-btn" type="button" data-close aria-label="${escapeHtml(t("common.close"))}">
          ${ICONS.close}
        </button>
      </div>

      <div class="bg2-parchment-stack" role="radiogroup" aria-label="${escapeHtml(t("tasks.modalKicker"))}">
        ${optionsHtml}
      </div>

      <div class="bg2-modal-footer">
        <button class="bg2-btn bg2-gold-btn" type="button" data-close>
          <span>${escapeHtml(t("common.cancel"))}</span>
        </button>
        <button class="bg2-btn-ornate compact" type="button" data-start>
          <span>${escapeHtml(t("tasks.startExtraction"))}</span>
        </button>
      </div>
    </section>
  `;

  const taskButtons = backdrop.querySelectorAll<HTMLButtonElement>("[data-task]");
  const syncSelection = (): void => {
    taskButtons.forEach((btn) => {
      const isSelected = btn.dataset.task === selectedTask;
      btn.classList.toggle("selected", isSelected);
      btn.setAttribute("aria-checked", String(isSelected));
    });
  };

  taskButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const task = btn.dataset.task as TaskType | undefined;
      if (!task || task === selectedTask) return;
      selectedTask = task;
      syncSelection();
    });
  });

  backdrop.querySelectorAll<HTMLButtonElement>("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => {
      props.coordinator.stopAll();
      props.onClose();
    });
  });

  backdrop.querySelector<HTMLButtonElement>("[data-start]")?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onStart(selectedTask);
  });

  return backdrop;
}

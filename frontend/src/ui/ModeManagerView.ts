/**
 * ModeManagerView — View 05 (DOC-DEV-UI v0.1.1 Rule 5).
 * Strict compliance:
 * - NO global disk usage bar or total disk space counter
 * - Users manage each mode individually (no retain-previous-mode toggle)
 * - Locked (not installed / incomplete / HW-blocked) mode parchments are NOT selectable
 * - Per-mode action table with ↓ DESCARGAR / REPARAR / ELIMINAR
 * - Zero-modes warning banner when redirected from MainWorkspace with 0 modes installed
 * - Sunken-stone active inference engine bar at bottom
 */

import type { HardwareProfile, ModeId, ModeSummary } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { formatBytes, t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface ModeManagerViewProps {
  coordinator: AudioTransportCoordinator;
  hardware: HardwareProfile;
  modes: ModeSummary[];
  activeBackend: string | null;
  showZeroModesBanner: boolean;
  switchingMode?: ModeId | null;
  onBack: () => void;
  onActivateMode: (mode: ModeId) => void;
  onDownloadMode: (mode: ModeId) => void;
  onRepairMode: (mode: ModeId) => void;
  onDeleteMode: (mode: ModeId) => void;
}

function buildModeStatusBadgeHtml(summary: ModeSummary, isSwitching: boolean): string {
  if (isSwitching) {
    return `<span class="bg2-inset-box is-warning" style="font-size:11.5px;padding:3px 10px;"><span class="bg2-status-dot warn"></span>${escapeHtml(t("modes.switchingMode"))}</span>`;
  }
  const isInstalled = summary.status === "installed";
  const isIncomplete = summary.status === "incomplete";
  if (isInstalled && summary.is_active) {
    return `<span class="bg2-inset-box" style="font-size:11.5px;padding:3px 10px;"><span class="bg2-status-dot"></span>${escapeHtml(t("modes.statusActive"))}</span>`;
  }
  if (isInstalled) {
    return `<span class="bg2-inset-box" style="font-size:11.5px;padding:3px 10px;"><span class="bg2-status-dot cyan"></span>${escapeHtml(t("modes.statusInstalled"))}</span>`;
  }
  if (isIncomplete) {
    return `<span class="bg2-inset-box is-warning" style="font-size:11.5px;padding:3px 10px;"><span class="bg2-status-dot warn"></span>${escapeHtml(t("modes.statusIncomplete"))}</span>`;
  }
  return `<span class="bg2-inset-box" style="font-size:11.5px;padding:3px 10px;color:var(--bg2-text-carved-muted);">${escapeHtml(t("modes.statusNotInstalled"))}</span>`;
}

export function updateModeSwitchingState(
  root: ParentNode,
  switchingMode: ModeId | null,
  modes: ModeSummary[],
  allowedModes?: readonly ModeId[],
): void {
  const modeMap = new Map(modes.map((m) => [m.mode, m]));
  const allowedSet = allowedModes ? new Set<ModeId>(allowedModes) : null;
  const busy = switchingMode !== null;

  root.querySelectorAll<HTMLButtonElement>("[data-activate-mode]").forEach((btn) => {
    const mode = btn.dataset.activateMode as ModeId | undefined;
    if (!mode) return;
    const summary = modeMap.get(mode);
    if (!summary) return;
    const isInstalled = summary.status === "installed";
    const isAllowed = allowedSet ? allowedSet.has(mode) : btn.dataset.allowed !== "false";
    const canSelect = isInstalled && isAllowed;
    const isSwitchingThis = busy && mode === switchingMode;
    const isSelected = summary.is_active && canSelect;

    btn.dataset.allowed = String(isAllowed);
    btn.classList.toggle("is-switching", isSwitchingThis);
    btn.classList.toggle("selected", isSelected);
    btn.classList.toggle("disabled", !canSelect);
    btn.disabled = busy || !canSelect;
    if (busy || !canSelect) {
      btn.setAttribute("aria-disabled", "true");
      if (busy) {
        btn.setAttribute("aria-busy", String(isSwitchingThis));
      } else {
        btn.removeAttribute("aria-busy");
      }
    } else {
      btn.removeAttribute("aria-disabled");
      btn.removeAttribute("aria-busy");
      btn.setAttribute("aria-pressed", String(isSelected));
    }

    const noteEl = btn.querySelector<HTMLElement>("[data-switching-note]");
    if (noteEl) {
      noteEl.hidden = !isSwitchingThis;
    }
  });

  root.querySelectorAll<HTMLElement>("[data-mode-status]").forEach((cell) => {
    const mode = cell.dataset.modeStatus as ModeId | undefined;
    if (!mode) return;
    const summary = modeMap.get(mode);
    if (!summary) return;
    cell.innerHTML = buildModeStatusBadgeHtml(summary, busy && mode === switchingMode);
  });
}

function renderTaskBreakdown(summary: ModeSummary): string {
  const rows: string[] = [];
  const acapella = summary.tasks.acapella ?? [];
  const instrumental = summary.tasks.instrumental ?? [];
  const stems = summary.tasks.stems ?? [];

  if (acapella.length > 0) {
    rows.push(
      `<div><strong>${escapeHtml(t("modes.taskCountAcapella"))}</strong> ${escapeHtml(acapella.map((m) => m.name).join(" + "))}</div>`,
    );
  }
  if (instrumental.length > 0) {
    rows.push(
      `<div><strong>${escapeHtml(t("modes.taskCountInstrumental"))}</strong> ${escapeHtml(instrumental.map((m) => m.name).join(" + "))}</div>`,
    );
  }
  if (stems.length > 0) {
    const stemCount = summary.mode === "light" ? 4 : 6;
    rows.push(
      `<div><strong>${escapeHtml(t("modes.taskCountStems", { count: stemCount }))}</strong> ${escapeHtml(stems.map((m) => m.name).join(" + "))}</div>`,
    );
  }
  return rows.length > 0 ? `<div class="bg2-model-spec-list">${rows.join("")}</div>` : "";
}

function buildBackendDescription(backend: string, hw: HardwareProfile): { text: string; accelerated: boolean } {
  const normalized = backend.toLowerCase();
  const suffix = hw.backend_override
    ? " (override)"
    : hw.backend_source === "fallback"
      ? " (fallback)"
      : "";
  if (normalized === "cpu") {
    return {
      text: `CPU${suffix} · ${hw.cpu_cores_physical} CPU cores`,
      accelerated: false,
    };
  }
  const gpuText = hw.selected_gpu
    ? `${hw.selected_gpu.name}${hw.selected_gpu.vram_gb > 0 ? ` (${Math.round(hw.selected_gpu.vram_gb * 10) / 10} GB VRAM)` : ""}`
    : `${hw.cpu_cores_physical} CPU cores`;
  return { text: `${backend.toUpperCase()}${suffix} · ${gpuText}`, accelerated: true };
}

export function renderModeManagerView(props: ModeManagerViewProps): HTMLElement {
  const main = document.createElement("main");
  main.className = "bg2-models-container";

  const allowedSet = new Set<ModeId>(props.hardware.allowed_modes);
  const backendId = props.hardware.effective_backend ?? props.hardware.recommended_backend;
  const backendInfo = buildBackendDescription(backendId, props.hardware);

  const bannerHtml = props.showZeroModesBanner
    ? `
      <div class="bg2-warning-banner" role="alert">
        <span style="display:inline-flex;">${ICONS.errorWarnInk.replace('width="34" height="34"', 'width="22" height="22"')}</span>
        <span>${escapeHtml(t("modes.zeroModesBanner"))}</span>
      </div>
    `
    : "";

  const switchingMode = props.switchingMode ?? null;
  const isBusySwitching = switchingMode !== null;

  const cardsHtml = props.modes
    .map((summary, idx) => {
      const isInstalled = summary.status === "installed";
      const isIncomplete = summary.status === "incomplete";
      const isAllowed = allowedSet.has(summary.mode);
      const canSelect = isInstalled && isAllowed;
      const isSelected = summary.is_active && isInstalled && isAllowed;
      const isSwitchingThis = isBusySwitching && summary.mode === switchingMode;
      const isDisabled = isBusySwitching || !canSelect;
      const sizeBytes = summary.expected_bytes > 0 ? summary.expected_bytes : summary.disk_bytes;
      const sizeText = formatBytes(sizeBytes);
      const restrictionText = props.hardware.mode_restrictions[summary.mode];

      const pillText = !isAllowed
        ? restrictionText || t("modes.lockedHw")
        : isInstalled
          ? `${t(`common.modeTiers.${summary.mode}`)} · ${sizeText}`
          : isIncomplete
            ? `${t("modes.statusIncomplete")} · ${sizeText}`
            : t("modes.lockedNotInstalled", { size: sizeText });

      const pillClass = isInstalled && isAllowed ? "ok" : "warn";

      return `
        <button
          type="button"
          class="bg2-parchment-card ${isSelected ? "selected" : ""} ${!canSelect ? "disabled" : ""} ${isSwitchingThis ? "is-switching" : ""}"
          data-activate-mode="${summary.mode}"
          data-allowed="${isAllowed}"
          data-parchment-idx="${idx % 3}"
          ${isDisabled ? 'disabled aria-disabled="true"' : `aria-pressed="${isSelected}"`}
          ${isBusySwitching ? `aria-busy="${isSwitchingThis}"` : ""}
          style="text-align:left;width:100%;"
        >
          <div class="bg2-parchment-content">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;gap:8px;">
              <h3 class="bg2-parchment-title">${escapeHtml(t(`common.modeNames.${summary.mode}`))}</h3>
              ${
                canSelect
                  ? '<span class="bg2-seal-check" aria-hidden="true">✓</span>'
                  : `<span class="bg2-quill-drawing" style="color:#69150a;">${ICONS.lockInk}</span>`
              }
            </div>
            <div style="margin-bottom:8px;display:flex;align-items:center;flex-wrap:wrap;gap:4px;">
              <span class="bg2-parchment-pill ${pillClass}">${escapeHtml(pillText)}</span>
              <span class="bg2-switching-label" data-switching-note ${isSwitchingThis ? "" : "hidden"}>${escapeHtml(t("modes.switchingMode"))}</span>
            </div>
            <p class="bg2-parchment-desc" style="font-size:14.5px;">${escapeHtml(t(`common.modeDescriptions.${summary.mode}`))}</p>
            ${renderTaskBreakdown(summary)}
          </div>
        </button>
      `;
    })
    .join("");

  const tableRowsHtml = props.modes
    .map((summary) => {
      const isInstalled = summary.status === "installed";
      const isIncomplete = summary.status === "incomplete";
      const isAllowed = allowedSet.has(summary.mode);
      const isSwitchingThis = isBusySwitching && summary.mode === switchingMode;
      const sizeBytes =
        isInstalled && summary.disk_bytes > 0 ? summary.disk_bytes : summary.expected_bytes;
      const sizeLabel = formatBytes(sizeBytes);

      const statusBadge = buildModeStatusBadgeHtml(summary, isSwitchingThis);

      let actionBtns = "";
      if (isInstalled) {
        actionBtns = `
          <button class="bg2-btn bg2-btn-sm bg2-btn-danger" type="button" data-delete-mode="${summary.mode}">
            <span>${escapeHtml(t("modes.deleteAction", { size: sizeLabel }))}</span>
          </button>
        `;
      } else if (isIncomplete) {
        const missingCount = summary.missing_assets.length;
        const repairLabel =
          missingCount > 0
            ? t("modes.repairAction", { count: missingCount })
            : t("modes.repairActionSimple");
        const restrictionText = !isAllowed
          ? props.hardware.mode_restrictions[summary.mode] || t("modes.lockedHw")
          : "";
        actionBtns = `
          <div style="display:flex;gap:8px;flex-wrap:wrap;justify-content:flex-end;">
            <button class="bg2-btn bg2-btn-sm bg2-gold-btn" type="button" data-repair-mode="${summary.mode}" ${!isAllowed ? `disabled title="${escapeHtml(restrictionText)}"` : ""}>
              <span>${escapeHtml(repairLabel)}</span>
            </button>
            <button class="bg2-btn bg2-btn-sm bg2-btn-danger" type="button" data-delete-mode="${summary.mode}">
              <span>${escapeHtml(t("modes.deleteAction", { size: formatBytes(summary.disk_bytes) }))}</span>
            </button>
          </div>
        `;
      } else {
        const restrictionText = !isAllowed
          ? props.hardware.mode_restrictions[summary.mode] || t("modes.lockedHw")
          : "";
        actionBtns = `
          <div style="display:flex;flex-direction:column;align-items:flex-end;gap:4px;">
            <button class="bg2-btn bg2-btn-sm" type="button" data-download-mode="${summary.mode}" ${!isAllowed ? `disabled title="${escapeHtml(restrictionText)}"` : ""}>
              <span>${escapeHtml(t("modes.downloadAction", { size: formatBytes(summary.expected_bytes) }))}</span>
            </button>
            ${
              restrictionText
                ? `<span style="font-size:11px;color:var(--bg2-text-carved-muted);text-align:right;max-width:260px;">${escapeHtml(restrictionText)}</span>`
                : ""
            }
          </div>
        `;
      }

      return `
        <div class="bg2-stone-panel bg2-models-row" data-mode-row="${summary.mode}">
          <div style="font-size:17px;font-weight:700;text-shadow:1.5px 2px 2px #000;">${escapeHtml(t(`common.modeNames.${summary.mode}`))}</div>
          <div class="bg2-timecode bg2-inset-box" style="justify-self:start;font-size:12.5px;">${escapeHtml(sizeLabel)}</div>
          <div data-mode-status="${summary.mode}">${statusBadge}</div>
          <div style="justify-self:end;">${actionBtns}</div>
        </div>
      `;
    })
    .join("");

  main.innerHTML = `
    <section class="bg2-stone-panel" style="padding:10px 18px 14px;">
      <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:14px;gap:12px;flex-wrap:wrap;">
        <div class="bg2-plaque-stone" style="padding:6px 18px;">
          <h1 class="bg2-chiseled-title bg2-silver-title" style="font-size:18px;">${escapeHtml(t("modes.title"))}</h1>
        </div>
        <button class="bg2-btn" type="button" data-back>
          <span>${escapeHtml(t("common.back"))}</span>
        </button>
      </div>

      ${bannerHtml}

      <div class="bg2-cards-grid" style="margin-bottom:18px;gap:20px;" role="radiogroup" aria-label="${escapeHtml(t("modes.title"))}">
        ${cardsHtml}
      </div>

      <div class="bg2-models-table">
        <div class="bg2-models-thead">
          <div>${escapeHtml(t("modes.tableMode"))}</div>
          <div>${escapeHtml(t("modes.tableSize"))}</div>
          <div>${escapeHtml(t("modes.tableStatus"))}</div>
          <div style="text-align:right;">${escapeHtml(t("modes.tableActions"))}</div>
        </div>
        ${tableRowsHtml}
      </div>

      <div class="bg2-stone-sunken bg2-hw-bar" style="justify-content:space-between;flex-wrap:wrap;">
        <div style="display:flex;align-items:center;gap:12px;">
          <span style="color:var(--bg2-text-carved-bright);display:inline-flex;">${ICONS.chip}</span>
          <span>
            <strong>${escapeHtml(t("modes.inferenceEngine"))}</strong>
            &nbsp;${escapeHtml(backendInfo.text)}
          </span>
        </div>
        <span class="bg2-inset-box" style="font-size:11.5px;padding:3px 10px;">
          <span class="bg2-status-dot ${backendInfo.accelerated ? "" : "muted"}"></span>
          <span>${escapeHtml(backendInfo.accelerated ? t("modes.accelerationActive") : t("modes.cpuFallback"))}</span>
        </span>
      </div>
    </section>
  `;

  main.querySelector<HTMLButtonElement>("[data-back]")?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onBack();
  });

  main.querySelectorAll<HTMLButtonElement>("[data-activate-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.disabled || btn.classList.contains("selected")) return;
      const mode = btn.dataset.activateMode as ModeId | undefined;
      if (!mode) return;
      props.coordinator.stopAll();
      props.onActivateMode(mode);
    });
  });

  main.querySelectorAll<HTMLButtonElement>("[data-download-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.disabled) return;
      const mode = btn.dataset.downloadMode as ModeId | undefined;
      if (!mode) return;
      props.coordinator.stopAll();
      props.onDownloadMode(mode);
    });
  });

  main.querySelectorAll<HTMLButtonElement>("[data-repair-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.disabled) return;
      const mode = btn.dataset.repairMode as ModeId | undefined;
      if (!mode) return;
      props.coordinator.stopAll();
      props.onRepairMode(mode);
    });
  });

  main.querySelectorAll<HTMLButtonElement>("[data-delete-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const mode = btn.dataset.deleteMode as ModeId | undefined;
      if (!mode) return;
      props.coordinator.stopAll();
      props.onDeleteMode(mode);
    });
  });

  return main;
}

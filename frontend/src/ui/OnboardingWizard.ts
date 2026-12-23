/**
 * OnboardingWizard — View 02 (DOC-DEV-UI v0.1.1).
 * - Mandatory CAT | ES | EN switcher (rendered by TopBar)
 * - Sunken-stone hardware detection bar consuming real HardwareProfile
 * - 3 mode parchments with HW lock explanations (NO task checkboxes!)
 * - Download size & free disk summary from real API plan payload
 */

import type { DownloadPlan, HardwareProfile, ModeId, ModeSummary } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { formatBytes, t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface OnboardingWizardProps {
  coordinator: AudioTransportCoordinator;
  hardware: HardwareProfile;
  modes: ModeSummary[];
  selectedMode: ModeId;
  activePlan: DownloadPlan | null;
  onSelectMode: (mode: ModeId) => void;
  onConfirmInstall: (mode: ModeId) => void;
}

export function updateOnboardingSelection(
  root: ParentNode,
  selectedMode: ModeId,
  allowedModes: ModeId[],
  modes: ModeSummary[],
): void {
  const allowedSet = new Set<ModeId>(allowedModes);
  root.querySelectorAll<HTMLButtonElement>("[data-mode-card]").forEach((btn) => {
    const mode = btn.dataset.modeCard as ModeId | undefined;
    if (!mode) return;
    const isAllowed = allowedSet.has(mode);
    const isSelected = isAllowed && mode === selectedMode;
    btn.classList.toggle("selected", isSelected);
    if (isAllowed) {
      btn.setAttribute("aria-pressed", String(isSelected));
    }
  });

  const confirmBtn = root.querySelector<HTMLButtonElement>("[data-confirm]");
  if (confirmBtn) {
    confirmBtn.disabled = !allowedSet.has(selectedMode);
  }

  const downloadSizeEl = root.querySelector<HTMLElement>("[data-download-size]");
  if (downloadSizeEl) {
    const expected = modes.find((m) => m.mode === selectedMode)?.expected_bytes ?? 0;
    downloadSizeEl.textContent = formatBytes(expected);
  }
}

export function updateOnboardingPlanSummary(
  root: ParentNode,
  downloadSizeText: string,
  freeSpaceText: string,
): void {
  const downloadSizeEl = root.querySelector<HTMLElement>("[data-download-size]");
  if (downloadSizeEl && downloadSizeEl.textContent !== downloadSizeText) {
    downloadSizeEl.textContent = downloadSizeText;
  }
  const freeSpaceEl = root.querySelector<HTMLElement>("[data-free-space]");
  if (freeSpaceEl && freeSpaceEl.textContent !== freeSpaceText) {
    freeSpaceEl.textContent = freeSpaceText;
  }
}

export function formatHardwareSummary(hw: HardwareProfile): string {
  const osLabel = `${hw.os_name} ${hw.os_version}`.trim();
  const gpuLabel = hw.selected_gpu
    ? `${hw.selected_gpu.name}${hw.selected_gpu.vram_gb > 0 ? ` (${t("onboarding.vramUnit", { vram: Math.round(hw.selected_gpu.vram_gb * 10) / 10 })})` : ""}`
    : t("onboarding.cpuOnly", { cores: hw.cpu_cores_physical });
  const ramLabel = t("onboarding.ramUnit", { ram: Math.round(hw.ram_total_gb) });
  return `${osLabel} · ${gpuLabel} · ${ramLabel}`;
}

export function renderOnboardingWizard(props: OnboardingWizardProps): DocumentFragment {
  const fragment = document.createDocumentFragment();
  const main = document.createElement("main");
  main.className = "bg2-onboarding-body";

  const allowedSet = new Set<ModeId>(props.hardware.allowed_modes);
  const warningsHtml = props.hardware.warnings
    .map((w) => {
      const code = w.error_code ?? w.code ?? "";
      const key =
        code === "WARN_NVIDIA_DRIVER_OUTDATED"
          ? "errors.warn_nvidia_driver_outdated.body"
          : code === "WARN_LINUX_KFD_PERMISSIONS"
            ? "errors.warn_linux_kfd_permissions.body"
            : null;
      const text = key
        ? t(key, { driver: w.driver_version ?? "" })
        : w.message ?? code;
      if (!text) return "";
      return `
        <div class="bg2-warning-banner" role="status">
          <span style="display:inline-flex;">${ICONS.errorWarnInk.replace('width="34" height="34"', 'width="20" height="20"')}</span>
          <span>${escapeHtml(text)}</span>
        </div>
      `;
    })
    .filter(Boolean)
    .join("");

  const cardsHtml = props.modes
    .map((summary, idx) => {
      const isAllowed = allowedSet.has(summary.mode);
      const isSelected = isAllowed && summary.mode === props.selectedMode;
      const restrictionText = props.hardware.mode_restrictions[summary.mode];
      const sizeBytes = summary.expected_bytes > 0 ? summary.expected_bytes : summary.disk_bytes;
      const sizeLabel = sizeBytes > 0 ? `~${formatBytes(sizeBytes)}` : "—";
      const pillText = isAllowed
        ? `${t(`common.modeTiers.${summary.mode}`)} · ${sizeLabel}`
        : restrictionText || t("onboarding.unavailable");

      return `
        <button
          type="button"
          class="bg2-parchment-card ${isSelected ? "selected" : ""} ${!isAllowed ? "disabled" : ""}"
          data-mode-card="${summary.mode}"
          data-parchment-idx="${idx % 3}"
          ${!isAllowed ? 'disabled aria-disabled="true"' : `aria-pressed="${isSelected}"`}
          style="text-align:left;width:100%;"
        >
          <div class="bg2-parchment-content">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:10px;gap:8px;">
              <h3 class="bg2-parchment-title">${escapeHtml(t(`common.modeNames.${summary.mode}`))}</h3>
              ${
                isAllowed
                  ? '<span class="bg2-seal-check" aria-hidden="true">✓</span>'
                  : `<span class="bg2-quill-drawing" style="color:#69150a;">${ICONS.lockInk}</span>`
              }
            </div>
            <div style="margin-bottom:12px;">
              <span class="bg2-parchment-pill ${!isAllowed ? "warn" : ""}">${escapeHtml(pillText)}</span>
            </div>
            <p class="bg2-parchment-desc">${escapeHtml(t(`common.modeDescriptions.${summary.mode}`))}</p>
          </div>
        </button>
      `;
    })
    .join("");

  const downloadSizeText =
    props.activePlan !== null
      ? formatBytes(props.activePlan.total_bytes)
      : formatBytes(
          props.modes.find((m) => m.mode === props.selectedMode)?.expected_bytes ?? 0,
        );
  const freeSpaceText =
    props.activePlan !== null ? formatBytes(props.activePlan.disk_free_bytes) : "—";

  main.innerHTML = `
    <div>
      <div class="bg2-plaque-stone" style="margin-bottom:10px;padding:8px 22px;">
        <h1 class="bg2-chiseled-title bg2-silver-title" style="font-size:20px;">${escapeHtml(t("onboarding.title"))}</h1>
      </div>
      <p style="font-size:17.5px;color:var(--bg2-text-carved-mid);text-shadow:1.5px 2px 3px #000, -1px -1px 0 #000;">
        ${escapeHtml(t("onboarding.subtitle"))}
      </p>
    </div>

    <div class="bg2-stone-sunken bg2-hw-bar">
      <span style="color:var(--bg2-text-carved-bright);display:inline-flex;">${ICONS.chip}</span>
      <span>
        <strong>${escapeHtml(t("onboarding.detectedHardware"))}</strong>
        &nbsp;${escapeHtml(formatHardwareSummary(props.hardware))}
      </span>
    </div>

    ${warningsHtml ? `<div class="bg2-hw-warnings">${warningsHtml}</div>` : ""}

    <section style="margin-top:8px;">
      <h2 class="bg2-section-label">${escapeHtml(t("onboarding.chooseTier"))}</h2>
      <div class="bg2-cards-grid" role="radiogroup" aria-label="${escapeHtml(t("onboarding.chooseTier"))}">
        ${cardsHtml}
      </div>
    </section>
  `;

  const footer = document.createElement("footer");
  footer.className = "bg2-footer-bar";
  footer.innerHTML = `
    <div class="bg2-disk-summary">
      ${ICONS.disk}
      <span>
        ${escapeHtml(t("onboarding.totalDownload"))} <strong data-download-size>${escapeHtml(downloadSizeText)}</strong>
        &middot; ${escapeHtml(t("onboarding.freeSpace"))} <strong data-free-space>${escapeHtml(freeSpaceText)}</strong>
      </span>
    </div>

    <button class="bg2-btn-ornate" type="button" data-confirm ${!allowedSet.has(props.selectedMode) ? "disabled" : ""}>
      <span>${escapeHtml(t("onboarding.confirmInstall"))}</span>
    </button>
  `;

  main.querySelectorAll<HTMLButtonElement>("[data-mode-card]").forEach((btn) => {
    btn.addEventListener("click", () => {
      if (btn.disabled) return;
      const mode = btn.dataset.modeCard as ModeId | undefined;
      if (!mode) return;
      props.coordinator.stopAll();
      props.onSelectMode(mode);
    });
  });

  footer.querySelector<HTMLButtonElement>("[data-confirm]")?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onConfirmInstall(props.selectedMode);
  });

  fragment.append(main, footer);
  return fragment;
}

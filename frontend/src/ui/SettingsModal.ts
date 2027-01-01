/**
 * SettingsModal — View 06 (DOC-DEV-UI v0.1.1).
 * - Configurable output_dir (via OS folder dialog)
 * - Read-only managed models_dir
 * - Mandatory language selector order: CAT | ES | EN
 * - Application version footer
 */

import type { AppConfig } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { LANGUAGE_LABELS, LANGUAGE_ORDER, type LanguageCode, t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface SettingsModalProps {
  coordinator: AudioTransportCoordinator;
  config: AppConfig;
  version: string;
  onSelectFolder: () => Promise<string | null>;
  onOpenLogsFolder?: () => void;
  onSave: (patch: { output_dir: string; language: LanguageCode; enable_diagnostic_logs: boolean }) => Promise<void>;
  onClose: () => void;
  uninstallViaOs?: boolean;
  onOpenAppsSettings?: () => Promise<{ ok: boolean; supported: boolean; reason?: string }>;
  onRequestUninstall?: () => void;
  onDomUpdated?: () => void;
}

export interface UninstallConfirmModalProps {
  coordinator: AudioTransportCoordinator;
  outputDir: string;
  onConfirm: () => Promise<{ ok: boolean; supported: boolean; reason?: string }>;
  onCancel: () => void;
}

export function renderSettingsModal(props: SettingsModalProps): HTMLElement {
  props.coordinator.stopAll();

  let draftOutputDir = props.config.output_dir;
  let draftLanguage: LanguageCode = props.config.language;
  let draftDiagnosticLogs = props.config.enable_diagnostic_logs ?? true;

  const backdrop = document.createElement("div");
  backdrop.className = "bg2-modal-backdrop";

  const modelsDisplay = props.config.models_dir ?? t("settings.modelsDirManagedPlaceholder");

  const langCardsHtml = LANGUAGE_ORDER.map((code, idx) => {
    const selected = code === draftLanguage ? "selected" : "";
    return `
      <button type="button" class="bg2-parchment-card bg2-parchment-row bg2-lang-card ${selected}" data-lang-card="${code}" data-parchment-idx="${idx % 3}" aria-pressed="${code === draftLanguage}" style="text-align:left;">
        <div class="bg2-parchment-content">
          <span class="bg2-parchment-title" style="font-size:14.5px;">${escapeHtml(LANGUAGE_LABELS[code].native)}</span>
          <span class="bg2-seal-check" aria-hidden="true">✓</span>
        </div>
      </button>
    `;
  }).join("");

  const uninstallSectionHtml = props.uninstallViaOs
    ? `
      <div class="bg2-uninstall-row">
        <div class="bg2-uninstall-os">
          <div class="bg2-field-help" style="margin:0;font-size:14.5px;">${escapeHtml(t("settings.uninstall.osManagedNotice"))}</div>
          <div>
            <button class="bg2-btn bg2-btn-sm" type="button" data-open-apps-settings>
              <span>${escapeHtml(t("settings.uninstall.openAppsSettings"))}</span>
            </button>
          </div>
          <div class="bg2-uninstall-notice" data-open-apps-notice role="status" hidden></div>
        </div>
      </div>
    `
    : `
      <div class="bg2-uninstall-row">
        <button class="bg2-btn bg2-btn-danger" type="button" data-request-uninstall>
          <span>${escapeHtml(t("settings.uninstall.button"))}</span>
        </button>
      </div>
    `;

  backdrop.innerHTML = `
    <section class="bg2-modal-slab" role="dialog" aria-modal="true" aria-labelledby="bg2-settings-title" style="width:680px;max-width:95vw;">
      <div class="bg2-modal-header">
        <div style="display:flex;align-items:center;gap:10px;">
          <span style="color:var(--bg2-text-carved-bright);display:inline-flex;">${ICONS.gear}</span>
          <h1 id="bg2-settings-title" class="bg2-modal-title">${escapeHtml(t("settings.title"))}</h1>
        </div>
        <button class="bg2-medallion-btn close-sm bg2-gold-btn" type="button" data-close aria-label="${escapeHtml(t("common.close"))}">
          ${ICONS.close}
        </button>
      </div>

      <div class="bg2-field-group">
        <div class="bg2-field-label">${escapeHtml(t("settings.outputDirLabel"))}</div>
        <div class="bg2-field-help">${escapeHtml(t("settings.outputDirHelp"))}</div>
        <div class="bg2-path-row">
          <div class="bg2-stone-recessed bg2-path-box" title="${escapeHtml(draftOutputDir)}">
            ${ICONS.folder}
            <span data-output-path>${escapeHtml(draftOutputDir)}</span>
          </div>
          <button class="bg2-btn" type="button" data-change-folder>
            <span>${escapeHtml(t("settings.changeFolder"))}</span>
          </button>
        </div>
      </div>

      <div class="bg2-field-group">
        <div class="bg2-field-label">${escapeHtml(t("settings.modelsDirLabel"))}</div>
        <div class="bg2-stone-recessed bg2-path-box readonly" title="${escapeHtml(modelsDisplay)}" style="margin-top:6px;margin-bottom:5px;">
          ${ICONS.lockSmall}
          <span>${escapeHtml(modelsDisplay)}</span>
        </div>
        <div class="bg2-field-help" style="margin-bottom:0;font-size:14.5px;">${escapeHtml(t("settings.modelsDirHelp"))}</div>
      </div>

      <div class="bg2-field-group" style="margin-bottom:10px;">
        <div class="bg2-field-label" style="margin-bottom:10px;">${escapeHtml(t("settings.languageLabel"))}</div>
        <div class="bg2-lang-grid" role="radiogroup" aria-label="${escapeHtml(t("settings.languageLabel"))}">
          ${langCardsHtml}
        </div>
      </div>

      <div class="bg2-field-group bg2-logs-group">
        <div class="bg2-field-label">${escapeHtml(t("settings.diagnosticLogs.label"))}</div>
        <div class="bg2-field-help">${escapeHtml(t("settings.diagnosticLogs.help"))}</div>
        <div class="bg2-logs-row">
          <button
            type="button"
            class="bg2-btn bg2-btn-sm bg2-logs-toggle ${draftDiagnosticLogs ? "active" : ""}"
            role="switch"
            aria-checked="${draftDiagnosticLogs}"
            data-toggle-diagnostic-logs
          >
            <span data-diagnostic-logs-label>${escapeHtml(t(draftDiagnosticLogs ? "settings.diagnosticLogs.toggleOn" : "settings.diagnosticLogs.toggleOff"))}</span>
          </button>
          <button class="bg2-btn bg2-btn-sm" type="button" data-open-logs-folder>
            ${ICONS.folder}
            <span>${escapeHtml(t("settings.diagnosticLogs.openFolder"))}</span>
          </button>
        </div>
      </div>

      ${uninstallSectionHtml}

      <div class="bg2-modal-footer space-between" style="margin-top:16px;">
        <span style="font-size:15px;color:var(--bg2-text-carved-mid);text-shadow:1.5px 2px 2px #000;">
          ${escapeHtml(t("settings.footerMeta", { version: props.version }))}
        </span>
        <div style="display:flex;align-items:center;gap:10px;">
          <button class="bg2-btn" type="button" data-close>
            <span>${escapeHtml(t("common.cancel"))}</span>
          </button>
          <button class="bg2-btn-ornate compact" type="button" data-save>
            <span>${escapeHtml(t("common.saveChanges"))}</span>
          </button>
        </div>
      </div>
    </section>
  `;

  backdrop.querySelectorAll<HTMLButtonElement>("[data-close]").forEach((btn) => {
    btn.addEventListener("click", () => {
      props.coordinator.stopAll();
      props.onClose();
    });
  });

  const outputPathEl = backdrop.querySelector<HTMLElement>("[data-output-path]");
  const outputPathBox = outputPathEl?.closest<HTMLElement>(".bg2-path-box") ?? null;

  backdrop.querySelector<HTMLButtonElement>("[data-change-folder]")?.addEventListener("click", async () => {
    props.coordinator.stopAll();
    const chosen = await props.onSelectFolder();
    if (chosen) {
      draftOutputDir = chosen;
      if (outputPathEl) outputPathEl.textContent = chosen;
      if (outputPathBox) outputPathBox.setAttribute("title", chosen);
    }
  });

  const langCards = backdrop.querySelectorAll<HTMLButtonElement>("[data-lang-card]");
  langCards.forEach((btn) => {
    btn.addEventListener("click", () => {
      const code = btn.dataset.langCard as LanguageCode | undefined;
      if (!code || code === draftLanguage) return;
      draftLanguage = code;
      langCards.forEach((card) => {
        const isSelected = card.dataset.langCard === draftLanguage;
        card.classList.toggle("selected", isSelected);
        card.setAttribute("aria-pressed", String(isSelected));
      });
    });
  });

  const logsToggleBtn = backdrop.querySelector<HTMLButtonElement>("[data-toggle-diagnostic-logs]");
  const logsToggleLabel = backdrop.querySelector<HTMLElement>("[data-diagnostic-logs-label]");
  logsToggleBtn?.addEventListener("click", () => {
    draftDiagnosticLogs = !draftDiagnosticLogs;
    logsToggleBtn.classList.toggle("active", draftDiagnosticLogs);
    logsToggleBtn.setAttribute("aria-checked", String(draftDiagnosticLogs));
    if (logsToggleLabel) {
      logsToggleLabel.textContent = t(
        draftDiagnosticLogs ? "settings.diagnosticLogs.toggleOn" : "settings.diagnosticLogs.toggleOff",
      );
    }
  });

  backdrop.querySelector<HTMLButtonElement>("[data-open-logs-folder]")?.addEventListener("click", () => {
    props.onOpenLogsFolder?.();
  });

  backdrop.querySelector<HTMLButtonElement>("[data-save]")?.addEventListener("click", async () => {
    props.coordinator.stopAll();
    const saveBtn = backdrop.querySelector<HTMLButtonElement>("[data-save]");
    if (saveBtn) saveBtn.disabled = true;
    await props.onSave({
      output_dir: draftOutputDir,
      language: draftLanguage,
      enable_diagnostic_logs: draftDiagnosticLogs,
    });
  });

  backdrop.querySelector<HTMLButtonElement>("[data-request-uninstall]")?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onRequestUninstall?.();
  });

  const openAppsBtn = backdrop.querySelector<HTMLButtonElement>("[data-open-apps-settings]");
  const openAppsNotice = backdrop.querySelector<HTMLElement>("[data-open-apps-notice]");
  openAppsBtn?.addEventListener("click", async () => {
    props.coordinator.stopAll();
    if (openAppsNotice) {
      openAppsNotice.hidden = true;
      openAppsNotice.textContent = "";
    }
    if (!props.onOpenAppsSettings) return;
    try {
      const result = await props.onOpenAppsSettings();
      if (!result.ok && openAppsNotice) {
        openAppsNotice.textContent = t("settings.uninstall.openAppsSettingsError");
        openAppsNotice.hidden = false;
      }
    } catch {
      if (openAppsNotice) {
        openAppsNotice.textContent = t("settings.uninstall.openAppsSettingsError");
        openAppsNotice.hidden = false;
      }
    }
  });

  return backdrop;
}

export function renderUninstallConfirmModal(props: UninstallConfirmModalProps): HTMLElement {
  props.coordinator.stopAll();

  const backdrop = document.createElement("div");
  backdrop.className = "bg2-modal-backdrop";

  backdrop.innerHTML = `
    <section class="bg2-modal-slab" role="dialog" aria-modal="true" aria-labelledby="bg2-uninstall-title" style="width:600px;max-width:95vw;">
      <div class="bg2-modal-header">
        <div style="display:flex;align-items:center;gap:10px;">
          <h1 id="bg2-uninstall-title" class="bg2-modal-title">${escapeHtml(t("settings.uninstall.confirmTitle"))}</h1>
        </div>
        <button class="bg2-medallion-btn close-sm bg2-gold-btn" type="button" data-cancel aria-label="${escapeHtml(t("common.close"))}">
          ${ICONS.close}
        </button>
      </div>

      <p class="bg2-field-help" style="margin:0 0 14px 0;font-size:15.5px;">
        ${escapeHtml(t("settings.uninstall.confirmBody"))}
      </p>

      <div class="bg2-stone-recessed bg2-uninstall-summary">
        <div class="bg2-uninstall-section">
          <div class="bg2-uninstall-heading danger">${escapeHtml(t("settings.uninstall.willDeleteTitle"))}</div>
          <div class="bg2-uninstall-copy">${escapeHtml(t("settings.uninstall.willDelete"))}</div>
        </div>
        <div class="bg2-uninstall-divider"></div>
        <div class="bg2-uninstall-section">
          <div class="bg2-uninstall-heading safe">${escapeHtml(t("settings.uninstall.willPreserveTitle"))}</div>
          <div class="bg2-uninstall-copy">${escapeHtml(t("settings.uninstall.willPreserve", { outputDir: props.outputDir }))}</div>
        </div>
      </div>

      <div class="bg2-uninstall-notice" data-uninstall-notice role="status" hidden></div>

      <div class="bg2-modal-footer" style="margin-top:18px;">
        <button class="bg2-btn" type="button" data-cancel>
          <span>${escapeHtml(t("settings.uninstall.cancelAction"))}</span>
        </button>
        <button class="bg2-btn bg2-btn-danger" type="button" data-confirm-uninstall>
          <span>${escapeHtml(t("settings.uninstall.confirmAction"))}</span>
        </button>
      </div>
    </section>
  `;

  backdrop.querySelectorAll<HTMLButtonElement>("[data-cancel]").forEach((btn) => {
    btn.addEventListener("click", () => {
      props.coordinator.stopAll();
      props.onCancel();
    });
  });

  const noticeEl = backdrop.querySelector<HTMLElement>("[data-uninstall-notice]");
  const confirmBtn = backdrop.querySelector<HTMLButtonElement>("[data-confirm-uninstall]");

  confirmBtn?.addEventListener("click", async () => {
    props.coordinator.stopAll();
    if (confirmBtn) confirmBtn.disabled = true;
    if (noticeEl) {
      noticeEl.hidden = true;
      noticeEl.textContent = "";
    }
    try {
      const result = await props.onConfirm();
      if (!result.supported || !result.ok) {
        if (noticeEl) {
          noticeEl.textContent =
            result.reason === "dev_checkout"
              ? t("settings.uninstall.devCheckoutNotice")
              : t("settings.uninstall.unsupportedNotice");
          noticeEl.hidden = false;
        }
        if (confirmBtn) confirmBtn.disabled = false;
      }
    } catch {
      if (noticeEl) {
        noticeEl.textContent = t("settings.uninstall.unsupportedNotice");
        noticeEl.hidden = false;
      }
      if (confirmBtn) confirmBtn.disabled = false;
    }
  });

  return backdrop;
}

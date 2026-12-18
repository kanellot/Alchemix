/**
 * TopBar component (DOC-DEV-UI v0.1.1).
 * - Brand plaque: Alchemix + smoking cauldron icon
 * - Active mode badge (or "no mode installed" warning badge / version badge)
 * - Models, Settings, and mandatory CAT | ES | EN language switcher
 * - Calls coordinator.stopAll() on every navigation or language change.
 */

import type { ModeId } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { LANGUAGE_LABELS, LANGUAGE_ORDER, type LanguageCode, getLanguage, t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface TopBarProps {
  coordinator: AudioTransportCoordinator;
  activeMode: ModeId | null;
  activeModeIncomplete?: boolean;
  version: string;
  showNavButtons: boolean;
  activeRoute: "workspace" | "modes" | "onboarding";
  onOpenHome?: () => void;
  onOpenModes: () => void;
  onOpenSettings: () => void;
  onSelectLanguage: (lang: LanguageCode) => void;
}

export function renderTopBar(props: TopBarProps): HTMLElement {
  const header = document.createElement("header");
  header.className = "bg2-topbar";

  const currentLang = getLanguage();
  const modeBadgeHtml = buildBadgeHtml(props);

  const navHtml = props.showNavButtons
    ? `
      <button class="bg2-btn bg2-gold-btn ${props.activeRoute === "modes" ? "active" : ""}" type="button" data-nav="modes">
        ${ICONS.layers}
        <span>${escapeHtml(t("common.modelsAndStorage"))}</span>
      </button>
      <button class="bg2-btn bg2-gold-btn" type="button" data-nav="settings">
        ${ICONS.gear}
        <span>${escapeHtml(t("common.settings"))}</span>
      </button>
    `
    : "";

  const langButtonsHtml = LANGUAGE_ORDER.map((code) => {
    const active = code === currentLang ? "active" : "";
    return `<button class="bg2-btn bg2-btn-mini bg2-gold-btn ${active}" type="button" data-lang="${code}" aria-pressed="${code === currentLang}">${LANGUAGE_LABELS[code].short}</button>`;
  }).join("");

  header.innerHTML = `
    <div class="bg2-topbar-left">
      <div class="bg2-plaque-stone ${props.onOpenHome ? "is-clickable" : ""}" data-nav="home">
        ${ICONS.cauldron}
        <span class="bg2-chiseled-title" style="font-size:19px;">${escapeHtml(t("common.appName"))}</span>
      </div>
      ${modeBadgeHtml}
    </div>
    <div class="bg2-topbar-right">
      ${navHtml}
      <div class="bg2-segmented" role="group" aria-label="${escapeHtml(t("common.languageLabel"))}">
        ${langButtonsHtml}
      </div>
    </div>
  `;

  header.querySelector<HTMLElement>('[data-nav="home"]')?.addEventListener("click", () => {
    if (props.onOpenHome) {
      props.coordinator.stopAll();
      props.onOpenHome();
    }
  });

  header.querySelector<HTMLElement>('[data-nav="mode-badge"]')?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onOpenModes();
  });

  header.querySelector<HTMLButtonElement>('[data-nav="modes"]')?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onOpenModes();
  });

  header.querySelector<HTMLButtonElement>('[data-nav="settings"]')?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onOpenSettings();
  });

  header.querySelectorAll<HTMLButtonElement>("[data-lang]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const code = btn.dataset.lang as LanguageCode | undefined;
      if (!code || code === getLanguage()) return;
      props.coordinator.stopAll();
      props.onSelectLanguage(code);
    });
  });

  return header;
}

function buildBadgeHtml(props: TopBarProps): string {
  if (props.activeRoute === "onboarding" || props.activeRoute === "modes") {
    return `<span class="bg2-inset-box bg2-gold">${escapeHtml(t("common.versionBadge", { version: props.version }))}</span>`;
  }
  if (!props.activeMode) {
    return `
      <button type="button" class="bg2-inset-box is-warning is-clickable" data-nav="mode-badge">
        <span class="bg2-status-dot warn"></span>
        <span>${escapeHtml(t("common.noModeInstalledBadge"))}</span>
      </button>
    `;
  }
  const modeName = t(`common.modeNames.${props.activeMode}`);
  const dotClass = props.activeModeIncomplete ? "warn" : "";
  const suffix = props.activeModeIncomplete ? ` · ${t("common.modeIncompleteBadge")}` : "";
  return `
    <button type="button" class="bg2-inset-box bg2-gold is-clickable" data-nav="mode-badge">
      <span class="bg2-status-dot ${dotClass}"></span>
      <span>${escapeHtml(modeName + suffix)}</span>
    </button>
  `;
}

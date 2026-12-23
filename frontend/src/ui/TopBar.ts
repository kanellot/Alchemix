/**
 * TopBar component (DOC-DEV-UI v0.1.1).
 * - Brand plaque: Alchemix + smoking cauldron icon
 * - Active mode badge (or "no mode installed" warning badge / version badge)
 * - Models, Settings, mandatory CAT | ES | EN language switcher, and BG2 window controls
 * - Calls coordinator.stopAll() on every navigation, language change, or window close.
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
  isWindowMaximized?: boolean;
  isWindowMaximizedGetter?: () => boolean;
  nativeDrag?: boolean;
  onOpenHome?: () => void;
  onOpenModes: () => void;
  onOpenSettings: () => void;
  onSelectLanguage: (lang: LanguageCode) => void;
  onMinimizeWindow?: () => void;
  onToggleMaximizeWindow?: () => void;
  onStartWindowDrag?: () => void;
  onCloseWindow?: () => void;
}

const TOPBAR_DRAG_SPACER_MIN_PX = 16;
const TOPBAR_WIDTH_BUFFER_PX = 12;
const TOPBAR_FALLBACK_MIN_WIDTH_PX = 640;

export function measureTopBarMinWidth(header: HTMLElement | null): number {
  if (!header) return TOPBAR_FALLBACK_MIN_WIDTH_PX;
  const left = header.querySelector<HTMLElement>(".bg2-topbar-left");
  const right = header.querySelector<HTMLElement>(".bg2-topbar-right");
  if (!left || !right) return TOPBAR_FALLBACK_MIN_WIDTH_PX;
  const leftW = left.getBoundingClientRect().width;
  const rightW = right.getBoundingClientRect().width;
  if (leftW <= 0 && rightW <= 0) return TOPBAR_FALLBACK_MIN_WIDTH_PX;
  const style = window.getComputedStyle(header);
  const padLeft = Number.parseFloat(style.paddingLeft) || 0;
  const padRight = Number.parseFloat(style.paddingRight) || 0;
  const gap = Number.parseFloat(style.columnGap || style.gap) || 0;
  const total =
    leftW +
    rightW +
    padLeft +
    padRight +
    gap * 2 +
    TOPBAR_DRAG_SPACER_MIN_PX +
    TOPBAR_WIDTH_BUFFER_PX;
  return Math.max(TOPBAR_FALLBACK_MIN_WIDTH_PX, Math.ceil(total));
}

export function updateTopBarMaximizeButton(
  header: HTMLElement | null,
  isMaximized: boolean,
): void {
  if (!header) return;
  const btn = header.querySelector<HTMLButtonElement>('[data-window-action="toggle-maximize"]');
  if (!btn) return;
  const label = t(
    isMaximized ? "common.windowControls.restore" : "common.windowControls.maximize",
  );
  btn.setAttribute("aria-label", label);
  btn.setAttribute("title", label);
  const maxSlot = btn.querySelector<HTMLElement>('[data-win-icon="maximize"]');
  const restoreSlot = btn.querySelector<HTMLElement>('[data-win-icon="restore"]');
  if (maxSlot) maxSlot.hidden = isMaximized;
  if (restoreSlot) restoreSlot.hidden = !isMaximized;
}

export function renderTopBar(props: TopBarProps): HTMLElement {
  const header = document.createElement("header");
  header.className = "bg2-topbar";

  const currentLang = getLanguage();
  const modeBadgeHtml = buildBadgeHtml(props);
  const isMaximized = Boolean(props.isWindowMaximized);
  const maxLabel = t(
    isMaximized ? "common.windowControls.restore" : "common.windowControls.maximize",
  );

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
    return `<button class="bg2-btn bg2-btn-mini bg2-gold-btn ${active}" type="button" data-lang="${code}" aria-pressed="${code === currentLang}"><span>${LANGUAGE_LABELS[code].short}</span></button>`;
  }).join("");

  header.innerHTML = `
    <div class="bg2-topbar-left">
      <div class="bg2-plaque-stone ${props.onOpenHome ? "is-clickable" : ""}" data-nav="home">
        ${ICONS.cauldron}
        <span class="bg2-chiseled-title" style="font-size:19px;">${escapeHtml(t("common.appName"))}</span>
      </div>
      ${modeBadgeHtml}
    </div>
    <div class="bg2-topbar-drag${props.nativeDrag ? "" : " pywebview-drag-region"}" aria-hidden="true"></div>
    <div class="bg2-topbar-right">
      ${navHtml}
      <div class="bg2-segmented" role="group" aria-label="${escapeHtml(t("common.languageLabel"))}">
        ${langButtonsHtml}
      </div>
      <div class="bg2-window-controls" role="group" aria-label="${escapeHtml(t("common.windowControls.label"))}">
        <button class="bg2-btn bg2-btn-mini bg2-gold-btn bg2-win-btn" type="button" data-window-action="minimize" aria-label="${escapeHtml(t("common.windowControls.minimize"))}" title="${escapeHtml(t("common.windowControls.minimize"))}">
          <span class="bg2-icon-slot">${ICONS.winMinimize}</span>
        </button>
        <button class="bg2-btn bg2-btn-mini bg2-gold-btn bg2-win-btn" type="button" data-window-action="toggle-maximize" aria-label="${escapeHtml(maxLabel)}" title="${escapeHtml(maxLabel)}">
          <span class="bg2-icon-slot" data-win-icon="maximize"${isMaximized ? " hidden" : ""}>${ICONS.winMaximize}</span>
          <span class="bg2-icon-slot" data-win-icon="restore"${isMaximized ? "" : " hidden"}>${ICONS.winRestore}</span>
        </button>
        <button class="bg2-btn bg2-btn-mini bg2-gold-btn bg2-win-btn bg2-win-close" type="button" data-window-action="close" aria-label="${escapeHtml(t("common.windowControls.close"))}" title="${escapeHtml(t("common.windowControls.close"))}">
          <span class="bg2-icon-slot">${ICONS.winClose}</span>
        </button>
      </div>
    </div>
  `;

  if (props.nativeDrag) {
    const DRAG_THRESHOLD_PX = 4;
    let cleanupDragListeners: (() => void) | null = null;

    header.addEventListener("mousedown", (ev) => {
      if (ev.button !== 0) return;
      const target = ev.target as HTMLElement | null;
      if (
        target?.closest(
          "button, a, [data-nav], [data-lang], [data-window-action], .bg2-segmented, .bg2-window-controls, .bg2-plaque-stone.is-clickable, .bg2-inset-box.is-clickable",
        )
      ) {
        return;
      }
      if (cleanupDragListeners) {
        cleanupDragListeners();
      }
      if (ev.detail >= 2) {
        ev.preventDefault();
        props.onToggleMaximizeWindow?.();
        return;
      }
      if (ev.detail !== 1) return;
      const startX = ev.clientX;
      const startY = ev.clientY;
      const isMax = () =>
        props.isWindowMaximizedGetter
          ? props.isWindowMaximizedGetter()
          : Boolean(props.isWindowMaximized);
      if (isMax()) return;

      const onMouseMove = (moveEv: MouseEvent) => {
        if ((moveEv.buttons & 1) === 0 || isMax()) {
          cleanup();
          return;
        }
        if (Math.hypot(moveEv.clientX - startX, moveEv.clientY - startY) >= DRAG_THRESHOLD_PX) {
          cleanup();
          props.onStartWindowDrag?.();
        }
      };

      const onMouseUp = () => {
        cleanup();
      };

      const cleanup = () => {
        window.removeEventListener("mousemove", onMouseMove);
        window.removeEventListener("mouseup", onMouseUp);
        window.removeEventListener("blur", onMouseUp);
        cleanupDragListeners = null;
      };

      cleanupDragListeners = cleanup;
      window.addEventListener("mousemove", onMouseMove);
      window.addEventListener("mouseup", onMouseUp);
      window.addEventListener("blur", onMouseUp);
    });
  } else {
    header.addEventListener("dblclick", (ev) => {
      const target = ev.target as HTMLElement | null;
      if (
        target?.closest(
          "button, a, [data-nav], [data-lang], [data-window-action], .bg2-segmented, .bg2-window-controls",
        )
      ) {
        return;
      }
      props.onToggleMaximizeWindow?.();
    });
  }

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

  header
    .querySelector<HTMLButtonElement>('[data-window-action="minimize"]')
    ?.addEventListener("click", () => {
      props.onMinimizeWindow?.();
    });

  header
    .querySelector<HTMLButtonElement>('[data-window-action="toggle-maximize"]')
    ?.addEventListener("click", () => {
      props.onToggleMaximizeWindow?.();
    });

  header
    .querySelector<HTMLButtonElement>('[data-window-action="close"]')
    ?.addEventListener("click", () => {
      props.coordinator.stopAll();
      props.onCloseWindow?.();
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

/**
 * Alchemix Frontend Entrypoint (F1.5 / F3.1).
 * Consumes ONLY real backend APIs, live vector SVG parchments/marbles, and the
 * event-driven 3-Pass WebGL carved stone engine (0% idle GPU).
 * Enforces AudioTransportCoordinator.stopAll() on every navigation, modal open,
 * file load, language switch, and primary action (DOC-DEV-UI v0.1.1).
 */

import "./styles/fonts.css";
import "./styles/theme-bg2.css";

import {
  type ApiErrorPayload,
  ApiRequestError,
  type AppConfig,
  type AudioRecord,
  type DownloadPlan,
  type HardwareProfile,
  type ModeId,
  type ModeSummary,
  type PlatformInfo,
  type TaskType,
  api,
  buildAuthHeaders,
} from "./api/client";
import { EventsClient, type WsEvent } from "./api/events";
import { AudioTransportCoordinator } from "./audio/coordinator";
import { stoneWebGL } from "./graphics/stoneWebGL";
import {
  hydrateMarbleBars,
  hydrateParchmentCards,
  injectGlobalSVGDefs,
} from "./graphics/svgRenderer";
import {
  DEFAULT_LANGUAGE,
  type LanguageCode,
  formatBytes,
  normalizeLanguage,
  setLanguage,
  t,
} from "./i18n";
import {
  type DownloadProgressModalHandle,
  createDownloadProgressModal,
} from "./ui/DownloadProgressModal";
import { renderErrorModal } from "./ui/ErrorModal";
import { renderExtractTaskModal } from "./ui/ExtractTaskModal";
import { type MainWorkspaceHandle, type ResultViewData, createMainWorkspace } from "./ui/MainWorkspace";
import { renderModeManagerView, updateModeSwitchingState } from "./ui/ModeManagerView";
import {
  renderOnboardingWizard,
  updateOnboardingPlanSummary,
  updateOnboardingSelection,
} from "./ui/OnboardingWizard";
import { renderSettingsModal, renderUninstallConfirmModal } from "./ui/SettingsModal";
import { type TaskProgressModalHandle, createTaskProgressModal } from "./ui/TaskProgressModal";
import { measureTopBarMinWidth, renderTopBar, updateTopBarMaximizeButton } from "./ui/TopBar";
import { createWindowResizeHandles } from "./ui/WindowResizeHandles";

type Route = "workspace" | "modes" | "onboarding";

type ActiveModal =
  | { kind: "none" }
  | { kind: "extract" }
  | { kind: "settings" }
  | { kind: "uninstall-confirm" }
  | { kind: "error"; error: ApiErrorPayload; retryAction?: () => void; repairMode?: ModeId }
  | { kind: "job-progress"; jobId: string; task: TaskType; mode: ModeId }
  | { kind: "download-progress"; downloadId: string; mode: ModeId; isRepair: boolean; fromOnboarding: boolean };

interface AppState {
  route: Route;
  config: AppConfig | null;
  hardware: HardwareProfile | null;
  platform: PlatformInfo | null;
  modes: ModeSummary[];
  onboardingMode: ModeId;
  onboardingPlan: DownloadPlan | null;
  originalAudio: AudioRecord | null;
  result: ResultViewData | null;
  zeroModesBanner: boolean;
  switchingMode: ModeId | null;
  isWindowMaximized: boolean;
  nativeDrag: boolean;
  modal: ActiveModal;
}

const APP_VERSION = "0.1.0";
const DEFAULT_WINDOW_MIN_HEIGHT = 560;

const state: AppState = {
  route: "workspace",
  config: null,
  hardware: null,
  platform: null,
  modes: [],
  onboardingMode: "normal",
  onboardingPlan: null,
  originalAudio: null,
  result: null,
  zeroModesBanner: false,
  switchingMode: null,
  isWindowMaximized: false,
  nativeDrag: false,
  modal: { kind: "none" },
};

const appRoot = document.getElementById("app");
if (!appRoot) {
  throw new Error("Missing #app mount container");
}

const viewContainer = document.createElement("div");
viewContainer.className = "bg2-view-root";
const modalContainer = document.createElement("div");
modalContainer.className = "bg2-modal-layer";
const resizeHandles = createWindowResizeHandles({
  onResizeStart: (edge) => {
    if (!state.nativeDrag || state.isWindowMaximized) return;
    void api.startWindowResize(edge).catch(() => {
      // Ignore when running outside pywebview.
    });
  },
});
appRoot.append(viewContainer, modalContainer, resizeHandles.element);

injectGlobalSVGDefs();
stoneWebGL.mountShell(appRoot);

function syncViewGraphics(): void {
  hydrateParchmentCards(viewContainer);
  hydrateMarbleBars(viewContainer);
  stoneWebGL.syncMainView();
}

function syncModalGraphics(): void {
  hydrateParchmentCards(modalContainer);
  hydrateMarbleBars(modalContainer);
  stoneWebGL.syncModals(modalContainer);
}

const coordinator = new AudioTransportCoordinator();
const eventsClient = new EventsClient();

let activeWorkspaceHandle: MainWorkspaceHandle | null = null;
let activeJobModal: TaskProgressModalHandle | null = null;
let activeDownloadModal: DownloadProgressModalHandle | null = null;
let volumePersistTimer: number | null = null;
let windowStateResizeTimer: number | null = null;
let lastSyncedMinWidth = 0;
const pendingWsEvents: WsEvent[] = [];
const MAX_PENDING_WS_EVENTS = 64;

function toApiErrorPayload(err: unknown): ApiErrorPayload {
  if (err instanceof ApiRequestError) {
    return err.payload;
  }
  const msg = err instanceof Error ? err.message : String(err);
  return {
    error_code: "ERR_INTERNAL",
    i18n_key: "errors.internal",
    details: { message: msg },
  };
}

function getActiveModeSummary(): ModeSummary | null {
  const modeId = state.config?.active_mode;
  if (!modeId) return null;
  return state.modes.find((m) => m.mode === modeId) ?? null;
}

function hasAnyInstalledMode(): boolean {
  return state.modes.some((m) => m.status === "installed");
}

function clearWorkspaceHandle(): void {
  if (activeWorkspaceHandle) {
    activeWorkspaceHandle.destroy();
    activeWorkspaceHandle = null;
  }
}

function setModal(next: ActiveModal): void {
  coordinator.stopAll();
  state.modal = next;
  activeJobModal = null;
  activeDownloadModal = null;
  renderModalLayer();
  viewContainer.classList.toggle("bg2-bg-dimmed", next.kind !== "none");
  modalContainer.classList.toggle("is-open", next.kind !== "none");
}

function closeModal(): void {
  setModal({ kind: "none" });
}

function showError(
  error: ApiErrorPayload,
  opts?: { retryAction?: () => void; repairMode?: ModeId },
): void {
  setModal({
    kind: "error",
    error,
    retryAction: opts?.retryAction,
    repairMode: opts?.repairMode,
  });
}

function navigate(route: Route, opts?: { zeroModesBanner?: boolean }): void {
  coordinator.stopAll();
  state.route = route;
  if (opts?.zeroModesBanner !== undefined) {
    state.zeroModesBanner = opts.zeroModesBanner;
  } else if (route !== "modes") {
    state.zeroModesBanner = false;
  }
  renderView();
}

async function refreshBackendState(): Promise<void> {
  const [config, catalog] = await Promise.all([api.getConfig(), api.getCatalog()]);
  state.config = config;
  state.modes = catalog.modes;
  setLanguage(normalizeLanguage(config.language ?? DEFAULT_LANGUAGE));
  coordinator.setVolume(config.ui_preferences.volume);
}

async function refreshOnboardingPlan(mode: ModeId, shouldRender = false): Promise<void> {
  try {
    const plan = await api.planDownload(mode);
    if (state.onboardingMode !== mode) return;
    state.onboardingPlan = plan;
  } catch {
    if (state.onboardingMode !== mode) return;
    if (!state.onboardingPlan) {
      state.onboardingPlan = null;
    }
  }
  if (state.route === "onboarding" && state.onboardingMode === mode) {
    if (shouldRender) {
      renderView();
    } else if (state.onboardingPlan) {
      updateOnboardingPlanSummary(
        viewContainer,
        formatBytes(state.onboardingPlan.total_bytes),
        formatBytes(state.onboardingPlan.disk_free_bytes),
      );
    }
  }
}

async function handleSelectLanguage(lang: LanguageCode): Promise<void> {
  coordinator.stopAll();
  setLanguage(lang);
  try {
    state.config = await api.patchConfig({ language: lang });
  } catch (err) {
    showError(toApiErrorPayload(err));
    return;
  }
  renderView();
  renderModalLayer();
}

async function loadAudioByPath(filePath: string): Promise<void> {
  coordinator.stopAll();
  try {
    const record = await api.loadAudio(filePath);
    state.originalAudio = record;
    state.result = null;
    coordinator.clearResult();
    await coordinator.originalPlayer.loadTracks(
      [{ stem: "original", url: api.audioStreamUrl(record.audio_id) }],
      buildAuthHeaders(),
    );
    renderView();
  } catch (err) {
    const payload = toApiErrorPayload(err);
    if (!payload.details.filename) {
      payload.details.filename = filePath.split(/[\\/]/).pop() ?? filePath;
    }
    showError(payload);
  }
}

function openBrowserAudioPicker(): void {
  const input = document.createElement("input");
  input.type = "file";
  input.accept = ".wav,.flac,.mp3,.ogg,.aiff,.aif,audio/*";
  input.style.display = "none";
  input.addEventListener("change", () => {
    const file = input.files?.[0];
    input.remove();
    if (!file) return;
    void handleFileSelected(file);
  });
  document.body.appendChild(input);
  input.click();
}

function promptAudioFilePath(): void {
  coordinator.stopAll();
  void api
    .selectAudioFile()
    .then((res) => {
      if (res.path) {
        void loadAudioByPath(res.path);
        return;
      }
      // If running outside pywebview (plain browser), fall back to HTML file input + upload.
      if (res.supported === false) {
        openBrowserAudioPicker();
      }
    })
    .catch(() => {
      openBrowserAudioPicker();
    });
}

async function handleFileSelected(file: File): Promise<void> {
  coordinator.stopAll();
  const nativePath = (file as File & { path?: string }).path;
  if (nativePath && nativePath.trim().length > 0) {
    await loadAudioByPath(nativePath);
    return;
  }
  try {
    const record = await api.uploadAudio(file);
    state.originalAudio = record;
    state.result = null;
    coordinator.clearResult();
    await coordinator.originalPlayer.loadTracks(
      [{ stem: "original", url: api.audioStreamUrl(record.audio_id) }],
      buildAuthHeaders(),
    );
    renderView();
  } catch (err) {
    const payload = toApiErrorPayload(err);
    if (!payload.details.filename) {
      payload.details.filename = file.name;
    }
    showError(payload);
  }
}

function handlePrimaryAction(): void {
  coordinator.stopAll();

  // DOC-DEV-UI rule 5: redirect to ModeManagerView with banner when 0 modes installed.
  if (!hasAnyInstalledMode() || !state.config?.active_mode) {
    navigate("modes", { zeroModesBanner: true });
    return;
  }

  const activeSummary = getActiveModeSummary();
  if (activeSummary && activeSummary.status === "incomplete") {
    showError(
      {
        error_code: "ERR_MODE_INCOMPLETE",
        i18n_key: "errors.mode_incomplete",
        details: { mode: activeSummary.mode, missing_assets: activeSummary.missing_assets },
      },
      { repairMode: activeSummary.mode },
    );
    return;
  }

  if (!state.originalAudio) {
    promptAudioFilePath();
    return;
  }

  setModal({ kind: "extract" });
}

async function startExtractionJob(task: TaskType): Promise<void> {
  if (!state.originalAudio || !state.config?.active_mode) return;
  const activeMode = state.config.active_mode;
  try {
    const { job_id } = await api.createJob(state.originalAudio.audio_id, task);
    setModal({ kind: "job-progress", jobId: job_id, task, mode: activeMode });
    replayPendingWsEvents();
  } catch (err) {
    const payload = toApiErrorPayload(err);
    if (payload.error_code === "ERR_NO_MODE_INSTALLED") {
      navigate("modes", { zeroModesBanner: true });
      return;
    }
    if (payload.error_code === "ERR_MODE_INCOMPLETE") {
      showError(payload, { repairMode: activeMode });
      return;
    }
    showError(payload);
  }
}

async function startModeDownload(
  mode: ModeId,
  opts: { isRepair: boolean; fromOnboarding: boolean },
): Promise<void> {
  coordinator.stopAll();
  try {
    const plan = await api.planDownload(mode);
    if (!plan.sufficient_space) {
      showError({
        error_code: "ERR_INSUFFICIENT_DISK_SPACE",
        i18n_key: "errors.insufficient_disk_space",
        details: {
          mode,
          required_bytes: plan.required_bytes,
          available_bytes: plan.disk_free_bytes,
        },
      });
      return;
    }
    if (plan.assets_to_download.length === 0) {
      if (opts.fromOnboarding) {
        try {
          const canPersistBackend =
            !state.hardware?.backend_override && state.hardware?.backend_source !== "fallback";
          await api.patchConfig(
            canPersistBackend
              ? {
                  onboarding_completed: true,
                  active_backend: state.hardware?.detected_backend ?? state.hardware?.recommended_backend,
                }
              : { onboarding_completed: true },
          );
        } catch {
          // Proceed after activating/refreshing the already-installed mode.
        }
      }
      try {
        await api.activateMode(mode);
      } catch {
        // Ignore if already active.
      }
      await refreshBackendState();
      state.zeroModesBanner = false;
      navigate(opts.fromOnboarding ? "workspace" : state.route);
      return;
    }
    const resp = opts.isRepair ? await api.repairMode(mode) : await api.startDownload(mode);
    setModal({
      kind: "download-progress",
      downloadId: resp.download_id,
      mode,
      isRepair: opts.isRepair,
      fromOnboarding: opts.fromOnboarding,
    });
    replayPendingWsEvents();
  } catch (err) {
    showError(toApiErrorPayload(err), {
      retryAction: () => {
        void startModeDownload(mode, opts);
      },
    });
  }
}

async function handleActivateMode(mode: ModeId): Promise<void> {
  if (state.switchingMode !== null) return;
  const targetSummary = state.modes.find((m) => m.mode === mode);
  if (!targetSummary || targetSummary.status !== "installed" || targetSummary.is_active) return;

  coordinator.stopAll();
  state.switchingMode = mode;
  updateModeSwitchingState(viewContainer, state.switchingMode, state.modes);

  try {
    const resp = await api.activateMode(mode);
    const nextActive = (resp.active_mode as ModeId | null | undefined) ?? mode;
    const nextInstalled = Array.isArray(resp.installed_modes)
      ? (resp.installed_modes as ModeId[])
      : (state.config?.installed_modes ?? []);
    if (state.config) {
      state.config = {
        ...state.config,
        active_mode: nextActive,
        installed_modes: nextInstalled,
      };
    }
    state.modes = state.modes.map((m) => ({
      ...m,
      is_active: m.mode === nextActive && m.status === "installed",
    }));
    state.switchingMode = null;
    updateModeSwitchingState(viewContainer, null, state.modes);
    scheduleWindowMinSizeSync();
    stoneWebGL.requestRender();
  } catch (err) {
    state.switchingMode = null;
    updateModeSwitchingState(viewContainer, null, state.modes);
    const payload = toApiErrorPayload(err);
    showError(payload, payload.error_code === "ERR_MODE_INCOMPLETE" ? { repairMode: mode } : undefined);
  }
}

async function handleDeleteMode(mode: ModeId): Promise<void> {
  coordinator.stopAll();
  try {
    await api.deleteMode(mode);
    await refreshBackendState();
    state.zeroModesBanner = !hasAnyInstalledMode();
    renderView();
  } catch (err) {
    showError(toApiErrorPayload(err));
  }
}

async function handleWsEvent(event: WsEvent): Promise<void> {
  if (state.modal.kind === "job-progress" && event.type.startsWith("job.")) {
    if ("job_id" in event.data && event.data.job_id !== state.modal.jobId) return;

    if (event.type === "job.progress") {
      activeJobModal?.update({
        progress: event.data.progress,
        stage: event.data.stage,
      });
      return;
    }
    if (event.type === "job.cancelled") {
      closeModal();
      return;
    }
    if (event.type === "job.error") {
      const errPayload = event.data.error ?? {
        error_code: "ERR_INTERNAL",
        i18n_key: "errors.internal",
        details: {},
      };
      showError(errPayload);
      return;
    }
    if (event.type === "job.completed") {
      activeJobModal?.update({ progress: 100, stage: "completed" });
      try {
        const enriched = await api.getJob(state.modal.jobId);
        const tracks = enriched.tracks ?? [];
        const durationSec = state.originalAudio?.duration_sec ?? 0;
        const outputDir = enriched.output_dir ?? state.config?.output_dir ?? "";
        state.result = { task: enriched.task, outputDir, tracks, durationSec };

        const playable = tracks
          .filter((tr) => Boolean(tr.audio_id))
          .map((tr) => ({
            stem: tr.stem,
            url: api.audioStreamUrl(tr.audio_id ?? ""),
          }));
        if (playable.length > 0) {
          await coordinator.resultPlayer.loadTracks(playable, buildAuthHeaders());
        }
      } catch (err) {
        showError(toApiErrorPayload(err));
        return;
      }
      closeModal();
      renderView();
      return;
    }
  }

  if (state.modal.kind === "download-progress" && event.type.startsWith("download.")) {
    const { downloadId, mode, isRepair, fromOnboarding } = state.modal;
    if ("download_id" in event.data && event.data.download_id !== downloadId) return;

    if (event.type === "download.progress") {
      activeDownloadModal?.update({
        stage: event.data.stage,
        bytesDownloaded: event.data.bytes_downloaded,
        totalBytes: event.data.total_bytes,
        speedBps: event.data.speed_bps,
      });
      return;
    }
    if (event.type === "download.cancelled") {
      await refreshBackendState();
      closeModal();
      renderView();
      return;
    }
    if (event.type === "download.error") {
      await refreshBackendState();
      showError(
        {
          error_code: event.data.error_code,
          i18n_key: event.data.i18n_key,
          details: event.data.details,
        },
        {
          retryAction: () => {
            void startModeDownload(mode, { isRepair, fromOnboarding });
          },
        },
      );
      renderView();
      return;
    }
    if (event.type === "download.completed") {
      if (fromOnboarding) {
        try {
          const canPersistBackend =
            !state.hardware?.backend_override && state.hardware?.backend_source !== "fallback";
          await api.patchConfig(
            canPersistBackend
              ? {
                  onboarding_completed: true,
                  active_backend: state.hardware?.detected_backend ?? state.hardware?.recommended_backend,
                }
              : { onboarding_completed: true },
          );
        } catch {
          // Keep progressing to workspace after refreshing real config.
        }
      }
      await refreshBackendState();
      closeModal();
      if (fromOnboarding || hasAnyInstalledMode()) {
        state.zeroModesBanner = false;
        navigate(fromOnboarding ? "workspace" : state.route);
      } else {
        renderView();
      }
      return;
    }
  }

  // Buffer early events so fast downloads/jobs finishing before setModal() are not lost.
  pendingWsEvents.push(event);
  if (pendingWsEvents.length > MAX_PENDING_WS_EVENTS) {
    pendingWsEvents.shift();
  }
}

function replayPendingWsEvents(): void {
  if (pendingWsEvents.length === 0) return;
  const snapshot = pendingWsEvents.splice(0, pendingWsEvents.length);
  for (const ev of snapshot) {
    const matchesJob =
      state.modal.kind === "job-progress" &&
      ev.type.startsWith("job.") &&
      "job_id" in ev.data &&
      ev.data.job_id === state.modal.jobId;
    const matchesDownload =
      state.modal.kind === "download-progress" &&
      ev.type.startsWith("download.") &&
      "download_id" in ev.data &&
      ev.data.download_id === state.modal.downloadId;
    if (matchesJob || matchesDownload) {
      void handleWsEvent(ev);
    }
  }
}

function syncResizeHandlesState(): void {
  resizeHandles.setActive(!state.isWindowMaximized && state.nativeDrag);
}

function syncWindowMinSize(): void {
  if (!state.nativeDrag) return;
  const header = viewContainer.querySelector<HTMLElement>(".bg2-topbar");
  if (!header) return;
  const minW = measureTopBarMinWidth(header);
  if (minW <= 0 || minW === lastSyncedMinWidth) return;
  lastSyncedMinWidth = minW;
  void api.setWindowMinSize(minW, DEFAULT_WINDOW_MIN_HEIGHT).catch(() => {
    lastSyncedMinWidth = 0;
  });
}

function scheduleWindowMinSizeSync(): void {
  if (!state.nativeDrag) return;
  queueMicrotask(() => {
    syncWindowMinSize();
  });
}

function syncMaximizeButtonInPlace(): void {
  const header = viewContainer.querySelector<HTMLElement>(".bg2-topbar");
  updateTopBarMaximizeButton(header, state.isWindowMaximized);
}

function handleMinimizeWindow(): void {
  void api.minimizeWindow().catch(() => {
    // Ignore when running outside pywebview.
  });
}

function handleToggleMaximizeWindow(): void {
  void api
    .toggleMaximizeWindow()
    .then((res) => {
      if (res.ok) {
        state.isWindowMaximized = res.is_maximized;
        syncMaximizeButtonInPlace();
        syncResizeHandlesState();
      }
    })
    .catch(() => {
      // Ignore when running outside pywebview.
    });
}

function handleStartWindowDrag(): void {
  if (!state.nativeDrag || state.isWindowMaximized) return;
  void api.startWindowDrag().catch(() => {
    // Ignore when running outside pywebview.
  });
}

function handleCloseWindow(): void {
  coordinator.stopAll();
  void api.closeWindow().catch(() => {
    // Ignore when running outside pywebview.
  });
}

function renderView(): void {
  clearWorkspaceHandle();
  viewContainer.innerHTML = "";

  const config = state.config;
  const hardware = state.hardware;
  if (!config || !hardware) {
    const loading = document.createElement("div");
    loading.style.cssText = "flex:1;display:flex;align-items:center;justify-content:center;";
    loading.innerHTML = `<span class="bg2-chiseled-title" style="font-size:20px;">${escapeHtmlText(t("common.loading"))}</span>`;
    viewContainer.appendChild(loading);
    syncViewGraphics();
    return;
  }

  const activeSummary = getActiveModeSummary();
  const topBar = renderTopBar({
    coordinator,
    activeMode: config.active_mode,
    activeModeIncomplete: activeSummary?.status === "incomplete",
    version: APP_VERSION,
    showNavButtons: state.route !== "onboarding",
    activeRoute: state.route,
    isWindowMaximized: state.isWindowMaximized,
    isWindowMaximizedGetter: () => state.isWindowMaximized,
    nativeDrag: state.nativeDrag,
    onOpenHome:
      state.route === "modes"
        ? () => {
            navigate("workspace");
          }
        : undefined,
    onOpenModes: () => {
      navigate("modes", { zeroModesBanner: !hasAnyInstalledMode() });
    },
    onOpenSettings: () => {
      setModal({ kind: "settings" });
    },
    onSelectLanguage: (lang) => {
      void handleSelectLanguage(lang);
    },
    onMinimizeWindow: handleMinimizeWindow,
    onToggleMaximizeWindow: handleToggleMaximizeWindow,
    onStartWindowDrag: handleStartWindowDrag,
    onCloseWindow: handleCloseWindow,
  });
  viewContainer.appendChild(topBar);

  if (state.route === "onboarding") {
    viewContainer.appendChild(
      renderOnboardingWizard({
        coordinator,
        hardware,
        modes: state.modes,
        selectedMode: state.onboardingMode,
        activePlan: state.onboardingPlan,
        onSelectMode: (mode) => {
          if (state.onboardingMode === mode) return;
          state.onboardingMode = mode;
          state.onboardingPlan = null;
          updateOnboardingSelection(viewContainer, mode, hardware.allowed_modes, state.modes);
          void refreshOnboardingPlan(mode, false);
        },
        onConfirmInstall: () => {
          void startModeDownload(state.onboardingMode, { isRepair: false, fromOnboarding: true });
        },
      }),
    );
    syncViewGraphics();
    scheduleWindowMinSizeSync();
    return;
  }

  if (state.route === "modes") {
    viewContainer.appendChild(
      renderModeManagerView({
        coordinator,
        hardware,
        modes: state.modes,
        activeBackend: config.active_backend,
        showZeroModesBanner: state.zeroModesBanner || !hasAnyInstalledMode(),
        switchingMode: state.switchingMode,
        onBack: () => {
          navigate("workspace");
        },
        onActivateMode: (mode) => {
          void handleActivateMode(mode);
        },
        onDownloadMode: (mode) => {
          void startModeDownload(mode, { isRepair: false, fromOnboarding: false });
        },
        onRepairMode: (mode) => {
          void startModeDownload(mode, { isRepair: true, fromOnboarding: false });
        },
        onDeleteMode: (mode) => {
          void handleDeleteMode(mode);
        },
      }),
    );
    syncViewGraphics();
    scheduleWindowMinSizeSync();
    return;
  }

  const workspace = createMainWorkspace({
    coordinator,
    originalAudio: state.originalAudio,
    result: state.result,
    defaultOutputDir: config.output_dir,
    volume: config.ui_preferences.volume,
    hasActiveMode: hasAnyInstalledMode(),
    onVolumeChange: (vol) => {
      if (volumePersistTimer !== null) window.clearTimeout(volumePersistTimer);
      volumePersistTimer = window.setTimeout(() => {
        if (!state.config) return;
        void api
          .patchConfig({
            ui_preferences: {
              ...state.config.ui_preferences,
              volume: vol,
            },
          })
          .then((updated) => {
            state.config = updated;
          })
          .catch(() => {
            // Non-fatal preference save failure.
          });
      }, 350);
    },
    onLoadFileClick: () => {
      promptAudioFilePath();
    },
    onFileDropped: (file) => {
      void handleFileSelected(file);
    },
    onPrimaryAction: () => {
      handlePrimaryAction();
    },
    onOpenFolder: (folderPath) => {
      void api.openFolder(folderPath).catch((err) => {
        showError(toApiErrorPayload(err));
      });
    },
  });
  activeWorkspaceHandle = workspace;
  viewContainer.appendChild(workspace.element);
  syncViewGraphics();
  scheduleWindowMinSizeSync();
}

function renderModalLayer(): void {
  modalContainer.innerHTML = "";
  const m = state.modal;
  if (m.kind === "none") {
    syncModalGraphics();
    return;
  }

  if (m.kind === "extract" && state.originalAudio && state.config?.active_mode) {
    modalContainer.appendChild(
      renderExtractTaskModal({
        coordinator,
        filename: state.originalAudio.filename,
        activeMode: state.config.active_mode,
        onStart: (task) => {
          void startExtractionJob(task);
        },
        onClose: closeModal,
      }),
    );
    syncModalGraphics();
    return;
  }

  if (m.kind === "settings" && state.config) {
    const uninstallViaOs =
      state.platform?.uninstall_via_os ?? state.hardware?.os_name === "windows";
    modalContainer.appendChild(
      renderSettingsModal({
        coordinator,
        config: state.config,
        version: APP_VERSION,
        uninstallViaOs,
        onOpenAppsSettings: async () => api.openAppsSettings(),
        onSelectFolder: async () => {
          const resp = await api.selectFolder();
          return resp.path;
        },
        onOpenLogsFolder: () => {
          void api.openLogsFolder().catch(() => {});
        },
        onSave: async (patch) => {
          try {
            state.config = await api.patchConfig(patch);
            setLanguage(normalizeLanguage(state.config.language));
            closeModal();
            renderView();
          } catch (err) {
            showError(toApiErrorPayload(err));
          }
        },
        onClose: closeModal,
        onRequestUninstall: uninstallViaOs
          ? undefined
          : () => setModal({ kind: "uninstall-confirm" }),
      }),
    );
    syncModalGraphics();
    return;
  }

  if (m.kind === "uninstall-confirm" && state.config) {
    modalContainer.appendChild(
      renderUninstallConfirmModal({
        coordinator,
        outputDir: state.config.output_dir,
        onConfirm: async () => api.uninstallApp(),
        onCancel: () => setModal({ kind: "settings" }),
      }),
    );
    syncModalGraphics();
    return;
  }

  if (m.kind === "job-progress" && state.originalAudio) {
    const effBackend =
      state.hardware?.effective_backend ??
      state.hardware?.recommended_backend ??
      state.config?.active_backend ??
      "cpu";
    const backendSuffix = state.hardware?.backend_override
      ? " (override)"
      : state.hardware?.backend_source === "fallback"
        ? " (fallback)"
        : "";
    const backendLabel = `${effBackend.toUpperCase()}${backendSuffix}`;
    const handle = createTaskProgressModal({
      coordinator,
      filename: state.originalAudio.filename,
      task: m.task,
      mode: m.mode,
      backendLabel,
      initialState: { progress: 0, stage: "preparing" },
      onCancel: () => {
        handle.update({ progress: 0, stage: "preparing", cancelling: true });
        void api.cancelJob(m.jobId).catch(() => closeModal());
      },
    });
    activeJobModal = handle;
    modalContainer.appendChild(handle.element);
    syncModalGraphics();
    return;
  }

  if (m.kind === "download-progress") {
    const expectedTotal =
      state.modes.find((item) => item.mode === m.mode)?.expected_bytes ?? 0;
    const handle = createDownloadProgressModal({
      coordinator,
      mode: m.mode,
      isRepair: m.isRepair,
      initialState: {
        stage: "downloading",
        bytesDownloaded: 0,
        totalBytes: expectedTotal,
        speedBps: 0,
      },
      onCancel: () => {
        handle.update({
          stage: "downloading",
          bytesDownloaded: 0,
          totalBytes: expectedTotal,
          speedBps: 0,
          cancelling: true,
        });
        void api.cancelDownload(m.downloadId).catch(() => closeModal());
      },
    });
    activeDownloadModal = handle;
    modalContainer.appendChild(handle.element);
    syncModalGraphics();
    return;
  }

  if (m.kind === "error") {
    modalContainer.appendChild(
      renderErrorModal({
        coordinator,
        error: m.error,
        onClose: closeModal,
        onManageStorage: () => {
          closeModal();
          navigate("modes", { zeroModesBanner: !hasAnyInstalledMode() });
        },
        onRetry: m.retryAction
          ? () => {
              const fn = m.retryAction;
              closeModal();
              fn?.();
            }
          : undefined,
        onChooseAnotherFile: () => {
          closeModal();
          promptAudioFilePath();
        },
        onRepairMode: m.repairMode
          ? () => {
              const mode = m.repairMode;
              closeModal();
              if (mode) {
                void startModeDownload(mode, { isRepair: true, fromOnboarding: false });
              }
            }
          : undefined,
      }),
    );
    syncModalGraphics();
  }
}

function escapeHtmlText(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

let isForwardingClientError = false;
let lastClientErrorSig = "";
let lastClientErrorAt = 0;

function forwardClientError(message: string, source = "", stack = ""): void {
  if (!state.config?.enable_diagnostic_logs || isForwardingClientError) {
    return;
  }
  const safeMessage = message.slice(0, 4096);
  const safeSource = source.slice(0, 512);
  const safeStack = stack.slice(0, 8192);
  const sig = `${safeMessage}|${safeSource}`;
  const now = Date.now();
  if (sig === lastClientErrorSig && now - lastClientErrorAt < 2000) {
    return;
  }
  lastClientErrorSig = sig;
  lastClientErrorAt = now;
  isForwardingClientError = true;
  void api
    .logClientError({ message: safeMessage, source: safeSource, stack: safeStack })
    .catch(() => {
      // Never propagate logging failures.
    })
    .finally(() => {
      isForwardingClientError = false;
    });
}

window.addEventListener("error", (ev) => {
  const errObj = ev.error instanceof Error ? ev.error : null;
  const message = ev.message || errObj?.message || "Uncaught window error";
  const source = ev.filename ? `${ev.filename}:${ev.lineno}:${ev.colno}` : "";
  const stack = errObj?.stack ?? "";
  forwardClientError(message, source, stack);
});

window.addEventListener("unhandledrejection", (ev) => {
  const reason = ev.reason;
  const message =
    reason instanceof Error
      ? reason.message
      : typeof reason === "string"
        ? reason
        : "Unhandled promise rejection";
  const stack = reason instanceof Error ? reason.stack ?? "" : "";
  forwardClientError(message, "unhandledrejection", stack);
});

window.addEventListener("keydown", (ev) => {
  if (ev.key !== "Escape") return;
  if (state.modal.kind === "uninstall-confirm") {
    coordinator.stopAll();
    setModal({ kind: "settings" });
    return;
  }
  if (state.modal.kind === "extract" || state.modal.kind === "settings" || state.modal.kind === "error") {
    coordinator.stopAll();
    closeModal();
  }
});

window.addEventListener("resize", () => {
  if (windowStateResizeTimer !== null) {
    window.clearTimeout(windowStateResizeTimer);
  }
  windowStateResizeTimer = window.setTimeout(() => {
    windowStateResizeTimer = null;
    void api
      .getWindowState()
      .then((res) => {
        if (state.isWindowMaximized !== res.is_maximized) {
          state.isWindowMaximized = res.is_maximized;
          syncMaximizeButtonInPlace();
          syncResizeHandlesState();
        }
      })
      .catch(() => {
        // Ignore when running outside pywebview.
      });
  }, 120);
});

async function bootstrap(): Promise<void> {
  setLanguage(DEFAULT_LANGUAGE);
  renderView();

  eventsClient.subscribe((event) => {
    void handleWsEvent(event);
  });
  eventsClient.connect();

  try {
    const [config, hardware, catalog, windowState, platform] = await Promise.all([
      api.getConfig(),
      api.getHardware(),
      api.getCatalog(),
      api.getWindowState().catch(() => ({ is_maximized: false, native_drag: false })),
      api.getPlatform().catch(() => null),
    ]);
    state.config = config;
    state.hardware = hardware;
    state.platform = platform;
    state.modes = catalog.modes;
    state.isWindowMaximized = windowState.is_maximized;
    state.nativeDrag = Boolean(windowState.native_drag);
    syncResizeHandlesState();
    setLanguage(normalizeLanguage(config.language ?? DEFAULT_LANGUAGE));
    coordinator.setVolume(config.ui_preferences.volume);

    const installedMode = catalog.modes.find((m) => m.status === "installed");
    if (installedMode) {
      const canPersistBackend =
        !hardware.backend_override && hardware.backend_source !== "fallback";
      const needsConfigSync =
        !config.onboarding_completed ||
        (canPersistBackend && !config.active_backend) ||
        config.active_mode === null;
      if (needsConfigSync) {
        try {
          if (
            config.active_mode === null ||
            !catalog.modes.some((m) => m.mode === config.active_mode && m.status === "installed")
          ) {
            await api.activateMode(installedMode.mode);
          }
          await api.patchConfig(
            canPersistBackend
              ? {
                  onboarding_completed: true,
                  active_backend:
                    config.active_backend ?? hardware.detected_backend ?? hardware.recommended_backend,
                }
              : { onboarding_completed: true },
          );
          await refreshBackendState();
        } catch {
          // Still proceed straight to workspace when a mode is installed on disk.
        }
      }
      state.zeroModesBanner = false;
      state.route = "workspace";
      renderView();
    } else if (!config.onboarding_completed) {
      state.onboardingMode = hardware.recommended_mode;
      state.route = "onboarding";
      await refreshOnboardingPlan(state.onboardingMode, false);
      renderView();
    } else {
      state.route = "workspace";
      renderView();
    }
    if (document.fonts?.ready) {
      void document.fonts.ready.then(() => {
        syncWindowMinSize();
      });
    }
  } catch (err) {
    state.config = {
      schema_version: APP_VERSION,
      language: DEFAULT_LANGUAGE,
      onboarding_completed: true,
      active_backend: null,
      active_mode: null,
      installed_modes: [],
      output_dir: "",
      ui_preferences: { volume: 0.9, window_width: 1280, window_height: 820 },
    };
    showError(toApiErrorPayload(err));
  }
}

void bootstrap();

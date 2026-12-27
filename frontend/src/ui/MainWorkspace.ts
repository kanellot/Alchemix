/**
 * MainWorkspace — Views 01a (no results), 01b (1-track), and 01c (stems).
 * Strict DOC-DEV-UI v0.1.1 compliance:
 * - Drag & drop + load button for Original Audio
 * - Centered ornate gold primary button (✦ DALE VA / ✦ FOT-LI / ✦ JUST DO IT)
 *   calling coordinator.stopAll() before opening ExtractTaskModal or redirecting
 * - BG2 vertical scroll container when 6+ stems are rendered
 * - Always-visible sunken-stone `Carpeta de guardado` bar
 * - Sample-accurate playback via AudioTransportCoordinator + wavesurfer.js core
 */

import type { AudioRecord, JobTrackResult, TaskType } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { STEM_COLORS, WaveformView } from "../audio/waveform";
import { stoneWebGL } from "../graphics/stoneWebGL";
import { formatDuration, t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface ResultViewData {
  task: TaskType;
  outputDir: string;
  tracks: JobTrackResult[];
  durationSec: number;
}

export interface MainWorkspaceProps {
  coordinator: AudioTransportCoordinator;
  originalAudio: AudioRecord | null;
  result: ResultViewData | null;
  defaultOutputDir: string;
  volume: number;
  hasActiveMode: boolean;
  onVolumeChange: (volume: number) => void;
  onLoadFileClick: () => void;
  onFileDropped: (file: File) => void;
  onPrimaryAction: () => void;
  onOpenFolder: (folderPath: string) => void;
}

export interface MainWorkspaceHandle {
  element: HTMLElement;
  destroy: () => void;
}

interface AudioBadgeSource {
  filename?: string;
  mime_type?: string;
  file_path?: string;
  sample_rate?: number;
  bit_depth?: number | null;
  bitrate_kbps?: number | null;
}

const LOSSLESS_FORMATS = new Set(["WAV", "FLAC", "AIFF", "AIF"]);
const LOSSY_FORMATS = new Set(["MP3", "OGG"]);
const MIME_TO_EXT: Record<string, string> = {
  "audio/wav": "WAV",
  "audio/x-wav": "WAV",
  "audio/vnd.wave": "WAV",
  "audio/flac": "FLAC",
  "audio/x-flac": "FLAC",
  "audio/aiff": "AIFF",
  "audio/x-aiff": "AIFF",
  "audio/mpeg": "MP3",
  "audio/mp3": "MP3",
  "audio/ogg": "OGG",
  "application/ogg": "OGG",
};

function resolveAudioExtension(audio: AudioBadgeSource): string {
  const sourceName = audio.filename?.trim() || audio.file_path?.trim() || "";
  const baseName = sourceName.split(/[\\/]/).pop() ?? "";
  const dotIdx = baseName.lastIndexOf(".");
  if (dotIdx > 0 && dotIdx < baseName.length - 1) {
    const rawExt = baseName.slice(dotIdx + 1).toUpperCase();
    return rawExt === "AIF" ? "AIFF" : rawExt;
  }
  const mime = (audio.mime_type ?? "").trim().toLowerCase();
  return MIME_TO_EXT[mime] ?? "";
}

function getFormatBadge(audio: AudioBadgeSource): string {
  const parts: string[] = [];
  const ext = resolveAudioExtension(audio);
  if (ext) {
    parts.push(ext);
  }
  if (typeof audio.sample_rate === "number" && audio.sample_rate > 0) {
    const khz = (audio.sample_rate / 1000).toFixed(audio.sample_rate % 1000 === 0 ? 0 : 1);
    parts.push(`${khz} kHz`);
  }
  if (LOSSLESS_FORMATS.has(ext) && audio.bit_depth != null && audio.bit_depth > 0) {
    parts.push(`${audio.bit_depth}-bit`);
  } else if (LOSSY_FORMATS.has(ext) && audio.bitrate_kbps != null && audio.bitrate_kbps > 0) {
    parts.push(`${audio.bitrate_kbps} kbps`);
  }
  return parts.join(" · ");
}

function resolveStemLabel(stem: string): string {
  const key = `workspace.stems.${stem.toLowerCase()}`;
  const localized = t(key);
  return localized !== key ? localized : stem;
}

export function createMainWorkspace(props: MainWorkspaceProps): MainWorkspaceHandle {
  const main = document.createElement("main");
  const hasResult = Boolean(props.result && props.result.tracks.length > 0);
  main.className = hasResult ? "bg2-main-container" : "bg2-main-container is-empty-results";

  const waveforms: WaveformView[] = [];
  let rafId: number | null = null;
  let disposed = false;

  const originalBadge = props.originalAudio ? (getFormatBadge(props.originalAudio) || "AUDIO") : "";
  const savePath = hasResult && props.result ? props.result.outputDir : props.defaultOutputDir;
  const volPct = Math.round(Math.max(0, Math.min(1, props.volume)) * 100);

  const originalContentHtml = props.originalAudio
    ? `
      <div class="bg2-stone-recessed bg2-wave-well" data-orig-wave></div>
      <div class="bg2-transport-row">
        <button class="bg2-medallion-btn" type="button" data-play="original" aria-label="${escapeHtml(t("player.play"))}">
          <span class="bg2-icon-slot" data-icon="play">${ICONS.play}</span>
          <span class="bg2-icon-slot" data-icon="pause" hidden>${ICONS.pause}</span>
        </button>
        <div class="bg2-timecode bg2-inset-box" data-time="original"><span data-time-cur>00:00</span> <span>/ ${escapeHtml(formatDuration(props.originalAudio.duration_sec))}</span></div>
        <input class="bg2-slider" type="range" min="0" max="10000" value="0" style="flex:1;" data-seek="original" aria-label="${escapeHtml(t("player.seek"))}" />
        ${ICONS.volume}
        <input class="bg2-slider" type="range" min="0" max="100" value="${volPct}" style="width:92px;" data-volume aria-label="${escapeHtml(t("player.volume"))}" />
      </div>
    `
    : `
      <div class="bg2-stone-recessed bg2-wave-well" style="padding:10px;">
        <button type="button" class="bg2-dropzone-empty" data-load-file style="background:transparent;">
          <span class="bg2-engraved-label" style="font-size:13.5px;">${escapeHtml(t("workspace.dropPrompt"))}</span>
          <span style="font-size:14.5px;color:var(--bg2-text-carved-muted);">${escapeHtml(t("workspace.dropFormats"))}</span>
        </button>
      </div>
    `;

  const resultPanelHtml = hasResult && props.result ? buildResultPanelHtml(props.result, volPct) : "";

  main.innerHTML = `
    <section class="bg2-stone-panel bg2-panel-pad" data-drop-panel>
      <div class="bg2-panel-header">
        <div class="bg2-panel-title-group">
          <h2 class="bg2-stone-heading" style="font-size:16px;">${escapeHtml(t("workspace.originalAudio"))}</h2>
          ${props.originalAudio ? `<span class="bg2-filename">${escapeHtml(props.originalAudio.filename)}</span>` : ""}
          ${originalBadge ? `<span class="bg2-inset-box" style="font-size:12px;padding:3px 10px;">${escapeHtml(originalBadge)}</span>` : ""}
        </div>
        <button class="bg2-btn" type="button" data-load-file>
          <span>${escapeHtml(t("workspace.loadFile"))}</span>
        </button>
      </div>
      ${originalContentHtml}
    </section>

    <div class="bg2-action-strip">
      <button class="bg2-btn-ornate" type="button" data-primary-action ${!props.originalAudio && props.hasActiveMode ? "disabled" : ""}>
        <span>${escapeHtml(t("workspace.primaryAction"))}</span>
      </button>
    </div>

    ${resultPanelHtml}

    <div class="bg2-stone-sunken bg2-hw-bar bg2-save-bar" title="${escapeHtml(savePath)}">
      <span style="color:var(--bg2-text-carved-bright);display:inline-flex;">${ICONS.folder}</span>
      <span class="bg2-save-path-text">
        <strong>${escapeHtml(t("workspace.outputFolderLabel"))}</strong>
        &nbsp;<em>${escapeHtml(savePath)}</em>
      </span>
    </div>
  `;

  let syncUi = (_force = false): void => {};
  const stopAllAndSync = (): void => {
    props.coordinator.stopAll();
    syncUi(true);
  };

  // Wire file loading (click + drag & drop)
  main.querySelectorAll<HTMLButtonElement>("[data-load-file]").forEach((btn) => {
    btn.addEventListener("click", () => {
      stopAllAndSync();
      props.onLoadFileClick();
    });
  });

  const dropPanel = main.querySelector<HTMLElement>("[data-drop-panel]");
  if (dropPanel) {
    dropPanel.addEventListener("dragover", (ev) => {
      ev.preventDefault();
      dropPanel.classList.add("bg2-panel-drop-active");
    });
    dropPanel.addEventListener("dragleave", () => {
      dropPanel.classList.remove("bg2-panel-drop-active");
    });
    dropPanel.addEventListener("drop", (ev) => {
      ev.preventDefault();
      dropPanel.classList.remove("bg2-panel-drop-active");
      const file = ev.dataTransfer?.files?.[0];
      if (!file) return;
      stopAllAndSync();
      props.onFileDropped(file);
    });
  }

  // Primary centered button (always invokes stopAll())
  main.querySelector<HTMLButtonElement>("[data-primary-action]")?.addEventListener("click", () => {
    stopAllAndSync();
    props.onPrimaryAction();
  });

  main.querySelector<HTMLButtonElement>("[data-open-folder]")?.addEventListener("click", () => {
    stopAllAndSync();
    props.onOpenFolder(savePath);
  });

  // Mount original waveform
  let origWave: WaveformView | null = null;
  if (props.originalAudio) {
    const origContainer = main.querySelector<HTMLElement>("[data-orig-wave]");
    if (origContainer) {
      origWave = new WaveformView({
        container: origContainer,
        stem: "original",
        peaks: props.originalAudio.peaks.length > 0 ? props.originalAudio.peaks : [0, 0],
        durationSec: props.originalAudio.duration_sec,
        height: 76,
        progressColor: STEM_COLORS.original,
        onSeek: (timeSec) => {
          props.coordinator.originalPlayer.seek(timeSec);
          syncUi(true);
        },
      });
      waveforms.push(origWave);
    }
  }

  // Mount result waveform(s)
  const resultWaves: WaveformView[] = [];
  if (hasResult && props.result) {
    const isSingle = props.result.tracks.length === 1;
    props.result.tracks.forEach((track, idx) => {
      const el = main.querySelector<HTMLElement>(`[data-result-wave="${idx}"]`);
      if (!el) return;
      const stemColor = STEM_COLORS[track.stem.toLowerCase()] ?? STEM_COLORS.other;
      const wv = new WaveformView({
        container: el,
        stem: track.stem.toLowerCase(),
        peaks: track.peaks && track.peaks.length > 0 ? track.peaks : [0, 0],
        durationSec: props.result?.durationSec ?? 1,
        height: isSingle ? 76 : 44,
        progressColor: stemColor,
        onSeek: (timeSec) => {
          props.coordinator.resultPlayer.seek(timeSec);
          syncUi(true);
        },
      });
      resultWaves.push(wv);
      waveforms.push(wv);
    });
  }

  // Play / Pause controls with mutual pause via AudioTransportCoordinator
  const origPlayBtn = main.querySelector<HTMLButtonElement>('[data-play="original"]');
  const resPlayBtn = main.querySelector<HTMLButtonElement>('[data-play="result"]');
  const origPlayIcon = origPlayBtn?.querySelector<HTMLElement>('[data-icon="play"]') ?? null;
  const origPauseIcon = origPlayBtn?.querySelector<HTMLElement>('[data-icon="pause"]') ?? null;
  const resPlayIcon = resPlayBtn?.querySelector<HTMLElement>('[data-icon="play"]') ?? null;
  const resPauseIcon = resPlayBtn?.querySelector<HTMLElement>('[data-icon="pause"]') ?? null;
  const origTimeCurEl = main.querySelector<HTMLElement>('[data-time="original"] [data-time-cur]');
  const resTimeCurEl = main.querySelector<HTMLElement>('[data-time="result"] [data-time-cur]');
  const origSeekEl = main.querySelector<HTMLInputElement>('[data-seek="original"]');
  const resSeekEl = main.querySelector<HTMLInputElement>('[data-seek="result"]');
  const volSliders = main.querySelectorAll<HTMLInputElement>("[data-volume]");

  let lastOrigPlaying: boolean | null = null;
  let lastResPlaying: boolean | null = null;
  let lastOrigTimeStr = "";
  let lastResTimeStr = "";
  let lastOrigSeekVal = -1;
  let lastResSeekVal = -1;
  let lastOrigWaveTime = -1;
  let lastResWaveTime = -1;
  let isSeekingOrig = false;
  let isSeekingRes = false;
  let origPlayDesired: boolean | null = null;
  let resPlayDesired: boolean | null = null;
  let origPlaySeq = 0;
  let resPlaySeq = 0;

  const syncPlayButton = (
    btn: HTMLButtonElement | null,
    playIcon: HTMLElement | null,
    pauseIcon: HTMLElement | null,
    playing: boolean,
    prev: boolean | null,
  ): boolean => {
    if (btn && prev !== playing) {
      if (playIcon) playIcon.hidden = playing;
      if (pauseIcon) pauseIcon.hidden = !playing;
      btn.setAttribute("aria-label", playing ? t("player.pause") : t("player.play"));
    }
    return playing;
  };

  syncUi = (force = false): void => {
    if (disposed) return;

    const origPlaying = props.coordinator.originalPlayer.isPlaying;
    const resPlaying = props.coordinator.resultPlayer.isPlaying;

    lastOrigPlaying = syncPlayButton(
      origPlayBtn,
      origPlayIcon,
      origPauseIcon,
      origPlaying,
      lastOrigPlaying,
    );
    lastResPlaying = syncPlayButton(
      resPlayBtn,
      resPlayIcon,
      resPauseIcon,
      resPlaying,
      lastResPlaying,
    );

    if (props.originalAudio && (force || origPlaying)) {
      const dur = props.originalAudio.duration_sec;
      const cur = props.coordinator.originalPlayer.currentTime;
      const timeStr = formatDuration(cur);
      if (origTimeCurEl && timeStr !== lastOrigTimeStr) {
        lastOrigTimeStr = timeStr;
        origTimeCurEl.textContent = timeStr;
      }
      if (origSeekEl && dur > 0 && !isSeekingOrig) {
        const nextVal = Math.round((cur / dur) * 10000);
        if (force || nextVal > lastOrigSeekVal) {
          lastOrigSeekVal = nextVal;
          origSeekEl.value = String(nextVal);
        }
      }
      if (origWave && dur > 0 && (force || cur !== lastOrigWaveTime)) {
        lastOrigWaveTime = cur;
        origWave.setTime(cur, { force });
      }
    }

    if (hasResult && props.result && (force || resPlaying)) {
      const dur = props.result.durationSec;
      const cur = props.coordinator.resultPlayer.currentTime;
      const timeStr = formatDuration(cur);
      if (resTimeCurEl && timeStr !== lastResTimeStr) {
        lastResTimeStr = timeStr;
        resTimeCurEl.textContent = timeStr;
      }
      if (resSeekEl && dur > 0 && !isSeekingRes) {
        const nextVal = Math.round((cur / dur) * 10000);
        if (force || nextVal > lastResSeekVal) {
          lastResSeekVal = nextVal;
          resSeekEl.value = String(nextVal);
        }
      }
      if (dur > 0 && (force || cur !== lastResWaveTime)) {
        lastResWaveTime = cur;
        resultWaves.forEach((wv) => {
          wv.setTime(cur, { force });
        });
      }
    }
  };

  const onFrame = (): void => {
    rafId = null;
    if (disposed) return;
    syncUi();
    if (props.coordinator.originalPlayer.isPlaying || props.coordinator.resultPlayer.isPlaying) {
      rafId = window.requestAnimationFrame(onFrame);
    }
  };

  const ensureLoop = (): void => {
    if (disposed || rafId !== null) return;
    if (props.coordinator.originalPlayer.isPlaying || props.coordinator.resultPlayer.isPlaying) {
      rafId = window.requestAnimationFrame(onFrame);
    }
  };

  origPlayBtn?.addEventListener("click", () => {
    const currentlyPlaying = origPlayDesired ?? props.coordinator.originalPlayer.isPlaying;
    const seq = ++origPlaySeq;
    if (currentlyPlaying) {
      origPlayDesired = false;
      props.coordinator.pause("original");
      syncUi(true);
    } else {
      origPlayDesired = true;
      resPlaySeq += 1;
      resPlayDesired = false;
      void props.coordinator.play("original").finally(() => {
        if (seq === origPlaySeq) {
          origPlayDesired = null;
        }
        if (!disposed) {
          syncUi();
          ensureLoop();
        }
      });
      syncUi();
      ensureLoop();
    }
  });

  resPlayBtn?.addEventListener("click", () => {
    const currentlyPlaying = resPlayDesired ?? props.coordinator.resultPlayer.isPlaying;
    const seq = ++resPlaySeq;
    if (currentlyPlaying) {
      resPlayDesired = false;
      props.coordinator.pause("result");
      syncUi(true);
    } else {
      resPlayDesired = true;
      origPlaySeq += 1;
      origPlayDesired = false;
      void props.coordinator.play("result").finally(() => {
        if (seq === resPlaySeq) {
          resPlayDesired = null;
        }
        if (!disposed) {
          syncUi();
          ensureLoop();
        }
      });
      syncUi();
      ensureLoop();
    }
  });

  origSeekEl?.addEventListener("pointerdown", () => {
    isSeekingOrig = true;
  });
  origSeekEl?.addEventListener("pointerup", () => {
    isSeekingOrig = false;
    lastOrigSeekVal = Number(origSeekEl.value);
  });
  origSeekEl?.addEventListener("pointercancel", () => {
    isSeekingOrig = false;
  });
  origSeekEl?.addEventListener("change", () => {
    isSeekingOrig = false;
    lastOrigSeekVal = Number(origSeekEl.value);
  });
  origSeekEl?.addEventListener("input", () => {
    if (!props.originalAudio) return;
    const rawVal = Number(origSeekEl.value);
    lastOrigSeekVal = rawVal;
    const ratio = rawVal / 10000;
    props.coordinator.originalPlayer.seek(ratio * props.originalAudio.duration_sec);
    syncUi(true);
  });

  resSeekEl?.addEventListener("pointerdown", () => {
    isSeekingRes = true;
  });
  resSeekEl?.addEventListener("pointerup", () => {
    isSeekingRes = false;
    lastResSeekVal = Number(resSeekEl.value);
  });
  resSeekEl?.addEventListener("pointercancel", () => {
    isSeekingRes = false;
  });
  resSeekEl?.addEventListener("change", () => {
    isSeekingRes = false;
    lastResSeekVal = Number(resSeekEl.value);
  });
  resSeekEl?.addEventListener("input", () => {
    if (!props.result) return;
    const rawVal = Number(resSeekEl.value);
    lastResSeekVal = rawVal;
    const ratio = rawVal / 10000;
    props.coordinator.resultPlayer.seek(ratio * props.result.durationSec);
    syncUi(true);
  });

  volSliders.forEach((slider) => {
    slider.addEventListener("input", () => {
      const nextVol = Math.max(0, Math.min(1, Number(slider.value) / 100));
      props.coordinator.setVolume(nextVol);
      volSliders.forEach((other) => {
        if (other !== slider) other.value = slider.value;
      });
      props.onVolumeChange(nextVol);
    });
  });

  // Solo / Mute wiring on stems
  const refreshSoloMute = (): void => {
    const states = new Map(
      props.coordinator.resultPlayer.getTrackStates().map((s) => [s.stem, s]),
    );
    let changed = false;
    main.querySelectorAll<HTMLButtonElement>("[data-solo]").forEach((btn) => {
      const stem = btn.dataset.solo ?? "";
      const active = Boolean(states.get(stem)?.solo);
      const wasActive = btn.classList.contains("active");
      if (wasActive !== active) {
        btn.classList.toggle("active", active);
        changed = true;
      }
      const nextPressed = String(active);
      if (btn.getAttribute("aria-pressed") !== nextPressed) {
        btn.setAttribute("aria-pressed", nextPressed);
      }
    });
    main.querySelectorAll<HTMLButtonElement>("[data-mute]").forEach((btn) => {
      const stem = btn.dataset.mute ?? "";
      const active = Boolean(states.get(stem)?.muted);
      const wasActive = btn.classList.contains("active");
      if (wasActive !== active) {
        btn.classList.toggle("active", active);
        changed = true;
      }
      const nextPressed = String(active);
      if (btn.getAttribute("aria-pressed") !== nextPressed) {
        btn.setAttribute("aria-pressed", nextPressed);
      }
    });
    if (changed) {
      stoneWebGL.requestRender();
    }
  };

  main.querySelectorAll<HTMLButtonElement>("[data-solo]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const stem = btn.dataset.solo ?? "";
      const current = props.coordinator.resultPlayer.getTrackStates().find((s) => s.stem === stem);
      props.coordinator.resultPlayer.setSolo(stem, !(current?.solo ?? false));
      refreshSoloMute();
    });
  });

  main.querySelectorAll<HTMLButtonElement>("[data-mute]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const stem = btn.dataset.mute ?? "";
      const current = props.coordinator.resultPlayer.getTrackStates().find((s) => s.stem === stem);
      props.coordinator.resultPlayer.setMute(stem, !(current?.muted ?? false));
      refreshSoloMute();
    });
  });

  props.coordinator.originalPlayer.setOnEnded(() => syncUi(true));
  props.coordinator.resultPlayer.setOnEnded(() => syncUi(true));

  refreshSoloMute();
  syncUi(true);

  const destroy = (): void => {
    disposed = true;
    if (rafId !== null) {
      window.cancelAnimationFrame(rafId);
      rafId = null;
    }
    props.coordinator.originalPlayer.setOnEnded(null);
    props.coordinator.resultPlayer.setOnEnded(null);
    for (const wv of waveforms) {
      wv.destroy();
    }
  };

  return { element: main, destroy };
}

function buildResultPanelHtml(result: ResultViewData, volPct: number): string {
  const isSingle = result.tracks.length === 1;
  const headingKey =
    result.task === "acapella"
      ? "workspace.resultsAcapella"
      : result.task === "instrumental"
        ? "workspace.resultsInstrumental"
        : "workspace.resultsStems";

  const firstTrack = result.tracks[0];
  const singleFilename =
    isSingle && firstTrack ? firstTrack.file_path.split(/[\\/]/).pop() ?? firstTrack.file_path : "";
  const resultBadge = (firstTrack ? getFormatBadge(firstTrack) : "") || t("workspace.wav24Badge");

  let tracksHtml: string;
  if (isSingle) {
    tracksHtml = `<div class="bg2-stone-recessed bg2-wave-well" data-result-wave="0"></div>`;
  } else {
    const rowsHtml = result.tracks
      .map((track, idx) => {
        const label = resolveStemLabel(track.stem);
        return `
          <div class="bg2-stem-row">
            <div class="bg2-stem-controls">
              <span class="bg2-stem-name">${escapeHtml(label)}</span>
              <div class="bg2-stem-btns">
                <button class="bg2-btn bg2-btn-mini bg2-stem-btn-solo" type="button" data-solo="${escapeHtml(track.stem)}" title="${escapeHtml(t("player.soloTitle"))}"><span>${escapeHtml(t("player.solo"))}</span></button>
                <button class="bg2-btn bg2-btn-mini bg2-stem-btn-mute" type="button" data-mute="${escapeHtml(track.stem)}" title="${escapeHtml(t("player.muteTitle"))}"><span>${escapeHtml(t("player.mute"))}</span></button>
              </div>
            </div>
            <div class="bg2-stone-recessed bg2-stem-wave-well" data-result-wave="${idx}"></div>
          </div>
        `;
      })
      .join("");

    tracksHtml =
      result.tracks.length >= 6
        ? `
          <div class="bg2-stone-recessed bg2-stem-scroll-frame">
            <div class="bg2-stem-list is-scrollable">
              <div class="bg2-stem-scroll-inner" data-stem-stone-surface>
                ${rowsHtml}
              </div>
            </div>
          </div>
        `
        : `<div class="bg2-stem-list">${rowsHtml}</div>`;
  }

  return `
    <section class="bg2-stone-panel bg2-panel-pad">
      <div class="bg2-panel-header">
        <div class="bg2-panel-title-group">
          <h2 class="bg2-stone-heading" style="font-size:16px;">${escapeHtml(t(headingKey))}</h2>
          ${singleFilename ? `<span class="bg2-filename">${escapeHtml(singleFilename)}</span>` : ""}
          <span class="bg2-inset-box" style="font-size:12px;padding:3px 10px;">${escapeHtml(resultBadge)}</span>
        </div>
        <button class="bg2-btn" type="button" data-open-folder>
          <span>${escapeHtml(t("common.openFolder"))}</span>
        </button>
      </div>

      ${tracksHtml}

      <div class="bg2-transport-row">
        <button class="bg2-medallion-btn" type="button" data-play="result" aria-label="${escapeHtml(t("player.play"))}">
          <span class="bg2-icon-slot" data-icon="play">${ICONS.play}</span>
          <span class="bg2-icon-slot" data-icon="pause" hidden>${ICONS.pause}</span>
        </button>
        <div class="bg2-timecode bg2-inset-box" data-time="result"><span data-time-cur>00:00</span> <span>/ ${escapeHtml(formatDuration(result.durationSec))}</span></div>
        <input class="bg2-slider" type="range" min="0" max="10000" value="0" style="flex:1;" data-seek="result" aria-label="${escapeHtml(t("player.seek"))}" />
        ${ICONS.volume}
        <input class="bg2-slider" type="range" min="0" max="100" value="${volPct}" style="width:92px;" data-volume aria-label="${escapeHtml(t("player.volume"))}" />
      </div>
    </section>
  `;
}

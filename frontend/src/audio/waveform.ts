/**
 * Waveform visualization wrapper built strictly on wavesurfer.js core (BSD-3-Clause).
 *
 * Never uses the commercial wavesurfer-multitrack plugin (ADR-002).
 */

import WaveSurfer from "wavesurfer.js";

export const STEM_COLORS: Record<string, string> = {
  original: "#22D3EE", // Cyan
  vocals: "#F59E0B", // Amber
  acapella: "#F59E0B", // Amber
  drums: "#8B5CF6", // Violet
  bass: "#10B981", // Emerald
  guitar: "#FB7185", // Coral/Rose
  piano: "#2DD4BF", // Turquoise
  other: "#38BDF8", // Sky Blue
  instrumental: "#38BDF8", // Sky Blue
};

export interface WaveformViewOptions {
  container: HTMLElement;
  stem?: string;
  peaks: number[];
  durationSec: number;
  height?: number;
  waveColor?: string;
  progressColor?: string;
  onSeek?: (timeSec: number) => void;
}

export class WaveformView {
  private readonly ws: WaveSurfer;
  private readonly durationSec: number;
  private readonly media: HTMLMediaElement;
  private readonly onMediaTimeUpdate: (ev: Event) => void;
  private readonly unsubClick: () => void;
  private lastRatio = 0;

  constructor(options: WaveformViewOptions) {
    this.durationSec = Math.max(0.001, options.durationSec);
    const stemKey = options.stem ?? "original";
    const accent = options.progressColor ?? STEM_COLORS[stemKey] ?? STEM_COLORS.original;

    this.ws = WaveSurfer.create({
      container: options.container,
      height: options.height ?? 56,
      waveColor: options.waveColor ?? "rgba(212, 197, 169, 0.35)",
      progressColor: accent,
      cursorColor: accent,
      cursorWidth: 2,
      barWidth: 2,
      barGap: 1,
      barRadius: 1,
      normalize: true,
      interact: false,
      peaks: [options.peaks],
      duration: this.durationSec,
    });

    // Block stray timeupdate events from the empty <audio> element so WaveSurfer
    // can never rewind rendered progress/cursor back to 0 during playback.
    this.media = this.ws.getMediaElement();
    this.onMediaTimeUpdate = (ev: Event) => {
      ev.stopImmediatePropagation();
    };
    this.media.addEventListener("timeupdate", this.onMediaTimeUpdate, true);

    if (options.onSeek) {
      this.ws.getWrapper().style.cursor = "pointer";
      this.unsubClick = this.ws.getRenderer().on("click", (relativeX: number) => {
        if (!Number.isFinite(relativeX)) return;
        const ratio = Math.max(0, Math.min(1, relativeX));
        options.onSeek?.(ratio * this.durationSec);
      });
    } else {
      this.unsubClick = () => {};
    }
  }

  public setTime(timeSec: number, options?: { force?: boolean }): void {
    if (!Number.isFinite(timeSec)) return;
    const nextRatio = Math.max(0, Math.min(1, timeSec / this.durationSec));
    const ratio = options?.force ? nextRatio : Math.max(this.lastRatio, nextRatio);
    this.lastRatio = ratio;
    this.ws.getRenderer().renderProgress(ratio, false);
  }

  public destroy(): void {
    this.unsubClick();
    this.media.removeEventListener("timeupdate", this.onMediaTimeUpdate, true);
    this.ws.destroy();
  }
}

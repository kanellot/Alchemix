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
      interact: true,
      peaks: [options.peaks],
      duration: this.durationSec,
    });

    if (options.onSeek) {
      this.ws.on("interaction", (newTime: number) => {
        options.onSeek?.(Math.max(0, Math.min(this.durationSec, newTime)));
      });
    }
  }

  public setTime(timeSec: number): void {
    const ratio = Math.max(0, Math.min(1, timeSec / this.durationSec));
    this.ws.seekTo(ratio);
  }

  public destroy(): void {
    this.ws.destroy();
  }
}

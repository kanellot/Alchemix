/**
 * Synchronized Web Audio API multitrack player (ADR-002).
 *
 * Uses a single shared AudioContext, one GainNode per stem, and a master
 * GainNode. All AudioBufferSourceNodes start at ctx.currentTime + 0.02 for
 * sample-accurate synchronization across up to 6 stems with zero drift.
 */

export interface TrackDefinition {
  stem: string;
  url: string;
  buffer?: AudioBuffer;
}

interface TrackState {
  stem: string;
  buffer: AudioBuffer;
  gainNode: GainNode;
  sourceNode: AudioBufferSourceNode | null;
  muted: boolean;
  solo: boolean;
}

const START_LOOKAHEAD_SEC = 0.02;
const GAIN_RAMP_TIME_CONSTANT_SEC = 0.005;

export class MultiTrackPlayer {
  private readonly ctx: AudioContext;
  private readonly masterGain: GainNode;
  private tracks: Map<string, TrackState> = new Map();
  private playing = false;
  private startCtxTime = 0;
  private pauseOffsetSec = 0;
  private lastReportedTimeSec = 0;
  private durationSec = 0;
  private playToken = 0;
  private loadToken = 0;
  private pendingSeekSec: number | null = null;
  private seekRafId: number | null = null;
  private onEndedCallback: (() => void) | null = null;

  constructor(audioContext?: AudioContext) {
    this.ctx = audioContext ?? new AudioContext();
    this.masterGain = this.ctx.createGain();
    this.masterGain.gain.value = 0.9;
    this.masterGain.connect(this.ctx.destination);
  }

  public get isPlaying(): boolean {
    return this.playing;
  }

  public get duration(): number {
    return this.durationSec;
  }

  public get currentTime(): number {
    if (!this.playing) {
      return this.pauseOffsetSec;
    }
    if (this.pendingSeekSec !== null) {
      return this.pendingSeekSec;
    }
    const elapsed = Math.max(0, this.ctx.currentTime - this.startCtxTime);
    const raw = Math.min(this.durationSec, this.pauseOffsetSec + elapsed);
    this.lastReportedTimeSec = Math.max(this.lastReportedTimeSec, raw);
    return this.lastReportedTimeSec;
  }

  public setOnEnded(callback: (() => void) | null): void {
    this.onEndedCallback = callback;
  }

  public setVolume(volume: number): void {
    const clamped = Math.max(0, Math.min(1, volume));
    this.masterGain.gain.setTargetAtTime(
      clamped,
      this.ctx.currentTime,
      GAIN_RAMP_TIME_CONSTANT_SEC,
    );
  }

  public async loadTracks(
    definitions: TrackDefinition[],
    headers?: Record<string, string>,
  ): Promise<void> {
    const token = ++this.loadToken;
    this.clearTracks();

    const decoded = await Promise.all(
      definitions.map(async (def) => {
        let buffer = def.buffer;
        if (!buffer) {
          const resp = await fetch(def.url, { headers });
          if (!resp.ok) {
            throw new Error(`Failed loading audio track ${def.stem}: HTTP ${resp.status}`);
          }
          const arrayBuf = await resp.arrayBuffer();
          buffer = await this.ctx.decodeAudioData(arrayBuf);
        }
        return { stem: def.stem, buffer };
      }),
    );

    if (token !== this.loadToken) {
      return;
    }

    let maxDuration = 0;
    for (const item of decoded) {
      const gainNode = this.ctx.createGain();
      gainNode.gain.value = 1.0;
      gainNode.connect(this.masterGain);

      this.tracks.set(item.stem, {
        stem: item.stem,
        buffer: item.buffer,
        gainNode,
        sourceNode: null,
        muted: false,
        solo: false,
      });
      maxDuration = Math.max(maxDuration, item.buffer.duration);
    }

    this.durationSec = maxDuration;
    this.pauseOffsetSec = 0;
    this.applyGainLogic();
  }

  public async play(offsetSec?: number, preservePendingSeek = false): Promise<void> {
    if (this.tracks.size === 0) {
      return;
    }
    const token = ++this.playToken;
    if (preservePendingSeek) {
      this.cancelSeekRaf();
    } else {
      this.clearPendingSeek();
    }

    if (this.ctx.state === "suspended") {
      await this.ctx.resume();
    }

    if (token !== this.playToken || this.tracks.size === 0) {
      return;
    }

    this.pendingSeekSec = null;

    const startOffset =
      offsetSec !== undefined
        ? Math.max(0, Math.min(this.durationSec, offsetSec))
        : this.pauseOffsetSec >= this.durationSec
          ? 0
          : this.pauseOffsetSec;

    this.stopSources();

    const scheduledTime = this.ctx.currentTime + START_LOOKAHEAD_SEC;
    this.startCtxTime = scheduledTime;
    this.pauseOffsetSec = startOffset;
    this.lastReportedTimeSec = startOffset;
    this.playing = true;

    let endedHookAttached = false;
    for (const track of this.tracks.values()) {
      const source = this.ctx.createBufferSource();
      source.buffer = track.buffer;
      source.connect(track.gainNode);
      if (!endedHookAttached && track.buffer.duration >= this.durationSec) {
        endedHookAttached = true;
        source.onended = () => {
          if (this.playing && this.currentTime >= this.durationSec - 0.05) {
            this.playing = false;
            this.pauseOffsetSec = 0;
            this.lastReportedTimeSec = 0;
            this.stopSources();
            this.onEndedCallback?.();
          }
        };
      }
      source.start(scheduledTime, startOffset);
      track.sourceNode = source;
    }

    this.applyGainLogic();
  }

  public pause(): void {
    this.playToken += 1;
    const pendingSeek = this.pendingSeekSec;
    this.clearPendingSeek();
    if (!this.playing) {
      return;
    }
    this.pauseOffsetSec = pendingSeek !== null ? pendingSeek : this.currentTime;
    this.lastReportedTimeSec = this.pauseOffsetSec;
    this.playing = false;
    this.stopSources();
  }

  public stop(): void {
    this.playToken += 1;
    this.clearPendingSeek();
    this.playing = false;
    this.pauseOffsetSec = 0;
    this.lastReportedTimeSec = 0;
    this.stopSources();
  }

  public seek(offsetSec: number): void {
    const clamped = Math.max(0, Math.min(this.durationSec, offsetSec));
    this.lastReportedTimeSec = clamped;
    if (this.playing) {
      this.pendingSeekSec = clamped;
      if (this.seekRafId === null) {
        const schedule =
          typeof window !== "undefined" && typeof window.requestAnimationFrame === "function"
            ? (cb: () => void) => window.requestAnimationFrame(cb)
            : null;
        if (schedule) {
          this.seekRafId = schedule(() => {
            this.seekRafId = null;
            const target = this.pendingSeekSec;
            if (target !== null && this.playing) {
              void this.play(target, true);
            }
          });
        } else {
          const target = this.pendingSeekSec;
          if (target !== null && this.playing) {
            void this.play(target, true);
          }
        }
      }
    } else {
      this.pauseOffsetSec = clamped;
    }
  }

  public setMute(stem: string, muted: boolean): void {
    const track = this.tracks.get(stem);
    if (!track) {
      return;
    }
    track.muted = muted;
    this.applyGainLogic();
  }

  public setSolo(stem: string, solo: boolean): void {
    const track = this.tracks.get(stem);
    if (!track) {
      return;
    }
    track.solo = solo;
    this.applyGainLogic();
  }

  public getTrackStates(): Array<{ stem: string; muted: boolean; solo: boolean }> {
    return Array.from(this.tracks.values()).map((t) => ({
      stem: t.stem,
      muted: t.muted,
      solo: t.solo,
    }));
  }

  public dispose(): void {
    this.loadToken += 1;
    this.clearTracks();
  }

  private clearTracks(): void {
    this.stop();
    for (const track of this.tracks.values()) {
      track.gainNode.disconnect();
    }
    this.tracks.clear();
    this.durationSec = 0;
    this.pauseOffsetSec = 0;
    this.lastReportedTimeSec = 0;
  }

  private cancelSeekRaf(): void {
    if (this.seekRafId !== null) {
      if (typeof window !== "undefined" && typeof window.cancelAnimationFrame === "function") {
        window.cancelAnimationFrame(this.seekRafId);
      }
      this.seekRafId = null;
    }
  }

  private clearPendingSeek(): void {
    this.pendingSeekSec = null;
    this.cancelSeekRaf();
  }

  private stopSources(): void {
    for (const track of this.tracks.values()) {
      if (track.sourceNode) {
        track.sourceNode.onended = null;
        try {
          track.sourceNode.stop();
        } catch {
          // Ignore if already stopped.
        }
        track.sourceNode.disconnect();
        track.sourceNode = null;
      }
    }
  }

  /**
   * Deterministic Solo/Mute rules (SPEC-TECH §2.4):
   * - If one or more tracks have solo=true, only tracks with solo=true and muted=false play.
   * - Otherwise, all tracks with muted=false play.
   * - Applies a 5 ms setTargetAtTime ramp to prevent audible clicks.
   */
  private applyGainLogic(): void {
    let anySolo = false;
    for (const track of this.tracks.values()) {
      if (track.solo) {
        anySolo = true;
        break;
      }
    }

    const now = this.ctx.currentTime;
    for (const track of this.tracks.values()) {
      const audible = anySolo ? track.solo && !track.muted : !track.muted;
      const target = audible ? 1.0 : 0.0;
      track.gainNode.gain.setTargetAtTime(target, now, GAIN_RAMP_TIME_CONSTANT_SEC);
    }
  }
}

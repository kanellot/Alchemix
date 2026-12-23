/**
 * Audio transport coordinator enforcing mutual pause and global stopAll() (ADR-002).
 *
 * Audio may only play while the user stays in the main workspace interacting with
 * playback controls. Any navigation, modal open, new upload, or main action button
 * MUST invoke stopAll().
 */

import { MultiTrackPlayer } from "./multitrack";

export type PlayerChannel = "original" | "result";

export class AudioTransportCoordinator {
  public readonly originalPlayer: MultiTrackPlayer;
  public readonly resultPlayer: MultiTrackPlayer;
  private activeRequestToken = 0;

  constructor(audioContext?: AudioContext) {
    const sharedContext = audioContext ?? new AudioContext();
    this.originalPlayer = new MultiTrackPlayer(sharedContext);
    this.resultPlayer = new MultiTrackPlayer(sharedContext);
  }

  public async play(channel: PlayerChannel, offsetSec?: number): Promise<void> {
    const token = ++this.activeRequestToken;
    if (channel === "original") {
      this.resultPlayer.pause();
      if (token !== this.activeRequestToken) return;
      await this.originalPlayer.play(offsetSec);
    } else {
      this.originalPlayer.pause();
      if (token !== this.activeRequestToken) return;
      await this.resultPlayer.play(offsetSec);
    }
  }

  public pause(channel: PlayerChannel): void {
    this.activeRequestToken += 1;
    if (channel === "original") {
      this.originalPlayer.pause();
    } else {
      this.resultPlayer.pause();
    }
  }

  public setVolume(volume: number): void {
    this.originalPlayer.setVolume(volume);
    this.resultPlayer.setVolume(volume);
  }

  public stopAll(): void {
    this.activeRequestToken += 1;
    this.originalPlayer.stop();
    this.resultPlayer.stop();
  }

  public clearResult(): void {
    this.resultPlayer.dispose();
  }

  public clearAll(): void {
    this.stopAll();
    this.originalPlayer.dispose();
    this.resultPlayer.dispose();
  }
}

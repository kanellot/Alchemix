/**
 * Typed WebSocket client for `/ws/events?token=...` (SPEC-TECH §2.3).
 * Provides auto-reconnect with exponential backoff while open.
 */

import { type ApiErrorPayload, type JobRecord, type ModeId, getSessionToken } from "./client";

export interface DownloadProgressEvent {
  download_id: string;
  mode: ModeId;
  stage: "downloading" | "verifying" | "completed" | "cancelled" | string;
  bytes_downloaded: number;
  total_bytes: number;
  speed_bps: number;
  eta_sec: number | null;
  model_id?: string;
}

export interface DownloadErrorEvent extends ApiErrorPayload {
  download_id: string;
  mode: ModeId;
}

export type WsEvent =
  | { type: "download.progress"; data: DownloadProgressEvent }
  | { type: "download.completed"; data: DownloadProgressEvent }
  | { type: "download.cancelled"; data: DownloadProgressEvent }
  | { type: "download.error"; data: DownloadErrorEvent }
  | { type: "job.progress"; data: JobRecord }
  | { type: "job.completed"; data: JobRecord }
  | { type: "job.cancelled"; data: JobRecord }
  | { type: "job.error"; data: JobRecord };

export type WsEventListener = (event: WsEvent) => void;

const INITIAL_RETRY_MS = 500;
const MAX_RETRY_MS = 6000;

export class EventsClient {
  private socket: WebSocket | null = null;
  private listeners = new Set<WsEventListener>();
  private closedManually = false;
  private retryDelayMs = INITIAL_RETRY_MS;
  private retryTimer: number | null = null;

  public connect(): void {
    this.closedManually = false;
    if (this.socket && (this.socket.readyState === WebSocket.OPEN || this.socket.readyState === WebSocket.CONNECTING)) {
      return;
    }

    const token = getSessionToken();
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const query = token ? `?token=${encodeURIComponent(token)}` : "";
    const url = `${protocol}//${window.location.host}/ws/events${query}`;

    const ws = new WebSocket(url);
    this.socket = ws;

    ws.onopen = () => {
      this.retryDelayMs = INITIAL_RETRY_MS;
    };

    ws.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(String(msg.data)) as WsEvent;
        if (parsed && typeof parsed.type === "string" && parsed.data !== undefined) {
          for (const listener of this.listeners) {
            listener(parsed);
          }
        }
      } catch {
        // Ignore malformed event frames.
      }
    };

    ws.onclose = (ev) => {
      this.socket = null;
      // 1008 = Policy Violation (bad token): do not spin reconnect loop.
      if (this.closedManually || ev.code === 1008) {
        return;
      }
      this.scheduleReconnect();
    };

    ws.onerror = () => {
      // onclose will handle reconnection cleanly.
    };
  }

  public disconnect(): void {
    this.closedManually = true;
    if (this.retryTimer !== null) {
      window.clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
    if (this.socket) {
      this.socket.close();
      this.socket = null;
    }
  }

  public subscribe(listener: WsEventListener): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  private scheduleReconnect(): void {
    if (this.retryTimer !== null) return;
    const delay = this.retryDelayMs;
    this.retryDelayMs = Math.min(MAX_RETRY_MS, this.retryDelayMs * 2);
    this.retryTimer = window.setTimeout(() => {
      this.retryTimer = null;
      this.connect();
    }, delay);
  }
}

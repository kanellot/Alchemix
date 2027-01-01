/**
 * Typed REST client for the local Alchemix FastAPI server.
 * Automatically injects `X-Session-Token` from `window.__ALCHEMIX_TOKEN__`
 * or the `?token=` query parameter (app.py launches with `?token=...`).
 */

import type { LanguageCode } from "../i18n";

export type ModeId = "light" | "normal" | "studio";
export type ModeStatus = "installed" | "incomplete" | "not_installed";
export type TaskType = "acapella" | "instrumental" | "stems";
export type BackendId = "cuda" | "rocm" | "xpu" | "macos" | "cpu";
export type ResizeEdge =
  | "left"
  | "right"
  | "top"
  | "bottom"
  | "top-left"
  | "top-right"
  | "bottom-left"
  | "bottom-right";

declare global {
  interface Window {
    __ALCHEMIX_TOKEN__?: string;
  }
}

export interface ApiErrorPayload {
  error_code: string;
  i18n_key: string;
  details: Record<string, unknown>;
}

export class ApiRequestError extends Error {
  public readonly status: number;
  public readonly payload: ApiErrorPayload;

  constructor(status: number, payload: ApiErrorPayload) {
    super(payload.error_code);
    this.name = "ApiRequestError";
    this.status = status;
    this.payload = payload;
  }
}

export interface GPUAdapterInfo {
  name: string;
  vendor: "nvidia" | "amd" | "intel" | "apple" | "unknown";
  vram_gb: number;
  driver_version: string | null;
  is_discrete: boolean;
  score: number;
}

export interface HardwareProfile {
  os_name: "windows" | "linux" | "macos";
  arch: "x86_64" | "arm64";
  os_version: string;
  cpu_cores_physical: number;
  ram_total_gb: number;
  gpus: GPUAdapterInfo[];
  selected_gpu: GPUAdapterInfo | null;
  recommended_backend: BackendId;
  effective_backend?: BackendId;
  detected_backend?: BackendId;
  configured_backend?: BackendId | null;
  backend_source?: "override" | "config" | "detected" | "fallback";
  backend_override?: boolean;
  allowed_modes: ModeId[];
  recommended_mode: ModeId;
  warnings: Array<{ code?: string; error_code?: string; i18n_key?: string; message?: string; driver_version?: string }>;
  mode_restrictions: Partial<Record<ModeId, string>>;
}

export interface PlatformInfo {
  os_name: "windows" | "macos" | "linux";
  uninstall_via_os: boolean;
}

export interface UiPreferences {
  volume: number;
  window_width: number;
  window_height: number;
}

export interface AppConfig {
  schema_version: string;
  language: LanguageCode;
  onboarding_completed: boolean;
  active_backend: string | null;
  active_mode: ModeId | null;
  installed_modes: ModeId[];
  output_dir: string;
  models_dir?: string;
  enable_diagnostic_logs?: boolean;
  ui_preferences: UiPreferences;
}

export interface ConfigPatch {
  language?: LanguageCode;
  output_dir?: string;
  onboarding_completed?: boolean;
  active_backend?: string;
  enable_diagnostic_logs?: boolean;
  ui_preferences?: Partial<UiPreferences>;
}

export interface ModeTaskModel {
  id: string;
  name: string;
  size_bytes: number;
}

export interface ModeSummary {
  mode: ModeId;
  status: ModeStatus;
  is_active: boolean;
  is_installed: boolean;
  disk_bytes: number;
  expected_bytes: number;
  missing_assets: string[];
  tasks: Partial<Record<TaskType, ModeTaskModel[]>>;
}

export interface CatalogResponse {
  manifest_version: string;
  modes: ModeSummary[];
  models: Array<Record<string, unknown>>;
}

export interface DownloadPlan {
  mode: ModeId;
  assets_to_download: Array<{
    model_id: string;
    filename: string;
    size_bytes: number;
  }>;
  skipped_model_ids: string[];
  total_bytes: number;
  required_bytes: number;
  disk_free_bytes: number;
  sufficient_space: boolean;
}

export interface AudioRecord {
  audio_id: string;
  filename: string;
  duration_sec: number;
  sample_rate: number;
  channels: number;
  mime_type: string;
  bit_depth?: number | null;
  bitrate_kbps?: number | null;
  peaks: number[];
}

export interface JobTrackResult {
  stem: string;
  audio_id?: string;
  filename?: string;
  file_path: string;
  duration_sec?: number;
  sample_rate?: number;
  channels?: number;
  mime_type?: string;
  bit_depth?: number | null;
  bitrate_kbps?: number | null;
  peaks?: number[];
}

export interface JobRecord {
  job_id: string;
  task: TaskType;
  mode: ModeId;
  status: "pending" | "running" | "cancelling" | "completed" | "cancelled" | "failed";
  progress: number;
  stage: string;
  output_dir?: string;
  tracks?: JobTrackResult[];
  error?: ApiErrorPayload;
}

export function getSessionToken(): string {
  if (typeof window === "undefined") return "";
  if (window.__ALCHEMIX_TOKEN__) {
    return window.__ALCHEMIX_TOKEN__;
  }
  const params = new URLSearchParams(window.location.search);
  const queryToken = params.get("token");
  if (queryToken) {
    window.__ALCHEMIX_TOKEN__ = queryToken;
    return queryToken;
  }
  return "";
}

export function buildAuthHeaders(extra?: Record<string, string>): Record<string, string> {
  const token = getSessionToken();
  const headers: Record<string, string> = { ...extra };
  if (token) {
    headers["X-Session-Token"] = token;
  }
  return headers;
}

function normalizeErrorPayload(raw: unknown, fallbackCode = "ERR_INTERNAL"): ApiErrorPayload {
  if (raw && typeof raw === "object") {
    const record = raw as Record<string, unknown>;
    const source =
      record.detail && typeof record.detail === "object"
        ? (record.detail as Record<string, unknown>)
        : record;
    if (typeof source.error_code === "string") {
      return {
        error_code: source.error_code,
        i18n_key:
          typeof source.i18n_key === "string"
            ? source.i18n_key
            : `errors.${source.error_code.toLowerCase()}`,
        details:
          source.details && typeof source.details === "object"
            ? (source.details as Record<string, unknown>)
            : {},
      };
    }
    if (typeof record.detail === "string") {
      return {
        error_code: fallbackCode,
        i18n_key: "errors.internal",
        details: { message: record.detail },
      };
    }
  }
  return {
    error_code: fallbackCode,
    i18n_key: "errors.internal",
    details: {},
  };
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = buildAuthHeaders(
    init.body !== undefined ? { "Content-Type": "application/json" } : undefined,
  );
  const resp = await fetch(path, {
    ...init,
    headers: {
      ...headers,
      ...(init.headers as Record<string, string> | undefined),
    },
  });

  if (resp.status === 204) {
    return undefined as T;
  }

  let jsonBody: unknown = null;
  const contentType = resp.headers.get("content-type") ?? "";
  if (contentType.includes("application/json")) {
    jsonBody = await resp.json();
  } else {
    const text = await resp.text();
    jsonBody = text ? { detail: text } : null;
  }

  if (!resp.ok) {
    throw new ApiRequestError(resp.status, normalizeErrorPayload(jsonBody));
  }

  return jsonBody as T;
}

export const api = {
  getHardware(): Promise<HardwareProfile> {
    return request<HardwareProfile>("/api/v1/system/hardware");
  },

  getPlatform(): Promise<PlatformInfo> {
    return request<PlatformInfo>("/api/v1/system/platform");
  },

  openAppsSettings(): Promise<{ ok: boolean; supported: boolean; reason?: string }> {
    return request<{ ok: boolean; supported: boolean; reason?: string }>(
      "/api/v1/system/open-apps-settings",
      { method: "POST" },
    );
  },

  getConfig(): Promise<AppConfig> {
    return request<AppConfig>("/api/v1/system/config");
  },

  patchConfig(patch: ConfigPatch): Promise<AppConfig> {
    return request<AppConfig>("/api/v1/system/config", {
      method: "PATCH",
      body: JSON.stringify(patch),
    });
  },

  selectFolder(): Promise<{ path: string | null }> {
    return request<{ path: string | null }>("/api/v1/system/select-folder", {
      method: "POST",
    });
  },

  selectAudioFile(): Promise<{ path: string | null; supported?: boolean }> {
    return request<{ path: string | null; supported?: boolean }>(
      "/api/v1/system/select-audio-file",
      { method: "POST" },
    );
  },

  openFolder(path: string): Promise<void> {
    return request<void>("/api/v1/system/open-folder", {
      method: "POST",
      body: JSON.stringify({ path }),
    });
  },

  openLogsFolder(): Promise<{ ok: boolean; path: string }> {
    return request<{ ok: boolean; path: string }>("/api/v1/system/logs/open-folder", {
      method: "POST",
    });
  },

  logClientError(payload: { message: string; source?: string; stack?: string }): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>("/api/v1/system/logs/client-error", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getWindowState(): Promise<{ is_maximized: boolean; native_drag?: boolean }> {
    return request<{ is_maximized: boolean; native_drag?: boolean }>(
      "/api/v1/system/window/state",
    );
  },

  startWindowDrag(): Promise<{ ok: boolean; supported: boolean }> {
    return request<{ ok: boolean; supported: boolean }>(
      "/api/v1/system/window/start-drag",
      { method: "POST" },
    );
  },

  startWindowResize(edge: ResizeEdge): Promise<{ ok: boolean; supported?: boolean }> {
    return request<{ ok: boolean; supported?: boolean }>(
      "/api/v1/system/window/start-resize",
      {
        method: "POST",
        body: JSON.stringify({ edge }),
      },
    );
  },

  setWindowMinSize(
    minWidth: number,
    minHeight = 560,
  ): Promise<{ ok: boolean; supported?: boolean }> {
    return request<{ ok: boolean; supported?: boolean }>(
      "/api/v1/system/window/min-size",
      {
        method: "POST",
        body: JSON.stringify({
          min_width: Math.round(minWidth),
          min_height: Math.round(minHeight),
        }),
      },
    );
  },

  minimizeWindow(): Promise<{ ok: boolean; is_maximized: boolean }> {
    return request<{ ok: boolean; is_maximized: boolean }>(
      "/api/v1/system/window/minimize",
      { method: "POST" },
    );
  },

  toggleMaximizeWindow(): Promise<{ ok: boolean; is_maximized: boolean }> {
    return request<{ ok: boolean; is_maximized: boolean }>(
      "/api/v1/system/window/toggle-maximize",
      { method: "POST" },
    );
  },

  closeWindow(): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>("/api/v1/system/window/close", {
      method: "POST",
    });
  },

  uninstallApp(): Promise<{ ok: boolean; supported: boolean; reason?: string }> {
    return request<{ ok: boolean; supported: boolean; reason?: string }>(
      "/api/v1/system/uninstall",
      { method: "POST" },
    );
  },

  getCatalog(): Promise<CatalogResponse> {
    return request<CatalogResponse>("/api/v1/models/catalog");
  },

  planDownload(mode: ModeId): Promise<DownloadPlan> {
    return request<DownloadPlan>("/api/v1/models/plan", {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
  },

  startDownload(mode: ModeId): Promise<{ download_id: string }> {
    return request<{ download_id: string }>("/api/v1/models/download", {
      method: "POST",
      body: JSON.stringify({ mode }),
    });
  },

  cancelDownload(downloadId: string): Promise<{ status: string }> {
    return request<{ status: string }>(
      `/api/v1/models/download/${encodeURIComponent(downloadId)}/cancel`,
      { method: "POST" },
    );
  },

  activateMode(modeId: ModeId): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>(
      `/api/v1/modes/${encodeURIComponent(modeId)}/activate`,
      { method: "POST" },
    );
  },

  repairMode(modeId: ModeId): Promise<{ download_id: string; missing_assets: string[] }> {
    return request<{ download_id: string; missing_assets: string[] }>(
      `/api/v1/modes/${encodeURIComponent(modeId)}/repair`,
      { method: "POST" },
    );
  },

  deleteMode(modeId: ModeId): Promise<Record<string, unknown>> {
    return request<Record<string, unknown>>(
      `/api/v1/modes/${encodeURIComponent(modeId)}`,
      { method: "DELETE" },
    );
  },

  loadAudio(filePath: string): Promise<AudioRecord> {
    return request<AudioRecord>("/api/v1/audio/load", {
      method: "POST",
      body: JSON.stringify({ file_path: filePath }),
    });
  },

  async uploadAudio(file: File): Promise<AudioRecord> {
    const token = getSessionToken();
    const headers: Record<string, string> = {
      "Content-Type": file.type || "application/octet-stream",
      "X-Filename": encodeURIComponent(file.name),
    };
    if (token) {
      headers["X-Session-Token"] = token;
    }
    const resp = await fetch("/api/v1/audio/upload", {
      method: "POST",
      headers,
      body: file,
    });
    if (!resp.ok) {
      let payload: ApiErrorPayload;
      try {
        payload = (await resp.json()) as ApiErrorPayload;
      } catch {
        payload = {
          error_code: "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT",
          i18n_key: "errors.audio_unsupported_or_corrupt",
          details: { filename: file.name, status: resp.status },
        };
      }
      throw new ApiRequestError(resp.status, payload);
    }
    return (await resp.json()) as AudioRecord;
  },

  async getPeaks(
    audioId: string,
  ): Promise<{ audio_id: string; peaks: number[]; duration_sec: number }> {
    const raw = await request<{
      audio_id?: string;
      peaks?: number[];
      points?: number[];
      duration_sec: number;
    }>(`/api/v1/audio/${encodeURIComponent(audioId)}/peaks`);
    return {
      audio_id: raw.audio_id ?? audioId,
      peaks: raw.points ?? raw.peaks ?? [],
      duration_sec: raw.duration_sec,
    };
  },

  audioStreamUrl(audioId: string): string {
    return `/api/v1/audio/${encodeURIComponent(audioId)}/stream`;
  },

  createJob(audioId: string, task: TaskType): Promise<{ job_id: string; status: string }> {
    return request<{ job_id: string; status: string }>("/api/v1/jobs", {
      method: "POST",
      body: JSON.stringify({ audio_id: audioId, task }),
    });
  },

  getJob(jobId: string): Promise<JobRecord> {
    return request<JobRecord>(`/api/v1/jobs/${encodeURIComponent(jobId)}`);
  },

  cancelJob(jobId: string): Promise<{ status: string }> {
    return request<{ status: string }>(
      `/api/v1/jobs/${encodeURIComponent(jobId)}/cancel`,
      { method: "POST" },
    );
  },
};

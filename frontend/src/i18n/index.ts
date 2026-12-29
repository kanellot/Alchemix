/**
 * Internationalization loader enforcing DOC-DEV-UI rules:
 * - Mandatory selector order: CAT | ES | EN
 * - Default / fallback language on first launch: "en" (OS auto-detected by backend)
 */

import catDict from "./cat.json";
import enDict from "./en.json";
import esDict from "./es.json";

export type LanguageCode = "cat" | "es" | "en";

export const DEFAULT_LANGUAGE: LanguageCode = "en";

/** Mandatory display order in every language selector (DOC-DEV-UI rule 2). */
export const LANGUAGE_ORDER: readonly LanguageCode[] = ["cat", "es", "en"] as const;

export const LANGUAGE_LABELS: Record<LanguageCode, { short: string; native: string; htmlLang: string }> = {
  cat: { short: "CAT", native: "Català", htmlLang: "ca" },
  es: { short: "ES", native: "Español", htmlLang: "es" },
  en: { short: "EN", native: "English", htmlLang: "en" },
};

type DictNode = string | { [key: string]: DictNode };

const DICTS: Record<LanguageCode, DictNode> = {
  cat: catDict as DictNode,
  es: esDict as DictNode,
  en: enDict as DictNode,
};

let currentLang: LanguageCode = DEFAULT_LANGUAGE;
const listeners = new Set<(lang: LanguageCode) => void>();

const POSIX_LOCALE_SENTINELS = new Set(["c", "posix"]);

function matchSupportedLanguage(raw: string): LanguageCode | null {
  const cleaned = raw.trim().toLowerCase();
  if (!cleaned) return null;
  const base = (cleaned.split(".")[0] ?? "").split("@")[0]?.trim() ?? "";
  if (!base || POSIX_LOCALE_SENTINELS.has(base)) return null;
  const subtag = (base.replace(/_/g, "-").split("-")[0] ?? "").trim();
  if (!subtag || POSIX_LOCALE_SENTINELS.has(subtag)) return null;
  if (subtag === "cat" || subtag === "ca") return "cat";
  if (subtag === "es") return "es";
  if (subtag === "en") return "en";
  return null;
}

export function normalizeLanguage(raw: string | null | undefined): LanguageCode {
  if (!raw) return DEFAULT_LANGUAGE;
  for (const part of raw.split(":")) {
    const matched = matchSupportedLanguage(part);
    if (matched !== null) return matched;
  }
  return DEFAULT_LANGUAGE;
}

export function getLanguage(): LanguageCode {
  return currentLang;
}

export function setLanguage(lang: LanguageCode): void {
  const valid = normalizeLanguage(lang);
  currentLang = valid;
  if (typeof document !== "undefined") {
    document.documentElement.lang = LANGUAGE_LABELS[valid].htmlLang;
  }
  for (const listener of listeners) {
    listener(valid);
  }
}

export function onLanguageChange(listener: (lang: LanguageCode) => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function lookupPath(dict: DictNode, key: string): string | null {
  const parts = key.split(".");
  let cursor: DictNode | undefined = dict;
  for (const part of parts) {
    if (cursor === undefined || typeof cursor === "string") {
      return null;
    }
    cursor = cursor[part];
  }
  return typeof cursor === "string" ? cursor : null;
}

export function t(key: string, params?: Record<string, string | number>): string {
  const raw = lookupPath(DICTS[currentLang], key) ?? lookupPath(DICTS.en, key) ?? key;
  if (!params) return raw;
  return raw.replace(/\{(\w+)\}/g, (match, token: string) => {
    const val = params[token];
    return val !== undefined ? String(val) : match;
  });
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return "0 MB";
  const gb = bytes / 1024 ** 3;
  if (gb >= 1) {
    return `${gb.toFixed(gb >= 10 ? 1 : 2)} GB`;
  }
  const mb = bytes / 1024 ** 2;
  if (mb >= 1) {
    return `${mb >= 100 ? Math.round(mb) : mb.toFixed(1)} MB`;
  }
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export function formatSpeed(bps: number): string {
  if (!Number.isFinite(bps) || bps <= 0) return "0 MB/s";
  const mbps = bps / 1024 ** 2;
  if (mbps >= 1) return `${mbps.toFixed(1)} MB/s`;
  return `${Math.max(1, Math.round(bps / 1024))} KB/s`;
}

export function formatDuration(seconds: number): string {
  const safe = Math.max(0, Math.floor(Number.isFinite(seconds) ? seconds : 0));
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

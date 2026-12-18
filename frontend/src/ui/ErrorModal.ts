/**
 * ErrorModal — View 07 (DOC-DEV-UI v0.1.1 Rule 8).
 * Unified aged-parchment alert template covering all 4 primary variants:
 * 1. Insufficient disk space (`ERR_INSUFFICIENT_DISK_SPACE`)
 * 2. No internet connection (`ERR_NO_INTERNET`)
 * 3. Invalid / corrupt audio file (`ERR_AUDIO_UNSUPPORTED_OR_CORRUPT`)
 * 4. Asset unreachable by URL / SHA-256 mismatch (`ERR_ASSET_UNREACHABLE` / `ERR_CHECKSUM_MISMATCH`)
 * Plus clean handling for any other typed backend error code.
 */

import type { ApiErrorPayload } from "../api/client";
import type { AudioTransportCoordinator } from "../audio/coordinator";
import { formatBytes, t } from "../i18n";
import { ICONS, escapeHtml } from "./icons";

export interface ErrorModalAction {
  label: string;
  onClick: () => void;
  primary?: boolean;
}

export interface ErrorModalProps {
  coordinator: AudioTransportCoordinator;
  error: ApiErrorPayload;
  onClose: () => void;
  onManageStorage?: () => void;
  onRetry?: () => void;
  onChooseAnotherFile?: () => void;
  onRepairMode?: () => void;
}

function getInkIcon(code: string): string {
  switch (code) {
    case "ERR_INSUFFICIENT_DISK_SPACE":
      return ICONS.errorDiskInk;
    case "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT":
      return ICONS.errorFileInk;
    case "ERR_CHECKSUM_MISMATCH":
      return ICONS.errorHashInk;
    default:
      return ICONS.errorWarnInk;
  }
}

function buildCopy(error: ApiErrorPayload): { title: string; body: string; detailLine: string | null } {
  const d = error.details ?? {};
  const requiredRaw = typeof d.required_bytes === "number" ? formatBytes(d.required_bytes) : String(d.required ?? "—");
  const availableRaw =
    typeof d.available_bytes === "number"
      ? formatBytes(d.available_bytes)
      : typeof d.disk_free_bytes === "number"
        ? formatBytes(d.disk_free_bytes)
        : String(d.available ?? "—");
  const fileRaw = String(d.filename ?? d.file_path ?? d.model_id ?? "—");
  const msgRaw = String(d.message ?? error.error_code);

  const keyBase =
    error.error_code === "ERR_INSUFFICIENT_DISK_SPACE"
      ? "errors.insufficient_disk_space"
      : error.error_code === "ERR_NO_INTERNET"
        ? "errors.no_internet"
        : error.error_code === "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT"
          ? "errors.audio_unsupported_or_corrupt"
          : error.error_code === "ERR_ASSET_UNREACHABLE"
            ? "errors.asset_unreachable"
            : error.error_code === "ERR_CHECKSUM_MISMATCH"
              ? "errors.checksum_mismatch"
              : error.error_code === "ERR_NO_MODE_INSTALLED"
                ? "errors.no_mode_installed"
                : error.error_code === "ERR_MODE_INCOMPLETE"
                  ? "errors.mode_incomplete"
                  : error.error_code === "ERR_INFERENCE_OOM"
                    ? "errors.inference_oom"
                    : error.error_code === "ERR_UNAUTHORIZED"
                      ? "errors.unauthorized"
                      : error.error_code === "ERR_INVALID_CONFIG"
                        ? "errors.invalid_config"
                        : "errors.internal";

  const title = t(`${keyBase}.title`);
  const body = t(`${keyBase}.body`, {
    required: requiredRaw,
    available: availableRaw,
    file: fileRaw,
    message: msgRaw,
  });

  let detailLine: string | null = null;
  if (error.error_code === "ERR_ASSET_UNREACHABLE" && typeof d.url === "string" && d.url) {
    detailLine = `${error.error_code} · ${d.url}`;
  } else if (error.error_code === "ERR_CHECKSUM_MISMATCH") {
    const expected = typeof d.expected_sha256 === "string" ? d.expected_sha256.slice(0, 16) : "";
    detailLine = expected ? `${error.error_code} · SHA-256 ${expected}…` : error.error_code;
  } else if (error.error_code && error.error_code !== "ERR_INTERNAL") {
    detailLine = error.error_code;
  }

  return { title, body, detailLine };
}

export function renderErrorModal(props: ErrorModalProps): HTMLElement {
  props.coordinator.stopAll();

  const backdrop = document.createElement("div");
  backdrop.className = "bg2-modal-backdrop";

  const { title, body, detailLine } = buildCopy(props.error);
  const iconSvg = getInkIcon(props.error.error_code);
  const iconColor = props.error.error_code === "ERR_NO_INTERNET" ? "#692c08" : "#73170b";

  const actions: ErrorModalAction[] = [];
  if (props.error.error_code === "ERR_INSUFFICIENT_DISK_SPACE" && props.onManageStorage) {
    actions.push({ label: t("common.close"), onClick: props.onClose });
    actions.push({ label: t("errors.manageStorage"), onClick: props.onManageStorage, primary: true });
  } else if (
    (props.error.error_code === "ERR_NO_INTERNET" ||
      props.error.error_code === "ERR_ASSET_UNREACHABLE" ||
      props.error.error_code === "ERR_CHECKSUM_MISMATCH") &&
    props.onRetry
  ) {
    actions.push({ label: t("common.close"), onClick: props.onClose });
    actions.push({ label: t("common.retry"), onClick: props.onRetry, primary: true });
  } else if (props.error.error_code === "ERR_AUDIO_UNSUPPORTED_OR_CORRUPT" && props.onChooseAnotherFile) {
    actions.push({ label: t("common.close"), onClick: props.onClose });
    actions.push({ label: t("errors.chooseAnotherFile"), onClick: props.onChooseAnotherFile, primary: true });
  } else if (props.error.error_code === "ERR_MODE_INCOMPLETE" && props.onRepairMode) {
    actions.push({ label: t("common.close"), onClick: props.onClose });
    actions.push({ label: t("errors.repairMode"), onClick: props.onRepairMode, primary: true });
  } else if (props.error.error_code === "ERR_NO_MODE_INSTALLED" && props.onManageStorage) {
    actions.push({ label: t("common.close"), onClick: props.onClose });
    actions.push({ label: t("errors.openModes"), onClick: props.onManageStorage, primary: true });
  } else {
    actions.push({ label: t("common.close"), onClick: props.onClose, primary: true });
  }

  const actionsHtml = actions
    .map(
      (action, idx) =>
        `<button class="${action.primary ? "bg2-btn-ornate compact" : "bg2-btn bg2-gold-btn"}" type="button" data-action-idx="${idx}"><span>${escapeHtml(action.label)}</span></button>`,
    )
    .join("");

  backdrop.innerHTML = `
    <section class="bg2-modal-slab" role="alertdialog" aria-modal="true" aria-labelledby="bg2-err-title" style="width:520px;max-width:95vw;">
      <div class="bg2-modal-header" style="margin-bottom:12px;">
        <span class="bg2-inset-box" style="font-size:11.5px;">${escapeHtml(t("errors.kicker"))}</span>
        <button class="bg2-medallion-btn close-sm bg2-gold-btn" type="button" data-close aria-label="${escapeHtml(t("common.close"))}">
          ${ICONS.close}
        </button>
      </div>

      <div class="bg2-parchment-card bg2-parchment-norod is-static">
        <div class="bg2-parchment-content">
          <div style="display:flex;align-items:center;gap:10px;margin-bottom:10px;">
            <span class="bg2-quill-drawing" style="color:${iconColor};">${iconSvg}</span>
            <div style="flex:1;height:1.4px;background:linear-gradient(90deg, rgba(115,23,11,0.55), transparent);"></div>
          </div>
          <h2 id="bg2-err-title" class="bg2-parchment-title" style="font-size:16px;margin-bottom:8px;">${escapeHtml(title)}</h2>
          <p class="bg2-parchment-desc">${escapeHtml(body)}</p>
          ${detailLine ? `<div class="bg2-error-detail-line">${escapeHtml(detailLine)}</div>` : ""}
        </div>
      </div>

      <div class="bg2-modal-footer">
        ${actionsHtml}
      </div>
    </section>
  `;

  backdrop.querySelector<HTMLButtonElement>("[data-close]")?.addEventListener("click", () => {
    props.coordinator.stopAll();
    props.onClose();
  });

  backdrop.querySelectorAll<HTMLButtonElement>("[data-action-idx]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.actionIdx);
      const action = actions[idx];
      if (!action) return;
      props.coordinator.stopAll();
      action.onClick();
    });
  });

  return backdrop;
}

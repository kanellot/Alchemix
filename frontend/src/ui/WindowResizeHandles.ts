/**
 * Invisible frameless window resize handles (E15.2).
 * Uses a single delegated mousedown listener and toggles visibility in-place
 * without rebuilding DOM or touching WebGL/GPU when idle.
 */

import type { ResizeEdge } from "../api/client";

const RESIZE_EDGES: readonly ResizeEdge[] = [
  "top",
  "bottom",
  "left",
  "right",
  "top-left",
  "top-right",
  "bottom-left",
  "bottom-right",
];

export interface WindowResizeHandlesHandle {
  element: HTMLElement;
  setActive: (active: boolean) => void;
}

export interface WindowResizeHandlesOptions {
  onResizeStart: (edge: ResizeEdge) => void;
}

export function createWindowResizeHandles(
  opts: WindowResizeHandlesOptions,
): WindowResizeHandlesHandle {
  const wrapper = document.createElement("div");
  wrapper.className = "bg2-resize-handles";
  wrapper.setAttribute("aria-hidden", "true");

  for (const edge of RESIZE_EDGES) {
    const handle = document.createElement("div");
    handle.className = `bg2-resize-handle bg2-resize-${edge}`;
    handle.dataset.resizeEdge = edge;
    wrapper.appendChild(handle);
  }

  wrapper.addEventListener("mousedown", (ev) => {
    if (ev.button !== 0) return;
    const target = ev.target instanceof Element ? ev.target : null;
    const handle = target?.closest<HTMLElement>("[data-resize-edge]");
    const edge = handle?.dataset.resizeEdge as ResizeEdge | undefined;
    if (!edge) return;
    ev.preventDefault();
    ev.stopPropagation();
    opts.onResizeStart(edge);
  });

  let isActive = false;

  return {
    element: wrapper,
    setActive(active: boolean): void {
      if (isActive === active) return;
      isActive = active;
      wrapper.classList.toggle("is-active", active);
    },
  };
}

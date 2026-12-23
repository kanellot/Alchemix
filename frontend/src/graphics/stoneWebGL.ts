/**
 * Event-driven 3-Pass WebGL Carved Stone Engine (late-90s RPG aesthetic).
 * Port of `pruebas de diseño UI/bg2-svg-defs.js` using canonical GLSL shaders
 * from `ui_graphics/shaders/`.
 *
 * Performance & GPU discipline:
 * - ZERO `requestAnimationFrame` idle loop — 0% GPU in idle.
 * - Renders 1 single frame on: mount, view/modal refresh, pointer down/up/leave/cancel
 *   on carved stone buttons, debounced window/ResizeObserver resize, and font load.
 * - Scrollable stem lists use a dedicated inner scoped stone surface
 *   (`[data-stem-stone-surface]`) so the carved slab moves rigidly via browser
 *   compositing with ZERO WebGL re-renders during scroll.
 * - Renders at `window.devicePixelRatio` (clamped to [1, 2] and GPU max texture size)
 *   so 720p, 1080p, 1440p, and 4K TV displays look razor-sharp with zero tiling.
 * - Automatic CSS fallback (`bg2-webgl-fallback`) when WebGL is unavailable.
 */

import LIGHT_FRAG from "../../../ui_graphics/shaders/stone_lighting_pass.glsl?raw";
import ROCK_FRAG from "../../../ui_graphics/shaders/stone_rock_pass.glsl?raw";
import UI_ELEM_FRAG from "../../../ui_graphics/shaders/stone_sculpt_pass.glsl?raw";

const TYPE_TOPBAR = 1.0;
const TYPE_PANEL = 2.0;
const TYPE_RECESSED = 3.0;
const TYPE_BTN = 4.0;
const TYPE_BTN_ORNATE = 5.0;
const TYPE_PLAQUE_STONE = 6.0;
const TYPE_MEDALLION = 7.0;
const TYPE_GROOVE = 8.0;
const TYPE_INSET_BOX = 9.0;
const TYPE_STAT_CELL = 10.0;
const TYPE_SUNKEN_STONE = 11.0;

const FS_QUAD_VERT = `
  attribute vec2 a_pos;
  void main() {
    gl_Position = vec4(a_pos, 0.0, 1.0);
  }
`;

const UI_ELEM_VERT = `
  attribute vec2 a_unit;
  uniform vec2 u_res;
  uniform vec4 u_rect;
  void main() {
    vec2 cssPos = u_rect.xy + a_unit * u_rect.zw;
    vec2 clip = vec2(
      (cssPos.x / u_res.x) * 2.0 - 1.0,
      1.0 - (cssPos.y / u_res.y) * 2.0
    );
    gl_Position = vec4(clip, 0.0, 1.0);
  }
`;

const TRACKED_SELECTOR = [
  ".bg2-topbar",
  ".bg2-footer-bar",
  ".bg2-stone-panel",
  ".bg2-stone-sunken",
  ".bg2-stone-recessed",
  ".bg2-plaque-stone",
  ".bg2-inset-box",
  ".bg2-stat-cell",
  ".bg2-btn",
  ".bg2-btn-ornate",
  ".bg2-medallion-btn",
  "[data-bg2-btn]",
  ".bg2-slider",
].join(",");

const RESIZE_DEBOUNCE_MS = 120;

interface FboTarget {
  fbo: WebGLFramebuffer;
  tex: WebGLTexture;
  w: number;
  h: number;
}

interface ElemState {
  press: number;
  seed: number;
}

export interface StoneSurfaceHandle {
  renderNow: () => void;
  requestRender: () => void;
  syncElements: () => void;
  destroy: () => void;
}

function getElemType(el: HTMLElement): number {
  if (el.classList.contains("bg2-topbar") || el.classList.contains("bg2-footer-bar")) {
    return TYPE_TOPBAR;
  }
  if (el.classList.contains("bg2-stone-panel")) return TYPE_PANEL;
  if (el.classList.contains("bg2-stone-sunken")) return TYPE_SUNKEN_STONE;
  if (el.classList.contains("bg2-stone-recessed")) return TYPE_RECESSED;
  if (el.classList.contains("bg2-btn-ornate")) return TYPE_BTN_ORNATE;
  if (el.classList.contains("bg2-medallion-btn")) return TYPE_MEDALLION;
  if (el.classList.contains("bg2-plaque-stone")) return TYPE_PLAQUE_STONE;
  if (el.classList.contains("bg2-inset-box")) return TYPE_INSET_BOX;
  if (el.classList.contains("bg2-stat-cell")) return TYPE_STAT_CELL;
  if (el.classList.contains("bg2-slider")) return TYPE_GROOVE;
  if (el.classList.contains("bg2-btn") || el.hasAttribute("data-bg2-btn")) return TYPE_BTN;
  return 0;
}

function createFbo(gl: WebGLRenderingContext, w: number, h: number): FboTarget | null {
  const tex = gl.createTexture();
  const fbo = gl.createFramebuffer();
  if (!tex || !fbo) {
    if (tex) gl.deleteTexture(tex);
    if (fbo) gl.deleteFramebuffer(fbo);
    return null;
  }
  gl.bindTexture(gl.TEXTURE_2D, tex);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);

  gl.bindFramebuffer(gl.FRAMEBUFFER, fbo);
  gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, tex, 0);
  gl.bindFramebuffer(gl.FRAMEBUFFER, null);
  return { fbo, tex, w, h };
}

function compileShader(
  gl: WebGLRenderingContext,
  type: number,
  source: string,
): WebGLShader | null {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
    console.error("Alchemix WebGL shader compile error:", gl.getShaderInfoLog(shader));
    gl.deleteShader(shader);
    return null;
  }
  return shader;
}

function buildProgram(
  gl: WebGLRenderingContext,
  vsSrc: string,
  fsSrc: string,
): WebGLProgram | null {
  const vs = compileShader(gl, gl.VERTEX_SHADER, vsSrc);
  const fs = compileShader(gl, gl.FRAGMENT_SHADER, fsSrc);
  if (!vs || !fs) {
    if (vs) gl.deleteShader(vs);
    if (fs) gl.deleteShader(fs);
    return null;
  }
  const prog = gl.createProgram();
  if (!prog) {
    gl.deleteShader(vs);
    gl.deleteShader(fs);
    return null;
  }
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  gl.deleteShader(vs);
  gl.deleteShader(fs);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    console.error("Alchemix WebGL program link error:", gl.getProgramInfoLog(prog));
    gl.deleteProgram(prog);
    return null;
  }
  return prog;
}

function isScrollContainer(el: HTMLElement): boolean {
  const style = window.getComputedStyle(el);
  const oy = style.overflowY;
  const ox = style.overflowX;
  return (
    oy === "auto" ||
    oy === "scroll" ||
    oy === "overlay" ||
    ox === "auto" ||
    ox === "scroll" ||
    ox === "overlay"
  );
}

function getScrollableAncestors(el: HTMLElement, boundary: HTMLElement): HTMLElement[] {
  const result: HTMLElement[] = [];
  let cur = el.parentElement;
  while (cur && cur !== boundary && cur !== document.body && cur !== document.documentElement) {
    if (isScrollContainer(cur)) {
      result.push(cur);
    }
    cur = cur.parentElement;
  }
  return result;
}

function createStoneSurface(
  rootEl: HTMLElement,
  isModal: boolean,
  seedOffset: number,
): StoneSurfaceHandle | null {
  const canvas = document.createElement("canvas");
  canvas.className = isModal ? "bg2-modal-gl-canvas" : "bg2-gl-canvas";
  canvas.setAttribute("aria-hidden", "true");
  rootEl.prepend(canvas);

  const ctxOpts: WebGLContextAttributes = {
    alpha: isModal,
    premultipliedAlpha: false,
    antialias: false,
    preserveDrawingBuffer: true,
    powerPreference: "low-power",
  };
  const gl =
    canvas.getContext("webgl", ctxOpts) ||
    (canvas.getContext("experimental-webgl", ctxOpts) as WebGLRenderingContext | null);

  if (!gl) {
    canvas.remove();
    return null;
  }

  const rockProg = buildProgram(gl, FS_QUAD_VERT, ROCK_FRAG);
  const uiProg = buildProgram(gl, UI_ELEM_VERT, UI_ELEM_FRAG);
  const lightProg = buildProgram(gl, FS_QUAD_VERT, LIGHT_FRAG);
  if (!rockProg || !uiProg || !lightProg) {
    if (rockProg) gl.deleteProgram(rockProg);
    if (uiProg) gl.deleteProgram(uiProg);
    if (lightProg) gl.deleteProgram(lightProg);
    canvas.remove();
    return null;
  }

  const fsQuadBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, fsQuadBuf);
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
    gl.STATIC_DRAW,
  );

  const unitQuadBuf = gl.createBuffer();
  gl.bindBuffer(gl.ARRAY_BUFFER, unitQuadBuf);
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([0, 0, 1, 0, 0, 1, 0, 1, 1, 0, 1, 1]),
    gl.STATIC_DRAW,
  );

  const maxTexSize = Math.max(1024, Number(gl.getParameter(gl.MAX_TEXTURE_SIZE)) || 4096);

  // Cache uniform & attribute locations once.
  const rockAPos = gl.getAttribLocation(rockProg, "a_pos");
  const rockURes = gl.getUniformLocation(rockProg, "u_res");
  const rockUDpr = gl.getUniformLocation(rockProg, "u_dpr");
  const rockUSeed = gl.getUniformLocation(rockProg, "u_seedOffset");

  const uiAUnit = gl.getAttribLocation(uiProg, "a_unit");
  const uiURockTex = gl.getUniformLocation(uiProg, "u_rockTex");
  const uiURes = gl.getUniformLocation(uiProg, "u_res");
  const uiUDpr = gl.getUniformLocation(uiProg, "u_dpr");
  const uiURect = gl.getUniformLocation(uiProg, "u_rect");
  const uiUElemRect = gl.getUniformLocation(uiProg, "u_elemRect");
  const uiUElemMeta = gl.getUniformLocation(uiProg, "u_elemMeta");

  const lightAPos = gl.getAttribLocation(lightProg, "a_pos");
  const lightURockTex = gl.getUniformLocation(lightProg, "u_rockTex");
  const lightUUiTex = gl.getUniformLocation(lightProg, "u_uiTex");
  const lightURes = gl.getUniformLocation(lightProg, "u_res");
  const lightUDpr = gl.getUniformLocation(lightProg, "u_dpr");
  const lightUIsModal = gl.getUniformLocation(lightProg, "u_isModal");

  let trackedElements: HTMLElement[] = [];
  const elemState = new WeakMap<HTMLElement, ElemState>();
  const elemClipAncestors = new WeakMap<HTMLElement, HTMLElement[]>();
  const boundCleanups: Array<() => void> = [];

  let rockFbo: FboTarget | null = null;
  let uiFbo: FboTarget | null = null;
  let lastW = 0;
  let lastH = 0;
  let lastDpr = 0;
  let microtaskQueued = false;
  let resizeTimer: number | null = null;
  let destroyed = false;

  const destroyFbo = (target: FboTarget | null): void => {
    if (!target) return;
    gl.deleteFramebuffer(target.fbo);
    gl.deleteTexture(target.tex);
  };

  const clearBindings = (): void => {
    for (const cleanup of boundCleanups) {
      cleanup();
    }
    boundCleanups.length = 0;
  };

  const renderNow = (): void => {
    if (destroyed) return;
    const surfRect = canvas.getBoundingClientRect();
    const cssW = Math.max(1, surfRect.width);
    const cssH = Math.max(1, surfRect.height);

    const rawDpr = Math.min(Math.max(window.devicePixelRatio || 1, 1), 2);
    const maxDim = Math.max(cssW * rawDpr, cssH * rawDpr);
    const scaleClamp = maxDim > maxTexSize ? maxTexSize / maxDim : 1;
    const dpr = Math.max(0.5, rawDpr * scaleClamp);

    const pxW = Math.max(1, Math.round(cssW * dpr));
    const pxH = Math.max(1, Math.round(cssH * dpr));
    const effCssW = pxW / dpr;
    const effCssH = pxH / dpr;
    const resized = pxW !== lastW || pxH !== lastH || Math.abs(dpr - lastDpr) > 0.001;

    if (resized) {
      lastW = pxW;
      lastH = pxH;
      lastDpr = dpr;
      canvas.width = pxW;
      canvas.height = pxH;
      destroyFbo(rockFbo);
      destroyFbo(uiFbo);
      rockFbo = createFbo(gl, pxW, pxH);
      uiFbo = createFbo(gl, pxW, pxH);
      if (!rockFbo || !uiFbo) return;

      // Pass 1: Continuous geological rock height, chip, and albedo map.
      gl.bindFramebuffer(gl.FRAMEBUFFER, rockFbo.fbo);
      gl.viewport(0, 0, pxW, pxH);
      gl.useProgram(rockProg);
      gl.bindBuffer(gl.ARRAY_BUFFER, fsQuadBuf);
      gl.enableVertexAttribArray(rockAPos);
      gl.vertexAttribPointer(rockAPos, 2, gl.FLOAT, false, 0, 0);
      gl.uniform2f(rockURes, effCssW, effCssH);
      gl.uniform1f(rockUDpr, dpr);
      gl.uniform1f(rockUSeed, seedOffset);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    }

    if (!rockFbo || !uiFbo) return;

    // Pass 2: Per-element carved stone sculpting onto the continuous rock slab.
    gl.bindFramebuffer(gl.FRAMEBUFFER, uiFbo.fbo);
    gl.viewport(0, 0, pxW, pxH);
    gl.useProgram(uiProg);
    gl.bindBuffer(gl.ARRAY_BUFFER, unitQuadBuf);
    gl.enableVertexAttribArray(uiAUnit);
    gl.vertexAttribPointer(uiAUnit, 2, gl.FLOAT, false, 0, 0);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, rockFbo.tex);
    gl.uniform1i(uiURockTex, 0);
    gl.uniform2f(uiURes, effCssW, effCssH);
    gl.uniform1f(uiUDpr, dpr);

    // Base slab.
    gl.disable(gl.SCISSOR_TEST);
    let scissorEnabled = false;
    gl.uniform4f(uiURect, 0, 0, effCssW, effCssH);
    gl.uniform4f(uiUElemRect, 0, 0, effCssW, effCssH);
    gl.uniform4f(uiUElemMeta, 0.0, 0.0, isModal ? 1.0 : 0.0, 0.0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);

    for (const el of trackedElements) {
      if (!el.isConnected) continue;
      const elemType = getElemType(el);
      if (!elemType) continue;
      const r = el.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) continue;

      let x = r.left - surfRect.left;
      const yBase = r.top - surfRect.top;
      let y = yBase;
      const w = r.width;
      let h = r.height;

      if (elemType === TYPE_GROOVE) {
        const trackH = 7;
        y = yBase + (h - trackH) * 0.5;
        h = trackH;
      }

      const st = elemState.get(el) ?? { press: 0, seed: 0 };
      const activeToggle = el.classList.contains("active") ? 0.85 : 0.0;
      const pressVal = Math.max(st.press, activeToggle);

      const pad = elemType === TYPE_BTN_ORNATE ? 26 : 12;
      const ancestors = elemClipAncestors.get(el);
      if (ancestors && ancestors.length > 0) {
        let clipLeft = 0;
        let clipTop = 0;
        let clipRight = effCssW;
        let clipBottom = effCssH;
        for (const anc of ancestors) {
          if (!anc.isConnected) continue;
          const ar = anc.getBoundingClientRect();
          const aLeft = ar.left + anc.clientLeft - surfRect.left;
          const aTop = ar.top + anc.clientTop - surfRect.top;
          const aRight = aLeft + anc.clientWidth;
          const aBottom = aTop + anc.clientHeight;
          clipLeft = Math.max(clipLeft, aLeft);
          clipTop = Math.max(clipTop, aTop);
          clipRight = Math.min(clipRight, aRight);
          clipBottom = Math.min(clipBottom, aBottom);
        }
        if (
          clipRight <= clipLeft ||
          clipBottom <= clipTop ||
          x + w + pad <= clipLeft ||
          x - pad >= clipRight ||
          y + h + pad <= clipTop ||
          y - pad >= clipBottom
        ) {
          continue;
        }
        const sx = Math.max(0, Math.floor(clipLeft * dpr));
        const sxEnd = Math.min(pxW, Math.ceil(clipRight * dpr));
        const syTop = Math.max(0, Math.floor(clipTop * dpr));
        const syBot = Math.min(pxH, Math.ceil(clipBottom * dpr));
        const sw = sxEnd - sx;
        const sh = syBot - syTop;
        if (sw <= 0 || sh <= 0) continue;
        if (!scissorEnabled) {
          gl.enable(gl.SCISSOR_TEST);
          scissorEnabled = true;
        }
        // WebGL scissor origin is bottom-left.
        gl.scissor(sx, pxH - syBot, sw, sh);
      } else if (scissorEnabled) {
        gl.disable(gl.SCISSOR_TEST);
        scissorEnabled = false;
      }

      gl.uniform4f(uiURect, x - pad, y - pad, w + pad * 2, h + pad * 2);
      gl.uniform4f(uiUElemRect, x, y, w, h);
      gl.uniform4f(uiUElemMeta, elemType, pressVal, isModal ? 1.0 : 0.0, st.seed);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    }

    if (scissorEnabled) {
      gl.disable(gl.SCISSOR_TEST);
    }

    // Pass 3: Directional lighting, self-shadowing, cavity AO & slate albedo composite.
    gl.bindFramebuffer(gl.FRAMEBUFFER, null);
    gl.viewport(0, 0, pxW, pxH);
    if (isModal) {
      gl.clearColor(0, 0, 0, 0);
      gl.clear(gl.COLOR_BUFFER_BIT);
    }
    gl.useProgram(lightProg);
    gl.bindBuffer(gl.ARRAY_BUFFER, fsQuadBuf);
    gl.enableVertexAttribArray(lightAPos);
    gl.vertexAttribPointer(lightAPos, 2, gl.FLOAT, false, 0, 0);

    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, rockFbo.tex);
    gl.uniform1i(lightURockTex, 0);

    gl.activeTexture(gl.TEXTURE1);
    gl.bindTexture(gl.TEXTURE_2D, uiFbo.tex);
    gl.uniform1i(lightUUiTex, 1);

    gl.uniform2f(lightURes, effCssW, effCssH);
    gl.uniform1f(lightUDpr, dpr);
    gl.uniform1f(lightUIsModal, isModal ? 1.0 : 0.0);
    gl.drawArrays(gl.TRIANGLES, 0, 6);
  };

  const requestRender = (): void => {
    if (destroyed || microtaskQueued) return;
    microtaskQueued = true;
    queueMicrotask(() => {
      microtaskQueued = false;
      renderNow();
    });
  };

  const scheduleDebouncedRender = (): void => {
    if (destroyed) return;
    if (resizeTimer !== null) {
      window.clearTimeout(resizeTimer);
    }
    resizeTimer = window.setTimeout(() => {
      resizeTimer = null;
      renderNow();
    }, RESIZE_DEBOUNCE_MS);
  };

  const isScopedSurface = rootEl.hasAttribute("data-stem-stone-surface");

  const syncElements = (): void => {
    clearBindings();
    trackedElements = Array.from(rootEl.querySelectorAll<HTMLElement>(TRACKED_SELECTOR)).filter(
      (el) => {
        if (el.closest(".bg2-modal-layer") && !isModal) return false;
        const closestModal = el.closest(".bg2-modal-slab");
        if (isModal) return closestModal === rootEl;
        if (closestModal) return false;
        const closestSub = el.closest("[data-stem-stone-surface]");
        return isScopedSurface ? closestSub === rootEl : !closestSub;
      },
    );

    trackedElements.forEach((el, idx) => {
      const existing = elemState.get(el);
      if (!existing) {
        elemState.set(el, { press: 0, seed: idx * 7.13 });
      }
      const ancestors = getScrollableAncestors(el, rootEl);
      elemClipAncestors.set(el, ancestors);
      const elemType = getElemType(el);
      if (elemType === TYPE_BTN || elemType === TYPE_BTN_ORNATE || elemType === TYPE_MEDALLION) {
        const setPressed = (val: number): void => {
          const st = elemState.get(el);
          if (!st || st.press === val) return;
          if (val > 0.5 && (el as HTMLButtonElement).disabled) return;
          st.press = val;
          el.classList.toggle("is-pressing", val > 0.5);
          // Exactly 1 single frame on pointer press/release.
          renderNow();
        };
        const onDown = (): void => setPressed(1);
        const onUp = (): void => setPressed(0);
        el.addEventListener("pointerdown", onDown);
        el.addEventListener("pointerup", onUp);
        el.addEventListener("pointerleave", onUp);
        el.addEventListener("pointercancel", onUp);
        boundCleanups.push(() => {
          el.removeEventListener("pointerdown", onDown);
          el.removeEventListener("pointerup", onUp);
          el.removeEventListener("pointerleave", onUp);
          el.removeEventListener("pointercancel", onUp);
        });
      }
    });

    requestRender();
  };

  let prevObsW = 0;
  let prevObsH = 0;
  let resizeObserver: ResizeObserver | null = null;
  if (typeof ResizeObserver !== "undefined") {
    resizeObserver = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (!entry) return;
      const rw = Math.round(entry.contentRect.width);
      const rh = Math.round(entry.contentRect.height);
      if (rw !== prevObsW || rh !== prevObsH) {
        prevObsW = rw;
        prevObsH = rh;
        scheduleDebouncedRender();
      }
    });
    resizeObserver.observe(rootEl);
  }

  const onWindowResize = (): void => {
    scheduleDebouncedRender();
  };
  window.addEventListener("resize", onWindowResize);

  const destroy = (): void => {
    destroyed = true;
    clearBindings();
    window.removeEventListener("resize", onWindowResize);
    if (resizeTimer !== null) {
      window.clearTimeout(resizeTimer);
      resizeTimer = null;
    }
    if (resizeObserver) {
      resizeObserver.disconnect();
      resizeObserver = null;
    }
    destroyFbo(rockFbo);
    destroyFbo(uiFbo);
    rockFbo = null;
    uiFbo = null;
    gl.deleteBuffer(fsQuadBuf);
    gl.deleteBuffer(unitQuadBuf);
    gl.deleteProgram(rockProg);
    gl.deleteProgram(uiProg);
    gl.deleteProgram(lightProg);
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    canvas.remove();
  };

  syncElements();

  return {
    renderNow,
    requestRender,
    syncElements,
    destroy,
  };
}

/**
 * Coordinates the main window WebGL stone surface plus any active modal stone slabs.
 * Falls back cleanly to CSS styling (`bg2-webgl-fallback`) if WebGL is unavailable.
 */
export class StoneWebGLEngine {
  private shellEl: HTMLElement | null = null;
  private mainSurface: StoneSurfaceHandle | null = null;
  private stemSurfaces: StoneSurfaceHandle[] = [];
  private modalSurfaces: StoneSurfaceHandle[] = [];
  private fontsHooked = false;
  private isFallback = false;

  public mountShell(shellEl: HTMLElement): void {
    this.disposeStemSurfaces();
    this.disposeMain();
    this.shellEl = shellEl;
    const surface = createStoneSurface(shellEl, false, 0.0);
    if (!surface) {
      this.enableFallback();
      return;
    }
    this.mainSurface = surface;
    document.documentElement.classList.remove("bg2-webgl-fallback");
    this.isFallback = false;

    if (!this.fontsHooked && document.fonts && document.fonts.ready) {
      this.fontsHooked = true;
      void document.fonts.ready.then(() => {
        this.requestRender();
      });
    }
  }

  public syncMainView(): void {
    if (this.isFallback) return;
    this.disposeStemSurfaces();
    this.mainSurface?.syncElements();
    if (this.shellEl) {
      const stemEls = this.shellEl.querySelectorAll<HTMLElement>("[data-stem-stone-surface]");
      stemEls.forEach((el, idx) => {
        const surface = createStoneSurface(el, false, 4.2 + idx * 1.7);
        if (surface) {
          this.stemSurfaces.push(surface);
        }
      });
    }
  }

  public syncModals(modalLayerEl: HTMLElement): void {
    this.disposeModals();
    if (this.isFallback) return;
    const slabs = modalLayerEl.querySelectorAll<HTMLElement>(".bg2-modal-slab");
    slabs.forEach((slab, idx) => {
      const surface = createStoneSurface(slab, true, 1.0 + idx * 1.7);
      if (surface) {
        this.modalSurfaces.push(surface);
      }
    });
  }

  public requestRender(): void {
    if (this.isFallback) return;
    this.mainSurface?.requestRender();
    for (const s of this.stemSurfaces) {
      s.requestRender();
    }
    for (const s of this.modalSurfaces) {
      s.requestRender();
    }
  }

  public destroy(): void {
    this.disposeModals();
    this.disposeStemSurfaces();
    this.disposeMain();
    this.shellEl = null;
  }

  private enableFallback(): void {
    this.isFallback = true;
    document.documentElement.classList.add("bg2-webgl-fallback");
  }

  private disposeMain(): void {
    if (this.mainSurface) {
      this.mainSurface.destroy();
      this.mainSurface = null;
    }
  }

  private disposeStemSurfaces(): void {
    for (const s of this.stemSurfaces) {
      s.destroy();
    }
    this.stemSurfaces = [];
  }

  private disposeModals(): void {
    for (const s of this.modalSurfaces) {
      s.destroy();
    }
    this.modalSurfaces = [];
  }
}

export const stoneWebGL = new StoneWebGLEngine();

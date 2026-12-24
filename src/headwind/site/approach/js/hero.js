// The compact version of the drawing for the landing page: one desk, one pair of
// rulers. The pooled reading flies first, busy months and then their quiet twin,
// and the weather classes follow, one at a time, for as long as it is on screen.
//
//   import { mountHero } from './approach/js/hero.js';
//   const dispose = mountHero(slotElement, data);   // data: the data.json shape
//
// It writes no words. Whenever another reading takes the desk, the slot dispatches a
// bubbling `headwind:reading` event with `detail: { key, label }` (key is 'pooled' or
// a class key), so the host page can caption it or highlight its own table.
import * as THREE from '../vendor/three.module.js';
import { parseData } from './data.js';
import { makeScale } from './encoding.js';
import { PALETTE, makeScene, rng } from './kit.js';
import { CameraRig, addHills, makeTable } from './world.js';
import { Station } from './station.js';

const AZIMUTH = 0.1;
const ELEVATION = 0.44;
const HOLD = 4; // seconds a finished pair stays before the next one
const FOLD = 0.7; // seconds a pair takes to shrink into the sheet

/**
 * Draws the hero inside `slot` and returns a function that removes it and puts the
 * slot's own content back. The slot keeps its content until a first frame has been
 * drawn, so without WebGL, or after any failure, the static picture simply stays.
 */
export function mountHero(slot, data) {
  try {
    return mount(slot, parseData(data));
  } catch (error) {
    console.warn('Approach hero: keeping the static picture.', error);
    return () => {};
  }
}

function mount(slot, data) {
  const canvas = document.createElement('canvas');
  const context = canvas.getContext('webgl2', { antialias: true, alpha: false });
  if (!context) return () => {};
  canvas.setAttribute('aria-hidden', 'true'); // the page states the numbers as text
  canvas.style.cssText = 'display:block;width:100%;height:100%';

  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const renderer = new THREE.WebGLRenderer({ canvas, context });
  renderer.setPixelRatio(dpr);
  renderer.setClearColor(PALETTE.desk);
  const { scene, shadows } = makeScene(dpr);

  let fallback = null; // the slot's own nodes, once the canvas has replaced them
  let running = false;
  let disposed = false;
  const listeners = new AbortController();
  const observers = [];
  function dispose() {
    if (disposed) return;
    disposed = true;
    running = false;
    listeners.abort();
    observers.forEach((observer) => observer.disconnect());
    if (fallback) slot.replaceChildren(...fallback);
    scene.traverse((node) => {
      if (node.geometry) node.geometry.dispose();
      for (const material of [node.material].flat()) {
        if (!material) continue;
        if (material.map) material.map.dispose();
        material.dispose();
      }
    });
    renderer.dispose();
    if (!context.isContextLost()) renderer.forceContextLoss();
  }

  try {
    const random = rng(20);
    const scale = makeScale(data);
    const readable = (entry) => entry.busy || entry.quiet;
    const cycle = [{ ...data.pooled, key: 'pooled' }, ...data.classes].filter(readable);
    if (!cycle.length) throw new Error('no reading to draw');
    const stations = cycle.map((entry) => {
      const station = new Station({
        entry,
        kind: entry.key,
        title: null,
        origin: new THREE.Vector3(),
        scale,
        azimuth: AZIMUTH,
        shadows,
        random,
      });
      scene.add(station.group);
      return station;
    });
    scene.add(makeTable(-34, 30, -26, 20));
    addHills(scene, shadows, random, -26, 24);

    // --- framing: the pair, whatever the shape of the slot -----------------------
    const rig = new CameraRig();
    const box = stations[0].box(true);
    box.max.z -= 1.4; // no lettering on this sheet
    box.min.z += 1;
    let width = 0;
    let height = 0;
    function resize() {
      const rect = slot.getBoundingClientRect();
      if (!rect.width || !rect.height) return false;
      if (rect.width === width && rect.height === height) return false;
      ({ width, height } = rect);
      renderer.setSize(width, height, false);
      rig.viewport = { width, height };
      return true;
    }

    // --- the programme -------------------------------------------------------------
    let index = 0;
    let clock = 0;
    let held = 0;
    let folding = 0;
    const announce = () => slot.dispatchEvent(new CustomEvent('headwind:reading', {
      bubbles: true,
      detail: { key: cycle[index].key, label: cycle[index].label },
    }));
    function advance(dt) {
      const station = stations[index];
      const { busy, quiet } = station.flights;
      if (folding > 0) {
        folding -= dt;
        if (folding <= 0) {
          station.reset();
          index = (index + 1) % stations.length;
          held = 0;
          stations[index].setPresent(true);
          announce();
        }
        return;
      }
      if (station.presence < 1) return;
      station.startBusy();
      if (!busy || busy.done) station.startQuiet(0.3);
      const landed = (!busy || busy.done) && (!quiet || quiet.done);
      if (landed) held += dt;
      if (held > HOLD && stations.length > 1) {
        folding = FOLD;
        station.setPresent(false);
      }
    }
    function draw(dt) {
      clock += dt;
      if (!still) advance(dt);
      for (const station of stations) station.update(dt, clock, still);
      const stage = { x: 0, y: height * 0.015, width, height: height * 0.97 };
      // A slow sway: enough to feel the depth, too little to blur a tick.
      rig.apply(rig.fit(box, stage, AZIMUTH + (still ? 0 : Math.sin(clock * 0.22) * 0.07), ELEVATION));
      scene.updateMatrixWorld();
      shadows.update();
      renderer.render(scene, rig.camera);
    }

    // --- first frame: a standing pair of rulers, then the slot changes hands --------
    if (!resize()) throw new Error('the slot has no size');
    stations[0].setPresent(true, true);
    if (still) stations[0].finish();
    draw(0);
    if (context.isContextLost() || renderer.info.render.triangles === 0) throw new Error('nothing was drawn');
    fallback = [...slot.childNodes];
    slot.replaceChildren(canvas);
    announce();

    // --- loop: only while the slot is on screen and the tab is visible ---------------
    let onScreen = false;
    let last = 0;
    function frame(now) {
      if (!running) return;
      draw(Math.min(0.05, Math.max(0, (now - last) / 1000)));
      last = now;
      requestAnimationFrame(frame);
    }
    function sync() {
      const wanted = onScreen && !document.hidden && !still && !disposed;
      if (wanted === running) return;
      running = wanted;
      if (!running) return;
      last = performance.now();
      requestAnimationFrame(frame);
    }
    const watcher = new IntersectionObserver((entries) => {
      onScreen = entries.at(-1).isIntersecting;
      sync();
    });
    watcher.observe(slot);
    const sizer = new ResizeObserver(() => {
      if (resize()) draw(0); // setSize clears the canvas, so redraw at once
    });
    sizer.observe(slot);
    observers.push(watcher, sizer);
    document.addEventListener('visibilitychange', sync, { signal: listeners.signal });
    canvas.addEventListener('webglcontextlost', dispose, { signal: listeners.signal });
    return dispose;
  } catch (error) {
    dispose();
    throw error;
  }
}

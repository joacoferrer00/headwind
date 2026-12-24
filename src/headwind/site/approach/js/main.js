// Boot, scroll and render loop. The page starts as static text (index.html); this
// module swaps in the 3D sheet only when WebGL and data.json are both available.
import * as THREE from '../vendor/three.module.js';
import { loadData } from './data.js';
import { WORLD, makeScale } from './encoding.js';
import { PALETTE, makeScene, rng } from './kit.js';
import { CameraRig, addHills, makeLettering, makePencil, makeTable } from './world.js';
import { Station } from './station.js';
import { keyList, makeMissingTag, makeTag, renderActs, renderIndex } from './overlay.js';

const root = document.documentElement;
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;

// Camera angles, [azimuth, elevation]. The weather sheets take turns, so the desk is
// walked round while the reader learns to count laps. The pair is seen square on:
// both rulers stand level, and the higher tag is the larger reading.
const VIEWS = {
  clear: [0.4, 0.5],
  class: [[0.42, 0.46], [-0.36, 0.47], [0.16, 0.42], [0.62, 0.52]],
  pooled: [0.34, 0.5],
  quiet: [0, 0.4],
  end: [0, 0.7],
};

let halt = () => {}; // replaced once the render loop exists

function fallBack(error) {
  halt();
  if (root.classList.contains('gl')) window.scrollTo({ top: 0, behavior: 'instant' });
  root.classList.remove('gl', 'gl-pending');
  const askedForText = /[?&]static\b/.test(location.search);
  document.getElementById('static-why').hidden = askedForText;
  if (error) console.warn('Approach: showing the text version.', error);
}

async function boot() {
  // The inline probe in index.html sets gl-pending when WebGL 2 answers.
  if (!root.classList.contains('gl-pending')) return fallBack();
  const data = await loadData('./data.json');
  const scale = makeScale(data);

  const canvas = document.getElementById('stage');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true });
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  renderer.setPixelRatio(dpr);
  renderer.setClearColor(PALETTE.desk);

  // --- the sheet -----------------------------------------------------------------
  const { scene, shadows } = makeScene(dpr);
  const random = rng(20);
  const entries = [null, ...data.classes, data.pooled];
  const angles = entries.map((entry, i) => {
    if (!entry) return VIEWS.clear;
    return entry === data.pooled ? VIEWS.pooled : VIEWS.class[(i - 1) % VIEWS.class.length];
  });
  const stations = entries.map((entry, i) => {
    const station = new Station({
      entry,
      kind: entry === data.pooled ? 'pooled' : entry && entry.key,
      title: entry ? entry.label : 'Clear weather',
      subtitle: `Sheet ${i + 1}`,
      origin: new THREE.Vector3(i * WORLD.stationGap, 0, 0),
      scale,
      // The pooled ruler is turned for the square view it shares with its twin.
      azimuth: entry === data.pooled ? 0.1 : angles[i][0],
      shadows,
      random,
    });
    scene.add(station.group);
    return station;
  });

  const x0 = -7;
  const x1 = stations.at(-1).origin.x + 7;
  scene.add(makeTable(x0, x1, -25, 14));
  const titleBlock = makeLettering('Headwind: the approach', 'Drawn by the aircraft \u00b7 one lap = one minute', 11);
  titleBlock.position.set(x1 - 6.6, 0.01, 12.4);
  scene.add(titleBlock);
  const pencil = makePencil(15);
  pencil.position.set((x0 + x1) / 2 + 6, 0, 17.4);
  pencil.rotation.y = 0.09;
  scene.add(pencil);
  shadows.add(pencil);
  addHills(scene, shadows, random, x0 + 8, x1 - 7);

  // --- the acts ------------------------------------------------------------------
  const acts = stations.map((station, i) => ({
    id: `sheet-${i + 1}`,
    kind: i === 0 ? 'clear' : station.entry === data.pooled ? 'pooled' : 'class',
    name: station.entry ? station.entry.label : 'Clear weather',
    station,
    entry: station.entry,
  }));
  acts.push(
    { id: `sheet-${acts.length + 1}`, kind: 'quiet', name: data.bands.quiet.label },
    { id: `sheet-${acts.length + 2}`, kind: 'end', name: 'See the evidence' },
  );
  const sections = renderActs(document.getElementById('acts'), acts, data, scale);
  const links = renderIndex(document.getElementById('sheets'), acts);
  const key = keyList(data, scale);
  document.getElementById('key').append(key);
  document.getElementById('notice').hidden = data.data_kind === 'full';
  for (const a of document.querySelectorAll('[data-finding]')) a.href = data.finding_url;

  const tagLayer = document.getElementById('labels');
  const tags = stations.flatMap((station) =>
    Object.values(station.flights)
      .filter((flight) => flight && flight.reading)
      .map((flight) => ({ station, flight, node: makeTag(tagLayer, flight, station.entry) })));
  const missingTags = stations.flatMap((station) =>
    station.missing.map((gap) => ({ station, ...gap, node: makeMissingTag(tagLayer, gap.hollow, station.entry) })));

  root.classList.add('gl');
  root.classList.remove('gl-pending');

  // --- camera: one framed view per act, blended by scroll position ---------------
  const rig = new CameraRig();
  const pooled = stations.at(-1);
  let views = [];
  let tops = [];
  let wide = true;

  /** The stations that stand on the sheet during an act; the others fold away. */
  function cast(act) {
    if (act.station) return [act.station];
    return act.kind === 'end' && wide ? stations : [pooled];
  }

  function layout() {
    // The canvas can be taller than the visible window on phones (address bar),
    // so the camera uses the canvas size and the stage uses the visible size.
    renderer.setSize(canvas.clientWidth, canvas.clientHeight, false);
    rig.viewport = { width: canvas.clientWidth, height: canvas.clientHeight };
    const width = window.innerWidth;
    const height = window.innerHeight;
    wide = width >= 900 && width > height;
    views = acts.map((act, i) => {
      const block = sections[i].firstElementChild.getBoundingClientRect();
      // The stage is the part of the viewport the title block leaves free.
      const stage = wide
        ? { x: block.right + 40, y: 78, width: width - block.right - 130, height: height - 78 - 84 }
        : { x: 12, y: 62, width: width - 24, height: Math.max(180, height - block.height - 62 - 26) };
      let box = act.station ? act.station.box(false) : pooled.box(true);
      if (act.kind === 'end' && wide) {
        // The whole sheet of paper, so the last frame is the finished drawing.
        box = new THREE.Box3(new THREE.Vector3(x0, 0, -8), new THREE.Vector3(x1, scale.top + 2, 14));
      }
      if (!wide && !act.station) { // room for a tag on either side of the pair
        stage.x += 52;
        stage.width -= 104;
      }
      const [azimuth, elevation] = act.station ? angles[i] : VIEWS[wide ? act.kind : 'quiet'];
      return rig.fit(box, stage, azimuth, elevation);
    });
    tops = sections.map((section) => section.offsetTop);
  }

  /** Which act the scroll position is in, and how far towards the next one. */
  function scrollState() {
    const y = window.scrollY;
    let i = 0;
    while (i < tops.length - 1 && y >= tops[i + 1]) i++;
    const next = Math.min(i + 1, tops.length - 1);
    const f = next === i ? 0 : Math.min(1, Math.max(0, (y - tops[i]) / (tops[next] - tops[i])));
    return { i, next, f, active: f < 0.5 ? i : next };
  }

  let active = -1;
  function enter(index) {
    active = index;
    const act = acts[index];
    links.forEach((link, i) => (i === index ? link.setAttribute('aria-current', 'true') : link.removeAttribute('aria-current')));
    for (const item of key.children) item.hidden = Number(item.dataset.from) > index;
    if (act.station) {
      act.station.hideQuiet();
      act.station.startBusy();
      // Reduced motion: every sheet is a finished drawing the moment it is reached.
      if (still) act.station.finishBusy();
    } else if (act.kind === 'quiet' && !still) {
      pooled.finishBusy();
      pooled.startQuiet(0.5);
    } else {
      cast(act).forEach((s) => s.finish());
    }
  }

  const point = new THREE.Vector3();
  function place(node, position, dx, on) {
    rig.project(position, point);
    node.style.transform = `translate(${(point.x + dx).toFixed(1)}px, ${point.y.toFixed(1)}px) translate(${dx > 0 ? 0 : dx < 0 ? -100 : -50}%, ${dx ? -50 : -135}%)`;
    node.classList.toggle('is-on', on);
  }
  /**
   * On a sheet the tag hangs beside the coil at the height of its estimate, so the higher
   * tag is the larger reading. In the closing row the tags lie in front of the
   * aircraft, all level, because there is no room between the towers.
   */
  function placeTags() {
    const { zoom } = rig.view;
    const far = wide && acts[active].kind === 'end';
    tagLayer.classList.toggle('is-compact', far || !wide);
    tagLayer.classList.toggle('is-far', zoom < 9);
    const reach = (WORLD.lapRadius + 0.35) * zoom;
    for (const { station, flight, node } of tags) {
      const dx = far ? 0 : flight.hollow ? -reach : reach;
      place(node, far ? flight.foot : flight.level, dx, station.isRead(flight));
    }
    for (const { station, hollow, foot, node } of missingTags) {
      const shown = station.presence === 1 && (!hollow || !acts[active].station);
      place(node, foot, 0, shown);
    }
  }

  let clock = 0;
  function step(dt) {
    clock += dt;
    const state = scrollState();
    if (state.active !== active) enter(state.active);

    const blend = Math.min(1, Math.max(0, (state.f - 0.12) / 0.76));
    const target = still
      ? views[state.active]
      : CameraRig.mix(views[state.i], views[state.next], blend * blend * (3 - 2 * blend));
    const ease = still || dt === 0 ? 1 : 1 - Math.exp(-dt * 7);
    rig.apply(rig.view.fitted ? CameraRig.mix(rig.view, target, ease) : target);
    rig.view.fitted = true;

    // Around a page turn both sheets are up; otherwise only the one being read.
    const present = new Set(state.f < 0.85 && !still ? cast(acts[state.i]) : []);
    if (state.f > 0.15 && !still) cast(acts[state.next]).forEach((s) => present.add(s));
    if (still) cast(acts[state.active]).forEach((s) => present.add(s));
    for (const station of stations) {
      station.setPresent(present.has(station), still);
      station.update(dt, clock, still);
    }
    scene.updateMatrixWorld();
    shadows.update();
    placeTags();
    renderer.render(scene, rig.camera);
  }

  // --- loop: runs only while the tab is visible; reduced motion draws on demand ---
  let running = false;
  let lost = false;
  let last = 0;
  function frame(now) {
    if (!running) return;
    step(Math.min(0.05, (now - last) / 1000));
    last = now;
    requestAnimationFrame(frame);
  }
  function play() {
    if (lost) return;
    if (still) {
      requestAnimationFrame(() => { if (!lost) step(0); });
      return;
    }
    if (running || document.hidden) return;
    running = true;
    last = performance.now();
    requestAnimationFrame(frame);
  }
  halt = () => {
    lost = true;
    running = false;
  };
  canvas.addEventListener('webglcontextlost', () => fallBack(new Error('WebGL context lost')));
  document.addEventListener('visibilitychange', () => {
    running = false;
    if (!document.hidden) play();
  });
  window.addEventListener('resize', () => {
    layout();
    rig.view.fitted = false;
    if (still) play();
  });
  if (still) window.addEventListener('scroll', play, { passive: true });

  layout();
  // The sheets did not exist when the browser looked for the target of a deep link.
  const target = location.hash && document.getElementById(location.hash.slice(1));
  if (target) target.scrollIntoView({ behavior: 'instant' });
  play();
}

boot().catch(fallBack);

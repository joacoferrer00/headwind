// The scene behind js/hero.js: two rulers, the pooled reading first, then the weather
// classes in a loop.
import { Vector3 } from '../vendor/three.bundle.js';
import { parseData } from './data.js';
import { SET, heightOf, smooth } from './encoding.js';
import { Flight } from './flight.js';
import { applyView } from './lens.js';
import { TIERS, Stage, loadAssets } from './stage.js';
import { MOMENT, moodOf } from './weather.js';
import { Probe } from './probe.js';
import { print } from './shutter.js';

const HOLD = 5; // seconds a finished pair stays before the next one
const LEAVE = 1.6;

/** Loads the set, draws a first frame and only then takes the place of the slot's content. */
export async function mount(slot, raw, { shot = false, tier: asked, notice = true }, signal, onUndo) {
  const data = parseData(raw);
  const cycle = [{ ...data.pooled, key: 'pooled' }, ...data.classes].filter((entry) => entry.busy || entry.quiet);
  if (!cycle.length) throw new Error('no reading to draw');
  const assets = await loadAssets(['airliner', 'ruler', 'paper', 'oak', 'props'], { small: true });
  if (signal.aborted) return;

  const canvas = document.createElement('canvas');
  canvas.setAttribute('aria-hidden', 'true'); // the page states the numbers as text
  canvas.style.cssText = 'display:block;width:100%;height:100%';
  const stage = new Stage(canvas, TIERS[asked] || (shot ? TIERS.medium : TIERS.full), { keep: shot });
  const observers = [];
  let fallback = null;
  let running = false;
  let gone = false;
  const dispose = () => {
    if (gone) return;
    gone = true;
    running = false;
    observers.forEach((observer) => observer.disconnect());
    if (fallback) slot.replaceChildren(...fallback);
    slot.dataset.approach = 'still';
    stage.dispose();
    stage.renderer.forceContextLoss();
  };
  onUndo(dispose);

  stage.dress(assets);
  // On a phone the rulers stand closer together, so that their numerals come out larger.
  const narrow = slot.getBoundingClientRect().width < 560;
  const twin = new Vector3(narrow ? -0.17 : -0.235, 0, 0);
  const flights = { busy: new Flight(assets, 'busy', 5, twin), quiet: new Flight(assets, 'quiet', 9, twin) };
  for (const flight of Object.values(flights)) stage.scene.add(flight.group);
  for (const entry of cycle) {
    for (const band of ['busy', 'quiet']) if (entry[band]) flights[band].prepare(entry.key, entry[band], entry.role === 'descriptive');
  }

  // --- the programme: seconds inside one reading -------------------------------------
  let index = 0;
  let clock = 0;
  let inside = 0;
  const flightTime = (reading) => (reading ? 3.2 + 1.15 * Math.abs(reading.estimate) : 0);
  const announce = () => slot.dispatchEvent(new CustomEvent('headwind:reading', {
    bubbles: true, detail: { key: cycle[index].key, label: cycle[index].label },
  }));
  function pose(dt) {
    clock += dt;
    inside += dt;
    const entry = cycle[index];
    const busyEnds = flightTime(entry.busy);
    const quietStarts = entry.busy ? busyEnds * 0.55 : 0;
    const quietEnds = quietStarts + flightTime(entry.quiet);
    const landed = Math.max(busyEnds, quietEnds) + 1;
    const leaving = landed + HOLD;
    const leave = cycle.length > 1 ? Math.max(0, (inside - leaving) / LEAVE) : 0;
    for (const [band, starts, ends] of [['busy', 0, busyEnds], ['quiet', quietStarts, quietEnds]]) {
      const reading = entry[band];
      const t = reading ? Math.min(1, Math.max(0, (inside - starts) / (ends - starts))) : 0;
      flights[band].pose(reading ? entry.key : null, {
        flown: 1 - (1 - t) ** 1.7, clamp: smooth(ends - 0.4, ends + 0.7, inside), leave: Math.min(1, leave), time: clock + (band === 'quiet' ? 2 : 0),
      });
    }
    const w = smooth(0.2, 2.5, inside) * (1 - Math.min(1, leave));
    // The storm needs the lamp of the full page; here every kind keeps the calm light but fog and snow.
    const mood = moodOf(['low_visibility', 'snow_ice'].includes(entry.key) ? entry.key : null, w, clock);
    stage.light(mood);
    if (leave > 1) {
      index = (index + 1) % cycle.length;
      inside = 0;
      announce();
    }
    return mood;
  }

  let level = null;
  let size = { width: 0, height: 0 };
  function resize() {
    const { width, height } = slot.getBoundingClientRect();
    if (!width || !height || (width === size.width && height === size.height)) return false;
    size = { width, height };
    stage.resize(width, height);
    return true;
  }
  const top = Math.max(0.17, ...cycle.flatMap((e) => [e.busy, e.quiet]).filter(Boolean).map((r) => heightOf(r.ci_hi) + 0.035));
  function draw(dt) {
    const mood = pose(dt);
    const wide = size.width / size.height > 1.15;
    // The lens comes to the height of the readings on the desk, so that the top lap of each
    // coil crosses its scale at the estimate (js/lens.js). A little above, to see the sheet.
    const readings = [cycle[index].busy, cycle[index].quiet].filter(Boolean).map((r) => heightOf(r.estimate));
    const wanted = readings.reduce((a, b) => a + b, 0) / readings.length + 0.008;
    level = level === null || shot ? wanted : level + (wanted - level) * (1 - Math.exp(-dt * 1.4));
    const view = narrow
      ? { target: new Vector3(-0.118, 0.085, 0.02), w: 0.435, h: Math.max(0.17, top * 0.98), az: 0.36, el: 0.18, level, pull: 1, floor: 0.17, fov: 21, aperture: 0.0044, room: 0.0065, focus: new Vector3(-0.06, 0.08, 0.055) }
      : { target: new Vector3(twin.x / 2 - 0.012, top * 0.46, 0.02), w: wide ? 0.505 : 0.47, h: top * 1.10, az: 0.36, el: 0.19, level, pull: 1, floor: 0.17, fov: 21, aperture: 0.0042, room: 0.0062, focus: new Vector3(-0.06, 0.08, 0.050) };
    const lens = applyView(stage.camera, view, size, { x: 0, y: 0, ...size }, { time: clock });
    stage.render({ ...lens, mist: mood.mist, time: clock });
  }

  if (!resize()) throw new Error('the slot has no size');
  if (shot) { // the finished pair, before it leaves
    const entry = cycle[0];
    inside = Math.max(flightTime(entry.busy), flightTime(entry.busy) * 0.55 + flightTime(entry.quiet)) + 2;
    clock = MOMENT.low_visibility;
  }
  if (!shot) {
    pose(0);
    await stage.warm(true);
  }
  if (signal.aborted) return;
  for (let k = 0; k < (shot ? 28 : 2); k++) draw(0);
  const { renderer } = stage;
  if (renderer.getContext().isContextLost()) throw new Error('nothing was drawn');
  fallback = [...slot.childNodes];
  const box = document.createElement('div');
  box.style.cssText = 'position:relative;width:100%;height:100%';
  box.append(canvas);
  if (notice && raw.data_kind !== 'full') {
    const chip = document.createElement('p');
    chip.textContent = 'Illustrative numbers';
    chip.style.cssText = 'position:absolute;z-index:1;left:8px;top:8px;margin:0;padding:3px 8px;background:#1b1a17;color:#fbf7ec;font:12px/1.4 system-ui,sans-serif;border-radius:2px';
    box.append(chip);
  }
  slot.replaceChildren(box);
  announce();
  if (shot) {
    slot.dataset.readoff = JSON.stringify(Object.entries(flights).filter(([, f]) => f.current?.reading).map(([band, f]) => [band, f.current.reading.estimate, Number(f.readOff(stage.camera)?.toFixed(2) ?? NaN)]));
    await print(canvas);
  }
  slot.dataset.approach = 'ready';

  if (shot) return;

  // --- loop: only while the slot is on screen and the tab is visible -------------------
  let onScreen = false;
  let last = 0;
  const probe = new Probe(stage, () => { stage.resize(size.width, size.height); }, Boolean(asked), dispose);
  function frame(now) {
    if (!running) return;
    const dt = (now - last) / 1000;
    last = now;
    probe.tick(dt, index);
    draw(Math.min(0.05, Math.max(0, dt)));
    requestAnimationFrame(frame);
  }
  function sync() {
    const wanted = onScreen && !document.hidden && !gone;
    if (wanted === running) return;
    running = wanted;
    if (!running) return;
    last = performance.now();
    probe.pause();
    requestAnimationFrame(frame);
  }
  const watcher = new IntersectionObserver((entries) => { onScreen = entries.at(-1).isIntersecting; sync(); });
  const sizer = new ResizeObserver(() => { if (!gone && resize()) draw(0); });
  watcher.observe(slot);
  sizer.observe(slot);
  observers.push(watcher, sizer);
  document.addEventListener('visibilitychange', sync, { signal });
  canvas.addEventListener('webglcontextlost', dispose, { signal });
}

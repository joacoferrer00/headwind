// The page as a scene: acts, camera, scroll and render loop. js/main.js loads this module
// only when the browser can show it, and gets the text version back if anything fails.
import { Vector3 } from '../vendor/three.bundle.js';
import { loadData } from './data.js';
import { SET, heightOf, smooth } from './encoding.js';
import { Flight } from './flight.js';
import { applyView, mixViews } from './lens.js';
import { makeMissingTag, makeTag, renderActs, renderIndex } from './overlay.js';
import { Probe } from './probe.js';
import { holdTheShutter, print, turn } from './shutter.js';
import { TIERS, Stage, loadAssets } from './stage.js';
import { MOMENT, STRIKE, makeWeather } from './weather.js';

const root = document.documentElement;
const params = new URLSearchParams(location.search);
const FRONT = SET.lap;

/** The share of an act at which each part of its caption opens (.reveal in approach.css). */
const STAGES = { weather: 0.24, figure: 0.61, interval: 0.72 };

/** How far the aircraft has flown at `p` of an act: off to a slow start, and at rest from 0.62 on. */
const flownAt = (p) => smooth(0, 0.62, p) * 0.4 + 0.6 * Math.min(1, p / 0.62);

const v = (x, y, z) => new Vector3(x, y, z);

/**
 * The two views of an act: where the camera is as it opens and where it settles. Seen from
 * about a quarter turn to the right, the ink ends just left of the ruler and the aircraft
 * stands clear of the scale. Every view that shows a reading settles with the lens at the
 * height of that reading (`level`, see js/lens.js): from higher up the coil, which hangs in
 * front of the scale, would seem to cross it up to a minute too low.
 */
function viewsOf(act, i, phone, route) {
  const heights = (entry) => [entry && entry.busy, entry && entry.quiet].filter(Boolean);
  const reach = (entry) => Math.max(0.13, ...heights(entry).map((r) => heightOf(r.ci_hi))) + 0.03;
  if (act.kind === 'clear') {
    // The whole ruler from the first frame on, level with the reading that is wound round it.
    // As the ink comes off, the lens rises to look at the runway.
    const level = act.pooled.busy ? heightOf(act.pooled.busy.estimate) : 0.1;
    return [
      { target: v(phone ? 0 : 0.008, 0.15, 0.02), az: 0.42, el: 0.13, level, pull: 1, floor: 0.10, w: phone ? 0.275 : 0.35, h: 0.335, fov: 20, aperture: 0.0040, room: 0.0054, focus: v(0.02, level, 0.060) },
      { target: v(phone ? 0.030 : 0.045, 0.140, 0.02), az: 0.30, el: 0.21, w: phone ? 0.30 : 0.38, h: 0.37, fov: 20, aperture: 0.0046, room: 0.0059, focus: v(0.08, 0.03, 0.068) },
    ];
  }
  if (act.kind === 'class' || act.kind === 'pooled') {
    const top = reach({ busy: act.entry.busy });
    const angle = [0.42, 0.47, 0.39, 0.45, 0.42][(i - 1) % 5];
    const end = act.entry.busy ? heightOf(act.entry.busy.estimate) : 0.1;
    // The run-up starts wherever the fraction of the reading turns it to. The lens looks half
    // way there and stands back, to have both the aircraft and the ruler in the frame.
    const parked = route ? route.pointAt(route.parked) : v(0.15, 0, FRONT);
    const shift = parked.clone().sub(v(0.15, parked.y, FRONT)).multiplyScalar(0.5);
    return [
      { target: v(0.10, 0.035, FRONT - 0.02).add(shift), az: angle + 0.30, el: 0.16, w: 0.24 + 0.75 * shift.length(), h: 0.13, fov: 22, aperture: 0.0060, room: 0.0048, focus: v(parked.x - 0.01, 0.02, parked.z) },
      { target: v(phone ? -0.008 : -0.012, top * 0.5, 0.02), az: angle, el: 0.13, level: end, pull: 1, floor: 0.13, w: phone ? 0.262 : 0.290, h: top * 1.16, fov: 20, aperture: 0.0040, room: 0.0049, focus: v(0.004, end, 0.055) },
    ];
  }
  const top = reach(act.pooled);
  const ends = heights(act.pooled).map((r) => heightOf(r.estimate));
  const level = ends.length ? ends.reduce((a, b) => a + b, 0) / ends.length : 0.1; // between the two readings
  const pair = { target: v(phone ? -0.097 : SET.twin.x / 2 - 0.012, top * 0.5, 0.02), az: phone ? 0.20 : 0.36, el: 0.2, level, pull: 1, floor: 0.13, w: phone ? 0.388 : 0.290 - SET.twin.x, h: top * 1.08, fov: 20, aperture: 0.0042, room: 0.0056, focus: v(-0.06, level, 0.050) };
  if (act.kind === 'quiet') return [{ ...pair, az: 0.20 }, pair]; // from the front while the second one flies, or its wing would cross the first
  if (phone) return [pair, { ...pair, az: 0.23 }];
  const wide = { ...pair, target: v(-0.085, 0.134, 0), az: 0.40, w: 0.62, h: 0.355, aperture: 0.0062, room: 0.0071 };
  return [pair, wide];
}

/**
 * In the middle of a flight the lens goes in close: the aircraft comes round towards the
 * reader, fills the frame and flies on, with the ruler and the room far out of focus. `at` is
 * the moment of the act at which it comes round, the one nearest to two fifths of the way.
 */
function closeUp(route, az) {
  const point = new Vector3();
  let best = { off: Infinity, at: 0.38 };
  for (let p = 0.22; p <= 0.47; p += 0.002) {
    route.pointAt(route.parked + (route.end - route.parked) * flownAt(p), point);
    const angle = Math.atan2(-point.x, point.z) + az + 0.42;
    const off = Math.abs(Math.atan2(Math.sin(angle), Math.cos(angle))) + Math.abs(p - 0.38) * 1.5 + (point.y < 0.028 ? 1 : 0);
    if (off < best.off) best = { off, at: p };
  }
  return best.at;
}

/** Starts the scene. `fallBack(error)` brings the text version back; returns how to stop. */
export async function boot(fallBack) {
  if (params.has('shot')) holdTheShutter();
  const cue = document.getElementById('loading-step');
  const say = (text) => { cue.textContent = text; };
  const [data, assets] = await Promise.all([loadData('./data.json'), loadAssets(['airliner', 'ruler', 'paper', 'desk', 'props'], { onPart: (k, n) => say(`Laying out the desk, ${k} of ${n}`) })]);

  const canvas = document.getElementById('stage');
  const asked = TIERS[params.get('tier')] || (params.has('shot') ? TIERS.medium : null); // what a common laptop settles in
  const phone = Math.min(window.innerWidth, window.innerHeight) < 600;
  const stage = new Stage(canvas, asked || TIERS.full, { keep: params.has('shot') });
  stage.addLamp();
  stage.dress(assets);
  if (phone) SET.twin.x = -0.165; // closer together and seen from the front, where the aircraft are shorter, so that both scales can be read

  // --- the acts ------------------------------------------------------------------
  const acts = [
    { kind: 'clear', key: 'clear', name: 'Clear weather', pooled: data.pooled },
    ...data.classes.map((entry) => ({ kind: 'class', key: entry.key, name: entry.label, entry })),
    { kind: 'pooled', key: 'pooled', name: data.pooled.label, entry: data.pooled },
    { kind: 'quiet', key: 'quiet', name: data.bands.quiet.label, pooled: data.pooled },
    { kind: 'end', key: 'end', name: 'See the evidence', pooled: data.pooled },
  ].map((act, i) => ({ ...act, id: `sheet-${i + 1}` }));

  // --- the set ---------------------------------------------------------------------
  const flights = { busy: new Flight(assets, 'busy', 5), quiet: new Flight(assets, 'quiet', 9) };
  stage.scene.add(flights.busy.group, flights.quiet.group);
  flights.busy.prepare('clear', null);
  for (const { key, entry } of acts) if (entry && entry.busy) flights.busy.prepare(key, entry.busy, entry.role === 'descriptive');
  if (data.pooled.quiet) flights.quiet.prepare('pooled', data.pooled.quiet);
  const weather = makeWeather(stage, data.classes.map((entry) => entry.key), flights.busy.aircraft.object);

  const sections = renderActs(document.getElementById('acts'), acts, data);
  const links = renderIndex(document.getElementById('sheets'), acts);
  document.getElementById('notice').hidden = data.data_kind === 'full';
  for (const a of document.querySelectorAll('[data-finding]')) a.href = data.finding_url;
  const blocks = sections.map((section) => section.querySelector('.block'));
  const layer = document.getElementById('labels');
  const tags = [];
  for (const act of acts) {
    if (!act.entry) continue;
    tags.push({ act: act.key, flight: 'busy', node: act.entry.busy ? makeTag(layer, act.entry.busy, act.entry, false) : makeMissingTag(layer) });
  }
  tags.push({ act: 'quiet', flight: 'quiet', node: data.pooled.quiet ? makeTag(layer, data.pooled.quiet, data.pooled, true) : makeMissingTag(layer) });

  root.classList.add('gl');
  root.classList.remove('gl-pending');
  if (!params.has('shot')) root.classList.add('gl-warm'); // the still stays up until the first frame

  // --- layout: the part of the page that the words leave free ------------------------
  let page;
  let header = 56;
  let tops = [];
  let frees = [];
  const views = acts.map((act, i) => viewsOf(act, i, phone, act.entry && flights.busy.trails.get(act.key)?.route));
  const middle = acts.map((act, i) => { const trail = act.entry && flights.busy.trails.get(act.key); return trail ? closeUp(trail.route, views[i][1].az) : null; });
  function layout() {
    page = { width: canvas.clientWidth, height: canvas.clientHeight };
    const width = window.innerWidth;
    // A command-line capture grows the window to its outer size at the last moment.
    const chrome = params.has('shot') ? window.outerHeight - window.innerHeight : 0;
    const height = window.innerHeight + (chrome > 0 && chrome < 160 ? chrome : 0);
    if (params.has('shot')) canvas.style.height = `${page.height = height}px`;
    stage.resize(page.width, page.height);
    const wide = width >= 900 && width > height;
    for (const details of document.querySelectorAll('.kinds')) if (wide) details.open = true;
    root.classList.add('is-measuring'); // the picture is framed for the finished caption
    frees = sections.map((section) => {
      const block = section.querySelector('.block').getBoundingClientRect();
      if (wide) return { x: block.right + 10, y: 56, width: width - block.right - 64, height: height - 84 };
      return { x: 6, y: 84, width: width - 12, height: Math.max(190, height - block.height - 84 - 20) };
    });
    const notice = document.getElementById('notice');
    header = wide || notice.hidden ? 56 : notice.getBoundingClientRect().bottom + 4;
    root.classList.remove('is-measuring');
    tops = sections.map((section) => ({ top: section.offsetTop, hold: section.offsetHeight - height }));
  }

  /** Which act the scroll is in, its progress p, and q, the way to the next act. */
  function scrollState() {
    const y = window.scrollY;
    let i = 0;
    while (i < tops.length - 1 && y >= tops[i + 1].top) i++;
    const p = Math.min(1, Math.max(0, (y - tops[i].top) / Math.max(1, tops[i].hold)));
    const q = i === tops.length - 1 ? 0 : Math.min(1, Math.max(0, (y - tops[i].top - tops[i].hold) / (tops[i + 1].top - tops[i].top - tops[i].hold)));
    return { i, p, q };
  }

  // --- one frame as a function of (act, p, q, time) ------------------------------------
  const point = new Vector3();
  const rest = { position: new Vector3(), quaternion: flights.busy.aircraft.object.quaternion.clone() };
  let active = -1;
  let intro = params.has('shot') ? Number(params.get('intro') ?? 1) : 0; // the first flight, which nobody has to scroll for
  function pose(i, p, q, time) {
    // Half way to the next act the desk is cleared and belongs to the next one.
    const shared = acts[i].kind === 'pooled' || acts[i].kind === 'quiet'; // the pair stays put
    const mine = shared || q < 0.5;
    const act = mine ? acts[i] : acts[i + 1];
    const leave = shared || acts[i].kind === 'clear' ? 0 : Math.min(1, q * 2);
    const at = mine ? p : 0;
    const enter = mine ? 1 : smooth(0.5, 1, q);
    if (!mine && i === 0) { // where the aircraft stands at the end of the first act
      flights.busy.pose('clear', { flown: 1, time });
      rest.position.copy(flights.busy.aircraft.object.position);
      rest.quaternion.copy(flights.busy.aircraft.object.quaternion);
    }
    // The page opens on the pooled reading being wound. The scroll takes the ink off again,
    // back to the runway: clear weather, the baseline of every other sheet.
    const wound = act.kind === 'clear' && data.pooled.busy ? intro * (1 - smooth(0.05, 0.62, at)) : 0;
    if (act.kind === 'clear') {
      flights.busy.pose('clear', { flown: 1, leave, time });
      if (wound > 0) {
        const { object } = flights.busy.aircraft;
        rest.position.copy(object.position);
        rest.quaternion.copy(object.quaternion);
        flights.busy.pose('pooled', { flown: 1 - (1 - wound) ** 1.3, clamp: smooth(0.94, 1, wound), time });
        const join = smooth(0, 0.08, wound); // a reading with a fraction starts from another place on the sheet
        object.position.lerpVectors(rest.position, object.position, join);
        object.quaternion.slerpQuaternions(rest.quaternion, object.quaternion.clone(), join);
      }
    }
    else if (act.entry) {
      const flown = flownAt(at);
      flights.busy.pose(act.entry.busy ? act.key : null, {
        flown, clamp: smooth(0.6, 0.74, at), enter: i === 0 ? 1 : enter, leave: mine ? leave : 0, time, gust: act.key === 'strong_wind' ? smooth(0.05, 0.3, at) : 0,
      });
      // After clear weather the aircraft simply waits on the runway while the camera moves on.
      const { object } = flights.busy.aircraft;
      if (!mine && i === 0) {
        object.position.lerp(rest.position, 1 - enter);
        // It stands on its wheels, so it only turns about the vertical.
        const yaw = (q4) => 2 * Math.atan2(q4.y, q4.w);
        const to = yaw(object.quaternion);
        const half = (to + (1 - enter) * Math.atan2(Math.sin(yaw(rest.quaternion) - to), Math.cos(yaw(rest.quaternion) - to))) / 2;
        object.quaternion.set(0, Math.sin(half), 0, Math.cos(half));
      } else object.position.x += (1 - enter) * 0.4;
    } else flights.busy.pose(data.pooled.busy ? 'pooled' : null, { flown: 1, clamp: 1, time });

    // The second ruler is lowered on to the sheet for the quiet months.
    const quietAct = act.kind === 'quiet';
    const down = act.kind === 'end' ? 1 : quietAct ? smooth(0, 0.16, at) : 0;
    flights.quiet.group.visible = down > 0 || (acts[i].kind === 'pooled' && q > 0.5);
    flights.quiet.ruler.position.y = SET.paper + 0.42 * (1 - down);
    const fly = act.kind === 'end' ? 1 : quietAct ? Math.min(1, Math.max(0, (at - 0.12) / 0.5)) : 0;
    flights.quiet.pose(data.pooled.quiet && fly > 0 ? 'pooled' : null, {
      flown: 1 - (1 - fly) ** 1.5, clamp: act.kind === 'end' ? 1 : smooth(0.6, 0.74, at), time: time + 2,
    });

    stage.aimSun(act.key === 'strong_wind' ? 0.62 : 0.5); // the sheets fly further out

    // Weather builds as the flight does and clears when the aircraft leaves.
    const w = act.kind === 'class' ? smooth(0.02, 0.38, at) * (1 - smooth(0, 0.7, leave)) : 0;
    const mood = weather.update(act.kind === 'class' ? act.key : null, w, time, flights.busy.aircraft.object);
    return { act, at, mood, leave, wound };
  }

  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };
  function draw({ i, p, q }, time, hand, dry = false) {
    const { act, at, mood, leave, wound } = pose(i, p, q, time);
    const [open, settle] = views[i];
    let view = mixViews(open, settle, acts[i].kind === 'quiet' ? smooth(0.42, 0.70, p) : smooth(0.04, acts[i].kind === 'clear' ? 0.95 : 0.6, p));
    let free = frees[i];
    if (middle[i] !== null) {
      const near = smooth(middle[i] - 0.15, middle[i] - 0.03, p) * (1 - smooth(middle[i] + 0.035, middle[i] + 0.15, p));
      if (near > 0) {
        const plane = flights.busy.aircraft.object.position;
        view = mixViews(view, {
          target: plane.clone().multiplyScalar(0.80).setY(plane.y - 0.003), az: settle.az, el: 0.13, w: phone ? 0.136 : 0.150, h: 0.080, fov: 20, aperture: 0.0044, room: 0.0056, cap: 0.030, focus: plane.clone().add(v(0.35, 0, 0.92).multiplyScalar(0.020)),
        }, near);
      }
    }
    if (q > 0) {
      const t = smooth(0, 1, q);
      view = mixViews(view, views[i + 1][0], t);
      const to = frees[i + 1];
      free = Object.fromEntries(Object.keys(free).map((k) => [k, free[k] + (to[k] - free[k]) * t]));
    }
    const lens = applyView(stage.camera, view, page, free, { time, x: pointer.x, y: pointer.y, hand });
    stage.lens = lens;
    if (dry) return;
    stage.render({ ...lens, mist: mood.mist, time });

    for (const tag of tags) {
      const pair = act.kind === 'quiet' || act.kind === 'end';
      const opening = act.kind === 'clear' && tag.act === 'pooled'; // the reading on the first sheet
      const mine = tag.act === act.key || opening || (pair && (tag.act === 'pooled' || tag.act === 'quiet'));
      const ready = tag.act === 'quiet' ? at > 0.7 || act.kind === 'end' : opening ? wound > 0.985 : pair || at > 0.68;
      const on = mine && ready && leave < 0.1;
      tag.node.classList.toggle('is-on', on);
      if (opening) blocks[0].classList.toggle('is-wound', on);
      if (!on) continue;
      const flight = flights[tag.flight];
      // Beside one ruler the tag stands where the level top lap ends, so the ink leads from
      // the graduation to the figure. Beside two it touches the needle of its own ruler.
      // Either way it is at the height of the estimate it names. On a narrow page it is a chip.
      if (!flight.current) point.set(0.027, 0.12, 0.01).add(flight.group.position);
      else if (pair || !flight.current.reading) flight.readingPoint(point, 'estimate', page.width < 600 ? 0.031 : undefined);
      else flight.lapEnd(stage.camera, point);
      point.project(stage.camera);
      tag.node.classList.toggle('tag--chip', page.width < 600);
      tag.node.classList.toggle('tag--end', !pair);
      const [x, y] = [((point.x + 1) / 2) * page.width, ((1 - point.y) / 2) * page.height];
      const edge = page.width - tag.node.offsetWidth - tag.node.offsetLeft - (page.width >= 900 ? 62 : 4); // clear of the index rail
      tag.node.style.transform = `translate(${Math.min(edge, x).toFixed(1)}px, ${y.toFixed(1)}px) translateY(-50%)`;
    }
    // A caption that is on its way out fades before it reaches the chips at the top.
    for (const k of [i - 1, i]) {
      if (!sections[k]) continue;
      const block = blocks[k];
      const room = block.getBoundingClientRect().top - header;
      const seen = params.has('shot') ? 1 : Math.min(1, Math.max(0, room / 70));
      block.style.opacity = seen;
      block.style.visibility = seen > 0 ? '' : 'hidden';
    }
    // A caption says no more than the picture has shown: the figure arrives with the aircraft,
    // the interval with the caliper.
    for (const k of [i - 1, i, i + 1]) {
      if (!blocks[k]) continue;
      const shown = k < i ? 1 : k === i ? p : 0;
      for (const [stage, from] of Object.entries(STAGES)) blocks[k].classList.toggle(`has-${stage}`, shown >= from);
    }
    const current = q < 0.5 ? i : i + 1;
    if (current !== active) {
      active = current;
      links.forEach((link, k) => (k === current ? link.setAttribute('aria-current', 'true') : link.removeAttribute('aria-current')));
    }
  }

  if (params.has('debug')) window.approach = { stage, flights, draw, acts, middle };
  layout();
  // A frozen shot compiles as it draws: a headless browser on virtual time never sees the wait end.
  if (!params.has('shot')) {
    // Only the first act is prepared before the first frame. The others follow while the first
    // flight is on, one at a time (`prepareRest`).
    const first = scrollState();
    draw(first, 0, 1, true);
    say('Winding the first reading');
    await stage.warm(true);
    draw(first, 0, 1);
    root.classList.add('gl-fade'); // the still dissolves into the first frame
    root.classList.remove('gl-warm');
    setTimeout(() => root.classList.remove('gl-fade'), 800);
  }

  /**
   * `&check` with a frozen shot: reads the top lap from the picture itself. The act is drawn
   * twice, with and without ink, and the first row that differs in front of the scale, going
   * down, is the top lap. Answers with its place on the scale, in minutes.
   */
  async function inkRows(i, p, time) {
    const copy = document.createElement('canvas');
    Object.assign(copy, { width: canvas.width, height: canvas.height });
    const context = copy.getContext('2d', { willReadFrequently: true });
    const shoot = async () => {
      for (let k = 0; k < 28; k++) { draw({ i, p, q: 0 }, time, 1); await turn(); }
      context.drawImage(canvas, 0, 0);
      return context.getImageData(0, 0, copy.width, copy.height).data;
    };
    const flown = Object.entries(flights).filter(([, flight]) => flight.group.visible && flight.current?.reading);
    const inked = await shoot();
    const materials = flown.map(([, flight]) => flight.current.ink.material);
    for (const material of materials) material.visible = false;
    const bare = await shoot();
    for (const material of materials) material.visible = true;
    await shoot();
    const answer = {};
    const minuteOf = (flight) => { // pixels from one graduation to the next
      const [a, b] = [2, 3].map((m) => flight.group.position.clone().setY(SET.zero + SET.minute * m).project(stage.camera).y);
      return (Math.abs(b - a) / 2) * copy.height;
    };
    for (const [band, flight] of flown) {
      const seen = flight.scaleSeen(stage.camera);
      let [sum, weight] = [0, 0];
      const pitch = minuteOf(flight);
      for (let y = 0; y < copy.height; y++) {
        const at = seen(1 - (2 * (y + 0.5)) / copy.height);
        let differs = 0;
        // Beside the flute, on the left strip and on the right one: the flute is as blue as the ink.
        if (at) for (const side of [-1.35, -1, -0.7, 0.7, 1, 1.35]) {
          const x = Math.round(((at[0] + 1) / 2) * copy.width + side * pitch * 0.55);
          const k = (y * copy.width + x) * 4;
          const here = [0, 1, 2].reduce((total, c) => total + Math.abs(inked[k + c] - bare[k + c]), 0);
          if (here > 45) differs += here; // less is grain
        }
        if (differs > 150) { sum += at[3] * differs; weight += differs; } else if (weight) break;
      }
      answer[band] = { estimate: flight.current.reading.estimate, ink: weight ? Number((sum / weight).toFixed(2)) : null };
    }
    return answer;
  }

  if (params.has('shot')) {
    const wanted = params.get('shot');
    const i = Math.max(0, acts.findIndex((act, k) => String(k + 1) === wanted || act.key === wanted));
    const p = Math.min(1, Math.max(0, Number(params.get('p') ?? 1)));
    root.classList.add('is-shot');
    sections[i].classList.add('is-now'); // alone on the page: command-line captures ignore the scroll
    if (Number(params.get('q')) >= 0.5 && sections[i + 1]) { // the caption changes hands where the index does
      sections[i].classList.remove('is-now');
      sections[i + 1].classList.add('is-now');
    }
    const time = params.has('t') ? Number(params.get('t')) : MOMENT[acts[i].key] || 4;
    // Enough frames for the accumulation of js/post.js. `?resize` changes the size in the
    // middle, the way a turned phone does, so a target that is not redrawn shows up here.
    for (let k = 0; k < 28; k++) {
      if (k === 6 && params.has('resize')) layout();
      draw({ i, p, q: Number(params.get('q') || 0) }, time, 1);
      await turn();
    }
    draw({ i, p, q: Number(params.get('q') || 0) }, time, 1);
    // What each coil reads against its scale in this frame, beside the estimate it stands for.
    root.dataset.readoff = JSON.stringify(Object.fromEntries(Object.entries(flights)
      .filter(([, flight]) => flight.group.visible && flight.current?.reading && flight.aircraft.object.visible)
      .map(([band, flight]) => [band, { estimate: flight.current.reading.estimate, coil: Number(flight.readOff(stage.camera)?.toFixed(2) ?? NaN) }])));
    if (params.has('check')) root.dataset.pixels = JSON.stringify(await inkRows(i, p, time));
    await print(canvas);
    root.dataset.shot = 'ready';
    document.title = 'ready';
    return;
  }

  // --- loop: runs only while the tab is visible -----------------------------------------
  let running = false;
  let lost = false;
  let last = 0;
  let clock = 0;
  const shown = { i: 0, p: 0, q: 0, set: false };
  const probe = new Probe(stage, () => layout(), Boolean(asked), () => { halt(); fallBack(new Error('too slow for the scene')); });
  const linear = ({ i, p, q }) => i * 2 + p + q; // acts and passages on one line
  let line = 0;
  function frame(now) {
    if (!running) return;
    const raw = (now - last) / 1000;
    last = now;
    probe.tick(raw, active);
    const dt = Math.min(0.05, Math.max(0, raw));
    clock += dt;
    if (active === 0) intro = Math.min(1, intro + dt / 7);
    // The scene follows the scroll with a little weight, like something being pushed.
    const target = linear(scrollState());
    line = shown.set && Math.abs(target - line) < 2.2 ? line + (target - line) * (1 - Math.exp(-dt * 5.5)) : target;
    shown.set = true;
    const i = Math.min(acts.length - 1, Math.floor(line / 2 + 1e-6));
    const rest = line - i * 2;
    pointer.x += (pointer.tx - pointer.x) * (1 - Math.exp(-dt * 3));
    pointer.y += (pointer.ty - pointer.y) * (1 - Math.exp(-dt * 3));
    draw({ i, p: Math.min(1, rest), q: i === acts.length - 1 ? 0 : Math.max(0, rest - 1) }, clock, 1);
    root.dataset.tier = stage.tier.name;
    requestAnimationFrame(frame);
  }
  /** Shaders, buffers and textures of the acts to come, so that none of them arrives mid scroll. */
  async function prepareRest() {
    probe.pause(true);
    for (let i = 0; i < acts.length && !lost; i++) {
      for (const p of [0.35, 1]) {
        await turn();
        pose(i, p, 0, STRIKE); // the next frame of the loop sets its own pose before it draws
        await stage.warm();
      }
    }
    probe.pause();
  }
  function play() {
    if (running || lost || document.hidden) return;
    running = true;
    last = performance.now();
    probe.pause();
    requestAnimationFrame(frame);
  }
  const halt = () => { lost = true; running = false; };
  canvas.addEventListener('webglcontextlost', () => { halt(); fallBack(new Error('WebGL context lost')); });
  document.addEventListener('visibilitychange', () => { running = false; play(); });
  window.addEventListener('resize', layout);
  window.addEventListener('pointermove', (event) => {
    if (event.pointerType !== 'mouse') return;
    pointer.tx = (event.clientX / window.innerWidth) * 2 - 1;
    pointer.ty = (event.clientY / window.innerHeight) * 2 - 1;
  }, { passive: true });

  // The index and deep links land where the reading is complete.
  const goTo = (k, behavior) => window.scrollTo({ top: tops[k].top + tops[k].hold * (acts[k].kind === 'clear' ? 0 : 0.85), behavior });
  links.forEach((link, k) => link.addEventListener('click', (event) => {
    event.preventDefault();
    history.replaceState(null, '', `#${acts[k].id}`);
    goTo(k, 'smooth');
  }));
  const deep = acts.findIndex((act) => `#${act.id}` === location.hash);
  if (deep > 0) goTo(deep, 'instant');
  play();
  prepareRest().catch(() => probe.pause());
  return halt;
}

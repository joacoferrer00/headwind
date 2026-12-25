// The camera: framed views in metres, blended by the acts, held by a hand.
import { Vector3 } from '../vendor/three.bundle.js';

const lerp = (a, b, t) => a + (b - a) * t;
const CAP = 0.0165; // the widest blur behind the focus, as a share of the height of the picture

/**
 * A view is what a photographer would say: look at `target` from `az` and `el`
 * (radians), with `w` by `h` metres in the frame, through a lens of `fov` degrees at an
 * `aperture` in metres, focused on `focus`.
 *
 * `room` is the aperture for what stands beyond the desk. The set is shot stopped down, so
 * that the aircraft, both sides of the coil and the scale hold together, against a room as
 * soft as a wide open lens makes it.
 *
 * `cap` is the widest blur behind the focus, as a share of the height of the picture.
 *
 * `level` is a height in metres and `pull` (0 to 1) how far the lens has come down to it.
 * At `pull` 1 the lens stands at that height whatever the distance, the way one crouches to
 * read a scale: everything at that height then lies on one straight line of the picture,
 * near or far, so the level end of a coil reads the graduation behind it without parallax.
 *
 * `floor` (a share of the free height) puts the desk that far above the lower edge of the
 * free part of the page, whatever the shape of the page: room to spare goes to the window
 * behind the set and not to empty desk in front of it.
 */
export function mixViews(a, b, t) {
  const out = {};
  for (const key of ['az', 'el', 'fov', 'aperture', 'room']) out[key] = lerp(a[key], b[key], t);
  out.cap = lerp(a.cap ?? CAP, b.cap ?? CAP, t);
  // The size of the frame changes by a ratio, the way a dolly reads.
  out.w = a.w * (b.w / a.w) ** t;
  out.h = a.h * (b.h / a.h) ** t;
  out.target = a.target.clone().lerp(b.target, t);
  out.focus = a.focus.clone().lerp(b.focus, t);
  const [pa, pb] = [a.pull || 0, b.pull || 0];
  out.pull = lerp(pa, pb, t);
  out.level = pa && pb ? lerp(a.level, b.level, t) : pb ? b.level : a.level;
  const [fa, fb] = [a, b].map((view) => (view.floor === undefined ? 0 : view.floorK ?? 1));
  out.floorK = lerp(fa, fb, t);
  out.floor = fa && fb ? lerp(a.floor, b.floor, t) : fb ? b.floor : a.floor;
  return out;
}

const eye = new Vector3();
const aim = new Vector3();
const toFocus = new Vector3();
const forward = new Vector3();

/** Places the camera so that the view fits the free part of the page. Returns the lens. */
export function applyView(camera, view, page, free, { time = 0, x = 0, y = 0, hand = 1 } = {}) {
  const pull = view.pull || 0;
  const az = view.az + x * 0.05 + hand * (0.0042 * Math.sin(time * 0.43) + 0.0017 * Math.sin(time * 1.13 + 1));
  // A tall narrow page takes a wider lens, so the camera stays near the desk.
  const fov = page.width < page.height ? view.fov * 1.35 : view.fov;
  const half = Math.tan((fov * Math.PI) / 360);
  const needH = view.h / (free.height / page.height);
  const needW = (view.w / (free.width / page.width)) * (page.height / page.width);
  const distance = Math.max(needH, needW) / (2 * half);
  aim.copy(view.target);
  if (view.floor !== undefined) { // metres of the set that the free part of the page shows, top to bottom
    const shown = 2 * half * distance * (free.height / page.height);
    aim.y = lerp(aim.y, shown * (0.5 - view.floor), view.floorK ?? 1);
  }
  let el = view.el;
  if (pull > 0) el = lerp(el, Math.asin(Math.min(0.9, Math.max(-0.2, (view.level - aim.y) / distance))), pull);
  // The hand and the pointer move the lens less once it reads a scale: under a millimetre.
  el = Math.max(pull > 0.5 ? -0.2 : 0.03, el + (1 - pull) * (hand * (0.003 * Math.sin(time * 0.37 + 2) + 0.0013 * Math.sin(time * 1.31)) - y * 0.03));
  eye.set(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el));
  camera.position.copy(aim).addScaledVector(eye, distance);
  camera.up.set(hand * 0.0025 * Math.sin(time * 0.29) * (1 - pull), 1, 0);
  camera.lookAt(aim);
  camera.fov = fov;
  camera.aspect = page.width / page.height;
  // A shift lens: the subject moves off centre, the verticals stay where they are.
  const dx = free.x + free.width / 2 - page.width / 2;
  const dy = free.y + free.height / 2 - page.height / 2;
  camera.setViewOffset(page.width, page.height, -dx, -dy, page.width, page.height);
  camera.updateMatrixWorld();
  camera.getWorldDirection(forward);
  const focus = toFocus.subVectors(view.focus, camera.position).dot(forward);
  // Phones stand further back, so the aperture opens a little with the distance to keep the look.
  const open = Math.min(1.35, Math.max(1, distance / 0.95));
  return { focus, aperture: view.aperture * open, room: view.room * open, cap: view.cap ?? CAP, distance };
}

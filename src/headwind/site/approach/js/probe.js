// Picks the quality tier from the frames themselves, for as long as the scene runs. It keeps
// the times of the last frames of the act on screen; when their median is over budget the
// tier goes down one step. That way a heavy act, the mist for example, gets its own verdict.
// A machine that cannot hold about 26 frames a second gets cheaper shadows and bokeh at the
// same resolution. Under 18 it loses resolution, and only one that then still stays under 20
// loses the bokeh, because the bokeh is the picture. A screen with one
// pixel per point can go up, once and at the start: with frames to spare it draws a finer
// picture than the screen shows. After that it never steps up, so nothing flickers.
import { TIERS } from './stage.js';

const WARM = 24; // frames ignored after a start, a change of tier or a new act
const SAMPLE = 32;
const BUDGET = { fine: 0.026, full: 0.030, medium: 0.055, lean: 0.050 }; // seconds per frame
const FLOOR = 0.080; // `light` slower than this gives up
const SPARE = 0.0125; // `full` this fast can afford `fine`
const DOWN = { fine: 'full', full: 'medium', medium: 'lean', lean: 'light' };

export class Probe {
  /** `onFail` is called when even the light tier is a slide show: the still and the text serve better. */
  constructor(stage, onChange, fixed, onFail) {
    Object.assign(this, { stage, onChange, onFail, seen: 0, times: [], fixed, fresh: window.devicePixelRatio < 1.25, act: null });
  }

  /** Starts over. With `held`, measures nothing until the next call: something else keeps the machine busy. */
  pause(held = false) {
    this.held = held;
    this.seen = 0;
    this.times = [];
  }

  tick(dt, act = null) {
    if (this.fixed || this.held) return;
    if (act !== this.act) {
      this.act = act;
      this.pause();
    }
    this.seen += 1;
    if (this.seen <= WARM) return;
    this.times.push(dt);
    if (this.times.length < SAMPLE) return;
    const median = [...this.times].sort((a, b) => a - b)[SAMPLE >> 1];
    this.times.splice(0, SAMPLE / 2);
    const { name } = this.stage.tier;
    if (name === 'light' && median > FLOOR) { this.fixed = true; this.onFail?.(); return; }
    const next = median > (BUDGET[name] || Infinity) ? DOWN[name] : this.fresh && name === 'full' && median < SPARE ? 'fine' : null;
    this.fresh = false;
    if (!next) return;
    this.stage.setTier(TIERS[next]);
    this.pause();
    this.onChange();
  }
}

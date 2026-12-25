// The compact version for the landing page: two rulers on a sheet of paper. The pooled
// reading flies first, busy months and then quiet ones, and the weather classes follow,
// one at a time, for as long as it is on screen.
//
//   import { mountHero } from './approach/js/hero.js';
//   const dispose = mountHero(slotElement, data);   // data: the data.json shape
//
// Apart from the chip for illustrative numbers it writes no words. Whenever another reading takes the desk, the slot dispatches a
// bubbling `headwind:reading` event with `detail: { key, label }` (key is 'pooled' or
// a class key), so the host page can caption it or highlight its own table.
//
// This file stays small: three.js and the scene are fetched only once the browser has
// shown that it can use them.

/**
 * Draws the hero inside `slot` and returns a function that removes it and puts the
 * slot's own content back. The slot keeps its content until the assets are in and a
 * first frame has been drawn, so after any failure the static picture simply stays.
 * While `data.data_kind` is not "full" a chip inside the slot says that the numbers are
 * illustrative; `options.notice = false` leaves it out, for a page that says so itself.
 * `options.shot` freezes the finished pooled pair for a screenshot.
 */
export function mountHero(slot, data, options = {}) {
  const control = new AbortController();
  let undo = () => {};
  const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const probe = still ? null : document.createElement('canvas').getContext('webgl2');
  slot.dataset.approach = 'still'; // what the slot shows: its own picture, or 'ready' for the scene
  if (probe) {
    probe.getExtension('WEBGL_lose_context')?.loseContext(); // only asked whether it is there
    delete slot.dataset.approach;
    import('./hero-scene.js').then(({ mount }) => {
      if (!control.signal.aborted) return mount(slot, data, options, control.signal, (fn) => { undo = fn; });
      return undefined;
    }).catch((error) => {
      undo();
      slot.dataset.approach = 'still';
      if (!control.signal.aborted) console.warn('Approach hero: keeping the static picture.', error);
    });
  }
  return () => {
    control.abort();
    undo();
  };
}

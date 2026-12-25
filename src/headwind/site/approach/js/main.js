// The entry point of the page. It starts as text with a still (index.html); this module
// loads the scene, and three.js with it, only when the browser can show it.
//
// Debug: ?shot=<sheet number or name>&p=<0..1> freezes one act at one progress and sets
// data-shot="ready" on <html> once the frame is final. ?tier=fine|full|medium|lean|light pins the
// quality. ?static keeps the text version.
const root = document.documentElement;
let halt = () => {}; // replaced once the render loop exists

function fallBack(error) {
  halt();
  if (root.classList.contains('gl')) window.scrollTo({ top: 0, behavior: 'instant' });
  root.classList.remove('gl', 'gl-pending', 'gl-warm');
  const chosen = new URLSearchParams(location.search).has('static') || matchMedia('(prefers-reduced-motion: reduce)').matches;
  document.getElementById('static-why').hidden = chosen;
  root.dataset.shot = 'text';
  if (error) console.warn('Approach: showing the text version.', error);
}

// The inline probe in index.html sets gl-pending when the scene is worth trying.
if (root.classList.contains('gl-pending')) {
  import('./scene.js').then(({ boot }) => boot(fallBack)).then((stop) => { if (stop) halt = stop; }).catch(fallBack);
} else fallBack();

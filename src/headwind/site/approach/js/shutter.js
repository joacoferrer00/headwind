// Helpers for frozen debug shots (?shot=). Nothing here runs for a reader.
const root = document.documentElement;

/**
 * Keeps a headless browser from taking its picture too early. Its virtual clock only
 * advances while the page is idle, and its plain mode waits for the load event, so until
 * the frame is final a message goes round in circles and an open frame holds the load.
 */
export function holdTheShutter() {
  const frame = document.createElement('iframe');
  frame.style.display = 'none';
  document.body.append(frame);
  frame.contentDocument.open();
  const { port1, port2 } = new MessageChannel();
  let painted = 0; // frames shown since the picture was final
  const count = () => { if (root.dataset.shot) painted += 1; if (painted < 12) requestAnimationFrame(count); };
  requestAnimationFrame(count);
  let turns = 0; // and a way out when no frame is shown any more
  port1.onmessage = () => { if (root.dataset.shot) turns += 1; if (painted >= 12 || turns > 400) frame.contentDocument.close(); else setTimeout(() => port2.postMessage(0), 0); };
  port2.postMessage(0);
}

/** One turn of the event loop. Animation frames can stop coming under a virtual clock; messages do not. */
export const turn = () => new Promise((done) => {
  const { port1, port2 } = new MessageChannel();
  port1.onmessage = () => { port1.close(); done(); };
  port2.postMessage(0);
});

/** Covers a finished canvas with a picture of itself, which every kind of capture can read. */
export async function print(canvas) {
  const picture = canvas.nextElementSibling?.dataset.print ? canvas.nextElementSibling : new Image();
  picture.dataset.print = 'yes';
  picture.decoding = 'sync';
  picture.alt = '';
  picture.src = canvas.toDataURL('image/png');
  const { position } = getComputedStyle(canvas);
  picture.style.cssText = `position:${position === 'fixed' ? 'fixed' : 'absolute'};left:0;top:0;width:${canvas.clientWidth}px;height:${canvas.clientHeight}px`;
  if (!picture.isConnected) canvas.after(picture);
  await picture.decode();
}

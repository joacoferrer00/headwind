// Frozen debug shots from the shell, through the DevTools protocol of a headless Edge or
// Chrome. Not published. Node 22 or later, no dependency.
//
//   node tools/capture.mjs --out <folder> [--base http://127.0.0.1:8765] <shot> [<shot> ...]
//
// A shot is `name=path?query@size`. Size is `d` (1440x900), `m` (390x844 at 2x, as a phone)
// or `<width>x<height>x<ratio>`. Example:
//
//   node tools/capture.mjs --out shots "d6=index.html?shot=pooled&p=0.9@d" "m6=index.html?shot=pooled&p=0.9@m"
//
// Each shot waits for <html data-shot> (see js/shutter.js) for at most `--wait` seconds
// (default 75), and is tried again in a fresh browser when it does not arrive. The browser
// this tool starts is killed with its children when the tool ends, also after a failure.
// One line of JSON per shot goes to stdout: the name, the state, the seconds it took and
// whatever the page left in <html data-readoff> and, with `&check`, in <html data-pixels>, and the errors and warnings of its console. `--eval <expression>` adds the value of an
// expression evaluated in the finished page.
import { spawn, execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync, existsSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const args = process.argv.slice(2);
const option = (name, fallback) => {
  const at = args.indexOf(name);
  return at < 0 ? fallback : args.splice(at, 2)[1];
};
const out = resolve(option('--out', '.'));
const base = option('--base', 'http://127.0.0.1:8765').replace(/\/$/, '');
const wait = Number(option('--wait', 75)) * 1000;
const tries = Number(option('--tries', 3));
const port = Number(option('--port', 9377));
const extra = option('--flags', '').split(' ').filter(Boolean);
const ask = option('--eval', ''); // an expression evaluated in the page once it is ready, printed with the shot
const SIZES = { d: [1440, 900, 1, false], m: [390, 844, 2, true] };
const BROWSERS = [
  process.env.CAPTURE_BROWSER,
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  '/usr/bin/chromium',
  '/usr/bin/google-chrome',
].filter(Boolean);

const shots = args.map((text) => {
  const [, name, path, size] = /^([^=]+)=(.+)@([^@]+)$/.exec(text) || [];
  if (!name) throw new Error(`not a shot: ${text}`);
  const [width, height, ratio, mobile] = SIZES[size] || [...size.split('x').map(Number), false];
  return { name, url: `${base}/${path}`, width, height, ratio: ratio || 1, mobile: Boolean(mobile) };
});
if (!shots.length) throw new Error('no shot named, see the head of this file');
mkdirSync(out, { recursive: true });

const sleep = (ms) => new Promise((done) => setTimeout(done, ms));

/** Kills a process with everything it started. Windows keeps the children otherwise. */
function kill(child) {
  if (!child || child.exitCode !== null) return;
  try {
    if (process.platform === 'win32') execFileSync('taskkill', ['/T', '/F', '/PID', String(child.pid)], { stdio: 'ignore' });
    else child.kill('SIGKILL');
  } catch { /* already gone */ }
}

class Browser {
  async start() {
    const binary = BROWSERS.find((path) => existsSync(path));
    if (!binary) throw new Error('no Edge or Chrome found, set CAPTURE_BROWSER');
    this.profile = mkdtempSync(join(tmpdir(), 'approach-capture-'));
    this.child = spawn(binary, [
      '--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${this.profile}`, '--use-angle=d3d11', '--enable-gpu',
      '--hide-scrollbars', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--mute-audio', ...extra, 'about:blank',
    ], { stdio: 'ignore' });
    let version;
    for (let k = 0; k < 80 && !version; k++) {
      await sleep(250);
      version = await fetch(`http://127.0.0.1:${port}/json/version`).then((r) => r.json()).catch(() => null);
    }
    if (!version) throw new Error('the browser did not open its DevTools port');
    this.socket = new WebSocket(version.webSocketDebuggerUrl);
    await new Promise((done, fail) => { this.socket.onopen = done; this.socket.onerror = () => fail(new Error('no DevTools socket')); });
    this.waiting = new Map();
    this.id = 0;
    this.errors = [];
    this.socket.onmessage = ({ data }) => {
      const message = JSON.parse(data);
      if (message.method === 'Runtime.exceptionThrown') this.errors.push(message.params.exceptionDetails.exception?.description || message.params.exceptionDetails.text);
      if (message.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(message.params.type)) this.errors.push(message.params.args.map((a) => a.value ?? a.description).join(' '));
      const entry = this.waiting.get(message.id);
      if (!entry) return;
      this.waiting.delete(message.id);
      if (message.error) entry.fail(new Error(message.error.message)); else entry.done(message.result);
    };
  }

  send(method, params = {}, sessionId = undefined) {
    const id = ++this.id;
    return new Promise((done, fail) => {
      this.waiting.set(id, { done, fail });
      this.socket.send(JSON.stringify({ id, method, params, sessionId }));
    });
  }

  stop() {
    try { this.socket?.close(); } catch { /* closed */ }
    kill(this.child);
    try { rmSync(this.profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); } catch { /* the profile is in the temp folder */ }
  }
}

async function take(browser, shot) {
  const { targetId } = await browser.send('Target.createTarget', { url: 'about:blank' });
  const { sessionId } = await browser.send('Target.attachToTarget', { targetId, flatten: true });
  const page = (method, params) => browser.send(method, params, sessionId);
  try {
    await page('Emulation.setDeviceMetricsOverride', { width: shot.width, height: shot.height, deviceScaleFactor: shot.ratio, mobile: shot.mobile });
    if (shot.mobile) await page('Emulation.setTouchEmulationEnabled', { enabled: true });
    browser.errors = [];
    await page('Runtime.enable');
    await page('Page.enable');
    await page('Page.navigate', { url: shot.url });
    const until = Date.now() + wait;
    let state = '';
    while (Date.now() < until && !state) {
      await sleep(200);
      const answer = await page('Runtime.evaluate', { expression: 'document.documentElement.dataset.shot || ""', returnByValue: true });
      state = answer.result.value;
    }
    if (!state) return null;
    await sleep(150);
    const readoff = (await page('Runtime.evaluate', { expression: 'document.documentElement.dataset.readoff || ""', returnByValue: true })).result.value;
    const pixels = (await page('Runtime.evaluate', { expression: 'document.documentElement.dataset.pixels || ""', returnByValue: true })).result.value;
    const answer = ask ? (await page('Runtime.evaluate', { expression: ask, returnByValue: true, awaitPromise: true })).result.value : undefined;
    const { data } = await page('Page.captureScreenshot', { format: 'png' });
    writeFileSync(join(out, `${shot.name}.png`), Buffer.from(data, 'base64'));
    return { state, readoff, pixels, answer, errors: browser.errors.map((text) => text.slice(0, 1500)) };
  } finally {
    await browser.send('Target.closeTarget', { targetId }).catch(() => {});
  }
}

let browser = null;
let failed = 0;
const end = () => { if (browser) browser.stop(); browser = null; };
process.on('SIGINT', () => { end(); process.exit(130); });
try {
  for (const shot of shots) {
    let result = null;
    const began = Date.now();
    for (let k = 0; k < tries && !result; k++) {
      try {
        if (!browser) { browser = new Browser(); await browser.start(); }
        result = await Promise.race([take(browser, shot), sleep(wait + 20000).then(() => null)]);
      } catch (error) {
        console.error(`${shot.name}: ${error.message}`);
      }
      if (!result) end(); // a stuck browser is killed, the next try gets a new one
    }
    if (!result) failed += 1;
    console.log(JSON.stringify({ name: shot.name, state: result ? result.state : 'failed', seconds: Math.round((Date.now() - began) / 100) / 10, readoff: result?.readoff || undefined, pixels: result?.pixels || undefined, answer: result?.answer, errors: result?.errors.length ? result.errors : undefined }));
  }
} finally {
  end();
}
process.exit(failed ? 1 : 0);

// Loads data.json (the only source of figures on this page) and formats numbers.
// The contract is documented in README.md.

const KINDS = ['placeholder', 'demo', 'full'];

function checkReading(reading, where) {
  if (reading === null || reading === undefined) return null;
  if (reading.estimate === null || reading.estimate === undefined) return null;
  for (const key of ['estimate', 'ci_lo', 'ci_hi', 'n_flights']) {
    if (!Number.isFinite(reading[key])) throw new Error(`${where}.${key} is not a number`);
  }
  return reading;
}

function checkEntry(entry, where) {
  if (typeof entry.label !== 'string') throw new Error(`${where}.label is missing`);
  return {
    ...entry,
    busy: checkReading(entry.busy, `${where}.busy`),
    quiet: checkReading(entry.quiet, `${where}.quiet`),
  };
}

/** Validates one data.json payload and fills its optional fields. */
export function parseData(raw) {
  if (!KINDS.includes(raw.data_kind)) throw new Error('data_kind is missing or unknown');
  if (typeof raw.headline !== 'string') throw new Error('headline is missing');
  if (!Array.isArray(raw.classes) || !raw.pooled) throw new Error('classes or pooled missing');
  return {
    ...raw,
    finding_url: raw.finding_url || '../',
    limits: raw.limits || [],
    scope: raw.scope || {},
    classes: raw.classes.map((c, i) => checkEntry(c, `classes[${i}]`)),
    pooled: checkEntry(raw.pooled, 'pooled'),
  };
}

export async function loadData(url) {
  const response = await fetch(url, { cache: 'no-cache' });
  if (!response.ok) throw new Error(`data.json: HTTP ${response.status}`);
  return parseData(await response.json());
}

const MINUS = '\u2212';
const one = new Intl.NumberFormat('en-GB', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});
const whole = new Intl.NumberFormat('en-GB', { maximumFractionDigits: 0 });

/** True when a value prints as 0.0, so it carries no sign and no direction. */
const isZero = (x) => Math.abs(x) < 0.05;

export const fmt = {
  /** 4 -> "4.0", -0.5 -> "−0.5" */
  minutes: (x) => (x < 0 && !isZero(x) ? MINUS : '') + one.format(Math.abs(x)),
  /** 4 -> "+4.0", -0.5 -> "−0.5" */
  signed: (x) => (isZero(x) ? '' : x < 0 ? MINUS : '+') + one.format(Math.abs(x)),
  magnitude: (x) => one.format(Math.abs(x)),
  count: (n) => whole.format(n),
  interval: (r) => `${fmt.minutes(r.ci_lo)} to ${fmt.minutes(r.ci_hi)}`,
  /** The project's comparative wording, with the direction taken from the sign. */
  comparison: (x) => (isZero(x)
    ? 'About the same minutes in the air as the same route in clear weather that month'
    : `${fmt.magnitude(x)} ${x < 0 ? 'fewer' : 'more'} minutes in the air than the same route in clear weather that month`),
  includesZero: (r) => r.ci_lo <= 0 && r.ci_hi >= 0,
};

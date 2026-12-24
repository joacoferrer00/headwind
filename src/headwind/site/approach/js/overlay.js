// The words over the drawing: one title block per sheet, the key, the sheet index
// and the tags above the rulers. Every figure is formatted from data.json.
import { fmt } from './data.js';
import { CAPTIONS } from './weather.js';

const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === false || value === null || value === undefined) continue;
    node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
};

const mark = (hollow, tone = 'air') =>
  el('span', { class: `mark mark--${hollow ? 'hollow' : 'filled'} mark--${tone}`, 'aria-hidden': 'true' });

const toneOf = (entry) => (entry.role === 'descriptive' ? 'descriptive' : 'air');

/** "95% interval 3.0 to 5.0 · 4,000 flights" */
function meta(reading, data) {
  return `${data.interval_level}% interval ${fmt.interval(reading)} \u00b7 ${fmt.count(reading.n_flights)} flights`;
}

function cells(index, total, pairs) {
  return el(
    'dl',
    { class: 'block__cells' },
    el('div', {}, el('dt', {}, 'Sheet'), el('dd', {}, `${index + 1} of ${total}`)),
    ...pairs.map(([term, ...value]) => el('div', {}, el('dt', {}, term), el('dd', {}, ...value))),
  );
}

function reading(value, tone) {
  return el(
    'p',
    { class: `reading reading--${tone}` },
    el('span', { class: 'reading__value' }, fmt.signed(value)),
    ' ',
    el('span', { class: 'reading__unit' }, 'min'),
  );
}

/**
 * The key: how each mark in the scene maps to the data. `data-from` is the first
 * sheet (from 0) where the mark appears; js/main.js hides the line before that.
 */
export function keyList(data, scale) {
  const quietSheet = data.classes.length + 2;
  return el(
    'ul',
    { class: 'key__list' },
    el('li', { 'data-from': 0 }, el('b', {}, 'One lap round the ruler'), ' is one more minute in the air.'),
    el('li', { 'data-from': 1 }, el('b', {}, 'The caliper'), ` spans the ${data.interval_level}% interval.`),
    el('li', { 'data-from': 1 }, mark(false), el('b', {}, 'Filled'), ` aircraft fly ${data.bands.busy.label.toLowerCase()}.`),
    el('li', { 'data-from': quietSheet }, mark(true), el('b', {}, 'Hollow'), ` aircraft fly ${data.bands.quiet.label.toLowerCase()}.`),
    el('li', { 'data-from': 1 }, el('b', {}, 'Each small dart'), ` is ${fmt.count(scale.dartUnit)} flights measured.`),
    el('li', { 'data-from': 0 }, el('span', { class: 'swatch swatch--air' }), 'in the air ', el('span', { class: 'swatch swatch--ground' }), 'on the ground'),
  );
}

function clearBlock(act, i, total, data, scale) {
  const { airports, period } = data.scope;
  return [
    cells(i, total, [['Airports', airports || 'see the finding page'], ['Period', period || 'see the finding page']]),
    data.question ? el('h1', { id: `${act.id}-title`, class: 'question' }, data.question) : el('h1', { id: `${act.id}-title` }, 'The approach'),
    el('p', { class: 'meta' }, 'Clear weather is the baseline: the aircraft goes straight to the runway, with no lap round the ruler.'),
    el('div', { class: 'key key--inline' }, keyList(data, scale)),
    el('p', { class: 'aside' }, 'Aircraft not to scale. Ruler to scale. Scroll to turn the sheet.'),
  ];
}

const zeroLine = (r) => (fmt.includesZero(r) ? ' The interval includes zero.' : '');

function readingBlock(act, i, total, data) {
  const entry = act.entry;
  const tone = toneOf(entry);
  const busy = entry.busy;
  const head = cells(i, total, [
    ['Weather', act.kind === 'pooled' ? 'All pooled kinds' : entry.label],
    ['Months', mark(false, tone), ' Busy'],
  ]);
  const title = el('h2', { id: `${act.id}-title` }, entry.label);
  if (!busy) {
    return [head, title, el('p', { class: 'claim' }, `Too few flights to estimate this one in ${data.bands.busy.label.toLowerCase()}.`)];
  }
  return [
    head,
    title,
    reading(busy.estimate, tone),
    el('p', { class: 'claim' }, `${fmt.comparison(busy.estimate)}.`),
    el('p', { class: 'meta' }, `${meta(busy, data)} \u00b7 ${data.bands.busy.label}, ${data.bands.busy.definition}.${zeroLine(busy)}`),
    entry.note ? el('p', { class: 'meta' }, entry.note) : null,
    CAPTIONS[entry.key] ? el('p', { class: 'aside' }, CAPTIONS[entry.key]) : null,
  ];
}

/**
 * The answer to the second half of the question. The build can state the registered
 * verdict (`difference.verdict`); without it the interval alone decides the wording.
 */
function quietTitle(difference) {
  if (!difference || difference.verdict === 'not_assessable') return 'Too few quiet flights to compare the gap';
  const verdict = difference.verdict || (fmt.includesZero(difference) ? 'inconclusive' : 'yes');
  if (verdict === 'no') return 'In quiet months the gap is about the same';
  if (verdict === 'inconclusive') return 'Smaller gap in quiet months? Not settled';
  return `The gap is ${difference.estimate > 0 ? 'smaller' : 'larger'} in quiet months`;
}

function quietBlock(act, i, total, data) {
  const { bands, pooled, interval_level: level } = data;
  const value = (r) => (r ? el('td', {}, el('b', {}, fmt.signed(r.estimate)), el('small', {}, ` ${fmt.interval(r)}`)) : el('td', {}, 'too few flights'));
  const row = (entry) =>
    el('tr', { class: `tone--${toneOf(entry)}` }, el('th', { scope: 'row' }, entry.label), value(entry.busy), value(entry.quiet));
  const half = (r, band, hollow) => el(
    'div',
    {},
    el('dt', {}, mark(hollow), band.label),
    el('dd', { class: 'pair__value' }, r ? fmt.signed(r.estimate) : 'n/a', r ? el('small', {}, ' min') : null),
    el('dd', { class: 'pair__meta' }, r ? `${fmt.interval(r)} \u00b7 ${fmt.count(r.n_flights)} flights` : 'too few flights'),
  );
  const { difference } = pooled;
  return [
    cells(i, total, [['Weather', 'All pooled kinds'], ['Months', mark(false), ' Busy ', mark(true), ' Quiet']]),
    el('h2', { id: `${act.id}-title` }, quietTitle(difference)),
    el('dl', { class: 'pair' }, half(pooled.busy, bands.busy, false), half(pooled.quiet, bands.quiet, true)),
    difference
      ? el(
        'p',
        { class: 'difference' },
        'Busy minus quiet ',
        el('b', {}, `${fmt.minutes(difference.estimate)} min`),
        el('small', {}, `${level}% interval ${fmt.interval(difference)}.${zeroLine(difference)}`),
      )
      : null,
    el('p', { class: 'meta' }, `Minutes in the air against the same route in clear weather that month. ${bands.quiet.label}, ${bands.quiet.definition}.`),
    el(
      'table',
      { class: 'pairs' },
      el('caption', {}, `By kind of weather, minutes and ${level}% interval`),
      el('thead', {}, el('tr', {}, el('td', {}), el('th', { scope: 'col' }, mark(false), ' Busy'), el('th', { scope: 'col' }, mark(true), ' Quiet'))),
      el('tbody', {}, ...data.classes.map(row)),
    ),
    bands.quiet.limit ? el('p', { class: 'meta' }, `Limit: ${bands.quiet.limit}`) : null,
  ];
}

function endBlock(act, i, total, data) {
  return [
    cells(i, total, [['Drawing', 'Complete'], ['Checked by', 'the finding page']]),
    el('h2', { id: `${act.id}-title`, class: 'headline' }, data.headline),
    data.limits.length ? el('ul', { class: 'limits' }, ...data.limits.map((limit) => el('li', {}, limit))) : null,
    el('p', { class: 'cta' }, el('a', { class: 'button', href: data.finding_url }, 'See the evidence')),
    el('p', { class: 'aside' }, 'This sheet is a drawing of the estimates. The method, the tables and the limits are on the finding page. ', el('a', { href: '?static' }, 'Text version')),
  ];
}

const BLOCKS = { clear: clearBlock, class: readingBlock, pooled: readingBlock, quiet: quietBlock, end: endBlock };

/** Builds one scrolling section per act and returns the section elements. */
export function renderActs(container, acts, data, scale) {
  return acts.map((act, i) => {
    const block = el('article', { class: `block block--${act.kind}` }, ...BLOCKS[act.kind](act, i, acts.length, data, scale).filter(Boolean));
    const section = el('section', { class: 'act', id: act.id, 'aria-labelledby': `${act.id}-title` }, block);
    container.append(section);
    return section;
  });
}

/** Numbered links to every sheet, for keyboards and for the impatient. */
export function renderIndex(nav, acts) {
  const links = acts.map((act, i) =>
    el('li', {}, el('a', { href: `#${act.id}`, 'aria-label': `Sheet ${i + 1}: ${act.name}`, title: act.name }, String(i + 1))));
  nav.append(el('ol', {}, ...links));
  return links.map((li) => li.firstChild);
}

/** A tag above a ruler: the estimate, with a filled or hollow mark. */
export function makeTag(layer, flight, entry) {
  const tone = toneOf(entry);
  const tag = el(
    'p',
    { class: `tag tag--${tone}` },
    mark(flight.hollow, tone),
    el('b', {}, fmt.signed(flight.reading.estimate)),
    el('span', { class: 'tag__unit' }, ' min'),
  );
  layer.append(tag);
  return tag;
}

/** Says why there is no tower where a twin would stand. */
export function makeMissingTag(layer, hollow, entry) {
  const tone = toneOf(entry);
  const tag = el('p', { class: `tag tag--missing tag--${tone}` }, mark(hollow, tone), 'too few flights');
  layer.append(tag);
  return tag;
}

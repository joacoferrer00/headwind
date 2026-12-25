// The words over the picture: one caption per act, the index and the tags beside the rulers. Every figure is formatted from data.json.
import { fmt } from './data.js';

// Said once on the sheet where the weather appears.
const CAPTIONS = {
  thunderstorm: 'The window goes dark and the lamp flickers. A spark finds the tail fin.',
  snow_ice: 'Snow, by way of an eraser.',
  low_visibility: 'A breath of vapour on the paper.',
  strong_wind: 'Somebody opened the window.',
};

const el = (tag, attrs = {}, ...children) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === false || value === null || value === undefined) continue;
    node.setAttribute(key, value);
  }
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
};

/** A dab of the ink a band is drawn in: dark for busy months, diluted for quiet ones. */
const mark = (quiet, tone = 'air') => el('span', { class: `mark mark--${tone}${quiet ? ' mark--quiet' : ''}`, 'aria-hidden': 'true' });

const toneOf = (entry) => (entry.role === 'descriptive' ? 'descriptive' : 'air');

/** "95% interval 3.0 to 5.0 · 4,000 flights" */
function meta(reading, data) {
  return `${data.interval_level}% interval ${fmt.interval(reading)} \u00b7 ${fmt.count(reading.n_flights)} flights`;
}

const eyebrow = (...text) => el('p', { class: 'eyebrow' }, ...text);

function reading(value, tone) {
  return el(
    'p',
    { class: `reading reading--${tone}` },
    el('span', { class: 'reading__value' }, fmt.signed(value)),
    ' ',
    el('span', { class: 'reading__unit' }, 'min'),
  );
}

function clearBlock(act, data) {
  const { airports, period } = data.scope;
  return [
    eyebrow([airports, period].filter(Boolean).join(', ')),
    data.question ? el('h1', { id: `${act.id}-title`, class: 'question' }, data.question) : el('h1', { id: `${act.id}-title` }, 'The approach'),
    el('p', { class: 'meta' }, 'In bad weather the aircraft winds its ink round the ruler: one lap is one more minute in the air. In clear weather, the baseline, it rolls straight in.'),
    data.pooled.busy ? el('p', { class: 'meta now' }, `On the ruler now: ${data.pooled.label.charAt(0).toLowerCase()}${data.pooled.label.slice(1)}, ${data.bands.busy.label.toLowerCase()}.`) : null,
    el('p', { class: 'cue' }, 'Scroll to fly'),
  ];
}

/** A part of a caption that opens at a stage of the flight: `weather`, `figure` or `interval` (STAGES in js/scene.js). */
const reveal = (stage, ...children) => el('div', { class: `reveal reveal--${stage}` }, el('div', {}, ...children));

const zeroLine = (r) => (fmt.includesZero(r) ? ' The interval includes zero.' : '');

function readingBlock(act, data) {
  const { entry } = act;
  const tone = toneOf(entry);
  const { busy } = entry;
  const title = el('h2', { id: `${act.id}-title` }, entry.label);
  const head = eyebrow(mark(false, tone), data.bands.busy.label);
  if (!busy) {
    return [head, title, el('p', { class: 'claim' }, `Too few flights to estimate this one in ${data.bands.busy.label.toLowerCase()}.`), entry.note ? el('p', { class: 'meta' }, entry.note) : null];
  }
  return [
    head,
    title,
    reveal('figure', reading(busy.estimate, tone), el('p', { class: 'claim' }, `${fmt.comparison(busy.estimate)}.`)),
    reveal(
      'interval',
      el('p', { class: 'meta' }, `${meta(busy, data)}.${zeroLine(busy)}`),
      act.kind === 'pooled' ? el('p', { class: 'meta' }, `${data.bands.busy.label}, ${data.bands.busy.definition}.`) : null,
      act.first ? el('p', { class: 'meta' }, 'Count the laps, or read the blue needle on the ruler. The dark edges of the brass caliper mark the ends of the interval.') : null,
      entry.note ? el('p', { class: 'meta' }, entry.note) : null,
    ),
    CAPTIONS[entry.key] ? reveal('weather', el('p', { class: 'aside' }, CAPTIONS[entry.key])) : null,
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

function quietBlock(act, data) {
  const { bands, pooled, interval_level: level } = data;
  const value = (r) => (r ? el('td', {}, el('b', {}, fmt.signed(r.estimate)), el('small', {}, ` ${fmt.interval(r)}`)) : el('td', {}, 'too few flights'));
  const row = (entry) =>
    el('tr', { class: `tone--${toneOf(entry)}` }, el('th', { scope: 'row' }, entry.label), value(entry.busy), value(entry.quiet));
  const half = (r, band, hollow) => el(
    'div',
    { class: hollow ? 'late' : null },
    el('dt', {}, mark(hollow), band.label),
    el('dd', { class: 'pair__value' }, r ? fmt.signed(r.estimate) : 'n/a', r ? el('small', {}, ' min') : null),
    el('dd', { class: 'pair__meta' }, r ? `${fmt.interval(r)} \u00b7 ${fmt.count(r.n_flights)} flights` : 'too few flights'),
  );
  const { difference } = pooled;
  return [
    eyebrow(pooled.label),
    reveal('until', el('h2', { id: `${act.id}-title` }, 'Is the gap smaller in quiet months?')),
    reveal('interval', el('h2', {}, quietTitle(difference))),
    el('dl', { class: 'pair' }, half(pooled.busy, bands.busy, false), half(pooled.quiet, bands.quiet, true)),
    reveal(
      'interval',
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
        'details', // open on a wide page (js/scene.js), one tap away on a phone
        { class: 'kinds' },
        el('summary', {}, 'By kind of weather'),
        el(
          'table',
          { class: 'pairs' },
          el('caption', {}, `By kind of weather, minutes and ${level}% interval`),
          el('thead', {}, el('tr', {}, el('td', {}), el('th', { scope: 'col' }, mark(false), ' Busy'), el('th', { scope: 'col' }, mark(true), ' Quiet'))),
          el('tbody', {}, ...data.classes.map(row)),
        ),
      ),
      bands.quiet.limit ? el('p', { class: 'meta' }, `Limit: ${bands.quiet.limit}`) : null,
    ),
  ];
}

function endBlock(act, data) {
  return [
    el('h2', { id: `${act.id}-title`, class: 'headline' }, data.headline),
    data.limits.length ? el('ul', { class: 'limits' }, ...data.limits.map((limit) => el('li', {}, limit))) : null,
    el('p', { class: 'cta' }, el('a', { class: 'button', href: data.finding_url }, 'See the evidence')),
    el('p', { class: 'meta' }, 'This page is a picture of the estimates. The method and the tables are on the finding page. ', el('a', { href: '?static' }, 'Text version')),
  ];
}

const BLOCKS = { clear: clearBlock, class: readingBlock, pooled: readingBlock, quiet: quietBlock, end: endBlock };

/** Builds one scrolling section per act and returns the section elements. */
export function renderActs(container, acts, data) {
  const firstReading = acts.find((act) => act.entry && act.entry.busy);
  return acts.map((act) => {
    const block = el('article', { class: `block block--${act.kind}` }, ...BLOCKS[act.kind]({ ...act, first: act === firstReading }, data).filter(Boolean));
    const section = el('section', { class: `act act--${act.kind}`, id: act.id, 'aria-labelledby': `${act.id}-title` }, el('div', { class: 'act__pin' }, block));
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

/** A tag beside a ruler, at the height of the estimate. */
export function makeTag(layer, value, entry, quiet) {
  const tone = toneOf(entry);
  const tag = el('p', { class: `tag tag--${tone}` }, mark(quiet, tone), el('b', {}, fmt.signed(value.estimate)), el('span', { class: 'tag__unit' }, ' min'));
  layer.append(tag);
  return tag;
}

/** Says why no aircraft stands beside a ruler. */
export function makeMissingTag(layer) {
  const tag = el('p', { class: 'tag tag--missing' }, 'too few flights');
  layer.append(tag);
  return tag;
}

# The approach

**Concept.** The control tower is a giant triangular scale ruler graduated in minutes, standing on a sheet of drafting paper, and an oversized aircraft has to wind its ink trail round it before it may land: one lap for every extra minute in the air, compared with the same route in clear weather that month. The weather is stationery misbehaving on the desk (a thunderstorm is an angry pencil scribble, snow is hole-punch confetti, fog is tracing paper laid over the runway, wind blows loose sheets across the drawing), and the 95% interval is a caliper clamped on the ruler. Busy months are flown by a filled blue aircraft and quiet months by its hollow twin on a parallel ruler, so the comparison is two coils of thread side by side, read against the same ticks.

This is an opt-in showpiece served at `/headwind/approach/`, beside the finding page. A compact version ("Hero mode" below) opens the landing page on top of its static chart, and the page stays complete without it; the reasons are in `docs/adr/0008-approach-showpiece-threejs.md`.

## View it

```bash
python -m http.server 8765 --bind 127.0.0.1 --directory src/headwind/site/approach
```

Open http://127.0.0.1:8765/ . Add `?static` to see the text version. The page needs a server (ES modules and `fetch` do not run from `file://`).

## Files

| Path | Published | What it is |
|---|---|---|
| `index.html` | yes | Page shell and the generated text version |
| `approach.css` | yes | Tokens (paper, ink, blue, ochre, grey) and the layout of the title blocks |
| `data.json` | yes | The only source of figures. Placeholder until the main build writes it |
| `js/main.js` | yes | Boot, feature check, scroll to act, render loop |
| `js/encoding.js` | yes | Every mapping from a number to geometry. Start reading here |
| `js/station.js` | yes | One weather station: ruler, runway, caliper, flights |
| `js/aircraft.js` | yes | The aircraft and the darts, built from code |
| `js/world.js` | yes | Sheet, grid, ruler, runway, lettering, hills, orthographic camera |
| `js/weather.js` | yes | The stationery that plays the weather |
| `js/overlay.js` | yes | Title blocks, key, sheet index, tags |
| `js/hero.js` | yes | The compact version for the landing page, see "Hero mode" |
| `js/data.js` | yes | Loads and validates `data.json`, formats numbers |
| `js/kit.js` | yes | Palette read from the CSS tokens, materials, hatched shadows |
| `vendor/` | yes | three.js 0.188.0, its `LICENSE` and `VERSION` |
| `hero-test.html` | no | Mounts the hero in a 16:9 box and in a 390 px wide 4:5 box |
| `tools/` | no | Two standard-library Python scripts, see below |

The site build should copy everything except `tools/`, `hero-test.html` and this README.

## Data contract: `data.json`

The page fetches `./data.json` at runtime. No figure is written in the scene, the copy or the key: all of them come from this file. Strings are shown as given, so they must follow the project's writing rules.

```json
{
  "schema": 1,
  "data_kind": "placeholder",
  "finding_url": "../",
  "interval_level": 95,
  "headline": "...",
  "question": "...",
  "scope": { "airports": "...", "period": "..." },
  "bands": {
    "busy":  { "label": "Busy months",  "definition": "when the airport handled ..." },
    "quiet": { "label": "Quiet months", "definition": "when the airport handled ...", "limit": "..." }
  },
  "classes": [
    {
      "key": "thunderstorm",
      "label": "Thunderstorm",
      "role": "pooled",
      "note": null,
      "busy":  { "estimate": 4.0, "ci_lo": 3.0, "ci_hi": 5.0, "n_flights": 4000 },
      "quiet": { "estimate": 2.0, "ci_lo": 1.0, "ci_hi": 3.0, "n_flights": 1000 }
    }
  ],
  "pooled": {
    "label": "...",
    "busy":  { "estimate": 3.0, "ci_lo": 2.5, "ci_hi": 3.5, "n_flights": 12000 },
    "quiet": { "estimate": 1.5, "ci_lo": 0.5, "ci_hi": 2.5, "n_flights": 4000 },
    "difference": { "estimate": 1.5, "ci_lo": 0.0, "ci_hi": 3.0, "verdict": "inconclusive" }
  },
  "limits": ["..."]
}
```

| Field | Type | Meaning |
|---|---|---|
| `schema` | integer | Contract version, currently 1 |
| `data_kind` | `"placeholder"`, `"demo"` or `"full"` | Anything other than `"full"` shows the notice "Illustrative numbers. The measured results are on the main page." |
| `finding_url` | string | Link target of every link back to the finding page |
| `interval_level` | integer | Level of the intervals in percent, printed wherever an interval is named |
| `headline` | string | The headline sentence of the finding, shown on the last sheet and in the text version |
| `question` | string | The question of the project. Title of the first sheet, and printed in the text version. `render_static.py` fails without it |
| `scope.airports`, `scope.period` | string | Which airports and which years, printed on the first sheet and in the text version. Required in the same way |
| `bands.busy`, `bands.quiet` | object | `label` names the band, `definition` completes "Busy months, ..." and must start with "when". `bands.quiet.limit` is optional and is printed after "Limit:" on the quiet sheet |
| `classes[]` | array | One weather station per entry, in page order |
| `classes[].key` | string | Picks the weather prop: `thunderstorm`, `snow_ice`, `low_visibility`, `strong_wind`. An unknown key gets a station with no prop |
| `classes[].label` | string | Display name |
| `classes[].role` | `"pooled"` or `"descriptive"` | Descriptive classes are drawn in grey and stay outside the pooled estimate |
| `classes[].note` | string or null | One sentence shown under the reading, for example why a class is descriptive |
| `busy`, `quiet` | reading or null | Null, or a null `estimate`, means not estimable: no ruler is drawn and the text says "too few flights" |
| reading `estimate` | number | Extra minutes in the air against the same route in clear weather that month. May be negative |
| reading `ci_lo`, `ci_hi` | number | Ends of the interval, in minutes |
| reading `n_flights` | integer | Flights behind the estimate (treated arrivals) |
| `pooled` | object | Same shape as a class, without `key`, `role` and `note`. `label` is its display name |
| `pooled.difference` | object or null | Busy minus quiet with its interval, printed on the quiet sheet when present. It is the class-standardised difference, so it can depart a little from subtracting the two pooled estimates |
| `pooled.difference.verdict` | `"yes"`, `"no"`, `"inconclusive"`, `"not_assessable"` or absent | Verdict of the registered rule for the traffic comparison. It picks the title of the quiet sheet. The full build should set it: when it is absent the title depends only on whether the interval includes zero, which is weaker than the registered rule. The placeholder leaves it out |
| `limits` | array of strings | Limits printed on the last sheet and in the text version |

Mapping from the exports of the main build (section 6.4 of the plan): `penalty.json` rows with `role = arrival` give the readings (`scope` class or pooled, `band` high for `busy` and low for `quiet`, `n_treated` for `n_flights`, a null estimate where fewer than 30 flights remain); the `l_standardised` difference row gives `pooled.difference`; `meta.json` gives `data_kind` and `headline`.

After writing `data.json`, the build must refresh the text version:

```bash
python src/headwind/site/approach/tools/render_static.py
python src/headwind/site/approach/tools/render_static.py --check   # exits 1 when index.html is stale
```

## How the data is drawn

All of it is computed in `js/encoding.js`.

| Data | In the scene |
|---|---|
| Extra minutes in the air | Laps of ink round the ruler. One lap is one minute, and each lap climbs one tick, so the coil can be counted or read against the ruler. Ink length and the time the flight takes on screen both grow with the minutes |
| Interval | A caliper clamped on the ruler from `ci_lo` to `ci_hi`, with a slider pointing at the estimate, and a dashed continuation of the coil up to `ci_hi` |
| Busy or quiet months | Filled aircraft, ink and caliper for busy months; hollow ones for quiet months, on a twin ruler to the left. Same convention as the finding page |
| Flights behind an estimate | Small darts circling the ruler. The key states how many flights one dart stands for; the unit is chosen from the largest count in the file |
| Clear weather | The baseline: zero laps, a straight glide |
| Time on the ground | The rollout on the runway is drawn in ochre. It carries no number |
| Descriptive class | Grey instead of blue |

The camera is orthographic so that a tick has the same height on screen everywhere on the sheet. The minute axis is shared by all rulers and is derived from the smallest `ci_lo` and the largest `ci_hi` in the file. Weather props, hills, the pencil and the lettering carry no data.

The laps are a drawing convention. Tracked time can grow through slower speeds or longer vectors as much as through holding, and the page makes no claim about why the minutes differ.

## Acts

Each act is one screen of scroll with its own title block: clear weather, one sheet per entry of `classes`, the pooled estimate, the quiet months, and an end sheet with the headline and "See the evidence". A flight starts when its sheet is reached and stays drawn afterwards. Only the station being read stands on the sheet; the others shrink into it. The weather sheets take turns between four camera angles. The quiet sheet shows the pooled pair square on, so the two rulers are level, and each tag hangs at the height of its estimate. The end sheet shows the whole row on wide screens and the pooled pair on narrow ones. The key lists a mark from the first sheet where it appears.

A value that rounds to 0.0 is printed without a sign and worded "about the same minutes". An interval that touches zero says so. A reading with too few flights leaves a dashed tag where its ruler would stand.

## Robustness

- The document is the text version first. An inline probe checks for WebGL 2 before first paint, and `js/main.js` swaps in the scene only after `data.json` loads and the renderer starts. No JavaScript, no WebGL, a failed fetch, a lost WebGL context or `?static` all leave the text version, which holds the headline, every figure and the link.
- `prefers-reduced-motion: reduce`: no animation loop runs. Each sheet is drawn once as a finished frame and redrawn only on scroll or resize.
- Rendering stops while the tab is hidden. Device pixel ratio is capped at 2.
- Checked by eye at 1440x900 and 390x844. Measured 56 to 57 frames per second on every sheet on an Intel Iris Xe at 1440x900, device pixel ratio 1.
- No web font, no CDN, no third-party request. Text is system serif for display and system sans with tabular figures for numbers.

## Hero mode

`js/hero.js` draws the same world inside one element of another page, for the top of the landing page.

```html
<div id="hero" style="aspect-ratio: 16 / 9; overflow: hidden"><svg>...static chart...</svg></div>
<script type="module">
  const data = await (await fetch('./approach/data.json')).json();
  const { mountHero } = await import('./approach/js/hero.js');
  const dispose = mountHero(document.getElementById('hero'), data);
</script>
```

- `mountHero(slotElement, data)` takes the `data.json` shape above and returns a function that stops the scene, frees the GPU and puts the slot's own content back.
- The pooled reading flies first, busy months and then their quiet twin, and the weather classes follow in a loop. A pair holds for four seconds after it lands.
- The slot needs a size from CSS. It keeps its content until a first frame has been drawn. Without WebGL 2, with invalid data or after a lost context, the static picture stays or comes back.
- It stops while the slot is off screen or the tab is hidden, caps the device pixel ratio at 2, and draws one finished pooled pair with no animation under `prefers-reduced-motion`.
- The only text in it is the ruler. The host page supplies the headline, the figures and the notice when `data_kind` is not `full`. For a caption, listen for `headwind:reading`: it bubbles from the slot with `detail: { key, label }` each time another reading takes the desk (`key` is `pooled` or a class key). Attach the listener before mounting, because the first event fires during the call.
- It needs no stylesheet. The palette comes from the tokens of `approach.css` when all of them are defined on the page, and from the same values in `js/kit.js` otherwise.
- It loads three.js, so import it after the headline has painted.

Check both shapes at http://127.0.0.1:8765/hero-test.html . Two heroes at once run at 56 frames per second on the same machine.

## Vendored three.js

`vendor/` holds three.js 0.188.0 (MIT). That release ships its ES module build unminified and split in two files, 2.2 MB together, so `tools/vendor_three.py` copies both with comments and insignificant whitespace removed: 590 KB (`three.core.js`) and 535 KB (`three.module.js`). No identifier is renamed. The stripped build was compared with upstream in Node: same 443 exports, identical shader sources, identical output for a set of geometry and camera calls.

```bash
python src/headwind/site/approach/tools/vendor_three.py path/to/node_modules/three
```

## Weight

About 1.23 MB transferred without compression, of which 1.13 MB is three.js. The largest file is 590 KB. With the gzip that GitHub Pages applies the page is about 260 KB.

## Known gaps

- No automated visual test. Layout and motion are checked by eye.
- The tokens in `approach.css` duplicate the palette of the finding page, and `js/kit.js` repeats them as defaults for the hero. If `tokens.css` of the main site changes, change them in both files.
- Readings far above ten minutes make the laps very tight, because the ruler keeps its height and rescales its ticks.

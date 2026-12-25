# The approach

**Concept.** The control tower is a triangular scale ruler graduated in minutes, standing on a sheet of drafting paper on a real desk by a window. A model airliner winds a trail of wet ink round it: one lap for every extra minute in the air, compared with the same route in clear weather that month. The weather is the desk misbehaving. The lamp flickers and a spark jumps to a wing tip, eraser crumbs fall as snow, vapour lies on the paper, loose sheets blow past. A brass caliper on the ruler spans the interval. Quiet months stand beside busy ones on a second ruler, in the same ink with water in it.

It should pass for a photographed miniature set. The light comes from Cycles: Blender bakes what falls on the sheet and the desk, what an object on the set sees around it, and the room behind. The page adds only what moves. `blender/render.py -- poster` renders the opening view of the page in Cycles, to hold the two pictures side by side.

This is an opt-in showpiece served at `/headwind/approach/`, beside the finding page. A compact version ("Hero mode" below) opens the landing page on top of its static chart, and the page stays complete without it; the reasons are in `docs/adr/0008-approach-showpiece-threejs.md`.

## View it

```bash
python -m http.server 8765 --bind 127.0.0.1 --directory src/headwind/site/approach
```

Open http://127.0.0.1:8765/ . The page needs a server (ES modules and `fetch` do not run from `file://`).

## Debug parameters

| Parameter | Effect |
|---|---|
| `?shot=<act>&p=<0..1>` | Freezes one act at one progress. `<act>` is its number (1 to n) or its name: `clear`, a class key, `pooled`, `quiet`, `end`. When the frame is final, `<html data-shot="ready">` and the title `ready` are set. A page that fell back to text sets `data-shot="text"` |
| `&q=<0..1>` | With `shot`: progress of the passage to the next act. The index and the caption change hands together at 0.5 |
| `&t=<seconds>` | With `shot`: the moment of the frozen clock. The default is a good moment for each weather, in `MOMENT` of `js/weather.js`. The spark of the storm is in the air at `t=20.86` |
| `?tier=<name>` | Pins the quality tier and turns the probe off. A frozen shot is drawn in `medium` when none is named, because that is what a common laptop settles in. Tiers: `fine`, `full`, `medium`, `lean`, `light` |
| `&intro=<0..1>` | With `shot=clear`: how much of the opening flight has been flown. 1 when left out. `intro=0` is the parked aircraft of the still |
| `&check` | With `shot`: finds the top lap in the pixels. The frame is drawn with and without ink, and `<html data-pixels>` gets the graduation at which the two first differ |
| `&resize=1` | With `shot`: resizes the frame before the shot, to catch a picture that does not survive it |
| `?debug` | Puts the stage, the flights, the bottle, the acts and the draw function on `window.approach` |
| `?static` | The text version |
| `hero-test.html?shot=1` | The hero with its first pair finished. `&only=wide` or `&only=tall` mounts one box, `?fallback` none. `data-shot` becomes `text` when the boxes keep their static picture (reduced motion, no WebGL 2, invalid data), so the capture tool can check that too with `--flags "--force-prefers-reduced-motion"` or `--flags "--disable-3d-apis"` |

Captures at both sizes, with a time limit, a retry and a kill of a stuck browser:

```bash
node tools/capture.mjs --out shots "d6=index.html?shot=pooled&p=0.9@d" "m6=index.html?shot=pooled&p=0.9@m"
```

Each line it prints has the errors of the browser console, if any, and `readoff`: the estimate of each coil and the number that its top lap shows against the scale in that very frame (`readOff` in `js/flight.js`). The two should agree within 0.1 once the act has settled. `readoff` follows the planned route through the camera, so it tests the view for parallax and says nothing about how the coil was drawn. In the middle of a flight it already names the lap that will come. Add `&check` to a settled shot (`p` 0.95) to read the top lap from the picture itself: the line then also has `pixels`, which should agree within 0.1 as well.

A single desktop picture without the tool:

```bash
msedge --headless=new --use-angle=d3d11 --enable-gpu --hide-scrollbars --window-size=1440,900 \
  --screenshot=out.png "http://127.0.0.1:8765/index.html?shot=thunderstorm&p=0.9"
```

`js/shutter.js` holds the browser until the frame is final, so this works with or without `--virtual-time-budget` (8 of 8 runs finished with a budget of 9000). Edge does not open windows as narrow as 390 px, so phone captures need the tool above.

## Files

| Path | Published | What it is |
|---|---|---|
| `index.html` | yes | Page shell, the still and the generated text version |
| `approach.css` | yes | Colour tokens and the captions |
| `data.json` | yes | The only source of figures. Placeholder until the main build writes it |
| `assets/` | yes | Models, textures and baked light from the Blender pipeline, and the still. Built by `blender/`, never edited here. Its README lists nodes, pivots and materials |
| `js/main.js` | yes | The entry point of the page. A small gate: it loads the scene and three.js only when the browser can and may show them |
| `js/scene.js` | yes | Acts, scroll, props and render loop of the page |
| `js/hero.js` | yes | The entry point of the landing page, a gate of the same kind, see "Hero mode" |
| `js/hero-scene.js` | yes | The pair of rulers of the landing page |
| `js/encoding.js` | yes | Every mapping from a number to geometry. Start reading here |
| `js/stage.js` | yes | Renderer, asset loading, the baked surroundings and room, sun and lamp, soft shadows, quality tiers |
| `js/surfaces.js` | yes | What the light maps do in the shaders, and wear: paper fibre, oak pores, scratches, dust, the window pattern, contact shade |
| `js/post.js` | yes | The film: occlusion, contact shadows, mist, bokeh, glow, AgX, temporal accumulation, sharpening, grain |
| `js/bottle.js` | yes | The glass and ink of the bottle, traced in its own shader |
| `js/lens.js` | yes | Framed views, the handheld camera, focus |
| `js/flight.js` | yes | Ruler, aircraft on its stand, ink and caliper of one reading |
| `js/weather.js` | yes | Light and props of each kind of weather |
| `js/overlay.js` | yes | Captions, index and tags |
| `js/probe.js` | yes | Chooses the tier from frame times |
| `js/shutter.js` | yes | Holds headless captures until the frame is final |
| `js/data.js` | yes | Loads and validates `data.json`, formats numbers |
| `vendor/` | yes | three.js 0.188.0 as one bundle, its `LICENSE` and `VERSION` |
| `hero-test.html` | no | Mounts the hero in a 4:3 box and in a 390 px square box |
| `tools/` | no | `capture.mjs`, `render_static.py` and `vendor_three.mjs` |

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
| `headline` | string | The headline sentence of the finding, shown in the last act and in the text version |
| `question` | string | The question of the project. Title of the first act, and printed in the text version. `render_static.py` fails without it |
| `scope.airports`, `scope.period` | string | Which airports and which years, printed on the first act and in the text version. Required in the same way |
| `bands.busy`, `bands.quiet` | object | `label` names the band, `definition` completes "Busy months, ..." and must start with "when". `bands.quiet.limit` is optional and is printed after "Limit:" in the quiet act |
| `classes[]` | array | One act per entry, in page order |
| `classes[].key` | string | Picks the weather: `thunderstorm`, `snow_ice`, `low_visibility`, `strong_wind`. An unknown key gets calm weather |
| `classes[].label` | string | Display name |
| `classes[].role` | `"pooled"` or `"descriptive"` | Descriptive classes are drawn in black ink and stay outside the pooled estimate |
| `classes[].note` | string or null | One sentence shown under the reading, for example why a class is descriptive |
| `busy`, `quiet` | reading or null | Null, or a null `estimate`, means not estimable: no aircraft flies and the text says "too few flights" |
| reading `estimate` | number | Extra minutes in the air against the same route in clear weather that month. May be negative |
| reading `ci_lo`, `ci_hi` | number | Ends of the interval, in minutes |
| reading `n_flights` | integer | Flights behind the estimate (treated arrivals) |
| `pooled` | object | Same shape as a class, without `key` and `role`. `label` is its display name, and `note` says when the pair counts only the routes flown in both periods |
| `pooled.difference` | object or null | Busy minus quiet with its interval, printed in the quiet act when present. It is the class-standardised difference, so it can depart a little from subtracting the two pooled estimates |
| `pooled.difference.verdict` | `"yes"`, `"no"`, `"inconclusive"`, `"not_assessable"` or absent | Verdict of the registered rule for the traffic comparison. It picks the title of the quiet act. The full build should set it: when it is absent the title depends only on whether the interval includes zero, which is weaker than the registered rule. The placeholder leaves it out |
| `limits` | array of strings | Limits printed in the last act and in the text version |

Mapping from the exports of the main build (section 6.4 of the plan): `penalty.json` rows with `role = arrival` give the readings (`scope` class or pooled, `band` high for `busy` and low for `quiet`, `n_treated` for `n_flights`, a null estimate where fewer than 30 flights remain); the `l_standardised` difference row gives `pooled.difference`; `meta.json` gives `data_kind` and `headline`.

After writing `data.json`, the build must refresh the text version:

```bash
python src/headwind/site/approach/tools/render_static.py
python src/headwind/site/approach/tools/render_static.py --check   # exits 1 when index.html is stale
```

## How the data is drawn

All of it is computed in `js/encoding.js`, in metres.

| Data | In the scene |
|---|---|
| Extra minutes in the air | Laps of ink round the ruler. One lap is one minute and climbs one graduation, so the coil can be counted or read against the ruler. The lower laps are there to be counted: one that would run through a numeral steps aside, by up to half a graduation (`sidestep`). The top lap is never moved. It runs level for its last fifth, at the height of the estimate, and the camera settles with its lens at that height. So the lap crosses the scale at the estimate, with no parallax to correct for. Each numeral of the ruler stands on the line of its graduation, so a lap that lies along the line leaves the numeral free. The ink always ends at the same side of the ruler, and the start of the coil turns to make up the fraction of a lap. The ink always leaves the sheet at the same place in front and rises along the circle to the 0 where the count begins, so no end hangs in the air. A negative estimate winds down from 0 |
| The estimate on the scale | A blue arrow on the outer edge of the caliper points at the estimate, and the tag stands at the same height. Views with two rulers put the lens between the two readings, where each coil reads within 0.1 of a minute of its estimate |
| Interval | A caliper with two slim brass clips. Each carries a dark blade across the ticks, and the blades end exactly at `ci_lo` and `ci_hi` |
| Busy or quiet months | Dark ink on the ruler with the blue flute, or diluted ink on a second ruler with a pale flute |
| Clear weather | The baseline: zero laps, a straight line on the runway. The page opens on the pooled reading of busy months, with its tag and a line in the caption that names it, and the first scroll takes that ink off again |
| Descriptive class | Black ink, outside the blue of the pooled estimate |
| Flights behind an estimate | Stated in the caption, not drawn |

The ruler is a printed object with a fixed scale from 0 to 12 minutes. It fits values from -1.3 to 12.4; anything beyond is held at that end, while the caption and the tag still print the true figure. At rest every aircraft stands on a steel rod in the same pose, to the left of its ruler, so it never covers the scale. The weather, the props and the drawing on the paper carry no data.

The laps are a drawing convention. Tracked time can grow through slower speeds or longer vectors as much as through holding, and the page makes no claim about why the minutes differ.

## Acts

Clear weather, one act per entry of `classes`, the pooled estimate, the quiet months, and an end with the headline and "See the evidence". Each act is a tall section with a pinned caption. On arrival the aircraft takes off by itself and winds the pooled reading in seven seconds, so that the idea is on the first screen; scrolling unwinds it to the runway, with the whole ruler in view from first to last. The scene is a function of the act, its progress `p`, the passage `q` to the next act and the clock, so scrolling back rewinds it. The flight ends at `p` 0.62, the caliper closes by 0.74, and the reading holds until the act ends. Near two fifths of an act the lens goes in close while the aircraft comes round (`closeUp` in `js/scene.js`), then pulls back to read the scale. A caption opens with its picture: the title at the handover, then the line about the weather, the figure when the last lap is flown and the interval when the caliper closes (`STAGES`). The index and deep links (`#sheet-3`) land where the reading is complete.

## How it is lit and shot

- Baked by Cycles (`blender/bake.py`, read as `assets/bake.json` says): light maps of the sheet and the desk, one for the sun with the shadows of everything that stands still and one for the room and the white card; a panorama from the middle of the set, sunlit sheet included, which lights and reflects in whatever moves; and a cut of the 4k room for the backdrop.
- Live: one sun from the direction of the bake, with its window bars and leaves (`COOKIE` in `js/surfaces.js`), for the shadows of the rulers, the aircraft and the ink. The storm pulls a desk lamp down into the picture (`makeLampHead` in `js/stage.js`): its light falls off across the sheet and throws its own shadows. The spark is a light too, close to the tail fin. Both stay in the scene at zero, because a change in the number of lights would recompile every shader.
- Two things are too small and too bright for the panorama: the strip of open sky above the blind and the mouth of the lamp. `HOT` in `js/surfaces.js` adds them to the reflections of every shiny surface, which gives the crown of the fuselage its streak and brass, ink and glass their pinpoints. The strip is a direction, so it belongs to no bake. Under the lamp the same place adds the lamplit sheet, which metals would otherwise miss.
- The ink is one opaque round tube of 1.05 mm mean radius, as in the stills, and its width stays within a tenth of that. It drifts by a millimetre in radius and sags by half of one, except on the level stretch that is read. Its skin is wetter here and drier there and it ripples, which breaks up the highlight. Up to three drops hang from the lower laps. The far side of a lap is drawn a little finer. It flattens into a bead only where it touches the sheet. In clear weather it is a wet line on the runway.
- The spark is a card that faces the lens. Each pixel takes its light from its distance to a broken line, so the core has no polygon edge. The halo is tight and the glow of the film is held back during the flash, so the light on the print comes from the light alone.
- The ruler is lit by the sun and the panorama, with a gradient on top (`UPRIGHT` in `js/surfaces.js`): lighter towards the window, darker at the foot. The flute has the long bright line of a brushed hollow, and the arrises are chipped here and there.
- Before the film is developed a wide, weak veil is added: light of the window scattered in the lens. A sharp edge in front of the window also takes a little of the light behind it.
- The set in `SET.props` of `js/encoding.js` and `LIVE` of `blender/paths.py` must match, or the baked shadows point at nothing.
- The grade is AgX with the contrast, pivot and display power fitted to a ramp sent through Blender. On the opening view, luminance lands within 9 levels of 255 of the Cycles render at every percentile from 0.1 to 95.
- Nothing is clean: the paper has fibre, cockle, smudges and the ghost of an erased line, the oak has pores and dust, the ruler has scratches under its lacquer, and the bottle has a label and a fingerprint. All of it is procedural and adds no file.
- Shadows widen with the distance to whatever casts them. Each blocker is tested against the cone of the sun, which keeps the thin shadow of the ink (`SOFT_SHADOW` in `js/stage.js` replaces a chunk of three.js; the page falls back to text if an upgrade changes that chunk).
- Where things touch, a march through the depth buffer towards the sun and a soft dark patch under wheels, ruler and props add the last bit of shade.
- The scene is drawn without multisampling, with a sub-pixel shift per frame, and accumulated over time with reprojection. That smooths edges and the noise of shadows, occlusion and mist together. A frozen shot draws 28 frames before it is final.
- The bokeh follows the thin lens equation, with the aperture and focus of each view in metres. The set is shot stopped down, so that aircraft, coil and scale hold together, and what lies beyond the desk is blurred as by a wider aperture (`room` in `js/lens.js`). No single real lens does both. What lies behind the focus and what lies in front are gathered apart, so a blurred background never bleeds round a sharp edge. The arc writes 0 in alpha, which keeps it out of the blur.
- A loose sheet is drawn at six moments, each on its own share of the pixels. The last has half of them, as when a flash ends the exposure: the leading edge is crisp and the others trail off along the way it flies.
- Blurred edges are not sharpened (alpha of the developed picture in `js/post.js`), or they would get a rim. Grain fades out towards white.
- The backdrop is one picture, looked up by where the lens stands: the window as a flat wall 3.4 m away and the plants at 2.5 m, so both shift against the desk when the camera moves (`ROOM` in `js/stage.js`).
- The mist is a layer of 2 to 5 cm that gathers round the foot of the ruler and runs thin at the edges of the sheet, marched along each ray, and it takes the shadow of the sun and of the window bars.
- The ink never gets thinner than a set width on screen, so a far lap stays a line.
- The glass of the bottle is traced analytically in one shader. The transmission of three.js would draw the whole scene twice.

## Quality tiers

| Tier | Share of the pixel ratio | Bokeh | Samples of bokeh, occlusion and mist | Shadow map of the sun |
|---|---|---|---|---|
| `fine` | 1.3 | yes | all | 2048 |
| `full` | 1 | yes | all | 2048 |
| `medium` | 1 | yes | a third to two thirds | 1024, half the looks |
| `lean` | 0.8 | yes | less | 1024, half the looks |
| `light` | 0.75 | the room and the far desk only | less | 1024, half the looks |

`medium` gives up samples and keeps the resolution, so the numerals stay as sharp as in `full`. The accumulation hides most of the difference while the picture holds still.

The pixel ratio is capped at 1.5, and at 2 on a page so small that this is at most 1.6 million pixels, which is a phone. A picture drawn smaller than the screen is sharpened less, and the sharpening never goes past the darkest and lightest neighbour, so no edge gets a ring. The light tier keeps the bakes, the exposure and the grade.

Every device starts in `full`. `js/probe.js` keeps the median of the last 32 frames of the act on screen and steps down when it passes 30 ms in `full`, 55 ms in `medium` or 50 ms in `lean`. Every act is judged afresh, so the mist can lower the tier later on. A screen of one pixel per point whose first sample stays under 12.5 ms goes up to `fine` once, at the start. After that the tier only goes down. When even `light` stays over 80 ms a frame, the page returns to the still and the text, and the hero gives the slot its own content back.

Before the first frame the page compiles only what the first act shows (`warm` in `js/stage.js`), with the target of the film set, because the programs depend on where they draw to. The other acts follow while the opening flight is on, and the probe waits for them. The still stays on screen meanwhile, with the idea in one line and the progress, and the first frame dissolves out of it, which is the same view. On an Intel Iris Xe the first frame came 5 to 6 seconds after a cold start. A 30 second scroll through the whole page at 1440x900 then ran at a median of 35 ms a frame (95th percentile 54 ms, longest 233 ms), in `medium` after six seconds. No real phone has been measured.

## Robustness

- The document is the text version first, with `assets/poster.webp` above it. The still is the first frame of the scene itself, the whole ruler with the aircraft parked and no lap of ink, so it states no reading. An inline probe checks for WebGL 2 before first paint, and `js/main.js` swaps in the scene only after `data.json` and the assets load. Without WebGL 2 or with reduced motion three.js is never downloaded, and the page weighs about 60 KB. No JavaScript, no WebGL 2, reduced motion, a failed fetch, a lost context or `?static` all leave the text version, which holds the headline, every figure and the link.
- To renew the still after a change of the set, capture `?shot=clear&p=0&intro=0` at 1600x900 without the captions and save it at 1280x720 as WebP:

  ```bash
  node tools/capture.mjs --out shots --eval "for (const n of document.body.children) if (n.tagName !== 'IMG' && n.id !== 'stage') n.style.visibility = 'hidden'" "poster=index.html?shot=clear&p=0&intro=0&tier=fine@1600x900x1"
  ```

- Rendering stops while the tab is hidden, and in the hero also while the slot is off screen.
- Captions, tags and notice sit on solid paper, so their contrast does not depend on the picture.
- The lightning is limited to two pulses every five seconds.
- No web font, no CDN, no third-party request.

## Hero mode

`js/hero.js` draws the pair of rulers inside one element of another page, for the top of the landing page.

```html
<div id="hero" style="aspect-ratio: 4 / 3; overflow: hidden"><svg>...static chart...</svg></div>
<script type="module">
  const data = await (await fetch('./approach/data.json')).json();
  const { mountHero } = await import('./approach/js/hero.js');
  const dispose = mountHero(document.getElementById('hero'), data);
</script>
```

- `mountHero(slotElement, data)` takes the `data.json` shape above and returns, at once, a function that stops the scene, frees the GPU and puts the slot's own content back. It also cancels a mount that is still loading.
- It loads the airliner, the ruler, the props, the baked light, a small oak texture for the desk, and the paper and the panorama at half size (`paper_small.glb`, `probe_small.exr`). The lens stands level with the readings, as on the page. Storm and wind keep the calm light.
- The pooled reading flies first, busy months and then quiet ones, and the weather classes follow in a loop. A pair holds for five seconds.
- The slot needs a size from CSS. It keeps its content until a first frame has been drawn. Without WebGL 2, with reduced motion, with invalid data or after a lost context, the static picture stays or comes back.
- While `data_kind` is not `full` a chip inside the slot reads "Illustrative numbers". `mountHero(slot, data, { notice: false })` leaves it out, for a page that shows its own notice. The other text is the ruler: the host page supplies the headline and the figures. For a caption, listen for `headwind:reading`: it bubbles from the slot with `detail: { key, label }` each time another reading takes the desk (`key` is `pooled` or a class key).

## Vendored three.js

`vendor/three.bundle.js` holds three.js 0.188.0 (MIT) with its glTF and EXR loaders, fflate (MIT) and the meshopt decoder (MIT), tree-shaken and minified to 720 KB (about 182 KB after gzip). It is generated and not meant to be read; the readable source is the npm package of that version. `tools/vendor_three.mjs` lists every class that is exported. The page has no build step, so run it only to upgrade three.js or to use another class:

```bash
node src/headwind/site/approach/tools/vendor_three.mjs path/to/node_modules
```

That folder must hold `three` and `rolldown`.

## Weight

| | Size | Budget |
|---|---|---|
| Whole folder | 5.4 MB | 9 MB |
| What the hero loads | 3.0 MB | 4 MB |
| Largest file (`assets/airliner.glb`) | 964 KB | 1 MB |

Sizes are without compression.

## Known gaps

- No automated visual test. Layout and motion are checked by eye with the debug shots.
- Accumulation leaves a short trail behind the fastest things: crumbs and the spark.
- The baked light belongs to the calm set. Rulers and aircraft take and give no bounce between them, the second ruler is missing from the sky map, and the lamp of the storm is live only: the baked shadows of the props do not know it, and its share of the reflections is a formula. The gradient and the bright line of the ruler are formulas as well.
- The room is a cut of a panorama with two depths. Nothing in it can hide or reveal anything else, and it holds up only while it is out of focus.
- Where the reading is high, the lens stands high too, and the lowest laps can cross a numeral after all.
- The tokens in `approach.css` duplicate the palette of the finding page. If `tokens.css` of the main site changes, change them here too.

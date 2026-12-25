# 0008. A 3D showpiece beside the finding page

## Context

The finding page is plain on purpose (ADR 0007): build-time SVG, a few kilobytes of script, complete without JavaScript. That makes it easy to trust and easy to forget. A second, deliberately strange page can make the same measurement memorable: an aircraft and weather in 3D, driven by the measured numbers. It must not slow the first paint of the finding page or be needed to read it, and it must not say anything the finding page does not.

## Options

1. No showpiece. The finding page keeps every budget and nothing new has to be maintained. The project also keeps no image a reader would remember a week later.
2. three.js vendored on a separate, opt-in page. One static folder with ES modules and no build step, which fits the static site of ADR 0007. The cost is the library weight on that one page.
3. A framework such as Next.js with react-three-fiber. It brings a Node toolchain, a bundler and a second deployment model for one scene. ADR 0007 rejected that toolchain for the finding page, and one scene does not change the argument.
4. Option 2 with geometry built from code. No binary asset enters the repository and every shape can be reviewed in a diff. This was built first, and it looked like a flat illustration.
5. Option 2 with assets from a scripted Blender pipeline. The models, textures and light come from Python scripts in `blender/`, so the source can be reviewed even though the output is binary, and Cycles renders of the same set give a target to compare the page with. It adds megabytes to the page and a tool that is needed only to rebuild the assets.

## Decision

Option 5, on the separate page of option 2. The page lives at `/headwind/approach/`, in `src/headwind/site/approach/`, and the finding page's evidence and method do not depend on any of it. The goal is a picture that passes for a photographed miniature set, and option 4 could not get there.

The scene is still a chart. One lap of ink round a printed ruler is one extra minute in the air against the same route in clear weather that month, the ink ends at the estimate, and a brass caliper marks the interval, with a needle at the estimate. Quiet months stand on a second ruler in paler ink. Every figure is read from `data.json` at runtime, with a visible notice whenever `data_kind` is not `full`. Without JavaScript or WebGL, or with reduced motion, the page shows a still and the same figures as text, generated from the same file, and three.js is not downloaded. The still is the first frame of the scene, with no lap of ink, so it shows no reading. A still of the wound coil was considered for the wait and dropped: it would show a reading that does not follow `data.json`. The scene then opens by winding the pooled reading round the ruler, because a visitor who never scrolls should still see the idea, and the first scroll unwinds it to clear weather, the baseline.

The light is baked in Cycles where nothing moves: light maps for the sheet and the desk, a panorama taken from the middle of the set, and the room as a backdrop. Real-time light alone kept looking like computer graphics. The rulers, the aircraft, the ink and the weather are lit live from that panorama and one sun from the direction of the bake, plus two small hot reflections that a panorama of that size cannot hold. The storm swaps the sun for a desk lamp that stands in the picture.

The camera has perspective, so a coil that hangs in front of the scale would read low from above. The top lap therefore runs level at the estimate, and the camera settles with its lens at that height, which makes the lap cross the scale at the estimate. Frozen debug shots compute that crossing and can also read it from the pixels, and report it beside the estimate. The numerals of the ruler stand on the line of their graduation, so the lap underlines the number it reads. A tag at the same height and the caption repeat the value. The laps below the top one carry only the count, so one that would cross a numeral steps aside. The caption gives a figure once the scene has drawn it.

The landing page also opens with the scene, in a compact form (`approach/js/hero.js`). It is an enhancement: the static SVG chart sits in the slot and is replaced only after a first frame has been drawn, so the page stays complete without it. The landing page keeps the headline, the figures and the notice as HTML, and the scene adds a chip of its own while the numbers are illustrative.

## Cost

- Weight. The whole page is 5.4 MB, against 1.2 MB for the procedural version. The hero loads 3.0 MB on the landing page of any browser with WebGL 2, after the headline has painted. Budgets: 9 MB for the folder, 4 MB for the hero, 1 MB per file.
- 720 KB of that is three.js (about 182 KB after gzip), now a minified bundle. It cannot be read in a diff; a script rebuilds it from the npm package.
- Binary files in the repository. A change of shape means running Blender and committing new files of up to 1 MB.
- GPU time. Soft shadows, occlusion, mist and depth of field are sampled thinly and accumulated over frames, and still need quality tiers and a probe that picks one. An integrated laptop GPU runs at about 28 frames per second at 1440x900, in the `medium` tier, which keeps the full resolution and saves on shadow and blur samples. An earlier version saved resolution first, and the numerals of the scale paid for it. Only the shaders of the first act are compiled before the first frame, which comes after 5 to 6 seconds there on a cold start, with the still on screen. Compiling every act first took 21. The picture was preferred over 60 frames per second, because the camera moves slowly and the reader sets the pace.
- The set exists twice, in Blender for the bakes and in the page. Moving a prop means moving it in both and baking again, about ten minutes.
- The soft shadows and the light maps replace chunks of three.js source, which have to be checked at every upgrade.
- A second visual language to maintain. Its tokens duplicate the palette of the finding page and have to follow it by hand.
- No automated visual test. A broken scene is caught only by looking at the debug shots at both sizes.
- One more export to keep in step: `data.json` and the text version in `index.html` are written by the build from the full results.

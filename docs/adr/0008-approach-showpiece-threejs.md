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

The scene is still a chart. One lap of ink round a printed ruler is one extra minute in the air against the same route in clear weather that month, the ink ends at the estimate, and a brass caliper marks the interval, with a needle at the estimate. Quiet months stand on a second ruler in paler ink. Every figure is read from `data.json` at runtime, with a visible notice whenever `data_kind` is not `full`. Without JavaScript or WebGL, or with reduced motion, the page shows a still and the same figures as text, generated from the same file, and three.js is not downloaded. The still shows no reading: the aircraft is parked and there is no ink.

The camera now has perspective and depth of field, so heights no longer compare exactly across the picture. The printed graduations, a tag beside each ruler and the caption carry the value instead.

The landing page also opens with the scene, in a compact form (`approach/js/hero.js`). It is an enhancement: the static SVG chart sits in the slot and is replaced only after a first frame has been drawn, so the page stays complete without it. The landing page keeps the headline, the figures and the notice as HTML.

## Cost

- Weight. The assets are 3.6 MB and the whole page is 4.5 MB, against 1.2 MB for the procedural version. The hero loads 3.4 MB on the landing page of any browser with WebGL 2, after the headline has painted. Budgets: 7 MB for the folder, 3.5 MB for the hero, 1 MB per file.
- 720 KB of that is three.js (about 182 KB after gzip), now a minified bundle. It cannot be read in a diff; a script rebuilds it from the npm package.
- Binary files in the repository. A change of shape means running Blender and committing new files of up to 1 MB.
- GPU time. Soft shadows, occlusion, mist and depth of field are sampled thinly and accumulated over frames, and still need quality tiers and a probe that picks one. An integrated laptop GPU runs the `full` tier at about 29 frames per second at 1440x900. All shaders are compiled before the first frame, which took 15 seconds there on a cold start, with the still on screen. The picture was preferred over 60 frames per second, because the camera moves slowly and the reader sets the pace.
- The soft shadows replace a chunk of three.js source, which has to be checked at every upgrade.
- A second visual language to maintain. Its tokens duplicate the palette of the finding page and have to follow it by hand.
- No automated visual test. A broken scene is caught only by looking at the debug shots at both sizes.
- One more export to keep in step: `data.json` and the text version in `index.html` are written by the build from the full results.

# 0008. A 3D showpiece beside the finding page

## Context

The finding page is plain on purpose (ADR 0007): build-time SVG, a few kilobytes of script, complete without JavaScript. That makes it easy to trust and easy to forget. The owner asked for a second, deliberately strange page that makes the same measurement memorable: an aircraft and weather in 3D, driven by the measured numbers. It must not slow the first paint of the finding page or be needed to read it, and it must not say anything the finding page does not.

## Options

1. No showpiece. The finding page keeps every budget and nothing new has to be maintained. The project also keeps no image a reader would remember a week later.
2. three.js vendored on a separate, opt-in page. One static folder with ES modules and no build step, which fits the static site of ADR 0007. The cost is the library weight on that one page.
3. A framework such as Next.js with react-three-fiber. It brings a Node toolchain, a bundler and a second deployment model for one scene. ADR 0007 rejected that toolchain for five charts, and one scene does not change the argument.
4. A model authored in Blender. A sculpted aircraft would look richer than one built from code. It adds a binary asset nobody can review in a diff and a tool that is not installed where the project is built.

## Decision

Option 2. The page lives at `/headwind/approach/`, in `src/headwind/site/approach/`, and the finding page's evidence and method do not depend on any of it. Geometry is procedural and the look stays in the project's visual system: paper and ink, blue for minutes in the air, ochre for the ground, filled marks for busy months and hollow marks for quiet ones.

The scene is a chart. One lap of ink round a ruler is one extra minute in the air against the same route in clear weather that month, a caliper on the ruler is the interval, and the camera is orthographic so heights compare across the sheet. Every figure is read from `data.json` at runtime, with a visible notice whenever `data_kind` is not `full`. Without JavaScript or WebGL the page shows the same figures as text, generated from the same file.

The landing page also opens with the scene, in a compact form (`approach/js/hero.js`). It is an enhancement: the static SVG chart sits in the slot and is replaced only after a first frame has been drawn, so the page stays complete without it. The landing page keeps the headline, the figures and the notice as HTML.

## Cost

- 1.1 MB of vendored library (about 230 KB after gzip), on the opt-in page and on the landing page of any browser with WebGL, against the 700 KB first estimated. three 0.188 ships no minified build, so its two module files are vendored with comments and whitespace stripped by a script.
- A second visual language to maintain. Its tokens duplicate the palette of the finding page and have to follow it by hand.
- No automated visual test. A broken scene is caught only by opening the page at both sizes.
- One more export to keep in step: `data.json` and the text version in `index.html` are written by the build from the full results.

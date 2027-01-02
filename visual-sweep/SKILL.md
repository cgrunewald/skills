---
name: visual-sweep
description: Use when you build or change something that is drawn in 3D (a house or site model, a game world, a walkthrough, a film of one), before you show it, send it or call it done, and when the user reports a visual fault - "visual glitch", "artifacts", "flicker", "ghosting", "goes through the wall", "that looks wrong", "why didn't your audit catch this". Sweeps the whole scene for faults, finds the cause, and turns each fault into a check that finds all others like it.
---

# Visual sweep

The user should not be the one who finds the faults. And one reported fault is nearly always one of several.

## Before you show it

1. Draw the real thing with the real renderer, at the size and on the kind of device the user has.
2. Look from where a person goes, not only from the prepared views: along the walking route at eye height, near walls and corners, under roofs, from above, by day and by night, in every variant.
3. Move. Take short runs of frames with a slowly moving camera and compare neighbours: flicker, ghosting and popping do not show in a still picture. Move what moves, too: doors, gates, lifts.
4. Open every picture and look for: surfaces in the same place, gaps and light leaks, things that float, sink or cut through others (doors and roofs, plants and paths), wrong side or wrong way round, uneven spacing, missing contact shadows, blotchy light, repeated textures.
5. Measure what has numbers. If the scene's data gives positions and sizes, compute overlaps, gaps and support over all objects instead of judging by eye.
6. Fix what you find first. If you have to show it earlier, list the faults you know of.

A check script that passes proves only what it checks. Read what that is.

## When the user reports a fault

1. Reproduce it from the same camera. If you cannot, say so; do not guess. Find out which object and which stage (model, material, light, renderer) makes it.
2. Ask which rule was broken, in general words: "no door leaf crosses a roof", not "move door 12".
3. Put the rule where it cannot be forgotten, in this order: the building blocks make the fault impossible; the model's checker refuses it; a geometry test finds it; a picture test; a line in the review list for what only an eye can judge.
4. Show that the check fails on the reported fault. Then run it on the whole scene, all variants and all samples, and fix everything it finds.
5. If a check existed and missed it, say why, and repair the check.

A wish is not a fault: for "make the door red", make the door red.

**Report:** the cause, the new rule, how many more it found, and what is still judged by eye.

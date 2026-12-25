# Shatter It

A Blender addon that procedurally shatters objects into voronoi fragments and sets them up with
rigid body physics in a couple of clicks.

This is a fork of the original **shatter addon** by **cgcool**
([Gumroad](https://cgcool.gumroad.com/l/pqgwb)), rebuilt and extended with a full physics
workflow, interior materials, and quality-of-life fixes. All credit for the original voronoi
shatter Geometry Nodes setup goes to cgcool. Maintained by **Guillaume Henrion (aka GYOMH)**,
distributed under the same GPLv3 license as the original (see [LICENSE](LICENSE)).

![Shatter It panel with a procedural voronoi shatter preview](screenshot-01-shatter.png)

[Watch the demo video](https://youtu.be/B4fyKW-ABfY)

## Features

- **Shatter it!** — adds a procedural voronoi shatter to the active object (Geometry Nodes,
  non-destructive)
- Adjustable **Scale**, **Fragment Density**, and **Seed**, live on the still-procedural object
- Optional **Interior Material** for the newly cut faces, separate from the object's outer
  material, with automatic UV unwrapping so the interior texture actually shows detail instead of
  a flat color
- **Unshatter** — remove the procedural shatter and go back to the plain mesh
- **Separate & Add Physics** — bakes the shatter, splits it into individual pieces, and adds rigid
  body physics to all of them at once
- A single control empty drives **Mass**, **Friction**, **Bounciness**, **Collision Margin**, and
  **Sensitivity** for every piece at once (with dedicated reset buttons back to sensible
  defaults), and every piece can be individually **soloed** to tune it on its own, then reverted
  back to the shared settings
- Pieces are parented to the control empty so the whole group can be moved together
- **Restore Original** — delete the pieces and bring back the untouched starting object
- **Create Floor** — quick 10x10 passive rigid body plane to catch falling pieces
- Wait cursor + progress bar while shattering/separating

![Shared rigid body settings on the control empty](screenshot-02-physics.png)

![Soloing an individual piece's rigid body](screenshot-03-solo.png)

## Installation

Download the latest release as a `.zip` and install it via
*Edit > Preferences > Add-ons > Install...* in Blender. Requires Blender 5.0+.

## Usage

1. Select a mesh, click **Shatter it!**
2. Adjust Scale / Fragment Density / Seed (and optionally an Interior Material) to taste
3. Click **Separate & Add Physics**
4. Tune Mass/Friction/Bounciness/Collision Margin/Sensitivity from the control empty, or select
   an individual piece and click **Solo** to override it
5. Add a **Create Floor** and hit Play to see it fall apart

## Caveats

- If your exterior material uses true Displacement (not just Bump/Normal), turn it off before
  shattering — the resulting fragments are low-poly and not subdivided, so real displacement
  distorts them unpredictably

## License

GPLv3 — see [LICENSE](LICENSE).

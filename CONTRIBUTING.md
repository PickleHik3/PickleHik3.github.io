# Sending in a scene

A scene is a moving wallpaper for Termux Launcher: one shader and a few lines about it. Send one
in with a pull request; it lands once it has been looked at, and the site builds its poster, clips
and download for you.

## What goes in

One folder, `scenes/<slug>/`, where the slug is lower-case letters, digits and dashes
(`harbour-fog`). It holds exactly two files.

**`image.glsl`**, the shader, in Shadertoy's form:

```glsl
void mainImage(out vec4 fragColor, in vec2 fragCoord) { ... }
```

It runs as GLSL ES 3.00 on phones, so keep to what that allows, and give your helpers names of
your own: some compilers already know `noise1` to `noise4`, and the check refuses those and a bare
`hash` or `noise`. These inputs are there if you name
them (don't declare them yourself):

| Input | What it is |
|---|---|
| `iResolution`, `iTime`, `iTimeDelta`, `iFrame`, `iDate`, `iMouse` | As on Shadertoy. `iTime` stops while the wallpaper rests. |
| `iChannel0` | The user's own Home photo, when `scene.json` says `"channel0": "photo"`. |
| `tlColor0`, `tlColor1`, `tlColor2` | The launcher's accent, background and foreground colours. |
| `tlDark` | 1 in a dark look, 0 in a light one. |
| `tlIntensity` | The user's Intensity slider, 0 to 1 (0.5 by default). |
| `tlViewOffset` | How far the user has slid between pages. |
| `tlTouchAge` | Seconds since the last touch on the wallpaper. |

Up to two sliders of your own, which the launcher shows on the scene's page:

```glsl
uniform float uRain; // @param "Rain" 0 1.5 0.6
```

(label, lowest, highest, default).

**`scene.json`**:

```json
{
  "format": 1,
  "name": "Harbour Fog",
  "tagline": "Fog rolls in over a quiet harbour.",
  "author": "Your name",
  "licence": "MIT"
}
```

Optional: `"credit"` and `"source"` (an `https` link) when the work is based on someone else's,
`"channel0": "photo"` to draw over the user's photo, `"quality"` (`quarter`, `half`, `full`;
`half` by default), `"rate"` (15, 30 or 60 frames a second; 30 by default), and `"minLauncher"`
(`2.1.0`) when it needs a newer launcher.

## What makes a good scene

- **Motion with a cause.** Things move because something moves them: wind, water, gravity,
  light. Nothing wiggles for the sake of it. A scene is still most of the time and wakes for a few
  seconds when the user unlocks or slides pages, so it should look good frozen too.
- **It sits behind text.** Keep it calm where the terminal pane sits, in the middle of the screen.
- **Light and dark.** In a light look it is the same place by day, or unchanged if it has no
  daytime. It never washes out.
- **It is cheap.** It runs on phones, many frames a second while awake. Loops of a few dozen steps
  are fine; hundreds per pixel are not.

## Licences

The licence goes in `"licence"` as its SPDX name. The site publishes MIT, Apache-2.0, BSD-2-Clause,
BSD-3-Clause, ISC, Unlicense, CC0-1.0, GPL-3.0-only, GPL-3.0-or-later, CC-BY-4.0, CC-BY-SA-4.0,
CC-BY-NC-SA-3.0 (Shadertoy's default) and CC-BY-NC-SA-4.0. A CC licence needs `"credit"` and
`"source"`. Send only work you made or may share under its licence.

## Trying it first

You need Python 3, `ffmpeg` and `glslangValidator` (`glslang-tools` on Debian and Ubuntu).

```sh
pip install -r tools/requirements.txt
python tools/build.py --check                    # what the pull request checks
python tools/render.py scenes/<slug>/image.glsl --clip out.mp4 --look dark
python tools/build.py --out _site --only <slug>  # the poster, clips and download
```

`render.py --paths out.png --t 2 --dur 2` shows where things travel over two seconds; it is a
quick way to see whether the motion reads as natural.

You can also try it on the phone: paste `image.glsl` into the launcher's shader editor (edit mode,
Wallpaper, Shader, New).

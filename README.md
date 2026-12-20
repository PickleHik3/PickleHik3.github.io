# PickleHik3.github.io

The website for Termux Launcher's scene gallery: moving wallpapers you can preview here and add to
the launcher from its shader wallpaper page.

- `scenes/<slug>/` holds each scene's shader and `scene.json`. [Sending in a scene](CONTRIBUTING.md)
  says what goes in.
- The site is built by CI (`.github/workflows/gallery.yml`, `tools/build.py`): it checks each scene,
  renders its poster and clips with `tools/render.py`, packs the `.tlscene` the launcher imports,
  and writes `scenes/index.json`, which the launcher's gallery row reads.
- `/.well-known/assetlinks.json` (added once the release signing certificates are listed) lets the
  gallery's Get links open the launcher directly.
- `.nojekyll` keeps GitHub Pages from dropping the `.well-known` folder.

Each scene carries its own licence and credit in its `scene.json`. `tools/sample-photo.jpg`, what a
scene drawn over the user's photo is shown over here, is NASA's Earthrise (Apollo 8, 1968), public
domain.

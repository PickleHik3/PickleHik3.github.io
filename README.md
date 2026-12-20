# PickleHik3.github.io

The website for Termux Launcher's scene gallery: moving wallpapers you can preview here and add to
the launcher from its shader wallpaper page.

- `/scenes/` is the gallery. `scenes/index.json` lists the scenes the launcher can import.
- `/.well-known/assetlinks.json` (added once the release signing certificates are listed) lets the
  gallery's Get links open the launcher directly.
- `.nojekyll` keeps GitHub Pages from dropping the `.well-known` folder.

Each scene carries its own licence and credit in its `scene.json`.

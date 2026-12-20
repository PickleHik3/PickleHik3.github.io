#!/usr/bin/env python3
"""Checks every scene under scenes/ and builds the gallery site.

  tools/build.py --check             check every scene; render nothing
  tools/build.py --out _site         check, render, pack and write the site into _site/

A scene is a folder scenes/<slug>/ holding exactly image.glsl and scene.json. The checks are the
launcher's own (its import refuses what fails them), plus what the gallery asks of a submission:
a licence it can publish, credit where the work is someone else's, and a shader that compiles.

For each scene the build renders poster.jpg (the still the launcher's import card shows), a clip
in the dark and in the light look, and packs <slug>.tlscene (scene.json, image.glsl, poster.jpg),
then writes scenes/index.json, which the launcher's gallery row reads.
"""
import argparse, hashlib, io, json, os, re, shutil, subprocess, sys, tempfile, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCENES = os.path.join(ROOT, "scenes")
RENDER = os.path.join(ROOT, "tools", "render.py")
# What a scene drawn over the user's own photo is shown over here: NASA's Earthrise (Apollo 8,
# 1968), public domain.
PHOTO = os.path.join(ROOT, "tools", "sample-photo.jpg")

FORMAT = 1
SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,40}$")
FILES = {"image.glsl", "scene.json"}
MAX_SOURCE = 1 << 20          # the launcher's cap on shader text
MAX_SCENE_JSON = 64 * 1024    # and on scene.json
MAX_DEPTH = 8
MAX_POSTER = 2 * 1024 * 1024
VERSION = re.compile(r"^v?\d+\.\d+\.\d+(-pre\.\d+)?$")
QUALITIES = {"quarter", "half", "full"}
RATES = {0, 15, 30, 60}
# Licences the gallery publishes under. Hosted scenes are not linked into the app, so they need not
# be GPL-compatible; the site is free and non-commercial, so Shadertoy's default licence is fine
# with its credit and source.
LICENCES = {
    "MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Unlicense", "CC0-1.0",
    "GPL-3.0-only", "GPL-3.0-or-later", "CC-BY-4.0", "CC-BY-SA-4.0", "CC-BY-NC-SA-3.0",
    "CC-BY-NC-SA-4.0",
}
# Licences whose terms need the original named and linked.
NEEDS_CREDIT = {"CC-BY-4.0", "CC-BY-SA-4.0", "CC-BY-NC-SA-3.0", "CC-BY-NC-SA-4.0"}

POSTER_SIZE = "540x1170"
CLIP_SIZE = "360x780"


def depth(text):
    """The deepest nesting of objects and arrays, brackets inside strings not counted."""
    d = best = 0
    in_string = escape = False
    for c in text:
        if in_string:
            if escape:
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                in_string = False
        elif c == '"':
            in_string = True
        elif c in "{[":
            d += 1
            best = max(best, d)
        elif c in "}]":
            d -= 1
    return best


def check(slug):
    """The scene's problems, each a line a contributor can act on; empty when it is fine."""
    path = os.path.join(SCENES, slug)
    errors = []
    if not SLUG.match(slug):
        errors.append("the folder name must be lower-case letters, digits and dashes (it is the scene's slug)")
    names = set(os.listdir(path))
    extra = sorted(names - FILES)
    if extra:
        errors.append("only image.glsl and scene.json go in a scene's folder; found " + ", ".join(extra))
    for need in sorted(FILES - names):
        errors.append("missing " + need)
    if errors:
        return errors

    raw = open(os.path.join(path, "scene.json"), "rb").read()
    if len(raw) > MAX_SCENE_JSON:
        return ["scene.json is over 64 KB"]
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ["scene.json is not UTF-8"]
    if depth(text) > MAX_DEPTH:
        return ["scene.json nests too deep"]
    try:
        scene = json.loads(text)
    except ValueError as e:
        return ["scene.json does not parse: %s" % e]
    if not isinstance(scene, dict):
        return ["scene.json must be an object"]

    def text_field(key, limit, required=True):
        v = scene.get(key)
        if v is None:
            if required:
                errors.append("scene.json needs \"%s\"" % key)
            return
        if not isinstance(v, str) or not v.strip():
            errors.append("\"%s\" must be text" % key)
        elif len(v) > limit:
            errors.append("\"%s\" is over %d characters" % (key, limit))

    if scene.get("format", FORMAT) != FORMAT:
        errors.append("\"format\" must be %d" % FORMAT)
    text_field("name", 60)
    text_field("tagline", 120)
    text_field("author", 80)
    text_field("licence", 40)
    text_field("credit", 200, required=False)
    text_field("source", 300, required=False)
    licence = scene.get("licence")
    if isinstance(licence, str) and licence not in LICENCES:
        errors.append("\"licence\" %r is not one the gallery publishes (%s)" % (licence, ", ".join(sorted(LICENCES))))
    if licence in NEEDS_CREDIT and not (scene.get("credit") and scene.get("source")):
        errors.append("a %s scene needs \"credit\" (who made it) and \"source\" (where)" % licence)
    if isinstance(scene.get("source"), str) and not scene["source"].startswith("https://"):
        errors.append("\"source\" must be an https link")
    if "quality" in scene and scene["quality"] not in QUALITIES:
        errors.append("\"quality\" must be one of " + ", ".join(sorted(QUALITIES)))
    if "rate" in scene and scene["rate"] not in RATES:
        errors.append("\"rate\" must be one of " + ", ".join(str(r) for r in sorted(RATES)))
    if "keepMovingDefault" in scene and not isinstance(scene["keepMovingDefault"], bool):
        errors.append("\"keepMovingDefault\" must be true or false")
    if "channel0" in scene and scene["channel0"] != "photo":
        errors.append("\"channel0\" can only be \"photo\" (the user's own Home photo)")
    if "minLauncher" in scene and not (isinstance(scene["minLauncher"], str) and VERSION.match(scene["minLauncher"])):
        errors.append("\"minLauncher\" must look like 2.1.0 or 2.1.0-pre.3")
    if "knobs" in scene and not isinstance(scene["knobs"], dict):
        errors.append("\"knobs\" must be an object")

    src = open(os.path.join(path, "image.glsl"), "rb").read()
    if len(src) > MAX_SOURCE:
        errors.append("image.glsl is over 1 MB")
    else:
        try:
            code = src.decode("utf-8")
        except UnicodeDecodeError:
            errors.append("image.glsl is not UTF-8")
        else:
            if re.search(r"\bvoid\s+main\s*\(", code):
                errors.append("image.glsl must define mainImage(out vec4, in vec2), not main()")
            elif "mainImage" not in code:
                errors.append("image.glsl must define mainImage(out vec4 fragColor, in vec2 fragCoord)")
            clash = re.search(r"\b(hash|noise[1-4]?)\s*\(", code)
            if clash:
                # noise1..noise4 are desktop GLSL built-ins: some phones' compilers refuse a
                # function of that name, and a bare hash or noise clashes with other code.
                errors.append(f"image.glsl names a helper {clash.group(1)}(): give it a name of your own, such as {clash.group(1)}Scene()")
    return errors


def render(args):
    out = subprocess.run([sys.executable, RENDER] + args, capture_output=True, text=True)
    if out.returncode != 0:
        raise RuntimeError((out.stderr or out.stdout).strip())


def build_scene(slug, out_dir, photo):
    from PIL import Image
    path = os.path.join(SCENES, slug)
    scene = json.load(open(os.path.join(path, "scene.json"), encoding="utf-8"))
    shader = os.path.join(path, "image.glsl")
    dest = os.path.join(out_dir, "scenes", slug)
    os.makedirs(dest, exist_ok=True)
    extra = ["--channel0", photo] if scene.get("channel0") == "photo" else []

    with tempfile.TemporaryDirectory() as tmp:
        still = os.path.join(tmp, "poster.png")
        render([shader, "--still", still, "--t", "4", "--size", POSTER_SIZE] + extra)
        buf = io.BytesIO()
        Image.open(still).convert("RGB").save(buf, "JPEG", quality=85)
        poster = buf.getvalue()
    if len(poster) > MAX_POSTER:
        raise RuntimeError("the poster came out over 2 MB")
    open(os.path.join(dest, "poster.jpg"), "wb").write(poster)
    for look in ("dark", "light"):
        render([shader, "--clip", os.path.join(dest, "clip-%s.mp4" % look), "--look", look, "--size", CLIP_SIZE] + extra)

    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(os.path.join(path, "scene.json"), "scene.json")
        z.write(shader, "image.glsl")
        z.writestr("poster.jpg", poster)
    data = package.getvalue()
    open(os.path.join(dest, slug + ".tlscene"), "wb").write(data)

    entry = {"slug": slug}
    for key in ("name", "tagline", "author", "licence", "credit", "source", "minLauncher"):
        if scene.get(key):
            entry[key] = scene[key]
    if scene.get("channel0") == "photo":
        entry["overPhoto"] = True
    entry.update({
        "poster": "%s/poster.jpg" % slug,
        "clip": "%s/clip-dark.mp4" % slug,
        "clipLight": "%s/clip-light.mp4" % slug,
        "package": "%s/%s.tlscene" % (slug, slug),
        "sha256": hashlib.sha256(data).hexdigest(),
        "size": len(data),
    })
    return entry


def copy_static(out_dir):
    skip = {".git", ".github", "tools", "_site", "__pycache__"}
    for name in os.listdir(ROOT):
        if name in skip or name.startswith("_site"):
            continue
        src = os.path.join(ROOT, name)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(out_dir, name), dirs_exist_ok=True)
        else:
            shutil.copy2(src, os.path.join(out_dir, name))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="check every scene and render nothing")
    ap.add_argument("--out", help="build the site into this folder")
    ap.add_argument("--only", action="append", default=[], help="build only this slug (repeatable)")
    a = ap.parse_args()

    slugs = sorted(n for n in os.listdir(SCENES) if os.path.isdir(os.path.join(SCENES, n)))
    failed = False
    for slug in slugs:
        problems = check(slug)
        for p in problems:
            print("scenes/%s: %s" % (slug, p))
            if os.environ.get("GITHUB_ACTIONS"):
                print("::error file=scenes/%s/scene.json::%s" % (slug, p))
        failed = failed or bool(problems)
    if failed:
        sys.exit(1)
    if a.check or not a.out:
        print("%d scenes pass" % len(slugs))
        return

    out_dir = os.path.abspath(a.out)
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir)
    copy_static(out_dir)
    entries = []
    for slug in (a.only or slugs):
        try:
            entries.append(build_scene(slug, out_dir, PHOTO))
            print("built", slug)
        except RuntimeError as e:
            print("scenes/%s: %s" % (slug, e))
            if os.environ.get("GITHUB_ACTIONS"):
                print("::error file=scenes/%s/image.glsl::%s" % (slug, str(e).splitlines()[0]))
            failed = True
    if failed:
        sys.exit(1)
    with open(os.path.join(out_dir, "scenes", "index.json"), "w", encoding="utf-8") as f:
        json.dump({"format": FORMAT, "scenes": entries}, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print("wrote %d scenes to %s" % (len(entries), out_dir))


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Render a launcher wallpaper shader (Shadertoy contract, as the app's ShaderPrelude builds it).

  render.py SHADER.glsl --check
  render.py SHADER.glsl --still OUT.png [--t 3.0] [--look dark|light]
  render.py SHADER.glsl --clip OUT.mp4 [--look dark|light]
  render.py SHADER.glsl --sheet OUT.png        # 4 stills at t = 0, 7, 23, 61 s, dark look

Common: --size 540x1200 (half of a 1080x2400 phone), --param name=value, --intensity 0.5,
--speed 1.0.

The clip plays what a user sees (ADR 0066): 0.6 s at rest, a wake by a page swipe (tlViewOffset.x
0 -> 1), a finger drag at 2.4-3.4 s (another wake), awake until 4 s after it, then the clock eases to
a stop by 8.0 s and the frame holds to 9 s. --channel0 IMAGE binds a photo, cover-cropped.
"""
import argparse, datetime, math, os, re, subprocess, sys

import moderngl
import numpy as np
from PIL import Image

UNIFORMS = [
    ("vec3", "iResolution"), ("float", "iTime"), ("float", "iTimeDelta"), ("int", "iFrame"),
    ("float", "iFrameRate"), ("vec4", "iMouse"), ("vec4", "iDate"),
    ("sampler2D", "iChannel0"), ("sampler2D", "iChannel1"), ("sampler2D", "iChannel2"),
    ("sampler2D", "iChannel3"), ("vec3", "iChannelResolution[4]"),
    ("float", "tlPageOffset"), ("float", "tlBattery"), ("float", "tlKeyboard"), ("float", "tlDark"),
    ("vec3", "tlColor0"), ("vec3", "tlColor1"), ("vec3", "tlColor2"), ("float", "tlTouchAge"),
    ("vec2", "tlViewOffset"), ("float", "tlIntensity"), ("vec4", "tlPhotoHome"),
]

LOOKS = {
    # accent, surface, on-surface (sRGB 0..1), dark
    "dark": ((0.54, 0.71, 0.97), (0.106, 0.106, 0.122), (0.89, 0.886, 0.902), 1.0),
    "light": ((0.26, 0.33, 0.73), (0.984, 0.973, 1.0), (0.106, 0.106, 0.122), 0.0),
    # Material You palettes from other wallpapers: (primary, surface, on-surface)
    "dark-green": ((0.55, 0.84, 0.55), (0.067, 0.078, 0.067), (0.886, 0.890, 0.863), 1.0),
    "light-green": ((0.22, 0.42, 0.20), (0.973, 0.984, 0.953), (0.098, 0.110, 0.090), 0.0),
    "dark-pink": ((1.0, 0.69, 0.80), (0.094, 0.067, 0.078), (0.925, 0.878, 0.890), 1.0),
    "light-pink": ((0.55, 0.20, 0.36), (1.0, 0.973, 0.976), (0.133, 0.098, 0.110), 0.0),
    "dark-amber": ((0.95, 0.75, 0.42), (0.090, 0.075, 0.059), (0.925, 0.890, 0.851), 1.0),
    "light-teal": ((0.0, 0.41, 0.44), (0.957, 0.984, 0.984), (0.090, 0.114, 0.114), 0.0),
}

PARAM_RE = re.compile(r"uniform\s+float\s+(\w+)\s*;\s*//\s*@param\s+\"([^\"]+)\"\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)")

VERT = """#version 300 es
in vec2 p;
void main() { gl_Position = vec4(p, 0.0, 1.0); }
"""


def build(code):
    """The app's prelude for a mainImage shader with no #version: GLSL ES 3.00, highp, a uniform
    declared only when the text names it and does not declare it, and a main that calls mainImage."""
    if re.search(r"\bvoid\s+main\s*\(", code):
        sys.exit("render.py: only mainImage shaders (the Shadertoy form) are supported here")
    lines = ["#version 300 es", "precision highp float;", "precision highp int;"]
    for typ, name in UNIFORMS:
        base = name.split("[")[0]
        if re.search(r"\b%s\b" % base, code) and not re.search(r"uniform\s+\w+\s+%s\b" % base, code):
            lines.append("uniform %s %s;" % (typ, name))
    prelude = len(lines)
    src = "\n".join(lines) + "\n" + code + "\nout vec4 tlFragColor;\nvoid main() {\n    vec4 c = vec4(0.0);\n    mainImage(c, gl_FragCoord.xy);\n    tlFragColor = vec4(c.rgb, 1.0);\n}\n"
    return src, prelude


def map_errors(log, offset):
    out = []
    for line in log.splitlines():
        m = re.search(r"0:(\d+)", line) or re.search(r"\((\d+)\)", line)
        if m:
            n = int(m.group(1)) - offset
            line = line.replace(m.group(0), "line %d" % n if n > 0 else "prelude")
        out.append(line)
    return "\n".join(out)


def glslang_check(src, offset):
    path = os.path.join(os.environ.get("TMPDIR", "/tmp"), "render_check_%d.frag" % os.getpid())
    with open(path, "w") as f:
        f.write(src)
    try:
        r = subprocess.run(["glslangValidator", "-S", "frag", path], capture_output=True, text=True)
    finally:
        os.unlink(path)
    if r.returncode != 0:
        return map_errors(r.stdout + r.stderr, offset)
    return None


class Renderer:
    def __init__(self, code, w, h, look, params, intensity, channel0=None):
        self.w, self.h = w, h
        src, offset = build(code)
        err = glslang_check(src, offset)
        if err:
            raise SystemExit("GLSL ES 3.00 check failed (glslangValidator, lines are yours):\n" + err)
        self.ctx = moderngl.create_standalone_context(backend="egl", require=330)
        try:
            self.prog = self.ctx.program(vertex_shader=VERT, fragment_shader=src)
        except moderngl.Error as e:
            raise SystemExit("compile failed (lines are yours):\n" + map_errors(str(e), offset))
        vbo = self.ctx.buffer(np.array([-1, -1, 3, -1, -1, 3], dtype="f4").tobytes())
        self.vao = self.ctx.vertex_array(self.prog, [(vbo, "2f", "p")])
        self.fbo = self.ctx.simple_framebuffer((w, h), components=4)
        black = self.ctx.texture((1, 1), 4, bytes(4))
        for i in range(4):
            self.set("iChannel%d" % i, i)
            black.use(i)
        if channel0:
            im = Image.open(channel0).convert("RGBA")
            scale = max(w / im.width, h / im.height)
            im = im.resize((max(w, round(im.width * scale)), max(h, round(im.height * scale))), Image.LANCZOS)
            left, top = (im.width - w) // 2, (im.height - h) // 2
            im = im.crop((left, top, left + w, top + h)).transpose(Image.FLIP_TOP_BOTTOM)
            tex = self.ctx.texture((w, h), 4, im.tobytes())
            tex.filter = (moderngl.LINEAR, moderngl.LINEAR)
            tex.repeat_x = tex.repeat_y = False
            tex.use(0)
            self.set("iChannelResolution", [(float(w), float(h), 1.0)] + [(0.0, 0.0, 0.0)] * 3)
        acc, surf, on, dark = LOOKS[look]
        self.set("tlColor0", acc); self.set("tlColor1", surf); self.set("tlColor2", on)
        self.set("tlDark", dark); self.set("tlBattery", 0.8); self.set("tlKeyboard", 0.0)
        self.set("tlIntensity", intensity); self.set("iFrameRate", 30.0); self.set("tlPhotoHome", (0.0, 0.0, 1.0, 1.0))
        self.set("iResolution", (float(w), float(h), 1.0))
        now = datetime.datetime.now()
        self.set("iDate", (now.year, now.month - 1, now.day, now.hour * 3600 + now.minute * 60.0))
        for name, (lo, hi, default) in parse_params(code).items():
            self.set(name, params.get(name, default))

    def set(self, name, value):
        if name in self.prog:
            self.prog[name].value = value

    def frame(self, t, dt, n, mouse=(0, 0, 0, 0), view=(0.0, 0.0), touch_age=1e6):
        self.set("iTime", t); self.set("iTimeDelta", dt); self.set("iFrame", n)
        self.set("iMouse", mouse); self.set("tlViewOffset", view); self.set("tlPageOffset", view[0] % 1.0)
        self.set("tlTouchAge", touch_age)
        self.fbo.use(); self.fbo.clear()
        self.vao.render(moderngl.TRIANGLES)
        data = self.fbo.read(components=3)
        return Image.frombytes("RGB", (self.w, self.h), data).transpose(Image.FLIP_TOP_BOTTOM)


def parse_params(code):
    return {m.group(1): (float(m.group(3)), float(m.group(4)), float(m.group(5))) for m in PARAM_RE.finditer(code)}


def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def clip(r, out, speed, fps=30, seconds=9.0):
    proc = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24",
                             "-s", "%dx%d" % (r.w, r.h), "-r", str(fps), "-i", "-", "-c:v", "libx264",
                             "-pix_fmt", "yuv420p", "-crf", "20", "-movflags", "+faststart", out],
                            stdin=subprocess.PIPE)
    clock, last_down, held = 0.0, -1.0, None
    rest_at, stop_at = 7.4, 8.0
    for n in range(int(seconds * fps)):
        wall = n / fps
        # Clock rate: 0 at rest before the wake, 1 while awake, easing to 0 between rest_at and stop_at.
        if wall < 0.6:
            rate = 0.0
        elif wall < rest_at:
            rate = 1.0
        else:
            rate = 1.0 - smooth((wall - rest_at) / (stop_at - rest_at))
        dt = rate * speed / fps
        clock += dt
        view = (smooth((wall - 0.6) / 0.6), 0.0)
        mouse, age = (0, 0, 0, 0), 1e6
        if 2.4 <= wall <= 3.4:
            k = (wall - 2.4) / 1.0
            x, y = r.w * (0.3 + 0.4 * k), r.h * (0.35 + 0.2 * math.sin(k * math.pi))
            if last_down < 0:
                last_down = wall
                click = (x, y)
                mouse = (x, y, x, y)                          # Shadertoy: the click frame
            else:
                mouse = (x, y, click[0], -click[1])           # held: z > 0, w < 0
            age = 0.0
            lift = (x, y)
        elif last_down >= 0:
            age = wall - 3.4
            mouse = (lift[0], lift[1], -click[0], -click[1])  # released: z, w < 0
        if rate == 0.0 and wall > stop_at and held is not None:
            img = held
        else:
            img = r.frame(clock, dt, n, mouse, view, age)
            held = img
        proc.stdin.write(img.tobytes())
    proc.stdin.close()
    proc.wait()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("shader")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--still")
    ap.add_argument("--clip")
    ap.add_argument("--sheet")
    ap.add_argument("--t", type=float, default=3.0)
    ap.add_argument("--look", default="dark", choices=sorted(LOOKS))
    ap.add_argument("--size", default="540x1200")
    ap.add_argument("--param", action="append", default=[])
    ap.add_argument("--intensity", type=float, default=0.5)
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--channel0")
    ap.add_argument("--paths", help="OUT.png: a long exposure of --dur seconds from --t, showing how things move")
    ap.add_argument("--strip", help="OUT.png: --n frames --dt seconds apart from --t, side by side")
    ap.add_argument("--dur", type=float, default=2.0)
    ap.add_argument("--dt", type=float, default=0.25)
    ap.add_argument("--n", type=int, default=6)
    ap.add_argument("--tap", help="X,Y,AGE: a released touch at fractions of the screen, AGE seconds ago")
    a = ap.parse_args()
    w, h = (int(v) for v in a.size.split("x"))
    code = open(a.shader).read()
    params = {k: float(v) for k, v in (p.split("=", 1) for p in a.param)}
    r = Renderer(code, w, h, a.look, params, a.intensity, a.channel0)
    if a.check:
        r.frame(1.0, 1 / 30, 30)
        print("ok; params:", parse_params(code) or "none")
    if a.still:
        mouse, age = (0, 0, 0, 0), 1e6
        if a.tap:
            tx, ty, age = (float(v) for v in a.tap.split(","))
            x, y = tx * w, ty * h
            mouse = (x, y, -x, -y)
        r.frame(a.t, 1 / 30, int(a.t * 30), mouse, (0.0, 0.0), age).save(a.still)
    if a.paths or a.strip:
        import numpy as np
        from PIL import Image
        def at(t):
            return r.frame(t, 1 / 30, int(t * 30), (0, 0, 0, 0), (0.0, 0.0), 1e6)
        if a.paths:
            frames = [np.asarray(at(a.t + i / 30.0), dtype=np.float32) for i in range(int(a.dur * 30))]
            stack = np.stack(frames)
            # Brightest-over-time keeps every position a bright thing passed through;
            # dark things show as the minimum. Side by side: max | min.
            out = np.concatenate([stack.max(0), stack.min(0)], axis=1)
            Image.fromarray(out.clip(0, 255).astype(np.uint8)).save(a.paths)
        if a.strip:
            ims = [at(a.t + i * a.dt) for i in range(a.n)]
            w0, h0 = ims[0].size
            sheet = Image.new("RGB", (w0 * a.n, h0))
            for i, im in enumerate(ims):
                sheet.paste(im, (i * w0, 0))
            sheet.save(a.strip)
    if a.sheet:
        ts = (0.0, 7.0, 23.0, 61.0)
        tiles = [r.frame(t, 1 / 30, int(t * 30)) for t in ts]
        sheet = Image.new("RGB", (w * len(ts) + 12 * (len(ts) - 1), h), (40, 40, 40))
        for i, im in enumerate(tiles):
            sheet.paste(im, (i * (w + 12), 0))
        sheet.save(a.sheet)
    if a.clip:
        clip(r, a.clip, a.speed)


if __name__ == "__main__":
    main()

"""
Epiplono (επιπλώνω) — 10 s 3D animated ad for an AI virtual-staging service.

Builds the whole scene from scratch, renders a PNG sequence with Eevee and
encodes H.264 MP4s with ffmpeg.

    blender -b -P epiplono_ad.py                       # final: 9:16 + 1:1, PNGs + MP4s
    blender -b -P epiplono_ad.py -- --preview          # 25 % res, every 5th frame
    blender -b -P epiplono_ad.py -- --formats 9x16     # only the vertical version
    blender -b -P epiplono_ad.py -- --frames 270-270   # a single frame
    blender -b -P epiplono_ad.py -- --samples 64       # Eevee render samples

Also works with the pip `bpy` module:  python epiplono_ad.py -- --preview

Outputs (relative to the current directory):
    renders/9x16/frame_0001.png ...   epiplono_ad_9x16.mp4
    renders/1x1/frame_0001.png ...    epiplono_ad_1x1.mp4

Everything you are likely to tweak (text, colours, timing, camera) lives in the
CONFIG section right below.
"""

import argparse
import math
import os
import random
import shutil
import subprocess
import sys

import bpy  # noqa: E402  (bpy must be imported before bmesh when used as a module)
import bmesh
from mathutils import Euler, Matrix, Vector

# =============================================================================
# CONFIG
# =============================================================================

FPS = 30
DURATION_S = 10.0
FRAME_END = int(FPS * DURATION_S)  # 300 frames, numbered 1..300

TEXT = {
    "title": "ΕΠΙΠΛΩΝΩ",
    "line1": "Από άδειο σε επιπλωμένο σε 10 λεπτά",
    "line2": "Virtual staging για αγγελίες ακινήτων",
    "url": "epiplono.gr",
}

# Palette (sRGB hex). Warm whites, oak, sage green, terracotta accent.
PALETTE = {
    "wall": "#EEEAE3",
    "ceiling": "#F4F2EE",
    "trim": "#F2EFEA",
    "oak": "#C29466",
    "oak_light": "#D2A97C",
    "oak_dark": "#9C7048",
    "floor_a": "#D3AB7E",
    "floor_b": "#C89F72",
    "sage": "#8E9E80",
    "sage_dark": "#5F6E55",
    "olive_leaf": "#7C8A62",
    "terracotta": "#C0623F",
    "terracotta_light": "#D98A68",
    "cream": "#EFE6D6",
    "linen": "#E8DFCF",
    "charcoal": "#2A2724",
    "metal": "#1E1D1C",
    "sky": "#CFE3F2",
    "text_dark": "#2B2622",
    "text_soft": "#5B524A",
    "card": "#FBF8F3",
}

# Animation timing, in seconds. Each furniture piece: (start, duration).
TIMING = {
    "rug": (2.0, 0.8),
    "sofa": (2.4, 0.9),
    "coffee_table": (2.8, 0.75),
    "floor_lamp": (3.2, 0.85),
    "plant": (3.6, 0.9),
    "wall_art": (4.0, 0.75),
    "pillows": (4.4, 0.6),
    "table_decor": (4.8, 0.6),
    "lamp_on": (5.4, 0.8),
    "camera_settle": 8.0,  # camera dolly eases from 0 s to this time
    "camera_pan": 4.5,     # pan from the window toward the sofa wall ends here
    # Text: (start, duration) of each fade/slide-up
    "title": (7.0, 0.7),
    "accent": (7.25, 0.6),
    "card": (7.35, 0.6),
    "line1": (7.55, 0.6),
    "line2": (7.8, 0.6),
    "url": (8.1, 0.6),
}

# Per output format: resolution, camera path (start -> end) and text layout.
FORMATS = {
    "9x16": {
        "res": (1080, 1920),
        "lens": 18.0,
        "cam_start": (1.35, -3.85, 1.30),
        "cam_end": (0.95, -2.60, 1.18),
        "aim_start": (-1.05, 1.40, 1.05),
        "aim_end": (0.05, 1.30, 0.74),
        "title_y": 0.70,     # fraction of half-height (0 = centre, 1 = top)
        "title_w": 0.78,     # max width as fraction of frame width
        "card_y": -0.70,
        "card_h": 0.38,
        "card_w": 0.86,
    },
    "1x1": {
        "res": (1080, 1080),
        "lens": 24.0,
        "cam_start": (1.45, -4.10, 1.30),
        "cam_end": (0.95, -2.85, 1.12),
        "aim_start": (-1.45, 1.40, 1.05),
        "aim_end": (0.02, 1.30, 0.70),
        "title_y": 0.76,
        "title_w": 0.50,
        "card_y": -0.77,
        "card_h": 0.36,
        "card_w": 0.62,
    },
}

DOF_FSTOP = 2.8          # lower = more background blur
EXPOSURE = 0.12
LOOK = "AgX - Medium High Contrast"

FONT_CANDIDATES = {
    "bold": [
        "/usr/share/fonts/opentype/inter/InterDisplay-Bold.otf",
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
    "medium": [
        "/usr/share/fonts/opentype/inter/Inter-Medium.otf",
        "/usr/share/fonts/opentype/inter/Inter-Regular.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/Library/Fonts/Arial Unicode.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ],
    "semibold": [
        "/usr/share/fonts/opentype/inter/Inter-SemiBold.otf",
        "/usr/share/fonts/opentype/inter/Inter-Bold.otf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ],
}

# =============================================================================
# Helpers
# =============================================================================


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser(prog="epiplono_ad.py")
    p.add_argument("--preview", action="store_true", help="25%% res, every 5th frame")
    p.add_argument("--formats", default="9x16,1x1")
    p.add_argument("--frames", default=None, help="e.g. 1-300 or 270-270")
    p.add_argument("--step", type=int, default=None)
    p.add_argument("--percent", type=int, default=None)
    p.add_argument("--samples", type=int, default=None)
    p.add_argument("--out", default="renders")
    p.add_argument("--no-video", action="store_true")
    p.add_argument("--video-only", action="store_true",
                   help="skip rendering; encode existing renders/<fmt>/frame_####.png")
    p.add_argument("--save-blend", default=None, help="also save the .blend here")
    return p.parse_args(argv)


def srgb(hex_str, alpha=1.0):
    h = hex_str.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (*out, alpha)


def C(name, alpha=1.0):
    return srgb(PALETTE[name], alpha)


def sec(t):
    """Seconds -> frame number (frames start at 1)."""
    return 1 + t * FPS


def clamp01(x):
    return max(0.0, min(1.0, x))


def ease_out_cubic(t):
    t = clamp01(t)
    return 1 - (1 - t) ** 3


def ease_in_out_cubic(t):
    t = clamp01(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_out_back(t, s=1.45):
    t = clamp01(t) - 1
    return 1 + (s + 1) * t ** 3 + s * t ** 2


def smootherstep(t):
    t = clamp01(t)
    return t * t * t * (t * (t * 6 - 15) + 10)


def find_greek_font(kind):
    """Pick the first existing candidate; otherwise ask fontconfig for any
    font that covers Greek (fc-list :lang=el)."""
    for path in FONT_CANDIDATES[kind]:
        if os.path.exists(path):
            return path
    try:
        style = "Bold" if kind != "medium" else "Regular"
        out = subprocess.run(["fc-list", f":lang=el:style={style}", "file"],
                             capture_output=True, text=True).stdout
        files = [l.split(":")[0].strip() for l in out.splitlines() if l.strip()]
        files = [f for f in files if "Mono" not in f and "Italic" not in f]
        if files:
            return sorted(files)[0]
    except FileNotFoundError:
        pass
    raise RuntimeError("No Greek-capable font found; install fonts-dejavu or edit FONT_CANDIDATES")


def font_has_greek(path):
    try:
        out = subprocess.run(["fc-query", "--format=%{lang}", path],
                             capture_output=True, text=True).stdout
        return "el" in out.split("|")
    except FileNotFoundError:
        return True  # cannot check; assume the curated candidates are fine


# ---------------------------------------------------------------- materials --

def new_mat(name):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return m, nt, bsdf


def set_in(node, name, value):
    if name in node.inputs:
        node.inputs[name].default_value = value


def mat_simple(name, color, rough=0.5, metal=0.0, sheen=0.0, coat=0.0, bump_scale=0.0,
               bump_strength=0.05):
    m, nt, b = new_mat(name)
    set_in(b, "Base Color", color)
    set_in(b, "Roughness", rough)
    set_in(b, "Metallic", metal)
    if sheen:
        set_in(b, "Sheen Weight", sheen)
        set_in(b, "Sheen Roughness", 0.5)
    if coat:
        set_in(b, "Coat Weight", coat)
        set_in(b, "Coat Roughness", 0.15)
    if bump_scale:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        nz = nt.nodes.new("ShaderNodeTexNoise")
        nz.inputs["Scale"].default_value = bump_scale
        nz.inputs["Detail"].default_value = 8.0
        nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
        bp = nt.nodes.new("ShaderNodeBump")
        bp.inputs["Strength"].default_value = bump_strength
        nt.links.new(nz.outputs["Fac"], bp.inputs["Height"])
        nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    return m


def mat_fabric(name, color, weave=380.0):
    """Woven fabric: sheen + fine anisotropic-looking weave bump + slight colour noise."""
    m, nt, b = new_mat(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    wave1 = nt.nodes.new("ShaderNodeTexWave")
    wave1.wave_type = "BANDS"
    wave1.bands_direction = "X"
    wave1.inputs["Scale"].default_value = weave
    wave2 = nt.nodes.new("ShaderNodeTexWave")
    wave2.wave_type = "BANDS"
    wave2.bands_direction = "Y"
    wave2.inputs["Scale"].default_value = weave
    for w in (wave1, wave2):
        nt.links.new(tc.outputs["Object"], w.inputs["Vector"])
        w.inputs["Distortion"].default_value = 1.5
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(wave1.outputs["Fac"], mul.inputs[0])
    nt.links.new(wave2.outputs["Fac"], mul.inputs[1])
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.25
    bp.inputs["Distance"].default_value = 0.002
    nt.links.new(mul.outputs[0], bp.inputs["Height"])
    nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    # subtle mottling
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 6.0
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = tuple(c * 0.9 for c in color[:3]) + (1,)
    ramp.color_ramp.elements[1].color = tuple(min(1, c * 1.06) for c in color[:3]) + (1,)
    nt.links.new(nz.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
    set_in(b, "Roughness", 0.92)
    set_in(b, "Sheen Weight", 0.6)
    set_in(b, "Sheen Roughness", 0.45)
    set_in(b, "Sheen Tint", (1, 1, 1, 1))
    return m


def mat_wood(name, light, dark, rough=0.45, ring_scale=3.0, along="Z"):
    """Procedural oak: stretched noise + wave rings mixed between two tones."""
    m, nt, b = new_mat(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    stretch = {"X": (0.08, 1.0, 1.0), "Y": (1.0, 0.08, 1.0), "Z": (1.0, 1.0, 0.08)}[along]
    mp.inputs["Scale"].default_value = stretch
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    wave = nt.nodes.new("ShaderNodeTexWave")
    wave.wave_type = "RINGS"
    wave.inputs["Scale"].default_value = ring_scale
    wave.inputs["Distortion"].default_value = 6.0
    wave.inputs["Detail"].default_value = 3.0
    nt.links.new(mp.outputs["Vector"], wave.inputs["Vector"])
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 40.0
    nz.inputs["Detail"].default_value = 6.0
    nt.links.new(mp.outputs["Vector"], nz.inputs["Vector"])
    mix = nt.nodes.new("ShaderNodeMath")
    mix.operation = "MULTIPLY_ADD"
    mix.inputs[1].default_value = 0.6
    nt.links.new(wave.outputs["Fac"], mix.inputs[0])
    nt.links.new(nz.outputs["Fac"], mix.inputs[2])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.35
    ramp.color_ramp.elements[0].color = dark
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = light
    nt.links.new(mix.outputs[0], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.04
    nt.links.new(mix.outputs[0], bp.inputs["Height"])
    nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    set_in(b, "Roughness", rough)
    return m


def mat_floor():
    """Light oak planks running toward the camera (brick texture + grain)."""
    m, nt, b = new_mat("OakFloor")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Rotation"].default_value = (0, 0, math.radians(90))
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])
    brick = nt.nodes.new("ShaderNodeTexBrick")
    brick.offset = 0.37
    brick.offset_frequency = 1
    brick.squash = 1.0
    brick.inputs["Scale"].default_value = 1.0
    brick.inputs["Mortar Size"].default_value = 0.0025
    brick.inputs["Mortar Smooth"].default_value = 0.3
    brick.inputs["Bias"].default_value = 0.0
    brick.inputs["Brick Width"].default_value = 1.35
    brick.inputs["Row Height"].default_value = 0.19
    brick.inputs["Color1"].default_value = C("floor_a")
    brick.inputs["Color2"].default_value = C("floor_b")
    brick.inputs["Mortar"].default_value = C("oak_dark")
    nt.links.new(mp.outputs["Vector"], brick.inputs["Vector"])
    # grain
    mp2 = nt.nodes.new("ShaderNodeMapping")
    mp2.inputs["Scale"].default_value = (1.0, 0.06, 1.0)
    nt.links.new(tc.outputs["Object"], mp2.inputs["Vector"])
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 30.0
    nz.inputs["Detail"].default_value = 8.0
    nz.inputs["Distortion"].default_value = 0.6
    nt.links.new(mp2.outputs["Vector"], nz.inputs["Vector"])
    grain = nt.nodes.new("ShaderNodeValToRGB")
    grain.color_ramp.elements[0].position = 0.3
    grain.color_ramp.elements[0].color = (0.82, 0.78, 0.74, 1)
    grain.color_ramp.elements[1].position = 0.7
    grain.color_ramp.elements[1].color = (1.0, 1.0, 1.0, 1)
    nt.links.new(nz.outputs["Fac"], grain.inputs["Fac"])
    mul = nt.nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs["Factor"].default_value = 1.0
    nt.links.new(brick.outputs["Color"], mul.inputs[6])
    nt.links.new(grain.outputs["Color"], mul.inputs[7])
    nt.links.new(mul.outputs[2], b.inputs["Base Color"])
    inv = nt.nodes.new("ShaderNodeMath")
    inv.operation = "SUBTRACT"
    inv.inputs[0].default_value = 1.0
    nt.links.new(brick.outputs["Fac"], inv.inputs[1])
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.25
    bp.inputs["Distance"].default_value = 0.002
    nt.links.new(inv.outputs[0], bp.inputs["Height"])
    nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    rr = nt.nodes.new("ShaderNodeMapRange")
    rr.inputs["To Min"].default_value = 0.32
    rr.inputs["To Max"].default_value = 0.5
    nt.links.new(nz.outputs["Fac"], rr.inputs["Value"])
    nt.links.new(rr.outputs["Result"], b.inputs["Roughness"])
    return m


def mat_rug():
    """Cream wool rug with a thin terracotta border band (UV based)."""
    m, nt, b = new_mat("Rug")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["UV"], sep.inputs["Vector"])

    def edge_dist(axis_out):
        # min(u, 1-u)
        a = nt.nodes.new("ShaderNodeMath")
        a.operation = "SUBTRACT"
        a.inputs[0].default_value = 1.0
        nt.links.new(axis_out, a.inputs[1])
        mn = nt.nodes.new("ShaderNodeMath")
        mn.operation = "MINIMUM"
        nt.links.new(axis_out, mn.inputs[0])
        nt.links.new(a.outputs[0], mn.inputs[1])
        return mn.outputs[0]

    # scale u/v distances by aspect so the border has equal thickness
    du = edge_dist(sep.outputs["X"])
    dv = edge_dist(sep.outputs["Y"])
    su = nt.nodes.new("ShaderNodeMath")
    su.operation = "MULTIPLY"
    su.inputs[1].default_value = 2.5   # rug width (m)
    nt.links.new(du, su.inputs[0])
    sv = nt.nodes.new("ShaderNodeMath")
    sv.operation = "MULTIPLY"
    sv.inputs[1].default_value = 1.8   # rug depth (m)
    nt.links.new(dv, sv.inputs[0])
    d = nt.nodes.new("ShaderNodeMath")
    d.operation = "MINIMUM"
    nt.links.new(su.outputs[0], d.inputs[0])
    nt.links.new(sv.outputs[0], d.inputs[1])
    # band between 0.09 m and 0.13 m from the edge
    lo = nt.nodes.new("ShaderNodeMath")
    lo.operation = "GREATER_THAN"
    lo.inputs[1].default_value = 0.10
    nt.links.new(d.outputs[0], lo.inputs[0])
    hi = nt.nodes.new("ShaderNodeMath")
    hi.operation = "LESS_THAN"
    hi.inputs[1].default_value = 0.13
    nt.links.new(d.outputs[0], hi.inputs[0])
    band = nt.nodes.new("ShaderNodeMath")
    band.operation = "MULTIPLY"
    nt.links.new(lo.outputs[0], band.inputs[0])
    nt.links.new(hi.outputs[0], band.inputs[1])
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    nt.links.new(band.outputs[0], mix.inputs["Factor"])
    mix.inputs[6].default_value = C("cream")
    mix.inputs[7].default_value = C("terracotta")
    # wool fuzz
    nz = nt.nodes.new("ShaderNodeTexNoise")
    nz.inputs["Scale"].default_value = 220.0
    nz.inputs["Detail"].default_value = 4.0
    nt.links.new(tc.outputs["Object"], nz.inputs["Vector"])
    mul = nt.nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs["Factor"].default_value = 0.18
    nt.links.new(mix.outputs[2], mul.inputs[6])
    nt.links.new(nz.outputs["Color"], mul.inputs[7])
    nt.links.new(mul.outputs[2], b.inputs["Base Color"])
    bp = nt.nodes.new("ShaderNodeBump")
    bp.inputs["Strength"].default_value = 0.35
    nt.links.new(nz.outputs["Fac"], bp.inputs["Height"])
    nt.links.new(bp.outputs["Normal"], b.inputs["Normal"])
    set_in(b, "Roughness", 0.95)
    set_in(b, "Sheen Weight", 0.8)
    return m


def mat_art():
    """Minimal Mediterranean print: terracotta sun over sage hills on cream."""
    m, nt, b = new_mat("ArtPrint")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["UV"], sep.inputs["Vector"])
    # sun disc
    dist = nt.nodes.new("ShaderNodeVectorMath")
    dist.operation = "DISTANCE"
    dist.inputs[1].default_value = (0.60, 0.60, 0.0)
    comb = nt.nodes.new("ShaderNodeCombineXYZ")
    nt.links.new(sep.outputs["X"], comb.inputs["X"])
    ys = nt.nodes.new("ShaderNodeMath")
    ys.operation = "MULTIPLY"
    ys.inputs[1].default_value = 0.72  # art aspect (h / w), keeps the disc round
    nt.links.new(sep.outputs["Y"], ys.inputs[0])
    nt.links.new(ys.outputs[0], comb.inputs["Y"])
    dist.inputs[1].default_value = (0.60, 0.60 * 0.72, 0.0)
    nt.links.new(comb.outputs["Vector"], dist.inputs[0])
    sun = nt.nodes.new("ShaderNodeMath")
    sun.operation = "LESS_THAN"
    sun.inputs[1].default_value = 0.15
    nt.links.new(dist.outputs["Value"], sun.inputs[0])
    # hill: y < 0.36 + 0.07*sin(5x)
    sx = nt.nodes.new("ShaderNodeMath")
    sx.operation = "MULTIPLY"
    sx.inputs[1].default_value = 5.0
    nt.links.new(sep.outputs["X"], sx.inputs[0])
    sn = nt.nodes.new("ShaderNodeMath")
    sn.operation = "SINE"
    nt.links.new(sx.outputs[0], sn.inputs[0])
    hy = nt.nodes.new("ShaderNodeMath")
    hy.operation = "MULTIPLY_ADD"
    hy.inputs[1].default_value = 0.07
    hy.inputs[2].default_value = 0.36
    nt.links.new(sn.outputs[0], hy.inputs[0])
    hill = nt.nodes.new("ShaderNodeMath")
    hill.operation = "LESS_THAN"
    nt.links.new(sep.outputs["Y"], hill.inputs[0])
    nt.links.new(hy.outputs[0], hill.inputs[1])
    # second, darker hill
    sx2 = nt.nodes.new("ShaderNodeMath")
    sx2.operation = "MULTIPLY_ADD"
    sx2.inputs[1].default_value = 3.0
    sx2.inputs[2].default_value = 2.0
    nt.links.new(sep.outputs["X"], sx2.inputs[0])
    sn2 = nt.nodes.new("ShaderNodeMath")
    sn2.operation = "SINE"
    nt.links.new(sx2.outputs[0], sn2.inputs[0])
    hy2 = nt.nodes.new("ShaderNodeMath")
    hy2.operation = "MULTIPLY_ADD"
    hy2.inputs[1].default_value = 0.05
    hy2.inputs[2].default_value = 0.2
    nt.links.new(sn2.outputs[0], hy2.inputs[0])
    hill2 = nt.nodes.new("ShaderNodeMath")
    hill2.operation = "LESS_THAN"
    nt.links.new(sep.outputs["Y"], hill2.inputs[0])
    nt.links.new(hy2.outputs[0], hill2.inputs[1])

    m1 = nt.nodes.new("ShaderNodeMix")
    m1.data_type = "RGBA"
    nt.links.new(sun.outputs[0], m1.inputs["Factor"])
    m1.inputs[6].default_value = C("cream")
    m1.inputs[7].default_value = C("terracotta")
    m2 = nt.nodes.new("ShaderNodeMix")
    m2.data_type = "RGBA"
    nt.links.new(hill.outputs[0], m2.inputs["Factor"])
    nt.links.new(m1.outputs[2], m2.inputs[6])
    m2.inputs[7].default_value = C("sage")
    m3 = nt.nodes.new("ShaderNodeMix")
    m3.data_type = "RGBA"
    nt.links.new(hill2.outputs[0], m3.inputs["Factor"])
    nt.links.new(m2.outputs[2], m3.inputs[6])
    m3.inputs[7].default_value = C("sage_dark")
    nt.links.new(m3.outputs[2], b.inputs["Base Color"])
    set_in(b, "Roughness", 0.85)
    return m


def mat_lampshade():
    m, nt, b = new_mat("LampShade")
    set_in(b, "Base Color", C("linen"))
    set_in(b, "Roughness", 0.9)
    set_in(b, "Emission Color", srgb("#FFD9A8"))
    set_in(b, "Emission Strength", 0.0)
    return m


# --------------------------------------------------------------- geometry ---

ROOT = {}


def link(obj, coll=None):
    (coll or ROOT["coll"]).objects.link(obj)
    return obj


def mesh_obj(name, bm, mat=None, smooth=True):
    me = bpy.data.meshes.new(name)
    bm.to_mesh(me)
    bm.free()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    ob = bpy.data.objects.new(name, me)
    if mat:
        me.materials.append(mat)
    return link(ob)


def add_bevel(ob, width, segments=3, harden=True):
    md = ob.modifiers.new("Bevel", "BEVEL")
    md.width = width
    md.segments = segments
    md.limit_method = "ANGLE"
    md.angle_limit = math.radians(40)
    md.harden_normals = harden
    return md


def add_subsurf(ob, levels=1):
    md = ob.modifiers.new("Subsurf", "SUBSURF")
    md.levels = levels
    md.render_levels = levels
    return md


def box(name, size, loc, mat, bevel=0.01, segments=3, subsurf=0, parent=None, rot=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=bm.verts)
    ob = mesh_obj(name, bm, mat)
    ob.location = loc
    ob.rotation_euler = rot
    if bevel:
        add_bevel(ob, bevel, segments, harden=not subsurf)
    if subsurf:
        add_subsurf(ob, subsurf)
    if parent:
        ob.parent = parent
    return ob


def cylinder(name, r1, r2, depth, loc, mat, verts=48, bevel=0.0, segments=2, parent=None,
             rot=(0, 0, 0)):
    bm = bmesh.new()
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=verts,
                          radius1=r1, radius2=r2, depth=depth)
    ob = mesh_obj(name, bm, mat)
    ob.location = loc
    ob.rotation_euler = rot
    if bevel:
        add_bevel(ob, bevel, segments, harden=False)
    if parent:
        ob.parent = parent
    return ob


def lathe(name, profile, loc, mat, steps=64, parent=None):
    """Revolve a (radius, z) profile around Z — used for pots and vases."""
    bm = bmesh.new()
    rings = []
    for i in range(steps):
        a = 2 * math.pi * i / steps
        ring = [bm.verts.new((r * math.cos(a), r * math.sin(a), z)) for r, z in profile]
        rings.append(ring)
    for i in range(steps):
        r0, r1 = rings[i], rings[(i + 1) % steps]
        for j in range(len(profile) - 1):
            bm.faces.new((r0[j], r1[j], r1[j + 1], r0[j + 1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    ob = mesh_obj(name, bm, mat)
    ob.location = loc
    if parent:
        ob.parent = parent
    return ob


def empty(name, loc, parent=None):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.2
    e.location = loc
    if parent:
        e.parent = parent
    return link(e)


# =============================================================================
# Scene building
# =============================================================================

ROOM = dict(x0=-2.4, x1=2.6, y0=-6.0, y1=2.0, h=2.85, t=0.2)
WINDOW = dict(y0=-1.25, y1=1.45, z0=0.06, z1=2.45)


def build_room(M):
    x0, x1, y0, y1, h, t = (ROOM[k] for k in ("x0", "x1", "y0", "y1", "h", "t"))
    W, D = x1 - x0, y1 - y0
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    floor = box("Floor", (W + 2 * t, D + 2 * t, t), (cx, cy, -t / 2), M["floor"], bevel=0)
    floor.data.materials[0] = M["floor"]
    box("Ceiling", (W + 2 * t, D + 2 * t, t), (cx, cy, h + t / 2), M["ceiling"], bevel=0)
    box("WallBack", (W + 2 * t, t, h), (cx, y1 + t / 2, h / 2), M["wall"], bevel=0)
    box("WallFront", (W + 2 * t, t, h), (cx, y0 - t / 2, h / 2), M["wall"], bevel=0)
    box("WallRight", (t, D, h), (x1 + t / 2, cy, h / 2), M["wall"], bevel=0)
    # left wall with a floor-to-ceiling window opening
    wy0, wy1, wz0, wz1 = (WINDOW[k] for k in ("y0", "y1", "z0", "z1"))
    lx = x0 - t / 2
    box("WallLeftA", (t, wy0 - y0, h), (lx, (y0 + wy0) / 2, h / 2), M["wall"], bevel=0)
    box("WallLeftB", (t, y1 - wy1, h), (lx, (wy1 + y1) / 2, h / 2), M["wall"], bevel=0)
    box("WallLeftTop", (t, wy1 - wy0, h - wz1), (lx, (wy0 + wy1) / 2, (h + wz1) / 2), M["wall"],
        bevel=0)
    box("WallLeftBot", (t, wy1 - wy0, wz0), (lx, (wy0 + wy1) / 2, wz0 / 2), M["wall"], bevel=0)
    # slim matte frame + mullions
    fw = 0.05
    mid_y = (wy0 + wy1) / 2
    for i, yy in enumerate((wy0 + fw / 2, mid_y, wy1 - fw / 2)):
        box(f"Mullion{i}", (0.07, fw, wz1 - wz0), (x0 - 0.06, yy, (wz0 + wz1) / 2), M["frame"],
            bevel=0.005)
    for i, zz in enumerate((wz0 + fw / 2, 1.95, wz1 - fw / 2)):
        box(f"Transom{i}", (0.07, wy1 - wy0, fw), (x0 - 0.06, mid_y, zz), M["frame"], bevel=0.005)
    # baseboards
    bh, bd = 0.09, 0.015
    box("BaseBack", (W, bd, bh), (cx, y1 - bd / 2, bh / 2), M["trim"], bevel=0.003)
    box("BaseRight", (bd, D, bh), (x1 - bd / 2, cy, bh / 2), M["trim"], bevel=0.003)
    box("BaseLeftA", (bd, wy0 - y0, bh), (x0 + bd / 2, (y0 + wy0) / 2, bh / 2), M["trim"],
        bevel=0.003)
    box("BaseLeftB", (bd, y1 - wy1, bh), (x0 + bd / 2, (wy1 + y1) / 2, bh / 2), M["trim"],
        bevel=0.003)
    # balcony railing outside the window (reads as "Greek apartment")
    for k in range(14):
        yy = wy0 + 0.1 + k * (wy1 - wy0 - 0.2) / 13
        cylinder(f"Rail{k}", 0.012, 0.012, 1.0, (x0 - 1.1, yy, 0.5), M["frame"], verts=12)
    box("RailTop", (0.06, wy1 - wy0 + 0.4, 0.04), (x0 - 1.1, mid_y, 1.0), M["frame"], bevel=0.008)
    box("Balcony", (1.4, wy1 - wy0 + 1.2, 0.12), (x0 - 0.8, mid_y, -0.06), M["stone"], bevel=0.01)


def build_sofa(M, parent):
    """Low modern 3-seater: plinth, arms, 3 seat + 3 back cushions, oak legs."""
    W, D = 2.05, 0.92
    fab, fab2 = M["sofa"], M["sofa"]
    base_h = 0.2
    box("SofaBase", (W, D, 0.16), (0, 0, 0.1 + 0.08), fab, bevel=0.03, segments=4, parent=parent)
    box("SofaBack", (W, 0.2, 0.45), (0, D / 2 - 0.1, 0.18 + 0.3), fab, bevel=0.05, segments=4,
        parent=parent)
    for sx in (-1, 1):
        box(f"SofaArm{sx}", (0.18, D, 0.42), (sx * (W / 2 - 0.09), 0, 0.18 + 0.2), fab,
            bevel=0.06, segments=5, parent=parent)
    seat_w = (W - 0.36) / 3
    for i in range(3):
        x = -W / 2 + 0.18 + seat_w * (i + 0.5)
        box(f"SeatCushion{i}", (seat_w - 0.01, D - 0.26, 0.16), (x, -0.08, 0.26 + 0.08), fab2,
            bevel=0.05, segments=3, subsurf=1, parent=parent)
        box(f"BackCushion{i}", (seat_w - 0.02, 0.2, 0.42), (x, D / 2 - 0.26, 0.34 + 0.21), fab2,
            bevel=0.06, segments=3, subsurf=1, parent=parent, rot=(math.radians(-8), 0, 0))
    for sx in (-1, 1):
        for sy in (-1, 1):
            cylinder("SofaLeg", 0.022, 0.016, base_h - 0.1,
                     (sx * (W / 2 - 0.1), sy * (D / 2 - 0.1), (base_h - 0.1) / 2), M["oak_dark"],
                     verts=16, parent=parent)


def build_pillows(M, parent):
    # (x, yaw, material, y): pillows rest on the seat cushions, leaning on the back cushions
    for i, (x, rz, mat, y) in enumerate(((-0.58, 10, M["terracotta_fabric"], 0.03),
                                          (0.62, -8, M["linen_fabric"], 0.04),
                                          (0.38, -4, M["terracotta_fabric"], -0.05))):
        pv = empty(f"Pillow{i}Pivot", (x, y, 0.43), parent)
        ob = box(f"Pillow{i}", (0.42, 0.13, 0.40), (0, 0, 0.2), mat, bevel=0.06, segments=3,
                 subsurf=2, parent=pv, rot=(math.radians(-14), 0, math.radians(rz)))
        # puff the middle: pinch corners via a simple cast
        cast = ob.modifiers.new("Cast", "CAST")
        cast.factor = 0.35
        cast.use_z = False
        cast.use_x = False


def build_rug(M, parent):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
    bmesh.ops.scale(bm, vec=Vector((2.5, 1.8, 1)), verts=bm.verts)
    # origin on the back edge so the rug "unrolls" toward the camera
    bmesh.ops.translate(bm, vec=Vector((0, -0.9, 0.0)), verts=bm.verts)
    uv = bm.loops.layers.uv.new()
    for f in bm.faces:
        for l in f.loops:
            l[uv].uv = (l.vert.co.x / 2.5 + 0.5, (l.vert.co.y + 0.9) / 1.8 + 0.5 - 0.5)
    ret = bmesh.ops.extrude_face_region(bm, geom=bm.faces[:])
    vs = [e for e in ret["geom"] if isinstance(e, bmesh.types.BMVert)]
    bmesh.ops.translate(bm, vec=Vector((0, 0, 0.012)), verts=vs)
    ob = mesh_obj("Rug", bm, M["rug"])
    add_bevel(ob, 0.006, 2, harden=True)
    ob.parent = parent
    # fix UVs on top face (extruded) so the border band is visible
    me = ob.data
    uvl = me.uv_layers[0]
    for poly in me.polygons:
        for li in poly.loop_indices:
            v = me.vertices[me.loops[li].vertex_index].co
            uvl.data[li].uv = (v.x / 2.5 + 0.5, (v.y + 0.9) / 1.8 + 0.5)
    return ob


def build_coffee_table(M, parent):
    top_h = 0.4
    cylinder("TableTop", 0.48, 0.48, 0.045, (0, 0, top_h - 0.0225), M["oak"], verts=96,
             bevel=0.012, segments=3, parent=parent)
    cylinder("TableShelf", 0.40, 0.40, 0.025, (0, 0, 0.12), M["oak"], verts=96, bevel=0.008,
             parent=parent)
    for i in range(3):
        a = math.radians(90 + i * 120)
        r = 0.34
        leg = cylinder(f"TableLeg{i}", 0.028, 0.02, top_h - 0.045,
                       (r * math.cos(a), r * math.sin(a), (top_h - 0.045) / 2), M["oak"],
                       verts=20, parent=parent)
        leg.rotation_euler = (math.radians(-4) * math.sin(a), math.radians(4) * math.cos(a), 0)


def build_table_decor(M, parent):
    # glazed terracotta vase with dried stems
    prof = [(0.0, 0.0), (0.05, 0.0), (0.075, 0.04), (0.085, 0.1), (0.07, 0.17), (0.035, 0.23),
            (0.03, 0.27), (0.036, 0.29)]
    lathe("Vase", prof, (0.14, 0.06, 0.0), M["ceramic_terracotta"], parent=parent)
    rnd = random.Random(7)
    for i in range(7):
        st = cylinder(f"Stem{i}", 0.003, 0.0015, 0.42, (0.14, 0.06, 0.25 + 0.21), M["dried"],
                      verts=6, parent=parent)
        st.rotation_euler = (rnd.uniform(-0.35, 0.35), rnd.uniform(-0.35, 0.35), 0)
        st.location.z = 0.27 + 0.18
        tip = cylinder(f"StemTip{i}", 0.012, 0.004, 0.06, (0, 0, 0.21), M["dried"], verts=8,
                       parent=st)
    # two books
    box("Book1", (0.26, 0.19, 0.035), (-0.16, -0.06, 0.0175), M["book_sage"], bevel=0.004,
        parent=parent, rot=(0, 0, math.radians(12)))
    box("Book2", (0.22, 0.16, 0.03), (-0.16, -0.06, 0.035 + 0.015), M["book_cream"], bevel=0.004,
        parent=parent, rot=(0, 0, math.radians(-6)))
    # small ceramic bowl
    lathe("Bowl", [(0.0, 0.0), (0.04, 0.0), (0.07, 0.025), (0.085, 0.05), (0.08, 0.052)],
          (-0.13, 0.2, 0.0), M["ceramic_white"], parent=parent)


def build_floor_lamp(M, parent):
    cylinder("LampBase", 0.16, 0.16, 0.025, (0, 0, 0.0125), M["metal"], verts=48, bevel=0.008,
             parent=parent)
    cylinder("LampPole", 0.012, 0.012, 1.42, (0, 0, 0.71), M["metal"], verts=16, parent=parent)
    shade_prof = [(0.17, 1.30), (0.19, 1.30), (0.15, 1.62), (0.13, 1.62)]
    shade = lathe("LampShade", [(0.20, 1.28), (0.15, 1.62)], (0, 0, 0), M["shade"], parent=parent)
    # inner side shows the same glowing material; give the shade thickness
    sol = shade.modifiers.new("Solid", "SOLIDIFY")
    sol.thickness = 0.006
    light = bpy.data.lights.new("LampBulb", "POINT")
    light.color = srgb("#FFC98F")[:3]
    light.energy = 0.0
    light.shadow_soft_size = 0.05
    lo = link(bpy.data.objects.new("LampBulb", light))
    lo.parent = parent
    lo.location = (0, 0, 1.42)
    return shade, light


def build_plant(M, parent):
    """Small olive tree in a terracotta pot."""
    prof = [(0.0, 0.02), (0.17, 0.0), (0.2, 0.02), (0.23, 0.38), (0.25, 0.42), (0.255, 0.46),
            (0.235, 0.46), (0.215, 0.43)]
    lathe("Pot", prof, (0, 0, 0), M["ceramic_terracotta_matte"], parent=parent)
    cylinder("Soil", 0.215, 0.215, 0.02, (0, 0, 0.42), M["soil"], verts=48, parent=parent)
    rnd = random.Random(11)
    # trunk: a few tapered segments with gentle bends
    pts = [Vector((0, 0, 0.42)), Vector((0.02, 0.0, 0.75)), Vector((-0.02, 0.03, 1.05)),
           Vector((0.0, 0.01, 1.25))]
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        d = b - a
        seg = cylinder(f"Trunk{i}", 0.035 - i * 0.008, 0.027 - i * 0.008, d.length,
                       (a + b) / 2, M["bark"], verts=14, parent=parent)
        seg.rotation_mode = "QUATERNION"
        seg.rotation_quaternion = d.to_track_quat("Z", "Y")
    # leaves: one mesh, many narrow ellipses arranged in canopy clusters
    bm = bmesh.new()
    clusters = [(Vector((0.0, 0.0, 1.32)), 0.3), (Vector((0.2, -0.05, 1.12)), 0.2),
                (Vector((-0.2, 0.08, 1.05)), 0.2), (Vector((0.05, 0.12, 1.48)), 0.18),
                (Vector((-0.12, -0.12, 1.25)), 0.2)]
    for c, rad in clusters:
        for _ in range(int(160 * rad / 0.2)):
            p = Vector((rnd.gauss(0, rad * 0.5), rnd.gauss(0, rad * 0.5), rnd.gauss(0, rad * 0.4)))
            pos = c + p
            L, Wd = rnd.uniform(0.07, 0.1), rnd.uniform(0.016, 0.022)
            rot = Euler((rnd.uniform(0, 6.28), rnd.uniform(0, 6.28), rnd.uniform(0, 6.28)))
            mtx = Matrix.Translation(pos) @ rot.to_matrix().to_4x4()
            n = 8
            ring = []
            for k in range(n):
                t = k / (n - 1)
                y = (t - 0.5) * L
                w = math.sin(math.pi * t) * Wd / 2
                ring.append((y, w))
            top = [bm.verts.new(mtx @ Vector((w, y, 0.002 * math.sin(math.pi * k / (n - 1)))))
                   for k, (y, w) in enumerate(ring)]
            bot = [bm.verts.new(mtx @ Vector((-w, y, 0.0))) for y, w in ring]
            for k in range(n - 1):
                quad = (top[k], top[k + 1], bot[k + 1], bot[k])
                try:
                    bm.faces.new(quad)
                except ValueError:
                    pass
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
    leaves = mesh_obj("OliveLeaves", bm, M["leaf"])
    leaves.parent = parent
    # a few twigs into the clusters
    for i, (c, rad) in enumerate(clusters[1:]):
        a = Vector((0, 0.01, 1.0 + 0.1 * i))
        d = c - a
        tw = cylinder(f"Twig{i}", 0.01, 0.006, d.length, (a + c) / 2, M["bark"], verts=8,
                      parent=parent)
        tw.rotation_mode = "QUATERNION"
        tw.rotation_quaternion = d.to_track_quat("Z", "Y")


def build_wall_art(M, parent):
    w, h, depth = 1.15, 0.8, 0.035
    fw = 0.035
    # frame: four oak sticks
    box("ArtFrameT", (w, depth, fw), (0, 0, h / 2 - fw / 2), M["oak"], bevel=0.004, parent=parent)
    box("ArtFrameB", (w, depth, fw), (0, 0, -h / 2 + fw / 2), M["oak"], bevel=0.004,
        parent=parent)
    box("ArtFrameL", (fw, depth, h), (-w / 2 + fw / 2, 0, 0), M["oak"], bevel=0.004,
        parent=parent)
    box("ArtFrameR", (fw, depth, h), (w / 2 - fw / 2, 0, 0), M["oak"], bevel=0.004,
        parent=parent)
    box("ArtMat", (w - 2 * fw, 0.01, h - 2 * fw), (0, 0.005, 0), M["paper"], bevel=0,
        parent=parent)
    # print plane (UV 0..1)
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
    pw, ph = w - 0.2, h - 0.2
    bmesh.ops.scale(bm, vec=Vector((pw, ph, 1)), verts=bm.verts)
    uv = bm.loops.layers.uv.new()
    for f in bm.faces:
        for l in f.loops:
            l[uv].uv = (l.vert.co.x / pw + 0.5, l.vert.co.y / ph + 0.5)
    pr = mesh_obj("ArtPrint", bm, M["art"])
    pr.parent = parent
    pr.rotation_euler = (math.radians(90), 0, 0)
    pr.location = (0, -0.002, 0)


def build_materials():
    M = {}
    M["wall"] = mat_simple("Wall", C("wall"), rough=0.9, bump_scale=60, bump_strength=0.03)
    M["ceiling"] = mat_simple("Ceiling", C("ceiling"), rough=0.95)
    M["trim"] = mat_simple("Trim", C("trim"), rough=0.6)
    M["frame"] = mat_simple("WindowFrame", srgb("#E9E6E0"), rough=0.4, metal=0.0)
    M["stone"] = mat_simple("Stone", srgb("#D9CFC0"), rough=0.8, bump_scale=20, bump_strength=0.1)
    M["floor"] = mat_floor()
    M["sofa"] = mat_fabric("SofaFabric", C("sage"))
    M["terracotta_fabric"] = mat_fabric("TerracottaFabric", C("terracotta"), weave=300)
    M["linen_fabric"] = mat_fabric("LinenFabric", C("linen"), weave=300)
    M["oak"] = mat_wood("Oak", C("oak_light"), C("oak"), rough=0.42)
    M["oak_dark"] = mat_wood("OakDark", C("oak"), C("oak_dark"), rough=0.45)
    M["rug"] = mat_rug()
    M["metal"] = mat_simple("MatteMetal", C("metal"), rough=0.42, metal=1.0)
    M["shade"] = mat_lampshade()
    M["ceramic_terracotta"] = mat_simple("GlazedTerracotta", C("terracotta"), rough=0.22, coat=0.6)
    M["ceramic_terracotta_matte"] = mat_simple("TerracottaPot", C("terracotta_light"), rough=0.75,
                                               bump_scale=40, bump_strength=0.08)
    M["ceramic_white"] = mat_simple("CeramicWhite", srgb("#F3EFE8"), rough=0.25, coat=0.5)
    M["dried"] = mat_simple("DriedStems", srgb("#B89C78"), rough=0.8)
    M["book_sage"] = mat_simple("BookSage", C("sage_dark"), rough=0.7)
    M["book_cream"] = mat_simple("BookCream", C("cream"), rough=0.7)
    M["soil"] = mat_simple("Soil", srgb("#4A3A2E"), rough=0.95, bump_scale=80, bump_strength=0.3)
    M["bark"] = mat_simple("Bark", srgb("#6B5A48"), rough=0.85, bump_scale=60, bump_strength=0.2)
    leaf, nt, b = new_mat("OliveLeaf")
    set_in(b, "Base Color", C("olive_leaf"))
    set_in(b, "Roughness", 0.55)
    set_in(b, "Subsurface Weight", 0.15)
    M["leaf"] = leaf
    M["paper"] = mat_simple("PaperMat", srgb("#F6F2EA"), rough=0.9)
    M["art"] = mat_art()
    return M


def build_world():
    w = bpy.data.worlds.new("World")
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    # camera rays see a bright soft sky through the window;
    # lighting gets a neutral warm-white ambient
    lp = nt.nodes.new("ShaderNodeLightPath")
    sky = nt.nodes.new("ShaderNodeBackground")
    sky.inputs["Color"].default_value = C("sky")
    sky.inputs["Strength"].default_value = 3.0
    amb = nt.nodes.new("ShaderNodeBackground")
    amb.inputs["Color"].default_value = srgb("#F2EBE0")
    amb.inputs["Strength"].default_value = 0.32
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    nt.links.new(amb.outputs[0], mix.inputs[1])
    nt.links.new(sky.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return w


def build_lights():
    # warm late-morning Mediterranean sun through the left window
    sun = bpy.data.lights.new("Sun", "SUN")
    sun.energy = 12.0
    sun.color = srgb("#FFE2BD")[:3]
    sun.angle = math.radians(2.5)
    so = link(bpy.data.objects.new("Sun", sun))
    direction = Vector((1.0, 0.42, -0.62)).normalized()   # light travel direction
    so.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    so.location = (-4, 0, 4)
    # soft sky fill coming in through the window
    win = bpy.data.lights.new("WindowFill", "AREA")
    win.shape = "RECTANGLE"
    win.size = WINDOW["y1"] - WINDOW["y0"]
    win.size_y = WINDOW["z1"] - WINDOW["z0"]
    win.energy = 500.0
    win.color = srgb("#EAF1FA")[:3]
    wo = link(bpy.data.objects.new("WindowFill", win))
    wo.location = (ROOM["x0"] - 0.05, (WINDOW["y0"] + WINDOW["y1"]) / 2,
                   (WINDOW["z0"] + WINDOW["z1"]) / 2)
    wo.rotation_euler = (0, math.radians(90), 0)
    wo.rotation_euler = Vector((1, 0, 0)).to_track_quat("-Z", "Y").to_euler()
    # big soft bounce from the ceiling (fakes light reflected off the white room)
    b = bpy.data.lights.new("CeilingBounce", "AREA")
    b.shape = "RECTANGLE"
    b.size, b.size_y = 4.5, 6.0
    b.energy = 170.0
    b.color = srgb("#FFF3E6")[:3]
    b.use_shadow = True
    bo = link(bpy.data.objects.new("CeilingBounce", b))
    bo.location = (0.1, -1.0, ROOM["h"] - 0.02)
    # warm bounce off the floor toward the back wall / sofa front
    f = bpy.data.lights.new("FloorBounce", "AREA")
    f.shape = "RECTANGLE"
    f.size, f.size_y = 3.5, 2.0
    f.energy = 90.0
    f.color = srgb("#F7D9B8")[:3]
    f.use_shadow = False
    fo = link(bpy.data.objects.new("FloorBounce", f))
    fo.location = (0.0, -1.2, 0.05)
    fo.rotation_euler = (math.radians(180 - 25), 0, 0)


# =============================================================================
# Animation
# =============================================================================

def key_xform(ob, frame, loc=None, scale=None, rot=None):
    if loc is not None:
        ob.location = loc
        ob.keyframe_insert("location", frame=frame)
    if scale is not None:
        ob.scale = scale
        ob.keyframe_insert("scale", frame=frame)
    if rot is not None:
        ob.rotation_euler = rot
        ob.keyframe_insert("rotation_euler", frame=frame)


def linearize(ob):
    """Per-frame baked keys -> linear interpolation keeps our custom easing exact."""
    ad = ob.animation_data
    if not ad or not ad.action:
        return
    for fc in iter_fcurves(ad):
        for kp in fc.keyframe_points:
            kp.interpolation = "LINEAR"


def iter_fcurves(ad):
    act = ad.action
    if hasattr(act, "fcurves") and not hasattr(act, "layers"):
        yield from act.fcurves
        return
    # Blender 4.4+/5.x layered actions
    try:
        for layer in act.layers:
            for strip in layer.strips:
                for cb in strip.channelbags:
                    yield from cb.fcurves
    except AttributeError:
        yield from getattr(act, "fcurves", [])


def anim_pop(ob, start_s, dur_s, base_loc, rot_z=0.0, overshoot=1.6):
    """Scale-up from 0 with a slight overshoot (ease-out-back)."""
    f0 = sec(start_s)
    n = int(round(dur_s * FPS))
    key_xform(ob, f0 - 1, loc=base_loc, scale=(0, 0, 0), rot=(0, 0, rot_z))
    for i in range(n + 1):
        t = i / n
        s = ease_out_back(t, overshoot)
        r = rot_z * (1 - ease_out_cubic(t))
        key_xform(ob, f0 + i, loc=base_loc, scale=(s, s, s), rot=(0, 0, r))
    linearize(ob)


def anim_drop(ob, start_s, dur_s, base_loc, height=1.3):
    """Drop in from above, quick scale-in, soft landing with a tiny squash."""
    f0 = sec(start_s)
    n = int(round(dur_s * FPS))
    key_xform(ob, f0 - 1, loc=(base_loc[0], base_loc[1], base_loc[2] + height), scale=(0, 0, 0))
    fall = 0.62  # fraction of the duration spent falling
    for i in range(n + 1):
        t = i / n
        if t < fall:
            u = t / fall
            z = height * (1 - u * u)           # accelerate down
            sxy = sz = ease_out_cubic(min(1, u / 0.35))
        else:
            u = (t - fall) / (1 - fall)
            z = 0.025 * math.sin(math.pi * min(1, u / 0.55)) if u < 0.55 else 0.0
            squash = 0.06 * math.exp(-5 * u) * math.cos(u * math.pi * 2.2)
            sz = 1 - squash
            sxy = 1 + squash * 0.5
        key_xform(ob, f0 + i, loc=(base_loc[0], base_loc[1], base_loc[2] + z),
                  scale=(sxy, sxy, sz))
    linearize(ob)


def anim_unroll(ob, start_s, dur_s, base_loc):
    f0 = sec(start_s)
    n = int(round(dur_s * FPS))
    key_xform(ob, f0 - 1, loc=base_loc, scale=(1, 0, 0))
    for i in range(n + 1):
        t = i / n
        s = ease_out_back(t, 0.8)
        key_xform(ob, f0 + i, loc=base_loc, scale=(min(1.0, 0.85 + 0.15 * ease_out_cubic(t * 2)),
                                                    s, 1.0 if t > 0 else 0))
    linearize(ob)


def anim_slide_pop(ob, start_s, dur_s, base_loc, dz=0.25):
    f0 = sec(start_s)
    n = int(round(dur_s * FPS))
    key_xform(ob, f0 - 1, loc=(base_loc[0], base_loc[1], base_loc[2] + dz), scale=(0, 0, 0))
    for i in range(n + 1):
        t = i / n
        s = ease_out_back(t, 1.3)
        z = dz * (1 - ease_out_cubic(t))
        key_xform(ob, f0 + i, loc=(base_loc[0], base_loc[1], base_loc[2] + z), scale=(s, s, s))
    linearize(ob)


def key_value(socket_or_obj, attr, frame, value):
    setattr(socket_or_obj, attr, value)
    socket_or_obj.keyframe_insert(attr, frame=frame)


# =============================================================================
# Overlay (text) scene — rendered without depth of field and composited on top
# =============================================================================

def text_material(name, color, strength=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = color
    em.inputs["Strength"].default_value = strength
    tr = nt.nodes.new("ShaderNodeBsdfTransparent")
    mix = nt.nodes.new("ShaderNodeMixShader")
    mix.inputs["Fac"].default_value = 0.0
    nt.links.new(tr.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    else:
        m.blend_method = "BLEND"
    return m, mix.inputs["Fac"]


def fade_slide(ob, fac_socket, start_s, dur_s, base_loc, rise):
    f0 = sec(start_s)
    n = int(round(dur_s * FPS))
    key_value(fac_socket, "default_value", f0 - 1, 0.0)
    ob.location = (base_loc[0], base_loc[1] - rise, base_loc[2])
    ob.keyframe_insert("location", frame=f0 - 1)
    for i in range(0, n + 1, 1):
        t = i / n
        e = ease_out_cubic(t)
        key_value(fac_socket, "default_value", f0 + i, clamp01(t * 1.4))
        ob.location = (base_loc[0], base_loc[1] - rise * (1 - e), base_loc[2])
        ob.keyframe_insert("location", frame=f0 + i)
    linearize(ob)


def build_overlay(fmt_name, cfg, fonts):
    """(Re)build the text overlay scene for one aspect ratio."""
    scn = bpy.data.scenes.get("Overlay")
    if scn:
        for ob in list(scn.collection.all_objects):
            bpy.data.objects.remove(ob, do_unlink=True)
    else:
        scn = bpy.data.scenes.new("Overlay")
    rx, ry = cfg["res"]
    scn.render.resolution_x, scn.render.resolution_y = rx, ry
    scn.render.film_transparent = True
    scn.render.fps = FPS
    scn.frame_start, scn.frame_end = 1, FRAME_END
    scn.render.engine = "BLENDER_EEVEE"
    scn.eevee.taa_render_samples = 16
    scn.eevee.use_shadows = False
    scn.eevee.use_raytracing = False
    scn.eevee.use_fast_gi = False
    w = bpy.data.worlds.get("OverlayWorld") or bpy.data.worlds.new("OverlayWorld")
    w.use_nodes = True
    w.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
    scn.world = w

    camd = bpy.data.cameras.new("OverlayCam")
    camd.lens = 50
    camd.sensor_fit = "VERTICAL"
    camd.sensor_height = 24
    cam = bpy.data.objects.new("OverlayCam", camd)
    scn.collection.objects.link(cam)
    scn.camera = cam

    D = 2.0
    half_h = D * (camd.sensor_height / 2) / camd.lens
    half_w = half_h * rx / ry
    z = -D

    def make_text(name, body, font, size, color, y, max_w, strength=1.0, spacing=1.0):
        cu = bpy.data.curves.new(name, "FONT")
        cu.body = body
        cu.font = bpy.data.fonts.load(font, check_existing=True)
        cu.align_x = "CENTER"
        cu.align_y = "CENTER"
        cu.size = size
        cu.space_character = spacing
        ob = bpy.data.objects.new(name, cu)
        scn.collection.objects.link(ob)
        # auto-fit long lines to the available width
        width = ob.dimensions.x
        if width > max_w:
            cu.size = size * max_w / width
        mat, fac = text_material(name + "Mat", color, strength)
        cu.materials.append(mat)
        ob.location = (0, y, z)
        return ob, fac

    W = 2 * half_w
    title_size = half_h * 0.20
    title, tf = make_text("Title", TEXT["title"], fonts["bold"], title_size, C("text_dark"),
                          cfg["title_y"] * half_h, cfg["title_w"] * W, spacing=1.12)
    # terracotta accent bar under the title
    bar_y = cfg["title_y"] * half_h - title.dimensions.y * 0.9
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
    bmesh.ops.scale(bm, vec=Vector((W * 0.12, half_h * 0.012, 1)), verts=bm.verts)
    me = bpy.data.meshes.new("Accent")
    bm.to_mesh(me)
    bm.free()
    accent = bpy.data.objects.new("Accent", me)
    scn.collection.objects.link(accent)
    am, af = text_material("AccentMat", C("terracotta"), 1.0)
    me.materials.append(am)

    # rounded card behind the taglines
    card_w, card_h = cfg["card_w"] * W, cfg["card_h"] * half_h
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=1, y_segments=1, size=0.5)
    bmesh.ops.scale(bm, vec=Vector((card_w, card_h, 1)), verts=bm.verts)
    me = bpy.data.meshes.new("Card")
    bm.to_mesh(me)
    bm.free()
    card = bpy.data.objects.new("Card", me)
    scn.collection.objects.link(card)
    bev = card.modifiers.new("Round", "BEVEL")
    bev.affect = "VERTICES"
    bev.width = min(card_w, card_h) * 0.12
    bev.segments = 12
    cm, cf = text_material("CardMat", C("card"), 2.3)
    me.materials.append(cm)
    cy = cfg["card_y"] * half_h
    card_z = z - 0.01

    inner_w = card_w * 0.86
    l1, l1f = make_text("Line1", TEXT["line1"], fonts["semibold"], half_h * 0.062,
                        C("text_dark"), cy + card_h * 0.24, inner_w)
    l2, l2f = make_text("Line2", TEXT["line2"], fonts["medium"], half_h * 0.05, C("text_soft"),
                        cy + card_h * 0.02, inner_w)
    url, uf = make_text("Url", TEXT["url"], fonts["bold"], half_h * 0.062, C("terracotta"),
                        cy - card_h * 0.26, inner_w, spacing=1.05)

    rise = half_h * 0.06
    fade_slide(title, tf, *TIMING["title"], (0, cfg["title_y"] * half_h, z), rise)
    fade_slide(accent, af, *TIMING["accent"], (0, bar_y, z), rise * 0.5)
    fade_slide(card, cf, *TIMING["card"], (0, cy, card_z), rise)
    fade_slide(l1, l1f, *TIMING["line1"], (0, cy + card_h * 0.24, z), rise)
    fade_slide(l2, l2f, *TIMING["line2"], (0, cy + card_h * 0.02, z), rise)
    fade_slide(url, uf, *TIMING["url"], (0, cy - card_h * 0.26, z), rise)
    return scn


# =============================================================================
# Main scene setup
# =============================================================================

def setup_render(scene, samples):
    scene.render.engine = "BLENDER_EEVEE"
    ee = scene.eevee
    ee.taa_render_samples = samples
    ee.use_shadows = True
    ee.shadow_ray_count = 2
    ee.shadow_step_count = 8
    ee.use_raytracing = True
    ee.ray_tracing_method = "SCREEN"
    try:
        ee.ray_tracing_options.resolution_scale = "2"
        ee.ray_tracing_options.use_denoise = True
    except Exception:
        pass
    ee.use_fast_gi = True            # horizon-scan ambient occlusion / short-range GI
    ee.fast_gi_method = "GLOBAL_ILLUMINATION"
    ee.fast_gi_distance = 0.6
    ee.fast_gi_quality = 0.5
    ee.gi_diffuse_bounces = 3
    ee.shadow_resolution_scale = 1.0
    scene.render.fps = FPS
    scene.frame_start, scene.frame_end = 1, FRAME_END
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.compression = 15
    scene.render.film_transparent = False
    scene.render.use_compositing = True
    vs = scene.view_settings
    vs.view_transform = "AgX"
    try:
        vs.look = LOOK
    except TypeError:
        pass
    vs.exposure = EXPOSURE
    scene.display_settings.display_device = "sRGB"


def setup_compositor(scene, overlay):
    """Bloom on the 3D render, gentle vignette, then the DOF-free text on top."""
    ng = bpy.data.node_groups.get("EpiplonoComp") or bpy.data.node_groups.new(
        "EpiplonoComp", "CompositorNodeTree")
    ng.nodes.clear()
    if not ng.interface.items_tree:
        ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    rl = ng.nodes.new("CompositorNodeRLayers")
    rl.scene = scene
    glare = ng.nodes.new("CompositorNodeGlare")
    glare.inputs["Type"].default_value = "Bloom"
    glare.inputs["Quality"].default_value = "High"
    glare.inputs["Threshold"].default_value = 0.85
    glare.inputs["Strength"].default_value = 0.35
    glare.inputs["Size"].default_value = 0.75
    ng.links.new(rl.outputs["Image"], glare.inputs["Image"])
    # vignette: ellipse mask -> blur -> multiply
    em = ng.nodes.new("CompositorNodeEllipseMask")
    em.inputs["Size"].default_value = (1.25, 1.15)
    blur = ng.nodes.new("CompositorNodeBlur")
    blur.inputs["Size"].default_value = (300, 300) if blur.inputs["Size"].type == "VECTOR" \
        else 300
    ng.links.new(em.outputs["Mask"], blur.inputs["Image"])
    mr = ng.nodes.new("ShaderNodeMapRange")
    mr.inputs["To Min"].default_value = 0.82
    mr.inputs["To Max"].default_value = 1.0
    ng.links.new(blur.outputs["Image"], mr.inputs["Value"])
    mul = ng.nodes.new("ShaderNodeMix")
    mul.data_type = "RGBA"
    mul.blend_type = "MULTIPLY"
    mul.inputs["Factor"].default_value = 1.0
    ng.links.new(glare.outputs["Image"], mul.inputs[6])
    ng.links.new(mr.outputs["Result"], mul.inputs[7])
    rl2 = ng.nodes.new("CompositorNodeRLayers")
    rl2.scene = overlay
    ao = ng.nodes.new("CompositorNodeAlphaOver")
    ng.links.new(mul.outputs[2], ao.inputs["Background"])
    ng.links.new(rl2.outputs["Image"], ao.inputs["Foreground"])
    go = ng.nodes.new("NodeGroupOutput")
    ng.links.new(ao.outputs["Image"], go.inputs[0])
    scene.compositing_node_group = ng


def setup_camera(scene, cfg):
    cam = scene.camera
    cam.animation_data_clear()
    cd = cam.data
    cd.animation_data_clear()
    cd.lens = cfg["lens"]
    cd.sensor_fit = "VERTICAL"
    cd.sensor_height = 24
    cd.dof.use_dof = True
    cd.dof.aperture_fstop = DOF_FSTOP
    cd.dof.aperture_blades = 7
    scene.render.resolution_x, scene.render.resolution_y = cfg["res"]
    p0, p1 = Vector(cfg["cam_start"]), Vector(cfg["cam_end"])
    a0, a1 = Vector(cfg["aim_start"]), Vector(cfg["aim_end"])
    focus_pt = Vector((-0.05, 0.55, 0.55))   # coffee table / sofa front
    t_end = TIMING["camera_settle"]
    last = int(sec(t_end))
    for f in range(1, last + 1, 2):
        t = (f - 1) / FPS
        u = smootherstep(t / t_end)
        # dolly in with a tiny lateral arc for parallax; the pan (aim) finishes earlier
        # so the furniture is in frame while it animates in
        pos = p0.lerp(p1, u)
        pos.x += 0.12 * math.sin(math.pi * u)
        aim = a0.lerp(a1, ease_in_out_cubic(t / TIMING["camera_pan"]))
        cam.location = pos
        cam.rotation_euler = (aim - pos).to_track_quat("-Z", "Y").to_euler()
        cam.keyframe_insert("location", frame=f)
        cam.keyframe_insert("rotation_euler", frame=f)
        cd.dof.focus_distance = (focus_pt - pos).length
        cd.dof.keyframe_insert("focus_distance", frame=f)
    # hold
    cam.keyframe_insert("location", frame=FRAME_END)
    cam.keyframe_insert("rotation_euler", frame=FRAME_END)
    cd.dof.keyframe_insert("focus_distance", frame=FRAME_END)


def build_scene():
    scene = bpy.context.scene
    scene.name = "Epiplono"
    # clean factory scene
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    coll = scene.collection
    ROOT["coll"] = coll
    M = build_materials()
    scene.world = build_world()
    build_room(M)
    build_lights()

    # --- furniture (each in its own animated pivot) ---
    anims = []
    sofa_p = empty("SofaPivot", (0.0, 1.5, 0.0))
    build_sofa(M, sofa_p)
    anims.append(("drop", sofa_p, "sofa"))
    pillow_p = empty("PillowsPivot", (0.0, 1.5, 0.0))
    build_pillows(M, pillow_p)
    anims.append(("pop", pillow_p, "pillows"))
    rug_p = empty("RugPivot", (0.0, 1.25, 0.0))
    build_rug(M, rug_p)
    anims.append(("unroll", rug_p, "rug"))
    table_p = empty("TablePivot", (0.0, 0.3, 0.012))
    build_coffee_table(M, table_p)
    anims.append(("pop", table_p, "coffee_table"))
    decor_p = empty("DecorPivot", (0.0, 0.3, 0.412))
    build_table_decor(M, decor_p)
    anims.append(("pop", decor_p, "table_decor"))
    lamp_p = empty("LampPivot", (1.27, 1.55, 0.0))
    shade, bulb = build_floor_lamp(M, lamp_p)
    anims.append(("drop", lamp_p, "floor_lamp"))
    plant_p = empty("PlantPivot", (-1.36, 1.45, 0.0))
    build_plant(M, plant_p)
    anims.append(("pop", plant_p, "plant"))
    art_p = empty("ArtPivot", (0.0, ROOM["y1"] - 0.02, 1.62))
    build_wall_art(M, art_p)
    anims.append(("slide", art_p, "wall_art"))

    for kind, piv, key in anims:
        start, dur = TIMING[key]
        base = tuple(piv.location)
        if kind == "pop":
            anim_pop(piv, start, dur, base, rot_z=math.radians(-25 if key == "plant" else 0))
        elif kind == "drop":
            anim_drop(piv, start, dur, base)
        elif kind == "unroll":
            anim_unroll(piv, start, dur, base)
        elif kind == "slide":
            anim_slide_pop(piv, start, dur, base)

    # lamp switches on
    s0, d0 = TIMING["lamp_on"]
    em = M["shade"].node_tree.nodes["Principled BSDF"].inputs["Emission Strength"]
    key_value(em, "default_value", sec(s0), 0.0)
    key_value(em, "default_value", sec(s0 + d0), 2.2)
    key_value(bulb, "energy", sec(s0), 0.0)
    key_value(bulb, "energy", sec(s0 + d0), 45.0)

    camd = bpy.data.cameras.new("Camera")
    cam = link(bpy.data.objects.new("Camera", camd))
    scene.camera = cam
    return scene


# =============================================================================
# Render + encode
# =============================================================================

def encode(frames_dir, out_mp4, step):
    if not shutil.which("ffmpeg"):
        print("ffmpeg not found; skipping", out_mp4)
        return
    fps = FPS / step
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-framerate", f"{fps}", "-start_number", "1",
           "-i", os.path.join(frames_dir, "frame_%04d.png"),
           "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", "-r", f"{fps}", out_mp4]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True)


def main():
    args = parse_args()
    fonts = {k: find_greek_font(k) for k in FONT_CANDIDATES}
    for k, f in fonts.items():
        print(f"[epiplono] font {k}: {f}  greek={font_has_greek(f)}")

    scene = build_scene()
    samples = args.samples or (16 if args.preview else 64)
    setup_render(scene, samples)
    step = args.step or (5 if args.preview else 1)
    percent = args.percent or (25 if args.preview else 100)
    scene.render.resolution_percentage = percent
    scene.frame_step = step
    if args.frames:
        a, b = (int(x) for x in args.frames.split("-"))
        scene.frame_start, scene.frame_end = a, b

    for fmt in [f.strip() for f in args.formats.split(",") if f.strip()]:
        cfg = FORMATS[fmt]
        sub = f"preview_{fmt}" if args.preview else fmt
        out_dir = os.path.abspath(os.path.join(args.out, sub))
        os.makedirs(out_dir, exist_ok=True)
        video = os.path.abspath(f"epiplono_ad_{fmt}{'_preview' if args.preview else ''}.mp4")
        if args.video_only:
            encode(out_dir, video, step)
            continue
        overlay = build_overlay(fmt, cfg, fonts)
        overlay.render.resolution_percentage = percent
        setup_camera(scene, cfg)
        setup_compositor(scene, overlay)
        f_start, f_end = scene.frame_start, scene.frame_end
        hold = last_animated_frame()
        print(f"[epiplono] rendering {fmt} {cfg['res']} @ {percent}% step {step} -> {out_dir}")
        if args.save_blend:
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.save_blend), copy=True)
        # Resumable: frames that already exist are skipped, so after an interruption
        # (or a driver crash) just run the same command again.
        scene.render.use_overwrite = False
        scene.render.use_placeholder = True
        for fn in os.listdir(out_dir):
            fp = os.path.join(out_dir, fn)
            if fn.endswith(".png") and os.path.getsize(fp) == 0:
                os.remove(fp)  # placeholder left by an interrupted frame
        if step == 1:
            # Nothing moves after `hold`, so render up to it and copy that frame for the tail.
            scene.render.filepath = os.path.join(out_dir, "frame_")
            scene.frame_end = min(f_end, max(hold, f_start))
            bpy.ops.render.render(animation=True, scene=scene.name)
            src = os.path.join(out_dir, f"frame_{scene.frame_end:04d}.png")
            for f in range(scene.frame_end + 1, f_end + 1):
                shutil.copyfile(src, os.path.join(out_dir, f"frame_{f:04d}.png"))
            scene.frame_end = f_end
        else:
            # Blender leaves gaps in the numbering with frame_step > 1: render to raw_####
            # and renumber to a contiguous frame_#### sequence for ffmpeg.
            scene.render.filepath = os.path.join(out_dir, "raw_")
            bpy.ops.render.render(animation=True, scene=scene.name)
            raws = sorted(f for f in os.listdir(out_dir) if f.startswith("raw_"))
            for i, r in enumerate(raws, 1):
                shutil.copyfile(os.path.join(out_dir, r), os.path.join(out_dir, f"frame_{i:04d}.png"))
        if not args.no_video and not args.frames:
            encode(out_dir, video, step)


def last_animated_frame():
    """Last frame on which anything changes (text, furniture, lamp, camera)."""
    ends = [s + d for k, v in TIMING.items() if isinstance(v, tuple) for s, d in [v]]
    ends.append(TIMING["camera_settle"])
    return min(FRAME_END, int(math.ceil(sec(max(ends)))) + 1)


if __name__ == "__main__":
    main()

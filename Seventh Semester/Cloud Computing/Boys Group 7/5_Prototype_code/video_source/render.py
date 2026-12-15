"""Render 'From Cloud to Edge: AI in Action' scene by scene with pycairo + ffmpeg.

Usage:
  python render.py still <scene> <t_seconds> out.png    # one frame for checking
  python render.py scene <scene>                        # encode one scene
  python render.py all                                  # encode every scene, then join with audio
"""
import json
import math
import os
import subprocess
import sys

import cairo
import numpy as np
import soundfile as sf

W, H, FPS = 1920, 1080, 30
ROOT = "/home/claude/video"
LEAD, TAIL = 0.6, 0.9  # silence before / after each narration clip

BG = (0x0F, 0x1B, 0x2D)
PANEL = (0x18, 0x28, 0x40)
LINE = (0x2C, 0x3F, 0x5C)
TEXT = (0xF5, 0xF6, 0xF2)
BODY = (0xB8, 0xC7, 0xD9)
TEAL = (0x5F, 0xD4, 0xC4)
AMBER = (0xF2, 0xA6, 0x5A)
CORAL = (0xEF, 0x6F, 0x6C)
FONT = "Inter"


def rgb(c, a=1.0):
    return (c[0] / 255, c[1] / 255, c[2] / 255, a)


def clamp(x, lo=0.0, hi=1.0):
    return max(lo, min(hi, x))


def ease(x):
    x = clamp(x)
    return 1 - (1 - x) ** 3


def appear(t, t0, d=0.6):
    return ease((t - t0) / d)


# ---------- drawing helpers ----------
class G:
    def __init__(self, ctx):
        self.c = ctx

    def bg(self):
        self.c.set_source_rgba(*rgb(BG))
        self.c.paint()

    def text(self, s, x, y, size=36, color=TEXT, a=1.0, bold=False, anchor="left", mono=False, semibold=False):
        if a <= 0:
            return 0
        c = self.c
        fam = "DejaVu Sans Mono" if mono else ("Inter SemiBold" if semibold else FONT)
        c.select_font_face(fam, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        c.set_font_size(size)
        ext = c.text_extents(s)
        w = ext.x_advance
        if anchor == "center":
            x -= w / 2
        elif anchor == "right":
            x -= w
        c.set_source_rgba(*rgb(color, a))
        c.move_to(x, y)
        c.show_text(s)
        return w

    def width(self, s, size=36, bold=False, mono=False):
        c = self.c
        c.select_font_face("DejaVu Sans Mono" if mono else FONT, cairo.FONT_SLANT_NORMAL,
                           cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        c.set_font_size(size)
        return c.text_extents(s).x_advance

    def rrect(self, x, y, w, h, r=18, fill=None, stroke=None, a=1.0, lw=3, fa=None):
        if a <= 0:
            return
        c = self.c
        c.new_sub_path()
        c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
        c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
        c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
        c.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
        c.close_path()
        if fill is not None:
            c.set_source_rgba(*rgb(fill, a if fa is None else fa * a))
            c.fill_preserve() if stroke is not None else c.fill()
        if stroke is not None:
            c.set_source_rgba(*rgb(stroke, a))
            c.set_line_width(lw)
            c.stroke()

    def line(self, x1, y1, x2, y2, color=LINE, a=1.0, lw=3, dash=None):
        if a <= 0:
            return
        c = self.c
        c.set_source_rgba(*rgb(color, a))
        c.set_line_width(lw)
        c.set_dash(dash or [])
        c.move_to(x1, y1)
        c.line_to(x2, y2)
        c.stroke()
        c.set_dash([])

    def arrow(self, x1, y1, x2, y2, color=BODY, a=1.0, lw=3, head=14):
        if a <= 0:
            return
        self.line(x1, y1, x2, y2, color, a, lw)
        ang = math.atan2(y2 - y1, x2 - x1)
        c = self.c
        c.set_source_rgba(*rgb(color, a))
        c.move_to(x2, y2)
        c.line_to(x2 - head * math.cos(ang - 0.45), y2 - head * math.sin(ang - 0.45))
        c.line_to(x2 - head * math.cos(ang + 0.45), y2 - head * math.sin(ang + 0.45))
        c.close_path()
        c.fill()

    def dot(self, x, y, r=12, color=TEAL, a=1.0, glow=True):
        if a <= 0:
            return
        c = self.c
        if glow:
            for k, al in ((2.6, 0.12), (1.8, 0.22)):
                c.set_source_rgba(*rgb(color, al * a))
                c.arc(x, y, r * k, 0, 2 * math.pi)
                c.fill()
        c.set_source_rgba(*rgb(color, a))
        c.arc(x, y, r, 0, 2 * math.pi)
        c.fill()

    def check(self, x, y, s=22, color=TEAL, a=1.0, lw=5):
        if a <= 0:
            return
        c = self.c
        c.set_source_rgba(*rgb(color, a))
        c.set_line_width(lw)
        c.set_line_cap(cairo.LINE_CAP_ROUND)
        c.move_to(x - s * 0.5, y)
        c.line_to(x - s * 0.1, y + s * 0.4)
        c.line_to(x + s * 0.6, y - s * 0.45)
        c.stroke()
        c.set_line_cap(cairo.LINE_CAP_BUTT)

    def cross(self, x, y, s=20, color=CORAL, a=1.0, lw=6):
        self.line(x - s, y - s, x + s, y + s, color, a, lw)
        self.line(x - s, y + s, x + s, y - s, color, a, lw)

    def chrome(self, chapter, n, t, D):
        self.text("FROM CLOUD TO EDGE: AI IN ACTION", 96, 78, 22, BODY, 0.8, semibold=True)
        if chapter:
            self.text(f"{n:02d}  {chapter.upper()}", W - 96, 78, 22, TEAL, 0.95, semibold=True, anchor="right")
        # progress bar
        self.line(96, H - 54, W - 96, H - 54, LINE, 1, 4)
        self.line(96, H - 54, 96 + (W - 192) * clamp(t / D), H - 54, TEAL, 0.9, 4)

    def heading(self, s, t, t0=0.2, y=200, size=64):
        a = appear(t, t0, 0.7)
        self.text(s, 96, y + (1 - a) * 20, size, TEXT, a, bold=True)

    def wrap(self, s, x, y, maxw, size=30, color=BODY, a=1.0, lh=1.35, bold=False, anchor="left"):
        words, lines, cur = s.split(), [], ""
        for w_ in words:
            trial = (cur + " " + w_).strip()
            if self.width(trial, size, bold) > maxw and cur:
                lines.append(cur)
                cur = w_
            else:
                cur = trial
        if cur:
            lines.append(cur)
        for i, ln in enumerate(lines):
            self.text(ln, x, y + i * size * lh, size, color, a, bold=bold, anchor=anchor)
        return len(lines)


def lerp(a, b, u):
    return a + (b - a) * u


def path_point(pts, u):
    """Point at fraction u along a polyline."""
    segs = [math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
    total = sum(segs)
    d = clamp(u) * total
    for i, s in enumerate(segs):
        if d <= s or i == len(segs) - 1:
            f = 0 if s == 0 else d / s
            return lerp(pts[i][0], pts[i + 1][0], f), lerp(pts[i][1], pts[i + 1][1], f)
        d -= s


# ---------- scenes ----------
def s_title(g, t, D):
    g.bg()
    # flowing particles from a cloud (left) to a device (right)
    y = 760
    g.line(360, y, 1560, y, LINE, appear(t, 0.3), 4)
    for i in range(7):
        u = ((t * 0.18) + i / 7) % 1
        g.dot(lerp(360, 1560, u), y, 9, TEAL if i % 2 == 0 else AMBER, appear(t, 0.8) * (1 - abs(u - 0.5) * 1.4))
    a = appear(t, 0.3)
    # cloud glyph
    for (cx, cy, r) in ((300, 760, 46), (350, 735, 58), (408, 760, 46)):
        g.c.set_source_rgba(*rgb(BODY, a))
        g.c.arc(cx, cy, r, 0, 2 * math.pi)
        g.c.fill()
    g.rrect(258, 760, 196, 48, 20, fill=BODY, a=a)
    # device glyph
    g.rrect(1585, 690, 90, 150, 14, stroke=BODY, a=a, lw=5)
    g.dot(1630, 815, 6, BODY, a, glow=False)
    g.text("CLOUD", 356, 880, 24, BODY, a, semibold=True, anchor="center")
    g.text("EDGE", 1630, 880, 24, BODY, a, semibold=True, anchor="center")
    at = appear(t, 0.6, 0.9)
    g.text("From Cloud to Edge:", 960, 400 + (1 - at) * 24, 104, TEXT, at, bold=True, anchor="center")
    g.text("AI in Action", 960, 520 + (1 - at) * 24, 104, TEAL, at, bold=True, anchor="center")
    g.text("How a university builds, deploys and runs intelligent applications", 960, 610, 34, BODY, appear(t, 1.6), anchor="center")


def s_problem(g, t, D):
    g.bg(); g.chrome("The challenge", 1, t, D)
    g.heading("One university, three AI services", t)
    cards = [("Student-support chatbot", "Answers questions at any hour, on phones and campus kiosks", 0.08),
             ("Academic-support prediction", "Flags students who may need help, so advisors reach out early", 0.22),
             ("Library image tagging", "Tags thousands of scanned images so resources are easy to find", 0.36)]
    for i, (title, body, f) in enumerate(cards):
        a = appear(t, f * D)
        x = 96 + i * 584
        y = 280 + (1 - a) * 30
        g.rrect(x, y, 552, 300, 22, fill=PANEL, stroke=LINE, a=a)
        # icon
        ix, iy = x + 56, y + 72
        if i == 0:
            g.rrect(ix - 24, iy - 26, 72, 50, 12, stroke=TEAL, a=a, lw=4)
            g.line(ix - 8, iy + 24, ix - 18, iy + 38, TEAL, a, 4)
        elif i == 1:
            pts = [(ix - 26, iy + 20), (ix - 4, iy), (ix + 14, iy + 10), (ix + 42, iy - 24)]
            for p, q in zip(pts, pts[1:]):
                g.line(*p, *q, TEAL, a, 5)
        else:
            g.rrect(ix - 26, iy - 26, 72, 54, 8, stroke=TEAL, a=a, lw=4)
            g.dot(ix - 6, iy - 8, 6, TEAL, a, glow=False)
        g.text(title, x + 36, y + 160, 34, TEXT, a, bold=True)
        g.wrap(body, x + 36, y + 210, 480, 27, BODY, a)
    needs = ["Data", "Training", "Hardware", "Serving", "Monitoring", "Budget"]
    x = 96
    for i, n in enumerate(needs):
        a = appear(t, (0.55 + i * 0.045) * D)
        w = g.width(n, 30, True) + 56
        g.rrect(x, 650 + (1 - a) * 16, w, 64, 32, fill=PANEL, stroke=TEAL, a=a, lw=2)
        g.text(n, x + 28, 693 + (1 - a) * 16, 30, TEXT, a, bold=True)
        x += w + 20
    g.text("Where should the computing happen?", 96, 850, 54, TEAL, appear(t, 0.86 * D), bold=True)


def s_continuum(g, t, D):
    g.bg(); g.chrome("The edge–cloud continuum", 2, t, D)
    g.heading("Computing runs along a continuum", t)
    a0 = appear(t, 0.05 * D)
    g.arrow(140, 300, 1780, 300, BODY, a0, 4, 20)
    g.text("closer to the data: faster, more private", 140, 280, 26, BODY, a0)
    g.text("more compute, easier to manage", 1780, 280, 26, BODY, a0, anchor="right")
    tiers = [("User devices", "Phones, laptops, kiosks", ["Instant: no network hop", "Data stays on the device", "Small compute"], 0.12, BODY),
             ("Campus edge server", "Close to every user", ["About 2 ms over the LAN", "Data stays on campus", "Works if the internet fails"], 0.32, AMBER),
             ("Cloud region", "Managed data centre", ["Practically unlimited power", "Easiest to manage", "Every request travels there"], 0.55, TEAL)]
    for i, (name, sub, pts, f, col) in enumerate(tiers):
        a = appear(t, f * D)
        x = 96 + i * 584
        y = 360 + (1 - a) * 30
        g.rrect(x, y, 552, 420, 22, fill=PANEL, stroke=col, a=a, lw=3)
        g.text(name, x + 40, y + 70, 40, TEXT, a, bold=True)
        g.text(sub, x + 40, y + 115, 28, col, a, semibold=True)
        g.line(x + 40, y + 150, x + 512, y + 150, LINE, a, 2)
        for j, p in enumerate(pts):
            aj = appear(t, f * D + 0.5 + j * 0.35)
            g.dot(x + 52, y + 205 + j * 66, 7, col, aj, glow=False)
            g.text(p, x + 76, y + 215 + j * 66, 30, BODY, aj)
    g.text("Good designs use all three.", 960, 900, 48, TEXT, appear(t, 0.86 * D), bold=True, anchor="center")


def s_managed(g, t, D):
    g.bg(); g.chrome("Managed ML services", 3, t, D)
    g.heading("A managed platform runs the whole lifecycle", t)
    g.text("Amazon SageMaker AI  ·  Google Vertex AI  ·  Azure Machine Learning", 96, 270, 30, TEAL, appear(t, 0.06 * D), semibold=True)
    stages = [("Notebook", "hosted Jupyter"), ("Prepare data", "clean, label"), ("Training job", "short-lived GPUs"),
              ("Track", "runs, metrics"), ("Registry", "versioned models"), ("Deploy", "autoscaled")]
    bw, gap, y = 248, 35, 420
    xs = [96 + i * (bw + gap) for i in range(6)]
    for i, (n, s) in enumerate(stages):
        a = appear(t, (0.14 + i * 0.1) * D)
        g.rrect(xs[i], y + (1 - a) * 20, bw, 170, 18, fill=PANEL, stroke=LINE, a=a)
        g.text(f"{i + 1:02d}", xs[i] + 28, y + 52 + (1 - a) * 20, 26, TEAL, a, bold=True)
        g.text(n, xs[i] + 28, y + 100 + (1 - a) * 20, 32, TEXT, a, bold=True)
        g.text(s, xs[i] + 28, y + 140 + (1 - a) * 20, 25, BODY, a)
        if i < 5:
            g.arrow(xs[i] + bw + 4, y + 85, xs[i + 1] - 6, y + 85, BODY, appear(t, (0.18 + i * 0.1) * D), 3, 12)
    # packet travels along the row
    u = clamp((t - 0.14 * D) / (0.62 * D))
    if 0 < u < 1:
        g.dot(lerp(xs[0] + bw / 2, xs[5] + bw / 2, u), y + 205, 11, TEAL)
    a = appear(t, 0.8 * D)
    g.rrect(96, 720, 1728, 150, 20, fill=PANEL, stroke=TEAL, a=a, lw=2)
    g.text("Lineage", 140, 790, 30, TEAL, a, bold=True)
    g.text("risk-v2  ←  data 678bd169  ·  code commit  ·  container image  ·  run ID", 330, 790, 34, TEXT, a, mono=True)
    g.text("Every model traces back to the exact data and code that produced it.", 330, 838, 28, BODY, a)


def s_hardware(g, t, D):
    g.bg(); g.chrome("Accelerated computing", 4, t, D)
    g.heading("Right-size the hardware", t)
    cols = [("CPU", "few powerful cores", "≈ $0.09 / hour", "c6i.large, approx.", 0.08, 0.62),
            ("GPU", "thousands of parallel cores", "$1.006 / hour", "AWS g5.xlarge, 1× A10G", 0.17, 0.48),
            ("TPU", "systolic matrix arrays", "$1.20 / chip-hour", "Google TPU v5e", 0.27, 0.55)]
    for i, (n, sub, price, src, f, fp) in enumerate(cols):
        a = appear(t, f * D)
        x = 96 + i * 584
        g.rrect(x, 270, 552, 520, 22, fill=PANEL, stroke=LINE, a=a)
        g.text(n, x + 40, 340, 52, TEXT, a, bold=True)
        g.text(sub, x + 40, 385, 28, BODY, a)
        ox, oy = x + 40, 420
        if i == 0:
            for r in range(2):
                for c_ in range(2):
                    g.rrect(ox + c_ * 120, oy + r * 92, 104, 78, 10, fill=LINE, a=a)
        elif i == 1:
            for r in range(8):
                for c_ in range(20):
                    lit = (int(t * 12) + r * 3 + c_) % 7 == 0
                    g.rrect(ox + c_ * 23.5, oy + r * 22, 18, 16, 3, fill=TEAL if lit else LINE, a=a)
        else:
            for r in range(8):
                for c_ in range(8):
                    wave = (r + c_ - t * 8) % 16
                    col = TEAL if wave < 2 else LINE
                    g.rrect(ox + c_ * 58, oy + r * 22, 50, 16, 3, fill=col, a=a)
        ap = appear(t, fp * D)
        g.text(price, x + 40, 690, 44, TEAL if i else AMBER, ap, bold=True)
        g.text(src, x + 40, 735, 26, BODY, ap)
    a = appear(t, 0.8 * D)
    g.text("The most powerful chip is not the most cost-effective.", 96, 880, 50, TEXT, a, bold=True)
    g.text("What matters: cost per useful result. Chatbot → one A10G GPU · risk model → CPU only.", 96, 935, 30, BODY, appear(t, 0.86 * D))


def s_mlops(g, t, D):
    g.bg(); g.chrome("MLOps pipeline", 5, t, D)
    g.heading("Nothing reaches production without passing the gates", t, size=58)
    names = ["Ingest", "Features", "Train", "Evaluate", "Register", "Approve", "Deploy", "Monitor", "Retrain"]
    notes = [("GATE: schema,", "nulls, ranges"), ("feature table,", "unit tests"), ("tracked in", "MLflow"),
             ("GATE: AUC ≥ 0.80", "and beats champion"), ("model card,", "status Pending"), ("GATE: a named", "reviewer signs"),
             ("shadow, then", "canary"), ("latency, errors,", "PSI drift"), ("on drift or", "each term")]
    gates = {0, 3, 5}
    bw, bh = 300, 170
    xs = [96 + i * 357 for i in range(5)]
    pos = [(xs[i], 290) for i in range(5)] + [(xs[4 - i], 590) for i in range(4)]
    for i, (n, (l1, l2)) in enumerate(zip(names, notes)):
        x, y = pos[i]
        a = appear(t, (0.04 + i * 0.03) * D)
        col = AMBER if i in gates else LINE
        g.rrect(x, y, bw, bh, 18, fill=PANEL, stroke=col, a=a, lw=4 if i in gates else 2)
        g.text(f"{i + 1}  {n}", x + 26, y + 58, 34, TEXT, a, bold=True)
        g.text(l1, x + 26, y + 104, 23, AMBER if i in gates else BODY, a, semibold=i in gates)
        g.text(l2, x + 26, y + 136, 23, AMBER if i in gates else BODY, a, semibold=i in gates)
    # connectors
    ca = appear(t, 0.3 * D)
    for i in range(4):
        g.arrow(xs[i] + bw + 4, 375, xs[i + 1] - 6, 375, BODY, ca, 3, 12)
    g.arrow(xs[4] + bw / 2, 290 + bh + 4, xs[4] + bw / 2, 584, BODY, ca, 3, 12)
    for i in range(3):
        g.arrow(xs[4 - i] - 4, 675, xs[3 - i] + bw + 6, 675, BODY, ca, 3, 12)
    g.line(xs[1], 675, 60, 675, BODY, ca, 3)
    g.line(60, 675, 60, 375, BODY, ca, 3)
    g.arrow(60, 375, xs[0] - 6, 375, BODY, ca, 3, 12)
    # packet through the stages, timed with the narration
    centres = [(x + bw / 2, y + bh + 22 if y == 290 else y - 22) for (x, y) in pos]
    u = clamp((t - 0.12 * D) / (0.68 * D))
    k = min(8, int(u * 9))
    if 0.12 * D < t < 0.82 * D:
        g.dot(*centres[k], 12, TEAL)
    for i in range(9):
        if t > 0.12 * D + (i + 0.6) * 0.68 * D / 9 and i in gates:
            x, y = pos[i]
            g.check(x + bw - 40, y + 42, 26, TEAL, appear(t, 0.12 * D + (i + 0.6) * 0.68 * D / 9, 0.3))
    a = appear(t, 0.86 * D)
    g.rrect(96, 850, 1000, 80, 16, fill=PANEL, stroke=CORAL, a=a, lw=2)
    g.cross(146, 890, 14, CORAL, a, 5)
    g.text("A failed gate stops the run: the model is marked Rejected.", 186, 902, 30, TEXT, a)


def s_serving(g, t, D):
    g.bg(); g.chrome("Model serving", 6, t, D)
    g.heading("From a question to a grounded answer", t)
    boxes = [("Kiosk", "student asks"), ("API gateway", ""), ("Load balancer", "routes by version"), ("Serving runtime", "GPU containers")]
    bw, y, bh = 330, 300, 230
    xs = [96, 562, 1028, 1494]
    for i, (n, s) in enumerate(boxes):
        a = appear(t, (0.03 + i * 0.03) * D)
        g.rrect(xs[i], y, bw, bh, 20, fill=PANEL, stroke=AMBER if i == 1 else LINE, a=a, lw=3)
        g.text(n, xs[i] + 30, y + 60, 36, TEXT, a, bold=True)
        if s:
            g.text(s, xs[i] + 30, y + 102, 27, BODY, a)
        if i < 3:
            g.arrow(xs[i] + bw + 6, y + 115, xs[i + 1] - 8, y + 115, BODY, a, 3, 14)
    checks = ["Sign-in checked", "Input validated", "IDs removed"]
    for j, ck in enumerate(checks):
        aj = appear(t, (0.14 + j * 0.05) * D, 0.3)
        g.check(xs[1] + 46, y + 105 + j * 42, 20, TEAL, aj, 4)
        g.text(ck, xs[1] + 70, y + 113 + j * 42, 25, BODY, aj)
    # replicas scale 1 -> 4
    n_rep = 1 + int(3 * clamp((t - 0.36 * D) / (0.12 * D)))
    for r in range(4):
        ar = appear(t, 0.05 * D) if r == 0 else (1.0 if r < n_rep else 0.0)
        g.rrect(xs[3] + 30 + r * 70, y + 140, 56, 56, 8, fill=TEAL, a=ar * 0.85)
    g.text("scales 1 → N", xs[3] + 30, y + 222, 24, TEAL, appear(t, 0.38 * D))
    # request and answer packets
    fwd = [(xs[0] + bw / 2, y + 115), (xs[3] + bw / 2, y + 115)]
    u = clamp((t - 0.1 * D) / (0.32 * D))
    if 0.1 * D < t < 0.42 * D:
        g.dot(*path_point(fwd, u), 13, TEAL)
    back = [(xs[3] + bw / 2, y - 30), (xs[0] + bw / 2, y - 30)]
    ab = appear(t, 0.5 * D)
    g.line(xs[0] + bw / 2, y - 30, xs[3] + bw / 2, y - 30, LINE, ab, 2, [10, 8])
    ub = clamp((t - 0.5 * D) / (0.1 * D))
    if 0.5 * D < t < 0.6 * D:
        g.dot(*path_point(back, ub), 13, AMBER)
    g.text("answer + source links, streamed back", 960, y - 46, 26, AMBER, ab, anchor="center")
    # rollout
    a = appear(t, 0.63 * D)
    g.text("Safe rollout of a new version", 96, 650, 34, TEXT, a, bold=True)
    steps = [("shadow", 0.66, 0.0), ("5%", 0.73, 0.05), ("25%", 0.79, 0.25), ("100%", 0.85, 1.0)]
    g.rrect(96, 690, 1728, 60, 30, fill=PANEL, stroke=LINE, a=a)
    share = 0.0
    for lbl, f, s in steps:
        if t > f * D:
            share = s
    g.rrect(96, 690, max(60, 1728 * share), 60, 30, fill=TEAL, a=a * (0.9 if share else 0))
    for i, (lbl, f, s) in enumerate(steps):
        ai = appear(t, f * D, 0.3)
        g.text(lbl, 96 + i * 520 + 40, 800, 30, TEAL if t > f * D else BODY, max(a * 0.5, ai), bold=True)
    ar = appear(t, 0.92 * D)
    g.text("↺  One change rolls back to the previous approved version", 96, 900, 32, AMBER, ar, semibold=True)


def s_drift(g, t, D):
    g.bg(); g.chrome("Monitoring and drift", 7, t, D)
    g.heading("The world changes, so the model must follow", t)
    r = json.load(open("/home/claude/ccp_prototype/results/benchmark_results.json"))
    psi = r["drift"]["psi_term1_vs_term2"]
    labels = {"logins_7d": "Logins (7 days)", "missed_submissions": "Missed submissions", "attendance_rate": "Attendance",
              "days_since_last_login": "Days since login", "avg_quiz": "Quiz average", "forum_posts_30d": "Forum posts"}
    order = sorted(psi, key=lambda k: -psi[k])
    a = appear(t, 0.25 * D)
    g.text("Drift per feature (PSI, term 1 vs term 2)", 96, 300, 32, TEXT, a, bold=True)
    x0, x1, scale = 420, 1000, 2.5
    thr = x0 + (x1 - x0) * 0.2 / scale
    for i, k in enumerate(order):
        y = 350 + i * 82
        ai = appear(t, (0.3 + i * 0.03) * D)
        g.text(labels[k], x0 - 24, y + 40, 28, BODY, ai, anchor="right")
        grow = ease((t - (0.32 + i * 0.03) * D) / 1.2)
        w = (x1 - x0) * min(psi[k], scale) / scale * grow
        col = AMBER if psi[k] > 0.2 else LINE
        g.rrect(x0, y + 12, max(w, 6), 40, 8, fill=col, a=ai)
        g.text(f"{psi[k]:.2f}", x0 + w + 16, y + 42, 26, TEXT, ai * grow, bold=True)
    g.line(thr, 340, thr, 850, CORAL, a, 3, [8, 6])
    g.text("alert 0.2", thr + 8, 875, 24, CORAL, a)
    # AUC panel
    ap = appear(t, 0.6 * D)
    px = 1160
    g.rrect(px, 280, 664, 600, 22, fill=PANEL, stroke=LINE, a=ap)
    g.text("AUC on new-term data", px + 40, 340, 32, TEXT, ap, bold=True)
    lo, hi = 0.75, 0.90
    Y = lambda v: 820 - (v - lo) / (hi - lo) * 400
    g.line(px + 60, Y(0.80), px + 620, Y(0.80), CORAL, ap, 2, [8, 6])
    g.text("gate 0.80", px + 620, Y(0.80) - 12, 22, CORAL, ap, anchor="right")
    v1, v2 = r["versions"]["risk-v2"]["champion_auc_on_this_holdout"], r["versions"]["risk-v2"]["auc"]
    a1, a2 = appear(t, 0.66 * D), appear(t, 0.8 * D)
    g.line(px + 190, Y(v1), lerp(px + 190, px + 480, a2), lerp(Y(v1), Y(v2), a2), LINE, a2, 4)
    g.dot(px + 190, Y(v1), 16, BODY, a1, glow=False)
    g.text(f"risk-v1  {v1:.3f}", px + 190, Y(v1) + 56, 28, BODY, a1, anchor="center", bold=True)
    g.dot(px + 480, Y(v2), 18, TEAL, a2)
    g.text(f"risk-v2  {v2:.3f}", px + 480, Y(v2) - 34, 28, TEAL, a2, anchor="center", bold=True)
    a3 = appear(t, 0.9 * D)
    g.check(px + 70, 860, 24, TEAL, a3)
    g.text("retrained · gates passed · approved", px + 96, 868, 26, TEXT, a3)


def s_demo(g, t, D):
    g.bg(); g.chrome("Prototype", 8, t, D)
    g.heading("A working prototype, on synthetic data", t)
    g.rrect(96, 260, 1728, 680, 18, fill=(0x0B, 0x14, 0x22), stroke=LINE, a=1)
    for i, col in enumerate((CORAL, AMBER, TEAL)):
        g.dot(136 + i * 34, 292, 9, col, 1, glow=False)
    g.text("ccp_prototype — bash", 960, 300, 22, BODY, 1, anchor="center")
    lines = [("$ python train.py --version v2 --data data/students_term2.csv --champion risk-v1", TEXT),
             ("risk-v2: auc 0.8747 · champion 0.8278 on same holdout -> Pending", TEAL),
             ("$ python approve.py risk-v2 --reviewer advising-lead", TEXT),
             ("risk-v2 -> Approved by advising-lead", TEAL),
             ("$ POST /v1/risk/score   {\"avg_quiz\": 1.7, ...}", TEXT),
             ("422  Input should be less than or equal to 1", AMBER),
             ("$ POST /v1/risk/score   (no API key)", TEXT),
             ("401  invalid or missing API key", AMBER),
             ("$ POST /v1/risk/batch   (20,000 students)", TEXT),
             ("200  scored 20000 students in 0.23 s · 788 high risk", TEAL)]
    starts = [0.06, 0.2, 0.3, 0.4, 0.55, 0.62, 0.7, 0.77, 0.84, 0.9]
    for i, (s, col) in enumerate(lines):
        t0 = starts[i] * D
        if t < t0:
            continue
        if s.startswith("$"):
            n = int(clamp((t - t0) / 1.4) * len(s))
            shown = s[:n]
        else:
            shown = s
        g.text(shown, 140, 370 + i * 54, 28, col, 1, mono=True)
        if s.startswith("$") and len(shown) < len(s) and int(t * 2) % 2 == 0:
            g.rrect(140 + g.width(shown, 28, mono=True) + 4, 348 + i * 54, 14, 28, 2, fill=TEXT, a=0.8)
    g.text("Requests sent by benchmark.py · outputs from our run · all data synthetic", 96, 990, 24, BODY, 0.9)


def s_timing(g, t, D):
    g.bg(); g.chrome("Edge vs cloud", 9, t, D)
    g.heading("Same model, three places to run it", t)
    lanes = [("Inside the device", "in-process ONNX", 0.007, 0.0), ("Campus edge server", "HTTP over LAN", 2.16, 0.5),
             ("Cloud endpoint", "simulated WAN, ≈40 ms RTT", 46.49, 1.0)]
    x0, x1 = 640, 1480
    for i, (n, sub, ms, dist) in enumerate(lanes):
        y = 330 + i * 190
        a = appear(t, (0.04 + i * 0.03) * D)
        g.text(n, 96, y + 10, 36, TEXT, a, bold=True)
        g.text(sub, 96, y + 52, 26, BODY, a)
        end = lerp(x0 + 40, x1, dist) if dist else x0 + 40
        cut = i == 2 and t > 0.55 * D
        g.rrect(x0 - 40, y - 34, 80, 80, 14, fill=PANEL, stroke=BODY, a=a)  # requester
        if dist:
            g.line(x0 + 40, y + 6, end - 40, y + 6, CORAL if cut else LINE, a, 4, [14, 10] if cut else None)
            g.rrect(end - 40, y - 34, 80, 80, 14, fill=PANEL, stroke=TEAL if i == 1 else BODY, a=a)
        # race in slow motion: travel time proportional to measured latency
        t_start, slow = 0.14 * D, 0.30 * D / 46.49
        travel = ms * slow
        if dist and t_start < t < t_start + travel:
            u = (t - t_start) / travel
            px = lerp(x0 + 40, end - 40, 1 - abs(1 - 2 * u))
            g.dot(px, y + 6, 11, TEAL if u < 0.5 else AMBER)
        done = appear(t, t_start + travel, 0.3)
        g.text(f"{ms:g} ms" if ms >= 1 else "0.007 ms", 1560, y + 18, 40, TEAL if i < 2 else BODY, done, bold=True)
        if cut:
            mx = (x0 + end) / 2
            g.cross(mx, y + 6, 22, CORAL, appear(t, 0.55 * D, 0.3), 7)
            g.text("link cut: connection error", mx, y + 80, 28, CORAL, appear(t, 0.58 * D), anchor="center", bold=True)
    g.text("slow motion", x0 - 40, 290, 22, BODY, appear(t, 0.14 * D) * (1 - appear(t, 0.5 * D)))
    for i in range(2):
        ai = appear(t, 0.64 * D + i * 0.4)
        g.check(1572, 330 + i * 190 + 60, 20, TEAL, ai, 4)
        g.text("still answering", 1600, 330 + i * 190 + 68, 26, TEAL, ai)
    a = appear(t, 0.82 * D)
    g.text("Fallback model on campus · work queues · sync on reconnect", 96, 930, 40, TEXT, a, bold=True)


def s_cost(g, t, D):
    g.bg(); g.chrome("Cost and performance", 10, t, D)
    g.heading("Stop paying for idle GPUs", t)
    opts = [("A  On-demand, always-on", 24.14, 724.32, 3.90, 752.36, 0.18),
            ("B  Spot training, autoscaled serving", 12.24, 305.82, 3.90, 321.96, 0.34)]
    x0, maxw = 96, 1300
    for i, (n, tr, sv, ot, tot, f) in enumerate(opts):
        y = 330 + i * 230
        a = appear(t, f * D)
        g.text(n, x0, y, 34, TEXT, a, bold=True)
        grow = ease((t - f * D) / 1.6)
        sc = maxw / 752.36 * grow
        x = x0
        for val, col, lbl in ((sv, TEAL, "serving"), (tr, AMBER, "training"), (ot, BODY, "storage, batch, transfer")):
            w = val * sc
            g.rrect(x, y + 30, max(w, 3), 90, 6, fill=col, a=a * 0.95)
            x += w
        g.text(f"${tot:,.2f}", x + 24, y + 92, 48, TEXT, a * grow, bold=True)
        g.text(f"serving ${sv:,.2f} · training ${tr:,.2f} · other ${ot:.2f}", x0, y + 160, 26, BODY, a * grow)
    a = appear(t, 0.5 * D)
    g.text("−57%", 1460, 600, 120, TEAL, a, bold=True)
    chips = ["Autoscaling", "Spot training", "Quantisation", "Caching", "Budgets + alerts"]
    x = 96
    for i, c_ in enumerate(chips):
        ai = appear(t, (0.66 + i * 0.04) * D)
        w = g.width(c_, 28, True) + 52
        g.rrect(x, 820, w, 60, 30, fill=PANEL, stroke=TEAL, a=ai, lw=2)
        g.text(c_, x + 26, 860, 28, TEXT, ai, bold=True)
        x += w + 18
    g.text("One training cycle + one month of serving · illustrative AWS us-east-1 list prices, Dec 2026 · verify before deployment",
           96, 960, 24, BODY, appear(t, 0.2 * D))


def s_close(g, t, D):
    g.bg(); g.chrome("The design", 11, t, D)
    g.heading("A hybrid design: each task where it fits best", t)
    tiers = [("Devices", "interface, cached answers, strip personal details", BODY, 0.1),
             ("Campus edge", "low latency, fallback model, keeps working offline", AMBER, 0.22),
             ("Cloud", "training, governance, heavy models", TEAL, 0.34)]
    for i, (n, s, col, f) in enumerate(tiers):
        a = appear(t, f * D)
        x = 96 + i * 584
        g.rrect(x, 290, 552, 230, 22, fill=PANEL, stroke=col, a=a, lw=3)
        g.text(n, x + 40, 360, 42, TEXT, a, bold=True)
        g.wrap(s, x + 40, 415, 470, 28, BODY, a)
    words = ["Managed services", "Right-sized hardware", "Careful serving", "MLOps gates", "Cost controls"]
    x = 96
    for i, wd in enumerate(words):
        ai = appear(t, (0.48 + i * 0.05) * D)
        w = g.width(wd, 28, True) + 52
        g.rrect(x, 580, w, 60, 30, fill=PANEL, stroke=TEAL, a=ai, lw=2)
        g.text(wd, x + 26, 620, 28, TEXT, ai, bold=True)
        x += w + 18
    a = appear(t, 0.78 * D)
    g.text("From cloud to edge: that is AI in action.", 96, 740, 56, TEAL, a, bold=True)
    ac = appear(t, 0.84 * D)
    credits = ["Produced by [Group name] for the Cloud Computing CCP · [Member 1], [Member 2], [Member 3], [Member 4]",
               "Narration: synthetic voice (Kokoro TTS, open source) · Visuals and animation: the team · Data: synthetic",
               "Prices: illustrative list prices checked December 2026 · No billable cloud resources were used"]
    for i, cr in enumerate(credits):
        g.text(cr, 96, 850 + i * 42, 26, BODY, ac)


SCENES = {"title": s_title, "problem": s_problem, "continuum": s_continuum, "managed": s_managed, "hardware": s_hardware,
          "mlops": s_mlops, "serving": s_serving, "drift": s_drift, "demo": s_demo, "timing": s_timing, "cost": s_cost,
          "close": s_close}
ORDER = list(SCENES)


def durations():
    d = json.load(open(f"{ROOT}/audio/durations.json"))
    return {k: LEAD + d[k] + TAIL for k in ORDER}


def frame(name, t, D):
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    ctx.set_antialias(cairo.ANTIALIAS_GOOD)
    SCENES[name](G(ctx), t, D)
    # scene fade in/out to background
    fade = min(clamp(t / 0.35), clamp((D - t) / 0.35))
    if fade < 1:
        ctx.set_source_rgba(*rgb(BG, 1 - fade))
        ctx.paint()
    return surf


def render_scene(name, D):
    os.makedirs(f"{ROOT}/scenes", exist_ok=True)
    tmp, out = f"{ROOT}/scenes/{name}.tmp.mp4", f"{ROOT}/scenes/{name}.mp4"
    n = int(round(D * FPS))
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}",
                          "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                          "-pix_fmt", "yuv420p", "-r", str(FPS), tmp], stdin=subprocess.PIPE)
    for i in range(n):
        s = frame(name, i / FPS, D)
        p.stdin.write(bytes(s.get_data()))
    p.stdin.close()
    if p.wait() == 0:
        os.replace(tmp, out)
    print(name, n, "frames", flush=True)


def build_audio(durs):
    parts = []
    for k in ORDER:
        a, sr = sf.read(f"{ROOT}/audio/{k}.wav")
        total = int(round(durs[k] * FPS)) / FPS
        pad_front = np.zeros(int(LEAD * sr))
        clip = np.concatenate([pad_front, a])
        need = int(round(total * sr))
        clip = np.concatenate([clip, np.zeros(max(0, need - len(clip)))])[:need]
        parts.append(clip)
    full = np.concatenate(parts)
    sf.write(f"{ROOT}/audio/narration_full.wav", full, sr)
    return len(full) / sr


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "still":
        name, t, out = sys.argv[2], float(sys.argv[3]), sys.argv[4]
        D = durations()[name] if os.path.exists(f"{ROOT}/audio/durations.json") else 30.0
        frame(name, t, D).write_to_png(out)
    elif cmd == "scene":
        render_scene(sys.argv[2], durations()[sys.argv[2]])
    elif cmd == "all":
        durs = durations()
        for k in ORDER:
            render_scene(k, durs[k])
        alen = build_audio(durs)
        with open(f"{ROOT}/scenes/list.txt", "w") as f:
            for k in ORDER:
                f.write(f"file '{ROOT}/scenes/{k}.mp4'\n")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{ROOT}/scenes/list.txt",
                        "-c", "copy", f"{ROOT}/video_only.mp4"], check=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{ROOT}/video_only.mp4", "-i",
                        f"{ROOT}/audio/narration_full.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac",
                        "-b:a", "160k", "-shortest", f"{ROOT}/From_Cloud_to_Edge_AI_in_Action.mp4"], check=True)
        print("audio seconds", round(alen, 2))

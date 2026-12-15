"""Render 'Secure by Design' scene by scene with pycairo + ffmpeg.

Usage:
  python render.py still <scene> <t_seconds> out.png   # one frame for checking
  python render.py scene <scene>                       # encode one scene
  python render.py all                                 # encode every scene (parallel), then join with audio
Numbers shown in the video are read from ../prototype/results/*.json."""
import json, math, os, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
import cairo
import numpy as np
import soundfile as sf

W, H, FPS = 1920, 1080, 24
ROOT = os.environ.get("VIDEO_ROOT", "/home/claude/video")
RES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "prototype", "results")
LEAD, TAIL = 0.6, 0.9
BG, PANEL, LINE = (0x0B, 0x1F, 0x3A), (0x14, 0x30, 0x58), (0x2C, 0x4A, 0x74)
TEXT, BODY = (0xF5, 0xF6, 0xF2), (0xB8, 0xC7, 0xD9)
TEAL, AMBER, CORAL, BLUE, GREEN = (0x4F, 0xD1, 0xC5), (0xF2, 0xA9, 0x3B), (0xEF, 0x6F, 0x6C), (0x5A, 0xA9, 0xE6), (0x6C, 0xD0, 0x8A)
FONT = "Inter"
DR = json.load(open(os.path.join(RES, "dry_run_results.json")))
BM = json.load(open(os.path.join(RES, "benchmark_results.json")))

def rgb(c, a=1.0): return (c[0] / 255, c[1] / 255, c[2] / 255, a)
def clamp(x, lo=0.0, hi=1.0): return max(lo, min(hi, x))
def ease(x): x = clamp(x); return 1 - (1 - x) ** 3
def appear(t, t0, d=0.6): return ease((t - t0) / d)
def lerp(a, b, u): return a + (b - a) * u

class G:
    def __init__(self, ctx): self.c = ctx
    def bg(self): self.c.set_source_rgba(*rgb(BG)); self.c.paint()
    def text(self, s, x, y, size=36, color=TEXT, a=1.0, bold=False, anchor="left", mono=False):
        if a <= 0: return 0
        c = self.c
        c.select_font_face("DejaVu Sans Mono" if mono else FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        c.set_font_size(size); w = c.text_extents(s).x_advance
        if anchor == "center": x -= w / 2
        elif anchor == "right": x -= w
        c.set_source_rgba(*rgb(color, a)); c.move_to(x, y); c.show_text(s); return w
    def rrect(self, x, y, w, h, r=18, fill=None, stroke=None, a=1.0, lw=3):
        c = self.c; c.new_sub_path()
        for cx, cy, s in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0), (x + r, y + h - r, 90), (x + r, y + r, 180)):
            c.arc(cx, cy, r, math.radians(s), math.radians(s + 90))
        c.close_path()
        if fill: c.set_source_rgba(*rgb(fill, a)); c.fill_preserve()
        if stroke: c.set_source_rgba(*rgb(stroke, a)); c.set_line_width(lw); c.stroke()
        c.new_path()
    def line(self, x1, y1, x2, y2, color=LINE, a=1.0, lw=3, dash=None):
        c = self.c; c.set_source_rgba(*rgb(color, a)); c.set_line_width(lw); c.set_dash(dash or [])
        c.move_to(x1, y1); c.line_to(x2, y2); c.stroke(); c.set_dash([])
    def arrow(self, x1, y1, x2, y2, color=BODY, a=1.0, lw=4, head=16, dash=None):
        if a <= 0: return
        self.line(x1, y1, x2, y2, color, a, lw, dash)
        ang = math.atan2(y2 - y1, x2 - x1); c = self.c
        c.set_source_rgba(*rgb(color, a)); c.move_to(x2, y2)
        c.line_to(x2 - head * math.cos(ang - 0.45), y2 - head * math.sin(ang - 0.45))
        c.line_to(x2 - head * math.cos(ang + 0.45), y2 - head * math.sin(ang + 0.45)); c.close_path(); c.fill()
    def dot(self, x, y, r=12, color=TEAL, a=1.0):
        if a <= 0: return
        self.c.set_source_rgba(*rgb(color, a)); self.c.arc(x, y, r, 0, 2 * math.pi); self.c.fill()
    def check(self, x, y, s=22, color=GREEN, a=1.0, lw=6):
        c = self.c; c.set_source_rgba(*rgb(color, a)); c.set_line_width(lw); c.set_line_cap(cairo.LINE_CAP_ROUND)
        c.move_to(x - s, y); c.line_to(x - s * 0.3, y + s * 0.7); c.line_to(x + s, y - s * 0.7); c.stroke()
    def cross(self, x, y, s=20, color=CORAL, a=1.0, lw=7):
        c = self.c; c.set_source_rgba(*rgb(color, a)); c.set_line_width(lw); c.set_line_cap(cairo.LINE_CAP_ROUND)
        c.move_to(x - s, y - s); c.line_to(x + s, y + s); c.move_to(x + s, y - s); c.line_to(x - s, y + s); c.stroke()
    def wrap(self, s, x, y, maxw, size=30, color=BODY, a=1.0, lh=1.35, bold=False, anchor="left"):
        words, line, yy = s.split(), "", y
        for wd in words:
            test = (line + " " + wd).strip()
            self.c.select_font_face(FONT, cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL); self.c.set_font_size(size)
            if self.c.text_extents(test).x_advance > maxw and line:
                self.text(line, x, yy, size, color, a, bold, anchor); yy += size * lh; line = wd
            else: line = test
        if line: self.text(line, x, yy, size, color, a, bold, anchor); yy += size * lh
        return yy
    def lock(self, x, y, s=1.0, color=TEAL, a=1.0):
        c = self.c; c.set_source_rgba(*rgb(color, a)); c.set_line_width(7 * s)
        c.arc(x, y - 6 * s, 18 * s, math.pi, 0); c.stroke()
        self.rrect(x - 26 * s, y - 6 * s, 52 * s, 40 * s, 7 * s, fill=color, a=a)
    def chrome(self, label, n, t, D):
        self.text(label.upper(), 90, 70, 22, TEAL, 0.9, bold=True); self.text(f"{n:02d} / 14", W - 90, 70, 22, BODY, 0.7, anchor="right")
        self.rrect(90, H - 52, W - 180, 6, 3, fill=LINE); self.rrect(90, H - 52, max(8, (W - 180) * clamp(t / D)), 6, 3, fill=TEAL)
    def heading(self, s, t, t0=0.2, y=190, size=62):
        a = appear(t, t0); self.text(s, 90, y + (1 - a) * 18, size, TEXT, a, bold=True)

def card(g, x, y, w, h, t, t0, title=None, col=TEAL, fill=PANEL):
    a = appear(t, t0)
    g.rrect(x, y + (1 - a) * 20, w, h, 22, fill=fill, stroke=LINE, a=a)
    if title: g.text(title, x + 28, y + 54 + (1 - a) * 20, 32, col, a, bold=True)
    return a

# ------------------------------------------------------------------ scenes
def s_title(g, t, D):
    g.bg(); a = appear(t, 0.5, 1.0)
    g.c.set_source_rgba(*rgb(TEAL, 0.14 * a)); g.c.arc(1560, 520, 330, 0, 7); g.c.fill()
    g.c.set_source_rgba(*rgb(TEAL, 0.3 * a)); g.c.arc(1560, 520, 230, 0, 7); g.c.fill()
    g.lock(1560, 500, 3.4, AMBER, a)
    g.text("CLOUD COMPUTING  ·  COMPLEX COMPUTING PROBLEM", 110, 330, 24, TEAL, appear(t, 0.8), bold=True)
    g.text("Secure by design", 110, 450, 120, TEXT, appear(t, 1.2), bold=True)
    g.text("A cloud security blueprint in action", 110, 540, 52, BODY, appear(t, 1.8))
    g.text("Muhammad Ahmad Mustafa  ·  Huzaifa Rizwan  ·  Javed Mehmood  ·  Masood Bakhtiar", 110, 760, 28, TEXT, appear(t, 3.0))
    g.text("Department of Computer Science, The University of Faisalabad", 110, 805, 24, BODY, appear(t, 3.2))

def s_problem(g, t, D):
    g.bg(); g.chrome("The problem", 2, t, D); g.heading("One portal, many ways in", t)
    names = ["Users", "Web tier", "App tier", "Database"]; xs = [200, 640, 1080, 1520]
    for i, (n, x) in enumerate(zip(names, xs)):
        a = appear(t, 1.2 + i * 0.5); g.rrect(x - 110, 420, 220, 130, 20, fill=PANEL, stroke=BLUE if i else AMBER, a=a)
        g.text(n, x, 497, 32, TEXT, a, anchor="center", bold=True)
        if i: g.arrow(xs[i - 1] + 120, 485, x - 120, 485, BODY, a)
    risks = [("Stolen password", 90, 200), ("Public storage bucket", 620, 640), ("Unencrypted connection", 1150, 1080)]
    subs = ["login bypasses firewalls", "data readable by anyone", "traffic can be read or changed"]
    for i, (n, cx, comp) in enumerate(risks):
        a = appear(t, 9.5 + i * 3.2); g.rrect(cx, 660, 500, 150, 22, fill=PANEL, stroke=CORAL, a=a)
        g.dot(cx + 40, 706, 11, CORAL, a); g.text(n, cx + 65, 716, 32, TEXT, a, bold=True); g.text(subs[i], cx + 30, 770, 27, BODY, a)
        g.arrow(cx + 250, 658, comp, 560, CORAL, a * 0.8, 4, dash=[10, 8])

def s_shared(g, t, D):
    g.bg(); g.chrome("Shared responsibility", 3, t, D); g.heading("Who owns what?", t)
    rows = [("Data and classification", "C", "C", "C"), ("Identities and access", "C", "C", "C"), ("Application code", "C", "C", "P"),
            ("Guest OS and patching", "C", "P", "P"), ("Network controls", "C", "S", "P"), ("Data centre and hardware", "P", "P", "P")]
    col = {"C": (TEAL, "Customer"), "P": (BLUE, "Provider"), "S": (AMBER, "Shared")}
    x0 = 120
    for j, h in enumerate(["IaaS", "PaaS", "SaaS"]): g.text(h, x0 + 600 + j * 230 + 100, 300, 30, BODY, appear(t, 1.0), anchor="center", bold=True)
    for i, r in enumerate(rows):
        a = appear(t, 2.0 + i * 1.6); y = 330 + i * 92
        g.text(r[0], x0, y + 52, 32, TEXT, a)
        for j in range(3):
            c, label = col[r[j + 1]]; g.rrect(x0 + 600 + j * 230, y + 8, 200, 68, 14, fill=c, a=a * 0.9)
            g.text(label, x0 + 700 + j * 230, y + 54, 26, BG, a, anchor="center", bold=True)
    for i, (n, sub) in enumerate([("Confidentiality", "only the right people read it"), ("Integrity", "it changes only as authorised"), ("Availability", "it works when needed")]):
        a = appear(t, 14 + i * 2.5); x = 1450; y = 360 + i * 150
        g.rrect(x, y, 400, 120, 20, fill=PANEL, stroke=LINE, a=a); g.text(n, x + 26, y + 52, 32, AMBER, a, bold=True); g.text(sub, x + 26, y + 92, 24, BODY, a)
    g.text("The CIA triad", 1450, 320, 30, BODY, appear(t, 13.5), bold=True)

def s_identity(g, t, D):
    g.bg(); g.chrome("Identity and access", 4, t, D); g.heading("Identity comes first", t)
    # MFA
    card(g, 100, 280, 550, 620, t, 1.0, "Multi-factor login")
    for i, (n, s) in enumerate([("Something you know", "password"), ("Something you have", "security key"), ("Something you are", "fingerprint")]):
        a = appear(t, 3.5 + i * 2.2); y = 400 + i * 130
        g.rrect(130, y, 490, 100, 16, fill=BG, stroke=LINE, a=a); g.dot(170, y + 50, 14, [AMBER, TEAL, BLUE][i], a); g.text(n, 205, y + 45, 27, TEXT, a, bold=True); g.text(s, 205, y + 80, 23, BODY, a)
    # roles
    card(g, 690, 280, 550, 620, t, 9.0, "Least privilege roles")
    for i, (n, s, w) in enumerate([("viewer", "read records", 0.33), ("analyst", "read and write records", 0.66), ("admin + MFA", "keys, revocation, audit", 1.0)]):
        a = appear(t, 11 + i * 2.2); y = 410 + i * 140
        g.text(n, 730, y, 30, TEXT, a, bold=True); g.text(s, 730, y + 36, 24, BODY, a)
        g.rrect(730, y + 56, 470, 18, 9, fill=BG, a=a); g.rrect(730, y + 56, 470 * w * a, 18, 9, fill=[BLUE, TEAL, AMBER][i], a=a)
    # secrets
    card(g, 1280, 280, 540, 620, t, 17.0, "Secrets stay out of code")
    a = appear(t, 18.5); g.rrect(1310, 400, 480, 110, 14, fill=BG, stroke=CORAL, a=a)
    g.text('API_KEY = "svc_live_..."', 1335, 465, 27, CORAL, a, mono=True); g.cross(1750, 455, 16, CORAL, a)
    a = appear(t, 20.5); g.arrow(1550, 520, 1550, 580, BODY, a)
    g.rrect(1310, 590, 480, 110, 14, fill=BG, stroke=GREEN, a=a); g.text("secrets manager", 1335, 640, 27, GREEN, a, bold=True); g.text("short-lived token, rotated", 1335, 678, 22, BODY, a); g.check(1750, 645, 18, GREEN, a)
    g.text("Revoke a leaked key in seconds", 1310, 790, 26, TEXT, appear(t, 22.5), bold=True)

def s_crypto(g, t, D):
    g.bg(); g.chrome("Encryption", 5, t, D); g.heading("Protect the data itself", t)
    card(g, 100, 270, 840, 560, t, 1.0, "At rest: AES-256 + key management")
    a = appear(t, 3.0); g.rrect(140, 380, 230, 90, 14, fill=BG, stroke=LINE, a=a); g.text("student note", 255, 435, 25, TEXT, a, anchor="center")
    a = appear(t, 5.5); g.arrow(380, 425, 500, 425, BODY, a); g.rrect(510, 380, 140, 90, 14, fill=TEAL, a=a); g.text("AES", 580, 438, 30, BG, a, anchor="center", bold=True)
    a = appear(t, 6.5); g.arrow(660, 425, 740, 425, BODY, a); g.rrect(750, 380, 160, 90, 14, fill=BG, stroke=AMBER, a=a); g.text("a91f 03c2…", 830, 435, 22, AMBER, a, anchor="center", mono=True)
    a = appear(t, 8.0); g.rrect(300, 560, 340, 130, 18, fill=BG, stroke=AMBER, a=a); g.text("Key management", 470, 610, 27, AMBER, a, anchor="center", bold=True); g.text("rotate · restrict · back up", 470, 650, 22, BODY, a, anchor="center")
    g.arrow(470, 556, 580, 478, AMBER, a * 0.9, 3, dash=[9, 7])
    card(g, 980, 270, 840, 560, t, 12.0, "In transit: TLS 1.3 and mutual TLS")
    a = appear(t, 13.5); g.rrect(1020, 420, 220, 100, 16, fill=BG, stroke=BLUE, a=a); g.text("Client", 1130, 480, 30, TEXT, a, anchor="center", bold=True)
    g.rrect(1560, 420, 220, 100, 16, fill=BG, stroke=BLUE, a=a); g.text("Server", 1670, 480, 30, TEXT, a, anchor="center", bold=True)
    a = appear(t, 15); g.arrow(1250, 450, 1550, 450, TEAL, a, 5); g.lock(1400, 430, 0.9, TEAL, a); g.text("encrypted", 1400, 500, 22, TEAL, a, anchor="center")
    a = appear(t, 18); g.arrow(1550, 560, 1250, 560, AMBER, a, 4); g.text("both sides show certificates (mTLS)", 1400, 610, 24, AMBER, a, anchor="center")
    a = appear(t, 21); g.rrect(1020, 680, 760, 100, 16, fill=BG, stroke=LINE, a=a); g.text("TLS 1.2-only client: refused. No client certificate: refused.", 1400, 740, 25, TEXT, a, anchor="center")
    a = appear(t, 24); g.rrect(100, 870, 1720, 90, 18, fill=PANEL, stroke=CORAL, a=a)
    g.text("Encryption is not access control: a compromised identity can still read decrypted data, and a deleted key means lost data.", 960, 928, 27, TEXT, a, anchor="center")

def s_network(g, t, D):
    g.bg(); g.chrome("Network security", 6, t, D); g.heading("Five zones, default deny", t)
    VIO = (0x9A, 0x8C, 0xF0)
    zs = [("Public", AMBER, "web tier, WAF"), ("Private app", BLUE, "services"), ("Data", TEAL, "database"), ("Management", VIO, "bastion"), ("Backup", BODY, "isolated copies")]
    pos = [(240, 330), (700, 330), (1160, 330), (240, 640), (1160, 640)]
    for i, ((n, c, s_), (x, y)) in enumerate(zip(zs, pos)):
        a = appear(t, 1.5 + i * 0.7); g.rrect(x, y, 340, 190, 20, fill=PANEL, stroke=c, a=a, lw=4)
        g.text(f"{i + 1}  {n}", x + 26, y + 62, 34, c, a, bold=True); g.text(s_, x + 26, y + 112, 26, BODY, a)
    A = lambda t0: appear(t, t0)
    g.arrow(50, 425, 236, 425, AMBER, A(8)); g.text("443", 143, 398, 24, AMBER, A(8), anchor="center", bold=True); g.text("internet", 143, 470, 24, BODY, A(8), anchor="center")
    g.arrow(582, 425, 698, 425, TEXT, A(11)); g.text("8080", 640, 398, 24, TEXT, A(11), anchor="center", bold=True)
    g.arrow(1042, 425, 1158, 425, TEXT, A(13.5)); g.text("5432", 1100, 398, 24, TEXT, A(13.5), anchor="center", bold=True)
    g.arrow(410, 638, 410, 524, VIO, A(16)); g.text("VPN, port 22", 432, 590, 24, VIO, A(16), bold=True)
    a = A(21); g.arrow(520, 525, 1160, 690, CORAL, a * 0.85, 3, dash=[10, 8]); g.cross(840, 608, 18, CORAL, a)
    g.text("internet to database: denied", 620, 760, 28, CORAL, a, bold=True); g.text("web to database: denied", 620, 805, 28, CORAL, A(23.5), bold=True)
    g.text("backup from production: denied", 620, 850, 28, CORAL, A(26), bold=True)
    a = A(28); g.rrect(1560, 330, 300, 190, 18, fill=PANEL, stroke=GREEN, a=a); g.text("4 flows allowed", 1585, 400, 30, GREEN, a, bold=True); g.text("everything else", 1585, 450, 25, BODY, a); g.text("is blocked", 1585, 485, 25, BODY, a)

def s_code(g, t, D):
    g.bg(); g.chrome("Infrastructure as code", 7, t, D); g.heading("Security that cannot be skipped", t)
    steps = [("Commit", BODY), ("Secret scan", CORAL), ("Policy scan", CORAL), ("Dependency scan", CORAL), ("Security tests", CORAL), ("Approval", AMBER), ("Deploy", TEAL)]
    xs = [140 + i * 262 for i in range(7)]
    for i, ((n, c), x) in enumerate(zip(steps, xs)):
        a = appear(t, 1.2 + i * 0.5); g.rrect(x - 105, 430, 210, 120, 18, fill=PANEL, stroke=c, a=a, lw=4)
        g.text(n, x, 500, 21, TEXT, a, anchor="center", bold=True)
        if i: g.arrow(xs[i - 1] + 110, 490, x - 112, 490, BODY, a, 3, 12)
    g.text("Terraform: infrastructure written as reviewed code", 140, 330, 32, BODY, appear(t, 5))
    for ly in (600, 665): g.line(140, ly, xs[6], ly, LINE, appear(t, 8), 2, dash=[6, 8])
    a = appear(t, 9)
    g.text("Insecure change", 140, 760, 28, CORAL, a, bold=True)
    u = clamp((t - 9.5) / 4.0); px = lerp(xs[0], xs[2] - 130, ease(u))
    if a > 0: g.dot(px, 600, 16, CORAL, a)
    if t > 13.8: g.cross(xs[2] - 130, 600, 16, CORAL, appear(t, 13.8, 0.3)); g.text("build fails: public bucket, open port", 140, 805, 26, CORAL, appear(t, 14.2))
    a = appear(t, 17.5); g.text("Hardened change", 140, 880, 28, GREEN, a, bold=True)
    u = clamp((t - 18) / 5.0); px = lerp(xs[0], xs[6], ease(u))
    if a > 0: g.dot(px, 665, 16, GREEN, a)
    if t > 23.5: g.check(xs[6], 665, 22, GREEN, appear(t, 23.5, 0.3)); g.text("all four gates pass, named owner approves", 140, 925, 26, GREEN, appear(t, 23.8))

def s_threats(g, t, D):
    g.bg(); g.chrome("Threats", 8, t, D); g.heading("Six threats, six answers", t)
    rows = [("Misconfiguration", "automated scanning, secure baselines"), ("Credential theft", "MFA, least privilege, secret scanning"), ("Insecure APIs", "validation, gateways, testing"),
            ("Data loss and ransomware", "encryption, isolated tested backups"), ("Denial of service", "WAF, rate limits, quotas"), ("Insider and supply chain", "audit trails, signed code, dependency scans")]
    for i, (n, s) in enumerate(rows):
        a = appear(t, 1.8 + i * 4.6); y = 270 + i * 118
        g.rrect(110, y, 540, 92, 16, fill=PANEL, stroke=CORAL, a=a); g.text(n, 140, y + 58, 30, TEXT, a, bold=True)
        g.arrow(660, y + 46, 790, y + 46, BODY, a); g.rrect(800, y, 1010, 92, 16, fill=PANEL, stroke=TEAL, a=a); g.text(s, 830, y + 58, 30, TEAL, a)

def terminal(g, x, y, w, h, a=1.0): g.rrect(x, y, w, h, 18, fill=(0x07, 0x12, 0x24), stroke=LINE, a=a)

def s_scan(g, t, D):
    g.bg(); g.chrome("Prototype: scan", 9, t, D); g.heading("Scan the insecure stack, then the hardened one", t, size=54)
    terminal(g, 100, 280, 1000, 600)
    lines = [(CORAL, "Critical  CS-004  db-sg            database port open to internet"), (CORAL, "Critical  CS-005  admin-shared     shared administrator account"),
             (AMBER, "High      CS-001  student-uploads  public storage bucket"), (AMBER, "High      CS-003  web-sg           SSH open to internet"),
             (AMBER, "High      CS-008  api-http         plain-text listener"), (AMBER, "High      CS-009  main-trail       audit logging disabled"),
             (AMBER, "High      CS-011  backups          shared with prod credentials"), (AMBER, "High      CS-012  app-1            password in plain config")]
    for i, (c, s) in enumerate(lines): g.text(s, 130, 335 + i * 52, 21, c, appear(t, 2 + i * 1.2, 0.3), mono=True)
    g.text("... 14 findings in total", 130, 335 + 8 * 52 + 8, 21, BODY, appear(t, 12.5), mono=True)
    a = appear(t, 13.5); g.rrect(130, 810, 440, 56, 12, fill=CORAL, a=a); g.text("GATE FAILED  ·  2 Critical, 12 High", 350, 848, 23, BG, a, anchor="center", bold=True)
    terminal(g, 1140, 280, 680, 600, appear(t, 15))
    a = appear(t, 16); g.text("Hardened baseline", 1175, 345, 30, TEAL, a, bold=True)
    for i, s in enumerate(["private, encrypted buckets", "default-deny security groups", "named admins with MFA", "HTTPS only, TLS 1.3", "audit trail validated", "isolated, locked backups"]):
        a = appear(t, 17 + i * 0.8, 0.3); g.check(1190, 410 + i * 56 - 8, 12, GREEN, a, 4); g.text(s, 1225, 410 + i * 56, 24, TEXT, a)
    a = appear(t, 22.3); g.rrect(1175, 790, 560, 70, 14, fill=GREEN, a=a); g.text("GATE PASSED  ·  0 findings", 1455, 835, 28, BG, a, anchor="center", bold=True)

def s_tests(g, t, D):
    g.bg(); g.chrome("Prototype: dry-run tests", 10, t, D); g.heading("Eight dry-run test cases", t)
    short = {"T1": "Misconfiguration scan", "T2": "Admin identity and MFA", "T3": "TLS 1.3 and mutual TLS", "T4": "Default-deny network", "T5": "Roles and token security", "T6": "Validation, rate limits", "T7": "Encryption at rest, keys", "T8": "Key leak drill, audit log"}
    total = 0
    for i, r in enumerate(DR["tests"]):
        col, row = i % 4, i // 4; x, y = 100 + col * 440, 300 + row * 280; t0 = 2.5 + i * 3.1
        a = appear(t, t0 - 1.0, 0.5); done = t > t0 + 1.0
        g.rrect(x, y, 410, 240, 22, fill=PANEL, stroke=GREEN if done else LINE, a=a, lw=4)
        g.text(r["id"], x + 28, y + 60, 40, AMBER, a, bold=True); g.text(short[r["id"]], x + 28, y + 115, 27, TEXT, a)
        g.text(f'{r["checks_passed"] if done else 0} / {r["checks_total"]} checks', x + 28, y + 160, 25, BODY, a)
        if done: g.check(x + 340, y + 60, 24, GREEN, appear(t, t0 + 1.0, 0.3)); g.text("PASS", x + 28, y + 205, 28, GREEN, appear(t, t0 + 1.0, 0.3), bold=True); total += r["checks_passed"]
    a = appear(t, 28); g.text(f'{DR["summary"]["cases_passed"]} of {DR["summary"]["cases"]} cases passed  ·  {DR["summary"]["checks_passed"]} of {DR["summary"]["checks"]} checks', 960, 900, 46, GREEN, a, anchor="center", bold=True)

def s_timing(g, t, D):
    g.bg(); g.chrome("Prototype: cost in time", 11, t, D); g.heading("What does the security cost in time?", t)
    T = BM["transport_ms"]; vals = [("Plain HTTP", T["plain"], GREY if False else BODY), ("TLS 1.3", T["tls"], TEAL), ("Mutual TLS", T["mtls"], AMBER)]
    for k, (title, key, x0, t0) in enumerate([("New connection per request (p50, ms)", "new_connection", 110, 1.5), ("Reused connection (p50, ms)", "reused_connection", 1010, 12)]):
        a = appear(t, t0); g.text(title, x0, 310, 28, TEXT, a, bold=True); mx = 2.6
        for i, (n, d, c) in enumerate(vals):
            v = d[key]["p50"]; y = 370 + i * 130; aa = appear(t, t0 + 1 + i * 1.6); w = 560 * (v / mx) * aa
            g.text(n, x0, y + 38, 26, BODY, aa); g.rrect(x0 + 190, y, max(6, w), 60, 10, fill=c, a=aa); g.text(f"{v:.2f}", x0 + 190 + max(6, w) + 14, y + 42, 30, TEXT, aa, bold=True)
    a = appear(t, 22); g.rrect(110, 780, 1700, 130, 20, fill=PANEL, stroke=TEAL, a=a)
    g.text(f'Full chain of application controls (token check, roles, rate limit, encryption, audit log): about {BM["application_ms"]["added_p50_ms"]:.1f} ms per request', 960, 840, 29, TEXT, a, anchor="center")
    g.text("Loopback measurement; a real network adds one round trip for a new TLS 1.3 connection.", 960, 885, 23, BODY, appear(t, 24), anchor="center")

def s_incident(g, t, D):
    g.bg(); g.chrome("Incident drill", 12, t, D); g.heading("An exposed key, step by step", t)
    steps = ["Key committed", "Scanner alerts", "Revoke the key", "Inspect logs", "Assess data", "Restore + prevent"]
    xs = [170 + i * 315 for i in range(6)]; g.line(170, 400, xs[-1], 400, LINE, 1, 5)
    for i, (s, x) in enumerate(zip(steps, xs)):
        a = appear(t, 1.5 + i * 2.2); c = [CORAL, AMBER, TEAL, BLUE, BLUE, GREEN][i]; g.dot(x, 400, 26, c, a); g.text(str(i), x, 410, 26, BG, a, anchor="center", bold=True)
        g.text(s, x, 335 if i % 2 == 0 else 480, 26, TEXT, a, anchor="center", bold=True)
    revoked = t > 9.5
    g.rrect(110, 570, 520, 150, 20, fill=PANEL, stroke=TEAL if revoked else CORAL, a=appear(t, 3))
    g.text("Service key", 140, 625, 28, BODY, appear(t, 3)); g.text("REVOKED: request refused (401)" if revoked else "VALID: attacker can use it", 140, 680, 28, TEAL if revoked else CORAL, appear(t, 3), bold=True)
    a = appear(t, 15); g.text("Hash-chained audit log", 700, 610, 28, TEXT, a, bold=True)
    broken = t > 24
    for i in range(5):
        x = 700 + i * 215; aa = appear(t, 15.5 + i * 0.8, 0.4); bad = broken and i == 2
        g.rrect(x, 640, 180, 100, 14, fill=PANEL, stroke=CORAL if bad else GREEN, a=aa, lw=4); g.text(f"entry {i + 1}", x + 90, 682, 24, TEXT, aa, anchor="center", bold=True); g.text("a3f9…" if not bad else "edited!", x + 90, 718, 20, CORAL if bad else BODY, aa, anchor="center", mono=True)
        if i: g.arrow(x - 33, 690, x - 3, 690, CORAL if (broken and i >= 2) else GREEN, aa, 3, 11)
    if broken: g.text("edited or deleted entry: chain breaks, tampering detected", 700, 800, 27, CORAL, appear(t, 24.2), bold=True)
    else: g.text("no secret value in any log entry", 700, 800, 27, BODY, appear(t, 21))

def s_cost(g, t, D):
    g.bg(); g.chrome("Cost", 13, t, D); g.heading("What does the protection cost per month?", t)
    _cj = os.path.join(os.path.dirname(os.path.abspath(__file__)), "costs.json"); C = json.load(open(_cj)) if os.path.exists(_cj) else None
    if C is None: C = {}
    work = C.get("Subtotal: workload (servers, database, load balancer, storage)", [282.96] * 3); sec = C.get("Subtotal: security and resilience controls", [2.65, 385.29, 214.74])
    labels = ["Reference\nbaseline", "A: Full\nblueprint", "B: Optimised\nblueprint"]; mx = 700.0; base_y = 900; sc = 520 / mx
    for i in range(3):
        x = 150 + i * 340; a = appear(t, 2 + i * 3.0); hw = work[i] * sc * a; hs = sec[i] * sc * appear(t, 3.5 + i * 3.0, 1.0)
        g.rrect(x, base_y - hw, 230, hw, 6, fill=(0x4A, 0x66, 0x8C), a=0.95); g.rrect(x, base_y - hw - hs, 230, max(0, hs), 6, fill=[TEAL, AMBER, AMBER][i] if hs > 4 else TEAL)
        tot = work[i] + sec[i]; g.text(f"${tot:,.0f}", x + 115, base_y - hw - hs - 20, 40, TEXT, appear(t, 4.5 + i * 3.0), anchor="center", bold=True)
        for k, ln in enumerate(labels[i].split("\n")): g.text(ln, x + 115, base_y + 40 + k * 32, 26, BODY, a, anchor="center")
    g.rrect(1150, 290, 340, 120, 14, fill=PANEL, stroke=LINE, a=appear(t, 1.5)); g.text("workload", 1175, 340, 24, (0x8F, 0xA8, 0xC8), appear(t, 1.5)); g.text("security controls", 1175, 385, 24, AMBER, appear(t, 1.5))
    a = appear(t, 20); g.text("Optimised: same controls, smarter settings", 1150, 520, 28, TEXT, a, bold=True); g.text("26% lower total bill than the standard setup", 1150, 562, 26, GREEN, a)
    a = appear(t, 27); g.rrect(1150, 630, 680, 190, 18, fill=PANEL, stroke=CORAL, a=a); g.text("Never cut for cost", 1180, 682, 28, CORAL, a, bold=True)
    g.text("MFA · encryption · default deny", 1180, 735, 26, TEXT, a); g.text("audit logs · isolated backups", 1180, 780, 26, TEXT, a)

def s_close(g, t, D):
    g.bg(); g.chrome("Summary", 14, t, D); g.heading("Secure by design", t, size=76)
    items = [("Share", "responsibility clearly"), ("Put", "identity first"), ("Encrypt", "at rest and in transit"), ("Segment", "and deny by default"), ("Build", "from reviewed code"), ("Monitor", "practise, keep evidence")]
    for i, (a_, b_) in enumerate(items):
        a = appear(t, 2.5 + i * 2.6); x = 110 + (i % 2) * 880; y = 300 + (i // 2) * 170
        g.rrect(x, y, 830, 130, 22, fill=PANEL, stroke=[TEAL, AMBER, BLUE, GREEN, TEAL, AMBER][i], a=a, lw=4)
        w = g.text(a_, x + 36, y + 80, 44, AMBER, a, bold=True); g.text(b_, x + 36 + w + 16, y + 80, 38, TEXT, a)
    g.text("Cloud security: a design discipline, not a product.", 960, 900, 34, BODY, appear(t, 19.5), anchor="center")

SCENES = [("title", s_title), ("problem", s_problem), ("shared", s_shared), ("identity", s_identity), ("crypto", s_crypto), ("network", s_network), ("code", s_code),
          ("threats", s_threats), ("scan", s_scan), ("tests", s_tests), ("timing", s_timing), ("incident", s_incident), ("cost", s_cost), ("close", s_close)]
FN = dict(SCENES)

def durations():
    d = json.load(open(f"{ROOT}/audio/durations.json")); return {k: v + LEAD + TAIL for k, v in d.items()}

def frame(name, t, D):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H); ctx = cairo.Context(surf); ctx.set_antialias(cairo.ANTIALIAS_BEST)
    g = G(ctx); FN[name](g, t, D)
    f = clamp(t / 0.35) * clamp((D - t) / 0.35)  # fade in/out
    if f < 1: ctx.set_source_rgba(*rgb(BG, 1 - f)); ctx.paint()
    return surf

def render_scene(name, D=None):
    D = D or durations()[name]; os.makedirs(f"{ROOT}/scenes", exist_ok=True); n = int(round(D * FPS))
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
                          "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", f"{ROOT}/scenes/{name}.mp4"], stdin=subprocess.PIPE)
    for i in range(n): p.stdin.write(bytes(frame(name, i / FPS, D).get_data()))
    p.stdin.close(); p.wait(); return name

def build_audio(durs):
    sr = 24000; parts, marks, t0 = [], {}, 0.0
    for name, _ in SCENES:
        a, s = sf.read(f"{ROOT}/audio/{name}.wav"); assert s == sr
        parts += [np.zeros(int(LEAD * sr)), a, np.zeros(int(TAIL * sr))]; marks[name] = t0; t0 += durs[name]
    sf.write(f"{ROOT}/narration.wav", np.concatenate(parts), sr); return marks

def srt(marks, outpath):
    import re
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); from narration import SCENES as NS
    durs = json.load(open(f"{ROOT}/audio/durations.json")); idx, lines = 1, []
    def ts(x): h, m, s = int(x // 3600), int(x % 3600 // 60), x % 60; return f"{h:02d}:{m:02d}:{int(s):02d},{int(round((s - int(s)) * 1000)):03d}"
    for name, text in NS:
        sents = [s for s in re.split(r"(?<=[.?!])\s+", text.strip()) if s]; tot = sum(len(s) for s in sents); t = marks[name] + LEAD
        for s in sents:
            d = durs[name] * len(s) / tot; lines.append(f"{idx}\n{ts(t)} --> {ts(t + d)}\n{s}\n"); idx += 1; t += d
    open(outpath, "w").write("\n".join(lines))

if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "still":
        name, t = sys.argv[2], float(sys.argv[3]); frame(name, t, durations()[name]).write_to_png(sys.argv[4])
    elif cmd == "scene": render_scene(sys.argv[2])
    elif cmd == "all":
        durs = durations()
        with ProcessPoolExecutor(max_workers=max(1, (os.cpu_count() or 2))) as ex:
            for n in ex.map(render_scene, [n for n, _ in SCENES]): print("done", n, flush=True)
        with open(f"{ROOT}/scenes/list.txt", "w") as f:
            for n, _ in SCENES: f.write(f"file '{ROOT}/scenes/{n}.mp4'\n")
        marks = build_audio(durs)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{ROOT}/scenes/list.txt", "-c", "copy", f"{ROOT}/video_only.mp4"], check=True)
        out = os.environ.get("VIDEO_OUT", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "4_Documentary_video", "Secure_by_Design_Cloud_Security_in_Action.mp4")); os.makedirs(os.path.dirname(out), exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", f"{ROOT}/video_only.mp4", "-i", f"{ROOT}/narration.wav", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", out], check=True)
        srt(marks, out.replace(".mp4", ".srt")); print("video written", out)

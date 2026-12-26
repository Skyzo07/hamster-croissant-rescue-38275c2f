#!/usr/bin/env python3
"""Hamster vs. Croissant: The Wordless Rescue.

A tiny determined hamster hauls a giant bakery croissant across a cozy
kitchen counter toward its little round door.  Pure standard library:
a small scanline rasterizer (2x supersampling, box downscale) plus a
hand-rolled PNG encoder.  No text anywhere in the picture.
"""
import math
import os
import struct
import sys
import zlib

W = H = 1024
S = 2                      # supersampling factor
CW, CH = W * S, H * S


def C(hexstr):
    h = hexstr.lstrip('#')
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self):
        self.px = bytearray(CW * CH * 3)
        self.ox = self.oy = 0.0      # optional similarity transform for poly()
        self.k = 1.0

    def set_transform(self, ox, oy, k):
        self.ox, self.oy, self.k = ox, oy, k

    def span(self, y, x0, x1, col, alpha=1.0):
        if y < 0 or y >= CH:
            return
        x0 = max(0, int(x0)); x1 = min(CW - 1, int(x1))
        if x1 < x0:
            return
        base = (y * CW + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 0.999:
            self.px[base:base + n * 3] = bytes(col) * n
        else:
            ia = 1.0 - alpha
            r, g, b = col
            px = self.px
            for i in range(base, base + n * 3, 3):
                px[i] = int(px[i] * ia + r * alpha)
                px[i + 1] = int(px[i + 1] * ia + g * alpha)
                px[i + 2] = int(px[i + 2] * ia + b * alpha)

    def rect(self, x, y, w, h, col, alpha=1.0):
        for yy in range(int(y * S), int((y + h) * S)):
            self.span(yy, x * S, (x + w) * S - 1, col, alpha)

    def vgrad(self, x, y, w, h, top, bot):
        y0, y1 = int(y * S), int((y + h) * S)
        for yy in range(y0, y1):
            t = (yy - y0) / max(1, y1 - y0 - 1)
            self.span(yy, x * S, (x + w) * S - 1, mix(top, bot, t))

    def poly(self, pts, col, alpha=1.0, pattern=None):
        """Scanline polygon fill. pts in image coords. pattern(x,y)->col optional."""
        p = [((self.ox + x * self.k) * S, (self.oy + y * self.k) * S)
             for x, y in pts]
        ys = [q[1] for q in p]
        y_lo, y_hi = max(0, int(min(ys))), min(CH - 1, int(max(ys)))
        n = len(p)
        for yy in range(y_lo, y_hi + 1):
            yc = yy + 0.5
            xs = []
            for i in range(n):
                x1, y1 = p[i]; x2, y2 = p[(i + 1) % n]
                if (y1 <= yc < y2) or (y2 <= yc < y1):
                    xs.append(x1 + (yc - y1) * (x2 - x1) / (y2 - y1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                if pattern is None:
                    self.span(yy, xs[i], xs[i + 1], col, alpha)
                else:
                    x = int(xs[i])
                    while x <= int(xs[i + 1]):
                        self.span(yy, x, x, pattern(x / S, yy / S), alpha)
                        x += 1

    def ellipse(self, cx, cy, rx, ry, col, alpha=1.0, rot=0.0):
        pts = []
        cr, sr = math.cos(rot), math.sin(rot)
        for i in range(56):
            a = 2 * math.pi * i / 56
            ex, ey = rx * math.cos(a), ry * math.sin(a)
            pts.append((cx + ex * cr - ey * sr, cy + ex * sr + ey * cr))
        self.poly(pts, col, alpha)

    def circle(self, cx, cy, r, col, alpha=1.0):
        self.ellipse(cx, cy, r, r, col, alpha)

    def line(self, x1, y1, x2, y2, wdt, col, alpha=1.0):
        d = math.hypot(x2 - x1, y2 - y1)
        steps = max(2, int(d / (wdt * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x1 + (x2 - x1) * t, y1 + (y2 - y1) * t, wdt / 2, col, alpha)

    def curve(self, pts, wdt, col, alpha=1.0):
        """Quadratic-bezier-ish smooth path through control points (Catmull-Rom)."""
        p = [pts[0]] + list(pts) + [pts[-1]]
        out = []
        for i in range(len(p) - 3):
            p0, p1, p2, p3 = p[i], p[i + 1], p[i + 2], p[i + 3]
            for j in range(14):
                t = j / 14; t2, t3 = t * t, t * t * t
                out.append((
                    0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t +
                           (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2 +
                           (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3),
                    0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t +
                           (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2 +
                           (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)))
        out.append(pts[-1])
        for a, b in zip(out, out[1:]):
            self.line(a[0], a[1], b[0], b[1], wdt, col, alpha)

    def rrect(self, x, y, w, h, r, col, alpha=1.0):
        pts = []
        for cx, cy, a0 in ((x + w - r, y + r, -90), (x + w - r, y + h - r, 0),
                           (x + r, y + h - r, 90), (x + r, y + r, 180)):
            for i in range(9):
                a = math.radians(a0 + i * 90 / 8)
                pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.poly(pts, col, alpha)

    def downscale(self):
        out = bytearray(W * H * 3)
        px = self.px
        for y in range(H):
            r0 = (2 * y) * CW * 3
            r1 = r0 + CW * 3
            o = y * W * 3
            for x in range(W):
                i0 = r0 + x * 6
                i1 = r1 + x * 6
                out[o] = (px[i0] + px[i0 + 3] + px[i1] + px[i1 + 3]) >> 2
                out[o + 1] = (px[i0 + 1] + px[i0 + 4] + px[i1 + 1] + px[i1 + 4]) >> 2
                out[o + 2] = (px[i0 + 2] + px[i0 + 5] + px[i1 + 2] + px[i1 + 5]) >> 2
                o += 3
        return bytes(out)


# ---- palette -------------------------------------------------------------
INK = C('5b3a26')          # warm brown outline
WALL_T, WALL_B = C('f9e7c8'), C('f0d3a4')
WOOD_T, WOOD_B = C('c98d55'), C('a96f3c')
WOOD_D = C('8a5527')
RED = C('d64541'); RED_D = C('b03330')
CREAM = C('fff6e6')
GOLD = C('e8a33d'); GOLD_L = C('f6c15c'); GOLD_D = C('b96f1e')
CRUST = C('8f5216')
FUR = C('f2a65a'); FUR_L = C('ffc98a'); FUR_D = C('d9822f')
BELLY = C('fff1dc')
PINK = C('f49bb4')
BLUE = C('7ec8e3')


def checker(x, y):
    col = RED if (int(x // 34) + int(y // 34)) % 2 == 0 else CREAM
    if y > 798:                       # cloth front edge falls into shade
        col = mix(col, C('7a4c28'), min(0.35, (y - 798) / 160))
    return col


def draw(cv):
    # ---- wall ------------------------------------------------------------
    cv.vgrad(0, 0, W, 700, WALL_T, WALL_B)
    # soft morning light wash from the window
    cv.poly([(60, 90), (360, 90), (760, 700), (180, 700)], C('fff3cf'), 0.35)
    # backsplash tiles
    for ty in range(560, 700, 46):
        cv.rect(0, ty, W, 3, C('e2bd8d'), 0.7)
    for tx in range(0, W, 92):
        cv.rect(tx, 560, 3, 140, C('e2bd8d'), 0.55)

    # ---- window (top left) ----------------------------------------------
    cv.rrect(64, 58, 292, 300, 14, C('8a5a33'))
    cv.rrect(80, 74, 260, 268, 8, C('bfe6f2'))
    cv.vgrad(80, 74, 260, 268, C('a8dcf0'), C('fdf0c0'))
    cv.circle(268, 140, 52, C('ffe98a'), 0.45)
    cv.circle(268, 140, 40, C('ffd94d'))
    # hills clipped inside the glass
    cv.poly([(80, 342), (80, 306), (150, 282), (230, 304), (300, 290),
             (340, 310), (340, 342)], C('9ed08a'))
    cv.poly([(80, 342), (80, 324), (170, 306), (260, 326), (340, 316),
             (340, 342)], C('7fb96e'))
    cv.rect(204, 74, 10, 268, C('8a5a33'))
    cv.rect(80, 202, 260, 10, C('8a5a33'))
    cv.rrect(64, 58, 292, 300, 14, C('8a5a33'), 0.0)
    # checkered curtains
    for cx0 in (64, 300):
        cv.poly([(cx0, 58), (cx0 + 58, 58), (cx0 + 44, 250), (cx0 + 30, 300),
                 (cx0 + 6, 250)], CREAM, 1.0, pattern=checker)
    cv.rect(52, 48, 316, 12, C('7a4c28'))
    cv.circle(52, 54, 11, C('7a4c28')); cv.circle(368, 54, 11, C('7a4c28'))
    # window sill with a tiny plant
    cv.rect(52, 356, 316, 16, C('a96f3c'))
    cv.poly([(150, 356), (162, 322), (198, 322), (210, 356)], C('c96f4a'))
    for dx, dy, r in ((-16, -38, 20), (14, -46, 24), (34, -30, 17), (-2, -58, 19)):
        cv.circle(180 + dx, 322 + dy, r, C('5da85c'))

    # ---- shelf (top right, sparse) --------------------------------------
    cv.rect(648, 212, 320, 16, C('a96f3c'))
    cv.rect(648, 228, 320, 6, C('8a5527'))
    for jx, jw, jh, jc in ((676, 62, 92, C('f3e2c2')), (762, 52, 72, C('e8b4b8'))):
        cv.rrect(jx, 212 - jh, jw, jh, 10, jc)
        cv.rrect(jx - 3, 212 - jh - 14, jw + 6, 18, 7, C('8a5a33'))
        cv.ellipse(jx + jw / 2, 212 - jh / 2 + 8, jw * 0.3, jh * 0.26, C('ffffff'), 0.35)
    # little teapot silhouette on shelf
    cv.ellipse(892, 176, 44, 36, C('7fb3c8'))
    cv.poly([(928, 160), (958, 138), (962, 152), (934, 178)], C('7fb3c8'))
    cv.curve([(852, 156), (828, 172), (850, 198)], 11, C('6399b0'))
    cv.circle(892, 138, 10, C('6399b0'))

    # ---- wall clock (morning, no numerals) -------------------------------
    cv.circle(512, 196, 66, C('8a5a33'))
    cv.circle(512, 196, 56, CREAM)
    for i in range(12):
        a = math.radians(i * 30)
        cv.circle(512 + 46 * math.sin(a), 196 - 46 * math.cos(a),
                  4 if i % 3 else 6, C('b98a5a'))
    cv.line(512, 196, 488, 222, 9, INK)                     # hour hand ~7
    cv.line(512, 196, 540, 164, 7, INK)                     # minute hand
    cv.circle(512, 196, 8, RED)

    # ---- counter ---------------------------------------------------------
    cv.vgrad(0, 688, W, 172, C('dda96b'), WOOD_T)          # top surface
    for i, gy in enumerate(range(716, 860, 36)):            # wood grain
        cv.curve([(0, gy), (300, gy + 7), (650, gy - 6), (1024, gy + 5)],
                 3, C('bd7f42'), 0.55)
    cv.rect(0, 688, W, 8, C('f0c184'))
    cv.vgrad(0, 860, W, 164, WOOD_B, WOOD_D)                # front face
    cv.rect(0, 860, W, 10, C('7c4c20'))
    for cx0 in (70, 400, 730):                              # cabinet doors
        cv.rrect(cx0, 892, 250, 112, 10, C('9c6530'))
        cv.rrect(cx0 + 14, 904, 222, 88, 8, C('a96f3c'))
        cv.circle(cx0 + 125, 916, 9, C('e8c37a'))

    # ---- hamster's little arched door (the destination, left) -----------
    def arch(cx, top, wdt, bot):
        pts = [(cx - wdt / 2, bot), (cx - wdt / 2, top + wdt / 2)]
        for i in range(13):
            a = math.pi - math.pi * i / 12
            pts.append((cx + wdt / 2 * math.cos(a), top + wdt / 2 - wdt / 2 * math.sin(a)))
        pts.append((cx + wdt / 2, bot))
        return pts
    cv.poly(arch(104, 636, 150, 830), C('7a4c28'))          # frame
    cv.poly(arch(104, 650, 126, 830), C('a96f3c'))          # door leaf
    cv.poly(arch(104, 664, 102, 830), C('ffdf9e'))          # warm light spilling
    cv.poly(arch(104, 690, 76, 830), C('fff3cf'))
    cv.circle(146, 756, 9, C('e8c37a'))                     # knob
    cv.poly([(24, 830), (184, 830), (204, 854), (6, 854)], RED)    # welcome mat
    cv.poly([(40, 836), (168, 836), (182, 848), (26, 848)], C('f2b8a0'))

    # ---- giant mug (scale cue, right background) -------------------------
    cv.ellipse(962, 706, 58, 13, C('000000'), 0.14)
    cv.rrect(914, 556, 104, 148, 16, C('5b8fb9'))
    cv.rrect(914, 556, 104, 24, 12, C('7fb3d9'))
    cv.ellipse(966, 564, 42, 11, C('6b4226'))
    cv.circle(966, 638, 25, CREAM)
    cv.circle(966, 638, 17, C('f2b8a0'))
    for sx in (946, 974):                                   # steam curls
        cv.curve([(sx, 528), (sx - 14, 500), (sx + 12, 474), (sx - 6, 446)],
                 8, C('ffffff'), 0.65)

    # ---- checkered cloth under the croissant -----------------------------
    cloth = [(392, 742), (934, 726), (978, 834), (432, 852)]
    cv.poly([(x, y + 10) for x, y in cloth], C('000000'), 0.15)
    cv.poly(cloth, CREAM, 1.0, pattern=checker)
    cv.curve(cloth + [cloth[0]], 5, RED_D, 0.8)

    # crumb trail behind (to the right) + drag scrape
    cv.curve([(700, 828), (820, 820), (960, 826)], 7, C('b97f42'), 0.5)
    crumbs = [(806, 796, 8), (852, 808, 6), (896, 794, 9), (934, 808, 6),
              (768, 810, 5), (712, 802, 6), (958, 792, 6), (660, 812, 5)]
    for cx0, cy0, r in crumbs:
        cv.circle(cx0, cy0, r, C('d99a4e'))
        cv.circle(cx0 - r * 0.3, cy0 - r * 0.3, r * 0.45, GOLD_L)

    # contact shadows
    cv.ellipse(688, 800, 300, 34, C('6b3d14'), 0.28)
    cv.ellipse(300, 824, 118, 20, C('6b3d14'), 0.30)

    draw_croissant(cv)
    draw_rope(cv)
    # hamster drawn at 0.76 scale about its feet: tiny next to the pastry
    cv.set_transform(310 - 310 * 0.76, 822 - 822 * 0.76, 0.76)
    draw_hamster(cv)
    cv.set_transform(0, 0, 1.0)


def puff(cv, cx, cy, rx, ry, rot, shade):
    cv.ellipse(cx, cy, rx + 4, ry + 4, CRUST, 1.0, rot)              # outline
    cv.ellipse(cx, cy - 2, rx, ry, mix(GOLD, GOLD_D, shade), 1.0, rot)
    # baked shading along the lower-right of the segment
    cv.ellipse(cx + rx * 0.36, cy + ry * 0.44, rx * 0.48, ry * 0.32,
               GOLD_D, 0.42, rot)
    # glossy highlight on the crown
    cv.ellipse(cx - rx * 0.3, cy - ry * 0.46, rx * 0.4, ry * 0.26,
               mix(GOLD_L, C('ffe3a3'), 0.35), 0.8, rot)
    # segment groove: a dark crescent where this puff tucks under the next
    gx = cx - rx * 0.72
    cv.curve([(gx + rx * 0.18, cy - ry * 0.78), (gx - rx * 0.1, cy),
              (gx + rx * 0.18, cy + ry * 0.78)], 8, CRUST, 0.5)
    # two short flaky layer strokes near the crown
    for off in (0.0, 0.22):
        cv.curve([(cx - rx * (0.42 - off), cy - ry * (0.34 + off)),
                  (cx - rx * 0.05, cy - ry * (0.6 + off)),
                  (cx + rx * (0.34 - off), cy - ry * (0.44 + off))],
                 5, C('c97e26'), 0.35)


def draw_croissant(cv):
    # Crescent of overlapping puffs, fat in the middle, tips curling down.
    # Left side rides a touch higher: it is being hauled.
    # Puffs along a crescent: fat centre resting on the cloth (bottom ~790),
    # tips curling down and inward.  Drawn tips-first so the centre overlaps.
    puffs = [
        # cx, cy, rx, ry, rot, shade
        (455, 745, 42, 34, -1.0, 0.55),
        (495, 695, 64, 52, -0.75, 0.38),
        (562, 650, 88, 72, -0.45, 0.2),
        (652, 625, 108, 90, -0.15, 0.05),
        (750, 632, 104, 88, 0.12, 0.1),
        (838, 665, 84, 68, 0.4, 0.24),
        (900, 712, 58, 47, 0.65, 0.42),
        (932, 752, 34, 27, 0.9, 0.58),
    ]
    for p in puffs:
        puff(cv, *p)
    # pointed tips curling down and inward, classic croissant horns
    cv.poly([(428, 800), (412, 738), (458, 712), (482, 756), (458, 792)],
            mix(GOLD, GOLD_D, 0.5))
    cv.curve([(428, 800), (418, 758), (438, 726)], 6, CRUST)
    cv.poly([(956, 802), (962, 742), (922, 720), (902, 760), (928, 796)],
            mix(GOLD, GOLD_D, 0.55))
    cv.curve([(956, 802), (958, 762), (942, 734)], 6, CRUST)
    # melting butter pat sliding on the summit
    cv.poly([(618, 546), (670, 536), (677, 560), (625, 572)], C('f7d154'))
    cv.poly([(625, 572), (677, 560), (677, 571), (625, 583)], C('eab543'))
    cv.curve([(638, 578), (632, 604), (646, 622)], 12, C('f7d154'), 0.95)
    cv.ellipse(647, 550, 22, 7, C('fff0b3'), 0.9, -0.12)
    # tiny rescue flag planted on the summit
    cv.line(758, 560, 758, 468, 7, C('7a4c28'))
    cv.poly([(758, 468), (830, 484), (758, 508)], RED)
    cv.circle(758, 464, 9, C('e8c37a'))


def draw_rope(cv):
    # harness loop cinched around the croissant's left segment
    cv.curve([(502, 650), (458, 688), (460, 742), (498, 768)], 15, C('8a5a2b'))
    cv.curve([(502, 650), (458, 688), (460, 742), (498, 768)], 7, C('c99a5b'))
    cv.circle(470, 680, 16, C('a9743f'))                    # knot
    cv.circle(470, 680, 9, C('c99a5b'))
    # one taut tow rope from the knot to the hamster's gripping paws
    cv.curve([(470, 682), (436, 690), (398, 694)], 14, C('8a5a2b'))
    cv.curve([(470, 680), (436, 688), (398, 692)], 6, C('c99a5b'))


def draw_hamster(cv):
    # red cape streaming behind (rescue mission!)
    cv.poly([(268, 606), (168, 640), (140, 716), (196, 724), (238, 760),
             (282, 712)], RED)
    cv.poly([(268, 606), (196, 648), (196, 724), (238, 760), (282, 712)],
            RED_D, 0.55)
    # tail
    cv.circle(238, 764, 17, FUR_L)
    # back leg braced, digging in
    cv.line(282, 764, 232, 806, 34, FUR_D)
    cv.ellipse(222, 812, 30, 14, FUR)
    for tx in (200, 216, 232):
        cv.circle(tx, 820, 8, PINK)
    # body leaning back against the load
    cv.ellipse(312, 700, 88, 104, INK, 1.0, -0.42)
    cv.ellipse(310, 696, 82, 98, FUR, 1.0, -0.42)
    cv.ellipse(330, 722, 52, 72, BELLY, 1.0, -0.42)
    # front leg planted forward
    cv.line(348, 768, 392, 806, 34, FUR)
    cv.ellipse(402, 812, 31, 14, FUR_L)
    for tx in (420, 434):
        cv.circle(tx, 820, 8, PINK)
    # dust puffs kicked up at the feet
    for dx, dy, r in ((196, 800, 16), (172, 786, 12), (428, 798, 13)):
        cv.circle(dx, dy, r, C('e8cf9f'), 0.8)
    # arms stretched forward gripping the rope
    cv.line(356, 668, 406, 662, 30, FUR)
    cv.line(348, 700, 402, 686, 30, FUR_D)
    cv.circle(410, 660, 19, FUR_L)
    cv.circle(406, 688, 19, FUR_L)
    for fx, fy in ((422, 650), (426, 664), (418, 680), (420, 694)):
        cv.circle(fx, fy, 7, PINK)
    # head
    cv.circle(292, 562, 80, INK)
    cv.circle(292, 558, 75, FUR)
    # ears
    for ex, ey in ((232, 500), (344, 492)):
        cv.circle(ex, ey, 30, INK)
        cv.circle(ex, ey, 26, FUR_D)
        cv.circle(ex, ey + 2, 15, PINK)
    # puffy cheeks + muzzle
    cv.ellipse(338, 592, 48, 38, BELLY)
    cv.ellipse(268, 600, 40, 32, FUR_L)
    cv.ellipse(372, 578, 24, 18, BELLY)
    cv.ellipse(388, 570, 11, 8, C('e56b8c'))                  # nose
    # gritted teeth
    cv.rrect(356, 592, 30, 20, 6, C('ffffff'))
    cv.line(371, 593, 371, 611, 3, C('d9c8b8'))
    cv.curve([(350, 590), (370, 600), (392, 590)], 5, INK)
    # squeezed-shut determined eyes + angled brows
    cv.curve([(300, 540), (322, 552), (344, 540)], 8, INK)
    cv.curve([(238, 536), (254, 546), (270, 536)], 7, INK)
    cv.line(296, 514, 348, 530, 10, C('a35a1e'))
    cv.line(232, 512, 272, 524, 9, C('a35a1e'))
    # blush of effort
    cv.ellipse(262, 578, 20, 12, PINK, 0.55)
    # whiskers swept back
    for wy, bend in ((566, -6), (582, 2), (598, 10)):
        cv.curve([(372, wy), (338, wy + bend), (306, wy + bend * 2)],
                 3, C('c98d5f'), 0.9)
    # red headband with fluttering tails
    cv.curve([(222, 528), (262, 496), (330, 492), (366, 520)], 26, RED)
    cv.curve([(222, 528), (262, 496), (330, 492), (366, 520)], 10, C('e86a64'))
    cv.circle(224, 530, 15, RED_D)
    cv.poly([(218, 538), (150, 560), (158, 584), (222, 566)], RED)
    cv.poly([(220, 560), (166, 606), (186, 622), (228, 584)], RED_D)
    # sweat drops flying
    for dx, dy, r, tilt in ((196, 478, 13, -0.5), (398, 486, 12, 0.5),
                            (168, 540, 11, -0.7), (428, 552, 10, 0.7),
                            (300, 440, 11, 0.0)):
        pts = []
        for i in range(20):
            a = 2 * math.pi * i / 20
            rr = r * (1 + 0.55 * math.cos(a))
            pts.append((dx + rr * math.sin(a) + tilt * rr * math.cos(a),
                        dy - rr * math.cos(a)))
        cv.poly(pts, BLUE)
        cv.circle(dx - r * 0.3, dy + r * 0.2, r * 0.32, C('ffffff'), 0.85)
    # (strain is told by the lean, sweat and gritted teeth alone)


def write_png(path, raw):
    def chunk(tag, data):
        c = struct.pack('>I', len(data)) + tag + data
        return c + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    stride = W * 3
    scan = b''.join(b'\x00' + raw[y * stride:(y + 1) * stride] for y in range(H))
    png = (b'\x89PNG\r\n\x1a\n'
           + chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(scan, 9))
           + chunk(b'IEND', b''))
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    with open(path, 'wb') as f:
        f.write(png)
    return len(png)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else '/output/entry.png'
    cv = Canvas()
    draw(cv)
    n = write_png(out, cv.downscale())
    print(f'wrote {out} ({n} bytes)')


if __name__ == '__main__':
    main()

"""Generate 24x24 spider frames (same format as squirrel_pet.h), a preview PNG and C bytes."""
import sys
from PIL import Image, ImageDraw

W = H = 24
OUT = sys.argv[1]


class F:
    def __init__(self):
        self.p = [[0] * W for _ in range(H)]

    def set(self, x, y, v=1):
        if 0 <= x < W and 0 <= y < H:
            self.p[y][x] = v

    def line(self, x0, y0, x1, y1, v=1):
        dx, dy = abs(x1 - x0), -abs(y1 - y0)
        sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
        err = dx + dy
        while True:
            self.set(x0, y0, v)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 >= dy:
                err += dy
                x0 += sx
            if e2 <= dx:
                err += dx
                y0 += sy

    def poly(self, pts, mirror=False):
        for (a, b), (c, d) in zip(pts, pts[1:]):
            self.line(a, b, c, d)
            if mirror:
                self.line(W - 1 - a, b, W - 1 - c, d)

    def rect(self, x0, y0, x1, y1, v=1):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self.set(x, y, v)


# ---- body: chunky block with clipped corners, cols 7..16 ----
def body(f, top, h=7):
    f.rect(7, top, 16, top + h - 1)
    for x, y in ((7, top), (16, top), (7, top + h - 1), (16, top + h - 1)):
        f.set(x, y, 0)


def eyes(f, top, kind="open"):
    # eyes sit right of centre so the spider "faces" right (flip = faces left)
    if kind == "open":
        f.rect(11, top + 2, 11, top + 3, 0); f.rect(14, top + 2, 14, top + 3, 0)
    elif kind == "blink":
        f.rect(10, top + 3, 11, top + 3, 0); f.rect(14, top + 3, 15, top + 3, 0)
    elif kind == "wide":
        f.rect(10, top + 1, 11, top + 3, 0); f.rect(14, top + 1, 15, top + 3, 0)
    elif kind == "sleep":
        f.rect(10, top + 3, 11, top + 3, 0); f.rect(14, top + 3, 15, top + 3, 0)
    elif kind == "yawn":
        f.rect(10, top + 2, 11, top + 2, 0); f.rect(14, top + 2, 15, top + 2, 0)
        f.rect(12, top + 4, 13, top + 5, 0)  # open mouth


# ---- legs (left side; mirrored for the right) ----
# each leg: body attach -> knee -> foot
STAND = [  # legs fanned out, tips down
    [(6, 13), (4, 11), (2, 11), (0, 14)],
    [(6, 15), (3, 14), (1, 17), (0, 19)],
    [(6, 17), (4, 18), (2, 21), (1, 23)],
    [(7, 19), (5, 21), (4, 23)],
]
STAND_B = [  # alternate gait / fidget
    [(6, 13), (4, 10), (2, 10), (0, 13)],
    [(6, 15), (3, 15), (1, 18), (1, 20)],
    [(6, 17), (4, 17), (2, 20), (2, 23)],
    [(7, 19), (6, 21), (5, 23)],
]
CROUCH = [  # body low, legs bent
    [(6, 16), (4, 14), (2, 14), (0, 17)],
    [(6, 18), (3, 17), (1, 20), (0, 22)],
    [(6, 20), (4, 21), (2, 23)],
    [(7, 22), (5, 23)],
]
AIR = [  # legs splayed out
    [(6, 13), (2, 9), (0, 7)],
    [(6, 15), (2, 13), (0, 13)],
    [(6, 17), (2, 18), (0, 20)],
    [(7, 19), (4, 22), (3, 23)],
]
TUCK = [  # sleeping: legs folded under the body
    [(6, 18), (4, 17), (3, 20), (4, 23)],
    [(7, 22), (6, 23)],
]


def legs(f, pose_l, pose_r=None):
    for leg in pose_l:
        f.poly(leg)
    for leg in (pose_r or pose_l):
        f.poly([(W - 1 - x, y) for x, y in leg])


def frame(btop, eye, pose_l, pose_r=None, extra=None, bh=7):
    f = F()
    legs(f, pose_l, pose_r)
    body(f, btop, bh)
    eyes(f, btop, eye)
    if extra:
        extra(f)
    return f


def wave(f):  # front-right leg raised, waving
    f.poly([(W - 1 - x, y) for x, y in [(6, 13), (3, 10), (1, 13), (0, 23)]])  # erase below
    for x, y in [(17, 13), (20, 10), (22, 13), (23, 23)]:
        pass


def wave_leg(up):
    def _f(f):
        # erase standing front-right leg, draw a raised one
        g = F(); g.poly([(W - 1 - x, y) for x, y in STAND[0]])
        for y in range(H):
            for x in range(17, W):
                if g.p[y][x]:
                    f.set(x, y, 0)
        if up:
            f.poly([(17, 13), (19, 11), (21, 8), (22, 5)])
        else:
            f.poly([(17, 13), (19, 10), (22, 9)])
    return _f


def zz(big):
    def _f(f):
        # tiny "z" (3x3) above the right side, a second one when big
        for x, y in [(18, 5), (19, 5), (20, 5), (21, 5), (20, 6), (19, 7), (18, 8), (19, 8), (20, 8), (21, 8)]:
            f.set(x, y)
        if big:
            for x, y in [(20, 0), (21, 0), (22, 0), (23, 0), (22, 1), (21, 2), (20, 3), (21, 3), (22, 3), (23, 3)]:
                f.set(x, y)
    return _f


BT = 12  # body top when standing
frames = [
    ("idle",    frame(BT, "open", STAND)),
    ("blink",   frame(BT, "blink", STAND)),
    ("nibble",  frame(BT, "open", STAND, extra=wave_leg(True))),    # waves a leg
    ("flick",   frame(BT, "open", STAND_B)),                        # fidgets its legs
    ("crouch",  frame(15, "open", CROUCH)),
    ("air",     frame(BT, "wide", AIR)),
    ("run_a",   frame(BT, "open", STAND, STAND_B)),
    ("run_b",   frame(BT, "open", STAND_B, STAND)),
    ("yawn",    frame(BT, "yawn", STAND)),
    ("curl",    frame(16, "blink", TUCK)),
    ("sleep_a", frame(16, "sleep", TUCK, extra=zz(False))),
    ("sleep_b", frame(17, "sleep", TUCK, extra=zz(True), bh=6)),   # breathing: body sinks a bit
    ("wake",    frame(BT, "wide", STAND)),
]


def to_bytes(f):
    out = []
    for page in range(3):
        for x in range(W):
            b = 0
            for bit in range(8):
                if f.p[page * 8 + bit][x]:
                    b |= 1 << bit
            out.append(b)
    return out


# preview: 1x pixel art at 8x, plus the on-screen 4/3 nearest-neighbour version
S = 8
img = Image.new("RGB", (len(frames) * (W * S + 16) + 16, 2 * (32 * S + 40) + 20), (10, 12, 18))
d = ImageDraw.Draw(img)
for i, (name, f) in enumerate(frames):
    ox = 16 + i * (W * S + 16)
    d.text((ox, 4), name, fill=(200, 200, 200))
    for y in range(H):
        for x in range(W):
            if f.p[y][x]:
                d.rectangle([ox + x * S, 20 + y * S, ox + x * S + S - 2, 20 + y * S + S - 2], fill=(120, 210, 240))
    # scaled 4/3 (as the firmware draws it), with the ground line, 6 px per dot
    oy = 20 + 24 * S + 30
    T = 6
    for dy in range(43):
        sy = (dy * 3) >> 2
        for dx in range(32):
            sx = (dx * 3) >> 2
            on = False
            if sy == 31:
                on = 1 <= sx <= 22
            elif 7 <= sy < 31:
                on = f.p[sy - 7][sx]
            if on:
                d.rectangle([ox + dx * T, oy + dy * T, ox + dx * T + T - 2, oy + dy * T + T - 2], fill=(240, 240, 240))
img.save(OUT + "/spider_frames.png")

with open(OUT + "/frames.inc", "w") as fh:
    for name, f in frames:
        b = to_bytes(f)
        fh.write(f"    {{ // {name}\n")
        for r in range(0, len(b), 12):
            fh.write("        " + ", ".join(f"0x{v:02X}" for v in b[r:r + 12]) + ("," if r + 12 < len(b) else "") + "\n")
        fh.write("    },\n")
print("ok", len(frames))

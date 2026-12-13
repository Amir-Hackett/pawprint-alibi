"""The Pawprint Alibi: a cat acting innocent beside its own muddy trail.

Draws one 1024x1024 picture with a tiny scanline rasteriser (3x supersampled)
and writes it as a PNG using only the standard library.
"""
import math
import os
import struct
import zlib

W = H = 1024
SS = 3
BW, BH = W * SS, H * SS

# ---------------------------------------------------------------- palette
PALETTE = []
_PI = {}


def col(hexstr):
    """Return the palette index for a colour, adding it if new."""
    if hexstr not in _PI:
        _PI[hexstr] = len(PALETTE)
        h = hexstr.lstrip('#')
        PALETTE.append((int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)))
    return _PI[hexstr]


WALL = col('#7fb5b0')
SKIRT = col('#e8eee4')
FLOOR = col('#f4e4c4')
FLOOR_SH = col('#e2cca2')
MUD = col('#4a2c1c')
TERRA = col('#d46a3c')
TERRA_D = col('#a94a26')
TERRA_L = col('#e8905e')
POT_IN = col('#2c190f')
LEAF = col('#5fa045')
ORANGE = col('#f2973a')
ORANGE_SH = col('#e07f2c')
CREAM_SH = col('#f1d9b4')
STRIPE = col('#cf6a22')
CREAM = col('#fff1d8')
PINK = col('#f3a3a6')
NOSE = col('#e2707e')
IRIS = col('#8cc63f')
RING = col('#3a2a1e')
PUPIL = col('#1b1410')
WHITE = col('#ffffff')
LINE = col('#5a3a28')

canvas = bytearray([WALL]) * (BW * BH)
SHIFT = [0.0, 0.0]   # translation applied to everything drawn


# ---------------------------------------------------------------- rasteriser
def fill(points, c, only=None):
    """Fill a polygon (1024-space points) with palette index c, even-odd rule.

    With only=(i, j, ...), recolour just pixels that already hold those indices
    (shading that stays inside a shape)."""
    sx, sy0 = SHIFT
    pts = [((x + sx) * SS, (y + sy0) * SS) for x, y in points]
    edges = []
    n = len(pts)
    ymin_all, ymax_all = 1e9, -1e9
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        if y0 == y1:
            continue
        if y0 > y1:
            x0, y0, x1, y1 = x1, y1, x0, y0
        edges.append((y0, y1, x0, (x1 - x0) / (y1 - y0)))
        ymin_all = min(ymin_all, y0)
        ymax_all = max(ymax_all, y1)
    if not edges:
        return
    edges.sort()
    r0 = max(0, int(math.ceil(ymin_all - 0.5)))
    r1 = min(BH - 1, int(math.floor(ymax_all - 0.5)))
    cb = bytes([c])
    table = None
    if only is not None:
        if isinstance(only, int):
            only = {only: c}
        t = bytearray(range(256))
        for src, dst in only.items():
            t[src] = dst
        table = bytes(t)
    for row in range(r0, r1 + 1):
        sy = row + 0.5
        xs = []
        for y0, y1, x0, k in edges:
            if y0 > sy:
                break
            if sy < y1:
                xs.append(x0 + (sy - y0) * k)
        if len(xs) < 2:
            continue
        xs.sort()
        base = row * BW
        for j in range(0, len(xs) - 1, 2):
            a = int(math.ceil(xs[j] - 0.5))
            b = int(math.ceil(xs[j + 1] - 0.5))
            if a < 0:
                a = 0
            if b > BW:
                b = BW
            if b > a:
                if table is None:
                    canvas[base + a:base + b] = cb * (b - a)
                else:
                    canvas[base + a:base + b] = canvas[base + a:base + b].translate(table)


def rect(x0, y0, x1, y1, c):
    fill([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], c)


def ellipse_pts(cx, cy, rx, ry, rot=0.0, n=None):
    if n is None:
        n = max(20, int((rx + ry) * 0.9))
    cr, sr = math.cos(rot), math.sin(rot)
    out = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x, y = rx * math.cos(t), ry * math.sin(t)
        out.append((cx + x * cr - y * sr, cy + x * sr + y * cr))
    return out


def ellipse(cx, cy, rx, ry, c, rot=0.0):
    fill(ellipse_pts(cx, cy, rx, ry, rot), c)


def bez(p0, p1, p2, p3, n=24):
    out = []
    for i in range(n):
        t = i / n
        u = 1 - t
        out.append((u * u * u * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t * t * t * p3[0],
                    u * u * u * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t * t * t * p3[1]))
    return out


def path(start, segs, n=24):
    """Closed shape from cubic segments: segs = [(c1, c2, end), ...]."""
    pts = []
    cur = start
    for c1, c2, end in segs:
        pts += bez(cur, c1, c2, end, n)
        cur = end
    return pts


def stroke(pts, width, c, cap=True):
    """Thick polyline drawn as quads with round joints."""
    r = width / 2
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy) or 1
        nx, ny = -dy / L * r, dx / L * r
        fill([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny), (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], c)
    joints = pts if cap else pts[1:-1]
    for x, y in joints:
        ellipse(x, y, r, r, c)


def rotate(pts, ang, ox, oy):
    ca, sa = math.cos(ang), math.sin(ang)
    return [(ox + (x - ox) * ca - (y - oy) * sa, oy + (x - ox) * sa + (y - oy) * ca) for x, y in pts]


# ---------------------------------------------------------------- scene
def background():
    rect(0, 0, W, 530, WALL)
    rect(0, 530, W, 548, SKIRT)
    rect(0, 548, W, H, FLOOR)


def pawprint(x, y, ang, c, s=1.0):
    """A print with toes pointing along ang, squashed for the floor."""
    def place(lx, ly, rx, ry):
        ca, sa = math.cos(ang), math.sin(ang)
        px = lx * ca - ly * sa
        py = lx * sa + ly * ca
        pts = ellipse_pts(px, py, rx, ry, ang, 28)
        return [(x + s * u, y + s * v * 0.8) for u, v in pts]
    fill(place(0, 0, 20, 25), c)                 # main pad
    for deg in (-52, -18, 18, 52):
        t = math.radians(deg)
        fill(place(35 * math.cos(t), 35 * math.sin(t), 10.5, 9.5), c)   # toes in an arc


def pot():
    ellipse(205, 826, 175, 24, FLOOR_SH)
    # tapered body lying on its side, mouth to the right
    body = [(92, 652), (268, 612), (268, 818), (92, 782)]
    fill(body, TERRA)
    ellipse(92, 717, 26, 65, TERRA_D)
    fill([(110, 658), (262, 624), (262, 650), (110, 680)], TERRA_L)   # light on top
    # rim band
    ellipse(248, 716, 36, 116, TERRA_D)
    fill([(248, 600), (300, 598), (300, 834), (248, 832)], TERRA_D)
    fill([(250, 604), (298, 602), (298, 618), (252, 620)], TERRA)        # rim highlight
    ellipse(300, 716, 40, 118, TERRA)
    ellipse(304, 716, 28, 100, POT_IN)


def soil():
    blob = path((296, 690), [
        ((330, 700), (352, 740), (390, 762)),
        ((430, 780), (468, 800), (470, 826)),
        ((470, 846), (380, 848), (300, 842)),
        ((280, 820), (282, 760), (296, 690)),
    ])
    fill(blob, MUD)
    for cx, cy, r in ((488, 832, 7), (462, 808, 5), (410, 852, 6)):
        ellipse(cx, cy, r, r * 0.8, MUD)
    # little sprig lying in the soil
    stroke(bez((352, 790), (380, 770), (410, 742), (440, 728), 10) + [(440, 728)], 6, LEAF)
    ellipse(402, 742, 22, 10, LEAF, -0.9)
    ellipse(430, 716, 20, 9, LEAF, -0.3)
    ellipse(446, 742, 20, 9, LEAF, 0.6)


def trail():
    """Prints spaced evenly along a gentle curve from the soil to the cat's paws."""
    curve = bez((468, 796), (480, 905), (560, 975), (652, 972), 200) + [(652, 972)]
    acc = [0.0]
    for p, q in zip(curve, curve[1:]):
        acc.append(acc[-1] + math.hypot(q[0] - p[0], q[1] - p[1]))
    total = acc[-1]
    count = 4
    for i in range(count):
        d = 24 + (total - 24) * i / (count - 1)
        j = next(k for k in range(len(acc)) if acc[k] >= d)
        j = min(max(j, 1), len(curve) - 1)
        (x0, y0), (x1, y1) = curve[j - 1], curve[j]
        a = math.atan2(y1 - y0, x1 - x0) - 0.5   # toes lean up a little, the way a paw icon reads
        off = 10 if i % 2 else -10
        pawprint(x1 - math.sin(a) * off, y1 + math.cos(a) * off, a, MUD, 0.9)


def cat_shadow():
    ellipse(762, 948, 215, 30, FLOOR_SH)


def cat():
    cx = 760
    # tail wrapped round the right side
    tail = bez((880, 860), (960, 880), (960, 950), (880, 948), 16) + bez((880, 948), (850, 946), (835, 940), (832, 925), 8)
    stroke(tail + [(832, 925)], 46, ORANGE)
    # body
    body = path((cx, 470), [
        ((850, 470), (930, 700), (928, 860)),
        ((926, 920), (880, 935), (cx, 935)),
        ((640, 935), (594, 920), (592, 860)),
        ((590, 700), (670, 470), (cx, 470)),
    ])
    fill(body, ORANGE)
    # haunch stripes
    stroke(bez((900, 760), (880, 790), (875, 820), (880, 850), 10), 14, STRIPE)
    stroke(bez((620, 760), (640, 790), (645, 820), (640, 850), 10), 14, STRIPE)
    # chest bib
    bib = path((cx, 500), [
        ((830, 520), (840, 700), (812, 860)),
        ((790, 880), (730, 880), (708, 860)),
        ((680, 700), (690, 520), (cx, 500)),
    ])
    fill(bib, CREAM)
    # front legs: a darker edge, then the leg, then a paw that sits forward
    def leg(lx, grow):
        return path((lx - 30 - grow, 690), [
            ((lx - 30 - grow, 668 - grow), (lx + 30 + grow, 668 - grow), (lx + 30 + grow, 690)),
            ((lx + 32 + grow, 800), (lx + 34 + grow, 900), (lx + 34 + grow, 930)),
            ((lx + 10, 930), (lx - 10, 930), (lx - 34 - grow, 930)),
            ((lx - 34 - grow, 900), (lx - 32 - grow, 800), (lx - 30 - grow, 690))])
    for lx in (714, 806):
        fill(leg(lx, 5), STRIPE)
        fill(leg(lx, 0), ORANGE)
    # fluffy chest ruff over the tops of the legs, so they grow out of the body
    fill(path((cx, 520), [((836, 530), (868, 640), (816, 736)),
                          ((790, 762), (776, 744), (760, 762)),
                          ((744, 744), (730, 762), (704, 736)),
                          ((652, 640), (684, 530), (cx, 520))]), CREAM)
    # light from the upper left: shade the right flank and the neck under the head
    shade = {ORANGE: ORANGE_SH, CREAM: CREAM_SH}
    fill(ellipse_pts(1000, 760, 200, 380), ORANGE_SH, shade)
    fill(ellipse_pts(cx, 522, 160, 44), ORANGE_SH, shade)
    # the punchline: both front paws dipped in mud, with a ragged sock line
    for lx in (714, 806):
        top = [(lx - 35, 868), (lx - 25, 880), (lx - 15, 864), (lx - 4, 882), (lx + 7, 865),
               (lx + 18, 881), (lx + 28, 864), (lx + 35, 872)]
        fill(top + [(lx + 39, 935), (lx - 39, 935)], MUD)
        ellipse(lx, 938, 46, 24, MUD)
        for t in (-18, 0, 18):
            stroke([(lx + t, 948), (lx + t * 1.15, 960)], 3, LINE)
    for dx, dy, r in ((-50, 962, 6), (58, 960, 5), (-4, 972, 4)):
        ellipse(760 + dx, dy, r, r * 0.7, MUD)

    # head (cocked a touch, chin up)
    head_parts = []
    tilt = -0.07
    ox, oy = cx, 460

    def H_(pts, c):
        head_parts.append((rotate(pts, tilt, ox, oy), c))

    H_([(614, 330), (636, 168), (728, 258)], ORANGE)
    H_([(906, 330), (884, 168), (792, 258)], ORANGE)
    H_([(638, 296), (648, 205), (702, 262)], PINK)
    H_([(882, 296), (872, 205), (818, 262)], PINK)
    H_(ellipse_pts(cx, 372, 168, 146), ORANGE)
    H_(ellipse_pts(cx, 420, 180, 104), ORANGE)
    # forehead stripes
    for dx, h in ((-34, 62), (0, 74), (34, 62)):
        H_([(cx + dx - 10, 232), (cx + dx + 10, 232), (cx + dx, 232 + h)], STRIPE)
    # cheeks / muzzle
    H_(ellipse_pts(732, 452, 46, 34), CREAM)
    H_(ellipse_pts(788, 452, 46, 34), CREAM)
    H_(ellipse_pts(652, 440, 26, 15), PINK)
    H_(ellipse_pts(868, 440, 26, 15), PINK)
    # eyes
    for ex in (692, 828):
        H_(ellipse_pts(ex, 372, 58, 62), RING)
        H_(ellipse_pts(ex, 372, 52, 56), IRIS)
        H_(ellipse_pts(ex, 368, 36, 46), PUPIL)
        H_(ellipse_pts(ex - 15, 349, 15, 16), WHITE)
        H_(ellipse_pts(ex + 16, 392, 7, 7), WHITE)
    # nose and mouth
    H_([(744, 422), (776, 422), (760, 440)], NOSE)
    # raised, innocent brows
    for ex, s in ((692, -1), (828, 1)):
        brow = bez((ex - s * 34, 292), (ex - s * 12, 276), (ex + s * 12, 276), (ex + s * 34, 286), 10)
        brow += bez((ex + s * 34, 292), (ex + s * 12, 284), (ex - s * 12, 284), (ex - s * 34, 300), 10)
        H_(brow, STRIPE)
    for pts, c in head_parts:
        fill(pts, c)
    fill(rotate(ellipse_pts(1050, 370, 222, 280), tilt, ox, oy), ORANGE_SH, {ORANGE: ORANGE_SH})
    mouth = rotate(bez((760, 440), (760, 456), (742, 466), (730, 456), 8) + [(730, 456)], tilt, ox, oy)
    stroke(mouth, 5, LINE)
    mouth = rotate(bez((760, 440), (760, 456), (778, 466), (790, 456), 8) + [(790, 456)], tilt, ox, oy)
    stroke(mouth, 5, LINE)
    for side in (-1, 1):
        for dy, sl in ((-10, -0.12), (8, 0.02), (26, 0.16)):
            p0 = (cx + side * 96, 452 + dy)
            p1 = (cx + side * 220, 452 + dy + sl * 124)
            stroke(rotate([p0, p1], tilt, ox, oy), 4, LINE)


# ---------------------------------------------------------------- output
def downsample():
    rows = []
    cache = {}
    pal = PALETTE
    n = SS * SS
    for oy in range(H):
        base = oy * SS * BW
        r0 = canvas[base:base + BW]
        r1 = canvas[base + BW:base + 2 * BW]
        r2 = canvas[base + 2 * BW:base + 3 * BW]
        out = bytearray(b'\x00')
        if r0 == r1 == r2 and r0.count(r0[0]) == BW:
            out += bytes(pal[r0[0]]) * W
            rows.append(bytes(out))
            continue
        for i in range(0, BW, SS):
            key = bytes(r0[i:i + 3] + r1[i:i + 3] + r2[i:i + 3])
            v = cache.get(key)
            if v is None:
                r = g = b = 0
                for k in key:
                    pr, pg, pb = pal[k]
                    r += pr
                    g += pg
                    b += pb
                v = bytes(((r + n // 2) // n, (g + n // 2) // n, (b + n // 2) // n))
                cache[key] = v
            out += v
        rows.append(bytes(out))
    return b''.join(rows)


def write_png(path_, raw):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data) & 0xffffffff)
    png = b'\x89PNG\r\n\x1a\n'
    png += chunk(b'IHDR', struct.pack('>IIBBBBB', W, H, 8, 2, 0, 0, 0))
    png += chunk(b'IDAT', zlib.compress(raw, 9))
    png += chunk(b'IEND', b'')
    with open(path_, 'wb') as f:
        f.write(png)


def main():
    background()
    SHIFT[:] = [-25.0, -55.0]
    pot()
    soil()
    SHIFT[:] = [0.0, 0.0]
    cat_shadow()
    trail()
    cat()
    out_dir = os.environ.get('MAKEFUN_OUTPUT_DIR') or '/output'
    os.makedirs(out_dir, exist_ok=True)
    write_png(os.path.join(out_dir, 'entry.png'), downsample())


if __name__ == '__main__':
    main()

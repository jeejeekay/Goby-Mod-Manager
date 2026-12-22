"""Reading and writing PNGs, and making shine frames from a sprite. Standard library only."""
import colorsys
import struct
import zlib

SIG = b"\x89PNG\r\n\x1a\n"


class BadPng(Exception):
    pass


def chunks(data):
    if data[:8] != SIG:
        raise BadPng("not a PNG")
    pos = 8
    while pos + 8 <= len(data):
        n, kind = struct.unpack(">I4s", data[pos:pos + 8])
        body = data[pos + 8:pos + 8 + n]
        if len(body) != n or pos + 12 + n > len(data):
            raise BadPng("cut short")
        yield kind, body
        pos += 12 + n
        if kind == b"IEND":
            return
    raise BadPng("cut short")


def complete(data):
    """False while an editor is still writing the file."""
    try:
        for _ in chunks(data):
            pass
        return True
    except BadPng:
        return False


def decode(data):
    """(width, height, list of (r, g, b, a))"""
    head, plte, trns, idat = None, b"", None, []
    for kind, body in chunks(data):
        if kind == b"IHDR":
            head = struct.unpack(">IIBBBBB", body)
        elif kind == b"PLTE":
            plte = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat.append(body)
    if not head:
        raise BadPng("no header")
    w, h, depth, ctype, _, _, interlace = head
    if interlace:
        raise BadPng("interlaced PNGs aren't supported")
    chans = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(b"".join(idat))
    stride = (w * chans * depth + 7) // 8
    bpp = max(1, chans * depth // 8)
    prev, out, pos = bytearray(stride), [], 0
    for _ in range(h):
        f, line = raw[pos], bytearray(raw[pos + 1:pos + 1 + stride])
        pos += 1 + stride
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b = prev[i]
            if f == 1:
                line[i] = (line[i] + a) & 255
            elif f == 2:
                line[i] = (line[i] + b) & 255
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 255
            elif f == 4:
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 255
        prev = line
        if depth == 8:
            vals = line
        elif depth == 16:
            vals = line[0::2]
        else:
            mask = (1 << depth) - 1
            vals = [(line[i * depth // 8] >> (8 - depth - (i * depth) % 8)) & mask for i in range(w * chans)]
        scale = 1 if depth >= 8 or ctype == 3 else 255 // ((1 << depth) - 1)
        for x in range(w):
            v = vals[x * chans:x * chans + chans]
            if ctype == 3:
                i = v[0]
                out.append((plte[i * 3], plte[i * 3 + 1], plte[i * 3 + 2], trns[i] if trns and i < len(trns) else 255))
            elif ctype == 6:
                out.append(tuple(v))
            elif ctype == 2:
                key = trns and depth == 8 and tuple(v) == (trns[1], trns[3], trns[5])
                out.append((v[0], v[1], v[2], 0 if key else 255))
            elif ctype == 4:
                out.append((v[0], v[0], v[0], v[1]))
            else:
                key = trns and depth <= 8 and v[0] == trns[1]
                g = v[0] * scale
                out.append((g, g, g, 0 if key else 255))
    return w, h, out


def encode(w, h, px):
    raw = bytearray()
    for y in range(h):
        raw.append(0)
        for p in px[y * w:(y + 1) * w]:
            raw.extend(p)

    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xffffffff)
    return (SIG + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def same_picture(a, b):
    """True if two PNG files show the same pixels (the colour of fully transparent ones doesn't count)."""
    if a == b:
        return True
    try:
        (w, h, p), (w2, h2, q) = decode(a), decode(b)
    except (BadPng, zlib.error, IndexError, KeyError):
        return False
    return (w, h) == (w2, h2) and all(x == y or (x[3] == 0 and y[3] == 0) for x, y in zip(p, q))


def shine(data, rule):
    """{frame number: PNG bytes}: a band of light crossing the brighter part of a sprite.

    rule: frames, overlay (True: only the band, on nothing; False: the sprite with the band on it),
    direction ("down": from the top left; "up": from the bottom left), cut (percent of the pixels that are too dark
    to shine), widths [core, middle, edge], start and extra (where the band starts and how far it runs past the
    sprite), steps, empty_last, colors [core, middle, edge], skip_hue [from, to] (e.g. wooden handles).
    """
    w, h, px = decode(data)
    n = int(rule.get("frames", 8))
    overlay = bool(rule.get("overlay"))
    up = rule.get("direction", "down") == "up"
    core, mid, edge = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
                       for c in rule.get("colors", ["#ffffff", "#ffffff", "#ffffff"])]
    wc, wm, we = rule.get("widths", [0.6, 1.6, 2.4])
    skip = rule.get("skip_hue")
    lit = []
    for i, (r, g, b, a) in enumerate(px):
        if a == 0:
            continue
        if skip:
            hue, light, sat = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            if skip[0] <= hue * 360 <= skip[1] and sat > 0.2 and light < 0.6:
                continue
        lit.append((i % w, i // w, 0.299 * r + 0.587 * g + 0.114 * b))
    levels = sorted(l for _, _, l in lit)
    cut = levels[len(levels) * int(rule.get("cut", 55)) // 100] if levels else 0
    steps = float(rule.get("steps", n))
    last = n - 1 if rule.get("empty_last") else n
    out = {}
    for f in range(n):
        img = [(0, 0, 0, 0)] * (w * h) if overlay else list(px)
        if f < last:
            pos = rule.get("start", -3) + (w + h + rule.get("extra", 6)) * f / steps
            for x, y, l in lit:
                if l < cut:
                    continue
                d = abs((x - y + h - 1 if up else x + y) - pos)
                c = core if d < wc else mid if d < wm else edge if d < we and (x + y + f) % 2 == 0 else None
                if c:
                    img[y * w + x] = c
        out[f] = encode(w, h, img)
    return out

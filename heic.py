"""HEIC 사진을 `ffmpeg` 로 JPEG 로 바꾼다(이슈 #20889) — HEVC 디코더 꾸러미(`libheif-plugin-libde265`)가 없는 PC 의 길이다.

`ffmpeg -i in.heic o.jpg` 로는 안 된다. 폰 원본은 512×512 타일을 격자로 붙인 그림인데 ffmpeg 8.0 도 타일을 저절로 붙이지 않아, 아무 말
없이 타일 하나만 나온다(아이폰 원본 4032×2268 로 쟀다). 그래서 HEIF 상자를 여기서 읽어 타일들을 HEVC 줄기 하나로 잇고, ffmpeg 에는 그
줄기를 풀어 격자로 붙이고 자르고 돌리는 일만 시킨다. 이 길은 ffmpeg 의 HEIF 지원에 기대지 않는다.

모르는 꼴은 추측하지 않고 `Unsupported` 로 그만둔다. 나온 그림의 크기가 상자에 적힌 크기와 다르면 버린다. 표준 라이브러리만 쓴다."""
import collections
import os
import shutil
import struct
import subprocess
import tempfile

import imgcap

FFMPEG = "ffmpeg"
TIMEOUT_S = 60
MAX_TILES = 4096
START = b"\0\0\0\1"
# 그림을 바로 세우는 차례. `irot` 은 반시계 90도를 몇 번 도나, `imir` 은 0 이면 위아래·1 이면 좌우를 뒤집나다
_TURN = {1: "transpose=2", 2: "transpose=2,transpose=2", 3: "transpose=1"}
_FLIP = {0: "vflip", 1: "hflip"}

Plan = collections.namedtuple("Plan", "stream count filters size icc")


class Unsupported(ValueError):
    """이 모듈이 다루지 않는 꼴이거나 깨진 파일."""


class _Reader:
    """빅 엔디언 정수를 차례로 읽는다. 모자라면 `Unsupported` 다."""

    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        out = self.data[self.at:self.at + n]
        if len(out) != n:
            raise Unsupported("상자가 잘렸다")
        self.at += n
        return out

    def num(self, n):
        return int.from_bytes(self.take(n), "big")


def _boxes(data):
    """상자 줄 → [(종류, 속)]."""
    out, at = [], 0
    while at + 8 <= len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        head = 8
        if size == 1:
            size, head = _Reader(data[at + 8:at + 16]).num(8), 16
        elif size == 0:
            size = len(data) - at
        if size < head or at + size > len(data):
            raise Unsupported("상자 길이가 파일과 안 맞는다")
        out.append((kind, data[at + head:at + size]))
        at += size
    return out


def _full(data):
    """버전 있는 상자의 속 → (버전, 깃발, 읽개)."""
    r = _Reader(data)
    return r.num(1), r.num(3), r


def _locations(data):
    """`iloc` → {항목: (방식, [(자리, 길이)])}. 방식 0 은 파일, 1 은 `idat` 안의 자리다."""
    ver, _, r = _full(data)
    a, b = r.num(1), r.num(1)
    off_n, len_n, base_n, index_n = a >> 4, a & 15, b >> 4, (b & 15 if ver in (1, 2) else 0)
    wide = 4 if ver == 2 else 2
    out = {}
    for _ in range(r.num(wide)):
        item = r.num(wide)
        how = r.num(2) & 15 if ver in (1, 2) else 0
        ref = r.num(2)
        base = r.num(base_n)
        spans, n = [], r.num(2)
        if n > 1 and not len_n:
            raise Unsupported("길이 없는 조각이 여럿이다")
        for _ in range(n):
            r.num(index_n)
            at = base + r.num(off_n)
            spans.append((at, r.num(len_n)))
        out[item] = (how if ref == 0 else -1, spans)
    return out


def _kinds(data):
    """`iinf` → {항목: 종류}."""
    ver, _, r = _full(data)
    r.num(4 if ver else 2)
    out = {}
    for kind, body in _boxes(r.data[r.at:]):
        if kind == b"infe":
            v, _, e = _full(body)
            if v >= 2:
                item = e.num(4 if v == 3 else 2)
                e.num(2)
                out[item] = e.take(4)
    return out


def _tiles_of(data, item):
    """`iref` 에서 `item` 을 이루는 타일들의 번호(적힌 차례)."""
    ver, _, r = _full(data)
    wide = 4 if ver else 2
    for kind, body in _boxes(r.data[r.at:]):
        e = _Reader(body)
        if kind == b"dimg" and e.num(wide) == item:
            return [e.num(wide) for _ in range(e.num(2))]
    return []


def _properties(data):
    """`iprp` → {항목: [(종류, 속)]}. 적힌 차례를 지킨다 — 자르고 돌리는 차례가 그 차례다."""
    parts = _boxes(data)
    table = [p for kind, body in parts if kind == b"ipco" for p in _boxes(body)]
    out = {}
    for kind, body in parts:
        if kind != b"ipma":
            continue
        ver, flags, r = _full(body)
        for _ in range(r.num(4)):
            item = r.num(4 if ver else 2)
            mine = out.setdefault(item, [])
            for _ in range(r.num(1)):
                raw = r.num(2 if flags & 1 else 1)
                must, n = (raw >> 15, raw & 0x7FFF) if flags & 1 else (raw >> 7, raw & 0x7F)
                if n > len(table):
                    raise Unsupported("없는 속성을 가리킨다")
                if n:
                    mine.append((*table[n - 1], bool(must)))
    return out


def _prop(props, kind):
    return next((body for k, body, _ in props if k == kind), None)


def _size(props):
    body = _prop(props, b"ispe")
    if body is None:
        raise Unsupported("그림 크기가 없다")
    _, _, r = _full(body)
    w, h = r.num(4), r.num(4)
    if not w or not h or w * h > imgcap.MAX_PIXELS:
        raise Unsupported("그림 크기가 다룰 범위 밖이다")
    return w, h


def _headers(hvcc):
    """`hvcC` → (길이 칸의 바이트 수, 줄기 앞에 둘 VPS·SPS·PPS)."""
    r = _Reader(hvcc)
    r.take(21)
    length, out = (r.num(1) & 3) + 1, []
    for _ in range(r.num(1)):
        kind = r.num(1) & 63
        for _ in range(r.num(2)):
            nal = r.take(r.num(2))
            if kind in (32, 33, 34):
                out.append(START + nal)
    return length, b"".join(out)


def _annexb(data, length):
    """길이를 앞에 단 NAL 들 → 시작 코드를 단 NAL 들."""
    r, out = _Reader(data), []
    while r.at < len(data):
        n = r.num(length)
        if n < 2:
            raise Unsupported("빈 NAL 이다")
        out.append(START + r.take(n))
    if not out:
        raise Unsupported("빈 타일이다")
    return b"".join(out)


def _clean(body, w, h):
    """`clap`(보일 만큼만 자르기) → (가로, 세로, 왼쪽, 위)."""
    r = _Reader(body)
    wn, wd, hn, hd = (r.num(4) for _ in range(4))
    xn, xd, yn, yd = struct.unpack(">iIiI", r.take(16))
    if not (wd and hd and xd and yd):
        raise Unsupported("자를 크기가 이상하다")
    cw, ch = wn // wd, hn // hd
    x, y = round((w - cw) / 2 + xn / xd), round((h - ch) / 2 + yn / yd)
    if cw < 1 or ch < 1 or x < 0 or y < 0 or x + cw > w or y + ch > h:
        raise Unsupported("자를 자리가 그림 밖이다")
    return cw, ch, x, y


def _icc(props):
    """색 프로파일(`colr` 의 prof·rICC). 아이폰 사진은 Display P3 라 이것이 없으면 색이 옅어진다."""
    for kind, body, _ in props:
        if kind == b"colr" and body[:4] in (b"prof", b"rICC"):
            return body[4:]
    return b""


def plan(data):
    """HEIC 바이트 → `Plan`(이은 HEVC 줄기, 타일 수, ffmpeg 필터, 나올 크기, 색 프로파일). 못 다루면 `Unsupported`."""
    meta = next((body for kind, body in _boxes(data) if kind == b"meta"), None)
    if meta is None:
        raise Unsupported("meta 상자가 없다")
    _, _, r = _full(meta)
    top = dict(_boxes(r.data[r.at:]))
    if not {b"pitm", b"iloc", b"iinf", b"iprp"} <= set(top):
        raise Unsupported("그림을 찾을 상자가 없다")
    ver, _, r = _full(top[b"pitm"])
    main = r.num(4 if ver else 2)
    where, kinds, props = _locations(top[b"iloc"]), _kinds(top[b"iinf"]), _properties(top[b"iprp"])

    def body_of(item):
        how, spans = where.get(item, (-1, ()))
        src = {0: data, 1: top.get(b"idat", b"")}.get(how)
        if src is None or not spans:
            raise Unsupported("그림 자료의 자리를 모른다")
        out = []
        if sum(n for _, n in spans) > len(src) or (len(spans) > 1 and not all(n for _, n in spans)):
            raise Unsupported("그림 자료의 길이가 이상하다")
        for at, n in spans:
            if at + n > len(src):
                raise Unsupported("그림 자료가 잘렸다")
            out.append(src[at:at + n] if n else src[at:])
        return b"".join(out)

    mine = props.get(main, [])
    w, h = _size(mine)
    if kinds.get(main) == b"grid":
        r = _Reader(body_of(main))
        r.num(1)
        wide = 4 if r.num(1) & 1 else 2
        rows, cols = r.num(1) + 1, r.num(1) + 1
        if (r.num(wide), r.num(wide)) != (w, h):
            raise Unsupported("격자 크기가 그림 크기와 다르다")
        tiles = _tiles_of(top.get(b"iref", b"\0\0\0\0"), main)
    else:
        rows = cols = 1
        tiles = [main]
    if len(tiles) != rows * cols or len(tiles) > MAX_TILES or len(set(tiles)) != len(tiles):
        raise Unsupported("타일 수가 격자와 안 맞는다")
    if any(kinds.get(t) != b"hvc1" for t in tiles):
        raise Unsupported("HEVC 그림이 아니다")
    tw, th = _size(props.get(tiles[0], []))
    if tw * cols < w or th * rows < h or tw * cols * th * rows > 2 * imgcap.MAX_PIXELS:
        raise Unsupported("타일이 그림을 다 덮지 못한다")
    stream, total = [], 0
    for t in tiles:
        if _size(props.get(t, [])) != (tw, th):
            raise Unsupported("타일 크기가 서로 다르다")
        conf = _prop(props[t], b"hvcC")
        if conf is None:
            raise Unsupported("HEVC 머리가 없다")
        length, head = _headers(conf)
        raw = body_of(t)
        total += len(head) + len(raw)
        if total > 4 * len(data):
            raise Unsupported("타일이 같은 자료를 겹쳐 쓴다")
        stream.append(head + _annexb(raw, length))

    filters = [f"tile={cols}x{rows}"] if len(tiles) > 1 else []
    filters.append(f"crop={w}:{h}:0:0:exact=1")
    odd = w | h
    for kind, body, must in mine:
        if kind == b"clap":
            w, h, x, y = _clean(body, w, h)
            odd |= w | h | x | y
            filters.append(f"crop={w}:{h}:{x}:{y}:exact=1")
        elif kind == b"irot":
            n = _Reader(body).num(1) & 3
            if n:
                filters.append(_TURN[n])
            if n & 1:
                w, h = h, w
        elif kind == b"imir":
            filters.append(_FLIP[_Reader(body).num(1) & 1])
        elif must and kind not in (b"hvcC", b"ispe", b"colr", b"pixi", b"pasp"):
            raise Unsupported("꼭 지켜야 하는 속성을 모른다")
    if odd & 1:                                         # 색을 두 픽셀에 하나씩 둔 그림을 홀수 자리에서 자르거나 돌리면 색이 반 칸 밀린다
        filters.insert(len(tiles) > 1, "format=yuvj444p")
    return Plan(b"".join(stream), len(tiles), ",".join(filters), (w, h), _icc(mine))


def _with_icc(jpeg, icc):
    """JPEG 머리 바로 뒤(JFIF 칸이 있으면 그 뒤)에 색 프로파일을 끼운다."""
    size = 65519
    parts = [icc[i:i + size] for i in range(0, len(icc), size)]
    if not parts or len(parts) > 255:
        return jpeg
    seg = b"".join(b"\xff\xe2" + struct.pack(">H", len(p) + 16) + b"ICC_PROFILE\0" + bytes([i, len(parts)]) + p
                   for i, p in enumerate(parts, 1))
    at = 4 + struct.unpack_from(">H", jpeg, 4)[0] if jpeg[2:4] == b"\xff\xe0" else 2
    return jpeg[:at] + seg + jpeg[at:]


def to_jpeg(data, timeout=TIMEOUT_S):
    """HEIC 바이트 → 바로 선 온전한 크기의 JPEG 바이트. 못 바꾸면 None 이다(올리지 않는다)."""
    exe = shutil.which(FFMPEG)
    if not exe:
        return None
    try:
        todo = plan(bytes(data))
        with tempfile.TemporaryDirectory(prefix="heic-") as d:
            src, dst = os.path.join(d, "in.hevc"), os.path.join(d, "out.jpg")
            with open(src, "wb") as f:
                f.write(todo.stream)
            # 타일 하나라도 못 풀면 뒤 타일이 한 칸씩 당겨져 엉뚱한 그림이 된다. 그래서 첫 오류에 그만두고 rc 를 본다
            subprocess.run([exe, "-nostdin", "-v", "error", "-xerror", "-err_detect", "explode",
                            "-protocol_whitelist", "file", "-noautorotate", "-f", "hevc", "-i", "file:" + src,
                            "-vf", todo.filters, "-frames:v", "1", "-c:v", "mjpeg", "-q:v", "2",
                            "-f", "image2pipe", "-y", "file:" + dst],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout, check=True)
            got = imgcap.info(dst)
            if got is None or got[0] != "jpeg" or got[1:3] != todo.size:
                return None
            with open(dst, "rb") as f:
                return _with_icc(f.read(), todo.icc)
    except (Unsupported, OSError, subprocess.SubprocessError):
        return None

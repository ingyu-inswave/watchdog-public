"""QR 부호 그리기(이슈 #20594 판 2) — 표준 라이브러리만 쓴다.

폰 앱이 찍어 관제소에 잇도록 설정 화면 카드가 이 그림을 낸다. 글은 ASCII 100~180자쯤이다.
byte mode, 오류 정정 M, 판 1~10(글이 213바이트를 넘으면 `ValueError`)만 지원한다 — 더 큰 판은
그릴 일이 없어 표를 두지 않았다. 이 모듈은 다른 프로젝트 모듈을 import 하지 않는다.
글(한 번만 쓰는 코드가 든다)은 로그·출력에 남기지 않는다.

- `matrix(text)` — 여백 없는 칸 표(`True` 가 어두운 칸).
- `svg(text)` — 여백 4칸을 두른 SVG 한 장(크기는 css 가 정한다).
"""
from __future__ import annotations

# 오류 정정 M 의 판별 블록 표(ISO/IEC 18004) — 판 -> ([(블록 수, 블록당 데이터 낱말)], 블록당 오류 정정 낱말)
_BLOCKS = {
    1: ([(1, 16)], 10), 2: ([(1, 28)], 16), 3: ([(1, 44)], 26),
    4: ([(2, 32)], 18), 5: ([(2, 43)], 24), 6: ([(4, 27)], 16),
    7: ([(4, 31)], 18), 8: ([(2, 38), (2, 39)], 22),
    9: ([(3, 36), (2, 37)], 22), 10: ([(4, 43), (1, 44)], 26),
}
# 맞춤 무늬 중심 좌표
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
          7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
MAX_VERSION = 10
_QUIET = 4  # svg 여백 칸 수


def _data_capacity(ver: int) -> int:
    groups, _ = _BLOCKS[ver]
    return sum(n * d for n, d in groups)


def _pick_version(nbytes: int) -> int:
    for ver in range(1, MAX_VERSION + 1):
        cc = 8 if ver <= 9 else 16
        if 4 + cc + 8 * nbytes <= 8 * _data_capacity(ver):
            return ver
    raise ValueError("글이 너무 길어 QR 판 10-M 에 들어가지 않는다")


def fits(nbytes: int) -> bool:
    """`nbytes` 바이트 글이 판 10-M 안에 들어가나 — 그리기 전에 가릴 때 쓴다(넘치면 `matrix` 가 ValueError)."""
    try:
        _pick_version(nbytes)
    except ValueError:
        return False
    return True


# ---- GF(256), 리드 솔로몬 --------------------------------------------------------

_EXP = [0] * 512
_LOG = [0] * 256
_v = 1
for _i in range(255):
    _EXP[_i] = _v
    _LOG[_v] = _i
    _v <<= 1
    if _v & 0x100:
        _v ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _gmul(a: int, b: int) -> int:
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _rs_generator(degree: int) -> list[int]:
    g = [1]
    for i in range(degree):
        nxt = [0] * (len(g) + 1)
        for j, c in enumerate(g):
            nxt[j] ^= c
            nxt[j + 1] ^= _gmul(c, _EXP[i])
        g = nxt
    return g  # 최고차부터, 맨 앞 1


def _rs_remainder(data: list[int], degree: int) -> list[int]:
    gen = _rs_generator(degree)
    rem = list(data) + [0] * degree
    for i in range(len(data)):
        coef = rem[i]
        if coef:
            for j in range(1, len(gen)):
                rem[i + j] ^= _gmul(gen[j], coef)
    return rem[len(data):]


# ---- 자료 낱말 -------------------------------------------------------------------

def _data_codewords(raw: bytes, ver: int) -> list[int]:
    bits: list[int] = []

    def put(value: int, n: int) -> None:
        for i in range(n - 1, -1, -1):
            bits.append((value >> i) & 1)

    put(0b0100, 4)                       # byte mode
    put(len(raw), 8 if ver <= 9 else 16)
    for b in raw:
        put(b, 8)
    cap_bits = 8 * _data_capacity(ver)
    put(0, min(4, cap_bits - len(bits)))  # 끝 표지
    while len(bits) % 8:
        bits.append(0)
    words = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    pad = (0xEC, 0x11)
    i = 0
    while len(words) < _data_capacity(ver):
        words.append(pad[i % 2])
        i += 1
    return words


def _interleave(words: list[int], ver: int) -> list[int]:
    groups, ecc_n = _BLOCKS[ver]
    blocks: list[list[int]] = []
    pos = 0
    for cnt, size in groups:
        for _ in range(cnt):
            blocks.append(words[pos:pos + size])
            pos += size
    eccs = [_rs_remainder(b, ecc_n) for b in blocks]
    out: list[int] = []
    for i in range(max(len(b) for b in blocks)):
        for b in blocks:
            if i < len(b):
                out.append(b[i])
    for i in range(ecc_n):
        for e in eccs:
            out.append(e[i])
    return out


# ---- 칸 배치 ---------------------------------------------------------------------

def _function_cells(ver: int) -> tuple[list[list[bool]], list[list[bool]]]:
    """기능 무늬 칸 표(값, 기능 칸 여부). 형식·판 정보 자리는 기능 칸으로만 잡고 값은 나중에 쓴다."""
    n = 17 + 4 * ver
    val = [[False] * n for _ in range(n)]
    fun = [[False] * n for _ in range(n)]

    def setf(r: int, c: int, dark: bool) -> None:
        val[r][c] = dark
        fun[r][c] = True

    for i in range(n):  # 시간 무늬
        setf(6, i, i % 2 == 0)
        setf(i, 6, i % 2 == 0)
    for r0, c0 in ((0, 0), (0, n - 7), (n - 7, 0)):  # 찾기 무늬와 흰 띠
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = r0 + dr, c0 + dc
                if not (0 <= r < n and 0 <= c < n):
                    continue
                inside = 0 <= dr <= 6 and 0 <= dc <= 6
                dark = inside and (dr in (0, 6) or dc in (0, 6)
                                   or (2 <= dr <= 4 and 2 <= dc <= 4))
                setf(r, c, dark)
    pos = _ALIGN[ver]
    for r in pos:  # 맞춤 무늬(찾기 무늬와 겹치는 셋은 뺀다)
        for c in pos:
            if (r, c) in ((6, 6), (6, pos[-1]), (pos[-1], 6)):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    setf(r + dr, c + dc, max(abs(dr), abs(dc)) != 1)
    for i in range(9):  # 형식 정보 자리(값은 마스크를 고른 뒤)
        fun[8][i] = fun[i][8] = True
    for i in range(8):
        fun[8][n - 1 - i] = fun[n - 1 - i][8] = True
    setf(n - 8, 8, True)  # 어두운 칸
    if ver >= 7:
        for i in range(18):
            fun[i // 3][n - 11 + i % 3] = True
            fun[n - 11 + i % 3][i // 3] = True
    return val, fun


def _place_data(val: list[list[bool]], fun: list[list[bool]], codewords: list[int]) -> None:
    n = len(val)
    bits = [(w >> (7 - k)) & 1 for w in codewords for k in range(8)]
    idx = 0
    up = True
    c = n - 1
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for cc in (c, c - 1):
                if not fun[r][cc]:
                    val[r][cc] = idx < len(bits) and bits[idx] == 1  # 남는 칸(나머지 비트)은 0
                    idx += 1
        up = not up
        c -= 2


_MASKS = (
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
)


def _format_bits(mask: int) -> int:
    data = (0b00 << 3) | mask            # 오류 정정 M = 00
    rem = data
    for _ in range(10):
        rem = (rem << 1) ^ ((rem >> 9) * 0x537)
    return ((data << 10) | rem) ^ 0x5412


def _version_bits(ver: int) -> int:
    rem = ver
    for _ in range(12):
        rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
    return (ver << 12) | rem


def _draw_info(m: list[list[bool]], ver: int, mask: int) -> None:
    n = len(m)
    bits = _format_bits(mask)

    def bit(i: int) -> bool:
        return (bits >> i) & 1 == 1

    for i in range(6):
        m[i][8] = bit(i)
    m[7][8] = bit(6)
    m[8][8] = bit(7)
    m[8][7] = bit(8)
    for i in range(9, 15):
        m[8][14 - i] = bit(i)
    for i in range(8):
        m[8][n - 1 - i] = bit(i)
    for i in range(8, 15):
        m[n - 15 + i][8] = bit(i)
    m[n - 8][8] = True
    if ver >= 7:
        vb = _version_bits(ver)
        for i in range(18):
            b = (vb >> i) & 1 == 1
            m[i // 3][n - 11 + i % 3] = b
            m[n - 11 + i % 3][i // 3] = b


# ---- 벌점(ISO/IEC 18004 마스크 평가 규칙 넷) ---------------------------------------

def _penalty(m: list[list[bool]]) -> int:
    n = len(m)
    score = 0
    lines = [row for row in m] + [[m[r][c] for r in range(n)] for c in range(n)]
    for line in lines:  # 규칙 1: 같은 색 5칸 이상 이어짐
        run = 1
        for i in range(1, n):
            if line[i] == line[i - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + run - 5
                run = 1
        if run >= 5:
            score += 3 + run - 5
    for r in range(n - 1):  # 규칙 2: 같은 색 2x2
        for c in range(n - 1):
            if m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]:
                score += 3
    pat = (True, False, True, True, True, False, True)  # 규칙 3: 1:1:3:1:1 뒤나 앞에 흰 네 칸
    white4 = (False,) * 4
    for line in lines:
        t = tuple(line)
        for i in range(n - 6):
            if t[i:i + 7] == pat:
                if i >= 4 and t[i - 4:i] == white4:
                    score += 40
                if i + 11 <= n and t[i + 7:i + 11] == white4:
                    score += 40
    dark = sum(sum(row) for row in m)  # 규칙 4: 어두운 칸 비율이 50% 에서 떨어진 정도
    total = n * n
    score += 10 * (abs(dark * 20 - total * 10) // total)
    return score


# ---- 바깥 ------------------------------------------------------------------------

def matrix(text: str) -> list[list[bool]]:
    """글을 QR 칸 표로 바꾼다(여백 없음, `True` 가 어두운 칸). 판 10-M 에 안 들어가면 `ValueError`."""
    raw = text.encode("utf-8")
    ver = _pick_version(len(raw))
    words = _interleave(_data_codewords(raw, ver), ver)
    val, fun = _function_cells(ver)
    _place_data(val, fun, words)
    n = len(val)
    best: list[list[bool]] | None = None
    best_score = -1
    for mask, test in enumerate(_MASKS):
        m = [[val[r][c] ^ (not fun[r][c] and test(r, c)) for c in range(n)] for r in range(n)]
        _draw_info(m, ver, mask)
        s = _penalty(m)
        if best is None or s < best_score:
            best, best_score = m, s
    assert best is not None
    return best


def svg(text: str) -> str:
    """여백 4칸을 두른 SVG(viewBox 전체를 덮는 흰 `<rect>` 가 첫 자식, 검은 칸 `<path>` 하나). 크기는 css 가 정한다(viewBox 만 둔다).
    바탕을 style 이 아니라 도형으로 둔다 — 어두운 화면과 저장한 파일에서도 흰 바탕이어야 찍힌다."""
    m = matrix(text)
    n = len(m) + 2 * _QUIET
    parts = []
    for r, row in enumerate(m):
        c = 0
        while c < len(row):
            if row[c]:
                start = c
                while c < len(row) and row[c]:
                    c += 1
                parts.append(f"M{start + _QUIET} {r + _QUIET}h{c - start}v1h-{c - start}z")
            else:
                c += 1
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" '
            f'role="img" aria-label="폰으로 찍을 그림" shape-rendering="crispEdges">'
            f'<rect width="{n}" height="{n}" fill="#fff"/><path fill="#000" d="{"".join(parts)}"/></svg>')

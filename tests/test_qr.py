"""qr.py 시험 — QR 그림이 규격대로 그려지는지(이슈 #20594 판 2).

읽개(마스크 풀기·지그재그 읽기·블록 풀기)와 GF(256) 계산은 qr.py 의 표를 쓰지 않고
시험 안에서 따로 짠다 — 같은 표를 두 번 쓰면 같은 오해를 두 번 하기 때문이다.
앱 저장소는 `tests/fixtures/app_qr.json` 을 복사해 zxing 으로 읽는다(바깥 확인).
"""
import json
import os

import pytest

import qr

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "app_qr.json")

# ---- 시험 안의 독립 규격 자료(ISO/IEC 18004, 오류 정정 M, 판 1~10) ----------------
# 판 → (블록 수 그룹들[(블록 수, 블록당 데이터 낱말)], 블록당 오류 정정 낱말)
_BLOCKS = {
    1: ([(1, 16)], 10), 2: ([(1, 28)], 16), 3: ([(1, 44)], 26),
    4: ([(2, 32)], 18), 5: ([(2, 43)], 24), 6: ([(4, 27)], 16),
    7: ([(4, 31)], 18), 8: ([(2, 38), (2, 39)], 22),
    9: ([(3, 36), (2, 37)], 22), 10: ([(4, 43), (1, 44)], 26),
}
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
          7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
_MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: (r * c) % 2 + (r * c) % 3 == 0,
    lambda r, c: ((r * c) % 2 + (r * c) % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + (r * c) % 3) % 2 == 0,
]


def _version_of(m):
    n = len(m)
    assert (n - 17) % 4 == 0
    return (n - 17) // 4


def _bch_format(data5):
    v = data5 << 10
    for i in range(14, 9, -1):
        if v >> i & 1:
            v ^= 0x537 << (i - 10)
    return ((data5 << 10) | v) ^ 0x5412


def _bch_version(ver):
    v = ver << 12
    for i in range(17, 11, -1):
        if v >> i & 1:
            v ^= 0x1F25 << (i - 12)
    return (ver << 12) | v


def _bits(m, cells):
    """cells 순서대로 비트(어두우면 1)를 정수로(첫 칸이 가장 높은 자리)."""
    x = 0
    for r, c in cells:
        x = (x << 1) | (1 if m[r][c] else 0)
    return x


def _format_cells(n):
    """형식 정보 15비트의 두 자리 — 높은 자리(14)부터 낮은 자리(0) 순서. (행, 열)."""
    a = {i: (i, 8) for i in range(6)}
    a.update({6: (7, 8), 7: (8, 8), 8: (8, 7)})
    a.update({i: (8, 14 - i) for i in range(9, 15)})
    b = {i: (8, n - 1 - i) for i in range(8)}
    b.update({i: (n - 15 + i, 8) for i in range(8, 15)})
    return ([a[i] for i in range(14, -1, -1)], [b[i] for i in range(14, -1, -1)])


def _function_mask(ver):
    n = 17 + 4 * ver
    f = [[False] * n for _ in range(n)]

    def box(r0, c0, h, w):
        for r in range(r0, r0 + h):
            for c in range(c0, c0 + w):
                if 0 <= r < n and 0 <= c < n:
                    f[r][c] = True
    box(0, 0, 9, 9)
    box(0, n - 8, 9, 8)
    box(n - 8, 0, 8, 9)
    for i in range(n):
        f[6][i] = f[i][6] = True
    pos = _ALIGN[ver]
    for r in pos:
        for c in pos:
            if (r, c) in ((6, 6), (6, pos[-1]), (pos[-1], 6)) and len(pos) > 1:
                continue
            box(r - 2, c - 2, 5, 5)
    if ver >= 7:
        box(0, n - 11, 6, 3)
        box(n - 11, 0, 3, 6)
    return f


def _read_codewords(m):
    ver = _version_of(m)
    n = len(m)
    fmt_a, _ = _format_cells(n)
    fmt = _bits(m, fmt_a) ^ 0x5412
    mask = _MASKS[(fmt >> 10) & 7]
    f = _function_mask(ver)
    bits = []
    c = n - 1
    up = True
    while c > 0:
        if c == 6:
            c -= 1
        rows = range(n - 1, -1, -1) if up else range(n)
        for r in rows:
            for cc in (c, c - 1):
                if not f[r][cc]:
                    bit = m[r][cc] ^ mask(r, cc)
                    bits.append(1 if bit else 0)
        up = not up
        c -= 2
    words = []
    for i in range(0, len(bits) - len(bits) % 8, 8):
        w = 0
        for b in bits[i:i + 8]:
            w = (w << 1) | b
        words.append(w)
    return ver, words


def _deinterleave(ver, words):
    groups, ecc_n = _BLOCKS[ver]
    sizes = [d for cnt, d in groups for _ in range(cnt)]
    nb = len(sizes)
    data_total = sum(sizes)
    blocks = [[] for _ in range(nb)]
    pos = 0
    for i in range(max(sizes)):
        for b in range(nb):
            if i < sizes[b]:
                blocks[b].append(words[pos])
                pos += 1
    eccs = [[] for _ in range(nb)]
    for i in range(ecc_n):
        for b in range(nb):
            eccs[b].append(words[pos])
            pos += 1
    assert pos == data_total + nb * ecc_n
    return blocks, eccs


def _read_back(m):
    ver, words = _read_codewords(m)
    blocks, _ = _deinterleave(ver, words)
    bits = "".join(f"{w:08b}" for b in blocks for w in b)
    assert bits[:4] == "0100", "byte mode 가 아니다"
    cc = 8 if ver <= 9 else 16
    length = int(bits[4:4 + cc], 2)
    body = bits[4 + cc:4 + cc + 8 * length]
    raw = bytes(int(body[i:i + 8], 2) for i in range(0, len(body), 8))
    return raw.decode("utf-8")


# GF(256) — 원시 다항식 0x11D
_EXP = [0] * 512
_LOG = [0] * 256
_x = 1
for _i in range(255):
    _EXP[_i] = _x
    _LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _EXP[_i] = _EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else _EXP[_LOG[a] + _LOG[b]]


def _syndromes_zero(codeword, ecc_n):
    """코드 낱말(데이터+나머지)을 α^0..α^(ecc_n-1) 에서 셈해 모두 0 인가."""
    for k in range(ecc_n):
        acc = 0
        for w in codeword:
            acc = _mul(acc, _EXP[k]) ^ w
        if acc:
            return False
    return True


def _text(n):
    base = "WDAPP1 https://console.example.com:8097 AB12CD34 "
    s = (base * 10)[:n]
    return s


# ---- 시험 ------------------------------------------------------------------------

@pytest.mark.parametrize("n", [1, 14, 62, 106, 180, 213])
def test_format_and_version_bits(n):
    m = qr.matrix(_text(n))
    size = len(m)
    ver = _version_of(m)
    assert 1 <= ver <= 10
    # 찾기 무늬 셋
    for r0, c0 in ((0, 0), (0, size - 7), (size - 7, 0)):
        for dr in range(7):
            for dc in range(7):
                edge = dr in (0, 6) or dc in (0, 6)
                core = 2 <= dr <= 4 and 2 <= dc <= 4
                assert m[r0 + dr][c0 + dc] == (edge or core)
    # 분리 띠(흰색)
    for i in range(8):
        assert not m[7][i] and not m[i][7]
        assert not m[7][size - 1 - i] and not m[i][size - 8]
        assert not m[size - 8][i] and not m[size - 1 - i][7]
    # 시간 무늬
    for i in range(8, size - 8):
        assert m[6][i] == (i % 2 == 0)
        assert m[i][6] == (i % 2 == 0)
    # 어두운 칸
    assert m[size - 8][8] is True
    # 형식 정보 — 두 자리가 같고 BCH 가 맞고 오류 정정이 M(규격 비트 00)
    a, b = _format_cells(size)
    fa, fb = _bits(m, a), _bits(m, b)
    assert fa == fb
    data5 = (fa ^ 0x5412) >> 10
    assert _bch_format(data5) == fa
    assert data5 >> 3 == 0b00
    # 판 7 이상 — 판 정보 두 자리
    if ver >= 7:
        order = range(17, -1, -1)  # 비트 i 는 (i//3, size-11+i%3) 과 그 전치
        va = _bits(m, [(i // 3, size - 11 + i % 3) for i in order])
        vb = _bits(m, [(size - 11 + i % 3, i // 3) for i in order])
        assert va == vb == _bch_version(ver)


@pytest.mark.parametrize("n", [1, 14, 62, 106, 180, 213])
def test_read_back(n):
    t = _text(n)
    assert len(t) == n
    assert _read_back(qr.matrix(t)) == t


def test_read_back_too_long():
    with pytest.raises(ValueError):
        qr.matrix(_text(214))
    with pytest.raises(ValueError):
        qr.matrix("가" * 100)  # 바이트로 300 > 213


@pytest.mark.parametrize("n", [14, 106, 213])
def test_ecc_blocks(n):
    m = qr.matrix(_text(n))
    ver, words = _read_codewords(m)
    blocks, eccs = _deinterleave(ver, words)
    ecc_n = _BLOCKS[ver][1]
    for d, e in zip(blocks, eccs):
        assert len(e) == ecc_n
        assert _syndromes_zero(d + e, ecc_n)
    # 시험이 틀린 길로 가지 않는지 — 한 낱말만 바꾸면 0 이 아니다
    d, e = blocks[0], eccs[0]
    bad = list(d + e)
    bad[0] ^= 1
    assert not _syndromes_zero(bad, ecc_n)


def test_svg_shape():
    s = qr.svg("WDAPP1 test")
    assert s.count("<path") == 1
    assert 'viewBox="0 0 ' in s
    assert 'role="img"' in s and 'aria-label="폰으로 찍을 그림"' in s
    root = s[:s.index(">") + 1]
    assert "width=" not in root and "height=" not in root          # 크기는 css 가 정한다(바탕 rect 의 크기는 viewBox 칸이다)
    n = len(qr.matrix("WDAPP1 test")) + 8
    assert f'viewBox="0 0 {n} {n}"' in s
    # 흰 바탕은 viewBox 전체를 덮는 첫 자식 <rect> 다 — 인라인 style 뿐이면 어두운 화면과 저장한 파일에서 바탕을 잃는다
    assert "background" not in s and "style=" not in s
    assert s.count("<rect") == 1
    open_tag_end = s.index(">") + 1
    assert s[open_tag_end:].startswith(f'<rect width="{n}" height="{n}" fill="#fff"/>')
    assert s.index("<rect") < s.index("<path")


def test_fixture():
    with open(FIXTURE, encoding="utf-8") as f:
        cases = json.load(f)
    assert [len(c["text"]) for c in cases] == [60, 110, 200]
    for c in cases:
        m = qr.matrix(c["text"])
        assert c["rows"] == ["".join("1" if x else "0" for x in row) for row in m]
        assert _read_back(m) == c["text"]

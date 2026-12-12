"""대화 면 칠하기 토큰 대비 그물(이슈 #2245 판 2 합격선 「토큰 대비가 두 테마 4.5 이상」).

토큰 색은 `codeview.hl_css()`(라이트 default·다크 native), 바탕은 셸 토큰(`web/shell.css`)을 대화 면 CSS(`web/talk.css`)가
섞는 비율 그대로 계산한다. 칸마다 실제로 쓰는 바탕 변수를 CSS 에서 읽으므로, 섞는 비율이나 칸 바탕을 바꾸면 이 시험이 잰다
(최종 리뷰 Important: 라이트 최저 4.52 로 여유가 0.02 — 셸 토큰을 조금만 바꿔도 4.5 아래로 내려간다).
"""
import pathlib
import re

import codeview
import ui

WEB = pathlib.Path(__file__).resolve().parent.parent / "web"
SHELL_VARS = ("surface", "surface-2", "add-bg", "del-bg", "muted", "accent")  # accent: 내 글 `--mine-line` 섞음(#20071)이 푼다


def _hex(h):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _lum(c):
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _ratio(a, b):
    x, y = _lum(a), _lum(b)
    return (max(x, y) + 0.05) / (min(x, y) + 0.05)


def _shell_tokens():
    """셸 토큰 라이트·다크 — 각 이름의 첫 선언이 `:root`, 둘째가 어두움 덩이(`:root[data-scheme=dark]`)다."""
    css = (WEB / "shell.css").read_text(encoding="utf-8")
    light, dark = {}, {}
    for name in SHELL_VARS:
        vals = re.findall(r"--" + re.escape(name) + r":\s*(#[0-9a-fA-F]{3,6})\b", css)
        assert len(vals) >= 2, name
        light[name], dark[name] = _hex(vals[0]), _hex(vals[1])
    return light, dark


def _talk_backgrounds(tok):
    """대화 면 칸 바탕 — 섞은 변수(`--res-bg`·`--diff-*`)를 talk.css 의 비율로 풀고, 칸마다 쓰는 변수를 고르개에서 읽는다."""
    css = re.sub(r"/\*.*?\*/", "", ui.TALK_CSS, flags=re.S)
    v = dict(tok)
    for name, a, pct, b in re.findall(
            r"--([\w-]+):color-mix\(in srgb,var\(--([\w-]+)\) (\d+)%,var\(--([\w-]+)\)\)", css):
        p = int(pct) / 100
        v[name] = tuple(x * p + y * (1 - p) for x, y in zip(v[a], v[b]))
    places = {
        "입력 칸": r"\.ln\.tool \.blk\.in\{background:var\(--([\w-]+)\)",
        "결과 칸": r"\.ln\.tool \.blk\.res\{background:var\(--([\w-]+)\)",
        "울타리": r"\.md \.cblk\{[^}]*background:var\(--([\w-]+)\)",
        "더한 줄": r"pre\.rows>\.dl\.add\{background:var\(--([\w-]+)\)",
        "뺀 줄": r"pre\.rows>\.dl\.del\{background:var\(--([\w-]+)\)",
    }
    out = {}
    for k, pat in places.items():
        m = re.search(pat, css)
        assert m, k
        out[k] = v[m.group(1)]
    return out


def _token_colours():
    """`hl_css()` 의 토큰 글자색 — 라이트(어두움 갈래 앞)·다크(뿌리 `data-scheme=dark` 갈래, 뒤 규칙이 이긴다). `.err` 는 대화 면이 `inherit` 로,
    `.cs` 는 `--muted` 로 덮으니 빼고 `--muted` 를 따로 잰다. `.w`(공백)는 `talkhl.hl_lines` 가 span 을 벗겨 화면에 서지 않는다."""
    css = codeview.hl_css()
    assert css, "pygments 가 없다"
    light_part, dark_part = css.split(codeview._HL_DARK, 1)        # 어두움 갈래는 뿌리 `data-scheme`(이슈 #20317)

    def colours(part):
        got = {}
        for cls, body in re.findall(r"\.hl \.([\w-]+)\s*\{([^}]*)\}", part):
            m = re.search(r"(?<![-\w])color:\s*(#[0-9a-fA-F]{3,6})\b", body)
            if m and cls not in ("err", "cs", "w"):
                got[cls] = _hex(m.group(1))
        return got
    return colours(light_part), colours(dark_part)


def test_painted_tokens_keep_4_5_on_every_talk_background_in_both_themes():
    light_tok, dark_tok = _shell_tokens()
    light_col, dark_col = _token_colours()
    assert len(light_col) > 30 and len(dark_col) > 30
    worst = []
    for theme, tok, cols in (("light", light_tok, light_col), ("dark", dark_tok, dark_col)):
        cols = dict(cols, muted=tok["muted"])
        for place, bg in _talk_backgrounds(tok).items():
            for cls, fg in cols.items():
                q = _ratio(fg, bg)
                if q < 4.5:
                    worst.append((theme, place, cls, round(q, 2)))
    assert worst == []

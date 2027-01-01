"""키 표 대조(이슈 #20292) — 화면 스크립트가 화면 전체에서 받는 키를 키 표 `keytable.py` 와 맞춘다. 정본 `docs/dev-standards.md` 1절.

키 표는 설명 표라 화면을 고친 세션이 키를 깨도 빨강이 서지 않았다(`specs/2026-12-11-20292-missed.md` 가1~가6). 이 시험이 화면
스크립트(`web/*.js`, `plugins/*/web/*.js`, `<script>` 로 키 처리기를 싣는 `.py`)에서 창·문서에 단 keydown 처리기를 훑어
(`tests/keyscan.py`) 받는 키를 뽑고, 규칙 일곱으로 표와 대조한다. 요소에 단 처리기는 그 요소 안에서만 먹으니 R1 대상이 아니다.

- R1 등재 — 키 층 밖 파일 F 가 받는 글자(조합 키 포함)는 `F ∈ by` 인 줄에 있어야 한다.
- R2 가림 선언 — 키 층 밖 줄의 글자가 「어디서나」 글자면 `hides` 에 적고 `when` 을 채운다. `hides` 는 그 줄 글자이고 「어디서나」 글자다.
- R3 가림한 p·m — 그 화면을 내는 `.py` 의 `ui.page(` 에 `sendkey=`·`markkey=` 를 끈다(툴팁 끝 키가 진짜 동작을 말하게).
- R4 g 대기 — 맨 글자·숫자를 받는 처리기는 몸이나 부르는 함수(두 겹)에서 `hk-g` 를 읽는다(키 층 빼고) — 파일 어딘가의 글자로는 안 된다.
- R5 키 층 ↔ 표 — 키 층 `switch(c)` 의 `case` 글자마다 키 층 줄이 있고, 표 줄의 맨 글자는 그 줄 주인에서 뽑힌다(사라진 키).
- R6 같은 화면 두 주인 — 키 층 밖 줄 둘이 같은 글자·같은 `when` 인데 `by` 가 다르면 안 된다.
- R7 물리 자리 — 처리기에서 `e.key` 를 영문 글자와 바로 비교하지 않는다(한글 자판에서 안 먹는다) — `_kb0.ch(e)` 를 쓴다.
- R8 when 클래스 — 화면 줄 `when` 의 클래스는 그 화면 스크립트가 실제로 다는 이름이다(틀린 선택자는 늘 거짓이라 가림이 조용히 사라진다).

오탐(키가 아닌 한 글자 비교, 키 층으로 넘기기만 하는 글자)은 `LOCAL` 에 까닭과 함께 둔다. 까닭이 없거나 더는 뽑히지 않는
항목은 빨강이다.
"""
import ast
import functools
import pathlib
import re

import keyscan
import keytable

ROOT = keyscan.ROOT
LAYER = keyscan.KEY_LAYER

# {파일: {글자 또는 「Ctrl+글자」·「Alt+글자」: 까닭}} — 표에 줄을 두지 않는 뽑힌 키
LOCAL = {
    "web/desk.js": {
        **{d: "Alt+1~9·Ctrl+1~3 의 숫자다(`groupKey` 가 `e.code` 숫자를 변수로 받고 수정자는 다음 조건에서 본다) — 맨 숫자는 탭 줄 1~3 뿐"
           for d in "456789"},
        "g": "셸이 앞 칸 문서의 키 층으로 넘기기만 한다(relay) — 뜻은 키 층 줄 그대로",
        "/": "셸이 앞 칸 문서의 키 층으로 넘기기만 한다(relay) — 뜻은 키 층 줄 그대로",
        ";": "셸이 앞 칸 문서의 키 층으로 넘기기만 한다(relay) — 뜻은 키 층 줄 그대로",
        "?": "셸이 앞 칸 문서의 키 층으로 넘기기만 한다(relay) — 뜻은 키 층 줄 그대로",
        "p": "셸이 앞 칸 문서의 키 층으로 넘기기만 한다(relay) — 뜻은 키 층 줄 그대로",
        "y": "셸이 앞 칸 문서의 키 층으로 넘기기만 한다(relay) — 뜻은 키 층 줄 그대로",
        "Ctrl+k": "셸이 앞 칸 문서의 검색 창 동작으로 넘기기만 한다(relay) — 뜻은 키 층 줄 그대로",
    },
    "plugins/meetings/web/photos.js": {
        "?": "사진 견주기 창이 열린 동안에도 키 층이 받게 비키기만 한다 — 뜻은 키 층 줄 그대로",
    },
    "web/term.js": {
        c: "앱 창의 터미널에서 Ctrl+W·T·N 을 크롬이 안 가져가게 막고 그 PC 로 보내기만 한다(바깥 `if (c)` 가 Ctrl 이다) — 관제소의 키가 아니다(이슈 #20898)"
        for c in "wtn"
    },
    "web/talkbg.js": {
        "r": "백그라운드 작업 판이 열린 동안 키 층의 r(글 칸)을 먹어 막기만 한다 — 하는 일이 없다",
        ";": "백그라운드 작업 판이 열린 동안 키 층의 ;(표지)를 먹어 막기만 한다 — 하는 일이 없다",
    },
}

# R4 에서 빼는 파일 — {파일: 까닭}. g 대기가 그 처리기 앞에 설 수 없는 곳만
NO_G_WAIT = {
    "web/desk.js": "셸 문서는 키 층을 싣지 않는다(desk.py — 셸 머리는 shell.css·desk.css·desk.js) — g 는 앞 칸으로 넘기고 셸 몸에 g 대기가 서지 않는다",
    "web/scope.js": "고르개 판이 열린 동안 글자를 모두 멈춰(stopPropagation) 키 층이 g 를 받지 못한다 — 판이 서 있는 동안 g 대기가 설 수 없다",
    "web/mark.js": "m 처리기는 키 층이 없는 별도 창(리포트 열람·문서 창 — 토글에 data-mkey)에서만 받는다 — 키 층이 없으니 g 대기도 없다",
    "web/secwin.js": "조수 고르개가 열려 초점이 그 안에 있는 동안만 받고, 그때는 글자를 창 잡기 단계에서 모두 멈춘다 — 키 층이 g 를 받지 못한다",
    "plugins/meetings/web/photos.js": "사진과 글 견주기 창이 열린 동안 창 잡기 단계에서 글쇠를 모두 멈춘다 — 키 층이 g 를 받지 못한다",
    "web/talkmedia.js": "그림 덮개가 열린 동안 창 잡기 단계에서 글쇠를 모두 멈춘다 — 키 층이 g 를 받지 못한다",
}

_MOD_NAMES = {"Ctrl": "Ctrl", "Cmd": "Ctrl", "Meta": "Ctrl", "Alt": "Alt"}


def _chars(part):
    """키 칸 하나의 글자(ASCII 한 글자, `a – b` 범위는 편다) — 소문자로."""
    out, k = set(), 0
    while k < len(part):
        x = part[k]
        if x == "–" and 0 < k < len(part) - 1 and len(part[k - 1]) == 1 and len(part[k + 1]) == 1:
            out |= {chr(c) for c in range(ord(part[k - 1]), ord(part[k + 1]) + 1)}
        elif len(x) == 1 and 32 < ord(x) < 127:
            out.add(x.lower())
        k += 1
    return out


def _parts(r):
    return [p for p in (r.keys, r.alt) if p]


def bare_keys(r):
    """줄의 맨 글자 — 수정자(Ctrl·Alt) 없는 칸의 글자. `g` 다음 글자 줄(`g r`·`g 9`)은 `g` 만."""
    out = set()
    for p in _parts(r):
        if any(x in _MOD_NAMES for x in p):
            continue
        if len(p) == 2 and p[0] == "g":
            out.add("g")
            continue
        out |= _chars(p)
    return out


def combo_keys(r):
    """줄의 조합 키 — (수정자 묶음, 글자) 집합."""
    out = set()
    for p in _parts(r):
        mods = frozenset(_MOD_NAMES[x] for x in p if x in _MOD_NAMES)
        if mods:
            out |= {(mods, c) for c in _chars(p)}
    return out


def owners(r):
    return r.by or (LAYER,)


def in_layer(r):
    return LAYER in owners(r)


def _local_name(mods, c):
    return "+".join(sorted(mods)) + "+" + c if mods else c


ROWS = keytable.all_rows()
GLOBAL = set().union(*(bare_keys(r) for r in ROWS if in_layer(r) and (r.grp == "어디서나" or r.when == "bar"))) | {"g"}


@functools.cache
def _scan():
    """훑개의 결과 — 5초 남짓 걸려 처음 쓰는 시험이 낸다. 모듈 머리에서 재면 시험을 모으는 xdist 워커마다 낸다(이슈 #20770)."""
    return keyscan.scan()


def _whole(path):
    return [h for h in _scan().get(path, []) if h.whole]


def _taken(path):
    """파일의 화면 전체 처리기가 받는 키 — (맨 글자 집합, 조합 키 집합), `LOCAL` 을 뺀다."""
    loc = LOCAL.get(path, {})
    bare = {c for h in _whole(path) for c in h.bare if c not in loc}
    combo = {(m, c) for h in _whole(path) for m, c in h.combos if _local_name(m, c) not in loc}
    return bare, combo


def _files():
    return [p for p in _scan() if p != LAYER and _whole(p)]


def test_scanner_sees_the_known_handlers():
    """훑개 그물 — 알려진 처리기의 키를 뽑는다(훑개가 고장 나 빈손으로 초록을 내지 않게)."""
    assert {"j", "k"} <= _taken("web/made.js")[0]
    assert {"n", "q", "x", "c", "[", "]"} <= _taken("plugins/dbbench/web/dbbench.js")[0]
    assert {"p", "m", "s", "t", "f", "1"} <= _taken("plugins/gitbench/web/gitbench.js")[0]
    assert (frozenset({"Ctrl"}), "k") in _taken("web/palette.js")[1]
    assert [h for h in _scan()[LAYER] if h.whole and len(h.bare) > 20]
    unresolved = [f"{h.path}:{h.line}" for hs in _scan().values() for h in hs if h.whole and not h.body]
    assert not unresolved, f"처리기 몸을 못 찾았다(이름 처리기의 정의를 훑개가 모른다): {unresolved}"


def test_local_has_reasons_and_is_live():
    bad = []
    for path, keys in LOCAL.items():
        bare = {c for h in _whole(path) for c in h.bare}
        combo = {_local_name(m, c) for h in _whole(path) for m, c in h.combos}
        for k, why in keys.items():
            if not why.strip():
                bad.append(f"{path} 「{k}」: LOCAL 에 까닭이 없다 — 까닭을 적거나 표에 줄을 둬라")
            elif k not in bare | combo:
                bad.append(f"{path} 「{k}」: 더는 뽑히지 않는 LOCAL 항목이다 — 지워라")
    assert not bad, "\n".join(bad)


def test_no_g_wait_has_reasons_and_is_live():
    bad = [f"{p}: NO_G_WAIT 에 까닭이 없다" for p, why in NO_G_WAIT.items() if not why.strip()]
    bad += [f"{p}: 맨 글자를 받지 않는 파일이다 — NO_G_WAIT 에서 지워라" for p in NO_G_WAIT
            if not any(c.isalnum() for c in _taken(p)[0])]
    assert not bad, "\n".join(bad)


def test_by_paths_exist():
    files = set(keyscan.target_files())
    bad = [f"{r.keys} by {p}: 대상 파일이 아니다 — 저장소 상대 경로로 적어라" for r in ROWS for p in r.by if p not in files]
    assert not bad, "\n".join(bad)


def test_r1_screen_keys_are_in_the_table():
    """R1 — 키 층 밖 파일이 화면 전체에서 받는 키는 그 파일을 `by` 에 둔 줄에 있다."""
    bad = []
    for path in _files():
        mine = [r for r in ROWS if path in r.by]
        have = set().union(*(bare_keys(r) for r in mine)) if mine else set()
        have_c = set().union(*(combo_keys(r) for r in mine)) if mine else set()
        bare, combo = _taken(path)
        for c in sorted(bare - have):
            line = min(h.line for x in _whole(path) for h in x.hits if h.char.lower() == c and not h.mods)
            bad.append(f"R1 {path}:{line} 「{c}」: 화면 전체에서 받는 키인데 표에 없다 — "
                       f"keytable 에 by=(\"{path}\",) 줄을 더해라(when·where 로 그 화면을 가린다)")
        for m, c in sorted(combo, key=lambda x: (sorted(x[0]), x[1])):
            if not any(c == cc and m <= mm for mm, cc in have_c):
                bad.append(f"R1 {path} 「{'+'.join(sorted(m))}+{c}」: 화면 전체에서 받는 조합 키인데 표에 없다 — "
                           f"keytable 에 by=(\"{path}\",) 줄을 더해라")
    assert not bad, "\n".join(bad)


def test_r2_hides_are_declared():
    """R2 — 키 층 밖 줄이 「어디서나」 글자를 가리면 `hides` 에 적고 `when` 을 채운다. `hides` 는 그 줄 글자이자 「어디서나」 글자다."""
    bad = []
    for r in ROWS:
        if in_layer(r):
            if r.hides:
                bad.append(f"R2 {r.keys} 「{r.d}」: 키 층 줄에 hides 가 있다 — 가림은 화면 줄만 적는다")
            continue
        over = bare_keys(r) & GLOBAL
        if over - set(r.hides):
            bad.append(f"R2 {r.keys} 「{r.d}」({', '.join(r.by)}): 「어디서나」 글자 {sorted(over - set(r.hides))} 를 가린다 — "
                       f"hides 에 적어라(결정 20292.1 — 표에 적은 가림만 허용)")
        if over and not r.when:
            bad.append(f"R2 {r.keys} 「{r.d}」: 「어디서나」 글자를 가리는데 when 이 비었다 — 그 화면을 가리는 선택자를 적어라")
        for h in r.hides:
            if h not in GLOBAL:
                bad.append(f"R2 {r.keys} hides 「{h}」: 「어디서나」 글자가 아니다 — 지워라")
            if h not in bare_keys(r):
                bad.append(f"R2 {r.keys} hides 「{h}」: 그 줄 글자가 아니다 — 지워라")
    assert not bad, "\n".join(bad)


def _page_calls(path):
    """.py 의 `ui.page(…)` 호출들 — ast."""
    tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "page" and isinstance(n.func.value, ast.Name) and n.func.value.id == "ui"]


def _kw_off(call, name):
    """키워드 `name` 이 있고 상수 True 가 아니다(`sendkey=False`·`sendkey=not stream`)."""
    for k in call.keywords:
        if k.arg == name:
            return not (isinstance(k.value, ast.Constant) and k.value.value is True)
    return False


_PYS = sorted(p.relative_to(ROOT).as_posix() for p in list(ROOT.glob("*.py")) + list(ROOT.glob("plugins/*/*.py"))
              if p.name not in ("ui.py", "keytable.py"))


def test_r3_hidden_p_m_drop_the_tooltip_key():
    """R3 — `p`·`m` 을 가린 화면은 그 화면을 내는 `.py` 의 `ui.page(` 가 `sendkey`·`markkey` 를 끈다."""
    bad = []
    for r in ROWS:
        for key, kw in (("p", "sendkey"), ("m", "markkey")):
            if key not in r.hides:
                continue
            for b in r.by:
                base = pathlib.PurePosixPath(b).name
                pys = [b] if b.endswith(".py") else [p for p in _PYS if base in (ROOT / p).read_text(encoding="utf-8")]
                if not any(_kw_off(c, kw) for p in pys for c in _page_calls(p)):
                    bad.append(f"R3 {b} 「{key}」: 「어디서나」 {key} 를 가리는데 그 화면의 ui.page( 에 {kw}=False 가 없다"
                               f"({', '.join(pys) or '싣는 .py 를 못 찾음'}) — 툴팁 끝 키가 거짓을 말한다")
    assert not bad, "\n".join(bad)


def test_r4_screen_letters_wait_for_g():
    """R4 — 맨 글자·숫자를 받는 화면 처리기는 처리기마다(몸이나 부르는 함수에서) `g` 대기(`body.hk-g`) 중에 비킨다."""
    bad = []
    for path in _files():
        if path in NO_G_WAIT:
            continue
        loc = LOCAL.get(path, {})
        for h in _whole(path):
            mine = sorted(c for c in h.bare if c.isalnum() and c not in loc)
            if not mine or h.src is None:
                continue
            if "hk-g" not in keyscan.follow(h.src, h.a, h.b):     # 처리기 몸과 그 몸이 부르는 함수 두 겹 — 파일 글자만으로는 안 된다
                bad.append(f"R4 {path}:{h.line} {mine}: 맨 글자를 받는데 이 처리기가 g 대기를 안 본다 — "
                           "처리기 머리에 if (document.body.classList.contains('hk-g')) return; 을 더해라")
    assert not bad, "\n".join(bad)


def _layer_cases():
    """키 층 끝 처리기 `switch(c)` 의 `case` 글자."""
    src = keyscan._srcs(LAYER)[0]
    main = max((h for h in _scan()[LAYER] if h.whole), key=lambda h: len(h.body))
    at = src.c.index(main.body)
    sw = re.search(r"\bswitch\s*\(\s*c\s*\)\s*\{", src.c[at:at + len(main.body)])
    brace = at + sw.end() - 1
    return set(re.findall(r"\bcase\s*'(.)'\s*:", src.c[brace:src.close[brace]]))


def test_r5_layer_cases_and_table_agree():
    """R5 — 키 층 `case` 글자마다 키 층 줄이 있고, 표 줄의 맨 글자는 그 줄 주인에서 뽑힌다(표에만 남은 키를 잡는다)."""
    bad = []
    cases = _layer_cases()
    layer_keys = set().union(*(bare_keys(r) for r in ROWS if in_layer(r)))
    for c in sorted(cases - layer_keys):
        bad.append(f"R5 {LAYER} case '{c}': 키 층이 받는데 키 층 줄(by 가 빈 줄)이 없다 — keytable 에 줄을 더해라")
    got = {p: {c for h in hs for c in h.bare} | {c for h in hs for _m, c in h.combos} for p, hs in _scan().items()}
    for r in ROWS:
        for c in sorted(bare_keys(r)):
            if not any(c in got.get(o, set()) for o in owners(r)):
                bad.append(f"R5 {r.keys} 「{r.d}」: 「{c}」 를 주인({', '.join(owners(r))})이 받지 않는다 — "
                           "사라진 키면 줄을 지우고, 다른 스크립트가 받으면 by 를 고쳐라")
    assert not bad, "\n".join(bad)


def test_r6_one_owner_per_screen_key():
    """R6 — 키 층 밖 줄 둘이 같은 글자·같은 `when` 인데 주인이 다르면 한 화면에서 두 처리기가 같은 키를 받는다."""
    bad = []
    outs = [r for r in ROWS if not in_layer(r)]
    for i, a in enumerate(outs):
        for b in outs[i + 1:]:
            same = bare_keys(a) & bare_keys(b)
            if same and a.when == b.when and set(a.by) != set(b.by):
                bad.append(f"R6 {sorted(same)} when {a.when!r}: {', '.join(a.by)} 와 {', '.join(b.by)} 가 같은 화면에서 같은 키를 받는다")
    assert not bad, "\n".join(bad)


def test_r7_letters_are_read_by_physical_key():
    """R7 — 처리기에서 `e.key` 를 영문 글자와 바로 비교하면 한글 자판에서 안 먹는다. 같은 줄에서 같은 글자를 `e.code` 로도 보면
    (`k === 'r' || e.code === 'KeyR'`) 물리 자리 폴백이라 된다."""
    hits = [x for hs in _scan().values() for h in hs if h.whole for x in h.hits]
    phys = {(x.path, x.line, x.char.lower()) for x in hits if not x.raw}
    bad = sorted({f"R7 {x.path}:{x.line} 「{x.char}」: e.key 를 글자와 바로 비교한다 — 한글 자판에서 안 먹는다. "
                  "window._kb0.ch(e)(물리 자리 e.code)로 읽어라"
                  for x in hits if x.raw and re.fullmatch(r"[A-Za-z]", x.char)
                  and (x.path, x.line, x.char.lower()) not in phys})
    assert not bad, "\n".join(bad)


def _cls_in(src, cls):
    """화면 스크립트가 클래스 `cls` 를 다나 — 글 안 낱말로. Git 작업대는 `pfx()` 가 `gb-` 를 앞에 붙여 다니 뗀 이름도 본다."""
    word = lambda n: re.search(rf"(?<![\w-]){re.escape(n)}(?![\w-])", src)
    if "function pfx(" in src:     # `h(…, {class: …})` 는 모두 pfx 를 거친다 — 맨 이름은 classList 로 바로 단 것만 산다
        return bool((cls.startswith("gb-") and word(cls[3:]))
                    or re.search(rf"classList\.(?:add|toggle)\(\s*['\"]{re.escape(cls)}['\"]", src))
    return bool(word(cls))


def test_r8_when_classes_exist_on_the_screen():
    """R8 — 화면 줄 `when` 의 클래스는 그 줄 `by` 스크립트나 그 화면을 내는 `.py` 가 실제로 다는 이름이다.
    틀린 선택자는 늘 거짓이라 가림도 화면 줄도 조용히 사라진다(브라우저 확인이 찾은 `.panes.diffmode` — 실제는 `.gb-panes.gb-diffmode`)."""
    bad = []
    for r in ROWS:
        if not r.by or not r.when or r.when in ("rows", "bar", "dfold"):
            continue
        srcs = [(ROOT / b).read_text(encoding="utf-8") for b in r.by]
        base = [pathlib.PurePosixPath(b).name for b in r.by]
        srcs += [(ROOT / p).read_text(encoding="utf-8") for p in _PYS
                 if any(n in (ROOT / p).read_text(encoding="utf-8") for n in base)]
        for cls in re.findall(r"\.([A-Za-z_][\w-]*)", re.sub(r"\[[^\]]*\]|:[\w-]+(\([^)]*\))?", "", r.when)):
            if not any(_cls_in(s, cls) for s in srcs):
                bad.append(f"R8 {r.keys} 「{r.d}」 when {r.when!r}: 클래스 .{cls} 를 {', '.join(r.by)} 가 달지 않는다 — 화면에서 늘 거짓이다")
    assert not bad, "\n".join(bad)

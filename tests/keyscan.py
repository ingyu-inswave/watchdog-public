"""화면 스크립트의 키 처리기 훑기(이슈 #20292) — 키 표 대조 시험(`test_key_registry.py`)과 겹친 층 Esc 시험이 같이 쓴다.

파서가 아니라 글자 걷기다(`helpers._js_mask` 위에 선다). 하는 일은 셋이다.

- 대상 파일 찾기 — `web/*.js`, `plugins/*/web/*.js`, 그리고 `keydown` 이 든 `.py`(`<script>` 로 키 처리기를 싣는 화면).
  `.py` 는 파이썬 문자열 상수(ast)에서 `addEventListener` 와 `keydown` 이 든 것만 JS 로 읽는다.
- 처리기 몸 찾기 — `<대상>.addEventListener('keydown', <함수식 | 이름>, …)`. 대상이 창·문서(`window`·`document`·
  `top.document`·`parent.document`·`document.body`, 그리고 그 별명 `var W = window`·`var doc = W.document`)면 화면 전체
  처리기(`whole`), 아니면 요소 처리기다. 이름이면 같은 글의 `function 이름(`·`이름 = function`·`이름 = (…) =>` 몸을 찾는다.
  몸은 `{` 부터 짝 맞는 `}` 까지 — 문자열·템플릿·정규식·주석 안 괄호는 세지 않는다(`_js_mask`).
- 키 뽑기 — 몸 안에서 키 읽기(`e.key`, `e.code`, `ch(e)`·`_kb0.ch(e)`·`chOf(e)`·`letter(e)`, `{ch: …}` 를 받은 `o.ch`,
  그 값을 받은 변수)와 한 글자를 비교한 자리(`=== 'x'`·`!== 'x'`·`case 'x':`·`'xy'.indexOf(c)`·`/^[1-4]$/.test(c)`·
  키 맵 `{ t: …, '.': … }[c]`·`e.code === 'KeyN'`·`/^Digit[1-3]$/.test(e.code)`). 몸이 이벤트(나 `{ch: …}`)를 넘기는
  함수는 두 겹까지 따라 들어간다 — 같은 글에 없으면 대상 파일 전체에서 이름이 하나뿐인 정의로(`S.jumpKey(e)`).
  같은 문장에 `ctrlKey`·`metaKey`·`altKey` 가 부정 없이 걸리면 조합 키로 따로 모은다(부정 비교 `!==`·`!/…/.test` 문장의
  수정자는 「아니면 비킨다」 가드라 세지 않는다).
"""
import ast
import dataclasses
import functools
import pathlib
import re

from helpers import JsScanError, _js_mask

ROOT = pathlib.Path(__file__).resolve().parent.parent
KEY_LAYER = "web/keys.js"

_WINDOWS = {"window", "self", "globalThis", "top", "parent"}
_DOCS = {"document", "top.document", "parent.document", "window.document", "document.body", "document.documentElement"}

_LISTEN = re.compile(r"""((?:[\w$]+\s*\.\s*)*[\w$]+)\s*\.\s*addEventListener\(\s*(['"])keydown\2\s*,\s*""")
_ALIAS = re.compile(r"(?<![\w$.])([\w$]+)\s*=(?![=>])\s*((?:[\w$]+\.)?[\w$]+)\s*(?=[,;\n)])")
_ASSIGN = re.compile(r"(?<![\w$.])([\w$]+)\s*=(?![=>])\s*([^;,\n]*)")
_FUNC = r"(?:async\s+)?function\b\s*\*?\s*[\w$]*\s*\(([^()]*)\)"
_ARROW = r"(?:async\s+)?(\([^()]*\)|[\w$]+)\s*=>\s*"
# 키를 읽는 함수 — kbdbase `ch`, 화면마다의 물리 자리 함수(이름이 달라도 몸에 `ch(`·`.code` 가 들면 더한다)
_READ_FUNCS = ("ch", "chOf", "letter", "keyOf", "keyChar", "charOf")
_MODS = (("ctrlKey", "Ctrl"), ("metaKey", "Ctrl"), ("altKey", "Alt"))
_NO_FOLLOW = {"preventDefault", "stopPropagation", "stopImmediatePropagation", "String", "Number", "Boolean",
              "closest", "contains", "querySelector", "querySelectorAll", "test", "indexOf", "includes", "isEdit"}
_DEPTH = 2
_BROAD = 12          # 글자 범위 정규식이 이보다 넓으면 키 묶음이 아니라 「아무 글자」다


@dataclasses.dataclass(frozen=True)
class Hit:
    char: str            # 비교한 글자 그대로(고를 때 소문자로)
    mods: frozenset      # {"Ctrl", "Alt"} 가운데 같은 문장에 부정 없이 걸린 것
    raw: bool            # `e.key` 를 바로 읽었다(물리 자리가 아니다 — 한글 자판에서 안 먹는다)
    path: str            # 그 비교가 있는 파일(따라 들어간 함수면 그 함수의 파일)
    line: int


@dataclasses.dataclass
class Handler:
    path: str            # 저장소 상대 경로
    line: int            # addEventListener 줄
    target: str          # 대상 글 그대로
    whole: bool          # 화면 전체(창·문서) 처리기인가
    body: str            # 처리기 몸(주석만 지운 글). 이름을 못 찾으면 ""
    hits: list
    src: object = dataclasses.field(default=None, repr=False, compare=False)   # 몸이 든 _Src(몸을 못 찾으면 None)
    a: int = 0           # 몸 자리 [a, b) — src.c 안
    b: int = 0

    @property
    def bare(self):
        """맨 글자(조합 키가 아닌) — 소문자로."""
        return {h.char.lower() for h in self.hits if not h.mods}

    @property
    def combos(self):
        """조합 키 — (수정자 묶음, 소문자 글자)."""
        return {(h.mods, h.char.lower()) for h in self.hits if h.mods}


@dataclasses.dataclass
class _Src:
    path: str
    c: str               # 주석만 지운 글(문자열은 남는다)
    m: str               # 주석·문자열을 다 지운 글(괄호 세기)
    close: dict
    line0: int
    starts: list

    def line_of(self, i):
        lo, hi = 0, len(self.starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.starts[mid] <= i:
                lo = mid
            else:
                hi = mid - 1
        return self.line0 + lo + 1


def target_files(root=ROOT):
    """대상 파일 — 저장소 상대 경로, 이름순."""
    out = sorted(p for p in (root / "web").glob("*.js"))
    out += sorted(p for p in root.glob("plugins/*/web/*.js"))
    out += sorted(p for p in list(root.glob("*.py")) + list(root.glob("plugins/*/*.py"))
                  if "keydown" in p.read_text(encoding="utf-8"))
    return [p.relative_to(root).as_posix() for p in out]


def js_pieces(path, root=ROOT):
    """(JS 글, 파일 안 시작 줄 번호-1) 목록 — `.js` 는 파일 하나, `.py` 는 키 처리기가 든 문자열 상수마다."""
    src = (root / path).read_text(encoding="utf-8")
    if not path.endswith(".py"):
        return [(src, 0)]
    return [(n.value, n.lineno - 1) for n in ast.walk(ast.parse(src))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and "addEventListener" in n.value and "keydown" in n.value]


def _closers(m):
    close, stack = {}, []
    for k, c in enumerate(m):
        if c in "({[":
            stack.append((c, k))
        elif c in ")}]":
            if not stack or "({[".index(stack[-1][0]) != ")}]".index(c):
                raise JsScanError(f"괄호가 안 맞는다: {k}번째 글자 {c!r}")
            close[stack.pop()[1]] = k
    if stack:
        raise JsScanError(f"안 닫힌 괄호 {len(stack)}개")
    return close


@functools.lru_cache(maxsize=None)
def _srcs(path, root=ROOT):
    out = []
    for js, line0 in js_pieces(path, root):
        m = _js_mask(js)
        out.append(_Src(path, _js_mask(js, strings=False), m, _closers(m), line0,
                        [0] + [k + 1 for k, ch_ in enumerate(js) if ch_ == "\n"]))
    return tuple(out)


def _params(text):
    return {p.strip().split("=")[0].strip() for p in text.strip("()").split(",") if p.strip()}


def _def_in(src, name, at=None):
    """src 안 이름 함수 정의 (몸 시작, 끝, 매개변수 집합) — 없으면 None. 같은 이름 정의가 여럿이면(닫힘 안의 같은 이름 도우미)
    `at` 앞의 가장 가까운 정의를 고른다 — 앞 정의가 없거나 `at` 이 없으면 첫 정의다."""
    n = re.escape(name)
    for rx in (rf"\bfunction\s+{n}\s*\(([^()]*)\)",
               rf"(?<![\w$]){n}\s*[=:]\s*(?:async\s+)?function\b\s*[\w$]*\s*\(([^()]*)\)"):
        fs = list(re.finditer(rx, src.c))
        if fs:
            before = [f for f in fs if at is not None and f.start() < at]
            f = before[-1] if before else fs[0]
            brace = src.m.index("{", f.end() - 1)
            return brace, src.close[brace] + 1, _params(f.group(1))
    f = re.search(rf"(?<![\w$.]){n}\s*[=:]\s*{_ARROW}\{{", src.c)
    if f:
        return f.end() - 1, src.close[f.end() - 1] + 1, _params(f.group(1))
    return None


@functools.lru_cache(maxsize=None)
def _global_defs(root=ROOT):
    """{함수 이름: [(src, 시작, 끝, 매개변수)…]} — 대상 파일 전체의 `function 이름(`·`이름: function(` 정의."""
    out = {}
    rx = re.compile(r"\bfunction\s+([\w$]+)\s*\(([^()]*)\)|(?<![\w$.])([\w$]+)\s*:\s*(?:async\s+)?function\b\s*[\w$]*\s*\(([^()]*)\)")
    for p in target_files(root):
        for s in _srcs(p, root):
            for f in rx.finditer(s.c):
                brace = s.m.find("{", f.end() - 1)
                if brace < 0 or brace not in s.close:
                    continue
                name = f.group(1) or f.group(3)
                out.setdefault(name, []).append((s, brace, s.close[brace] + 1, _params(f.group(2) or f.group(4) or "")))
    return out


def _aliases(c):
    """창·문서 별명 — `var W = window`, `D = document`, `doc = W.document`. 몇 번 돌려 별명의 별명도 잡는다."""
    wins, docs = set(_WINDOWS), set(_DOCS)
    pairs = _ALIAS.findall(c)
    for _ in range(3):
        for name, rhs in pairs:
            if rhs in wins:
                wins.add(name)
            elif rhs in docs or (rhs.endswith(".document") and rhs.split(".")[0] in wins):
                docs.add(name)
    return wins, docs


def _readers(body, file_c):
    """키 읽기 식 정규식 셋 — (글자 읽기, `.key` 를 바로 읽은 것, 물리 자리 `.code` 읽기)."""
    funcs = set(_READ_FUNCS)
    for f in re.finditer(r"\bfunction\s+([\w$]+)\s*\(\s*[\w$]+\s*\)\s*\{([^{}]{0,400})\}", file_c):
        if re.search(r"\bch\s*\(|\.code\b", f.group(2)):
            funcs.add(f.group(1))
    fn = "|".join(sorted(map(re.escape, funcs), key=len, reverse=True))
    call = rf"(?:[\w$]+\.)*(?:{fn})\s*\(\s*[\w$]+\s*\)"
    key = r"[\w$]+\.key\b"
    prop = r"[\w$]+\.ch\b(?!\s*\()"                      # `keyOf({ch: …})` 를 받은 쪽의 `o.ch`
    code = r"[\w$]+\.code\b"
    names, raw_names, code_names, phys = set(), set(), set(), set()
    for v in _ASSIGN.finditer(body):
        rhs = v.group(2)
        if re.search(call, rhs) or re.search(prop, rhs):
            names.add(v.group(1))
            phys.add(v.group(1))
        elif re.search(r"\.key\b(?!\s*\.\s*(?:length|startsWith|indexOf))", rhs):
            names.add(v.group(1))
            raw_names.add(v.group(1))
            if re.search(r"\.code\b", rhs):
                phys.add(v.group(1))                 # `e.key` 가 글자가 아니면 `e.code` 로 — 물리 자리 폴백이다
        elif re.search(r"\.code\b", rhs) and not re.search(r"\.code\s*\.", rhs):
            code_names.add(v.group(1))
            if v.group(1) in names:
                phys.add(v.group(1))                 # `k = e.key; k = … CODES[e.code] …` — 다시 받은 값이 물리 자리다
    raw_names -= phys

    def name_rx(ns):
        alt = "|".join(sorted(map(re.escape, ns), key=len, reverse=True))
        return rf"(?<![\w$.])(?:{alt})(?![\w$])(?!\s*[(\[])(?!\s*\.(?!\s*toLowerCase))"

    def wrap(parts):
        one = "(?:" + "|".join(parts) + r")(?:\s*\.\s*toLowerCase\(\))?"
        return rf"(?:String\(\s*{one}\s*(?:\|\|\s*(?:''|\"\"))?\s*\)|\(\s*{one}\s*\|\|\s*(?:''|\"\")\s*\)|{one})"

    rd = wrap([key, call, prop] + ([name_rx(names)] if names else []))
    raw = wrap([key] + ([name_rx(raw_names)] if raw_names else []))
    cd = wrap([code] + ([name_rx(code_names)] if code_names else []))
    return rd, raw, cd


def _mod_names(body):
    """수정자를 담은 변수 — `mod = e.ctrlKey || e.metaKey`, `cs = e.ctrlKey && e.shiftKey && !e.altKey`(모두 `&&` 면 부정이 아닌 것)."""
    out = {}
    for v in _ASSIGN.finditer(body):
        got = {lab for p, lab in _MODS if re.search(rf"\b[\w$]+\.{p}\b", v.group(2))}
        if "!" in v.group(2):
            got = set() if "||" in v.group(2) or "(" in v.group(2) else set(_mods_in(v.group(2), {}))
        if got:
            out[v.group(1)] = got
    return out


def _stmt(bm, i):
    """i 를 품은 문장 자리 — 앞뒤로 가장 가까운 `;`·`{`·`}`(문자열 밖) 사이."""
    s = max(bm.rfind(x, 0, i) for x in ";{}") + 1
    ends = [j for j in (bm.find(x, i) for x in ";{}") if j >= 0]
    return s, (min(ends) if ends else len(bm))


def _mods_in(seg, modvars):
    got = set()
    for p, lab in _MODS:
        for x in re.finditer(rf"\b[\w$]+\.{p}\b", seg):
            if not seg[:x.start()].rstrip().endswith("!"):
                got.add(lab)
    for name, labs in modvars.items():
        for x in re.finditer(rf"(?<![\w$.]){re.escape(name)}(?![\w$])", seg):
            if not seg[:x.start()].rstrip().endswith("!"):
                got |= labs
    return frozenset(got)


def _conj_mods(c, m, s, e, i, modvars):
    """문장 [s, e) 안 i 자리 비교에 `&&` 로 걸린 수정자 — 괄호를 한 겹씩 올라가며, 겹마다 `||`·`?`·`:` 로 나뉜
    조각 가운데 i 를 품은 조각의 맨 겹 글만 본다(안쪽 다른 괄호는 그 조각의 일이 아니다)."""
    # i 를 품은 괄호들(안쪽부터)
    groups, stack = [], []
    for k in range(s, e):
        ch_ = m[k]
        if ch_ == "(":
            stack.append(k)
        elif ch_ == ")" and stack:
            o = stack.pop()
            if o < i < k:
                groups.append((o + 1, k))
    groups.append((s, e))
    got = set()
    for gs, ge in groups:
        # 이 겹의 조각 나누기
        depth, cut, pieces = 0, gs, []
        for k in range(gs, ge):
            ch_ = m[k]
            if ch_ in "([{":
                depth += 1
            elif ch_ in ")]}":
                depth -= 1
            elif depth == 0 and (m.startswith("||", k) or ch_ in "?:") and not m.startswith("||", k - 1):
                pieces.append((cut, k))
                cut = k + (2 if m.startswith("||", k) else 1)
        pieces.append((cut, ge))
        ps, pe = next(((a, b) for a, b in pieces if a <= i < b), (gs, ge))
        # 조각의 맨 겹 글(안쪽 괄호는 지운다)
        flat, depth = [], 0
        for k in range(ps, pe):
            ch_ = m[k]
            if ch_ == "(":
                depth += 1
                flat.append(" " if depth > 1 else ch_)
                continue
            if ch_ == ")":
                depth -= 1
                flat.append(" " if depth > 0 else ch_)
                continue
            flat.append(" " if depth > 0 else c[k])
        got |= _mods_in("".join(flat), modvars)
        # 옆 조각의 수정자 묶음 `(e.ctrlKey || e.metaKey)` — 부정이 없으면 그 비교와 함께다
        for x in re.finditer(r"(!\s*)?\(\s*([\w$]+\.\w+Key(?:\s*\|\|\s*[\w$]+\.\w+Key)*)\s*\)", c[ps:pe]):
            if not x.group(1) and not (ps + x.start() < i < ps + x.end()):
                got |= {lab for p, lab in _MODS if re.search(rf"\.{p}\b", x.group(2))}
    return frozenset(got)


def _guard_mods(src, a, b):
    """몸 맨 앞 가드 `if (… || !(e.ctrlKey || e.metaKey)) return` — 그 몸의 비교는 모두 그 수정자와 함께다."""
    got = set()
    for g in re.finditer(r"\bif\s*\(", src.c[a:b]):
        op = a + g.end() - 1
        cl = src.close.get(op)
        if cl is None or not re.match(r"\s*\{?\s*return\s*(?:;|null\b|false\b|''|\"\"|\}|\n)", src.c[cl + 1:cl + 24]):
            continue
        cond, cm = src.c[op + 1:cl], src.m[op + 1:cl]
        # 맨 겹 `||` 갈래 가운데 `!e.ctrlKey`·`!(e.ctrlKey || e.metaKey)` 하나뿐인 갈래만 — `!e.altKey && …` 는 가드가 아니다
        depth, cut, alts = 0, 0, []
        for k, ch_ in enumerate(cm):
            if ch_ in "([{":
                depth += 1
            elif ch_ in ")]}":
                depth -= 1
            elif depth == 0 and cm.startswith("||", k) and not cm.startswith("||", k - 1):
                alts.append(cond[cut:k])
                cut = k + 2
        alts.append(cond[cut:])
        for one in alts:
            x = re.fullmatch(r"\s*!\s*(?:\(\s*([\w$]+\.\w+Key(?:\s*\|\|\s*[\w$]+\.\w+Key)*)\s*\)|([\w$]+\.\w+Key))\s*", one)
            if x:
                got |= {lab for p, lab in _MODS if re.search(rf"\.{p}\b", x.group(1) or x.group(2))}
    return frozenset(got)


def _class_chars(cls):
    out, k = set(), 0
    while k < len(cls):
        if cls[k] == "\\" and k + 1 < len(cls):
            out.add(cls[k + 1])
            k += 2
        elif k + 2 < len(cls) and cls[k + 1] == "-":
            out |= {chr(x) for x in range(ord(cls[k]), ord(cls[k + 2]) + 1)}
            k += 3
        else:
            out.add(cls[k])
            k += 1
    return out


def _literal_keys(src, at):
    """객체 리터럴 `{` 자리 at 의 맨 위 키 이름들."""
    end = src.close[at]
    out, depth, seg = [], 0, at + 1
    for k in range(at + 1, end + 1):
        ch_ = src.m[k]
        if k == end or (depth == 0 and ch_ == ","):
            km = re.match(r"\s*(?:([\w$]+)|(['\"])([^'\"]*)\2)\s*:", src.c[seg:k])
            if km:
                out.append(km.group(1) if km.group(1) is not None else km.group(3))
            seg = k + 1
        elif ch_ in "({[":
            depth += 1
        elif ch_ in ")}]":
            depth -= 1
    return out


def _code_char(s):
    """`KeyN` → n, `Digit3` → 3, 그 밖 ''."""
    x = re.fullmatch(r"Key([A-Z])|Digit([0-9])", s)
    return (x.group(1) or x.group(2)).lower() if x else ""


def _hits(src, a, b, params, depth=0, seen=frozenset()):
    body, bm = src.c[a:b], src.m[a:b]
    rd, raw, cd = _readers(body, src.c)
    raw_rx = re.compile(raw)
    modvars = _mod_names(body)
    guard = _guard_mods(src, a, b)
    found = []

    def add(ch_, i, expr, neg=False):
        if len(ch_) != 1 or ch_.isspace():
            return
        s, e = _stmt(bm, i)
        mods = frozenset() if neg else _conj_mods(src.c, src.m, a + s, a + e, a + i, modvars)
        found.append(Hit(ch_, mods | guard, bool(raw_rx.fullmatch(expr.strip())), src.path, src.line_of(a + i)))

    q = r"""(?P<q>['"])(?P<k>\\?[^'"\\]|\\\\)(?P=q)"""
    lit = lambda x: x.group("k")[-1]            # `'\\'` 꼴은 뒤 글자
    for x in re.finditer(rf"(?P<r>{rd})\s*(?P<op>[!=])==?\s*{q}", body):
        add(lit(x), x.start("k"), x.group("r"), x.group("op") == "!")
    for x in re.finditer(rf"{q}\s*(?P<op>[!=])==?\s*(?P<r>{rd})", body):
        add(lit(x), x.start("k"), x.group("r"), x.group("op") == "!")
    for x in re.finditer(rf"\bswitch\s*\(\s*(?P<r>{rd})\s*\)\s*\{{", body):
        sw = a + x.end() - 1
        for y in re.finditer(rf"\bcase\s*{q}\s*:", src.c[sw:src.close[sw]]):
            add(lit(y), sw - a + y.start("k"), x.group("r"))
    for x in re.finditer(rf"""(?P<q>['"])(?P<s>[^'"\n]+)(?P=q)\s*\.\s*(?:indexOf|includes)\(\s*(?P<r>{rd})\s*\)""", body):
        for ch_ in x.group("s"):
            add(ch_, x.start("s"), x.group("r"))
    for x in re.finditer(rf"(?P<neg>!\s*)?/\^\[(?P<s>[^\]]+)\]\$/\w*\s*\.\s*test\(\s*(?P<r>{rd})\s*\)", body):
        if len(_class_chars(x.group("s"))) > _BROAD:
            continue                                 # 아무 글자나(`/^[a-z0-9]$/` — g 다음 글자 넘기기·표지 글자)는 키 하나가 아니다
        for ch_ in sorted(_class_chars(x.group("s"))):
            add(ch_, x.start("s"), x.group("r"), bool(x.group("neg")))
    for x in re.finditer(rf"(?<![\w$.])(?P<n>[\w$]+)\s*\[\s*(?P<r>{rd})\s*\]", body):
        d = re.search(rf"(?<![\w$.]){re.escape(x.group('n'))}\s*=\s*\{{", src.c)
        if d:
            for name in _literal_keys(src, d.end() - 1):
                add(name, x.start("n"), x.group("r"))
    # 물리 자리(`e.code`) — 글자는 `Key`·`Digit` 꼬리
    for x in re.finditer(rf"(?P<r>{cd})\s*(?P<op>[!=])==?\s*(?P<q>['\"])(?P<s>(?:Key|Digit)\w)(?P=q)", body):
        add(_code_char(x.group("s")), x.start("s"), "", x.group("op") == "!")
    for x in re.finditer(rf"(?P<neg>!\s*)?/\^(?P<p>Key|Digit)\[(?P<s>[^\]]+)\]\$/\w*\s*\.\s*test\(\s*(?P<r>{cd})", body):
        if len(_class_chars(x.group("s"))) > _BROAD:
            continue                                 # `/^Key[A-Z]$/` — 물리 자리로 읽은 아무 글자도 위와 같다
        for ch_ in sorted(_class_chars(x.group("s"))):
            add(ch_.lower(), x.start("s"), "", bool(x.group("neg")))
    for x in re.finditer(rf"(?<![\w$.])(?P<n>[\w$]+)\s*\[\s*(?P<r>{cd})\s*\]", body):
        d = re.search(rf"(?<![\w$.]){re.escape(x.group('n'))}\s*=\s*\{{", src.c)
        if d:
            for name in _literal_keys(src, d.end() - 1):
                add(_code_char(name), x.start("n"), "")
    # 이벤트(나 `{ch: …}`)를 넘기는 함수 — 두 겹까지
    if depth < _DEPTH:
        ps = "|".join(map(re.escape, sorted(params))) or r"(?!)"
        for x in re.finditer(r"(?<![\w$])(?:[\w$]+\s*\.\s*)*([\w$]+)\s*\(", bm):
            name, op = x.group(1), a + x.end() - 1
            if name in _NO_FOLLOW or name in seen or name in ("function", "if", "for", "while", "switch", "return"):
                continue
            args = src.c[op + 1:src.close.get(op, op)]
            if not (re.search(rf"(?<![\w$.])(?:{ps})(?![\w$])(?!\s*\.)", args) or re.search(r"\bch\s*:", args)):
                continue
            d = _def_in(src, name)
            target = (src,) + d if d else None
            if not target:
                g = _global_defs().get(name, [])
                target = g[0] if len(g) == 1 else None
            if target and not (target[0] is src and target[1] <= op < target[2] and target[1] == a):
                s2, a2, b2, p2 = target
                found += _hits(s2, a2, b2, p2, depth + 1, seen | {name})
    return found


def _handler_at(src, x, wins, docs):
    if x.start() > 0 and src.c[x.start() - 1] in ".)]":
        whole = False                                # `foo().document` 꼴 — 요소다
    else:
        whole = re.sub(r"\s+", "", x.group(1)) in wins | docs
    call_open = src.c.index("(", src.c.index("addEventListener", x.start()))
    p = x.end()
    f = re.compile(_FUNC).match(src.c, p)
    span = None
    if f:
        brace = src.m.index("{", f.end() - 1)
        span = (brace, src.close[brace] + 1, _params(f.group(1)))
    else:
        ar = re.compile(_ARROW).match(src.c, p)
        if ar:
            e = ar.end()
            span = (e, src.close[e] + 1 if src.m[e] == "{" else src.close[call_open], _params(ar.group(1)))
        else:
            nm = re.compile(r"(?:[\w$]+\.)*([\w$]+)\s*[,)]").match(src.c, p)
            span = _def_in(src, nm.group(1)) if nm else None
    line = src.line_of(x.start())
    if span is None:
        return Handler(src.path, line, x.group(1), whole, "", [])
    a, b, params = span
    return Handler(src.path, line, x.group(1), whole, src.c[a:b], _hits(src, a, b, params), src, a, b)


def scan_file(path, root=ROOT):
    """한 파일의 keydown 처리기 목록(화면 전체와 요소 둘 다, `whole` 로 가른다)."""
    out = []
    for src in _srcs(path, root):
        wins, docs = _aliases(src.c)
        out += [_handler_at(src, x, wins, docs) for x in _LISTEN.finditer(src.c)]
    return out


def scan(root=ROOT):
    """{저장소 상대 경로: [Handler…]} — 처리기가 없는 파일은 뺀다."""
    out = {}
    for p in target_files(root):
        hs = scan_file(p, root)
        if hs:
            out[p] = hs
    return out


def whole_handlers(root=ROOT):
    """{경로: [화면 전체 처리기…]} — 겹친 층 Esc 시험이 쓴다. 처리기 몸은 `Handler.body`."""
    return {p: [h for h in hs if h.whole] for p, hs in scan(root).items() if any(h.whole for h in hs)}


_SKIP_CALLS = _NO_FOLLOW | {"function", "if", "for", "while", "switch", "return", "catch", "typeof"}


def follow(src, a, b, depth=_DEPTH, seen=frozenset()):
    """src.c[a:b] 와 그 안에서 부르는 함수 몸(같은 파일 정의, 없으면 대상 파일 전체에 하나뿐인 정의)을 `depth` 겹까지 이은 글."""
    out = [src.c[a:b]]
    if depth <= 0:
        return out[0]
    for x in re.finditer(r"(?<![\w$])(?:[\w$]+\s*\.\s*)*([\w$]+)\s*\(", src.m[a:b]):
        name = x.group(1)
        if name in _SKIP_CALLS or name in seen:
            continue
        d = _def_in(src, name, a + x.start())
        target = (src,) + d if d else None
        if not target:
            g = _global_defs().get(name, [])
            target = g[0] if len(g) == 1 else None
        if target and not (target[0] is src and target[1] <= a < target[2]):
            s2, a2, b2, _ = target
            out.append(follow(s2, a2, b2, depth - 1, seen | {name}))
    return "\n".join(out)


def _strip_blocks(src, a, b, keep):
    """src.c[a:b] 에서 `keep` 자리를 품지 않은 바깥 `{…}` 묶음을 뺀 글 — 앞서 지난 다른 갈래의 몸은 이 자리의 일이 아니다."""
    out, k = [], a
    while k < b:
        if src.m[k] == "{" and k in src.close and src.close[k] < b and not (k < keep <= src.close[k]):
            k = src.close[k] + 1
            continue
        out.append(src.c[k])
        k += 1
    return "".join(out)


@dataclasses.dataclass
class Branch:
    line: int
    src: object
    a: int               # 이 비교가 고르는 갈래 [a, b) — 조건과 그 몸(아니면 같은 묶음 끝까지)
    b: int
    prefix: str          # 처리기 머리에서 갈래 앞까지 이 자리를 지나는 글(지난 다른 갈래 몸은 뺐다)

    @property
    def text(self):
        return self.src.c[self.a:self.b]


def branches(h, rx):
    """처리기 몸에서 `rx`(예: `'Escape'` 비교)가 맞는 자리마다 그 비교가 고르는 갈래.

    - `if (… 'Escape' …) 몸` — 조건과 몸. `else if` 도 같다.
    - `if (e.key !== 'Escape' …) return;` 꼴(아니면 비킨다) — 조건부터 같은 묶음 끝까지(뒤가 Esc 갈래다).
    - 그 밖(삼항·변수에 담기 등) — 그 문장부터 같은 묶음 끝까지.
    """
    src, out = h.src, []
    if src is None:
        return out
    for x in rx.finditer(src.c, h.a, h.b):
        i = x.start()
        enc = sorted((o for o, c in src.close.items() if h.a <= o < i < c), reverse=True)   # 안쪽부터
        blk = next((o for o in enc if src.m[o] == "{"), None)
        k0, kend = (blk, src.close[blk]) if blk is not None else (h.a, h.b)
        par = [o for o in enc if o > k0 and src.m[o] == "("]
        p = par[-1] if par else None
        stop = p if p is not None else i
        s = max(src.m.rfind(c, k0 + 1 if blk is not None else h.a, stop) for c in ";{}") + 1
        s = max(s, k0 + 1 if blk is not None else h.a)
        a, b = s, kend
        if p is not None and re.search(r"\bif\s*$", src.m[s:p]):
            j = src.close[p] + 1
            while j < kend and src.m[j].isspace():
                j += 1
            neg = re.search(r"!==?\s*$", src.c[s:i]) or re.match(r"\S{8}\s*!==?", src.c[i:])
            if not (neg and src.c.startswith("return", j)):
                b = src.close[j] + 1 if src.m[j] == "{" else (src.m.find(";", j) + 1 or kend)
        out.append(Branch(src.line_of(i), src, a, b, _strip_blocks(src, h.a, s, s)))
    return out

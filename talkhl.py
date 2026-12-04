"""이슈 대화 면의 칠하기 — 대화 면 전용(이슈 #2245 판 2).

`/code` 의 `codeview.code_lines` 는 줄 id·번호 꼴(`<div class="l" id="L…">`)이 소비자 넷
(`_LN_RE`·`_renumber`·`_qmark_lines`·`_find_lines`)에 박혀 있어 따로 둔다(계획 갈림길 1).
여기서는 `codeview` 의 렉서 폴백·줄 가르기·칠하기 상한만 빌린다.

`codeview`·`pygments` 는 **함수 안에서** 부른다 — `sessionchat` 을 싣는 CLI 가 `codeview`
적재(57ms 실측)를 물지 않게. pygments 가 없거나 터지면 칠하지 않은 맨글로 선다.

아무것도 쓰지 않는다. 메모는 콘솔 메모리뿐이다.
"""

import difflib
import hashlib
import html
import json
import os
import re
import threading
from collections import OrderedDict

# pygments 공백 토큰 — 칠한 칸 바이트가 원문 대비 ×2.4 → ×2.0(계획 실측 ①).
# HtmlFormatter(nowrap) 는 줄 끝에서 span 을 닫으므로 한 줄 안에서만 벗기면 된다.
_WS_SPAN = re.compile(r'<span class="w">([^<]*)</span>')


def _lines(text):
    """원문 줄 목록 — `codeview._src_lines` 와 같은 셈이되 빈 글은 0줄이다
    (`_src_lines("") == [""]`, 사전 점검 P2). talkhl 이 줄을 가르는 자리는 모두 이것을 쓴다."""
    if text == "":
        return []
    import codeview
    return codeview._src_lines(text)


def lexer_for(*, name="", path="", text=""):
    """렉서 하나 또는 None. `name` 이 있으면 그 이름(「Text only」·모르는 이름은 None),
    없으면 `path` 의 basename 으로 고르고, 못 고르면 `codeview._fallback_lexer`(shebang·
    확장자 표·XML 머리). 모든 렉서는 `stripnl=False, ensurenl=True` — 줄 수를 지킨다."""
    opts = {"stripnl": False, "ensurenl": True}
    try:
        from pygments.lexers import get_lexer_by_name, get_lexer_for_filename
        from pygments.util import ClassNotFound
    except ImportError:
        return None
    if name:
        try:
            lexer = get_lexer_by_name(name, **opts)
        except ClassNotFound:
            return None
        return None if lexer.name == "Text only" else lexer
    try:
        return get_lexer_for_filename(path.rsplit("/", 1)[-1], **opts)
    except ClassNotFound:
        pass
    import codeview
    try:
        return codeview._fallback_lexer(path, text)
    except ClassNotFound:
        return None


def hl_lines(text, lexer):
    """원문 줄마다 HTML 하나(줄 태그 없이 토큰 span 만). 렉서가 없거나, 줄 수가
    `codeview.CODE_HL_MAX_LINES` 를 넘거나, 렉서 출력 줄 수가 원문과 어긋나거나,
    pygments 가 없거나 터지면 `html.escape` 한 원문 줄이다 — 줄 수는 늘 원문과 같다."""
    src = _lines(text)
    if lexer is None or not src:
        return [html.escape(l) for l in src]
    import codeview
    if len(src) > codeview.CODE_HL_MAX_LINES:
        return [html.escape(l) for l in src]
    try:
        from pygments import highlight
        from pygments.formatters import HtmlFormatter
        out = highlight(text if text.endswith("\n") else text + "\n",
                        lexer, HtmlFormatter(nowrap=True))
    except Exception:  # noqa: BLE001 — ImportError 포함, 칠하기 결함은 그 칸만 맨글
        return [html.escape(l) for l in src]
    rendered = out.split("\n")
    if out.endswith("\n"):
        rendered = rendered[:-1]
    if len(rendered) != len(src):
        return [html.escape(l) for l in src]
    return [_WS_SPAN.sub(r"\1", l) for l in rendered]


# ── 냄새 규칙(판단 53 차례 — 시안 hlx.py 를 계획 실측 ② 로 보정) ──────────────
# 결과 꼴 이름표. 「파일」은 "파일 · " + 확장자, 맨글은 "" 이다.
LABEL = {"json": "JSON", "diff": "바뀐 곳", "jstack": "Java 스택", "pystack": "Python 스택", "grep": "찾기 줄"}

_DIFF = re.compile(r'^diff --git |^@@ -\d', re.M)
_JSTACK_AT = re.compile(r'^\s+at [\w.$]+\.[\w$<>]+\(', re.M)
_JSON_HEAD = re.compile(r'\{\s*"[^"\n]+"\s*:')            # 잘린 객체 머리 — `[` 머리는 `[guard] …` 로그라 안 받는다
GREP = re.compile(r'^([\w./~-]+?\.(\w+))([:-])(\d+)([:-])(.*)$')
# 명령으로 연 파일 — 계획 실측 ②: 시안 규칙(명령 아무 데나 있는 마지막 cat 경로)은 겹명령 35건을 냈다.
# 마디(`;`·`&&`·`||`) 가운데 cd·echo·이름=값 을 뺀 나머지가 모두 이 꼴이고 확장자가 하나일 때만.
_PATH = (r'[\w./~${}-]+\.(?:java|py|js|mjs|cjs|ts|html|md|json|sh|css|xml|ya?ml|kt|sql|properties|gradle'
         r'|txt|toml|csv|log)\b')
OPEN = re.compile(r'^(?:cat|head(?: -\S+)*|tail(?: -\S+)*|sed -n \S+)\s+(' + _PATH + r')'
                  r'(?:\s*\|\s*(?:head|tail|grep -v \S+|sed -n \S+)(?: -\S+)*)?\s*$')
_SEG_SPLIT = re.compile(r"\s*(?:;|&&|\|\|)\s*")
_SEG_SKIP = re.compile(r"^(?:cd|echo)\b|^[A-Za-z_][A-Za-z0-9_]*=\S*$")
_SHELL = re.compile(r'^(\$ |\./|~/|(cd|git|ls|cat|grep|rg|sed|awk|python3?|node|npm|bin/|ssh|docker|curl'
                    r'|watchdog|find)\b)')
_SQL = re.compile(r'^(select|insert|update|delete|alter|create|drop|with)\b', re.I)


def _is_json(s, *, head_ok):
    """다듬은 글 `s` 가 JSON 인가. `head_ok` 면 읽히지 않아도 잘린 객체 머리 `{"이름":` 를 받는다."""
    if s[:1] not in ("{", "["):
        return False
    try:
        json.loads(s)
        return True
    except (ValueError, RecursionError):      # 깊은 중첩(`[[[…`)은 RecursionError — 흐름 조각이 죽지 않게
        return head_ok and bool(_JSON_HEAD.match(s))


def _opened_file(cmd):
    """명령이 연 파일 경로 하나 또는 None — 한 줄 명령의 마디가 모두 한 확장자의 파일을 열 때만."""
    if "\n" in cmd.strip():
        return None
    paths = []
    for seg in _SEG_SPLIT.split(cmd.strip()):
        if not seg or _SEG_SKIP.match(seg):
            continue
        m = OPEN.match(seg)
        if not m:
            return None
        paths.append(m.group(1))
    if not paths or len({os.path.splitext(p)[1] for p in paths}) != 1:
        return None
    return paths[-1]


def sniff_result(cmd, text):
    """결과 **전체** 글의 꼴 `(꼴, 확장자)`. 꼴은 처음 맞는 것: json → diff → jstack·pystack →
    grep → file(둘째 값 `.java` 등) → plain. 파일 확장자에 렉서가 없으면 맨글이다."""
    if _is_json(text.strip(), head_ok=True):
        return "json", ""
    if _DIFF.search(text):
        return "diff", ""
    if len(_JSTACK_AT.findall(text)) >= 2:
        return "jstack", ""
    if "Traceback (most recent call last)" in text:
        return "pystack", ""
    lines = [l for l in _lines(text) if l.strip() and l != "--"]
    hits = sum(1 for l in lines if GREP.match(l))
    if hits >= 2 and hits * 2 >= len(lines):
        return "grep", ""
    path = _opened_file(cmd)
    if path and lexer_for(path=path, text=text) is not None:
        return "file", os.path.splitext(path)[1]
    return "plain", ""


def sniff_fence(code):
    """이름표 없는 코드 울타리의 냄새 — "json"(읽혀야)·"diff"·"shell"·"sql"·""."""
    s = code.strip()
    if _is_json(s, head_ok=False):
        return "json"
    if _DIFF.search(code):
        return "diff"
    if _SHELL.match(s):
        return "shell"
    if _SQL.match(s):
        return "sql"
    return ""


def row(cls, body, *, num=None, sign=""):
    """결과 한 줄 그릇. `cls` ∈ ctx·add·del·hdr·hunk, `body` 는 이미 이스케이프·칠한 HTML."""
    g = f'<span class="gn">{num}</span>' if num is not None else ""
    s = f'<span class="sg">{html.escape(sign)}</span>' if sign else ""
    return f'<span class="dl {cls}">{g}{s}{body}</span>'


def _hl_one(line, lexer):
    """한 줄 칠하기 — 빈 줄은 빈 글."""
    return hl_lines(line, lexer)[0] if line else ""


_DIFF_HDR = ("index ", "--- ", "+++ ", "new file", "deleted file")


def _diff_rows(text):
    # 머리 줄(`---`·`+++`·`index` …)은 `diff --git` 줄과 그 파일 첫 `@@` 사이에서만 — 덩이 안의
    # `--- 옛 주석`(지운 SQL 주석 `-- 옛 주석`)은 지운 줄이다. `diff --git` 없는 `@@` 만의 diff 엔 머리 칸이 없다.
    rows, lexer, in_hdr = [], None, False
    for l in _lines(text):
        if l.startswith("diff --git "):
            m = re.search(r' b/(\S+)$', l)
            lexer = lexer_for(path=m.group(1)) if m else None
            in_hdr = True
            rows.append(row("hdr", f'<span class="gh">{html.escape(l)}</span>'))
        elif in_hdr and l.startswith(_DIFF_HDR):
            rows.append(row("hdr", f'<span class="gh">{html.escape(l)}</span>'))
        elif l.startswith("@@"):
            in_hdr = False
            rows.append(row("hunk", f'<span class="gu">{html.escape(l)}</span>'))
        elif l.startswith("+"):
            rows.append(row("add", _hl_one(l[1:], lexer), sign="+"))
        elif l.startswith("-"):
            rows.append(row("del", _hl_one(l[1:], lexer), sign="-"))
        elif l.startswith(" "):
            rows.append(row("ctx", _hl_one(l[1:], lexer), sign=" "))
        else:       # `\ No newline …`·`git show` 의 커밋 머리 — 파일 글이 아니다
            rows.append(row("ctx", html.escape(l)))
    return rows


_JSTACK_LINE = re.compile(r'^(\s+at )([\w.$<>/]+)\.([\w$<>]+)\((?:([\w.]+):(\d+)|([^)]*))\)\s*$')
_JSTACK_HEAD = re.compile(r'^\s*(Caused by|Exception|[\w.]+(Exception|Error)\b)')


def _jstack_rows(text):
    rows = []
    for l in _lines(text):
        m = _JSTACK_LINE.match(l)
        if m:
            pre, cls_, meth, fname, num, other = m.groups()
            loc = (f'<span class="nc">{html.escape(fname)}</span>:<span class="mi">{num}</span>' if fname
                   else f'<span class="c1">{html.escape(other or "")}</span>')
            rows.append(row("ctx", f'<span class="k">{html.escape(pre)}</span><span class="nn">{html.escape(cls_)}'
                                   f'</span>.<span class="nf">{html.escape(meth)}</span>({loc})'))
        elif _JSTACK_HEAD.match(l):
            rows.append(row("ctx", f'<span class="gr">{html.escape(l)}</span>'))
        else:
            rows.append(row("ctx", html.escape(l)))
    return rows


def _grep_rows(text):
    rows, lexers = [], {}
    for l in _lines(text):
        m = GREP.match(l)
        if not m:
            rows.append(row("ctx", html.escape(l)))
            continue
        path, _, s1, num, s2, body = m.groups()
        if path not in lexers:
            lexers[path] = lexer_for(path=path)
        rows.append(row("ctx", f'<span class="nt">{html.escape(path)}</span>{html.escape(s1)}<span class="mi">{num}'
                               f'</span>{html.escape(s2)}' + _hl_one(body, lexers[path])))
    return rows


def result_rows(cmd, text, *, kind, ext):
    """이미 잘린 `text` 의 줄마다 `row(...)` 하나. `kind`·`ext` 는 `sniff_result` 가 결과 전체로 고른 값.
    줄 꼴이 따로 없는 JSON·파일·Python 스택·맨글은 `row("ctx", 칠한 줄)` 이다."""
    if kind == "diff":
        return _diff_rows(text)
    if kind == "jstack":
        return _jstack_rows(text)
    if kind == "grep":
        return _grep_rows(text)
    if kind == "json":
        lexer = lexer_for(name="json")
    elif kind == "pystack":
        lexer = lexer_for(name="pytb")
    elif kind == "file":
        lexer = lexer_for(path="file" + ext, text=text)
    else:
        lexer = None
    return [row("ctx", l) for l in hl_lines(text, lexer)]


# ── 도구 카드 칸(판단 52·54·55, 설계 6.5) ────────────────────────────────────
_READ_NUM = re.compile(r"^(\d+)\t(.*)$")
_COUNT = ("Grep", "Glob")          # 결과를 「결과 n줄」로만 보이는 도구(판 1 그대로 — Read 는 판 2 가 칠한다)


def edit_rows(path, old, new):
    """Edit 입력의 바뀐 곳(판단 54) — 옛 줄·새 줄을 `difflib` 로 맞대어, 같은 줄은 표 없는 `ctx`, 그 밖은 옛 줄 `del`(`-`)
    다음 새 줄 `add`(`+`). 두 글을 **각각 통째로** 칠한 뒤 줄 번호로 집는다 — 여러 줄 토큰(docstring·블록 주석)이 맞게."""
    lexer = lexer_for(path=path, text=new or old)
    a, b = _lines(old), _lines(new)
    ha, hb = hl_lines(old, lexer), hl_lines(new, lexer)
    rows = []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if op == "equal":
            rows += [row("ctx", ha[i]) for i in range(i1, i2)]
        else:
            rows += [row("del", ha[i], sign="-") for i in range(i1, i2)]
            rows += [row("add", hb[j], sign="+") for j in range(j1, j2)]
    return rows


def read_rows(path, text):
    """Read 결과 줄 — 줄마다 `N\\t` 접두를 떼어 그 번호를 `.gn` 으로(offset 이 이미 반영돼 있다). 번호 줄 몸만 모아 한 번에
    칠하고, 번호 없는 줄(`<system-reminder>…` 등)은 맨글이다. 번호 줄이 절반 이하이면 None — 칸 전체가 맨글로 떨어진다."""
    src = _lines(text)
    nums = [_READ_NUM.match(l) for l in src]
    got = [m for m in nums if m]
    if len(got) * 2 <= len(src):
        return None
    body = "\n".join(m.group(2) for m in got) + "\n"      # 끝 개행 — 마지막 몸이 빈 줄이어도 줄 수가 맞게
    painted = iter(hl_lines(body, lexer_for(path=path, text=body)))
    return [row("ctx", next(painted), num=m.group(1)) if m else row("ctx", html.escape(l)) for l, m in zip(src, nums)]


def _result_rows(name, inp, full, cut):
    """결과 칸의 `(꼴 이름, 줄 목록)` — 카드(`card_blocks`)와 전문이 같이 쓴다(사전 점검 P10). `full` 은 결과 전체(냄새를
    맡는 글), `cut` 은 칠할 앞부분이다. Read 는 줄 번호(`read_rows`, 「파일 · .확장자」), Bash 는 냄새(`sniff_result` →
    `result_rows`, `LABEL`), 그 밖과 Read 의 None 은 맨글이다. 줄 끝 CR(진행 막대·CRLF 출력)은 걷는다 — `<pre>` 안 CR 은
    줄바꿈으로 읽혀 빈 줄이 생긴다(P16). `inp` 는 읽기만 한다(캐시와 나눠 쓰는 dict)."""
    cut = "\n".join(l.rstrip("\r") for l in cut.split("\n"))
    d = inp if isinstance(inp, dict) else {}
    if name == "Read" and isinstance(d.get("file_path"), str):
        rows = read_rows(d["file_path"], cut)
        if rows is not None:
            ext = os.path.splitext(d["file_path"])[1]
            return ("파일 · " + ext if ext else "파일"), rows
    elif name == "Bash" and isinstance(d.get("command"), str):
        kind, ext = sniff_result(d["command"], full)
        return ("파일 · " + ext if kind == "file" else LABEL.get(kind, "")), result_rows(d["command"], cut, kind=kind,
                                                                                        ext=ext)
    return "", [row("ctx", html.escape(l)) for l in _lines(cut)]


def _input_pre(name, d, inp):
    """입력 칸의 몸 — Bash 는 `bash`, Edit 은 바뀐 곳 줄(`pre.rows`), Write 는 `file_path` 확장자, 그 밖(Read 포함)은 들여 쓴
    JSON 을 `json` 으로 칠한다. 모양이 어긋난 입력(문자열이 아닌 값)은 그 밖 갈래로 간다."""
    if name == "Bash" and isinstance(d.get("command"), str):
        return '<pre class="hl">' + "\n".join(hl_lines(d["command"].strip(), lexer_for(name="bash"))) + "</pre>"
    path = d.get("file_path") if isinstance(d.get("file_path"), str) else ""
    if name == "Edit" and isinstance(d.get("old_string"), str) and isinstance(d.get("new_string"), str):
        return '<pre class="hl rows">' + "".join(edit_rows(path, d["old_string"], d["new_string"])) + "</pre>"
    if name == "Write" and isinstance(d.get("content"), str):
        return ('<pre class="hl">' + "\n".join(hl_lines(d["content"], lexer_for(path=path, text=d["content"])))
                + "</pre>")
    return ('<pre class="hl">' + "\n".join(hl_lines(json.dumps(inp, ensure_ascii=False, indent=2, default=str),
                                                    lexer_for(name="json"))) + "</pre>")


def _card(name, inp, result, running, error, call, head, cap):
    d = inp if isinstance(inp, dict) else {}
    top = ""
    if name in ("Edit", "Write", "Read") and isinstance(d.get("file_path"), str) and d["file_path"]:
        top = f'<span class="path">{html.escape(d["file_path"])}</span>'
        if name == "Edit" and d.get("replace_all"):
            top += '<span class="meta">모두 바꿈</span>'
    out = f'<div class="blk in"><span class="lb2">입력</span>{top}{_input_pre(name, d, inp)}</div>'
    if running:
        return out
    lines = _lines(result)
    if name in _COUNT:
        body = f'<span class="meta">결과 {len(lines)}줄</span>'
    elif not lines:
        body = "<pre>(출력 없음)</pre>"
    else:
        # 자르고 칠한다 — 냄새는 결과 전체(`result`)로, 칠하기는 앞 `cap` 줄에만. 끝 개행은 마지막 빈 줄도 줄로 세게 한다
        label, rows = _result_rows(name, inp, result, "\n".join(lines[:cap]) + "\n")
        body = (f'<span class="kind">{html.escape(label)}</span>' if label else "") + \
            f'<pre class="hl rows">{"".join(rows[:head])}</pre>'
        if len(lines) > head:
            body += f'<pre class="hl rows x200">{"".join(rows[head:cap])}</pre>'
            body += f'<span class="meta more20">나머지 {len(lines) - head}줄</span>'
        if len(lines) > cap:
            btn = (' · <button type="button" class="btn sm ghost" data-act="tool-all" '
                   f'data-call="{html.escape(call)}">다 보기</button>') if call else ""
            body += f'<span class="meta more200">나머지 {len(lines) - cap}줄{btn}</span>'
    lab = "오류" if error else "결과"
    return out + f'<div class="blk res{" bad" if error else ""}"><span class="lb2">{lab}</span>{body}</div>'


def card_blocks(name, inp, result, *, running, error, call="", head, cap):
    """대화 면 도구 카드의 `.out` 속 — 「입력」 칸과 「결과」(오류면 「오류」) 칸 HTML. 결과는 앞 `head` 줄(`pre.rows`),
    `cap` 줄까지의 나머지(`x200` — 「전부 펼침」에서만 보인다), 남은 줄 수 둘(`more20`·`more200`, `call` 이 있으면 [다 보기]
    단추 — `data-call="<sid>:<tid>"`)이다. Grep·Glob 은 「결과 n줄」, 빈 결과는 「(출력 없음)」, 도는 도구는 입력 칸만.
    `result` 는 끝 개행을 걷은 결과 전체다. 칸 전체를 내용 지문 메모에 둔다 — 냄새(결과 전체 json·찾기 줄 훑기)도 메모
    안에서만 맡으므로 1초 갱신이 도장마다 다시 맡지 않는다."""
    return memo([name, inp, result, running, error, call, head, cap],
                lambda: _card(name, inp, result, running, error, call, head, cap))


# 칠하기 상한(`codeview.CODE_HL_MAX_LINES`)을 넘은 전문 머리 — 문서 계약 글이라 상한 값을 셈하지 않고 박는다
ALL_FLAT = "8,000줄이 넘어 칠하지 않았다"


def result_all(name, inp, result):
    """결과 전문(`talk/tool`, 설계 6.5) — 줄 수가 `codeview.CODE_HL_MAX_LINES` 이하면 카드와 같은 꼴 고르기(`_result_rows`
    를 `cut=full` 로)로 칠한 `<pre class="hl rows all">`, 넘으면 맨글 줄 그릇 앞에 「8,000줄이 넘어…」 한 줄. 메모하지 않는다
    (8,000줄 칸이 카드 메모를 밀어내지 않게). `inp` 는 읽기만 한다."""
    import codeview
    src = _lines(result)
    if len(src) <= codeview.CODE_HL_MAX_LINES:
        _label, rows = _result_rows(name, inp, result, result)
        return '<pre class="hl rows all">' + "".join(rows) + "</pre>"
    return (f'<p class="meta">{ALL_FLAT}</p><pre class="hl rows all">'
            + "".join(row("ctx", html.escape(l.rstrip("\r"))) for l in src) + "</pre>")


# ── 세션 글 코드 울타리(설계 6.5, 계획 갈림길 5) ───────────────────────────────
_FENCE_SMELL = {"json": ("JSON", "json"), "shell": ("셸", "bash"), "sql": ("SQL", "sql")}
_DIFF_TAGS = ("diff", "patch", "udiff")


def _diff_fence(label, code):
    # 줄 그릇(`display:block`)이 줄을 가른다 — `pre.rows` 라야 한다(사전 점검 P4)
    return (f'<div class="cblk"><span class="lb2">{html.escape(label)}</span><pre class="hl rows">'
            + "".join(result_rows("", code, kind="diff", ext="")) + "</pre></div>")


def _fence(lang, code):
    if lang:
        if lang.lower() in _DIFF_TAGS:      # 이름표 붙은 diff 도 이름표 없는 바뀐 곳과 같은 줄 그릇
            return _diff_fence(lang, code)
        lexer, label = lexer_for(name=lang.lower()), lang
        if lexer is None:
            return ""
    else:
        smell = sniff_fence(code)
        if smell == "diff":
            return _diff_fence("바뀐 곳", code)
        if smell not in _FENCE_SMELL:
            return ""
        label, name = _FENCE_SMELL[smell]
        lexer = lexer_for(name=name)
    return (f'<div class="cblk"><span class="lb2">{html.escape(label)}</span><pre class="hl">'
            + "\n".join(hl_lines(code, lexer)) + "</pre></div>")


def fence(lang, code):
    """`mdrender.md_html` 의 `fence` 고리 — 세션 글 코드 울타리 하나의 HTML, 또는 None(판 1 꼴 `<pre><code>` 그대로).
    `lang`(여는 줄 첫 낱말)이 있으면 그 렉서(소문자로 고른다, 모르면 None)이고 이름표는 `lang` 그대로다 — `diff`·`patch`·
    `udiff`(대소문자 무관)는 렉서 대신 아래 바뀐 곳 줄 그릇이다. 없으면 냄새
    (`sniff_fence`) — JSON·셸·SQL 은 그 렉서, 바뀐 곳은 줄 그릇(`result_rows`, `pre.hl rows`), 그 밖은 None. `code` 는
    escape 하지 않은 원문이다. 칠한 HTML 을 내용 지문 메모에 둔다(None 은 빈 글로 두었다가 None 으로 돌려준다)."""
    return memo(["fence", lang, code], lambda: _fence(lang, code)) or None


# 내용 지문 메모 — 흐름 조각은 stamp 가 바뀔 때마다(세션이 일하면 몇 초마다) 통째로 다시
# 그려지므로 칠한 칸을 내용 열쇠로 다시 쓴다(계획 갈림길 2, 실측 ①: 없으면 그리기마다 21~100ms, 맞으면 ~1ms).
MEMO_MAX = 4096
MEMO_BYTES = 32 * 1024 * 1024     # 값 글자 수 합
_memo = OrderedDict()
_memo_bytes = 0
_memo_lock = threading.Lock()


def memo(key_parts, make):
    """`key_parts` 의 지문(sha1)으로 `make()` 결과를 LRU 에 둔다. 칸 수 `MEMO_MAX`·
    글자 수 합 `MEMO_BYTES` 를 넘으면 오래된 칸부터 버린다. `make` 는 잠금 밖에서 부른다."""
    global _memo_bytes
    key = hashlib.sha1(json.dumps(key_parts, ensure_ascii=False, sort_keys=True,
                                  default=str).encode("utf-8")).hexdigest()
    with _memo_lock:
        hit = _memo.get(key)
        if hit is not None:
            _memo.move_to_end(key)
            return hit
    val = make()
    if len(val) > MEMO_BYTES:
        return val
    with _memo_lock:
        old = _memo.pop(key, None)
        if old is not None:
            _memo_bytes -= len(old)
        _memo[key] = val
        _memo_bytes += len(val)
        while len(_memo) > MEMO_MAX or _memo_bytes > MEMO_BYTES:
            _, dropped = _memo.popitem(last=False)
            _memo_bytes -= len(dropped)
    return val


def memo_clear():
    """시험 고리 — 메모를 비운다."""
    global _memo_bytes
    with _memo_lock:
        _memo.clear()
        _memo_bytes = 0


def memo_size():
    """시험 고리 — (칸 수, 값 글자 수 합)."""
    with _memo_lock:
        return len(_memo), _memo_bytes

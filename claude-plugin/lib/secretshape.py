"""비밀값의 공용 꼴 — 규칙 다섯, 비밀 이름 판정, 환경변수 출력 가리기, 그런 출력을 내는 명령 판정(이슈 #20765).

관제소(`teampromote._secret_rules`)와 플러그인 훅이 같은 꼴을 쓴다. 플러그인은 관제소가 없는 PC 에도 깔리니
관제소 모듈을 import 하지 않는다(표준 라이브러리만). 훅은 수 MB 출력에 돌리므로 정규식은 되돌아가기가 겹치지 않게 짠다.
설계 `specs/2026-12-28-secret-gate-20765-design.md` 4.2·5절.

가리기는 실수를 막는 장치이고 경계가 아니다. 따옴표 없는 값은 줄 끝까지라서, 비밀 키가 아닌 여러 줄 값의 둘째 줄부터는
`env` 출력만 보고 알 수 없다(NUL 로 갈린 출력과 따옴표로 감싼 값은 끝까지 가린다).
"""
import re
import shlex

# ── 규칙 다섯 ────────────────────────────────────────────────────────────
# 1번 묶음이 있으면 그 뒤가 값이다(앞머리는 남긴다).
_KEY_HEAD = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")
_KEY_FOOT = re.compile(r"-----END (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----")

# 사람이 마크다운으로 적은 비밀번호 — 굵게나 백틱으로 싼 낱말, 표의 칸, 전각 쌍점. 값이 비밀번호다워야 한다(여섯 자 이상, 글자와 숫자가
# 섞였거나 흔한 글에 안 나오는 기호가 있다). 자리표, 주소, 경로, 코드(`getpass(…)`, `args.password`)는 뺀다
_MD_V = r"[!#-_a-{}~]"                           # 값 글자 — 빈칸, 백틱, 큰따옴표, 표의 세로줄, 한글이 아닌 것
_MD_END = r"[.,;:)\]}\"']*(?!" + _MD_V + ")"
# 알고리즘 이름(`AES-256-GCM`) — 뒤에 붙는 것은 아는 낱말만 받는다. 아무 낱말이나 받으면 `aes-256-` 로 시작하는 비밀번호를 놓친다
ALGORITHM = (r"(?i:(?:sha|aes|rsa|base|utf|md|bcrypt|argon)-?\d+"
             r"(?:[-_/](?:gcm|cbc|ctr|ecb|ccm|cfb|ofb|xts|siv|oaep|pss|hmac|sha-?\d{1,3})){0,4})")
_MD_PASSWORD = re.compile(
    r"((?:비밀번호|비번|패스워드|암호|(?<![\w.$/-])(?:[\w-]{0,40}[_-])?(?i:password|passwd|pwd|pw)(?![\w-]))(?:는|은)?"
    r"(?:[ \t]?\([^()\n]{1,20}\))?[`*_]{0,4}[ \t]{0,20}[:：=|][ \t]{0,20}[*_]{0,3}[ \t]{0,20}[`\"']?)"
    r"(?![`\"'<\[{(*$=/~])(?!https?://)"
    r"(?![A-Za-z_][\w.]{0,80}[(\[])(?![A-Za-z_]\w{0,40}(?:\.[A-Za-z_]\w{0,40}){1,8}" + _MD_END + ")"
    r"(?!" + ALGORITHM + _MD_END + ")"
    r"(?:(?=" + _MD_V + r"{0,80}[A-Za-z])(?=" + _MD_V + r"{0,80}\d)|(?=" + _MD_V + r"{0,80}[!@$^&*~?])(?=" + _MD_V + r"{0,80}[A-Za-z\d]))"
    + _MD_V + "{6,200}")

RULES = [
    ("secret:private-key", _KEY_HEAD),
    ("secret:ko-password",
     re.compile(r"((?:비밀번호|비번|패스워드|암호)(?:는|은)?[ \t]*[:=][ \t]*)(?![<\[$*`])[!-~]{4,}")),
    ("secret:jwt", re.compile(r"(?<![\w-])eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}")),
    ("secret:named-value",
     # 앞머리와 내다보기는 200자까지만 — `token=token=…` 처럼 이어지면 끝없는 내다보기가 글 길이의 제곱이 된다
     re.compile(r"(?i)((?<![\w-])[\w-]{0,200}(?:token|secret|api[_-]?key|access[_-]?key|private[_-]?key)[\"']?"
                r"[ \t]*[:=][ \t]*[\"']?)(?=[\w+/=.-]{0,200}\d)(?=[\w+/=.-]{0,200}[a-z])[\w+/=.-]{20,}")),
    ("secret:md-password", _MD_PASSWORD),
]
_LABEL = {"secret:ko-password": "비밀번호", "secret:jwt": "JWT", "secret:named-value": "비밀값",
          "secret:md-password": "비밀번호"}

# ── 비밀 이름 ──────────────────────────────────────────────────────────
_NOT_LAST = {"FILE", "PATH", "DIR", "URL"}       # 값이 자리 글자인 이름
_NOT_WORD = ("ASKPASS", "BYPASS", "COMPASS")     # `PASS` 로 끝나도 비밀이 아니다
_ENDINGS = ("PASSWORD", "PASSWD", "PASSPHRASE", "PASS", "PW", "SECRET", "SECRETS", "TOKEN",
            "APIKEY", "ACCESSKEY", "PRIVATEKEY", "SECRETKEY", "AUTHKEY", "MASTERKEY")


def is_secret_name(name):
    """값을 가려야 하는 변수 이름인가 — `_ . -` 로 가른 토막(끝 숫자는 뺀다) 가운데 비밀 낱말이 있으면 참."""
    parts = [p for p in (q.rstrip("0123456789") for q in re.split(r"[_.\-]+", name.upper())) if p]
    if not parts or parts[-1] in _NOT_LAST or parts in (["PWD"], ["OLDPWD"]):
        return False
    return any(p in ("KEY", "KEYS", "PWD") or (p.endswith(_ENDINGS) and not p.endswith(_NOT_WORD))
               for p in parts)


# ── 가리기 ────────────────────────────────────────────────────────────
_MIN_REPEAT = 6                                  # 이름 없이 다시 나온 값을 쫓는 최소 길이
_PLAIN_WORD = re.compile(r"[a-z]{1,9}")          # 짧은 소문자 낱말(`username`)은 쫓지 않는다 — 흔한 글까지 가려진다
_MARK = re.compile(r"(\[가림: [^\]\r\n]*\])")
_MARKS_ONLY = re.compile(r"(?:\[가림: [^\]\r\n]*\])+")
# 이름 토막은 통째로 한 번만 읽는다(앞이 이름 글자면 시작하지 않는다)
_ASSIGN = re.compile(r"(?<![A-Za-z0-9_.\-])[A-Za-z0-9_.\-]+=")
_JSON_REST = re.compile(r'[^"\\\r\n\x00]*(?:\\.[^"\\\r\n\x00]*)*(?=")')
_LINE_REST = re.compile(r"[^\r\n\x00]*")
# 셸이 감싼 값 — 여는 글, 속, 닫는 글
_QUOTED = (
    re.compile(r'(")([^"\\]*(?:\\[\s\S][^"\\]*)*)"'),
    re.compile(r"(')([^']*(?:(?:'\\''|'\"'\"')[^']*)*)'"),
    re.compile(r"(\$')([^'\\]*(?:\\[\s\S][^'\\]*)*)'"),
)
# `'이름': '값'`·`이름: '값'`·`("이름", "값")` — 파이썬, node, jq 가 환경을 통째로 찍은 꼴. 값은 닫는 따옴표나 줄 끝까지다
_PAIR = re.compile(r"""(?<![\w.\-])b?(["'])?(?P<name>[A-Za-z0-9_.\-]{1,200})(?(1)\1)[ \t]*(?::|=>|(?(1),|(?!)))[ \t]*b?"""
                   r"""(?:"(?P<dq>[^"\\\n]*(?:\\.[^"\\\n]*)*)|'(?P<sq>[^'\\\n]*(?:\\.[^'\\\n]*)*)|`(?P<bq>[^`\\]*(?:\\[\s\S][^`\\]*)*))""")
_URL_PW = re.compile(r"(://[^\s/:@\"'\x00]*:)([^\s/\"'\x00]+)(?=@)")


def _value_span(text, start, vstart):
    """`이름=` 뒤 값의 (시작, 끝). `start` 는 이름 토막의 첫 자리다."""
    if start == 0 or text[start - 1] == "\x00":          # NUL 로 갈린 한 항목 — 줄바꿈도 값이다
        end = text.find("\x00", vstart)
        if end != -1:
            return vstart, end
    if start and text[start - 1] == '"':                 # JSON 의 글 하나(`docker inspect`)
        m = _JSON_REST.match(text, vstart)
        if m:
            return vstart, m.end()
    for rx in _QUOTED:
        m = rx.match(text, vstart)
        # 짝 따옴표 뒤에 글이 더 있으면 셸이 감싼 꼴이 아니다 — 줄 끝까지 가린다
        if m and (m.end() == len(text) or text[m.end()] in "\r\n\x00"):
            return m.start(2), m.end(2)
    return vstart, _LINE_REST.match(text, vstart).end()


def _mask_key_blocks(text):
    """비밀 키는 머리부터 꼬리까지 한 자리로. 꼬리가 없으면 글 끝까지."""
    out, pos = [], 0
    while True:
        head = _KEY_HEAD.search(text, pos)
        if not head:
            break
        foot = _KEY_FOOT.search(text, head.end())
        out += (text[pos:head.start()], "[가림: 비밀 키]")
        pos = foot.end() if foot else len(text)
    out.append(text[pos:])
    return "".join(out)


def _mask_named(text, found):
    out, pos = [], 0
    for m in _ASSIGN.finditer(text):
        if m.start() < pos:                              # 이미 가린 값 안
            continue
        name = m.group(0)[:-1].lstrip(".-")
        if not is_secret_name(name):
            continue
        a, b = _value_span(text, m.start(), m.end())
        value = text[a:b]
        if not value.strip() or _MARKS_ONLY.fullmatch(value.strip()):
            continue
        mark = "[가림: %s]" % name
        found.setdefault(value, mark)
        found.setdefault(re.sub(r"\\([\\\"$`])", r"\1", value), mark)   # 따옴표 속 이스케이프를 푼 꼴
        out += (text[pos:a], mark)
        pos = b
    out.append(text[pos:])
    return "".join(out)


def _mask_pairs(text, found):
    def repl(m):
        kind = m.lastgroup
        value = m[kind]
        if not is_secret_name(m["name"]) or not value.strip() or _MARKS_ONLY.fullmatch(value.strip()):
            return m[0]
        mark = "[가림: %s]" % m["name"]
        found.setdefault(value, mark)
        found.setdefault(re.sub(r"\\(.)", r"\1", value), mark)      # 이스케이프를 푼 꼴
        return m[0][:m.start(kind) - m.start()] + mark
    return _PAIR.sub(repl, text)


def _keeper(found, label, group):
    """앞 묶음(`group`)은 남기고 나머지를 가리는 `re.sub` 콜백."""
    def repl(m):
        head = m.group(1) if group else ""
        mark = "[가림: %s]" % label
        found.setdefault(m.group(0)[len(head):], mark)
        return head + mark
    return repl


def _chase(text, table):
    """`table` 의 값이 다시 나온 자리를 표시로 바꾼다. 값이 몇 개든 글을 한 번만 훑고, 이미 있는 표시 속은 건드리지 않는다."""
    if not table:
        return text
    key = min(_MIN_REPEAT, min(map(len, table)))         # 앞 글자 수 — 가장 짧은 값에 맞춘다
    lengths = {}                                         # 값의 앞 글자 → 그 앞 글자를 가진 값들의 길이
    for value in table:
        lengths.setdefault(value[:key], set()).add(len(value))
    parts = _MARK.split(text)
    for k in range(0, len(parts), 2):                    # 홀수 자리는 표시다
        seg, out, pos = parts[k], [], 0
        for i in [i for i in range(len(seg) - key + 1) if seg[i:i + key] in lengths]:
            if i < pos:
                continue
            for n in sorted(lengths[seg[i:i + key]], reverse=True):
                mark = table.get(seg[i:i + n])
                if mark:
                    out += (seg[pos:i], mark)
                    pos = i + n
                    break
        out.append(seg[pos:])
        parts[k] = "".join(out)
    return "".join(parts)


def mask_env(text, values=()):
    """환경변수를 찍은 글에서 비밀값을 `[가림: 이름]` 으로 바꾼다. `values` 는 이 PC 의 실제 비밀값. 두 번 돌려도 같다."""
    found = {}                                           # 가린 값 → 표시
    text = _mask_key_blocks(text)                        # 먼저 — 줄 단위로 가리면 키 본문이 남는다
    text = _mask_pairs(text, found)
    text = _mask_named(text, found)
    text = _URL_PW.sub(_keeper(found, "주소 비밀번호", True), text)
    for name, rx in RULES[1:]:
        text = rx.sub(_keeper(found, _LABEL[name], rx.groups), text)
    table = {v: mark for v, mark in found.items()
             if len(v) >= _MIN_REPEAT and not _PLAIN_WORD.fullmatch(v) and not _MARKS_ONLY.fullmatch(v)}
    for v in values:                                     # 부른 쪽이 준 값은 짧아도 가린다
        if v.strip():
            table.setdefault(v, "[가림: 비밀값]")
    return _chase(text, table)


def mask_values(text, values):
    """글에 그대로 나온 값만 가린다 — 환경을 찍는 꼴인지 모르는 명령(스크립트 파일 등)의 출력에 쓴다."""
    values = [(name, v) for name, v in values if v in text]
    return _chase(text, {v: "[가림: %s]" % name for name, v in values})


# ── 환경을 찍는 명령 ──────────────────────────────────────────────────
_PUNCT = "();<>|&\n`"
_ENVIRON = re.compile(r"/proc/(?:\$\([^)]*\)|\$\{?\w+\}?|[^/\s'\"]+)/environ(?![\w.])")
_ASSIGN_WORD = re.compile(r"[A-Za-z_]\w*\+?=")
_LEAD = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}"}
# 뒤의 명령을 그대로 돌리는 머리말 → 값을 따로 받는 선택지
_WRAPPERS = {
    "sudo": ("-u", "-g", "-C", "-D", "-h", "-p", "-U"), "nice": ("-n", "--adjustment"),
    "stdbuf": ("-i", "-o", "-e", "--input", "--output", "--error"), "time": ("-o", "-f"),
    "xargs": ("-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s"), "exec": ("-a",),
    "setsid": (), "nohup": (), "command": (), "builtin": (),
}
_SUBST = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")    # 큰따옴표 속 명령 치환
_SSH_ARG = set("bcDEeFIiJLlmOoPpQRSWwB")        # 값을 따로 받는 ssh 선택지
_MAX_DEPTH = 6
_MAX_COMMAND = 64 * 1024     # 이보다 긴 명령은 글자만 훑는다 — `shlex` 는 긴 낱말에서 길이의 제곱만큼 걸린다
_CHEAP = re.compile(r"(?<![\w.-])(?:env|printenv|set|export|declare|typeset|inspect)(?![\w.-])|/environ(?![\w.])"
                    r"|\bos\.environ(?!\w|\s*[\[.])|\bprocess\.env(?![\w.\[])")
_CHEAP_PRINTENV = re.compile(r"(?<![\w.-])printenv((?:[ \t]+[-\w.]+)+)")
_TO_FILE = "\x00>"           # 표준 출력을 파일로 돌린 단순 명령의 표지
_VISIBLE = re.compile(r"\d+|-|/dev/(?:stdout|stderr|tty)")


# 명령줄에 적은 코드(`python3 -c`, `node -e` …)가 환경을 통째로 읽는 꼴 — 이름 하나를 꺼내는 것(`os.environ["HOME"]`)은 아니다.
# 말마다 (해석기 이름, 코드를 받는 선택지, 값을 따로 받는 선택지, 통째로 읽는 꼴)
_ONE = r"(?!\w|\s*(?:\[|\.\s*(?:get|pop|setdefault|update|fetch|key|has_key|include|keys|clear)\b))"
_LANGS = {
    "python": (r"(?:python|pypy)[\d.]*", r"-[A-Za-z]*c", ("-W", "-X"), re.compile(r"(?:\bos|\))\.environb?" + _ONE)),
    "node": (r"(?:node|nodejs|deno|bun)", r"-[a-z]*[ep]|--eval|--print|eval", ("-r", "--require", "--import", "-C"),
             re.compile(r"\bprocess\.env\b(?!\s*(?:\?\.|\[|\.\s*\w))|\bDeno\.env\.toObject\b")),
    "ruby": (r"ruby[\d.]*", r"-[A-Za-z]*e", ("-r", "-I"), re.compile(r"(?<![\w$%:.'\"])ENV" + _ONE)),
    "perl": (r"perl[\d.]*", r"-[A-Za-z0-9]*[eE]", ("-I",), re.compile(r"%\{?(?:::|main::)?ENV\b")),
    "php": (r"php[\d.]*", r"-r", ("-d",), re.compile(r"\bgetenv\(\s*\)|\$_ENV\b(?!\s*\[)")),
}
_BARE_ENVIRON = re.compile(r"\bfrom[ \t]+os[ \t]+import\b[^\n;]{0,200}\benviron\b")
_ENVIRON_WORD = re.compile(r"(?<![\w.])environb?" + _ONE)
# 읽지만 찍지 않는 꼴 — 자식에게 넘기는 환경, 이름이 있는지 묻기. 명령을 고칠 때만 뺀다
_ENV_PASSED = re.compile(r"\benv\s*[=:]\s*(?:\{\s*(?:\*\*|\.\.\.)\s*|dict\(\s*)?(?:(?:os\.)?environ|process\.env)\b(?:\.copy\(\))?"
                         r"|[\"']\s+(?:not\s+)?in\s+(?:os\.)?environ\b")
# 코드가 환경을 화면에 내는 줄 — 읽기만 하는 코드가 흔해 명령을 고칠 때는 이 줄이 있어야 한다
_SAYS_ENV = re.compile(r"\b(?:print|pprint|dumps|write|writelines|log|puts|p|say|echo|stringify|print_r|var_dump)\b[^\n;]{0,300}"
                       r"(?:environ|process\.env|ENV|getenv)|(?:^|[;\n])[ \t]*for\b[^\n]{0,200}\bin\b[^\n]{0,80}(?:environ|process\.env|ENV)")
_FED_CODE = re.compile(r"(?<![\w.-])(" + "|".join(v[0] for v in _LANGS.values()) + r")(?![\w.-])[^\n;|&<]{0,200}<<")      # `python3 - <<EOF`
_JQ_ENV = re.compile(r"(?<![\w.$\"-])env\b(?!\s*[.\[:\"])|\$ENV\b(?!\s*[.\[])")
_JQ_FIELD = re.compile(r"(?<=[{,])\s*env\s*(?=\})|(?<=\{)\s*env\s*(?=,)")      # `{env}` 는 입력의 칸 이름이다
_JQ_PAIRS = ("--arg", "--argjson", "--slurpfile", "--rawfile")


def _lang(head):
    return next((k for k, v in _LANGS.items() if re.fullmatch(v[0], head)), None)


def _whole(lang, code, strict):
    """그 말의 코드가 환경을 통째로 읽나. `strict` 면 화면에 내기까지 하나."""
    if strict:
        code = _ENV_PASSED.sub("", code)
        if not _SAYS_ENV.search(code):
            return False
    return bool(_LANGS[lang][3].search(code)
                or lang == "python" and _BARE_ENVIRON.search(code) and _ENVIRON_WORD.search(_BARE_ENVIRON.sub("", code)))


def _code_of(lang, args):
    """(코드를 받은 선택지, 코드) 또는 None. 스크립트 파일이나 `-m` 이 먼저 나오면 그 뒤는 그 프로그램의 인자다."""
    _name, opt, valued, _rx = _LANGS[lang]
    i = 0
    while i < len(args):
        a = args[i]
        if re.fullmatch(opt, a):
            return (a, args[i + 1]) if i + 1 < len(args) else None
        if lang == "python" and a.startswith("-c"):
            return "-c", a[2:]
        if a == "-m" or not a.startswith("-"):
            return None
        i += 2 if a in valued else 1
    return None


def _code_dumps(head, args, strict):
    """해석기에 준 코드나 jq·awk 의 식이 환경을 통째로 찍나."""
    lang = _lang(head)
    if lang:
        got = _code_of(lang, args)
        if not got:
            return False
        said = lang == "node" and got[0].endswith(("p", "--print"))      # `node -p` 는 식의 값을 찍는다
        return _whole(lang, "print " + got[1] if said else got[1], strict)
    if head in ("jq", "gojq"):
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 3 if args[i] in _JQ_PAIRS else 2 if args[i] in ("--indent", "-L") else 1
        return i < len(args) and bool(_JQ_ENV.search(_JQ_FIELD.sub("", args[i])))
    if head in ("awk", "gawk", "mawk"):
        return any(re.search(r"\bfor\s*\(\s*\w+\s+in\s+ENVIRON\s*\)", a) for a in args)
    return False


def _simple_commands(cmd, mark_out=False):
    """명령 글 → 단순 명령마다의 낱말 목록. 리다이렉션의 대상은 낱말에서 뺀다. `mark_out` 이면 표준 출력이 화면에
    안 나오는 명령에 `_TO_FILE` 을 넣는다."""
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=_PUNCT)
        lex.whitespace, lex.whitespace_split, lex.commenters = " \t\r", True, ""
        tokens = list(lex)
    except ValueError:                           # 따옴표가 안 닫힌 글(here-doc 등) — 거칠게 가른다
        tokens = re.findall(r"[();<>|&\n`]+|[^\s();<>|&`]+", cmd)
    words, skip, comment, to_file = [], False, False, False
    for tok in tokens:
        if tok and all(c in _PUNCT for c in tok):
            redirect = "<" in tok or ">" in tok
            fd = None
            if redirect and words and words[-1].isdigit():
                fd = words.pop()                 # `2>&1` 의 `2`
            if not redirect or any(c in ";()\n`" for c in tok):
                yield words
                words, comment = [], False
            skip = redirect and "(" not in tok
            to_file = skip and ">" in tok and fd in (None, "1")
        elif skip:
            skip = False
            if mark_out and to_file and not _VISIBLE.fullmatch(tok):
                words.append(_TO_FILE)
        elif comment or tok.startswith("#"):
            comment = True                       # 다음 가름까지 — 따옴표 속 `#` 가 뒤 명령까지 지우지 않게
        else:
            words.append(tok)
    yield words


def _drop_options(args, with_value=()):
    """앞의 선택지를 걷은 나머지. `with_value` 의 선택지는 다음 낱말까지 걷는다."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "--":
            return args[i + 1:]
        i += 2 if args[i] in with_value else 1
    return args[i:]


def _dumps(words, depth, strict=False):
    """단순 명령 하나가 환경을 찍나."""
    while words:
        head, args = words[0].rsplit("/", 1)[-1], words[1:]
        if words[0] in _LEAD or _ASSIGN_WORD.match(words[0]):
            words = args
        elif head == "command" and {"-v", "-V"} & set(args):
            return False                         # 어디 있는지만 묻는다
        elif head in _WRAPPERS:
            words = _drop_options(args, _WRAPPERS[head])
        elif head == "timeout":
            words = _drop_options(args, ("-s", "-k", "--signal", "--kill-after"))[1:]
        else:
            break
    if not words:
        return False
    if head == "printenv":
        return True
    if head == "env":
        rest = _drop_options(args, ("-u", "--unset", "-C", "--chdir"))
        while rest and (_ASSIGN_WORD.match(rest[0]) or rest[0] == "-"):
            rest = rest[1:]
        return not rest or _dumps(rest, depth, strict)
    if head == "set":
        return not args
    if head in ("export", "declare", "typeset"):
        flags = "".join(a[1:] for a in args if a.startswith("-"))
        if "f" in flags or "F" in flags:
            return False
        return "p" in flags or all(a.startswith(("-", "+")) for a in args)
    if head in ("bash", "sh", "zsh", "dash", "su", "runuser"):
        for i, a in enumerate(args):
            if a == "--command" or re.fullmatch(r"-[a-z]*c", a):
                return i + 1 < len(args) and _scan(args[i + 1], depth + 1, strict)
        return False
    if head == "eval":
        return _scan(" ".join(args), depth + 1, strict)
    if head == "ssh":
        i = 0
        while i < len(args) and args[i].startswith("-"):
            i += 2 if len(args[i]) == 2 and args[i][1] in _SSH_ARG else 1
        rest = args[i + 1:]
        return _scan(" ".join(rest[1:] if rest[:1] == ["--"] else rest), depth + 1, strict)
    if _code_dumps(head, args, strict):
        return True
    if head in ("docker", "docker-compose", "podman"):
        for i, a in enumerate(args):
            if a == "inspect":
                return not {"network", "volume"} & set(args[:i])
            if a in ("exec", "run"):
                rest = _drop_options(args[i + 1:], ("-e", "--env", "-u", "--user", "-w", "--workdir",
                                                    "--env-file", "--detach-keys", "--index", "-v",
                                                    "--volume", "-p", "--publish", "--name", "--network"))
                return _dumps(rest[1:], depth, strict)
    return False


def _scan(cmd, depth, strict=False):
    """`strict` 면 실제로 도는 자리만 본다 — 글이나 파일이 될 here-doc 본문, 작은따옴표 속 치환, 말로만 든 인자는 뺀다."""
    if depth > _MAX_DEPTH:
        return False
    if strict:
        cmd, subs, reads, fed = _live(cmd)
        if reads or any(_scan(sub, depth + 1, True) for sub in subs) or any(_fed_dumps(*f, depth) for f in fed):
            return True
    for words in _simple_commands(cmd):
        if _dumps(words, depth, strict):
            return True
        if strict:
            if _reads_environ(words):
                return True
            continue
        for w in words:                          # 큰따옴표 속 `$(…)` 와 백틱
            if any(_scan(a or b, depth + 1) for a, b in _SUBST.findall(w)):
                return True
    return False


# ── 실제로 도는 자리 ──────────────────────────────────────────────────
_HEREDOC = re.compile(r"""<<(-?)[ \t]*(?:'([^'\n]+)'|"([^"\n]+)"|\\?([A-Za-z_][^\s;&|()<>'"]*))""")
_ANSI_QUOTE = re.compile(r"\$'[^'\\]*(?:\\[\s\S][^'\\]*)*'")
_FROM_ENVIRON = re.compile(r"""[ \t]*["']?""" + _ENVIRON.pattern)
_SUB = "$_S"                  # 치환이 있던 자리
_MAX_NESTING = 30             # 이보다 깊은 치환은 따라 들어가지 않는다


def _live(cmd):
    """명령 글 → (실행되는 겉 글, 치환 속 글들, `< …/environ` 을 읽나, here-doc 마다의 (받는 명령, 본문)). 겉 글에서 here-doc 본문과 주석은 뺀다.
    작은따옴표 속은 낱말로만 남는다 — `bash -c '…'` 의 글은 `_dumps` 가 다시 판정한다."""
    subs, reads, fed, depth, n = [], [False], [], [0], len(cmd)

    def body(i, out):
        """큰따옴표 속 — 치환만 돈다."""
        while i < n:
            c = cmd[i]
            if c == "\\":
                out.append(cmd[i:i + 2])
                i += 2
            elif c == '"':
                out.append(c)
                return i + 1
            elif c == "`" or cmd.startswith("$(", i):
                i = sub(i, out)
            else:
                out.append(c)
                i += 1
        return i

    def sub(i, out):
        inner = []
        tick = cmd[i] == "`"
        if depth[0] >= _MAX_NESTING:
            out.append(cmd[i])
            return i + 1
        depth[0] += 1
        i = shell(i + (1 if tick else 2), "`" if tick else ")", inner)
        depth[0] -= 1
        subs.append("".join(inner))
        out.append(_SUB)
        return i

    def skip_bodies(i, docs, close):
        """`i` 는 줄 머리. here-doc 본문들을 지나 다음 자리를 준다."""
        for dash, word, taker in docs:
            lines = []
            fed.append((taker, lines))
            while i < n:
                end = cmd.find("\n", i)
                end = n if end < 0 else end
                line = cmd[i:end].lstrip("\t") if dash else cmd[i:end]
                if close == ")" and line.startswith(word + ")"):
                    return end - len(line) + len(word)
                i = end + 1
                if line == word:
                    break
                lines.append(line)
        return i

    def shell(i, close, out):
        docs, parens = [], 0
        while i < n:
            c = cmd[i]
            if c == "\\":
                out.append(cmd[i:i + 2])
                i += 2
                continue
            if c == close and not parens:
                return i + 1
            if c == "'":
                end = cmd.find("'", i + 1)
                end = n if end < 0 else end + 1
                out.append(cmd[i:end])
                i = end
                continue
            quoted = _ANSI_QUOTE.match(cmd, i) if c == "$" else None
            if quoted:
                out.append(quoted.group(0))
                i = quoted.end()
            elif c == '"':
                out.append(c)
                i = body(i + 1, out)
            elif c == "`" or cmd.startswith("$(", i):
                i = sub(i, out)
            elif c == "#" and (i == 0 or cmd[i - 1] in " \t\n;&|("):
                end = cmd.find("\n", i)
                i = n if end < 0 else end
            elif cmd.startswith("<<<", i):
                out.append("<<<")
                i += 3
            elif cmd.startswith("<<", i) and _HEREDOC.match(cmd, i):
                m = _HEREDOC.match(cmd, i)
                taker = re.split(r"[;&|(\n]", "".join(out[-400:]))[-1]
                docs.append((m.group(1), m.group(2) or m.group(3) or m.group(4), taker))
                out.append("<<H")
                i = m.end()
            else:
                if c == "(":
                    parens += 1
                elif c == ")":
                    parens -= 1
                elif c == "<" and _FROM_ENVIRON.match(cmd, i + 1):
                    reads[0] = True
                out.append(c)
                i += 1
                if c == "\n" and docs:
                    i = skip_bodies(i, docs, close)
                    docs = []
        return i

    out = []
    shell(0, None, out)
    return "".join(out), subs, reads[0], [(taker, "\n".join(lines)) for taker, lines in fed]


def _fed_dumps(taker, body, depth):
    """here-doc 본문을 셸이나 해석기가 받아 환경을 찍나. 파일을 쓰거나 글로 쓰는 명령(`cat`, `git commit -F -`)은 아니다."""
    words = next(iter(_simple_commands(taker)), [])
    while words and (words[0] in _LEAD or _ASSIGN_WORD.match(words[0]) or words[0] in ("sudo", "command", "time", "nohup")):
        words = words[1:]
    if not words:
        return False
    head, args = words[0].rsplit("/", 1)[-1], words[1:]
    if head == "timeout":
        words = _drop_options(args, ("-s", "-k", "--signal", "--kill-after"))[1:]
        head, args = (words[0].rsplit("/", 1)[-1], words[1:]) if words else ("", [])
    if any(not a.startswith("-") for a in args):          # 스크립트 파일을 돌린다 — 본문은 그 입력이다
        return head in ("ssh", "docker", "podman") and bool(re.search(r"(?:\s|^)(?:ba|z|da)?sh(?:\s+-\w+)*$", " ".join(args))
                                                            or head == "ssh" and len(_drop_options(args, ("-p", "-i", "-l", "-o"))) == 1) \
            and _scan(body, depth + 1, True)
    if head in ("bash", "sh", "zsh", "dash"):
        return _scan(body, depth + 1, True)
    return bool(_lang(head)) and _whole(_lang(head), body, True)


def _reads_environ(words):
    """`…/environ` 을 인자로 받아 읽나 — 말로만 든 글(커밋 글, 찾는 말)은 아니다."""
    while words and (words[0] in _LEAD or words[0] == "sudo" or _ASSIGN_WORD.match(words[0])):
        words = words[1:]
    if not words:
        return False
    head, args = words[0].rsplit("/", 1)[-1], words
    if head in ("git", "echo", "printf", "ls", "stat", "test", "["):
        return False
    if head in ("grep", "egrep", "fgrep", "rg"):
        args = _drop_options(words[1:])[1:]      # 첫 인자는 찾는 말
    return any(_ENVIRON.search(w) and not any(c.isspace() for c in w) for w in args)


_READERS = {"cat": 1, "head": 1, "tail": 1, "less": 1, "more": 1, "nl": 1, "tac": 1, "bat": 1, "diff": 1, "strings": 1, "xxd": 1, "source": 1,
            "sed": 2, "grep": 2, "egrep": 2, "fgrep": 2, "rg": 2, "awk": 2, "gawk": 2, "jq": 2, "yq": 2, "cut": 1, "sort": 1, "git": 1}


def opens_file(cmd):
    """파일을 열어 보이는 명령이 들었나 — 그 출력을 값으로 가리면 세션이 가려진 글로 파일을 고쳐 쓴다(설계 5절)."""
    if len(cmd) > _MAX_COMMAND:
        return True
    for words in _simple_commands(cmd):
        while words and (words[0] in _LEAD or words[0] == "sudo" or _ASSIGN_WORD.match(words[0])):
            words = words[1:]
        need = _READERS.get(words[0].rsplit("/", 1)[-1]) if words else None
        if need and len([w for w in words[1:] if not w.startswith("-") and not w.isdigit()]) >= need:
            return True
    return False


def is_env_dump(cmd):
    """환경변수를 찍는 명령인가 — 참일 때만 훅이 출력을 가린다(설계 3절의 꼴). 넉넉히 본다."""
    if len(cmd) > _MAX_COMMAND:
        return bool(_CHEAP.search(cmd))
    return bool(_ENVIRON.search(cmd)) or _scan(cmd, 0) or any(_whole(_lang(h), cmd, False) for h in set(_FED_CODE.findall(cmd)))


def runs_env_dump(cmd):
    """환경을 찍는 명령이 실제로 도나 — 참일 때만 훅이 명령을 고친다(종료 코드가 바뀌므로 좁게 본다)."""
    return len(cmd) <= _MAX_COMMAND and _scan(cmd, 0, strict=True)


_CAPTURED = re.compile(r"""(?<![\w-])([A-Za-z_]\w*\+?=)("?)\$\([^()"']*\)\2""")   # `이름=$(…)`


def printenv_secrets(cmd, depth=0):
    """명령 속 `printenv 이름…` 이 찍을 비밀 이름들. 값만 한 줄씩 나와 `mask_env` 로는 가릴 수 없다."""
    names = []
    if depth > _MAX_DEPTH:
        return names
    if len(cmd) > _MAX_COMMAND:
        names = [a for found in _CHEAP_PRINTENV.findall(cmd) for a in found.split() if is_secret_name(a)]
        return list(dict.fromkeys(names))
    # 변수에 담은 것과 파일로 돌린 것은 화면에 안 나온다
    for words in _simple_commands(_CAPTURED.sub(r"\1x", cmd), mark_out=True):
        if _TO_FILE in words:
            continue
        for i, w in enumerate(words):
            if w.rsplit("/", 1)[-1] == "printenv" and _dumps(words[:i + 1], depth):   # 명령 자리의 printenv
                names += [a for a in words[i + 1:] if not a.startswith("-") and is_secret_name(a)]
                continue
            # 감싼 글 속 — `bash -c '…'`, `ssh 호스트 '…'`, 큰따옴표 속 `$(…)`
            inner = re.findall(r"\$\(([^()]*)\)", w) if "$(" in w else []
            if " " in w and "printenv" in w and _dumps(words, depth):
                inner.append(w)
            for text in inner:
                names += printenv_secrets(text, depth + 1)
    return list(dict.fromkeys(names))

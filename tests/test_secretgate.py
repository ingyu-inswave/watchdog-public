"""저장하기 앞에서 비밀값을 막는 문(이슈 #20765) — `secretgate`. 견본 값은 모두 조각을 이어 짓는 가짜다."""
import ast
import inspect
import json
import random
import re
import textwrap
import threading
import time
import urllib.parse

import pytest

import batch
import console
import secretask
import secretgate as g
import teampromote
import tracker

VALUE = "demo-" + "1234"
PW_LINE = "pw" + "d: " + VALUE
KEY_TEXT = "-----BEGIN " + "PRIVATE KEY-----\n" + "QUJD" * 12 + "\n-----END " + "PRIVATE KEY-----\n"
MINE = "zq7-" + "this-pc-only-" + "value"            # 이 PC 의 실제 비밀값 노릇
PAT = "gh" + "p_" + "a1B2" * 9
FORM = "application/x-www-form-urlencoded"
LOG = "/issues/7/log"


@pytest.fixture(autouse=True)
def rules(monkeypatch):
    real = teampromote._secret_rules
    monkeypatch.setattr(teampromote, "_secret_rules", lambda values=None: real([MINE]))
    monkeypatch.setattr(console, "_read_token", lambda: MINE)      # 관제소 토큰이 실제 비밀값 목록에 든 PC
    g.reset()
    yield
    g.reset()


@pytest.fixture
def conn():
    c = tracker.connect()
    tracker.set_src("web", "POST /secret/make")
    yield c
    tracker.clear_src()
    c.close()


def form(**kv):
    return urllib.parse.urlencode(kv).encode()


def multipart(*parts):
    """[(칸, 값)] 또는 [(칸, 파일 이름, 바이트)] → (Content-Type, 본문)."""
    out = b""
    for p in parts:
        name = f'; filename="{p[1]}"' if len(p) == 3 else ""
        data = p[-1] if isinstance(p[-1], bytes) else p[-1].encode()
        out += f'--BnD\r\nContent-Disposition: form-data; name="{p[0]}"{name}\r\n\r\n'.encode() + data + b"\r\n"
    return "multipart/form-data; boundary=BnD", out + b"--BnD--\r\n"


def scan(body=b"", path=LOG, query="", ctype=FORM):
    return g.scan(path, query, ctype, body)


def spots(found):
    return [(h.where, h.line, h.kind, h.name) for h in found.hits]


def files(*parts, path="/issues/7/file"):
    ctype, body = multipart(("token", "t"), *parts)
    return scan(body, path=path, ctype=ctype)


# ---- 길 표 -------------------------------------------------------------------------

def _paths_in(test):
    """`if` 조건 하나가 받는 길의 견본들 — 같음·앞·뒤·가운데 글자를 이어 짓는다."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
        return [p for v in test.values for p in _paths_in(v)]
    pre = mid = post = ""
    for t in test.values if isinstance(test, ast.BoolOp) else [test]:
        src = ast.unparse(t)

        def const(node):
            return eval(compile(ast.Expression(node), "<길>", "eval"), vars(console))  # noqa: S307
        if isinstance(t, ast.Compare) and ast.unparse(t.left) == "u.path":
            v = const(t.comparators[0])
            return list(v) if isinstance(t.ops[0], ast.In) else [v]
        if isinstance(t, ast.Compare) and isinstance(t.ops[0], ast.In) and ast.unparse(t.comparators[0]) == "u.path":
            mid = const(t.left)
        elif src.startswith("u.path.startswith("):
            pre = const(t.args[0])
        elif src.startswith("u.path.endswith("):
            post = const(t.args[0])
    if not pre and not post:
        return []
    if mid:                                              # `/issues/` + `/file/` + `/note` → `/issues/1/file/1/note`
        return [pre + "1" + mid + "1" + post]
    return [pre + "1" + post]


def _hand_paths():
    """`_do_post` 의 손 갈래가 받는 길 — 소스에서 뽑는다. `action == "x"` 는 그 갈래의 앞 글자 밑으로 센다."""
    out = set()

    def walk(node, prefix):
        for child in ast.iter_child_nodes(node):
            if not isinstance(child, ast.If):
                walk(child, prefix)
                continue
            t = child.test
            left = ast.unparse(t.left) if isinstance(t, ast.Compare) else ""
            mine = prefix
            if left == "action" or left.startswith("parse_issue_path(u.path)[1]"):
                word = eval(compile(ast.Expression(t.comparators[0]), "<동작>", "eval"), vars(console))  # noqa: S307
                out.add(f"{prefix}1/{word}")
            else:
                got = _paths_in(t)
                inside = "".join(ast.unparse(n) for n in child.body)
                heads = [p for p in got if p.endswith("/1")]
                if heads and ("action ==" in inside or "parse_issue_path(u.path)[1] ==" in inside):
                    mine = heads[0][:-1]                 # 동작마다 갈리는 갈래 — 앞 글자만으로는 길이 아니다
                    got.remove(heads[0])
                out.update(got)
            for n in child.body:
                walk(ast.Module([n], []), mine)
            for n in child.orelse:
                walk(ast.Module([n], []), prefix)
    walk(ast.parse(textwrap.dedent(inspect.getsource(console.Handler._do_post))), "")
    out |= {f"/issues/1/{a}" if a else "/issues/1" for a in console.ISSUE_FORM_ACTIONS}
    return out - {"/issues/1/"}


def _route_paths():
    """라우트 표의 이름 → 견본 길. 플러그인 행은 `이름:` 머리를 뗀다."""
    return {re.sub(r"<[^>]+>", "1", re.sub(r"^\w+:", "", r.label)) for r in console.POST_ROUTES.routes()}


def _unlisted(paths):
    return sorted(p for p in paths if g.classify(p) is None)


def _unused(rows, paths):
    lines = [line for _why, block in rows for line in block.split()]
    return sorted(line for line in lines if not any(g.pattern_re(line).fullmatch(p) for p in paths))


def test_every_post_path_is_in_the_table():
    hand, table = _hand_paths(), _route_paths()
    assert len(hand) > 90 and len(table) > 120           # 뽑기가 깨져 빈 것을 견주지 않는다
    assert {"/issues/1/log", "/inbox/new", "/inbox/1/add", "/merge/1/approve", "/projects/1/edit", "/decisions/1/reopen",
            "/issues/1/file/1/note", "/issues/1/session/kill", "/issues/1/ask-turn", "/claude-run"} <= hand
    assert _unlisted(hand | table) == [], "길 표(`secretgate.ROUTES`)에 훑는지 안 훑는지(까닭)를 적는다"


def test_a_new_path_without_a_line_is_caught():
    assert _unlisted({"/issues/1/brand-new"}) == ["/issues/1/brand-new"]


def test_no_line_without_a_route():
    assert _unused(g.ROUTES, _hand_paths() | _route_paths()) == [], "없어진 길의 줄이 `secretgate.ROUTES` 에 남았다"


def test_lines_do_not_disagree():
    for p in _hand_paths() | _route_paths():
        if p not in g._LITERAL and g.classify(p) != g.SELF_WHY:      # 스스로 훑는 초안의 길은 앞줄이라 `/issues/<id>/talk/<op>` 를 이긴다(#20783)
            assert len({why for rx, why in g._SHAPED if rx.fullmatch(p)}) <= 1, p


@pytest.mark.parametrize("path", ["/secret/12", "/api/secret/take", "/settings/save", "/keys/save", "/device", "/api/door/x", "/api/tooltoken/add",
                                  "/api/app/rec/part", "/app/share/sent", "/api/perm", "/api/perm/3/expire",
                                  "/issues/7/report", "/issues/7/commits", "/dbbench/api/conn-save"])
def test_skipped_paths_say_why_and_are_not_scanned(path):
    assert g.skip_reason(path)
    assert scan(form(text=PW_LINE), path=path).hits == ()


@pytest.mark.parametrize("path", ["/issues/new", LOG, "/issues/7", "/decisions/3/answer", "/issues/7/sessionchat", "/talk/new", "/inbox/mark",
                                  "/issues/7/file", "/projects/edge/brief", "/claude-run", "/api/issues/7", "/api/tool/v1/issue", "/no/such/path", "/perm/abc/answer", "/meetings/upload", "/memos/upload"])
def test_scanned_paths(path):
    assert g.skip_reason(path) == ""
    assert scan(form(text=PW_LINE), path=path).hits


# ---- 본문 꼴 -----------------------------------------------------------------------

def test_form_field_says_place_and_line():
    assert spots(scan(form(token="t", text="첫 줄\n둘째\n" + PW_LINE))) == [("글", 3, "비밀번호", "PASSWORD")]


@pytest.mark.parametrize("name, path, where", [("body", "/issues/7", "본문"), ("text", "/decisions/3/answer", "답"), ("title", "/issues/new", "제목"),
                                               ("d12_text", "/issues/7/decisions/answers", "답"), ("due_hint", LOG, "due_hint"),
                                               ("q", "/here/ask", "물음"), ("q", LOG, "검색어"),
                                               ("X" + VALUE, LOG, "본문")])
def test_place_words(name, path, where):
    assert spots(scan(form(**{name: PW_LINE}), path=path))[0][0] == where


def test_multipart_text_and_file():
    ctype, body = multipart(("text", PW_LINE), ("file", "config.env", ("A=1\n" + PW_LINE).encode()))
    assert spots(scan(body, ctype=ctype)) == [("글", 1, "비밀번호", "PASSWORD"), ("config.env", 2, "비밀번호", "PASSWORD")]


def test_deep_json():
    body = json.dumps({"title": "가", "items": [{"note": "나\n" + PW_LINE}]}).encode()
    assert spots(scan(body, ctype="application/json")) == [("메모", 2, "비밀번호", "PASSWORD")]


def test_json_value_under_a_secret_name():
    body = json.dumps({"password": VALUE}).encode()
    assert spots(scan(body, ctype="application/json"))[0][2] == "비밀번호"


def test_json_carried_in_a_form_field():
    """코드 코멘트처럼 JSON 을 칸 하나에 싣는 폼 — 자리를 두 번 말하지 않는다."""
    assert spots(scan(form(payload=json.dumps({"note": PW_LINE})), path="/code-inbox/send")) == [("메모", 1, "비밀번호", "PASSWORD")]
    typed = json.dumps({"db": {"pass" + "word": VALUE}})
    assert scan(form(body=typed), path="/issues/7").hits


@pytest.mark.parametrize("ctype", ["", FORM, "text/plain", "application/json", "multipart/form-data"])
def test_raw_text_whatever_the_header_says(ctype):
    """명령은 날 글을 보내면서 폼 꼴 머리를 단다(urllib 의 기본값). 못 푸는 본문도 날 글로 본다."""
    assert spots(scan(f"## 남은 일\na=b&c\n{PW_LINE}\n".encode(), path="/issues/7/handoff", ctype=ctype)) == [("본문", 3, "비밀번호", "PASSWORD")]


def test_raw_text_that_looks_like_a_form():
    assert scan(("pass" + "word=" + VALUE).encode(), path="/issues/7/handoff").hits


def test_form_sent_with_a_plain_header():
    assert scan(form(text=PW_LINE), ctype="text/plain;charset=UTF-8").hits


def test_query_is_scanned():
    q = urllib.parse.urlencode({"report": "", "note": PW_LINE})
    assert spots(scan(path="/issues/7/close", query=q)) == [("메모", 1, "비밀번호", "PASSWORD")]


def test_deeply_nested_json_does_not_break():
    assert scan(b"[" * 100_000, ctype="application/json").hits == ()


def test_clean_request():
    got = scan(form(text="오늘 할 일을 적는다"))
    assert got == ((), "", False)


@pytest.mark.parametrize("path", ["/meetings/upload", "/memos/upload"])
def test_transcripts_from_the_collector_are_not_blocked(path):
    """자동 수거가 보낸 전사를 막으면 그 녹음의 글이 사라진다 — 사람의 폼만 훑는다."""
    for sent in ({"source": "audio", "rec_size": "9"}, {"source": "file", "orig_name": "a.txt"}):
        assert not scan(form(text=PW_LINE, **sent), path=path).hits
    for typed in ({"source": "paste"}, {}, {"source": "file", "hand": "1"}):
        assert scan(form(text=PW_LINE, **typed), path=path).hits


def test_meeting_form_says_a_person_sent_it():
    src = open("plugins/meetings/meetings.py", encoding="utf-8").read()
    assert 'name="hand" value="1"' in src[src.index("def _upload_card"):src.index("def _list_row")]


# ---- 관제소 토큰 --------------------------------------------------------------------

def test_token_field_is_ignored_everywhere():
    ctype, body = multipart(("token", MINE), ("text", "글"))
    assert not scan(body, ctype=ctype).hits
    assert not scan(form(token=MINE, text="글")).hits
    assert not scan(json.dumps({"token": MINE, "text": "글"}).encode(), ctype="application/json").hits
    assert not scan(query=f"token={MINE}").hits
    assert not scan(f"token={MINE}&text=덜 가린 글".encode()).hits             # 폼답지 않아 날 글로도 본다
    assert not scan(body, ctype="multipart/form-data").hits                    # 경계가 없어 못 푼다


@pytest.mark.parametrize("body, ctype", [
    (("남은 일\n&token=" + PAT).encode(), FORM), (form(token=PAT, text="글"), FORM), (json.dumps({"token": PAT}).encode(), "application/json"),
    (json.dumps({"a": {"token": MINE}}).encode(), "application/json"), (("메모\n&token=" + MINE).encode(), FORM),
    (multipart(("token", PAT))[1], multipart()[0]), (form(payload=json.dumps({"token": PAT})), FORM)])
def test_only_our_own_token_in_its_own_field_is_ignored(body, ctype):
    assert scan(body, path="/issues/7/handoff", ctype=ctype).hits


def test_real_value_elsewhere_is_caught():
    assert spots(scan(form(token=MINE, text="이 값 " + MINE))) == [("글", 1, "이 PC 의 비밀값", "SECRET")]


# ---- 헛걸림 -----------------------------------------------------------------------

_W, _T = "PASS" + "WORD", "to" + "ken"
_ID = "0b9d3c1e-" + "4f5a-4b6c-8d7e-" + "1234567890ab"


@pytest.mark.parametrize("text", [
    "PA" + "SS=1042 FAIL=0", "PA" + "SS=1067/1067", _W + "=%s", _W + "='%(pw)s'", "pw" + "d: abc", _W + "=REDACTED", "pw" + "d: [가림]",
    "pw" + "d: <비밀번호>", _W + ": '[여기에 넣는다]'", "pw" + "d: ********", "pw" + "d: ab****", "pass" + "word=args.password",
    "pass" + "word: process.env.DB_PW,", "pass" + "word: string", "pass" + "word: required,", "pass" + "word=None",
    "docker run -u app -" + "p8080:80 img", _T + ": " + _ID, "private_" + "key: /etc/" + "ssl/private/server-2026.key"])
def test_noise_passes(text):
    assert not scan(form(text=text)).hits


@pytest.mark.parametrize("text", [_W + "=%" + "k3!demo", "pw" + "d: '[" + "k3demo!'", _W + "=DEMO" + "WORD", "client_sec" + "ret: " + _ID,
                                  "api_" + "key: " + _ID, "private_" + "key: /Ab3" + "k9" * 12])
def test_noise_filter_is_narrow(text):
    assert scan(form(text=text)).hits


_KO = "비밀" + "번호"


@pytest.mark.parametrize("text", [f"**{_KO}**: `{VALUE}`", f"**{_KO}:** {VALUE}", f"| {_KO} | {VALUE} |", f"| `pass" f"word` | `{VALUE}` |",
                                  f"`pw`: {VALUE}", f"{_KO}：{VALUE}", f"운영 {_KO}(관리자) = {VALUE}", "**pw" f"d** = hunter!x",
                                  *(f"암호{c} {v} 으로 저장" for c in ":：" for v in (VALUE, "AES-256-" + "k3Demo", "AES-256-GCM-" + "k3Demo", "aes-" + "k3demo!x"))])
def test_passwords_written_in_markdown(text):
    assert spots(scan(form(text="첫 줄\n" + text))) == [("글", 2, "비밀번호", "PASSWORD")]


@pytest.mark.parametrize("text", [f"| {_KO} |\n| {VALUE} |", f"**{_KO}**\n: {VALUE}", f"{_KO} {VALUE}", f"| {_KO} | varchar(50) |", f"| {_KO} | sha256 |",
                                  f"**{_KO}**: 여덟 자 이상", f"| {_KO} | 2026-12-28 |", f"| {_KO} | #20765 |", f"| {_KO} | <넣는다1> |",
                                  f"**{_KO}**: https://a.b/c1?d=2", f"| pass" f"word | /srv/a1/b2 |", "`pw` = getpass1()", f"| {_KO} | read-only |",
                                  f"**{_KO}**: ********", *(f"암호{c} {a} 으로 저장" for c in ":：" for a in ("AES-256-GCM", "AES-256", "aes-128-cbc", "SHA-512", "AES-256-CBC-HMAC-SHA256", "`AES-256-GCM`,"))])
def test_words_about_passwords_pass(text):
    assert not scan(form(text=text)).hits


def test_digits_under_a_real_name_are_still_caught():
    assert scan(form(text="DB_PA" + "SS=104211")).hits


# ---- 첨부 ------------------------------------------------------------------------

def test_private_key_file():
    got = files(("file", "메모.txt", b"clean"), ("file", "server.pem", KEY_TEXT.encode()))
    assert spots(got) == [("server.pem", 0, "비밀 키", "KEY_FILE")] and not got.binary


@pytest.mark.parametrize("ext", ["p12", "pfx", "jks", "KEYSTORE"])
def test_binary_keystore_by_name(ext):
    got = files(("file", f"app.{ext}", b"\x00\x01\x02"))
    assert spots(got) == [(f"app.{ext}", 0, "비밀 키", "KEY_FILE")] and got.binary


@pytest.mark.parametrize("name, binary", [("putty.ppk", False), ("vault.kdbx", True)])
def test_other_key_files_by_name(name, binary):
    got = files(("file", name, b"PuTTY-User-Key-File-3: ssh-ed25519" if not binary else b"\x03\xd9\0\0"))
    assert spots(got) == [(name, 0, "비밀 키", "KEY_FILE")] and got.binary is binary


@pytest.mark.parametrize("codec, bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-be", b"\xfe\xff"), ("utf-16-le", b""), ("utf-16-be", b""),
                                        ("utf-8", b"\xef\xbb\xbf"), ("utf-8", b""), ("cp949", b""), ("utf-32-le", b"\xff\xfe\0\0")])
def test_text_files_in_windows_encodings(codec, bom):
    text = f"서버 정보\r\n{_KO}: {VALUE}\r\n"
    assert spots(files(("file", "a.txt", bom + text.encode(codec)))) == [("a.txt", 2, "비밀번호", "PASSWORD")]


def test_cut_in_the_middle_of_a_letter_is_still_utf8(monkeypatch):
    text = (f"{_KO}: {VALUE}\n" + "가" * 50).encode()
    monkeypatch.setattr(g, "SCAN_MAX", len(text) - 1)
    assert files(("file", "a.txt", text)).hits


def test_harmless_files_pass():
    cert = "-----BEGIN CERTIFICATE-----\n" + "QUJD" * 12 + "\n-----END CERTIFICATE-----\n"
    assert not files(("file", "ca.pem", cert.encode())).hits
    assert not files(("file", "a.png", b"\x89PNG\r\n" + PW_LINE.encode())).hits


def test_only_the_head_of_a_big_file(monkeypatch):
    assert g.SCAN_MAX == 16 * 1024 * 1024
    monkeypatch.setattr(g, "SCAN_MAX", 4096)
    pad = b"x\n" * 2100
    assert not files(("file", "a.log", pad + PW_LINE.encode())).hits
    assert files(("file", "a.log", PW_LINE.encode() + b"\n" + pad)).hits


def test_file_name_holding_a_value_is_not_said_back():
    got = files(("file", f"PASS" f"WORD={VALUE}", PW_LINE.encode()))
    assert [h.where for h in got.hits] == ["파일 이름", "파일"]


# ---- 지문과 승인 --------------------------------------------------------------------

def test_sum_follows_the_caught_text_only():
    a = scan(form(text=PW_LINE, once="1"))
    assert a.sum == scan(form(text="앞에 글이 늘었다\n" + PW_LINE, once="2")).sum and re.fullmatch(r"[0-9a-f]{32}", a.sum)
    assert a.sum != scan(form(text=PW_LINE + "5", once="1")).sum
    assert a.sum != scan(form(text=PW_LINE, once="1"), path="/issues/8/log").sum
    assert a.sum != scan(form(text=PW_LINE + "\n" + "DB_PA" + "SS=other-9")).sum


def test_sum_follows_the_rest_of_the_word():
    """규칙이 값의 앞부분만 집는 꼴 — 뒤가 바뀌어도 승인이 풀린다."""
    a, b = (scan(form(text=PW_LINE + tail)) for tail in ("가1", "가2"))
    assert a.hits and a.sum != b.sum


def test_sum_tells_two_key_files_apart():
    other = KEY_TEXT.replace("QUJD", "WFla")
    assert files(("file", "k.pem", KEY_TEXT.encode())).sum != files(("file", "k.pem", other.encode())).sum
    assert files(("file", "k.p12", b"\0a")).sum != files(("file", "k.p12", b"\0b")).sum


def test_sum_covers_what_is_not_shown():
    lines = [f"DB_PA" f"SS=value-{n}" for n in range(g.HITS_MAX + 5)]
    a, b = scan(form(text="\n".join(lines))), scan(form(text="\n".join(lines[:-1])))
    assert len(a.hits) == len(b.hits) == g.HITS_MAX and a.sum != b.sum


def test_one_decision_answer_has_one_sum_on_both_answer_paths():
    """대화 카드의 하나짜리 답은 `/answer` 로 묻고, 화면을 떠나면 `answers` 로 나간다 — 같은 결정의 답 칸이라 넘긴 것이 함께 듣는다."""
    one = scan(form(opt="2", text=PW_LINE), path="/decisions/12/answer")
    many = "/issues/7/decisions/answers"
    assert one.hits and one.sum == scan(form(d="12", d12_opt="2", d12_text=PW_LINE), path=many).sum
    assert one.sum != scan(form(d="13", d13_text=PW_LINE), path=many).sum                       # 다른 결정
    assert one.sum != scan(urllib.parse.urlencode([("d", "12"), ("d", "13"), ("d12_text", PW_LINE)]).encode(), path=many).sum
    assert one.sum != scan(form(d="12", d12_note=PW_LINE), path=many).sum                       # 다른 칸


def test_allow_lasts_ten_minutes(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(g.time, "monotonic", lambda: now[0])
    assert g.ALLOW_TTL == 600 and not g.allowed("a")
    g.allow("a")
    now[0] += 599
    assert g.allowed("a") and not g.allowed("b")
    now[0] += 2
    assert not g.allowed("a")
    g.allow("c")
    assert list(g._allowed) == ["c"]                     # 지난 승인은 쌓이지 않는다


# ---- 규칙 -----------------------------------------------------------------------

def test_unreadable_rules_do_not_block(monkeypatch):
    def broken():
        raise ValueError(MINE)
    good = teampromote._secret_rules
    monkeypatch.setattr(teampromote, "_secret_rules", broken)
    assert scan(form(text=PW_LINE)) is None
    assert "ValueError" in g.last_error() and MINE not in g.last_error()
    monkeypatch.setattr(teampromote, "_secret_rules", good)
    assert scan(form(text=PW_LINE)).hits and g.last_error() == ""


def test_rules_are_read_once_a_minute(monkeypatch):
    calls, real, now = [], teampromote._secret_rules, [1.0]
    monkeypatch.setattr(teampromote, "_secret_rules", lambda: (calls.append(1), real())[1])
    monkeypatch.setattr(g.time, "monotonic", lambda: now[0])
    for at in (1.0, 30.0, 60.0, 62.0):
        now[0] = at
        scan(form(text="글"))
    assert len(calls) == 2


def test_skipped_rules_could_not_have_matched():
    """글자가 없다고 건너뛰는 규칙은 그 글자 없이는 맞을 수 없다 — 규칙의 이름이나 꼴이 바뀌면 여기서 선다."""
    rules = teampromote._secret_rules()
    assert set(g._NEED) <= {name for name, _rx in rules}
    samples = {"secret:uri-password": "postgres" + "://app:" + VALUE + "@db", "secret:jwt": ".".join(["ey" + "J" + "a" * 12, "b" * 12, "c" * 12]),
               "secret:named-value": "api_" + "KEY=" + "a1b2" * 6, "secret:md-password": "**pass" + "word**: " + VALUE}
    for name, rx in rules:
        if name in g._NEED:
            assert rx.search(samples[name]) and any(w in samples[name].lower() for w in g._NEED[name])
            assert scan(form(text=samples[name])).hits


def test_bounded_rules_catch_the_same_text():
    """scrub 의 두 규칙을 앞 토막에 상한을 둔 꼴로 바꿔 돌린다 — 바탕이 바뀌면 여기서 선다."""
    old = {name: rx for name, rx in teampromote._secret_rules() if name in g._QUICK}
    assert len([1 for name, _rx in teampromote._secret_rules() if name in g._QUICK]) == len(g._QUICK) == len(old)
    bot = "M" + "TIz" * 8 + ".Ab" + "c-_1." + "x9" * 15
    uri = "postgres" + "ql+psycopg://app:" + VALUE + "@db/x"
    seed = random.Random(20765)
    bits = [bot, uri, "N" * 23 + ".abcdef." + "y" * 27, "a" * 30 + bot, "http" + "://a:b@", "https://host:80/x@y", "a.b-c+d" + "://u:p@h", "://u:p@", "x://:p@",
            "M" * 22 + ".abcdef." + "z" * 30, " ", "\n", ".", "-", "O", "://", "@", ":", "/", "글", "\"", "[REDACTED"]
    hit = 0
    for _ in range(4000):
        text = "".join(seed.choice(bits) for _ in range(seed.randint(1, 6)))
        for name, rx in old.items():
            # 앞머리(스킴)의 시작은 달라도 된다 — 값의 자리와 수가 같으면 같은 것을 잡는다
            want, got = ([(m.start(2) if rx.groups else 0, m.end(), rx.groups and m.end(1)) for m in x.finditer(text)] for x in (rx, g._QUICK[name]))
            assert got == want, (name, len(text))
            hit += bool(want)
    assert hit > 1000


@pytest.mark.parametrize("name", ["base64url", "M", "dots"])
def test_one_long_run_of_1mb(name):
    seed = random.Random(1)
    n = 1024 * 1024
    text = {"base64url": lambda: "".join(seed.choices("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_", k=n)),
            "M": lambda: "M" * n, "dots": lambda: "a." * (n // 2) + "://"}[name]()
    text += " to" + "ken pw eyj"                         # 글자가 없어 건너뛰는 규칙도 돌게 한다
    start = time.monotonic()
    files(("file", "a.log", text.encode()))
    assert time.monotonic() - start < 10


def test_plain_text_of_16mb_is_quick():
    text = ("2026-12-28 12:00:00 INFO worker request path=/a/b status=200 took=12ms\n" * 240_000)[:g.SCAN_MAX]
    start = time.monotonic()
    assert not files(("file", "a.log", text.encode())).hits
    assert time.monotonic() - start < 20                 # 재면 3초 안팎이다. 되돌아가기가 겹치면 분 단위가 된다


# ---- 값이 새지 않는다 ------------------------------------------------------------------

def test_no_value_in_anything_said():
    found = files(("text", PW_LINE + "\n" + MINE), ("file", "k.pem", KEY_TEXT.encode()), ("file", f"PASS" f"WORD={VALUE}.txt", b"x"))
    for at in ({"can": "make", "issue": 7, "name": "PASSWORD", "why": ""}, {"can": "new", "issue": None, "name": "PASSWORD", "why": "까닭"}):
        said = repr(found) + g.message(found) + json.dumps(g.payload(found, at), ensure_ascii=False) + g.page_html(found, at, "tok")
        for secret in (VALUE, MINE, "QUJD"):
            assert secret not in said


def test_message_and_payload():
    found = scan(form(text="첫 줄\n" + PW_LINE))
    assert g.message(found) == "비밀번호로 보이는 글이 있어 저장하지 않았다 — 글 2번째 줄. 값을 [가림] 으로 바꿔 다시 쓴다"
    at = {"can": "make", "issue": 7, "name": "PASSWORD", "why": ""}
    assert g.payload(found, at) == {"error": g.message(found), "secret_gate": {
        "sum": found.sum, "hits": [{"where": "글", "line": 2, "kind": "비밀번호"}], **at}}
    key = files(("file", "k.pem", KEY_TEXT.encode()))
    assert g.message(key) == "비밀 키로 보이는 파일이 있어 저장하지 않았다 — k.pem. 그 파일을 빼고 다시 올린다"


def test_message_counts_the_rest_and_names_mixed_kinds():
    found = scan(form(text="\n".join(f"DB_PA" f"SS=value-{n}" for n in range(5))))
    assert "글 1번째 줄, 글 2번째 줄, 글 3번째 줄 외 2곳" in g.message(found)
    assert "글 1번째 줄(비밀번호), 글 2번째 줄(이 PC 의 비밀값)" in g.message(scan(form(text=PW_LINE + "\n" + MINE)))


def test_page_has_three_ways_out():
    found = scan(form(text=PW_LINE))
    page = g.page_html(found, {"can": "make", "issue": 7, "name": "PASSWORD", "why": ""}, "tok")
    for part in ('/secret/make"', '/secret/allow"', 'name="back" value="1"', found.sum, "비밀값 화면에서 넣기", "고쳐 쓴다", "그대로 저장",
                 "한 번 더 누르면 저장된다"):
        assert part in page
    page = g.page_html(found, {"can": "closed", "issue": 7, "name": "PASSWORD", "why": "닫힌 이슈다"}, "tok")
    assert "닫힌 이슈다" in page and "/secret/make" not in page


# ---- 이슈와 값 카드 ------------------------------------------------------------------

def _issue(conn, title="이슈"):
    return tracker.create(conn, title, size="S")


def test_issue_of(conn):
    a, b = _issue(conn), _issue(conn)
    did = secretask.ask(conn, b, "DB_PW", "시험")
    for path in (f"/issues/{a}", f"/issues/{a}/log", f"/api/issues/{a}", f"/secretary/{a}/hold", f"/talk/{a}/add"):
        assert g.issue_of(conn, path, "", FORM, form(iid=b)) == a
    assert g.issue_of(conn, f"/decisions/{did}/answer", "", FORM, b"") == b
    assert g.issue_of(conn, "/inbox/new", "", FORM, form(issue=f"#{b}")) == b
    assert g.issue_of(conn, "/api/notify", f"issue_id={b}", "", b"") == b
    assert g.issue_of(conn, "/code-inbox/send", "", "application/json", json.dumps({"iid": b}).encode()) == b
    ctype, body = multipart(("iid", str(b)))
    assert g.issue_of(conn, "/inbox/mark", "", ctype, body) == b
    for path in ("/issues/new", "/inbox/new", "/issues/99999", "/decisions/99999/answer"):
        assert g.issue_of(conn, path, "", FORM, form(title="글")) is None


def test_place(conn, monkeypatch):
    iid, found = _issue(conn), scan(form(text=PW_LINE))
    assert g.place(conn, iid, found) == {"can": "make", "issue": iid, "name": "PASSWORD", "why": ""}
    assert g.place(conn, None, found)["can"] == "new" and "이슈를 먼저 만든" in g.place(conn, None, found)["why"]
    store = files(("file", "a.jks", b"\0"))
    assert g.place(conn, iid, store)["can"] == "binary" and "직접 놓는다" in g.place(conn, iid, store)["why"]
    monkeypatch.setattr(tracker, "is_ask", lambda _c, _i: True)
    assert g.place(conn, iid, found)["can"] == "ask"
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    got = g.place(conn, iid, found)
    assert got["can"] == "closed" and got["why"]


def test_make(conn):
    iid = _issue(conn)
    code, out = g.make(conn, iid, "PASSWORD")
    assert code == 200 and out["url"].endswith(f"/secret/{out['did']}")
    st = secretask.state(conn, out["did"])
    assert (st["kind"], st["name"], st["why"], st["issue_id"]) == ("wait", "PASSWORD", g.HAND_WHY, iid)
    assert g.make(conn, iid, "PASSWORD") == (200, out)   # 답을 기다리는 카드가 있으면 그 카드다
    assert g.place(conn, iid, scan(form(text=PW_LINE)))["name"] == "PASSWORD"


def test_filled_card_moves_to_the_next_name(conn, monkeypatch):
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **kw: ("", ""))
    iid = _issue(conn)
    first = g.make(conn, iid, "PASSWORD")[1]["did"]
    code, why = secretask.fill(conn, first, "FAKE-" + "value")
    assert code == 200, why
    second = g.make(conn, iid, "PASSWORD")[1]["did"]
    assert second != first and secretask.state(conn, second)["name"] == "PASSWORD_2"
    assert secretask.state(conn, first)["kind"] == "in"  # 든 값은 그대로다


def test_filled_name_is_not_overwritten(conn, monkeypatch):
    iid, filled = _issue(conn), {"PASSWORD", "PASSWORD_2", "A" * 40}
    monkeypatch.setattr(secretask, "filled_card", lambda _c, _i, name: 1 if name in filled else None)
    assert g.place(conn, iid, scan(form(text=PW_LINE)))["name"] == "PASSWORD_3"
    code, out = g.make(conn, iid, "PASSWORD")
    assert code == 200 and secretask.state(conn, out["did"])["name"] == "PASSWORD_3"
    assert g.make(conn, iid, "PASSWORD_2") == (200, out)
    assert secretask.state(conn, g.make(conn, iid, "A" * 40)[1]["did"])["name"] == "A" * 38 + "_2"


def test_two_presses_make_one_card(conn, monkeypatch):
    iid, real, out = _issue(conn), secretask.ask, []
    monkeypatch.setattr(secretask, "ask", lambda *a: (time.sleep(0.05), real(*a))[1])
    gate = threading.Barrier(4)

    def press():
        c = tracker.connect()
        tracker.set_src("web", "POST /secret/make")
        try:
            gate.wait()
            out.append(g.make(c, iid, "PASSWORD"))
        finally:
            c.close()
    ts = [threading.Thread(target=press) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert [code for code, _o in out] == [200] * 4 and len({o["did"] for _c, o in out}) == 1
    assert conn.execute("SELECT count(*) FROM secret_ask").fetchone()[0] == 1


def test_blocked_body_is_parsed_once(conn, monkeypatch):
    iid, calls, real = _issue(conn), [], g._fields
    monkeypatch.setattr(g, "_fields", lambda *a: (calls.append(1), real(*a))[1])
    body = form(text=PW_LINE, iid=iid)
    assert scan(body, path="/inbox/mark").hits
    assert g.issue_of(conn, "/inbox/mark", "", FORM, body) == iid and len(calls) == 1
    assert g.issue_of(conn, "/inbox/mark", "", FORM, form(iid=99999)) is None and len(calls) == 2


def test_make_refuses(conn, monkeypatch):
    iid = _issue(conn)
    for bad in ("", "password", "A B", "A" * 41):
        assert g.make(conn, iid, bad)[0] == 400
    assert g.make(conn, 99999, "PASSWORD")[0] == 404
    with monkeypatch.context() as m:
        m.setattr(tracker, "is_ask", lambda _c, _i: True)
        assert g.make(conn, iid, "PASSWORD")[0] == 409
    tracker.set_src("cli", "issue-log")
    assert g.make(conn, iid, "PASSWORD")[0] == 403
    tracker.set_src("web", "POST /secret/make")
    conn.execute("UPDATE issue SET state='done' WHERE id=?", (iid,))
    conn.commit()
    code, out = g.make(conn, iid, "PASSWORD")
    assert code == 409 and "닫힌 이슈" in out["error"]
    assert conn.execute("SELECT count(*) FROM secret_ask").fetchone()[0] == 0

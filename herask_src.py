"""herask_src — 「여기서 묻기」가 함께 보낼 글을 콘솔 주소에서 다시 읽는다(이슈 #20628, 설계 4.3·4.7).

브라우저가 보낸 글은 원문으로 믿지 않는다. 주소를 풀어 **그 화면이 쓰는 함수로** 원문을 읽고(그래서 화면이 안 여는 것은 여기서도
못 읽는다), 고른 글은 그 원문 안의 자리를 짚는 데만 쓴다. 아무것도 쓰지 않고 세션도 부르지 않는다.

면 넷: 코드 화면의 파일(`file`), 관제소 md 문서(`docs`), 이슈 대화(`talk`), 결과 리포트(`report`). 그 밖의 주소는
`SrcError("place")` 다."""
import bisect
import hashlib
import os
import re
import urllib.parse
from collections import namedtuple
from html.parser import HTMLParser

import codecache
import codeview
import config
import docs_page
import gitlog
import herask
import issue_report_view
import migrate
import plainchat
import posted
import repos
import sessguard
import sessionchat
import sitecfg
import talkflow
import teampromote
import tracker
import transcript

Src = namedtuple("Src", "face key keys url label name here text full_len part missing hash items")

NEAR_LINES = 20                     # 대화에서 고른 줄 앞뒤로 보내는 줄 수
SCAN_BYTES = 64 * 1024 * 1024       # 고른 글을 한 번 찾은 뒤에도 더 옛 회차를 견줘 볼 기록 크기 합
_TALK_RE = re.compile(r"/(?:issues/(\d{1,9})/talk|secretary/(\d{1,9})|talk/(\d{1,9}))", re.ASCII)
_REPORT_RE = re.compile(r"/issues/(\d{1,9})/report/(\d{1,9})", re.ASCII)
_PLACE = "이 화면의 글은 여기서 묻지 못한다"


class SrcError(Exception):
    """원문을 못 읽었다 — `why` 는 gone(없거나 화면이 안 연다)·binary(글이 아니다)·place(묻는 화면이 아니다), `text` 는 사람이 읽을 까닭."""

    def __init__(self, why, text):
        super().__init__(text)
        self.why, self.text = why, text


# ── 주소 ────────────────────────────────────────────────────────────────────

def _split(url):
    """(접두를 뗀 경로, 질의 사전)."""
    try:
        u = urllib.parse.urlsplit(str(url or ""))
    except ValueError:
        raise SrcError("place", _PLACE) from None
    path = u.path
    for base in (config.base_path(), config.BASE_PATH):
        if base and path.startswith(base + "/"):
            path = path[len(base):]
            break
    return path, urllib.parse.parse_qs(u.query, keep_blank_values=True)


def _keep(path, q, *names):
    """저장할 주소 — 같은 글을 다시 여는 데 드는 칸만 남긴다(탭 목록이나 표 같은 것은 버린다)."""
    kept = {n: q[n][0] for n in names if q.get(n) and q[n][0]}
    return path + ("?" + urllib.parse.urlencode(kept) if kept else "")


def _face(path):
    if path.startswith("/code/"):
        return "file"
    if path.startswith("/docs/"):
        return "docs"
    if _TALK_RE.fullmatch(path):
        return "talk"
    if _REPORT_RE.fullmatch(path):
        return "report"
    raise SrcError("place", _PLACE)


def identity(conn, url):
    """(face, key, keys, label) — 원문을 읽지 않는다. 목록과 받아 둔 답 찾기가 쓴다."""
    path, q = _split(url)
    face = _face(path)
    if face == "file":
        repo, _ref, sub = _code_place(path)
        key = f"{repo}:{sub}"
        return face, key, [key], sub.rsplit("/", 1)[-1]
    if face == "docs":
        name, key = _doc_place(path)
        return face, key, [key], name
    if face == "talk":
        issue = _talk_issue(conn, path)
        keys = [f"talk:{n}" for n in tracker.talk_ids(conn, issue["id"])]
        return face, keys[0], keys, f"#{issue['id']} {issue['title']}"
    iid, rid, title = _report_place(conn, path, q)
    key = f"report:{iid}:{rid}"
    return face, key, [key], title


def repo_of(conn, url):
    """그 글이 든 저장소 키 — 파일과 관제소 문서는 그 저장소, 이슈 대화와 리포트는 그 이슈의 저장소(`repos.repo_key_for`, 「저장소 없음」이면 `none`).
    모르면 빈 글이다. 옮긴 새 대화의 폴더를 고르는 데 쓴다(이슈 #20636)."""
    try:
        path, q = _split(url)
        face = _face(path)
        if face == "file":
            return _code_place(path)[0]
        if face == "docs":
            at = docs_page.src_repo_docs()
            return at[0] if at else ""
        return repos.repo_key_for(conn, _talk_issue(conn, path)["id"] if face == "talk" else _report_place(conn, path, q)[0])
    except SrcError:
        return ""


def load(conn, url, quote, before, after, *, scope="full"):
    """화면이 보이는 것과 같은 원문 → `Src`. `scope` 가 `full` 이 아니면 고른 글 앞뒤 `herask.NEAR` 자만 싣는다. 못 읽으면 `SrcError`."""
    path, q = _split(url)
    face = _face(path)
    ident = identity(conn, url)
    args = (conn, path, q, ident, quote or "", before or "", after or "", scope)
    try:
        return {"file": _load_file, "docs": _load_docs, "talk": _load_talk, "report": _load_report}[face](*args)
    except (codeview.NotFound, gitlog.GitError, OSError) as e:
        raise SrcError("gone", str(e) or "글을 읽지 못했다") from e


# ── 조립 ────────────────────────────────────────────────────────────────────

def _quoted(quote):
    q = " ".join(quote.split())
    return "「" + (q[:60] + "…" if len(q) > 60 else q) + "」"


def _digest(text):
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:32]


def _build(ident, url, quote, scope, text, at, end, *, name, here, whole, rows=(), span="", left, missing, digest, cut=False):
    """보낼 만큼 잘라 `Src` 로. `whole` 은 전체를 말하는 줄 `(이름, 값)`, `rows` 는 그 뒤에 더할 줄, `left` 는 안 보낸 것이다.
    잘랐으면 그 두 가지 대신 `span`(비면 `whole` 의 값) 가운데 몇 자인지 한 줄로 말한다 — 자른 뒤에는 「앞뒤 20줄」이 맞지 않는다."""
    width = max(0, end - at)
    limit = herask.MAX_TEXT if scope == "full" else min(herask.MAX_TEXT, 2 * herask.NEAR + width)
    sent, part = herask.cut_text(text, at + width // 2 if at >= 0 else 0, limit)
    part = part or cut
    items = [["고른 글", _quoted(quote)]] if quote.strip() else []
    if part:
        spot = "글 앞부분" if at < 0 else "고른 자리 앞뒤" if quote.strip() else "글 끝부분"
        items.append([spot, f"{span or whole[1]} 가운데 {len(sent):,}자"])
        name = spot
    else:
        items += [list(r) for r in (whole, *rows)]
    items.append(["안 보낸 것", left])
    face, key, keys, label = ident
    return Src(face, key, keys, url, label, name, here, sent, len(text), part, missing, digest, items)


def _whole_text(ident, url, quote, before, after, scope, text, **kw):
    """한 덩이 글(파일·문서·리포트) — 고른 글의 자리를 찾아 조립한다."""
    hit = _find(text, quote, before, after)
    at, end = (hit.at, hit.end) if hit else (-1, -1)
    return _build(ident, url, quote, scope, text, at, end, missing=bool(quote.strip()) and hit is None, digest=_digest(text), **kw)


# ── 코드 화면 ───────────────────────────────────────────────────────────────

def _code_place(path):
    """파일 화면 주소 → (저장소, ref, 경로). 경로 꼴과 저장소 등록은 화면과 같은 관문(`norm_path`·`repo_spec`)이 가른다."""
    repo, ref, action, sub = codeview.parse(path)
    if action != "blob":
        raise SrcError("place", _PLACE)
    try:
        gitlog.repo_spec(repo)
        p = codeview.norm_path(sub)
    except codeview.NotFound as e:
        raise SrcError("gone", str(e)) from e
    if not p:
        raise SrcError("gone", "경로가 없다")
    return repo, ref, p


def _read_code(path, q, hop=False):
    """(바이트, 디스크나 커밋의 크기, 잘렸나) — `codeview._dispatch_file` 과 `render_blob` 의 blob 갈래와 같은 차례로 같은 함수를 부른다."""
    repo, ref, sub = _code_place(path)
    try:
        spec, sha = codeview.resolve_ref(repo, ref)
    except codeview.NotFound:
        moved = None if hop else codeview._gone_ref(repo, ref, "blob", sub, q)      # 지워진 가지 — 화면은 base 의 같은 경로로 옮긴다
        if moved is None or moved.code != 302:
            raise
        return _read_code(*_split(dict(moved.headers)["Location"]), hop=True)
    snap = codecache.glance(repo, sha)
    _wt, wtv, err = codeview._wt_pair(spec, ref, snap, q)
    try:
        codeview.check_file(snap, sub)
    except codeview.NotFound:
        if wtv is None or sub not in wtv.new_files:
            if err:
                raise codeview.NotFound(f"작업 트리를 못 읽어 새 파일인지 못 가렸다: {err}") from None
            raise
    if wtv is not None and sub in wtv.moved:
        raise SrcError("gone", f"{wtv.moved[sub]} 로 옮긴 파일이다")
    if wtv is not None and sub in wtv.unc:
        kind, size, data, why, _cut = codeview._load_work(wtv, sub)
        if why:
            raise SrcError("gone", why)
    else:
        kind, size, data = codeview._load_blob(spec, snap, sha, sub)
    if kind in ("image", "binary"):
        raise SrcError("binary", "글이 아닌 파일이라 묻지 못한다")
    return data[:codeview.CODE_VIEW_MAX_BYTES], size, size > codeview.CODE_VIEW_MAX_BYTES


def _load_file(conn, path, q, ident, quote, before, after, scope):
    data, size, cut = _read_code(path, q)
    return _whole_text(ident, _keep(path, q, "wt", "v"), quote, before, after, scope, _decode(data), cut=cut, name="파일 전체",
                       here="이 글", whole=("파일 전체", f"{ident[3]} · {size:,} B"), left="다른 파일, 이슈 대화")


def _decode(data):
    return data.decode("utf-8", "replace").removeprefix("\ufeff")


# ── 관제소 문서 ─────────────────────────────────────────────────────────────

def _doc_place(path):
    """관제소 md 문서 주소 → (파일 이름, key). 저장소 자리를 알면 코드 화면에서 연 그 파일과 같은 key 다."""
    parts = urllib.parse.unquote(path[len("/docs/"):]).split("/")
    if len(parts) != 2 or parts[0] != docs_page.CONSOLE_KEY or not parts[1].endswith(".md"):
        raise SrcError("place", _PLACE)
    at = docs_page.src_repo_docs()
    return parts[1], f"{at[0]}:{at[1]}/{parts[1]}" if at else f"docs:{parts[1]}"


def _load_docs(conn, path, q, ident, quote, before, after, scope):
    name = _doc_place(path)[0]
    data = None
    if any(d["name"] == name for d in docs_page.console_docs()):
        data = docs_page._open_plain(os.path.join(docs_page.CONSOLE_DIR, name))
    if data is None:
        raise SrcError("gone", "없는 문서다")
    return _whole_text(ident, path, quote, before, after, scope, _decode(data), name="문서 전체", here="이 글",
                       whole=("문서 전체", f"{name} · {len(data):,} B"), left="다른 문서, 이슈 대화")


# ── 이슈 대화 ───────────────────────────────────────────────────────────────

def _talk_issue(conn, path):
    """대화 면 주소 → 이슈 행. 대화로 시작해 팀으로 올린 옛 번호는 화면처럼(`console._moved_chat`) 새 번호로 연다."""
    iid = int(next(g for g in _TALK_RE.fullmatch(path).groups() if g))
    if plainchat.get(conn, iid) is not None:
        iid = teampromote.promoted_to(conn, iid) or iid
    issue = tracker.get(conn, iid)
    if issue is None:
        raise SrcError("gone", "없는 이슈다")
    return issue


def _talk_lines(rows, chats):
    """세션 기록 → [(누구, 글)]. 대화 면이 그리는 사람 말과 세션 말이고, 도구 줄은 누구가 빈 글이다(자리만 잰다, 보내지 않는다).
    표지만 있는 글은 `chats`(그 세션에 보낸 글 행)에서 찾고, 못 찾으면 화면처럼 뺀다."""
    by_mid, out = {c["mid"]: c for c in chats}, []
    for tn in transcript.turns(rows):
        for e in tn["entries"] + tn["notes"]:
            if e["t"] == "mine":
                c = by_mid.pop(e["mid"], None)
                if c is not None:
                    out.append(("사람", c["text"]))
            elif e["t"] == "say":
                out.append(("세션", e["text"]))
            elif e["t"] == "tool":
                out.append(("", "\n".join([*transcript._strings(e["input"]), e["result"] or ""])))
            elif sessionchat.wake_acct(e["text"]) is not None:
                continue
            elif posted.read(e) is not None:
                out.append(("관제소", e["text"]))
            elif e["t"] == "prompt":
                first = plainchat.read_prompt(e["text"])
                out.append(("발사 글", e["text"]) if first is None else ("사람", first[0]))
            else:
                out.append(("사람" if e.get("who") == "human" else "다른 세션", e["text"]))
    out += [("사람", c["text"]) for c in by_mid.values()]          # 아직 안 읽은 글 — 화면도 끝에 세운다
    return [(who, t) for who, t in out if (t or "").strip()]


def _in_lines(lines, quote, before, after):
    """고른 글이 든 줄 → (줄 번호, `_Hit`) 또는 None. 두 말풍선에 걸친 글도 찾게 이어 붙인 글에서 찾는다."""
    starts, n = [], 0
    for _who, t in lines:
        starts.append(n)
        n += len(t) + 1
    hit = _find("\n".join(t for _who, t in lines), quote, before, after)
    return None if hit is None else (bisect.bisect_right(starts, hit.at) - 1, hit)


def _registry():
    try:
        return sessguard.registry_rows()
    except sessguard.RegistryError:
        return None


def _seek(conn, iid, session, quote, before, after):
    """고른 글이 든 회차 → (줄 목록, 줄 번호, 자리 셈) 또는 None. 새 회차부터 보고, 앞뒤가 다 맞으면 거기서 멈춘다. 말한 줄 어디에도
    없을 때만 도구 줄을 본다(같은 말이 도구 결과에도 흔히 있다). 고른 글이 없으면 가장 새 회차의 마지막 줄이다."""
    ths = talkflow.threads(conn, iid, registry=_registry())
    if session:
        ths = [t for t in ths if t["sid8"] == session]
        if not ths:
            raise SrcError("gone", "이 이슈에 붙은 세션이 아니다")
    best, tools, seen, spent = None, None, set(), 0
    for t in reversed(ths):
        if t["sid"] in seen or not talkflow.drawable(t, session):
            continue
        seen.add(t["sid"])
        try:
            spent += os.path.getsize(t["path"])
        except OSError:
            continue
        if best is not None and spent > SCAN_BYTES:
            break
        rows, _cut = talkflow.read_rows(t["path"], since_ms=0, full=True)
        lines = _talk_lines(rows, tracker.talk_chats(conn, iid, t["sid"]))
        said = [i for i, (who, _t) in enumerate(lines) if who]
        if not quote.strip():
            if said:
                return lines, said[-1], (0, 0)
            continue
        hit = _in_lines([lines[i] for i in said], quote, before, after)
        if hit is not None:
            if best is None or hit[1].score > best[2]:
                best = (lines, said[hit[0]], hit[1].score)
            if hit[1].exact:
                break
        elif best is None and tools is None:
            only = [i for i, (who, _t) in enumerate(lines) if not who]
            hit = _in_lines([lines[i] for i in only], quote, before, after)
            tools = None if hit is None else (lines, only[hit[0]], hit[1].score)
    return best or tools


def _aside(conn, iid, quote):
    """대화 면에는 서지만 세션 기록이 아닌 글(결정 카드, 기록 줄, 받아 둔 글)에서 골랐나."""
    for n in tracker.talk_ids(conn, iid):
        for r in [*tracker.decisions(conn, n), *tracker.logs(conn, n)]:
            if locate("\n".join(transcript._strings(dict(r))), quote, "", "") >= 0:
                return True
    return any(locate(c["text"] or "", quote, "", "") >= 0 for c in tracker.talk_chats(conn, iid))


def _load_talk(conn, path, q, ident, quote, before, after, scope):
    issue = _talk_issue(conn, path)
    iid, session = issue["id"], (q.get("session") or [""])[0]
    head = f"이슈 #{iid} {issue['title']}\n\n{(issue.get('body') or '').strip()}".rstrip()
    asked = bool(quote.strip())
    hit = _seek(conn, iid, session, quote, before, after)
    own = _find(head, quote, before, after)
    if own is not None and (hit is None or own.score > hit[2]):
        hit = None
    text, sent, mark = head, "", ""
    at, end = (own.at, own.end) if own else (-1, -1)
    missing = asked and own is None and hit is None and not _aside(conn, iid, quote)
    if hit is not None:
        lines, i, _score = hit
        back = [j for j in range(i - 1, -1, -1) if lines[j][0]][:NEAR_LINES if asked else NEAR_LINES - 1][::-1]
        fore = [j for j in range(i + 1, len(lines)) if lines[j][0]][:NEAR_LINES]
        text += "\n\n[대화]"
        for j in [*back, i, *fore]:
            who, said = lines[j]
            if j == i:
                at = end = len(text)
            if who:
                text += f"\n\n{who}: {said}"
            if j == i and who:
                spot = _find(said, quote, before, after)
                at = len(text) - len(said) + (spot.at if spot else 0)
                end = at + (spot.end - spot.at if spot else 0)
                mark = said if asked else ""
        sent = f"고른 글 앞뒤 {max(len(back), len(fore))}줄" if asked else f"마지막 {len(back) + 1}줄"
    rows = [("대화", sent or "안 보냄")]
    # 대화는 늘 자란다 — 이슈 글과 고른 줄만 해시에 넣어야 뒤에 말이 붙은 것을 「글이 바뀌었다」로 읽지 않는다
    name = "이슈 글과 앞뒤 대화" if sent else "이슈 글"
    return _build(ident, _keep(path, q, "session"), quote, scope, text, at, end, name=name, span=f"#{iid} {name}",
                  here="이 대화", whole=("이슈", f"#{iid} 제목과 본문"), rows=rows, left="파일, 세션의 도구 기록", missing=missing,
                  digest=_digest(head + "\0" + mark))


# ── 결과 리포트 ─────────────────────────────────────────────────────────────

def _report_place(conn, path, q):
    """리포트 열람 주소 → (이슈, 리포트, 제목). 옮긴 리포트의 옛 번호는 화면처럼 새 번호로 연다."""
    if (q.get("dl") or [""])[0] == "1":
        raise SrcError("place", _PLACE)
    iid, rid = map(int, _REPORT_RE.fullmatch(path).groups())
    rep = tracker.get_report(conn, iid, rid)
    if rep is None:
        rid = migrate.mapped_report(conn, iid, rid)
        rep = None if rid is None else tracker.get_report(conn, iid, rid)
    if rep is None:
        raise SrcError("gone", "없는 리포트다")
    return iid, rid, rep["title"]


class _Text(HTMLParser):
    """리포트 HTML 에서 사람이 읽는 글만. 스크립트·꾸밈·주석·그림(속성에 박힌 것까지)은 빠지고 덩이마다 줄이 바뀐다."""
    SKIP = {"script", "style", "template", "noscript", "title", "desc"}
    INLINE = {"a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "del", "dfn", "em", "font", "i", "img", "ins", "kbd", "label",
              "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup", "time", "tspan", "u", "var", "wbr"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.pre = [], [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip.append(tag)
        self.pre += tag == "pre"
        self._gap(tag)

    def handle_startendtag(self, tag, attrs):
        self._gap(tag)

    def handle_endtag(self, tag):
        if tag in self.skip:
            del self.skip[self.skip.index(tag):]
        self.pre -= tag == "pre" and self.pre > 0
        self._gap(tag)

    def _gap(self, tag):
        if tag in ("td", "th"):
            self.out.append("\t")
        elif tag not in self.INLINE:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data if self.pre else re.sub(r"\s+", " ", data))


def _html_text(data):
    p = _Text()
    p.feed(_decode(data))
    p.close()
    text = re.sub(r"[ \t]*\t[ \t]*", "\t", "".join(p.out))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+\n", "\n", text)).strip()


def _load_report(conn, path, q, ident, quote, before, after, scope):
    iid, rid, title = _report_place(conn, path, q)
    data = issue_report_view.body(conn, iid, rid)
    if data is None:
        raise SrcError("gone", "지워졌거나 본문 파일이 사라진 리포트다")
    text = _html_text(data)
    return _whole_text(ident, f"/issues/{iid}/report/{rid}", quote, before, after, scope, text, name="리포트 전체", here="이 리포트",
                       whole=("리포트 전체", f"{title} · {len(text):,}자"), left=f"그림, 이슈 #{iid} 의 대화, 다른 파일")


# ── 고른 글의 자리 ──────────────────────────────────────────────────────────
# 브라우저의 고른 글은 공백이 눌리고 md 꾸밈이 빠져 있다. 두 쪽에서 같은 것을 빼고 견준 뒤 원문 자리로 되돌린다. `STRICT` 는 공백만,
# `LOOSE` 는 `mdrender.md_html` 이 글자로 안 그리는 것까지 뺀다. 줄 머리 표지는 원문에서만 뺀다 — 고른 글의 첫머리 「1. 」은 본문일 수 있다.

_WS = r"[^\S\n]+|\n|[\u200b\u00ad\ufeff]"
_INLINE = r"\]\([^)\s]{1,500}\)|[*`|\[\]\\]|" + _WS
_STRICT = re.compile(_WS)
_LOOSE_Q = re.compile(_INLINE)
_LOOSE = re.compile(r"^[ \t]*```[^\n]*$|^[ \t]*<!--(?:(?!-->).)*-->[ \t]*$"
                    r"|^[ \t]*(?:\|[ \t]*)?:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*(?:\|[ \t]*)?$"
                    r"|^[ \t]*(?:\#{1,6}[ \t]+|>[ \t]?|[-*][ \t]+|\d{1,3}[.)][ \t]+)|" + _INLINE, re.M)
_FEW = 2000             # 앞뒤를 낱낱이 견줄 후보 수 — 한 글자를 고른 큰 파일에서 셈이 몇 초로 늘지 않게


# 고른 글이 놓인 한 자리 — `score` 는 (앞뒤가 겹친 정도, 꾸밈을 빼지 않고도 맞았나), `exact` 는 앞뒤가 빠짐없이 맞았다
_Hit = namedtuple("_Hit", "at end score exact")


class _Norm:
    """글자 몇을 뺀 글과 원문 자리의 짝."""

    def __init__(self, text, drop):
        self.at, self.raw, runs, n, last = [], [], [], 0, 0
        for m in drop.finditer(text):
            if m.start() > last:
                self.at.append(n)
                self.raw.append(last)
                runs.append(text[last:m.start()])
                n += m.start() - last
            last = m.end()
        if last < len(text):
            self.at.append(n)
            self.raw.append(last)
            runs.append(text[last:])
        self.text = "".join(runs)

    def to_raw(self, i):
        k = bisect.bisect_right(self.at, i) - 1
        return self.raw[k] + i - self.at[k]

    def from_raw(self, i):
        k = bisect.bisect_right(self.raw, i) - 1
        if k < 0:
            return 0
        stop = self.at[k + 1] if k + 1 < len(self.at) else len(self.text)
        return min(self.at[k] + i - self.raw[k], stop)


def _same(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _pairs(s):
    return {s[i:i + 2] for i in range(len(s) - 1)}


def _find(text, quote, before, after):
    """고른 글의 자리(`_Hit`), 없으면 None."""
    loose, hits = _Norm(text, _LOOSE), {}
    for norm, drop, strict in ((loose, _LOOSE_Q, 0), (_Norm(text, _STRICT), _STRICT, 1)):
        want = drop.sub("", quote)
        i = norm.text.find(want) if want else -1
        while i >= 0:
            hits[norm.to_raw(i)] = (norm.to_raw(i + len(want) - 1) + 1, strict)
            i = norm.text.find(want, i + 1)
    if not hits:
        return None
    pre, post = _LOOSE_Q.sub("", before), _LOOSE_Q.sub("", after)
    body, cand = loose.text, []
    for at, (end, strict) in hits.items():
        a, b = loose.from_raw(at), loose.from_raw(end)
        same = _same(reversed(pre), reversed(body[max(0, a - len(pre)):a])) + _same(post, body[b:b + len(post)])
        cand.append((same, strict, -at, end, a, b))
    if len(cand) > _FEW:
        cand = sorted(cand, reverse=True)[:_FEW]
    # 이어진 글자만 세면 사이에 낀 줄 번호나 단추 글자 하나에 0 이 된다 — 두 글자 묶음이 겹치는 수를 더한다
    pre2, post2, best = _pairs(pre), _pairs(post), None
    for same, strict, neg, end, a, b in cand:
        near = (len(pre2 & _pairs(body[max(0, a - len(pre) - 20):a])) + len(post2 & _pairs(body[b:b + len(post) + 20]))
                if pre2 or post2 else 0)
        key = (2 * same + near, strict, neg)
        if best is None or key > best[0]:
            best = (key, end, same)
    (ctx, strict, neg), end, same = best
    return _Hit(-neg, end, (ctx, strict), same == len(pre) + len(post) >= 20)


def locate(text, quote, before, after):
    """원문에서 고른 글이 시작하는 자리, 없으면 -1. 여러 번 나오면 앞뒤 글이 가장 많이 겹치는 자리, 그래도 같으면 첫 자리다."""
    hit = _find(text or "", quote or "", before or "", after or "")
    return -1 if hit is None else hit.at


# ── 사내 이름 ───────────────────────────────────────────────────────────────

def names(conn):
    """사내 이름 — 프로젝트, 저장소, 고객사, 이 관제소를 쓰는 사람. 웹에서 찾을 말에 든 것을 화면이 미리 짚는다. 저장소는 화면 이름과
    GitHub 이름, 폴더 이름만 싣는다 — 키(`edge` 같은)는 흔한 낱말이라 아무 검색어나 걸린다."""
    got = [r[0] for r in conn.execute("SELECT name FROM project ORDER BY id")]
    for spec in config.MERGE_REPOS.values():
        got += [spec.get("label"), (spec.get("github") or "").rsplit("/", 1)[-1], os.path.basename(spec.get("path") or "")]
    got += [*migrate.customer_names(), sitecfg.get("me.name", "")]
    out = {}
    for name in got:
        name = str(name or "").strip()
        if len(name) >= 2:
            out.setdefault(name.casefold(), name)
    return list(out.values())

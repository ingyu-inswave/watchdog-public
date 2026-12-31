"""보는 저장소 — 사람이 보는 낱말과 범위 키를 잇고, 기기 쿠키를 읽고 쓴다(이슈 #20179 판 4 작업 1, 설계 5.3~5.6).

**범위 키**는 판 3 의 셈이 쓰는 그 글이다 — 등록 키, 「저장소 없음」(`repos.NO_REPO`), 「안 정함」(빈 글). 「전체」는 None 이다.
이슈 없음(`repos.NO_ISSUE`, `-`)은 사람이 고르는 범위가 아니라 낱말이 없다(판단 70).

| 낱말 | 키 |
|---|---|
| 등록 키 그대로(`watchdog` 등) | 같은 키 |
| `none` | `repos.NO_REPO` |
| `undecided` | `""` |
| `all` | None |

**기억**은 기기 쿠키 `wd_repo_<콘솔 포트>` 다 — 쿠키는 포트를 가리지 않아, 포트를 안 붙이면 한 호스트의 여러 벌(#20204)이 서로의 범위를
바꾼다. **잠시 보기**는 주소의 `?repo=` 한 화면이다. 잠시 보기가 「전체」일 때만 None 으로는 「없음」과 갈리지 않아 `PEEK_ALL` 로 적는다.

가볍게 둔다 — `ui.py` 가 싣는다(`ui.scope()`·`ui.peek()`·`ui.shown_scope()`). 등록부(`repos`)와 DB 는 쓰는 함수 안에서만 연다.
저장소 키 글자는 이 파일에 적지 않는다(핵심 새 파일 규칙)."""
import re
import urllib.parse

import config

ALL = "all"                   # 전체 — 쿠키로는 지워서 말한다(`cookie_header`), 주소 `?repo=all` 은 「이 화면만 전체」
UNDECIDED = "undecided"       # 「안 정함」(빈 키) — `repos.unpicked_key` 의 출처 이름과 같다
NONE = "none"                 # 「저장소 없음」 — `repos.NO_REPO` 와 같은 글(시험이 맞춘다)
PEEK_ALL = "*"                # 잠시 보기가 「전체」 — 저장소 키 형식(`repos.KEY_RE`)에 못 드는 글이라 어느 키와도 안 겹친다

MAX_AGE = 34560000            # 400일 — Chrome 이 받는 가장 긴 쿠키 수명(그 위는 깎는다)
_WORDS = (ALL, UNDECIDED, NONE)
_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{1,31}$")    # `repos.KEY_RE`(= `tracker.PROJECT_KEY_RE`) — 시험이 맞춘다


def cookie_name():
    """이 콘솔 벌의 쿠키 이름 — `wd_repo_<포트>`. 부를 때 읽는다(시험이 포트를 갈아 끼운다)."""
    return f"wd_repo_{config.CONSOLE_PORT}"


def name(key):
    """범위 키 → 사람이 읽는 이름 — 「전체」(None)·「저장소 없음」·「안 정함」·「폴더 모름」(`-`, 이슈 없는 줄의 폴더를 못 읽었다), 등록 키는
    머지 큐가 쓰는 이름(등록 `label`, 등록 밖 키는 키 그대로 — `merge_queue._repo_label` 과 같은 규칙). 표시줄·고르개·차례별 이름 칸이 함께 쓴다."""
    import repos
    fixed = {None: "전체", repos.NO_REPO: repos.NO_REPO_NAME, "": repos.UNDECIDED_NAME, repos.NO_ISSUE: "폴더 모름"}
    if key in fixed:
        return fixed[key]
    spec = config.merge_repo(key)
    return spec["label"] if spec else key


def names(reply):
    """`/menu-counts` 답(`by`·`bby` 의 범위 키, `halt` 의 줄 키, `s`)에 나온 범위 키 → 이름(`name`) — 레일·폰 칩이 「<이름> 문제 n」·
    「<이름> 줄 정지」를 그린다(이슈 #20179 판 4 작업 7). 차례는 등록 차례(`config.MERGE_REPOS`) 먼저, 그 밖은 나온 차례다 — 받는 쪽이 이
    차례로 줄을 세운다. 「전체」(None)는 없다."""
    seen = []
    for part in ("by", "bby"):
        for m in (reply.get(part) or {}).values():
            seen += list(m or ())
    seen += list(reply.get("halt") or ()) + [reply.get("s")]
    keys = [k for k in dict.fromkeys(seen) if isinstance(k, str)]
    reg = [k for k in config.MERGE_REPOS if k in keys]
    return {k: name(k) for k in reg + [k for k in keys if k not in reg]}


def word_of(key):
    """범위 키 → 낱말. 낱말이 없는 키(`-`·형식 밖 글·낱말과 같은 이름의 등록 키)는 None — 고를 수 있는 범위가 아니다."""
    if key is None:
        return ALL
    if not isinstance(key, str):
        return None
    if key == "":
        return UNDECIDED
    if key == NONE:
        return NONE
    if key in _WORDS or not _KEY_RE.match(key):
        return None
    return key


def list_url(path, key):
    """목록 화면 주소에 저장소 낱말을 잇는다(`repo=<낱말>`) — 한 저장소 일을 가리키는 폰 알림이 그 저장소를 싣고 열리게 한다(판 6).
    키가 비었거나(None·빈 글) 낱말이 없으면 주소 그대로다 — 비면 어느 저장소인지 모르는 알림이라 기억한 범위에 맡긴다. 등록부는 열지 않는다:
    등록 밖 키는 받는 쪽(`parse`)이 전체로 접는다. 받는 기기의 기억이 같은 값이면 `entry` 가 잠시 보기를 세우지 않는다."""
    word = word_of(key) if key else None
    if word is None:
        return path
    return path + ("&" if "?" in path else "?") + "repo=" + urllib.parse.quote(word, safe="")


# `repo=` 를 다른 뜻으로 읽는 경로(앱 경로, 그 아래 포함) — 사외 길의 탭 범위를 잇지도, 그 질의를 탭 범위로 읽지도 않는다(판 6 작업 2 고침).
# `web/scope.js` 의 `SKIP` 과 같은 목록이다(시험 `test_scope_relay.py` 가 맞춘다). 새 라우트가 `repo` 질의를 다른 뜻으로 읽으면 둘 다에 더한다.
#   /code        — 코드 랜딩 `?repo=<키>` 옛 주소 호환(`codeview.render_landing` → 그 저장소로 302, 모르면 404), `/code/files?repo=` 찾기 조각
#   /code-inbox  — 바구니 받는 쪽 목록 `/code-inbox/targets?repo=&ref=`
#   /secretary   — 「그 저장소 조수」 `/secretary?repo=<키>`·`/secretary/start?repo=<키>`(#20243)
#   /api         — 머지 큐 목록 API `/api/merge?repo=<키>` 걸러 받기
OTHER_REPO = ("/code", "/code-inbox", "/secretary", "/api")

# 플러그인이 더한 같은 부류의 경로(판 6 작업 3 고침 — `reg.scope_skip`, 예: `/<화면>?repo=<첫 저장소>`). 핵심은 플러그인 이름을
# 적지 않는다(`tests/test_layer_boundary.py`) — 등록부가 `add_other_repo` 로 넣고, 사외 길 문서가 `<html data-relay-skip>` 로 브라우저에 알린다
# (`ui.relay_doc_attrs`). `OTHER_REPO` 와 같이 읽는 곳은 `other_repo` 하나다.
_PLUGIN_OTHER = []
_PREFIX_RE = re.compile(r"^/[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*$")

# 범위를 따라가는 화면들(앱 경로, 그 아래 포함) — `ui.SCOPE_FOLLOW` 의 정본(scope 는 ui 를 못 부른다). 이 경로의 `repo=` 는 탭 범위라
# 플러그인이 `repo=` 를 다른 뜻으로 읽는 경로로 가져가지 못한다(`check_prefix`).
# 규칙 `/rules` 는 이슈 #20293, 대화 `/talk` 는 #20544, 이슈 화면의 탭 「최근 2주」 `/river` 와 「전체 지도」 `/map` 은 #20806 이 더했다
FOLLOW = ("/issues", "/decisions", "/merge", "/rules", "/talk", "/river", "/map")


def check_prefix(prefix):
    """`repo=` 를 다른 뜻으로 읽는 경로 접두로 받을 수 있나 — 아니면 ValueError. 접두는 `/` 로 시작하고 `/` 로 끝나지 않는 앱 경로(빈칸 없는
    마디들)이고, 따라가는 화면(`FOLLOW`)과 그 아래가 아니다. 등록부(`plugin_registry.Reg.scope_skip`)와 `add_other_repo` 가 같이 부른다."""
    if not (isinstance(prefix, str) and _PREFIX_RE.match(prefix)):
        raise ValueError(f"접두는 / 로 시작하고 / 로 끝나지 않는 앱 경로다: {prefix!r}")
    if any(prefix == f or prefix.startswith(f + "/") for f in FOLLOW):
        raise ValueError(f"따라가는 화면의 repo= 는 탭 범위라 다른 뜻으로 못 읽는다: {prefix}")


# `OTHER_REPO` 경로에서 탭 범위를 싣는 질의 이름(판 6 작업 2 고침 2) — 그 경로의 `repo=` 와 겹치지 않게 따로 둔다. 읽는 곳은 `relay_tab`·
# `referer_word` 와 `web/scope.js` 의 잇기뿐이다 — 라우트 자신은 읽지 않는다.
WDSCOPE = "wdscope"

# POST 동작 주소의 `repo=` 가 대상 저장소인 경로(판 6 작업 2 고침 2) — 사외 길에서 그 질의를 탭 범위로 읽지 않는다(탭 범위는 보던 화면의
# Referer). 문서로 열리는 경로가 아니라 링크·조각 잇기와는 상관없어 `web/scope.js` 에는 없다.
#   /merge/resume                — 정지 해제 `?repo=<풀 저장소>`(`merge_queue.handle_resume`, 화면 `_halt_card` 의 폼 action)
#   /issues/<id>/merge-request   — 머지 대기 등록 `?repo=<저장소>`(CLI 평문 경로, `merge_queue.handle_request_api`)
_ACTION_REPO = re.compile(r"^/(merge/resume|issues/[^/]+/merge-request)$")


# 플러그인이 더한 「따라가는 화면」(이슈 #20183 판 3 — `reg.scope_follow`) — [(앱 경로, 사람이 읽는 이름)]. 화면이 제 첫 값을 보는 저장소로
# 정하고 고르개의 `wd:scope` 를 듣는 것은 그 화면 몫이다. 여기 든 경로는
# 고르개 판 「따라가는 화면: …」 줄에 이름이 든다(`scope_picker.follows_text`). `FOLLOW` 에는 넣지 않는다 — 그 화면들은 서버가 본문을 거르고
# 잠시 보기 띠가 서는 화면이고, 플러그인 화면은 제 스크립트가 따라간다. 사외 길에서 이 경로의 `repo=` 는 다른 화면처럼 탭 범위다.
_PLUGIN_FOLLOW = []


def add_follow_screen(path, label):
    """플러그인 화면 하나를 「따라가는 화면」에 더한다(`plugin_registry` 가 부른다). 경로는 `check_prefix` 를 지나고 `repo=` 를 다른 뜻으로 읽는
    경로(`other_repo`)가 아니어야 한다 — 그 경로의 `repo=` 는 탭 범위가 아니라 따라갈 값을 못 받는다. 이름은 빈칸만이 아닌 글. 어긋나면 ValueError,
    같은 경로가 이미 있으면 그대로다."""
    check_prefix(path)
    if other_repo(path):
        raise ValueError(f"repo= 를 다른 뜻으로 읽는 경로는 따라가는 화면이 못 된다: {path}")
    if not (isinstance(label, str) and label.strip()):
        raise ValueError(f"따라가는 화면 이름이 비었다: {path}")
    if path not in (p for p, _ in _PLUGIN_FOLLOW):
        _PLUGIN_FOLLOW.append((path, label.strip()))


def plugin_follow():
    """플러그인이 더한 따라가는 화면들 `((경로, 이름), …)` — 등록 차례."""
    return tuple(_PLUGIN_FOLLOW)


def follow_screen(path):
    """앱 경로가 플러그인이 더한 따라가는 화면(그 아래 포함)인가."""
    p = str(path or "")
    return any(p == x or p.startswith(x + "/") for x, _ in _PLUGIN_FOLLOW)


def add_other_repo(prefix):
    """플러그인 경로 하나를 `repo=` 를 다른 뜻으로 읽는 경로에 더한다(`plugin_registry` 가 부른다). 접두는 `/` 로 시작하고 `/` 로 끝나지 않는
    앱 경로(빈칸 없는 마디들)이고 따라가는 화면이 아니다(`check_prefix`) — 아니면 ValueError. 이미 있으면 그대로다."""
    check_prefix(prefix)
    if prefix not in OTHER_REPO and prefix not in _PLUGIN_OTHER:
        _PLUGIN_OTHER.append(prefix)


def plugin_other_repo():
    """플러그인이 더한 경로들(등록 차례) — 사외 길 문서 표지 `data-relay-skip` 이 싣는다."""
    return tuple(_PLUGIN_OTHER)


def other_repo(path):
    """앱 경로가 `repo=` 를 다른 뜻으로 읽는 라우트인가(`OTHER_REPO`, 플러그인이 더한 것 포함)."""
    p = str(path or "")
    return any(p == x or p.startswith(x + "/") for x in OTHER_REPO + tuple(_PLUGIN_OTHER))


def action_repo(path):
    """앱 경로가 POST 동작 질의 `repo=` 를 대상 저장소로 읽는 라우트인가(`_ACTION_REPO`)."""
    return bool(_ACTION_REPO.match(str(path or "")))


def _tab_key(path):
    """사외 길에서 그 앱 경로의 탭 범위를 싣는 질의 이름 — `repo=` 를 다른 뜻으로 읽는 경로는 `wdscope`, 그 밖은 `repo`."""
    return WDSCOPE if other_repo(path) or action_repo(path) else "repo"


def carry_url(value, word):
    """사외 길 되돌려 보내기 주소에 탭의 낱말을 잇는다(판 6 작업 2 고침) — 콘솔 앱 경로(`/…`, `//` 아님)이고 그 경로의 범위 이름
    (`repo`, `OTHER_REPO` 경로는 `wdscope` — 고침 2)이 아직 없을 때만, 낱말이 있고 「전체」가 아닐 때만. 조각 `#…` 은 뒤에 그대로.
    그 밖은 값 그대로."""
    if (not word or word == ALL or not isinstance(value, str) or not value.startswith("/") or value.startswith("//")):
        return value
    parts = urllib.parse.urlsplit(value)
    key = _tab_key(parts.path)
    if key in urllib.parse.parse_qs(parts.query, keep_blank_values=True):
        return value
    q = parts.query + ("&" if parts.query else "") + key + "=" + urllib.parse.quote(word, safe="")
    return urllib.parse.urlunsplit(parts._replace(query=q))


def referer_word(headers):
    """사외 길 요청의 같은 출처 `Referer` 에 든 탭 범위 낱말 — 탭이 보던 화면의 범위다(POST 폼·주소에 범위가 없는 요청 몫). 같은 출처는
    바깥 주소 `<origin><접두>` 아래(origin 을 모르면 경로가 접두 아래)다. 그 화면의 범위 이름은 `repo=`, 그 화면이 `repo=` 를 다른 뜻으로
    읽는 경로(`OTHER_REPO`)면 `wdscope=` 다(고침 2 — 코드 화면 안에서 한 번 더 옮겨도 남는다). 없으면 None.
    손님 요청은 중계가 `Referer` 를 떼므로(`relayproto.request_headers`) 늘 None 이다."""
    ref = (headers.get("Referer") or "").strip()
    if not ref:
        return None
    base = config.base_path()
    outside = config.request_outside_base()
    try:
        u = urllib.parse.urlsplit(ref)
    except ValueError:
        return None
    if outside.startswith(("http://", "https://")):
        o = urllib.parse.urlsplit(outside)
        if (u.scheme, u.netloc) != (o.scheme, o.netloc):
            return None
    path = u.path
    if base:
        if path != base and not path.startswith(base + "/"):
            return None
        path = path[len(base):] or "/"
    got = urllib.parse.parse_qs(u.query, keep_blank_values=True).get(_tab_key(path))
    return got[0] if got else None


def relay_tab(headers, query, path=None):
    """사외 길 요청의 탭 범위 낱말 → `(낱말 글, Referer 에서 왔나)`. 그 경로의 범위 이름(`repo`, `repo=` 를 다른 뜻으로 읽는 경로와 POST 동작
    경로는 `wdscope` — `_tab_key`)이 질의에 있으면 그 값, 없으면 같은 출처 `Referer` 의 것(`referer_word`), 둘 다 없으면 빈 글이다.
    Referer 에서 왔으면 GET 문서가 그것을 제 주소에 적는다(`ui.relay_doc_attrs` 의 `data-relay-fill`, 고침 2)."""
    got = urllib.parse.parse_qs(query or "", keep_blank_values=True).get(_tab_key(path))
    if got is not None:
        return got[0], False
    ref = referer_word(headers)
    return ref or "", ref is not None


def parse(word, conn):
    """낱말 → `(ok, 범위 키)`. 모르는 낱말(빈 글·`-`·형식 밖)과 지금 등록 표에 없는 키는 `(False, None)` — 키 쪽은 「전체」로 접힌다.
    `all` 은 `(True, None)`. 글자 크기는 가리지 않는다 — 대문자 `NONE` 은 모르는 낱말이다."""
    if not isinstance(word, str):
        return False, None
    if word == ALL:
        return True, None
    if word == UNDECIDED:
        return True, ""
    if word == NONE:
        return True, NONE
    if not _KEY_RE.match(word):
        return False, None
    import repos
    return (True, word) if repos.get(conn, word) else (False, None)


def cookie_header(key):
    """`Set-Cookie` 값 — 서버 모듈(`server/webauth.py`)과 같은 꼴을 콘솔 안에 따로 둔다(서버 모듈 import 금지). 경로는 사이트 접두 아래,
    `Secure` 는 요청이 아니라 설정(`config.COOKIE_SECURE`)이 정한다. 「전체」(None)는 기억을 지운다(`Max-Age=0`)."""
    word = word_of(key)
    if word is None:
        raise ValueError(f"낱말이 없는 범위다: {key!r}")
    out = f"{cookie_name()}={'' if word == ALL else word}; Path={config.base_path()}/; HttpOnly; SameSite=Lax"
    if config.COOKIE_SECURE:
        out += "; Secure"
    return out + ("; Max-Age=0" if word == ALL else f"; Max-Age={MAX_AGE}")


def cookie_word(headers):
    """요청 `Cookie` 머리에서 이 벌의 낱말 — 없으면 빈 글(사외 길은 중계가 쿠키를 떼므로 늘 빈 글)."""
    raw = headers.get("Cookie", "") or ""
    name = cookie_name()
    for part in raw.split(";"):
        key, _, val = part.strip().partition("=")
        if key == name:
            return val.strip()
    return ""


def entry(headers, query, connect=None, path=None):
    """요청 들머리의 판정 → `(기억한 범위 키, 잠시 보기)`. 기억은 쿠키(모르는 값은 전체=None), 잠시 보기는 질의 `repo=` 이고
    빈 값·모르는 값·기억한 값과 같은 값은 None(없음), 「전체」는 `PEEK_ALL` 이다. 쿠키도 `repo=` 도 없으면 DB 를 열지 않는다(요청마다
    도는 자리). 읽다가 실패하면 전체·없음 — 범위 때문에 화면이 못 열리지는 않는다.

    사외 길(`config.request_is_relay()`)은 중계가 쿠키를 떼므로 질의 `repo=` 가 **기억 값**이다 — 그 탭의 기억이고(판 6, r1 판단 52), 잠시
    보기는 늘 없다(띠가 서지 않고 메뉴 숫자·표시줄도 그 값으로 센다). 탭이 링크·조각 받기마다 그 값을 잇는다(`web/scope.js`). 질의에
    `repo=` 가 없으면 같은 출처 `Referer` 의 것이다(`relay_tab`) — POST 폼과 그 뒤 되돌려 보내기가 탭 값을 잃지 않게(판 6 작업 2 고침).
    `path`(앱 경로)가 그 질의를 다른 뜻으로 읽는 라우트(`OTHER_REPO`)나 POST 동작 경로(`/merge/resume` 등)면 제 `repo=` 는 읽지 않고
    `wdscope=`, 없으면 Referer 다(고침 2). 「전체」는 주소에 `repo=all` 로 적힌다 — 뒤로 가기가 싣는 낡은 Referer 를 이긴다."""
    word = cookie_word(headers)
    got = urllib.parse.parse_qs(query or "", keep_blank_values=True).get("repo")
    peek_word = (got or [""])[0]
    if config.request_is_relay():
        word, peek_word = relay_tab(headers, query, path)[0], ""     # 쿠키가 오더라도 사외 길의 기억은 주소다
    if not word and not peek_word:
        return None, None
    try:
        if connect is None:
            import tracker
            connect = tracker.connect
        conn = connect()
        try:
            ok, key = parse(word, conn)
            scope = key if ok else None
            pok, pkey = parse(peek_word, conn)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 — 범위는 부가 판정이다
        return None, None
    if not pok or pkey == scope:
        return scope, None
    return scope, PEEK_ALL if pkey is None else pkey

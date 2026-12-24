"""meetings 팀 플러그인(이슈 #947 판 E) — 회의록, 메모, 회의록 메일 공유, STT 인제스트.

라우트는 정확 셋(목록, 업로드 둘), 접두 둘(상세·녹음 조각, 메모 상세), 술어 넷(회의록·메모 동작, 앱 녹음의 글·단추)이다.
검색 갈래 둘, 번호 점프 제공자, 폰 앱 녹음 제공자(`recdoor`), 받아쓰기 제공자(`sttdoor`), 백업 대상 둘, 메뉴 한 줄(「기록」 그룹 맨 앞)을 등록한다.

동작 술어는 옛 콘솔 사슬의 허용 목록 그대로다 — 목록 밖 꼬리(`…/rerun/`)는 표가 모르는 주소라
토큰 검사 전에 404 다(라우트 골든). 동작 이름은 꼬리로 가른다(옛 사슬과 같이 `endswith`) — 앞을
`/` 로 쪼개면 id 자리에 `/` 가 든 주소가 500 이 된다. 토큰 검사는 콘솔의 플러그인 POST 어댑터가 한다."""
import meetings
import memos
import recdoor
import share
import sttdoor
import ui

# (꼬리, 처리) — 옛 사슬의 갈래 순서 그대로다. 꼬리끼리 겹치지 않는다. 처리 함수는 부를 때 모듈에서
# 찾는다(옛 사슬처럼) — 테스트가 `meetings.handle_*` 를 갈아 끼우면 라우트도 따라간다.
_M = (("/rerun", lambda mid, form: meetings.handle_rerun(mid)),
      ("/speakers/name", lambda mid, form: meetings.handle_name_speaker(mid, form)),
      ("/terms/add", lambda mid, form: meetings.handle_add_term(mid, form)),
      ("/to-issues", lambda mid, form: meetings.handle_to_issues(mid, form)),
      ("/reviewed", lambda mid, form: meetings.handle_reviewed(mid, form)),
      ("/share", lambda mid, form: share.handle_share(mid, form)),
      ("/delete", lambda mid, form: meetings.handle_delete(mid)))
_N = (("/rerun", lambda mid, form: memos.handle_rerun(mid)),
      ("/to-issues", lambda mid, form: memos.handle_to_issues(mid, form)),
      ("/delete", lambda mid, form: memos.handle_delete(mid)))
_R = (("/text", lambda rid, form: recdoor.handle_text(rid, form)),)      # 수거기가 앱 녹음의 글을 올린다(이슈 #20594)
_D = (("/again", lambda rid, form: recdoor.handle_again(rid)),            # 「폰에서 받은 녹음」 카드의 단추
      ("/delete", lambda rid, form: recdoor.handle_delete(rid)))


def _pred(prefix, acts, skip=()):
    tails = tuple(t for t, _fn in acts)
    upload = prefix + "upload"
    return lambda path: (path.startswith(prefix) and path != upload and path.endswith(tails)
                         and not (skip and path.startswith(skip)))


def _action(prefix, acts):
    def run(path, form):
        for tail, fn in acts:
            if path.endswith(tail):
                return fn(path[len(prefix):-len(tail)], form)
        raise LookupError(path)          # 술어가 거른 주소만 온다
    return run


def _wrap(fn):
    """`(code, body, loc)` 핸들러 → 플러그인 POST 응답. loc 이 있으면 302(PRG)."""
    def page(path, form, token=""):
        code, body, loc = fn(path, form)
        return (302, loc, "redirect") if loc else (code, body, None)
    return page


def _list(path, q, token=""):
    text, sort, upload = ((q.get(k) or [""])[0] for k in ("q", "sort", "upload"))
    return 200, meetings.render_list_page(token, q=text, sort=sort, upload=upload == "1"), None


def _meeting_get(path, q, token=""):
    rest = path[len("/meetings/"):]
    if "/clip/" in rest:
        mid, _, clip = rest.partition("/clip/")
        data = meetings.read_clip(mid, clip)
        if data is None:
            return 404, ui.not_found_page(path), None
        return 200, data, "audio/wav"
    code, body = meetings.render_detail_page(rest, token)
    return code, body, None


def _memo_get(path, q, token=""):
    code, body = memos.render_detail_page(path[len("/memos/"):], token)
    return code, body, None


class _Jump:
    """번호 점프의 회의록 갈래(`M<n>`) — 핵심 `jump` 가 `PROVIDERS["meeting_jump"]` 로 부른다."""

    @staticmethod
    def find(n):
        mid = meetings.find_by_no(n)
        meta = meetings.load_meta(mid) if mid else None
        if meta is None:
            return None
        title = meetings._subject_of(mid, meta) or meta.get("title") or "회의록"
        return (title, "회의록 · " + str(meta.get("created") or ""), f"/meetings/{mid}")


def register(reg):
    # 타이머 화면 허용 목록(판 2 #20223) — /batch 가 이 두 유닛만 한글 이름으로 보이고 켜고 끈다.
    reg.timer("stt-ingest", "녹취 받기",
              note="stt-ingest.path 는 그대로라 받은 파일이 오면 여전히 바로 받는다 — 멈추는 것은 1분마다 하는 회수뿐이다.")
    reg.timer("stt-audio-ingest", "녹음 받기")
    reg.get("/meetings", _list)
    reg.prefix("/meetings/", _meeting_get)
    reg.prefix("/memos/", _memo_get)
    reg.post("/meetings/upload", _wrap(lambda p, f: meetings.handle_upload(f)),
             max_bytes=lambda: meetings.UPLOAD_MAX_BYTES)
    reg.post("/memos/upload", _wrap(lambda p, f: memos.handle_upload(f)))
    # `/meetings/rec/…` 는 회의가 아니라 앱 녹음이다 — 겹치면 표가 AmbiguousRoute 로 선다.
    reg.post_match(_pred("/meetings/", _M, skip="/meetings/rec/"), _wrap(_action("/meetings/", _M)),
                   label="/meetings/<id>/rerun")
    reg.post_match(_pred("/memos/", _N), _wrap(_action("/memos/", _N)),
                   label="/memos/<id>/rerun")
    reg.post_match(_pred("/meetings/rec/", _R), _wrap(_action("/meetings/rec/", _R)),
                   label="/meetings/rec/<id>/text", max_bytes=lambda: meetings.UPLOAD_MAX_BYTES)
    reg.post_match(_pred("/meetings/rec/", _D), _wrap(_action("/meetings/rec/", _D)),
                   label="/meetings/rec/<id>/delete")
    reg.menu("/docs", "/meetings", "회의록", "mic", after=None, hotkey="t")
    for specs in meetings.LAUNCH_SPECS.values():     # 정리 세션의 모델·effort
        for spec in specs:
            reg.setting(spec, group=("meetings", "회의록"))
    reg.provider("meeting_jump", _Jump)
    reg.provider("app_rec", recdoor.Door)       # 폰 앱의 녹음 끝점(이슈 #20594)
    reg.provider("stt", sttdoor.Door)           # 음성 메시지 받아쓰기(이슈 #20346)
    reg.search_source("회의록", meetings.list_meetings,
                      lambda mid: meetings.read_text(mid, "notes.md"), "/meetings")
    reg.search_source("메모", memos.list_memos,
                      lambda mid: memos.read_text(mid, "notes.md"), "/memos")
    reg.backup("tree", "meetings", lambda: meetings.MEETINGS_DIR)
    reg.backup("tree", "memos", lambda: memos.MEMOS_DIR)

"""meetings 팀 플러그인(이슈 #947 판 E) — 회의록, 메모, 회의록 메일 공유, STT 인제스트, 아이디어.

고를 할 일의 JSON 동작(`pickroute`)과 그 알림의 거두기 판정도 여기서 잇는다.

라우트는 정확 열여덟(목록, 업로드 둘, 아이디어와 그 정리·본 때·골라 지우기·이슈가 된 녹음 지우기·승인받아 지우기·일 아님·되돌리기·묶음 적기, 통화를 거는 쪽, 합치기 확인과 단추 넷), 접두 넷(상세·녹음 조각, 메모 상세, 사진 메모와 사진, `/thoughts/` 의 끝난 통화·살펴보고 만들기·바로 녹음의 소리), 술어 열(회의록·회의록 JSON·메모·찍은 사진 동작, 합치기 되돌리기,
앱 녹음의 글·단추, 바로 녹음의 글·단추, 살펴보고 만들기)이다.
검색 갈래 셋, 번호 점프 제공자, 폰 앱 녹음 제공자(`recdoor`), 사진의 문 두 제공자(`photodoor`), 받아쓰기 제공자(`sttdoor`), 승인 카드에 적을 녹음의 제공자(`thoughtdrop`), 지난 회의 요점 제공자(`meetsheet`), 새 이슈 창의 씨앗 제공자(`ideaseed`), 아이디어 통화 제공자(`ideacall`), 백업 대상 넷, 보관 대장 두 줄, 메뉴 두 줄(「기록」 그룹 맨 앞의 회의록과 그 뒤의 아이디어)을 등록한다.

동작 술어는 옛 콘솔 사슬의 허용 목록 그대로다 — 목록 밖 꼬리(`…/rerun/`)는 표가 모르는 주소라
토큰 검사 전에 404 다(라우트 골든). 동작 이름은 꼬리로 가른다(옛 사슬과 같이 `endswith`) — 앞을
`/` 로 쪼개면 id 자리에 `/` 가 든 주소가 500 이 된다. 토큰 검사는 콘솔의 플러그인 POST 어댑터가 한다."""
import json

import ideacall
import ideacall_live
import ideacall_page
import ideamake
import ideaseed
import join
import join_page
import joinroute
import make_page
import meetings
import meetsheet
import memos
import photo_page
import photofit
import photoread
import photos
import pickroute
import photodoor
import recdoor
import reply
import share
import sttdoor
import thoughtdrop
import thoughts
import thoughts_page
import tidy
import ui
import went

# (꼬리, 처리) — 옛 사슬의 갈래 순서 그대로다. 꼬리끼리 겹치지 않는다. 처리 함수는 부를 때 모듈에서
# 찾는다(옛 사슬처럼) — 테스트가 `meetings.handle_*` 를 갈아 끼우면 라우트도 따라간다.
_M = (("/rerun", lambda mid, form: meetings.handle_rerun(mid)),
      ("/speakers/name", lambda mid, form: meetings.handle_name_speaker(mid, form)),
      ("/terms/add", lambda mid, form: meetings.handle_add_term(mid, form)),
      ("/to-issues", lambda mid, form: meetings.handle_to_issues(mid, form)),
      ("/reviewed", lambda mid, form: meetings.handle_reviewed(mid, form)),
      ("/share", lambda mid, form: share.handle_share(mid, form)),
      ("/delete", lambda mid, form: meetings.handle_delete(mid, pics=(form.get("pics") or [""])[0])))
# 고를 할 일(이슈 #20788) — 폼이 아니라 JSON 으로 답한다. 처리 함수는 `(code, dict)` 를 돌려준다.
_J = (("/picks", lambda mid, form: pickroute.apply(mid, form)),
      ("/me", lambda mid, form: pickroute.me(mid, form)),
      ("/tidied", lambda mid, form: pickroute.tidied(mid, form)),
      ("/fielded", lambda mid, form: pickroute.fielded(mid, form)),
      ("/reply", lambda mid, form: pickroute.draft(mid, form)),
      ("/replied", lambda mid, form: pickroute.drafted(mid, form)))
# 나뉜 녹음 합치기(이슈 #20811) — 합쳐진 것에서도 열려야 해 `_M` 과 따로 둔다. 거절은 `join` 이 잰다.
_U = (("/unjoin", lambda mid, form: joinroute.post_undo(mid, form)),
      ("/rejoin", lambda mid, form: joinroute.post_redo(mid, form)),
      ("/now", lambda mid, form: joinroute.post_now(mid, form)))
# 찍은 사진(이슈 #20792) — `/read` 는 옮기는 세션의 끝(`bin/photo-done`)이다
_P = tuple((f"/{verb}", getattr(photo_page, f"do_{verb}")) for verb in ("read", "move", "no", "stay", "text", "again", "delete"))
_N = (("/rerun", lambda mid, form: memos.handle_rerun(mid)),
      ("/to-issues", lambda mid, form: memos.handle_to_issues(mid, form)),
      ("/delete", lambda mid, form: memos.handle_delete(mid)))
_R = (("/text", lambda rid, form: recdoor.handle_text(rid, form)),)      # 수거기가 앱 녹음의 글을 올린다(이슈 #20594)
_T = (("/text", lambda rid, form: recdoor.handle_text(rid, form, quick=True)),)      # 바로 녹음의 글(이슈 #20744)
_D = (("/again", lambda rid, form: recdoor.handle_again(rid, (form.get("at") or [""])[0])),            # 「폰에서 받은 녹음」 카드의 단추
      ("/delete", lambda rid, form: recdoor.handle_delete(rid)))
_Q = (("/again", lambda rid, form: thoughts_page.handle_again(rid, form)),       # 「아이디어」의 단추
      ("/delete", lambda rid, form: thoughts_page.handle_delete(rid, form)))


def _pred(prefix, acts, skip=()):
    tails = tuple(t for t, _fn in acts)
    upload = prefix + "upload"
    return lambda path: (path.startswith(prefix) and path != upload and path.endswith(tails)
                         and not (skip and path.startswith(skip)))


# 합쳐진 회의록(`join.closed`)에도 여는 것 — 정리 알림은 `pickroute.tidied` 가 말없이 넘기고, 회신 세션의 끝 보고(`/replied`)는
# 막으면 쓰던 초안이 사라지고 5분 일이 영영 다시 부른다. 지우기는 화면 밖 길도 오므로 `meetings.handle_delete` 가 제 손으로
# 막는다(되돌린 합친 회의록은 지워진다).
_OPEN = ("/tidied", "/replied", "/delete")


def _shut_page(why):
    return 409, ui.page("회의록", ui.alert("이 회의록에서는 하지 않는다", why), active="/meetings"), None


def _shut_json(why):
    return 409, {"ok": False, "why": why}


def _action(prefix, acts, shut=None):
    """`shut(까닭)` 이 있으면 합쳐진 회의록의 동작을 그 꼴로 거절한다(이슈 #20811)."""
    def run(path, form):
        for tail, fn in acts:
            if path.endswith(tail):
                mid = path[len(prefix):-len(tail)]
                why = "" if shut is None or tail in _OPEN else join.closed(mid)
                return shut(why) if why else fn(mid, form)
        raise LookupError(path)          # 술어가 거른 주소만 온다
    return run


def _wrap(fn):
    """`(code, body, loc)` 핸들러 → 플러그인 POST 응답. loc 이 있으면 302(PRG)."""
    def page(path, form, token=""):
        code, body, loc = fn(path, form)
        return (302, loc, "redirect") if loc else (code, body, None)
    return page


def _join_post(path, form, token=""):
    """거절되면 같은 확인 화면이 다시 서므로 그 폼에 넣을 토큰이 있어야 한다."""
    return _wrap(lambda _path, f: joinroute.post_join(f, token))(path, form)


def _json(code, obj):
    return code, json.dumps(obj, ensure_ascii=False), "application/json"


def _wrap_json(fn):
    def page(path, form, token=""):
        return _json(*fn(path, form))
    return page


def _photo_post(path, form, token=""):
    pid, _, verb = path[len("/photos/"):].rpartition("/")
    return photo_page.post(dict(_P)["/" + verb], pid, form)


def _list(path, q, token=""):
    text, sort, upload = ((q.get(k) or [""])[0] for k in ("q", "sort", "upload"))
    apart = join_page.apart_keys((q.get("apart") or [""])[0])
    return 200, meetings.render_list_page(token, q=text, sort=sort, upload=upload == "1", apart=apart), None


def _meeting_get(path, q, token=""):
    rest = path[len("/meetings/"):]
    if rest.endswith("/picks"):
        return _json(*pickroute.board(rest[:-len("/picks")]))
    if "/clip/" in rest:
        mid, _, clip = rest.partition("/clip/")
        data = meetings.read_clip(mid, clip)
        if data is None:
            return 404, ui.not_found_page(path), None
        return 200, data, "audio/wav"
    code, body = meetings.render_detail_page(rest, token, join_page.apart_keys((q.get("apart") or [""])[0]))
    return code, body, None


def _memo_get(path, q, token=""):
    code, body = memos.render_detail_page(path[len("/memos/"):], token, frag=bool((q.get("frag") or [""])[0]))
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


def _thoughts_get(path, q, token=""):
    """GET `/thoughts/…` — 접두는 서로 못 겹쳐 한 자리에서 가른다. 끝난 통화의 쪽(이슈 #20896), 아니면 살펴보고 만들기(이슈 #20897)와 녹음의 소리다."""
    return (ideacall_page.page if path.startswith(ideacall_page.PREFIX) else make_page.get)(path, q, token)


def register(reg):
    # 타이머 화면 허용 목록(판 2 #20223) — /batch 가 이 두 유닛만 한글 이름으로 보이고 켜고 끈다.
    reg.timer("stt-ingest", "녹취 받기",
              note="stt-ingest.path 는 그대로라 받은 파일이 오면 여전히 바로 받는다 — 멈추는 것은 1분마다 하는 회수뿐이다.")
    reg.timer("stt-audio-ingest", "녹음 받기")
    reg.get("/meetings", _list)
    reg.prefix("/meetings/", _meeting_get)
    reg.prefix("/memos/", _memo_get)
    reg.prefix("/photos/", photo_page.get)          # 사진 메모, 사진 한 장, 카드 조각, 옮길 회의록의 줄(이슈 #20792)
    reg.get(thoughts_page.PATH, thoughts_page.page)
    reg.get(ideacall_live.PATH, ideacall_live.page)      # 아이디어 통화를 거는 쪽(이슈 #20896)
    reg.prefix(thoughts_page.PATH + "/", _thoughts_get)
    reg.post("/thoughts/tidy", thoughts_page.post_tidy, resp="json")
    reg.post("/thoughts/delete", thoughts_page.post_delete, resp="json")
    reg.post("/thoughts/clean", thoughts_page.post_clean, resp="json")      # 이슈가 된 녹음만 지운다(이슈 #20897)
    reg.post(make_page.PATH, make_page.post_start, resp="json")             # 고른 것을 묶음으로 적는다
    reg.post_match(make_page.takes, make_page.post, label="/thoughts/make/<id>", resp="json", max_bytes=lambda: make_page.MAX_BYTES)
    reg.post("/thoughts/drop", thoughtdrop.post_drop, resp="plain")
    reg.post("/thoughts/seen", thoughts_page.post_seen, resp="json")
    # 「일 아님」과 되돌리기(이슈 #20856) — 처리 함수는 부를 때 찾는다
    reg.post("/thoughts/off", lambda p, f, token="": thoughts_page.post_off(p, f, token), resp="json")
    reg.post("/thoughts/back", lambda p, f, token="": thoughts_page.post_back(p, f, token), resp="json")
    reg.post("/meetings/upload", _wrap(lambda p, f: meetings.handle_upload(f)),
             max_bytes=lambda: meetings.UPLOAD_MAX_BYTES)
    reg.post("/memos/upload", _wrap(lambda p, f: memos.handle_upload(f)))
    # `/meetings/rec/…` 는 회의가 아니라 앱 녹음이다 — 겹치면 표가 AmbiguousRoute 로 선다.
    reg.post_match(_pred("/meetings/", _M, skip="/meetings/rec/"), _wrap(_action("/meetings/", _M, _shut_page)),
                   label="/meetings/<id>/rerun")
    reg.post_match(_pred("/meetings/", _J, skip="/meetings/rec/"), _wrap_json(_action("/meetings/", _J, _shut_json)),
                   label="/meetings/<id>/picks", resp="json")
    reg.get("/meetings/join", joinroute.page)       # `ID_RE` 에 안 맞아 회의록 주소와 겹치지 않는다
    reg.post("/meetings/join", _join_post)
    reg.post("/meetings/join/apart", _wrap(lambda p, f: joinroute.post_apart(f)))
    reg.post("/meetings/join/rec", _wrap(lambda p, f: joinroute.post_rec(f)))
    reg.post("/meetings/join/settle", _wrap_json(lambda p, f: joinroute.post_settle(f)), resp="json")
    reg.post_match(_pred("/meetings/", _U, skip="/meetings/rec/"), _wrap(_action("/meetings/", _U)),
                   label="/meetings/<id>/unjoin")
    reg.post_match(_pred("/memos/", _N), _wrap(_action("/memos/", _N)),
                   label="/memos/<id>/rerun")
    reg.post_match(_pred("/photos/", _P), _photo_post, label="/photos/<id>/read", resp="json")
    reg.post_match(_pred("/meetings/rec/", _R), _wrap(_action("/meetings/rec/", _R)),
                   label="/meetings/rec/<id>/text", max_bytes=lambda: meetings.UPLOAD_MAX_BYTES)
    reg.post_match(_pred("/thoughts/", _T), _wrap(_action("/thoughts/", _T)),
                   label="/thoughts/<id>/text", max_bytes=lambda: meetings.UPLOAD_MAX_BYTES)
    reg.post_match(_pred("/meetings/rec/", _D), _wrap(_action("/meetings/rec/", _D)),
                   label="/meetings/rec/<id>/delete")
    reg.post_match(_pred("/thoughts/", _Q), _wrap(_action("/thoughts/", _Q)),
                   label="/thoughts/<id>/delete")
    reg.menu("/docs", "/meetings", "회의록", "mic", after=None, hotkey="t")
    reg.menu("/docs", thoughts_page.PATH, thoughts_page.TITLE, "lightbulb", after="/meetings", hotkey="")
    for use, specs in meetings.LAUNCH_SPECS.items():     # 정리·회신 세션의 모델·effort
        for spec in specs if use != "photo" else ():     # 사진 옮기기의 것은 사진 칸들과 함께 선다
            reg.setting(spec, group=("meetings", "회의록"))
    for spec in pickroute.SETTINGS:              # 내 이름과 할 일 알림(이슈 #20788)
        reg.setting(spec, group=("meetings", "회의록"))
    for spec in join.SETTINGS:                   # 이어진 녹음 권하기와 알림(이슈 #20811)
        reg.setting(spec, group=("meetings", "회의록"))
    for spec in tidy.SETTINGS:                   # 녹음의 「이슈 글 쓰기」와 다 된 이슈 글(이슈 #20856)
        reg.setting(spec, group=("meetings", "회의록"))
    for spec in (*photofit.SETTINGS, *photoread.SPECS):     # 찍은 사진 붙이기와 옮기기(이슈 #20792)
        reg.setting(spec, group=("meetings", "회의록"))
    reg.notify_resolver(pickroute.DEDUP, pickroute.settled)     # 다 고른 「답 필요」 알림은 폰에서 거둔다
    reg.notify_resolver(photofit.DEDUP, photofit.answered)      # 「사진을 어디에 붙일까」도 고르면 거둔다(이슈 #20792)
    reg.tick("meeting_reply", reply.sweep)       # 말없이 끝난 회신 세션을 「못 썼다」로 적는다
    reg.tick("meeting_join", joinroute.sweep)    # 끝났거나 때가 지난 묶음을 콘솔에 넘긴다
    reg.tick("idea_settle", lambda now: went.settle())      # 묶어 정리가 끝난 주제를 「묶어 정리함」으로 적는다(이슈 #20856)
    reg.tick("idea_sweep", tidy.sweep)          # 말없이 진 이슈 글·묶어 정리를 한 번 알린다(이슈 #20856)
    reg.tick("idea_batches", ideamake.sweep)    # 이슈가 된 녹음을 지우고, 묶음의 끊긴 일과 늦은 글을 마저 한다(이슈 #20897)
    reg.tick("meeting_photos", photofit.sweep)  # 기다리는 사진을 다시 맞춰 보고 받다 만 것을 치운다(이슈 #20792)
    reg.tick("photo_read", photoread.sweep)     # 끝을 안 알리고 끝난 사진 옮기기를 거둔다(이슈 #20792)
    reg.provider("meeting_jump", _Jump)
    reg.provider("issue_seed", ideaseed.Door)   # 정리한 글로 새 이슈 창을 채운다(이슈 #20856)
    reg.provider("meeting_sheet", meetsheet)    # 지난 회의의 요점과 할 일(이슈 #20789)
    reg.provider("app_rec", recdoor.Door)       # 폰 앱의 녹음 끝점(이슈 #20594)
    reg.provider("app_photo", photodoor.Door)   # 폰 앱의 사진 끝점(이슈 #20792)
    reg.provider("photo_note", photodoor.Note)  # 브라우저가 올리는 사진과 「회의」 묶음(이슈 #20792)
    reg.provider("stt", sttdoor.Door)           # 음성 메시지 받아쓰기(이슈 #20346)
    reg.provider("thoughts", thoughtdrop.Door)  # 지워도 되는지 묻는 카드가 읽는다(이슈 #20838)
    reg.provider("idea_call", ideacall.Door)    # 끝난 아이디어 통화를 남기고 정리한다(이슈 #20896)
    reg.search_source("회의록", meetings.shown_meetings,
                      lambda mid: meetings.read_text(mid, "notes.md"), "/meetings")
    reg.search_source("메모", memos.list_memos,
                      lambda mid: memos.read_text(mid, "notes.md"), "/memos")
    reg.search_source("사진", photo_page.search_list, photo_page.search_text, "/photos")      # 붙은 묶음의 주소는 그 회의록으로 간다
    reg.backup("tree", "meetings", lambda: meetings.MEETINGS_DIR)
    reg.backup("tree", "memos", lambda: memos.MEMOS_DIR)
    reg.backup("tree", "quick", lambda: thoughts.QUICK_DIR)
    reg.backup("tree", "photos", lambda: photos.root())
    reg.retention("photos", {
        "label": "찍은 사진", "path": lambda: photos.root(), "owner": "photos", "disposal": "알림만",
        "note": "회의록과 사진 메모의 사진과 옮긴 글이다 — 한 장이 10MB 를 넘지 않는다",
        "clean_why": {"short": "사람만 지움", "long": "저절로 지우지 않는다 — 사람이 화면에서 지울 때만 없어진다"}})
    reg.retention("quick", {
        "label": "아이디어", "path": lambda: thoughts.QUICK_DIR, "owner": "thoughts", "disposal": "알림만",
        "note": "아이디어로 보낸 녹음의 글과 소리다 — 하루 10분이면 한 해에 약 0.9GB",
        "clean_why": {"short": "이슈가 된 것과 사람이 지운 것만", "long": "살펴보고 만들기로 만든 이슈의 녹음은 사람이 결과를 본 뒤 지워진다(설정 「이슈가 된 녹음 지우기」). 그 밖에는 「아이디어」 화면에서 사람이 지우거나, 사람이 카드에서 승인한 것을 세션이 지울 때만 없어진다. 고른 묶음의 기록은 다 끝나고 14일 뒤 지운다"}})

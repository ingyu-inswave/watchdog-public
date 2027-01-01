"""폰 앱 녹음의 콘솔 쪽(이슈 #20594). 핵심 `appdoor` 가 폰의 토큰을 잰 뒤 제공자 자리 `app_rec` 로 `Door.call` 을 부른다.
끝은 `new`·`part`·`state`·`kind`·`drop` 이고, 항목의 칸과 상태·오류 낱말은 계획서의 「계약」 표다. 회의록 목록의
「폰에서 받은 녹음」 카드(`card`)와 그 단추, 회의록↔메모 바꾸기(`convert`)도 여기 있다.

저장은 `apprec` 가 하고, 여기서는 물을 때 재는 것(`tool`·`stopped`·`gone`)과 Syncthing 으로 먼저 온 회의록·메모 찾기, 다 받은 순간
수거기 깨우기, 수거기가 올린 글로 회의록·메모 만들기(`handle_text`)를 맡는다. 폰의 「바로 녹음」(`apprec.QUICK`)은 회의록이나
메모가 아니라 `thoughts` 의 폴더가 되고 정리 세션을 띄우지 않는다. 그 소리를 회의록·메모로 다시 보내면 종류가 바뀐다(`apprec.turn`). 녹음 이름과 글은 로그와 예외 글에 싣지 않는다."""
import contextlib
import glob
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import threading
import time

import applink
import apprec
import config
import join
import join_page
import joinroute
import meetings
import memos
import photofit
import reply
import thoughts
import timers
import tracker
import ui
import units
import wdhome
from apprec import Refused

UNIT = "stt-audio-ingest"       # 수거기 — 화면의 「녹음 받기」
VENV_DIR = None                 # 시험이 돌려 놓는 자리. 없으면 관제소 상태 뿌리의 `spk-venv`
INBOX_DIR = None                # 시험이 돌려 놓는 자리. 없으면 `inbox_dir` 이 수거기와 같은 차례로 정한다
ASK_MAX = 200                   # `state` 한 번에 묻는 `ids`+`keys`
PAGE = "/meetings#rec"
THOUGHTS = "/thoughts"
RUN_LOST_S = 6 * 3600           # 정리 세션의 생사를 모를 때, 메타가 이만큼 그대로면 도는 것이 없다고 본다
_OFF_RE = re.compile(r"[0-9]{1,12}")
WAKE_GAP = 3                    # 깨우기 사이 간격(초). 유닛은 10초에 5번 넘게 시작하면 실패로 적힌다 — 타이머 몫까지 남긴다
_popen = subprocess.Popen       # 시험이 갈아 끼운다(실제 `systemctl` 을 부르지 않게)
_later = threading.Timer        # 시험이 갈아 끼운다
_spawn = lambda fn: threading.Thread(target=fn, daemon=True).start()      # noqa: E731 — 시험이 갈아 끼운다
_wake = {"at": float("-inf"), "due": False}     # 마지막으로 깨운 때(단조 시계) · 미룬 깨우기가 하나 걸려 있나
_WAKE_LOCK = threading.Lock()
_CONVERT_LOCK = threading.Lock()    # 겹쳐 누른 바꾸기가 글을 둘 만들지 않게


def _bad():
    return Refused(400, "input", "보낸 값이 맞지 않습니다")


def _unknown():
    return Refused(404, "rec", "모르는 녹음입니다")


# ── 글로 바꿀 수 있나 ────────────────────────────────────────────────────────


def venv_dir():
    """글로 바꾸는 도구의 venv 자리."""
    return VENV_DIR or wdhome.path("spk-venv")


def tool_ok():
    """글로 바꾸는 도구가 다 깔렸나 — venv 파이썬, 설치 중 표식 없음, faster-whisper."""
    venv = venv_dir()
    py = os.path.join(venv, "bin", "python")
    return (os.path.isfile(py) and os.access(py, os.X_OK)
            and not os.path.exists(os.path.join(venv, ".installing"))
            and bool(glob.glob(os.path.join(glob.escape(venv), "lib", "python*", "site-packages", "faster_whisper"))))


def _stopped():
    return UNIT in timers.read_off()


def can():
    why = "tool" if not tool_ok() else "stopped" if _stopped() else ""
    return {"text": not why, "why": why}


def _unit():
    """이 콘솔이 깨워도 되는 수거기 유닛 이름, 아니면 `""`. 사본 콘솔(뿌리와 벌 이름이 안 맞거나, 설치한 유닛이 없거나,
    같은 이름이 남의 벌 것)은 운영 수거기를 깨우지 않는다."""
    name = config.unit_name(f"{UNIT}.service")
    root = wdhome.root()
    if units.instance_problem(root=root) or not os.path.isfile(os.path.join(units.UNIT_DIR, name)):
        return ""
    if config.INSTANCE and units.foreign({name: units.render(root=root)[name]}, unit_dir=units.UNIT_DIR, root=root):
        return ""
    return name


def wake():
    """수거기를 지금 한 번 돌린다. 기다리지 않고, 실패는 삼킨다(타이머가 곧 돈다). 도구가 없거나 「녹음 받기」를 껐으면 안
    깨운다. 짧은 녹음이 잇달아 오면 `WAKE_GAP` 안의 것은 하나로 모아 그 뒤에 한 번 더 깨운다 — 버리면 방금 끝난 회차가 못 본
    녹음이 다음 타이머까지 기다린다."""
    with _WAKE_LOCK:
        left = _wake["at"] + WAKE_GAP - time.monotonic()
        if _wake["due"]:
            return
        if left > 0:
            timer = _later(left, _wake_late)
            timer.daemon = True
            with contextlib.suppress(RuntimeError):     # 스레드를 못 띄우면 타이머를 기다린다
                timer.start()
                _wake["due"] = True
            return
        _wake["at"] = time.monotonic()
    _start()


def _wake_late():
    with _WAKE_LOCK:
        _wake.update(at=time.monotonic(), due=False)
    _start()


def _start():
    try:
        name = "" if can()["why"] else _unit()
        if name:
            _popen(["systemctl", "--user", "start", "--no-block", name], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as e:  # noqa: BLE001 — 받기는 이미 끝났다
        print(f"[recdoor] 수거기를 못 깨움 {type(e).__name__}", file=sys.stderr)


# ── 만든 글 ─────────────────────────────────────────────────────────────────


def _split(doc):
    """`meetings/<mid>`·`memos/<mid>`·`quick/<id>` → `(종류, 모듈, mid)`. 그 꼴이 아니면 None."""
    folder, _, mid = doc.partition("/")
    found = {"meetings": ("meeting", meetings), "memos": ("memo", memos),
             "quick": (apprec.QUICK, thoughts)}.get(folder)
    if found is None or not found[1].ID_RE.fullmatch(mid):
        return None
    return found[0], found[1], mid


def _url(doc):
    """글의 주소. 바로 녹음은 한 화면의 그 행이다."""
    folder, _, mid = doc.partition("/")
    if folder == "meetings":
        mid = join.parent(mid) or mid       # 합쳐졌으면 합친 회의록을 연다(이슈 #20811) — 앱은 주소를 따라간다
    return f"{THOUGHTS}#{mid}" if folder == "quick" else f"/{folder}/{mid}"


def _doc_exists(doc):
    parts = _split(doc)
    return parts is not None and parts[1].load_meta(parts[2]) is not None


def _doc_rows():
    """{녹음 시각: 글들} — 수거기와 같은 함수로 견준다."""
    return apprec.doc_rows(meetings.MEETINGS_DIR, memos.MEMOS_DIR)


def find_doc(key, size=None):
    """같은 녹음으로 이미 만든 회의록·메모(Syncthing 으로 먼저 온 것 포함). 없으면 `""`. 통화인지 음성인지는 견주지
    않는다(`apprec.doc_at`). 크기를 주면 크기도 견준다(`apprec.pick_doc`)."""
    return apprec.pick_doc(_doc_rows().get(key.partition(":")[2], []), size) if key else ""


def _made(name):
    """이 이름(`apprec.inbox_name`)의 녹음으로 만든 글 — 시각이 없는 녹음까지 찾는다. 없으면 `""`."""
    key = meetings.source_key(name, "")
    for folder, mod in (("meetings", meetings), ("memos", memos)):
        mid = mod.find_by_source(key)
        if mid:
            return f"{folder}/{mid}"
    return ""


def _never_launched(doc, name):
    """이 녹음으로 글만 만들고 `done` 을 못 적은 채 콘솔이 죽었나 — 정리 세션은 `done` 뒤에 띄우니 아직 없다. 풀린 녹음은 5분 일이
    띄웠을 수 있으니, 발사가 적혔거나 막 띄우러 간 것은 아니다."""
    _kind, mod, mid = _split(doc)
    meta = mod.load_meta(mid) or {}
    return (meta.get("source") == apprec.DOC_SOURCE and meta.get("orig_name") == name and meta.get("status") != "완료"
            and not meta.get("run") and not join.launching(mid)
            and not any(r["doc"] == doc for r in apprec.all_recs()))


def handle_text(rid, form, quick=False):
    """POST /meetings/rec/<id>/text — 수거기가 전사한 글로 **이 순간의** 종류대로 회의록이나 메모를 만든다. (code, html, location).
    이미 만든 녹음이면 같은 곳으로 보내고, 같은 녹음의 글이 이미 있으면 그것을 가리킨다.

    `quick` 은 바로 녹음의 주소(POST /thoughts/<id>/text)로 왔다는 뜻이고 그 폴더를 만든다. 주소와 종류가 어긋나면 모르는
    녹음이다 — 바로 녹음을 모르는 앞 판 콘솔에서 회의록이 되지 않으려면 수거기가 늘 제 주소로 올려야 한다."""
    def say(code, text):
        return code, ui.page("회의록", ui.alert("앱 녹음의 글을 받지 않았다", text)), None

    text = (form.get("text") or [""])[0]
    if not text.strip():
        return say(400, "본문이 비어 있다")
    known = apprec.load(rid)
    if known is not None and (known["kind"] == apprec.QUICK) != quick:
        return say(404, "모르는 녹음이다")
    fresh = []

    def make(rec):
        if (rec["kind"] == apprec.QUICK) != quick:      # 위에서 본 뒤에 아이디어가 회의록·메모가 됐다(`apprec.turn`)
            raise _unknown()
        if quick:
            return thoughts.make(rec, text)
        hold = {"wait": True} if apprec.open_group(rec) else {}     # 정리는 묶음이 끝날 때 한 번 띄운다(`join.settle`)
        name = apprec.inbox_name(rec)
        doc = find_doc(apprec.rec_key(rec["src"], rec["at"]), rec["size"]) or _made(name)
        if not doc:
            title = rec["title"] or meetings.source_key(rec["name"], "")
            folder, make_doc = (("memos", memos.create_memo) if rec["kind"] == "memo"
                                else ("meetings", meetings.create_meeting))
            mid = make_doc(text, title, apprec.DOC_SOURCE, orig_name=name, orig_encoding="utf-8",
                           extra={**apprec.doc_marks(rec), **hold})
            doc = f"{folder}/{mid}"
            fresh.append(doc)
        elif _never_launched(doc, name):
            fresh.append(doc)
            mid = doc.partition("/")[2]
            meta = meetings.load_meta(mid) if doc.startswith("meetings/") else {}
            if hold and meta:
                meetings._write_meta(mid, {**meta, **hold})
            elif "wait" in meta:        # 그새 묶음을 풀었다 — 띄우러 가는 길이라고 적어 둔다. 안 그러면 5분 일(`join.pay`)이 또 띄운다
                meetings._write_meta(mid, {**meta, "wait": int(time.time())})
        thoughts.remove(rid)            # 소리를 처음부터 다시 받은 아이디어는 그 글이 아직 있다(`apprec.turn`)
        return doc

    try:
        rec = apprec.finish(rid, make)
    except Refused:
        return say(404, "모르는 녹음이다")
    except Exception as e:  # noqa: BLE001 — 예외 글에 제목이 섞일 수 있어 갈래만 적는다. 수거기가 다시 올린다
        print(f"[recdoor] 앱 녹음의 글을 저장하지 못함 {type(e).__name__}", file=sys.stderr)
        if apprec.disk_full(e):     # 녹음 탓이 아니다 — 수거기가 시도 수로 세지 않는다
            return say(507, "관제소의 남은 자리가 모자란다")
        return say(500, "저장하지 못했다")
    if rec is None:
        return say(404, "모르는 녹음이다")
    if rec["state"] != "done":
        return say(409, "글을 기다리는 녹음이 아니다")
    gid = apprec.open_group(rec)
    if gid:
        _settle(gid)
    for doc in () if gid else fresh:
        kind, mod, mid = _split(doc)
        if kind == "meeting":
            photofit.arrived(mid)           # 정리가 사진의 글을 읽게 띄우기 앞이다
        try:
            mod.launch(mid)
        except Exception as e:  # noqa: BLE001 — 글은 저장됐고 상세의 재정리로 다시 띄운다(업로드와 같다)
            print(f"[recdoor] 정리 세션을 못 띄움 {type(e).__name__}", file=sys.stderr)
    return 302, "", _url(rec["doc"])


def _settle(gid):
    """묶음이 끝났으면 합치고 정리를 띄운다(`join.settle`). 이 요청의 일은 이미 됐으니 실패는 삼킨다 — 5분 일이 다시 한다."""
    try:
        if gid:
            join.settle(gid)
    except Exception as e:  # noqa: BLE001 — 예외 글에 제목이 섞일 수 있어 갈래만 적는다
        print(f"[recdoor] 묶은 녹음을 끝내지 못함 {type(e).__name__}", file=sys.stderr)


@contextlib.contextmanager
def _leaving(rid):
    """이 녹음이 묶음에서 빠질 수 있는 일(지우기, 그만두기, 종류 바꾸기). 빠져서 묶음이 끝났으면 남은 것으로 끝낸다."""
    gid = apprec.open_group(apprec.load(rid) or {})
    yield
    _settle(gid)


# ── 회의록 ↔ 메모 ───────────────────────────────────────────────────────────


def _working(mod, mid, meta):
    """정리 세션이 도는 중인가. 발사 기록이 없거나(띄우기 전에 콘솔이 죽었다) 생사를 못 재면 메타를 마지막에 쓴 때로 가른다 —
    안 그러면 영영 못 바꾼다."""
    if meta.get("status") == "완료" or meta.get("wait") is True:       # 미뤄 둔 정리는 아직 안 떴다(`join.settle`)
        return False
    live = meetings._live_run_labels()
    if meetings.run_failed(meta, live):
        return False
    if live is not None and (meta.get("run") or {}).get("label"):
        return True
    return time.time() - os.path.getmtime(mod._meta_path(mid)) < RUN_LOST_S


def convert(doc, kind):
    """회의록을 메모로, 메모를 회의록으로 → 새 `doc`. 원문·제목·원본 이름·출처를 옮겨 다른 쪽을 만들고 정리 세션을 띄운 뒤
    앞의 것을 지운다. 같은 종류면 그대로다. 정리 세션이 도는 동안은 거절한다 — 지운 폴더에 다시 써 메타 없는 폴더가 생기면
    보존 정리가 멎는다. 새것을 못 만들면 앞의 것이 남는다."""
    with _CONVERT_LOCK:
        return _convert(doc, kind)


def _convert(doc, kind):
    """`_CONVERT_LOCK` 을 쥔 채로만 부른다."""
    parts = _split(doc)
    meta = parts[1].load_meta(parts[2]) if parts else None
    if meta is None:
        raise _unknown()
    old_kind, mod, mid = parts
    if old_kind == apprec.QUICK:
        raise apprec.kind_fixed()
    if old_kind == kind:
        return doc
    with join.locked():             # 재고 나서 옮기기까지 — 그 사이에 묶음이 끝나 합쳐지면 앞의 것이 안 지워져 글이 둘 남는다
        meta = mod.load_meta(mid)       # 잠금을 기다리는 사이에 정리가 떴을 수 있다
        if meta is None:
            raise _unknown()
        if old_kind == "meeting":       # 바꾸기는 앞의 것을 지운다 — 합친 회의록을 지우면 나뉜 원본까지 지워진다. 앱 경로는 화면 어댑터를 안 거친다
            rec = join.load(mid)
            why = ("합친 회의록에 들어 있는 녹음은 종류를 바꿀 수 없습니다. 합치기를 되돌린 뒤 바꿔 주세요" if join.parent(mid)
                   else "" if rec is None
                   else "합치기를 되돌린 회의록은 종류를 바꿀 수 없습니다. 나뉜 회의록을 바꿔 주세요" if rec["undone"]
                   else "합친 회의록은 메모로 바꿀 수 없습니다. 「합치기 되돌리기」를 누른 뒤 나뉜 회의록을 바꿔 주세요")
            if why:
                raise Refused(409, "busy", why)
        if _working(mod, mid, meta):
            raise Refused(409, "busy", "정리하는 동안은 종류를 바꿀 수 없습니다")
        if old_kind == "meeting" and reply.running(mid):
            raise Refused(409, "busy", "회신 초안을 쓰는 중이다 — 끝난 뒤에 바꿉니다")
        text = mod.read_text(mid, "raw.txt")
        if text is None:
            raise Refused(404, "rec", "원문이 없어 바꿀 수 없습니다")
        new_mod, make_doc, folder = ((memos, memos.create_memo, "memos") if kind == "memo"
                                     else (meetings, meetings.create_meeting, "meetings"))
        new_mid = make_doc(text, meta.get("title") or "", meta.get("source") or "", orig_name=meta.get("orig_name") or "",
                           orig_encoding=meta.get("orig_encoding") or "",
                           extra={k: meta[k] for k in apprec.DOC_MARKS if k in meta})
        new, left = f"{folder}/{new_mid}", set()
        if old_kind == "meeting":           # 지울 때까지 정리가 밀린 회의록으로 보이면 5분 일(`join.pay`)이 띄운다
            join._claim(mid)
        for rec in apprec.all_recs():       # 앞의 것을 지우기 전에 — 그 사이에 물으면 「지운 글」로 읽힌다
            if rec["doc"] == doc:
                left.add(apprec.open_group(rec))
                apprec.update_if(rec["id"], ("done",), doc=new, kind=kind)
    if kind == "meeting":
        photofit.arrived(new_mid)
    try:
        new_mod.launch(new_mid)
    except Exception as e:  # noqa: BLE001 — 글은 저장됐고 상세의 재정리로 다시 띄운다
        print(f"[recdoor] 정리 세션을 못 띄움 {type(e).__name__}", file=sys.stderr)
    if old_kind == "meeting":       # 붙은 사진은 지우지 않고 사진 메모로 둔다. 떼는 사이에 붙은 것도 지우기가 두고 간다
        photofit.detach_all(mid)
        mod.handle_delete(mid, keep_photos=True)
    else:
        mod.handle_delete(mid)
    for gid in left:                # 메모가 된 녹음은 묶음에서 빠졌다
        _settle(gid)
    return new


# ── 화면의 카드 ─────────────────────────────────────────────────────────────


def inbox_dir():
    """수거기가 소리와 전사를 두는 자리 — `audiofind.py` 와 같은 차례로 정한다."""
    return INBOX_DIR or os.environ.get("WATCHDOG_AUDIO_INBOX_DIR") or wdhome.path(apprec.INBOX_NAME)


def _paired():
    """이은 폰이 있나. 못 읽으면 없다고 본다 — 회의록 목록은 트래커 없이도 선다."""
    try:
        conn = tracker.connect()
        try:
            return bool(applink.phones(conn))
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        return False


def _word(rec):
    state = rec["state"]
    if state == "receiving":
        return f"받는 중 {rec['got'] * 100 // rec['size']}%"
    if state == "queued":
        return "차례를 기다린다"
    if state == "text":
        return "글로 옮기는 중"
    why = {"repeat": f"{apprec.TRY_MAX}번 해도 안 됐다", "empty": "말소리가 없다"}.get(rec["why"])
    return "글로 못 옮겼다" + (f" — {why}" if why else "")


def _row(rec, token):
    def form(act, label, cls, confirm=""):
        ask = f" onsubmit=\"return confirm('{confirm}')\"" if confirm else ""
        return (f'<form action="{ui.base()}/meetings/rec/{rec["id"]}/{act}" method="post"{ask}>{ui.hidden("token", token)}'
                f'<button type="submit" class="btn sm {cls}">{label}</button></form>')

    title = rec["title"] or meetings.source_key(rec["name"], "") or rec["name"]
    kind = "메모" if rec["kind"] == "memo" else "회의록"
    # 소리가 지워진 녹음(말소리 없음, 보존 기간 지남)은 다시 할 것이 없다.
    again = form("again", "다시", "ghost") if rec["state"] == "failed" and apprec.audio_path(rec) else ""
    return (f'<div class="row"><div class="row-main"><div class="row-name">{ui.esc(title)}</div>'
            f'<div class="row-detail">{kind} · {ui.esc(_word(rec))}</div></div>{again}'
            f'{form("delete", "지우기", "danger", "이 녹음을 지울까요? 되돌릴 수 없습니다")}</div>')


def install_cmd():
    """글로 바꾸는 도구를 까는 명령 — 그대로 붙여 넣는 전체 경로다."""
    cmd = os.path.join(config.CLI_ROOT, "plugins", "meetings", "bin", "spk-setup")
    if not wdhome.is_default():         # 셸에는 이 벌의 뿌리가 없다 — 그대로 치면 기본 벌에 깔린다
        cmd = f"{wdhome.ENV}={shlex.quote(wdhome.root())} {cmd}"
    return cmd


def _install_note():
    cmd = install_cmd()
    return ('<p class="meta">글로 바꾸는 도구가 이 PC 에 없다. 녹음은 받아 두었고, 깔면 밀린 것부터 글이 된다. '
            '디스크 5GB 쯤 든다.</p>'
            f'<div class="mt-cmd"><code>{ui.esc(cmd)}</code>'
            f'<button type="button" class="btn sm ghost" data-copy="{ui.esc(cmd)}">명령 복사</button></div>')


def card(token, apart=()):
    """회의록 목록 위 「폰에서 받은 녹음」. 글이 안 된 녹음이 있거나, 폰을 이었는데 도구가 없을 때만 선다(그 밖은 `""`).
    바로 녹음은 제 화면에 선다. 이어진 녹음은 붙어 서고 그 밑에 하나로 받을지 묻는 줄이 선다(`join_page`)."""
    def box(body, count=""):
        return (f'<section class="card mt-rec" id="rec"><div class="card-head">'
                f'<span class="card-title">{ui.icon("mic")} 폰에서 받은 녹음</span>{count}</div>{body}</section>')

    try:
        recs = [r for r in reversed(apprec.all_recs()) if r["state"] != "done" and r["kind"] != apprec.QUICK]
    except OSError as e:
        return box(ui.alert("받은 녹음을 못 읽었다", type(e).__name__))
    has_tool = tool_ok()
    if not recs and (has_tool or not _paired()):
        return ""
    notes = "" if has_tool else _install_note()
    if _stopped():
        notes += f'<p class="meta"><a href="{ui.base()}/batch">배치 화면</a>에서 「녹음 받기」가 꺼져 있다</p>'
    rows = "".join(f'<div class="rows">{"".join(_row(r, token) for r in some)}</div>{line}' for some, line in join_page.rec_groups(recs, token, apart)
                   if some)
    return box(notes + rows,
               f'<span class="mt-n">{len(recs)}</span>' if recs else "")


def handle_again(rid, at=""):
    """POST /meetings/rec/<id>/again — 못 옮긴 녹음을 다시 줄 세운다. `at` 은 누른 자리가 회의록일 때 돌아갈 번호다. (code, html, location)."""
    rec = apprec.load(rid)
    if rec is None:
        return _refused(_unknown())
    if apprec.audio_path(rec) and apprec.update_if(rid, ("failed",), state="queued", tries=0, why="", got=rec["size"]):
        wake()
    return 302, "", f"/meetings/{at}" if meetings.ID_RE.match(at) else _page(rec["kind"])


def handle_delete(rid):
    """POST /meetings/rec/<id>/delete — 글이 안 된 녹음을 지운다. 바로 녹음은 글이 됐어도 지운다. (code, html, location)."""
    if thoughts.delete(rid, inbox_dir()):       # 바로 녹음이 아니면 아무것도 안 한다. 기록 없이 폴더만 남은 것도 지운다
        return 302, "", THOUGHTS
    try:
        with _leaving(rid):
            apprec.discard(rid, inbox_dir())
    except Refused as e:
        return _refused(e)
    return 302, "", PAGE


def _refused(e):
    return e.code, ui.page("회의록", ui.alert("녹음을 바꾸지 못했다", e.message), active="/meetings"), None


# ── 항목 ────────────────────────────────────────────────────────────────────


def item(rec, why_not=None):
    """녹음 → 계약의 항목. `tool`·`stopped`·`gone` 은 저장하지 않고 여기서 잰다. `why_not` 은 이미 잰 `can()["why"]`.
    지운 표시(`deleted`)는 바로 녹음만 온다(`apprec.new`) — 폰이 제 파일을 지우도록 다 받았다고 답한다."""
    if rec["state"] == "deleted":
        return {"id": rec["id"], "state": "done", "why": "", "got": rec["size"], "size": rec["size"],
                "kind": rec["kind"], "url": THOUGHTS}
    state, why = rec["state"], ""
    if state in ("queued", "text"):
        why_not = can()["why"] if why_not is None else why_not
        # 타이머를 꺼도 지금 도는 수거기는 쥔 것(`text`)을 끝까지 옮긴다.
        if why_not == "tool" or (why_not == "stopped" and state == "queued"):
            state, why = "failed", why_not
    elif state == "failed":
        why = rec["why"]
    elif state == "done" and not _doc_exists(rec["doc"]):
        state, why = "failed", "gone"
    return {"id": rec["id"], "state": state, "why": why, "got": rec["got"], "size": rec["size"],
            "kind": rec["kind"], "url": _url(rec["doc"]) if state == "done" else _page(rec["kind"])}


def _page(kind):
    """글이 아직 없는 녹음이 선 화면."""
    return THOUGHTS if kind == apprec.QUICK else PAGE


def _doc_item(doc):
    """앱을 거치지 않은 글(id 가 `meetings/<mid>`·`memos/<mid>`·`quick/<id>`). 지워졌으면 `failed/gone`."""
    there, kind = _doc_exists(doc), _split(doc)[0]
    return {"id": doc, "state": "done" if there else "failed", "why": "" if there else "gone", "got": 0, "size": 0,
            "kind": kind, "url": _url(doc) if there else _page(kind)}


# ── 끝점 ────────────────────────────────────────────────────────────────────


def _waking(rid, run):
    """`run` 이 이 녹음을 `queued` 로 바꿨으면 수거기를 깨우고, 소리의 길이를 재 이어진 녹음인지 뒤에서 본다 — 폰의 답은 기다리지 않는다."""
    before = (apprec.load(rid) or {}).get("state")
    try:
        return run()
    finally:
        if before != "queued" and (apprec.load(rid) or {}).get("state") == "queued":
            wake()
            with contextlib.suppress(RuntimeError):     # 스레드를 못 띄우면 5분 일이 잰다
                _spawn(lambda: joinroute.arrived(rid))


def _taken(rec):
    """받은 녹음의 답. 다 받은 바로 녹음은 답하기 전에 백업에 드는 자리에도 둔다 — 폰은 이 답에 제 파일을 지운다."""
    thoughts.hold(rec)
    return item(rec)


def _new(data, query, phone_id):
    fields = apprec.checked(data)
    rid = fields["id"]

    def run():
        if fields["kind"] != apprec.QUICK:      # 아이디어로 보냈던 소리면 회의록·메모로 바꾼다. `_waking` 안이라 수거기가 깬다
            apprec.turn(rid, fields, lambda: thoughts.held_sound(rid), lambda: thoughts.remove(rid))
        rec = apprec.load(rid)
        gone = rec is not None and rec["state"] == "done" and not _doc_exists(rec["doc"])
        if rec is None or gone or rec["state"] in ("receiving", "failed"):
            doc = find_doc(apprec.rec_key(fields["src"], fields["at"]), fields["size"])
            if doc:
                if rec is not None and rec["state"] == "receiving":     # 더 올 조각이 없다 — 두면 카드에 「받는 중」으로 남는다
                    with contextlib.suppress(Refused):                  # 그새 다 받았으면 수거기가 그 글로 닫는다
                        apprec.drop(rid)
                return _doc_item(doc)
            if gone:
                apprec.restart(rid)
        return _taken(apprec.new(data, phone_id))

    return _waking(rid, run)


def _part(data, query, phone_id):
    rid, off = query.get("id", ""), query.get("off", "")
    if not rid or not _OFF_RE.fullmatch(off):
        raise _bad()
    return _waking(rid, lambda: _taken(apprec.part(rid, int(off), data)))


def _ascii(value):
    """답에 되싣는 id 는 ASCII 만 받는다(짝 없는 서로게이트는 답을 못 쓴다)."""
    return isinstance(value, str) and value.isascii()


def _reach(rec):
    """어디까지 갔나. 만든 글이 지워진 `done` 은 실패로 친다."""
    state = "failed" if rec["state"] == "done" and not _doc_exists(rec["doc"]) else rec["state"]
    return ("failed", "receiving", "queued", "text", "done").index(state)


def _state(data, query, phone_id):
    ids, keys = data.get("ids", []), data.get("keys", [])
    if (not isinstance(ids, list) or not isinstance(keys, list) or len(ids) + len(keys) > ASK_MAX
            or not all(_ascii(i) for i in ids)
            or not all(isinstance(k, dict) and isinstance(k.get("src"), str) and isinstance(k.get("at"), str)
                       and ("size" not in k or type(k["size"]) is int) for k in keys)):
        raise _bad()
    now = can()
    docs = _doc_rows() if keys else {}                  # 녹음 시각 → 글들
    recs = apprec.all_recs() if keys else []

    def by_id(rid):
        if _split(rid):
            return _doc_item(rid)
        rec = apprec.load(rid)
        return item(rec, now["why"]) if rec else {"id": rid, "state": "none"}

    def by_key(asked):
        key, size = apprec.rec_key(asked["src"], asked["at"]), asked.get("size")
        if not key:
            return None
        # 크기를 주면 크기도 같아야 같은 녹음이다(통화 「2부」처럼 시각만 같은 것이 있다). 안 주면 시각만 본다.
        same = [r for r in recs if apprec.rec_key(r["src"], r["at"]) == key
                and (size is None or apprec.same_size(size, [r["size"]]))]
        doc = apprec.pick_doc(docs.get(asked["at"], []), size)
        if doc:             # 앱이 보낸 녹음이 만든 글이면 앱이 아는 id 로 답한다
            made = [r for r in same if r["state"] == "done" and r["doc"] == doc]
            return item(made[-1], now["why"]) if made else _doc_item(doc)
        # 같은 통화를 여러 번 받았으면 가장 멀리 간 것, 같으면 새것 — 받다 멈춘 것이 뒤에 온 것을 가리지 않게 한다.
        return item(max(same, key=lambda r: (_reach(r), r["created"])), now["why"]) if same else None

    return {"can": now, "items": [by_id(i) for i in ids], "keys": [by_key(k) for k in keys]}


def _kind(data, query, phone_id):
    rid, kind = data.get("id"), data.get("kind")
    if not _ascii(rid) or kind not in apprec.KINDS:
        raise _bad()
    if _split(rid):
        return _doc_item(convert(rid, kind))
    with _CONVERT_LOCK:     # `doc` 을 잠근 채 읽는다 — 겹쳐 누른 앞 요청이 바꾼 뒤면 옛 것은 이미 없다
        rec = apprec.load(rid)
        if rec and rec["state"] == "done" and _doc_exists(rec["doc"]):
            _convert(rec["doc"], kind)
            return item(apprec.load(rid))
    with _leaving(rid):
        rec = apprec.set_kind(rid, kind)
    return item(rec)


def _drop(data, query, phone_id):
    rid = data.get("id")
    if not _ascii(rid):
        raise _bad()
    if _split(rid):
        if not _doc_exists(rid):
            raise _unknown()
        raise Refused(409, "late", "다 받은 녹음은 그만둘 수 없습니다")
    with _leaving(rid):
        apprec.drop(rid)
    return {}


_ENDS = {"new": _new, "part": _part, "state": _state, "kind": _kind, "drop": _drop}


class Door:
    """제공자 `app_rec` — `call(끝, 본문, 질의, 폰 id) -> (HTTP 코드, 객체)`. 본문은 `part` 만 바이트이고 나머지는 JSON 객체다.
    거절(`apprec.Refused`)은 계약의 오류 꼴로 답하고, 그 밖의 예외는 올린다(`appdoor` 가 500 으로 접는다)."""

    @staticmethod
    def call(end, data, query, phone_id):
        try:
            return 200, _ENDS[end](data, query, phone_id)
        except Refused as e:
            return e.code, {"error": e.word, "message": e.message, **e.extra}

"""회의록 트랙 — 폰 STT 업로드 → 자동 정리 → 열람 (spec: specs/2026-08-10-meetings-track-design.md).

저장: MEETINGS_DIR/<id>/{raw.txt, notes.md, meta.json}. 인코딩은 브라우저 JS가
UTF-8 로 정규화해 보내므로 서버는 디코드하지 않는다. 정리는 dispatch.run_claude
재사용 — 완료 알림은 정리 세션 몫이다(폴링 구조 회피, spec ADR). 알림 줄은 프롬프트 조각
(`prompt_pieces.notify_cmd`, 결정 947.31)이 고른다 — 기본 `bin/notify`."""
import bisect
import fcntl
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.parse

import apprec
import defaults
import dispatch
import prompt_pieces
import repos
import share
import tracker
import ui
import wdhome
from mdrender import md_html
from config import CLAUDE_RUN_LOCAL, CLAUDE_RUN_SSH, CLI_BIN, CLI_ROOT, OPS_SVC_BASE

MEETINGS_DIR = os.environ.get("WATCHDOG_MEETINGS_DIR",
                              wdhome.path("meetings"))
# 업로드 POST 상한(판 E 에서 console.UPLOAD_MAX_POST_BYTES 를 옮겼다) — percent-encoding 이 한글
# UTF-8 을 약 3배 부풀리므로 2MB 의 실효 원문은 ~650KB(spec §5). 다른 라우트는 콘솔 기본 64KB
# 그대로(긴 메모 절단 사고 ESQD-141). 라우트 행의 `max_bytes` 가 이 값을 부를 때 읽는다.
UPLOAD_MAX_BYTES = 2 * 1024 * 1024
_WEB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def _web(name):
    with open(os.path.join(_WEB, name), encoding="utf-8", newline="") as f:
        return f.read()


# 회의록 화면(목록과 한 건) 전용 꼴과 손맛(이슈 #2310 판 3) — 여기서만 쓰여 셸 자산에 넣지 않고 본문에 싣는다.
CSS = _web("meetings.css")
JS = _web("meetings.js")
ID_RE = re.compile(r"^[0-9]{8}-[0-9]{6}(-[a-z0-9-]+)?\Z")


def _slug(title):
    s = re.sub(r"[^a-zA-Z0-9]+", "-", title or "").strip("-").lower()
    return s[:20].strip("-")


def _meta_path(mid):
    return os.path.join(MEETINGS_DIR, mid, "meta.json")


def _write_meta(mid, meta):
    tmp = _meta_path(mid) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _meta_path(mid))


# 일련번호(이슈 #835) — 화면 표기는 `M<no>`. 값은 MEETINGS_DIR/.seq 한 줄이다.
# 이름이 ID_RE 에 안 맞아 list_meetings 와 삭제 경로가 건드리지 않는다.
SEQ_NAME = ".seq"


def _max_no():
    return max((m["no"] for m in list_meetings() if isinstance(m.get("no"), int)),
               default=0)


def _next_no():
    """다음 번호. 「파일에 적힌 값」과 「지금 메타들의 최대 no」 중 큰 쪽 + 1.

    지운 회의록의 번호는 되쓰지 않는다 — 어딘가 적어 둔 `M48` 이 다른 회의를
    가리키게 되면 안 된다. 잠금은 flock 이라 스레드와 프로세스를 모두 세운다
    (호출마다 새로 연 fd 라 같은 프로세스 안에서도 서로 막는다)."""
    os.makedirs(MEETINGS_DIR, exist_ok=True)
    fd = os.open(os.path.join(MEETINGS_DIR, SEQ_NAME), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        raw = os.read(fd, 32).decode("ascii", "replace").strip()
        n = max(int(raw) if raw.isdigit() else 0, _max_no()) + 1
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, str(n).encode("ascii"))
        return n
    finally:
        os.close(fd)


def find_by_no(n):
    """일련번호 → 회의록 id. 없으면 None."""
    for m in list_meetings():
        if m.get("no") == n:
            return m["id"]
    return None


_MARK = "✅"
_ORIG_SUFFIX = re.compile(r"_original\d*$")


def source_key(orig_name, title):
    """같은 녹음의 동일성 키 — 인입 경로마다 이름이 갈려도 한 회의로 모은다.

    음성 경로(`음성 X ✅.m4a`)와 txt 백업 경로(`음성 X_original2.txt`)가 같은
    녹음에서 나오는데 서로 다른 이름을 쓴다 — 그래서 같은 회의가 두 건 생겼다
    (리뷰 I3, 운영 2쌍 실측). 접두·확장자·마커·`_originalN` 을 벗겨 비교한다.

    **`orig_name` 이 없으면 빈 키(=dedup 없음)** — 붙여넣기 업로드는 원본 파일이
    없어 제목이 곧 키가 되는데, 그러면 같은 제목의 주간 회의 두 번째 본문이
    조용히 버려진다(리뷰 2R C2). 붙여넣기는 사람이 그때그때 올리는 것이라
    중복 방지보다 본문 보존이 우선이다(create_meeting 의 `-2` 접미가 처리)."""
    s = os.path.splitext(os.path.basename(orig_name or ""))[0]
    if not s:
        return ""
    s = s.replace(_MARK, "")
    s = _ORIG_SUFFIX.sub("", s.strip())
    if s.startswith("음성 "):
        s = s[len("음성 "):]
    return re.sub(r"\s+", " ", s).strip()


def find_by_source(key):
    """source_key 가 같은 기존 회의 id — 없으면 None."""
    if not key:
        return None
    for m in list_meetings():
        if m.get("source_key") == key:
            return m["id"]
    return None


def find_app_doc(key):
    """`source_key` 가 `key` 인 폰 앱 녹음의 글 → `meetings/<mid>`·`memos/<mid>`, 없으면 `""`. 앱 글의 `orig_name` 은 id 가 붙은
    inbox 이름이라, 같은 녹음의 전사 백업(`…_original.txt`)은 폰의 원래 이름(`rec_name`)으로 견줘야 알아본다. 이름에 녹음 시각이
    든 것만 본다 — 「회의.m4a」 같은 이름까지 견주면 상관없는 글을 삼킨다."""
    if not key:
        return ""
    import memos                        # memos 가 이 모듈을 import 한다
    for folder, rows in (("meetings", list_meetings()), ("memos", memos.list_memos())):
        for m in rows:
            at, name = m.get("rec_at"), m.get("rec_name") or ""
            if m.get("source") == apprec.DOC_SOURCE and at and apprec.at_of(name) == at and source_key(name, "") == key:
                return f"{folder}/{m['id']}"
    return ""


SOURCE_WORDS = {"app": "폰 앱", "audio": "녹음", "file": "파일", "paste": "붙여 넣기", "quick": "바로 녹음"}


def source_word(meta):
    """글이 온 길을 화면의 말로 — 회의록과 메모가 함께 쓴다. 모르는 값은 그대로 보인다."""
    return SOURCE_WORDS.get(meta.get("source"), meta.get("source") or "")


def create_meeting(text, title, source, orig_name="", orig_encoding="", extra=None):
    """`extra` 는 메타에 더 적을 칸이다 — 폰 앱 녹음이 자기 시각과 크기를 적는다(`apprec.doc_marks`)."""
    # 발번은 디렉터리를 만들기 전에 한다. 발번이 실패해도(.seq 를 못 열거나 못 잠금)
    # 녹취는 번호보다 중요하니 번호 없이 저장한다. 원인이 풀린 뒤의 기동 소급이 매긴다.
    try:
        no = _next_no()
    except OSError:
        traceback.print_exc()
        no = None
    ts = time.localtime()
    base = time.strftime("%Y%m%d-%H%M%S", ts)
    slug = _slug(title)
    mid = f"{base}-{slug}" if slug else base
    # 같은 초 재업로드가 조용히 덮어쓰지 않게 suffix 를 단다
    cand, n = mid, 2
    while os.path.exists(os.path.join(MEETINGS_DIR, cand)):
        cand, n = f"{mid}-{n}", n + 1
    mid = cand
    d = os.path.join(MEETINGS_DIR, mid)
    os.makedirs(d)
    meta = {
        "title": title.strip() or "회의록", "created": time.strftime("%Y-%m-%d %H:%M", ts),
        "source": source, "orig_name": orig_name, "orig_encoding": orig_encoding,
        "source_key": source_key(orig_name, title), "status": "처리중"}
    if no is not None:              # 번호가 없으면 키도 없다 — "no": null 을 쓰지 않는다
        meta["no"] = no
    meta.update(extra or {})
    fill_new(d, text, lambda: _write_meta(mid, meta))
    return mid


def fill_new(d, text, write_meta):
    """새 폴더에 원문과 메타를 쓴다. 쓰다 지면(디스크가 찼다) 폴더째 치운다 — 메타 없는 폴더는 화면에 안 보이고 보존 정리를 멎게 하며,
    수거기는 자리가 날 때까지 주기마다 다시 올린다. 메모와 함께 쓴다."""
    try:
        with open(os.path.join(d, "raw.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        write_meta()
    except Exception:
        shutil.rmtree(d, ignore_errors=True)
        raise


def load_meta(mid):
    if not mid or not ID_RE.match(str(mid)):
        return None
    try:
        with open(_meta_path(mid), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def list_meetings():
    try:
        ids = sorted(os.listdir(MEETINGS_DIR), reverse=True)
    except OSError:
        return []
    out = []
    for mid in ids:
        meta = load_meta(mid)
        if meta is not None:
            out.append({"id": mid, **meta})
    return out


def read_text(mid, name):
    if not mid or not ID_RE.match(str(mid)) or name not in ("raw.txt", "notes.md"):
        return None
    try:
        with open(os.path.join(MEETINGS_DIR, mid, name), encoding="utf-8") as f:
            return f.read()
    except OSError:
        return None


CLIP_RE = re.compile(r"^spkclip\d+_\d\.wav\Z")


def read_clip(mid, name):
    """익명 화자 청취 클립 바이트 — id·이름 패턴 검증 통과분만."""
    if not mid or not ID_RE.match(str(mid)) or not CLIP_RE.match(str(name or "")):
        return None
    try:
        with open(os.path.join(MEETINGS_DIR, mid, name), "rb") as f:
            return f.read()
    except OSError:
        return None


# 발사 프롬프트 — behavior-shaping 이라 영어(글로벌 언어 정책). 출력물(notes.md)은
# 한국어다. 알림 줄은 `launch` 가 프롬프트 조각(`prompt_pieces.notify_cmd`)으로 채운다 —
# 조각이 내는 줄은 절대경로다(세션 비로그인 셸엔 ~/.local/bin 이 PATH 에 없다, 2026-08-10 실측).
PROMPT = """Read {d}/raw.txt — a Korean STT meeting transcript titled "{title}".

0. Run: {spk_identify} {mid}
   (speaker identification from the meeting audio; may take several minutes and
   always exits 0). Then read {d}/speakers.json. If its status is "ok", each
   cluster has "name" (real name, or null = unidentified), "turns" (start/end
   seconds of that speaker), and "suspect_merge". Cross-reference turns with
   raw.txt timestamps to know who said what. Call unidentified clusters
   익명 화자1, 익명 화자2… in cluster order. If status is not "ok", silently
   skip everything speaker-related.
1. Write structured Korean meeting notes to {d}/notes.md following
   "정리 코어" of {rules} — read that file
   first and apply it in its 자동 모드 (unattended: never block on questions).
   Apply its "STT 오인식 보정" rules (with its 용어집 table, if it has one) to fix
   out-of-context misrecognized words. Also read {glossary}
   if it exists (tab-separated "오인식<TAB>교정" pairs, user-confirmed via the
   console) and apply those corrections with priority — they override guesses. When speaker info is available, add one 참석자 line near the top
   (real names + count of 익명 화자) and attribute decisions/action items to
   speakers only where the turn mapping is clear — never guess names beyond
   speakers.json. In the 액션 아이템 section, end each item with a source
   marker " [⏱ MM:SS]" — copy the raw.txt timestamp line of the utterance
   where that action was raised (verbatim, e.g. " [⏱ 12:34]" or
   " [⏱ 1:02:34]"); the console links each item to that spot in the
   transcript. If no single utterance clearly matches, omit the marker.
   Do NOT send, draft, or prepare any mail — that step is out of
   scope here.
2. Update {d}/meta.json: set "status" to "완료" and set "subject" to a one-line
   Korean topic of THIS meeting (max 30 chars, content-specific — e.g.
   "덤프 분석 자동화 대응 방안", never a generic word like "회의"), keep every
   other field intact — in particular leave the integer field "no" (the
   meeting's serial number) exactly as it is: never remove it, renumber it,
   or turn it into a string.
3. Run: {notify_done}
   — but if speakers.json has N>0 clusters with name null and suspect_merge
   false, run this instead (replace N with that actual count):
   {notify_anon}
"""


def prompt_text(d, title, mid, notify_done, notify_anon):
    """정리 세션 발사문. 0단계 명령은 관제소 CLI 트리(`config.CLI_ROOT`) 아래 meetings 스크립트다
    (이슈 #1052 판 C — 사용자 site 로는 판 전과 같은 글자)."""
    return PROMPT.format(d=d, title=title, mid=mid, notify_done=notify_done, notify_anon=notify_anon, glossary=GLOSSARY,
                         spk_identify=_spk_identify(), rules=rules_file())


def _spk_identify():
    return os.path.join(CLI_ROOT, "plugins", "meetings", "bin", "spk-identify")


def rules_file():
    """회의록 정리 규칙 파일. 사람이 `~/.claude/commands/meeting-notes.md` 를 두었고 그 안에 발사문이 가리키는 두 절이 있으면 그것,
    아니면 관제소에 든 것이다(이슈 #20743). 이름만 같은 남의 명령 파일은 두 절이 없어 쓰지 않는다."""
    own = os.path.expanduser("~/.claude/commands/meeting-notes.md")
    try:
        with open(own, encoding="utf-8", errors="replace") as f:
            heads = {ln.lstrip("#").strip() for ln in f if ln.startswith("#")}
        if "정리 코어" in heads and any(h.startswith("자동 모드") for h in heads):
            return own
    except OSError:
        pass
    return os.path.join(CLI_ROOT, "plugins", "meetings", "meeting-notes.md")


def tidy_allow(d, line, runs=(), reads=()):
    """정리 세션(`claude -p`)에 열어 줄 허용 규칙(이슈 #20743) — 물을 사람이 없는 세션이라, 사람의 settings.json 에 규칙이 없으면
    원문도 못 읽고 끝난다. 그 건의 폴더 `d` 읽고 쓰기, 용어 교정표와 `reads` 읽기, 알림과 명령 `runs` 실행만 연다.
    알림 줄 `line` 은 관제소의 `bin/notify` 일 때만 연다. 플러그인이 끼운 줄은 `curl`·`bash -c` 일 수 있고, 녹취는 남의 말이 든
    글이라 그것까지 열면 세션이 바깥으로 글을 보낼 길이 된다. 심볼릭 링크를 지나는 자리는 두 경로를 다 적고, `~` 로 적힌
    명령은 편 꼴도 적는다 — 세션이 어느 꼴로 부를지 모른다."""
    def forms(path):
        path = os.path.abspath(os.path.expanduser(path))
        return dict.fromkeys((path, os.path.realpath(path)))

    out = [f"{tool}(/{p}/**)" for p in forms(d) for tool in ("Read", "Edit")]
    out += [f"Read(/{p})" for f in (GLOSSARY, *reads) for p in forms(f)]
    notify = os.path.join(CLI_BIN, "notify")
    if prompt_pieces.fill_machine(line).startswith(notify + " "):
        runs = (*runs, notify)
    else:
        print("[meetings] 플러그인이 끼운 알림 줄은 허용 규칙에 넣지 않는다 — 막히면 그 명령을 내 Claude 설정에서 허용한다", file=sys.stderr)
    out += [f"Bash({c}:*)" for cmd in runs for c in (cmd, os.path.expanduser(cmd))]
    return list(dict.fromkeys(out))


def launch(mid):
    """정리 세션 발사. (name, rc, out) — id 불량·meta 부재면 None."""
    meta = load_meta(mid)
    if meta is None:
        return None
    d = os.path.join(MEETINGS_DIR, mid)
    # 제목의 쌍따옴표는 알림 명령줄 쿼팅을 깨뜨린다 — 제거한다(조각의 줄도 쌍따옴표로 감싼다)
    title = meta.get("title", "회의록").replace('"', "")
    # 제목은 사람 글이다 — 실행기의 채우기가 그 속 `{wd_…}` 를 바꾸지 않게 감싼다(이슈 #1153)
    title = prompt_pieces.protect(title)
    url = f"{OPS_SVC_BASE}/meetings/{mid}"
    done = f"회의록 정리 완료: {title}"
    lines = (prompt_pieces.notify_cmd(done, url=url),
             prompt_pieces.notify_cmd(f"{done} · 익명 화자 N명 — 듣고 이름 등록", url=url))
    prompt = prompt_text(d=d, title=title, mid=mid, notify_done=lines[0], notify_anon=lines[1])
    allow = tidy_allow(d, lines[0], (f"{_spk_identify()} {mid}",), (rules_file(),))
    # cwd 기본값 `~` 은 미신뢰 폴더라 세션이 trust 프롬프트에 멈춘다(2026-08-10 실측)
    # — 저장소 없는 세션이라 중립 작업 폴더에서 띄우고(이슈 #20179) 파일은 절대경로로 다룬다. 못 풀면 띄우지 않고 그 사유를
    # `run_claude` 실패 튜플 꼴로 돌려준다(이슈 #1155). 모델 공장값은 opus(기본
    # Fable 회피, 사용자 지시)고, 끝나면 tmux 도 닫는다(once — 잔류 세션 누적 방지).
    try:
        cwd, eid = dispatch.launch_place_open(kind="oneshot")
        res = dispatch.run_claude(prompt, int(time.time()), cwd=cwd, once=True, allow=allow, **_launch_opts("tidy"),
                                  **({"executor": eid} if eid else {}))
    except repos.NoLaunchRepo as e:
        res = ("", 1, str(e))
    except Exception as e:
        _record_run(mid, raised_run(e))
        raise
    _record_run(mid, res)
    return res


# once 발사 로그 자리 — subexec-claude-run(once)이 `$HOME/.watchdog/once-<label>.log` 에
# 쓴다. 발사 대상이 이 머신(localhost)일 때만 읽힌다.
ONCE_LOG_DIR = wdhome.path()
# 발사 직후 /proc 에 프로세스가 보이기 전 틈을 「끝났다」로 읽지 않게 두는 유예.
RUN_GRACE_S = 20


def _launch_specs(model_key, effort_key, label):
    """정리 세션 하나의 모델·effort 칸 — `(model, effort)`."""
    return (defaults.Spec(model_key, "meetings", f"{label} 모델",
                          f"{label} 세션의 모델. " + defaults.FABLE_COST,
                          "select", defaults.ONCE_MODEL_OPTIONS, "opus", None, "team", False, "session.model"),
            defaults.Spec(effort_key, "meetings", f"{label} effort",
                          f"{label} 세션의 effort. 「effort 기본」은 지정하지 않는다",
                          "select", defaults.SESSION_EFFORT_OPTIONS, "-", None, "team", False, "session.effort"))


# 읽는 모듈이 정의를 든다 — 5분 일 같은 콘솔 밖 프로세스엔 플러그인 칸이 설정 표에 안 실려 Spec 으로 읽는다.
LAUNCH_SPECS = {"tidy": _launch_specs("meetings.tidy_model", "meetings.tidy_effort", "회의록 정리"),
                "memo": _launch_specs("meetings.memo_model", "meetings.memo_effort", "메모 정리")}


def _launch_opts(use):
    """회의록(`tidy`)·메모(`memo`) 정리 세션의 설정 모델·effort. `-` 는 지정 안 함이고, 못 읽으면 공장값으로 띄운다.
    `picked` 는 공장값이 아닌 곳(내 값·팀)에서 온 칸이다(`dispatch.swapped`)."""
    out, picked = {}, []
    for what, spec in zip(("model", "effort"), LAUNCH_SPECS[use]):
        try:
            conn = tracker.connect()
            try:
                got = defaults.resolve_spec(conn, spec)     # 콘솔 밖 프로세스엔 칸이 설정 표에 안 실려 Spec 으로 읽는다
            finally:
                conn.close()
            value = got.value
            if got.src != "factory":
                picked.append(what)
        except (sqlite3.Error, OSError):
            value = spec.default
        out[what] = None if value == "-" else value
    return {**out, "picked": tuple(picked)}


def raised_run(err):
    """예외로 끝난 발사의 결과 튜플. 안 남기면 앞 회차의 이름이 남아 도는 세션을 끝난 것으로 읽는다. 시한을 넘긴 것은 떴을
    수도 있어 rc 를 비운다. 셋째 값은 화면이 보일 까닭이다 — 부르는 쪽이 예외를 삼켜 여기 말고는 안 남는다."""
    return ("", None if isinstance(err, subprocess.TimeoutExpired) else 1, str(err) or type(err).__name__)


def _record_run(mid, res, load=None, write=None):
    """발사 결과를 meta.run 에 남긴다(이슈 #801). 세션이 meta 를 못 고치고 끝나도
    관제소가 「끝났는데 완료가 아님」을 가를 근거는 세션이 아니라 여기 있어야 한다
    (2026-09-29: 권한 판정 서버 오류로 세션의 쓰기가 전부 막혀 「처리중」에 머물렀다).
    `load`·`write` 는 메타를 읽고 쓰는 함수다 — 메모가 제 것을 준다."""
    name, rc, _ = res
    meta = (load or load_meta)(mid)       # 다시 읽는다 — 그 사이 세션이 썼을 수 있다
    if meta is None:
        return
    meta["run"] = {"label": name, "at": int(time.time()), "rc": rc}
    if rc and str(res[2] or "").strip():        # 뜨지도 못한 발사는 세션 로그가 없다 — 까닭은 여기뿐이다
        meta["run"]["why"] = str(res[2]).strip()[:300]
    note = dispatch.replaced(res)[1]    # 고른 모델·effort 를 바꿔 띄웠으면 그 한 줄
    if note:
        meta["run"]["note"] = note
    (write or _write_meta)(mid, meta)


def run_note(meta):
    """고른 모델·effort 를 바꿔 띄웠다는 한 줄(`_record_run` 이 남긴다). 없으면 빈 글."""
    run = meta.get("run")
    return (run.get("note") or "") if isinstance(run, dict) else ""


def _live_run_labels():
    """이 머신에 떠 있는 프로세스들의 `--name` 값. 발사 대상이 원격이면 None(모른다)."""
    if not (CLAUDE_RUN_LOCAL or CLAUDE_RUN_SSH in ("localhost", "127.0.0.1")):
        return None
    out = set()
    try:
        pids = [d for d in os.listdir("/proc") if d.isdigit()]
    except OSError:
        return None
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
        except OSError:
            continue
        for i, a in enumerate(args[:-1]):
            if a == b"--name":
                out.add(args[i + 1].decode("utf-8", "replace"))
    return out


def run_failed(meta, live):
    """「처리중」인데 발사한 정리 세션이 이미 끝났는가(이슈 #801). live 는
    `_live_run_labels()` 값 — None 이면 생사를 모르니 발사 실패(rc≠0)만 실패로 본다.
    run 이 없는 옛 회의는 판정하지 않는다(종전대로 「처리중」)."""
    if meta.get("status") == "완료":
        return False
    run = meta.get("run")
    if not isinstance(run, dict):
        return False
    if run.get("rc") not in (0, None):      # 이름이 붙기 전에 진 발사도 여기서 걸린다
        return True
    if not run.get("label"):
        return False
    if live is None or time.time() - (run.get("at") or 0) < RUN_GRACE_S:
        return False
    return run["label"] not in live


def run_log_tail(meta, lines=15):
    """정리 세션의 마지막 말(once 로그 끝). `-p` 는 결과 본문을 끝날 때 한 번에 쓴다.
    앞머리의 설정 경고(Permission allow rule …)는 걸러 낸다. 없으면 빈 문자열."""
    label = (meta.get("run") or {}).get("label") or ""
    if not label or "/" in label:
        return ""
    try:
        with open(os.path.join(ONCE_LOG_DIR, f"once-{label}.log"),
                  encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return ""
    keep = [ln for ln in text.splitlines() if not ln.startswith("Permission allow rule")]
    return "\n".join(keep[-lines:]).strip()


def fail_card(meta):
    """정리에 진 까닭 — 회의록과 메모 화면이 함께 쓴다. 세션이 스스로 남긴 마지막 말이 곧 까닭이다(이슈 #801) — 관제소가
    지어내지 않는다. 세션이 뜨지도 못했으면 발사가 남긴 사유다. 마지막 말은 Markdown 여러 줄이라 alert 의 why(한 줄 글) 대신
    회의록과 같은 렌더로 낸다."""
    run = meta.get("run") or {}
    if run.get("rc"):
        return ui.alert("정리 세션을 띄우지 못했다", " 재정리로 다시 돌린다.", why=run.get("why") or "까닭이 남아 있지 않다.")
    last = run_log_tail(meta)
    return (ui.alert("정리 세션이 완료 표시 없이 끝났다", " 재정리로 다시 돌린다.",
                     why="아래가 세션의 마지막 말이다." if last else "세션 로그가 남아 있지 않다(최근 20개만 보관).")
            + (f'<div class="card">{md_html(last)}</div>' if last else ""))


def upload_marks(form):
    """올린 폼 → 메타에 더 적을 칸. 수거기가 소리의 바이트를 함께 보낸다 — 같은 시각의 다른 녹음을 가른다(`apprec.pick_doc`).
    옛 수거기와 사람이 올린 글에는 없다."""
    size = (form.get("rec_size") or [""])[0]
    return {"rec_size": int(size)} if re.fullmatch(r"[0-9]{1,15}", size) else {}


def handle_upload(form):
    """POST /meetings/upload (토큰 검증은 console 몫). (code, html, location)."""
    text = (form.get("text") or [""])[0]
    if not text.strip():
        return 400, ui.page("회의록", ui.alert(
            "본문이 비어 있다", "파일을 고르거나 붙여넣은 뒤 제출하라")), None
    # 같은 녹음이 두 경로(음성·txt)로 들어와도 회의는 하나다(리뷰 I3).
    # dup=1 을 붙여 호출자가 '합쳐졌음'을 구별할 수 있게 한다(리뷰 2R I5 —
    # 인제스트가 302 를 성공과 똑같이 읽어 ✅ 를 찍던 문제).
    key = source_key((form.get("orig_name") or [""])[0],
                     (form.get("title") or [""])[0])
    dup = find_by_source(key)
    if dup:
        return 302, "", f"/meetings/{dup}?dup=1"
    # cross-track dedup — 재시도 사이 ffprobe 결과가 뒤집히면(1차 성공→메모,
    # 2차 timeout→회의록) 같은 녹음이 두 트랙에 하나씩 생긴다(음성 메모 트랙
    # 독립 리뷰 Important). import 는 함수 안 — memos 가 이 모듈을 import 한다
    # (source_key 의미 SOT), 최상위 상호 import 는 순환이다.
    import memos
    dup = memos.find_by_source(key)
    if dup:
        return 302, "", f"/memos/{dup}?dup=1"
    # 크기를 안 보낸 글(전사 백업)만 — 크기를 보낸 수거기의 글은 시각과 크기로 이미 갈랐다.
    app = "" if upload_marks(form) else find_app_doc(key)
    if app:
        return 302, "", f"/{app}?dup=1"
    mid = create_meeting(
        text, (form.get("title") or [""])[0],
        (form.get("source") or ["paste"])[0],
        orig_name=(form.get("orig_name") or [""])[0],
        orig_encoding=(form.get("orig_encoding") or [""])[0], extra=upload_marks(form))
    # 발사 실패여도 302 — 상세가 '처리중'을 보여주고 재정리 버튼이 있다(설계 의도).
    # dispatch.run_claude 가 timeout 등으로 예외를 발사해도 회의록은 이미 저장돼
    # 사용자가 재정리로 복구할 수 있으므로 여기서 삼킨다.
    try:
        launch(mid)
    except Exception:
        pass
    return 302, "", f"/meetings/{mid}"


def handle_rerun(mid):
    """POST /meetings/<id>/rerun. status 되돌린 뒤 재발사. (code, html, location)."""
    meta = load_meta(mid)
    if meta is None:
        return 404, ui.page("회의록", ui.empty("없는 회의록이다")), None
    meta["status"] = "처리중"
    meta.pop("run", None)       # 앞 회차의 이름이 남으면 새 세션이 뜨는 사이 「죽었다」로 읽혀 메모로 바꾸기가 통과한다
    _write_meta(mid, meta)
    # 발사 실패여도 302 — 상세가 '처리중'을 보여주고 재정리 버튼이 있다(설계 의도)
    try:
        launch(mid)
    except Exception:
        pass
    return 302, "", f"/meetings/{mid}"


SPEAKER_GALLERY = wdhome.path("speaker-gallery.json")
GLOSSARY = wdhome.path("stt-glossary.tsv")


def _one_line(s, limit=60):
    """사용자 입력을 한 줄로 접는다(개행·탭·연속 공백 → 공백 1칸)."""
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def load_glossary():
    """[(오인식, 교정)] — 사용자 확정 교정 쌍. 정리 세션 프롬프트가 이 파일을 읽는다."""
    try:
        with open(GLOSSARY, encoding="utf-8") as f:
            out = []
            for line in f:
                wrong, _, right = line.rstrip("\n").partition("\t")
                if wrong and right:
                    out.append((wrong, right))
            return out
    except OSError:
        return []


def handle_add_term(mid, form):
    """POST /meetings/<id>/terms/add — 오인식→교정 쌍을 용어집(tsv)에 축적.

    회의록 자체는 건드리지 않는다 — 반영은 🔁 재정리(이번 회의) 또는 다음 회의부터
    자동. 화자 명명과 같은 '읽던 자리에서 등록' 패턴(2026-08-11 사용자 요구)."""
    if load_meta(mid) is None:
        return 404, ui.page("회의록", ui.empty("없는 회의록이다")), None
    # 개행·탭까지 접는다 — 안 접으면 한 줄이 두 쌍으로 갈려 엉뚱한 교정이
    # 이후 모든 회의록에 적용된다(리뷰 I9)
    wrong = _one_line((form.get("wrong") or [""])[0])
    right = _one_line((form.get("right") or [""])[0])
    if not wrong or not right:
        return 400, ui.page("회의록", ui.alert(
            "등록 실패", "오인식·교정 둘 다 입력하라")), None
    pairs = load_glossary()
    if (wrong, right) not in pairs:
        with open(GLOSSARY, "a", encoding="utf-8") as f:
            f.write(f"{wrong}\t{right}\n")
    return 302, "", f"/meetings/{mid}#terms"       # 등록한 줄이 펼쳐진 채 선다(web/meetings.js 「앵커 착지」)


_UNCERTAIN = re.compile(r"([가-힣A-Za-z0-9·\- ]{1,20}?)\s*\(\?\)")


def _tool(key, icon, label, body):
    """손질 줄 하나 — 누르면 그 자리에서 펴진다. `key` 는 앵커(`#spk` 들)다."""
    return (f'<details class="fold-inline mt-tool" id="{key}"><summary>{icon} <span>{label}</span></summary>'
            f'<div class="mt-in">{body}</div></details>')


def _terms_card(mid, token):
    """손질의 「용어 교정」 줄 — 회의록의 (?) 항목 힌트 + 교정 쌍 등록 폼."""
    notes = read_text(mid, "notes.md")
    if not notes:
        return ""
    marks = []
    for m in _UNCERTAIN.findall(notes):
        t = m.strip()
        if t and t not in marks:
            marks.append(t)
    hints = ""
    if marks:
        chips = " · ".join(ui.esc(t) for t in marks[:10])
        hints = f'<div class="row-detail">확인할 말(?): {chips}</div>'
    return _tool("terms", ui.icon("spellcheck"), f"용어 교정 {len(load_glossary())}쌍" + (f" · 확인할 말 {len(marks)}" if marks else ""), (
        f'{hints}'
        f'<form class="mt-line" action="{ui.base()}/meetings/{mid}/terms/add" method="post" data-draft="terms:{mid}">'
        f'{ui.hidden("token", token)}'
        '<input type="text" name="wrong" placeholder="잘못된 표기">'
        '<input type="text" name="right" placeholder="맞는 표기">'
        '<button type="submit" class="btn sm">등록</button></form>'
        '<p class="meta">등록하면 다음 회의부터 자동으로 고친다. 이 회의록에 반영하려면 아래 「재정리」를 누른다.</p>'))


def load_speakers(mid):
    if not mid or not ID_RE.match(str(mid)):
        return None
    try:
        with open(os.path.join(MEETINGS_DIR, mid, "speakers.json"),
                  encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _gallery_add(name, emb):
    """갤러리 등록(회의 수 가중 평균) — 의미는 spk/identify.register 가 SOT.
    콘솔 프로세스는 표준 라이브러리만 쓰므로(모듈 원칙) numpy 없는 사본을 둔다."""
    try:
        with open(SPEAKER_GALLERY, encoding="utf-8") as f:
            g = json.load(f)
    except (OSError, ValueError):
        g = {}
    rec = g.get(name)
    if rec:
        n = rec["n"]
        rec["emb"] = [(o * n + e) / (n + 1) for o, e in zip(rec["emb"], emb)]
        rec["n"] = n + 1
    else:
        g[name] = {"emb": list(emb), "n": 1}
    tmp = SPEAKER_GALLERY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(g, f, ensure_ascii=False)
    os.replace(tmp, SPEAKER_GALLERY)


def _gallery_remove(name, emb, log=None):
    """수동 등록 취소 — 가중평균 역산으로 기여분을 뺀다(기여 1건뿐이면 인물 삭제)."""
    try:
        with open(SPEAKER_GALLERY, encoding="utf-8") as f:
            g = json.load(f)
    except (OSError, ValueError):
        return
    rec = g.get(name)
    if not rec:
        return
    n = rec["n"]
    if n <= 1:
        del g[name]
    else:
        rec["emb"] = [(o * n - e) / (n - 1) for o, e in zip(rec["emb"], emb)]
        rec["n"] = n - 1
    tmp = SPEAKER_GALLERY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(g, f, ensure_ascii=False)
    os.replace(tmp, SPEAKER_GALLERY)


def handle_name_speaker(mid, form):
    """POST /meetings/<id>/speakers/name — 명명·정정 겸용.

    - 빈 이름 제출 = 익명 전환(이름 있는 클러스터만).
    - 이 폼으로 **수동 등록**한 기여(registered)만 정정 시 갤러리에서 뺀다 —
      자동 매칭·파일럿 시드는 갤러리를 바꾼 적이 없거나(전자) 검증된 값(후자)이라
      빼지 않는다.
    - 병합 의심(suspect_merge) 클러스터는 등록 거부 — 오염된 임베딩이 갤러리에
      들어가면 이후 회의 전부의 매칭을 흐린다(파일럿 완화책)."""
    sp = load_speakers(mid)
    if sp is None or sp.get("status") != "ok":
        return 404, ui.page("회의록", ui.empty("화자 정보가 없다")), None
    name = _one_line((form.get("name") or [""])[0], limit=40)
    try:
        cid = int((form.get("cid") or ["x"])[0])
    except ValueError:
        cid = None
    cluster = next((c for c in sp.get("clusters", []) if c.get("cid") == cid), None)
    if cluster is None or (not name and not cluster.get("name")):
        return 400, ui.page("회의록", ui.alert(
            "명명 실패", "이름이 비었거나 화자를 찾지 못했다")), None
    if cluster.get("suspect_merge"):
        return 400, ui.page("회의록", ui.alert(
            "등록 거부", "복수 인물 의심 클러스터는 갤러리에 넣지 않는다")), None
    if cluster.get("name") and cluster.get("registered"):
        # 감산은 **갤러리에 실제로 더한 벡터**로 — 재식별로 emb 가 표류하면
        # 엉뚱한 벡터를 빼 평균이 어긋난다(리뷰 2R C3)
        _gallery_remove(cluster["name"],
                        cluster.get("gallery_emb") or cluster["emb"])
    if name:
        _gallery_add(name, cluster["emb"])
        cluster["gallery_emb"] = list(cluster["emb"])
        # 이름이 붙었으면 청취 클립은 소임을 다했다 — 생체정보 발췌를 남기지 않는다
        for fn in cluster.get("clips", []):
            if CLIP_RE.match(fn):
                try:
                    os.unlink(os.path.join(MEETINGS_DIR, mid, fn))
                except OSError:
                    pass
        cluster["clips"] = []
    cluster["name"] = name or None
    cluster["registered"] = bool(name)
    if name:
        cluster.pop("anon_no", None)
    else:
        cluster.pop("gallery_emb", None)
        # 익명 전환도 번호를 받아야 한다 — 없으면 표시 폴백이 남의 번호와 겹친다
        used = {c["anon_no"] for c in sp.get("clusters", [])
                if not c.get("name") and isinstance(c.get("anon_no"), int)}
        n = 1
        while n in used:
            n += 1
        cluster["anon_no"] = n
    tmp = os.path.join(MEETINGS_DIR, mid, "speakers.json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sp, f, ensure_ascii=False, indent=1)
    os.replace(tmp, os.path.join(MEETINGS_DIR, mid, "speakers.json"))
    return 302, "", f"/meetings/{mid}#spk"         # 여럿을 잇달아 등록한다 — 그때마다 손질을 다시 펴게 하지 않는다


def handle_delete(mid):
    """POST /meetings/<id>/delete. 디렉터리째 제거 후 목록으로. (code, html, location).

    Termux 자동 업로드가 가비지를 만들 수 있어 달았다(2026-08-10 사용자 요구).
    ID_RE 검증을 통과한 서버 생성 슬러그만 지우므로 경로 조작으로 다른 디렉터리를
    지울 수 없다. 확인은 상세 페이지 폼의 confirm() 한 겹 — 원본 녹음은 폰에
    남아 있어 손실 반경이 회의록 정리본뿐이다."""
    if load_meta(mid) is None:
        return 404, ui.page("회의록", ui.empty("없는 회의록이다")), None
    shutil.rmtree(os.path.join(MEETINGS_DIR, mid))
    return 302, "", "/meetings"


def handle_reviewed(mid, form):
    """POST /meetings/<id>/reviewed — mode=set 은 확인 마킹, clear 는 해제.

    '확인'은 사람이 회의록을 읽고 처리를 끝냈다는 표시다. 이슈 추출로도 같은
    상태가 유도되지만(_extracted_mids) 그건 트래커 DB 에서 매번 파생하고, 이
    핸들러는 **손 마킹만** meta.json 에 쓴다 — 파생 상태를 파일에 복제하면
    이슈 삭제 시 두 곳이 어긋난다."""
    meta = load_meta(mid)
    if meta is None:
        return 404, ui.page("회의록", ui.empty("없는 회의록이다")), None
    mode = (form.get("mode") or ["set"])[0]
    if mode == "clear":
        meta.pop("reviewed", None)
    else:
        meta["reviewed"] = {"at": time.strftime("%Y-%m-%d %H:%M")}
    _write_meta(mid, meta)
    # next 는 키워드 매핑만 — 폼 값으로 URL 을 받으면 open redirect 가 된다.
    # 목록의 확인 단추·밀기는 next=list 로 보던 목록(차례·거르던 글)에 돌아간다(상세로 튕기면 왕복 2탭 손해).
    if (form.get("next") or [""])[0] != "list":
        return 302, "", f"/meetings/{mid}"
    return 302, "", _list_path((form.get("sort") or [""])[0], (form.get("q") or [""])[0])


def _list_path(sort, q):
    """목록 주소(접두 없는 콘솔 경로) — 뜻이 있는 차례(`date`)와 거르던 글만 싣는다. 글은 거르기 칸이 주소에 쓰는 꼴
    (web/filterbox.js `enc` — 공백은 `%20`)과 글자까지 같게 쓴다. 다르면 폼을 낸 뒤 스크롤 자리를 못 찾는다(web/scroll_keep.js)."""
    keep = ["sort=date"] if sort == "date" else []
    if q:
        keep.append("q=" + urllib.parse.quote(q, safe="").replace("~", "%7E"))
    return "/meetings" + ("?" + "&".join(keep) if keep else "")


# 하단 「회의록」 칸의 보기(이슈 #20564) — 목록의 차례 줄(`view_bar`)과 같은 둘. 거르던 글은 싣지 않는다(칸은 글 없는 목록으로 간다)
ui.set_nav_views("/meetings", ((_list_path("", ""), "확인 필요부터"), (_list_path("date", ""), "날짜순")))


def _extracted_mids():
    """이슈로 담긴 적 있는 mid 집합 — '이슈를 추출했다 = 확인했다' 파생용.

    트래커 장애 시 None(모름) — 그때는 손 마킹만으로 판정한다. 목록 한 번에
    쿼리 한 번이다(회의별로 열면 N 커넥션). OSError 까지 잡는 이유: DB 파일
    열기는 OS 레이어에서도 죽고, 이 헬퍼는 목록·상세 머리에서 불려 카드 단위
    실패 격리 밖이다 — 새면 화면 전체가 500 이 된다(기존 생존 테스트가 강제)."""
    try:
        conn = tracker.connect()
        try:
            srcs = tracker.by_source_prefix(conn, "meeting:")
        finally:
            conn.close()
    except (OSError, sqlite3.Error):
        return None
    return {s[len("meeting:"):].rsplit("#", 1)[0] for s in srcs}


def _reviewed_how(mid, meta, extracted):
    """확인 상태 — 'manual'(손 마킹)·'issues'(이슈 담음)·None(미확인)."""
    if meta.get("reviewed"):
        return "manual"
    if extracted and mid in extracted:
        return "issues"
    return None


# 업로드 폼 JS — 파일을 ArrayBuffer 로 읽어 브라우저에서 디코드한다(BOM → utf-8
# fatal 시도 → euc-kr 폴백). 결과를 textarea 에 채워 **제출 전에 눈으로 확인**시키는
# 것이 목적이다(깨진 원문 유입 차단, spec §2). 서버는 UTF-8 폼 텍스트만 받는다.
# 즉시 실행 함수로 감싼다(이슈 #735 발견 9) — 감싸기 전엔 var 여덟과 함수 둘이
# 전역에 샜다. 인라인 핸들러는 그 이름을 하나도 안 부르므로 계약이 아니라 누수였다.
_UPLOAD_JS = """
<script>
(function(){
var stt=document.getElementById('stt'),txt=document.getElementById('txt'),
    enc=document.getElementById('enc'),oenc=document.getElementById('oenc'),
    oname=document.getElementById('oname'),src=document.getElementById('src'),
    ttl=document.getElementById('ttl');
var buf=null;
function sniff(b){var u=new Uint8Array(b);
  if(u[0]===0xEF&&u[1]===0xBB&&u[2]===0xBF)return 'utf-8';
  if(u[0]===0xFF&&u[1]===0xFE)return 'utf-16le';
  if(u[0]===0xFE&&u[1]===0xFF)return 'utf-16be';
  try{new TextDecoder('utf-8',{fatal:true}).decode(b);return 'utf-8';}
  catch(e){return 'euc-kr';}}
function show(){if(!buf)return;
  var e=enc.value==='auto'?sniff(buf):enc.value;
  txt.value=new TextDecoder(e).decode(buf);oenc.value=e;}
stt.addEventListener('change',function(){var f=stt.files[0];if(!f)return;
  f.arrayBuffer().then(function(b){buf=b;src.value='file';oname.value=f.name;
    if(!ttl.value)ttl.value=f.name.replace(/\\.[^.]*$/,'');show();});});
enc.addEventListener('change',show);
})();
</script>"""

_ENC_CHOICES = (("auto", "인코딩 자동"), ("utf-8", "utf-8"), ("euc-kr", "euc-kr"),
                ("utf-16le", "utf-16le"), ("utf-16be", "utf-16be"))


def _state(meta, how, failed):
    """회의록 한 건의 상태(시안 판단 16) — 아이콘 + 색 + 낱말이고 알약이 없다. `cls` 의 색은 `web/meetings.css` 가 준다.
    정리 상태가 먼저다 — 확인한 회의를 재정리하는 동안은 「정리 중」이다."""
    if meta.get("status") != "완료":
        if failed:
            return {"key": "fail", "icon": ui.icon("warning"), "cls": "mt-fail", "word": "정리 실패"}
        return {"key": "run", "icon": ui.icon("hourglass_top"), "cls": "mt-run", "word": "정리 중"}
    if how == "issues":
        return {"key": "issues", "icon": ui.icon("check_circle"), "cls": "mt-done", "word": "이슈로 확인"}
    if how == "manual":
        return {"key": "done", "icon": ui.icon("check_circle"), "cls": "mt-done", "word": "확인함"}
    return {"key": "need", "icon": ui.icon("priority_high"), "cls": "mt-need", "word": "확인 필요"}


def _subject_of(mid, meta):
    """회의 구분 마킹 1축 — meta.subject, 없으면(구 회의) notes.md 첫 제목."""
    s = (meta.get("subject") or "").strip()
    if s:
        return s
    notes = read_text(mid, "notes.md") or ""
    for line in notes.splitlines():
        t = line.lstrip("#").strip()
        if line.startswith("#") and t:
            return t[:40]
    return ""


def _attendee_names(mid):
    """식별된 실명(등장순)과 익명 수 — 목록 꼬리(`_who`)와 메일 공유 제안이
    같은 목록을 쓴다."""
    sp = load_speakers(mid)
    if not sp or sp.get("status") != "ok":
        return [], 0
    names, anon = [], 0
    for c in sp.get("clusters", []):
        if c.get("suspect_merge"):
            continue          # 복수 인물 의심은 참석자로 계상하지 않는다(2R I2)
        if c.get("name"):
            if c["name"] not in names:
                names.append(c["name"])
        else:
            anon += 1
    return names, anon


def _who(mid):
    """목록 꼬리의 사람 — 첫 실명 한 명과 나머지 수(「김하늘 팀장 외 2」, 익명까지 센다). 실명이 없으면 「익명 2」."""
    names, anon = _attendee_names(mid)
    if not names:
        return f"익명 {anon}" if anon else ""
    rest = len(names) - 1 + anon
    return names[0] + (f" 외 {rest}" if rest else "")


def _kind(meta):
    """「통화」나 「회의」 — 폰 녹음 앱은 통화 파일 이름을 「통화」로 시작하고, 다듬은 제목은 「통화」로 끝난다."""
    title, orig = (meta.get("title") or "").strip(), (meta.get("orig_name") or "").strip()
    return "통화" if orig.startswith("통화") or title.startswith("통화") or title.endswith("통화") else "회의"


def _find_attrs(m, name):
    """거르기 칸이 볼 행 재료(이슈 #20007 판 4) — 화면 이름, 파일명 제목, 회의 번호, 날짜. 화면 날짜는 「3일 전」 같은 상대 표기라
    그 글자로는 못 찾는다 — 원문 날짜와 사람이 치는 꼴(「12월 3일」·「12/3」·「12-3」)을 함께 싣는다. 참석자는 안 싣는다."""
    created = str(m.get("created") or "")
    d = re.match(r"\d{4}-(\d\d)-(\d\d)", created)
    when = created
    if d:
        mo, day = int(d.group(1)), int(d.group(2))
        when = f"{d.group(0)} {mo}월 {day}일 {mo}/{day} {mo}-{day}"
    no = m["no"] if isinstance(m.get("no"), int) else None
    title = m.get("title") or ""
    parts = [name, "" if title == name else title, "" if no is None else f"M{no}", when]
    return (("" if no is None else f' data-ids="{no}"')
            + f' data-title="{ui.esc(" ".join(str(p) for p in parts if p))}"')


def _upload_card(token, close):
    """STT 업로드 폼 — 이 화면의 1차 용도는 열람이라 찾아 들어왔을 때와 회의록이 하나도 없을 때만 선다.
    `close` 는 「닫기」를 두는가(돌아갈 목록이 있다)."""
    opts = "".join(f'<option value="{v}">{ui.esc(t)}</option>' for v, t in _ENC_CHOICES)
    closer = f'<a class="mt-x" href="{ui.base()}/meetings">닫기</a>' if close else ""
    return (
        f'<div class="card"><div class="card-head"><span class="card-title">{ui.icon("mic")} STT 업로드</span>{closer}</div>'
        f'<form action="{ui.base()}/meetings/upload" method="post" data-draft="meeting-paste">'
        f'{ui.hidden("token", token)}'
        '<input type="hidden" name="source" id="src" value="paste">'
        # 사람이 올린 글이라는 표지 — 비밀값 검사(`secretgate`)가 자동 수거의 `source=file` 과 가른다
        '<input type="hidden" name="hand" value="1">'
        '<input type="hidden" name="orig_name" id="oname" value="">'
        '<input type="hidden" name="orig_encoding" id="oenc" value="">'
        '<input type="text" name="title" id="ttl" placeholder="회의명 (비우면 파일명)"'
        ' style="margin-bottom:8px">'
        '<input type="file" id="stt" accept=".txt,text/plain" style="margin-bottom:8px;'
        'width:100%;font:inherit;color:var(--muted)">'
        # 모양은 `ui.CSS` 의 공통 select 규칙에 맡긴다(#760 G5-9 handoff) — 여기
        # 인라인 `background:` shorthand 가 셰브런(F1-e 의 background-image)을 지워
        # 이 select 만 입력칸처럼 보였다. 인라인엔 간격만 둔다.
        '<select id="enc" style="margin-bottom:8px">'
        f'{opts}</select>'
        '<textarea name="text" id="txt" rows="8" placeholder="파일을 고르면 여기에 '
        '미리보기가 뜬다 — 깨져 보이면 위에서 인코딩을 바꿔라. 직접 붙여넣어도 된다">'
        '</textarea>'
        '<div class="btns"><button type="submit" class="btn wide">'
        f'{ui.icon("mic")} 업로드 → 자동 정리</button></div></form></div>' + _UPLOAD_JS)


# 목록에서 바로 바꿀 수 있는 상태 → (mode, 누르면 되는 것). 이슈로 확인한 것은 담긴 이슈가 증거라 여기서 못 푼다.
_REVIEW = {"need": ("set", "확인함으로"), "done": ("clear", "확인 해제")}


def _list_row(m, st, token, q, sort):
    """목록 한 건 — 두 줄이고 행 전체가 그 회의록으로 가는 자리다(링크가 행을 덮는다, `web/meetings.css`). 확인·해제 폼은 링크
    밖에 있다 — 마우스는 행에 올리면 끝 화살표 자리에 서고, 폰은 왼쪽으로 민다(`web/meetings.js`)."""
    mid = m["id"]
    # 제목은 사람용 이름(주제)이다(2026-08-13 사용자 결정). 주제가 비면(정리 중·notes 없는 옛 회의) 파일 이름이 제목이고,
    # 그 밖에는 파일 이름이 거르는 글(`_find_attrs`)에만 남는다.
    name = _subject_of(mid, m) or m.get("title")
    no = f'M{m["no"]} · ' if isinstance(m.get("no"), int) else ""
    why = ' title="이슈로 담아 확인됐다 — 담긴 이슈가 증거라 여기서 못 푼다"' if st["key"] == "issues" else ""
    tail = [f'<span class="{st["cls"]}"{why}>{st["word"]}</span>', f'<span data-wd-name>{no}{ui.ts(m.get("created"))}</span>',
            _kind(m), ui.esc(_who(mid))]
    form = swipe = ""
    if st["key"] in _REVIEW:
        mode, act = _REVIEW[st["key"]]
        swipe = f' data-swipe-l="{mode}"'
        form = (f'<form class="mt-ok" action="{ui.base()}/meetings/{mid}/reviewed" method="post">'
                f'{ui.hidden("token", token)}{ui.hidden("next", "list")}{ui.hidden("mode", mode)}{ui.hidden("sort", sort)}'
                f'<input type="hidden" name="q" value="{ui.esc(q)}" data-keepq>'
                f'<button type="submit" class="btn sm ghost">{act}</button></form>')
    return (f'<div class="rp-2 mt-row" data-nav-item{swipe}{_find_attrs(m, name)}>'
            f'<span class="rp-ic {st["cls"]}" aria-hidden="true">{st["icon"]}</span>'
            f'<a class="rp-txt" data-nav-main href="{ui.base()}/meetings/{mid}"><div class="rp-t" data-wd-name>{ui.esc(name)}</div>'
            f'<div class="rp-tail">{" · ".join(t for t in tail if t)}</div></a>{form}'
            '<span class="msr rp-cue" aria-hidden="true">chevron_right</span></div>')


# 회의록 목록의 「이 화면」 칸(`ui.page(acts=…)`, 이슈 #20111 판 3) — 폰은 머리에 단추를 두지 않는다. 아이콘 `mic` 은 업로드 카드의
# `ui.icon("mic")` 리터럴이 폰트 이름 수집(`icon_scan`)에 잡힌다 — 이 표만 쓰는 새 아이콘을 넣으면 리터럴도 함께 둔다.
LIST_ACTS = (("upload", "STT 업로드", "mic", "/meetings?upload=1"),)


def render_list_page(token, q="", sort="", upload=False):
    """회의록 목록(이슈 #2310 판 3, 시안 판단 10). `sort` 는 `date`(날짜순)만 뜻이 있고 그 밖은 「확인 필요부터」다."""
    q, sort = (q or "").strip(), "date" if sort == "date" else ""
    items = list_meetings()
    style = f"<style>{CSS}</style>"
    import recdoor                      # recdoor 가 이 모듈을 import 한다
    recs = recdoor.card(token)          # 「폰에서 받은 녹음」 — 볼 것이 없으면 빈 글
    if not items:                              # 거를 것도 차례도 없다 — 다음 행동은 업로드뿐이다
        return ui.page("회의록", f'{style}{recs}{_upload_card(token, False)}<div class="card">{ui.empty("아직 회의록이 없다")}</div>'
                       + (f"<script>{JS}</script>" if recs else ""), active="/meetings")
    extracted = _extracted_mids()
    live = False                               # 아직 안 셌다 — None(모른다)과 구분
    rows = []
    for m in items:
        failed = False
        if m.get("status") != "완료":
            if live is False:
                live = _live_run_labels()      # 정리 중이 있을 때만, 한 화면에 한 번
            failed = run_failed(m, live)
        rows.append((m, _state(m, _reviewed_how(m["id"], m, extracted), failed)))
    if not sort:                               # 안정 정렬이라 묶음 안은 새것 먼저 그대로다
        rows.sort(key=lambda r: r[1]["key"] not in ("need", "run", "fail"))
    up = f'href="{ui.base()}/meetings?upload=1" aria-label="STT 업로드"{ui.tip("STT 업로드")}>{ui.icon("mic")}</a>'
    segs = [(_list_path("", q), "확인 필요부터", not sort, "data-keepq"), (_list_path("date", q), "날짜순", bool(sort), "data-keepq")]
    bar = (f'<div class="wf-bar mt-bar">{ui.view_bar(segs, label="차례")}'
           f'{ui.filter_box("회의 제목·날짜", "회의록", q=q, lst="[data-wd-meets]")}<span class="mt-n">회의록 {len(items):,}</span>'
           + ("" if upload else f'<a class="mt-up" {up}') + '</div>')
    # 폰은 떠 있는 메뉴의 「이 화면」 칸 「STT 업로드」가 같은 곳으로 간다(`ui.page(acts=…)`, 이슈 #20111 판 3). 폼이 이미 펴졌으면
    # 칸을 안 둔다. 밀기 엔진은 이 화면이 직접 싣는다 — 폼이 펴진 화면(`mt-press`)은 종전처럼 엔진 없이 행 안 단추를 세운다.
    swipe = "" if upload else f'<script src="{ui.addr(ui.SWIPE_JS_URL)}"></script>'
    listing = (f'<div class="card mt-list{" mt-press" if upload else ""}"><div class="mt-rows" data-wd-meets>'
               + "".join(_list_row(m, st, token, q, sort) for m, st in rows)
               + f'</div>{ui.filter_zero("회의록이")}</div>'
               f'<script>{ui.FILTERBOX_JS}</script><script>{ui.LISTFIND_JS}</script><script>{JS}</script>{swipe}')
    return ui.page("회의록", style + recs + (_upload_card(token, True) if upload else "") + bar + listing,
                   active="/meetings", acts=() if upload else LIST_ACTS)


def _fmt_ts(sec):
    return f"{int(sec) // 60:02d}:{int(sec) % 60:02d}"


_TS_RE = re.compile(r"^(?:(\d+):)?(\d+):(\d\d)\s*$")


def _raw_blocks(raw):
    """STT 원문 → [(초, 텍스트)] — 타임스탬프 줄 다음 줄들이 본문."""
    blocks, cur = [], None
    for line in raw.splitlines():
        m = _TS_RE.match(line.strip())
        if m:
            h, mm, ss = m.groups()
            cur = [int(h or 0) * 3600 + int(mm) * 60 + int(ss), []]
            blocks.append(cur)
        elif cur is not None and line.strip():
            cur[1].append(line.strip())
    return [(t, " ".join(ls)) for t, ls in blocks]


def _display_names(sp):
    """클러스터별 표시 이름 — 실명 또는 '익명 화자N'.

    N 은 **저장된 `anon_no`** 를 쓴다. 매 렌더에서 다시 세면 화자 하나를 명명하는
    순간 나머지 번호가 밀려, 이미 작성된 회의록의 "익명 화자2"가 화면에서
    "익명 화자1"로 보인다(리뷰 I7). `anon_no` 없는 구 데이터만 순번 폴백."""
    clusters = [c for c in sp.get("clusters", []) if not c.get("suspect_merge")]
    used = {c["anon_no"] for c in clusters
            if not c.get("name") and isinstance(c.get("anon_no"), int)}
    disp, nxt = {}, 1
    for c in clusters:
        if c.get("name"):
            disp[c["cid"]] = c["name"]
            continue
        no = c.get("anon_no")
        if not isinstance(no, int):        # 구 데이터 — 쓰이지 않은 번호를 발급
            while nxt in used:
                nxt += 1
            no, used = nxt, used | {nxt}
        disp[c["cid"]] = f"익명 화자{no}"
    return disp


def _attributed_raw_html(mid):
    """원문에 화자 이름 입힌 HTML — 블록과 화자 turn 의 시간 겹침 최대 매칭.
    speakers 없거나 매칭 불가면 None(평문 원문으로 폴백)."""
    sp = load_speakers(mid)
    raw = read_text(mid, "raw.txt")
    if not raw or not sp or sp.get("status") != "ok" or not sp.get("clusters"):
        return None
    blocks = _raw_blocks(raw)
    if not blocks:
        return None
    disp = _display_names(sp)
    turns = {c["cid"]: c.get("turns", [])
             for c in sp["clusters"] if c["cid"] in disp}
    if not turns:
        return None
    out = []
    last_end = max((en for ts in turns.values() for _st, en in ts), default=0)
    for i, (t, txt) in enumerate(blocks):
        # 마지막 블록의 끝은 알 수 없다 — 화자 turn 의 최종 시각까지 열어 둔다
        # (고정 상수를 쓰면 마지막 발언이 길 때 귀속이 끊긴다)
        nxt = blocks[i + 1][0] if i + 1 < len(blocks) else max(t + 30, last_end)
        best, ov_best = None, 0.0
        for cid, ts in turns.items():
            ov = sum(max(0.0, min(en, nxt) - max(st, t)) for st, en in ts)
            if ov > ov_best:
                best, ov_best = cid, ov
        name = (f'<b>{ui.esc(disp[best])}</b> ' if best is not None else "")
        # id 는 액션 ⏱ 링크의 착지점. 같은 시각 블록이 겹치면 첫 앵커가 이긴다(무해)
        out.append(f'<p id="t{t}">{name}<span class="meta">{_fmt_ts(t)}</span><br>'
                   f'{ui.esc(txt)}</p>')
    return "".join(out)


def _plain_raw_html(raw):
    """평문 원문 — 타임스탬프 줄에만 앵커 id 를 단다(화자 매칭 실패 폴백에서도
    액션 ⏱ 링크가 착지하도록). 나머지 줄은 esc 만 하고 원형 유지."""
    out = []
    for line in raw.splitlines():
        sec = _ts_secs(line.strip())
        if sec is not None:
            out.append(f'<span id="t{sec}">{ui.esc(line)}</span>')
        else:
            out.append(ui.esc(line))
    return "\n".join(out)


def _speakers_card(mid, token):
    """손질의 「화자」 줄. 들을 것도 고칠 것도 없으면(음성 없음, 식별 실패) 펴지지 않는 글 줄이다."""
    sp = load_speakers(mid)
    if sp is None:
        return ""
    if sp.get("status") == "no-audio":
        return f'<p class="mt-tool mt-note">{ui.icon("people")} <span>화자 식별 생략 — 회의 음성 파일이 없다</span></p>'
    if sp.get("status") != "ok":
        return f'<p class="mt-tool mt-note">{ui.icon("people")} <span>화자 식별 실패 — spk-identify 로그 참조</span></p>'
    disp = _display_names(sp)

    def name_form(c, hint, act):
        return (f'<form class="mt-line" action="{ui.base()}/meetings/{mid}/speakers/name" method="post"'
                f' data-draft="speaker:{mid}:{c["cid"]}">'
                f'{ui.hidden("token", token)}{ui.hidden("cid", str(c["cid"]))}'
                f'<input type="text" name="name" placeholder="{hint}">'
                f'<button type="submit" class="btn sm">{act}</button></form>')

    rows = []
    for c in sp.get("clusters", []):
        mins = f'{c.get("minutes", 0)}분'
        if c.get("suspect_merge"):
            rows.append('<div class="row"><div class="row-main">'
                        f'<div class="row-name">{ui.icon("warning")} 복수 인물 의심</div>'
                        f'<div class="row-detail">{mins} — 명명·등록 보류</div>'
                        '</div></div>')
            continue
        if c.get("name"):
            how = "수동 등록" if c.get("registered") else f'유사도 {c.get("score", 0)}'
            # 접이는 카드 안 접이 관용구(details.fold-inline)다(#760 G6-9) — 맨
            # summary 는 flex 가 아니라, 터치의 `details>summary{min-height:44px}`
            # 가 글을 44px 상자 위에 붙이고 아래 26px 을 빈 띠로 남겼다. 전역으로
            # 맨 summary 에 flex 를 주면 기본 마커가 사라져 그 길은 안 쓴다.
            rows.append('<div class="row"><div class="row-main">'
                        f'<div class="row-name">{ui.esc(c["name"])}</div>'
                        f'<div class="row-detail"><span class="mt-done">{ui.icon("check_circle")} 식별</span> · {mins} · {how}</div>'
                        f'<details class="fold-inline"><summary>{ui.icon("edit")} 정정</summary>'
                        + name_form(c, "맞는 이름 (비우고 반영하면 익명 전환)", "반영") + '</details></div></div>')
            continue
        quotes = "".join(
            f'<div class="row-detail">{_fmt_ts(s)} “{ui.esc(t)}”</div>'
            for s, t in c.get("quotes", []))
        clips = "".join(
            f'<audio controls preload="none" src="{ui.base()}/meetings/{mid}/clip/{f}" '
            'style="width:100%;margin-top:4px"></audio>'
            for f in c.get("clips", []) if CLIP_RE.match(f))
        rows.append(
            '<div class="row"><div class="row-main">'
            f'<div class="row-name">{ui.esc(disp.get(c["cid"], "익명 화자"))}</div>'
            f'<div class="row-detail">{mins}</div>{quotes}{clips}'
            + name_form(c, "이름 (듣고 입력)", "등록") + '</div></div>')
    if not rows:
        return ""
    anon = _attendee_names(mid)[1]
    # 조각은 이름을 달면 지운다(`handle_name_speaker`) — 들을 것이 있을 때만 듣기를 말한다
    hear = "·조각 듣기" if any("<audio" in r for r in rows) else ""
    label = (f"화자 {len(rows)}(익명 {anon}) — 이름 달기" if anon else f"화자 {len(rows)} — 정정") + hear
    return _tool("spk", ui.icon("people"), label, f'<div class="rows">{"".join(rows)}</div>')


_ACTION_HEAD = re.compile(r"^##\s*(?:\d+\.\s*)?액션\s*아이템\s*$")
_ACTION_ITEM = re.compile(r"^-\s*\[([ xX])\]\s*(?:\((.+?)\)\s*)?(.+?)\s*$")
# 정리 세션은 액션 본문에 **강조**·`코드`를 섞어 쓴다. 이 텍스트는 이슈 **제목**이
# 되는데, 제목은 markdown 을 렌더하지 않고 esc 만 하므로 별표가 그대로 노출된다
# (2026-08-11 화면 확인: "**CORS 정책 적용 범위**"). 파서에서 벗겨 둔다.
_MD_EMPHASIS = re.compile(r"\*\*(.+?)\*\*|\*(.+?)\*|`(.+?)`")
# 액션 끝의 원문 출처 마커 " [⏱ MM:SS]" — 정리 PROMPT 가 붙이라고 지시한다.
# 이 마커는 화면에선 링크가 되고, 이슈 제목엔 실리면 안 되므로 파서가 벗긴다.
_ACTION_SRC = re.compile(r"\s*\[⏱\s*((?:\d+:)?\d+:\d\d)\]\s*$")


def strip_emphasis(text):
    """'**A** 와 `b`' → 'A 와 b'. 마크업만 벗기고 내용은 그대로 둔다."""
    return _MD_EMPHASIS.sub(lambda m: m.group(1) or m.group(2) or m.group(3),
                            text or "")


def _ts_secs(ts):
    """'12:34'·'1:02:34' → 초. _TS_RE 가 못 읽는 형태면 None."""
    m = _TS_RE.match(ts or "")
    if not m:
        return None
    h, mm, ss = m.groups()
    return int(h or 0) * 3600 + int(mm) * 60 + int(ss)


def parse_action_items(notes_md):
    """'## [N.] 액션 아이템' 섹션의 '- [ ] (담당) 내용' → [{idx,owner,text,done,src}].

    다음 '## ' 헤더에서 끊는다 — 안 끊으면 바로 뒤의 '미결·확인 필요' 글머리표가
    액션으로 딸려온다(실측 회의록 6건 중 4건이 그 순서다). 헤더 번호(`8.`)는 정리
    세션이 매길 때도 안 매길 때도 있어 선택으로 둔다.

    src 는 출처 발화의 raw.txt 타임스탬프(초) — 마커 없는 구 회의록은 None.
    마커는 text 에서 벗긴다(이슈 제목으로 가는 텍스트다)."""
    out, inside, idx = [], False, 0
    for line in (notes_md or "").splitlines():
        if line.startswith("## "):
            inside = bool(_ACTION_HEAD.match(line.strip()))
            continue
        if not inside:
            continue
        m = _ACTION_ITEM.match(line.strip())
        if m:
            text, src = m.group(3).strip(), None
            sm = _ACTION_SRC.search(text)
            if sm:
                src = _ts_secs(sm.group(1))
                text = text[:sm.start()].rstrip()
            out.append({"idx": idx, "done": m.group(1).lower() == "x",
                        "owner": strip_emphasis((m.group(2) or "").strip()),
                        "text": strip_emphasis(text), "src": src})
            idx += 1
    return out


def _to_issue_card(mid, token):
    """액션 아이템 → 이슈 카드. 트래커 장애를 이 카드 안에서 끝낸다.

    **선택식**인 이유: 실측 6건에서 담당이 내가 아닌 항목이 다수였다(본부장·타 프로).
    전량 자동 등록은 남의 할 일로 내 트래커를 오염시킨다.

    실패 격리가 필수인 이유: 이 카드가 DB 를 여는데, 디스크가 차거나(감시 대상에
    85% 임계가 있다) 파일 권한이 틀어지면 `connect()` 가 예외를 던진다. 감싸지
    않으면 화자·용어·정리본까지 통째로 500 이 되어, DB 와 아무 상관 없는 STT 결과를
    못 보게 된다(리뷰 I2)."""
    try:
        return _to_issue_card_inner(mid, token)
    except Exception as e:  # noqa: BLE001 — 이 카드 하나만 접는다
        return ui.alert("액션 아이템 카드를 그리지 못했다",
                        str(e) or e.__class__.__name__,
                        "회의록 본문·화자·용어는 이 실패와 무관하다.")


def _taken_idx_map(conn, mid):
    """이미 이슈로 담긴 액션 idx → 이슈 id.

    source 는 단건('…#3')과 묶음('…#0,3') 두 형태가 있다 — 접미를 펴서 idx 단위로
    돌려줘야 카드가 묶음에 든 항목도 '담김'으로 표시하고, 핸들러가 겹침 등록을
    거를 수 있다."""
    out = {}
    for src, iid in tracker.by_source_prefix(conn, f"meeting:{mid}#").items():
        for part in src.rsplit("#", 1)[1].split(","):
            if part:
                out[part] = iid
    return out


# 액션 아이템 고른 수(메모 화면도 쓴다, `memos.py`) — 라벨의 N 과 단추 잠금(pickmin 미만이면 disabled). 뒤로 가기로
# 돌아오면 브라우저가 체크를 되살리므로 처음과 pageshow 에서 센다. 즉시 실행 함수 — `_UPLOAD_JS` 와 같은 이유.
_PICK_JS = """
<script>
(function(){
  var bar = document.currentScript.previousElementSibling, f = bar && bar.closest('form');
  if (!f) return;
  function upd(){
    var n = f.querySelectorAll('input[name=pick]:checked').length;
    bar.querySelectorAll('[data-pickn]').forEach(function(e){ e.textContent = n; });
    bar.querySelectorAll('[data-pickmin]').forEach(function(b){ b.disabled = n < +b.dataset.pickmin; });
  }
  // 뒤로 가기: 브라우저가 체크를 `</form>` 파싱 때 되살리고 change 를 안 쏴서, form 안에서 도는
  // 이 스크립트의 첫 upd() 는 0건으로 잠근다 — pageshow 에서 다시 센다(#1180 리뷰 실측).
  f.addEventListener('change', upd); window.addEventListener('pageshow', upd); upd();
})();
</script>"""


def _to_issue_card_inner(mid, token):
    items = parse_action_items(read_text(mid, "notes.md") or "")
    if not items:
        # 조용히 빈 카드를 그리면 '액션이 없다'와 '못 읽었다'가 구분되지 않는다.
        return ('<div class="card"><div class="card-head">'
                f'<span class="card-title">{ui.icon("push_pin")} 액션 아이템</span></div>'
                + ui.empty("액션 아이템 섹션이 없다 — 정리 중이거나 형식이 다르다")
                + '</div>')
    conn = tracker.connect()
    try:
        taken = _taken_idx_map(conn, mid)
    finally:
        conn.close()
    # ⏱ 링크의 착지 앵커는 원문 블록 타임스탬프다. 마커의 시각이 블록 줄과 정확히
    # 같지 않아도(정리 세션이 어긋나게 적어도) 그 발화가 시작된 블록(≤ src 최대)에
    # 착지하게 스냅한다 — 죽은 앵커로 아무 데도 못 가는 것보다 낫다.
    block_secs = sorted({t for t, _ in _raw_blocks(read_text(mid, "raw.txt") or "")})

    def src_link(sec):
        if sec is None or not block_secs:
            return ""
        i = bisect.bisect_right(block_secs, sec) - 1
        tgt = block_secs[i] if i >= 0 else block_secs[0]
        return f'<a href="#t{tgt}">{ui.icon("schedule")} {_fmt_ts(sec)} 원문</a>'

    rows, pending = "", 0
    for it in items:
        key = str(it["idx"])
        # 미담김 행은 label 로 감싼다 — 체크박스만 노리게 하면 폰에서 탭 타깃이
        # 너무 작다(2026-08-13 사용자 피드백). 행 안의 <a>(⏱·이슈 링크)는 label
        # 활성화에서 제외되는 interactive content 라 링크 클릭이 체크를 안 건드린다.
        tail = [ui.esc(it["owner"]), "회의록에 완료 표시" if it["done"] else "미완"]
        if key in taken:
            tag, mark = "div", f'<span class="mt-done">{ui.icon("check_circle")}</span>'
            tail.append(f'<a href="{ui.base()}/issues/{taken[key]}">담음 #{taken[key]}</a>')
        else:
            tag, pending = "label", pending + 1
            mark = f'<input type="checkbox" name="pick" value="{it["idx"]}">'
        tail.append(src_link(it["src"]))
        text = ui.esc(it["text"])                  # 두 줄에서 잘린다(web/meetings.css) — 전문은 `title`
        rows += (f'<{tag} class="row mt-act">{mark}<div class="row-main"><div class="row-name" title="{text}">{text}</div>'
                 f'<div class="row-detail">{" · ".join(t for t in tail if t)}</div></div></{tag}>')
    # 처음에는 폰 2개, 그 밖은 4개만 보인다. 감추는 것은 CSS 라 접힌 행의 체크도 폼에 실린다. 펴는 줄의 글은 폭마다 한 벌이다.
    n, more = len(items), ""
    if n > 2:
        more = (f'<details class="mt-more{"" if n > 4 else " mt-pmore"}" data-keep-tab="acts"><summary><span class="mt-mp">{n - 2}개 더</span>'
                + (f'<span class="mt-mw">{n - 4}개 더</span>' if n > 4 else "") + '<span class="mt-mo">접기</span></summary></details>')
    # '한 건으로'는 2건 이상일 때만 — 1건 묶음은 각각 담기와 같아 버튼만 는다.
    # 단추 꼴(docs/console-screens.md 「단추 꼴」): 채운 것은 주 동작 하나. 고른 수를 라벨에 싣고 0건이면
    # 잠근다 — 서버를 다녀와서야 「고른 것이 없다」를 알던 자리다. 잠금은 스크립트가 건다(스크립트가 없으면 종전대로 눌린다).
    one = ('<button type="submit" name="mode" value="one" class="btn sm ghost" '
           'data-pickmin="2">한 건으로 묶어 담기</button>') if pending >= 2 else ""
    btn = ('<div class="btns" data-pickbar>'
           '<button type="submit" name="mode" value="each" class="btn sm" '
           'data-pickmin="1"><span>고른 아이템 담기 (<span data-pickn>0</span>)</span></button>'
           f'{one}</div>{_PICK_JS}<p class="mt-hint">고르면 단추가 켜진다</p>') if pending else ""
    count = f'{n} · 미완 {sum(not it["done"] for it in items)}' + (f" · 담음 {n - pending}" if n > pending else "")
    return (f'<form class="mt-take" action="{ui.base()}/meetings/{mid}/to-issues" method="post">{ui.hidden("token", token)}'
            f'<div class="mt-h"><h2>액션 아이템 — 이슈로 담기</h2> <span>{count}</span></div>'
            f'<div class="card rows mt-acts">{rows}{more}</div>{btn}</form>')


def handle_to_issues(mid, form):
    """선택 항목을 이슈로 — mode=each(기본)는 항목당 1건, mode=one 은 묶어 1건.

    이미 담긴 항목은 두 모드 모두 건너뛴다. 같은 source 문자열끼리는 DB 유니크가
    막지만, 묶음('#0,3')과 단건('#0')은 문자열이 달라 제약이 서로를 못 막는다 —
    그래서 앱에서 taken 을 idx 단위로 펴서 거른다(같은 선택의 동시 제출은 정렬로
    문자열이 같아져 여전히 DB 가 막는다).

    본문에 회의명·일시를 박제하는 이유: 회의록은 🗑 로 지워질 수 있어 출처 링크가
    끊길 수 있다 — 이슈만 봐도 어느 회의 몫인지 알아야 한다. 전문 복사는 안 한다
    (원문은 링크 너머가 SOT, 이슈는 할 일이지 사본이 아니다)."""
    items = {str(i["idx"]): i for i in
             parse_action_items(read_text(mid, "notes.md") or "")}
    mode = (form.get("mode") or ["each"])[0]
    meta = load_meta(mid)
    line = (f'회의록: {meta.get("title", "")} · {meta.get("created", "")}'
            if meta else "")
    # DB 실패를 화면으로 낸다 — 안 잡으면 do_POST blanket 이 500 으로 접어 폰에서
    # 고른 선택이 소리 없이 사라진다(issues.handle_* 과 같은 이유, 리뷰 I3).
    try:
        conn = tracker.connect()
        try:
            taken = _taken_idx_map(conn, mid)
            picks = [p for p in (form.get("pick") or [])
                     if p in items and p not in taken]
            if mode == "one" and len(picks) >= 2:
                picks.sort(key=int)
                base = (_subject_of(mid, meta) or meta.get("title", "")
                        if meta else "").strip() or "회의"
                body = ([line, ""] if line else [])
                for p in picks:
                    it = items[p]
                    owner = f'({it["owner"]}) ' if it["owner"] else ""
                    body.append(f'- {owner}{it["text"]}')
                tracker.create(conn, f"{base} — 액션 {len(picks)}건",
                               body="\n".join(body) + "\n", tags="회의",
                               channel="회의", size="M",
                               source=f'meeting:{mid}#{",".join(picks)}',
                               source_url=f"/meetings/{mid}",
                               # 출처(이슈 #619 A2) — 회의록에서 딴 이슈다.
                               src=("ingest", f"회의록 #{mid}"))
            else:
                for p in picks:
                    it = items[p]
                    body = (line + "\n" if line else "")
                    if it["owner"]:
                        body += f"담당: {it['owner']}\n"
                    tracker.create(conn, it["text"], body=body, tags="회의",
                                   channel="회의", size="S",
                                   source=f"meeting:{mid}#{it['idx']}",
                                   source_url=f"/meetings/{mid}",
                                   src=("ingest", f"회의록 #{mid}"))
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 200, ui.page("회의록", ui.alert(
            "이슈로 담지 못했다", str(e) or e.__class__.__name__,
            "다시 시도해라 — 아무것도 담기지 않았다.")
            + f'<p class="meta"><a href="{ui.base()}/meetings/{ui.esc(str(mid))}">← 회의록으로</a></p>',
            active="/meetings"), None
    return 200, "", f"/meetings/{mid}"


def _head_card(mid, meta, st, token):
    """한 건의 머리 — 제목, 되짚는 데 쓰는 꼬리, 지금 할 일 하나(확인함으로나 재정리). 나머지 동작은 손질에 있다."""
    # 제목은 목록과 같은 규칙이다(#760 G6-27) — 사람용 이름(주제)이 제목이고 파일 이름은 꼬리로 간다. 주제가 비면(정리 중,
    # notes 없는 옛 회의) 파일 이름이 제목이고 꼬리에는 되풀이하지 않는다.
    file, anon = meta.get("title") or "", _attendee_names(mid)[1]
    title = _subject_of(mid, meta) or file
    at = " " + ui.ts((meta.get("reviewed") or {}).get("at", "")) if st["key"] == "done" else ""
    tail = [f'<span class="{st["cls"]}">{st["icon"]} {st["word"]}{at}</span>', f'M{meta["no"]}' if isinstance(meta.get("no"), int) else "",
            ui.ts(meta.get("created")), _kind(meta), ui.esc(file) if file != title else "",
            f'<a href="#spk">익명 화자 {anon}</a>' if anon else "", ui.esc(run_note(meta))]
    act = {"need": ("reviewed", "확인함으로"), "fail": ("rerun", "재정리")}.get(st["key"])
    btn = (f'<form action="{ui.base()}/meetings/{mid}/{act[0]}" method="post">{ui.hidden("token", token)}'
           f'<button type="submit" class="btn sm">{act[1]}</button></form>') if act else ""
    return (f'<header class="card mt-head"><div><h2 class="mt-t">{ui.esc(title)}</h2>'
            f'<p class="mt-tail">{" · ".join(t for t in tail if t)}</p></div>{btn}</header>')


def _tools_card(mid, meta, how, notes, token):
    """「회의록 손질」 — 가끔 쓰는 동작을 접힌 한 줄에 모은다(시안 판단 9·18). 해당 없는 줄은 그리지 않고 삭제는 맨 끝이다.
    펴고 접은 것은 탭이 기억한다(`data-keep-tab`) — 정리 중의 30초 갱신과 폼을 낸 뒤에도 편 채다. 안쪽 줄을 편 동안은
    그 갱신이 쉰다(`web/meetings.js`)."""
    def form(act, icon, label, mode="", cls="", more=""):
        return (f'<form class="mt-tool{cls}" action="{ui.base()}/meetings/{mid}/{act}" method="post"{more}>{ui.hidden("token", token)}'
                f'{ui.hidden("mode", mode) if mode else ""}<button type="submit">{icon} <span>{label}</span></button></form>')

    rows = [_speakers_card(mid, token), _terms_card(mid, token),
            # 보낼 정리본이 있을 때만 — 빈 회의록을 팀에 쏘는 실수를 UI 에서 막는다
            share.render_card(mid, meta, _attendee_names(mid)[0], token) if notes else "",
            form("rerun", ui.icon("restart_alt"), "재정리"),
            # 이슈로 확인한 것은 못 푼다 — 담긴 이슈가 증거라 마킹만 걷어낼 수 없다
            form("reviewed", ui.icon("visibility"), "확인 해제", mode="clear") if how == "manual" else "",
            form("delete", ui.icon("delete"), "회의록 삭제", cls=" mt-del",
                 more=" onsubmit=\"return confirm('이 회의록을 삭제할까요? 되돌릴 수 없습니다')\"")]
    return ('<details class="card mt-tools" id="tools" data-keep-tab="tools"><summary>회의록 손질</summary>'
            f'{"".join(rows)}</details>')


def render_detail_page(mid, token):
    """회의록 한 건(이슈 #2310 판 3, 시안 판단 9·16~19) — 머리, 실패 안내, 요약과 액션 아이템, 손질, 원문 차례다."""
    meta = load_meta(mid)
    if meta is None:
        return 404, ui.page("회의록", ui.empty("없는 회의록이다"), active="/meetings")
    failed = meta.get("status") != "완료" and run_failed(meta, _live_run_labels())
    how = _reviewed_how(mid, meta, _extracted_mids())
    notes = read_text(mid, "notes.md")
    has_notes = bool(notes and notes.strip())
    script = f"<script>{JS}</script>"              # 요약 바로 뒤에 서야 긴 요약이 펼쳐진 채 한 번 그려지지 않는다
    if has_notes:
        main = (f'<div class="mt-two"><div class="card mt-sum" data-mt-sum>{md_html(notes)}'
                f'<button type="button" class="mt-rest" hidden>요약 나머지 읽기</button></div>{script}{_to_issue_card(mid, token)}</div>')
    else:
        main = ("" if failed else f'<div class="card">{ui.empty("정리 중 — 완료되면 폰 알림이 온다")}</div>') + script
    if failed:
        main = fail_card(meta) + main
    raw = read_text(mid, "raw.txt") or ""
    attributed = _attributed_raw_html(mid)
    origin = " · ".join(f"{k} {ui.esc(v)}" for k, v in (("출처", source_word(meta)), ("인코딩", meta.get("orig_encoding"))) if v)
    # 카드 전체가 접이라 details.card 관용구다(#760 G6-9) — 맨 summary 는 터치에서
    # 글이 44px 상자 위에 붙고, 표식도 이 화면군의 다른 접이와 달랐다.
    raw_html = (f'<details class="card mt-raw"><summary>원문 보기{" — 화자 매칭" if attributed else ""} ({len(raw):,}자)</summary>'
                + (f'<p class="meta">{origin}</p>' if origin else "")
                + f'<div class="q">{attributed or _plain_raw_html(raw)}</div></details>')
    # 자동 갱신은 '타이핑할 폼이 없는' 초기 처리(=notes 없음)에만 건다. 재정리
    # 중엔 notes 와 함께 공유·화자·용어 폼이 떠 있어 30초 갱신이 입력 중인
    # 텍스트를 날린다(리뷰 I2) — 그때는 수동 새로고침으로 결과를 본다.
    refreshing = meta.get("status") != "완료" and not notes and not failed
    return 200, ui.page("회의록",
                        f"<style>{CSS}</style>" + _head_card(mid, meta, _state(meta, how, failed), token) + main
                        + _tools_card(mid, meta, how, has_notes, token) + raw_html,
                        active="/meetings",
                        refresh=30 if refreshing else None,
                        subtitle="30초 갱신" if refreshing else "")

"""「업데이트」 화면 `/update` — 이 관제소의 버전·최신 버전·업데이트 기록(이슈 #20310 작업 나, 설계서 `specs/2026-12-11-20253-pan4-update.md`).

읽기와 판정은 `updateinfo` 가 한다. 이 모듈은 그 값을 HTML 로 옮기고, 화면이 따로 재는 것(팀 서버 줄·세션 플러그인 줄·(A)의 공개 발행 축
나눔·배포 락)만 더 읽는다. **망에 닿는 곳은 화면을 열 때의 `updateinfo.cached_or_check(10분)` 하나**다 — (B) 공개 설치에서 마지막 확인이
10분 넘었을 때만 fetch 한다. 「업데이트 확인」(`POST /update/check`)은 (B) `updateinfo.check_now()`, (A)·모름은 다시 읽기다(`handle_check`).

화면 판단 번호는 시안 `specs/2026-12-11-20253-pan4-mockups/decisions.md`(판단 1~65·69~80)다.

「지금 업데이트」(이슈 #20311, 판단 7~12·33·58~65): 들어올 것이 있고 아무 업데이트도 돌지 않으며(`_can_update`) 실행 전 검사
(`updaterun.precheck`)가 빈 글일 때 주 단추가 선다. 단추는 `/confirm?name=update-now` 링크이고(자바스크립트 없이·키보드), 스크립트가
돌면 같은 내용(`confirm_parts` — 목표·들어오는 것·하는 일·세 줄·접힌 「명령 보기」)의 확인 창(데스크톱 `<dialog>`, 폰 아래 시트)을 연다.
창의 주 단추가 곧 hard op 확인 폼이다(서버가 넣은 토큰·`confirm=1` 을 `/op` 로, 판단 59). 콘솔이 돌릴 수 없는 자리(systemd 사용자
유닛 없음·공개 클론 고정·자리 모름 — 검사가 까닭을 낸다)에는 명령과 「명령 복사」(시안 B4)가 서고 꼬리 첫 줄이 까닭을 말한다.

**팀 갈래**(이슈 #20574, `st["channel"] == "team"`)의 머리·버전 표의 「팀 버전」 줄·「업데이트 기준」·확인 창의 「하는 일」은 `update_team` 이 짓고
여기는 뼈대에 끼운다. 어느 장면인지는 `updateinfo.team_case` 하나가 정한다. 시안과 결정 번호는
`specs/2026-12-20-team-install-20569-mockups/update/decisions.md` 다(아래 「결정 n」). 「업데이트 기준」은 공개 설치 둘에, 실패 단계마다의 글(결정 23),
90초 화면(결정 24), 다섯 줄(결정 30), 확인 창의 네 줄은 작성자 관제소까지 모두에 선다.

머리 차례: 진행 중(이 화면의 실행 기록이 돈다 → 「업데이트 중 — n/4 <단계>」·단계 목록·3단계 띠, 또는 머지 뒤 자동 배포) > 실패 >
막힘 > 서버보다 뒤 > 확인 못 함 > 들어올 것 있음 > 최신. **실패**는 마지막 실행 기록이 실패이고 그 뒤 다른 배포가 버전을 바꾸지
않은 동안 선다(`_fail_shown` — (A) 배포 표 시각이 기록의 끝보다 뒤거나, 「그대로다」였는데 지금 버전이 기록의 출발 버전과 다르면 걷는다).
**성공 꼬리** 「방금 업데이트했다 · 이슈 n건 들어옴」(확인 창 뒤 새 발행을 받았으면 「받은 버전은 확인 창의 r<a> 보다 새 r<b>」가 끼인다, 이슈 #20428)은 마지막 기록이 끝남이고 지금 버전이 그 목표이며 머리가 최신일 동안이다(판단 33).
커밋이 달라 받기에서 멈춘 실패(`cause` 가 `mismatch`)는 실패 머리 대신 팀 갈래의 커밋 다름 장면으로 간다(다시 시도해도 같다).
진행 글귀는 서버 한 곳(`RUN_*`·`STUCK_*`)에 두고 화면이 `data-up-runk` JSON 으로 받아 같은 글로 고쳐 쓴다(`web/update.js`) — 다시 켜는
중에 90초 넘게 답이 없을 때의 글과 명령도 함께 실어 둔다. 콘솔이 꺼지면 물을 곳이 없다.

손잡이: 기록 뿌리 `data-up-log`, 묶음 `details[data-up-g]`, 줄 `.up-row`(`data-i` 이슈 번호 · `data-shas` 머지 sha 앞 8자들),
판정 재료 `<script type="application/json" data-up-verdict>`(`{"i": {번호: html}, "s": {sha8: html}}`), 빈 거르기 줄 `[data-up-miss]`.

**저절로 깔기 한 줄과 「설치 기록」**(이슈 #20877, 시안 `specs/2026-12-31-auto-update-20877-mockups/index.html`). 한 줄의 글·아이콘·색은
`autoupdate.line` 이 정하고(공개 설치만) 머리 아래에 「설정」 링크와 함께 선다. 도는 중에는 없다. 「설치 기록」은 `updaterun.history()` 를
그대로 그리고 버전 표(공개 설치면 「업데이트 기준」) 아래, 업데이트 기록 위에 선다. 기록이 없으면 절이 없다.
스크립트는 `web/update.js`, 꼴은 `web/update.css` 다.
"""
import datetime as _dt
import json
import os
import shlex
import sys
import time

import autoupdate
import config
import update_team
import updateinfo
import updaterun
import ui

PATH = "/update"
SETTINGS_PATH = "/settings#sec-g-update"     # 설정 화면의 「업데이트」 카드 — 저절로 깔기 세 칸
CHECK_PATH = "/update/check"
TITLE = "업데이트"
HISTORY_MERGES = 1000        # (A) 기록에 싣는 최근 머지 수 상한 — 화면 한 장의 크기 막이(코드 상수)
ROWS_SHOWN = 5               # 묶음 안 처음 보이는 줄 수, 그 뒤는 「n건 더」(판단 20, 결정 30)

# 상태 갈래(시안 2절) → (아이콘, 색 표지). 「확인 못 함」은 cloud_off 이고 색은 warn 이다. 팀의 새 버전은 단추와 같은 그림(결정 27),
# 이 관제소가 팀보다 앞서면 할 일이 없어 회색이다(결정 11).
STATE = {"ok": ("check_circle", "up-k-ok"), "warn": ("hourglass_top", "up-k-warn"), "off": ("cloud_off", "up-k-warn"),
         "bad": ("report_problem", "up-k-bad"), "run": ("progress_activity", "up-k-run"),
         "go": ("deployed_code_update", "up-k-warn"), "wait": ("pause_circle", "up-k-wait")}
# 폰 떠 있는 메뉴 「이 화면」 칸(`ui.page(acts=…)`, 판단 25) — 본문의 `[data-pact]` 를 대신 누른다. 명령 복사 칸은 명령이 설 때만 싣는다.
ACT_CHECK = ("check", "업데이트 확인", "update", "up-check")
ACT_COPY = ("copy", "명령 복사", "content_copy", "up-copy")
ACT_FIND = ("find", "기록 필터", "filter_list", "up-find")
ACT_GO = ("go", "지금 업데이트", "deployed_code_update", "up-go")       # 단추가 설 때만(판단 8)
ACT_RETRY = ("go", "다시 시도", "deployed_code_update", "up-go")         # 실패 뒤(판단 12) — 같은 확인 길
ACT_LOG = ("log", "실행 로그 보기", "receipt_long", "up-log")

TARGET_WHY = "다시 잰 버전이 목표와 다르다"      # `updaterun.judge` 의 글 — 화면이 두 번호를 붙인다
MISMATCH = "mismatch"        # 실행 기록의 `cause` 이자 `team_case` 의 장면 이름 — 공개 저장소의 커밋이 팀 서버가 말한 것과 다르다

# 「지금 업데이트」 진행 글귀(판단 11·12·33) — 서버가 그리고, 화면 스크립트는 `data-up-runk` 로 같은 글을 받아 고쳐 쓴다
GO_PATH = "/confirm?name=update-now"
RUN_H = "업데이트 중 — {n}/4 {s}"
RUN_AGO = "{s}초 지남"
RUN_TAIL = "다 되면 관제소가 다시 켜지고 이 화면을 새로 읽는다"
RUN_BAND = "관제소가 다시 켜지는 중 — 연결을 기다린다"
RUN_KEEPS = "이 화면을 닫아도 계속된다 · 중간에 멈출 수는 없다"
RUN_POLL_MS = 2000           # 실행 기록을 묻는 간격(설계서 5.1 의 6)
# 다시 켜는 중에 답이 없는 채 이만큼 지나면 화면이 아래 글과 손 명령으로 바뀐다(결정 24) — `bin/install` 이 기다리는 시간과 같다
STUCK_S = 90
STUCK_H = "관제소가 아직 켜지지 않았다 — 3/4 다시 켜기"

# 자리 이름 풀이(판단 43) — 툴팁과 접힌 「낱말 풀이」가 같은 글을 쓴다
DEF = {
    "이 관제소": "지금 이 머신에서 도는 관제소의 버전",
    "main": "작업 레포 main 의 마지막 머지 — 배포하면 이 관제소가 여기까지 온다",
    "공개 발행": "공개 저장소에 올린 버전. 팀원과 공개 설치는 이것을 받는다",
    "최신 발행": "공개 저장소에 올라온 가장 새 버전",
    "팀 버전": "팀 서버가 팀원에게 정해 준 버전. 보통 팀 서버와 같고, 관리자가 먼저 열면 더 새것일 수 있다. 팀에 든 관제소는 이 버전까지만 받는다",
    "팀 서버": "팀 이슈를 드는 서버의 버전. 이 관제소가 서버보다 뒤면 팀 이슈가 멈출 수 있다",
    "세션 플러그인": "세션이 읽는 관제소 규칙 묶음. 업데이트 뒤 새로 뜨는 세션부터 실린다",
}

BASIS_DEF = ("<dt>업데이트 기준</dt><dd>무엇을 최신으로 보나. 팀에 들었으면 팀 버전, 혼자 쓰면 공개 저장소의 최신 발행이다. 파일은 둘 다 공개 "
             "저장소에서 받는다</dd><dt>발행</dt><dd>공개 저장소에 올린 버전 하나. r97 은 97번째 발행이다</dd>")


# ── 작은 조각 ────────────────────────────────────────────────────────────

_hm = update_team.hm


def _pill(kind, text, tip=""):
    ic, cls = STATE[kind]
    t = f' title="{ui.esc(tip)}"' if tip else ""
    return f'<span class="up-pill {cls}"{t}>{ui.icon(ic)}{ui.esc(text)}</span>'


def _summary(text):
    """접힌 묶음의 머리 — 여닫힘 화살표와 글."""
    return (f'<summary><span class="up-ex">{ui.icon("expand_more")}</span><span class="up-ex1">{ui.icon("expand_less")}</span>{text}</summary>')


def _in_pill():
    return _pill("ok", "들어옴", "이 관제소에 들어와 있다")


def _out_pill(kind):
    return (_pill("warn", "배포 전", "머지됐고 이 관제소에는 아직 없다") if kind == updateinfo.AUTHOR
            else _pill("warn", "설치 전", "발행됐고 이 관제소에는 아직 없다"))


def _part_pill():
    return _pill("warn", "일부 들어옴", "이 이슈의 머지 가운데 일부만 들어와 있다")


def _out_word(kind):
    return "배포 전" if kind == updateinfo.AUTHOR else "설치 전"


def _pans_txt(merges):
    """머지 묶음 → 「판 1·2」(판 없는 머지뿐이면 「머지 n건」)."""
    pans = sorted({m.get("pan") or 0 for m in merges} - {0})
    return f"판 {'·'.join(str(p) for p in pans)}" if pans else f"머지 {len(merges)}건"


def _lead(ids):
    """이슈 번호들 → 「#a #b #c 외 n건」(판단 41)."""
    ids = list(ids)
    head = " ".join(f"#{i}" for i in ids[:3])
    return head + (f" 외 {len(ids) - 3}건" if len(ids) > 3 else "")


# ── 더 읽는 것(화면 몫) ──────────────────────────────────────────────────

def _claude_dir():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def plugin_info(dst):
    """세션 플러그인 줄(판단 31·53) — 설치 목록 파일(`installed_plugins.json`)의 `watchdog@watchdog` 판과 배포 사본 플러그인 파일 판.
    `claude plugin list` 는 부르지 않는다. `{"have": 설치된 판|"", "at": 설치 시각|"", "want": 이 버전의 판|""}`."""
    have, at, want = "", "", ""
    try:
        with open(os.path.join(_claude_dir(), "plugins", "installed_plugins.json"), encoding="utf-8") as f:
            rows = (json.load(f).get("plugins") or {}).get("watchdog@watchdog") or []
        row = next((r for r in rows if isinstance(r, dict) and r.get("scope") == "user"), None) or (rows[0] if rows else None)
        if isinstance(row, dict):
            have = str(row.get("version") or "")
            at = str(row.get("lastUpdated") or row.get("installedAt") or "")
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    if dst:
        try:
            with open(os.path.join(dst, "claude-plugin", ".claude-plugin", "plugin.json"), encoding="utf-8") as f:
                want = str(json.load(f).get("version") or "")
        except (OSError, ValueError, AttributeError):
            pass
    return {"have": have, "at": at, "want": want}


def _deploying():
    """배포 락이 잡혀 있나(판단 35·63·64 — 배포 락 읽기 전용 시험). 머지 뒤 자동 배포·손 배포·「지금 업데이트」 실행기가 모두 이 락을
    쥔다 — 어느 것인지는 실행 기록이 가른다(`_run_state`). 못 재면 거짓."""
    try:
        import merge_worker
        return bool(merge_worker.deploy_running())
    except Exception:  # noqa: BLE001
        return False


def _run_state(held):
    """(마지막 실행 기록|None, 도는 중인가) — 「지금 업데이트」의 기록(`updaterun`). 못 읽으면 (None, False)."""
    try:
        rec = updaterun.settled(updaterun.latest(), lock_held=held)
        return rec, (updaterun.running(rec, lock_held=held) if rec else False)
    except Exception:  # noqa: BLE001
        return None, False


def _precheck():
    """op `update-now` 의 실행 전 검사 — 빈 글이면 콘솔이 돌릴 수 있다. 검사가 던지면 그 까닭(단추를 세우지 않는다)."""
    try:
        return updaterun.precheck()
    except Exception as e:  # noqa: BLE001
        return f"실행 전 검사 실패: {e}"


def _pinned():
    """(B) 공개 클론이 발행 태그에 고정돼 있으면 그 태그(「r<n>」·「떨어진 HEAD」), 아니면 ""."""
    try:
        src = updateinfo.install_src()
        return updaterun.public_pinned(src) if src and os.path.isdir(src) else ""
    except Exception:  # noqa: BLE001
        return ""


def _now():
    return _dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _left(conn):
    """팀을 떠난 관제소인가 — 떠나면 서버를 더 안 불러 팀 연결 상태가 멎는다(`teamver.band` 와 같은 판정)."""
    try:
        import tracker
        return tracker.setting_get(conn, "team.state") == "left"
    except Exception:  # noqa: BLE001
        return False


def _last_took(kind):
    """「지난번에는 n초 걸렸다」(결정 22) — 이 관제소에서 마지막으로 끝난 실행 기록의 시작부터 끝까지. 없거나 못 읽으면 ""(재지 않은 수를
    적지 않는다)."""
    try:
        for run_id in reversed(updaterun._ids()):
            rec = updaterun.read(run_id)
            if rec and rec.get("state") == updaterun.DONE and rec.get("kind") == kind:
                a, b = (_dt.datetime.fromisoformat(rec[k]) for k in ("started", "ended"))
                n = round((b - a).total_seconds())
                m, sec = divmod(n, 60)
                span = f"{m}분 {sec}초" if m and sec else f"{m}분" if m else f"{sec}초"
                return f"지난번에는 {span} 걸렸다" if n > 0 else ""
    except Exception:  # noqa: BLE001
        pass
    return ""


def _team_state(conn):
    try:
        import teamver
        return teamver.state(conn)
    except Exception:  # noqa: BLE001
        return {}


def _publish_split(st, hist):
    """(A) 공개 발행 축(판단 38) — 마지막 공개 발행의 원본 sha 로 기록의 머지 sha 를 가른다. `{"rel", "date", "split": (실림, 아직)|None}`."""
    pub = st.get("publish") or {}
    out = {"rel": pub.get("latest"), "date": pub.get("date") or "", "split": None}
    if out["rel"] is None or not hist:
        return out
    src = (updateinfo.tag_table(updateinfo.publish_dir()).get(out["rel"]) or {}).get("source") or ""
    repo = updateinfo.repo_path()
    full = updateinfo.full_sha(repo, src) if src else ""
    if not full:
        return out
    shas = [m["sha"] for g in hist["groups"] for ln in g["rows"] for m in ln["merges"]]
    import deploymark
    out["split"] = deploymark.deployed_split(repo, full, shas)
    return out


def _or(fn, empty):
    """곁들이는 재료(저절로 깔기 한 줄·설치 기록) 하나 — 못 읽으면 `empty` 다. 그것 때문에 화면 한 장이 지지 않는다."""
    try:
        return fn()
    except Exception as e:  # noqa: BLE001
        print(f"[update] 곁들이는 재료를 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
        return empty


def collect(conn):
    """화면 한 장의 재료 — 망에는 `cached_or_check` 만 닿는다."""
    updateinfo.cached_or_check(updateinfo.SCREEN_REASK_S)
    st = updateinfo.status(conn)
    v = {"st": st, "hist": None, "team": _team_state(conn) if st["team_url"] and not _left(conn) else None,
         "plugin": plugin_info(st["deploy_dir"]), "deploying": False, "main_at": "", "pub": None,
         "now": _now(), "cmd": "", "case": "", "base": "", "stopped": False, "stay": False, "took": _last_took(st["branch"]),
         "run": None, "running": False, "held": False, "fail": False, "just": False, "why": "", "pin": "", "go": False}
    if st["branch"] == updateinfo.AUTHOR:
        v["hist"] = updateinfo.history_author(conn, limit=HISTORY_MERGES)
        if st["latest"]:
            v["main_at"] = updateinfo.commit_at(updateinfo.repo_path(), st["latest"]["sha"])
        v["pub"] = _publish_split(st, v["hist"])
    elif st["branch"] == updateinfo.PUBLIC:
        v["hist"] = updateinfo.history_public(conn)
    v["held"] = _deploying()
    v["run"], v["running"] = _run_state(v["held"])
    # 머지 뒤 자동 배포 = 락이 잡혀 있고 이 화면의 실행 기록이 돌지 않는다(판단 64) — 작성자 관제소에서만 머리에 선다
    v["deploying"] = st["branch"] == updateinfo.AUTHOR and v["held"] and not v["running"]
    v["fail"] = _fail_shown(v)
    v["just"] = _just_done(v)
    v["case"], v["base"] = update_team.case(st, (v["team"] or {}).get("state") or ""), update_team.case(st)
    v["stopped"] = _stopped_by_mismatch(v)
    if _can_update(v) and not _busy(v):
        v["why"] = _precheck()
        if v["why"] and st["branch"] == updateinfo.PUBLIC and not update_team.follows_team(st):
            v["pin"] = _pinned()
        v["go"] = not v["why"]
        v["stay"] = bool(v["why"]) and v["base"] in update_team.STOPPED
    _draw_running_version(v)
    v["cmd"] = command(v)
    v["auto"] = _or(lambda: autoupdate.line(conn, st), None)
    v["runs"] = _or(updaterun.history, [])
    return v


# ── 판정(화면 몫) ───────────────────────────────────────────────────────

def _busy(v):
    """업데이트·배포가 도는 중 — 「지금 업데이트」도 명령도 서지 않는다(판단 8·63)."""
    return bool(v.get("running") or v.get("held") or v.get("deploying"))


def _later(a, b):
    """ISO 시각 `a` 가 `b` 보다 뒤인가 — 못 읽으면 거짓."""
    try:
        da, db = _dt.datetime.fromisoformat(a), _dt.datetime.fromisoformat(b)
    except (TypeError, ValueError):
        return False
    da = da if da.tzinfo else da.astimezone()
    db = db if db.tzinfo else db.astimezone()
    return da > db


def _now_ver(v):
    """지금 도는 버전의 전체 값 — (A) 배포 sha, (B) 발행 번호. 모르면 None."""
    cur = v["st"].get("current") or {}
    return cur.get("sha") if v["st"]["branch"] == updateinfo.AUTHOR else cur.get("number")


def _rec_of_here(v):
    rec = v.get("run")
    return rec if rec and not v.get("running") and rec.get("kind") == v["st"]["branch"] else None


def _fail_shown(v):
    """실패 머리를 세우나(판단 12) — 마지막 실행 기록이 실패이고, 그 뒤 다른 배포가 버전을 바꾸지 않았다.
    (A) 배포 표 시각이 기록의 끝보다 뒤면 그 뒤 배포(머지 뒤 자동 배포·손 배포)가 끝난 것이라 걷는다. 「그대로다」였던 실패는 지금 버전이
    기록의 출발 버전과 다르면 걷는다. 「중간에 멈췄다」는 지금 버전이 바뀌어 보여도 남긴다 — 틀린 안심을 주지 않는다(판단 61).
    저절로 띄운 것이 배포 락에 밀린 기록은 실패가 아니다(이슈 #20877) — 사람이 누른 것은 누른 사람이 답을 보게 그대로 세운다."""
    rec = _rec_of_here(v)
    if not rec or rec.get("state") != updaterun.FAILED or rec.get("cause") == MISMATCH:
        return False
    if rec.get("by") == updaterun.AUTO and rec.get("cause") == updaterun.LOCK:
        return False
    cur = v["st"].get("current") or {}
    if v["st"]["branch"] == updateinfo.AUTHOR and _later(cur.get("at"), rec.get("ended")):
        return False
    frm, now = rec.get("from_full"), _now_ver(v)
    if rec.get("still") == updaterun.STILL_SAME and frm not in (None, "") and now is not None and now != frm:
        return False
    return True


def _stopped_by_mismatch(v):
    """마지막 업데이트가 커밋이 달라 받기에서 멈췄고 지금도 다른가 — 커밋 다름 장면의 둘째 줄 앞에 그 말을 붙인다(4절 답 20)."""
    rec = _rec_of_here(v)
    return bool(rec and rec.get("state") == updaterun.FAILED and rec.get("cause") == MISMATCH and v["base"] == MISMATCH
                and rec.get("from_full") == _now_ver(v))


def _draw_running_version(v):
    """받기·설치 단계에서는 콘솔이 아직 출발 버전으로 도는데 사본의 `release.json` 은 벌써 새 번호일 수 있다 — 「이 관제소」를 실행 기록의
    출발 버전으로 그린다(decisions.md 9절). 다시 켜기부터는 새로 읽은 번호가 맞고, 실행기가 끝을 못 적고 멈춘 기록은 머신이 다시 켜졌을
    수 있어 고치지 않는다."""
    st, rec = v["st"], v.get("run") or {}
    frm, cur = rec.get("from_full"), st.get("current") or {}
    half = v["fail"] and _step(rec) == 2 and rec.get("still") == updaterun.STILL_PARTIAL and rec.get("why") != updaterun.DEAD_WHY
    if not (st["branch"] == updateinfo.PUBLIC and (half or (v["running"] and _step(rec) <= 2)) and isinstance(frm, int)
            and cur.get("number") is not None and frm < cur["number"]):
        return
    hist = v["hist"] or {"groups": []}
    was = next((g for g in hist["groups"] if g["rel"] == frm), {})
    lat = (st.get("latest") or {}).get("number")
    v["st"] = {**st, "current": {**cur, "number": frm, "published": was.get("published") or ""},
               "newer": st["newer"] or (lat is not None and lat > frm)}
    v["hist"] = {**hist, "current": frm, "groups": [
        {**g, "installed": g["rel"] <= frm, "current": g["rel"] == frm, "ahead": bool(g.get("ahead")) and g["rel"] <= frm}
        for g in hist["groups"]]}
    v["base"] = update_team.case(v["st"])


def _just_done(v):
    """성공 꼬리(판단 33) — 마지막 실행 기록이 끝남이고 지금 버전이 그 목표다(목표를 몰랐으면 끝남이면 된다)."""
    rec = _rec_of_here(v)
    if not rec or rec.get("state") != updaterun.DONE:
        return False
    to = rec.get("to_full")
    return to in (None, "") or _now_ver(v) == to


def _can_update(v):
    """판단 8 — 들어올 것이 있고 아무 업데이트도 돌지 않을 때(「지금 업데이트」가 설 자리). 실패 뒤에는 「다시 시도」로 선다."""
    st = v["st"]
    if v.get("running") or v["deploying"]:
        return False
    if v.get("fail"):
        return True
    if st["branch"] == updateinfo.AUTHOR:
        cur, pend = st["current"], st["pending"] or {}
        if not cur:
            return False
        return bool(pend.get("merges")) or bool(cur.get("pending_mark"))
    if st["branch"] == updateinfo.PUBLIC:
        return bool(st["newer"])
    return False


def command_text(v):
    """이 관제소를 올리는 명령 한 줄 — (A) 머지 저장소 메인 체크아웃의 배포 명령, 팀 갈래는 공개 클론의 `bin/install --update`
    (그 명령이 팀 서버에 묻고 견주고 받는다), (B) 공개 클론의 받기 + `bin/install --update`
    (고정된 클론이면 main 으로 돌아가는 것부터 — 고정은 말없이 풀지 않는다, 설계서 5.1 의 4 표). 확인 창 「명령 보기」와 시안 B4 가 쓴다."""
    if v["st"]["branch"] == updateinfo.AUTHOR:
        repo = updateinfo.repo_path()
        where = shlex.quote(repo) if repo else "<작업 레포 메인 체크아웃>"
        return f"cd {where} && bin/deploy-console"
    src = updateinfo.install_src()
    where = shlex.quote(src) if src else "<공개 클론>"
    if update_team.follows_team(v["st"]):
        return f"cd {where} && bin/install --update"
    unpin = "git checkout main && " if v.get("pin") else ""
    return f"cd {where} && {unpin}git pull --ff-only && bin/install --update"


def command(v):
    """「지금 업데이트」 대신 서는 명령(시안 B4) — 설 자리인데(판단 8) 콘솔이 돌릴 수 없을 때(실행 전 검사의 까닭이 있다). 아니면 "".
    팀 갈래에서 손 명령도 같은 까닭으로 멈출 때(`stay`)는 명령도 세우지 않는다."""
    if v.get("stay") or not (_can_update(v) and not _busy(v) and v.get("why")):
        return ""
    return command_text(v)


def _lines(v):
    return [ln for g in (v["hist"] or {}).get("groups", ()) for ln in g["rows"]]


def _last_in_author(v):
    best = None
    for ln in _lines(v):
        for m in ln["merges"]:
            if m["state"] == "in" and (best is None or m["q"] > best[1]["q"]):
                best = (ln, m)
    return best


def _public_groups(v):
    return (v["hist"] or {}).get("groups") or []


def _last_in_public(v):
    for g in _public_groups(v):
        if g["installed"] and g["merges"]:
            m = max(g["merges"], key=lambda x: x.get("at") or "")
            return m
    return None


def _newer_public(v):
    cur = v["st"]["current"]["number"] if v["st"]["current"] else None
    gs = [g for g in _public_groups(v) if cur is not None and g["rel"] > cur]
    k = max(g["rel"] for g in gs) - cur if gs else 0    # 기록은 최근 30 발행만 든다 — 더 뒤면 번호로 세고 이슈 수는 말하지 않는다
    known = len(gs) == k and all(g["notes"] for g in gs)
    issues = {m["issue"] for g in gs for m in (g["merges"] or ())}
    return k, (len(issues) if known else None)


def _team_server(v):
    """팀 서버 줄 재료 — `(번호|None, 상태)`. 팀에 안 붙었으면 None."""
    if v["team"] is None:
        return None
    import teamver
    s = teamver.parse((v["team"] or {}).get("server") or "")
    return (s[1] if s else None), (v["team"] or {}).get("state") or ""


def _step(rec):
    try:
        return min(max(int(rec.get("step") or 1), 1), len(updaterun.STEPS))
    except (TypeError, ValueError):
        return 1


def _elapsed(rec, now=None):
    a = updateinfo._age_s(rec.get("started", ""), now)
    return max(0, int(a)) if a != float("inf") else 0


def run_title(step):
    return RUN_H.format(n=step, s=updaterun.STEPS[step - 1])


def _why_text(v, rec):
    """실패 까닭 한 줄(decisions.md 3절 「까닭 글」) — 아는 오류는 사람 말로, 그 밖은 오류의 마지막 줄 그대로 200자까지."""
    why = (rec.get("why") or "").strip()
    if not why:
        return ""
    if "no space left" in why.lower():
        return "디스크가 가득 찼다 — 자리를 비운다"
    if "200 으로 답하지 않는다" in why:                       # `bin/install` 8단계의 글
        return "관제소가 90초 안에 답하지 않았다"
    if _step(rec) == 1 and v["st"]["branch"] == updateinfo.PUBLIC:
        import teamtake
        return teamtake._git_why(why)
    return why[:200]


def _fail_head(v):
    """실패 꼴(판단 12·61, 결정 23) — 멈춘 단계, 까닭, 그리고 단계마다 남는 것: 지금 도는 버전과 다시 눌러도 되는지."""
    rec, st = v["run"], v["st"]
    cur, step, why = st.get("current") or {}, _step(rec), _why_text(v, rec)
    author = st["branch"] == updateinfo.AUTHOR
    frm = rec.get("from") or "모름"
    if author:
        frm, to = f"main {frm}", f"main {rec.get('to') or '모름'}"
        ver = f"main {cur['short']}" if cur.get("short") else frm
    else:
        to = rec.get("to") or "모름"
        ver = f"r{cur['number']}" if cur.get("number") is not None else frm
    if why == TARGET_WHY:
        why += f" — 목표 {to}, 지금 {ver}"
    again = "다시 시도는 받기부터 다시 돈다"
    if rec.get("still") == updaterun.STILL_SAME:
        left = ("바뀐 것이 없다. " if step <= 2 else "") + f"도는 버전은 {ver} 그대로다 · {again}"
    elif rec.get("why") == updaterun.DEAD_WHY or step == 4:
        left = "설치가 중간에 멈췄다 — 사본 일부가 바뀌었을 수 있다. 다시 시도하면 처음부터 맞춘다"
    elif step == 1:
        left = "이번에 바뀐 것은 없다. 앞서 설치가 중간에 멈췄을 수 있으니 다시 시도하면 처음부터 맞춘다"
    elif step == 2:
        left = f"아직 다시 켜지 않아 {frm} 로 돌고 있지만 파일 일부가 바뀌었을 수 있다 · 까닭을 고치고 다시 시도하면 처음부터 맞춘다"
    elif rec.get("to_full") not in (None, "") and _now_ver(v) == rec["to_full"]:
        left = f"그 뒤에 켜져 지금은 {ver} 로 돈다. 설치를 끝까지 마치지 못했으니 다시 시도하면 처음부터 맞춘다"
    else:
        left = "설치가 중간에 멈췄다 — 사본 일부가 바뀌었을 수 있다. 다시 시도하면 처음부터 맞춘다"
    return {"k": "bad", "h": f"업데이트 실패 — {updaterun.STEPS[step - 1]} 단계에서 멈췄다",
            "p": [f"까닭: {why}" if why else "까닭은 실행 로그에 있다", left,
                  update_team.stay_line(v) if v.get("stay") else ""]}


def head_state(v):
    """머리 상태 한 줄 `{"k": STATE 열쇠, "h": 한 문장, "p": [꼬리 줄]}` — 먼저 서는 차례: 진행 중 > 실패 > 막힘 > 서버보다 뒤 > 확인 못 함 >
    들어올 것 있음 > 최신(시안 2절). 꼬리 끝 줄의 폰 꼬리 「당기면 다시 확인」은 그리기가 붙인다.

    「지금 업데이트」 몫(이슈 #20311): 도는 실행 기록이 맨 앞, 실패가 그 다음(머지 뒤 자동 배포는 갈래 안에서 먼저 선다). 최신 꼴의 꼬리
    첫 줄은 방금 끝난 업데이트가 있으면 「방금 업데이트했다 · 이슈 n건 들어옴」이고(판단 33), 콘솔이 돌릴 수 없어 명령이 서면 꼬리 첫
    줄이 그 까닭이다."""
    if v.get("running") and v.get("run"):
        rec = v["run"]
        keeps = [" · ".join(x for x in (v["took"], RUN_KEEPS) if x)] if update_team.follows_team(v["st"]) else []
        return {"k": "run", "h": run_title(_step(rec)), "p": [RUN_AGO.format(s=_elapsed(rec)), *keeps, RUN_TAIL]}
    if v.get("fail") and not v["deploying"]:
        s = _fail_head(v)
    else:
        s = _base_head(v)
    if v.get("just") and s["k"] == "ok":
        rec = v["run"] or {}
        n, plan = rec.get("issues"), rec.get("planned")
        moved = f" · 받은 버전은 확인 창의 {plan} 보다 새 {rec.get('to')}" if plan and plan != rec.get("to") else ""   # 이슈 #20428
        s["p"] = ["방금 업데이트했다" + moved + (f" · 이슈 {n}건 들어옴" if isinstance(n, int) else "")] + s["p"][1:]
    team = update_team.follows_team(v["st"])
    if v.get("cmd") and v.get("why") and (v["fail"] or not team):      # 팀 갈래의 까닭은 「누르면 …」 자리에 선다(`update_team.head`)
        why = (f"{v['why']}. 관제소를 돌리는 PC 의 터미널에서 아래 명령을 쳐도 된다" if team else f"이 설치는 {v['pin']} 에 고정돼 있다 — 고정을 풀려면 아래 명령을 터미널에서 친다" if v.get("pin")
               else f"{v['why']} — 아래 명령을 터미널에서 친다")
        s["p"] = [why] + [x for x in s["p"] if x]
    return s


def _base_head(v):
    st, now = v["st"], _hm(v["now"])
    kind = st["branch"]
    team = _team_server(v)
    if kind == updateinfo.AUTHOR and st["current"]:
        cur, pend = st["current"], st["pending"] or {}
        ver = f"버전 main {cur['short']} · 배포 {_hm(cur['at'])}" + (" · 커밋 안 된 변경 포함" if cur.get("dirty") else "")
        tail = f"{ver} · 확인 {now}"
        li = _last_in_author(v)
        last = f"마지막으로 들어온 것 #{li[0]['issue']} · {_hm(li[1]['at'])} 머지" if li else ""
        if v["deploying"]:
            return {"k": "run", "h": "머지 뒤 자동 배포 중",
                    "p": ["다 되면 관제소가 다시 켜지고 이 화면을 새로 읽는다", tail]}
        if cur.get("pending_mark"):
            return {"k": "bad", "h": "설치가 중간에 멈췄다 — 지난 배포가 확인 단계를 못 지났다",
                    "p": ["사본 일부가 바뀌었을 수 있다 · 다시 배포하면 처음부터 맞춘다", tail]}
        if team and team[1] == "blocked":
            return {"k": "bad", "h": "팀 연결이 멈췄다 — 팀 서버가 이 관제소 버전을 받지 않는다",
                    "p": [f"팀 서버 r{team[0]} · 서버 주인에게 확인" if team[0] is not None else "서버 주인에게 확인", tail]}
        if pend.get("err"):
            return {"k": "off", "h": "배포 전 건수를 재지 못했다 — 머지 큐 화면에서 본다", "p": [last, tail]}
        if pend.get("merges"):
            n = "30건 넘음" if pend.get("over") else f"{pend['merges']}건"
            lead = f"들어올 것 {_lead(pend.get('issues') or ())}"
            return {"k": "warn", "h": f"배포 전 {n} — 머지됐고 이 관제소에는 아직 없다",
                    "p": [" · ".join(x for x in (lead, last) if x), tail]}
        return {"k": "ok", "h": "최신 — main 의 마지막 머지까지 들어와 있다", "p": [last, tail]}
    if kind == updateinfo.PUBLIC and st["current"]:
        cur, lat = st["current"], st["latest"] or {}
        n_cur, n_lat = cur["number"], lat.get("number")
        auto = "" if st["settings"]["auto_check"] else " · 저절로 확인 꺼짐"
        chk = (f"확인 {_hm(lat.get('at'))}" if lat.get("at") else "아직 확인 안 함") + auto
        m = _last_in_public(v)
        last = f"마지막으로 들어온 것 #{m['issue']} · {_hm(m['at'])} 머지" if m else ""
        k_new, n_new = _newer_public(v)
        comes = f"발행 {k_new}개" + (f" · 이슈 {n_new}건이 들어온다" if n_new is not None else "가 들어온다")
        if v["case"]:
            return update_team.head(v, comes, last or (f"{_hm(cur['published'])} 발행" if cur.get("published") else ""))
        if team and team[1] == "blocked":
            if team[0] is not None and n_lat is not None and n_lat >= team[0]:
                fix = f"최신 발행 r{n_lat} 로 올리면 맞는다"
            else:
                fix = "서버가 공개 발행보다 새 버전이다 — 서버 주인에게 확인"
            srv = f"팀 서버 r{team[0]} · " if team[0] is not None else ""
            return {"k": "bad", "h": "팀 연결이 멈췄다 — 팀 서버가 이 관제소 버전을 받지 않는다",
                    "p": [f"{srv}이 관제소 r{n_cur} · {fix}", chk]}
        if team and team[1] == "behind" and team[0] is not None and team[0] > n_cur:
            fix = f"최신 발행 r{n_lat} 로 올리면 맞는다 · {comes}" if n_lat is not None and n_lat > n_cur else "서버 주인에게 확인"
            return {"k": "warn", "h": f"팀 서버보다 뒤 — 서버 r{team[0]}, 이 관제소 r{n_cur}",
                    "p": [fix, " · ".join(x for x in (last, chk) if x)]}
        if lat.get("error"):
            known = f"마지막으로 안 최신 r{n_lat}({_hm(lat.get('ok_at'))} 확인)" if n_lat is not None else "마지막으로 안 최신 없음"
            return {"k": "off", "h": "최신 버전 확인 못 함 — 공개 저장소에 닿지 못했다",
                    "p": [f"까닭: {lat['error']}", f"{known} · 이 관제소 r{n_cur}"]}
        if n_lat is None:
            return {"k": "off", "h": "최신 버전을 아직 모른다 — 업데이트 확인을 누른다", "p": [last, chk]}
        if st["newer"]:
            return {"k": "warn", "h": f"새 버전 r{n_lat} 있음 — 이 관제소는 r{n_cur}",
                    "p": [" · ".join(x for x in (comes, last) if x), chk]}
        return {"k": "ok", "h": f"최신 — r{n_cur}",
                "p": [last or (f"{_hm(cur['published'])} 발행" if cur.get("published") else ""), chk]}
    dst = st["deploy_dir"]
    why = (f"배포 자리 {dst} 에 배포 표(DEPLOYED_FROM)도 발행 표(release.json)도 없다" if dst
           else "배포 자리를 모른다 — 사이트 설정 [paths] deploy_dir")
    return {"k": "off", "h": "버전 모름 — 이 관제소가 어느 버전인지 읽지 못했다", "p": [why]}


# ── 머리 ────────────────────────────────────────────────────────────────

def _check_btn(token, main=True, team=False):
    """「업데이트 확인」 폼 — 머리 것(`main`)은 「이 화면」 칸과 당기기(`data-ptr-press`, web/sheet.js)가 대신 누른다."""
    tip = "업데이트 확인 — " + ("팀 서버가 연 버전을 다시 묻는다" if team else "새 버전이 있는지 본다")
    hook = ' data-pact="up-check" data-ptr-press' if main else ""
    return (f'<form method="post" action="{ui.url(CHECK_PATH)}" class="up-chkf" data-up-check>'
            f'<input type="hidden" name="token" value="{ui.esc(token)}">'
            f'<button type="submit" class="up-btn"{hook}{ui.tip(tip)}>{ui.icon("update")}업데이트 확인</button>'
            '</form>')


def _checking_text(v):
    if update_team.follows_team(v["st"]):
        return "팀 서버에 팀 버전을 묻고 공개 저장소에서 그 발행을 받아 본다 — 도는 관제소는 바뀌지 않는다"
    if v["st"]["branch"] == updateinfo.PUBLIC:
        return "공개 저장소에서 새 버전을 받아 본다 — 도는 관제소는 바뀌지 않는다"
    return "작업 레포 main 과 발행 기록을 읽는다 — 망에는 닿지 않는다"


def _go_btn(v, main=True):
    """「지금 업데이트」·「다시 시도」 — `/confirm?name=update-now` 링크(자바스크립트 없이·키보드, 판단 59). 스크립트가 돌면 같은 내용의
    확인 창을 연다(`data-up-go`). 머리 것(`main`)은 「이 화면」 칸이 대신 누른다."""
    hook = ' data-pact="up-go"' if main else ""
    if v.get("fail"):
        label, tip = "다시 시도", "다시 시도 — 받기부터 다시 돈다"
    else:
        label = "지금 업데이트"
        tip = "지금 업데이트 — " + ("main 을 이 관제소에 배포한다" if v["st"]["branch"] == updateinfo.AUTHOR
                                else "팀 버전을 받아 설치한다" if update_team.follows_team(v["st"]) else "새 버전을 받아 설치한다")
    return (f'<a class="up-btn up-pri" href="{ui.url(GO_PATH)}" data-up-go{hook}{ui.tip(tip)}>'
            f'{ui.icon("deployed_code_update")}{label}</a>')


def _log_btn(main=True):
    hook = ' data-pact="up-log"' if main else ""
    return f'<button type="button" class="up-btn" data-up-logb{hook}>{ui.icon("receipt_long")}실행 로그 보기</button>'


def _tell_btn(text):
    tip = ui.tip("알릴 글 복사 — 버전과 커밋이 든 글을 메신저에 붙인다")
    return f'<button type="button" class="up-btn" data-up-copy="{ui.esc(text)}"{tip}>{ui.icon("content_copy")}알릴 글 복사</button>'


def _portal_btn():
    """「포털에서 설치 명령 받기」(결정 12) — 팀 주소가 웹 주소가 아니면 ""."""
    import teamapi
    href = teamapi.portal_url("/install")
    if not href.startswith(("http://", "https://")):
        return ""
    return (f'<a class="up-btn up-pri" href="{ui.addr(ui.esc(href))}" target="_blank" rel="noopener">{ui.icon("open_in_new")}'
            '포털에서 설치 명령 받기</a>')


def _btn(name, v, s, token, main):
    """머리·폰 본문의 단추 하나 — 이름은 `update_team.head` 의 `acts`·`phone` 과 같다."""
    if name == "check":
        return _check_btn(token, main, update_team.follows_team(v["st"]))
    if name == "go":
        return _go_btn(v, main)
    if name == "log":
        return _log_btn(main)
    if name == "tell":
        return _tell_btn(s["tell"]) if s.get("tell") else ""
    return _portal_btn()


def _head_btns(v, s):
    """(데스크톱 머리의 단추 이름들, 폰 본문의 것) — 폰은 확인을 당기기와 「이 화면」 칸이 맡고, 지금 받을 수 없을 때만 본문에도 세운다
    (판단 25, 결정 18)."""
    go = ("go",) if v["go"] else ()
    if _busy(v):
        return (), ()
    if v.get("fail"):
        both = ("log", *(go or (("check",) if update_team.follows_team(v["st"]) else ())))
        return both, both
    if "acts" in s:
        return s["acts"], s["phone"]
    return ("check", *go), ((("check",) if s["k"] == "off" and v["st"]["branch"] == updateinfo.PUBLIC else ()) + go)


def _cmd_box(label, cmd, pact=""):
    """터미널에서 칠 명령 한 줄과 「명령 복사」."""
    hook = f' data-pact="{pact}"' if pact else ""
    head, _sep, tail = cmd.rpartition(" && ")               # 좁은 폭에서 「--update」가 붙임표에서 갈리지 않게 끝 토막을 묶는다
    code = (f"{ui.esc(head)} &amp;&amp; " if head else "") + f'<span class="up-nb">{ui.esc(tail)}</span>'
    return (f'<div class="up-cmd"><span class="up-cmdl">{label}</span><code class="up-code">{code}</code>'
            f'<button type="button" class="up-btn" data-up-copy="{ui.esc(cmd)}"{hook}>{ui.icon("content_copy")}명령 복사</button></div>')


def _stuck(v):
    """다시 켜는 중에 90초 넘게 답이 없을 때 화면이 바꿔 그릴 꼴(결정 24) — 콘솔이 꺼진 뒤에는 물을 곳이 없어 진행 화면에 미리 싣는다."""
    ic, cls = STATE["bad"]
    end = "팀 관리자에게 보낸다" if update_team.follows_team(v["st"]) else "본다"
    return {"after": STUCK_S, "h": STUCK_H, "cls": cls, "icon": ui.icon(ic),
            "p": ["90초 넘게 답이 없다 · 이 화면은 계속 물어보고, 켜지면 저절로 새로 읽는다",
                  "도는 이슈 세션은 그대로다. 관제소를 돌리는 PC 의 터미널에서 아래 명령을 치면 처음부터 다시 맞춘다",
                  f"그래도 안 켜지면 journalctl --user -u {config.unit_name('console')} 의 끝 줄을 {end}"],
            "cmd": _cmd_box("터미널에서 다시 맞추기", command_text(v))}


def steps_html(rec, failed=False):
    """네 단계 목록(판단 11) — 끝난 단계 check_circle, 지금 단계 progress_activity(돈다), 멈춘 단계 report_problem, 남은 단계 번호.
    칸마다 네 표지를 다 싣고 `li` 의 class(done·now·bad)가 하나를 보인다 — 화면 스크립트가 class 만 갈아 단계를 옮긴다."""
    at = _step(rec)
    lis = []
    for k, name in enumerate(updaterun.STEPS, 1):
        if failed:
            cls = "done" if k < at else "bad" if k == at else ""
        else:
            cls = "done" if k < at else "now" if k == at else ""
        cur = ' aria-current="step"' if cls in ("now", "bad") else ""
        lis.append(f'<li class="{cls}" data-k="{k}"{cur}><span class="up-sx up-sd">{ui.icon("check_circle")}</span>'
                   f'<span class="up-sx up-sn up-spin">{ui.icon("progress_activity")}</span>'
                   f'<span class="up-sx up-sb">{ui.icon("report_problem")}</span>'
                   f'<span class="up-sx up-sk up-num" aria-hidden="true">{k}</span><span>{ui.esc(name)}</span></li>')
    return f'<ol class="up-steps" aria-label="업데이트 단계" data-up-steps>{"".join(lis)}</ol>'


def confirm_parts(v):
    """확인 창의 재료(판단 10) — `{"title", "what", "how", "cmd"}`. 목표는 (A) `main <sha8>`, (B) `r<n>`(모르면 「최신 발행」)."""
    st = v["st"]
    if st["branch"] == updateinfo.AUTHOR:
        lat, pend = st.get("latest") or {}, st.get("pending") or {}
        target = f"main {lat['short']}" if lat.get("short") else "main"
        m = pend.get("merges") or 0
        if m:
            n = len(pend.get("issues") or ())
            what = f"이슈 {n}건 · 머지 " + ("30개 넘음" if pend.get("over") else f"{m}개")
        else:
            what = "새 머지 없음 — 같은 main 을 다시 설치한다"
        how = "작업 레포 main 을 이 관제소 사본으로 옮겨 설치한다"
    else:
        n_lat = (st.get("latest") or {}).get("number")
        target = f"r{n_lat}" if n_lat is not None else "최신 발행"
        k, n = _newer_public(v) if st.get("current") else (0, None)
        what = (f"발행 {k}개" + (f" · 이슈 {n}건" if n is not None else "")) if k else "새 발행 없음 — 같은 버전을 다시 설치한다"
        how = f"공개 저장소에서 {target} 를 받아 이 머신에 설치한다"
        if update_team.follows_team(st):
            target = target if n_lat is not None else "팀 버전"
            how = update_team.confirm_how(v)
    return {"title": f"{target} 로 업데이트", "what": what, "how": how, "cmd": command_text(v)}


def _confirm_inner(v, token, cancel):
    """확인 창 속 — 화면의 창·시트와 `/confirm?name=update-now` 가 같은 글을 쓴다. 주 단추가 곧 hard op 확인 폼이다(판단 59)."""
    c = confirm_parts(v)
    took = f" {v['took']}." if v.get("took") else ""
    return (f'<h3 class="up-cft">{ui.esc(c["title"])}</h3>'
            f'<dl class="up-kv"><dt>들어오는 것</dt><dd class="up-num">{ui.esc(c["what"])}</dd>'
            f'<dt>하는 일</dt><dd>{ui.esc(c["how"])}</dd></dl>'
            f'<ul class="up-cfl"><li>관제소만 다시 켜진다. 화면이 잠깐 끊겼다가 저절로 새로 읽힌다.{took}</li>'
            '<li>도는 이슈 세션은 끊기지 않는다. 관제소가 직접 쓰던 글(팀원 요청의 답 초안, 이슈 요약)은 멈춘다. 새 플러그인 규칙은 그 뒤 새로 '
            '뜨는 세션부터 실린다.</li>'
            '<li>실패하면 멈춘 단계와 까닭이 이 화면에 남고, 다시 시도하면 처음부터 맞춘다.</li><li>올린 버전은 낮출 수 없다.</li></ul>'
            f'<details class="up-gloss up-cfc">{_summary("명령 보기")}<code class="up-code">{ui.esc(c["cmd"])}</code></details>'
            f'<form method="post" action="{ui.base()}/op" class="up-cff" data-up-gof>'
            f'{ui.hidden("name", "update-now")}{ui.hidden("confirm", "1")}{ui.hidden("token", token)}'
            f'<div class="up-bar">{cancel}<button type="submit" class="up-btn up-pri" data-up-yes>'
            f'{ui.icon("deployed_code_update")}지금 업데이트</button></div></form>')


def confirm_body(token, v=None):
    """`GET /confirm?name=update-now` 의 본문(`console.handle_confirm`) — 화면 확인 창과 같은 내용의 폼 한 장(자바스크립트 없이·키보드).
    실행 전 검사에 걸리면 그 까닭을 위에 적는다(보내면 서버가 409 로 돌려보낸다)."""
    if v is None:
        import tracker
        conn = tracker.connect()
        try:
            v = collect(conn)
        finally:
            conn.close()
    why = v.get("why") or (_precheck() if not v.get("go") else "")
    note = (f'<p class="up-cfw" role="alert">{ui.icon("report_problem")}지금은 돌릴 수 없다 — {ui.esc(why)}</p>' if why else "")
    cancel = f'<a class="up-btn" href="{ui.url(PATH)}" autofocus>취소</a>'
    return (f'<style>{ui.UPDATE_CSS}</style><div class="up"><div class="up-wrap"><div class="up-cfp">{note}'
            f'{_confirm_inner(v, token, cancel)}</div></div></div>')


def _log_tpl(rec):
    """실행 로그 창(판단 62) — 끝 40줄, 표준 오류 줄(`! `)은 오류 색. 화면을 그릴 때 함께 싣는다(실패 꼴에서만 선다)."""
    lines = updaterun.log_tail(rec["id"]) if rec and rec.get("id") else []
    body = "".join(f'<span class="up-le">{ui.esc(ln)}</span>\n' if ln.startswith(updaterun.ERR_PREFIX) else f"{ui.esc(ln)}\n"
                   for ln in lines) or "로그가 없다\n"
    try:
        where = updaterun.log_path(rec["id"])
    except (ValueError, KeyError, TypeError):
        where = ""
    meta = f"끝 {updaterun.LOG_TAIL}줄" + (f" · 전체는 {where}" if where else "")
    return (f'<template data-up-logt data-label="실행 로그"><h3>실행 로그</h3><p class="up-mu up-num">{ui.esc(meta)}</p>'
            f'<pre class="up-logp" tabindex="0">{body}</pre>'
            '<div class="up-bar"><button type="button" class="up-btn" data-up-x>닫기</button></div></template>')


def head_html(v, token):
    s = head_state(v)
    ic, cls = STATE[s["k"]]
    spin = " up-spin" if s["k"] == "run" else ""
    p = [x for x in s["p"] if x]
    run = v.get("running") and v.get("run")
    ago = ' data-up-ago aria-live="off"' if run else ""
    lines = "".join(f'<p class="up-num"{ago if i == 0 else ""}>{ui.esc(x)}</p>' for i, x in enumerate(p[:-1]))
    if p:
        ph = ' <span class="up-ph">· 당기면 다시 확인</span>' if v["st"]["branch"] != updateinfo.UNKNOWN and s["k"] != "run" else ""
        lines += f'<p class="up-num">{ui.esc(p[-1])}{ph}</p>'
    fail = v.get("fail") and not _busy(v)
    # 데스크톱 머리 동작(판단 9) — 폰에서는 `data-pc` 로 걷고 「이 화면」 칸·당기기·본문 동작 자리가 같은 단추를 누른다(판단 25)
    acts, phone = ("".join(_btn(n, v, s, token, main) for n in names) for names, main in zip(_head_btns(v, s), (True, False)))
    acts = f'<div class="up-acts" data-pc>{acts}</div>' if acts else ""
    phact = f'<div class="up-phact">{phone}</div>' if phone else ""
    extra = ""
    if run:
        extra = steps_html(v["run"]) + (f'<div class="up-band" role="status" data-up-band{"" if _step(v["run"]) == 3 else " hidden"}>'
                                        f'{ui.icon("progress_activity")}{ui.esc(RUN_BAND)}</div>')
        k = {"h": RUN_H, "ago": RUN_AGO, "steps": list(updaterun.STEPS), "path": updaterun.RUN_PATH, "every": RUN_POLL_MS,
             "stuck": _stuck(v)}
        extra += ('<script type="application/json" data-up-runk>'
                  + json.dumps(k, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c") + '</script>')
    elif fail:
        extra = steps_html(v["run"], failed=True) + _log_tpl(v["run"])
    cmd = ""
    if v["cmd"]:
        cmd = _cmd_box("지금 업데이트는 터미널에서 — 관제소가 다시 켜진다", v["cmd"], "up-copy")
    dlg = ""
    if v["go"]:
        cancel = '<button type="button" class="up-btn" data-up-x>취소</button>'
        dlg = f'<template data-up-confirm data-label="지금 업데이트">{_confirm_inner(v, token, cancel)}</template>'
    checking = (f'<div class="up-st up-k-run up-chking" role="status" hidden>{ui.icon("progress_activity")}'
                f'<div><h1>업데이트 확인 중</h1><p>{ui.esc(_checking_text(v))}</p></div></div>')
    runattr = (f' data-up-run="{ui.esc(v["run"]["id"])}" data-up-step="{_step(v["run"])}" data-up-el="{_elapsed(v["run"])}"'
               if run else "")
    return (f'<div class="up-head" data-up-head{runattr}><div class="up-st {cls}" role="status" aria-live="polite">'
            f'<span class="up-si{spin}">{ui.icon(ic)}</span><div><h1>{ui.esc(s["h"])}</h1>{lines}</div></div>{checking}{acts}</div>'
            f'{phact}{extra}{cmd}{dlg}')


def head_acts(v):
    """폰 떠 있는 메뉴 「이 화면」 칸(판단 25) — 머리에 그 단추가 선 것만."""
    busy = _busy(v)
    if busy:
        out = ()
    elif v.get("fail"):
        out = (ACT_LOG,) + ((ACT_RETRY,) if v["go"] else (ACT_CHECK,) if update_team.follows_team(v["st"]) else ())
    else:
        out = (ACT_CHECK,) + ((ACT_GO,) if v["go"] else ())
    return out + ((ACT_COPY,) if v["cmd"] else ()) + ((ACT_FIND,) if v["hist"] is not None else ())


# ── 버전 표 ──────────────────────────────────────────────────────────────

def _team_cell(v):
    t = _team_server(v)
    if t is None:
        return None
    n, state = t
    pill = {"ok": _pill("ok", "맞음"), "behind": _pill("warn", "서버보다 뒤"),
            "blocked": _pill("bad", "막힘", "팀 서버가 이 버전을 받지 않는다"),
            "token": _pill("bad", "연결 끊김", "연결 토큰이 폐기됐거나 사람이 꺼졌다")}.get(state, '<span class="up-mu">아직 응답 없음</span>')
    since = (v["team"] or {}).get("since") or ""
    return ("팀 서버", f"r{n}" if n is not None else "모름", f"{_hm(since)} 부터" if since else "", pill)


def _plugin_cell(v):
    p = v["plugin"]
    if not p["have"]:
        pill = '<span class="up-mu">설치 안 됨</span>'
    elif p["want"] and p["have"] != p["want"]:
        pill = _pill("warn", "다름", f"이 버전의 플러그인은 {p['want']} — 다시 업데이트하면 맞춘다")
    elif p["want"]:
        pill = _pill("ok", "관제소 버전에 맞음", "설치된 플러그인이 이 버전의 것과 같다")
    else:
        pill = ""
    return ("세션 플러그인", p["have"] or "—", f"{_hm(p['at'])} 설치" if p["at"] else "", pill)


def _team_rows(v):
    """팀 갈래의 두 줄(`update_team.rows`)에 상태 글을 알약이나 흐린 글로 입힌다."""
    return [(a, b, c, "" if not d else _pill(*d) if d[0] else f'<span class="up-mu">{ui.esc(d[1])}</span>')
            for a, b, c, d in update_team.rows(v)]


def version_rows(v):
    st = v["st"]
    rows = []
    if st["branch"] == updateinfo.AUTHOR and st["current"]:
        cur, pend = st["current"], st["pending"] or {}
        if pend.get("merges"):
            n = "30건 넘음" if pend.get("over") else f"{pend['merges']}건"
            pill = _pill("warn", f"배포 전 {n}")
        elif pend.get("err"):
            pill = '<span class="up-mu">못 쟀다</span>'
        else:
            pill = _pill("ok", "최신")
        rows.append(("이 관제소", f"main {cur['short']}", f"{_hm(cur['at'])} 배포", pill))
        lat = st["latest"]
        rows.append(("main", lat["short"] if lat else "모름", f"{_hm(v['main_at'])} 머지" if v["main_at"] else "", ""))
        pub = v["pub"] or {}
        if pub.get("rel") is not None:
            note = ""
            if pub.get("split") is not None:
                _inn, notyet = pub["split"]
                n = len({ln["issue"] for ln in _lines(v) if any(m["sha"] in notyet for m in ln["merges"])})
                note = (f'<span class="up-mu" title="r{pub["rel"]} 뒤에 머지된 이슈 {n}건은 다음 공개 발행에 실린다">'
                        f'뒤 머지 이슈 {n}건 — 다음 발행에</span>')
            rows.append(("공개 발행", f"r{pub['rel']}", f"{_hm(pub['date'])} 발행" if pub.get("date") else "", note))
    elif v["base"]:
        rows += _team_rows(v)
    elif st["branch"] == updateinfo.PUBLIC and st["current"]:
        cur, lat = st["current"], st["latest"] or {}
        if lat.get("error"):
            pill = '<span class="up-mu">도는 버전</span>'
        elif st["newer"]:
            pill = _pill("warn", f"발행 {lat['number'] - cur['number']}개 뒤")
        else:
            pill = _pill("ok", "최신")
        rows.append(("이 관제소", f"r{cur['number']}", f"{_hm(cur['published'])} 발행" if cur.get("published") else "", pill))
        if lat.get("error"):
            rows.append(("최신 발행", f"r{lat['number']}" if lat.get("number") is not None else "모름",
                         f"확인 시도 {_hm(lat.get('at'))}", _pill("off", "확인 못 함", lat["error"])))
        elif lat.get("number") is not None:
            g = next((g for g in _public_groups(v) if g["rel"] == lat["number"]), None)
            pd = g["published"] if g else ""
            rows.append(("최신 발행", f"r{lat['number']}", f"{_hm(pd)} 발행" if pd else f"확인 {_hm(lat.get('at'))}", ""))
        else:
            rows.append(("최신 발행", "모름", "", '<span class="up-mu">아직 확인 안 함</span>'))
    else:
        rows.append(("이 관제소", "모름", "", _pill("off", "버전 모름")))
    t = None if v["base"] else _team_cell(v)
    if t:
        rows.append(t)
    rows.append(_plugin_cell(v))
    return rows


def versions_html(v):
    rows = version_rows(v)

    def lab(t):
        return f'<span class="up-lab" title="{ui.esc(DEF.get(t, ""))}">{ui.esc(t)}</span>'
    tbl = ('<table class="up-vt"><thead><tr><th scope="col">자리</th><th scope="col">버전</th><th scope="col">시각</th>'
           '<th scope="col">상태</th></tr></thead><tbody>'
           + "".join(f'<tr><td>{lab(a)}</td><td class="up-num">{ui.esc(b)}</td><td class="up-num">{ui.esc(c)}</td>'
                     f'<td class="up-w">{d}</td></tr>' for a, b, c, d in rows)
           + '</tbody></table>')
    lst = ('<div class="up-vl">' + "".join(
        f'<div class="up-vr"><div class="up-l1">{lab(a)}</div><div class="up-l1 up-r up-num">{ui.esc(b)}</div>'
        f'<div class="up-l2 up-num">{ui.esc(c)}</div><div class="up-r">{d}</div></div>' for a, b, c, d in rows) + '</div>')
    gl = (f'<details class="up-gloss">{_summary("낱말 풀이")}<dl>'
          + "".join(f'<dt>{ui.esc(a)}</dt><dd>{ui.esc(DEF.get(a, ""))}</dd>' for a, _b, _c, _d in rows)
          + (BASIS_DEF if v["st"]["branch"] == updateinfo.PUBLIC else "")
          + '<dt>배포 전 · 설치 전</dt><dd>머지됐거나 발행됐고 이 관제소에는 아직 없다</dd>'
            '<dt>판</dt><dd>이슈 안에서 머지 하나로 닫는 일 단위(판 장부의 판)</dd></dl></details>')
    return f'<h2 class="up-h2">버전</h2>{tbl}{lst}{gl}'


# ── 저절로 깔기 한 줄과 설치 기록(이슈 #20877) ───────────────────────────

def auto_html(v):
    """머리 아래 한 줄 — 저절로 깔기가 언제 무엇을 하는지. 도는 중이면 머리가 말하므로 없다."""
    if not v.get("auto") or _busy(v):
        return ""
    head, tail, icon, cls = v["auto"]
    rest = f" · {ui.esc(tail)}" if tail else ""
    return (f'<p class="up-auto {cls}"><span class="up-si">{ui.icon(icon)}</span>'
            f'<span class="up-autot"><b>{ui.esc(head)}</b>{rest}</span>'
            f'<a class="up-autol" href="{ui.url(SETTINGS_PATH)}">설정</a></p>')


def _run_when(rec):
    try:
        return _dt.datetime.fromisoformat(rec.get("ended") or rec["started"]).astimezone().strftime("%m-%d %H:%M")
    except (TypeError, ValueError, KeyError):
        return ""


def _run_row(v, rec):
    """설치 기록 한 줄 — 시각 · 버전 · 저절로/직접 · 알약 · 덧붙는 글. 배포 락에 밀린 것은 실패가 아니라 「물러남」이다."""
    if rec.get("cause") == updaterun.LOCK:
        pill, note = _pill("wait", "물러남"), "다른 배포가 돌고 있었다"
    elif rec.get("state") == updaterun.FAILED:
        stopped = f"{updaterun.STEPS[_step(rec) - 1]} 단계에서 멈췄다"
        pill, note = _pill("bad", "실패"), " · ".join(x for x in (stopped, _why_text(v, rec)) if x)
    else:
        n = rec.get("issues")
        pill, note = _pill("ok", "끝남"), f"이슈 {n}건" if isinstance(n, int) and n > 0 else ""
    who = "저절로" if rec.get("by") == updaterun.AUTO else "직접"
    return (f'<div class="up-ar"><span class="up-num up-arat">{ui.esc(_run_when(rec))}</span>'
            f'<span class="up-num up-arv">{ui.esc(rec.get("from") or "?")} → {ui.esc(rec.get("to") or "?")}</span>'
            f'<span class="up-mu up-arh">{who}</span><span class="up-arp">{pill}</span>'
            f'<span class="up-mu up-arw">{ui.esc(note)}</span></div>')


def runs_html(v):
    if not v.get("runs"):
        return ""
    return f'<h2 class="up-h2">설치 기록</h2><div class="up-al">{"".join(_run_row(v, r) for r in v["runs"])}</div>'


# ── 업데이트 기록 ───────────────────────────────────────────────────────

def _issue_href(v, issue, team):
    """줄의 행선지(판단 45) — (A) 이 관제소의 이슈, (B) 팀 번호대 + 팀 연결이면 팀 서버의 그 이슈(새 창), 그 밖은 None(누름이 시트)."""
    if v["st"]["branch"] == updateinfo.AUTHOR:
        return f"/issues/{int(issue)}", False
    base = (v["st"].get("team_url") or "").rstrip("/")
    if team and base.startswith(("http://", "https://")):
        return f"{base}/issues/{int(issue)}", True
    return None, False


def _row(v, line, merges, tag=""):
    """기록 한 줄(판단 22·23) — 데스크톱 다섯 칸, 폰 두 줄. 시트·창의 판정·머지 줄은 판정 재료(`data-up-verdict`)에서 스크립트가 짓고,
    줄에는 시트 동작(`.up-menu` — 커밋 복사·이슈로)만 숨겨 싣는다(화면 한 장의 크기 — 줄마다 판정 html 을 싣지 않는다).
    껍데기 `.up-rw`(번호·sha 손잡이) 안에 누르는 줄(`a.up-row` 또는 `button.up-row`)과 동작 자리를 형제로 둔다 — 링크·단추 안에
    링크·단추를 넣으면 HTML 파서가 바깥 것을 닫아 줄이 갈라진다."""
    last = merges[0]
    issue, title = line["issue"], line.get("title") or "(제목 없음)"
    pans = "·".join(str(p) for p in sorted({m.get("pan") or 0 for m in merges} - {0}))
    shas = [m["sha"][:8] for m in merges if m.get("sha")]
    at = _hm(last.get("at"))
    more = f" +{len(merges) - 1}" if len(merges) > 1 else ""
    tag_h = f'<span class="up-tag">{ui.icon("hourglass_top")}{ui.esc(tag)}</span>' if tag else ""
    meta = (f"#{issue}" + (f" · 판 {pans}" if pans else "") + f" · {at} · " + (shas[0] if shas else "")
            + (f" · 머지 {len(merges)}" if len(merges) > 1 else ""))
    href, ext = _issue_href(v, issue, line.get("team"))
    blank = ' target="_blank" rel="noopener"' if ext else ""
    go = (f'<a class="up-btn up-pri" href="{ui.addr(ui.esc(href))}"{blank}>{ui.icon("open_in_new" if ext else "arrow_right_alt")}'
          f'{"팀 서버에서 열기" if ext else "이슈로"}</a>' if href else "")
    menu = (f'<span class="up-menu" hidden><button type="button" class="up-btn" data-up-copy="{ui.esc(" ".join(shas))}">'
            f'{ui.icon("content_copy")}커밋 복사</button>{go}</span>')
    inner = (f'<span class="up-cn up-t up-num">#{issue}</span><span class="up-ct"><span class="up-tt">{ui.esc(title)}</span>{tag_h}</span>'
             f'<span class="up-cp up-t up-num">{pans}</span><span class="up-ca up-t up-num">{ui.esc(at)}</span>'
             f'<span class="up-cs up-sha">{ui.esc(shas[0] if shas else "")}{more}</span>'
             f'<span class="up-l2 up-num">{tag_h + " · " if tag else ""}{ui.esc(meta)}</span>')
    attrs = f'class="up-row up-cols" title="{ui.esc(title)}"'
    hold = f'<div class="up-rw" data-i="{issue}" data-shas="{ui.esc(" ".join(shas))}">'
    if href:
        return f'{hold}<a {attrs} href="{ui.addr(ui.esc(href))}"{blank}>{inner}</a>{menu}</div>'
    return f'{hold}<button type="button" {attrs} data-up-sheet>{inner}</button>{menu}</div>'


def _group(key, title, sub, pill, rows_html, *, open_, here=False, note=""):
    n = len(rows_html)
    shown = "".join(rows_html[:ROWS_SHOWN])
    rest = "".join(r.replace('<div class="up-rw"', '<div class="up-rw" hidden data-up-rest', 1) for r in rows_html[ROWS_SHOWN:])
    more = (f'<button type="button" class="up-more" data-up-more>{n - ROWS_SHOWN}건 더</button>' if n > ROWS_SHOWN else "")
    here_h = '<span class="up-here">지금 도는 버전</span>' if here else ""
    return (f'<details class="up-g" data-up-g="{ui.esc(key)}"{" open" if open_ else ""}{" data-up-nonotes" if note else ""}>'
            f'<summary class="up-gh"><span class="up-ex">{ui.icon("expand_more")}</span><span class="up-ex1">{ui.icon("expand_less")}</span>'
            f'<span class="up-gt">{ui.esc(title)}</span><span class="up-gs up-num">{ui.esc(sub)}</span><span class="up-sp"></span>'
            f'{here_h}{pill}</summary><div class="up-gb">{note}{shown}{rest}{more}</div></details>')


def _pills(kind):
    """판정 재료의 알약 열쇠 → html — 스크립트는 열쇠만 받아 이 html 을 끼운다(아이콘 이름을 스크립트에 두지 않는다)."""
    return {"in": _in_pill(), "out": _out_pill(kind), "part": _part_pill(), "na": '<span class="up-mu">못 쟀다</span>'}


def _mline(m, kind):
    """시트·창의 머지 한 줄(판단 24) — `sha · 판 · 시각 · 들어옴/배포 전 · 공개 발행`."""
    st = m.get("state")
    inn = "들어옴" if st == "in" else _out_word(kind) if st in ("pre", "out") else "모름"
    bits = [m["sha"][:8], f"판 {m['pan']}" if m.get("pan") else "", _hm(m.get("at")), inn, m.get("pub") or ""]
    return " · ".join(b for b in bits if b)


def _author_log(v):
    """(A) 묶음(판단 19·20·39) — 「배포 전」 + 날마다. 판정 재료 `{"i": {이슈: [알약, 이 관제소 글, 공개 발행 글, [머지 줄]]},
    "s": {sha8: [이슈, 판, 알약, 공개 발행 글]}}` 를 함께 낸다."""
    hist, pub = v["hist"] or {"groups": [], "measured": False}, v["pub"] or {}
    split = pub.get("split")
    kind = updateinfo.AUTHOR
    vi, vs, groups = {}, {}, []
    first_day = True
    for g in hist["groups"]:
        rows = []
        for ln in g["rows"]:
            ms = ln["merges"]
            for m in ms:
                if split is not None:
                    m["pub"] = f"공개 발행 r{pub['rel']} 까지에 실림" if m["sha"] in split[0] else "공개 발행 아직"
            inn = [m for m in ms if m["state"] == "in"]
            out = [m for m in ms if m["state"] == "pre"]
            pk = {"partial": "part", "in": "in", "pre": "out"}.get(ln["state"], "na")
            parts = " · ".join(x for x in (f"{_pans_txt(inn)} 들어옴" if inn else "", f"{_pans_txt(out)} 배포 전" if out else "") if x)
            l2 = ""
            if split is not None:
                pubd = [m for m in ms if m["sha"] in split[0]]
                un = [m for m in ms if m["sha"] not in split[0]]
                l2 = "공개 발행: " + " · ".join(x for x in (
                    f"{_pans_txt(pubd)} 은 r{pub['rel']} 까지 실렸다" if pubd else "",
                    f"{_pans_txt(un)} 은 아직 — 다음 발행에 실린다" if un else "") if x)
            vi[str(ln["issue"])] = [pk, parts, l2, [_mline(m, kind) for m in ms]]
            for m in ms:
                mk = "in" if m["state"] == "in" else "out" if m["state"] == "pre" else "na"
                ml2 = ""
                if split is not None:
                    ml2 = (f"공개 발행: r{pub['rel']} 까지에 실렸다" if m["sha"] in split[0] else "공개 발행: 아직 — 다음 발행에 실린다")
                vs[m["sha"][:8]] = [ln["issue"], m.get("pan") or 0, mk, ml2]
            tag = f"{_pans_txt(inn)} 들어옴" if g["key"] == "pre" and inn else ""
            rows.append(_row(v, ln, ms, tag))
        n_m = sum(len(ln["merges"]) for ln in g["rows"])
        if g["key"] == "pre":
            groups.append(_group("pre", "배포 전", f"main 에만 있다 · 이슈 {len(g['rows'])} · 머지 {n_m}", _out_pill(kind), rows, open_=True))
        else:
            sub = f"이슈 {len(g['rows'])} · 머지 {n_m}" + (f" · 이날 공개 발행 r{g['rel']}" if g.get("rel") is not None else "")
            pill = _in_pill() if hist["measured"] else '<span class="up-mu">못 쟀다</span>'
            groups.append(_group("d" + g["day"], g["day"][5:] or g["day"], sub, pill, rows, open_=first_day))
            first_day = False
    days = [g["day"] for g in hist["groups"] if g.get("day")]
    since = days[-1][5:] if days else ""
    rng = f"작업 레포 머지 {since} 부터 · 날마다 묶음" if days else "작업 레포 머지 · 날마다 묶음"
    t = f"「{{q}}」 — 업데이트 기록({since} 부터)에 없다. 아직 머지 전이면 머지 큐 화면에 있다"
    return rng, groups, {"p": _pills(kind), "i": vi, "s": vs}, {"num": t, "sha": t, "text": t}


def _overlap(groups):
    """설치 전 발행에 겹쳐 든 이슈 수의 한 마디 — 머리의 「이슈 n건」과 묶음 줄의 수를 더한 것이 왜 다른지 말한다."""
    new = [{m["issue"] for m in g["merges"]} for g in groups if not g["installed"] and g["notes"]]
    n = sum(map(len, new)) - len(set().union(*new))
    return f" · {'두' if len(new) == 2 else '여러'} 발행에 겹친 이슈 {n}건은 한 번만 센다" if n else ""


def _public_log(v):
    """(B) 발행마다 묶음(판단 19·28·39·47) — 기록 없는 발행은 판단 28 꼴. 판정 재료 꼴은 `_author_log` 와 같다(셋째 칸이 「실린 발행」)."""
    hist = v["hist"] or {"groups": [], "current": None}
    kind = updateinfo.PUBLIC
    hide = update_team.hidden_note(v) if v["base"] else ""
    if hide:                                               # 커밋이 다르거나 없는 발행 — 그 기록은 믿거나 읽을 수 없다
        hist = {**hist, "groups": [g for g in hist["groups"] if g["installed"]]}
    pairs_of = {}
    for g in hist["groups"]:
        for m in g["merges"] or ():
            pairs_of.setdefault(m["issue"], []).append((g, m))
    vi, vs, groups = {}, {}, []
    for issue, pairs in pairs_of.items():
        inn = [m for g, m in pairs if g["installed"]]
        out = [m for g, m in pairs if not g["installed"]]
        pk = "part" if inn and out else "in" if inn else "out"
        parts = " · ".join(x for x in (f"{_pans_txt(inn)} 들어옴" if inn else "", f"{_pans_txt(out)} 설치 전" if out else "") if x)
        rels = {}
        for g, m in pairs:
            rels.setdefault(g["rel"], []).append(m)
        l2 = "실린 발행: " + " · ".join(f"r{r}({_pans_txt(ms)})" for r, ms in sorted(rels.items()))
        lines = [_mline({"sha": m.get("sha8") or "", "pan": m.get("pan") or 0, "at": m.get("at") or "",
                         "state": "in" if g["installed"] else "out", "pub": f"실린 발행 r{g['rel']}"}, kind) for g, m in pairs]
        vi[str(issue)] = [pk, parts, l2, lines]
        for g, m in pairs:
            if m.get("sha8"):
                vs[m["sha8"][:8]] = [issue, m.get("pan") or 0, "in" if g["installed"] else "out", f"실린 발행: r{g['rel']}"]
    nonotes_all = bool(hist["groups"]) and not any(g["notes"] for g in hist["groups"])
    for g in hist["groups"]:
        pill = _in_pill() if g["installed"] else _out_pill(kind)
        open_ = g["current"] or not g["installed"]
        if not g["notes"]:
            view = (f'<a class="up-btn" href="{ui.addr(ui.esc(g["view_url"]))}" target="_blank" rel="noopener">'
                    f'{ui.icon("open_in_new")}공개 저장소에서 보기</a>' if g["view_url"] else f'<span class="up-sha">r{g["rel"]}</span>')
            if not g["installed"] and v["base"] in ("ghoff", "bothoff"):
                note = f'<div class="up-gnote">{ui.icon("cloud_off")}이 발행의 기록을 받지 못했다 — 공개 저장소에 닿으면 실린다</div>'
                groups.append(_group(f"r{g['rel']}", f"발행 r{g['rel']}", "", pill, [], open_=open_, note=note))
                continue
            note = (f'<div class="up-gnote"><span>이 발행에는 업데이트 기록이 실리지 않았다 · 원본 '
                    f'<span class="up-sha">{ui.esc((g["source"] or "")[:8])}</span></span>{view}</div>')
            groups.append(_group(f"r{g['rel']}", f"발행 r{g['rel']}", _hm(g["published"]), pill, [],
                                 open_=open_, here=g["current"], note=note))
            continue
        lines = {}
        for m in g["merges"]:
            ln = lines.setdefault(m["issue"], {"issue": m["issue"], "title": m.get("title") or "", "team": m.get("team"),
                                               "merges": []})
            ln["merges"].append({"sha": m.get("sha8") or "", "pan": m.get("pan") or 0, "at": m.get("at") or ""})
        rows = []
        for ln in lines.values():
            ln["merges"].sort(key=lambda x: x["at"], reverse=True)
            # 갈린 이슈의 줄 꼬리에 반대편 표지(판단 39) — 들어옴 묶음 줄은 「판 n 설치 전」, 설치 전 묶음 줄은 「판 n 들어옴」
            other = [mm for gg, mm in pairs_of.get(ln["issue"], ()) if gg["installed"] != g["installed"]]
            tag = (f"{_pans_txt(other)} 설치 전" if g["installed"] else f"{_pans_txt(other)} 들어옴") if other else ""
            rows.append(_row(v, ln, ln["merges"], tag))
        n_m = len(g["merges"])
        sub = (f"{_hm(g['published'])} · " if g["published"] else "") + f"이슈 {len(lines)} · 머지 {n_m}"
        sub += " · 팀은 아직 안 엶" if g.get("ahead") else ""             # 이미 깔린 것은 감추지 않는다(결정 19)
        groups.append(_group(f"r{g['rel']}", f"발행 r{g['rel']}", sub, pill, rows, open_=open_, here=g["current"]))
    rels = [g["rel"] for g in hist["groups"]]
    lo, hi = (min(rels), max(rels)) if rels else (0, 0)
    rng = "공개 발행마다 묶음" if nonotes_all else (f"발행 r{lo}~r{hi} · 발행마다 묶음" if rels else "발행마다 묶음")
    if v["base"]:
        rng += _overlap(hist["groups"])
    if nonotes_all:
        t = "「{q}」 — 이 관제소의 발행에는 업데이트 기록이 실리지 않아 찾을 수 없다. 공개 저장소의 발행 커밋으로 본다"
        miss = {"num": t, "sha": t, "text": t}
    else:
        until = update_team.known_until(v) if v["base"] else ""
        t = (f"「{{q}}」 — 발행 r{lo}~r{hi} 의 기록에 없다. "
             + (until or "이 관제소는 발행에 실린 것만 안다 — 머지됐어도 다음 발행 전이면 여기 없다"))
        miss = {"num": t, "text": t,
                "sha": f"「{{q}}」 — 발행 r{lo}~r{hi} 기록의 머지 커밋이 아니다. " + (until or "이 관제소는 머지 커밋과 이슈 번호·제목으로 찾는다")}
    if hide:
        groups.insert(0, f'<div class="up-gnote" data-up-hide>{ui.icon("report_problem")}{ui.esc(hide)}</div>')
    return rng, groups, {"p": _pills(kind), "i": vi, "s": vs}, miss


def log_html(v, q=""):
    kind = v["st"]["branch"]
    if kind == updateinfo.AUTHOR and v["st"]["current"]:
        rng, groups, verdict, miss = _author_log(v)
    elif kind == updateinfo.PUBLIC and v["st"]["current"]:
        rng, groups, verdict, miss = _public_log(v)
    else:
        return '<h2 class="up-h2">업데이트 기록</h2><p class="up-mu up-empty">이 관제소의 버전을 몰라 기록을 가르지 못한다.</p>'
    box = ui.filter_box("이슈 번호·제목·커밋", "이슈", q=q, keys=("f",), lst="[data-up-log]")
    data = json.dumps(verdict, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    miss_attrs = " ".join(f'data-miss-{k}="{ui.esc(t)}"' for k, t in miss.items())
    head = ('<div class="up-lhead up-cols"><span class="up-t">이슈</span><span>제목</span><span class="up-t">판</span>'
            '<span class="up-t">머지 시각</span><span>커밋</span></div>')
    body = "".join(groups) if groups else '<p class="up-mu up-empty">아직 기록이 없다.</p>'
    closed = "작성자 관제소의 이슈라 이 관제소에서는 열 수 없다."     # 행선지 없는 줄의 시트 꼬리(판단 45)
    return (f'<h2 class="up-h2">업데이트 기록 <span class="up-h2s">{ui.esc(rng)}</span></h2>'
            f'<div class="up-ltool">{box}<button type="button" data-pact="up-find" hidden tabindex="-1">기록 필터</button></div>'
            f'<div class="up-judge" data-up-judge role="status" hidden></div>'
            f'<div class="up-log" data-up-log data-noopen="{ui.esc(closed)}">{head}{body}'
            f'<div class="up-miss" data-up-miss {miss_attrs} hidden><p data-up-misst></p>'
            f'<button type="button" class="up-btn" data-up-clear data-keep-label="next">{ui.icon("filter_list_off")}필터 지우기</button></div></div>'
            f'<script type="application/json" data-up-verdict>{data}</script>')


# ── 화면 ────────────────────────────────────────────────────────────────

def _failed(e):
    return (f'<div class="up-head"><div class="up-st up-k-bad" role="alert"><span class="up-si">{ui.icon("report_problem")}</span>'
            f'<div><h1>버전을 읽지 못했다</h1><p>{ui.esc(f"{type(e).__name__}: {e}")}</p></div></div></div>')


def render_page(token="", q=None, conn=None):
    """`GET /update` — 화면 한 장. `q` 는 주소 쿼리(`parse_qs` 꼴, `q` 거르기 글·`checked`)."""
    q = q or {}
    fq = ((q.get("q") or [""])[0] or "").strip()[:80]
    own = conn is None
    try:
        if own:
            import tracker
            conn = tracker.connect()
        try:
            v = collect(conn)
        finally:
            if own:
                conn.close()
        basis = update_team.basis_html(v) if v["st"]["branch"] == updateinfo.PUBLIC else ""
        body = head_html(v, token) + auto_html(v) + versions_html(v) + basis + runs_html(v) + log_html(v, fq)
        acts = head_acts(v)
    except Exception as e:  # noqa: BLE001 — 못 읽은 것은 화면이 말한다
        print(f"[update] 화면 재료를 못 읽었다: {type(e).__name__}: {e}", file=sys.stderr)
        body, acts = _failed(e), ()
    done = (q.get("checked") or [""])[0]
    toast = ui.toast("업데이트 확인을 마쳤다") if done == "1" else ""
    return ui.page(TITLE, f'<style>{ui.UPDATE_CSS}</style><div class="up"><div class="up-wrap">{body}</div></div>{toast}'
                          f'<script>{ui.SWIPE_JS}</script><script>{ui.FILTERBOX_JS}</script><script>{ui.UPDATE_JS}</script>',
                   active=PATH, acts=acts)


def handle_check(form):
    """`POST /update/check` 의 몸통 — (B) 공개 설치면 `check_now()`(fetch 20초 안), (A)·모름은 다시 읽기라 할 일이 없다.
    `(HTTP 코드, {"ok", "branch", "error"})`. 화면은 303 으로 `/update?checked=1` 을 다시 연다."""
    started = time.time()
    kind = updateinfo.branch()["kind"]
    got = updateinfo.check_now() if kind == updateinfo.PUBLIC else None
    err = (got or {}).get("error") or ""
    return 200, {"ok": not err, "branch": kind, "error": err, "took": round(time.time() - started, 2)}

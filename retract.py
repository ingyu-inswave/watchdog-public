"""해소된 폰 알림 거두기(이슈 #2354, spec `specs/2026-12-04-ntfy-retract-design.md`).

폰 알림은 쌓이기만 했다 — 사람이 콘솔·CLI·세션 대리·기본값 자동 확정 같은 다른 길로 이미 처리한 알림이
알림판에 남아 지금 봐야 할 것을 가렸다. tick 이 5분마다 `sweep` 을 돌려, 요구 알림 다섯 종류(`RETRACT_KINDS`)
가운데 해소된 것을 발송처의 거두기 함수(`notify.clearer`, 웹 푸시는 대기열의 `closeTags`)로 치우고 원장
`notification.cleared_at` 에 적는다. 표지는 발송 때 `notify._send_row` 가 싣는 `n<원장 행 id>` 다.

**모르면 거두지 않는다.** 잘못 거두면 사람이 할 일이 폰에서 사라진다 — 이 기능의 유일한 위험이다. 그래서
`resolved` 는 spec 5절 표의 모양만 판정하고, 표에 안 맞는 모양은 전부 거짓이다.

이슈 #2355(spec `specs/2026-12-04-ntfy-retract-four-design.md`)가 판정 없음이던 네 모양에 판정을 더했다 — 플러그인이
등록한 판정(`notify.resolver_for`, Claude 로그인 만료·마감 임박), 권한 요청 마감(터미널 넘김), 묶음 결정 알림, 머지 뒤 push·
배포 실패. 원장에 근거가 없던 둘(묶음 결정·머지 뒤 실패)은 발송 때 `notification.refs` 에 근거를 싣는다.

이슈 #20072(판단 15·21)가 확인 요청(`report_ask`)에 판정을 더했고, 시스템이 막은(`SYSTEM_GATES`) 할 일 행도 해소되면
`cleared_at` 을 적게 했다 — 폰 상태 카드가 `cleared_at IS NULL` 로 「끝나지 않은 할 일」을 센다."""
import datetime
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse

import config
import notify
import state
import tracker

RETRACT_KINDS = ("decision", "watch_fail", "perm_ask", "blocked", "merge_fail", "report_ask", "recheck")
# 시스템이 고른 게이트(조용시간·몰림·간격 늘림·dedup) — 폰에 안 나갔어도(sent=0) 할 일이라 해소를 적는다(판단 15).
# 사람이 고른 게이트(mute·minprio·notice·suppress 사유)는 넣지 않는다 — 사람이 「보내지 마라」고 한 행이다.
SYSTEM_GATES = ("quiet", "burst", "backoff", "dedup")
WINDOW_DAYS = 7                       # 이보다 오래된 알림은 다시 보지 않는다
MAX_PER_SWEEP = 50                    # 쓸기 한 번에 거두기를 쏘는 행 수 상한 — 남은 행은 다음 tick 이 본다
FROM_KEY = "notify.clear_from_id"     # 쓸기 시작점 — 이 id 뒤 행부터 표지가 있다(배포 뒤 첫 tick 이 적는다)

# 막힌 자동 수리·배치 세션 알림(`tick.check_repairs`, 이슈 #20277) — 지금 막힌 것의 표 `{열쇠: dedup}` 와 그 dedup 의 머리
REPAIR_KEY = "notify.repair_stuck"
REPAIR_HEAD = "repair_stuck:"

# 집 때문에 선 머지 알림(`linepump._tell_away`, 이슈 #20676) — 지금 선 집의 표 `{집: {since, dedup, told}}` 와 그 dedup 의 머리
AWAY_KEY = "notify.merge_away"
AWAY_HEAD = "merge_away:"

_DECISION_URL = re.compile(r"/(?:decisions\?d=|secret/|proof-ask/)(\d+)\Z")     # 제 화면이 있는 카드의 알림은 그 화면으로 간다(`tracker.decision_path`)
_MERGE_TITLE = re.compile(r"(.+?): #(\d+) (\S+)\Z")     # merge_worker `_notify` 꼴 `<라벨>: #<iid> <branch>`
# 머지된 **뒤의** 실패(merge_worker `_deploy_after_drain`·`_push_after_drain`) — 머지 요청은 이미 merged 라 머지
# 판정으로는 바로 「해소」로 읽힌다. 그래서 머지 판정을 안 타고, 발송 때 실은 머지 요청(`refs.merge_request`)의 머지
# sha 가 origin 에 올라갔나·배포에 담겼나로 잰다(`_after_merge`, 이슈 #2355). 근거가 없으면(옛 행) 판정 없음.
_AFTER_MERGE_LABELS = ("배포 실패", "배포 되돌림", "배포 대기", "배포 수리 이슈 실패", "push 실패")
GIT_TIMEOUT_S = 10
# 상태 맵을 「새것」으로 믿는 창 — tick 두 주기(`tick.PERIOD_SEC` 300초). 맵의 마지막 성공 조회 시각은 맵 파일
# mtime 이다(`check_agents` 가 성공 조회마다 같은 맵이어도 다시 쓰고, 실패한 회차는 안 쓴다 — 이슈 #2355).
AGENTS_FRESH_S = 2 * 300


def _issue_done(conn, iid):
    if iid is None:
        return False
    r = conn.execute("SELECT state FROM issue WHERE id=?", (iid,)).fetchone()
    return r is not None and r["state"] == "done"


def _later_ok(conn, row, where, args):
    """이 행보다 뒤(id 큰) `watch_ok` 행 가운데 조건에 맞는 것이 있나."""
    return conn.execute(f"SELECT 1 FROM notification WHERE kind='watch_ok' AND id>? AND {where} LIMIT 1",
                        (row["id"], *args)).fetchone() is not None


def _refs(row):
    """원장 `refs` 칸(발송 때 실은 판정 근거, 이슈 #2355) → dict. 비었거나 깨졌거나 객체가 아니면 빈 dict(근거 없음)."""
    try:
        got = json.loads((row["refs"] if "refs" in row.keys() else "") or "")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _ids(value):
    """정수 id 목록이면 그대로, 아니면 None(bool 은 정수로 안 친다)."""
    if not isinstance(value, list) or not value:
        return None
    if not all(isinstance(v, int) and not isinstance(v, bool) for v in value):
        return None
    return value


def _decision_open(conn, did):
    r = conn.execute("SELECT state FROM issue_decision WHERE id=?", (did,)).fetchone()
    return r is not None and r["state"] == "open"


def _decision(conn, row):
    url = row["url"] or ""
    m = _DECISION_URL.search(url)
    if m:
        return not _decision_open(conn, int(m.group(1)))
    if url.endswith("/decisions"):
        # 여러 결정을 묶은 알림(`hold_review`·`disposition`, 이슈 #2355) — 발송 때 실은 덮은 결정이 **모두** 열려 있지
        # 않으면 해소. 근거가 없으면(옛 행) 판정 없음.
        dids = _ids(_refs(row).get("decisions"))
        return dids is not None and not any(_decision_open(conn, d) for d in dids)
    return False


def _check_over(row, name):
    """발송 때 실은 점검 `name` 이 이제 실패가 아닌가(이슈 #20886) — 자체 점검의 상태 파일로 본다. 알림 뒤에 적힌 파일이어야 믿는다: 울린 그 회차의
    상태는 알림보다 늦게 적힌다. 등록에서 뺀 PC 는 칸이 없어 끝난 것이다. 못 읽으면 판정 없음."""
    at = _mtime_iso(config.SELFCHECK_STATE_PATH)
    if at is None or at <= (row["at"] or ""):
        return False
    st = state.load(config.SELFCHECK_STATE_PATH)
    return bool(st) and (st.get(name) or {}).get("status") != "fail"


def _watch_fail(conn, row):
    name = _refs(row).get("check")
    if isinstance(name, str):
        # PC 의 「n시간째」와 메모리 글(selfcheck._busy_step) — 메모리만 풀린 때는 복구 알림이 없어 제목이나 주소로 짝지을 수 없다
        return _check_over(row, name)
    url, title = row["url"] or "", row["title"] or ""
    if re.search(r"/retention(?:\?pc=[^#]*)?#", url):
        # 한 자리의 크기 알림과 정리 잡 알림이 같은 주소(`#<키>`)를 쓴다 — 제목 끝말로 짝을 가른다(retention.apply_alerts).
        # `#unlisted` 는 여러 곳의 묶음이라 복구 알림 하나와 짝지을 수 없다 → 판정 없음.
        if url.split("#", 1)[1] == "unlisted" or not title.startswith("🔴 보관: "):
            return False
        want = " 크기 정상" if title.endswith(" 상한 넘음") else " 정리 잡 정상"
        return _later_ok(conn, row, "url=? AND substr(title, ?)=?", (url, -len(want), want))
    if "/rules?repo=" in url:
        # 규칙 「고칠 것」 알림(selfcheck.rules_round) — 몫마다 주소가 하나고 복구 알림이 같은 주소로 나간다. 제목은 ` — ` 를
        # 품어 아래 상시 슬롯 갈래로 가면 짝(`✅ … 복구`)을 영영 못 찾으니 주소로 짝짓는다(이슈 #20293).
        return title.startswith("🔴 ") and _later_ok(conn, row, "url=?", (url,))
    if url.endswith("/settings?at=speed.alert_s") or "/settings?at=gate.alert_min&gate=" in url:
        # 느려짐 점검(selfcheck.speed_round, 이슈 #20671)과 게이트 시간 점검(gate_round, 이슈 #20816 — 저장소마다 주소가 다르다) — 복구
        # 제목이 `✅ 복구: …` 꼴이 아니라 주소로 짝짓는다.
        return title.startswith("🔴 ") and _later_ok(conn, row, "url=?", (url,))
    if not title.startswith("🔴 "):
        return False                  # 실행기 꺼짐·로그인 만료 같은 다른 모양 — 판정 없음
    rest = title[len("🔴 "):]
    if " — " in rest:                 # 상시 슬롯(edgesquare `latest_slot`) `🔴 <head> — …`
        want = f"✅ {rest.split(' — ', 1)[0]} 복구"
        return _later_ok(conn, row, "substr(title, 1, ?)=?", (len(want), want))
    return _later_ok(conn, row, "title=?", (f"✅ 복구: {rest}",))    # 자체 점검 `🔴 <name>`


def _perm_ask(conn, row, now, agents_state, agents_at):
    """첫 알림·다시 알림은 요청이 끝났을 때(`permask.is_gone` — 맥박은 5분까지 봐준다), 마감 알림은 이슈 카드면 늦은 답이나 이슈
    닫힘, 그 밖(터미널 넘김)이면 세션으로 잰다. 이슈 카드의 마감 알림만 원장에 이슈가 실린다(`permask._notify_card_expired`)."""
    head, _, tail = (row["dedup"] or "").partition(":")
    rid = _int(tail)
    if head in ("perm_ask", "perm_ask_again"):
        import permask      # 지연 import — 화면 모듈(`ui`)을 끌고 온다
        return permask.is_gone(conn, rid, datetime.datetime.fromisoformat(now))
    if head == "perm_ask_expired" and row["issue_id"] is not None:
        r = conn.execute("SELECT answers FROM perm_ask WHERE id=?", (rid,)).fetchone()
        return (r is not None and r["answers"] != "") or _issue_done(conn, row["issue_id"])
    if head == "perm_ask_expired":
        return _handover(conn, row, now, rid, agents_state, agents_at)
    return False


def _map_fresh(row, now, agents_at):
    """상태 맵이 새것인가 — 마지막 성공 조회(`agents_at`)가 알림 행보다 뒤이고 지금에서 `AGENTS_FRESH_S` 안이다.
    `check_agents` 는 조회가 실패하면 맵을 안 고치므로 낡은 맵은 세션이 뜨기 전 것일 수 있다."""
    if not agents_at:
        return False
    try:
        floor = (datetime.datetime.fromisoformat(now)
                 - datetime.timedelta(seconds=AGENTS_FRESH_S)).isoformat(timespec="seconds")
        datetime.datetime.fromisoformat(agents_at)
    except (TypeError, ValueError):
        return False
    return agents_at > (row["at"] or "") and agents_at >= floor


def _handover(conn, row, now, rid, agents_state, agents_at):
    """권한 요청 마감 뒤 터미널 넘김 — `perm_ask.session_id` 의 앞 8자(알림 본문 `claude attach <id8>`)로 잇는다.

    관제소가 아는 세션(`tracker.session_of_sid` 행이 있다)만 판정한다 — 모르는 세션·빈 세션 id 는 판정 없음.
    맵이 새것이면(`_map_fresh`) 그 세션을 쥐고 있을 때(상태가 무엇이든 — 승인을 기다리는 세션은 턴 안이라 `working`
    으로 보인다) 거두지 않고, 없으면 끝났다(해소). 맵이 비었거나 낡았으면 「모름」이라 세션의 이슈가 `done` 일 때만
    거둔다."""
    r = conn.execute("SELECT session_id FROM perm_ask WHERE id=?", (rid,)).fetchone()
    sid = (r["session_id"] if r is not None else "") or ""
    if not sid[:8]:
        return False
    sess = tracker.session_of_sid(conn, sid)
    if sess is None:
        return False
    st = agents_state or {}
    if st and _map_fresh(row, now, agents_at):
        return sid[:8] not in st
    return _issue_done(conn, sess["issue_id"])


def _session_blocked(conn, row, agents_state):
    """맵이 그 세션을 아직 막혔다고 하면 거두지 않는다(이슈가 닫혔어도). 맵이 비면 「모름」이라 이슈가 닫혔을 때만 거둔다 —
    에이전트 데몬 재시작 때 맵이 한 주기 통째로 빈다(`claude_run.ended_transitions`).
    물음 알림(`blocked:`)은 맵이 `blocked` 인 동안, 멈춤 알림(`still:`)은 `still` 인 동안만 남는다(이슈 #20698). 답을 못 받은 채 스스로
    깼다 멈춘 세션은 맵이 `blocked` 그대로다(`stuck._unanswered`). 같은 세션이 다른 것을 물어 새 알림이 갔으면 앞 물음은 끝났다."""
    head, bg = (row["dedup"] or "").split(":")[:2]
    st = agents_state or {}
    if st.get(bg) == head:
        return head == "blocked" and conn.execute(
            "SELECT 1 FROM notification WHERE kind='blocked' AND dedup LIKE ? AND dedup<>? AND id>? AND (sent=1 OR gate<>'') LIMIT 1",
            (f"blocked:{bg}%", row["dedup"], row["id"])).fetchone() is not None
    if st:
        return True
    return _issue_done(conn, row["issue_id"])


def _table(conn, key):
    """설정에 든 JSON 사전. 아직 적은 적이 없거나 못 읽으면 None(모름)."""
    try:
        got = json.loads(tracker.setting_get(conn, key, ""))
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def repairs_stuck(conn):
    """지금 막힌 자동 수리·배치 세션의 표 `{열쇠: dedup}`, 모르면 None."""
    return _table(conn, REPAIR_KEY)


def away_homes(conn):
    """지금 집 때문에 머지가 선 집의 표, 모르면 None."""
    return _table(conn, AWAY_KEY)


def _merge_moves(conn, row):
    """그 집이 표에서 빠졌나 — 다시 움직였거나, 또 서서 새 알림이 맡는다."""
    now = away_homes(conn)
    return now is not None and row["dedup"] not in [v["dedup"] for v in now.values()]


def _repair_stuck(conn, row):
    """그 막힘이 표에서 빠졌나 — 풀렸거나, 풀렸다가 다시 막혀 새 알림이 맡는다."""
    now = repairs_stuck(conn)
    return now is not None and row["dedup"] not in now.values()


def _merge_url(url):
    """머지 갈래 알림 주소인가 — 질의·조각을 뗀 경로가 `/merge` 로 끝난다. 옛 행(맨 `/merge`)과 저장소를 실은 새 행
    (`/merge?repo=<낱말>`, 이슈 #20179 판 6 — `scope.list_url`)을 같이 받고 `/merges`·`/merge/x` 는 안 받는다."""
    return urllib.parse.urlsplit(url or "").path.endswith("/merge")


def _merge(conn, row):
    m = _MERGE_TITLE.match(row["title"] or "")
    iid = row["issue_id"]
    if (not m or iid is None or int(m.group(2)) != iid or not _merge_url(row["url"])
            or (row["dedup"] or "").startswith("merge_uncertain:")):
        return False
    if m.group(1) in _AFTER_MERGE_LABELS:
        return _after_merge(conn, row, m.group(1))
    branch, at = m.group(3), row["at"]
    last = conn.execute("SELECT * FROM merge_request WHERE issue_id=? AND branch=? AND created<=?"
                        " ORDER BY created DESC, id DESC LIMIT 1", (iid, branch, at)).fetchone()
    if last is not None and last["state"] in ("merged", "canceled"):
        return True
    if conn.execute("SELECT 1 FROM merge_request WHERE issue_id=? AND branch=? AND created>? LIMIT 1",
                    (iid, branch, at)).fetchone() is not None:
        return True                   # 사람이 다시 등록했다
    if last is not None and last["state"] == "failed" and _failure_superseded(conn, dict(last)):
        return True                   # 머지 큐 화면이 「해소」로 보는 실패 — 브랜치 끝이 다른 머지로 base 에 들었다
    # 이슈 상태로는 거두지 않는다 — 머지 큐 등록이 곧 인계라 이슈는 등록 때 닫히고, 실패 알림은 닫힌 이슈에 온다.
    return False


def _failure_superseded(conn, req):
    """실패한 머지 요청을 머지 큐 화면과 같은 잣대(`merge_queue.superseded_fn`)로 해소라 보나(이슈 #20462).

    버린 브랜치의 실패는 위 두 갈래(그 요청이 머지·취소됨, 같은 브랜치 재등록)로는 영영 안 거둬진다 — 일은 다른 이름의
    브랜치로 착지했다(큐 2675: `pan4` 끝이 `p4-3` 머지로 main 에 들었다). 화면·`merge-status` 는 그 실패를 이슈 #20405 부터
    「해소」로 접는데 폰 카드는 「머지 실패」로 남겨 둘이 갈렸다. 이슈 상태가 아니라 실패한 그 브랜치 끝이 base 에 들었나를
    git 으로 재니 「이슈 닫힘으로는 안 거둔다」를 깨지 않는다. 못 재면(`branch_in_base` 가 None) 접지 않는다 — 모르면 거두지 않는다.
    같은 이름 브랜치의 행 전부(저장소 무관 — 저장소 오판별 해소 규칙이 다른 저장소의 머지를 본다)로 판정을 만든다."""
    import merge_queue   # 지연 import — 무겁다. 해소 판정 하나만 빌린다
    peers = [dict(r) for r in conn.execute("SELECT * FROM merge_request WHERE branch=?", (req["branch"],))]
    return merge_queue.superseded_fn(peers)(req) is True


def _after_merge(conn, row, label):
    """머지 뒤 push·배포 실패(이슈 #2355) — 발송 때 실은 머지 요청(`refs.merge_request`)의 저장소 spec 과 머지 sha 로
    잰다. 하나라도 못 구하면(근거 없음·요청 행 없음·이슈가 안 맞음·머지 sha 없음·모르는 저장소) 판정 없음.

    - push 실패: `git merge-base --is-ancestor <sha> origin/<base>` 가 0 — 다음 push 가 그 머지를 올렸다.
    - 배포 실패·배포 되돌림·배포 대기·배포 수리 이슈 실패: 배포하는 저장소이고 배포 표(`deploymark.read`)가 그 sha 를 「배포됨」으로 가른다 — 다음 배포가 끝까지
      지났고 그 머지를 담았다.
    알림은 그 패스의 마지막 행에 붙는다 — 마지막 머지가 올라갔으면 앞 머지도 올라갔다(같은 base 의 일렬)."""
    rid = _refs(row).get("merge_request")
    if not isinstance(rid, int) or isinstance(rid, bool):
        return False
    r = conn.execute("SELECT * FROM merge_request WHERE id=?", (rid,)).fetchone()
    if r is None or r["issue_id"] != row["issue_id"]:
        return False
    req = dict(r)
    import links      # 지연 import — links 는 화면 모듈을 끌고 온다. 머지 sha 규약(`merge_sha_of`)만 빌린다
    sha = links.merge_sha_of(req)
    spec = config.merge_repo(req["repo"])
    path = (spec or {}).get("path") or ""
    if not sha or not path:
        return False
    if label == "push 실패":
        base = spec.get("base") or ""
        if not base:
            return False
        try:
            p = subprocess.run(["git", "-C", path, "merge-base", "--is-ancestor", sha, f"origin/{base}"],
                               capture_output=True, timeout=GIT_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError):
            return False
        return p.returncode == 0
    import deploymark
    import merge_worker   # 지연 import — 무겁다. 배포하는 저장소인지(`deploy_spec`)만 빌린다
    if not merge_worker.deploy_spec(spec):
        return False
    mark = deploymark.read()
    if mark is None:
        return False
    got = deploymark.deployed_split(path, mark["sha"], [sha])
    return got is not None and sha in got[0]


def _report_ask(conn, row):
    """확인 요청(판단 21) — 알림 뒤 사람이 그 이슈에 대화 글을 보냈거나(`issue_session_chat` 의 `state='sent'`, 예약대로 관제소가
    보낸 글 `via='sched'` 는 빼고 — 이슈 #20289), 그 이슈를 열었거나(`issue_seen`, 사람 아무나), 이슈가 끝났으면 해소. 이슈가
    없으면 판정 없음."""
    iid, at = row["issue_id"], row["at"] or ""
    if iid is None:
        return False
    if conn.execute("SELECT 1 FROM issue_session_chat WHERE issue_id=? AND state='sent' AND via<>'sched' AND created>? LIMIT 1",
                    (iid, at)).fetchone() is not None:
        return True
    if conn.execute("SELECT 1 FROM issue_seen WHERE issue_id=? AND seen_at>? LIMIT 1", (iid, at)).fetchone() is not None:
        return True
    return _issue_done(conn, iid)


def _recheck(conn, row):
    """챙길 차례(이슈 #20147, 규칙 하) — 발송 때 실은 `refs.recheck`(이슈 → 그때의 다시 챙길 날)의 이슈가 **모두** 챙겨졌으면 해소.
    챙겼다 = 행이 없거나, 닫혔거나, 다시 챙길 날이 지워졌거나(`wait_since` 빔), 날짜가 실은 값과 다르다(다시 잡았다). 글만 고친
    것은 챙긴 것이 아니다. 근거가 없거나 꼴이 아니면 판정 없음."""
    got = _refs(row).get("recheck")
    if not isinstance(got, dict) or not got:
        return False
    for key, at in got.items():
        iid = _int(str(key))
        if iid < 0 or not isinstance(at, str):
            return False
        r = conn.execute("SELECT state, archived_until, wait_since FROM issue WHERE id=?", (iid,)).fetchone()
        if r is not None and r["state"] != "done" and r["wait_since"] and (r["archived_until"] or "") == at:
            return False
    return True


def _int(text):
    try:
        return int(text)
    except ValueError:
        return -1


def resolved(conn, row, now, agents_state, agents_at=None):
    """원장 행 하나가 해소됐나(spec 5절 표). 표에 안 맞는 모양은 거짓 — 모르면 거두지 않는다.

    `now` 는 원장 공통 로컬 ISO 문자열, `agents_state` 는 세션 상태 맵(bg → 상태). 빈 맵이면 세션 막힘은 「모름」이다.
    `agents_at` 은 그 맵의 마지막 성공 조회 시각(같은 꼴, 모르면 None) — 터미널 넘김은 새 맵에서만 「없다」를 믿는다.

    거두기 종류의 행에 플러그인이 등록한 해소 판정(`notify.resolver_for`, 이슈 #2355)이 맞으면 그것이 먼저고 그 답이
    끝이다 — True 만 해소, 거짓·예외·bool 밖 값은 판정 없음."""
    kind = row["kind"]
    if kind in RETRACT_KINDS:
        fn = notify.resolver_for(row["dedup"] or "")
        if fn is not None:
            try:
                return fn(dict(row), now) is True
            except Exception as e:  # noqa: BLE001 — 플러그인 판정의 고장은 판정 없음이다
                print(f"[retract] 해소 판정 실패 n{row['id']}: {type(e).__name__}: {e}", file=sys.stderr)
                return False
    if kind == "decision":
        return _decision(conn, row)
    if kind == "watch_fail":
        return _watch_fail(conn, row)
    if kind == "perm_ask":
        return _perm_ask(conn, row, now, agents_state, agents_at)
    if kind == "blocked" and (row["dedup"] or "").startswith(("blocked:", "still:")):
        return _session_blocked(conn, row, agents_state)
    if kind == "blocked" and (row["dedup"] or "").startswith(REPAIR_HEAD):
        return _repair_stuck(conn, row)
    if kind == "blocked" and (row["dedup"] or "").startswith(AWAY_HEAD):
        return _merge_moves(conn, row)
    if kind in ("merge_fail", "blocked"):
        return _merge(conn, row)
    if kind == "report_ask":
        return _report_ask(conn, row)
    if kind == "recheck":
        return _recheck(conn, row)
    return False


def _mtime_iso(path):
    """파일 mtime → 원장 꼴 로컬 ISO 글. 못 읽으면 None."""
    try:
        return datetime.datetime.fromtimestamp(os.stat(path).st_mtime).isoformat(timespec="seconds")
    except (OSError, ValueError, OverflowError):
        return None


def _clearers():
    """켠 발송처 가운데 거두기 함수가 등록된 것 [(이름, clear)]."""
    return [(n, fn) for n in notify.enabled_sinks() if (fn := notify.clearer(n)) is not None]


def sweep(conn, now=None, agents_state=None, agents_at=None, kinds=RETRACT_KINDS):
    """해소된 알림을 거두고 로그 줄 목록을 돌려준다(tick 이 `check_agents` 뒤에 부른다).

    1. 켠 발송처에 거두기 함수가 하나도 없으면 아무것도 안 한다.
    2. 시작점 `notify.clear_from_id` 가 비면 지금 `MAX(id)` 를 적고 이번엔 돌아간다 — 표지 없이 나간 옛 행에 거두기를
       쏘지 않는다(배포 뒤 첫 tick 이 적는다).
    3. 후보는 시작점 뒤·발송됨·아직 안 거둠·`RETRACT_KINDS`·`WINDOW_DAYS` 안의 행이다. 시스템이 막은 행(sent=0, `SYSTEM_GATES`)도
       보되 거두기는 안 쏜다 — 나간 알림이 없으니 해소면 `cleared_at` 만 적고, 거두기 실패·`MAX_PER_SWEEP` 에 묶이지 않는다.
    4. `resolved` 가 참인 행만 거두기 함수(들)에 `n<id>` 를 넘기고, **켠 거두기 함수가 모두** True 면 `cleared_at = now`. 하나라도 실패한 행은
       다음 tick 이 다시 본다(이슈 #2406 — 웹 푸시는 대기열에 넣기만 해도 True 라, 하나만 봐서는 다른 발송처의 재시도가 사라진다). 한 번 실패(False·예외)한 거두기 함수는 이번 쓸기에서 더 안 부르고, 거두기를 쏘는 행은
       `MAX_PER_SWEEP` 까지다. 한 행의 예외는 그 행만 건너뛴다.

    `agents_state` 를 안 주면 `config.AGENTS_STATE_PATH` 를 읽고, 그 파일 mtime 을 마지막 성공 조회 시각(`agents_at`)으로
    쓴다(못 읽으면 빈 맵·시각 없음 — 막힘·터미널 넘김 판정은 「모름」).

    5. 거두기 함수에 `flush` 속성이 있으면 끝에 한 번 부른다(`_flush`, 이슈 #2428) — 거둘 표지를 모아 한 번에 보내는 발송처(웹 푸시)의 자리다.

    `kinds` 는 후보 종류를 `RETRACT_KINDS` 안에서 좁힌다 — 결정에 답한 직후의 거두기(`clear_decisions_soon`)가
    `("decision",)` 만 본다."""
    kinds = tuple(k for k in kinds if k in RETRACT_KINDS)
    fns = _clearers()
    if not fns or not kinds:
        return []
    now = now or notify._now()
    start = tracker.setting_get(conn, FROM_KEY, "")
    if not start.isdigit():
        top = conn.execute("SELECT MAX(id) FROM notification").fetchone()[0] or 0
        tracker.setting_set(conn, FROM_KEY, str(top))
        return [f"거두기 시작점: 원장 id {top} 뒤부터 거둔다"]
    since = (datetime.datetime.fromisoformat(now)
             - datetime.timedelta(days=WINDOW_DAYS)).isoformat(timespec="seconds")
    marks = ",".join("?" * len(kinds))
    gates = ",".join("?" * len(SYSTEM_GATES))
    rows = [dict(r) for r in conn.execute(
        f"SELECT * FROM notification WHERE id>? AND (sent=1 OR gate IN ({gates})) AND cleared_at IS NULL"
        f" AND kind IN ({marks}) AND at>=? ORDER BY id", (int(start), *SYSTEM_GATES, *kinds, since))]
    if rows and agents_state is None:
        agents_state = state.load(config.AGENTS_STATE_PATH)
        agents_at = _mtime_iso(config.AGENTS_STATE_PATH)
    out, live, tried = [], list(fns), 0
    for row in rows:
        held = not row["sent"]              # 시스템이 막은 행 — 폰에 나간 알림이 없다
        if not held and (not live or tried >= MAX_PER_SWEEP):
            continue                        # 거두기를 더 못 쏜다 — 남은 나간 행은 다음 tick 이 본다
        try:
            if not resolved(conn, row, now, agents_state, agents_at):
                continue
            if held:
                conn.execute("UPDATE notification SET cleared_at=? WHERE id=?", (now, row["id"]))
                conn.commit()
                out.append(f"해소 표시 n{row['id']} {row['kind']} {row['title'][:60]}")
                continue
            tried += 1
            seq = f"n{row['id']}"
            for name, fn in list(live):
                try:
                    done = bool(fn(seq))
                except Exception as e:  # noqa: BLE001 — 발송처 하나의 실패가 다른 발송처를 막지 않는다
                    print(f"[retract] {name} 거두기 실패 {seq}: {type(e).__name__}: {e}", file=sys.stderr)
                    done = False
                if not done:
                    # 한 번 실패한 발송처는 이번 쓸기에서 더 안 친다 — 서버가 죽었으면 행마다 시한을 기다리게 된다.
                    live.remove((name, fn))
            if len(live) < len(fns):        # 이 행이나 앞 행에서 실패한 발송처가 있다 — 그 발송처는 이 행을 아직 안 거뒀다
                continue
            conn.execute("UPDATE notification SET cleared_at=? WHERE id=?", (now, row["id"]))
            conn.commit()
            out.append(f"거둠 {seq} {row['kind']} {row['title'][:60]}")
        except Exception as e:  # noqa: BLE001 — 한 행의 고장이 나머지 행을 막지 않는다
            out.append(f"거두기 건너뜀 n{row['id']}: {type(e).__name__}: {e}")
    _flush(fns)
    return out


def _flush(fns):
    """모아 둔 거두기를 지금 보낸다. 거둘 행이 없던 쓸기에서도 부른다 — 지난번에 못 보낸 것이 남았을 수 있다."""
    for name, fn in fns:
        go = getattr(fn, "flush", None)
        if go is None:
            continue
        try:
            go()
        except Exception as e:  # noqa: BLE001 — 남은 표지는 다음 쓸기가 다시 보낸다
            print(f"[retract] {name} 모아 거두기 실패: {type(e).__name__}: {e}", file=sys.stderr)


def _clear_decisions_now():
    """결정 알림만 한 번 쓴다 — 제 연결을 열고 닫는다(답 요청의 연결은 이미 닫혔을 수 있다)."""
    try:
        conn = tracker.connect()
        try:
            for line in sweep(conn, agents_state={}, kinds=("decision",)):
                print(f"[retract] {line}", file=sys.stderr, flush=True)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001 — 거두기 실패는 답을 안 막는다. 다음 tick 쓸기가 다시 본다
        print(f"[retract] 답 직후 거두기 실패: {type(e).__name__}: {e}", file=sys.stderr, flush=True)


def clear_decisions_soon():
    """결정에 답한 직후 그 결정의 폰 알림을 거둔다(이슈 #2411) — tick 쓸기(5분)를 기다리지 않는다.

    답 요청이 발송처를 기다리지 않게 스레드로 돈다. 데몬이 아닌 스레드라, 한 번 돌고 끝나는 프로세스(배치의 기본값
    자동 확정)도 거두기를 마치고 끝난다 — 길어야 발송처 시한(웹 푸시 5초) 하나다(한 번 실패한 발송처는 더 안 친다).
    켠 발송처에 거두기 함수가 없으면(시험, 거두기 없는 발송처) 스레드를 띄우지 않고 None. 무엇을 거둘지는 쓸기와 같은
    판정(`resolved`)이라 답한 결정 말고도 이미 해소된 결정 알림이 함께 거둬질 수 있다 — 어차피 다음 tick 이 거둘 것들이다."""
    if not _clearers():
        return None
    t = threading.Thread(target=_clear_decisions_now, name="retract-decision", daemon=False)
    t.start()
    return t

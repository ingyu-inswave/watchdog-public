"""pcs — PC 등록부: 관제소가 무거운 실행과 세션을 나눠 보내는 PC 들의 `pc` 표(이슈 #20228 판 2, 설계서
`specs/2026-12-10-pc-pool-20228-design.md`).

이 모듈은 **등록부**다 — 폼 글을 검증해 칸 사전으로 바꾸고(`validate`), 표를 읽고 쓰고(`rows`·`get`·`add`·`update`·`delete`),
PC 를 일정 시간 빼 두거나 다시 켠다(`set_off`·`set_on`·`parse_for`·`is_off`).

그 위에 **ssh 한 번 부르기**(`call`)와 **표본 정리·「일을 받나」 판정**(`normalize`·`local_sample`·`overloaded`·`reasons`·`board`)이 있다.
표본을 주기로 재는 스레드(`Sampler`·`start_thread`)가 `pcs.json` 을 쓰고, 알림·화면은 그 파일과 `current_board` 를 읽는 다른 몫이다. 표본 못 쟀음은 어디서나 `sample=None` 이다 —
`overloaded` 로 안 세고 `reasons` 가 안 쟀음 까닭을 낸다.

`now` 는 늘 epoch 초(float)로 받고, 표에 적는 시각 글(`created`·`updated`·`off_at`)은 여기서 로컬 `_now()` 꼴로 만든다.
ssh 대상은 옵션 모양(`-o…`)을 못 쓰게 첫 글자를 영숫자로 묶는다 — 폼에서 온 글이 ssh 인자로 가기 때문이다.
"""
import collections
import concurrent.futures
import copy
import datetime
import ipaddress
import json
import math
import os
import re
import shlex
import socket
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse

import boxstat
import config
import heavyline
import mirror
import owner
import pcaddr
import pcagent
import pcnet
import pcperf
import wdhome

JOBS = ("run", "session")
ON_MODES = ("always", "sometimes")
SEATS_MAX = 64              # 세션 자리의 위끝. 작업자 넷에 산 세션 100 이 합격선이라 한 PC 에 25 는 들어야 한다
OFF_UNTIL_ON = -1           # off_until 의 「다시 켤 때까지」 표지
FIELDS = ("name", "ssh", "slots", "jobs", "session_slots", "on_mode", "rank",
          "only_on_power", "only_on_net", "wd_dir", "net_cap_gb", "net_hour_gb", "net_over", "net_max_mbps")
NET_OVER = ("hold", "alert")  # 트래픽 한도를 넘으면 — 새 일을 안 보낸다 | 알리기만(이슈 #20768)
NET_CAP_MAX = 100000          # GB
NET_MAX_TOP = pcagent.NET_MAX_TOP     # 최대 속도의 위끝(Mbps)
_NET_DEFAULTS = {"net_cap_gb": 0, "net_hour_gb": 0, "net_over": "hold", "net_max_mbps": 0}

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
_SSH_RE = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9._-]{0,31}@)?[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
_DIR_RE = re.compile(r"^/[A-Za-z0-9._/-]{1,200}$")
_INT_RE = re.compile(r"^[0-9]+$")
_FOR_RE = re.compile(r"^([0-9]{1,4})([mh])$")
_FOR_MIN, _FOR_MAX = 60, 7 * 24 * 3600      # 빼 두기 길이 — 1분~7일
RUN_CALLERS = ("merge", "batch", "session")                             # 무거운 실행을 부른 쪽(`pc_run.caller`)
RUN_STATES = ("queued", "running", "done", "failed", "cancelled")
RUN_LIVE = ("queued", "running")
RUN_STALE_S = 120           # 부른 쪽이 이보다 오래 소식이 없으면 그 행은 도는 것으로 세지 않는다(부른 쪽이 죽었다)
KIND_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")                        # `fullmatch` 로 쓴다
RUN_ID_RE = re.compile(r"r[0-9]{6}-[0-9]{6}-[0-9a-f]{6}")               # PC 위 실행 id — `fullmatch` 로 쓴다
_RC_RE = re.compile(r"-?[0-9]{1,3}")
_SHA_RE = re.compile(r"[0-9a-f]{0,64}")
_SAME_RE = re.compile(r"[0-9a-f]{32}")                                      # `pc_run.same` — `pcrun` 이 짓는 sha256 앞 32자
_RUN_NOTE_MAX = 300
_RUN_LABEL_MAX = 200
SPEED_DAYS = 14             # 종류·PC 의 빠르기(`line_speed`)는 이 날수 안의 초록 실행으로 잰다
SPEED_KEEP = 20             # (종류, PC)마다 최근 이만큼
SPEED_MIN_S = 540           # 이보다 오래 돈 것만 — 짧은 실행은 골라 돈 표적 시험이라 전체 시험의 빠르기가 아니다
FULL_KIND = "claude-test"   # 세션의 전체 시험으로 세는 `pc_run.kind`(이슈 #20708)
FULL_WINDOW_S = 86400       # 이 안에 끝까지 돈 전체 시험이 있으면 다시 부를 때 묻는다 — 달력 날짜가 아니다(결정 20708.8: 자정을 넘기면 묻지 않던 것)
FULL_MIN_S = 480            # 이만큼 돌아야 끝까지 돈 전체 시험이다 — 짧은 점검이나 `--only` 에서 멈춘 것은 안 센다
WHY_MIN, WHY_MAX = 10, 200  # 다시 도는 까닭의 글자 수 — 모자라면 까닭으로 안 치고, 넘치면 자른다
WHY_HEAD = "다시 도는 까닭: "


class Refused(ValueError):
    """폼·인자가 규칙에 안 맞다. 메시지는 사람에게 그대로 보이는 까닭 한 줄이다."""


def _stamp(now):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(now))


def _int(form, key, lo, hi, label):
    v = form.get(key, "")
    # `[0-9]` 만 받는다 — `str.isdigit` 는 윗첨자·다른 문자판 숫자도 받는다. `$` 는 끝 줄바꿈도 받으니 fullmatch.
    if not isinstance(v, str) or not _INT_RE.fullmatch(v) or not lo <= int(v) <= hi:
        raise Refused(f"{label} 는 {lo}~{hi} 의 정수여야 한다")
    return int(v)


def validate(form):
    """폼 글({칸 이름: 글}) → 정규화한 칸 사전(`FIELDS` 의 키). 어긋나면 `Refused`."""
    name = form.get("name", "")
    if not _NAME_RE.fullmatch(name):
        raise Refused("이름은 영소문자·숫자·`-` 로 24자까지, 첫 글자는 영소문자나 숫자여야 한다")
    ssh = form.get("ssh", "")
    if ssh != "local" and not _SSH_RE.fullmatch(ssh):
        raise Refused("ssh 는 `local` 이거나 `[사용자@]호스트` 꼴이어야 한다")
    if ssh != "local" and name in (HUB, "origin"):      # 함께 쓰는 저장소의 합치기(`sync-pull.sh`)가 그 이름으로 가른다
        raise Refused("hub 와 origin 은 관제소와 GitHub 을 가리키는 말이라 이름으로 못 쓴다")
    jobs = form.get("jobs", "")
    if jobs not in JOBS:
        raise Refused("받는 일은 run 이나 session 이어야 한다")
    on_mode = form.get("on_mode", "")
    if on_mode not in ON_MODES:
        raise Refused("켜 두는 방식은 always 나 sometimes 여야 한다")
    slots = _int(form, "slots", 0, 64, "무거운 시험")          # 0 은 안 받는다, 1 이상은 하나를 받는다
    session_slots = _int(form, "session_slots", 0, SEATS_MAX, "세션 자리")
    if jobs == "run":
        session_slots = 0
    rank = _int(form, "rank", 1, 999, "차례")
    net = form.get("only_on_net", "")
    if net:
        try:
            net = str(ipaddress.IPv4Network(net, strict=False))
        except ValueError:
            raise Refused("대역은 IPv4 대역(`192.0.2.0/24` 꼴)이어야 한다") from None
    wd_dir = form.get("wd_dir", "")
    if wd_dir and not _DIR_RE.fullmatch(wd_dir):
        raise Refused("관제소 디렉터리는 `/` 로 시작하는 절대 경로여야 한다")
    # `0` 은 저장된 「제한 없음」을 그대로 되보내는 부른 쪽의 것이다
    caps = {key: 0 if form.get(key, "") in ("", "0") else _int(form, key, 1, NET_CAP_MAX, label)
            for key, label in (("net_cap_gb", "하루 트래픽 한도"), ("net_hour_gb", "1시간 트래픽 한도"))}
    net_over = form.get("net_over", "") or "hold"
    if net_over not in NET_OVER:
        raise Refused("한도를 넘으면 할 일은 hold 나 alert 여야 한다")
    net_max = 0 if form.get("net_max_mbps", "") in ("", "0") else _int(form, "net_max_mbps", 1, NET_MAX_TOP, "최대 속도")
    return {"name": name, "ssh": ssh, "slots": slots, "jobs": jobs, "session_slots": session_slots,
            "on_mode": on_mode, "rank": rank, "only_on_power": 1 if form.get("only_on_power") == "1" else 0,
            "only_on_net": net, "wd_dir": wd_dir, **caps, "net_over": net_over, "net_max_mbps": net_max}


def rows(conn):
    """모든 PC 행(차례, 이름 순)."""
    return [dict(r) for r in conn.execute("SELECT * FROM pc ORDER BY rank, name")]


def get(conn, name):
    r = conn.execute("SELECT * FROM pc WHERE name=?", (name,)).fetchone()
    return dict(r) if r else None


def _link_free(conn, name):
    """손으로 더한 줄(`pc_link`, 이슈 #20898)과 같은 이름이면 `Refused`."""
    if conn.execute("SELECT 1 FROM pc_link WHERE name=?", (name,)).fetchone():
        raise Refused(f"{name} 은 「PC 에 붙기」에 더한 이름이다 — 다른 이름을 쓰거나 그 줄을 지운다")


def add(conn, fields, now):
    """`validate` 가 낸 칸 사전을 새 행으로. 있는 이름이면 `Refused`. 트래픽 한도와 최대 속도 칸이 빠진 사전에는 공장값을 채운다."""
    ts, fields = _stamp(now), {**_NET_DEFAULTS, **fields}
    _link_free(conn, fields["name"])
    cols = (*FIELDS, "created", "updated")
    try:
        conn.execute(f"INSERT INTO pc({', '.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                     (*(fields[k] for k in FIELDS), ts, ts))
        conn.commit()
    except sqlite3.IntegrityError:
        conn.rollback()
        raise Refused(f"이미 있는 이름이다 — {fields['name']}") from None


def update(conn, name, fields, now):
    """`name` 행의 등록 칸 가운데 `fields` 에 있는 것을 고친다(`created`·빼 두기 칸은 그대로, 이름 칸은 `name` 인자가 정한다). 행이 없으면 False."""
    cols = [k for k in FIELDS if k != "name" and k in fields]
    cur = conn.execute(f"UPDATE pc SET {''.join(k + '=?, ' for k in cols)}updated=? WHERE name=?",
                       (*(fields[k] for k in cols), _stamp(now), name))
    conn.commit()
    return cur.rowcount > 0


def hub_net_max(conn, mbps, now):
    """관제소 PC 의 행에 최대 속도를 적고 그 이름을 돌려준다(`bin/install --net-max`, 이슈 #20768). 행이 없으면 등록 폼의 처음 값으로 만든다."""
    if type(mbps) is not int or not 0 <= mbps <= NET_MAX_TOP:
        raise Refused(f"최대 속도 는 0~{NET_MAX_TOP} 의 정수여야 한다")
    table = rows(conn)
    here = next((r["name"] for r in table if r["ssh"] == "local"), None)
    if here:
        conn.execute("UPDATE pc SET net_max_mbps=?, updated=? WHERE ssh='local'", (mbps, _stamp(now)))
        conn.commit()
        return here
    base = re.sub(r"[^a-z0-9]+", "-", socket.gethostname().split(".")[0].lower()).strip("-")[:20] or "console"
    taken = {r["name"] for r in table} | {mirror.LOOP} | {r[0] for r in conn.execute("SELECT name FROM pc_link")}
    name, n = base, 1
    while name in taken:
        name, n = f"{base}-{(n := n + 1)}", n
    import pcpick
    import tracker
    # 행이 없던 관제소 PC 는 세션을 받고 있었다 — 처음 값 「무거운 실행만」이 사람이 고른 것으로 읽힐 자리에서는 「세션까지」로 만든다(`pcpick.plant_local`)
    jobs = "session" if tracker.setting_get(conn, pcpick.PLANTED) or any(r["jobs"] == "session" for r in table) else "run"
    add(conn, validate({"name": name, "ssh": "local", "slots": "1", "jobs": jobs, "session_slots": "0", "on_mode": "always",
                        "rank": str(min(999, max((r["rank"] for r in table), default=0) + 1)), "net_max_mbps": str(mbps)}), now)
    return name


def delete(conn, name):
    cur = conn.execute("DELETE FROM pc WHERE name=?", (name,))
    conn.commit()
    return cur.rowcount > 0


def set_off(conn, name, until, by, now):
    """`name` 을 `until`(epoch, 또는 `OFF_UNTIL_ON`)까지 빼 둔다. `by` 는 누가. 행이 없으면 False."""
    ts = _stamp(now)
    cur = conn.execute("UPDATE pc SET off_until=?, off_by=?, off_at=?, updated=? WHERE name=?",
                       (until, by, ts, ts, name))
    conn.commit()
    return cur.rowcount > 0


def set_on(conn, name, now):
    """빼 둠을 푼다. 행이 없으면 False."""
    cur = conn.execute("UPDATE pc SET off_until=0, off_by='', off_at='', updated=? WHERE name=?",
                       (_stamp(now), name))
    conn.commit()
    return cur.rowcount > 0


def parse_for(text, now):
    """빼 두는 길이 글 → `off_until` 값. `30m`·`3h`(1분~7일), `today`(다음 로컬 00:00), `until_on`(`OFF_UNTIL_ON`)."""
    if text == "until_on":
        return OFF_UNTIL_ON
    if text == "today":
        d = datetime.datetime.fromtimestamp(now).date() + datetime.timedelta(days=1)
        return int(time.mktime(d.timetuple()))
    m = _FOR_RE.fullmatch(text)
    if m:
        secs = int(m.group(1)) * (60 if m.group(2) == "m" else 3600)
        if _FOR_MIN <= secs <= _FOR_MAX:
            return int(now) + secs
    raise Refused("빼 두는 길이는 30m·3h(1분~7일)·today·until_on 중 하나여야 한다")


def is_off(row, now):
    """빼 둔 상태인가 — 끝이 안 정해졌거나(-1) 끝이 아직 안 왔다."""
    return row["off_until"] == OFF_UNTIL_ON or row["off_until"] > now


# ── 콘솔 길 — 설정 폼·`/api/pcs/*` 의 처리(라우트는 `console.py`, 값 꼴은 `pc_view`) ─────────────────

# ── 무거운 실행 원장(`pc_run`, 이슈 #20228 판 3) ─────────────────────────────────

def run_begin(conn, *, repo, kind, caller, label, sha, issue_id, now, came=None, waiter="", line="", same="", src_pc=""):
    """새 실행 한 행(`queued`, 아직 PC 를 안 고름) → 그 행 id. 호출하는 쪽이 `repo`·`kind`·`caller` 꼴을 먼저 거른다.
    `came` 은 한 줄에서 차례를 재는 처음 온 때다(없으면 `now`) — 머지는 요청을 만든 때나 진 뒤 다시 선 때를 준다(`_came`). `waiter`·`line` 은 자리(`lineseat.stand`)만 준다.
    `same` 은 같은 워크트리의 같은 시험인지 가르는 열쇠다(`pcrun` 이 짓는다, `run_fix`). `src_pc` 는 부른 작업자 PC 다('' 면 관제소 PC)."""
    cur = conn.execute(
        "INSERT INTO pc_run(repo, kind, issue_id, caller, label, sha, queued, beat, came, waiter, line, same, src_pc) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (repo, kind, issue_id, caller, label, sha, _stamp(now), int(now), int(now if came is None else came), waiter, line, same, src_pc))
    conn.commit()
    return cur.lastrowid


def run_update(conn, rid, *, now, pc=None, run_id=None, state=None, rc=None, note=None, sha=None):
    """준 칸만 고친다 → 행이 있으면 True. `note` 는 앞 글 뒤에 ` · ` 로 잇는다(앞 글이 비면 그대로). `beat` 는 늘 `now` 로 — 부른 쪽이 살아 있다는 표지.
    `queued` 행의 `pc` 를 비우면 부른 때(`called`)도 지운다 — PC 가 거절해 줄로 돌아온 행이 제 탓도 없이 뒤로 물러서지 않게(`came` 은 그대로).
    자리(`waiter`)면 돌려보낸 PC 와 그때를 `line` 의 `refused` 에 남긴다 — 펌프가 그 PC 를 잠깐 뺀다."""
    row = conn.execute("SELECT pc, state, started, note, came, line, waiter FROM pc_run WHERE id=?", (rid,)).fetchone()
    if row is None:
        return False
    sets = {"beat": int(now)}
    if pc is not None:
        sets["pc"] = pc
    if run_id is not None:
        sets["run_id"] = run_id
    if rc is not None:
        sets["rc"] = rc
    if sha is not None:                 # 줄에서 불린 때에야 잴 커밋을 정하는 실행(`pc-run --ref-late`)
        sets["sha"] = sha
    if note:
        sets["note"] = f"{row['note']} · {note}" if row["note"] else note
    if state is not None:
        sets["state"] = state
        if state == "running":
            sets["rides"] = 0           # 제가 돈다 — 콘솔에 못 닿아 매인 채 혼자 돌기 시작한 행
        if state == "running" and not row["started"]:
            sets["started"] = _stamp(now)
            if row["came"]:                                  # 0 은 이 칸이 생기기 전 행 — 기다린 시간을 모른다
                sets["waited"] = max(0, int(now) - row["came"])
        elif state in ("done", "failed", "cancelled"):
            sets["ended"] = _stamp(now)
    if (state or row["state"]) == "queued" and pc == "":
        sets["called"] = 0
        if row["line"]:                 # 돌다가 줄로 돌아왔다 — 다시 돌 때의 시각으로 재야 빠르기(`line_speed`)와 기다린 초가 맞다
            sets.update(started="", waited=0)
            if row["waiter"] and row["pc"]:
                line = json.loads(row["line"])
                sets["line"] = json.dumps({**line, "refused": {**line.get("refused", {}), row["pc"]: int(now)}})
    conn.execute(f"UPDATE pc_run SET {', '.join(k + '=?' for k in sets)} WHERE id=?", (*sets.values(), rid))
    conn.commit()
    return True


def live_runs(conn, now):
    """도는 것으로 세는 행 — `queued`·`running` 이고 `beat` 가 `RUN_STALE_S` 안인 것, id 순. 머지의 행엔 그 요청을 당긴 정도(`bump`)를
    붙인다(다른 행은 0) — 펌프가 묻든 `pc-run` 이 묻든 같은 차례를 봐야 한다. 요청 번호는 자리(`waiter`)나 라벨 `merge #<n>` 에 있다.
    빈 `src_pc` 는 뺀다 — 이 행은 등록부에 붙어 화면과 API 로 나간다."""
    marks = ",".join("?" * len(RUN_LIVE))
    rows = [dict(r) for r in conn.execute(
        "SELECT r.*, COALESCE(m.bump, 0) AS bump FROM pc_run r LEFT JOIN merge_request m ON m.id = CASE "
        "WHEN r.waiter LIKE 'merge:%' THEN CAST(substr(r.waiter, 7) AS INTEGER) "
        "WHEN r.caller = 'merge' AND r.label LIKE 'merge #%' THEN CAST(substr(r.label, 8) AS INTEGER) END "
        f"WHERE r.state IN ({marks}) AND r.beat >= ? ORDER BY r.id", (*RUN_LIVE, int(now) - RUN_STALE_S))]
    for r in rows:
        if not r["src_pc"]:
            del r["src_pc"]
    return rows


def runs_from_db(now):
    """`live_runs` — 부를 때마다 DB 를 열고 닫는다."""
    import tracker
    conn = tracker.connect()
    try:
        return live_runs(conn, now)
    finally:
        conn.close()


def repo_key_at(root):
    """`root` 가 등록 저장소(`config.MERGE_REPOS`)의 체크아웃이면 그 키, 아니면 `""`. 둘 다 `realpath` 로 펴 비교한다."""
    if not isinstance(root, str) or not root:
        return ""
    want = os.path.realpath(root)
    for key, spec in config.MERGE_REPOS.items():
        path = (spec or {}).get("path")
        if path and os.path.realpath(os.path.expanduser(path)) == want:
            return key
    return ""


def _checkout_repo(root):
    """`repo_key_at` 에 더해 등록 저장소 안 경로와 워크트리도 그 키로 본다 — 훅은 부른 자리(`cwd`)를 그대로 보낸다."""
    key = repo_key_at(root)
    if key or not os.path.isabs(root):
        return key
    return config.self_repo(root, config.MERGE_REPOS)[0]


def full_runs_recent(conn, issue_id, repo, now):
    """그 이슈의 세션이 직접 부른 전체 시험 가운데 `now` 앞 `FULL_WINDOW_S`(24시간) 안에 끝까지 돈 것, 끝난 차례.
    시한 초과(rc 124)·취소·`FULL_MIN_S` 보다 짧게 끝난 것은 뺀다. 항목은 `{"id", "pc", "rc", "ended", "mins"}`."""
    out = []
    for r in conn.execute(
            "SELECT id, pc, rc, started, ended FROM pc_run WHERE issue_id=? AND repo=? AND kind=? AND caller='session'"
            " AND state='done' AND rc IS NOT NULL AND rc<>124 AND ended>=? ORDER BY ended, id",
            (issue_id, repo, FULL_KIND, _stamp(now - FULL_WINDOW_S))):     # 같은 꼴의 시각 글이라 글자 비교가 시각 비교다
        try:
            secs = (datetime.datetime.fromisoformat(r["ended"])
                    - datetime.datetime.fromisoformat(r["started"])).total_seconds()
        except ValueError:          # `running` 을 안 거친 행은 `started` 가 비어 얼마나 돌았는지 모른다
            continue
        if secs >= FULL_MIN_S:
            out.append({"id": r["id"], "pc": r["pc"], "rc": r["rc"], "ended": r["ended"], "mins": int(secs // 60)})
    return out


LEAVE_OPS = ("leave", "leave-cancel", "leave-force", "permit-gone", "login-gone")      # 세션을 그만 받게 하기와 거기 딸린 것(이슈 #20676, `pcleave`)
FORM_OPS = ("add", "update", "delete", "off", "on", "check", *LEAVE_OPS)
FORM_BACKS = {"/settings": "/settings#sec-pc", "/infra/pc": "/infra/pc"}     # `pc_view.BACKS` 와 같다 — 폼의 `back` 칸이 열쇠
_BACK_DEFAULT = "/settings#sec-pc"


def _flat(form):
    """`parse_qs` 사전(값이 목록)이나 글 사전 → 첫 값만 든 사전. 글이 아닌 값은 그대로 둔다(검증이 거절한다)."""
    return {k: (v[0] if v else "") if isinstance(v, (list, tuple)) else v for k, v in (form or {}).items()}


def _name(flat):
    name = flat.get("name", "")
    if not isinstance(name, str) or not name:
        raise Refused("이름이 비었다")
    return name


def _fits(conn, fields, old):
    """새로 적을 칸(`validate` 의 답)이 다른 행이나 앞 행(`old`, 더하기면 None)과 부딪치면 `Refused`, 아니면 지금의 행들. 다리와 기록이 PC 의 이름 하나에 ssh 대상 하나로
    선다: 세션 PC 의 대상을 그 자리에서 바꾸면 앞 PC 의 허가와 세션이 남고, 한 PC 를 두 이름으로 두면 한 로그인과 한 폴더를 둘로 센다."""
    if fields["name"] == mirror.LOOP:
        raise Refused(f"{mirror.LOOP} 은 관제소가 쓰는 이름이다 — 다른 이름을 쓴다")
    if old is None:                 # `_hub_row` 가 관제소 행을 심기 앞에 거절한다
        _link_free(conn, fields["name"])
    was = old is not None and old["jobs"] == "session"
    if old is not None and (was or old["leaving"]) and old["ssh"] != fields["ssh"]:
        raise Refused("세션까지 맡긴 PC 의 ssh 대상은 바로 못 바꾼다 — 먼저 이 PC 를 뺀다. 그 뒤 새 대상으로 다시 더한다")
    if old is not None and not was and old["leaving"] and fields["jobs"] == "session":
        raise Refused(f"{old['name']} 의 세션 정리가 아직 안 끝났다 — 끝난 뒤 다시 켠다")
    table = rows(conn)
    twin = next((r["name"] for r in table if r["jobs"] == "session" and r["ssh"] == fields["ssh"] and r["name"] != fields["name"]), "")
    if fields["jobs"] == "session" and not was and twin:
        raise Refused(f"같은 ssh 대상에 세션까지 맡긴 PC 가 이미 있다 — {twin}")
    return table


def _hub_row(conn, fields, old, table, now):
    """저장하기 바로 앞에 부른다. 첫 작업자를 더하면 관제소 PC 의 행을 「세션까지」로 옮겨 심는다(`pcpick.plant_local`). 작업자가 있는 동안 사람이 저장한 관제소 PC 의
    행은 심을 것이 아니라 사람이 고른 것이라 표지만 세운다. 커밋하지 않는다 — 저장이 지면 함께 되돌아간다."""
    if fields["ssh"] == "local":
        if any(r["jobs"] == "session" and r["ssh"] != "local" for r in table):
            import pcpick
            conn.execute("INSERT OR IGNORE INTO setting(key, value, updated) VALUES (?, '1', ?)", (pcpick.PLANTED, _stamp(now)))
    elif fields["jobs"] == "session" and (old is None or old["jobs"] != "session"):
        import pcpick
        pcpick.plant_local(conn, now)
        import pcleave
        pcleave.rejoined(conn, fields["name"], fields["ssh"])
        import pcmove
        try:
            pcmove.rejoin(conn, fields["name"], fields["ssh"])
        except OSError as e:
            raise Refused(f"그 PC 에서 멈춰야 할 옛 세션의 목록을 못 적어 받지 않았다 — {e}") from e


def running_why(conn, name, now):
    """그 PC 의 행을 아직 못 지우는 까닭 — 도는 원격 실행이다(`pc_run` 원장). 자리를 기다리는 행(`queued`)은 안 막는다: PC 가 사라지면 기다림을 스스로 접는다."""
    return "도는 실행이 있다 — 끝난 뒤 지운다" if any(r["pc"] == name and r["state"] == "running" for r in live_runs(conn, now)) else ""


def _leave(op, name, flat, conn, by, now):
    """세션을 그만 받게 하는 폼과 명령 → 사람에게 할 말."""
    import pcleave
    if op == "leave":
        pcleave.start(conn, name, how=flat.get("how") or "wait", delete=flat.get("del") == "1", by=by, now=now)
        return f"{name} 의 세션을 정리한다 — 끝나면 " + ("등록에서 지운다" if flat.get("del") == "1" else "무거운 실행만 받는다")
    if op == "leave-cancel":
        return pcleave.cancel(conn, name)
    if op == "leave-force":
        return pcleave.force(conn, name, by=by, now=now)
    if op == "permit-gone":
        pcleave.permit_gone(conn, name)
        return f"{name} 에 더 안 묻고 마저 정리한다"
    return f"{name} 의 로그인을 거둔 것으로 적었다" if pcleave.login_gone(conn, name) else f"{name} 에 남겨 둔 로그인이 없다"


def _write(op, flat, conn, by, now):
    """폼·API 가 같이 쓰는 쓰기 한 갈래 → `(코드, 결과)`. 결과는 거절·없음이면 까닭 글, `off` 면 `(until, 까닭 글)`, 아니면 None."""
    if op == "add":
        fields = validate(flat)
        _hub_row(conn, fields, None, _fits(conn, fields, None), now)
        add(conn, fields, now)
        return 200, None
    name = _name(flat)
    if op in LEAVE_OPS:
        return 200, _leave(op, name, flat, conn, by, now)
    if op == "update":
        fields = validate(flat)
        if (old := get(conn, name)) is None:
            return 404, f"그런 PC 가 없다 — {name}"
        table = _fits(conn, fields, old)
        lower = old["jobs"] == "session" and fields["jobs"] != "session" and old["ssh"] != "local"
        if lower:                               # 받는 일은 거둘 것을 다 거둔 뒤에 낮아진다(`pcleave`)
            fields.update(jobs="session", session_slots=old["session_slots"])
        _hub_row(conn, fields, old, table, now)
        if lower and not old["leaving"]:
            import pcleave
            pcleave.start(conn, name, by=by, now=now, commit=False)      # 아래의 저장과 함께 선다
        if not update(conn, name, fields, now):
            return 404, f"그런 PC 가 없다 — {name}"
        return 200, None
    row = get(conn, name)
    if row is None:
        return 404, f"그런 PC 가 없다 — {name}"
    if op == "delete":
        if row["ssh"] != "local" and (row["jobs"] == "session" or row["leaving"]):      # 도는 실행과 세션과 집과 허가를 거둔 뒤에 지워진다
            _leave("leave", name, {"del": "1"}, conn, by, now)
        elif why := running_why(conn, name, now):
            raise Refused(why)
        else:
            delete(conn, name)
        return 200, None
    if op == "on":
        set_on(conn, name, now)
        return 200, None
    if op == "check":                       # 적는 것이 없다 — 점검은 `handle_form` 이 띄운다
        return 200, None
    if op == "off":
        text = flat.get("for", "")
        if not isinstance(text, str):
            raise Refused("빼 두는 길이가 글이 아니다")
        until = parse_for(text, now)
        set_off(conn, name, until, by, now)
        return 200, (until, _off_text({**row, "off_until": until}, now))
    raise Refused(f"모르는 동작: {op}")      # 호출하는 쪽이 동작 이름을 먼저 거른다 — 방어


def _dispatch(op, form, by, now):
    """`_write` 를 DB 한 번 열고 닫으며 부른다 → `(코드, 결과)`. 검증 실패(`Refused`·`TypeError`·`ValueError`)는 400 + 까닭 글."""
    import pclink
    import tracker
    flat = _flat(form)
    conn = tracker.connect()
    retarget = False
    try:
        if op == "add":
            retarget = True
        elif op == "update":
            old = get(conn, flat["name"]) if isinstance(flat.get("name"), str) else None
            retarget = old is not None and old["ssh"] != flat.get("ssh")
        code, res = _write(op, flat, conn, by, now)
        if code == 200 and op in ("add", "update", "delete"):
            pclink.wake(conn)                   # 「세션까지」인 작업자가 달라졌으면 다리를 놓거나 거둔다(이슈 #20676)
        if code == 200 and (op in LEAVE_OPS or op in ("update", "delete") and (get(conn, flat["name"]) or {}).get("leaving")):
            import pcleave
            pcleave.kick()
    except Refused as e:
        return 400, str(e)
    except (TypeError, ValueError):
        return 400, "칸 값이 맞지 않는다"
    finally:
        conn.close()
    if code == 200 and op in ("add", "update", "on"):
        if retarget:
            SAMPLER.retarget(flat["name"])  # ssh 대상이 새로 정해졌다 — 쉬던 PC 도 풀어 바로 잰다
        SAMPLER.kick(flat["name"])
    return code, res


def handle_form(op, form, *, by, now):
    """`POST /settings/pc/<op>` → `(303, 돌아갈 곳)` · `(400, 까닭)` · `(404, 까닭)`. `form` 은 `parse_qs(keep_blank_values=True)` 사전.

    `back` 칸이 `FORM_BACKS` 의 열쇠면 그 값으로, 아니면 `/settings#sec-pc` 로 돌아간다(열린 리다이렉트 없음). 더하기·고치기·점검은 그 PC 의
    점검을 띄우고 결과 칸이 서는 `/settings?pcck=<이름>#sec-pc` 로 간다."""
    if op not in FORM_OPS:
        return 404, f"모르는 동작: {op}"
    code, res = _dispatch(op, form, by, now)
    if code != 200:
        return code, res
    flat = _flat(form)
    back = flat.get("back", "")
    if op in ("add", "update", "check"):        # 저장한 그 자리에서 점검 결과를 본다(이슈 #20730)
        import pccheck                          # 함수 안 — pccheck 가 이 모듈을 부른다
        pccheck.KEEPER.kick(flat["name"])
        return 303, f"/settings?pcck={urllib.parse.quote(flat['name'], safe='')}#sec-pc"
    if not isinstance(back, str):
        return 303, _BACK_DEFAULT
    if back == "/infra/pc" and op in ("off", "on"):
        return 303, f"/infra/pc#pc-{flat['name']}"      # 이름은 `_write` 가 등록 이름으로 확인했다 — 다시 그린 쪽이 그 카드로 포커스를 돌린다
    return 303, FORM_BACKS.get(back, _BACK_DEFAULT)


def _label_merge(conn, label):
    """라벨 `merge #<n> …` 의 머지 행 → 그런 라벨이나 행이 없으면 None."""
    m = re.fullmatch(r"merge #([0-9]+)\b.*", label, re.S)
    return conn.execute("SELECT issue_id, created, again FROM merge_request WHERE id=?", (int(m.group(1)),)).fetchone() if m else None


def _came(conn, label):
    """머지 게이트의 실행이 처음 온 때(epoch, `tracker.merge_req_came`). 머지가 아니거나 시각을 못 읽으면 None(지금)."""
    import tracker
    r = _label_merge(conn, label)
    return None if r is None else tracker.merge_req_came(r)


def _run_issue(conn, flat, session):
    """실행 원장 행에 달 이슈 번호 — 폼 `issue` → 라벨 `merge #<n> …` 의 머지 행 → 세션 머리의 이슈 → None."""
    raw = flat.get("issue", "")
    if isinstance(raw, str) and raw:
        if not _INT_RE.fullmatch(raw):
            raise Refused("issue 는 숫자여야 한다")
        return int(raw)
    r = _label_merge(conn, flat.get("label", ""))
    if r is not None and r["issue_id"] is not None:
        return r["issue_id"]
    import tracker
    return tracker.issue_of_sid(conn, session) if session else None


def _text(flat, key, limit=None):
    v = flat.get(key, "")
    if not isinstance(v, str):
        raise Refused(f"{key} 가 글이 아니다")
    return v if limit is None else v[:limit]


# ── 무거운 시험 한 줄(이슈 #20701) — 원장 행을 `heavyline` 에 물어 차례를 준다 ─────────────────

def _seen_from(board, home):
    """작업자 PC `home` 에서 본 등록부 — `home` 이 `local` 이고, 거기서 ssh 로 갈 길이 없는 관제소 PC 는 빠진다."""
    return [{**p, "ssh": "local"} if p["name"] == home else p for p in board if p.get("ssh") != "local"]


NO_NAME = "이 PC 가 제 이름을 몰라 돌리지 않았다 — `run/pc-name` 이 없거나 주인 파일이 깨졌다. 관제소의 PC 화면에서 이 PC 의 연결을 확인한다"


def _caller_pc():
    """이 요청을 부른 작업자 PC 의 이름 — 관제소 PC 가 불렀으면 ''. 이름을 아직 못 받은 작업자(`?`)와 관제소 PC 의 `-` 는 이름 꼴이 아니다."""
    import tracker
    told = tracker.src_pc_now()
    return told if _NAME_RE.fullmatch(told) else ""


def line_rows(runs, board, now, *, hot_wait, join=False):
    """`live_runs` 행 → `heavyline` 행. 도는 행은 모두 든다. 기다리는 행은 줄에 선 것(`line` 이 있는 것)만 —
    아직 차례를 안 물은 행은 아무도 막지 않는다. 앞 호출에 매인 행(`rides`)도 빠진다 — PC 를 쓰지 않으니 줄에 선 것이 아니다. `hot_wait` 은 초.
    `join` 은 설정 `line.join` 이다 — 거짓이면 같은 시험도 저마다 불린다."""
    here = next((p["name"] for p in board if p.get("ssh") == "local"), "")
    out = []
    for r in runs:
        running = r["state"] == "running"
        if not running and (not r["line"] or r["rides"]):
            continue
        src = r.get("src_pc", "")
        pc = r["pc"] or (src or here if running else "")     # 등록 이름 없이 도는 행은 「여기서 돈다」 — 부른 머신을 쥔다
        row = {"id": r["id"], "cls": r["caller"], "repo": r["repo"], "kind": r["kind"], "came": r["came"],
               "bump": r.get("bump") or 0, "pc": pc, "called": r["called"], "running": running, "can": (), "same": r["same"] if join else ""}
        if not running:
            ask, home, why = json.loads(r["line"]), src, ""     # 「이 머신」은 부른 PC 다(이슈 #20676)
            if r["caller"] == "merge":              # 머지 워커는 저장소의 집에서 돈다 — 「이 머신」이 거기다
                home = (config.MERGE_REPOS.get(r["repo"]) or {}).get("home") or ""
                import mergehome            # 함수 안 — 머지 행에서만 쓴다
                why = home and mergehome.halted(home)
            if why:
                row["away"] = why       # 집에서 못 도는 머지는 PC 를 안 부른다. 자리와 온 때는 그대로라 풀리면 제 차례다
            else:
                row["can"] = heavyline.eligible(row, _seen_from(board, home) if home else board, now, tower=ask["tower"],
                                                remote=ask["remote"], skip=ask["skip"], hot_wait=hot_wait)
        out.append(row)
    return out


def line_speed(conn, now):
    """`{(종류, PC): 분}` — 최근 초록 실행이 돈 시간의 가운데값. 빈 PC 가 여럿일 때 빨랐던 곳으로 보내는 데 쓴다.
    이 머신에만 설 수 있던 실행(`line` 의 `remote` 가 거짓 — 배치 게이트의 타워 몫)은 안 센다. 종류 이름은 같아도 도는 일이 달라, 세면
    다른 PC 로 갈 몫이 그 짧은 시간을 보고 이 머신으로 온다."""
    took = collections.defaultdict(list)
    for r in conn.execute(
            "SELECT kind, pc, started, ended FROM pc_run WHERE state='done' AND rc=0 AND pc != '' AND started != '' "
            "AND NOT (json_valid(line) AND json_extract(line, '$.remote') = 0) "
            "AND ended >= ? ORDER BY ended DESC, id DESC", (_stamp(now - SPEED_DAYS * 86400),)):
        secs = (datetime.datetime.fromisoformat(r["ended"]) - datetime.datetime.fromisoformat(r["started"])).total_seconds()
        key = (r["kind"], r["pc"])
        if secs > SPEED_MIN_S and len(took.get(key, ())) < SPEED_KEEP:
            took[key].append(secs / 60)
    return {k: statistics.median(v) for k, v in took.items()}


# ── 같은 워크트리의 같은 시험에 붙는다 ── 앞 호출이 코드를 읽기 바로 앞에 기다리던 같은 시험을 매고(`run_fix`), 매인 쪽은 차례를 물을 때마다
# 앞 호출의 상태를 듣는다(`run_turn`). 앞 호출이 결과 없이 끝나거나 줄로 돌아가면 다음 물음이 풀어(`_untie`) 제 온 때의 차례로 선다.

RESULT_RCS = (0, 1)      # 함께 받는 판정은 초록과 빨강뿐이다 — 시한 초과(124), 신호로 죽음(128+n, 음수), 인프라(69), 사용법(2)은 `done` 이어도 판정이 아니다


def _untie(conn, now, *, join):
    """앞 호출의 결과를 받을 수 없게 된 행들을 푼다(커밋은 부른 쪽). 앞 호출이 도는 것도, 불려서 싣는 중도, 판정을 낸 것도 아니면 못 받는다 —
    취소·실패·소식 끊김·줄로 돌아감(부름이 지워진다)이 모두 여기 든다."""
    conn.execute(
        "UPDATE pc_run SET rides=0 WHERE state='queued' AND rides != 0 AND (? OR NOT EXISTS (SELECT 1 FROM pc_run f WHERE f.id = pc_run.rides "
        "AND ((f.state='running' OR f.state='queued' AND f.called > 0) AND f.beat >= ? "
        f"OR f.state='done' AND f.rc IN ({','.join('?' * len(RESULT_RCS))}))))",
        (int(not join), int(now) - RUN_STALE_S, *RESULT_RCS))


def run_fix(conn, rid, *, now):
    """불린 행 `rid` 가 이제 코드를 읽는다(스냅숏을 뜨거나 이 머신에서 시작한다) → 지금 줄에서 기다리는 같은 시험을 매고 그 수, 그런 `queued` 행이 없으면
    None. 부른 쪽은 이 답을 받은 **뒤에** 코드를 읽는다 — 그래서 매인 호출은 모두 그 코드보다 먼저 왔고, 뒤에 온 호출은 제 차례를 기다린다.
    설정 `line.join` 이 꺼졌으면 0 이다."""
    import defaults
    on = defaults.get(conn, "line.join")
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        me = conn.execute("SELECT same FROM pc_run WHERE id=? AND state='queued'", (rid,)).fetchone()
        n = None if me is None else 0
        if on and me and me["same"]:
            _untie(conn, now, join=True)
            n = conn.execute(
                "UPDATE pc_run SET rides=?, called=0, pc='' WHERE state='queued' AND same=? AND id != ? AND rides=0 AND line != '' "
                "AND beat >= ?", (rid, me["same"], rid, int(now) - RUN_STALE_S)).rowcount
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return n


def run_turn(conn, rid, *, now, board, tower, remote, skip, extra=None, seat=None, unread=0):
    """기다리는 행 `rid` 가 제 차례를 묻는다 → `{"pc", "ahead", "why"}`, 그런 `queued` 행이 없으면 None.

    소식(`beat`)과 갈 수 있는 곳(`line`)을 적고 판정하는 것까지 `BEGIN IMMEDIATE` 하나다 — 같은 순간에 물은 둘이 한 PC 를 받지
    않는다. 불렸으면 `called` 와 `pc` 를 적는다. `board` 는 부르는 쪽이 읽어 넘긴다(등록부 읽기가 다른 접속을 연다).
    `extra` 는 `line` 에 함께 남길 칸이다(펌프가 다음 회차에 읽는다). `seat` 는 펌프가 읽은 그 행이다 — 그새 `pc-run` 이 붙었거나
    거절이 적혀 `waiter`·`line` 이 달라졌으면 묵은 물음이라 아무것도 안 바꾸고 None 이다.
    앞 호출에 매인 행의 답은 `{"pc": "", "rides": 앞 행 id, "state": 앞 행 상태, "rc"}` 이고 PC 를 주지 않는다. `unread` 는 결과 파일을 못 읽은
    앞 행의 id 다 — 거기서 풀려 제 차례로 선다."""
    import defaults
    skip_ahead = defaults.get(conn, "line.skip") == "next"
    after_merge = defaults.get(conn, "line.after_merge")
    hot_wait = defaults.get(conn, "line.hot_wait") * 60
    join = defaults.get(conn, "line.join")
    speed = line_speed(conn, now)
    ask = json.dumps({"tower": bool(tower), "remote": bool(remote), "skip": list(skip), **(extra or {})})
    conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        out = None
        same, was = (" AND waiter=? AND line=?", (seat["waiter"], seat["line"])) if seat else ("", ())
        if conn.execute(f"UPDATE pc_run SET beat=?, line=? WHERE id=? AND state='queued'{same}", (int(now), ask, rid, *was)).rowcount:
            if skip:        # 부른 PC 가 거절했는데 줄로 되돌린다는 알림(`run-update`)이 사라졌다 — 여기서 부름을 거둔다
                conn.execute(f"UPDATE pc_run SET called=0, pc='' WHERE id=? AND pc IN ({','.join('?' * len(skip))})", (rid, *skip))
            if unread:
                conn.execute("UPDATE pc_run SET rides=0 WHERE id=? AND rides=?", (rid, unread))
            _untie(conn, now, join=join)
            front = conn.execute("SELECT f.id, f.state, f.rc FROM pc_run r JOIN pc_run f ON f.id = r.rides WHERE r.id=?", (rid,)).fetchone()
            rows = line_rows(live_runs(conn, now), board, now, hot_wait=hot_wait, join=join)
            me = next((r for r in rows if r["id"] == rid), None)            # 매인 행은 줄에 없다
            if front:
                out = {"pc": "", "rides": front["id"], "state": front["state"], "rc": front["rc"]}
            elif heavyline.holds(me, now):
                # 이미 불린 행이 다시 물었다(답을 잃었다) — 같은 PC 를 말한다. 부른 때는 안 옮긴다(옮기면 맨 앞이 자리를 계속 쥔다).
                out = {"pc": me["pc"], "ahead": 0, "why": ""}
            else:
                pc = heavyline.next_calls(rows, heavyline.open_pcs(board), now, skip_ahead=skip_ahead,
                                          after_merge=after_merge, speed=speed).get(rid)
                if pc:
                    conn.execute("UPDATE pc_run SET called=?, pc=? WHERE id=?", (int(now), pc, rid))
                    out = {"pc": pc, "ahead": 0, "why": ""}
                else:
                    ahead, why = heavyline.place(rid, rows, now, after_merge=after_merge)
                    out = {"pc": "", "ahead": ahead, "why": why}
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return out


def _api_run_begin(flat, session, now):
    import tracker
    repo = _text(flat, "repo") or repo_key_at(_text(flat, "root"))
    if not repo or repo not in config.MERGE_REPOS:
        raise Refused("등록 안 된 저장소다")
    kind, caller, sha = _text(flat, "kind"), _text(flat, "caller"), _text(flat, "sha")
    if not KIND_RE.fullmatch(kind):
        raise Refused("kind 꼴이 맞지 않는다")
    if caller not in RUN_CALLERS:
        raise Refused(f"caller 는 {'·'.join(RUN_CALLERS)} 중 하나여야 한다")
    if not _SHA_RE.fullmatch(sha):
        raise Refused("sha 꼴이 맞지 않는다")
    same = _text(flat, "same")
    if same and not _SAME_RE.fullmatch(same):
        raise Refused("same 꼴이 맞지 않는다")
    label = _text(flat, "label", _RUN_LABEL_MAX)
    conn = tracker.connect()
    try:
        issue = _run_issue(conn, {**flat, "label": label}, session)
        rid = run_begin(conn, repo=repo, kind=kind, caller=caller, label=label, sha=sha, issue_id=issue, now=now,
                        came=_came(conn, label), same=same, src_pc=_caller_pc())
    finally:
        conn.close()
    return {"id": rid, "repo": repo}


def _api_run_update(flat, now):
    import tracker
    rid = _text(flat, "id")
    if not _INT_RE.fullmatch(rid):
        raise Refused("id 는 숫자여야 한다")
    fields = {}
    if "pc" in flat:
        pc = _text(flat, "pc")
        if pc and not _NAME_RE.fullmatch(pc):
            raise Refused("pc 이름 꼴이 맞지 않는다")
        fields["pc"] = pc
    if "run_id" in flat:
        run_id = _text(flat, "run_id")
        if run_id and not RUN_ID_RE.fullmatch(run_id):
            raise Refused("run_id 꼴이 맞지 않는다")
        fields["run_id"] = run_id
    if "state" in flat:
        state = _text(flat, "state")
        if state not in RUN_STATES:
            raise Refused(f"state 는 {'·'.join(RUN_STATES)} 중 하나여야 한다")
        fields["state"] = state
    if _text(flat, "rc"):
        rc = _text(flat, "rc")
        if not _RC_RE.fullmatch(rc):
            raise Refused("rc 꼴이 맞지 않는다")
        fields["rc"] = int(rc)
    if _text(flat, "note"):
        note = _text(flat, "note")
        if len(note) > _RUN_NOTE_MAX:
            raise Refused(f"note 는 {_RUN_NOTE_MAX}자 이하여야 한다")
        fields["note"] = note
    if "sha" in flat:
        fields["sha"] = _text(flat, "sha")
        if not _SHA_RE.fullmatch(fields["sha"]):
            raise Refused("sha 꼴이 맞지 않는다")
    conn = tracker.connect()
    try:
        ok = run_update(conn, int(rid), now=now, **fields)
    finally:
        conn.close()
    return ok


def _api_run_fix(flat, now):
    import tracker
    rid = _text(flat, "id")
    if not _INT_RE.fullmatch(rid):
        raise Refused("id 는 숫자여야 한다")
    conn = tracker.connect()
    try:
        n = run_fix(conn, int(rid), now=now)
    finally:
        conn.close()
    return None if n is None else {"ok": True, "riders": n}


def _api_run_turn(flat, now):
    import tracker
    rid = _text(flat, "id")
    if not _INT_RE.fullmatch(rid):
        raise Refused("id 는 숫자여야 한다")
    flags = {}
    for key in ("tower", "remote"):
        value = _text(flat, key)
        if value not in ("0", "1"):
            raise Refused(f"{key} 는 0 이나 1 이어야 한다")
        flags[key] = value == "1"
    raw = _text(flat, "skip")
    skip = raw.split(",") if raw else []
    if not all(_NAME_RE.fullmatch(n) for n in skip):
        raise Refused("skip 은 PC 이름을 쉼표로 이은 글이어야 한다")
    unread = _text(flat, "unread")
    if unread and not _INT_RE.fullmatch(unread):
        raise Refused("unread 는 숫자여야 한다")
    board = current_board(now)          # 차례를 주는 트랜잭션 앞에서 읽는다
    conn = tracker.connect()
    try:
        # `pc-run` 이 붙어 기다린다 — 펌프의 자리가 아니다. 차례를 받기 앞에 비워야 펌프가 그 부름으로 또 띄우지 않는다.
        # 묻는 쪽이 돌릴 쪽이라 부른 PC 도 여기서 맞춘다 — 관제소가 세운 자리를 작업자가 받아 줄로 돌아온 행이 있다
        src = _caller_pc()
        conn.execute("UPDATE pc_run SET waiter='', src_pc=? WHERE id=? AND state='queued' AND (waiter != '' OR src_pc != ?)",
                     (src, int(rid), src))
        conn.commit()
        return run_turn(conn, int(rid), now=now, board=board, skip=skip, unread=int(unread or 0), **flags)
    finally:
        conn.close()


def _gate_runs_full(repo, root):
    """`root` 의 커밋된 브랜치를 등록하면 전체 시험이 따라붙는 까닭(머지 게이트에서, 또는 `deployhold.wanted` 면 머지 뒤 main 에서),
    짧은 점검만 받거나 못 쟀으면 빈 글."""
    import merge_worker
    spec = config.MERGE_REPOS[repo]
    if not spec.get("quick"):
        return ""                       # 요청마다 전체 게이트를 도는 저장소는 제 기록(`gate_ledger`)으로 겹침을 던다
    why = merge_worker.full_first_reason({**spec, "path": root}, spec.get("base") or "main", "HEAD")
    return "" if why.startswith(merge_worker.FULL_UNKNOWN) else why


def _api_full_ask(flat, session, now):
    """세션이 전체 시험을 부를 때의 판정 → `{"verdict", "issue", "runs", "gate", "noted"}`. 묻는 때는 둘이다 — 지난 24시간에 끝까지 돈 것이
    있거나, 이 브랜치를 등록하면 전체 시험이 따라붙어 같은 시험을 두 번 돌게 되거나(`gate` 가 그 까닭, 이슈 #20816). 그 시험이 머지
    뒤 main 에서 도는 브랜치(`deployhold.wanted`)는 답에 `after` 를 더해 훅이 말을 가른다. 등록 밖
    저장소·설정 `off`·이슈 없는 세션·둘 다 아니면 `pass`. 까닭(`why`)이 `WHY_MIN` 자 이상이면 마지막 행의 `note` 에
    적고 `pass`, 그 밖은 설정 `test.session_full` 값(`ask`·`tell`)이다."""
    import defaults
    import tracker
    root, raw = _text(flat, "root"), _text(flat, "issue")
    why = " ".join(_text(flat, "why").split())
    if raw and not _INT_RE.fullmatch(raw):
        raise Refused("issue 는 숫자여야 한다")
    out = {"verdict": "pass", "issue": None, "runs": [], "gate": "", "noted": False}
    repo = _checkout_repo(root)
    if repo not in config.MERGE_REPOS:
        return out
    conn = tracker.connect()
    try:
        mode = defaults.get(conn, "test.session_full")
        if mode == "off":
            return out
        out["issue"] = int(raw) if raw else tracker.issue_of_sid(conn, session)
        if out["issue"] is None:
            return out
        out["runs"] = full_runs_recent(conn, out["issue"], repo, now)
        out["gate"] = _gate_runs_full(repo, root)
        if out["gate"]:
            import deployhold
            if deployhold.wanted(conn, repo, config.MERGE_REPOS[repo]):
                out["after"] = True
        if not out["runs"] and not out["gate"]:
            return out
        if len(why) < WHY_MIN:
            out["verdict"] = mode
            return out
        if not out["runs"]:
            return out                  # 까닭을 적을 앞 행이 없다
        rid, line = out["runs"][-1]["id"], WHY_HEAD + why[:WHY_MAX]
        note = conn.execute("SELECT note FROM pc_run WHERE id=?", (rid,)).fetchone()["note"]
        if f" · {line} · " not in f" · {note} · ":
            run_update(conn, rid, now=now, note=line)
        out["noted"] = True
        return out
    finally:
        conn.close()


def _leaving_seen(shown):
    """→ `({빼는 중인 PC: 한 줄}, 로그인을 남긴 PC 들)`. 둘 다 없으면 DB 를 안 연다."""
    import errand
    going = [p["name"] for p in shown if p.get("leaving")]
    if not going and not errand.used():
        return {}, []
    import pcleave
    import tracker
    conn = tracker.connect()
    try:
        return {n: pcleave.line(conn, get(conn, n)) for n in going}, pcleave.logins_left(conn)
    finally:
        conn.close()


def handle_api(action, form, session, *, now):
    """`POST /api/pcs/<동작>` → `(코드, 사전)`. `list`(`root` 를 주면 그 저장소 키도, `goes=1` 이면 저장소마다 갈 일도 — `pcgoes.look`) · `off`(`name`·`for`) · `on`(`name`) ·
    `home`(`repo`·`pc` — 저장소의 집을 보거나 바꾼다, `repohome`) · `leave…`(`LEAVE_OPS`) · `leave-look`(`name`·`del`·`force` — 빼면 거둘 것과 남을 것의 `lines`) · `run-begin`(`repo`|`root`·`kind`·`caller`·`label`·`sha`·`issue`·`same`) · `run-update`(`id`·고칠 칸) · `run-fix`(`id` — 이제 코드를 읽는다, 답의 `riders` 는 맨 수, `run_fix`) · `full-ask`(`root`·`why`·`issue`, 답은 `_api_full_ask`) · `run-turn`(`id`·`tower`·`remote`·
    `skip`·`unread` — 한 줄의 차례, `run_turn`). `list` 의 `line` 은 늘 참이다 — 콘솔이 바뀌기 앞에 뜬 `pc-run` 이 이 칸으로 줄에 선다. 작업자 PC 가 부른 `list` 의 `pcs` 는
    그 PC 에서 본 등록부다(`_seen_from`). 거절 400·없는 이름·행 404·모르는 동작 404.

    이름을 모르는 작업자(부른 PC 가 `?`)의 `list`·`run-begin`·`run-turn` 은 `no_name` 을 단 400 이다 — 관제소 PC 의 자리로 적지 않는다.

    빼 둔 이를 남기는 `by` 는 `cli:<세션>` 이다(세션 머리가 비면 `cli`)."""
    if action in ("list", "run-begin", "run-turn"):
        import tracker
        if tracker.src_pc_now() == "?":
            return 400, {"error": NO_NAME, "no_name": True}
    if action == "list":
        import tracker
        flat = _flat(form)
        root = flat.get("root", "")
        conn = tracker.connect()
        try:
            runs = live_runs(conn, now)
        finally:
            conn.close()
        shown, src = current_board(now), _caller_pc()
        out = {"ts": int(now), "pcs": _seen_from(shown, src) if src else shown, "runs": runs,
               "line": True, "repo": repo_key_at(root) if isinstance(root, str) else ""}
        if any(leaving := _leaving_seen(shown)):    # 세션을 그만 받는 중이거나 로그인이 남은 PC(이슈 #20676) — 없으면 칸도 없다
            out["leaving"] = dict(zip(("lines", "logins"), leaving))
        if flat.get("goes") == "1":                 # 청할 때만 — `pc-run` 이 몇 초마다 부르는 길이다
            import pcgoes
            try:
                out["goes"] = pcgoes.look(shown, now)
            except Exception:  # noqa: BLE001 — 곁들이는 값이다. 목록은 나간다
                traceback.print_exc()
        return 200, out
    if action in ("run-begin", "run-update", "run-fix", "run-turn", "full-ask"):
        flat = _flat(form)
        try:
            if action == "run-begin":
                return 200, _api_run_begin(flat, session, now)
            if action in ("run-fix", "run-turn"):
                got = (_api_run_fix if action == "run-fix" else _api_run_turn)(flat, now)
                return (200, got) if got else (404, {"error": "그런 실행이 없다"})
            if action == "full-ask":
                return 200, _api_full_ask(flat, session, now)
            return (200, {"ok": True}) if _api_run_update(flat, now) else (404, {"error": "그런 실행이 없다"})
        except Refused as e:
            return 400, {"error": str(e)}
        except (TypeError, ValueError):
            return 400, {"error": "칸 값이 맞지 않는다"}
    if action == "home":
        import repohome
        return repohome.handle_api(_flat(form))
    if action == "leave-look":                  # `bin/pc leave --delete`·`--force` 가 묻는 앞에 보일 줄들
        import pcleave
        import tracker
        flat, conn = _flat(form), tracker.connect()
        try:
            return 200, {"lines": pcleave.plan(conn, _name(flat), delete=flat.get("del") == "1", forced=flat.get("force") == "1")}
        except Refused as e:
            return 400, {"error": str(e)}
        finally:
            conn.close()
    if action not in ("off", "on", *LEAVE_OPS):
        return 404, {"error": f"모르는 동작: {action}"}
    code, res = _dispatch(action, form, f"cli:{session}" if session else "cli", now)
    if code != 200:
        return code, {"error": res}
    if action == "off":
        until, text = res
        return 200, {"ok": True, "until": until, "text": text}
    return 200, {"ok": True, **({"text": res} if action in LEAVE_OPS else {})}


# ── ssh 한 번 부르기 ─────────────────────────────────────────────────────────

# EdgeSquare `tools/remote-run/transport.py` 의 `SSH_OPTS` 와 같은 값이다(다중화를 끈다 — 30초 표본이 마스터 소켓에 얽히지 않게).
SSH_OPTS = ["-o", "IdentitiesOnly=yes", "-n", "-T", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "-o", "ServerAliveInterval=10", "-o", "ServerAliveCountMax=3",
            "-o", "ControlMaster=no", "-o", "ControlPath=none"]
# 표준 입력을 싣는 호출(`call_raw` 의 input, git push)은 `-n` 을 뺀다 — `-n` 은 표준 입력을 /dev/null 로 돌린다.
PUSH_SSH_OPTS = [o for o in SSH_OPTS if o != "-n"]
Reply = collections.namedtuple("Reply", "kind data err")      # kind: ok·nokey·resolve·auth·hostkey·conn·timeout·agent

_RESOLVE = ("Could not resolve hostname", "Name or service not known", "Temporary failure in name resolution")
_HOSTKEY = ("Host key verification failed", "REMOTE HOST IDENTIFICATION HAS CHANGED")
_ERR_KEEP = 300


def ssh_argv(target, words, key, opts=None, via=""):
    """`ssh` 한 번의 argv — `words` 는 PC 쪽 강제 명령(`pcagent`)이 읽는 낱말이라 이어 붙여 한 인자로 보낸다. `via` 는 거쳐 갈 PC 의 ssh 대상이다
    (`pclink.Link.ssh_argv` 와 같은 길)."""
    hop = shlex.join(x.replace("%", "%%") for x in (config.PC_SSH_BIN, "-i", key, *PUSH_SSH_OPTS))
    return [config.PC_SSH_BIN, "-i", key, *(SSH_OPTS if opts is None else opts),
            *(["-o", f"ProxyCommand={hop} -W '[%h]:%p' -- {shlex.quote(via)}"] if via else []), target, " ".join(words)]


def _run(argv, timeout):
    """기본 실행기 → `(rc, 표준출력 바이트, 표준오류 글)`. 시한을 넘기면 rc 124, ssh 를 못 띄우면 rc 255."""
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, b"", ""
    except OSError as exc:
        return 255, b"", f"{type(exc).__name__}: {exc}"
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


def _has(text, needles):
    return any(n in text for n in needles)


def _parse_reply(out):
    """표준출력의 마지막 비지 않은 줄이 JSON 사전이면 그것, 아니면 None."""
    lines = [ln for ln in out.decode("utf-8", "replace").splitlines() if ln.strip()]
    if not lines:
        return None
    try:
        data = json.loads(lines[-1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def _classify(rc, out, err):
    err = err.strip()[-_ERR_KEEP:]
    if rc == 255:
        if _has(err, _HOSTKEY):
            return Reply("hostkey", None, err)
        if "Permission denied" in err:
            return Reply("auth", None, err)
        if _has(err, _RESOLVE):
            return Reply("resolve", None, err)
        return Reply("conn", None, err)
    if rc == 124:
        return Reply("timeout", None, err)
    data = _parse_reply(out)
    if rc == 0 and data is not None and data.get("ok") is True:
        return Reply("ok", data, err)
    tail = out.decode("utf-8", "replace").strip()[-_ERR_KEEP:]
    return Reply("agent", data, err or tail)


def call(target, words, *, runner=None, key=None, timeout=20, via=""):
    """PC 에 ssh 로 `words` 를 한 번 부른다(`via` 가 있으면 그 PC 를 거쳐). 키 파일이 없으면 ssh 를 띄우지 않고 `nokey`.

    이름 풀이가 막 실패했을 때만 그 자리에서 한 번 더 부른다(공유기 DNS 가 깜박이는 흔한 경우). 인증·호스트 키 실패는
    다시 부르지 않는다 — 부를수록 sshd 벌점만 쌓인다. 답이 오면 그 주소를 적어 두고, 이름이 안 풀려 마지막 주소로 갔는데 호스트 키가 다르면
    「이름이 안 풀린다」(`resolve`)다 — 거기 앉은 것은 그 PC 가 아니다(`pcaddr`, 이슈 #20797)."""
    key = key or config.PC_SSH_KEY
    if not os.path.isfile(key):
        return Reply("nokey", None, "")
    run = runner or _run
    argv = ssh_argv(target, words, key, via=via)
    reply = _classify(*run(argv, timeout))
    if reply.kind == "resolve":
        reply = _classify(*run(argv, timeout))
    if via:
        return reply                                    # 그 PC 의 이름을 푼 것이 이 머신이 아니다
    if reply.kind == "ok" and "addrs" in reply.data:
        pcaddr.met(target, reply.data["addrs"])
    elif reply.kind == "hostkey" and pcaddr.mark_other(target):
        return Reply("resolve", None, reply.err)
    return reply


def call_raw(target, words, *, key=None, timeout=60, input=None):
    """`call` 의 원본 바이트판 -> `(rc, 표준출력 바이트, 표준오류 글)`. 응답을 JSON 으로 읽지 않는다(`sync-put` 이 묶음을
    표준 입력으로 받는다). `input` 이 있으면 `PUSH_SSH_OPTS`(`-n` 없음)로 표준 입력에 싣는다. 키 파일이 없으면
    ssh 를 띄우지 않고 `(255, b"", "nokey")`, 시한을 넘기면 rc 124, ssh 를 못 띄우면 rc 255 다."""
    key = key or config.PC_SSH_KEY
    if not os.path.isfile(key):
        return 255, b"", "nokey"
    argv = ssh_argv(target, words, key, PUSH_SSH_OPTS if input is not None else None)
    try:
        p = subprocess.run(argv, input=input, stdin=None if input is not None else subprocess.DEVNULL,
                           capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return 124, b"", ""
    except OSError as exc:
        return 255, b"", f"{type(exc).__name__}: {exc}"
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


# ── 표본 정리 ─────────────────────────────────────────────────────────────────

LOAD15_PER_CORE_MAX = 1.5       # 15분 부하 ÷ 코어 수 — 이보다 크면 과부하
PSI_MEM60_MAX = 20.0            # 메모리 기다림 60초 평균 % — 이보다 크면 과부하
MEM_AVAIL_MIN_PCT = 5.0         # 쓸 수 있는 메모리 % — 이보다 작으면 과부하


def _div(a, b, scale=1):
    if a is None or not b:
        return None
    return round(a / b * scale, 2)


def _num(v):
    """수로 읽을 수 있으면 그 수(int 는 int 로, 소수는 float 로), 아니면 None — bool·글·NaN·무한대는 못 읽은 칸이다
    (PC 가 보낸 값은 믿지 않는다). int 를 float 로 바꾸지 않는다 — 세션 자리 어림 같은 정수 몫 계산이 `2.0` 으로 샌다."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v if isinstance(v, int) or math.isfinite(v) else None


def _dict(v):
    return v if isinstance(v, dict) else {}


def _psi(st, res, avg):
    return _num(_dict(_dict(st.get("psi")).get(res)).get(avg))


_NET_MAX_WHY = ("", "none", "stopped", "other", "error")


def _net_max(v):
    """`stat` 의 `net_max` 칸 — 하나라도 꼴이 어긋나면 None 이다(다른 PC 의 답은 믿지 않는다)."""
    if not isinstance(v, dict) or type(v.get("unit")) is not bool:
        return None
    nums, texts = [v.get(k) for k in ("set", "on", "ver")], [v.get(k) for k in ("by", "why", "what")]
    if not all(type(n) is int and 0 <= n <= NET_MAX_TOP for n in nums) or not all(isinstance(t, str) for t in texts) or v["why"] not in _NET_MAX_WHY:
        return None
    by, what = ("".join(c for c in v[k][:200] if c.isprintable()) for k in ("by", "what"))      # 터미널에도 찍는 글이다
    return {"set": v["set"], "by": by[:120], "unit": v["unit"], "ver": v["ver"], "on": v["on"], "why": v["why"], "what": what}


def normalize(st):
    """`pcagent.stat` 의 답 → 판정용 평평한 표본. 못 읽은 칸(숫자가 아닌 값 포함)은 None."""
    raw = st.get("load")
    load = [_num(x) for x in raw[:3]] if isinstance(raw, (list, tuple)) and len(raw) >= 3 else None
    if load is not None and None in load:
        load = None
    nproc = _num(st.get("nproc"))
    mem = _dict(st.get("mem"))
    home = _dict(st.get("home"))
    mem_total, mem_avail = _num(mem.get("total")), _num(mem.get("avail"))
    return {
        "at": st.get("at"), "nproc": nproc, "load": load,
        "load5_core": _div(load[1], nproc) if load else None, "load15_core": _div(load[2], nproc) if load else None,
        "mem_total": mem_total, "mem_avail": mem_avail,
        "mem_avail_pct": _div(mem_avail, mem_total, 100),
        "psi_cpu10": _psi(st, "cpu", "avg10"), "psi_cpu60": _psi(st, "cpu", "avg60"),
        "psi_mem10": _psi(st, "memory", "avg10"), "psi_mem60": _psi(st, "memory", "avg60"),
        "home_free": _num(home.get("free")), "home_size": _num(home.get("size")),
        "mains": st.get("mains"), "addrs": st.get("addrs"), "accepting": st.get("accepting"),
        "version": st.get("version"), "python": st.get("python"), "net_max": _net_max(st.get("net_max")),
        "host": st.get("host") if isinstance(st.get("host"), str) else None}   # 그 PC 의 호스트 이름(이슈 #20898, `termhosts.places`)


def local_sample(view, agent):
    """이 머신(관제소가 도는 PC)의 표본 — `agent`(`pcagent.stat` 답)를 정리하고 boxstat 이 이미 재는 값으로 덮는다.
    boxstat 이 아직 한 번도 못 쟀으면(`view["at"]` 가 None) 덮지 않는다. boxstat 이 못 읽은 칸은 agent 값을 둔다."""
    s = normalize(agent)
    if view.get("at") is None:
        return s
    cores, load, mem = view.get("cores"), view.get("load"), view.get("mem")
    if cores:
        s["nproc"] = cores
    if load:
        s["load"] = list(load)
    if s["load"]:
        s["load5_core"], s["load15_core"] = _div(s["load"][1], s["nproc"]), _div(s["load"][2], s["nproc"])
    if mem:
        s["mem_total"], s["mem_avail"] = mem["total"], mem["free"]
        s["mem_avail_pct"] = _div(mem["free"], mem["total"], 100)
    for field, src, res in (("psi_cpu10", "psi", "cpu"), ("psi_mem10", "psi", "memory"),
                            ("psi_cpu60", "psi60", "cpu"), ("psi_mem60", "psi60", "memory")):
        v = (view.get(src) or {}).get(res)
        if v is not None:
            s[field] = v
    return s


def overloaded(sample):
    """과부하인가 — 셋 중 하나라도 넘으면. 못 읽은(None·숫자 아님) 값과 표본 없음(None)은 세지 않는다."""
    if sample is None:
        return False
    checks = ((sample.get("load15_core"), LOAD15_PER_CORE_MAX, 1), (sample.get("psi_mem60"), PSI_MEM60_MAX, 1),
              (sample.get("mem_avail_pct"), MEM_AVAIL_MIN_PCT, -1))
    for v, limit, sign in checks:
        n = _num(v)
        if n is not None and (n - limit) * sign > 0:
            return True
    return False


def crowded(sample, busy_load):
    """바쁜가(이슈 #20545) — 5분 부하가 코어당 `busy_load` % 이상이면. 15분 부하는 안 본다: 실행이 끝난 PC 가 그 뒤로도 20분쯤
    바쁨으로 남아 놀게 된다. 과부하(`overloaded`)와 달리 줄의 시험은 그대로
    받고, 작은 시험을 보낼 한가한 PC(`pcrun.idle_pc`)에서만 빠진다. 0 이면 끔, 못 쟀으면 안 바쁜 것으로 본다."""
    if not busy_load or sample is None:
        return False
    load = _num(sample.get("load5_core"))
    return load is not None and load * 100 >= busy_load


# ── 최대 속도(이슈 #20768) ────────────────────────────────────────────────────

def _net_max_want(row):
    v = row.get("net_max_mbps")
    return v if type(v) is int and v > 0 else 0


def net_max_owner():
    """PC 의 값 파일에 적는 이 관제소의 이름 — PC 쪽이 받는 글자만 남긴다."""
    return re.sub(r"[^A-Za-z0-9._/-]+", "-", owner.mine()[1])[:120] or "console"


def net_max_due(row, sample, by):
    """PC 에 보낼 최대 속도(0 은 걷기), 보낼 것이 없으면 None. 저장한 값이 0 이면 이 관제소 `by` 가 적은 것만 걷는다 — 한 PC 를 두 관제소가
    등록했을 때 빈 칸 쪽이 남의 값을 걷지 않게."""
    s = _dict(sample)
    got = _net_max(s.get("net_max"))
    if got is None or (_num(s.get("version")) or 0) < NET_MAX_AGENT_MIN:
        return None
    want = _net_max_want(row)
    if want:
        return want if (got["set"], got["by"]) != (want, by) else None
    return 0 if got["set"] and got["by"] in ("", by) else None


def net_max_view(row, sample, wd_dir):
    """최대 속도를 사람에게 뭐라 말하나 — 카드, `bin/pc list`, `check` 가 이 하나를 읽는다. 할 말이 없으면 None.

    저장한 값이 아니라 PC 에서 읽은 값(`sample["net_max"]`)으로 판정한다. `state` 는 on(걸렸다)|wait(아직)|unseen(안 쟀다)|left(비웠는데 걸려 있다),
    `cmd` 는 사람이 칠 명령 하나(없으면 빈 글)이고 `on` 은 그것을 칠 곳(`HUB` 나 PC 이름)이다. `wd_dir` 는 관제소 디렉터리다."""
    want, s, local = _net_max_want(row), _dict(sample), row.get("ssh") == "local"
    got, pc = _net_max(s.get("net_max")), HUB if local else row.get("name", "")

    def say(state, mbps, tail="", why="", cmd="", on=""):
        text = f"최대 속도 {mbps} Mbps" + (f" · {tail}" if tail else "")
        return {"state": state, "mbps": mbps, "text": text, "why": why, "cmd": cmd, "on": on if cmd else ""}

    if want:
        if not s:
            return say("unseen", want, "안 쟀음")
        if (_num(s.get("version")) or 0) < NET_MAX_AGENT_MIN:
            return say("wait", want, "아직 안 걸림", "PC 쪽 프로그램이 옛것이라 못 건다. 관제소 PC 에서 다시 복사한다",
                       "" if local else _scp_cmd(row.get("ssh", ""), wd_dir), HUB)
        if got is None:
            return say("unseen", want, "안 쟀음")
        state, mbps, tail = "wait", want, "아직 안 걸림"
    elif got and got["on"]:
        if got["set"] and got["by"] not in ("", net_max_owner()):        # 이 관제소가 비운 것이 아니다 — 걷지도 않는다(`net_max_due`)
            return say("left", got["on"], "다른 관제소가 정함", f"{got['by']} 의 값이라 이 관제소는 걷지 않는다. 걷으려면 여기서 값을 한 번 저장했다가 비운다")
        state, mbps, tail = "left", got["on"], "비웠는데 아직 걸려 있음"
    else:
        return None
    agent = f"{shlex.quote(wd_dir)}/pcagent.py" if local else f"{_AGENT_DIR}/pcagent.py"
    what = f": {got['what']}" if got["what"] else ""
    cmd = ""
    if want and (not got["unit"] or got["why"] == "none"):
        why, cmd = "속도를 묶는 관리자 프로그램이 이 PC 에 없다. 이 PC 에서 아래 명령을 한 번 친다", f"sudo python3 {agent} net-max-install"
    elif got["why"] == "stopped":
        why, cmd = "속도를 묶는 관리자 프로그램이 멈췄다. 이 PC 에서 아래 명령으로 다시 띄운다", "sudo systemctl restart watchdog-netmax"
    elif want and got["set"] != want:
        why = "값을 보내는 중"
    elif not want and got["set"]:
        why = "곧 걷힌다"
    elif got["why"] == "other":
        why, cmd = f"다른 프로그램의 제한이 걸린 장치가 있어 비켰다{what}. 그 제한을 걷으면 저절로 걸린다. 무엇인지는 이 PC 에서 아래 명령으로 본다", "tc qdisc show"
    elif got["why"] == "error":
        why, cmd = f"거는 데 실패했다{what}. 30초마다 다시 해 본다. 되풀이되면 이 PC 에서 아래 명령으로 기록을 본다", "sudo journalctl -u watchdog-netmax -n 20"
    elif not want:
        why = "걷는 중"
    elif got["on"] != want:
        why = "거는 중"
    else:
        return say("on", want)
    return say(state, mbps, tail, why, cmd, pc)


# ── 일을 받나 ─────────────────────────────────────────────────────────────────

AGENT_MIN = 4               # 일을 받을 수 있는 가장 낮은 PC 쪽 프로그램 판 — 5 는 성능 탭의 `perf` 동사를 더했을 뿐 일 경로는 4 와 같다
PERF_AGENT_MIN = 5          # 성능 탭의 `perf` 동사가 든 판
COPY_AGENT_MIN = 6          # 관제소의 사본을 받는 `copy-*` 동사가 든 판 — 일을 받는 것과는 상관없다
LINE_AGENT_MIN = 8          # 한 줄의 실행(submit 의 `line`, 이슈 #20701)을 아는 판 — 그 아래는 그 칸을 버린다
NET_MAX_AGENT_MIN = 12      # 최대 속도의 `net-max` 동사와 `stat` 의 `net_max` 칸이 든 판(이슈 #20768)
REASONS = ("off", "unseen", "down", "auth", "agent", "power", "net", "closed", "noheavy", *pcnet.CODES, "busy")
TAKEN_OUT = ("off", "power", "net", "closed")      # 사람·조건이 뺀 것 — 과부하(`busy`)는 안 센다. 무거운 시험을 안 받게 둔 것(`noheavy`)도 안 센다:
# 여기 든 까닭은 도는 실행도 다른 PC 로 옮긴다(`pcrun`)
# 트래픽 한도(`pcnet.CODES`)는 `TAKEN_OUT` 에 안 넣는다 — 도는 시험을 취소하고 옮기면 처음부터 다시 받아 전체 양이 오히려 는다(이슈 #20768)


def _hm(t, now):
    d = time.localtime(t)
    return time.strftime("%H:%M" if d[:3] == time.localtime(now)[:3] else "%m-%d %H:%M", d)


def _off_text(row, now):
    if row["off_until"] == OFF_UNTIL_ON:
        return "빼 둠 — 다시 켤 때까지"
    return f"빼 둠 — {_hm(row['off_until'], now)} 까지"


def _in_net(addrs, cidr):
    net = ipaddress.IPv4Network(cidr, strict=False)
    for a in addrs or ():
        try:
            if ipaddress.IPv4Address(a) in net:
                return True
        except ValueError:
            continue
    return False


LOST = ("resolve", "conn", "timeout")       # ssh 가 PC 까지 못 간 `Reply.kind`
_NO_NAME = re.compile(r"Could not resolve hostname ([^\s:]+)")


def lost_name(p):
    """이름이 안 풀려 못 닿는 것이면 그 이름, 아니면 빈 글. `p` 는 표본 상태나 보드 항목이다(`kind`·`err`·`way`).

    이름이 안 풀려 마지막 주소로 갔는데 거기서도 답이 없는 것도 이름 쪽이다 — 그새 PC 의 주소가 바뀌었으면 PC 는 켜져 있다."""
    if p.get("kind") not in LOST:
        return ""
    if way := p.get("way"):
        return way["host"]
    return ((m := _NO_NAME.search(p.get("err") or "")) and m[1]) or ("모르는 이름" if p["kind"] == "resolve" else "")


def lost_text(p):
    """못 닿는 까닭 한 마디 — 「이름이 안 풀린다」와 「PC 가 답이 없다」를 가른다(이슈 #20797). 앞의 것은 PC 가 켜져 있을 수 있다."""
    host, way = lost_name(p), p.get("way") or {}
    if not host:
        return "PC 가 답이 없다"
    if not way.get("addr"):
        return f"이름이 안 풀린다({host})"
    if way["other"]:
        return f"이름이 안 풀린다({host}) · 마지막 주소 {way['addr']} 에는 다른 기기가 있다"
    return f"이름이 안 풀리고({host}) 마지막 주소 {way['addr']} 도 답이 없다"


def lost_word(p):
    """`lost_text` 의 낱말 — 칩과 표가 쓴다."""
    return "이름 안 풀림" if lost_name(p) else "답 없음"


def way_text(p):
    """이름이 안 풀려도 마지막 주소로 닿고 있으면 그 말, 아니면 빈 글."""
    way = p.get("way")
    return f"이름({way['host']})이 안 풀려 마지막 주소 {way['addr']} 로 간다" if way and way["addr"] and p.get("kind") == "ok" else ""


def reasons(row, st, now):
    """이 PC 가 지금 일을 안 받는 까닭들(`REASONS` 차례). 비었으면 받는다. 못 닿은 것(`down`)에는 짧은 낱말 `word` 가 붙는다. `st` 는 표본 상태 사전
    `{"kind", "err", "at", "last_ok_at", "sample", "traffic", "way"}` 또는 None(아직 한 번도 안 쟀다). `traffic` 이 없으면 트래픽은 안 잰 것이다."""
    out = []

    def add(code, text, **more):
        out.append({"code": code, "text": text, **more})

    if is_off(row, now):
        add("off", _off_text(row, now))
    kind = None if st is None else st["kind"]
    sample = None if st is None else st.get("sample")
    if kind is None or (kind == "ok" and sample is None):
        add("unseen", "아직 안 쟀다")
        return out
    check = f"bin/pc check {row['name']}"
    if kind in LOST:
        last = st.get("last_ok_at")
        add("down", lost_text(st) + (f" — 마지막 닿음 {_hm(last, now)}" if last else ""), word=lost_word(st))
        return out
    if kind in ("nokey", "auth", "hostkey"):
        add("auth", {"nokey": f"관제소 키가 없다 — {check}",
                     "hostkey": f"이 PC 의 호스트 키를 모른다 — {check}"}.get(kind, f"관제소 키를 안 받는다 — {check}"))
        return out
    if kind != "ok" or (sample.get("version") or 0) < AGENT_MIN:
        add("agent", f"PC 쪽 프로그램이 없거나 낡았다 — {check}")
        if kind != "ok":
            return out
    if row["only_on_power"] and sample.get("mains") is not True:
        add("power", "전원에 안 꽂혔다")
    if row["only_on_net"] and not _in_net(sample.get("addrs"), row["only_on_net"]):
        add("net", "사내망 밖이다")
    if sample.get("accepting") is False:
        add("closed", "PC 에서 닫음")
    if row["jobs"] == "run" and not row["slots"]:           # 세션까지 받는 PC 는 세션을 받는다
        add("noheavy", "무거운 시험을 안 받게 해 뒀다")
    if row.get("net_over", "hold") == "hold":
        for hit in pcnet.over(row, st.get("traffic")):
            add(hit["code"], hit["text"])
    if overloaded(sample):
        add("busy", "과부하")
    return out


def alerting(p):
    """알릴 PC 인가 — 늘 켜 둠·빼 두지 않음·잰 적 있음·`reach` 가 거짓(`reach` 는 ssh 가 닿고 PC 쪽 프로그램이 답한 PC 만 참이다).

    그래서 ssh 가 안 닿는 PC(`pc_up` 실패)와, 키·호스트 키가 막혔거나 PC 쪽 프로그램이 없어 답이 안 온 PC(`pc_setup` 실패의 일부)를 센다.
    닿고 답은 하는데 프로그램 판만 낮은 PC 는 `pc_setup` 이 울려도 `reach` 가 참이라 **세지 않는다**(탭 표지와 알림의 차이).
    PC 탭과 성능 탭이 같이 읽는다 — 빼 둔 PC 가 한 탭에서만 위험색이 되지 않게."""
    if p.get("on_mode") != "always" or p.get("reach"):
        return False
    codes = {r["code"] for r in p.get("reasons") or ()}
    return "off" not in codes and "unseen" not in codes


def session_pcs(rows):
    """세션이 뜰 수 있는 PC 의 이름들 — 이 머신과, 작업자로 이어진 적이 있는 PC(거울 폴더가 있다, 이슈 #20676). 지금 끊겨 있어도 든다.
    「세션까지」로 저장한 것만으로는 안 된다: 이어지기 전에는 아무 세션도 그 PC 에 안 뜬다(이슈 #20730). 거울을 못 읽으면 이 머신만이다."""
    try:
        linked = set(mirror.pcs()) - {mirror.LOOP}
    except OSError:
        linked = set()
    return {r["name"] for r in rows if r["ssh"] == "local" or r["name"] in linked}


def tower_sample(board_rows):
    """관제소 PC 의 표본 — 등록부의 `local` 행 것, 등록하지 않았으면 여기서 잰다(작업 PC 만 등록한 관제소가 그렇다). 못 재면 None."""
    for p in board_rows:
        if p["ssh"] == "local":
            return p.get("sample")
    try:
        return local_sample(boxstat.SAMPLER.view(), pcagent.stat())
    except Exception:  # noqa: BLE001 — 까닭 한 줄의 재료다. 못 재면 그 줄이 빠질 뿐이다
        return None


def board(rows, states, now, busy=None, runs=None, busy_load=0, session_up=()):
    """등록 행마다 판정을 붙인 목록(차례는 `rows` 그대로) — 화면·알림·발사 고르기가 같이 읽는다.
    `runs`(`live_runs` 행들)를 주면 `busy` 는 그 PC 의 `state == "running"` 행 수이고 항목에 `"runs"`(그 도는 행들)가 붙는다 —
    안 주면 `busy` 는 `{이름: 지금 도는 일 수}` 그대로(없으면 0)이고 `"runs"` 는 빈 목록.
    `free` 는 무거운 시험을 지금 하나 받을 수 있으면 1, 아니면 0 이다 — 받는 PC 이고, 도는 것도 줄이 방금 부른 것도 없다.
    `crowded` 는 바쁜 PC 인가다(`crowded`, 문턱 `busy_load` % — 안 주면 늘 거짓). `session_up` 은 세션이 뜰 수 있는 PC 인가다(`session_pcs`).
    `traffic` 은 그 PC 의 트래픽(`pcnet.Meter.look`, 안 쟀으면 None — 이슈 #20768).
    `way` 는 그 PC 의 이름이 지금 안 풀리면 `pcaddr.look` 의 값이다(이슈 #20797).
    `at` 은 그 PC 를 마지막으로 부른 벽시계 시각(안 쟀으면 None) — 닿지 않은 PC 도 언제 쟀는지 화면이 말한다(K1)."""
    out = []
    called = {r["pc"] for r in runs or () if heavyline.holds({"pc": r.get("pc"), "called": r.get("called") or 0, "running": False}, now)}
    for row in rows:
        st = states.get(row["name"])
        why = reasons(row, st, now)
        running = [r for r in runs if r.get("pc") == row["name"] and r.get("state") == "running"] if runs is not None else []
        taken = len(running) if runs is not None else (busy or {}).get(row["name"], 0)
        out.append({**row, "takes": not why, "reasons": why, "reach": bool(st) and st["kind"] == "ok",
                    "kind": st["kind"] if st else None, "err": st["err"] if st else "", "at": st.get("at") if st else None,
                    "last_ok_at": st.get("last_ok_at") if st else None, "sample": st.get("sample") if st else None,
                    "traffic": st.get("traffic") if st else None, "way": st.get("way") if st else None,
                    "crowded": crowded(st.get("sample") if st else None, busy_load), "session_up": row["name"] in session_up,
                    "busy": taken, "runs": running,
                    "free": int(not why and row["slots"] > 0 and not taken and row["name"] not in called)})
    return out


def run_started(r, now):
    """`pc_run` 행이 돌기 시작한 epoch 초 — 못 읽으면 `now`."""
    try:
        return time.mktime(time.strptime(r.get("started") or "", "%Y-%m-%dT%H:%M:%S"))
    except (ValueError, OverflowError):
        return now


def run_mins(r, now):
    """몇 분째 도나 — PC 탭의 카드와 성능 탭의 줄이 같은 수를 말한다."""
    return max(0, int(now - run_started(r, now)) // 60)


# ── 30초 표본 스레드와 pcs.json ────────────────────────────────────────────────

TICK_S = 30.0               # 표본 간격
# 성능 탭의 빠른 회차(이슈 #20559). 이 수들은 설정으로 빼지 않는다 — 풀면 ssh 가 몰린다.
PERF_MIN = 5                # `perf` 동사를 아는 가장 낮은 PC 쪽 프로그램 판
GPU_MIN = 13                # `perf` 의 `gpu` 를 아는 가장 낮은 판(이슈 #20864) — 옛 판에는 안 묻고 화면은 GPU 판 없이 선다
FAST_S = 5.0                # 고른 PC
FAST_OTHER_S = 10.0         # 나머지 닿는 PC
FAST_BASE_S = 1.5           # 프로세스 표가 첫 바탕만 잡혔을 때 다음 부르기까지(`boxstat.PROC_MIN_S` 보다 길어야 한다)
FAST_SSH_S = 8              # `perf` 부르기의 ssh 시한 — 온 회차도 이것이다(8 + 되묻는 `stat` 20 이 30초 회차 안에 든다)
SLOW_S = 300.0              # `perf` 가 시한을 넘긴 PC 를 `stat` 으로만 부르는 시간 — 멈춘 부르기가 그 PC 에 회차마다 쌓이지 않게
WATCH_S = 15.0              # 마지막 물음 뒤 이만큼 빠른 회차가 산다
KEEP = 96                   # PC 마다 들고 있는 고리 길이(48분)
BACKOFF_S = 600.0           # 인증·호스트 키 실패 뒤 그 PC 를 안 부르는 시간 — sshd 벌점(PerSourcePenalties)을 안 쌓는다
STATE_FRESH_S = 600         # `pcs.json` 의 `ts` 가 이보다 묵으면 읽는 쪽이 낡은 파일로 본다(알림·CLI 몫)
_WORKERS = 8
_HIST_KEYS = ("load5_core", "mem_avail_pct", "psi_cpu10")


def rows_from_db():
    """등록 행들 — 부를 때마다 DB 를 열고 닫는다."""
    import tracker
    conn = tracker.connect()
    try:
        return rows(conn)
    finally:
        conn.close()


class _Far:
    """다른 PC 하나에 딸린 것. 이름이 같아도 ssh 대상이 바뀌면 다른 기계라 새로 만든다.

    `lock` 은 `sampler.feed` 를 한 번에 하나로 묶는다. 나머지 칸은 `Sampler._lock` 이 지킨다(둘 다 쥘 때는 `lock` 이 먼저다)."""

    def __init__(self, ssh):
        self.ssh, self.sampler, self.lock = ssh, pcperf.RemoteSampler(), threading.Lock()
        self.version = 0            # 마지막으로 닿았을 때의 판 — 모르면 `stat` 부터 부른다
        self.gen = 0                # 온 회차가 부를 때마다 는다 — 그 전에 떠난 빠른 부르기의 답을 버리는 표지
        self.full = self.fast = False       # 지금 부르는 중인가
        self.tired = False          # 빠른 부르기가 실패했다 — 다음 온 회차까지 쉰다
        self.last = self.soon = None        # 마지막으로 부른 단조 시각, 프로세스 바탕을 이어 잴 시각
        self.bases = 0              # 바탕만 잡힌 답이 이어진 수 — 프로세스를 못 읽는 PC 를 1.5초마다 부르지 않게
        self.sick = False           # 답을 못 읽은 것을 이미 적었다
        self.slow = None            # 이 단조 시각까지 `stat` 만 부른다
        self.dry = None             # `perf` 값을 못 받기 시작한 단조 시각 — 받으면 None


def _spawn(fn, *args):
    """빠른 부르기 하나를 데몬 스레드로 — 풀을 쓰면 콘솔이 꺼질 때 매달린 ssh 를 기다린다."""
    threading.Thread(target=fn, args=args, name="pc-fast-ssh", daemon=True).start()


def _box_id(ssh, data):
    """누적 바이트가 어느 기계의 것인지 가르는 글(`pcnet.Meter.feed`). 호스트 이름만으로는 이름이 같은 다른 기계로 대상을 바꾼 것을 못 가른다."""
    host = data.get("host") if isinstance(data, dict) else None
    return f"{ssh} {host if isinstance(host, str) else ''}"


class Sampler:
    """PC 들을 재는 회차 둘. `tick`(온 회차)과 `fast`(빠른 회차)는 저마다 스레드 하나만 부르고, `view`·`kick`·`watch`·`remote` 는
    아무 스레드나 부른다.

    - 온 회차는 `TICK_S` 마다 모든 PC 를 부르고 판정(`kind`)·48분 고리·`pcs.json` 을 만든다.
    - 빠른 회차는 성능 탭이 보는 동안만(`watch`) 돌고 `RemoteSampler` 와 그 PC 의 `sample` 만 새로 한다 — 알림과 일 고르기가 읽는
      판정을 화면을 열었는지에 매이게 하지 않는다.
    - 답은 온 대로 그 PC 몫만 들인다. 한 PC 의 ssh 가 매달려도 다른 PC 의 값이 그것을 기다리지 않는다.
    - 트래픽(`pcnet.Meter`, 이슈 #20768)은 온 회차만 센다 — 차이를 내는 바탕이 하나여야 한다. 상태의 `traffic` 은 `sample` 밖에 둔다(빠른
      회차가 `sample` 을 통째로 갈아 끼운다). 파일은 `state_path` 의 폴더에 두고, 정해 주지 않았으면 부를 때의 `config.PCS_STATE_PATH` 곁이다.

    상태 사전(`_states`)은 바꿀 때마다 통째로 갈아 끼우고 안의 사전도 고치지 않는다 — `view` 가 잠금 없이 읽는다.
    `perf` 답의 `z` 에는 명령줄 원문이 있다 — `RemoteSampler.feed` 말고는 아무 데도 넘기거나 남기지 않는다.
    `now` 는 `clock`(단조 시계)이고 상태에 적는 시각은 `wall`(epoch)이다."""

    def __init__(self, *, rows_fn, runner=None, key=None, box_view=None, local_stat=None,
                 clock=time.monotonic, wall=time.time, state_path=None, runs_fn=None, local_counts=None, net_put=None):
        self._rows_fn, self._runner, self._key = rows_fn, runner, key
        self._runs_fn = runs_fn             # `wall -> live_runs 행들` — 없으면 `busy` 는 0
        self._box_view = box_view or (lambda: boxstat.SAMPLER.view())
        self._local_stat = local_stat or pcagent.stat
        self.clock, self._wall, self._state_path = clock, wall, state_path
        self._local_counts = local_counts or pcnet.local_counts
        self._net_put = net_put or (lambda mbps, by: pcagent.net_max_put(pcagent.ROOT, mbps, by))     # 이 머신의 값 파일
        self._net_busy, self._net_sick = set(), set()      # 최대 속도를 보내는 중인 PC, 실패를 이미 적은 PC
        self._net_was = {}                  # ssh 대상 → 이름. 앞 회차에 최대 속도가 정해져 있던 PC
        self._meter = pcnet.Meter(lambda: os.path.join(os.path.dirname(self._state_path or config.PCS_STATE_PATH), pcnet.FILE))
        self._spawn = _spawn
        self.wake, self.fast_wake = threading.Event(), threading.Event()
        self._lock = threading.Lock()       # `_rest`·`_far`·`_watch`·`_states` 갈아 끼우기 몫
        self._rest = {}                     # 이름 → 이 단조 시각까지 안 부른다
        self._far = {}                      # 이름 → `_Far`
        self._watch = {}                    # 보고 있는 이름(이 머신이면 None) → (이 단조 시각까지, 프로세스도 보나)
        self._states = {}

    def view(self):
        return copy.deepcopy(self._states)

    def remote(self, name):
        """그 PC 의 `RemoteSampler` — 이 머신이거나 모르는 이름이면 None."""
        with self._lock:
            far = self._far.get(name)
        return far and far.sampler

    def dry(self, name):
        """닿기는 하는데 성능 값을 인정 사이(`pcperf.GAP_S`)보다 오래 못 받았나 — 화면이 「재는 중」을 끝없이 말하지 않게."""
        with self._lock:
            far = self._far.get(name)
            return bool(far and far.dry is not None and self.clock() - far.dry > pcperf.GAP_S)

    def watch(self, name, procs):
        """성능 탭이 이 PC 를 보고 있다(이 머신이면 None) — `WATCH_S` 동안 산다. 부르는 쪽이 등록된 이름만 넘긴다.

        이름마다 따로 산다 — 폰과 데스크톱이 다른 PC 를 볼 때 서로의 프로세스 표를 지우지 않게."""
        now, procs = self.clock(), bool(procs)
        with self._lock:
            was = self._watch.get(name)
            new = was is None or was[0] <= now or was[1] != procs
            self._watch[name] = now + WATCH_S, procs
            if name in self._far:
                self._far[name].sampler.gpu_wanted()
                if new:
                    self._far[name].last = None     # 간격을 기다리지 않고 바로 부른다
        if new:
            self.fast_wake.set()

    def kick(self, name=None):
        """스레드를 깨워 바로 한 회차 — 쉬는 PC 의 쉬기는 풀지 않는다(`name` 은 부르는 쪽 모양을 맞추려고 받는다)."""
        self.wake.set()

    def retarget(self, name):
        """그 PC 의 쉬기를 풀고 깨운다 — ssh 대상을 새로 정했을 때만(인증 실패 쉬기는 옛 대상 몫이다)."""
        with self._lock:
            self._rest.pop(name, None)
        self.wake.set()

    def _sync(self, rows):
        """등록 행에 맞춘다 — 빠진 이름은 버리고 ssh 대상이 바뀐 PC 는 새로 시작한다."""
        with self._lock:
            names = {r["name"] for r in rows}
            self._far = {r["name"]: far if (far := self._far.get(r["name"])) and far.ssh == r["ssh"] else _Far(r["ssh"])
                         for r in rows if r["ssh"] != "local"}
            self._rest = {n: until for n, until in self._rest.items() if n in names}
            self._states = {n: st for n, st in self._states.items() if n in names}

    def _local(self):
        try:
            return Reply("ok", self._local_stat(), "")
        except Exception as exc:  # noqa: BLE001 — 이 머신 표본이 터져도 다른 PC 는 잰다
            return Reply("agent", None, type(exc).__name__)

    def _ask(self, far, words, **kw):
        try:
            reply = call(far.ssh, words, runner=self._runner, key=self._key, **kw)
        except Exception as exc:  # noqa: BLE001 — PC 하나의 예외는 그 PC 몫으로 가둔다
            return Reply("agent", None, type(exc).__name__)
        if words[0] == "perf" and reply.kind == "agent":
            return Reply("agent", None, "")         # 오류 글이 답의 꼬리일 수 있다 — 거기 명령줄 원문이 들었다
        return reply

    def _words(self, name, far, now):
        """`_lock` 을 쥔 채 부른다. 보고 있는 PC 는 온 회차도 `procs` 를 싣는다 — 빠진 표본을 먹으면 수집기가 프로세스 표를 버린다."""
        if far.version < PERF_MIN or (far.slow is not None and now < far.slow):
            return ["stat"]
        until, procs = self._watch.get(name, (0, False))
        gpu = far.sampler.gpu_word() if far.version >= GPU_MIN else ""
        return ["perf", *(["procs"] if procs and until > now else []), *([gpu] if gpu else [])]

    def _feed(self, name, far, words, data):
        """`perf` 답을 그 PC 의 수집기에 — `far.lock` 을 쥔 채 부른다. 못 읽은 답은 빈 값일 뿐 판정을 안 건드린다."""
        try:
            far.sampler.feed(data, self._wall())
            far.sick, far.dry = False, None
        except Exception as exc:  # noqa: BLE001 — PC 가 보낸 값은 믿지 않는다
            if not far.sick:                        # 글은 안 적는다 — 답의 일부가 들 수 있다. 이어지는 실패도 한 줄이다
                print(f"pc-perf {name}: 답을 못 읽었다 — {type(exc).__name__}", file=sys.stderr)
            far.sick = True
            far.dry = self.clock() if far.dry is None else far.dry
        base = "procs" in words and far.sampler.view()["procs"]["state"] == "measuring"
        far.bases = far.bases + 1 if base else 0
        far.soon = self.clock() + FAST_BASE_S if far.bases == 1 else None

    def _apply(self, name, old, reply, local):
        """앞 상태 + 이번 답 → 새 상태 사전. kind 가 ok 가 아니면 표본만 비우고 last_ok_at·hist·traffic 은 둔다."""
        wall = self._wall()
        sample, kind, err = None, reply.kind, reply.err
        if kind == "ok":
            try:
                sample = local_sample(self._box_view(), reply.data) if local else normalize(reply.data)
            except Exception as exc:  # noqa: BLE001 — 모양이 어긋난 답
                kind, err = "agent", type(exc).__name__
        hist = list(old["hist"]) if old else []
        last_ok = old["last_ok_at"] if old else None
        if sample is not None:
            last_ok = wall
            hist.append({"at": wall, **{k: sample.get(k) for k in _HIST_KEYS}})
            hist = hist[-KEEP:]
        return {"kind": kind, "err": err if kind != "ok" else "", "at": wall, "last_ok_at": last_ok,
                "sample": sample, "hist": hist, "traffic": self._meter.look(name, wall)}

    def _full(self, name, far, now):
        """온 회차의 PC 하나 — 부르고 바로 들인다. → (새 상태, 답의 갈래)."""
        with far.lock, self._lock:
            far.gen += 1
            far.full, far.last = True, now
            words = self._words(name, far, now)
        reply = self._ask(far, words, **({"timeout": FAST_SSH_S} if words[0] == "perf" else {}))
        if words[0] == "perf" and reply.kind in ("agent", "timeout"):
            with self._lock:
                far.dry = now if far.dry is None else far.dry
                if reply.kind == "timeout":         # 죽은 마운트나 멈춘 프로세스 하나에 걸린 것이다 — `stat` 은 그것을 안 읽는다
                    far.slow = now + SLOW_S
            words = ["stat"]                        # 성능 값을 못 낸다고 일을 못 받는 PC 로 떨어뜨리지 않는다(프로그램을 옛것으로 되돌린 때도)
            reply = self._ask(far, words)
        with far.lock:
            if words[0] == "perf" and reply.kind == "ok":
                self._feed(name, far, words, reply.data)
                if not far.sick:                # `far.lock` 안이라 수집기의 누적은 방금 먹인 답의 것이다
                    self._meter.feed(name, _box_id(far.ssh, reply.data), reply.data.get("mono"), far.sampler.net_counts(), self._wall())
            with self._lock:
                st = {**self._apply(name, self._states.get(name), reply, False), "way": pcaddr.look(far.ssh)}
                far.full = far.tired = False
                if st["sample"]:
                    far.version = _num(st["sample"]["version"]) or 0
                if self._far.get(name) is far:
                    self._states = {**self._states, name: st}
        self.fast_wake.set()
        return st, reply.kind

    def tick(self, now):
        rows = self._rows_fn()
        self._sync(rows)
        with self._lock:
            resting = {n for n, until in self._rest.items() if until > now}
            jobs = [(n, far) for n, far in self._far.items() if n not in resting]
            new = dict(self._states)                # 안 부른 PC 는 앞 상태 그대로
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(_WORKERS, len(jobs) or 1)) as pool:
            futs = {n: pool.submit(self._full, n, far, now) for n, far in jobs}
            for r in rows:
                if r["ssh"] == "local":
                    reply = self._local()
                    if reply.kind == "ok":          # 호스트 이름이 답에 있다 — 답이 없으면 어느 기계의 누적인지 모른다
                        self._meter.feed(r["name"], _box_id("local", reply.data), self.clock(), self._local_counts(), self._wall())
                    st = new[r["name"]] = self._apply(r["name"], new.get(r["name"]), reply, True)
                    with self._lock:
                        self._states = {**self._states, r["name"]: st}
            for n, f in futs.items():
                new[n], kind = f.result()
                if kind in ("auth", "hostkey"):
                    with self._lock:
                        self._rest[n] = now + BACKOFF_S
        wall = self._wall()
        runs = self._runs_fn(wall) if self._runs_fn else None
        write_state(self._state_path or config.PCS_STATE_PATH, board(rows, new, wall, runs=runs, session_up=session_pcs(rows)), wall)
        self._meter.keep(r["name"] for r in rows)
        self._meter.save()
        self._send_net_max(rows, new)

    def _send_net_max(self, rows, states):
        """저장한 최대 속도를 PC 의 값 파일에 맞춘다 — 이번 답이 말한 것과 다를 때만. 보낸 것은 다음 회차의 표본이 확인한다. 판정을 다 적은
        뒤에 따로 도는 스레드로 보내, 느린 PC 가 회차를 늦추지 않는다. `WATCHDOG_NET_MAX=off` 는 사본 콘솔과 시험의 것이다."""
        if os.environ.get("WATCHDOG_NET_MAX") == "off":
            return
        by, here = None, {r["ssh"] for r in rows}
        for ssh, name in self._net_was.items():
            if ssh not in here:             # 등록을 지웠거나 ssh 대상을 바꿨다 — 카드가 없어지니 한 번 풀어 본다. 꺼진 PC 의 몫은 지우기 글이 말한다
                self._spawn(self._put_net_max, name, ssh, 0, net_max_owner())
        self._net_was = {r["ssh"]: r["name"] for r in rows if _net_max_want(r)}
        for r in rows:
            st = states.get(r["name"])
            if not st or st["kind"] != "ok":
                continue
            by = by or net_max_owner()
            mbps = net_max_due(r, st["sample"], by)
            with self._lock:
                if mbps is None or r["name"] in self._net_busy:
                    continue
                self._net_busy.add(r["name"])
            self._spawn(self._put_net_max, r["name"], r["ssh"], mbps, by)

    def _put_net_max(self, name, ssh, mbps, by):
        try:
            if ssh == "local":
                why = "" if self._net_put(mbps, by).get("ok") else "거절"
            else:
                reply = call(ssh, ["net-max", str(mbps), by], runner=self._runner, key=self._key)
                why = "" if reply.kind == "ok" else reply.kind
        except Exception as exc:  # noqa: BLE001 — PC 하나의 실패는 그 PC 몫으로 가둔다
            why = type(exc).__name__
        with self._lock:
            self._net_busy.discard(name)
            first = why and name not in self._net_sick
            self._net_sick = self._net_sick | {name} if why else self._net_sick - {name}
        if first:                                           # 이어지는 실패는 한 줄이다
            print(f"pc-net-max {name}: 값을 못 보냈다 — {why}", file=sys.stderr)

    def fast(self, now):
        """빠른 회차 — 때가 된 PC 를 띄우기만 하고 답을 기다리지 않는다. → 다음에 볼 때까지 초, 보는 이가 없으면 None."""
        with self._lock:
            self._watch = {n: w for n, w in self._watch.items() if w[0] > now}
            if not self._watch:
                return None
        self._sync(self._rows_fn())
        jobs, wait = [], FAST_OTHER_S
        with self._lock:
            flying = sum(far.fast for far in self._far.values())
            for name, far in sorted(self._far.items(), key=lambda kv: kv[0] not in self._watch):     # 고른 PC 먼저
                st = self._states.get(name)
                if far.full or far.fast or far.tired or st is None or st["kind"] != "ok":
                    continue
                every = FAST_S if name in self._watch else FAST_OTHER_S
                due = now if far.last is None else min(far.last + every, far.soon or math.inf)
                if due > now:
                    wait = min(wait, due - now)
                    continue
                if name not in self._watch and flying >= _WORKERS:
                    continue                        # 답이 하나 돌아오면 깨워 다시 본다
                flying += 1
                far.fast, far.last, far.soon = True, now, None
                jobs.append((name, far, far.gen, self._words(name, far, now)))
                wait = min(wait, every)
        for job in jobs:
            try:
                self._spawn(self._fast_one, *job)
            except RuntimeError:                    # 스레드를 못 띄웠다 — 다음 온 회차까지 쉰다
                with self._lock:
                    job[1].fast, job[1].tired = False, True
        return min([wait, *(max(0.0, far.soon - now) for _n, far, _g, _w in jobs if far.soon)])

    def _fast_one(self, name, far, gen, words):
        reply = self._ask(far, words, timeout=FAST_SSH_S)
        with far.lock:
            with self._lock:
                mine = far.gen == gen               # 그 사이 온 회차가 불렀으면 이 답은 낡았다
            ok = mine and reply.kind == "ok"
            if ok and words[0] == "perf":
                self._feed(name, far, words, reply.data)
            try:
                sample = normalize(reply.data) if ok else None
            except Exception:  # noqa: BLE001 — 모양이 어긋난 답. 판정은 온 회차 몫이다
                sample = None
            with self._lock:
                far.fast = False
                if mine:
                    far.tired = sample is None
                st = self._states.get(name)
                if sample and self._far.get(name) is far and st and st["kind"] == "ok":
                    self._states = {**self._states, name: {**st, "sample": sample}}
        self.fast_wake.set()


def write_state(path, board_rows, ts):
    """`pcs.json` 을 통째로 바꿔 쓴다(임시 파일 + `os.replace`) — 읽는 쪽이 반쯤 쓴 파일을 못 본다."""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"ts": int(ts), "pcs": board_rows}, f, ensure_ascii=False)
    os.replace(tmp, path)


def read_state(path=None):
    """`pcs.json` → 사전, 없거나 깨졌거나 사전이 아니면 None(어떤 실패도 던지지 않는다)."""
    try:
        with open(path or config.PCS_STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


SAMPLER = Sampler(rows_fn=rows_from_db, runs_fn=runs_from_db)     # 스레드를 안 띄운 프로세스(시험·도구)에서는 빈 값에 머문다


def current_board(now=None):
    """지금 등록 행 + 표본 상태로 낸 판정 목록 — 콘솔 화면·API 가 읽는다. DB 는 한 번만 연다."""
    import defaults
    import tracker
    now = time.time() if now is None else now
    conn = tracker.connect()
    try:
        listed, runs, busy_load = rows(conn), live_runs(conn, now), defaults.get(conn, "pc.busy_load")
    finally:
        conn.close()
    return board(listed, SAMPLER.view(), now, runs=runs, busy_load=busy_load, session_up=session_pcs(listed))


def _setting(key):
    """설정 값 하나 — 부를 때마다 DB 를 열고 닫는다."""
    import defaults
    import tracker
    conn = tracker.connect()
    try:
        return defaults.get(conn, key)
    finally:
        conn.close()


def can_use_tower(repo, kind):
    """그 저장소 선언의 종류가 타워에서도 도나(`tower`) — 선언에 없는 종류는 거짓."""
    kinds = ((config.MERGE_REPOS.get(repo) or {}).get("pcrun") or {}).get("kinds") or {}
    return bool((kinds.get(kind) or {}).get("tower"))


def _loop(s):
    """`TICK_S` 마다 한 회차. 깨우면(`kick`) 바로 한 회차. 한 회차가 터져도 고리는 산다."""
    while True:
        s.wake.clear()
        due = s.clock() + TICK_S
        try:
            s.tick(s.clock())
        except Exception:  # noqa: BLE001 — 수집기는 죽지 않는다. 다음 회차가 다시 잰다
            traceback.print_exc()
        s.wake.wait(max(0.0, due - s.clock()))


def _fast_loop(s):
    """빠른 회차의 고리 — 온 회차와 스레드를 나눠, 매달린 ssh 하나가 고른 PC 의 5초를 세우지 않게 한다. 보는 이가 없으면 잔다."""
    while True:
        s.fast_wake.clear()
        try:
            wait = s.fast(s.clock())
        except Exception:  # noqa: BLE001 — 한 회차가 터져도 고리는 산다
            traceback.print_exc()
            wait = FAST_S
        s.fast_wake.wait(wait)


_THREAD = _FAST = None


def start_thread():
    """콘솔이 뜰 때 부른다(`console._pc_sampler`) — 데몬 스레드 `pc-stat`(온 회차)과 `pc-fast`(빠른 회차). 다시 불러도 하나씩이다."""
    global _THREAD, _FAST
    if _FAST is None or not _FAST.is_alive():
        _FAST = threading.Thread(target=_fast_loop, args=(SAMPLER,), name="pc-fast", daemon=True)
        _FAST.start()
    if _THREAD is None or not _THREAD.is_alive():
        _THREAD = threading.Thread(target=_loop, args=(SAMPLER,), name="pc-stat", daemon=True)
        _THREAD.start()
    return _THREAD


# ── `bin/pc` 의 글 — 목록 줄과 `check` 보고(순수 함수, 이 머신 일은 `bin/pc` 몫) ───────────────────

SESSION_NOT_YET = "「세션까지」는 아직 안 된다"
CHECK_SESSION_NOTE = ("· 세션은 아직 이 PC 에 안 뜬다 — claude 와 로그인, 저장소는 세션이 뜨게 될 때 필요하다. "
                      "무거운 실행은 이것 없이도 받는다")
_DISK_FREE_MIN = 20 << 30       # 홈 디스크 여유 하한 — 이 밑이면 `check` 가 ✘
_AGENT_DIR = "~/.local/share/watchdog-pc"


def jobs_text(p):
    """보드 항목의 「받는 일」 글 — `bin/pc`·발사문·PC 카드가 같은 말을 한다. 「세션까지」로 저장했어도 세션이 뜰 수 없는 PC 면 그렇다고 적는다."""
    if p.get("jobs") != "session":
        return "무거운 실행만"
    return "세션까지" if p.get("session_up") else f"무거운 실행만({SESSION_NOT_YET})"


def heavy_text(p):
    """보드 항목이 무거운 시험을 받는 형편 한 마디 — PC 마다 한 번에 하나라 수가 없다. `bin/pc`·발사문이 쓴다."""
    return "무거운 시험은 안 받는다" if not p["slots"] else "비었다" if p["free"] else "도는 중"


def list_lines(board, now):
    """`board` 목록(콘솔 `/api/pcs/list` 의 `pcs`) → `bin/pc` 가 찍을 줄들. 시각은 까닭 글에 이미 들어 있어 `now` 는 쓰지 않는다."""
    if not board:
        return ["등록한 PC 가 없다 — 설정 화면 「PC」 카드에서 더한다"]
    taking = [p for p in board if p["takes"]]
    out = [f"PC {len(board)}대 — 일을 받는 PC {len(taking)} · 비어 있는 PC {sum(p['free'] for p in taking)}"]
    for p in board:
        jobs, top = jobs_text(p), net_max_view(p, p.get("sample"), "")
        if not p["takes"]:
            out.append(f"{p['name']}  안 받는다 — {' · '.join(r['text'] for r in p['reasons'])}  {jobs}" + (f"  {top['text']}" if top else ""))
            continue
        s = p.get("sample") or {}
        parts = [heavy_text(p)]
        if s.get("load15_core") is not None:
            parts.append(f"부하 {s['load15_core']:.2f}/코어")
        if p.get("crowded"):
            parts.append(f"바쁨(5분 {s['load5_core']:.2f})")
        if s.get("mem_avail_pct") is not None:
            parts.append(f"메모리 {100 - s['mem_avail_pct']:.0f}%")
        if t := p.get("traffic"):
            day, hour = (f"{pcnet.gb(t[k])}{f'/{cap}' if (cap := p.get(col)) else ''}GB" for k, col in (("day", "net_cap_gb"), ("hour", "net_hour_gb")))
            parts.append(f"트래픽 오늘 {day} · 1시간 {hour}")
        if top:
            parts.append(top["text"])
        if way := way_text(p):
            parts.append(way)
        out.append(f"{p['name']}  받는다  {' · '.join(parts)}  {jobs}")
    return out


def prompt_section(board, kinds, now):
    """발사문의 「쓸 수 있는 PC」 절(설계 2.6) — `kinds` 가 비거나 `board` 가 None 이면 빈 글. 받는 PC(`takes`)만 줄을 싣는다.
    위치 글자는 자리표시자로 둔다."""
    if not kinds or board is None:
        return ""
    out = ["", "## 쓸 수 있는 PC", "",
           f"발사 때({time.strftime('%H:%M', time.localtime(now))}) 등록 PC 다. 노는 PC 가 있으면 무거운 실행을 "
           "`{wd_bin}/pc-run <종류>` 로 그리로 보낸다 — 이 저장소의 종류: " + ", ".join(kinds)
           + ". 한 PC 를 집으려면 `--pc <이름>`. 오래 돌았으면 보내기 전에 `{wd_bin}/pc` 로 다시 본다."
           + (" 전체 시험은 머지 뒤 main 에서 3시간마다 돈다. 세션은 바꾼 곳의 시험과 짧은 점검(`claude-test --only precheck`)을 돌린다. "
              "중심 모듈이나 셸처럼 넓게 바꾼 일만 머지 등록 전에 한 번 `{wd_bin}/pc-run claude-test` 로 보내고, 진 것은 `--rerun` 으로 "
              "그 시험만 다시 돈다. 같은 이슈가 24시간 안에 전체 시험을 다시 부르면 까닭을 묻는다." if "claude-test" in kinds else "")]
    for kind, spec in kinds.items():          # 캡처를 돌려주는 종류(`results`)는 쓰는 법 한 줄 — 인자는 그 종류의 `usage` 가 든다
        if (spec or {}).get("results"):       # (칸이 없는 옛 명세는 거짓. `usage` 없는 종류에 다른 종류의 인자를 박지 않는다)
            args, _, note = ((spec.get("usage") or "").strip()).partition(" — ")      # `<인자> — <덧말>` 꼴
            out.append(f"- `{kind}` 는 캡처를 돌려준다: `{{wd_bin}}/pc-run {kind} --out <자리>" + (f" -- {args}" if args else "")
                       + "`" + (f" — {note}" if note else ""))
    taking = [p for p in board if p.get("takes")]
    for p in taking:
        parts = [heavy_text(p)]
        load = (p.get("sample") or {}).get("load15_core")
        if load is not None:
            parts.append(f"부하 {load:.2f}/코어")
        parts.append(jobs_text(p))
        out.append(f"- {p['name']} — " + " · ".join(parts))
    if not taking:
        out.append("지금 일을 받는 PC 가 없다 — 무거운 실행은 이 자리에서 돈다")
    return "\n".join(out) + "\n"


LIVE_PLAYWRIGHT = "1.59.1"        # 타워 e2e 에서 잰 playwright 판 — `bin/pc check` 가 PC 에 깔라고 안내하는 판
# 그 판의 앞 두 마디(`1.59`)가 `live` 종류의 needs 낱말 `playwright>=1.59`(`.watchdog/repo.toml`)와 같아야 한다 — 그물
# `tests/test_pc_cli.py` `test_live_playwright_floor_matches_the_live_kind`. `bin/pc check` 는 이 낱말로 PC 쪽 판정과 견준다.
LIVE_PLAYWRIGHT_NEED = "playwright>=" + ".".join(LIVE_PLAYWRIGHT.split(".")[:2])
_LIVE_NODE_DIR = "~/.local/share/watchdog-pc/node"
# Playwright 1.59.1 은 Ubuntu 26.04 를 몰라 브라우저 받기를 거절한다 — 아는 판으로 대면 같은 x64 빌드를 받는다(12-11 lg 실측, 해시 같음).
LIVE_PLATFORM_OVERRIDE = "PLAYWRIGHT_HOST_PLATFORM_OVERRIDE=ubuntu24.04-x64"


def _live_lines(target, live):
    """`bin/pc check` 의 라이브 준비 줄 — 알림이라 못 갖춰도 `bad` 에 안 넣는다(`· ` 머리: 그 PC 로 live 가 안 갈 뿐)."""
    out = []
    ver = (live.get("node") or {}).get("version")
    m = re.match(r"v?(\d+)\.", ver) if isinstance(ver, str) else None
    out.append(f"✔ Node {ver}" if m and int(m.group(1)) >= 22 else "· Node 22 이상이 없다 — live 와 전체 시험은 이 PC 로 안 간다")
    pw = live.get("playwright")
    install = f"  $ ssh {target} 'npm install --prefix {_LIVE_NODE_DIR} playwright@{LIVE_PLAYWRIGHT}'"
    if not pw:
        out.append("· Playwright 가 없다 — live 와 전체 시험은 이 PC 로 안 간다")
        out.append(install)
    else:
        floor = LIVE_PLAYWRIGHT_NEED.split(">=", 1)[1]
        if not pcagent.needs_missing([LIVE_PLAYWRIGHT_NEED], tools=live):   # PC 쪽 입장 판정과 같은 함수로 견준다
            out.append(f"✔ Playwright {pw['version']} ({pw.get('path')})")
        elif pw.get("version"):
            out.append(f"· Playwright {pw['version']} 은 {floor} 보다 낮다 — live 와 전체 시험은 이 PC 로 안 간다")
            out.append(install)
        else:                              # 판을 못 읽으면 PC 쪽도 거절한다(`needs_missing` — 판 없음은 없음)
            out.append(f"· Playwright 판을 못 읽었다({pw.get('path')}) — live 와 전체 시험은 이 PC 로 안 간다")
            out.append(install)
        rev = f" {pw['shell_rev']}" if pw.get("shell_rev") else ""     # browsers.json 을 못 읽으면 판을 모른다
        if pw.get("shell"):
            out.append(f"✔ Chromium headless shell{rev}")
        else:
            out.append(f"· Chromium headless shell{rev} 가 없다 — live 와 전체 시험은 이 PC 로 안 간다")
            out.append(f"  $ ssh {target} '{_LIVE_NODE_DIR}/node_modules/.bin/playwright install --only-shell chromium'")
            out.append(f"  → OS 판을 모른다며 거절하면(Ubuntu 26.04) 그 명령 앞에 {LIVE_PLATFORM_OVERRIDE} 를 붙인다")
        if pw.get("shell") and not pw.get("full"):      # 되살아난 화면(뒤로 가기 캐시)은 headless shell 에 없다(이슈 #20785)
            out.append("· 전체 Chromium 이 없다 — 전체 시험의 되살아난 화면 시험(tests/test_screensend_js.py)이 이 PC 에서 진다")
            out.append(f"  $ ssh {target} '{_LIVE_NODE_DIR}/node_modules/.bin/playwright install --no-shell chromium'")
    out.append("✔ openssl" if live.get("openssl") else "· openssl 이 없다 — live 는 이 PC 로 안 간다")
    out.append("✔ Google Chrome — channel chrome 하네스도 돈다" if live.get("chrome")
               else "· Google Chrome 이 없다 — channel chrome 하네스(8개)는 타워에서")
    return out


def _java_lines(java):
    """`bin/pc check` 의 java 줄 — 알림이라 `bad` 에 안 넣는다. 이 줄은 PATH 의 java 다 — 종류가 `JAVA_HOME` 을 주면 PC 쪽이 보낼 때
    그 자리로 다시 잰다(이슈 #20547 — JDK 가 홈 아래에만 있는 PC 도 받는다)."""
    gate = "java>=N 을 요구하면서 JAVA_HOME 을 안 주는 종류는 이 PC 로 안 간다"
    if not java:
        return [f"· PATH 에 Java 가 없다 — {gate}"]
    if not java.get("version"):
        return [f"· PATH 의 Java 판을 못 읽었다({java.get('path')}) — {gate}"]
    return [f"✔ Java {java['version']} ({java.get('path')})"]


def kind_lines(kinds, table, name):
    """`bin/pc check` 의 종류 줄 — 사이트 값을 쓰는 종류마다 그 PC 로 가나(이슈 #20547). `kinds` 는 `pcrun.kinds_at`, `table` 은
    사이트 설정 `[pcrun.env]`. 알림이라 `bad` 에 안 넣는다 — 일부러 막아 둔 종류도 여기 선다."""
    import pcrun        # 늦은 import — pcrun 이 pcs 를 import 한다
    out = []
    for kind, spec in sorted(kinds.items()):
        if not any(v.startswith("site:") for v in spec["env"].values()):
            continue
        env, missing = pcrun.resolve_env(spec["env"], table, name)
        if missing:
            out.append(f"· 종류 {kind} 는 이 PC 로 안 보낸다 — {pcrun.env_gap(name, missing)}")
        else:
            home = env.get("JAVA_HOME")
            out.append(f"✔ 종류 {kind} 의 사이트 값이 있다" + (f" — JAVA_HOME {home}" if home else ""))
    return out


def _scp_cmd(target, wd_dir):
    return f"scp {wd_dir}/pcagent.py {target}:{_AGENT_DIR[2:]}/pcagent.py"


def _scp_line(target, wd_dir):
    return "  $ " + _scp_cmd(target, wd_dir)


def seed_shas(data):
    """`seed-has` 답의 커밋 목록(글만) — 칸이 없으면(그 칸 앞의 판) None."""
    shas = data.get("shas") if isinstance(data, dict) else None
    return [x for x in shas if isinstance(x, str)] if isinstance(shas, list) else None


def seed_verdict(data, present):
    """`seed-has` 의 ok 답과 그 커밋 가운데 이 머신에 있는 것(`pcsnap.local_commits`, 못 물었으면 None) → 판정.

    `seeded`(이 머신에 있는 커밋이 하나라도 있다 — push 가 차이만 보낸다) · `none`(PC 에 ref 가 없다) · `foreign`(ref 는
    있는데 모두 이 머신에 없는 커밋이다 — push 가 저장소 전체를 보낸다) · `unknown`(이 머신에서 못 물었다). 실행 ref 의
    커밋도 센다 — 씨앗 ref 가 아직 없어도 그 push 가 씨앗을 만든다. `pcrun` 과 `bin/pc check` 가 함께 쓴다."""
    shas = seed_shas(data)
    if shas is None:
        return "seeded" if data.get("has") else "none"
    if not shas:
        return "none"
    if present is None:
        return "unknown"
    return "seeded" if present & set(shas) else "foreign"


SEED_FOREIGN = "씨앗이 이 머신에 없는 커밋이다"


def seed_report(row, repo, reply, *, present=None, wd_dir, cli_bin):
    """`bin/pc check` 의 씨앗 줄 → `(줄들, ✔ 인가)`. 순수 — `reply` 는 `call(…, ["seed-has", repo])` 의 답, `present` 는
    그 커밋 가운데 이 머신에 있는 것(`pcsnap.local_commits`)이다. 판정은 `pc-run` 과 같은 `seed_verdict` 다.

    씨앗이 없거나 이 머신에 없는 커밋만 가리키면 `pc-run` 이 그 PC 에 push 하지 않는다(`pcrun._Run.seeded`). 이 머신
    (`local`)은 push 하지 않으니 줄이 없고, 지금 자리가 등록 저장소가 아니면(`repo` 빈 글) 안 본다는 한 줄만 낸다."""
    if row["ssh"] == "local":
        return [], True
    if not repo:
        return ["  (씨앗 — 지금 자리가 등록 저장소가 아니라 안 봤다. 저장소 안에서 부르면 본다)"], True
    hint = f"  $ {cli_bin}/pc seed {row['name']}"
    data = reply.data if isinstance(reply.data, dict) else {}
    if reply.kind == "ok":
        verdict = seed_verdict(data, present)
        if verdict == "seeded":
            return [f"✔ 씨앗 {repo}" + ("" if data.get("has") else " — 실행 ref 로, 씨앗 ref 는 다음 실행이 만든다")], True
        if verdict == "none":
            return [f"✘ 씨앗이 없다({repo}) — 심기 전에는 pc-run 이 이 PC 로 보내지 않는다", hint], False
        if verdict == "foreign":
            return [f"✘ {SEED_FOREIGN}({repo}) — 다시 심기 전에는 pc-run 이 이 PC 로 보내지 않는다", hint], False
        return [f"✘ 씨앗을 이 머신의 저장소와 못 대조했다({repo})"], False
    if reply.kind == "agent" and data.get("code") == "bad-request":      # 판 4 앞의 사본은 모르는 동사로 거절한다
        return ["✘ PC 쪽 프로그램이 씨앗 묻기(seed-has)를 모른다 — 다시 복사한다",
                _scp_line(row["ssh"], wd_dir)], False
    why = f"{data.get('code') or reply.kind} {data.get('reason') or reply.err or ''}".strip()
    return [f"✘ 씨앗을 못 물었다 — {why}"], False


HUB = "hub"                     # 명령을 치는 자리가 관제소 PC 다. 다른 자리는 그 PC 의 이름이다
SESSION_PYTHON = (3, 14)        # 대화 기록을 묶는 잡이 이 판의 `compression.zstd` 를 쓴다
LEVELS = {"ok": "✔", "block": "✘", "unknown": "✘", "notice": "·"}


def item(key, level, text, *, fix="", cmd="", on="", more=()):
    """점검의 한 항목. `level` 은 ok(갖췄다)·block(모자라다)·unknown(모른다 — 갖춘 것으로 안 센다)·notice(막지 않는 알림)이고, `cmd` 는 사람이 칠 명령
    하나(없으면 빈 글), `on` 은 그것을 칠 PC(`HUB` 나 PC 이름), `fix` 는 명령이 아닌 고치는 법, `more` 는 터미널에만 딸리는 줄이다."""
    return {"key": key, "level": level, "text": text, "fix": fix, "cmd": cmd, "on": on if cmd else "", "more": list(more)}


def item_lines(items):
    """항목들 → `✔ `·`✘ `·`· ` 로 시작하는 줄과 그 아래 들여 쓴 줄(`  → ` 고치는 법, `  $ ` 명령)."""
    out = []
    for i in items:
        out.append(f"{LEVELS[i['level']]} {i['text']}")
        out += [f"  → {i['fix']}"] if i["fix"] else []
        out += [f"  $ {i['cmd']}"] if i["cmd"] else []
        out += i["more"]
    return out


def items_ok(items):
    return all(i["level"] in ("ok", "notice") for i in items)


def own_cmd(target, wd_dir, own, was=None):
    """그 PC 를 이 관제소(`own` 은 `owner.mine`)의 작업자로 적는 한 줄. 사람의 ssh 로 `pcown.py` 를 그 PC 의 python3 에 흘려 넣는다. `was` 는 떼어
    올 앞 관제소다."""
    words = ["python3", "-", str(own[0]), own[1], *([] if was is None else [was])]
    return f"ssh {target} {shlex.quote(shlex.join(words))} < {wd_dir}/pcown.py"


def other_item(key, target, wd_dir, own, whose, gen, name):
    """다른 관제소 `whose` 의 작업자로 적혀 있다 → 항목. 명령은 이름을 바꾸고 `name` 을 다시 점검한다 — 그 점검이 놓아 둔 다리를 다시 잇게 한다."""
    who, at = whose or "이름을 안 적은 관제소", "" if wdhome.is_default() else f"WATCHDOG_HOME={shlex.quote(wdhome.root())} "
    old = (" 이 관제소가 이름을 벌마다 가르기 전에 스스로 적은 것일 수도 있다. 그때도 아래 한 줄이면 된다."
           if own[1].startswith(whose + "/") and whose else "")
    return item(key, "block", f"이 PC 는 다른 관제소 {who}(번호 {gen})의 작업자로 적혀 있다 — 두 관제소가 서로 뺏지 않게 다리를 놓는다",
                fix=f"거기서 쓰는 PC 면 여기서 뺀다.{old} 아래는 이 PC 를 {who} 에서 떼어 이 관제소({own[1]})의 작업자로 바꾸고 다시 점검한다. 치기 전에 거기서 이 PC 를 뺀다",
                cmd=f"{own_cmd(target, wd_dir, own, whose)} && {at}{shlex.quote(config.CLI_BIN)}/pc check {name}", on=HUB)


OWN_FIX = (f"그 PC 의 {wdhome.DEFAULT}/{owner.NAME} 에 이 관제소의 이름과 번호를 적는다(비밀이 아니다). 다른 관제소의 작업자거나 제 관제소를 돌리던 PC 면 안 바꾸고 "
           "누구의 것인지 말한다. 적으면 1분 안에 다리가 저절로 이어진다")
OWN_LOOK = "아래는 누구의 것인지와 할 일을 말하기만 하고 안 바꾼다"


def _own_item(target, wd_dir, own, said, name=""):
    """이 관제소의 작업자로 적혀 있나 → 항목. `said` 는 짝에게 다리를 받겠느냐고 물은 `(코드, 까닭)` 이다(`pccheck.takes_link`)."""
    code, why = said
    cmd = {"cmd": own_cmd(target, wd_dir, own), "on": HUB}
    if code == "ok":
        return item("owner", "ok", "이 번호의 다리를 받는다 — 누구의 작업자인지는 이을 때 듣는다" if why == "unheard" else "이 관제소의 다리를 받는다")
    if code == "other":
        gen, _, whose = why.partition(" ")
        return other_item("owner", target, wd_dir, own, whose, gen, name)
    if code == "no-owner":
        return item("owner", "block", "이 관제소의 작업자로 아직 안 적혔다", fix=OWN_FIX, **cmd)
    if code == "is-owner":
        return item("owner", "block", "이 PC 가 다른 관제소의 관제소 PC 다", fix=f"쓰는 관제소면 작업자로 더하지 않는다. {OWN_LOOK}", **cmd)
    if code == "stale-gen":
        return item("owner", "block", f"이 PC 는 이 관제소보다 나중의 관제소를 안다 — {why}", fix=f"관제소를 옮겼으면 새 관제소에서 더한다. {OWN_LOOK}", **cmd)
    if code == "bad-owner":
        return item("owner", "block", f"누구의 작업자인지 적은 파일을 못 읽는다 — {why}", fix=OWN_LOOK, **cmd)
    if code == "bad-request":
        return item("owner", "block", "PC 쪽 프로그램이 다리를 모르는 옛것이다 — 다시 복사한다", cmd=_scp_cmd(target, wd_dir), on=HUB)
    return item("owner", "unknown", f"이 관제소의 작업자로 적혔는지 못 물었다 — {why or code}", fix="다시 점검한다 — 되풀이되면 그 PC 를 본다")


def _key_line(pub_key):
    return f'command="python3 {_AGENT_DIR}/pcagent.py",restrict,port-forwarding,permitlisten="127.0.0.1:1" {pub_key}'


def _unreached(row, reply, key_path, pub_key, wd_dir, own=None):
    """ssh 가 진 까닭 하나 → 항목. 닿았으면 None. 세션 PC 면(`own` 이 있으면) 누구의 작업자인지 적는 것도 같은 명령에 든다."""
    target, kind = row["ssh"], reply.kind
    copy = f"ssh {target} 'mkdir -p {_AGENT_DIR}' && {_scp_cmd(target, wd_dir)}"
    # 열쇠 줄보다 앞이다 — 다른 관제소의 PC 면 여기서 멈춰, 이 관제소의 다리가 그 PC 에 못 들어간다
    mark = f" && {own_cmd(target, wd_dir, own)}" if own else ""
    also = f". 그 앞에 {OWN_FIX}" if own else ""
    if kind == "nokey":
        return item("hub-key", "block", "관제소 키가 없다", cmd=f"ssh-keygen -t ed25519 -N '' -f {key_path}", on=HUB)
    if kind in LOST:
        st = {"kind": kind, "err": reply.err, "way": row.get("way")}
        host, again = lost_name(st), f"bin/pc check {row['name']}"
        if host:
            return item("reach", "block", lost_text(st),
                        fix=f"PC 는 켜져 있을 수 있다. 이 머신에서 getent hosts {host} 이 답하는지와 두 PC 가 붙은 공유기를 본다 — 이름이 풀리면 {again}")
        return item("reach", "block", f"{lost_text(st)} — {reply.err or kind}", fix=f"PC 가 켜졌는지와 망을 본다 — 켠 뒤 {again}")
    if kind == "hostkey":
        return item("host-key", "block", "호스트 키를 모른다 — 한 번 받는다", cmd=f"ssh {target} true", on=HUB)
    if kind == "auth":
        if pub_key.startswith("<"):
            return item("hub-key", "block", "관제소의 공개 키 파일이 없다", cmd=f"ssh-keygen -y -f {key_path} > {key_path}.pub", on=HUB)
        # 끝에 줄바꿈이 없는 파일이면 앞 열쇠에 이어 붙어 그 열쇠까지 못 쓰게 된다 — 줄바꿈을 앞에 둔다(빈 줄은 sshd 가 건너뛴다)
        put = ('umask 077; mkdir -p ~/.ssh && cd ~/.ssh && read -r k && { grep -qsxF "$k" authorized_keys || printf "\\n%s\\n" "$k" >> authorized_keys; }'
               " && chmod 700 . && chmod 600 authorized_keys")
        return item("key-line", "block", "PC 가 관제소 키를 안 받는다 — 아래를 사람이 한 번 한다",
                    fix="프로그램을 복사하고 그 PC 의 ~/.ssh/authorized_keys 끝에 관제소 열쇠 줄을 더한다(이미 있으면 안 더한다). 같은 열쇠의 다른 줄이 있으면 지운다" + also,
                    cmd=f"{copy}{mark} && echo {shlex.quote(_key_line(pub_key))} | ssh {target} {shlex.quote(put)}", on=HUB)
    if kind == "agent":
        return item("agent", "block", "PC 쪽 프로그램이 없거나 답이 틀리다 — 아래를 사람이 한 번 한다",
                    fix=f"그래도 같으면 그 PC 의 ~/.ssh/authorized_keys 에서 관제소 열쇠 줄을 이것으로 바꾼다: {_key_line(pub_key)}" + (f". 프로그램을 복사한 뒤 {OWN_FIX}" if own else ""),
                    cmd=copy + mark, on=HUB)
    return None


def _python_old(version):
    got = re.match(r"(\d+)\.(\d+)", str(version or ""))
    return bool(got) and tuple(map(int, got.groups())) < SESSION_PYTHON


def check_items(row, reply, probe, *, key_path, pub_key, wd_dir, via="", own=None, said=None):
    """다리 없이 아는 것(`pcagent` 의 `stat`·`probe`)으로 본 항목들. 순수 — ssh·파일은 부른 쪽이 이미 했다.

    `reply` 는 `call(…, ["stat"])` 의 답(`reply.data` 는 `pcagent.stat` 원본), `probe` 는 `probe` 동사의 답 사전이거나 못 받았으면 None. 맡길 일이
    `session` 이면 세션 몫이 더해지고, 나머지(로그인, 저장소, 시계 …)는 다리가 이어진 뒤 `pcready` 가 본다. `via` 는 곧은 길이 막혀 거쳐 물은 PC 의 이름이다.
    세션 PC 를 보는 관제소는 제 `owner.mine` 을 `own` 에, 짝이 다리를 받겠다고 하나를 `said` 에 넘긴다(`_own_item`)."""
    out = []
    target, name = row["ssh"], row["name"]

    def ok(key, text, **kw):
        out.append(item(key, "ok", text, **kw))

    def no(key, text, fix="", **kw):
        out.append(item(key, "block", text, fix=fix, **kw))

    if target == "local":
        ok("reach", "이 머신이다 — ssh 를 쓰지 않는다")
    else:
        lost = _unreached(row, reply, key_path, pub_key, wd_dir, own)
        if lost is None or lost["key"] != "hub-key":
            ok("hub-key", f"관제소 키 {key_path}")
        if lost:
            return [*out, lost]
        if via:
            out.append(item("reach", "notice", f"곧은 ssh 는 안 닿고 {via} 경유로 닿는다 — 세션은 돌지만 무거운 실행은 이 PC 로 안 간다"))
        else:
            ok("reach", "ssh 가 닿는다")
            if way := way_text({"kind": reply.kind, "way": row.get("way")}):
                out.append(item("name", "notice", f"{way} — 이름이 다시 풀리면 이름으로 돌아간다"))
        if own and said:
            out.append(_own_item(target, wd_dir, own, said, row["name"]))
    s = normalize(reply.data)
    version, copy = s.get("version") or 0, {"cmd": _scp_cmd(target, wd_dir), "on": HUB}
    if version < AGENT_MIN:
        no("agent-version", f"PC 쪽 프로그램 판이 낮다({s.get('version')} < {AGENT_MIN}) — 다시 복사한다", **copy)
    elif version < PERF_AGENT_MIN:                       # 일은 받지만 성능 탭의 CPU·프로세스 값이 안 찬다 — 막지는 않는다
        ok("agent-version", f"PC 쪽 프로그램 판 {version} — 성능 탭의 CPU·프로세스 값은 판 {PERF_AGENT_MIN} 부터다. 다시 복사하면 나온다", **copy)
    elif version < COPY_AGENT_MIN:
        ok("agent-version", f"PC 쪽 프로그램 판 {version} — 관제소의 사본은 판 {COPY_AGENT_MIN} 부터 받는다. 사본을 둘 PC 면 다시 복사한다", **copy)
    else:
        ok("agent-version", f"PC 쪽 프로그램 판 {version}")
    if AGENT_MIN <= version < LINE_AGENT_MIN:            # 세션은 이 판에서도 뜬다 — 막지는 않는다
        out.append(item("agent-line", "notice", f"무거운 시험은 판 {LINE_AGENT_MIN} 부터 받는다 — 다시 복사할 때까지 이 PC 로 안 간다", **({} if out[-1]["cmd"] else copy)))
    if top := net_max_view(row, s, wd_dir):              # 안 걸려도 일은 받는다
        out.append(item("net-max", "ok" if top["state"] == "on" else "notice", top["text"] + (f" — {top['why']}" if top["why"] else ""),
                        cmd=top["cmd"], on=top["on"]))
    if probe is None:
        out.append(item("probe", "unknown", "probe 답을 못 받았다", fix=f"bin/pc check {name} 을 다시 돌린다 — 되풀이되면 PC 쪽 프로그램을 다시 복사한다(docs/deploy.md 「PC 등록」)"))
    else:
        if probe.get("python_ok"):
            ok("python", f"Python {probe.get('python')}")
        else:
            no("python", f"Python 3.11 이상이 필요하다 — 지금 {probe.get('python') or '모름'}",
               "그 PC 의 python3 이 3.11 이상이 되게 깐다 — 관제소는 python3 으로 부른다")
        if probe.get("git"):
            ok("git", "git")
        else:
            no("git", "git 이 없다", "그 PC 에 git 을 깐다 — Debian·Ubuntu 는 sudo apt install git")
        if probe.get("user_manager"):
            ok("user-manager", "사용자 매니저")
        else:                                            # 받는 일과 상관없이 — 실행은 모두 사용자 유닛으로 돈다
            no("user-manager", "이 PC 의 사용자 매니저가 없다 — 로그아웃한 뒤에도 돌게 한다",
               cmd=f"sudo loginctl enable-linger {target.split('@', 1)[0] if '@' in target else '$USER'}", on=name)
    free = s.get("home_free")
    if free is None:
        out.append(item("disk", "unknown", "홈 디스크 여유를 못 읽었다", fix="그 PC 에서 df -h ~ 가 답하는지 본다"))
    elif free < _DISK_FREE_MIN:
        no("disk", f"홈 디스크 여유가 모자라다 — {free / (1 << 30):.0f} GiB (20 GiB 이상 필요)",
           "그 PC 에서 큰 것을 찾아 비운다 — du -xh --max-depth=2 ~ | sort -h | tail")
    else:
        ok("disk", f"홈 디스크 여유 {free / (1 << 30):.0f} GiB")
    if not int(row["slots"]):
        out.append(item("no-heavy", "notice", "무거운 시험을 안 받게 두었다 — 받게 하려면 설정 › PC 에서 「무거운 시험」을 받는다로 바꾼다"))
    if row.get("only_on_power"):
        if s.get("mains") is True:
            ok("power", "지금 전원에 꽂혀 있다")
        else:
            no("power", "전원에 안 꽂혔다" + (" — 전원 정보를 못 읽었다" if s.get("mains") is None else ""),
               "전원을 꽂는다 — 늘 받게 하려면 설정 › PC 에서 「전원에 꽂혔을 때만」을 끈다")
    if row.get("only_on_net"):
        if _in_net(s.get("addrs"), row["only_on_net"]):
            ok("net", f"사내망 안이다({row['only_on_net']})")
        else:
            no("net", f"사내망 밖이다({row['only_on_net']}) — 주소 {', '.join(s.get('addrs') or []) or '없음'}",
               "사내망에 붙인다 — 늘 받게 하려면 설정 › PC 에서 사내망 대역을 비운다")
    if row["jobs"] == "session" and probe is not None:
        if probe.get("claude"):
            ok("claude", f"claude {probe['claude']}")
        else:
            no("claude", "claude 실행 파일이 없다", "그 PC 에 Claude Code 를 깐다 — ssh 로 들어가 claude --version 이 답하면 된 것이다")
        if probe.get("python_ok") and _python_old(probe.get("python")):
            out.append(item("python-old", "notice", f"Python 이 3.14 보다 낮다({probe.get('python')}) — 세션은 돌지만 이 PC 의 옛 대화 기록을 묶어 두는 정리는 안 된다"))
    return out


def check_report(row, reply, probe, *, key_path, pub_key, wd_dir, via="", own=None, said=None):
    """`bin/pc check` 의 앞 단 보고 → `(줄들, 모두 ✔ 인가)`. 인자는 `check_items` 와 같다. 무거운 실행의 프로그램(Playwright·Java)은 알림 줄로 딸린다."""
    items = check_items(row, reply, probe, key_path=key_path, pub_key=pub_key, wd_dir=wd_dir, via=via, own=own, said=said)
    lines, target = item_lines(items), row["ssh"]
    if row["jobs"] == "session" and probe is not None and not row.get("session_up"):
        lines.append(CHECK_SESSION_NOTE)
    if target != "local" and isinstance(probe, dict) and probe.get("live") is not None:
        lines += _live_lines(target, probe["live"])
    if target != "local" and isinstance(probe, dict) and "java" in probe:       # 판 3 이하 프로그램은 칸이 없다
        lines += _java_lines(probe["java"])
    return lines, items_ok(items)

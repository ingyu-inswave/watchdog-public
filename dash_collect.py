"""대시보드 집계 — 창 29개를 tracker.db 읽기 전용으로 센다(이슈 #2386 판 1).

「하루」 = 요청 시각에서 거꾸로 센 24시간 창(창 0), 「평소」 = 그 앞 창 14개(창 1~14), 같은 요일 = 창 7·14·21·28
(사용자 결정 2386.6). 창은 모두 29개(0~28)다.

이 모듈은 창으로 묶어 날것 목록을 돌려줄 뿐이다. 중앙값·띠·판정은 `dash_judge` 의 몫이다(SQLite 에 median 이 없다).
기록이 시작되기 전에 시작하는 창은 0 이 아니라 None(기록 없음)이다(결정 6.7) — 출처마다 첫 기록 시각을 SQL 로 잰다.
첫 행을 표가 생긴 때로 보는 근사라, 드문 사건은 첫 사건보다 표가 먼저 생겼을 수 있다(거짓 0 보다 거짓 빈칸).

tracker.db 는 읽기 전용으로만 연다(`open_ro`). 스키마·인덱스는 건드리지 않는다.
"""
import pathlib
import sqlite3
from datetime import datetime, timedelta

import tracker
from dash_judge import REPO_THIN, SAME, median

NW = 29                                # 창 0 + 평소 14 + 같은 요일 28 까지
MACHINES = ("tower", "remote", "laptop")
_FMT = "%Y-%m-%dT%H:%M:%S"
# 한 건 시간 짝(round)은 창 28 의 시작보다 이만큼 앞의 띄움까지 본다 — 더 앞서 띄운 회차는 짝이 없어 빠진다(근사)
ROUND_LOOKBACK = timedelta(days=2)

WIN = f"""with recursive w(i, s, e) as (
  select 0, strftime('%Y-%m-%dT%H:%M:%S', :now, '-1 day'), :now
  union all
  select i + 1, strftime('%Y-%m-%dT%H:%M:%S', s, '-1 day'), s from w where i < {NW - 1})
"""

SQL = {}
# 출처마다 첫 기록 — 이보다 앞에서 시작하는 창은 「기록 없음」(None)
SQL["source_start"] = """select 'merge' src, min(updated) t from merge_request where state in ('merged','failed','canceled')
union all select 'gate', min(gate_start_at) from merge_progress where gate_start_at is not null
union all select 'laptop', min(started_at) from merge_stage where name = 'laptop-run'
union all select 'flaky', min(at) from merge_flaky
union all select 'session', min(at) from session_event
union all select 'batch', min(at) from batch_run"""
# 지금 큐의 낱낱 — 「가장 오래 기다린 건」은 created 가 가장 이른 행
SQL["queue_items"] = """select id, issue_id, repo, state, created,
       (julianday(:now) - julianday(created)) * 1440 waited_min from merge_request
 where state not in ('merged','failed','canceled') and created < :now order by created, id"""
SQL["submission_now"] = """select count(*) n from merge_submission
 where state not in ('landed','failed','canceled','merged')"""
SQL["last_merge"] = """select m.id, m.issue_id, m.repo, p.finished_at from merge_request m
  join merge_progress p on p.mr_id = m.id where m.state = 'merged' and p.finished_at < :now
 order by p.finished_at desc limit 1"""
SQL["merge_win"] = WIN + """select w.i, sum(m.state='merged') merged, sum(m.state='failed') failed,
       sum(m.state='canceled') canceled
  from w left join merge_request m on m.updated >= w.s and m.updated < w.e
   and m.state in ('merged','failed','canceled')
 group by w.i order by w.i"""
SQL["merge_failed_24h"] = """select id, issue_id, repo, updated, substr(detail, 1, 120) detail from merge_request
 where state = 'failed' and updated >= strftime('%Y-%m-%dT%H:%M:%S', :now, '-1 day') and updated < :now
 order by updated desc"""
SQL["merge_dur"] = WIN + """select w.i, m.repo,
       (julianday(p.finished_at) - julianday(m.created)) * 1440 total_min,
       (julianday(p.gate_start_at) - julianday(m.created)) * 1440 wait_min,
       (julianday(p.gate_end_at) - julianday(p.gate_start_at)) * 1440 gate_min
  from w join merge_progress p on p.finished_at >= w.s and p.finished_at < w.e
  join merge_request m on m.id = p.mr_id
 where m.state = 'merged' and p.gate_skipped = 0
   and p.gate_start_at is not null and p.gate_end_at is not null"""
# 저장소의 첫 머지 등록 — 「평소가 얇다」 꼬리의 날짜
SQL["repo_first"] = "select repo, min(created) first from merge_request group by repo"
SQL["flaky_win"] = WIN + """select w.i, count(f.id) n from w left join merge_flaky f on f.at >= w.s and f.at < w.e
 group by w.i order by w.i"""
SQL["machine_win"] = WIN + """select w.i, case p.gate_where when 'local' then 'tower' else 'remote' end machine,
       (julianday(p.gate_end_at) - julianday(p.gate_start_at)) * 1440 min, p.gate_ok ok
  from w join merge_progress p on p.gate_start_at >= w.s and p.gate_start_at < w.e
 where p.gate_where in ('local','remote') and p.gate_end_at is not null
union all
select w.i, 'laptop', (julianday(s.ended_at) - julianday(s.started_at)) * 1440, (s.result = 'done')
  from w join merge_stage s on s.started_at >= w.s and s.started_at < w.e
 where s.name = 'laptop-run' and s.ended_at is not null"""
SQL["machine_last"] = """select case gate_where when 'local' then 'tower' else 'remote' end machine,
       max(gate_end_at) last from merge_progress where gate_where in ('local','remote') and gate_end_at < :now group by 1
union all select 'laptop', max(ended_at) from merge_stage where name = 'laptop-run' and ended_at < :now"""
SQL["session_win"] = WIN + """select w.i, sum(e.kind in ('launch','auto_launch')) launched,
       sum(e.kind = 'report') reports, sum(e.kind = 'close') closed
  from w left join session_event e on e.at >= w.s and e.at < w.e
 group by w.i order by w.i"""
# 한 회차 시간(round): 띄움 → report. 창 묶기를 SQL 로 하면 이슈마다 「바로 앞 띄움」을 상관 부질의로 찾아야 해
# 느리다 — 창 28 시작의 2일 앞부터 시각 순으로 한 번 읽고 파이썬이 짝을 짓는다(`_rounds`)
SQL["round_events"] = """select at, kind, issue_id from session_event
 where kind in ('launch','auto_launch','report') and issue_id is not null and at >= :since and at < :now
 order by at, case when kind = 'report' then 1 else 0 end, id"""
SQL["batch_win"] = WIN + """select w.i, count(r.id) runs, coalesce(sum(r.ok = 0), 0) failed
  from w left join batch_run r on r.at >= w.s and r.at < w.e group by w.i order by w.i"""
SQL["batch_failed_24h"] = """select j.id, j.name, count(*) n, max(r.at) last_at from batch_run r join batch_job j on j.id = r.job_id
 where r.ok = 0 and r.at >= strftime('%Y-%m-%dT%H:%M:%S', :now, '-1 day') and r.at < :now
 group by j.id order by n desc"""
SQL["windows"] = WIN + "select i, s, e from w order by i"
# `dash_model` 이 쓴다 — 산 세션 bg_id 목록(쉼표)에 맞는 이슈 제목
SQL["agents_issue"] = """select s.bg_id, s.issue_id, i.title from issue_session s left join issue i on i.id = s.issue_id
 where instr(',' || :ids || ',', ',' || s.bg_id || ',') > 0"""


def open_ro(path=None):
    """tracker.db 를 읽기 전용(`mode=ro`)으로 연다. 기본은 `tracker.DB_PATH`."""
    uri = pathlib.Path(path or tracker.DB_PATH).resolve().as_uri()      # `?`·`#`·공백이 든 경로도 안전하게 인용한다
    return sqlite3.connect(uri + "?mode=ro", uri=True)


def q(con, name, now, **kw):
    p = dict(kw)
    if ":now" in SQL[name]:
        p["now"] = now
    cur = con.execute(SQL[name], p)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, tuple(r))) for r in cur.fetchall()]


def _cut(values, wins, start):
    """기록 시작 전에 시작하는 창은 None(기록 없음)."""
    return [None if (start is None or w["s"] < start) else x for x, w in zip(values, wins)]


def _per_win(rows, key):
    """창마다 건 값 목록(None 은 뺀다). 중앙값은 `dash_judge` 가 낸다."""
    out = [[] for _ in range(NW)]
    for r in rows:
        if r[key] is not None:
            out[r["i"]].append(r[key])
    return out


def _win_index(wins, at):
    for w in wins:
        if w["s"] <= at < w["e"]:
            return w["i"]
    return None


def _rounds(con, wins, now):
    """report 마다 같은 이슈의 바로 앞 launch·auto_launch 와의 분 차를 그 report 의 창에 넣는다."""
    since = (datetime.strptime(wins[NW - 1]["s"], _FMT) - ROUND_LOOKBACK).strftime(_FMT)
    out = [[] for _ in range(NW)]
    last = {}
    for r in q(con, "round_events", now, since=since):
        if r["kind"] != "report":
            last[r["issue_id"]] = r["at"]
            continue
        t0 = last.get(r["issue_id"])
        i = _win_index(wins, r["at"])
        if t0 is None or i is None:
            continue
        mins = (datetime.strptime(r["at"], _FMT) - datetime.strptime(t0, _FMT)).total_seconds() / 60
        out[i].append(mins)
    return out


def _with_home(conn, rows):
    """실패한 잡 줄마다 갈 곳(`href`) — 설정 화면 머지 큐 카드 몫이면 그 카드, 아니면 배치 화면(이슈 #20168). 어느 잡이 카드 몫인지는
    잡 표를 아는 `batch.job_homes` 가 정한다. 그 판정은 행 이름으로 읽으니 잠깐 `sqlite3.Row` 로 읽고 되돌린다. 못 정하면 모두
    배치 화면이다 — 대시보드가 이 탓에 안 서면 안 된다."""
    homes = {}
    if rows:
        was = conn.row_factory
        try:
            import batch                                   # 함수 안 — 집계 모듈이 배치 모듈을 늘 싣지 않게
            conn.row_factory = sqlite3.Row
            homes = batch.job_homes(conn)
        except Exception:                                  # noqa: BLE001
            homes = {}
        finally:
            conn.row_factory = was
    return [dict(r, href=homes.get(r["id"]) or "/batch") for r in rows]


def collect(conn, now):
    """창 29개의 날것 집계. 반환 키의 뜻은 모듈 머리와 `dash_judge`·`dash_model` 이 읽는 그대로다.

    series: 이름 → 길이 29 list(None = 기록 없음) · per_win: 이름 → 길이 29 list of list[float](창마다 건 값)."""
    out = {"now": now}
    wins = q(conn, "windows", now)
    out["windows"] = wins
    starts = {r["src"]: r["t"] for r in q(conn, "source_start", now)}
    out["source_start"] = starts
    out["queue_items"] = q(conn, "queue_items", now)
    out["submission_now"] = q(conn, "submission_now", now)[0]["n"]
    lm = q(conn, "last_merge", now)
    out["last_merge"] = lm[0] if lm else None

    S = {}
    mw = q(conn, "merge_win", now)
    S["merged"] = _cut([r["merged"] or 0 for r in mw], wins, starts["merge"])
    S["failed"] = _cut([r["failed"] or 0 for r in mw], wins, starts["merge"])
    S["tot"] = [None if a is None else a + b for a, b in zip(S["merged"], S["failed"])]
    S["flaky"] = _cut([r["n"] for r in q(conn, "flaky_win", now)], wins, starts["flaky"])
    sw = q(conn, "session_win", now)
    for k in ("launched", "reports", "closed"):
        S[k] = _cut([r[k] or 0 for r in sw], wins, starts["session"])
    bw = q(conn, "batch_win", now)
    S["batch_runs"] = _cut([r["runs"] for r in bw], wins, starts["batch"])
    S["batch_failed"] = _cut([r["failed"] for r in bw], wins, starts["batch"])
    out["series"] = S

    md = q(conn, "merge_dur", now)
    P = {"wait": _per_win(md, "wait_min"), "gate": _per_win(md, "gate_min"), "total": _per_win(md, "total_min"),
         "round": _rounds(conn, wins, now)}
    mm = q(conn, "machine_win", now)
    fail = {}
    for m in MACHINES:
        rows = [r for r in mm if r["machine"] == m]
        P["m_" + m] = _per_win(rows, "min")
        cnt = [sum(1 for r in rows if r["i"] == i and r["ok"] == 0) for i in range(NW)]
        fail[m] = _cut(cnt, wins, starts["laptop"] if m == "laptop" else starts["gate"])
    out["per_win"] = P
    out["machine_fail"] = fail
    out["machine_last"] = {r["machine"]: r["last"] for r in q(conn, "machine_last", now) if r["last"]}

    out["merge_failed_24h"] = q(conn, "merge_failed_24h", now)
    out["batch_failed_24h"] = _with_home(conn, q(conn, "batch_failed_24h", now))
    first = {r["repo"]: r["first"] for r in q(conn, "repo_first", now)}
    out["merge_repo_24h"] = {}
    for repo in sorted({r["repo"] for r in md if r["i"] == 0}):
        rr = [r for r in md if r["i"] == 0 and r["repo"] == repo]
        ru = [r for r in md if 1 <= r["i"] <= 14 and r["repo"] == repo]
        # 저장소별 「앞 14일 중앙값」은 건 전부의 중앙값이다(판정에 안 쓰는 맥락 값 — 저장소별 창은 건이 적어 창별 중앙이 흔들린다)
        out["merge_repo_24h"][repo] = {"n": len(rr), "wait_min": median([r["wait_min"] for r in rr]),
                                       "wait_usual": median([r["wait_min"] for r in ru]), "n_usual": len(ru),
                                       "thin": len(ru) < REPO_THIN, "first": first.get(repo)}
    out["same_windows"] = [{"i": i, "s": wins[i]["s"], "e": wins[i]["e"]} for i in SAME]
    return out

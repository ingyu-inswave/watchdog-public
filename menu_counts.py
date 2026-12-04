"""팀 모드 메뉴의 사람 몫 — 아이디 줄과 결정·머지 큐 칸의 내 몫 개수(이슈 #1346 결정 8·24·29~48, 구현 #1350).

`ui` 는 DB 를 열지 않는다(`ui.page()` 계약). 콘솔이 import 때 `ui.set_menu_source(menu_counts.menu)` 로 이 원천을
꽂고, `ui.page()` 가 팀 모드 크롬을 그릴 때 한 번 부른다(발사 준비 띠 `setup_check.band` 와 같은 꼴). 띠 원천에
얹지 않는 까닭: 그 원천은 `/setup` 에서 DB 를 열기 전에 빈 값으로 돌아가, 얹으면 그 화면에서 아이디 줄과 개수가 사라진다.

- 쿠키로 로그인한 사람에게만 센다(실행기·세션·서비스 토큰·익명은 None — 그리지 않는다, 결정 34). 캐시는 두지 않는다.
- 결정 칸: 열린 결정(`issue_decision.state='open'`) 가운데 그 이슈가 보는 사람 몫인 것 — 「지금」 카드와 같은
  `flow._turn_is_mine`(마지막 세션을 시킨 사람이나 담당자 `owner_user` 가 나면 내 몫, 둘 다 비면 모두의 몫). 보관 이슈도
  센다. 세션 물음은 세지 않는다(결정 29·49).
- 머지 큐 칸: 전체 `merge_request` 로 `merge_queue.open_failures` 를 부른 풀리지 않은 실패와 승인 대기(`waiting`) 가운데
  그 요청 실행기의 주인이 보는 사람인 것. 실행기 칸 빔·실행기 행 없음·주인 빔·이슈 행 없음은 아무의 몫도 아니다(결정 30·41).
  관리자에게는 팀 큐 손 승인 대기(`merge_submission.state='waiting'`)를 더한다(결정 42). 숫자는 그 화면에서 눌러 다음이
  있는 사람에게만 선다 — `merge_queue.request_action_allowed`·`TEAM_POST_PERMS["approve"]` 와 같은 사람이다.
- `in_base` 는 요청 길에서 git 을 부르지 않는다 — `merge_queue._IN_BASE_MEMO` 만 읽고, 없거나 60초가 지났으면 None 이라
  그 실패는 남아 세어진다(결정 39·40).
- 실패는 칸마다 따로다 — 한 칸의 질의가 터지면 그 칸만 `{"n": None}`(「—」, 결정 48).
"""
import sqlite3
import time

import auth
import config
import flow
import merge_queue
import people


def memo_in_base(row):
    """`branch_in_base` 의 메모만 읽는다 — 없거나 낡았으면 None(모른다). git 을 부르지 않는다."""
    key = (merge_queue._repo_of(row), row.get("branch"), row.get("base"), row.get("id"))
    hit = merge_queue._IN_BASE_MEMO.get(key)
    if hit is None or time.monotonic() - hit[0] >= merge_queue.IN_BASE_TTL_S:
        return None
    return hit[1]


def decision_count(conn, viewer):
    """보는 사람(`viewer`, 사람 id) 몫의 열린 결정 수 — 밀어 둔 결정(이슈 #1936)은 빼고 센다."""
    rows = conn.execute(
        "SELECT d.issue_id AS iid, i.owner_user AS owner,"
        " (SELECT s.user_id FROM issue_session s WHERE s.issue_id = d.issue_id ORDER BY s.id DESC LIMIT 1) AS last_user"
        " FROM issue_decision d JOIN issue_task i ON i.id = d.issue_id"
        " WHERE d.state = 'open' AND d.deferred_at IS NULL").fetchall()
    return sum(1 for r in rows if flow._turn_is_mine({"owner_user": r["owner"]}, r["last_user"], viewer))


def merge_count(conn, viewer, admin):
    """(합계, 실패, 승인 대기, 팀 큐 승인 대기 또는 None) — 팀 큐 몫은 관리자에게만 센다(멤버는 None)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, issue_id, repo, branch, base, state, executor FROM merge_request")]
    owners = {r["id"]: r["user_id"] for r in conn.execute("SELECT id, user_id FROM executor")}
    issues = {r[0] for r in conn.execute(
        "SELECT id FROM issue_task WHERE id IN (SELECT issue_id FROM merge_request WHERE state IN ('failed','waiting'))")}

    def mine(r):
        ex = r.get("executor")
        return bool(ex) and bool(owners.get(ex)) and owners[ex] == viewer and r.get("issue_id") in issues

    fails = sum(1 for r in merge_queue.open_failures(rows, in_base=memo_in_base) if mine(r))
    waits = sum(1 for r in rows if r.get("state") == "waiting" and mine(r))
    team = None
    if admin:
        team = conn.execute("SELECT COUNT(*) FROM merge_submission WHERE state = 'waiting'").fetchone()[0]
    return fails + waits + (team or 0), fails, waits, team


def _cell(fn):
    try:
        return fn()
    except Exception:  # 칸 하나의 실패는 그 칸만 「—」 로(결정 48) — 메뉴 전체로 번지지 않게
        return {"n": None}


def menu():
    """`ui.set_menu_source` 의 원천 — 쿠키로 로그인한 사람이 아니면 None."""
    if not config.is_team():
        return None
    p = auth.current()
    if p.via != "cookie" or p.user_id is None:
        return None
    out = {"login": "", "role": p.role, "csrf": p.csrf, "at": time.strftime("%H:%M"), "counts": {}}
    try:
        conn = auth.light_connect()
    except sqlite3.Error:
        out["counts"] = {"/decisions": {"n": None}, "/merge": {"n": None}}
        return out
    try:
        try:
            row = conn.execute("SELECT github_login FROM user WHERE id = ?", (p.user_id,)).fetchone()
            out["login"] = row[0] if row else ""
        except sqlite3.Error:
            out["login"] = ""
        out["counts"]["/decisions"] = _cell(lambda: {"n": decision_count(conn, p.user_id)})

        def merge():
            n, fails, waits, team = merge_count(conn, p.user_id, people.can(p, "team_merge.admin"))
            return {"n": n, "fail": fails, "wait": waits, "team": team}
        out["counts"]["/merge"] = _cell(merge)
    finally:
        conn.close()
    return out

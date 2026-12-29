"""이슈 #1139 판 A(구현 #1178) — 머지 큐 대기 이유·「지금 처리」·상태 카드·링크 한 줄, 끝난 행 회색, 리포트 사다리 한 줄,
단축키 아이콘."""
import datetime as dt
import os
import re
import sys

import flow
import flow_view as fv
import gatelog
import merge_queue
import tracker
import ui

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "diff-report"))
import diff_report as dr  # noqa: E402

NOW = dt.datetime(2026, 10, 16, 12, 0, 0)
CSS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "shell.css")


def _r(rid, state, repo="claude", updated="2026-10-16T11:53:00"):
    return {"id": rid, "issue_id": 1, "repo": repo, "branch": f"b{rid}", "base": "main", "state": state,
            "detail": "자동 처리 대기", "green": "초록", "created": "2026-10-16T11:00:00", "updated": updated}


# ── 마크 2: 대기 이유 ────────────────────────────────────────────────────────

def test_wait_reason_counts_rows_ahead_and_leaves_the_running_gate_to_the_summary():
    """진행 중 행이 있으면 대기 행은 차례만 말한다(이슈 #1217 결정 1) — 「진행 중 큐 X N분째(게이트 상한 M분)」 꼬리는
    대기 행마다 같은 글이라 걷었고, 진행은 맨 위 요약 카드가 한 번 말한다."""
    rows = [_r(10, "running"), _r(11, "approved"), _r(12, "approved"), _r(13, "approved", repo="edge"),
            _r(14, "approved")]
    text, kick = merge_queue.wait_reason(rows[4], rows, alive=True, now=NOW)
    # 앞 차례는 그 저장소 줄의 워커 순서(id 오름차순, 이슈 #1538) — 11·12(13 은 edge 줄)
    assert text == "앞 차례 2건"
    assert kick is False
    text, kick = merge_queue.wait_reason(rows[1], rows, alive=False, now=NOW)
    assert text == "다음 차례" and kick is False, "진행 중이면 워커가 떠 있다 — 깨우기 단추도 없다"
    assert "진행 중 큐" not in text and "게이트 상한" not in text
    # 다른 저장소 줄은 claude 의 진행 중·차례에 막히지 않는다(이슈 #1538)
    text, _kick = merge_queue.wait_reason(rows[3], rows, alive=True, now=NOW)
    assert text == "다음 차례 · 워커가 도는 중 — 곧 집는다"


def test_wait_reason_next_in_line_with_a_live_worker_has_no_kick():
    rows = [_r(11, "approved")]
    text, kick = merge_queue.wait_reason(rows[0], rows, alive=True, now=NOW)
    assert text == "다음 차례 · 워커가 도는 중 — 곧 집는다" and kick is False


def test_wait_reason_without_a_worker_offers_the_kick():
    rows = [_r(11, "approved"), _r(12, "approved")]
    text, kick = merge_queue.wait_reason(rows[1], rows, alive=False, now=NOW)
    assert text == "앞 차례 1건 · 워커가 안 떠 있음 — 5분 안에 타이머가 집는다" and kick is True
    # 못 읽었으면(None) 모른다고 말하고 깨우기는 낸다 — 깨우기는 무해하다
    text, kick = merge_queue.wait_reason(rows[0], rows, alive=None, now=NOW)
    assert "워커 상태를 못 읽었다" in text and kick is True


def test_wait_reason_halted_repo_says_so_and_offers_no_kick():
    rows = [_r(11, "approved")]
    text, kick = merge_queue.wait_reason(rows[0], rows, halted="게이트 red", alive=False, now=NOW)
    assert "정지" in text and kick is False


def test_held_row_keeps_its_reason_visible_and_offers_no_kick(conn, monkeypatch):
    """워커 보류 사유(`보류(k/3): …`)는 사람이 정리할 일이다 — 계산된 대기 이유로 덮어 툴팁에 숨기면 폰에서 안 보이고,
    「지금 처리」는 같은 보류만 되풀이한다(리뷰 Important)."""
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    why = "보류(1/3): dev-menus.json 겹침 — 사람이 정리해야 풀린다"
    tracker.merge_req_mark(conn, rid, "approved", why)
    html = merge_queue.render_page("T")
    card = html[html.index(f'id="mq{rid}"'):]
    assert f'<p class="meta">{ui.esc(why)}</p>' in card
    assert "보류 중 — 위 사유를 정리해야 민다" in card and f"/merge/{rid}/kick" not in card
    # 보류 행도 다른 행의 앞 차례로 센다 — 워커는 보류 행을 틱마다 다시 집는다(이슈 #2362 리뷰)
    rows = [dict(_r(11, "approved"), detail=why), _r(12, "approved"), _r(13, "approved")]
    assert merge_queue.wait_reason(rows[2], rows, alive=False, now=NOW)[0].startswith("앞 차례 2건")


def test_card_shows_wait_reason_and_small_kick_only_for_approved(conn, monkeypatch):
    import linestate
    monkeypatch.setattr(linestate, "safe", lambda *a, **k: None)          # 줄을 읽었으면 줄의 말이 앞선다
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: False)
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    tracker.merge_req_mark(conn, rid, "approved", "자동 처리 대기")
    html = merge_queue.render_page("T")
    card = html[html.index(f'id="mq{rid}"'):]
    card = card[:card.index('<div class="card"', 10) if '<div class="card"' in card[10:] else len(card)]
    assert "자동 처리 대기 — 다음 차례 · 워커가 안 떠 있음" in card
    assert f'action="/merge/{rid}/kick"' in card and 'class="btn ghost sm"' in card
    # 직접 머지(run)는 여전히 화면에 없다 — 배포·자동 push 가 안 붙는 길이다
    assert "/run" not in html
    monkeypatch.setattr(merge_queue, "worker_alive", lambda repo=None: True)
    assert f"/merge/{rid}/kick" not in merge_queue.render_page("T")


def test_kick_spawns_the_worker_for_approved_and_refuses_others(conn, _isolate_merge_worker_spawn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    code, body, loc = merge_queue.handle_kick(rid, {})
    assert loc == "" and "자동 차례" in body and _isolate_merge_worker_spawn == []   # waiting 은 거절
    tracker.merge_req_mark(conn, rid, "approved", "자동 처리 대기")
    code, body, loc = merge_queue.handle_kick(rid, {})
    assert loc == f"/merge#mq{rid}" and _isolate_merge_worker_spawn == [1]
    # 상태는 안 바꾼다 — 워커가 집는다
    assert tracker.merge_req(conn, rid)["state"] == "approved"


def test_kick_route_is_wired_in_the_console():
    src = open(os.path.join(os.path.dirname(merge_queue.__file__), "console.py"), encoding="utf-8").read()
    assert 'action == "kick"' in src and "merge_queue.handle_kick(" in src


def test_worker_alive_reads_proc_without_taking_the_lock(monkeypatch):
    """락을 잡아 보면 막 뜬 워커가 못 잡고 나간다 — `acquire_lock` 을 부르면 실패다."""
    import merge_worker
    monkeypatch.setattr(merge_worker, "acquire_lock", lambda repo: (_ for _ in ()).throw(AssertionError("lock")))
    assert merge_queue.worker_alive() in (True, False)
    assert merge_queue.worker_alive("edge") in (True, False)


# ── 마크 3: 상태 카드 한 장 ──────────────────────────────────────────────────

def test_top_cards_fold_into_one_status_card_with_small_buttons(monkeypatch):
    """옛 상단 상태 카드의 행은 이슈 #2413 판 1 부터 갈렸다 — 자동 행은 접힌 줄 「처리 방식」 안, push 행은 그 저장소
    줄 몸통 안(`data-repo="<키>"`), 배포 행은 배포 저장소 줄 몸통 안. 단추는 그대로 작은 `btn ghost sm` 이다."""
    from helpers import mq_item
    monkeypatch.setattr(merge_queue, "push_pending", lambda repo="edge": (3, ""))
    monkeypatch.setattr(merge_queue, "push_window", lambda now=None: (True, ""))
    monkeypatch.setattr(merge_queue, "running_push_session", lambda jid, agents=None: "")
    html = merge_queue.render_page("T")
    fold = html[html.index('data-fold="auto"'):]
    fold = fold[:fold.index("</details>")]
    assert fold.count('<div class="mq-srow"') == 1 and ">승인 대기로</button>" in fold and "btn ghost sm" in fold
    for key in merge_queue.push_repos():
        lane = mq_item(html, f"lane-{key}")
        assert f'<div class="mq-srow" data-repo="{key}">' in lane and lane.count("upload</span> 지금 push</button>") == 1   # 둘째 걸음의 첫 단추(판 2)
        assert "btn wide" not in lane and "콘솔이 직접 민다 —" not in re.sub(r'(data-tip|title)="[^"]*"', "", lane)
    for key in merge_queue._deploy_repos():
        assert f'data-repo="{key}" data-role="deploy"' in mq_item(html, f"lane-{key}")
    assert html.count("upload</span> 지금 push</button>") == len(merge_queue.push_repos())


# ── 마크 4: 링크 한 줄 ──────────────────────────────────────────────────────

def test_req_card_links_share_one_line(conn):
    iid = tracker.create(conn, "이슈", size="M")
    rid = tracker.merge_req_create(conn, iid, "feature", "초록")
    sha = "0123456789abcdef0123456789abcdef01234567"
    tracker.merge_req_mark(conn, rid, "merged", f"{sha} 머지 완료")
    gatelog.write(rid, "ok\n")
    html = merge_queue.render_page("T")
    card = html[html.index(f'id="mq{rid}"'):]
    lines = re.findall(r'<p class="meta links">(.*?)</p>', card)
    assert len(lines) >= 1
    line = lines[0]
    assert f'/git/edge/{sha}' in line and f'/merge/{rid}/gate' in line and " · " in line
    # 링크를 따로 감싼 문단은 없다
    assert not re.search(r'<p class="meta"><a href="/merge/\d+/gate"', card)
    assert "머지 완료" in card


def test_links_line_empty_parts_vanish():
    assert merge_queue._links_line(["", ""]) == ""
    assert merge_queue._links_line(["<a>x</a>", "", "<a>y</a>"]) == '<p class="meta links"><a>x</a> · <a>y</a></p>'


# ── 마크 6: 끝난 행 회색 ────────────────────────────────────────────────────

def test_closed_row_without_a_live_session_is_marked_done_and_grey():
    rows = flow.rows([{"id": 5, "title": "닫힌 이슈", "state": "done", "_rep_state": "done", "tags": "",
                       "done_at": "2026-10-16T10:00:00"}], [], [], {}, today="2026-10-16", now=NOW)
    (row,) = rows
    assert row["bucket"] == "done"
    assert '<div class="wf-row done d"' in fv.row_html(row, token="T")
    # 산 세션이 붙은 끝남 행은 아직 움직일 수 있다 — 회색으로 안 내린다
    live = dict(row, session={"live": True})
    assert '<div class="wf-row d"' in fv.row_html(live, token="T")      # `d` 는 최근 끝남 판정 행 표식(이슈 #2417)
    # 다른 구획은 손대지 않는다
    assert '<div class="wf-row"' in fv.row_html(dict(row, bucket="run"), token="T")
    css = open(CSS, encoding="utf-8").read()
    assert ".wf-row.done .wf-s-ok{--wf-c:color-mix(in srgb,var(--muted)" in css
    assert ".wf-row.done .wf-cx.wf-s-ok{background:var(--wf-c)}" in css


def test_running_bucket_marks_are_accent_not_green():
    """이슈 #2344 판단 14 — 진행 --accent, 끝남 --ok. 진행 중 묶음 행의 머지 끝 표시(고리 끝 칸·가운데 ✓)가 초록이면 도는 일이
    끝난 일로 읽힌다. 묶음(`#wf-g-run`) 안만 바꾸고 내 차례·최근 끝남·대기는 그대로다. 작업 탭의 머리에 도는 표시도 강조색이다(이슈 #20762)."""
    css = open(CSS, encoding="utf-8").read()
    assert "#wf-g-run .wf-s-ok{--wf-c:var(--accent)}" in css
    assert "#wf-g-run .wf-cx.wf-s-ok{background:var(--wf-c)}" in css
    # 일반 규칙(.wf-cx.wf-s-ok)보다 문서 뒤에 서야 같은 칸에서 이긴다 — 특이도가 이미 높지만 순서도 지킨다
    assert css.index("#wf-g-run .wf-cx.wf-s-ok") > css.index(".wf-cx.wf-s-ok{border:0;background:var(--ok)}")
    assert fv._BUCKET_TONE["run"] == "acc" and re.search(r"\n\.wf-gh>\.msr\{[^}]*color:var\(--accent\)", css)
    for other in ("me", "done", "wait"):
        assert f"#wf-g-{other} .wf-s-ok" not in css


# ── 마크 7: 단축키 아이콘 ────────────────────────────────────────────────────

def test_keys_drawer_item_uses_the_keyboard_icon():
    src = open(ui.__file__, encoding="utf-8").read()
    assert '("/keys", "단축키", "keyboard")' in src and '("/keys", "단축키", "mode")' not in src
    icons = open(os.path.join(os.path.dirname(ui.__file__), "assets", "msr-icons.txt"), encoding="utf-8").read()
    assert "\nkeyboard\n" in icons


# ── 마크 1: 리포트 사다리 한 줄 ──────────────────────────────────────────────

def _lad(merge_state="todo", sess=None):
    cells = [{"name": "커밋", "how": "commit", "state": "done", "text": "2a6306d5c"},
             {"name": "머지 큐", "how": "session", "state": "session" if sess else "blank",
              "text": sess or "기재 없음"},
             {"name": "develop 머지", "how": "merge", "state": merge_state, "text": None},
             {"name": "latest 슬롯 반영", "how": "session", "state": "blank", "text": "기재 없음"},
             {"name": "origin push", "how": "push", "state": "todo", "text": None}]
    return {"cells": cells, "stage": "커밋까지", "keys": [], "note": None, "key": "edge"}


def test_ladder_is_one_line_without_blank_future_cells():
    h = dr.render_ladder(_lad())
    assert "커밋 ✓ 2a6306d5c" in h and "이후 진행은 머지 큐·이슈 로그에서" in h
    for gone in ("기재 없음", "develop 머지", "latest 슬롯", "origin push", "→"):
        assert gone not in h, gone
    assert "<a " not in h            # 관제소 주소가 없으면(메일 사본) 링크 없음


def test_ladder_links_the_merge_queue_only_with_a_console_base():
    h = dr.render_ladder(_lad(), "https://192.0.2.10:8097")
    assert '<a href="https://192.0.2.10:8097/merge">머지 큐</a>' in h


def test_ladder_keeps_cells_that_are_actually_done_or_written():
    h = dr.render_ladder(_lad(merge_state="done", sess="이 리포트 뒤 등록"))
    assert "develop 머지 ✓" in h and "세션 기재: 이 리포트 뒤 등록" in h
    assert "origin push" not in h

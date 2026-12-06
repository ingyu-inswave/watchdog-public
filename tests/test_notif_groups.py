"""알림함 이슈별 묶음(이슈 #1327 2라운드) — 묶는 열쇠·묶음 자리·머리 동작·접힘."""
import flow
import next_action as na
import notifications


def _r(nid, iid=None, read=False):
    return {"id": nid, "issue_id": iid, "is_read": read, "title": f"알림 {nid}", "body": "", "kind": "decision",
            "at": "2026-10-27T12:00:00", "gate": "", "sent": 1}


def _fail(iid):
    return {"kind": "fail", "iid": iid, "title": "제목", "closed": False, "rid": 77, "repo": "", "repo_label": "claude",
            "base": "main", "branch": f"i{iid}-x", "at": "2026-10-27T11:00:00", "detail": "게이트 종료코드 1",
            "wait_min": 5, "in_base": False}


def _rep(iid):
    return {"kind": "rep", "iid": iid, "title": "제목", "rid": 9, "rtitle": "1회차", "verdict": "", "at": "2026-10-27T11:00:00",
            "closed": False}


def test_rows_of_one_issue_gather_at_its_newest_row():
    rows = [_r(5, 1), _r(4), _r(3, 2), _r(2, 1), _r(1, 99)]
    got = notifications.grouped(rows, known={1, 2})
    assert [p[0] for p in got] == ["grp", "one", "grp", "one"]
    assert got[0][1] == 1 and [r["id"] for r in got[0][2]] == [5, 2]
    assert got[1][1]["id"] == 4                      # 이슈 칸이 빈 알림은 제자리
    assert got[3][1]["id"] == 1                      # 지워진(실존 안 하는) 이슈의 알림도 제자리


def test_group_head_uses_the_now_row_and_returns_to_the_inbox():
    d = na.decide([_fail(7)])
    nx = {"next": {7: dict(d, iid=7)}, "sess": "ok"}
    html = notifications._group(7, [_r(1, 7), _r(2, 7, read=True)], nx, {7: "제목"}, {7}, token="tok")
    assert html.startswith('<div class="nx ngrp" data-iid="7" data-kind="fail" data-ids="7" data-title="제목">')
    assert 'class="nx-row"' in html and "재시도" in html
    assert f'name="back" value="{flow.NOTIF_BACK}"' in html          # 재시도·내리기 뒤 알림함으로
    assert html.count('<a class="nx-t" data-wd-name ') == html.count("data-wd-name") == 1     # 칠할 이름은 묶음 머리뿐(#20007)
    assert html.count("data-title") == 1                                # 묶음 하나가 거르기의 한 줄이다
    assert "data-nav-item" not in html                                  # j/k 한 걸음 = 묶음 하나
    assert "알림 2건 · 안 읽음 1" in html


def test_report_head_seen_form_comes_back_to_the_inbox():
    d = na.decide([_rep(8)])
    html = notifications._group(8, [_r(1, 8)], {"next": {8: dict(d, iid=8)}, "sess": "ok"}, {}, {8}, token="tok")
    assert "리포트 열기" in html and "봤음" in html
    i = html.index('/issues/8/seen')
    assert f'name="back" value="{flow.NOTIF_BACK}"' in html[i:]


def test_group_without_next_action_folds_to_one_dim_line():
    html = notifications._group(3, [_r(1, 3)], {"next": {}, "sess": "ok"}, {3: "끝난 일"}, {3}, token="tok")
    assert html.startswith('<details class="nx ngrp none" data-iid="3" data-ids="3" data-title="끝난 일">')
    assert "지금 할 일 없음 · 알림 1건 · 안 읽음 1" in html
    assert 'href="/issues/3?back=/notifications">#3 끝난 일</a>' in html


def test_unknown_state_is_not_folded_as_nothing_to_do():
    pending = notifications._group(3, [_r(1, 3)], {"next": {}, "sess": "pending"}, {}, {3}, token="tok")
    failed = notifications._group(3, [_r(1, 3)], None, {}, {3}, token="tok")
    for html in (pending, failed):
        assert not html.startswith("<details") and "지금 할 일 없음" not in html
    assert "세션 상태를 모으는 중" in pending and "읽지 못했다" in failed


def test_notif_back_lands_on_the_inbox():
    assert flow.back_loc({"back": [flow.NOTIF_BACK]}) == "/notifications"

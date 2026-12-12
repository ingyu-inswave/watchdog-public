"""이슈 목록 「계정 한도」 구획과 행 꼬리(이슈 #20290 Task 5, 매트릭스 `specs/2026-12-12-20290-limit-realign.md`).

세션 목록 행의 `limit`(판정 `limitcase.of_row` 를 dict 로 실은 것)을 흐름이 그대로 읽는다 — 관제소 몫은 「계정 한도」 구획에 깨울 때
꼬리로, 사람 몫은 내 차례 빨간 행에 「계정 한도 · …」 꼬리로 선다. 흐른 시간(`wait_min`)은 어느 쪽에도 안 붙는다."""
import datetime as dt

import flow
import flow_view
from test_flow import NOW, _issue, _one, _rows, _sess


def _lim(owner="console", why="limit", tail="00:00 깨움", head="00:00 에 관제소가 깨운다 · 모든 계정 한도 · edge01 이 먼저 풀린다",
         **kw):
    return dict({"owner": owner, "why": why, "tail": tail, "head": head, "wake_at": None, "soon": False, "reason": "auto",
                 "now_text": "", "at": None, "acct": "", "mode": "any", "tries": 0}, **kw)


def _ls(iid, lim, *, group="wait", kind="limit", wait_min=40, **kw):
    s = _sess(iid, group, kind, wait_min=wait_min, **kw)
    s.update(limit_why=lim["why"], limit=lim)
    return s


def test_buckets_put_limit_between_running_and_reserved():
    assert [b for b, _n, _m in flow.BUCKETS] == ["me", "run", "lim", "resv", "done", "wait"]
    assert ("lim", "계정 한도", "관제소가 계정 여유가 생기면 깨운다") in flow.BUCKETS
    assert flow._WAIT_TEXT["limit"] == "계정 한도"


def test_console_limit_row_stands_in_the_limit_section_with_wake_tail():
    r = _one([_issue(1, "doing")], [_ls(1, _lim())])
    assert (r["bucket"], r["lead"], r["why"]) == ("lim", "lim", "00:00 깨움")
    assert not r["hot"] and "40분" not in r["status"] and "40분" not in flow_view.tail_text(r)
    assert r["lim"]["owner"] == "console"


def test_dead_limit_session_also_stands_in_the_limit_section():
    """한도 글로 끝난 회차(끝남·끊김)도 관제소가 이어 띄운다 — 「띄울 차례」·「회차가 끊김」이 아니다."""
    for s in (_ls(1, _lim(), group="ended", kind="next", ended="done", job="done"),
              _ls(1, _lim(), group="wait", kind="relaunch")):
        r = _one([_issue(1, "doing")], [s])
        assert (r["bucket"], r["why"]) == ("lim", "00:00 깨움"), s["kind"]
        assert "끊김" not in flow_view.tail_text(r) and not r["round_said"]


def test_human_limit_row_is_a_red_row_in_my_turn():
    r = _one([_issue(1, "doing")], [_ls(1, _lim("human", tail="계정 한도 · 00:00 풀림", head=""))])
    assert (r["bucket"], r["lead"], r["why"]) == ("me", "bad", "계정 한도 · 00:00 풀림")
    assert "40분" not in r["status"] and "40분" not in flow_view.tail_text(r)
    dead = _one([_issue(1, "doing")], [_ls(1, _lim("human", tail="계정 한도 · 깨우기 3번 실패", head=""),
                                          group="ended", kind="next", ended="done", job="done")])
    assert (dead["bucket"], dead["lead"], dead["why"]) == ("me", "bad", "계정 한도 · 깨우기 3번 실패")


def test_login_rows():
    r = _one([_issue(1, "doing")], [_ls(1, _lim(why="login", tail="계정 바뀌면 깨움", head="계정이 바뀌면 관제소가 깨운다"))])
    assert (r["bucket"], r["why"]) == ("lim", "로그인 끊김 · 계정 바뀌면 깨움")
    h = _one([_issue(1, "doing")], [_ls(1, _lim("human", why="login", tail="로그인 끊김 · 자동으로 안 깨움", head=""))])
    assert (h["bucket"], h["lead"], h["why"]) == ("me", "bad", "로그인 끊김 · 자동으로 안 깨움")


def test_limit_rows_are_not_counted_as_my_turn():
    rows = _rows([_issue(1, "doing"), _issue(2, "doing")],
                 [_ls(1, _lim(), bg="aaaa0000"), _ls(2, _lim("human", tail="계정 한도 · 00:00 풀림", head=""), bg="bbbb0000")])
    assert flow_view.bucket_counts(rows)["lim"] == 1 and flow_view.bucket_counts(rows)["me"] == 1
    assert [r["iid"] for r in flow_view.counted_rows(rows)] == [2]
    assert flow_view.tab_counts(rows)["work"] == {"n": 1, "bad": 1}


def test_other_turns_win_over_the_limit_section():
    """닫힌 이슈·예약·보류는 한도 판정을 안 탄다. 열린 결정이나 승인 대기는 내 차례가 이긴다."""
    assert _one([_issue(1, "done")], [_ls(1, _lim(), group="ended", kind="next", ended="done", job="done")])["bucket"] == "done"
    assert _one([_issue(1, "hold")], [_ls(1, _lim(), group="ended", kind="next", ended="done", job="done")])["bucket"] != "lim"
    assert _one([_issue(1, "doing")], [_ls(1, _lim(), group="ended", kind="next", ended="done", job="done")],
                dcounts={1: 1})["bucket"] == "me"


def test_session_without_judgement_keeps_the_old_my_turn_row():
    """판정이 안 실린 한도 행(옛 캐시)은 내 차례에 그대로 — 꼬리는 「계정 한도」, 흐른 분 없음."""
    s = _sess(1, "wait", "limit", wait_min=40)
    r = _one([_issue(1, "doing")], [s])
    assert (r["bucket"], r["why"]) == ("me", "계정 한도")


def test_section_head_says_when_the_console_wakes():
    rows = _rows([_issue(1, "doing"), _issue(2, "doing")], [_ls(1, _lim(), bg="aaaa0000"), _ls(2, _lim(), bg="bbbb0000")])
    assert flow_view.lim_head(rows) == "00:00 에 관제소가 깨운다 · 모든 계정 한도 · edge01 이 먼저 풀린다"
    html = "".join(flow_view._sections(rows))
    assert 'id="wf-g-lim"' in html and "00:00 에 관제소가 깨운다" in html
    assert html.index('id="wf-g-lim"') < html.index("</section>", html.index('id="wf-g-lim"'))


def test_section_head_adds_login_rows():
    login = _lim(why="login", tail="계정 바뀌면 깨움", head="계정이 바뀌면 관제소가 깨운다")
    rows = _rows([_issue(1, "doing"), _issue(2, "doing")], [_ls(1, _lim(), bg="aaaa0000"), _ls(2, login, bg="bbbb0000")])
    assert flow_view.lim_head(rows) == ("00:00 에 관제소가 깨운다 · 모든 계정 한도 · edge01 이 먼저 풀린다"
                                        " · 로그인 끊김 1개는 계정이 바뀌면")
    only = _rows([_issue(2, "doing")], [_ls(2, login, bg="bbbb0000")])
    assert flow_view.lim_head(only) == "계정이 바뀌면 관제소가 깨운다"


def test_panel_shows_limit_facts_and_links():
    lim = _lim(acct="edge04 · 이번 주 100%", at=(NOW - dt.timedelta(minutes=40)).timestamp(), mode="any", tries=1)
    r = _one([_issue(1, "doing")], [_ls(1, lim)])
    vt = flow_view.value_table(r)
    assert "edge04 · 이번 주 100%" in vt and "10-14 14:20 (40분째)" in vt and "켜짐 · 오늘 1번 깨움" in vt
    assert "00:00 에 관제소가 깨운다" in vt
    keys = [k for k, _h in flow_view.panel_lines(r)]
    assert "acct" in keys and "wakeset" in keys
    assert flow_view.panel_primary(r)[0] == "talk"           # [대화]는 채운 단추라 줄에 다시 안 선다


def test_card_links_land_on_real_section_ids():
    """알림 카드(`limitcard`)가 가리키는 구획 자리는 목록이 실제로 그리는 id 다 — 세션이 연 이슈의 한도 행도 접히지 않는다."""
    import limitcard
    rows = _rows([dict(_issue(1, "doing"), _auto=True), _issue(2, "doing")],
                 [_ls(1, _lim(), bg="aaaa0000"), _ls(2, _lim("human", tail="계정 한도 · 00:00 풀림", head=""), bg="bbbb0000")])
    html = "".join(flow_view._sections(rows))
    for url in (limitcard.URL_LIM, limitcard.URL_ME):
        assert url.startswith("/issues#") and f'id="{url.split("#", 1)[1]}"' in html, url


def test_chain_cut_turn_does_not_beat_the_limit_judgement():
    """한도·로그인 끊김으로 끊긴 회차에 사슬이 단 「띄울 차례 · 회차가 끊김」(B3)은 그 끊김을 본 것이라 한도 판정이 이긴다 — 관제소 몫이면
    「계정 한도」 구획이다. 다른 끊김(B1 자동 발사가 막힘)은 그대로 내 차례다."""
    login = _lim(why="login", tail="계정 바뀌면 깨움", head="계정이 바뀌면 관제소가 깨운다")
    b3 = {"kind": "broken", "word": "띄울 차례", "short": "회차가 끊김", "why": "마지막 회차가 끊김으로 끝남", "miss": "", "resv": "",
          "broken": {"code": "B3", "why": "마지막 회차가 끊김으로 끝남", "miss": "", "at": "2026-10-14T13:00:00", "ids": []}}
    r = _one([dict(_issue(1, "doing"), _turn=b3)], [_ls(1, login, kind="relaunch")])
    assert (r["bucket"], r["why"]) == ("lim", "로그인 끊김 · 계정 바뀌면 깨움")
    b1 = dict(b3, short="자동 발사가 막힘", broken=dict(b3["broken"], code="B1"))
    assert _one([dict(_issue(1, "doing"), _turn=b1)], [_ls(1, login, kind="relaunch")])["bucket"] == "me"

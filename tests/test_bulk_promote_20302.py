"""「모두 제안대로」 일괄이 팀으로 올리기 결정을 싣지 않는다(이슈 #20302).

올리기(이슈 #20080)는 사람이 카드에서 한 건씩 고른 답만 확인으로 친다. 일괄이 그 결정을 답으로 소비하면 결정은 닫히고
이슈는 안 올라가 머지 등록이 막힌 채 다시 묻는다(#20287 의 20287.3·20287.4). 서버는 올리기 결정을 열린 채 두고 까닭을
돌려주며, 화면(이슈 상세 일괄 줄·대화 카드·공유 판)은 일괄 대상과 건수에서 뺀다."""
import re

import pytest

import decision_panel as dp
import decisions as dmod
import issues
import teampromote
import tracker


@pytest.fixture()
def conn():
    c = tracker.connect()
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _no_resume(monkeypatch):
    import batch
    monkeypatch.setattr(batch, "resume_on_decision", lambda *a, **k: ("", ""))


def _ask(conn, iid):
    """`teampromote.ask_text` 와 같은 꼴의 올리기 결정 — 기본값 없이 1번에 (권장)."""
    text, hints = dmod.compose_decision(
        title=teampromote.ASK_TITLE, bg=["팀 레포 머지는 팀 이슈에만 달린다, 개인 번호는 머지 등록이 막힌다",
                                         "되돌릴 수 없다, 한 번 올라가면 내려오지 않는다"],
        opts=["팀 이슈로 올린다 => 새 팀 번호가 생기고 이 세션이 그 번호로 이어 간다",
              "올리지 않는다 => 개인 번호로 남고 팀 레포 머지는 막힌 채다"],
        pick=teampromote.ASK_YES, why="일이 끝났고 팀 레포 머지를 하려면 팀 이슈여야 한다", wait=True,
        goal=f"#{iid} 의 일을 팀 레포에 머지할 수 있게 팀 이슈로 올린다",
        see=[f"이슈 화면의 팀으로 올리기 카드 => /issues/{iid}"])
    assert not hints
    did = issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, text), text)
    teampromote.record_ask(conn, did, iid)
    return did


def _plain(conn, iid):
    """숫자 기본값이 있는 보통 결정 — 일괄에 든다."""
    t = "[결정 필요] 문구 고치기 — 버튼 글이 길다 — 1) 줄인다 2) 둔다 · 기본값(답 없으면): 1 · 짧은 쪽이 낫다"
    return issues.decision_from_log(conn, iid, tracker.add_log(conn, iid, t), t)


def _field(conn, did):
    p = dmod.decision_model(tracker.get_decision(conn, did))["suggest"]
    return f"{did}:{'b' if p['kind'] == 'bundle' else p['opt']}"


def _logs(conn, iid, head):
    return [e["text"] for e in tracker.logs(conn, iid) if e["text"].startswith(head)]


def test_title_constant_matches_teampromote():
    assert dmod.PROMOTE_ASK_TITLE == teampromote.ASK_TITLE


def test_ask_has_suggestion_but_not_bulk(conn):
    iid = tracker.create(conn, "올리기 일괄 시험", size="S")
    m = dmod.decision_model(tracker.get_decision(conn, _ask(conn, iid)))
    assert m["suggest"] is not None and m["suggest"]["opt"] == 1      # 「제안」 표는 그대로
    assert m["bulk"] is False
    assert dmod.decision_model(tracker.get_decision(conn, _plain(conn, iid)))["bulk"] is True


def test_bulk_refuses_promote_ask_and_keeps_it_open(conn):
    iid = tracker.create(conn, "올리기 일괄 시험", size="S")
    did = _ask(conn, iid)
    code, obj, _loc = dmod.handle_accept_proposals(iid, {"d": [_field(conn, did)]})
    assert code == 200
    assert obj["ok"] == []
    assert obj["fail"] == [{"id": did, "why": "팀으로 올리기는 카드에서 직접 고른다"}]
    row = tracker.get_decision(conn, did)
    assert row["state"] == "open" and row["answered_by"] is None
    assert obj["open_left"] == 1
    assert _logs(conn, iid, "[모두 제안대로]") == []
    assert _logs(conn, iid, "[팀으로 올리기]") == []      # 「사람이 고른 답이 아니라 올리지 않았다」 줄이 더는 안 선다


def test_bulk_mixed_answers_the_rest(conn):
    iid = tracker.create(conn, "올리기 일괄 시험", size="S")
    ask, plain = _ask(conn, iid), _plain(conn, iid)
    code, obj, _loc = dmod.handle_accept_proposals(iid, {"d": [_field(conn, ask), _field(conn, plain)]})
    assert code == 200
    assert obj["ok"] == [plain]
    assert [f["id"] for f in obj["fail"]] == [ask]
    assert tracker.get_decision(conn, ask)["state"] == "open"
    r = tracker.get_decision(conn, plain)
    assert (r["state"], r["answer_opt"], r["answered_by"]) == ("answered", 1, "user")
    seq = r["seq"]
    assert _logs(conn, iid, "[모두 제안대로]") == [f"[모두 제안대로] 1건 — {iid}.{seq}"]


def test_issue_detail_bulk_line_skips_ask(conn):
    iid = tracker.create(conn, "올리기 일괄 시험", size="S")
    ask = _ask(conn, iid)
    only = dmod.decision_area("tok", iid, tracker.decisions(conn, iid, state="open"), on=False)
    assert "accept-proposals" not in only and "건 보내기" not in only    # 올리기 하나뿐이면 일괄 줄이 없다
    assert f'id="d{ask}"' in only                                        # 결정은 직접 답할 자리에 선다
    plain = _plain(conn, iid)
    h = dmod.decision_area("tok", iid, tracker.decisions(conn, iid, state="open"), on=False)
    form = re.search(r'<form class="bulkf".*?</form>', h, re.S).group(0)
    assert f'value="{plain}:1"' in form and f'value="{ask}:' not in form
    assert "제안대로 1건 보내기" in form
    assert "은 팀으로 올리기는 카드에서 직접 고른다" in h


def test_talk_card_fill_skips_ask(conn):
    iid = tracker.create(conn, "올리기 일괄 시험", size="S")
    ask = _ask(conn, iid)
    issue = {"id": iid, "title": "올리기 일괄 시험"}
    only = dp.talk_card("T", issue, tracker.decisions(conn, iid))
    assert "data-dc-all" not in only                                     # 채울 것이 없다 — 일괄 단추를 안 둔다
    art = re.search(rf'<article class="dc-d" data-did="{ask}"[^>]*>', only).group(0)
    assert 'data-sug=""' in art                                          # 하나짜리 카드도 제안 그대로 일괄 끝점으로 안 보낸다
    _plain(conn, iid)
    _plain(conn, iid)
    h = dp.talk_card("T", issue, tracker.decisions(conn, iid))
    assert dp.FILL.format(n=2) in h and dp.FILL.format(n=3) not in h     # 올리기는 건수에 안 든다


def test_shared_board_has_no_suggestion_for_ask(conn):
    iid = tracker.create(conn, "올리기 일괄 시험", size="S")
    ask = _ask(conn, iid)
    m = dp.model(tracker.get_decision(conn, ask))
    assert m["sug"] == "" and m["has_prop"] is False
    assert any(o["prop"] for q in m["qs"] for o in q["opts"])            # 보기의 「제안」 표는 남는다

"""#20836 — #20816 에서 실제로 났던 일을 처음부터 끝까지 한 장면으로 잰다(설계 13절). 한 말에 다르게 한 것이 둘이다. 고치는 일은
다른 이슈(#2684)가 하고, 야간 시험은 합격선의 「밖」에 적혔다. 말과 알림은 지어낸 글이다. said, settle, 알림을 대역으로 갈지 않고
진짜 함수와 문을 차례로 지난다. 알림 배달(`notify._dispatch`)만 적어 둔다."""
import datetime

import pytest

import decisions
import issues
import said
import settle
import tracker
from helpers import capture_notes, new_issue
from test_scopeout import GATE, _card
from test_settle_flip import SID, _issue, _live, launches, posts  # noqa: F401

OUT = "EdgeSquare 게이트는 이번 일에 넣지 않는다, 야간 시험도 밖이다"
WORD = "이 게이트도 포함"


@pytest.fixture(autouse=True)
def notes(monkeypatch, conn):
    got = capture_notes(monkeypatch)
    tracker.setting_set(conn, said.SINCE, (datetime.datetime.now() - datetime.timedelta(hours=1)).isoformat(timespec="seconds"))
    monkeypatch.setattr(issues, "_notify_new_decision", lambda *_a: None)     # 카드의 「답 필요」 알림은 이 장면의 것이 아니다
    yield got
    tracker.clear_src()


def _said(iid, **kw):
    """세션이 `bin/issue-said` 로 남기는 문(`POST /issues/<id>/said`)."""
    return issues.handle_said(iid, {k: [str(v)] for k, v in kw.items()}, SID[:8])


def _close(iid):
    return issues.handle_close_api(iid, "다 했다", no_report="작다", end="완료")


def test_20816(conn, launches, posts, notes):  # noqa: F811
    iid = _issue(conn, "배포 시간 줄이기")
    conn.execute("UPDATE sqlite_sequence SET seq=2683 WHERE name='issue'")
    conn.commit()
    gate = new_issue(conn, GATE)
    assert gate == 2684
    _live()

    # ① 「밖」이 #2684 가 하는 일인데 번호가 없는 합격선 카드는 거절된다
    card = {"text": [_card(bg=OUT)]}
    tracker.set_src("cli", "issue-ask", SID[:8])
    code, text = issues.handle_log(iid, card)[:2]
    assert code == 422 and f"--not-same {gate}" in text and GATE in text and not tracker.decisions(conn, iid)
    # ② 같은 일이 아니라고 지나면 올라간다
    assert issues.handle_log(iid, {**card, "not_same": [str(gate)]})[0] == 200
    tracker.clear_src()
    [ask] = tracker.decisions(conn, iid)

    # ③④ 사람이 보기 1 과 글을 함께 답하면, 산 세션이 받는 글에 글을 따르라는 문장과 처리 명령이 실린다
    assert decisions.handle_answer(ask["id"], {"opt": ["1"], "text": [WORD]})[0] == 200
    got = posts[-1]
    assert said.MISMATCH in got and f"issue-said {iid} " in got
    [word] = said.bare(conn, iid)
    assert word.mid == f"dec-{ask['id']}" and WORD in word.text

    # ⑤ 넘긴 일을 「그대로」로 적을 수 없다
    code, text = _said(iid, mid=word.mid, act="그대로", line=f"#{gate} 가 고치고 여기서는 결과까지 확인한다")
    assert code == 409 and f"--to {gate}" in text and said.marks(conn, iid) == []

    # ⑥ 넘긴 것과 안 한 것을 남긴다 ⑦ 알림 두 건 — 첫 제목만 읽어도 누가 하는지 안다
    assert _said(iid, mid=word.mid, act="넘김", what="EdgeSquare 게이트", to=gate, why="그쪽이 이미 고친다")[0] == 200
    assert _said(iid, mid=word.mid, act="안함", what="야간 시험", now="안 한다", why="이번 판의 밖이다")[0] == 200
    told = [n for n in notes if n["kind"] == said.NOTIFY_KIND]
    assert [n["title"] for n in told] == ["EdgeSquare 게이트는 #2684 가 한다", "야간 시험은 안 한다"]
    moved, dropped = [r["did"] for r in said.marks(conn, iid)]

    # ⑧ 처리가 있으니 닫기가 막히지 않는다
    assert said.close_gate(conn, iid, "bin") == ""

    # ⑨ 넘긴 줄을 「말한 대로 한다」로 뒤집으면 산 세션이 받고, 이제 그 말이 처리 없는 새 말이라 닫기가 막힌다
    before = len(posts)
    flip = settle.flip(conn, moved, opt=2)
    assert flip["state"] == "session" and len(posts) == before + 1
    mid = f"dec-{flip['did']}"
    assert [a.mid for a in said.bare(conn, iid)] == [mid]
    code, text = _close(iid)[:2]
    assert code == 409 and mid in text and tracker.get(conn, iid)["state"] != "done"

    # ⑩ 뒤집은 말에 「그대로」를 남기면 원래 줄이 「말한 대로 시작함」이 된다
    assert _said(iid, mid=mid, act="그대로", line="게이트까지 여기서 고친다")[0] == 200

    def result(did):
        return said.result(conn, dict(conn.execute("SELECT * FROM settled WHERE did=? AND q=0", (did,)).fetchone()))

    assert result(moved)["state"] == "started" and result(moved)["text"].startswith("말한 대로 시작함 — ")
    assert result(dropped)["state"] == "off"            # 안 뒤집은 줄은 그대로다
    assert said.bare(conn, iid) == [] and _close(iid)[0] == 200

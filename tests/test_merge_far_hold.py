"""다른 PC 의 브랜치를 못 받은 보류(`_hold_far`)는 끊긴 횟수, 워커가 죽은 횟수, 연속 보류 수를 지우지 않는다(이슈 #20676)."""
import pytest

import merge_worker
from test_far_merge import pack, q, work  # noqa: F401 — 픽스처
from test_gather import PC, lab  # noqa: F401 — 픽스처

WAS = "대기: 까닭 — 올리지 않았다 · 못 올림 1번째 · 워커 멈춤 2/3 · 보류 1/3 유지"
TAILS = " · 못 올림 1번째 · 워커 멈춤 2/3 · 보류 1/3 유지"


@pytest.mark.parametrize("why", [f"{PC} 에 닿지 않아 브랜치 far 를 못 받았다", f"{PC} 에서 브랜치 far 를 못 받았다 — 받은 끝을 못 읽었다"])
def test_a_branch_not_received_keeps_the_counts(q, lab, why):  # noqa: F811
    work(lab)
    rid = q.ask()
    merge_worker._hold_far(q.conn, rid, q.req(rid), why, WAS)
    assert q.req(rid)["detail"] == why + TAILS
    merge_worker._hold_far(q.conn, rid, q.req(rid), why, why + TAILS)        # 거듭 못 받아도 꼬리는 하나고 알림도 하나다
    assert q.req(rid)["detail"] == why + TAILS and [t for t, _m in q.notes] == ["머지 보류"]
    assert merge_worker._next_hold(why + TAILS, "보류: 경합")[0] == 2
    assert not merge_worker._send_back(q.conn, q.req(rid), why + TAILS, "까닭", died=True)      # 세 번째 죽음


@pytest.mark.parametrize("names, at", [(("far1", "two"), 0), (("one", "far2"), 1)])
def test_a_bundle_cut_keeps_the_counts_of_the_one_cut_off(pack, lab, names, at):  # noqa: F811
    """앞장이든 태운 쪽이든 끊긴 요청의 수가 남는다."""
    rids = pack.stand(*names)
    merge_worker.tracker.merge_req_mark(pack.conn, rids[at], "approved", WAS)
    pack.todo.append(pack.cut)
    assert pack.run(rids[0])["merged"] == 0
    detail = pack.req(rids[at])["detail"]
    assert detail.startswith(f"{PC} 에 닿지 않아") and detail.endswith(TAILS), detail

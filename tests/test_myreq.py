"""내 글 공용 조각(`myreq`, 이슈 #20161) — 글 다듬기, 친 답 가르기, 인계 사슬."""
import json

import myreq
import tracker


def test_clean():
    assert myreq.clean('「1) 이렇게 해') == "이렇게 해"
    assert myreq.clean("- ") == "-"                                      # 다 걷혀 비면 원문 한 줄


def test_typed_answer_drops_picked_options():
    opts = json.dumps(["그대로 둔다", "새로 짓는다"])
    assert not myreq.typed_answer("1) 그대로 둔다", opts)
    assert myreq.typed_answer("둘 다 아니고 화면 머리만 고쳐 줘 — 이유는 폰에서 잘려서", opts)


def test_typed_answer_is_never_true_for_a_secret_card():
    """값 카드의 답은 관제소가 적은 글이다 — 사람이 친 글로 골라 내지 않는다."""
    opts = json.dumps([tracker.SECRET_PUT_LABEL, tracker.SECRET_NO_LABEL], ensure_ascii=False)
    assert not myreq.typed_answer(f"{tracker.SECRET_IN} — watchdog secret-run 7 DB_PW -- <명령> 으로 쓴다", opts)


def _raw(*rows):
    issues = {i: {"id": i, "state": st, "end_kind": ek, "created": at, "parent_id": p} for i, st, ek, at, p in rows}
    kids = {}
    for r in issues.values():
        kids.setdefault(r["parent_id"], []).append(r)
    return {"issues": issues, "children": kids}


def test_chain_path_follows_handoffs_to_the_latest_child():
    raw = _raw((1, "done", "인계", "a", None), (2, "done", "완료", "b", 1), (3, "done", "인계", "c", 1), (4, "open", "", "d", 3))
    assert myreq.chain_path(raw, 1) == [1, 3, 4]
    assert myreq.chain_path(raw, 2) == [2] and myreq.chain_path(raw, 99) == [99]


def test_chain_path_stops_on_a_loop():
    raw = _raw((1, "done", "인계", "a", 2), (2, "done", "인계", "b", 1))
    assert myreq.chain_path(raw, 1) == [1, 2]

"""끝난 아이디어 통화를 소리 없는 항목으로 남기는 제공자(`ideacall`, 이슈 #20896). 자리는 `isolate.py` 가 tmp 로 돌린다."""
import hashlib
import os

import pytest

import ideacall
import recdoor
import thoughtdrop
import thoughts
import tidy

AT = 1798700000
Door = ideacall.Door


def call(*lines, key="k1", **kw):
    lines = lines or (("me", "회의록을 더 빨리 찾고 싶어"), ("call", "어떨 때 찾아요?"), ("me", "외근 가기 전에"))
    return {"key": key, "at": AT, "secs": 95, "device": "폰 1", "name": "아르고", "why": "user",
            "lines": [{"who": w, "text": t} for w, t in lines], **kw}


def rid_of(key):
    return hashlib.sha256(f"call:{key}".encode()).hexdigest()[:32]


def test_keep_makes_a_soundless_item():
    rid = Door.keep(call())
    assert rid == rid_of("k1")
    meta = thoughts.load_meta(rid)
    assert {k: v for k, v in meta.items() if k not in ("arrived", "made")} == {
        "id": rid, "at": AT, "secs": 95, "phone": "폰 1", "ext": "", "memos": [], "kind": "call", "name": "아르고",
        "mine": len("회의록을 더 빨리 찾고 싶어") + len("외근 가기 전에"), "why": "user"}
    assert meta["made"] > AT - 10 ** 8 and meta["arrived"] == meta["made"]
    assert thoughts.read_text(rid) == "나: 회의록을 더 빨리 찾고 싶어\n상대: 어떨 때 찾아요?\n나: 외근 가기 전에"
    assert sorted(os.listdir(os.path.join(thoughts.QUICK_DIR, rid))) == ["meta.json", "text.txt"]
    assert thoughts.is_call(meta) and not thoughts.is_call({"id": "x"})


def test_lines_are_squeezed_and_empty_ones_dropped():
    rid = Door.keep(call(("call", "  네,\n 듣고\t있어요. "), ("me", "  \n "), ("me", " 하나\n\n둘 "), ("call", "")))
    assert thoughts.read_text(rid) == "상대: 네, 듣고 있어요.\n나: 하나 둘"


def test_turns_splits_the_text_and_joins_headless_lines():
    assert thoughts.turns("상대: 네\n나: 하나\n\n 이어서 \n상대: 둘") == [("call", "네"), ("me", "하나 이어서"), ("call", "둘")]
    assert thoughts.turns("") == [] and thoughts.turns(None) == []


@pytest.mark.parametrize("lines", [(), (("call", "네, 듣고 있어요."),), (("call", "네"), ("me", "  \n"))])
def test_nothing_said_leaves_nothing(lines):
    assert Door.keep(call(*lines) if lines else dict(call(), lines=[])) == ""
    assert thoughts.all_items() == [] and not os.path.exists(thoughts.QUICK_DIR)


def test_keeping_twice_is_one_item():
    rid = Door.keep(call())
    assert thoughts.add_memo(rid, "m1", "a") is True
    assert Door.keep(call(("me", "다른 말"))) == rid
    assert [i["id"] for i in thoughts.all_items()] == [rid] and "회의록" in thoughts.read_text(rid)
    assert thoughts.load_meta(rid)["memos"][0]["mid"] == "m1"


def test_a_half_made_item_is_made_again():
    rid = rid_of("k1")
    os.makedirs(os.path.join(thoughts.QUICK_DIR, rid))
    assert Door.keep(call()) == rid and thoughts.load_meta(rid) is not None


def test_a_deleted_item_stays_deleted(tmp_path):
    rid = Door.keep(call())
    assert thoughts.delete(rid, str(tmp_path)) is True
    assert Door.keep(call()) == "" and thoughts.load_meta(rid) is None and thoughts.all_items() == []
    assert Door.keep(call(key="k2")) == rid_of("k2")


def test_only_the_last_two_hundred_deletions_are_remembered(tmp_path, monkeypatch):
    monkeypatch.setattr(thoughts, "GONE_MAX", 2)
    for key in ("a", "b", "c"):
        assert thoughts.delete(Door.keep(call(key=key)), str(tmp_path)) is True
    assert Door.keep(call(key="b")) == "" and Door.keep(call(key="c")) == ""
    assert Door.keep(call(key="a")) == rid_of("a")
    with open(os.path.join(thoughts.QUICK_DIR, "gone"), encoding="utf-8") as f:
        assert f.read().split() == [rid_of("b"), rid_of("c")]


def test_the_factory_keeps_two_hundred():
    assert thoughts.GONE_MAX == 200


def test_words_written_from_memory_are_not_replaced_by_the_rows_left_behind():
    """덜 적힌 표의 줄은 `whole` 없이 온다. 기억에서 온 글끼리는 바뀌고, 옮긴 뒤에야 `whole` 이 된 글도 지킨다."""
    for key, kept in (("처음부터", True), ("나중에", False)):
        rid = Door.keep(call(key=key, whole=kept))
        assert Door.amend(rid, [{"who": "me", "text": "다시 들은 말"}, {"who": "me", "text": "둘째 말"}], True) is True
        assert Door.amend(rid, [{"who": "me", "text": "다시 들은 말"}]) is False
        assert thoughts.read_text(rid) == "나: 다시 들은 말\n나: 둘째 말"


def test_amend_only_before_tidying():
    rid = Door.keep(call())
    assert Door.amend(rid, [{"who": "me", "text": "다시  들은 말"}, {"who": "call", "text": "네"}]) is True
    assert thoughts.read_text(rid) == "나: 다시 들은 말\n상대: 네" and thoughts.load_meta(rid)["mine"] == len("다시 들은 말")
    assert thoughts.all_items()[0]["text"] == "나: 다시 들은 말\n상대: 네"
    assert Door.amend(rid, [{"who": "call", "text": "네"}]) is False        # 사람의 말이 없어지는 고침은 안 받는다
    thoughts.add_memo(rid, "m1", "a")
    assert Door.amend(rid, [{"who": "me", "text": "늦은 말"}]) is False and "다시 들은" in thoughts.read_text(rid)
    assert Door.amend(rid_of("없는"), [{"who": "me", "text": "말"}]) is False
    assert Door.amend("../x", [{"who": "me", "text": "말"}]) is False


def test_under_fifty_letters_is_not_tidied(monkeypatch):
    seen = []
    monkeypatch.setattr(tidy, "reader", lambda: {"key": "acct:a"})
    monkeypatch.setattr(tidy, "start", lambda ids, who, once: seen.append((ids, who, once)) or "m1")
    short = Door.keep(call(("me", "가" * 49), ("call", "나" * 100), key="s"))
    got = Door.tidy(short)
    assert got["why"] == "short" and got["say"] and seen == []
    rid = Door.keep(call(("me", "가" * 50), key="l"))
    assert Door.tidy(rid) == {"mid": "m1"} and seen == [([rid], "acct:a", f"call-{rid}")]


@pytest.mark.parametrize("word,why", [("gone", "gone"), ("launch", "launch"), ("who", "launch"), ("long", "launch")])
def test_tidy_says_why_it_did_not_start(monkeypatch, word, why):
    def start(*a, **k):
        raise tidy.NoTidy(word, "까닭 한 줄")

    monkeypatch.setattr(tidy, "reader", lambda: {"key": "acct:a"})
    monkeypatch.setattr(tidy, "start", start)
    assert Door.tidy(Door.keep(call(("me", "가" * 60)))) == {"why": why, "say": "까닭 한 줄"}


def test_why_it_was_not_tidied_stays_on_the_item(monkeypatch):
    """못 띄운 정리는 메모를 안 남긴다. 까닭이 항목에 없으면 쪽이 「정리하지 않고 남겼다」고 말한다."""
    monkeypatch.setattr(tidy, "reader", lambda: {"key": "acct:a"})
    word = ["launch"]

    def start(*a, **k):
        raise tidy.NoTidy(word[0], "까닭 한 줄")

    monkeypatch.setattr(tidy, "start", start)
    rid, other = Door.keep(call(("me", "가" * 60), key="u")), Door.keep(call(("me", "가" * 60), key="v"))
    Door.tidy(rid)
    word[0] = "gone"
    Door.tidy(other)
    assert thoughts.load_meta(rid)["untidied"] == "까닭 한 줄" and "untidied" not in thoughts.load_meta(other)


def test_a_call_the_person_tidied_first_is_not_tidied_twice(monkeypatch):
    monkeypatch.setattr(tidy, "start", lambda *a, **k: pytest.fail("둘째 정리"))
    rid = Door.keep(call(("me", "가" * 60), key="w"))
    thoughts.add_memo(rid, "m9", "a")
    assert Door.tidy(rid) == {"mid": "m9"} and Door.least == ideacall.MINE_MIN


def test_an_unknown_reader_keeps_without_tidying(monkeypatch):
    """화면이 「끝나면 남기기만 한다 · 읽을 계정을 모른다」라고 했다. 통화하는 사이에 모르게 됐어도 같다."""
    monkeypatch.setattr(tidy, "start", lambda *a, **k: pytest.fail("정리를 띄웠다"))
    monkeypatch.setattr(tidy, "reader", lambda: tidy._reader("none"))
    rid = Door.keep(call(("me", "가" * 60)))
    assert not Door.reads() and "unread" not in thoughts.load_meta(rid)
    assert Door.tidy(rid)["why"] == "unread" and thoughts.load_meta(rid)["unread"] is True
    assert thoughts.load_meta(Door.keep(call(("me", "가" * 60), key="k2", unread=True)))["unread"] is True
    monkeypatch.setattr(tidy, "reader", lambda: tidy._reader("acct", "a"))
    assert Door.reads()


def test_tidy_of_a_missing_item_is_gone():
    got = Door.tidy(rid_of("없는"))
    assert got["why"] == "gone" and got["say"]


def test_a_call_item_does_not_break_the_store(tmp_path):
    rid = Door.keep(call())
    (item,) = thoughts.all_items()
    assert item["id"] == rid and item["text"].startswith("나: ") and thoughts.is_call(item)
    assert thoughtdrop.Door.cards([rid]) == [{"id": rid, "at": AT, "getting": False, "call": True}]
    assert thoughts.audio_file(rid) is None and thoughts.held_sound(rid) is None
    assert recdoor.Door.call("kind", {"id": rid, "kind": "memo"}, {}, "폰 1")[0] == 404
    assert thoughts.load_meta(rid) is not None
    assert thoughts.delete(rid, str(tmp_path)) is True and thoughts.all_items() == []


def test_the_provider_is_registered_under_its_slot():
    import plugin_registry

    assert plugin_registry.PROVIDER_SLOTS["idea_call"] == ("keep", "amend", "tidy")
    assert plugin_registry.PROVIDERS["idea_call"] is Door

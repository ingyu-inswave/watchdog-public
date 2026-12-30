"""#20836 — 세션에게 처리를 남기라고 알려 주는 글: 안내 줄(`sessionchat.NOTE`), 발사문의 「처리를 남길 사람 말」(`said.prompt_block`),
규칙 문장. 사람 글은 모두 지어낸 글이다."""
import os

import pytest

import coord
import dispatch
import issues
import peersock
import prompt_pieces
import said
import secretary
import sessionchat
import tempsec
import tracker
import transcript
from helpers import new_issue
from test_said import _answer, _at, _chat, _mark, _setup  # noqa: F401 — `_setup` 은 자동 fixture 다

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MID = "c0000abcd"
HEAD = "## 처리를 남길 사람 말"
RULE = ("사람이 보낸 글과 글로 적은 결정 답은 받은 턴에 `issue-said` 로 처리를 남긴다. 다른 이슈로 넘김, 일부만, 미룸, 안 함이면 까닭을 함께 적는다. "
        "관제소가 바로 사람에게 알리고 사람이 뒤집을 수 있으니, 그 때문에 따로 묻고 멈추지 않는다. "
        "되돌리기 어렵거나 바깥에 닿는 일이 걸려 있으면 지금처럼 먼저 묻는다.")


def _doc(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _block(conn, iid):
    return said.prompt_block(conn, iid)


# ── 사람 글에 싣는 안내 줄 ────────────────────────────────────────────────────

def test_note_is_one_paragraph_naming_the_command():
    note = sessionchat.NOTE
    assert note.startswith(transcript.MARK_NOTE_HEAD) and "\n" not in note
    assert "`{wd_bin}/issue-said <이슈> <대화 번호> " in note
    assert all(a in note for a in said.ACTS)
    assert "머리에 대화나 기록 번호가 있으면" in note                              # 넘긴 기록의 머리는 「기록 <번호>」다


@pytest.mark.parametrize("make", [
    lambda text: sessionchat.chat_body(7, MID, text, []),
    lambda text: sessionchat.forward_body(7, MID, text, []),
    lambda text: coord.call_message(7, "제목", "사람", text),
], ids=["chat", "forward", "coord"])
def test_note_command_is_filled_but_the_persons_braces_stay(make):
    got = prompt_pieces.fill_machine(make("{wd_bin} 는 글자다"), {"wd_bin": "/x/bin"})
    assert "`/x/bin/issue-said <이슈>" in got and "{wd_bin} 는 글자다" in got


def test_a_posted_chat_reaches_the_socket_with_the_command_filled(monkeypatch):
    """소켓으로 나가는 실제 글 — 대화 처리기가 채우고 내보낸다. 자리표시가 남으면 세션이 명령을 못 친다."""
    got = []
    monkeypatch.setattr(peersock, "post", lambda sock, text, **kw: got.append(text))
    dispatch.post_chat("/tmp/said.sock", sessionchat.chat_body(7, MID, "글자를 키워 줘", []))
    assert len(got) == 1 and "/issue-said <이슈> <대화 번호> " in got[0] and "{wd_" not in got[0]


# ── 발사문 ────────────────────────────────────────────────────────────────────

def test_block_lists_words_without_a_mark(conn):
    iid = new_issue(conn, "재는 이슈")
    _chat(conn, iid, "글자를 키워 줘 " + "가" * 60, n=1)
    _chat(conn, iid, "{wd_bin} 는 글자다", n=2, sec=11)
    _chat(conn, iid, "이건 남겼다", n=3, sec=12)
    _mark(conn, iid, "c00000003")
    got = _block(conn, iid)
    lines = got.strip("\n").split("\n")
    assert lines[0] == HEAD
    assert lines[1] == f"- c00000001 {said.head(said.asks(conn, iid)[0])}" and lines[1].endswith("…")
    assert lines[2] == "- c00000002 {{wd_bin}} 는 글자다"
    assert len(lines) == 4 and f"`{{wd_bin}}/issue-said {iid} <대화 번호> " in lines[3] and all(a in lines[3] for a in said.ACTS)
    assert got.startswith("\n") and got.endswith("\n") and said.MISMATCH not in got


def test_block_is_empty_without_words_or_when_off(conn):
    iid = new_issue(conn, "재는 이슈")
    assert _block(conn, iid) == ""
    _chat(conn, iid)
    _mark(conn, iid, "c00000001")
    assert _block(conn, iid) == ""
    _chat(conn, iid, "하나 더", n=2)
    tracker.setting_set(conn, "said.gate", "0")
    assert _block(conn, iid) == ""


def test_block_says_the_text_wins_once_for_picks_with_text(conn):
    iid = new_issue(conn, "재는 이슈")
    plain = _answer(conn, iid, "좁게 하되 폰은 빼자", sec=10)
    assert said.MISMATCH not in _block(conn, iid) and f"- dec-{plain} " in _block(conn, iid)
    for n, sec in enumerate((20, 30)):
        _answer(conn, iid, "1) 좁게 — 한 화면에 더 선다 · 폰은 빼자", opt=1, sec=sec, title=f"간격 {n}")
    got = _block(conn, iid)
    lines = got.strip("\n").split("\n")
    assert got.count(said.MISMATCH) == 1 and lines[-2] == said.MISMATCH and "issue-said" in lines[-1]


def _fragment(conn):
    cid = new_issue(conn, "조정 이슈")
    tracker.add_issue_tag(conn, cid, "조정")
    return tracker.create(conn, "조각", size="S", parent_id=cid)


@pytest.mark.parametrize("mode", ["do", "design", "probe", "fragment"])
def test_launch_prompt_carries_the_block(conn, mode):
    iid = _fragment(conn) if mode == "fragment" else new_issue(conn, "재는 이슈")
    run = lambda: issues.session_prompt(tracker.get(conn, iid), "do" if mode == "fragment" else mode)  # noqa: E731
    before = run()
    assert HEAD not in before
    _chat(conn, iid)
    block = _block(conn, iid)
    got = run()
    assert block and got.count(block) == 1 and got.replace(block, "") == before


def test_launch_prompt_survives_a_broken_read(conn, monkeypatch):
    import sqlite3
    iid = new_issue(conn, "재는 이슈")
    _chat(conn, iid)

    def boom(c, i):
        raise sqlite3.OperationalError("잠겼다")
    monkeypatch.setattr(said, "prompt_block", boom)
    assert HEAD not in issues.session_prompt(tracker.get(conn, iid))


@pytest.mark.parametrize("build", [
    lambda conn, iid: secretary.build_prompt(conn, tracker.get(conn, iid), gen=1),
    lambda conn, iid: tempsec.build_prompt(conn, tracker.get(conn, iid)),
], ids=["secretary", "temp"])
def test_secretary_prompts_carry_the_block_too(conn, build):
    """조수와 임시 조수는 자기 발사문을 쓴다 — 여기 빠지면 교체된 조수가 앞 세대가 못 남긴 말을 모른다."""
    iid = new_issue(conn, "재는 이슈")
    before = build(conn, iid)
    _chat(conn, iid)
    block = _block(conn, iid)
    got = build(conn, iid)
    assert block and got == before + block


# ── 규칙 문장 ─────────────────────────────────────────────────────────────────

def test_team_rules_section_nine_has_the_sentence():
    section = _doc("claude-plugin", "rules", "team-rules.md").split("## 9. ")[1].split("\n## ")[0]
    assert RULE in section


def test_other_guides_carry_the_same_meaning():
    assert "`issue-said` 로 처리를 남긴다" in issues._SRC_MID_BLOCK
    secretary = _doc("prompts", "secretary.md")
    assert "`{wd_bin}/issue-said " in secretary and "--src-mid" in secretary
    skill = _doc("claude-plugin", "skills", "session-report", "SKILL.md")
    assert "issue-said" in skill.split("**요청 항목표 ")[1].split("\n### ")[0]


def test_relaying_a_persons_word_carries_its_number():
    """번호 없이 옮기면 받은 이슈의 목록에 그 말이 안 서고 옮긴 쪽 것도 저절로 안 적힌다."""
    relays = []
    for root in ("prompts", "claude-plugin"):
        for d, _dirs, names in os.walk(os.path.join(ROOT, root)):
            for name in names:
                if name.endswith(".md"):
                    text = _doc(os.path.relpath(os.path.join(d, name), ROOT))
                    relays += [ln for ln in text.splitlines() if "issue-log" in ln and "<전한 말>" in ln]
    assert relays and all("--src-mid <그 대화 번호>" in ln for ln in relays)
    support = [ln for ln in _doc("prompts", "secretary.md").splitlines() if "그 세션에 말을 전한다" in ln]
    assert support and "--src-mid" in support[0]

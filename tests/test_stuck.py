"""이슈 #20698 — 막혀 쉬는 세션이 무엇을 기다리나: 물음 문장(`lib/asktext.py` 의 `wanted`)과 다른 세션 기다림(`stuck.py`).
물음 글은 폰에 간 막힘 알림 13건과 그 뒤 막혀 끝난 턴의 말투를 옮겨 적은 것이다."""
import json
import os

import pytest

import machinewait
import stuck

wanted = stuck.asktext.wanted
PEER = "#20682 6회 뒤로 한 번은 맨 위에 뜬 것을 닫거나"
SOCK = "/run/user/1000/cc-socks/270830.sock"
REG = [{"name": PEER, "sock": SOCK}]
T0 = stuck.transcript._epoch("2026-12-24T03:41:00Z")


def _ts(sec):
    return f"2026-12-24T03:{41 + sec // 60:02d}:{sec % 60:02d}.000Z"


def _say(text, sec=50):
    return {"type": "assistant", "timestamp": _ts(sec), "message": {"content": [{"type": "text", "text": text}]}}


def _send(to=PEER, sec=40, **result):
    res = {"success": True, "msg_id": "m-1", **result}
    return [{"type": "assistant", "timestamp": _ts(sec), "message": {"content": [
                {"type": "tool_use", "id": f"s{sec}", "name": "SendMessage", "input": {"to": to, "message": "써도 되나?"}}]}},
            {"type": "user", "timestamp": _ts(sec), "toolUseResult": {k: v for k, v in res.items() if v is not None},
             "message": {"content": [{"type": "tool_result", "tool_use_id": f"s{sec}", "content": "ok"}]}}]


def _recv(text="아직이다. 끝나면 알리겠다.", sec=47, name=PEER):
    return {"type": "user", "timestamp": _ts(sec), "message": {"content":
            f'Another Claude session sent a message:\n<cross-session-message from="uds:{SOCK}" hop-chain="a" from-name="{name}" '
            f'from-mode="bypass">\n{text}\n</cross-session-message>'}}


WAIT_TEXT = "이 말은 #20682 세션이 보낸 것입니다.\n\n에뮬레이터는 만지지 않고 「써도 된다」는 줄을 기다립니다. 받으면 이어 갑니다."


@pytest.mark.parametrize("text, part", [
    ("재부팅 뒤 `issue-launch 20445`로 다시 띄우면 됩니다.\n\nblocked: 재부팅 대기 — https://c/issues/20445", "issue-launch 20445로 다시 띄우면"),
    ("네, root는 직접 실행해 주셔야 합니다. 급한 위험은 크지 않습니다.", "직접 실행해 주셔야"),
    ("이 세션은 곧 꺼집니다. #2556이 맞는지만 이 창에 답해 주시면 새 세대가 이어서 처리합니다.", "답해 주시면"),
    ("고객 회신을 기다리는 중입니다.\n\n`더 찍어 올 것:` (모두 조회만)\n1. 정책 파일 크기", "더 찍어 올 것: (모두 조회만)"),
    ("답은 아직 안 갔습니다. 팀원 요청의 답은 사람이 화면에서 직접 눌러야 나갑니다.", "직접 눌러야"),
    ("**하실 일**\n1. 메일을 확인하고 보내 주세요.", "하실 일: 1. 메일을 확인하고"),
    ("**이 작업을 새 이슈로 만들까요?** 그동안 시험을 계속합니다.", "이 작업을 새 이슈로 만들까요?"),
    ("정리했다. 나머지도 지울까?", "나머지도 지울까?"), ("다음은 A 와 B 중 어느 쪽?", "어느 쪽?"),
    ("blocked: 다음 회차 수동 발사 대기", "수동 발사 대기"),
    ("팀원 작업이 끝나서 「다시 빌드」라고 하시면 이어서 하겠습니다.", "라고 하시면"),
    ("고르실 것입니다.\n1. 🟢 멈춘다\n2. 🟡 한 번 더 한다", "1. 🟢 멈춘다"),
])
def test_wanted_returns_the_sentence(text, part):
    assert part in wanted(text)


@pytest.mark.parametrize("text", [
    "", "Task 4 구현을 기다립니다.", "2회차 확인을 기다립니다.", WAIT_TEXT,
    "#20682 가 놓아 주기를 기다리고 있습니다. 사람이 할 일은 없습니다.",
    "시안 승인 카드가 뜨면 알려 드리겠습니다.",
    "고칠지는 그 이슈의 결정 카드에서 골라 주세요. 답하시면 관제소가 새 세션을 띄워 이어갑니다.",
    "남는 폴더를 지우려면 아래 명령을 치시면 됩니다.",
    "설계서는 여기서 보시면 됩니다.",
    "> 확인해 주세요\n\n옮긴 글입니다.", "```\n보내 주세요\n```\n기다립니다.",
    "blocked: 관제소 머지 대기(큐 2118 착지 뒤 재발사) — https://c/issues/2294",
])
def test_wanted_is_empty(text):
    assert wanted(text) == ""


def test_say_takes_only_what_follows_the_last_tool_or_message():
    rows = [_say("먼저 답해 주세요.", 1), *_send(sec=2), _say("보냈습니다.", 3)]
    assert stuck.say(rows) == "보냈습니다." and stuck.read(rows).want == ""
    assert stuck.say([*rows, _say("이어서 기다립니다.", 4)]) == "보냈습니다.\n\n이어서 기다립니다."
    assert stuck.say([*rows, _recv(sec=5)]) == ""


def test_read_tells_unread_from_no_question():
    assert stuck.read([]) == stuck.NONE and stuck.read([]).want is None
    assert stuck.read(_send()).want == ""


def test_peer_wait_survives_a_not_yet_answer():
    """문제의 #20679 — 상대가 「아직이다」라고 답한 뒤에도 세션은 그 답을 기다리고 있었다."""
    got = stuck.read([*_send(), _recv(), _say(WAIT_TEXT)])
    assert got.want == "" and got.peer == (PEER, SOCK, T0 + 47)
    w = stuck.peer_wait(got.peer, REG, T0 + 60)
    assert w == ("peer", (20682,)) and machinewait.text(w) == "#20682 세션 기다림"


@pytest.mark.parametrize("to", [PEER, PEER + " [3f2a]", "uds:" + SOCK])
def test_peer_by_name_ref_or_socket(to):
    got = stuck.read([*_send(to), _say("#20682 세션의 답을 기다립니다.")])
    assert stuck.peer_wait(got.peer, REG, T0 + 60) == ("peer", (20682,)) or not got.peer.name and stuck.peer_wait(got.peer, REG, T0 + 60)


def test_peer_needs_all_conditions():
    ask = _say("#20682 의 답을 기다립니다.")
    peer = stuck.read([*_send(), ask]).peer
    assert stuck.peer_wait(peer, REG, T0 + 40 + stuck.PEER_MAX_S) and not stuck.peer_wait(peer, REG, T0 + 41 + stuck.PEER_MAX_S)
    assert stuck.peer_wait(peer, [], T0 + 60) is None and stuck.peer_wait(peer, None, T0 + 60) is None
    assert stuck.peer_wait(None, REG) is None
    for rows in ([*_send(success=False), ask], [*_send(msg_id=None), ask],                 # 닿지 않았다 · subagent 로 보냈다
                 [*_send(), _say("#20682 에 알렸습니다. 답장은 필요 없습니다.")],                # 기다리지 않는다
                 [*_send(), _say("#20682 에 넘겼습니다. 이제 머지를 기다립니다.")],               # 기다리는 것이 다르다
                 [*_send(), _say("구현을 기다립니다.")],                                      # 그 상대를 짚지 않았다
                 [*_send(), _say("#206820 의 답을 기다립니다.")],
                 [*_send(), _say("#20682 의 답을 기다립니다. 그동안 메일을 보내 주세요.")]):       # 사람에게 부탁했다
        assert stuck.read(rows).peer is None


def test_peer_without_an_issue_number():
    got = stuck.read([*_send("조수 관제소"), _say("조수 관제소 세션의 답을 기다립니다.")])
    w = stuck.peer_wait(got.peer, [{"name": "조수 관제소", "sock": ""}], T0 + 60)
    assert w == ("peer", ()) and machinewait.text(w) == "다른 세션 기다림"


def test_issue_a_blocked_line_points_to():
    assert stuck.read([_say("카드에서 골라 주세요.\n\nblocked: 관제소 결정 답 대기 — https://c/issues/2621")])[::2] == ("", 2621)
    assert stuck.read([_say("blocked: 관제소 머지 대기 — https://c/issues/2621")]).issue is None


def test_of_path_reads_once_until_the_file_changes(tmp_path, monkeypatch):
    p = tmp_path / "a.jsonl"
    p.write_text(json.dumps(_say("답해 주세요.")) + "\n", encoding="utf-8")
    n = []
    real = stuck.transcript.tail_rows
    monkeypatch.setattr(stuck.transcript, "tail_rows", lambda path: n.append(path) or real(path))
    assert stuck.of_path(str(p)).want == stuck.of_path(str(p)).want == "답해 주세요." and len(n) == 1
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(_say("다 끝났습니다.")) + "\n")
    os.utime(p, ns=(1, 1))
    assert stuck.of_path(str(p)).want == "답해 주세요." and len(n) == 2
    assert stuck.of_path("") == stuck.of_path(str(tmp_path / "없음")) == stuck.NONE


@pytest.mark.parametrize("text, part", [
    ("어느 안으로 갈지 확인 부탁드립니다.", "부탁드립니다"), ("커밋까지 했습니다. 사용자의 승인을 기다립니다.", "승인을 기다립니다"),
    ("1안과 2안 가운데 고르시면 진행하겠습니다.", "고르시면"), ("사용자 확인이 필요합니다.", "필요합니다"),
    ("blocked: 운영 DB 삭제 승인 필요", "승인 필요"), ("Let me know which option you prefer.", "which option"),
    ("이대로 진행해도 될까요 (기본값: 예)", "될까요"), ("진행할까요…", "진행할까요")])
def test_wanted_hears_soft_requests(text, part):
    assert part in wanted(text)


@pytest.mark.parametrize("text", [
    "다섯 건을 승인했고 두 건은 사람 몫으로 넘겼습니다.", "사람 몫 이슈는 닫히지 않습니다.", "배포는 사람이 할 일이 아닙니다.",
    "리포트에서 확인하시면 됩니다.", "필요하면 언제든 말씀해 주세요.", "이제 받는 사람 점검 결과를 기다립니다."])
def test_wanted_skips_reports_and_courtesy(text):
    assert wanted(text) == ""


def _turn(text, sec, kind="human", tools=(), n=[0]):
    n[0] += 1
    head = {"type": "user", "uuid": f"u{n[0]}", "turnPromptId": f"p{n[0]}", "timestamp": _ts(sec), "message": {"content": "깨운 글"}}
    if kind != "human":
        head["origin"] = {"kind": kind}
    calls = [{"type": "assistant", "timestamp": _ts(sec), "message": {"content": [{"type": "tool_use", "id": f"t{n[0]}", "name": "Bash", "input": {"command": c}}]}}
             for c in tools]
    return [head, *calls, _say(text, sec), {"type": "system", "subtype": "turn_duration", "uuid": f"e{n[0]}", "timestamp": _ts(sec), "durationMs": 1}]


def test_waiting_for_a_person_does_not_hide_behind_a_session_named_elsewhere():
    """옆 세션과 말을 나눴어도 기다리는 것이 사람의 답이면 사람 차례다."""
    for text in ("#20682 세션이 lg 를 비웠습니다. 지금은 사용자의 승인을 기다립니다.",
                 "#20682 세션이 끝났다고 했습니다. 시험은 모두 초록입니다. 커밋했습니다. 답을 기다립니다."):
        got = stuck.read([_recv(), _say(text)])
        assert got.peer is None and "기다립니다" in got.want, text


def test_question_of_an_earlier_turn_stands_until_a_person_speaks():
    ask, after = "행 3만 건을 지울까요?", "#20682 세션의 알림을 확인했습니다. 받으면 이어 갑니다."
    for kind in ("task-notification", "peer"):
        got = stuck.read([*_turn(ask, 5), *_turn("알림을 확인했습니다.", 20, kind=kind), *_turn(after, 30, kind=kind)])
        assert got.want == ask and got.peer is None, kind
    assert stuck.read([*_turn(ask, 5), *_turn("지웠습니다.", 20)]).want == ""                                    # 사람이 답했다
    assert stuck.read([*_turn(ask, 5, tools=("issue-ask 7 --short x",)), *_turn("정리했습니다.", 20, kind="peer")]).want == ""   # 카드가 답할 자리다
    assert stuck.read([*_turn(ask, 5), *_turn("지금 하실 일은 없습니다.", 20, kind="peer")]).want == ""

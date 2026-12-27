"""조정자 호출(이슈 #841 spec 6절·9.4)."""
import importlib.machinery
import importlib.util
import os
import re
import shlex

import pytest

import coord
import ledger
import peersock
import prompt_pieces
import sessguard
import sessionchat
import tracker
from helpers import age_coord_slot, write_session

SID_C = "cccccccc-1111-4222-8333-944455556666"
SID_D = "dddddddd-1111-4222-8333-944455556666"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


@pytest.fixture
def world(conn, monkeypatch, tmp_path):
    """조정 이슈 둘, 칸에 오래전에 뜬 1세대 조정자 cccccccc. alive 로 산 것을 정한다."""
    alive = {}
    monkeypatch.setattr(sessguard, "proc_start", alive.get)
    a = tracker.create(conn, "큰 일 A", size="L", tags="조정")
    b = tracker.create(conn, "큰 일 B", size="L", tags="조정")
    tracker.coord_slot_set(conn, SID_C, "cccccccc", 1)
    age_coord_slot(conn)
    tracker.add_session(conn, a, "coord1", SID_C, "cccccccc")
    posts, wakes, runs = [], [], []
    fakes = dict(
        post=lambda sock, text: posts.append((sock, text)),
        resume=lambda sid, prompt, cwd: wakes.append((sid, prompt)) or (True, "woke"),
        run=lambda prompt, seq, **kw: runs.append((prompt, seq, kw)) or
        ("coordlbl", 0, "backgrounded · dddddddd · x"),
        agents_all=lambda: [{"id": "cccccccc", "sid": SID_C, "cwd": str(tmp_path)}])
    return dict(a=a, b=b, alive=alive, posts=posts, wakes=wakes, runs=runs, fakes=fakes,
                tmp=tmp_path)


def test_live_coordinator_gets_a_post_and_is_attached(conn, world):
    write_session(sessguard.root(), SID_C, pid=21, status="busy", sock="/run/c.sock")
    world["alive"][21] = "100"
    ok, line = coord.call(conn, world["b"], who="결정 재개", **world["fakes"])
    assert ok and line.startswith("launched · cccccccc") and "글" in line
    sock, text = world["posts"][0]
    assert sock == "/run/c.sock" and "사용자 말 아님" in text and f"#{world['b']}" in text
    assert any(s["bg_id"] == "cccccccc" for s in tracker.sessions_for(conn, world["b"]))
    assert world["runs"] == [] and world["wakes"] == []


def test_human_text_is_wrapped_as_the_users_words(conn, world):
    write_session(sessguard.root(), SID_C, pid=21, sock="/run/c.sock")
    world["alive"][21] = "100"
    coord.call(conn, world["a"], who="사람", text="B 부터 해 줘", **world["fakes"])
    text = world["posts"][0][1]
    assert "사용자가 보냄" in text and "B 부터 해 줘" in text


def test_stopped_coordinator_is_woken(conn, world):
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert ok and "깨움" in line and world["wakes"][0][0] == SID_C


def test_gone_coordinator_is_replaced_by_the_next_generation(conn, world):
    world["fakes"]["agents_all"] = lambda: []
    ev = tracker.coord_event_add(conn, world["a"], 999, "close", "완료 — x")
    ok, line = coord.call(conn, world["a"], who="사람", model="opus", effort="high",
                          **world["fakes"])
    assert ok and line.startswith("launched · dddddddd") and "새로 띄움" in line
    prompt, seq, kw = world["runs"][0]
    assert seq == "coord2" and kw["model"] == "opus" and kw["effort"] == "high"
    assert kw["skip_perms"] is True and kw["display"] == "2세대 이슈 조정 세션"
    assert "너는 이슈 조정자를 맡은 2세대 이슈 조정 세션이다" in prompt and "관제소의 이슈 조정자" in prompt
    assert f"#{world['a']} 큰 일 A" in prompt and f"#{world['b']} 큰 일 B" in prompt
    assert "하위 이슈 #999 닫힘" in prompt                      # 못 받은 사건이 발사문에 실린다
    slot = tracker.coord_slot(conn)
    assert (slot["bg_id"], slot["gen"]) == ("dddddddd", 2)
    for iid in (world["a"], world["b"]):                   # 열린 조정 이슈 전부에 붙는다
        assert any(s["bg_id"] == "dddddddd" for s in tracker.sessions_for(conn, iid))
    assert tracker.coord_events_pending(conn) == [] and ev


def test_empty_slot_launches_the_first_generation(conn, world):
    conn.execute("DELETE FROM coord_slot")
    conn.commit()
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert ok and world["runs"][0][1] == "coord1"


def test_without_an_injected_launcher_dispatch_launches_with_permissions(
        conn, world, _isolate_dispatch_run_claude):
    """`run` 을 안 주면 `dispatch.run_claude` 를 직접 부른다(conftest 스텁이 받는다) — 무인
    발사라 권한을 리터럴로 말한다."""
    fakes = dict(world["fakes"], agents_all=lambda: [])
    del fakes["run"]
    ok, line = coord.call(conn, world["a"], who="사람", **fakes)
    assert ok and line.startswith("launched · deadbeef")
    (args, kw), = _isolate_dispatch_run_claude
    assert args[1] == "coord2" and kw["skip_perms"] is True and kw["once"] is False
    assert kw["display"] == "2세대 이슈 조정 세션" and tracker.coord_slot(conn)["bg_id"] == "deadbeef"


def test_launch_failure_keeps_the_slot(conn, world):
    world["fakes"]["agents_all"] = lambda: []
    world["fakes"]["run"] = lambda prompt, seq, **kw: ("x", 1, "boom")
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert not ok and line.startswith("launch-failed")
    assert tracker.coord_slot(conn)["bg_id"] == "cccccccc"


def test_unreachable_registry_refuses(conn, world, monkeypatch, tmp_path):
    monkeypatch.setenv("WATCHDOG_CLAUDE_SESSIONS", os.path.join(__file__, "registry"))  # 폴더 아님 = 못 읽음(없음은 빈 목록, #20089)
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert not ok and line.startswith("launch-blocked") and world["runs"] == []


def test_not_a_coord_issue(conn, world):
    plain = tracker.create(conn, "일반", size="S")
    assert coord.call(conn, plain, who="사람", **world["fakes"])[0] is False


def test_only_the_current_coordinator_may_be_woken_or_posted(conn, world):
    tracker.attach_session(conn, world["a"], "dddddddd", {"sid": SID_D}, origin="attach")
    why = coord.check_wake(conn, "dddddddd", resume=False)
    assert "현재 이슈 조정 세션은 1세대 cccccccc" in why
    assert coord.check_wake(conn, "cccccccc", resume=True) == ""
    tracker.lease_add(conn, world["a"], "coord", "cccccccc", "eeeeeeee")
    assert "인계 중" in coord.check_wake(conn, "cccccccc", resume=True)
    assert coord.check_wake(conn, "cccccccc", resume=False) == ""     # 글 넣기는 된다


def test_parent_coord(conn, world):
    kid = tracker.create(conn, "하위 이슈", size="S", parent_id=world["a"])
    plain = tracker.create(conn, "일반 후속", size="S", parent_id=kid)
    assert coord.parent_coord(conn, kid) == world["a"]
    assert coord.parent_coord(conn, plain) is None and coord.parent_coord(conn, world["a"]) is None


# ── 방금 띄운 조정자(태스크 리뷰 Important 1) ────────────────────────────────
# `run_claude` 는 `backgrounded` 가 찍히면 돌아오고, 레지스트리 파일은 그 뒤에 생긴다. 그 사이의
# 호출이 갓 뜬 조정자를 멈춤(→ 시작 중인 세션에 --resume, #746 사본)이나 사라짐(→ 둘째 조정자)으로
# 읽으면 안 된다.

def _relaunch(conn, world):
    """1세대가 사라져 2세대 dddddddd 를 막 띄운 뒤 — 칸의 since 는 지금, 레지스트리는 비었고,
    띄울 때 sid 를 몰랐다."""
    world["fakes"]["agents_all"] = lambda: []
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert ok and line.startswith("launched · dddddddd")
    slot = tracker.coord_slot(conn)
    assert (slot["gen"], slot["sid"]) == (2, "")
    return slot


def test_a_coordinator_launched_a_moment_ago_is_neither_woken_nor_replaced(conn, world):
    since = _relaunch(conn, world)["since"]
    row = {"id": "dddddddd", "sid": SID_D, "cwd": str(world["tmp"])}
    for listed in ([row], []):              # agents --all 에 벌써 보이든(멈춤) 아직 없든(사라짐)
        world["fakes"]["agents_all"] = lambda listed=listed: listed
        ok, line = coord.call(conn, world["b"], who="결정 재개", **world["fakes"])
        assert (ok, line) == (False, "launch-blocked: 2세대 이슈 조정 세션 dddddddd 를 방금 띄웠다 — "
                                     "아직 레지스트리에 없다")
    assert world["wakes"] == [] and len(world["runs"]) == 1
    slot = tracker.coord_slot(conn)
    # agents --all 이 보여 준 sid 를 채우되, 띄운 시각은 그대로 둔다(유예가 다시 시작되면 안 된다)
    assert (slot["bg_id"], slot["sid"], slot["since"]) == ("dddddddd", SID_D, since)


def test_after_the_grace_a_silent_coordinator_is_woken_as_before(conn, world):
    _relaunch(conn, world)
    age_coord_slot(conn)
    world["fakes"]["agents_all"] = lambda: [{"id": "dddddddd", "sid": SID_D,
                                             "cwd": str(world["tmp"])}]
    ok, line = coord.call(conn, world["b"], who="사람", **world["fakes"])
    assert (ok, line) == (True, "launched · dddddddd (2세대 이슈 조정 세션 — 깨움)")
    assert world["wakes"][0][0] == SID_D and len(world["runs"]) == 1


def test_after_the_grace_a_vanished_coordinator_is_replaced_as_before(conn, world):
    _relaunch(conn, world)
    age_coord_slot(conn)
    ok, line = coord.call(conn, world["b"], who="사람", **world["fakes"])    # --all 에도 없다
    assert ok and "새로 띄움" in line and world["runs"][1][1] == "coord3"
    assert tracker.coord_slot(conn)["gen"] == 3


def test_a_coordinator_that_registers_inside_the_grace_gets_the_post(conn, world):
    _relaunch(conn, world)
    write_session(sessguard.root(), SID_D, pid=22, sock="/run/d.sock")
    world["alive"][22] = "100"
    ok, line = coord.call(conn, world["b"], who="결정 재개", **world["fakes"])
    assert (ok, line) == (True, "launched · dddddddd (2세대 이슈 조정 세션 — 글)")
    assert world["posts"][-1][0] == "/run/d.sock" and world["wakes"] == []
    assert tracker.coord_slot(conn)["sid"] == SID_D          # 띄울 때 몰랐던 sid 를 채운다


# ── 실패는 예외가 아니라 줄이다(태스크 리뷰 Important 2) ──────────────────────

@pytest.mark.parametrize("broken", ["prompt", "defaults"])
def test_an_unbuildable_prompt_is_a_failed_launch_not_an_exception(conn, world, monkeypatch,
                                                                   tmp_path, broken):
    """지시문을 못 읽으면(배포의 rm·cp 사이 등) 예외가 아니라 실패 줄이다 — 자동 호출자는 줄만
    본다. 띄우기 전이므로 칸도 못 받은 사건도 그대로다."""
    if broken == "prompt":
        monkeypatch.setattr(coord, "PROMPT_PATH", str(tmp_path / "없음" / "coordinator.md"))
    else:
        def locked(conn, group=None):
            raise RuntimeError("database is locked")
        monkeypatch.setattr(coord.defaults, "load", locked)
    world["fakes"]["agents_all"] = lambda: []
    ev = tracker.coord_event_add(conn, world["a"], 999, "close", "완료 — x")
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert not ok and line.startswith("launch-failed: 이슈 조정 세션 발사문을 못 지었다 — ")
    assert world["runs"] == [] and tracker.coord_slot(conn)["bg_id"] == "cccccccc"
    assert [e["id"] for e in tracker.coord_events_pending(conn)] == [ev]


def test_a_launch_that_raises_names_the_error_and_keeps_the_slot(conn, world):
    """메시지가 빈 예외도 무엇이 났는지 말한다 — 예외 객체는 늘 참이라 `e or 이름` 은 이름으로
    안 떨어진다."""
    def timeout(prompt, seq, **kw):
        raise TimeoutError()
    fakes = dict(world["fakes"], agents_all=lambda: [], run=timeout)
    ok, line = coord.call(conn, world["a"], who="사람", **fakes)
    assert not ok and line.startswith("launch-failed: TimeoutError — ")
    assert tracker.coord_slot(conn)["bg_id"] == "cccccccc"


# ── 두 번 깨우거나 둘째 조정자를 띄우지 않는 받침들(태스크 리뷰 Minor 1) ──────────

def test_a_held_wake_claim_refuses_instead_of_waking_twice(conn, world):
    assert sessionchat._claim_wake(SID_C)                  # 다른 요청이 그 조정자를 깨우는 중
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert (ok, line) == (False, f"launch-blocked: {sessionchat.WAKING_BUSY}")
    assert world["wakes"] == [] and world["runs"] == []


@pytest.mark.parametrize("kind", [coord.dispatch.Turn, coord.dispatch.Shut])
def test_a_wake_that_gave_its_turn_away_is_asked_again(conn, world, kind):
    fakes = {**world["fakes"], "resume": lambda *a, **k: kind((False, "같은 이슈를 먼저 띄우는 일이 있다"))}
    ok, line = coord.call(conn, world["a"], who="사람", **fakes)
    assert not ok and line.startswith("launch-blocked: ") and "먼저 띄우는 일이 있다" in line
    assert world["runs"] == [] and not sessionchat.waking(SID_C)


def test_a_successful_wake_keeps_the_claim_for_the_grace(conn, world):
    assert coord.call(conn, world["a"], who="사람", **world["fakes"])[0]
    assert sessionchat.waking(SID_C)                       # 막 깨운 세션은 유예 동안 다시 안 깨운다
    ok, line = coord.call(conn, world["b"], who="사람", **world["fakes"])
    assert (ok, line) == (False, f"launch-blocked: {sessionchat.WAKING_BUSY}")
    assert len(world["wakes"]) == 1 and world["runs"] == []


@pytest.mark.parametrize("fail", ["refused", "raised"])
def test_a_failed_wake_releases_the_claim_at_once(conn, world, fail):
    def resume(sid, prompt, cwd):
        if fail == "raised":
            raise TimeoutError("ssh 시간 초과")
        return False, "Workspace not trusted"
    ok, line = coord.call(conn, world["a"], who="사람", **dict(world["fakes"], resume=resume))
    assert not ok and line.startswith("launch-failed: 1세대 이슈 조정 세션 cccccccc 를 못 깨웠다")
    assert not sessionchat.waking(SID_C) and world["runs"] == []
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])   # 곧바로 다시 깨울 수 있다
    assert ok and "깨움" in line


def test_an_unreachable_agents_list_refuses(conn, world):
    def down():
        raise RuntimeError("agents --all 조회 실패(rc=255)")
    ok, line = coord.call(conn, world["a"], who="사람", **dict(world["fakes"], agents_all=down))
    assert not ok and line.startswith("launch-blocked: 이슈 조정 세션 상태를 못 물어봤다") and "rc=255" in line
    assert world["runs"] == [] and world["wakes"] == []


def test_a_dead_socket_fails_without_launching_a_new_generation(conn, world):
    write_session(sessguard.root(), SID_C, pid=21, sock="/run/c.sock")
    world["alive"][21] = "100"

    def refused(sock, text):
        raise peersock.PeerError(f"연결 실패({sock}): Connection refused")
    ok, line = coord.call(conn, world["b"], who="사람", **dict(world["fakes"], post=refused))
    assert not ok and line.startswith("launch-failed: 1세대 이슈 조정 세션 cccccccc 소켓")
    assert world["runs"] == [] and world["wakes"] == []
    assert not any(s["bg_id"] == "cccccccc" for s in tracker.sessions_for(conn, world["b"]))


# ── 문구(태스크 리뷰 Minor 2) ───────────────────────────────────────────────

def test_prompt_stamp_reads_like_the_other_console_times(conn, world):
    prompt = coord.build_prompt(conn, 2)
    assert re.search(r"## 지금 상황\(관제소가 \d{4}-\d\d-\d\d \d\d:\d\d 에 붙임\)", prompt)


def test_with_no_current_coordinator_the_refusal_is_a_sentence(conn, world):
    conn.execute("DELETE FROM coord_slot")
    conn.commit()
    why = coord.check_wake(conn, "cccccccc", resume=True)
    assert f"#{world['a']} 는 조정 이슈다 — 현재 이슈 조정 세션이 없다" in why and "없음 다" not in why


@pytest.mark.parametrize("new, tail", [
    ("eeeeeeee", "새 세대 eeeeeeee 를 부르는 것 말고는 거절한다"),
    ("", "새 세대가 기록되지 않아 모두 거절한다")], ids=["new-gen", "no-new-gen"])
def test_a_call_during_a_handover_waits_for_the_old_generation(conn, world, new, tail):
    tracker.lease_add(conn, world["a"], "coord", "bbbbbbbb", new)
    ok, line = coord.call(conn, world["a"], who="사람", **world["fakes"])
    assert (ok, line) == (False, f"launch-blocked: 인계 중(옛 세대 bbbbbbbb 정지 확인 전) — {tail}")
    assert world["posts"] == world["wakes"] == world["runs"] == []


def test_role_prompt_ledger_example_passes_the_parser():
    """지시문의 원장 예시는 조정자가 그대로 베껴 쓰는 표다 — `issue-ledger` 의 파서가 오류 없이
    읽어야 한다. 의존 칸의 「—」·모델 칸의 「·」 가 다른 글자로 바뀌거나 파서 규칙이 엄격해지면
    (Task 8) 지시문이 거절될 표를 가르치게 된다."""
    with open(coord.PROMPT_PATH, encoding="utf-8") as f:
        text = prompt_pieces.fill_machine(prompt_pieces.fill(f.read()))   # 조정자가 받는 꼴(실행기가 채운다)
    m = re.search(r"^## 원장 형식\n.*?^```\n(.*?)^```$", text, re.M | re.S)
    assert m, "「원장 형식」 절에 표 예시 블록이 있어야 한다"
    rows, errs = ledger.parse(m.group(1))
    assert errs == [] and len(rows) >= 2


def _load_bin(name):
    """`bin/` 의 확장자 없는 CLI 를 모듈로 싣는다(test_coord_chain 의 `_load_cli` 와 같은 관용구)."""
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", name)
    loader = importlib.machinery.SourceFileLoader(name.replace("-", "_") + "_cli", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


def test_role_prompt_records_a_decision_answered_in_chat():
    """사람이 결정에 대화로 답하면 조정자가 그 결정을 대리기록으로 닫아야 한다. 열어 두면 같은 조정 이슈의
    다음 결정에 결정함에서 답해도 `batch.resume_on_decision` 이 「남은 결정 N건」으로 멈춰 조정자가 안
    불린다(#841 라이브 검증 2단계). 지시문 「깨어나면」이 가르치는 두 명령 줄을 그대로 CLI 파서에 넣어,
    플래그 이름이나 인자 모양이 갈리면 걸린다. `--via-session` 이 빠지면 사람이 화면에서 누른 답으로
    기록되니 그 플래그가 값과 함께 읽혀야 한다."""
    with open(coord.PROMPT_PATH, encoding="utf-8") as f:
        text = prompt_pieces.fill_machine(prompt_pieces.fill(f.read()))   # 조정자가 받는 꼴(실행기가 채운다)
    m = re.search(r"^## 깨어나면\n(.*?)^## ", text, re.M | re.S)
    assert m, "「깨어나면」 절이 있어야 한다"
    # 조각의 결정을 대리기록하지 않는 까닭 — 대리기록은 그 조각 세션을 깨우지 않고, 마지막 결정이면 대기 표식도 떼어
    # 결정 대기로도 안 보이게 한다(`batch.resume_on_decision`)
    assert "깨어나지 않고, 마지막 결정이면 표식도 떨어져 결정 대기로도 안 보인다" in m.group(1)
    argv = {}
    for name in ("issue-decisions", "issue-answer"):
        hits = [ln for ln in m.group(1).splitlines() if f"/bin/{name} " in ln]
        assert len(hits) == 1, f"「깨어나면」에 {name} 명령 줄이 하나 있어야 한다"
        argv[name] = shlex.split(hits[0].strip().strip("`"))[1:]
    fill = {"<N>": "841", "<addr>": "841.1", "<선택지번호>": "1", "<사용자 원문>": "1."}
    assert _load_bin("issue-decisions").parse_args(
        [fill.get(a, a) for a in argv["issue-decisions"]]) == (True, 841, "")
    args = _load_bin("issue-answer").parse_args([fill.get(a, a) for a in argv["issue-answer"]])
    assert (args.err, args.addr, args.value, args.via_session) == ("", "841.1", "1", "1.")


def test_deploy_ships_the_role_prompt():
    """운영 콘솔은 배포 사본에서 지시문을 읽는다(`coord.PROMPT_PATH`) — 배포가 `prompts/` 를
    안 옮기면 조정자를 못 띄운다. docs/ 와 같은 드리프트 검사·통째 복사를 잰다(셸이라 본문을
    읽는다 — test_web_assets 의 배포 그물과 같은 방식). 주석 줄은 뺀다."""
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rel = os.path.relpath(os.path.dirname(coord.PROMPT_PATH), here)
    assert rel == "prompts", "지시문 폴더가 옮겨졌으면 배포 블록도 같이 고쳐라"
    with open(os.path.join(here, "bin", "deploy-console"), encoding="utf-8") as f:
        src = "\n".join(line for line in f.read().splitlines()
                        if not line.lstrip().startswith("#"))
    drift = f'diff -rq {rel} "$DST/{rel}"'
    assert drift in src, "prompts/ 드리프트 검사가 없다 — 지시문만 고친 머지가 「변경 없음」으로 끝난다"
    i = src.index(drift)
    block = src[i:src.index("\nfi", i)]
    assert f'echo "갱신: {rel}/"' in block and "changed=1" in block
    assert src.index("changed=0") < i < src.index('if [ "$changed" -eq 0 ]')
    copy = f'rm -rf "$DST/{rel}" && cp -r -- {rel} "$DST/{rel}"'
    assert copy in src, "prompts/ 를 배포 사본으로 옮기지 않는다"
    j = src.index(copy)
    assert src.index('[ -n "$DST" ] ||') < j < src.index("systemctl --user restart")

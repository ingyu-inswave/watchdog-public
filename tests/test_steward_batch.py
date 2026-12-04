"""#914 Task 9 — 배치 잡 issue-steward: 카탈로그·게이트·발사 후 훅·역할 지시문."""
import inspect
import json
import os
import re
import subprocess
import time

import pytest

import batch
import issues
import steward
import tracker
from helpers import new_issue, open_round


@pytest.fixture(autouse=True)
def _clean_src():
    """스레드 출처는 프로세스에 남는다 — 테스트 사이에 새지 않게 앞뒤로 지운다."""
    tracker.clear_src()
    yield
    tracker.clear_src()


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _job():
    """`_launch` 가 읽는 최소 잡 행 — 카탈로그 키가 게이트·훅을 고른다."""
    return {"id": 1, "key": steward.JOB_KEY, "catalog_key": steward.JOB_KEY}


SCHED = {"id": 1, "dow": "0,1,2,3,4", "at": "09:00"}


# ── 카탈로그 ──────────────────────────────────────────────────────────────

def test_the_steward_job_is_a_weekday_session_with_gate_and_lease():
    assert steward.JOB_KEY in batch.CATALOG      # 모듈 상수와 카탈로그 리터럴을 묶는다
    item = batch.CATALOG["issue-steward"]
    assert item["action"] == "session" and item["name"] == "이슈 정리"
    assert item["seed"] == [("0,1,2,3,4", "09:00"), ("0,1,2,3,4", "13:00"),
                            ("0,1,2,3,4", "17:00")]
    assert item["gate"] == "steward_has_work"
    assert batch.GATES["steward_has_work"] is batch.steward_has_work
    assert item["after_launch"] == "steward_open_lease"
    assert batch.AFTER_LAUNCH["steward_open_lease"] is batch.steward_open_lease
    payload = item["payload"]
    assert payload is batch._STEWARD_PAYLOAD
    for needle in ("{wd_dir}/prompts/steward.md", "{wd_bin}/steward",
                   "steward sheet", "steward done"):
        assert needle in payload, needle


def test_steward_payload_uses_placeholders():
    """정리자 발사문은 관제소 경로를 글자로 적지 않는다(이슈 #1052) — 역할 지시문은 `{wd_dir}`(배포 사본 자리, 없으면
    관제소 디렉터리), 명령은 `{wd_bin}` 이고 실행기가 실행 직전 `prompt_pieces.fill_machine` 으로 채운다(이슈 #1153)."""
    import config
    import prompt_pieces
    from test_personal_literals import RULES
    raw = batch._STEWARD_PAYLOAD
    assert not RULES["self_loc"].search(raw) and not RULES["deploy_loc"].search(raw)
    filled = prompt_pieces.fill_machine(prompt_pieces.fill(raw))
    assert f"`{config.DEPLOY_DIR or config.WD_DIR}/prompts/steward.md`" in filled
    assert f"`{config.CLI_BIN}/steward`" in filled
    assert "{wd_" not in filled


def test_the_gate_and_hook_have_the_batch_signatures():
    assert "manual" in inspect.signature(batch.steward_has_work).parameters
    assert "note" in inspect.signature(batch.steward_open_lease).parameters


def test_the_payload_does_not_restate_a_refusal_rule_the_role_prompt_refines():
    """발사문은 역할 지시문보다 먼저 읽힌다. 거절을 전부 human 으로 보내라고 쓰면 지시문 「종료 코드」 1 항목의 사유별
    처리(회차를 멈춘다·그 이슈를 그대로 둔다·그 밖의 거절만 human)와 부딪친다. 그래서 발사문은 거절을 우회하지
    않는다는 것과 사유별 처리가 지시문 「종료 코드」 절에 있다는 것만 말한다."""
    payload = batch._STEWARD_PAYLOAD
    assert "거절을 받아도 우회하지 않는다" in payload
    assert "지시문의 「종료 코드」 절" in payload
    assert "## 종료 코드\n" in _prompt()                    # 가리키는 절이 정말 있다
    assert "거절을 받으면 우회하지 말고" not in payload       # 옛 「거절은 전부 human」 문장
    assert "human" not in payload                           # 거절 규칙을 발사문이 다시 적지 않는다


# ── 게이트·발사 후 훅 ─────────────────────────────────────────────────────

def test_the_gate_folds_without_candidates_and_on_an_open_lease(conn):
    assert batch.steward_has_work(manual=True) == (False, "볼 이슈 0건")
    new_issue(conn, "a")
    assert batch.steward_has_work() == (True, "볼 이슈 1건")
    open_round(conn, _now())
    assert batch.steward_has_work(manual=True) == (False, "앞 회차 실행권이 아직 열려 있다")


def test_the_after_launch_hook_opens_the_lease_and_keeps_the_note(conn):
    ok, line = batch.steward_open_lease(note="ssh-timeout(확인필요)")
    assert ok and line.endswith("(ssh-timeout(확인필요))")
    assert steward.lease_state(conn)["open"] is True


def test_the_after_launch_hook_without_a_note_returns_the_bare_line(conn):
    ok, line = batch.steward_open_lease()
    assert ok and line.startswith("실행권 ") and not line.endswith(")")
    assert steward.lease_state(conn)["open"] is True


# ── 배선 — `_launch` 를 지나는 길 ─────────────────────────────────────────

def test_a_manual_run_folds_on_an_open_lease_and_never_launches(conn, monkeypatch):
    """스펙 4.1 — 게이트는 수동 「지금 실행」에도 걸린다. 열린 실행권 위에 회차를 겹쳐 띄우지 않는다."""
    calls = []
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: calls.append(1) or ("lbl", 0, "bg_abc123"))
    new_issue(conn, "a")
    open_round(conn, _now())
    ok, detail, consume = batch._launch(_job(), SCHED, manual=True)
    assert ok is None and consume is True
    assert detail.startswith(batch._GATE_PREFIX) and "앞 회차 실행권이 아직 열려 있다" in detail
    assert calls == []


def test_a_launch_opens_the_lease_only_when_it_succeeded(conn, monkeypatch):
    new_issue(conn, "a")
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: ("lbl", 1, "boom"))
    ok, _detail, _consume = batch._launch(_job(), SCHED)
    assert ok is False and steward.lease_state(conn)["open"] is False

    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: ("lbl", 0, "bg_abc123"))
    ok, _detail, _consume = batch._launch(_job(), SCHED)
    assert ok is True and steward.lease_state(conn)["open"] is True


def test_an_ssh_timeout_still_opens_the_lease(conn, monkeypatch):
    """타임아웃은 세션이 떴을 수도 안 떴을 수도 있다 — 열어 둔다(안 떴으면 2시간 뒤 만료된다)."""
    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("ssh", 20)
    monkeypatch.setattr(batch.dispatch, "run_claude", timeout)
    new_issue(conn, "a")
    ok, detail, consume = batch._launch(_job(), SCHED)
    assert ok is False and consume is True and "타임아웃" in detail
    assert steward.lease_state(conn)["open"] is True


def test_a_gate_that_raises_launches_anyway(conn, monkeypatch):
    """게이트가 예외로 죽으면 기존 규약대로 띄운다(fail-open) — 최악이 빈 회차 하나다."""
    def boom(*a, **k):
        raise RuntimeError("db 잠김")
    monkeypatch.setattr(steward, "has_work", boom)
    monkeypatch.setattr(batch.dispatch, "run_claude",
                        lambda *a, **k: ("lbl", 0, "bg_abc123"))
    ok, _detail, _consume = batch._launch(_job(), SCHED)
    assert ok is True


# ── 역할 지시문 ───────────────────────────────────────────────────────────

def _prompt():
    path = os.path.join(os.path.dirname(os.path.abspath(steward.__file__)),
                        "prompts", "steward.md")
    with open(path, encoding="utf-8") as f:
        return f.read()


def test_the_role_prompt_ships_and_names_every_command():
    text = _prompt()
    for cmd in ("steward sheet", "steward launch", "steward close", "steward merge",
                "steward dep", "steward defer", "steward human", "steward size",
                "steward done", "확신이 없으면 human"):
        assert cmd in text, cmd


def _section(text, heading):
    """`## <heading>` 절 한 덩어리 — 다음 `## ` 머리 앞까지."""
    start = text.index(f"## {heading}\n")
    nxt = text.find("\n## ", start + 1)
    return text[start:nxt if nxt != -1 else len(text)]


def _numbered(section, n):
    """절 안의 `n. ` 번호 항목 하나 — 들여쓴 하위 줄을 품고 다음 번호 항목 앞까지."""
    return re.search(rf"(?ms)^{n}\. .*?(?=^\d+\. |\Z)", section).group(0)


def _exit_bullets():
    """「종료 코드」 절을 최상위 글머리표(`- 종료 코드 N:`)마다 잘라 {"N": 그 항목} 으로 — 들여쓴 하위 줄은
    위 항목에 붙는다. 같은 구절이 다른 항목에 있어도 이 항목을 대신 채워 주지 못하게 하려는 것이다
    (통짜 `in` 은 그걸 못 막는다)."""
    parts = re.split(r"(?m)^- 종료 코드 (\d):", _section(_prompt(), "종료 코드"))
    return dict(zip(parts[1::2], parts[2::2]))


def test_the_role_prompt_says_plainly_what_show_gives(conn):
    """`bin/issue show` 는 필드와 본문만 준다 — 이슈 로그도 부모 번호도 없다(`issues.API_FIELDS`). 지시문이 「본문과
    로그」를 약속하면 세션은 앞 회차의 거절·실패 줄을 읽을 수 있다고 믿고 판단한다. 부모 번호는 sheet 의 「부모 #N」."""
    parent = new_issue(conn, "부모")
    child = new_issue(conn, "자식", parent_id=parent)
    tracker.add_log(conn, child, "[정리자 거절] 승인 — 크기 L")
    code, body = issues.handle_api_show(child)
    assert code == 200
    assert "[정리자 거절]" not in body                       # 로그 줄은 show 에 안 실린다
    assert "parent_id" not in json.loads(body)               # 부모 번호도 안 실린다
    assert f"부모 #{parent}" in steward.sheet_text(steward.sheet(conn))
    step = _numbered(_section(_prompt(), "순서"), 3)
    assert "본문과 로그" not in step
    assert "로그와 부모 번호는 주지 않는다" in step
    assert "「부모 #N」" in step and "steward sheet" in step


def test_the_merge_item_states_the_source_count_and_the_mode_difference(conn):
    """서버는 원본 2~5건만 받고, 새 이슈는 실행 모드에서만 생긴다 — 제안 모드는 원본마다 제안만 남긴다. 지시문의
    병합 항목이 둘 다 서버가 하는 대로 말한다."""
    open_round(conn, _now())                                  # 제안 모드 회차
    only = new_issue(conn, "하나")
    assert "2~5건" in steward.check(conn, "merge", {"ids": str(only), "title": "합침", "why": "근거"})
    a, b, c, d = (new_issue(conn, t) for t in "가나다라")
    code, obj = steward.act(conn, "merge", {"ids": f"{a},{b}", "title": "합침", "why": "근거"})
    assert code == 200 and "new" not in obj                  # 제안 모드 — 새 이슈 없음
    tracker.setting_set(conn, "steward.mode_seen", "run")
    code, obj = steward.act(conn, "merge", {"ids": f"{c},{d}", "title": "합침", "why": "근거"})
    assert code == 200 and "new" in obj                      # 실행 모드 — 새 이슈가 생긴다
    item = _numbered(_section(_prompt(), "고르는 순서"), 3)
    assert "steward merge" in item and "2~5건" in item
    assert "실행 모드에서는" in item and "이어서 승인할 수 있다" in item
    assert "제안 모드에서는 새 이슈가 안 생긴다" in item


def test_the_role_prompt_tells_the_session_what_each_exit_code_means():
    """종료 코드마다 자기 항목이 자기 뜻을 말한다. 3 은 「반영됐을 수도 있다」 — 맹목 재시도는 같은 이슈에 두 번
    효과를 낸다. 1 은 거절이라 행동이 하나도 안 적용됐다. 통짜 문자열 검사로는 다른 항목의 같은 구절이 이 항목을
    대신 채워 준다 — 그래서 항목별로 자른다."""
    bullets = _exit_bullets()
    assert sorted(bullets) == ["0", "1", "2", "3"]
    one, three = bullets["1"], bullets["3"]
    assert "하나도 적용되지 않았" in one
    assert "steward human" in one
    assert "반영됐을 수도" in three and "steward sheet" in three
    assert "맹목적으로 다시 부르지 않는다" in three
    assert "반영됐을 수도" not in one and "하나도 적용되지 않았" not in three


def test_exit_1_keeps_the_refusals_that_cannot_go_to_human_out_of_human(conn):
    """거절을 전부 `human` 으로 보내면 안 되는 사유가 셋이다. 「실행권이 없다」·「이슈 정리 잡이 꺼져 있다」는 `human`·`done`
    까지 모든 행동이 같은 거절을 받으니 회차를 멈추고, 「지금 후보가 아니다」는 그 이슈를 그대로 둔다 — `human` 도 같은
    거절을 받고 다시 부를 때마다 이슈 로그에 거절 줄만 쌓인다. 이름 붙인 사유는 서버(`steward.check`)가 실제로 내는
    글이어야 한다 — 서버 글이 바뀌면 여기가 빨개져 지시문을 같이 고치게 한다."""
    human = {"hint": "me", "why": "근거"}
    iid = new_issue(conn, "가")
    got = {"이슈 정리 잡이 꺼져 있다": steward.check(conn, "human", {"iid": str(iid), **human})}       # 잡 행이 없다
    tracker.batch_job_create(conn, steward.JOB_KEY, steward.JOB_KEY, "이슈 정리")
    got["실행권이 없다"] = steward.check(conn, "done", {})                                          # 회차 밖 — done 도 거절
    steward.open_lease(conn, _now())
    tracker.set_src("web", "판정 칸")
    tracker.update(conn, iid, owner="me")                                                         # 그새 사람이 처리했다
    tracker.clear_src()
    got["지금 후보가 아니다"] = steward.check(conn, "human", {"iid": str(iid), **human})
    for _ in range(30):
        tracker.add_log(conn, iid, f"{steward.HEAD_LAUNCH} 근거 — launched", src=("steward", "launch"))
    got["건에 닿았다"] = steward.check(conn, "launch", {"iid": str(iid), "why": "근거"})
    for phrase, reason in got.items():
        assert reason is not None and phrase in reason, (phrase, reason)
    assert f"#{iid} 는 지금 후보가 아니다" in got["지금 후보가 아니다"]
    assert "하루 상한 30건" in got["건에 닿았다"]

    lines = _exit_bullets()["1"].splitlines()

    def line_of(quoted):
        hit = [ln for ln in lines if quoted in ln]
        assert len(hit) == 1, (quoted, hit)
        return hit[0]

    stop = line_of("「실행권이 없다」")
    assert "「이슈 정리 잡이 꺼져 있다」" in stop
    assert "회차를 멈춘다" in stop and "`human`·`done` 까지 모든 행동이 같은 거절을 받는다" in stop
    assert "다시 부르지 않는다" in stop
    skip = line_of("「#N 는 지금 후보가 아니다」")
    assert "그대로 두고 다음으로 넘어간다" in skip and "`human` 을 부르지 않는다" in skip
    assert "「쓰는 법」" in line_of("「하루 상한 N건에 닿았다」")
    # `human` 으로 넘기라는 말은 그 밖의 거절 한 줄에만 있다 — 위 사유들을 뭉뚱그려 보내지 않는다.
    handover = [ln for ln in lines if "`steward human` 으로 넘긴다" in ln]
    assert len(handover) == 1 and "그 밖의 거절" in handover[0]
    # 「하지 않는 것」 절이 같은 뭉뚱그림(거절은 전부 human)을 되풀이하면 두 절이 서로 어긋난다.
    assert "steward human" not in _section(_prompt(), "하지 않는 것")

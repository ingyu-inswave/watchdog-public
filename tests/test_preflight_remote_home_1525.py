"""이슈 #1525 — 원격 머신의 `~/` 경로를 관제소 머신 홈에서 재 발사를 막지 않는다.

발견 경위: #1390 의 push 뒤 이어발사(고정 풀기)가 2026-11-02 08:10·09:10·11:20 세 번
「[프리플라이트 차단] ~/kbbank-manager/bin/current.war: 경로 없음」으로 막혀 연속 3회 실패로 `wait:push` 가
떨어졌다. 그 파일은 143(사설 IP)의 홈에 있다 — 본문에는 「143 `~/kbbank-manager/bin/current.war`
build.time …」으로 적혀 있었을 뿐이다. `_probe_path` 의 「다른 머신 홈(못 잼)」 분기는 `/home/<사용자>/` 꼴만
탔다.

고른 규칙: `~/` 경로가 든 문단(빈 줄로 끊는다)에 원격 표지(ssh 낱말·`사용자@호스트`·이 머신이 아닌 IPv4/URL
호스트·본문의 원격 IPv4 끝자리나 ssh 대상 이름이 맨 낱말로 선 것)가 있으면 그 경로에 `remote` 표식을 달고,
이 머신에 없을 때 차단 대신 「못 잼」으로 접는다. 이 머신에 있으면 종전처럼 「있음」이다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pytest

import issues
import preflight
import tracker

# #1390 본문의 「실측 사실」 목록 두 줄과 「할 일」 4항 그대로 — 143 은 맨 숫자로만 나오고, 주소는 다른 문단에 있다.
BODY_1390 = (
    "## 실측 사실 (2026-10-31 09:25 KST)\n\n"
    "- 143 `~/kbbank-manager/bin/current.war` build.time 은 `2026-10-30T09:52:28Z`(수정 전)이다.\n"
    "- 143 슬롯 표: 포트 28085, 슬롯 `kbbank-manager`, appId `SiteApp`, contextPath `/kbbank`, 스키마 `KBBANK`.\n\n"
    "## 할 일 (순서대로)\n\n"
    "4. **확인**: 떠 있는 WAR 의 `build-info`(time·SHA)가 새것인지, "
    "`http://192.0.2.143:28085/kbbank/ui/cm/agent/edgesquare_web_sdk.js` md5 가 같은지 본다.\n"
)
# 이슈 #1525 본문이 그 파일을 가리킨 꼴 — 주소가 같은 줄에 있다. tcp 자원이 안 뽑혀(포트·http 없음) 두드리지 않는다.
LINE_1525 = "그 파일은 143(esq@192.0.2.143)에 있다(심링크 → 2.2.2610310029). `~/kbbank-manager/bin/current.war`\n"
MISSING = "~/no-such-dir-1525/x.json"


@pytest.fixture
def conn():
    c = tracker.connect()
    yield c
    c.close()


def _paths(text):
    return {r["path"]: r.get("remote") for r in preflight.extract_resources(text) if r["kind"] == "path"}


# ── 추출: 원격 표지 ───────────────────────────────────────────────────

def test_1390_body_marks_remote_by_bare_machine_number():
    """회귀(#1390 본문 꼴) — 「143」 맨 숫자가 다른 문단의 원격 주소 끝자리라 원격 표식이 붙는다."""
    assert _paths(BODY_1390) == {"~/kbbank-manager/bin/current.war": "143"}


def test_1390_body_is_not_blocked():
    results = preflight.probe([r for r in preflight.extract_resources(BODY_1390) if r["kind"] == "path"])
    assert [r["ok"] for r in results] == [True]
    assert "current.war" not in preflight.summary(results)


@pytest.mark.parametrize("text, marker", [
    (LINE_1525, "esq@192.0.2.143"),
    ("```\nssh esq@192.0.2.143\nls -l ~/kbbank-manager/bin/current.war\n```\n", "ssh"),
    ("143 서버 192.0.2.143 의 `~/kbbank-manager/bin/current.war`", "192.0.2.143"),
    ("http://192.0.2.143:28085/kbbank/ 의 WAR 는 `~/kbbank-manager/bin/current.war`", "192.0.2.143"),
])
def test_remote_markers_in_same_paragraph(text, marker):
    assert _paths(text) == {"~/kbbank-manager/bin/current.war": marker}


def test_ssh_alias_name_marks_other_paragraph():
    body = "접속은 `ssh tower-lg` 로 한다.\n\ntower-lg 의 `~/esq-gate/run.log` 를 본다."
    assert _paths(body)["~/esq-gate/run.log"] == "tower-lg"


# ── 추출: 표지가 아닌 것 ─────────────────────────────────────────────

def test_marker_in_another_paragraph_does_not_leak():
    body = f"ssh esq@192.0.2.143 로 접속해 확인한다.\n\n이 머신의 `{MISSING}` 을 읽는다."
    assert _paths(body) == {MISSING: None}


def test_dot_ssh_path_is_not_ssh_word():
    assert _paths(f"`~/.ssh/config` 를 보고 `{MISSING}` 을 고친다.") == {"~/.ssh/config": None, MISSING: None}


def test_short_last_octet_is_not_a_name():
    """한두 자리 끝자리는 산문 숫자(「3회」)와 겹쳐 이름으로 안 친다."""
    body = f"192.0.2.3:8080 을 본다.\n\n3 회 돌려 `{MISSING}` 을 만든다."
    assert _paths(body) == {MISSING: None}


def test_own_host_and_loopback_are_not_markers(monkeypatch):
    monkeypatch.setattr(preflight, "_own_host", lambda: "192.0.2.8")
    body = (f"관제소 https://192.0.2.8:8097/issues/1 와 http://localhost:8082/esq/ 옆의 `{MISSING}`\n\n"
            "137 이나 1 같은 숫자도 이름이 아니다.")
    assert _paths(body) == {MISSING: None}


def test_home_absolute_path_is_unchanged():
    """`/home/<사용자>/` 꼴은 종전 분기(이 머신에 없는 홈) 몫이라 표식을 달지 않는다."""
    other = "/" + "home" + "/nobody-1525/kbbank-manager/log/a.log"   # 글자로 쓰면 발행 그물(home_abs)에 걸린다
    res = preflight.extract_resources(f"ssh esq@192.0.2.143 의 {other}")
    assert [r for r in res if r["kind"] == "path"] == [
        {"kind": "path", "label": other, "path": other}]


# ── 두드리기 ─────────────────────────────────────────────────────────

def test_local_missing_path_still_fails():
    """대조군 — 원격 표지 없는 없는 경로는 종전대로 막는다."""
    results = preflight.probe(preflight.extract_resources(f"`{MISSING}` 을 읽어 값을 고친다."))
    assert results == [{"label": MISSING, "ok": False, "detail": "경로 없음"}]


def test_remote_path_is_folded_to_cannot_measure():
    results = preflight.probe([{"kind": "path", "label": MISSING, "path": MISSING, "remote": "143"}])
    assert results == [{"label": MISSING, "ok": True, "detail": "원격 머신 경로로 보임(143) — 못 잼"}]


def test_existing_path_stays_present_even_with_remote_marker():
    results = preflight.probe([{"kind": "path", "label": "~/", "path": "~/", "remote": "ssh"}])
    assert results[0]["detail"] == "있음"


# ── 자동 발사: 거짓 차단이 없다 ───────────────────────────────────────

def test_auto_launch_proceeds_on_1525_line(conn, _isolate_dispatch_run_claude):
    """push 재개와 같은 자동 길 — 원격 `~/` 경로만 든 본문이 막히지 않고 뜬다(태그를 잃던 3회 차단의 원인)."""
    iid = tracker.create(conn, "고정 풀기", body=LINE_1525, size="S")
    line = issues._auto_launch(conn, iid, {}, why="push 재개")
    assert line.startswith("launched"), line
    assert not any("[프리플라이트 차단]" in e["text"] for e in tracker.logs(conn, iid))
    assert len(_isolate_dispatch_run_claude) == 1


def test_marker_in_another_list_item_does_not_leak():
    """빈 줄 없는 목록은 한 문단이지만 항목마다 따로 본다(#278 재생: 1항의 `ssh esq-laptop` 이 4항의 잡 경로를 접었다)."""
    body = ("- 게스트 `user@192.0.2.45`, 타워 → `ssh esq-laptop` → 게스트\n"
            f"- 헬퍼: `{MISSING}` 는 잡 디렉터리라 사라질 수 있다\n")
    assert _paths(body) == {MISSING: None}


def test_marker_in_same_list_item_continuation_line():
    body = "1. 143 에 들어가\n   `~/kbbank-manager/bin/current.war` 를 본다\n2. 끝\n\nhttp://192.0.2.143:28085/"
    assert _paths(body) == {"~/kbbank-manager/bin/current.war": "143"}

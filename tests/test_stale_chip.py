"""「값이 낡음」 알림은 빨간 상자가 아니라 한 줄 칩이다(이슈 #2320).

폰 /issues 에서 「세션 목록이 12분 전 값이다」 3줄 빨간 상자가 내 차례 목록 위를 차지했다. 낡음은 실패가 아니라
「아래 값은 그 시점 것이다」라는 단서라, 한 줄 칩(눌러 사유 펼침)으로 선다. 진짜 실패 상자(`ui.alert`)는 그대로다."""
import pathlib
import time

import pytest

import console
import plugin_registry
import sessionlist as sl
import ui


class _FakeInfra:
    def snapshot(self):
        return None


@pytest.fixture
def infra_provider(monkeypatch):
    monkeypatch.setitem(plugin_registry.PROVIDERS, "infra", _FakeInfra())


def test_stale_chip_is_one_line_details_with_reason_folded():
    out = ui.stale_chip("세션 목록 12분 전 값 · 새로고침 중", "목록 갱신이 끝나지 않았다", "그 시점 것이다")
    assert out.startswith('<details class="stalechip"><summary>')
    summary = out.split("<summary>", 1)[1].split("</summary>", 1)[0]
    assert "12분 전 값 · 새로고침 중" in summary
    assert "목록 갱신이 끝나지 않았다" not in summary      # 사유는 접힌 쪽에만
    assert "목록 갱신이 끝나지 않았다" in out and "그 시점 것이다" in out
    assert 'class="alert"' not in out


def test_stale_chip_escapes():
    out = ui.stale_chip("<b>", "<i>", "<u>")
    assert "<b>" not in out and "<i>" not in out and "<u>" not in out


def test_session_list_stale_note_is_chip_and_says_refreshing_or_failed():
    assert sl.stale_note(30, "") == ""                       # 만료 직후 SWR 은 조용히
    chip = sl.stale_note(720, "")
    assert 'class="stalechip"' in chip and 'class="alert"' not in chip
    assert "세션 목록 12분 전 값 · 새로고침 중" in chip
    err = sl.stale_note(4000, "TimeoutError")
    assert "세션 목록 1시간 전 값 · 갱신 실패" in err and "TimeoutError" in err
    # 낡음은 값이 있는 상태다 — 지금·위임 화면이 행을 그대로 그린다
    assert sl.list_state(chip) == "ok" and sl.list_state(err) == "ok"


def test_only_the_list_the_statusbar_reads_is_marked(monkeypatch):
    """상태 표시줄(#20109)이 나이를 말하는 목록은 `sl-list-0` 하나다 — 그 목록을 빌려 쓰는 화면(`wait=False`)의 칩만 칸에서 감춘다.
    세션 목록 화면(`wait=True`)과 14일 목록(`sl-list-1`)의 칩은 표시줄이 말하지 않으니 남는다."""
    monkeypatch.setattr(sl.cache, "cached", lambda *a, **k: (([], [], 0), 1440, "", False))
    monkeypatch.setattr(sl.cache, "cached_nowait", lambda *a, **k: (([], [], 0), 1440, "", False))
    chip = {(more, wait): sl._assembled_base(more, None, wait=wait)[1] for more in (False, True) for wait in (False, True)}
    assert {k for k, v in chip.items() if 'class="stalechip on-bar"' in v} == {(False, False)}
    assert all("세션 목록 24분 전 값" in v for v in chip.values()) and 'class="stalechip"' in chip[False, True]


def test_moved_warnings_hide_only_in_a_marked_slot_document():
    """감추는 조건은 칸 문서의 `data-sb` 하나다 — 표지가 없으면 화면 안 경고가 그대로 보인다. 낡음 칩은 표시줄로 옮긴 것(`on-bar`)만."""
    rule = [ln for ln in ui.DESK_CSS.splitlines() if "data-sb" in ln and "{" in ln]
    assert rule == ["html[data-sb] body.slot :is(details.sinkband,details.stalechip.on-bar,a.teamline){display:none}"]
    shell = (pathlib.Path(ui.__file__).parent / "web" / "shell.css").read_text(encoding="utf-8")
    # shell.css 에는 `data-sb` 규칙이 없다 — 이슈 밖 줄(#20145 판 2)의 두 줄은 줄과 함께 걷었다(이슈 #20256)
    assert [ln for ln in shell.splitlines() if "data-sb" in ln and "{" in ln] == []
    assert "on-bar" not in shell


def test_infra_stale_is_chip_not_red_box(infra_provider):
    old = {"ts": int(time.time()) - console.STALE_AFTER_SEC - 60,
           "checks": [{"name": "disk", "ok": True, "detail": "42%"}]}
    out = console.render_dashboard(old)
    assert 'class="stalechip"' in out and "갱신 안 됨" in out
    assert "점검이 갱신되지 않는다" not in out


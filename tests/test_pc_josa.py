"""PC 이름 뒤의 조사는 이름을 따른다(이슈 #20676) — 「w1 이」·「w2 가」·「lg 가」, 「w1 로」·「w3 으로」."""
import pytest

import linepump
import mergehome
import pcleave
import pc_view


@pytest.mark.parametrize("pc,said", [("w1", "w1 이"), ("w2", "w2 가"), ("lg", "lg 가")])
def test_the_halted_merge_says_the_particle_of_the_name(pc, said):
    assert mergehome._stopped(pc) == f"{said} 닿지 않아 머지가 섰다"


def test_the_stuck_merge_alert_says_the_particle_of_the_name():
    text = linepump._away_text("w1", ["edge"])
    assert text.startswith("w1 이 닿지 않아 edge 의 머지가 ") and "w1 의 전원과 네트워크를 본다" in text


@pytest.mark.parametrize("pc,eul", [("w1", "을"), ("lg", "를")])
def test_the_delete_box_says_the_particle_of_the_name(pc, eul):
    html = pc_view._delete_box("t", pc)
    assert f"<b>{pc}</b> {eul} 등록에서 지운다" in html and f"{pc} {eul} 지운다</button>" in html


@pytest.mark.parametrize("pc,said", [("w1", "w1 이"), ("w2", "w2 가")])
def test_leaving_says_the_particle_of_the_name(monkeypatch, pc, said):
    monkeypatch.setattr(pcleave, "_sessions", lambda c, n: {"lost": "끊겼다", "never": False, "live": [], "sent": 0})
    assert pcleave._busy(None, pc) == ("sessions", f"{said} 닿지 않아 세션이 도는지 모른다 — 다시 닿으면 이어서 한다")

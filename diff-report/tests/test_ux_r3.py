"""UX 감사 3회차(이슈 #760) — diff-report 리포트 CSS 그물(G2-17 · F4-d).

저장된 리포트는 생성 때 CSS 가 박히므로 새 리포트부터 적용된다. 여기서는 생성기의
CSS 문자열만 잰다 — 실제 픽셀은 컨트롤러의 라이브 스윕 몫이다."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import diff_report as dr  # noqa: E402


def _rules(css, selector):
    """그 셀렉터로 **정확히** 시작하는 규칙 본문 전부(미디어 블록 안 포함)."""
    return re.findall(r"(?:^|[{}\s])" + re.escape(selector) + r"\{([^{}]*)\}", css)


def test_g2_17_sub_note_is_not_faded():
    """흐린 `.sub`(6.2:1) 위에 opacity .8 이 겹쳐 3.88:1 이었다(AA 미달)."""
    for body in _rules(dr.CSS, ".sub-note"):
        assert "opacity" not in body, body
    assert not re.search(r"\.sub-note\{[^}]*opacity", dr.CSS)


def test_f4_d_opened_pair_has_an_opaque_backdrop():
    """88% 바탕이면 뒤 리포트 글이 캡션 사이로 비친다."""
    bodies = _rules(dr.CSS, ".pv-pair:popover-open")
    assert bodies
    for body in bodies:
        m = re.search(r"background:([^;}]+)", body)
        if m:
            bg = m.group(1).strip()
            alpha = re.match(r"rgba\([^)]*,\s*([\d.]+)\)", bg)
            assert not alpha or float(alpha.group(1)) >= 1, bg


def test_f4_d_opened_pair_stacks_on_narrow_screens():
    """폰 390 에서 두 칸이면 확대해도 캡처가 171×120 이었다."""
    blocks = re.findall(r"@media\s*\(max-width:(\d+)px\)\{(.*?)\}\s*\}", dr.CSS, re.S)
    hit = [w for w, inner in blocks
           if re.search(r"\.pv-pair:popover-open\{[^}]*grid-template-columns:1fr\b", inner)]
    assert hit and all(int(w) >= 600 for w in hit)

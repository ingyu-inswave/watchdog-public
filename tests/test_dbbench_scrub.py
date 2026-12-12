"""DB 작업대 코드가 커밋 가림 훅에 지워지지 않는지(이슈 #20183) — 훅은 커밋본만 바꿔 작업 트리 시험은 초록인 채 커밋이 깨진다."""
import importlib.util
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("dbb_scrub_rules", ROOT / "secret-scrub" / "scrub.py")
_scrub = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_scrub)


def _text_files():
    for p in sorted((ROOT / "plugins" / "dbbench").rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts and p.suffix not in (".jar", ".class", ".png"):
            yield p
    live = ROOT / "tests" / "live" / "dbbench.mjs"      # Task 11 의 캡처 하네스(없으면 건너뜀)
    if os.path.isfile(live):    # 발행 트리엔 tests/live/ 가 없다(test_pubgate 건너뛰기 표지)
        yield live


def test_dbbench_files_have_nothing_the_commit_hook_would_mask():
    hits = []
    for p in _text_files():
        text = p.read_text(encoding="utf-8")
        masked, n = _scrub.scrub_text(text)
        if n:
            bad = [ln for a, ln in zip(text.splitlines(), masked.splitlines()) if a != ln]
            hits.append(f"{p.relative_to(ROOT)}: {n}건 — {bad[:3]}")
    assert not hits, "커밋 훅이 가릴 꼴이 있다(계획 「커밋 가림 규칙」대로 고쳐라): " + "; ".join(hits)


def test_the_net_bites():
    """그물이 헛돌지 않는지 — 규칙표의 가려지는 꼴 하나가 실제로 가려진다."""
    assert _scrub.scrub_text("has_pass" + "word=True")[1] == 1     # 조각 이음 — 이 줄 자체가 가려지지 않게

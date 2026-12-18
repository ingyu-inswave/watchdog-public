"""ntfy 를 걷은 뒤의 그물(#20219 설계 7절 그물 3·5, Review Focus 5)."""
import pathlib
import re

import notify
import state_backup
from helpers import tree_py
from helpers import _REAL_DISPATCH    # autouse 가 덮기 전의 진짜 함수

ROOT = pathlib.Path(__file__).resolve().parents[1]
# 걸음 건너뛸 디렉터리 — 상대 경로 조각으로 가른다. 절대 경로로 가르면 이 트리가 `.claude/worktrees/` 아래일 때
# 모든 파일이 빠져 그물이 헛돈다.
# `evidence` 는 지난 작업의 증거 보관(일회용 스크립트)이라 생산 코드가 아니다.
_SKIP_PARTS = {"tests", ".claude", ".worktrees", "node_modules", ".git", "evidence"}


def test_no_ntfy_plugin_dir():
    assert not (ROOT / "plugins" / "ntfy").exists()


def test_no_publish_import_outside_tests():
    hits = []
    scanned = 0
    for p in tree_py(ROOT):
        rel = p.relative_to(ROOT)
        if _SKIP_PARTS & set(rel.parts) or p.name == "conftest.py" or p.name == pathlib.Path(__file__).name:
            continue
        scanned += 1
        t = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"^\s*(import publish|from publish )", t, re.M) or "NTFY_" in t:
            hits.append(str(rel))
    assert scanned > 0, "걸은 파일이 0건 — 건너뛰기 조건이 전부를 걸렀다"
    assert hits == []


def test_subexec_not_restarted_or_stopped():
    sh = (ROOT / "bin" / "deploy-console").read_text(encoding="utf-8")
    m = re.search(r"^SERVICES=\((.*)\)", sh, re.M)
    # 이름 있는 벌(이슈 #20204 판 2)은 유닛 이름에 `-<이름>` 접미를 단다 — 접미 자리표시와 따옴표를 벗겨 본다.
    assert m and [s.strip('"').replace("${WD_SFX}", "") for s in m.group(1).split()] == ["console.service"]
    assert "subexec.service" not in " ".join(state_backup.CONSOLE_RESTORE["stop"])


def test_ntfy_named_sink_is_reported_not_fatal(monkeypatch, capsys):
    """사이트가 `sinks` 에 `ntfy` 를 남겨도 stderr 로 드러나고 다른 발송처는 간다."""
    monkeypatch.setattr(notify, "_dispatch", _REAL_DISPATCH)
    monkeypatch.setattr(notify, "_SINKS_LOADED", True)
    calls = []
    monkeypatch.setattr(notify, "_SINKS", {"fake": lambda n: calls.append("fake") or True})
    monkeypatch.setenv("WATCHDOG_NOTIFY_SINKS", "ntfy,fake")
    assert notify._dispatch({"title": "t"}) is True
    assert calls == ["fake"]
    assert "등록돼 있지 않다: ntfy" in capsys.readouterr().err

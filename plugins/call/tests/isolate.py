"""통화 플러그인의 테스트 격리 — 루트 conftest 의 `_plugin_isolation` 이 테스트마다 부른다.

엔진이 깔린 PC 의 화면에는 통화 단추, 그릇, 스크립트가 선다(`ui.call_on`). 시험이 이 PC 의 진짜 `~/.watchdog/call-venv` 와
`call-models` 를 보면 같은 화면 시험이 엔진을 깐 PC 에서만 진다(이슈 #20876 — 발행이 멈췄고, 엔진이 없는 PC 에서 돈 main 전체 시험은
초록이었다). 모듈 범위 fixture 가 짓는 화면은 시험마다 도는 `isolate` 보다 먼저 서므로 `isolate_session` 이 시험을 모은 뒤 한 번 덮는다(이슈 #20900).
시험은 늘 엔진이 없는 관제소로 돈다. 깔린 관제소를 재는 시험은 제 몸에서 `call_engine.installed` 를 덮는다."""
import os

import call_engine


NOWHERE = "/nonexistent/wd-call-test"


def isolate_session():
    """시험 프로세스의 바탕값 — 되돌리지 않는다."""
    call_engine.VENV, call_engine.MODELS = f"{NOWHERE}/call-venv", f"{NOWHERE}/call-models"
    call_engine.PYTHON, call_engine.READY = f"{call_engine.VENV}/bin/python", f"{call_engine.MODELS}/READY"


def isolate(monkeypatch, tmp_path):
    venv, models = tmp_path / "call-venv-test", tmp_path / "call-models-test"
    monkeypatch.setattr(call_engine, "VENV", str(venv))
    monkeypatch.setattr(call_engine, "PYTHON", os.path.join(str(venv), "bin", "python"))
    monkeypatch.setattr(call_engine, "MODELS", str(models))
    monkeypatch.setattr(call_engine, "READY", os.path.join(str(models), "READY"))

"""구동기 계약(`driver_contract.Contract`)을 `apirun` 으로 돈다(이슈 #20637) — 진짜 감독 프로세스에 가짜 OpenCode 서버를 물린다."""
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
WD = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [HERE, os.path.join(WD, "tests")]

import ar_helpers  # noqa: E402
import driver_contract  # noqa: E402


class TestApiContract(driver_contract.Contract):
    ASK, BUSY = "SHELL", "SLOW"

    @pytest.fixture
    def d(self, monkeypatch, tmp_path):
        got = ar_helpers.api_driver(monkeypatch, tmp_path)
        ar_helpers.api_specs()
        yield got
        ar_helpers.reap()

    @pytest.fixture
    def no_boot(self, d, monkeypatch):
        ar_helpers.set_knobs(monkeypatch, boot_fail=True)
        return "뜨다 죽는다"

    def child_env(self):
        return {"WATCHDOG_PLUGINS": "apirun", "WATCHDOG_PLUGIN_PATH": ""}

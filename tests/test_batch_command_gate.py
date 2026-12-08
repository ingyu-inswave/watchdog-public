"""액션 `command` 와 발사 게이트 — 세션을 안 띄우는 잡이 실제로 안 띄우는지.

이 그물이 지키는 것 하나: **초록인 밤에 세션이 0개다.** 게이트가 늘 통과하도록
바뀌면(가장 흔한 회귀) 여기가 빨강이 된다. 반대로 게이트가 늘 접도록 바뀌면 실패한
밤의 수리가 통째로 사라지는데, 그쪽도 여기가 잡는다.
"""
import os
import sys
import subprocess
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import batch  # noqa: E402


class CommandActionTest(unittest.TestCase):
    def _job(self, key):
        return {"id": 1, "key": key, "catalog_key": key}

    def test_command_action_does_not_launch_a_session(self):
        """`command` 잡은 dispatch.run_claude 를 부르지 않는다 — 이것이 요청의 핵심이다."""
        with mock.patch.dict(batch.CATALOG, {
            "t-cmd": {"name": "t", "action": "command", "seed": [], "run": "t_ok"},
        }, clear=False), \
             mock.patch.dict(batch.RUNNERS, {"t_ok": lambda: (True, "돌았다")},
                             clear=False), \
             mock.patch.object(batch.dispatch, "run_claude",
                               side_effect=AssertionError("세션을 띄우면 안 된다")):
            ok, detail, consume = batch._launch(self._job("t-cmd"), {"at": "00:00"})
        self.assertTrue(ok)
        self.assertIn("돌았다", detail)
        self.assertTrue(consume)

    def test_command_failure_is_reported_and_consumes_the_slot(self):
        """실행이 실패해도 슬롯은 소진한다 — 10분 뒤 tick 이 같은 것을 또 돌리면
        143 에서 무거운 실행이 두 벌 뜬다."""
        with mock.patch.dict(batch.CATALOG, {
            "t-cmd": {"name": "t", "action": "command", "seed": [], "run": "t_ng"},
        }, clear=False), \
             mock.patch.dict(batch.RUNNERS, {"t_ng": lambda: (False, "못 돌았다")},
                             clear=False):
            ok, detail, consume = batch._launch(self._job("t-cmd"), {"at": "00:00"})
        self.assertFalse(ok)
        self.assertIn("못 돌았다", detail)
        self.assertTrue(consume)

    def test_unknown_runner_name_is_refused(self):
        """카탈로그가 코드에 없는 이름을 가리키면 아무것도 안 한다(공리 2 경계)."""
        with mock.patch.dict(batch.CATALOG, {
            "t-cmd": {"name": "t", "action": "command", "seed": [], "run": "없는이름"},
        }, clear=False):
            ok, detail, consume = batch._launch(self._job("t-cmd"), {"at": "00:00"})
        self.assertFalse(ok)
        self.assertIn("없는이름", detail)

    def test_runner_exception_does_not_escape(self):
        """한 잡의 예외가 그 tick 의 다른 잡을 삼키면, 실패한 잡 하나가 그 아침을 먹는다."""
        def boom():
            raise RuntimeError("터졌다")
        with mock.patch.dict(batch.CATALOG, {
            "t-cmd": {"name": "t", "action": "command", "seed": [], "run": "t_boom"},
        }, clear=False), \
             mock.patch.dict(batch.RUNNERS, {"t_boom": boom}, clear=False):
            ok, detail, consume = batch._launch(self._job("t-cmd"), {"at": "00:00"})
        self.assertFalse(ok)
        self.assertIn("RuntimeError", detail)
        self.assertTrue(consume)


class GateTest(unittest.TestCase):
    def _job(self, key):
        return {"id": 1, "key": key, "catalog_key": key}

    def test_gate_blocks_the_session(self):
        """게이트가 접으면 세션을 안 띄우고, 그래도 슬롯은 소진한다."""
        with mock.patch.dict(batch.CATALOG, {
            "t-ses": {"name": "t", "action": "session", "seed": [],
                      "payload": "p", "gate": "t_no"},
        }, clear=False), \
             mock.patch.dict(batch.GATES, {"t_no": lambda manual=False: (False, "실패 없음")},
                             clear=False), \
             mock.patch.object(batch.dispatch, "run_claude",
                               side_effect=AssertionError("게이트가 접었는데 띄웠다")):
            ok, detail, consume = batch._launch(self._job("t-ses"), {"at": "06:00"})
        self.assertIsNone(ok)
        self.assertIn("실패 없음", detail)
        self.assertTrue(consume)

    def test_gate_passes_and_the_session_launches(self):
        with mock.patch.dict(batch.CATALOG, {
            "t-ses": {"name": "t", "action": "session", "seed": [],
                      "payload": "p", "gate": "t_yes"},
        }, clear=False), \
             mock.patch.dict(batch.GATES, {"t_yes": lambda manual=False: (True, "실패 3건")},
                             clear=False), \
             mock.patch.object(batch.dispatch, "run_claude",
                               return_value=("lbl", 0, "bg_id: abcd1234")):
            ok, detail, consume = batch._launch(self._job("t-ses"), {"at": "06:00"})
        self.assertTrue(ok)

    def test_gate_failure_is_fail_open_and_launches(self):
        """게이트가 터지면 **띄우는 쪽**으로 넘어간다 — 판정을 못 했다는 이유로 실패한
        밤의 수리를 건너뛰면 그 밤이 통째로 방치되고, 아침에 남는 것은 침묵뿐이다."""
        # `manual` 을 받는다 — 안 받으면 여기서 터지는 것은 게이트의 판정이 아니라
        # 시그니처 불일치(TypeError)이고, 그러면 이 테스트가 재는 대상이 바뀐다.
        def boom(manual=False):
            raise RuntimeError("판정 실패")
        with mock.patch.dict(batch.CATALOG, {
            "t-ses": {"name": "t", "action": "session", "seed": [],
                      "payload": "p", "gate": "t_boom"},
        }, clear=False), \
             mock.patch.dict(batch.GATES, {"t_boom": boom}, clear=False), \
             mock.patch.object(batch.dispatch, "run_claude",
                               return_value=("lbl", 0, "bg_id: abcd1234")):
            ok, detail, consume = batch._launch(self._job("t-ses"), {"at": "06:00"})
        self.assertTrue(ok)

    def test_unknown_gate_name_is_refused(self):
        with mock.patch.dict(batch.CATALOG, {
            "t-ses": {"name": "t", "action": "session", "seed": [],
                      "payload": "p", "gate": "없는게이트"},
        }, clear=False), \
             mock.patch.object(batch.dispatch, "run_claude",
                               side_effect=AssertionError("모르는 게이트인데 띄웠다")):
            ok, detail, consume = batch._launch(self._job("t-ses"), {"at": "06:00"})
        self.assertFalse(ok)
        self.assertIn("없는게이트", detail)

    def test_session_without_gate_is_unchanged(self):
        """게이트 없는 기존 세션 잡의 동작은 바뀌지 않는다."""
        with mock.patch.dict(batch.CATALOG, {
            "t-ses": {"name": "t", "action": "session", "seed": [], "payload": "p"},
        }, clear=False), \
             mock.patch.object(batch.dispatch, "run_claude",
                               return_value=("lbl", 0, "bg_id: abcd1234")):
            ok, detail, consume = batch._launch(self._job("t-ses"), {"at": "09:00"})
        self.assertTrue(ok)

    def test_ssh_timeout_still_consumes(self):
        """기존 계약 — ssh 20초 타임아웃은 실패로 적되 슬롯은 태운다(세션이 떴을 수 있다)."""
        with mock.patch.dict(batch.CATALOG, {
            "t-ses": {"name": "t", "action": "session", "seed": [], "payload": "p"},
        }, clear=False), \
             mock.patch.object(batch.dispatch, "run_claude",
                               side_effect=subprocess.TimeoutExpired("ssh", 20)):
            ok, detail, consume = batch._launch(self._job("t-ses"), {"at": "09:00"})
        self.assertFalse(ok)
        self.assertTrue(consume)


class GateBannerTest(unittest.TestCase):
    """게이트가 접은 것을 '자동 발사가 먼저 처리했다' 로 렌더하지 않는다(독립 리뷰 I7,
    2026-08-26 — 야간 트랙 리뷰에서 나온 그물이라 옛 `test_nightly_review_fixes.py`
    에 살다가 #742 에서 이리 옮겼다)."""

    def test_gate_detail_carries_the_shared_prefix(self):
        with mock.patch.dict(batch.CATALOG, {
            "t-ses": {"name": "t", "action": "session", "seed": [],
                      "payload": "p", "gate": "t_no"},
        }, clear=False), \
             mock.patch.dict(batch.GATES, {"t_no": lambda manual=False: (False, "초록")},
                             clear=False):
            ok, detail, _ = batch._launch(
                {"id": 1, "key": "t-ses", "catalog_key": "t-ses"}, {"at": "06:00"})
        self.assertIsNone(ok)
        self.assertTrue(detail.startswith(batch._GATE_PREFIX),
                        "handle_run 이 갈래를 못 가른다")

    def test_the_two_banners_say_different_things(self):
        job = {"id": 1, "name": "시험 잡"}
        self.assertNotEqual(batch._raced_banner(job), batch._gated_banner(job))
        self.assertNotIn("먼저 처리했다", batch._gated_banner(job))


if __name__ == "__main__":
    unittest.main()

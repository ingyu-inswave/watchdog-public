"""팀 서버 모듈(이슈 #2294 판 B) — 팀 이슈의 원본을 든 서버. 콘솔이 아니다.

뿌리 모듈(`tracker`·`people`·`issue_report`·`issue_file`·`repos`·`sitecfg`·`config`·`defaults` 의 값 검사·
`teamrange`)은 그대로 import 하고, 콘솔 모듈(`console`·`issues`·`ui`·`codeview`·`plugin_registry`)과 플러그인은
건너서도 import 하지 않는다 — `tests/test_server_boundary.py` 가 잰다. 진입점은 `bin/watchdog-server`.
"""

"""플러그인 등록부(이슈 #929 1단계, spec `specs/2026-10-06-console-split-design.md` 4절·10절).

관제소 기능을 핵심 밖 플러그인으로 붙이는 자리다. 플러그인은 디렉터리 하나이고 그 안의
`plugin.py` 가 `register(reg)` 를 낸다. 찾는 곳은 관제소 안 `plugins/` 와 바깥 경로 둘이다 — 바깥
경로는 환경변수 `WATCHDOG_PLUGIN_PATH`(`os.pathsep` 목록), 그 키가 없으면 site.toml `plugins.path`
(`config.plugin_path`, 이슈 #1050).

켤 목록(`config.wanted_plugins`): 환경변수 `WATCHDOG_PLUGINS`(쉼표 목록)가 있으면 빈 값이어도 그것이 이긴다. 없으면
`config.PLUGINS_ENABLED` 이고, None 이면 `plugins/` 와 바깥 경로 아래 찾은 것을 켠다(바깥 경로를 준 것 자체가
켜겠다는 뜻이다 — 결정 947.14). 다만 `OFF_BY_DEFAULT` 파일이 든 것은 빼고, 그것은 목록에 적거나
`[plugins.<이름>] enabled = true` 로 켠다(#20632). 목록을 주면 바깥 플러그인도 그 목록에 이름이 있어야 켜진다.

실패 격리: import 가 실패하거나 register 가 던지거나(`sys.exit` 도) 등록이 이미 있는 자리와 부딪히면 그
플러그인만 끈다. 등록이 `REGISTER_LIMIT_SEC` 안에 안 끝나면 이름과 코드 해시를 적고 프로세스를 끝내며, 다음 기동이
그것을 건너뛴다(아래 「등록 막이」). 등록은 `Reg` 에 모았다가 register 가 끝까지 돈 뒤 검사를 통과해야 한꺼번에
넣는다 — 반쯤 등록된 플러그인은 없다. 알림 발송처(`reg.sink`)는 수납처(`notify.register_sinks`)가
묶음 전체를 검사한 뒤 한꺼번에 넣으므로(하나라도 안 되면 하나도 안 넣는다) 마지막 검사 자리에서 넣는다.

제공자(`reg.provider`, ⑦): 핵심이 묻기만 하는 자리에 플러그인이 답을 꽂는다. 자리 이름과 그
자리가 요구하는 메서드는 `PROVIDER_SLOTS` 가 정하고(세션 제공자 `"sessions"` 의
계약은 `sessionref`, 문서 제공자 `"docs"` 의 계약은 `docs_page` 머리말, 현황 제공자 `"infra"` 의
계약은 `console._load_snapshot`, 회의록 번호 점프 `"meeting_jump"` 와 받아쓰기 `"stt"` 는
`PROVIDER_SLOTS` 의 주석에 있다), 넣은 것은 `PROVIDERS` 에 산다. 이미 누가 차지한 자리면 그 플러그인을 끈다.

검색 출처(`reg.search_source`)와 백업 대상(`reg.backup`, 판 E): 회의록·메모처럼 파일로 사는 갈래를
핵심 `search` 의 갈래 하나로, 본문 트리를 `state_backup.sources()` 의 트리 하나로 더한다. 백업은
콘솔 밖(`bin/backup-state`)에서도 담아야 하므로 `load_headless` 의 `"backups"` 종류다.

보관 대장 자리(`reg.retention`, 이슈 #2325): 플러그인이 지우거나 옮기는 자리를 보관 정책 대장(`retention`)의 한 줄로
더한다. spec 의 계약은 `retention.make_place` 다. 측정은 콘솔 밖(배치가 띄우는 `retention.py measure`)에서도 돌므로
`load_headless` 의 `"retention"` 종류다. 콘솔 밖 싣기는 칸 검사를 그 종류를 넣을 때 한다 — 검사가 보관 대장과 화면을 끌어와,
설정만 읽는 프로세스(API 세션의 감독)가 그만큼 무거워지지 않게.

타이머 자리(`reg.timer`, 이슈 #20223 판 2): 플러그인이 화면(`/batch`)에 보일 systemd 타이머를 허용 목록(`timers.allowlist`)에
더한다. 핵심 여섯은 `timers.CORE_TIMERS` 가 든다. 보기 갈래는 user·system 뿐이고(engine 은 핵심만), 화면 글이 명령이 되지
않도록 등록은 코드에서만 생긴다. 타이머 상태 캐시는 콘솔 밖(batch tick)에서도 채우므로 `load_headless` 의 `"timers"` 종류다.

화면 보기(`reg.view`, 이슈 #2348 판 3): 코어 화면 하나(지금은 `/plan`)의 나눔 단추에 보기 칸을 더한다. 코어 보기
이름(`RESERVED_VIEWS`)은 못 쓰고, key 가 겹치면 그 플러그인을 끈다. 계약은 `plan.render_page` 머리말.

라우트 접두(`reg.prefix`, 판 B Task 7): mangru 의 `/ai/s/` 처럼 경로 한 갈래를 통째로 받는 GET 행이다. 페이지
함수 계약은 `reg.get` 과 같고 콘솔 라우트 표의 접두 행으로 든다. 핵심 접두와 겹치면 표 검사
(`routes.Registry.add` 의 접두 겹침 거절)가 그 플러그인을 끈다. 접두는 `/` 로 끝나는 두 글자 이상이다 —
끝 `/` 가 없으면 핵심의 맨 경로(`/ai` 흡수 리다이렉트 같은 옛 사슬의 정확 경로)까지 삼킨다.

POST 술어 행(`reg.post_match`, 판 E): 회의록 동작처럼 경로 안에 id 가 끼는 POST 를 받는다. 술어 밖
경로는 표가 모르는 주소라 토큰 검사 전에 404 다. `label` 은 표본 주소(`/meetings/<id>/rerun` 꼴)이고
싣기 전에 표의 술어 행마다 표본 주소를 풀어 겹침을 잰다(`_check_pred_samples`). POST 행은
`max_bytes=` 로 제 413 상한을 갖는다(int 또는 인자 없는 함수 — `routes.Route.max_bytes`).

다른 뜻의 `repo=` 경로(`reg.scope_skip`, 이슈 #20179 판 6): 화면이 주소 질의 `repo=` 를 제 뜻(첫 저장소 등)으로 읽으면 그 경로 접두를
등록한다. 사외 길에서는 `repo=` 가 탭이 기억한 보는 저장소라, 이 경로는 핵심 `scope.OTHER_REPO` 처럼 탭 범위를 `wdscope=` 로 싣는다
(`scope.add_other_repo` 가 넣고, 사외 길 문서의 `<html data-relay-skip>` 이 브라우저에 알린다).

따라가는 화면(`reg.scope_follow`, 이슈 #20183 판 3): 화면이 보는 저장소를 첫 값으로 삼고 고르개의 `wd:scope` 를 들어 따라가면 그 경로와 이름을
등록한다. 고르개 판 「따라가는 화면: …」 줄에 이름이 든다(`scope.add_follow_screen`).

알림함 기록은 `load_all` 이 아니라 `report` 가 한다. 콘솔은 import 될 때 플러그인을 싣는데,
pytest 는 테스트 모듈을 모으며 콘솔을 import 하고 그때는 conftest 격리(트래커 DB·발송처)가 아직
걸리지 않는다. 그 자리에서 알리면 실패 한 건이 진짜 알림함과 폰으로 샌다. 그래서 import 때는
stderr 에만 적고, 알림은 진짜 기동(`console.main`)이 `report` 로 보낸다.

평면 이름: 켜진 플러그인 디렉터리는 sys.path 끝에 얹혀, 안의 모듈을 `import esq_docs` 처럼
평면 이름으로 부른다. 2단계에서 핵심의 허용 목록 간선이 옮겨 간 모듈을 이름 그대로 계속
불러야 점진 이사가 된다. 이름이 겹치면 sys.path 에서 먼저 잡힌 쪽이 조용히 이기므로, 경계
그물(`tests/test_layer_boundary.py`)이 겹침을 막고 여기서는 실린 모듈이 정말 그 디렉터리
것인지 잰다(배포 사본에 남은 옛 최상위 파일이 플러그인 모듈을 가리는 사고).

별도 프로세스(watch)는 `prepare_paths` 로 켠 디렉터리만 sys.path 에 올려 발송처
모듈을 import 한다. 등록은 안 한다.

동작 목록(`reg.op`, ⑧)과 프롬프트 조각(`reg.prompt_piece`, ⑨, 판 C): spec 과 조각의 계약은 `ops`·
`prompt_pieces` 머리말에 있다. 같은 플러그인 안의 이름 겹침만 여기서 거절하고, 핵심·다른 플러그인과의
겹침은 수납처 검사(`ops.check`·`prompt_pieces.check`)가 잡는다. 콘솔 밖에서는 `load_headless` 의
`"ops"`·`"pieces"` 종류로 넣는다.

표(`reg.schema`, ④)와 설정 항목(`reg.setting`, ⑥, 판 G): 표 SQL 은 `tracker.connect` 가 핵심 스키마 뒤에
돌리고 이슈 삭제 훅은 `tracker.delete` 가 부른다(계약은 `tracker.check_plugin_schema`). 콘솔 밖에서 표를
쓰는 프로세스는 `load_headless` 의 `"schema"` 종류로 넣는다. 설정 항목의 계약은 `defaults.check_specs` 다.
값을 돌려받는 조각 자리(`issue.chat_card` 등)는 `fragment_results` 로 읽는다.

전 화면 스크립트(`reg.page_script`, 판 G): 셸 스크립트(`ui.SHELL_JS_PARTS`)는 ui import 때 자산 하나로
묶이는데 플러그인은 그 뒤에 실린다. 그래서 `<플러그인 디렉터리>/web/<이름>` 을 따로 내용주소 자산으로
등록하고 `ui.page` 가 셸 스크립트 바로 뒤에 붙인다(`ui.add_page_script`). 파일이 없으면 그 플러그인을 끈다.

콘솔 문맥(`CONSOLE_CTX`, 판 G): 플러그인은 console 을 import 하지 못한다(운영 콘솔은 `__main__` 으로 돌아
`import console` 이 두 번째 모듈을 싣는다 — `console._NOSNIFF` 앞 주석). 홈처럼 콘솔 프로세스 상태(세션
조회 캐시·현황 스냅숏·요청 Host)를 읽어야 하는 화면은 콘솔이 `Host(context=...)` 로 넘긴 함수를 여기서 부른다.
지금은 콘솔이 넘기는 키가 없다(읽던 오늘 화면을 #2348 판 4 로 걷었다) — 이음매만 남았다. 콘솔 밖이나 가짜
Host 에서는 키가 없으므로, 없을 때의 값은 플러그인이 스스로 정한다.

구동기(`reg.driver`, 이슈 #20632): 세션을 띄우고 읽는 객체를 `driver` 의 표에 넣는다. 계약은 `driver` 머리말이다. 발사와 세션 조회는
머지 워커·배치·CLI 도 하므로 `load_headless` 의 `"drivers"` 종류이고, 그 프로세스들이 플러그인을 다 실행하지 않도록 디렉터리에
빈 파일 `DRIVER` 를 둔 플러그인만 싣는다(`load_drivers`). 표식 없이 `reg.driver` 를 부르면 그 플러그인을 끈다 — 콘솔에서만 실려
콘솔 밖에서는 없는 구동기가 되는 것을 막는다. 바깥에 한 약속(`plugin_api.PROMISED_REG`)은 아니다.

창구 읽기(`reg.far_read`, 이슈 #20676 판 5): 관제소 PC 가 작업자 PC 에 물을 때 그 PC 에서 답할 함수를 `farside.VERBS` 의 동사 이름으로 넣는다.
작업자의 창구 프로세스는 콘솔이 아니므로 `far_read(이름)` 이 처음 불릴 때 빈 파일 `FAR_READ` 를 둔 켠 플러그인만 싣는다. 표식과 약속의
규칙은 구동기와 같다.

부탁의 몸통(`reg.far_do`): 관제소 PC 가 작업자 PC 에 시킨 일을 그 PC 에서 돌릴 함수를 `errand.TABLE` 의 이름으로 넣는다. 읽기와 다른 프로세스
(`errand.py serve`)가 싣고 표식은 `FAR_DO` 다. 나머지는 창구 읽기와 같다.

계약 판(`plugin_api`, 이슈 #20434 판 3): 플러그인이 모듈 최상위에 `API = 1` 을 적으면 `exec_module` 직후 `_check_api` 가 받는
판(`plugin_api.ACCEPTED`)인지 잰다. 줄이 없으면 옛날처럼 싣고, 안 맞으면 `register` 를 부르기 전에 그 플러그인만 끈다
(`load_all` 과 `load_headless` 계열 `_exec_register` 둘 다). 약속의 표와 판을 올리는 때는 `plugin_api` 머리말이 정본이다.
"""
import collections
import contextlib
import dataclasses
import fcntl
import functools
import hashlib
import importlib.util
import json
import os
import re
import sys
import threading
import time
import typing

import config
import notify
import plugin_api
import routes
import scope
import sessionref
import wdhome

PLUGINS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plugins")
NAME_RE = plugin_api.NAME_RE  # 정본은 plugin_api — 두 곳에 적지 않는다
# 제공자 자리 → 그 자리의 제공자가 가져야 할 메서드. 자리는 쓰는 판이 연다.
PROVIDER_SLOTS = {sessionref.NAME: sessionref.METHODS,
                  # 문서 제공자(판 D, 결정 947.19) — 계약은 `docs_page` 머리말.
                  "docs": ("index_html", "fetch", "adapt_html"),
                  # 현황 제공자(판 C, 결정 947.24) — `snapshot()` 이 `/infra` 의 스냅숏 한 장(dict|None).
                  "infra": ("snapshot",),
                  # 회의록 번호 점프(판 E) — `find(n) -> (제목, 설명, 주소) | None`(`jump._meeting`).
                  "meeting_jump": ("find",),
                  # 지난 회의의 요점과 할 일(이슈 #20789) — `titles() -> [dict]` 새것부터, `sheets(mids, conn) -> [dict]`(`mids`
                  # 차례, 모르는 id 는 빠진다). 칸의 뜻은 meetings 의 `meetsheet` 머리말이 정본이다. `choose(mid, key, act, conn) ->
                  # {"ok","why","issue","rev"}` 와 `undo(mid, key, rev, conn) -> {"ok","why"}` 는 할 일 한 줄을 고르고 되돌린다
                  # (고객 화면, 이슈 #20796 — 계약은 meetings 의 `picks`).
                  "meeting_sheet": ("titles", "sheets", "choose", "undo"),
                  # 폰 앱의 녹음 끝점(이슈 #20594) — `call(끝, 본문, 질의, 폰 id) -> (HTTP 코드, 객체)`. 끝은 `new`·`part`·
                  # `state`·`kind`·`drop` 이고 `part` 의 본문만 바이트다. 부르는 쪽은 `appdoor`(토큰을 잰 뒤).
                  "app_rec": ("call",),
                  # 폰 앱의 사진 끝점(이슈 #20792) — `call(끝, 본문, 질의, 폰 id) -> (HTTP 코드, 객체)`. 끝은 `new`·`part`·`state`·`drop`
                  # 이고 `part` 의 본문만 바이트다. 부르는 쪽은 `appdoor`. 선택 메서드 `can() -> bool` 은 지금 사진을 받나(싸다).
                  "app_photo": ("call",),
                  # 브라우저가 올리는 사진(이슈 #20792) — 계약은 `photonote` 머리말. 부르는 쪽은 `photonote`.
                  "photo_note": ("rows", "find", "put", "commit"),
                  # 음성 메시지 받아쓰기(이슈 #20346) — `available() -> bool` 은 싸다(파일만 본다). `transcribe(path, timeout) ->
                  # str` 은 말이 없으면 빈 글, 못 하면 `RuntimeError`(글은 사람이 읽을 까닭 한 줄), 시한이면 `TimeoutError`.
                  "stt": ("available", "transcribe"),
                  # 폰에서 바로 녹음한 것(이슈 #20838) — `cards(ids) -> [{"id", "at": 녹음한 때(초), "getting": 아직 받는 중인가}]`(통화면 `"call": True` 도), 없는 id 는
                  # 빠진다. 녹음의 글은 내지 않는다: 부르는 쪽(`launchmode`)이 팀 서버로 가는 카드를 짓는다. 지우는 길은 그 플러그인의 라우트다.
                  "thoughts": ("cards",),
                  # 아이디어 통화가 남는 자리(이슈 #20896) — meetings 가 채우고 call 이 부른다. `keep(call) -> str` 은 끝난 통화를 아이디어 항목으로
                  # 만들고 rid, 남길 것이 없으면(사람의 말이 없다, 사람이 지웠다) 빈 글. 같은 `key` 면 몇 번을 불러도 같은 rid 하나다. `call` 은 {"key": str,
                  # "at": epoch 초, "secs": int, "device": str, "name": str, "why": str, "lines": [{"who": "me"|"call", "text": str}],
                  # "unread": 읽을 계정을 몰라 저절로 정리하지 않나(없으면 아니다),
                  # "whole": 표에 덜 적혀 방의 기억에서 옮긴 글인가, "seed": 이어 온 것의 이름(없거나 빈 글이면 처음부터 한 통화), "finds": 통화하는 동안 찾은 것
                  # [{"title", "href"}]}. 뒤의 둘은 항목의 메타에 `from`·`finds` 로 남는다(없으면 칸도 없다). `amend(rid, lines, whole=False) -> bool` 은 다시 들은 글로 바꾼다(항목이 없거나 이미
                  # 정리에 들었으면 False, `whole` 로 적은 항목을 `whole` 없이 바꾸려 해도 False — 남은 표의 줄이 더 모자라다). `tidy(rid) -> {"mid": 메모} |
                  # {"why": "short"|"gone"|"unread"|"launch"|"made"(벌써 이슈로 만들려고 골랐다), "say": 사람이 읽을 한 줄}` 은 정리 세션을 띄운다. 못 띄운 까닭은 항목에도 적어 쪽이 보인다. 그 통화를 이미
                  # 정리했으면 그 메모다. 이어 온 것이 있으면 그때 서 있는 것을 다시 풀어 함께 정리하고, 그것을 지금 정리하는 중이면 `launch` 다. 선택 값 `least` 는 정리할 만한 사람의 말 글자 수(없으면 50)이고 통화 방이 끝내는 말을 가르는 데 쓴다.
                  # 선택 메서드 `reads() -> bool` 은 정리할 글을 읽을 계정을 아나다(없으면 안다고 본다). 통화를 걸 때 한 번 묻고, 모르면 남기기만 한다.
                  # 선택 메서드 `seed(ref) -> {"ref", "kind": "rec"|"call"|"unit", "line": 「오늘 13:10 녹음」, "text": 6,000자까지} | {"why": 사람이 읽을 한 줄}` 은 이어
                  # 갈 글이다. `ref` 는 녹음이나 통화의 rid, 정리한 주제의 uid. 정리된 것이면 거기서 나온 지금의 주제들이고 이슈가 된 것은 「이슈가 됨」을 달아
                  # 뒤에 선다. 통화의 글은 줄머리가 「나:」·「상대:」다. 선택 메서드 `search(words) -> [{"title", "href", "text": 발췌}]` 은 아직 정리 안 한 녹음과 통화
                  # 가운데 셋까지다. `words` 는 「/」로 나눈 글귀들이고, 한 글귀가 통째로 든 것이 앞이고 낱말이 둘 넘게 든 것이 그 뒤다. 둘의 글은 모델로 가는데 여기서는 비밀값을 거르지 않는다 — 받는 쪽(`plugins/call`)이 거른 뒤에 쓴다.
                  # 긴 글은 낱말 사이에서만 잘라 반 토막 난 비밀값은 없다. 어느 것이든 없는 제공자면 그 기능이 없는 것이다.
                  "idea_call": ("keep", "amend", "tidy"),
                  # 실시간 음성 통화(이슈 #20871) — 주소와 응답 코드는 `calldoor` 가, 여기 뒤는 plugins/call 이 맡는다.
                  # `available() -> bool` 은 싸다(venv 의 python 과 모델 표식 파일만 본다).
                  # `start(iid, who, device, take=False, mic=None, idea=False, seed="", app=False) -> {"call": cid} | {"error": "busy|off|closed|noidea|seed", "why": 한 줄,
                  # "other": {"device","iid","secs"}}` — `cid` 는 32자리 16진. `idea` 면 이슈 없는 아이디어 통화다(이슈 #20896): `iid` 를 안 보고, 답과
                  # `other`·`now` 에 `"idea": True` 가 붙고 그 `iid` 는 0 이다. `idea_call` 이 없으면 `noidea`. `seed` 는 이어 갈 것의 이름이고(아이디어
                  # 통화에만, 비었으면 문이 안 넘긴다) 답과 `now` 에 `"seed": {"ref", "kind", "line", "head": 글의 앞 200자}` 가 붙는다. 못 이으면 `seed` 와 까닭이다. `up(cid, seq, data) -> ""|"gone"`. `down(cid, after) ->` NDJSON 줄
                  # (바이트, 줄마다 `\n`)의 이터레이터, 모르는 통화면 None. `act(cid, name, fields) -> {"ok","why"}` —
                  # `name` 은 `calldoor.ACTS`, 모르는 통화면 `{"ok": False, "why": "gone"}`(문이 410 으로 바꾼다).
                  # `now() -> {"call","iid","device","secs","state"} | None`. 아이디어 통화를 끝낸 뒤 이어 할 수 있는 10초에는 `"left"`(남은 초)가 붙는다.
                  # `app` 은 폰 앱이 쥐는 통화다(문은 참일 때만 넘긴다, 옮겨 받을 때도). `words(who) -> {"mute","unmute","cut","back","card": base64 Ogg Opus}
                  # | {"error": "off"|"fail", "why"}` 은 그 앱이 미리 받아 두는 마디다(`off` 는 404, `fail` 은 503).
                  # 선택 메서드 `hearing(rid) -> "hear"|"end"|""` 는 그 아이디어 항목의 통화가 마무리하는 중인가 — 말한 것을 다시 듣는 중, 다 듣고 정리로
                  # 넘어가는 중. 부르는 쪽은 `plugins/meetings/ideacall_page.py`.
                  "call": ("available", "start", "up", "down", "act", "now", "words"),
                  # 메일 초안(이슈 #20788) — `available() -> bool` 은 싸다(파일만 본다). `save(제목, 본문) -> str` 은 받는 사람 없이
                  # 임시보관함에 넣고 여는 주소를 돌려준다(모르면 빈 글). 못 넣으면 `RuntimeError`(글은 사람이 읽을 한 줄).
                  "mail_draft": ("available", "save"),
                  # 새 이슈 창을 채우는 씨앗(이슈 #20856) — `fill(ref) -> {"text", "line", "n"}` 또는 `{"why", "issue": 이미 간 번호|None}`,
                  # `made(ref, iid)` 는 이슈가 생긴 바로 뒤에 적고 실패는 올린다(`newissue`), `origin(iid) -> [{"label", "href"}]` 는 그 이슈가
                  # 온 곳이고 `href` 가 빈 글이면 링크가 없다(`issues._src_frag`). `ref` 의 꼴은 제공자가 정한다. 없어도 되는 `source(ref) -> str` 은 이슈와 한
                  # 거래로 적는 출처 칸이다(빈 글이면 안 적는다) — `made` 앞에서 죽어도 제공자가 그 이슈를 다시 찾는다.
                  "issue_seed": ("fill", "made", "origin"),
                  # 고객 화면의 메일(이슈 #20796) — `available() -> bool` 은 싸다(파일만 본다). `fetch(이름들, 날 수, 상한) -> {"rows": [dict], "full":
                  # bool}` 은 제목에 이름이 든 대화마다 한 줄, 새것부터다. 줄은 `{"key"(대화 묶음 id),"title","who","addr","mine"(내가 보냄),"auto"
                  # (자동 발송 주소),"own"(우리 회사 도메인),"at"(이 머신의 때, 초까지),"url","n"(통 수)}` 이고 마지막 글의 것이다. `full` 은 상한에 닿았나.
                  # 달력 초대장과 「[회의록]」 메일은 뺀다. 어느 고객 것인지는 가리지 않는다 — `customer_log` 가 읽을 때마다 가린다. 못 받으면
                  # `RuntimeError`(글은 사람이 읽을 한 줄이고 고객 이름을 담지 않는다).
                  "customer_mail": ("available", "fetch"),
                  # 고객의 다가오는 일정 하나(이슈 #20796) — `next(고객 id, conn) -> {"id","title","start","until","allday","place","url"} | None`.
                  # 받아 둔 것만 읽고 바깥 망에 가지 않는다.
                  "customer_event": ("next",),
                  # 납품 기록(이슈 #20796) — `rows() -> [{"site","key"(파일 이름),"at"(YYYY-MM-DD),"tag","title","sent": bool,"withdrawn": bool,
                  # "url"}]`. 고객은 `customer_log` 가 `site` 로 정한다. 못 읽으면 `RuntimeError`(글은 사람이 읽을 한 줄 — 화면에 그대로 선다).
                  "deliveries": ("rows",),
                  # 터미널(이슈 #1051) — `base()` 가 ttyd 주소(`https://<호스트>`, 포트 없이). 핵심 화면의 세션
                  # 「터미널」 링크는 걷었다(이슈 #2395) — home 플러그인이 아직 이 자리에 등록해 자리만 남긴다
                  # (모르는 자리는 등록을 거절한다).
                  "terminal": ("base",)}
# 자리의 선택 메서드 — 없어도 등록은 되고, 쓰는 쪽이 `provider_method` 로 있는지 본다. 문서 제공자의
# `search_sections(since=None)` 은 매뉴얼 절을 본문 색인에 넘긴다(이슈 #2203 — 계약은 `docs_page` 머리말). 세션 제공자의
# `names_by_id(ids)` 는 하위 에이전트 합을 세지 않는 가벼운 `by_id` 다(이슈 #20443 — 계약은 `sessionref` 머리말).
OPTIONAL_METHODS = {"docs": ("search_sections",), "sessions": ("names_by_id",), "app_photo": ("can",)}
# 등록된 제공자 {자리: 객체}. 콘솔 프로세스에서만 찬다 — 밖에서는 `sessionref.NULL` 갈래다.
PROVIDERS = {}
DRIVER_MARK = "DRIVER"      # 플러그인 디렉터리의 빈 파일 — 구동기를 넣는 플러그인이라는 표식(이슈 #20632)
FAR_READ_MARK = "FAR_READ"  # 같은 꼴의 표식 — 창구 읽기를 넣는 플러그인(이슈 #20676)
FAR_DO_MARK = "FAR_DO"      # 같은 꼴의 표식 — 부탁의 몸통을 넣는 플러그인(이슈 #20676)


def provider_method(slot, name):
    """등록된 제공자 `slot` 의 메서드 `name` — 제공자가 없거나 그 메서드를 부를 수 없으면 None."""
    fn = getattr(PROVIDERS.get(slot), name, None)
    return fn if callable(fn) else None
# 화면 조각(⑦, 판 D) — 자리 이름 → [(플러그인, fn)]. fn(**ctx) -> html. 자리는 이 목록만 연다.
FRAGMENT_SLOTS = ("infra.row",     # `ui.kv_row` 행(들)을 낸다 — 현황 점검 탭이 「슬롯 · 서버」 판으로 싼다(이슈 #20163) — fn(host) -> html
                  "infra.hub",      # 이슈 #1051: 현황 점검 탭 오른쪽 열 맨 위 판(워크스페이스) — fn() -> html
                  "infra.body",     # 판 C: 현황 점검 탭 오른쪽 열의 판(카드) 하나 — 기계·슬롯 — fn(snap, host) -> html
                  # 판 G: 이슈 상세 채팅 카드 — fn(token, iid) -> (html, 빈 카드 이름). 이름이 비지
                  # 않으면 이슈 상세의 빈 카드 묶음으로 간다. 값이 글이 아니라 `fragment_results` 로 읽는다.
                  "issue.chat_card",
                  "batch.footer",      # 이슈 #1051: 배치 화면 맨 아래 줄 — fn() -> html
                  # 이슈 #20789: 설정 화면의 그룹 카드 끝 줄 — fn(gid) -> html. 카드마다 부르니 제 그룹이 아니면 빈 글을 낸다. 저장 폼 안이라 링크나
                  # 글만 낸다(폼을 두지 않는다)
                  "settings.tail",
                  # 이슈 #20223 판 1: 배치 화면 자리 판 안 조각 — fn() -> {"place": 저장소 키, "at": "server" | "end", "html": html} | None.
                  # `server` 는 그 판 「공용 · 팀 서버가 돌린다」 갈래 안 한 줄(상자·아이콘·거르기 글은 핵심이 단다), `end` 는 그 판 끝.
                  # 그 키가 이 관제소에 등록되지 않았거나 판이 안 서면 바닥(`batch.footer` 자리)에 선다. 값이 글이 아니라 `fragment_results` 로 읽는다
                  "batch.place",
                  # 이슈 #1214: 옛 「지금」 화면 토큰 칩 — fn(place) -> html, place 는 "head"·"card". 그리는 화면은 없다(#20145 판 2).
                  # 남기는 까닭: 개인 계정 플러그인이 아직 이 자리에 등록하고, 이름이 빠지면 `fragment` 가 ValueError 로 그 플러그인
                  # 싣기를 깬다. 개인 쪽 등록을 먼저 걷은 뒤에 이 이름을 지운다(#20192).
                  "now.tokens",
                  # 이슈 #1327 결정 31: 다음 할 일의 「계정」 갈래 — fn() -> [{"name", "href", "why", "p5", "p7", "switch_href"}].
                  # `why` 는 "relogin"(재로그인, 기본·모르는 값) | "limit"(5시간·7일 80% 문턱, #2349), `p5`·`p7` 은 쓴 비율 정수
                  # (모르면 None), `switch_href` 는 계정 전환 확인 날 경로(없으면 ""). 값이 글이 아니라 `fragment_results` 로
                  # 읽는다(`next_action.account_hits`). 빈 목록이면 갈래 수 0
                  "now.next",
                  # 이슈 #2386: 대시보드 절 하나(계정·토큰 등, 핵심 절 앞에 선다) — fn(now, acct_fresh) -> Section dict | None.
                  # `now` 는 요청 시각(`%Y-%m-%dT%H:%M:%S`), `acct_fresh` 는 「다시 읽기」(`?acct=1`)를 눌렀을 때 True.
                  # 절·행 dict 꼴은 `dash_model` 머리말(행에 미리 그린 그림 `viz` HTML 을 실어도 된다 — `dash_viz.meter`).
                  # 값이 글이 아니라 `fragment_results` 로 읽는다(`dashboard_page.render_body`). 예외·None·꼴 어긋남은 그 절만 빠진다
                  "dashboard.section",
                  # 이슈 #2415(시안 #2412 R3): 저장소 줄의 push 전 게이트 — fn(repo, spec, now) -> dict | None. 그 저장소를
                  # 맡은 플러그인만 dict, 나머지는 None. 코어(`codestage_facts`)는 첫 dict 하나만 쓴다. `now` 는 naive
                  # datetime. dict 꼴(#2410/#2413 이 더 넣는 칸은 자유, 시각은 모두 로컬 naive ISO):
                  #   {"gate": {"name": str, "runs": [{"start": iso, "finish": iso, "head": 전체 sha, "ok": bool | None,
                  #                                    "failed_lanes": [str]}],
                  #             "running_since": iso | None, "next": iso | ""},
                  #    "push": {"next": iso | ""}, "repair": {"next": iso | ""}}
                  # `gate.last`(#2413 판 3 — 마지막 회차의 레인·초·겹침 메모, 없으면 None): {"start", "finish", "sec": int | None,
                  #   "status", "lanes": [{"key", "sec", "status", "ref": 요구 레인 밖, "lock": 머지 락 못 잡음, "neighbor": 이웃 겹침}]}
                  # `gate` 가 있으면 단계 표가 [머지 게이트, gate.name, push] 가 되고, 없으면(플러그인 꺼짐) [머지 게이트, push].
                  # `runs` 는 끝난 회차만 — `ok` None 은 「판정 못 함」(코어는 단계 모름), 도는 중은 `running_since` 만 말한다.
                  "merge.lane",
                  # 이슈 #20109: 상태 표시줄의 Claude 계정 한도 — fn() -> [{"name": str, "me": bool, "p5": int | None,
                  # "p7": int | None, "at": epoch 초}]. `me` 는 지금 로그인한 계정, `p5`·`p7` 은 5시간·7일 창을 쓴 비율(모르면
                  # None), `at` 은 그 값을 받은 때다. **있는 값을 바로 낸다** — 표시줄을 새로 지을 때마다(창이 열려 있으면
                  # 4~5초마다, 변경 번호가 오르면 그때도) 표시줄의 잠금 안에서 부른다. 여기서 기다리면 모든 창의 표시줄이 멈춘다. 부르는 쪽은
                  # 간격을 지키지 않는다 — 15분 간격으로 뒤에서 새로 받기, 겹쳐 걸지 않기, 실패 뒤에도 15분 쉬기가 모두 플러그인 몫이다.
                  # `fragment_results` 를 거치지 않고 `statusbar._acct` 가 직접 부른다. 등록된 함수 하나라도 예외를 내면 칸과 상자가 통째로
                  # 「못 읽음」이다. 등록이 없거나 빈 목록이면 계정 칸과 상자가 빠진다
                  "statusbar.accounts",
                  # 이슈 #20149: 설정 「도메인으로 열기」 카드의 옮기는 차례 — fn(domain, direct) -> `<li>…</li>` 글(없으면 ""). `domain` 은 끝 `/`
                  # 없는 도메인 주소, `direct` 는 직접 주소로 연 화면이면 True. 도메인이 지금 열릴 때만 부른다. 첫 걸음(앱 깔기) 뒤, 「사람이
                  # 여는 주소」 걸음 앞에 선다
                  "settings.domain",
                  # 이슈 #20731: 설정 화면의 카드에 붙는 글 — fn(group, key, vals) -> html(없으면 ""). `key` 가 빈 글이면 카드 `group` 의 칸들 앞이고,
                  # 아니면 그 칸의 값 밑이다. 카드마다, 칸마다 부르므로 제 것이 아니면 바로 빈 글을 낸다. `vals` 는 화면이 읽은 모든 칸의 값이다.
                  # 화면을 그리는 길이라 네트워크를 타지 않고, 저장 폼 안이라 이름 달린 입력 칸을 넣지 않는다
                  "settings.card",
                  # 이슈 #20686: 계정 화면(`/infra/claude`)의 목록 아래 카드 하나 — fn(token) -> {"html": str, "sub": str, "acts": tuple} | None.
                  # `html` 은 카드, `sub` 는 화면 부제 뒤에 이을 HTML, `acts` 는 `ui.page(acts=)` 꼴의 「이 화면」 칸들. 값이 글이 아니라
                  # `fragment_results` 로 읽는다. 화면을 그리는 길이라 네트워크를 타지 않는다(가진 값만 낸다). None 이면 화면은 등록이 없을 때와 같다
                  "accounts.section",
                  # 이슈 #20686: `/usage` 의 실제 금액 한 줄 — fn(since, until, iid, label) -> html. `since`·`until` 은 `usagewin.window` 의 시간 칸
                  # 글(현지), `iid` 는 이슈 번호나 None(기간 전체), `label` 은 화면이 부르는 기간 이름. 부른 기록이 없으면 빈 글이다
                  "usage.real",
                  # 이슈 #20686: `/usage` 의 못 센 회차 가운데 `usage.real` 의 줄이 말하는 것 — fn(conn, bgs) -> set. `conn` 은 이슈 DB 의 연결(읽기만),
                  # `bgs` 는 못 센 세션의 앞 8자들. 그 가운데 부른 기록이 하나라도(때와 상관없이) 있는 것만 낸다. 값이 글이 아니라
                  # `fragment_results` 로 읽는다. 집합이 아닌 값은 버리고, 아무도 안 낸 세션은 못 센 회차로 남는다
                  "usage.told")
FRAGMENTS = {s: [] for s in FRAGMENT_SLOTS}
# 화면 보기(이슈 #2348 판 3) — 코어 화면 → [View](나눔 단추 순서). 플러그인은 `VIEW_SCREENS` 의 화면에만 더한다.
# `RESERVED_VIEWS` 는 코어가 그리는 보기 이름이라 플러그인이 못 쓴다. 보기 `render` 계약:
# `render(token, q, today=None) -> str` — 화면 본문 HTML 조각(`ui.page` 로 감싸지 않는다), `q` 는 `parse_qs` 꼴.
VIEW_SCREENS = ("/plan",)
RESERVED_VIEWS = {"/plan": ("gantt",)}
View = collections.namedtuple("View", "plugin key label render")
SCREEN_VIEWS = {s: [] for s in VIEW_SCREENS}


def screen_views(screen):
    """화면 `screen` 의 보기 목록(나눔 단추 순서) — 없는 화면이면 빈 목록. 부를 때 모듈 전역을 읽는다."""
    return list(SCREEN_VIEWS.get(screen, ()))
# 콘솔 밖 프로세스의 지연 등록(판 D) — 플러그인은 프로세스당 한 번 싣고, 자리 종류마다 한 번 넣는다.
HEADLESS_KINDS = ("sinks", "batch", "ticks", "ops", "pieces", "backups", "schema", "settings", "retention", "timers", "resolvers",
                  "far_reads", "far_dos", "far_jobs", "drivers")
# 창구 읽기(이슈 #20676) {동사 이름: 함수} — 작업자 PC 의 창구가 `far_read` 로 읽는다. 콘솔(`load_all`)에서는 안 찬다.
FAR_READS = {}
# 부탁의 몸통(이슈 #20676) {부탁 이름: 함수} — 작업자 PC 의 부탁 자식이 `far_do` 로 읽는다. 콘솔에서는 안 찬다.
FAR_DOS = {}
# 검색 파일 출처(판 E) {갈래: (플러그인, list_fn, read_fn, 접두)} — 콘솔 프로세스에서만 찬다.
SEARCH_SOURCES = {}
# 백업 대상(판 E) [(플러그인, "tree", 이름, path_fn)] — 콘솔은 load_all, bin/backup-state 는 load_headless.
BACKUPS = []
# 보관 대장 자리(이슈 #2325) [(플러그인, 키, spec)] — 콘솔은 load_all, `retention.py measure` 는 load_headless.
RETENTIONS = []
# 타이머 자리(이슈 #20223 판 2) [(플러그인, 유닛, 이름, 갈래, owner)] — 콘솔은 load_all, 캐시를 채우는 batch tick 은 load_headless.
TIMERS = []
# 타이머 끄기 확인 글 한 줄(화면 결정서 T14) {유닛: 글} — `reg.timer(note=…)` 가 채운다. 실린 타이머(`TIMERS`)의 것만 화면에 선다.
TIMER_NOTES = {}
# 콘솔 문맥(판 G, 이름 → 함수) — `load_all` 이 Host 의 `context` 로 채운다. 지금 콘솔이 넘기는 키는 없다
# (`console.PLUGINS`; 옛 넷 `peek_agents`·`agents_or_none`·`load_snapshot`·`request_host` 는 오늘 화면과 함께 걷었다).
CONSOLE_CTX = {}
# 메뉴 경로·설정 키를 낸 플러그인 {경로나 키: (이름, 폴더)} — `factory_basket` 이 공개판에 안 실리는 칸을 가를 때 읽는다(이슈 #20509).
MENU_OWNER = {}
SETTING_OWNER = {}
# 전 화면 스크립트 이름(판 G) — `web/` 아래 파일 이름. 확장자까지 받는다.
PAGE_SCRIPT_RE = re.compile(r"[a-z][a-z0-9_]*\.js")
_HEADLESS = {}      # 이름 → Reg
_APPLIED = set()    # (이름, 종류)
_FAILED = set()     # `load_all` 이 끈 이름 — 지연 등록이 다시 싣지 않는다(반쪽 등록 방지)
# 지연 등록에서 켰는데 못 넣은 자리 {(이름, 종류): 사유} — 실패는 stderr 한 줄로 삼키므로, 빠진 것이
# 「안 켬」인지 「깨짐」인지는 여기서만 가린다. 백업(`state_backup.plugin_failures`)이 이것으로 퇴화를 낸다.
HEADLESS_FAILED = {}
# 마지막 `load_all` 의 결과 [Result] — 설정 화면이 `console` 을 import 하지 않고 읽는다(이슈 #20434). 부를 때마다 새 목록으로 바뀐다.
LAST_RESULTS = []
_ALL_RAN = False    # 이 프로세스에서 `load_all` 이 돌았나(콘솔) — 돌았으면 `load_drivers` 가 다시 싣지 않는다
_RELEASED = set()   # 이 프로세스에서 `release` 로 기록을 지운 이름 — 기록이 없어도 「다시 켤 차례」로 보인다(`skipped_rows`)

# 등록 막이(이슈 #20434) — 안전 막이라 설정으로 빼지 않는다.
REGISTER_LIMIT_SEC = 20             # 플러그인 하나의 import·등록·검사 시한
HELD_EXIT = 75                      # 시한을 넘겨 스스로 끝낼 때의 종료 코드(EX_TEMPFAIL — 다시 띄우면 된다)
HELD_FILE = "plugin-held.json"      # `wdhome.path` 아래 {이름: {"hash", "at", "dir"}}
HELD_DIE_SEC = 5                    # 기록·출력이 막혀도 끝내는 보조 시계 — `late()` 가 켜고 이 시간 뒤 `_die` 를 부른다
HELD_LOCK_SEC = 2                   # 기록 잠금을 기다리는 상한 — 넘으면 잠금 없이 쓴다(끝내는 일이 먼저다)
HASH_SKIP = frozenset({"__pycache__", ".git", "tests", "node_modules", ".venv"})
# 싣기는 한 번에 한 스레드만 한다 — 다른 스레드가 반쯤 실은 플러그인을 「이미 실었다」로 읽지 않게 끝날 때까지 기다린다(이슈 #20632).
# 등록 도중 같은 스레드가 다시 들어오는 것은 막지 않는다. `driver._ensure` 도 이 잠금을 쓴다.
LOAD_LOCK = threading.RLock()
_LIMITS = threading.local()         # .stack — 이 스레드에서 싣는 중인 플러그인 시계(바깥이 앞)
# 팀 허용 플러그인 목록(이슈 #1157) — 콘솔은 더 읽지 않는다(팀 모드는 이슈 #2294 판 B 가 걷었다). 발행 트리 도우미
# `pubgate.team_plugin_names` 가 이 선언을 AST 로 읽는다.
TEAM_PLUGINS = ("edgesquare",)


@dataclasses.dataclass(frozen=True)
class Page:
    """플러그인 라우트 한 행 — 경로(정확 또는 접두) 하나와 페이지 함수.

    페이지 함수는 `fn(path, params, token=...) -> (code, body, ctype)` 다(`dbb_page.page` 꼴).
    GET 의 params 는 쿼리, POST 는 폼 본문이고 둘 다 `urllib.parse.parse_qs` 결과다. ctype 이
    None 이면 body 는 HTML 화면이다. GET 의 body 가 바이트 조각을 내는 이터레이터면 콘솔이
    헤더를 보낸 뒤 조각마다 흘려 보낸다(스트림 — SSE 등). **조각은 줄(이벤트) 단위로 끊어 낸다** — 사외 길 요청이면
    콘솔이 조각마다 주소 바꾸기(`config.outside_rewrite`)를 따로 걸어, 주소 하나가 두 조각에 걸치면 못 바꾼다. POST 는 콘솔이 폼 필드 `token` 을
    먼저 재고, 403 과 413 은 `resp` 형식(html·plain·json)으로 낸다. `kind` 는 `routes.KINDS` 의
    "exact", "prefix"(GET 만), "pred"(POST 만 — `path` 자리가 술어 함수다)다.

    판 E 가 더한 응답 꼴 둘: `ctype == "redirect"` 면 body 가 `Location` 이다(폼 POST 뒤 PRG, GET 은 이슈 #20792 부터).
    GET 에서 ctype 이 있고 body 가 바이트면 그대로 보낸다(녹음 조각). 판 G: 그 GET 은 넷째 칸
    `headers`(`(이름, 값)` 쌍 튜플)로 응답 머리를 정할 수 있다 — 없으면 `nosniff` 하나다. 그 GET 의 body 가 경로 객체
    (`os.PathLike`)면 콘솔이 그 파일을 `Range` 대로 200·206·416 으로 보낸다(이슈 #20744) — `<audio>` 의 되감기가 쓴다."""
    method: str
    path: object
    fn: object
    resp: str = "html"
    kind: str = "exact"
    max_bytes: object = None      # POST 상한(None = 콘솔 기본). int 또는 인자 없는 함수
    label: str = ""               # 술어 행의 표본 주소(판 E)


@dataclasses.dataclass(frozen=True)
class MenuItem:
    """`ui.SUBNAV[group]` 의 `after` 바로 뒤에 들어갈 항목과 그 화면의 `g` 단축키 글자.
    `after` 가 None 이면 맨 앞이다(판 E) — 하단 탭은 그 그룹 서브탭의 첫 칸(`ui.group_root`)으로 간다.
    `tab` 은 하단 탭 칸에만 쓰는 짧은 이름이다(이슈 #20191) — 빈 값이면 `label` 그대로다(`ui.tab_label`).
    `instead` 는 대신할 화면의 경로다(이슈 #20686) — 그 화면이 서면 이 항목이 걷히고, 없으면 이 항목이 자리와 글쇠를 받는다(`ui.settle_instead`)."""
    group: str
    path: str
    label: str
    icon: str
    after: str
    hotkey: str
    tab: str = ""
    instead: str = ""


class LinkItem(typing.NamedTuple):
    """드로어 바로가기 한 줄(이슈 #1051, `reg.link`). site.toml `[[links]]` 줄(`config.SITE_LINKS`)과
    같은 네 칸이라 `ui` 가 한 길로 잰다. `hotkey` 가 비면 글자 없이 링크만 든다."""
    link_id: str
    label: str
    url: str
    hotkey: str = ""


def _links_ignore(items):
    """가짜 Host 의 바로가기 자리 — 받기만 하고 버린다. 콘솔은 `ui.check_ext_links`·`add_ext_links` 를 넘긴다."""


class Reg:
    """플러그인 하나가 `register(reg)` 에서 받는 창구. 받기만 하고 바로 넣지 않는다."""

    def __init__(self, name, places_later=False):
        self.name = name
        self.places_later = places_later    # 참이면 보관 자리 검사를 `_retention_check` 로 미룬다(콘솔 밖 싣기)
        self.pages = []
        self.menus = []
        self.links = []         # [LinkItem] — 드로어 바로가기(이슈 #1051)
        self.sinks = []
        self.sink_clears = []   # [(발송처 이름, clear)] — 거두기(이슈 #2354)
        self.notify_resolvers = []  # [(dedup 접두, fn)] — 알림 해소 판정(이슈 #2355)
        self.providers = {}
        self.batches = []       # [(key, item, fns)] — ③
        self.ticks = []         # [(이름, fn)] — ⑤
        self.fragments = []     # [(자리, fn)] — ⑦
        self.ops = {}           # {이름: spec} — ⑧
        self.pieces = []        # [(이름, fn)] — ⑨
        self.search_sources = []  # [(갈래, list_fn, read_fn, 접두)] — ⑦ 검색 출처(판 E)
        self.backups = []       # [("tree", 이름, path_fn)] — ⑥ 백업 대상(판 E)
        self.retentions = []    # [(키, spec)] — 보관 대장 자리(이슈 #2325)
        self.timers = []        # [(유닛, 이름, 갈래, owner)] — 타이머 자리(이슈 #20223 판 2)
        self.timer_notes = {}   # {유닛: 끄기 확인 글 한 줄} — 타이머 자리(이슈 #20223 판 2 Task 4)
        self.views = []         # [(화면, key, label, render, after)] — 화면 보기(이슈 #2348 판 3)
        self.schemas = []       # [(sql, on_issue_delete)] — ④ 표(판 G)
        self.settings = []      # [(spec, group)] — ⑥ 설정 항목(판 G)
        self.page_scripts = []  # [web/ 아래 파일 이름] — 전 화면 스크립트(판 G)
        self.drivers = []       # [구동기 객체] — 이슈 #20632
        self.far_reads = {}
        self.far_dos = {}
        self.scope_skips = []   # [앱 경로 접두] — `repo=` 를 다른 뜻으로 읽는 경로(이슈 #20179 판 6)
        self.scope_follows = []  # [(앱 경로, 이름)] — 보는 저장소를 따라가는 화면(이슈 #20183 판 3)

    def get(self, path, fn):
        self.pages.append(_page("GET", path, fn, "html"))

    def post(self, path, fn, resp="html", *, max_bytes=None):
        self.pages.append(_page("POST", path, fn, resp, max_bytes=max_bytes))

    def post_match(self, pred, fn, *, label, resp="html", max_bytes=None):
        """POST 술어 행(판 E). `pred(path) -> bool` 이 참인 경로만 받는다 — 맞지 않는 경로는 표가
        모르는 주소라 토큰 검사 전에 404 다(라우트 골든의 `…/rerun/` 행). 다른 술어와의 겹침은
        싣는 자리(`_check_pred_samples`)가 표본 주소로 잰다."""
        if not callable(pred):
            raise ValueError(f"술어가 함수가 아니다: {pred!r}")
        # label 은 표본 주소다(핵심 술어 행의 name 과 같은 꼴 — `/issues/<id>/report`). 오류 형식 그물이
        # `<id>` 를 번호로 바꿔 그 주소를 찌르므로, 바꾼 주소를 술어가 받아야 한다.
        if not (isinstance(label, str) and label.startswith("/") and pred(pred_sample(label))):
            raise ValueError(f"label 은 술어가 받는 표본 주소여야 한다(<id> 자리 허용): {label!r}")
        if not callable(fn):
            raise ValueError(f"페이지 함수가 아니다: {fn!r}")
        if resp not in routes.RESPS:
            raise ValueError(f"resp 는 {routes.RESPS} 중 하나다: {resp!r}")
        self.pages.append(Page("POST", pred, fn, resp, "pred", max_bytes, label))

    def search_source(self, kind, list_fn, read_fn, path_prefix):
        """검색 파일 출처(⑦, 판 E). `list_fn() -> [meta]`(id·title·subject·created), `read_fn(id) -> 본문|None`.
        결과 주소는 `f"{path_prefix}/{id}"`. 점수와 스니펫은 핵심 `search` 가 매긴다 — 플러그인은
        search 내부를 모른다."""
        if not (isinstance(kind, str) and kind.strip()) or not callable(list_fn) or not callable(read_fn):
            raise ValueError(f"검색 출처는 갈래 이름과 함수 둘이어야 한다: {kind!r}")
        if not (isinstance(path_prefix, str) and path_prefix.startswith("/") and not path_prefix.endswith("/")):
            raise ValueError(f"{kind}: 접두는 / 로 시작하고 / 로 끝나지 않는다: {path_prefix!r}")
        if any(k == kind for k, *_ in self.search_sources):
            raise ValueError(f"검색 출처가 겹친다: {kind}")
        self.search_sources.append((kind, list_fn, read_fn, path_prefix))

    def backup(self, kind, name, path_fn):
        """백업 대상(⑥, 판 E). `kind` 는 "tree" 하나, `path_fn() -> 경로`(호출 시점에 읽는다 — 테스트 격리)."""
        if kind != "tree" or not callable(path_fn) or not (isinstance(name, str) and NAME_RE.fullmatch(name)):
            raise ValueError(f"백업 대상은 (\"tree\", [a-z][a-z0-9_]* 이름, 경로 함수)다: {kind!r} {name!r}")
        if any(n == name for _k, n, _f in self.backups):
            raise ValueError(f"백업 이름이 겹친다: {name}")
        self.backups.append((kind, name, path_fn))

    def retention(self, key, spec):
        """보관 대장 자리(이슈 #2325). `spec` 의 칸과 검사는 `retention.make_place` 가 정본이다 — 여기서 미리 재서
        잘못된 자리는 등록 때 그 플러그인을 끈다. `path` 는 글자나 경로 함수다 — 함수는 등록 때 `make_place` 가 한 번
        불러 재고, 대장을 지을 때마다(`retention.plugin_places`) 다시 부른다(테스트 격리가 그 시점 값을 받게).
        핵심 전용 칸(`age_filter`)은 받지 않는다. 이름으로 맞는 형제 폴더 여럿이 한 자리면 `members`(경로 목록 함수)를
        적고, 지우지 않고 다른 디스크로 옮기는 자리면 `clean_verb`(「옮기기」)와 `clean_to`(`retention.check_clean_to`)를 적는다 —
        셋 다 `retention.CLEAN_API >= 2` 인 관제소에만 있는 칸이라, 플러그인은 그 값을 먼저 보고 싣는다. 정리 잡 없이 사람이 고른 것만
        지우는 자리는 `clean` 에 `clean_hand`(`{"lost", "age"}`)를 더하고 `runner` 를 비운다 — `retention.CLEAN_API >= 4` 일 때만 싣는다."""
        if not self.places_later:
            import retention
            retention.make_place(key, spec, source=f"plugin:{self.name}")
        if any(k == key for k, _s in self.retentions):
            raise ValueError(f"보관 대장 키가 겹친다: {key}")
        self.retentions.append((key, dict(spec)))

    def timer(self, unit, name, *, kind="user", owner=None, note=""):
        """타이머 자리(이슈 #20223 판 2). `unit` 은 `.timer`·`.service` 를 뗀 유닛 이름, `name` 은 화면 한글 이름, `kind` 는
        user(켜고 끄기·지금 돌리기)·system(보기만), `owner` 는 화면이 이 타이머를 놓을 자리(저장소 키 — 비면 「저장소 밖」,
        배치 잡의 `owner` 와 같다)다. `note` 는 화면 끄기 확인 글에 더할 한 줄(그 타이머를 끄면 무엇이 멈추나)이다. 꼴은
        `timers.check_entry` 가 정본이라 여기서 미리 재고 잘못된 자리는 등록 때 그 플러그인을 끈다. 핵심 타이머·다른
        플러그인과의 겹침은 싣는 쪽(`_timers_check`)이 잰다."""
        import timers
        timers.check_entry(unit, name, kind, owner)
        if not isinstance(note, str):
            raise ValueError(f"타이머 note 는 글이다: {unit}")
        if any(u == unit for u, _n, _k, _o in self.timers):
            raise ValueError(f"타이머 유닛이 겹친다: {unit}")
        self.timers.append((unit, name, kind, owner))
        if note.strip():
            self.timer_notes[unit] = note.strip()

    def prefix(self, path_prefix, fn):
        """GET 접두 행. `path_prefix` 로 시작하는 경로를 전부 `fn` 이 받는다(`fn` 계약은 `get` 과 같다)."""
        if not (isinstance(path_prefix, str) and len(path_prefix) > 1
                and path_prefix.endswith("/")):
            raise ValueError(f"접두는 / 로 시작하고 / 로 끝나는 두 글자 이상이어야 한다: {path_prefix!r}")
        self.pages.append(_page("GET", path_prefix, fn, "html", kind="prefix"))

    def menu(self, group, path, label, icon, *, after, hotkey, tab="", instead=""):
        """`tab` — 하단 탭 칸에 설 짧은 이름(이슈 #20191). 폰 하단 탭 칸은 폭 390 에서 54px 라 「Claude 계정」처럼 긴
        이름은 칸에 안 든다. 드로어·서브탭·화면 제목은 `label` 그대로다. `hotkey=""` 는 공장값 없는 칸이다(이슈 #20183 —
        쓰는 사람이 `/keys` 에서 글자를 준다).

        `instead` — 대신할 화면의 경로(이슈 #20686). 두 플러그인이 한 자리와 한 글쇠를 바라면 뒤에 실린 쪽이 통째로 꺼지므로,
        비켜 줄 쪽이 이것을 적는다. 그때 `hotkey` 는 바라는 글자일 뿐 차지하지 않고, 다 실은 뒤 핵심이 한쪽만 세운다
        (`ui.settle_instead`). 그 화면이 서 있으면 이 항목은 메뉴에서 걷히고 주소와 검색만 남는다."""
        self.menus.append(MenuItem(group, path, label, icon, after, hotkey, tab, instead))

    def link(self, link_id, label, url, *, hotkey=""):
        """드로어 바로가기(이슈 #1051). site.toml `[[links]]` 뒤에 등록 순서대로 선다. 꼴과 글자
        겹침은 싣는 자리(host 의 `check_links`)가 잰다 — 걸리면 이 플러그인을 끈다."""
        self.links.append(LinkItem(link_id, label, url, hotkey))

    def sink(self, name, send):
        if not callable(send):
            raise ValueError(f"{name}: 발송 함수가 아니다: {send!r}")
        if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
            raise ValueError(f"발송처 이름은 [a-z][a-z0-9_]* 꼴이어야 한다: {name!r}")
        if any(name == n for n, _ in self.sinks):
            raise ValueError(f"발송처 이름이 겹친다: {name}")
        self.sinks.append((name, send))

    def sink_clear(self, name, fn):
        """발송처 `name` 의 거두기 함수(이슈 #2354) — `fn(seq) -> bool` 이 해소된 알림을 치운다. 이름은 이 플러그인이
        먼저 `sink` 로 등록한 발송처여야 한다(남의 발송처에 거두기를 붙이지 않는다). `fn.flush` 가 있으면 쓸기가 끝날 때
        인자 없이 한 번 부른다(이슈 #2428) — 표지를 모아 한 번에 보내는 발송처가 쓴다."""
        if not callable(fn):
            raise ValueError(f"{name}: 거두기 함수가 아니다: {fn!r}")
        if not any(name == n for n, _ in self.sinks):
            raise ValueError(f"거두기 함수의 발송처를 이 플러그인이 등록하지 않았다: {name!r}")
        if any(name == n for n, _ in self.sink_clears):
            raise ValueError(f"거두기 함수가 겹친다: {name}")
        self.sink_clears.append((name, fn))

    def notify_resolver(self, prefix, fn):
        """원장 dedup 접두 `prefix` 인 알림의 해소 판정(이슈 #2355) — `fn(row, now) -> bool`. `row` 는 원장
        `notification` 한 행(dict), `now` 는 원장 공통 로컬 ISO 글이다. 해소된 알림 거두기(`retract.resolved`)가 거두기
        종류의 행에서 접두가 맞으면 핵심 판정보다 먼저 부른다. True 만 해소다 — 모르면 False 를 내라(예외도 False 로 친다)."""
        if not (isinstance(prefix, str) and prefix.strip()):
            raise ValueError(f"해소 판정 접두는 빈 글이 아니어야 한다: {prefix!r}")
        if not callable(fn):
            raise ValueError(f"{prefix}: 해소 판정 함수가 아니다: {fn!r}")
        if any(prefix == p for p, _ in self.notify_resolvers):
            raise ValueError(f"해소 판정 접두가 겹친다: {prefix}")
        self.notify_resolvers.append((prefix, fn))

    def provider(self, name, obj):
        methods = PROVIDER_SLOTS.get(name)
        if methods is None:
            raise ValueError(f"모르는 제공자 자리: {name!r} — {sorted(PROVIDER_SLOTS)}")
        missing = [m for m in methods if not callable(getattr(obj, m, None))]
        if missing:
            raise ValueError(f"{name}: 제공자에 메서드가 없다: {missing}")
        if name in self.providers:
            raise ValueError(f"제공자 자리가 겹친다: {name}")
        self.providers[name] = obj

    def driver(self, obj):
        """세션 구동기 하나(이슈 #20632, 계약은 `driver` 머리말). 모으기만 하고 이름·메서드·겹침은 `driver.check` 가 본다.
        플러그인 디렉터리에 빈 파일 `DRIVER` 가 있어야 한다(`_driver_mark_check`)."""
        self.drivers.append(obj)

    def far_read(self, name, fn):
        """창구의 동사 `name`(`farside.VERBS`)에 이 PC 가 답할 함수(이슈 #20676). `fn(값) -> (답의 칸, 바이트)` 이고 값의 꼴은 `fn` 이 스스로
        본다. 플러그인 디렉터리에 빈 파일 `FAR_READ` 가 있어야 한다(`_mark_check`)."""
        self._far("창구 읽기", self.far_reads, name, fn)

    def far_do(self, name, fn):
        """부탁 `name`(`errand.TABLE`)을 이 PC 에서 돌릴 함수(이슈 #20676). `fn(값) -> 답 사전` 이고 값의 꼴은 `fn` 이 스스로 본다. 안 한 것은
        `work.Refused` 로 말하고, 그 밖의 예외는 「했는지 모른다」가 된다. 플러그인 디렉터리에 빈 파일 `FAR_DO` 가 있어야 한다."""
        self._far("부탁의 몸통", self.far_dos, name, fn)

    @staticmethod
    def _far(what, have, name, fn):
        if not (isinstance(name, str) and re.fullmatch(r"[a-z][a-z_]*", name)):
            raise ValueError(f"{what}의 이름은 [a-z][a-z_]* 꼴이어야 한다: {name!r}")
        if not callable(fn):
            raise ValueError(f"{what}: 함수가 아니다: {fn!r}")
        if name in have:
            raise ValueError(f"{what}가 겹친다: {name}")
        have[name] = fn

    def batch(self, key, item, *, run=None, gate=None, after_launch=None, trigger="schedule", after=0):
        """배치 카탈로그 한 줄(③). `item` 은 `batch.CATALOG` 의 값 꼴이고, 그 안의 `run`·`gate`·
        `after_launch` 이름에 붙을 함수를 같은 이름의 인자로 준다(이름만 있고 함수가 없거나 그 반대면 거절).

        `trigger` 는 `schedule`(제 스케줄 행이 선다)·`push`(훅 전용 — 행을 세우지 않고 저장소 선언
        `[[on.push]] action = "plugin"` 이 가리킬 때만 돈다, 이슈 #1155 결정 6). `push` 항목은 `seed` 를 가질 수
        없다. `after` 는 push 뒤 지연 초(0 이상 정수) — 선언이 `after` 를 적지 않았을 때 쓴다. 넣을 때 항목에
        플러그인 이름(`plugin`)·`trigger`·`after` 를 찍는다 — 선언의 `<플러그인>.<잡 키>` 가 그 이름과 대조된다.

        `where` 는 도는 자리다(`batch.CATALOG` 머리말, 이슈 #20676). 꼴이 틀리면 거절이고, 안 적은 것은 `console` 로 치고 경고 한 줄을 낸다."""
        if not (isinstance(key, str) and re.fullmatch(r"[a-z][a-z0-9-]*", key)):
            raise ValueError(f"배치 키는 [a-z][a-z0-9-]* 꼴이어야 한다: {key!r}")
        if any(k == key for k, _i, _f in self.batches):
            raise ValueError(f"배치 키가 겹친다: {key}")
        if trigger not in ("schedule", "push"):
            raise ValueError(f"{key}: trigger 는 schedule·push 중 하나다: {trigger!r}")
        if not (isinstance(after, int) and not isinstance(after, bool) and after >= 0):
            raise ValueError(f"{key}: after 는 0 이상의 정수다: {after!r}")
        if trigger == "push" and "seed" in item:
            raise ValueError(f"{key}: trigger=push 항목은 seed 를 가질 수 없다(훅 전용)")
        fns = {"run": run, "gate": gate, "after_launch": after_launch}
        for field, fn in fns.items():
            named = bool(item.get(field))
            if named != (fn is not None) or (fn is not None and not callable(fn)):
                raise ValueError(f"{key}: item[{field!r}] 이름과 함수가 짝이 아니다")
        if "where" not in item:
            print(f"[plugin] {self.name}: 배치 {key} 에 도는 자리(where)가 없다 — 관제소 PC 에서 돈다", file=sys.stderr, flush=True)
        item = dict(item, plugin=self.name, trigger=trigger, after=after)
        import farjobs
        if why := farjobs.place_error(item):
            raise ValueError(f"{key}: {why}")
        self.batches.append((key, item, {f: fn for f, fn in fns.items() if fn}))

    def tick(self, name, fn, period_sec=300):
        """주기 작업(⑤). 판 D 의 러너는 감시기 5분 주기 하나라 300 만 받는다(일반화는 판 C)."""
        if period_sec != 300:
            raise ValueError(f"{name}: 주기는 아직 300초만 받는다(판 C 가 연다): {period_sec}")
        if not callable(fn) or not (isinstance(name, str) and NAME_RE.fullmatch(name)):
            raise ValueError(f"tick 은 [a-z][a-z0-9_]* 이름과 함수여야 한다: {name!r}")
        if any(n == name for n, _ in self.ticks):
            raise ValueError(f"tick 이름이 겹친다: {name}")
        self.ticks.append((name, fn))

    def fragment(self, slot, fn):
        """화면 조각(⑦). `fn(**ctx) -> str`. 자리는 `FRAGMENT_SLOTS` 중 하나."""
        if slot not in FRAGMENT_SLOTS:
            raise ValueError(f"모르는 조각 자리: {slot!r} — {FRAGMENT_SLOTS}")
        if not callable(fn):
            raise ValueError(f"{slot}: 조각 함수가 아니다: {fn!r}")
        self.fragments.append((slot, fn))

    def view(self, screen, key, label, render, after=None):
        """화면 보기(이슈 #2348 판 3). `screen` 은 `VIEW_SCREENS` 중 하나, `key` 는 `[a-z][a-z0-9_]*` 이고 코어 보기 이름
        (`RESERVED_VIEWS`)이 아니다. `render(token, q, today=None) -> str` 은 본문 조각이다. `after` 는 그 보기 뒤에 끼울
        key(None 이면 끝) — 다른 플러그인 key 와의 겹침·모르는 `after` 는 싣을 때(`_views_check`) 잰다."""
        if screen not in VIEW_SCREENS:
            raise ValueError(f"모르는 보기 화면: {screen!r} — {VIEW_SCREENS}")
        if not (isinstance(key, str) and NAME_RE.fullmatch(key)):
            raise ValueError(f"보기 key 는 [a-z][a-z0-9_]* 여야 한다: {key!r}")
        if key in RESERVED_VIEWS.get(screen, ()):
            raise ValueError(f"{screen}: 코어 보기 이름이다: {key}")
        if not (isinstance(label, str) and label.strip()):
            raise ValueError(f"{screen}/{key}: 라벨이 빈 글이다: {label!r}")
        if not callable(render):
            raise ValueError(f"{screen}/{key}: 보기 함수가 아니다: {render!r}")
        if after is not None and not (isinstance(after, str) and NAME_RE.fullmatch(after)):
            raise ValueError(f"{screen}/{key}: after 는 보기 key 여야 한다: {after!r}")
        if any(s == screen and k == key for s, k, *_ in self.views):
            raise ValueError(f"{screen}: 보기 key 가 겹친다: {key}")
        self.views.append((screen, key, label, render, after))

    def op(self, name, spec):
        """동작 한 줄(⑧). spec 계약은 `ops.check` — 여기서는 같은 플러그인 안의 이름 겹침만 거절한다."""
        if name in self.ops:
            raise ValueError(f"동작 이름이 겹친다: {name}")
        self.ops[name] = dict(spec)

    def schema(self, sql, *, on_issue_delete=None):
        """표(④, 판 G). 여러 번 불러도 된다. `on_issue_delete(conn, iid)` 는 이슈 행을 지우기 바로
        앞에서 불린다. SQL 의 계약(새 표 이름만)은 `tracker.check_plugin_schema` 가 잰다."""
        if not (isinstance(sql, str) and sql.strip()):
            raise ValueError(f"표 SQL 은 빈 글이 아니어야 한다: {sql!r}")
        if on_issue_delete is not None and not callable(on_issue_delete):
            raise ValueError(f"이슈 삭제 훅이 함수가 아니다: {on_issue_delete!r}")
        self.schemas.append((sql, on_issue_delete))

    def setting(self, spec, *, group=None):
        """설정 항목(⑥, 판 G). `spec` 은 `defaults.Spec`, `group` 은 `spec.group` 이 핵심 그룹에 없을
        때 주는 `(그룹 id, 화면 제목)`. 계약은 `defaults.check_specs` — 여기서는 같은 플러그인 안의
        키 겹침만 거절한다."""
        key = getattr(spec, "key", None)
        if any(getattr(s, "key", None) == key for s, _g in self.settings):
            raise ValueError(f"설정 키가 겹친다: {key}")
        self.settings.append((spec, tuple(group) if group is not None else None))

    def page_script(self, name):
        """전 화면 스크립트(판 G). `name` 은 이 플러그인 `web/` 아래 파일 이름(`[a-z][a-z0-9_]*.js`)이다.
        파일은 싣는 자리(`_load_one`)가 읽는다 — 없으면 그 플러그인을 끈다."""
        if not (isinstance(name, str) and PAGE_SCRIPT_RE.fullmatch(name)):
            raise ValueError(f"전 화면 스크립트 이름은 [a-z][a-z0-9_]*.js 꼴이어야 한다: {name!r}")
        if name in self.page_scripts:
            raise ValueError(f"전 화면 스크립트가 겹친다: {name}")
        self.page_scripts.append(name)

    def scope_skip(self, path_prefix):
        """`repo=` 질의를 다른 뜻으로 읽는 경로 접두(이슈 #20179 판 6 — 예: `/<화면>?repo=<첫 저장소>`). 사외 길에서 보는 저장소는
        주소의 `repo=` 가 탭의 기억이라, 이 경로는 핵심 `scope.OTHER_REPO` 처럼 탭 범위를 `wdscope=` 로 싣고 제 `repo=` 는 탭 범위로 읽지 않는다.
        접두는 `/` 로 시작하고 `/` 로 끝나지 않는 앱 경로이고(그 아래 경로 포함) 따라가는 화면이 아니다(`scope.check_prefix`).
        넣는 곳은 `scope.add_other_repo`."""
        scope.check_prefix(path_prefix)
        if any(p == path_prefix or p.startswith(path_prefix + "/") for p, _ in self.scope_follows):
            raise ValueError(f"따라가는 화면 아래 경로를 repo= 를 다른 뜻으로 읽는 경로로 못 둔다: {path_prefix}")
        if path_prefix in self.scope_skips:
            raise ValueError(f"접두가 겹친다: {path_prefix}")
        self.scope_skips.append(path_prefix)

    def scope_follow(self, path, label):
        """보는 저장소를 따라가는 화면(이슈 #20183 판 3) — 화면이 첫 값을 보는 저장소(`ui.peek`·`ui.scope`)로 정하고 고르개의 `wd:scope` 를
        들어 따라가는 것은 화면 몫이고, 등록은 그 사실을 셸에 알린다: 고르개 판 「따라가는 화면」
        줄에 `label` 을 더한다. 경로는 `scope.check_prefix` 를 지나고 이 플러그인의 `scope_skip` 접두 아래가 아니다. 넣는 곳은 `scope.add_follow_screen`."""
        scope.check_prefix(path)
        if not (isinstance(label, str) and label.strip()):
            raise ValueError(f"따라가는 화면 이름이 비었다: {path}")
        if scope.other_repo(path) or any(path == p or path.startswith(p + "/") for p in self.scope_skips):
            raise ValueError(f"repo= 를 다른 뜻으로 읽는 경로는 따라가는 화면이 못 된다: {path}")
        if path in (p for p, _ in self.scope_follows):
            raise ValueError(f"따라가는 화면이 겹친다: {path}")
        self.scope_follows.append((path, label.strip()))

    def prompt_piece(self, name, fn):
        """프롬프트 조각(⑨). 계약은 `prompt_pieces.check` — 여기서는 같은 플러그인 안의 겹침만 거절한다."""
        if any(n == name for n, _ in self.pieces):
            raise ValueError(f"프롬프트 조각이 겹친다: {name}")
        self.pieces.append((name, fn))


def fragment_results(slot, **ctx):
    """자리에 꽂힌 조각의 반환값을 등록 순 목록으로 낸다(값이 글이 아닌 자리 — 판 G).
    조각 하나의 예외는 그 조각만 빠진다(stderr 한 줄)."""
    out = []
    for plugin, fn in FRAGMENTS.get(slot, ()):
        try:
            out.append(fn(**ctx))
        except Exception as e:  # noqa: BLE001 — 조각 하나가 화면을 죽이면 안 된다
            print(f"[plugin] 조각 실패: {plugin} {slot} — {type(e).__name__}: {e}", file=sys.stderr)
    return out


def render_fragments(slot, **ctx):
    """자리에 꽂힌 조각을 등록 순으로 잇는다. 조각 하나의 예외는 그 조각만 비운다(stderr 한 줄)."""
    return "".join(v or "" for v in fragment_results(slot, **ctx))


def _batch_check(entries):
    import batch
    batch.check_jobs(entries)


def _batch_add(entries):
    import batch
    batch.add_jobs(entries)


def _tick_check(pairs):
    import tick
    tick.check(pairs)


def _tick_add(pairs):
    import tick
    tick.add(pairs)


def _ops_check(catalog):
    import ops
    ops.check(catalog)


def _ops_add(catalog):
    import ops
    ops.add(catalog)


def _pieces_check(pairs):
    import prompt_pieces
    prompt_pieces.check(pairs)


def _pieces_add(pairs):
    import prompt_pieces
    prompt_pieces.add(pairs)


def _schema_check(entries):
    import tracker
    tracker.check_plugin_schema(entries)


def _schema_add(entries):
    import tracker
    tracker.add_plugin_schema(entries)


def _settings_check(entries):
    import defaults
    defaults.check_specs(entries)


def _settings_add(entries):
    import defaults
    defaults.add_specs(entries)


def _scripts_add(pairs):
    import ui
    for stem, text in pairs:
        ui.add_page_script(stem, text)


def _read_page_scripts(name, d, names):
    """[(자산 이름 줄기, 본문)] — `web/<파일>` 을 읽는다. 없거나 못 읽으면 던진다(그 플러그인을 끈다)."""
    out = []
    for n in names:
        path = os.path.join(d, "web", n)
        try:
            with open(path, encoding="utf-8") as f:
                out.append((f"{name}-{n[:-len('.js')]}", f.read()))
        except OSError as e:
            raise FileNotFoundError(f"전 화면 스크립트를 못 읽었다: web/{n} — {e.strerror or e}") from None
    return out


def _search_check(entries, taken):
    """검색 출처 갈래가 핵심 갈래(`search.KINDS`)나 이미 실린 플러그인 갈래와 겹치면 거절한다 —
    겹치면 `search_all` 의 결과 딕셔너리에서 한 갈래가 다른 갈래를 덮는다."""
    if not entries:
        return
    import search
    clash = sorted({k for k, *_ in entries} & (set(taken) | set(search.KINDS)))
    if clash:
        raise ValueError(f"검색 출처 갈래를 이미 누가 차지했다: {clash}")


def _backups_check(entries, taken=None):
    """백업 이름이 핵심 트리 이름이나 이미 실린 플러그인 이름과 겹치면 거절한다(스냅숏 안 디렉터리
    이름이 겹친다). 핵심 이름은 `state_backup._core_sources()` 가 SOT 다 — 함수 안 import 라 순환이 없다."""
    if not entries:
        return
    import state_backup
    core = {n for _k, n, _p, _t in state_backup._core_sources()}
    names = [n for _p, _k, n, _f in (BACKUPS if taken is None else taken)]
    for _k, n, _f in entries:
        if n in core:
            raise ValueError(f"백업 이름이 핵심 트리 이름과 겹친다: {n}")
        if n in names:
            raise ValueError(f"백업 이름을 이미 누가 쓴다: {n}")


def _retention_check(entries, taken=None, unchecked=""):
    """보관 대장 키가 핵심 자리 키(`retention.is_core_key`)나 이미 실린 플러그인 키와 겹치면 거절한다. 사이트 설정의
    같은 키는 겹침이 아니다 — 그쪽은 상한 칸만 덮는다(`retention.merge_places`). `unchecked` 는 등록 때 칸 검사를 미룬
    플러그인의 이름이다 — 여기서 `retention.make_place` 로 잰다."""
    if not entries:
        return
    import retention
    if unchecked:
        for key, spec in entries:
            retention.make_place(key, spec, source=f"plugin:{unchecked}")
    names = [k for _p, k, _s in (RETENTIONS if taken is None else taken)]
    for key, _spec in entries:
        if retention.is_core_key(key):
            raise ValueError(f"보관 대장 키가 핵심 자리 키와 겹친다: {key}")
        if key in names:
            raise ValueError(f"보관 대장 키를 이미 누가 쓴다: {key}")


def _timers_check(entries, taken=None):
    """타이머 유닛이 핵심 타이머(`timers.CORE_TIMERS`)나 이미 실린 플러그인 타이머와 겹치면 거절한다."""
    if not entries:
        return
    import timers
    core = {u for u, _n, _k in timers.CORE_TIMERS}
    names = [u for _p, u, _n, _k, _o in (TIMERS if taken is None else taken)]
    for unit, _name, _kind, _owner in entries:
        if unit in core:
            raise ValueError(f"타이머 유닛이 핵심 타이머와 겹친다: {unit}")
        if unit in names:
            raise ValueError(f"타이머 유닛을 이미 누가 쓴다: {unit}")


def _drivers_check(entries):
    """`[(플러그인, 구동기)]` — 구동기가 없는 플러그인은 `driver` 를 싣지 않는다."""
    if entries:
        import driver
        driver.check(entries)


def _drivers_add(entries):
    if entries:
        import driver
        driver.add(entries)


MARK_WHY = f"reg.driver 를 부르는 플러그인은 디렉터리에 빈 파일 {DRIVER_MARK} 를 둔다"


def _mark_check(reg, d):
    """`reg.driver`·`reg.far_read`·`reg.far_do` 를 부른 플러그인에 표식 파일이 있나 — 없으면 콘솔 밖(`load_drivers`·`far_read`·`far_do`)이 못 찾는다."""
    if reg.drivers and not os.path.isfile(os.path.join(d, DRIVER_MARK)):
        raise ValueError(MARK_WHY)
    if reg.far_reads and not os.path.isfile(os.path.join(d, FAR_READ_MARK)):
        raise ValueError(f"reg.far_read 를 부르는 플러그인은 디렉터리에 빈 파일 {FAR_READ_MARK} 를 둔다")
    if reg.far_dos and not os.path.isfile(os.path.join(d, FAR_DO_MARK)):
        raise ValueError(f"reg.far_do 를 부르는 플러그인은 디렉터리에 빈 파일 {FAR_DO_MARK} 를 둔다")


def _far_add(what, table, more):
    if taken := sorted(more.keys() & table.keys()):
        raise ValueError(f"{what} 이름이 겹친다: {taken}")
    table.update(more)


def _views_check(plugin, entries, taken):
    """보기 key 가 이미 실린 다른 플러그인 key 와 겹치거나 `after` 가 모르는 key 면 거절한다. `after` 는 이미 실린
    보기나 이 플러그인이 앞서 등록한 보기만 가리킨다."""
    mine = {}
    for screen, key, _label, _render, after in entries:
        have = {v.key for v in taken.get(screen, ())} | mine.setdefault(screen, set())
        if key in have:
            raise ValueError(f"{screen}: 보기 key 를 이미 누가 쓴다: {key}")
        if after is not None and after not in have:
            raise ValueError(f"{screen}/{key}: after 가 모르는 보기다: {after}")
        mine[screen].add(key)


def _views_add(plugin, entries, taken):
    """검사를 통과한 보기를 `after` 자리 바로 뒤에 끼운다(None 은 끝)."""
    for screen, key, label, render, after in entries:
        lst = taken.setdefault(screen, [])
        at = len(lst) if after is None else 1 + next(i for i, v in enumerate(lst) if v.key == after)
        lst.insert(at, View(plugin, key, label, render))


def _page(method, path, fn, resp, kind="exact", max_bytes=None):
    if not (isinstance(path, str) and path.startswith("/")):
        raise ValueError(f"경로는 / 로 시작하는 글자여야 한다: {path!r}")
    if not callable(fn):
        raise ValueError(f"{path}: 페이지 함수가 아니다: {fn!r}")
    if resp not in routes.RESPS:
        raise ValueError(f"{path}: resp 는 {routes.RESPS} 중 하나다: {resp!r}")
    return Page(method, path, fn, resp, kind, max_bytes)


def pred_sample(label):
    """술어 행 이름(`/issues/<id>/report` 꼴)의 표본 주소 — 자리 표시를 실제 값 꼴로 바꾼다."""
    return label.replace("<id>", "1").replace("<key>", "k")


def _check_pred_samples(table, new_rows):
    """술어 행 겹침 검사(판 E). `routes.Registry.add` 는 술어끼리 이름만 견주고, 두 술어가 같은
    경로를 받는 일은 요청 때 `resolve` 가 `AmbiguousRoute` 로 낸다 — 그러면 그 주소가 500 이 된다.
    그래서 싣기 전에 표의 술어 행마다 표본 주소를 풀어 본다. 둘 이상 맞으면 거절하고, 새 행은
    제 표본 주소가 제게로 풀려야 한다(앞선 정확·접두 행에 가려진 술어는 오류 형식 그물이 찌를
    주소를 잃는다). 이름이 주소 꼴이 아닌 행(함수 이름)은 표본이 없어 건너뛴다."""
    new = {id(r) for r in new_rows}
    for r in table.routes():
        if r.kind != "pred" or not r.label.startswith("/"):
            continue
        sample = pred_sample(r.label)
        try:
            hit = table.resolve(r.method, sample)
        except routes.AmbiguousRoute as e:
            raise ValueError(f"술어 겹침: {e}") from None
        if id(r) in new and hit is not r:
            raise ValueError(f"술어 행 {r.label} 의 표본 주소 {sample} 를 "
                             f"{hit.label if hit else '아무도'} 가 받는다")


@dataclasses.dataclass(frozen=True)
class Host:
    """등록이 들어갈 실제 자리 — console 이 만들고, 테스트는 가짜를 넣는다.

    route(page, plugin) -> routes.Route : 페이지 행을 라우트 표 한 행으로 감싼다. 행의 종류는
        `page.kind`(정확·접두)를 따른다.
    tables : {"GET": routes.Registry, "POST": routes.Registry}
    check_menu(items) : 넣지 않고 검사만 한다. 안 되면 ValueError.
    add_menu(items) : 검사를 통과한 항목을 넣는다.
    check_links(items) · add_links(items) : 드로어 바로가기(`[LinkItem]`, 이슈 #1051)를 검사 / 넣는다.
        기본은 받고 버리는 자리다 — 콘솔은 `ui.check_ext_links`·`ui.add_ext_links` 를 넘긴다.
    register_sinks(pairs) : 알림 발송처 `(이름, send)` 묶음을 전부 검사한 뒤 한꺼번에 넣는다.
        하나라도 안 되면 ValueError 이고 아무것도 안 넣는다.
    register_clearers(pairs) : 발송처의 거두기 함수 `(이름, clear)` 묶음을 같은 규칙으로 넣는다(이슈 #2354).
    check_resolvers(pairs) · register_resolvers(pairs) : 알림 해소 판정 `(dedup 접두, fn)` 묶음을 넣지 않고 검사 / 같은
        규칙으로 넣는다(이슈 #2355). 검사는 발송처를 넣기 전에 한다 — 접두가 겹친 플러그인의 발송처가 남지 않게.
    providers : {자리: 제공자} — 기본은 모듈의 `PROVIDERS`. 이미 있는 자리면 그 플러그인을 끈다.
    check_batch(entries) · add_batch(entries) : 배치 잡 묶음(③)을 넣지 않고 검사 / 넣는다.
    check_ticks(pairs) · add_ticks(pairs) : tick 묶음(⑤)을 검사 / 넣는다.
    fragments : 자리 이름을 [(플러그인, fn)] 목록에 잇는 딕셔너리 — 기본은 모듈의 `FRAGMENTS`(⑦).
    check_ops(catalog) · add_ops(catalog) : 동작 묶음(⑧, 이름 → spec 딕셔너리)을 검사 / 넣는다.
    check_pieces(pairs) · add_pieces(pairs) : 프롬프트 조각 묶음(⑨)을 검사 / 넣는다.
    search_sources : 갈래 → (플러그인, list_fn, read_fn, 접두) 딕셔너리 — 기본은 모듈의 `SEARCH_SOURCES`(판 E).
    backups : [(플러그인, "tree", 이름, path_fn)] — 기본은 모듈의 `BACKUPS`(판 E).
    retentions : [(플러그인, 키, spec)] — 기본은 모듈의 `RETENTIONS`(보관 대장, 이슈 #2325).
    timers : [(플러그인, 유닛, 이름, 갈래, owner)] — 기본은 모듈의 `TIMERS`(타이머 자리, 이슈 #20223 판 2).
    timer_notes : 유닛 → 끄기 확인 글 딕셔너리 — 기본은 모듈의 `TIMER_NOTES`(같은 자리, `reg.timer(note=…)`).
    views : 화면 → [View] 딕셔너리 — 기본은 모듈의 `SCREEN_VIEWS`(화면 보기, 이슈 #2348 판 3).
    check_schema(entries) · add_schema(entries) : 표 묶음(④, `[(플러그인, sql, on_issue_delete)]`)을
        검사 / 넣는다(판 G — `tracker.check_plugin_schema`·`add_plugin_schema`).
    check_settings(entries) · add_settings(entries) : 설정 항목 묶음(⑥, `[(spec, group)]`)을 검사 /
        넣는다(판 G — `defaults.check_specs`·`add_specs`).
    check_drivers(entries) · add_drivers(entries) : 구동기 묶음(`[(플러그인, 객체)]`, 이슈 #20632)을 검사 / 넣는다.
    add_scripts(pairs) : 전 화면 스크립트 `[(자산 이름 줄기, 본문)]` 을 넣는다(판 G — `ui.add_page_script`).
    add_scope_skips(prefixes) : `repo=` 를 다른 뜻으로 읽는 경로 접두(`reg.scope_skip`)를 넣는다 — 기본은 `scope.add_other_repo`(이슈 #20179 판 6).
    add_scope_follows(path, label) : 따라가는 화면 하나(`reg.scope_follow`)를 넣는다 — 기본은 `scope.add_follow_screen`(이슈 #20183 판 3).
    context : 콘솔 문맥(이름 → 함수 딕셔너리) — `load_all` 이 `CONSOLE_CTX` 에 더한다(판 G). 기본은 빈 딕셔너리."""
    route: object
    tables: dict
    check_menu: object
    add_menu: object
    check_links: object = _links_ignore
    add_links: object = _links_ignore
    register_sinks: object = notify.register_sinks
    register_clearers: object = notify.register_clearers
    check_resolvers: object = notify.check_resolvers
    register_resolvers: object = notify.register_resolvers
    providers: dict = dataclasses.field(default_factory=lambda: PROVIDERS)
    check_batch: object = _batch_check
    add_batch: object = _batch_add
    check_ticks: object = _tick_check
    add_ticks: object = _tick_add
    fragments: dict = dataclasses.field(default_factory=lambda: FRAGMENTS)
    check_ops: object = _ops_check
    add_ops: object = _ops_add
    check_pieces: object = _pieces_check
    add_pieces: object = _pieces_add
    search_sources: dict = dataclasses.field(default_factory=lambda: SEARCH_SOURCES)
    backups: list = dataclasses.field(default_factory=lambda: BACKUPS)
    retentions: list = dataclasses.field(default_factory=lambda: RETENTIONS)
    timers: list = dataclasses.field(default_factory=lambda: TIMERS)
    timer_notes: dict = dataclasses.field(default_factory=lambda: TIMER_NOTES)
    views: dict = dataclasses.field(default_factory=lambda: SCREEN_VIEWS)
    check_schema: object = _schema_check
    add_schema: object = _schema_add
    check_settings: object = _settings_check
    add_settings: object = _settings_add
    check_drivers: object = _drivers_check
    add_drivers: object = _drivers_add
    add_scripts: object = _scripts_add
    add_scope_skips: object = None
    add_scope_follows: object = None
    context: dict = dataclasses.field(default_factory=dict)


@dataclasses.dataclass(frozen=True)
class Result:
    name: str
    state: str          # loaded · off · failed
    reason: str = ""
    path: str = ""
    held: bool = False  # 앞서 멈춘 기록 때문에 건너뛰었다(failed 의 한 갈래) — 설정 화면이 「멈춤」과 「실패」를 가른다(이슈 #20434)


def discover(roots, results):
    """{이름: 디렉터리}. 앞 루트가 이긴다. 못 쓰는 것은 results 에 failed 로 남긴다."""
    found = {}
    for root in roots:
        if not os.path.isdir(root):
            results.append(Result("", "failed", f"플러그인 경로가 없다: {root}", root))
            continue
        for entry in sorted(os.listdir(root)):
            d = os.path.join(root, entry)
            if not os.path.isfile(os.path.join(d, "plugin.py")):
                continue
            if not NAME_RE.fullmatch(entry):
                results.append(Result(entry, "failed",
                                      "이름은 [a-z][a-z0-9_]* 꼴이어야 한다", d))
            elif entry in found:
                results.append(Result(entry, "failed",
                                      f"이름이 겹친다 — {found[entry]} 를 쓴다", d))
            else:
                found[entry] = d
    return found


def _find_enabled(env, plugins_dir, configured, results):
    """(찾은 {이름: 디렉터리}, 켤 이름 목록, 정규화된 플러그인 루트) — `load_all`·`prepare_paths`·
    `load_sinks` 가 같은 규칙으로 찾고 켜도록 한 자리에 둔다."""
    plugins_dir = os.path.abspath(plugins_dir or PLUGINS_DIR)
    configured = config.PLUGINS_ENABLED if configured is ... else configured
    extra = config.plugin_path(env)     # env → site.toml `plugins.path`(이슈 #1050)
    found = discover([plugins_dir, *extra], results)
    # 바깥 경로를 준 것 자체가 켜겠다는 뜻이다(결정 947.14) — 표식(`OFF_BY_DEFAULT`)이 없는 찾은 것이 기본값이다.
    return found, sorted(config.wanted_plugins(found, env.get("WATCHDOG_PLUGINS"), configured))


# ------------------------------------------------- 등록 막이(이슈 #20434 판 1)
#
# 콘솔·배치·머지 워커가 모두 `_load_one`·`_exec_register` 를 지난다. 등록 중 `sys.exit` 는 거기서 잡아 그 플러그인만 끄고,
# 멈춤은 시한으로 잡는다: 넘기면 이름과 코드 해시를 적고 프로세스를 끝낸다. 파이썬은 남의 스레드를 멈출 수 없어 끝내는 길뿐이다.
# 다음 프로세스가 그 이름을 건너뛴다. **기록은 시한을 넘긴 뒤에만 쓴다** — 미리 적고 지우면, 싣는 도중에 배포가 콘솔을 끈 일로
# 멀쩡한 플러그인이 꺼진다.
#
# 못 막는 것: ① GIL 을 쥔 채 멈춘 C 확장(시계 스레드가 못 돈다)과 프로세스째 죽는 일 ② 기록을 못 쓰는 상태 뿌리(꽉 찬 디스크,
# 권한) — 다음 기동도 같은 자리에서 멈추고 systemd 가 다시 띄우기를 되풀이한다. 둘 다 환경변수 `WATCHDOG_PLUGINS=` 로
# 플러그인 없이 띄운다.

def code_hash(d):
    """`d` 아래 `*.py`(`HASH_SKIP` 폴더는 뺀다)의 상대 경로와 내용 sha256. 못 읽는 파일은 경로만 센다 — 던지지 않는다."""
    files = []
    for root, dirs, names in os.walk(d):
        dirs[:] = [x for x in dirs if x not in HASH_SKIP]
        files += [os.path.relpath(os.path.join(root, n), d) for n in names if n.endswith(".py")]
    h = hashlib.sha256()
    for rel in sorted(files):
        try:
            with open(os.path.join(d, rel), "rb") as f:
                body = hashlib.sha256(f.read()).hexdigest()
        except OSError:
            body = "-"
        h.update(os.fsencode(rel) + b"\0" + body.encode() + b"\n")
    return h.hexdigest()


def _held_path():
    """멈춘 플러그인 기록의 자리(부를 때마다 정한다). 시험 안에서 운영 자리면 빈 값 — 읽지도 쓰지도 않는다(#20411 과 같은
    기준. 시험의 자식 프로세스도 든다)."""
    p = wdhome.path(HELD_FILE)
    try:
        wdhome.refuse_live_in_test(p, "멈춘 플러그인 기록")
    except wdhome.LiveStateInTest:
        return ""
    return p


def _held_read(path):
    try:
        with open(path, encoding="utf-8") as f:
            rows = json.load(f)
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in rows.items() if isinstance(v, dict)} if isinstance(rows, dict) else {}


def held():
    """멈춰서 건너뛰는 플러그인 {이름: {"hash", "at", "dir"}}. 파일이 없거나 깨졌으면 빈 딕셔너리."""
    return _held_read(_held_path())


@contextlib.contextmanager
def _held_lock(path):
    """기록을 고치는 프로세스끼리 줄을 세운다 — 없으면 동시에 쓴 쪽이 남의 줄을 지운다."""
    fd = os.open(path + ".lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    try:
        end = time.monotonic() + HELD_LOCK_SEC
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    break
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)


def _held_edit(path, change):
    """기록을 잠그고 읽어 `change(dict) -> bool` 로 고친 뒤 갈아 끼운다. 고쳐서 썼으면 True. 못 쓰면 stderr 한 줄과 False."""
    if not path:
        return False
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _held_lock(path):
            rows = _held_read(path)
            if not change(rows):
                return False
            try:
                with open(tmp, "w", encoding="utf-8") as f:
                    f.write(json.dumps(rows, ensure_ascii=False, indent=1))
                os.replace(tmp, path)
            except OSError:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
    except OSError as e:
        print(f"[plugin] 멈춘 플러그인 기록을 못 고쳤다: {e}", file=sys.stderr, flush=True)
        return False
    return True


def _hold(name, d, digest, path):
    """멈춘 플러그인을 적는다. **시계 스레드가 부르니 여기와 아래 함수들은 아무것도 import 하지 않는다** — 멈춘 쪽이
    import 락을 쥐고 있을 수 있다."""
    rec = {"hash": digest, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "dir": d}

    def change(rows):
        rows[name] = rec
        return True
    return _held_edit(path, change)


def release(name):
    """멈춘 기록을 지운다(설정 화면 「다시 켜기」) — 다음에 싣는 프로세스가 한 번 더 싣는다. 지웠으면 True."""
    done = _held_edit(_held_path(), lambda rows: rows.pop(name, None) is not None)
    if done:
        _RELEASED.add(name)
    return done


def _held_text(rec):
    return (f"앞서 {rec.get('at') or '어느 때'} 에 등록을 {REGISTER_LIMIT_SEC}초 안에 못 끝내 건너뛴다 — "
            "코드를 고치거나 설정 화면에서 「다시 켜기」를 누르면 다음 기동에 다시 싣는다")


def _held_why(name, d):
    """멈춘 것이라 건너뛸 까닭. 아니면 빈 값 — 코드가 그때와 다르면 기록을 지우고 한 번 더 싣게 한다."""
    rec = held().get(name)
    if rec is None:
        return ""
    if rec.get("hash") == code_hash(d):
        return _held_text(rec)
    if rec.get("dir", d) != d:
        return ""        # 다른 사본(저장소 체크아웃·배포 사본)이 적은 기록이다 — 우리 코드가 달라도 그 사본의 것은 지우지 않는다
    # 그사이 다른 프로세스가 새 코드로 다시 적었으면 그 기록은 둔다
    _held_edit(_held_path(), lambda rows: rows.get(name) == rec and bool(rows.pop(name)))
    return ""


def _die(code):
    """정리 없이 바로 끝낸다 — 멈춘 주 스레드가 있어 `sys.exit` 로는 안 끝난다. 시험이 갈아 끼운다."""
    os._exit(code)


def _clock(name, d, digest, path):
    """시한 시계를 켜고 끄는 함수를 돌려준다. 끄는 함수가 돌아온 뒤에는 `_die` 가 안 불린다."""
    done, backups, lock = [], [], threading.Lock()

    def late():
        with lock:                       # 등록이 막 끝난 것과 겹치면 먼저 잠근 쪽이 이긴다
            if done:
                return
            back = threading.Timer(HELD_DIE_SEC, lambda: _die(HELD_EXIT))    # 아래가 막혀도(멈춘 stderr 잠금·파일시스템) 끝낸다
            back.daemon = True
            back.start()
            backups.append(back)
            try:
                saved = _hold(name, d, digest, path)
                then = ("다음 기동은 이 플러그인을 건너뛴다" if saved else
                        "기록을 못 남겨 다음 기동도 여기서 멈춘다. 환경변수 WATCHDOG_PLUGINS= 로 플러그인 없이 띄운다")
                print(f"[plugin] {name} 이 {REGISTER_LIMIT_SEC}초 안에 등록을 못 끝냈다 — 프로세스를 끝낸다. {then}",
                      file=sys.stderr, flush=True)
            finally:
                _die(HELD_EXIT)

    t = threading.Timer(REGISTER_LIMIT_SEC, late)
    t.daemon = True
    t.start()

    def stop():
        with lock:
            done.append(1)
            for back in backups:        # 시험처럼 `_die` 가 돌아오는 경우에만 여기까지 온다 — 보조 시계도 거둔다
                back.cancel()
        t.cancel()
    return stop


@contextlib.contextmanager
def _limit(name, d):
    """이 안의 import·등록·검사에 시한을 건다. 해시와 자리는 시계를 켜기 전에 정한다(멈춘 사이 코드가 바뀌어도 실은 코드로 적는다).

    등록이 다른 플러그인을 싣게 할 수 있다(알림 하나가 발송처를 싣는다). 안쪽이 도는 동안 바깥 시계는 세우고 끝나면 새로
    켠다 — 안쪽이 쓴 시간으로 바깥을 멈춘 것으로 적지 않게."""
    args = (name, d, code_hash(d), _held_path())
    stack = _LIMITS.__dict__.setdefault("stack", [])
    if stack:
        stack[-1][1]()
    stack.append([args, _clock(*args)])
    try:
        yield
    finally:
        stack.pop()[1]()
        if stack:
            stack[-1][1] = _clock(*stack[-1][0])


def registering():
    """이 스레드가 지금 등록하는 중인 플러그인 이름들(바깥이 앞). 등록 밖이면 빈 목록이다."""
    return [args[0] for args, _stop in getattr(_LIMITS, "stack", ())]


def _one_at_a_time(fn):
    @functools.wraps(fn)
    def run(*a, **k):
        with LOAD_LOCK:
            return fn(*a, **k)
    return run


def _fail_why(e):
    """등록이 던진 것을 까닭 글로. `sys.exit` 는 예외 이름보다 무엇을 불렀는지가 낫다."""
    if isinstance(e, SystemExit):
        return f"등록 중에 sys.exit({e.code!r}) 를 불렀다"
    return f"{type(e).__name__}: {e}"


def held_skipped(env=None, plugins_dir=None):
    """다음 기동이 건너뛸 플러그인 `[(이름, 기록, 디렉터리)]` — 켠 것 가운데 멈춘 기록의 코드 해시가 지금 코드와 같은 것. 읽기만 한다
    (`report_held`·배포의 안내 한 줄이 쓴다)."""
    rows = held()
    if not rows:
        return []
    found, want = _find_enabled(os.environ if env is None else env, plugins_dir, ..., [])
    return [(n, rows[n], found[n]) for n in want
            if n in rows and n in found and rows[n].get("hash") == code_hash(found[n])]


def skipped_rows(env=None, plugins_dir=None):
    """설정 화면 「켤 때 빠진 것」의 플러그인 줄 `[(이름, 갈래, 까닭)]`, 이름 순(이슈 #20434). 갈래는 `hung`(멈춘 기록이 있어 다음에도
    건너뛴다), `again`(건너뛰었거나 기록이 있었는데 이제 기록을 지웠거나 코드가 바뀌었다 — 다음에 띄울 때 다시 싣는다), `failed`(등록이 졌다)."""
    env = os.environ if env is None else env
    rows = {n: ("hung", _held_text(rec)) for n, rec, _d in held_skipped(env, plugins_dir)}
    again = {r.name for r in LAST_RESULTS if r.held}
    if _RELEASED:
        again |= _RELEASED & set(_find_enabled(env, plugins_dir, ..., [])[1])       # 그사이 끈 것은 다시 켜지지 않는다
    for n in again:
        rows.setdefault(n, ("again", ""))
    out = [(n, kind, why) for n, (kind, why) in rows.items()]
    out += [(r.name or os.path.basename(r.path.rstrip("/")), "failed", r.reason)
            for r in LAST_RESULTS if r.state == "failed" and not r.held and r.name not in rows]
    return sorted(out)


def report_held(emit=None, env=None, plugins_dir=None):
    """멈춰서 건너뛰는 플러그인마다 알림 한 건(`report` 와 같은 열쇠라 하루 한 번). 콘솔 밖 프로세스가 **싣기를 마친 뒤** 부른다 —
    싣는 도중에 알리면 발송처 싣기가 이 길로 다시 들어온다. 안 켠 것과 코드가 바뀐 것은 건너뛰는 것이 아니라 뺀다."""
    report([Result(n, "failed", _held_text(rec), d) for n, rec, d in held_skipped(env, plugins_dir)], emit or _emit_unseen)


@_one_at_a_time
def load_all(host, *, plugins_dir=None, env=None, configured=...):
    """찾고 켤 것만 싣는다. [Result](실패 포함). 실패는 stderr 에만 적는다 — 알림은 report."""
    global LAST_RESULTS, _ALL_RAN
    _ALL_RAN = True
    env = os.environ if env is None else env
    CONSOLE_CTX.update(host.context)
    results = []
    found, want = _find_enabled(env, plugins_dir, configured, results)
    for name in sorted(found):
        if name not in want:
            results.append(Result(name, "off", path=found[name]))
    for name in want:
        if name not in found:
            results.append(Result(name, "failed", "켤 목록에 있는데 못 찾았다"))
        else:
            results.append(_load_one(host, name, found[name]))
    for r in results:
        if r.state == "failed":
            print(_message(r), file=sys.stderr)
    LAST_RESULTS = results
    if "driver" in sys.modules:      # 진 플러그인이 콘솔 밖 길로 먼저 넣은 구동기는 뺀다(이슈 #20632)
        sys.modules["driver"].drop({r.name for r in results if r.state == "failed"})
    return results


def prepare_paths(env=None, plugins_dir=None):
    """켠 플러그인 디렉터리를 sys.path 끝에 얹고 돌려준다(이름 순). 등록은 안 한다.

    별도 프로세스(watch)가 플러그인 안 모듈을 평면 이름으로 import 하는 길이다.
    찾는 곳·켤 목록은 `load_all` 과 같다. 못 찾은 이름과 못 쓰는 디렉터리는 조용히 건너뛴다 —
    그 보고는 콘솔이 `load_all` 로 한다. 실린 모듈이 가려지는지 재는 `_check_shadow` 도 안 돈다 —
    별도 프로세스는 경로만 있으면 된다."""
    env = os.environ if env is None else env
    found, want = _find_enabled(env, plugins_dir, ..., [])
    dirs = [found[n] for n in want if n in found]
    for d in dirs:
        if d not in sys.path:
            sys.path.append(d)
    return dirs


@_one_at_a_time
def load_headless(kinds, env=None, plugins_dir=None, only=None):
    """켠 플러그인의 화면 밖 자리(`HEADLESS_KINDS` 중 `kinds`)만 넣는다(콘솔 밖 프로세스용).
    넣은 (이름, 종류) 목록을 돌려준다.

    batch·merge-worker·remind·calsync·watch 는 별도 프로세스라 콘솔의 `load_all` 이 넣은 것을
    못 본다. 발송처는 `notify._dispatch` 가, 배치 잡은 `batch.run_due` 가, tick 은 `tick.main` 이
    필요할 때 부른다. 동작(`"ops"`)은 동작을 쓰는 별도 프로세스가, 프롬프트 조각(`"pieces"`)은 배치 잡과 함께 `batch.run_due` 가
    (머지 워커에서는 `prompt_pieces.issue_chat` 이 처음 불릴 때) 부른다. 표(`"schema"`, 판 G)는 플러그인 표를
    쓰는 콘솔 밖 프로세스(calsync)가 부른다. 설정 항목(`"settings"`, 이슈 #20731)은 그 칸을 읽는 플러그인이 부르고, 구동기와는 함께
    실린다(`load_drivers`) — 넣은 뒤에는 `defaults.get` 이 콘솔과 같은 값을 낸다. 알림 해소 판정(`"resolvers"`, 이슈 #2355)은 거두기 쓸기(`retract.sweep`)를
    도는 tick 이 `tick.HEADLESS` 로 싣는다. 플러그인은 프로세스당 한 번 싣고(`_HEADLESS`), 종류마다 한 번 넣는다
    (`_APPLIED`) — 먼저 부른 쪽이 발송처만 원했어도 뒤에 배치를 원하면 그때 배치를 넣는다.
    `load_all` 이 실은 플러그인과 `load_all` 이 끈 플러그인(`_FAILED`)은 건너뛴다. 플러그인 하나의
    실패는 stderr 한 줄로 삼키고 `HEADLESS_FAILED` 에 (이름, 종류) 로 남긴다 — 켠 목록에 있는데 못
    찾은 것·못 실은 것·자리 검사에 걸린 것이다. 안 켠 플러그인은 남지 않는다.
    `only`(이름 집합)를 주면 켠 것 가운데 그 이름만 본다(`load_drivers`)."""
    env = os.environ if env is None else env
    bad = sorted(set(kinds) - set(HEADLESS_KINDS))
    if bad:
        raise ValueError(f"모르는 종류: {bad}")
    found, want = _find_enabled(env, plugins_dir, ..., [])
    if only is not None:
        want = [n for n in want if n in only]
    done = []
    for name in want:
        if name not in found:
            _headless_fail(name, kinds, "켤 목록에 있는데 못 찾았다")
            continue
        reg = _HEADLESS.get(name)
        if reg is None:
            reg, why = _exec_register(name, found[name])
            if reg is None:
                if why:
                    _headless_fail(name, kinds, why)
                continue
        for kind in kinds:
            if (name, kind) in _APPLIED:
                continue
            try:
                if kind == "sinks":
                    notify.register_sinks(reg.sinks)
                    notify.register_clearers(reg.sink_clears)
                elif kind == "batch":
                    _batch_check(reg.batches)
                    _batch_add(reg.batches)
                elif kind == "ticks":
                    _tick_check(reg.ticks)
                    _tick_add(reg.ticks)
                elif kind == "ops":
                    _ops_check(reg.ops)
                    _ops_add(reg.ops)
                elif kind == "backups":
                    _backups_check(reg.backups)
                    BACKUPS.extend((name, *b) for b in reg.backups)
                elif kind == "retention":
                    _retention_check(reg.retentions, unchecked=name)
                    RETENTIONS.extend((name, *r) for r in reg.retentions)
                elif kind == "timers":
                    _timers_check(reg.timers)
                    TIMERS.extend((name, *t) for t in reg.timers)
                    TIMER_NOTES.update(reg.timer_notes)
                elif kind == "schema":
                    schemas = [(name, sql, hook) for sql, hook in reg.schemas]
                    _schema_check(schemas)
                    _schema_add(schemas)
                elif kind == "settings":
                    _settings_check(reg.settings)
                    _settings_add(reg.settings)
                    SETTING_OWNER.update({spec.key: (name, found[name]) for spec, _group in reg.settings})
                elif kind == "resolvers":
                    # 종류가 발송처와 갈라져 있어 접두가 겹쳐도 이 종류만 실패로 남는다(발송처는 제 종류에서 따로 든다)
                    notify.register_resolvers(reg.notify_resolvers)
                elif kind == "far_reads":
                    _far_add("창구 읽기", FAR_READS, reg.far_reads)
                elif kind == "far_dos":
                    _far_add("부탁의 몸통", FAR_DOS, reg.far_dos)
                elif kind == "far_jobs":
                    pass        # `register(reg)` 가 `farjobs.register` 를 스스로 불렀다 — 여기서 더 넣을 것이 없다
                elif kind == "drivers":
                    _drivers_add([(name, o) for o in reg.drivers])
                else:
                    _pieces_check(reg.pieces)
                    _pieces_add(reg.pieces)
            except (Exception, SystemExit) as e:  # noqa: BLE001
                print(f"[plugin] {kind} 등록 실패: {name} — {_fail_why(e)}", file=sys.stderr)
                _headless_fail(name, (kind,), f"{kind} 등록 실패 — {_fail_why(e)}")
                continue
            _APPLIED.add((name, kind))
            HEADLESS_FAILED.pop((name, kind), None)
            done.append((name, kind))
    return done


def _headless_fail(name, kinds, why):
    for kind in kinds:
        if (name, kind) not in _APPLIED:
            HEADLESS_FAILED[(name, kind)] = why


def load_sinks(env=None, plugins_dir=None):
    """발송처만(판 A 의 이름 — `notify._load_plugin_sinks` 가 부른다). 넣은 발송처 이름 목록."""
    found_names = [n for n, k in load_headless(("sinks",), env, plugins_dir)]
    return [s for n in found_names for s, _ in _HEADLESS[n].sinks]


def _driver_dirs(env=None, plugins_dir=None, mark=DRIVER_MARK):
    """켠 플러그인 가운데 표식이 든 것 {이름: 디렉터리}."""
    return {n: d for n, d in config.enabled_plugin_dirs(env, plugins_dir).items()
            if os.path.isfile(os.path.join(d, mark))}


def far_read(name):
    """창구 읽기 `name` 의 `(함수, 까닭)` — 없으면 함수가 None 이고, 까닭은 켰는데 못 실은 플러그인의 것(안 켰으면 빈 글)이다. 처음 불릴 때 표식이 든
    켠 플러그인을 싣고, 못 실은 것은 다음 물음에 다시 해 본다."""
    return _far_of(name, FAR_READS, "far_reads", FAR_READ_MARK)


def far_do(name):
    """부탁의 몸통 `name` 의 `(함수, 까닭)` — `far_read` 와 같은 규칙이다."""
    return _far_of(name, FAR_DOS, "far_dos", FAR_DO_MARK)


def _far_of(name, table, kind, mark):
    if name not in table:
        only = set(_driver_dirs(plugins_dir=PLUGINS_DIR, mark=mark))
        if only:
            load_headless((kind,), only=only)
        if name not in table:
            return None, " · ".join(f"{n}: {HEADLESS_FAILED[(n, kind)]}" for n in sorted(only) if (n, kind) in HEADLESS_FAILED)
    return table[name], ""


def load_drivers(env=None, plugins_dir=None):
    """콘솔 밖 프로세스에서 구동기 플러그인만 싣는다(이슈 #20632) — `driver.others()` 가 처음 불릴 때 한 번 부른다. 그 플러그인의 설정 항목도
    먼저 넣는다 — 구동기는 물음마다 다른 스레드에서 도니 그때 실으면 싣는 잠금을 쥔 쪽을 기다린다. 구동기를 넣은 플러그인 이름 목록. 표식이 든 것이 없으면 폴더 목록만 읽고 끝나고, 표식 없는 플러그인의 `plugin.py` 는 실행하지 않는다. `load_all` 이 돈
    콘솔에서는 하지 않는다 — 그쪽이 이미 넣었거나 껐다."""
    if _ALL_RAN:
        return []
    only = set(_driver_dirs(env, plugins_dir))
    return [n for n, k in load_headless(("settings", "drivers"), env, plugins_dir, only=only) if k == "drivers"] if only else []


def _unmarked_driver(name, d):
    """표식 없이 `reg.driver` 를 부르는 플러그인인가 — 콘솔 밖에서는 싣지 않으므로 실패 기록이 없으면 `plugin.py` 글로 본다."""
    whys = [r.reason for r in LAST_RESULTS if r.name == name] + [w for (n, _k), w in list(HEADLESS_FAILED.items()) if n == name]
    if any(MARK_WHY in w for w in whys):
        return True
    try:
        with open(os.path.join(d, "plugin.py"), encoding="utf-8") as f:
            return re.search(r"^[^#\n]*\breg\.driver\(", f.read(), re.M) is not None
    except (OSError, UnicodeDecodeError):
        return False


def driver_failures(env=None, plugins_dir=None):
    """켰는데 못 실은 구동기 플러그인의 사유 한 줄(`이름: 까닭`), 없으면 빈 글 — 발사 거절 글이 싣는다. 못 찾은 이름은 무엇을 넣는
    플러그인인지 알 수 없으므로 모두 적는다."""
    found, want = _find_enabled(os.environ if env is None else env, plugins_dir, ..., [])
    failed = {r.name: r.reason for r in LAST_RESULTS if r.state == "failed"}
    marked, busy = _driver_dirs(env, plugins_dir), registering()
    out = []
    for n in want:
        if n not in found:
            why = "켤 목록에 있는데 못 찾았다"
        elif n in marked:
            why = HEADLESS_FAILED.get((n, "drivers")) or failed.get(n) or ("아직 싣는 중이다" if n in busy else "")
        else:
            why = MARK_WHY if _unmarked_driver(n, found[n]) else ""
        if why:
            out.append(f"{n}: {why}")
    return " · ".join(out)


def _check_api(mod):
    """플러그인이 적은 계약 판(`API = 1`)이 받는 판인지 잰다 — 줄이 없으면 옛날처럼 싣는다. 안 맞으면 `ValueError` 라
    싣는 자리의 `except` 가 그 플러그인만 끈다(`register` 를 부르기 전이라 반쯤 등록되지도 않는다, 이슈 #20434 판 3)."""
    if not hasattr(mod, "API"):
        return
    why = plugin_api.api_problem(mod.API)
    if why:
        raise ValueError(why)


def _exec_register(name, d):
    """`(Reg, None)` 또는 `(None, 사유)`. 사유가 None 이면 실패가 아니다(콘솔이 이미 실었다).
    가림 검사(`_check_shadow`)도 `_load_one` 과 같이 한다 — 옛 최상위 파일이 플러그인 모듈을 가리면
    콘솔 밖에서도 끈다(가려진 모듈로 반쯤 도는 것보다 실패로 드러나는 편이 낫다)."""
    if name in _FAILED:
        # load_all 이 껐다 — 여기서 다시 실으면 검사를 건너뛴 반쪽 등록이 된다
        return None, "콘솔 등록(load_all)이 껐다"
    if f"wdplugin_{name}" in sys.modules and name not in _HEADLESS:
        # load_all 이 실었다 — 그쪽이 이미 넣었다. 아니면 이 스레드가 등록하는 중이다(`registering`) — 바깥 호출이 마저 넣는다
        return None, None
    why = _held_why(name, d)
    if why:
        print(f"[plugin] 건너뜀: {name} — {why}", file=sys.stderr)
        return None, why
    added = d not in sys.path
    if added:
        sys.path.append(d)
    modname = f"wdplugin_{name}"
    try:
        with _limit(name, d):
            spec = importlib.util.spec_from_file_location(modname, os.path.join(d, "plugin.py"))
            mod = importlib.util.module_from_spec(spec)
            sys.modules[modname] = mod
            spec.loader.exec_module(mod)
            _check_api(mod)
            register = getattr(mod, "register", None)
            if not callable(register):
                raise TypeError("plugin.py 에 register(reg) 가 없다")
            reg = Reg(name, places_later=True)     # `retention` 을 안 넣는 프로세스는 보관 대장을 싣지 않는다
            register(reg)
            _check_shadow(d)
            _mark_check(reg, d)
    except (Exception, SystemExit) as e:  # noqa: BLE001 — 한 플러그인의 실패가 다른 일을 막으면 안 된다
        sys.modules.pop(modname, None)
        if added:
            sys.path.remove(d)
        why = _fail_why(e)
        print(f"[plugin] 등록 실패: {name} — {why}", file=sys.stderr)
        return None, why
    _HEADLESS[name] = reg
    return reg, None


def _load_one(host, name, d):
    why = _held_why(name, d)
    if why:
        _FAILED.add(name)
        return Result(name, "failed", why, d, held=True)
    added = d not in sys.path
    if added:
        sys.path.append(d)
    modname = f"wdplugin_{name}"
    try:
        with _limit(name, d):
            spec = importlib.util.spec_from_file_location(modname, os.path.join(d, "plugin.py"))
            mod = importlib.util.module_from_spec(spec)
            sys.modules[modname] = mod
            spec.loader.exec_module(mod)
            _check_api(mod)
            register = getattr(mod, "register", None)
            if not callable(register):
                raise TypeError("plugin.py 에 register(reg) 가 없다")
            reg = Reg(name)
            register(reg)
            rows = [host.route(p, name) for p in reg.pages]
            for method, table in host.tables.items():
                mine = [r for r in rows if r.method == method]
                _check_pred_samples(routes.Registry(table.routes() + mine), mine)
            host.check_menu(reg.menus)
            host.check_links(reg.links)
            _letters_check(reg)
            taken = sorted(set(reg.providers) & set(host.providers))
            if taken:
                raise ValueError(f"제공자 자리를 이미 누가 차지했다: {taken}")
            _check_shadow(d)
            _mark_check(reg, d)
            drivers = [(name, o) for o in reg.drivers]
            host.check_drivers(drivers)
            host.check_batch(reg.batches)
            host.check_ticks(reg.ticks)
            host.check_ops(reg.ops)
            host.check_pieces(reg.pieces)
            _search_check(reg.search_sources, host.search_sources)
            _backups_check(reg.backups, host.backups)
            _retention_check(reg.retentions, host.retentions)
            _timers_check(reg.timers, host.timers)
            _views_check(name, reg.views, host.views)
            _scope_check(reg)
            schemas = [(name, sql, hook) for sql, hook in reg.schemas]
            host.check_schema(schemas)
            host.check_settings(reg.settings)
            scripts = _read_page_scripts(name, d, reg.page_scripts)
            host.check_resolvers(reg.notify_resolvers)          # 넣기 전에 검사 — 접두가 겹치면 발송처도 안 든다(이슈 #2355)
            host.register_sinks(reg.sinks)
            # 거두기 함수는 발송처 뒤에 넣는다 — 이름이 이 플러그인 발송처라(`Reg.sink_clear`) 발송처가 들어갔으면 남과
            # 겹칠 수 없다. 발송처가 거절되면 거두기도 안 든다.
            host.register_clearers(reg.sink_clears)
            host.register_resolvers(reg.notify_resolvers)       # 알림 해소 판정(이슈 #2355) — 위에서 검사했다
    except (Exception, SystemExit) as e:  # noqa: BLE001 — 어떤 실패든 이 플러그인만 끈다
        sys.modules.pop(modname, None)
        if added:
            sys.path.remove(d)
        _FAILED.add(name)
        return Result(name, "failed", _fail_why(e), d)
    _FAILED.discard(name)
    for r in rows:
        host.tables[r.method].add(r)
    host.add_menu(reg.menus)
    MENU_OWNER.update({m.path: (name, d) for m in reg.menus})
    host.add_links(reg.links)
    host.providers.update(reg.providers)
    host.add_batch(reg.batches)
    host.add_ticks(reg.ticks)
    host.add_ops(reg.ops)
    host.add_pieces(reg.pieces)
    for slot, fn in reg.fragments:
        host.fragments[slot].append((name, fn))
    for kind, list_fn, read_fn, prefix in reg.search_sources:
        host.search_sources[kind] = (name, list_fn, read_fn, prefix)
    host.backups.extend((name, *b) for b in reg.backups)
    host.retentions.extend((name, *r) for r in reg.retentions)
    host.timers.extend((name, *t) for t in reg.timers)
    host.timer_notes.update(reg.timer_notes)
    _views_add(name, reg.views, host.views)
    host.add_schema(schemas)
    host.add_settings(reg.settings)
    SETTING_OWNER.update({spec.key: (name, d) for spec, _group in reg.settings})
    host.add_drivers(drivers)
    host.add_scripts(scripts)
    _scope_skips_add(host, reg.scope_skips)
    _scope_follows_add(host, reg.scope_follows)
    _APPLIED.update((name, k) for k in HEADLESS_KINDS)
    return Result(name, "loaded", path=d)


def _scope_skips_add(host, prefixes):
    """`reg.scope_skip` 접두를 넣는다 — 형식은 `Reg.scope_skip` 이 이미 쟀다. Host 가 자리를 주지 않으면 `scope.add_other_repo`.
    빼는 길은 없다 — 플러그인은 기동 때 한 번 실리므로 `scope._PLUGIN_OTHER` 는 줄지 않는다. 다시 싣기·끄기를 기동 밖에서 열면 여기서 함께 뺀다."""
    add = host.add_scope_skips
    for p in prefixes:
        (add or scope.add_other_repo)(p)


def _scope_check(reg):
    """`scope_follow`·`scope_skip` 을 넣기 전에 이미 실린 것(핵심 `OTHER_REPO`·다른 플러그인의 skip·follow)과 겹치는지 잰다 — 넣는 자리
    (`_scope_follows_add`)는 `_load_one` 의 try 밖이라 거기서 터지면 이 플러그인만 끄지 못하고 콘솔 기동이 깨진다(판 3 리뷰 Important)."""
    for path, _ in reg.scope_follows:
        if scope.other_repo(path):
            raise ValueError(f"repo= 를 다른 뜻으로 읽는 경로는 따라가는 화면이 못 된다: {path}")
        if scope.follow_screen(path) and path not in (p for p, _ in scope.plugin_follow()):
            raise ValueError(f"따라가는 화면 아래 경로가 겹친다: {path}")
        if path in (p for p, _ in scope.plugin_follow()):
            raise ValueError(f"따라가는 화면이 겹친다: {path}")
    for p in reg.scope_skips:
        if any(f == p or f.startswith(p + "/") or p.startswith(f + "/") for f, _ in scope.plugin_follow()):
            raise ValueError(f"따라가는 화면과 repo= 를 다른 뜻으로 읽는 경로가 겹친다: {p}")


def _scope_follows_add(host, pairs):
    """`reg.scope_follow` 의 (경로, 이름)을 넣는다 — Host 가 자리를 주지 않으면 `scope.add_follow_screen`. 빼는 길은 `_scope_skips_add` 와 같은
    까닭으로 없다."""
    add = host.add_scope_follows
    for path, label in pairs:
        (add or scope.add_follow_screen)(path, label)


def _letters_check(reg):
    """한 플러그인이 메뉴와 바로가기에 같은 단축키 글자를 주면 거절한다. `check_menu` 와 `check_links` 는 각각 이 플러그인을 넣기
    전 표와 견주어 둘 다 통과하고, 메뉴를 넣은 뒤의 `add_links` 가 try 밖에서 던져 콘솔 기동이 깨진다(이슈 #20434)."""
    both = sorted({m.hotkey for m in reg.menus if m.hotkey} & {x.hotkey for x in reg.links if x.hotkey})
    if both:
        raise ValueError(f"메뉴와 바로가기가 같은 단축키 글자를 쓴다: {', '.join(map(repr, both))}")


def _check_shadow(d):
    """이 디렉터리의 모듈 이름으로 이미 실린 것이 다른 파일이면 던진다."""
    real = os.path.realpath(d)
    for entry in os.listdir(d):
        stem, ext = os.path.splitext(entry)
        if ext != ".py" or stem == "plugin":
            continue
        mod = sys.modules.get(stem)
        where = os.path.realpath(getattr(mod, "__file__", "") or "") if mod else ""
        if mod is not None and os.path.dirname(where) != real:
            raise ImportError(f"{stem} 가 {where or '(내장)'} 에서 실렸다 — "
                              f"같은 이름의 다른 파일이 플러그인 모듈을 가린다")


def _message(r):
    return f"플러그인 꺼짐: {r.name or r.path} — {r.reason}"


def report(results, emit=None, today=None):
    """실패마다 알림함에 한 건씩 남긴다(같은 플러그인은 하루 한 번). 알림이 죽어도 던지지 않는다."""
    emit = emit or _emit
    day = today or time.strftime("%Y-%m-%d")
    for r in results:
        if r.state != "failed":
            continue
        try:
            emit(r, _message(r), f"plugin-fail:{r.name or r.path}:{day}")
        except Exception as e:  # noqa: BLE001 — 알림이 죽어도 콘솔은 뜬다
            print(f"플러그인 실패를 알림함에 못 남겼다: {e}", file=sys.stderr)


def _emit_unseen(r, msg, dedup):
    """오늘 이미 알렸으면 부르지 않는다 — `emit` 의 dedup 도 같은 판정이지만 막힌 행을 원장에 하나씩 더 쌓는다. 배치는 10분마다
    부르므로 그대로 두면 하루에 「중복」 행이 140개 넘게 든다(`workspan._send_end` 와 같은 까닭)."""
    import tracker
    conn = tracker.connect()
    try:
        if notify._seen(conn, dedup, notify._now()):
            return
    finally:
        conn.close()
    _emit(r, msg, dedup)


def _emit(r, msg, dedup):
    import notify
    # 종류 기본은 기록이라 이상 갈래(`lane`)로 올린다(이슈 #20415 판 3)
    notify.emit("other", f"플러그인 꺼짐: {r.name or r.path}", body=r.reason[:400], url="/settings#sec-skipped",
                prio=4, dedup=dedup, tags=["warning"],
                lane="alert", about=(r.name or os.path.basename(str(r.path or "")) or "플러그인")[:40],
                gist="플러그인이 실패해 꺼졌다 — 콘솔은 떴다")

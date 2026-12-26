# 머지 큐 게이트·배포·시점 정본

이 문서는 관제소 머지 큐가 저장소마다 무엇을 검사하고, 머지한 것을 언제 어디로 내보내는지(배포·push·발행·야간 시험)를 한곳에 적은 정본이다(이슈 #20165).
다른 문서가 같은 내용을 적으면 이 문서를 가리키고, 어긋나면 이 문서와 코드가 이긴다. 다만 **저장소 작업의 시각과 켜고 끄기의 정본은 설정 화면 「머지 큐」 카드(`/settings#merge-<키>`, 값은 tracker.db `batch_schedule`)** 이다.
이 문서에 적은 시각은 2026-12-09 에 배치 화면(`/batch`)에서 읽은 값이다. 선언의 `when`(`batch.sync_repo_jobs`, `batch.py:1158-1231`)과 플러그인 카탈로그의 시각(`batch.ensure_catalog_jobs`, `batch.py:792`)은 처음 심을 때만 쓰인다.

1장은 지금 방식이다. 모든 줄은 2026-12-09 실측이고 파일:줄을 단다(관제소 저장소는 저장소 상대 경로, 다른 저장소는 `EdgeSquare:`·`claude-home:` 를 앞에 붙인다).
줄 번호는 관제소 main `e2338b99`, EdgeSquare develop 12-09 기준이다 — 코드가 바뀌면 줄은 밀리니 함수·키 이름으로 찾는다.
2장은 지금 방식에서 서로 어긋난 서술이다. 3장은 개선 방향이고, 갈림길은 이슈 #20165 결정으로 정한다.

## 1. 지금 방식

### 1.1 한눈에

| | 관제소(`watchdog`) | EdgeSquare(`edge`) | claude-home(`claude`) |
|---|---|---|---|
| 기준 브랜치 | main | develop | main |
| 요청마다 게이트 | 짧은 점검 `bin/claude-test --only precheck`, 타워에서 600초. 위험 경로면 전체 시험 먼저 — 타워에서, 시한 2400초(넘기면 보류) | `bin/esq-test` 를 원격(등록 PC)에서, 마감 3300초. 세 표지 | `scripts/claude-home-test` |
| 게이트 빨강 | 진 시험을 main 에서 다시 돈다. main 도 지면 머지, main 은 통과면 그 요청만 실패하고 수리 세션. 큐는 서지 않는다 | 그 저장소 줄이 선다(정지와 수리 세션) | 그 저장소 줄이 선다 |
| 머지 뒤 배포 | `bin/deploy-console`, 워커 패스 끝에 한 번. 실패하면 저절로 되돌린다 | 없음. 다만 post-merge 훅이 관제소 기계의 실행 중 슬롯을 다시 띄운다 | 없음(노트북 대시보드 반영 훅만) |
| push | 머지 패스 끝에 바로(`how="direct"`) | 평일 07:00·12:00·18:00 배치 세션이 게이트 초록 SHA 를 민다 | 머지 패스 끝에 바로 |
| 그 밖 시점 | 3시간마다 main 전체 시험, 초록이면 공개 저장소 발행 | 배치 게이트 미리 돌리기(회차 40분 전), 143 야간 전체 레인(00~04시), 143 검토 슬롯은 push 뒤 5~10분에 따라감 | — |
| 머지 양(12-02~12-08, first-parent 커밋 수) | 하루 8~55 | 하루 3~30 | 재지 않음 |

넷째 저장소인 포크 `edge-vapid`(EdgeSquare-vapid)도 같은 큐를 탄다 — 1.6 에 따로 적는다.

### 1.2 머지 워커의 한 패스

- 머지 워커는 `merge-worker.timer` 가 5분마다(`systemd/merge-worker.timer.in:8-9`) `merge_worker.py --tick` 으로 띄운다. 등록 API 는 그 저장소만 `--drain --repo` 로 곧바로 띄운다(`merge_worker.py:5142-5145`).
- 패스 하나의 벽시계 상한은 90분이고 유닛 `TimeoutStartSec` 와 같다(`merge_worker.py:132`, `systemd/merge-worker.service.in:31`). 넘치면 남은 행은 다음 tick 몫이다(`merge_worker.py:1017`).
- 당긴 요청(bump)이 먼저고 나머지는 들어온 순서대로 집는다(`merge_worker.py:947-981`, `tracker.py:5072-5073`). 정지된 저장소는 건너뛰되, 정지를 건 이슈의 수리 행만 집는다(`merge_worker.py:991-1006`).
- 등록 API 는 이슈의 방향이 사람 승인을 받는 것인데 승인이 없으면 409 로 거절하고 승인을 청할 명령을 돌려준다(이슈 #20611). `/merge` 의 승인·재시도 단추도 같은 막이를 지나고, 이미 줄에 선 요청은 워커가 다시 묻지 않는다. 대신 사람이 승인을 거두면 그 승인으로 선 요청을 그때 줄에서 내린다(이미 도는 것은 두고 이슈 로그에 적는다). 방향이 빈 이슈를 세션이 등록하면 그 세션이 발사된 이슈의 방향으로 막는다. 규칙은 [`console-screens.md`](console-screens.md) 「방향 다섯과 승인」이다.
- 게이트는 기준 브랜치 끝에서 `.worktrees/_gate-<브랜치>` 를 detached 로 파고 `merge --no-ff` 로 만든 머지 커밋 M 위에서 돈다. 초록이고 기준이 그대로면 기준을 M 으로 fast-forward 한다(`merge_worker.py:2721-2900`, `3738-3771`).
- 보류 경로(`[merge] hold_paths`)에 걸리면 실패가 아니라 보류다. 지금 claude-home 만 선언했다(`projects/**/*.jsonl`, `claude-home:.watchdog/repo.toml` `[merge]`; 판정 `merge_worker.py:1553-1571`).
- 패스 끝에 락을 쥔 채 차례대로 ① 배포 ② push ③ 머지 뒤 작업(`[[on.merge]]`) ④ 배포 되돌림 처리를 한다(`merge_worker.py:1097-1117`). 배포가 실패해도 push 는 친다.

### 1.3 관제소 저장소

**게이트.** 선언은 `.watchdog/repo.toml` `[gate]`·`[gate.quick]` 다. `[gate.remote]` 는 걷었다(이슈 #20228 판 4).

- 요청마다 짧은 점검 `bin/claude-test --only precheck` 만 돈다(시한 600초, `.watchdog/repo.toml:20-26`). 짧은 점검은 `PRECHECK` 의 시험(2026-12-24 에 키 41개, 이슈 #20708 이 main 에서 자주 지는 기대 값 시험 10개를 넣었다)과 `PRECHECK_PERSONAL`, pubgate 레인이다(표는 `bin/claude-test` — 수는 거기가 정본이다). 짧은 점검은 늘 타워(머지 워커가 도는 머신)에서 돈다 — 게이트 명세 사본에서 `remote` 를 뗀다(`merge_worker._gate_copy(light=True)`).
- **화자 식별 시험은 `spk` 레인이 따로 돈다**(이슈 #20520, `bin/claude-test` `run_spk`). numpy·torch 가 든 `~/.watchdog/spk-venv` 의 파이썬으로만 돌아 다른 레인이 못 모은다. 짧은 점검에서는 `plugins/meetings/spk/` 나 그 실행 파일 둘(`SPK_PATHS`)을 고친 요청만 돌고, 전체 시험에서는 늘 돈다. 지면 다른 레인처럼 빨강이다. venv 가 없는 머신(등록 PC, 공개 레포 클론)은 `[claude-test] spk : 건너뜀 · …` 줄을 찍고 판정은 바꾸지 않는다 — 그래서 선언 `marks` 에 넣지 않는다. main 점검의 전체 시험이 다른 PC 로 간 차례에는 spk 를 재지 않는다.
- **DB 문을 지나는 시험은 `door` 레인이 돈다**(이슈 #20676, `bin/claude-test` `run_door`). DB 를 많이 쓰는 시험 여섯 파일(`DOOR_TESTS`)을 진짜 문을 거쳐 한 번 더 돈다. 전체 시험의 맨 끝에서만 돌고 1분 남짓이다. 선언 `marks` 에는 없지만 지면 빨강이다. 문(`dbdoor.py`)이나 `tracker.connect` 를 고쳤으면 `bin/claude-test --door` 로 모든 레인을 문으로 돈다. 그 판에서 문을 끄고 도는 시험은 `tests/door_direct.txt` 에 까닭과 함께 적는다. 문의 결함은 거기 적지 않는다.
- 바뀐 파일이 `full_paths`(머지 워커와 그 차례를 주는 파일, 배포·게이트 자체 파일과 `systemd/**`)에 걸리거나, 시험 밖 `.py` 의 바뀐 줄이 `full_grep`(DB 스키마 꼴)에 걸리면 전체 시험을 먼저 받는다. 못 재도 전체 시험이다(`merge_worker.py:1574-1589`). 전체 시험 시한은 2400초다(`[gate] timeout`).
- **게이트 전체 시험은 타워다**(이슈 #20228 판 4, 결정 20228.30 의 갈림길 4 1안). 선언에 `[gate.remote]` 가 없어 워커가 원격 갈래를 켜지 않고(`merge_worker._remote_enabled`) 전체 시험을 타워에서 시한 2400초로 돈다. 까닭: 노트북 실측에서 PC 의 전체 시험은 임시 자리를 tmpfs 로 옮겨도 pytest 레인이 900초를 넘겼고(전체 1090초), 워커 한 패스(90분 벽시계, `DRAIN_WALL_SEC`)는 요청마다 4200초(`repo_request_wall`)와 패스 끝 여유 900초(`pass_end_reserve`)를 떼어 두므로 PC 마감에 맞춰 시한을 더 올릴 자리가 없다.
- **전체 시험이 시한에 끊기면 빨강이 아니라 보류다**(이슈 #20631). 통과한 판이 바쁜 날 타워에서 13~22분이라 pytest 레인 시한은 2100초(`bin/claude-test` `PYTEST_TIMEOUT_SEC`), 게이트 시한은 2400초로 둔다. 진 레인이 모두 pytest 시한에 끊긴 것이면 `bin/claude-test` 가 `판정 : RED(시한에 끊김)` 과 종료코드 124 로 알리고, 워커가 시한에 통째로 끊은 판도 같다. 다음 차례에 다시 돌고, 세 번 이어지면 요청을 내린다(수리 세션은 안 뜬다). 다른 까닭으로 진 레인이 하나라도 있으면 빨강이다.
- **요청 하나의 벽시계 4200초**는 짧은 점검에서 멈춘 앞 판 600 + base 다시 돌기 600 + 끝까지 도는 판 2400 + base 다시 돌기 600 이다. 앞 판이 짧은 점검의 시한(600초)보다 오래 돌았으면 둘째 판을 돌지 않고 보류해 이 셈을 지킨다(`merge_worker._gate_quick`).
- **전체 시험 앞에서 임시 자리를 잰다**(이슈 #20354, `tmpsweep.room_for_full`). 임시 폴더의 여유가 6 GiB 보다 적으면, 배치 잡 「임시 폴더 정리」가 켜져 있을 때 그 자리에서 한 번 정리하고 다시 잰다. 그래도 모자라면 요청은 빨강이 아니라 `대기: 자리 부족` 으로 남아 다음 패스가 다시 집는다(보류 3회에 세지 않는다). main 점검은 「못 쟀다」로 끝나 다음 차례가 다시 잰다. 짧은 점검과 PC 로 보낸 시험 앞에서는 재지 않고, 재다 난 오류는 시험을 막지 않는다.
- **`[gate.remote]` 를 되살리면 PC 로 간다 — 판 3 꼴은 그대로 남지만 시한은 맞춰야 한다.** 그 절(`client = "bin/pc-run"`, `args = ["claude-test", "--priority", "merge", "--wait", "--deadline", "1170"]`, `local_share = 600`)을 되살리는 커밋 하나면 워커가 `bin/pc-run claude-test … --label "merge #<번호> <브랜치>"` 로 보내고(`merge_worker.py` `_run_remote_gate`), 69(「PC-RUN 인프라 실패 — …」)는 빨강이 아니라 남은 예산이 600초보다 클 때만 타워에서 머지 자리 `M` 을 잡고 한 번 돈다(`_after_remote_failure`). 실패는 `bin/pc-run` 의 헬스 체크(닿음·유닛이 살아 있음·안 받게 됨)가 가른다. **적힌 그대로 되살리면 마감이 너무 짧다** — PC 안의 pytest 레인 시한은 2700초(`PYTEST_TIMEOUT_PC_SEC`, 아래 main 점검 줄)인데 마감이 1170초라, 레인이 끊기기 전에 69 로 끝나고 타워 판은 남은 1230초만 받는다. 거기서도 못 끝내면 보류이고 시험 이름은 남지 않는다. 되살릴 때는 PC 레인 시한이 마감 안에, 마감이 게이트 시한 안에 들게 맞춘다. 게이트 시한을 올리면 위 「요청 하나의 벽시계」가 함께 커진다. 전제가 하나 더 있다. 무거운 시험 줄(아래 「한 줄」)이 켜진 동안 `[gate.quick]` 과 `[gate.remote]` 를 함께 쓰면 둘째 판(끝까지 도는 전체 시험)이 이미 닫힌 차례표를 다시 쓴다. 되살리기 전에 그 갈래부터 고친다(이슈 #20701).
- **종류 선언의 `tower = false` 와 `--ref`(판 6).** `tower = false` 인 종류는 타워 자리가 후보가 아니라 등록한 다른 PC 에만 간다. 받을 PC 가 없으면 머지 우선순위와 배치는 69(「PC-RUN 인프라 실패 — …」, 빨강 아님)로 끝나고 세션은 부른 자리에서 돈다. `bin/pc-run <종류> --ref <sha>` 는 작업본 대신 그 커밋을 PC 에만 보내므로 타워 자리와 「여기서 돈다」를 못 쓰고(한 줄이 켜졌고 종류에 `here_cmd` 가 있으면 아래 「한 줄」의 「커밋을 정해 부른 실행」대로 이 머신 차례도 받는다), PC 로 못 가면 머지와 배치는 늘 69, 세션은 사용법 오류 rc 2 다(시작 전 인자 오류 — 형식·없는 커밋·없는 종류 — 도 배치·세션은 rc 2, 머지는 69). 정리하면 머지와 배치는 PC 가 못 받을 때(`tower = false` 종류, 또는 어느 종류든 `--ref`) 69 이고, rc 2 는 인자 오류와 `--ref` 세션의 「여기서 돈다」뿐이다. 칸 전체의 뜻은 [`deploy.md`](deploy.md) 「무거운 실행 보내기」.
- **배치는 PC 자리를 기다린다**(이슈 #20631). 타워를 못 쓰는 배치(`tower = false` 종류나 `--ref`)는 받을 PC 에 빈 자리나 메모리만 없거나 과부하일 때 바로 69 로 끝나지 않고 설정 `pc.batch_wait`(공장값 30분, 0 이면 안 기다림)까지 기다렸다가 다시 고른다. 기다린 시간은 마감에 세지 않는다. 그동안 나중에 온 세션과 배치 시험은 그 PC 로 가지 않고, 머지 게이트의 몫과 차례는 그대로다. PC 가 꺼졌거나 빠졌거나 사이트 값이 없으면 기다리지 않는다. 기다리던 PC 가 안 닿으면 2분 이어질 때 접는다. 기다리는 실행은 이슈 목록, 머지 큐, 현황 PC 탭에 「lg 자리 기다림 · 3분」으로 보인다(`pcrun.wait_room`·`pcwait`).
- **PC 를 고르는 차례**(이슈 #20545·#2596). 무거운 실행은 도는 실행이 없는 PC 로 먼저 가고, 비기면 안 바쁜 PC, 그래도 비기면 등록 차례(타워 먼저)다. 머지, 세션, 배치가 같다. 5분 부하만 보면 막 끝난 게이트의 여운으로 바쁘게 보이는 빈 PC 를 두고 시험이 도는 PC 로 간다(12-21 머지 3108 이 그렇게 시한을 넘겼다). 타워는 pc-run 밖의 일로도 바쁘니, 바쁘면 도는 실행이 있는 것으로 친다. 바쁨은 5분 부하가 코어당 30% 이상인 것이다(설정 `pc.busy_load`, 0 이면 부하는 안 본다). EdgeSquare 머지 요청이 큐에 있으면 `claude-test`·`live` 는 다른 PC 한 대를 비워 둔 채로만 간다(`pcrun.reserved`, 결정 20545.4). 게이트가 도는 PC 와 하나 남은 빈 PC 로는 안 가고, 둘 다 비었으면 등록 차례가 앞인 PC 를 남긴다. 받는 다른 PC 가 한 대뿐이면 그리로 가지 않는다. 타워가 과부하여도, `--pc` 로 집어도 같다(설정 `pc.keep_for_merge`). 멈춘 큐의 기다리는 요청은 세지 않는다. 세션이 부른 전체 시험은 `--here` 를 붙여도 이 길로 간다 — 꼭 그 자리면 `WATCHDOG_TEST_HERE=1` 이다.
- **전체 시험은 머지 게이트에 PC 를 비켜 준다**(결정 20545.2). 이미 PC 에서 도는 전체 시험 때문에 EdgeSquare 게이트가 메모리 부족으로 거절되면, 게이트 쪽 pc-run 이 원장에 그 PC 를 기다린다고 적고 90초까지(`pcrun.YIELD_WAIT_S`) 다시 보내 본다. 전체 시험 쪽은 30초마다 원장을 보다가 그 표시가 서면 멈추고 타워에서 처음부터 다시 돈다. 비켜 주는 것은 타워에서도 도는 종류뿐이고, 다른 PC 가 게이트를 받으면 아무도 멈추지 않는다. 90초 안에 자리가 안 나면 게이트는 예전처럼 타워로 물러난다. 설정 `pc.keep_for_merge` 를 끄면 이 일도 없다.
- **main 점검은 타워의 게이트 전체 시험과 겹치지 않는다**(이슈 #20545, 12-18 머지 3030 이 겹쳐 시한에 걸렸다). 머지 워커가 타워에서 전체 시험을 도는 동안 표지 잠금(`~/.watchdog/pcrun-slots/gate.lock`, `pcrun.gate_mark`)을 쥐고, 배치 우선순위 pc-run 은 그동안 타워 자리를 잡지 않는다. 받을 다른 PC 가 있으면 그리로 가고, 없으면 20분까지(`pcrun.GATE_WAIT_S`, 남은 마감에서 한 벌 몫 `RUN_SHARE_S` 는 남긴다) 기다린다. 점검이 먼저 돌던 때 온 게이트는 기다리지 않으니 그때는 여전히 겹친다.
- **main 점검은 과부하인 타워로 바로 떨어지지 않는다**(이슈 #20687). 12-23~24 에 lg 가 차 있거나 머지 몫으로 비워지면 부하가 코어의 3~4배인 타워에서 돌다 시한에 끊겼고, 「못 쟀다」가 이어져 공개 발행이 하루 가까이 멈췄다. 타워가 과부하(15분 부하가 코어당 1.5 초과 등, `pcs.overloaded`)면 배치 pc-run 은 위 「배치는 PC 자리를 기다린다」와 같은 길로 받을 PC 를 기다린다. 한도는 설정 `pc.batch_wait` 와 20분(`pcrun.GATE_WAIT_S`) 가운데 짧은 쪽이고, 타워의 과부하가 풀리면 바로 다시 고른다. 다 기다려도 자리가 없거나 기다릴 PC 가 없으면 예전처럼 타워에서 돈다. 기다린 시간은 마감에 세지 않으므로 `maincheck` 이 보낸 명령의 시한에 그만큼(`PCRUN_WAIT_S`)을 더 준다.
- **PC 로 보내기를 끄는 법.** 파일 `~/.watchdog/pcrun-off` 를 만들면 `bin/pc-run` 이 PC 로 안 간다(원장에는 「원격 안 감」으로 남는다, `config.PCRUN_OFF`). main 점검과 세션 전체 시험이 그 자리에서 돌고, `[gate.remote]` 를 되살린 때는 워커도 원격 갈래를 건너뛴다(`merge_worker._remote_enabled`). 지우면 다시 켜진다. 옛 remote-run 의 끄기 표지·설정 파일·세마포어 a 는 판 6 에서 걷었다 — 워커는 더 읽지 않는다.
- **한 줄**(이슈 #20701). 설정 `line.on` 을 켜면 무거운 시험이 관제소 하나의 줄에 서서 PC 마다 하나씩 돈다. 공장값은 끔이고 설정 화면에서 켠다. 차례의 규칙은 설계서 `specs/2026-12-24-one-line-20701-design.md` 가 정본이다. 꺼져 있으면 지금까지처럼 돈다. 지금 도는 것, 차례, 기다리는 까닭은 머지 큐 화면 맨 위 「무거운 시험 줄」(`/merge#line`)에서 본다. 화면의 읽는 법은 [`console-screens.md`](console-screens.md) 「무거운 시험 줄」이다.
  - **누가 붙어 기다리나.** 세션과 배치의 `bin/pc-run` 은 떠 있는 채로 차례를 묻는다. 머지 워커, 선언에 `line` 칸이 있는 배치 작업, 발행은 원장 `pc_run` 에 자리(`waiter`)를 두고 떠난다. 콘솔의 펌프(`linepump`, 10초마다)가 대신 차례를 묻고, 불리면 머지 워커나 배치 작업을 띄운다.
  - **머지.** 전체 시험은 자리를 받은 요청만 돈다. 짧은 점검과 게이트 기록이 초록인 요청은 줄에 서지 않아, 한 저장소의 짧은 점검 요청은 줄에서 기다리는 앞 요청을 지나간다. 이 머신으로 불리면 `heavy.lock` 을 혼자 쥐고 돌고, 다른 PC 로 불리면 그 차례표로 `pc-run` 을 부른다. `[gate.remote]` 가 없는 저장소(관제소)는 타워 차례만 받는다. 줄이 켜지면 전체 시험은 `pc-run` 의 69 뒤에 로컬로 물러나지 않고 보류다. `pc-run` 이 75 로 끝나면 불린 PC 에서 못 돌아 줄로 돌아간 것이고, 요청은 다시 차례를 기다린다. 콘솔의 펌프가 10분 넘게 안 돌면 워커가 이 머신이 비었을 때 차례 없이 돈다. 확인 불가로 선 저장소의 요청은 줄에서 빠지고, 풀리면 다시 선다.
  - **배치 작업과 발행.** 선언의 `[[jobs]] line = "<pc-run 종류>"` 칸이 있는 command 작업은 띄우는 대신 줄에 선다(`lock = true` 와는 함께 못 쓴다). 같은 작업이 아직 기다리거나 돌면 그 자리에 붙는다. `public-publish` 의 선언에는 아직 이 칸이 없다. 줄을 켜기 전에 `line = "claude-test"` 를 다는 머지를 따로 한다([`deploy.md`](deploy.md) 「켜기 전에 볼 것」). 달고 나면 main 전체 시험이 차례 하나를 받고, 발행은 기록에 `todo` 로 둔 채 제 자리(`publish:<작업 번호>`)를 따로 서서 다시 불린다. 손으로 부른 `bin/main-check` 는 `pc-run` 이 줄에 붙어 기다린다.
  - **거절한 PC.** 메모리나 자리 때문에 돌려보낸 PC 는 그 자리에 적히고 2분 동안 빠진다(`pcs.run_update` 의 `refused`).
  - **맨 `pytest` 전체 시험.** 두 자리 제한 대신 거절한다(종료코드 4). `bin/pc-run claude-test` 로 줄에 선다. `WATCHDOG_FULL_TEST_WAIT=1` 이면 `heavy.lock` 을 혼자 쥘 때까지 기다려 돈다. 게이트, `pc-run` 이 돌리는 실행, 발행본의 시험은 막지 않는다. 판정은 `pcrun-slots/line-on` 표지로 하고, 표지는 펌프가 10초마다 설정에 맞춘다.
  - **머지 묶기.** 차례가 온 머지(앞장)가 뒤에서 기다리던 머지를 설정 `line.bundle`(공장값 4건)까지 함께 태워 게이트를 한 번만 돈다. 저장소 선언 `[gate] bundle = true` 가 있고 그 저장소가 정지하지 않았을 때만이고, 저장소와 기준 브랜치가 같은 요청을 줄 차례대로 태운다(`mergebundle.riders`). 관제소는 묶어도 판 수가 줄지 않아 묶지 않는다. claude-home 은 게이트가 드물고 자동 동기화 커밋이 자주 끼어 묶지 않는다. 초록이면 태운 순서대로 이은 머지 커밋까지 한 번의 fast-forward 로 올리고, 훅은 브랜치 목록을 `WATCHDOG_MERGED_BRANCHES` 로 받는다. 합치다 충돌하거나 보류 경로를 바꾼 요청은 묶음에서 빠지고 제 차례에 따로 본다. 기준 브랜치가 움직였으면 auto-sync 커밋뿐이어도 3-way 로 올리지 않고 보류한다.
  - **빨강 묶음.** 둘 이상을 잰 게이트가 빨강이면 저장소를 세우지도 수리 세션을 띄우지도 않고 반으로 갈라 다시 돈다. 가른 상태는 요청의 `pack` 칸에 남아 다른 반쪽과 다시 섞이지 않는다. 혼자 남아 빨강인 요청만 그 빨강의 주인이고, 저장소 정지와 수리 세션은 그때 지금 규칙대로 한다.
  - **올리지 않는 때.** 도는 사이 태운 요청이 취소됐거나 묶음의 브랜치가 하나라도 움직였으면 아무것도 올리지 않는다. 움직인 요청에만 보류를 세고, 앞장은 온 때를 지닌 채 바로 다시 선다. 잰 커밋을 fast-forward 로 올리지 못해도(더티 트리 등) 앞장을 실패로 내리지 않고 보류한다.
  - **혼자 도는 요청.** 갈려서 혼자 남은 요청, 보류가 두 번 쌓인 요청, 브랜치가 움직여 보류된 요청은 묶이지 않는다. 혼자 져서 내려간 브랜치를 다시 등록한 요청도 혼자 돈다.
  - **커밋을 정해 부른 실행.** `bin/pc-run --ref-late <브랜치> --pin <파일>` 은 차례를 받아 돌기 바로 앞에 커밋을 정해 파일에 적는다. 종류에 `here_cmd` 가 있으면 `--ref`·`--ref-late` 실행도 이 머신의 차례를 받는다. EdgeSquare 배치 게이트의 두 몫은 줄이 켜져 있으면 `$OUT/pin-sha` 에 적힌 한 커밋을 잰다. 먼저 불린 몫이 적고, 재사용 회차는 `bin/batch-gate` 가 미리 적는다.
  - **같은 시험에 붙기.** 같은 워크트리에서 같은 종류를 같은 인자(`--` 뒤와 `--pc`)로 부른 세션 실행은 한 번만 돈다. `--ref`, `--ref-late`, `--out`, `--only-here` 를 준 실행은 붙지 않는다. 앞 호출이 코드를 읽기 바로 앞(스냅숏을 뜨거나 이 머신에서 시작할 때)에 줄에서 기다리던 같은 시험이 매이고, 그 뒤에 온 호출은 제 차례를 기다린다. 매인 호출은 앞 호출의 표준 출력과 종료코드를 받고 표준 오류는 받지 않는다. 결과를 함께 받는 것은 앞 호출의 종료코드가 0 이나 1 일 때뿐이다. 그 밖의 종료코드(69, 75, 124, 137, 신호)로 끝나거나 취소되거나 줄로 돌아갔거나 출력 사본을 못 읽으면, 매인 호출은 풀려 원래 온 때의 차례로 다시 선다.
  - **끄기.** 묶기만 끄려면 `line.bundle` 을 1(「안 묶음」)로, 붙기만 끄려면 `line.join` 을 끈다.
  - **배치 게이트의 두 몫.** EdgeSquare 선언의 `[pcrun.kinds.nightly-full]` 에 `here_cmd` 가 있어 PC 몫과 타워 몫이 저마다 차례를 받는다. 그 칸을 떼면 타워 몫은 줄에 서지 않고, `heavy.lock` 만 쥔 채 차례 없이 돈다.
  - **받는 PC 와 `--pc`.** 켜진 동안 `--pc <이름>` 은 그 PC 를 쓸 수 있을 때만 그 PC 를 기다리고, 못 쓰면 줄의 차례가 PC 를 정한다. 받는 PC 가 하나도 없는 세션과 배치 실행(이 머신이 등록부에 없거나 빼 둔 경우)은 2분 뒤 `heavy.lock` 만 쥐고 여기서 돈다. 자리를 두고 떠난 머지와 배치 작업, 발행도 같다. 펌프가 차례 없이 띄우고, 이 머신에서 다른 시험이 돌면 자리로 돌아와 3분 뒤 다시 해 본다. 과부하인 PC, 아직 안 잰 PC, 거절해서 쉬는 PC 는 없는 것으로 치지 않는다. 붙어 기다리는 실행 가운데 타워에 갈 수 없는 실행(`tower = false` 배치, `--ref`)과 머지는 69 로 끝난다.
  - **꺼진 동안의 기록.** 실행이 시작될 때마다 콘솔이 「줄이었다면」 한 줄을 `~/.watchdog/heavyline/shadow.jsonl` 에 남기고 `bin/line-shadow [--since <날짜>]` 가 센다. 그 판정은 `--ref`, `--pc`, 사이트 값이 없는 PC, 옛 판 프로그램의 PC 를 가리지 않은 어림이다. 원장에 없는 시험은 못 세고 줄마다 그때 실제로 돌던 것 위에서 판정해, 겹침과 기다림이 실제보다 적게 나온다. 켜기 전에 하루치를 읽는다.
  - **켠 뒤의 확인.** `bin/line-shadow --overlap [--since <날짜>]` 가 원장에서 같은 PC 에 겹쳐 돈 둘의 id, 종류, 분을 센다. 원장에 없는 시험(줄 밖으로 떨어진 배치 게이트의 타워 몫, 기다려 돈 맨 `pytest`)은 안 나온다.
- **`[gate.remote]` 의 client 는 `bin/pc-run` 뿐이다**(판 6). 다른 client(옛 `bin/remote-run`, 노트북 laptop-run 등)를 선언한 저장소는 선언 오류가 아니라 원격 없이 이 머신에서 로컬로 돌고, 게이트 로그 머리에 「`[gate.remote]` client `…` 는 지원하지 않는다」 한 줄이 남는다(`merge_worker._foreign_client_warning`). 사이트 설정 `[repos.<키>.gate.remote]` 의 `config`·`off`·`sem` 은 받기만 하고 읽지 않는다(`repos._overrides_remote`).
- 빨강이면 진 시험만 게이트한 기준 sha 에서 다시 돈다(`merge_worker.py:2965-2990`). 기준에서도 지고 선언한 레인이 다 돌았으면 M 을 빨간 채 올리고 `base_red` 표지를 단다. 기준에서 통과하거나 못 재면 이 요청 탓이라 그 요청만 실패하고 수리 세션이 뜬다. 같은 이슈가 3번 연속 빨강이면 사람을 부른다(`merge_worker.py:2993-3035`, `3626-3652`, `244`). 큐는 서지 않는다.
- 빨강 분류는 `gatefail.py` 다 — 진 레인마다 시험 이름을 빠짐없이 읽었는지(`parse` 58-80), 선언한 레인이 다 돌았는지(`ran_all` 98-102)를 본다.
- 시한에 끊긴 pytest 레인은 진 이름이 없어 다시 돌지 못한다. 대신 레인 줄이 끊길 때 돌던(끝나지 않은) 시험과 가장 오래 걸린 시험 셋을 싣고(`bin/claude-test` `timeline_note`, 이슈 #20218), 요청의 실패 줄도 `<레인> 시한에 끊김 — 돌던 시험 …` 으로 같은 이름을 잇는다(`gatefail.timed_out`). 3시간 전체 시험(`claude-test --no-stop`)도 같은 줄을 남긴다.

**배포.** 선언은 `[deploy] cmd = ["bin/deploy-console"]`, 시한 600초다(`.watchdog/repo.toml:31-34`).

- 이번 패스에 머지가 있었으면(기준이 빨간 채 올린 `base_red` 머지 포함) 저장소당 한 번 친다. 조건은 그것 하나다 — `DEPLOYED_FROM` 은 워커가 보지 않는다(`merge_worker.py:679-772`, 조건 `729`). 「바뀐 것 없음」은 `bin/deploy-console` 이 파일 비교로 가른다(`bin/deploy-console:392-453`, `646-658`).
- 배포 동안 `~/.watchdog/merge-deploy.lock` 을 EX 로 쥔다(최대 60초 기다림, `merge_worker.py:735-738`). 그동안 새 워커는 뜨자마자 나간다(`merge_worker.py:5177-5179`).
- `bin/deploy-console` 은 메인 체크아웃에서만 돈다(`57-64`). 사이트 설정을 깔고, 유닛·인증서 게이트를 본 뒤, 직전 사본을 `.prev` 로 떠 두고 바꿔 끼운 다음 `console.service` 를 다시 띄운다. `/infra` 와 고정 자산을 90초 안에 확인하고 `<배포 자리>/DEPLOYED_FROM` 에 `{sha, at, dirty}` 를 쓴다(`bin/deploy-console:67`, `556-609`, `716-1003`, `630-644`).
- 배포는 빠진 것이 있어도 막지 않고 `주의:` 한 줄로 알린다(이슈 #20434). 사이트 설정의 `[[links]]` 가운데 꼴이 틀린 줄은 사이트 설정을 깔 때, 등록이 멈춰 건너뛰는 플러그인은 콘솔이 뜬 것을 확인한 뒤에 찍는다. 등록이 멈춘 플러그인이 있으면 새 콘솔은 20초 뒤 그 이름을 한 번 적고 종료 코드 75 로 끝나며, systemd 가 다시 띄운 콘솔이 그 플러그인을 건너뛴다. 멈춘 플러그인 하나면 20초와 다시 뜨는 시간이 90초 안에 든다(배포로 재 보지는 않았다).
- 새 콘솔이 안 뜨면 `.prev` 로 저절로 되돌리고 rc=5 로 끝낸다. DB·`~/bin`·플러그인 등록·사이트 설정은 되돌리지 않는다(`bin/deploy-console:675-842`). 워커는 rc=5 를 받으면 「배포 되돌림」 알림과 수리 이슈를 연다(`merge_worker.py:743-757`, `775-805`). 그 밖의 실패는 알림 한 건과 이슈 로그뿐이고 큐는 서지 않는다(`merge_worker.py:711-716`).
- 손으로 치는 `bin/deploy-console` 도 같은 배포 락을 EX 로 잡고 세대 표식(`merge-deploy.stamp`)을 올린다(이슈 #20167, `bin/deploy-console:65-124`). 워커는 락을 쥔 채 스크립트를 자식으로 부르므로, 스크립트는 락을 쥔 프로세스가 제 조상이면(`/proc/locks`) 잡지 않는다. 환경변수 표지는 쓰지 않는다 — 이 판을 싣는 첫 배포를 표지를 모르는 옛 워커가 부르기 때문이다. 워커가 배포 중이면 손 배포는 「머지 워커가 배포 중」을 찍고 최대 600초(`WATCHDOG_DEPLOY_LOCK_WAIT`) 기다린 뒤 배포하고, 그래도 안 풀리면 아무것도 쓰지 않고 rc=1 로 끝난다. 거꾸로 손 배포가 60초 넘게 락을 쥐면 워커의 배포는 「배포 락을 못 잡았다」 실패 알림으로 끝난다(`merge_worker.py:735-738`) — 그 알림을 받으면 손 배포가 끝난 뒤 다시 친다.
- 배포 기록은 `<배포 자리>/DEPLOYED_FROM` 이다(12-09 14:59 에 그 시각 main 끝 `e2338b99` — 머지가 있을 때마다 바뀐다).

**push.** `[push] how = "direct"`, `after_merge = true` 다. 패스 끝에 `git push origin main` 을 120초 시한으로 친다(`merge_worker.py:639-676`, `826-864`).

**main 전체 시험과 발행.** 배치 작업 `public-publish` 가 `bin/main-check` 를 01:30 부터 3시간마다 하루 8번 돈다(`.watchdog/repo.toml:38-45`, 시한 5400초).

- main 끝 sha 를 임시 워크트리 `_main-check` 에서 `claude-test --no-stop` 으로 끝까지 돈다. 진 시험은 같은 커밋에서 하나씩 다시 돈다. 10건까지이고 모두 통과하면 초록이고(`SHAKY_MAX`, 결정 20723.2), 더 많으면 「못 쟀다」다. 지난번과 같은 sha 면 남은 일만 한다(`maincheck.py:266-285`).
- 초록이면 `bin/publish --push --ref <sha>` 로 공개 저장소 클론에 `main` 과 태그 `r<n>` 을 민다(`maincheck.Turn.release`).
- **발행 시험의 시한은 그 차례에 남은 시간이다**(이슈 #20689). 발행 시험은 늘 타워에서 돌고, 시험이 4.3만 건인 한밤에 2,064초, 바쁜 낮에 3,847초가 걸렸다. 그래서 고정 시한 대신 작업 시한 5400초에서 이미 쓴 시간과 뒷정리 몫 300초(`PUBLISH_TAIL_SEC`)를 뺀 값을 `--tests-within` 으로 준다. 2700초(`PUBLISH_MIN_SEC`)가 안 남았으면 시작하지 않고 다음 차례로 둔다. 손으로 친 `bin/publish` 는 레인마다 4500초다.
- **초록으로 잰 커밋의 발행이 남았으면 다음 차례는 그것부터 한다**(이슈 #20689, `Turn.owed`). 그사이 머지가 들어와 main 끝이 달라졌어도 그렇다. 한 번만이고(기록의 `last.again`), 새 커밋은 4860초(`MEASURE_SEC`) 넘게 남았을 때만 같은 차례에 이어 잰다. 줄이 켜졌으면 그 발행은 제 자리를 받는다.
- 발행 도구가 pytest 에 거는 표지 `WATCHDOG_LINE_TURN` 은 루트 conftest 가 자리를 판정한 뒤 지운다(이슈 #20723). 시험이 물려받으면 발행본에서만 지는 시험이 생긴다.
- **PC 에서는 pytest 의 임시 자리를 짧게 준다**(이슈 #20723, `bin/claude-test` `_short_base`). PC 의 기본 자리는 길어서 `tmp_path` 에 유닉스 소켓을 묶는 시험이 경로 상한 107자를 넘어 PC 에서만 늘 졌다. 12-25 에는 그 탓에 main 점검이 두 번 이어 「못 쟀다」였다.
- 빨강이면 마지막 초록부터 first-parent 를 이분 탐색해 탓 커밋을 찾고(`maincheck.py:62-110`) 수리 이슈를 열어 띄운다. 같은 시험으로 세 번째부터는 사람을 부른다(`mainfix.py:212-237`, `316-331`).
- 머지 락을 잡지 않는다. 자기 락 두 벌(`~/.watchdog/main-check.json.run`, `<git-dir>/main-check.lock`)만 쥔다(`maincheck.py:7`, `134-137`).
- 게이트 밖 전체 시험은 기계 전체 2벌·워커 6으로 묶이고 자리가 없으면 rc=4 다. 게이트와 main-check 의 게이트 실행은 이 셈에서 빠진다(`fullslots.py:33-34`, `bin/claude-test:336-340`).
- 시험이 시한에만 끊긴 판(종료코드 124)은 빨강이 아니라 「못 쟀다」다. 수리 이슈를 열지 않고 다음 차례가 다시 잰다. PC 에서 끊긴 판도 타워에서 다시 돌지 않는다(이슈 #20631).
- main-check 의 전체 시험은 `bin/pc-run` 으로 PC 에 간다(`maincheck._pcrun_argv`) — 선언 `[gate] all_kind`(pc-run 종류 이름, 지금 `claude-test`)가 있으면 `gate.all` 의 인자 나머지를 붙여 `--priority batch --deadline 3000`(`MAINCHECK_PC_DEADLINE_S`) 으로 보내고 그 명령에 4260초(마감 3000 + PC 자리를 기다리는 몫 1200 + 여유 60)를 준다. 69 로 끝나면 빨강이 아니므로 로그에 「PC 로 못 보냈다」를 적고 여기서 한 번 더 잰다. 그 판의 시한은 게이트 시한(2400초)과, 작업 시한 5400초에서 이미 쓴 시간과 다시 돌기 몫 600초를 뺀 값 가운데 작은 쪽이다(`maincheck.here_timeout`) — PC 마감을 다 쓴 뒤면 1740초, 자리까지 다 기다린 뒤면 540초다. 작업 시한은 더 올리지 않는다: 10:30·16:30 회차가 12시·18시 배치 push 와 겹친다. PC 안에서는 pytest 레인 시한이 2100초가 아니라 2700초다(`bin/claude-test` `lane_timeout`, `PYTEST_TIMEOUT_PC_SEC`). 가르는 표지는 PC 쪽 `pcagent.run_env` 만 붙이는 `WATCHDOG_PCRUN_PC=1` 이다 — 되보내기 막이 `WATCHDOG_PCRUN_INSIDE=1` 은 `bin/pc-run` 이 타워 자리·부른 자리에서 돌 때(`pcrun.run_local`)도 붙으므로, 그 실행은 2100초다. Claude 세션이 부른 `bin/claude-test` 전체 시험(인자 없음·`--no-stop`·`--skip plugin-personal`)도 `--priority session` 으로 같은 길을 타고, 사람 터미널·배치·머지 워커가 부르거나 `--here` 가 있거나, 부른 자리가 이 관제소와 다른 저장소·워크트리면 보내지 않는다(`bin/claude-test` `send_argv`).
- 12-09 실측: 13:30 회차가 종료 1(빨강, `786aafd6`, `tests/test_fresh_markup.py::test_screens_declare_what_they_watch`)이고 수리 이슈 #20159 가 열렸다(`~/.watchdog/main-check.json`). 공개 발행 마지막 sha 는 `fbfdf608`(`~/.watchdog/publish-last`).

### 1.4 EdgeSquare 저장소

**게이트.** 선언은 `EdgeSquare:.watchdog/repo.toml` `[gate]`·`[gate.remote]` 다.

- 머지 트리에서 `bin/esq-test` 를 무필터로 돈다. `test`·`jsTest`·`warInitBuild` 세 표지가 모두 「실행됨」이어야 초록이다(`EdgeSquare:.watchdog/repo.toml:11-13`). 통합 시험은 여기서 돌지 않는다(배치 게이트와 야간 몫).
- 원격으로 돈다 — 선언 `[gate.remote]` 의 client 는 `bin/pc-run` 다리다(`bin/pc-run esq-test --priority merge --wait --deadline 3300`). 다리가 관제소의 `bin/pc-run` 으로 넘겨 등록 PC(지금 `lg`)에서 돈다(`merge_worker._remote_gate`). 머지 우선순위는 기다리지 않고, 자리가 없으면 인프라 실패(69)로 읽혀 로컬 한 번 몫을 본다. 옛 remote-run 호스트 실행기(`~/.config/remote-run/config.json`)는 걷었다(판 6).
- 시한은 세 겹이다 — 게이트 명령 3000, 원격 마감 3300, 워커 예산 3390. 원격이 인프라 사유로 지면 남은 예산이 로컬 몫 3060 보다 크면(약 5분 안에 졌으면) 타워에서 한 번 돌고, 아니면 보류다. PC 가 3000초를 다 쓰고 끊긴 게이트는 늘 보류로 가고, 다음 차례에 PC 를 새로 고른다. 타워에서 끊긴 게이트(종료코드 124)도 빨강이 아니라 보류다(이슈 #2596, `merge_worker.GATE_LATE_HOLD`). 보류가 3번 이어지면 경합 실패다(`EdgeSquare:.watchdog/repo.toml:15-25`, `merge_worker.gate_budget`·`remote_local_share`·`_remote_gate`).
- `ledger = true` — 같은 트리에 초록 기록이 있으면 다시 돌지 않는다(`~/.local/state/esq-gate/`, 14일, `EdgeSquare:docs/conventions/build-and-test.md:64-80`).
- 빨강이면 `[gate.quick]` 이 없는 저장소라 그 줄이 선다(`merge_worker.py:3653-3654`, `3947-3969`).

**push.** `[push] how = "batch"`, `job = "edge-push"`, `window = true` 다. 머지 뒤 바로 push 는 구조상 켜지지 않는다(`merge_worker.py:639-647`).

- 배치 `edge-push` 가 평일 07:00·12:00·18:00 에 Claude 세션을 띄운다(`/batch` 실측; 정의 `plugins/edgesquare/esq_jobs.py:114-124`). 세션은 휴일 가드 → 밀 커밋이 있나 → `bin/batch-gate`(요구 레인 6개) → 게이트가 초록을 준 SHA 를 `git push origin <sha>:develop` 한다(`esq_jobs.py:34-46`, 정본 절차 `EdgeSquare:docs/conventions/commit-workflow.md` 6단계).
- 회차 40분 전(06:20·11:20·17:20) `batch-gate-prewarm` 이 같은 게이트를 미리 돈다(`EdgeSquare:.watchdog/repo.toml:38-49`). 회차는 그 초록이 1시간 안이고 아직 안 밀렸으면 다시 돌지 않는다(`EdgeSquare:bin/batch-gate:135-150` 「갓 나온 초록」).
- 「지금 push」 단추는 같은 `edge-push` 세션을 당긴다(`merge_queue.py:2113-2121`). 「게이트 생략」을 켜면 배치 게이트 없이 큐가 초록을 준 가장 최근 SHA 를 `bin/batch-pick` 으로 골라 민다(`merge_queue.py:3228-3229`, 발사문 3-b `plugins/edgesquare/esq_jobs.py:34-`). 근무 창 밖이면 경고 뒤 진행한다(`merge_queue.py:2175-2200`).
- 회차 뒤 검사·수리 배치가 따른다 — `edge-push-check` 08:10·12:40·18:40, `edge-push-repair` 08:20·12:50·18:50(`/batch` 실측).
- 배치 tick 은 10분마다라 예정 시각보다 최대 10분 늦게 뜬다(`systemd/batch.timer.in:7`).

**머지 뒤 슬롯.** 워커가 메인 체크아웃에서 머지하면 EdgeSquare `post-merge` 훅이 돈다. 훅은 `bin/dev-restart` 로 그 기계에서 실행 중인 슬롯을 다시 띄우고, 머지한 브랜치의 워크트리 슬롯을 거둔다(`merge_worker.py:3760-3763`, `3782-3784`). 운영 배포는 아니다.

**143 반영.** 머지 뒤에도 push 뒤에도 관제소가 143 에 배포하는 길은 없다. 143 쪽이 스스로 따라간다.

- 검토 슬롯: 143 의 `esq-slot-auto.timer` 가 5분마다 `origin/develop` 끝을 보고, 새 끝을 처음 본 주기에는 준비만, 다음 주기에 굽고 바꿔 낀다. push 뒤 5~10분에 빌드 시간을 더한 만큼 걸린다. 야간 레인이 돌면 미룬다(`EdgeSquare:tools/team-server/systemd/esq-slot-auto.timer:9`, `EdgeSquare:tools/team-server/remote/slot-auto.sh:597-640`; 12-09 143 타이머 active 실측).
- 개발 서버(esqdev): `master` push 때 GitHub Actions `master-ci.yml` 이 WAR 를 143 에 올리고 재기동한다(`EdgeSquare:.github/workflows/master-ci.yml:70-74`, `185-330`). develop push 의 `develop-ci.yml` 은 빌드·시험만이다.
- `bin/team-slot-deploy` 는 손 도구다. 관제소 배치·cron 에서 부르는 곳이 없다.

**latest 상시 슬롯(관제소 기계, 11번 :8191).** `esq-latest-reconcile.timer` 가 1분마다 로컬 `develop` 을 본다 — 머지하면 약 1분 안에 따라가고 push 와는 무관하다. 문서만 바뀌면 checkout 만, 코드가 바뀌면 재기동, DDL 이 바뀌면 DB 를 새로 만든다(`EdgeSquare:tools/latest-slot/systemd/esq-latest-reconcile.timer:5-8`, `decide.js:43-67`).

**야간 전체 레인.** 143 의 `esq-nightly-bot-run.timer` 가 00:00 에 `bin/nightly-full` 을 띄우고 00~04시 창에서 돈다(`EdgeSquare:tools/team-server/systemd/esq-nightly-bot-run.timer`, `bin/nightly-full:17`). 관제소 배치의 `esq-nightly-*` 작업은 2026-09-23 부터 꺼져 있다.

### 1.5 claude-home 저장소

- 게이트 `scripts/claude-home-test`, 빨강이면 줄이 선다. push 는 `how = "direct"`, 머지 뒤 바로다(`claude-home:.watchdog/repo.toml`).
- 관제소를 배포하지 않는다(그 선언의 주석). 머지 뒤 작업 `laptop-dash-deploy` 가 노트북 대시보드 파일이 바뀐 머지에만 노트북 사본을 간다. 노트북이 꺼져 있으면 알림 한 건이고 큐는 서지 않는다.

### 1.6 포크 EdgeSquare-vapid

- 관제소에 `edge-vapid` 로 등록돼 켜져 있다(tracker.db `repo`, 선언 `~/git/EdgeSquare-vapid/.watchdog/fork.toml`). 머지 요청은 12-08 까지 3건이다.
- 머지 전에 `bin/upstream-sync --no-push` 로 원 저장소(`upstream/develop`)를 따라 받는다(`[sync]`, 시한 300초).
- 게이트는 EdgeSquare 와 같은 원격 게이트다(`[gate]`·`[gate.remote]` 값이 같다). 빨강이면 그 줄이 선다.
- push 는 `how = "direct"`, `after_merge = true` — 포크 원격에 머지 뒤 바로 민다. 배포는 없다.

### 1.7 락

| 락 파일(`~/.watchdog/`) | 누가 어떻게 쥐나 | 효과 |
|---|---|---|
| `merge-worker.<저장소>.lock` | 그 저장소 워커 EX·NB(`merge_worker.py:405-469`) | 저장소마다 워커 하나 |
| `merge-worker.lock`(옛 단일 락) | 새 워커 SH, edge-follow EX, `nightly-full` 무거운 레인 SH(`merge_worker.py:185-187`, `448-456`; `EdgeSquare:bin/nightly-full:340-420`) | edge-follow 가 쥐면 모든 워커가 비킨다 |
| `merge-worker.edge.lock` | edge 워커 EX, `nightly-full` 무거운 레인 EX | 야간 무거운 레인 동안 그 기계의 edge 머지가 기다린다 |
| `merge-deploy.lock` | 자동 배포 EX, 손 배포(`bin/deploy-console`) EX, 새 워커 진입 때 SH·NB(`merge_worker.py:192`, `735-738`; `bin/deploy-console:65-124`) | 배포 중에는 워커가 뜨지 않고, 두 배포가 겹치지 않는다 |
| `main-check.json.run` | `bin/main-check`(`maincheck.py:134-137`) | main 전체 시험은 하나만. 머지 락과 무관 |
| `pcrun-slots/heavy.lock` | 줄의 실행(`line.on`)은 EX: 타워로 불린 `pc-run`, 머지 워커의 자리, `main-check` 의 여기서 재기와 발행, `WATCHDOG_FULL_TEST_WAIT` 로 기다린 맨 `pytest`. 타워 자리(`M`, `1`~`N`)와 「여기서」 실행, 게이트 표지는 SH(`pcrun.heavy_slot`·`gate_mark`) | 타워에서 줄의 시험은 SH 를 쥔 시험과 겹치지 않는다. SH 끼리는 겹쳐 돈다. 게이트 표지는 줄의 실행이 쥐고 있으면 30초까지 기다리고, 그래도 못 쥐면 `HeavyBusy` 로 보류한다 |

락 파일은 그 기계의 `~/.watchdog` 에 있다. 야간 레인은 143 에서 돌므로 관제소 기계의 머지 워커와 만나지 않는다. 관제소 기계에서는 배치 게이트(미리 돌리기와 회차)가 `nightly-full` 의 it-vendor 레인과 가벼운 레인을 낮에 도는데, 이 레인들은 머지 락을 잡지 않는다(`EdgeSquare:bin/nightly-full:364`, `docs/conventions/ci-lanes.md:23`). 원격이 실패해 로컬로 도는 무거운 레인만 위 두 락을 잡는다(`EdgeSquare:bin/nightly-full:395-417`).

### 1.8 하루 시간표(평일, 12-09 실측)

| 시각 | 일 |
|---|---|
| 00:00~04:00 | EdgeSquare 야간 전체 레인(143) |
| 01:30 · 04:30 · 07:30 · 10:30 · 13:30 · 16:30 · 19:30 · 22:30 | 관제소 main 전체 시험과 공개 발행 |
| 06:20 · 11:20 · 17:20 | EdgeSquare 배치 게이트 미리 돌리기 |
| 07:00 · 12:00 · 18:00 | EdgeSquare 배치 push(+그 뒤 5~10분 143 검토 슬롯) |
| 08:10/08:20 · 12:40/12:50 · 18:40/18:50 | EdgeSquare push 빨강 검사·수리 |
| 5분마다 | 머지 워커 tick(관제소 배포·push 는 머지가 있던 패스 끝) |
| 1분마다 | latest 상시 슬롯이 로컬 develop 을 따라감 |

지금 값은 설정 화면 머지 큐 카드에 있다.

관제소 시험 시각(:30)은 EdgeSquare 회차와 그 미리 돌리기를 비킨 자리다(`.watchdog/repo.toml` `[[jobs]]` 주석).

### 1.9 저장소의 집이 작업자일 때

저장소의 집(`repo.home`)은 머지가 도는 PC 입니다. 비어 있으면 관제소 PC 이고 지금까지와 같습니다. 창구와 모음의 말은 [`deploy.md`](deploy.md) 「창구와 모음」에 있습니다.

**집을 바꾸기.** `bin/pc home <저장소> <PC>` 입니다. 관제소 PC 의 콘솔이 옛 집의 머지 잠금을 쥔 채 DB 에 적습니다. 새 집의 기준 브랜치를 옛 집의 것까지 당긴 뒤에 바꿉니다. 아래 때는 한 문장으로 거절하고 아무것도 안 바꿉니다.

- 저장소가 등록돼 있지 않거나 꺼졌거나 선언을 못 읽습니다. 그런 PC 가 없거나 세션을 받지 않는 PC 입니다.
- 새 집이 작업자인데 관제소 저장소이거나, 머지 뒤 배포 명령이 있거나, 배치 세션이 push 하는 저장소입니다(`push.how = "batch"`, EdgeSquare). 그 일들이 관제소 PC 에서 돌아야 합니다.
- 옛 집에 집혀 있는 머지 요청이 있거나, 머지가 도는 중이거나 도는지 못 알아봤습니다.
- 새 집에 닿지 않거나, 저장소나 기준 브랜치가 없거나, 하던 git 작업이 남았거나, 다른 브랜치에 서 있거나, 커밋 안 한 것이 있습니다. push 하는 저장소는 그 PC 에서 `git push --dry-run` 이 되어야 합니다(안 되면 그 PC 에서 `gh auth login` 을 합니다).
- 두 집의 기준 브랜치가 다르거나, 옮기는 사이에 움직였거나 집이 바뀌었거나 잠금을 놓쳤습니다.

**누가 워커를 돌리나.** 워커는 집에서 돕니다. 관제소는 부탁 `merge_spawn` 으로 띄우고, 5분 점검(`merge_worker --tick`)이 다시 깨웁니다. 머지 잠금(`merge-worker.<저장소>.lock`)과 게이트 자리는 그 PC 의 것입니다. 워커는 잠금을 쥔 뒤에 DB 의 집을 다시 읽어, 집이 아닌 PC 에서는 머지하지 않습니다.

**워커가 관제소에 시키는 것.**

- 관제소와 다른 작업자의 브랜치는 집이 가져올 수 없어 관제소가 원천에서 받아 집의 `refs/pc/<PC>/heads/` 로 보냅니다(`POST /api/gather/fresh`). 행을 집을 때와 올리기 직전에 부르고, 답을 못 들으면 보류이며 횟수에 안 셉니다.
- 수리 세션, 기다리던 이슈 깨우기, 세션과 플러그인의 머지 훅은 집에서 띄울 수 없어 요청의 끝 상태와 함께 적어 두고 관제소를 찌릅니다(`POST /api/gather/owed`). 관제소는 하나씩 집어 한 번만 합니다. 못 찌른 것은 5분 점검이 합니다. 명령으로 도는 머지 훅은 집에서 돕니다.
- 워크트리를 치우는 것은 관제소의 정리 스윕이고, 그 워크트리가 있는 PC 에서 치웁니다.

**관제소 화면에 서는 것.** 게이트 출력은 집에서 `merge-gate/<번호>.log` 에 쓰이고 `mirror/<PC>/merge-gate/` 로 옵니다. 도는가와 진행은 창구의 `home` 과 거울로 봅니다. 집의 기준 브랜치는 착지 뒤 모음이 관제소로 옮깁니다. 관제소의 기준 브랜치가 펴져 있고 깨끗하면 `merge --ff-only` 로 따라가고, 손댄 것이 있으면 그대로 두고 까닭을 적습니다.

**집이 안 닿을 때.** 그 저장소의 머지만 서고 다른 저장소는 그대로 갑니다. 머지 큐에는 「<PC> 가 닿지 않아 머지가 섰다」가 서고, 요청은 그대로 기다리다 그 PC 가 이어지면 다시 갑니다. 한 시간 서 있으면 집마다 알림을 한 번 내고, 다시 움직이면 거둡니다. 머지 락이 있어야 하는 배치 작업과 `main-check` 는 집이 작업자인 저장소를 아직 못 돌리고 까닭을 말합니다.

## 2. 지금 어긋난 서술(12-09 실측)

| 자리 | 적힌 것 | 실제 |
|---|---|---|
| `docs/deploy.md:91-92`, `docs/sessions.md:347` | 「claude-home 머지는 배포를 자동으로 친다 — `MERGE_REPOS["claude"]["deploy"]`」 | 배포는 관제소 선언 `[deploy]` 다. claude-home 머지는 관제소를 배포하지 않는다 |
| `docs/deploy.md:106-111` | 「nightly-full 이 옛 락을 EX 로 잡아 claude-home 머지도 기다린다」 | nightly-full 은 옛 락을 SH, edge 락을 EX 로 잡는다. claude-home 은 기다리지 않는다(`EdgeSquare:bin/nightly-full:353-358`) |
| `docs/deploy.md:252` | 끄는 법에 발행 도구의 `--if-changed` | `bin/publish` 에 그 인자가 없다 |
| `docs/console-guide-3-merge.html:179`, `182`, `282` | 「검사 실패(red): 그 저장소 줄 정지」 | 관제소 저장소는 큐가 서지 않는다(1.3). EdgeSquare·claude-home 만 맞다 |
| `merge_worker.py:1137` 주석 | 락 밖 머지 훅의 예로 「공개 레포 발행 ~25분」 | 발행은 머지 훅이 아니라 3시간 주기 작업이다(이슈 #20167 에서 고침) |
| `merge_worker.py:102`(이슈 #20167 에서 고침), `EdgeSquare:bin/remote-run:2` / `EdgeSquare:bin/esq-test:25-26`, `build-and-test.md:24`, `tools/remote-run/docs/layout.md:54` | 원격 호스트 「143」 / 「142 먼저, 안 되면 143」 | 설정은 `lg` 하나다(`ci-lanes.md:23` 은 맞다) |
| `EdgeSquare:bin/batch-gate:113`, `commit-workflow.md:184`, `ci-lanes.md:21` | 미리 돌리기 「평일 00:00」, 「꺼진 채 심긴다」 | 06:20·11:20·17:20, 켜져 있다 |
| `plugins/edgesquare/esq_jobs.py:118` | edge-push 09:00·18:00 | 처음 심을 때 값이고 실제는 07:00·12:00·18:00(파일 주석 156-157 이 그렇게 적는다 — 어긋남이라기보다 읽는 사람이 헷갈린다) |

공통 원인은 시각·락·배포 주체를 여러 문서가 각자 다시 적는 것이다. 바뀐 쪽만 고쳐지고 나머지가 남는다.

## 3. 개선 방향

지금 방식을 기준으로 둔다. 바꿀 것은 넷이고 각각 이유가 있다. 구현은 이 문서의 범위가 아니다 — 승인된 방향마다 후속 이슈로 한다.

### 3.1 서술은 한곳에 — 이 문서가 정본, 시각은 머지 큐 카드

- 2장의 어긋남은 모두 같은 내용을 여러 자리가 다시 적어서 생겼다. 방향: 머지 큐·배포·시점을 말하는 다른 문서는 한두 줄 요지와 이 문서 링크만 남긴다. 시각은 어느 문서에도 숫자로 적지 않고 설정 화면 머지 큐 카드를 가리킨다(이 문서 1.8 은 실측일을 단 사본이다).
- 선언의 `when` 과 카탈로그 시각에는 「처음 심을 때만」이라는 주석이 이미 있다(관제소·EdgeSquare 선언, `esq_jobs.py:157`). 이 주석은 유지한다.

### 3.2 관제소 배포와 main 전체 시험의 관계

- 지금 관제소 배포는 머지가 있던 워커 패스마다 한 번(빨간 채 올린 `base_red` 머지 포함) 나간다. 머지는 하루 8~55건이다. 이 맞바꿈은 #20121 설계서 1항(`specs/2026-12-08-main-full-check-20121-design.md:11`, 「전체 시험을 기다리지 않는다」)에서 사용자가 정했다. 전체 시험은 3시간마다 main 에서 돌고, 빨강이어도 배포는 계속된다. 발행만 멈춘다.
- 그물은 둘이다 — 콘솔이 안 뜨면 저절로 되돌리기(1.3), main 빨강이면 탓 찾기와 수리 이슈. 그래서 "뜨지만 기능이 틀린" 커밋은 다음 전체 시험(최대 3시간)과 수리 머지까지 운영에 남는다.
- 정했다(결정 20165.2, 12-09): 지금대로 둔다. 연속 빨강이면 배포를 멈추는 안과 전체 시험 초록 커밋만 배포하는 안은 고르지 않았다. 빨강이 운영에 남긴 것을 잰 뒤에 다시 연다.

### 3.3 손 배포도 배포 락 안으로

- 했다(이슈 #20167, 결정 20165.2 의 후속): `bin/deploy-console` 이 스스로 `merge-deploy.lock` 을 EX 로 잡는다. 워커는 같은 락을 쥔 채 스크립트를 자식으로 부르므로, 스크립트는 락을 쥔 프로세스가 제 조상이면 잡기를 건너뛴다. 계획에 있던 환경변수 표지는 버렸다 — 이 판을 싣는 첫 자동 배포는 표지를 모르는 옛 워커가 부르니 표지로는 그 배포가 제 부모의 락을 600초 기다리다 시한에 걸리고, 셸에 새어 남은 표지는 손 배포를 락 밖으로 내보낸다. 락을 못 잡은 손 배포는 끝내지 않고 기다린다 — 사람이 친 배포는 하려던 일이고, 기다린 끝에 치면 그새 머지된 main 까지 싣는다. 동작과 시한은 1.3 에 있다. 시험은 `tests/test_deploy_console.py` 의 배포 락 절과 `tests/test_merge_worker.py` 의 `test_run_deploy_runs_the_command_as_a_direct_child`(배포 명령이 워커의 자손으로 도는 것을 지킨다)이다.

### 3.4 저장소별 머지 큐 설정을 관제소 화면에서

사람 요구(결정 20165.2 답, 12-09): 관제소에서 저장소마다 머지 큐 게이트와 배포 방법과 시점을 설정할 수 있으면 좋겠다. 설정 화면에 머지 큐 부분을 두고, 머지 큐 화면에서는 그 설정으로 잇는다.

값의 정본은 세 자리 그대로이고, 화면은 설정 화면 머지 큐 카드 한곳에서 본다(이슈 #20168).

| 값 | 정본 | 화면 |
|---|---|---|
| 게이트 명령·표지·시한, 짧은 점검과 전체 시험 조건(`[gate]`·`[gate.quick]`·`[gate.remote]`) | 저장소 선언 `.watchdog/repo.toml`(커밋) | 카드 「머지 게이트」 블록이 보이기만 한다. 줄마다 「선언에서 바꾼다」가 `/code` 의 그 행을 연다 |
| push 방식(`[push] how`·`after_merge`·`job`), 보류 경로(`[merge] hold_paths`) | 저장소 선언 | 카드 「내보내기」 블록이 보이기만 한다. 머지 큐 화면은 push 대기 수를 보인다 |
| 배포 명령·시한(`[deploy]`), 머지 뒤 작업(`[[on.merge]]`) | 저장소 선언 | 카드 「내보내기」 블록이 보이기만 한다 |
| 시점 — push 회차, 미리 돌리기, main 전체 시험과 발행 시각, 작업 켜고 끄기, 세션 잡의 발사 옵션 | tracker.db `batch_schedule`·`batch_job`(선언 `when` 은 처음 심을 때만) | 카드 「시점」 블록에서 보이고 바꾼다. 배치 화면 목록에서는 빠지고 저장소마다 한 줄로 잇는다 |
| 저장소 켜고 끄기, 일을 맡길 수 있나 | tracker.db `repo` | `/repos` 에서 보이고 바꾼다. 카드는 상태 글과 그 화면 링크뿐이다 |

방향.

- 설정 화면(`/settings`)에 「머지 큐」 절을 두고 저장소마다 한 카드로 위 다섯 줄을 한곳에 보인다. 머지 큐 화면(`/merge`)의 저장소 행과 `/repos` 의 저장소 판에서 그 카드로 잇는다(`/settings#merge-<키>`).
- 시점과 켜고 끄기는 카드에서 바로 바꾼다. 값의 정본은 지금처럼 `batch_schedule` 이다. 카드가 그 행을 고치는 자리이고 배치 화면 목록에서는 빠졌다. 새 저장소가 아니다.
- 명령(게이트·배포·머지 뒤 작업)은 화면에서 새로 쓰게 하지 않는다. 화면에서 임의 명령을 등록하는 길은 일부러 안 열었다는 원칙(CLAUDE.md 「복구·명령 경로」, `batch.CATALOG`)이 그대로 걸린다. 카드는 명령을 보이고 「선언에서 바꾼다」로 관제소 `/code` 의 선언 파일을 연다.
- 명령이 아닌 선언 값(push 방식 direct·batch, 머지 뒤 push·배포 켜고 끄기, 시한)도 화면에서는 보이기만 한다. 정했다(결정 20165.3, 12-09): 바꾸는 것은 시점과 켜고 끄기뿐이고 선언 값은 선언 커밋으로 바꾼다. 화면 값이 선언을 덮는 층을 새로 만들지 않아 정본은 선언과 머지 큐 카드 둘로 남는다.
- 구현은 했다(이슈 #20168). 화면 꼴(카드 배치, 폰과 데스크톱)은 그 이슈의 화면 전문가 판단과 시안 회차로 정했다(`specs/2026-12-09-merge-settings-mockups/r1/decisions.md`). 이 문서는 무엇을 어디에 두는지까지만 정한다.

### 3.5 고치지 않기로 한 것

- EdgeSquare 의 두 겹 게이트(요청마다 머지 게이트, 회차마다 배치 게이트)와 하루 세 번 push 는 그대로 둔다. push 횟수가 곧 팀 Discord 알림 수라 배치로 묶었고(`merge_worker.py:639-647` 주석), 통합 시험이 머지 게이트에 들어가면 요청 하나가 13~17분에서 크게 늘어난다.
- 143 검토 슬롯이 스스로 따라가는 것(1.4)도 그대로 둔다. 관제소가 143 에 배포하는 길을 새로 만들 이유를 이번 실측에서 찾지 못했다.
- EdgeSquare CI(GitHub Actions)와 팀 Discord 알림 경로는 이슈 #20165 범위 밖이다.

# 관제소 실행 경로와 경계 — 저장소 CLAUDE.md 에서 옮긴 세부

> 저장소 `CLAUDE.md` 의 「명령 경로」·「일일 브리핑」·「팀 서버」 절과 「배포」 절의 자리표시자 단락 원문이다.
> 매 세션 고정 머리를 줄이려고 옮겼고(관제소 이슈 #20344) 문장은 고치지 않았다 — CLAUDE.md 에는 요지와 그물만 남았다.
> 새 노하우는 여기나 해당 SOT 에 적는다.

## 명령 경로(공리 2 준수)

실행은 `dispatch.py` 공유 코어(resolve·run_op·run_claude)를 **웹 콘솔 하나**가
호출한다. **사용자 행동에만** 실행한다 — 공리 2(외부 영향 행동 컨펌) 충족.

**예외는 `batch.py` 하나다**(이슈 #68 5항, 2026-08-18; 스케줄 분리 이슈 #146).
주기 업무 트리거라 사람 손 없이 세션을 띄운다. 그 대가로 ① 무엇을 띄울지는
**코드**(`batch.CATALOG`)가 정하고 — 임의 프롬프트를 화면에서 등록하는 길은
일부러 안 열었다 ② 화면에서 언제든 끄고 ③ 발사마다 `batch_run` 이력이 남는다.
이 셋 중 하나라도 빠지면 "콘솔이 자동으로 뭘 했는지 아무도 모르는" 상태가 된다.
계정 자동 전환과 한도 깨우기도 같은 세 조건을 지킨다 — 할 일은 코드가 정하고, 설정 화면에서 끄고, 할 때마다 전환 기록·이슈 로그·알림이 남는다([`docs/sessions.md`](sessions.md) 「계정 한도 대응」).

**저절로 뜨는 답 초안도 같은 세 조건을 지킨다**(이슈 #20494 판 3). 팀원이 보낸 요청이 내게 오면 관제소가 사실 물음의 답 초안 세션을 띄울 수 있다. ① 무엇을 띄울지는 코드(`askdraft` 와 상한 다섯 — 하루 10번, 한 사람이 보낸 것 하루 5번, 같은 요청은 공이 올 때마다 한 번, 동시에 하나, 한 번에 15분과 3달러 — 하루 10번과 한 사람 5번은 저절로 뜬 행(`how='auto'`)만 세고 사람이 누른 것은 뒤 셋에만 묶인다)가 정한다. ② 설정 화면 「팀원 요청」 카드의 `ask.draft_mode` 로 끄고, 공장값이 끈 쪽(`manual`, 누를 때만)이다. ③ 띄울 때마다 `ask_draft_run` 행이 남는다. 줄 선 행을 집어 띄우는 곳은 콘솔 상주 스레드 `askdraft` 하나다 — 배치(`batch.service`)는 Type=oneshot 이라 거기서 띄우면 세션이 배치와 함께 죽는다. 이 세션은 초안까지만 쓰고 보내기는 사람이 카드에서 누르며, 계정 여유 브레이크(`launchgate.acct_block(conn, "askdraft")`)는 누를 때도 걸린다 — [`sessions.md`](sessions.md) 「답 초안 세션은 이슈 세션이 아니다」.

- **token + 허용 목록**(공통): token은 gitignore 파일(`~/.watchdog/token`)에서 읽고
  **URL에 두지 않는다**. 빈 토큰이면 fail-closed(403)·`hmac.compare_digest`(utf-8
  bytes) 상수시간 비교. 동작은 `ops`(핵심 relay 셋·「지금 업데이트」 `update-now`와 플러그인이 등록한 것 — home 의 슬롯 종료, Claude 계정 전환)의 이름→명령으로만 — 임의 명령 불가, argv는
  `subprocess.run(shell=False)`. 파라미터 검증(슬롯 정수만)으로 셸 인젝션 차단.

**앱 토큰 문**(이슈 #20594)은 토큰 갈래가 하나 더다. 모바일 앱이 `POST /api/app/link` 로 코드를 내고 받은 앱 토큰(`wdp_…`)은 머리 `X-WD-App-Token` 에 싣는다 — 사외 길(중계)이 `Cookie`·`Authorization`·`x-watchdog-relay-*` 를 떼도 이 머리는 남아서다. 코드는 화면 토큰(`X-Watchdog-Token`)으로 받는 `POST /api/app/code` 가 내주고(60초, 한 번), 같은 머리로 `POST /api/app/qr` 가 코드와 QR 그림(`WDAPP1 <주소> <코드> <지문 43자> <console_id>`, 주소는 `config.OPS_SVC_BASE`)을 한 벌로 내준다 — 주소가 루프백이거나 http 이거나 너무 길어 QR 에 안 들어가거나(주소 136자 넘음) 이 프로세스가 TLS 를 싣지 않았으면 코드를 만들지 않고 409 `loopback`·`http`·`long`·`cert` 와 까닭을 준다(이 차례로 가린다). 답의 `url` 은 사외 길(도메인)로 열어도 이 콘솔의 직접 주소 그대로다 — 본문을 `config.json_as_written` 으로 적어 사외 주소 바꿔 쓰기에 안 걸린다. 지문은 파일이 아니라 콘솔이 TLS 를 싣던 순간 읽어 둔 첫 인증서의 것이다(`tlsserve.leaf_mark`). QR 글과 코드는 그 답에만 실리고 `no-store` 라 로그·주소 줄·캐시에 안 남는다. 코드 끝점 말고는 토큰을 `appdoor.handle` 이 잰다(표의 `auth="tool"`). 토큰은 sha256 16진만 두고 끊으면 그 자리에서 죽는다. 푸시 허가증·잠그는 열쇠는 관제소가 보낼 때 써야 해 `app_phone` 행에 원문이고, 끊으면 비운다. `push` 의 본문은 이 폰의 알림 길 전부다 — 팀 서버 길 `{server, permit}`(짝, 하나만이면 400)과 직접 보낼 폰 주소 `addr`(1~512자 `[A-Za-z0-9:_-]`, 비밀이라 `app_phone.addr` 에만 두고 끊으면 비운다)이고 빠진 길은 지우며 `{}` 는 모두 지운다. 답 `{own}` 은 이 관제소가 직접 보낼 키(`config.FIREBASE_KEY`)를 가졌나다(`link` 의 답에도 같은 칸). 이 문이 받은 값으로 관제소가 밖으로 나가는 곳은 `push` 로 알린 팀 서버 주소 하나(직접 보내기는 Firebase 하나)이며(`https://`, 또는 루프백·팀 서버 주소의 `http://`), 사용자 정보가 든 주소는 거절한다. 폰 파일 끝 셋(`files/beat`·`files/list`·`files/done`, 이슈 #20704)은 같은 앱 토큰을 쓰되 사외 길(중계)로 오면 토큰을 재기 전에 403 `relay` 다 — 파일 이름이 팀 서버를 지나지 않는다. 설정 「폰 앱」 카드의 「옮긴 파일 지우기」 줄도 도메인으로 연 화면에는 수와 때만 싣는다. 알림에서 바로 답하기 끝 둘(이슈 #20790)은 `POST /api/app/answer`(`{d, k, o, once}`, 누른 답을 10초 들고 있는다)와 `POST /api/app/answer/undo`(`{d, once}`, 그 사이 되돌린다)이고 같은 앱 토큰을 쓴다(사외 길도 받는다). 판정과 저장은 `phoneanswer` 가 하고, 이미 답했거나 답할 수 없는 결정은 409, 넘긴 뒤의 되돌리기는 409 `late` 다.

**이 일 지켜보기 끝점**(이슈 #20791) 둘이 있다. 화면은 `POST /issues/<번호>/watch`(`act` = `on`·`off`·`undo`)를 쓰기 토큰으로 부른다. `on`·`undo` 는 사람 손이 아니면 403 이고, 이은 폰이 없거나 지켜볼 수 없는 이슈면 409 다. 같은 주소의 `GET` 은 켜짐과 그 아래 줄을 읽기만 한다. 앱은 `POST /api/app/watch`(앱 토큰, `{act, id, bar, blocked}`)를 쓴다. `off` 는 그 번호를 끄고(이미 끝난 번호도 성공), `more` 는 시간이 다 된 번호를 다시 켜며(못 켜면 409 `gone`), `drawn` 은 폰이 막대까지 그렸는지(`bar`)와 알림을 막았는지(`blocked`)를 적고, `again` 은 지금 글을 그 폰에 다시 보낸다(`id` 없이도 받는다). 상태를 정하고 보내는 일은 `livewatch` 의 스레드가 하므로 요청은 기다리지 않는다.

**한눈 알림 끝점**(이슈 #20886) `POST /api/app/glance`(앱 토큰, `{"on": 참거짓, "pc": 참거짓}`)는 켜기, 새로 고침, 앱을 열 때, 폰을 다시 켰을 때가 함께 쓴다. `on` 이 참이면 그 폰을 적고 답에 지금 값을 싣는다(`{"glance": {"at", "run", "pcs"}, "dec", "dec_at"}`, 못 센 것은 칸이 없다). `pc` 는 그 폰이 PC 부하를 보이고 있다는 말이다. `on` 이 거짓이면 지우며 이미 없어도 200 `{"ok": true}` 다. 칸이 빠지거나 참거짓이 아니면 400 `input` 이고, 이 끝을 모르는 옛 관제소는 404 `path` 다. 처리 중 수는 60초 안에 센 것이 있으면 다시 안 센다. 사람이 누른 것으로 세지 않는다.

**DB 문**(이슈 #20676)은 명령이 아니라 SQL 이 들어오는 길이다. 평소에는 없고 `[pc] loopback` 을 켰을 때(지금은 관제소 PC 의 시험뿐)만 유닛 하나가 뜬다.
네트워크 포트는 열지 않는다. 문은 `~/.watchdog/run/door.sock`(0700 폴더 안의 0600 유닉스 소켓)에서만 듣고, 붙은 쪽의 사용자를 `SO_PEERCRED` 로 확인해 같은 사용자만 받는다.
관제소 PC 안에서는 새 권한이 아니다 — 닿을 수 있는 사람은 지금도 DB 파일을 바로 열 수 있는 그 사용자다. 문은 기본 자리의 DB 만 연다(시험의 문은 예외).
작업자 PC 에서는 다르게 읽어야 한다. 다리(관제소 PC 가 건 ssh 의 소켓 넘기기)가 그 PC 에 놓은 `db.sock` 에 그 계정으로 붙으면 관제소 PC 의 이슈 DB 를 아무 SQL 로나 읽고 쓴다.
문은 `ATTACH` 와 `VACUUM INTO` 를 막아 관제소 DB 말고 다른 파일에는 닿지 못한다. 관제소 DB 는 작업자의 그 사용자가 마음대로 고칠 수 있으니 작업자는 자기 PC 만 둔다(설계서 `specs/2026-12-23-console-pc-20672-design.md` 「남는 위험」).
작업자 쪽 짝 `pcagent link` 는 `owner.json` 이 없거나 자기가 관제소 PC 라고 하는 PC, 아는 번호보다 작은 다리를 거절한다.
켜고 끄고 보는 법은 [`docs/deploy.md`](deploy.md) 「DB 문과 다리」.

**작업자 PC 에서 콘솔에 닿는 소켓**(이슈 #20676). 부탁을 나르는 다리는 `ssh -R` 로 작업자의 `run/console.<이음>.sock` 을 콘솔의 주소와 포트에
잇고, 작업자 쪽 짝이 `run/console.sock` 링크를 그 새 이름으로 바꿔 끼웁니다. 관제소 PC 자신(loopback)에게는 넘기지 않습니다. 세션이 부르는 명령과
훅은 `config.cli_request`·`config.console_opener`(`bin/console` 은 `console_conn`)를 지나고, 발사문과 대화 글의 받기 줄은 `{wd_bin}/watchdog fetch` 로 적어 그 PC 의
명령이 토큰을 머리에 싣고 소켓으로 갑니다(이슈 #20757). 이미 지어 둔 글의 `{wd_curl}` 은 그 PC 가 계속 `curl --unix-socket …` 꼴로 채웁니다. 주소는 원래 것을 그대로 써서 인증서를 그 주소로 확인합니다. 시험용 사본 콘솔의 주소는 소켓으로 안 보냅니다. 링크는
다리가 끊겨도 걷지 않습니다. 걷으면 명령이 말없이 직접 주소로 갑니다. 끊긴 동안에는 「관제소로 가는 소켓이 안 받는다 — 다리가 끊겼다」로 집니다.

루프백 포트가 아니라 유닉스 소켓인 까닭: 콘솔 화면에는 쓰기 토큰이 실리고 직접 주소의 문(공장값 끔)을 켜지 않으면 로그인이 없어, 루프백 포트로
내놓으면 그 PC 의 다른 사용자가 열 수 있습니다. 0700 `run/` 폴더 안의 소켓은 같은 사용자만 닿습니다.

### 웹 콘솔(`console.py`, wg0:8097, https)

- **직접 주소의 문**(이슈 #20757) — 루프백이 아닌 주소에 묶였거나 직접 주소를 다른 PC 가 대신 받는 관제소는 직접 주소(8097)와 미리보기(8100)를
  등록한 기기만 열게 할 수 있다. 공장값은 끔이고 루프백에만 묶인 관제소에는 없다. 켠 뒤 명령과 훅은 토큰 파일의 값을 머리에 실어 지나가고, 화면에는
  그 값에서 파생한 화면용 토큰이 실린다(쓰기 라우트는 둘 다 받고 문은 파일의 값만 통과로 친다). 지나가는 길, 등록, 켜고 끄기 →
  [`docs/deploy.md`](deploy.md) 「직접 주소의 문」.
- **PC 에 붙기의 길**(이슈 #20898) — 켜면 화면에서 셸을 연다. `GET /term`, `/term/*`(`open`·`up`·`down`·`pair`), `/api/term/*`(`watchdog term`),
  `/settings/term/*`(설정 카드), `/search/pcs`. 공장값은 끔이고 허락한 기기에서만 열린다. 친 글과 화면 글은 브라우저와 콘솔 사이에서 잠그며 로그와 DB 에 안 남는다.
  `secretgate` 는 잠근 글을 훑지 못해 `/term/open`·`/term/up/<채널>` 을 안 훑는 길로 적었다. 자세한 것은 [`docs/console-screens.md`](console-screens.md) 「터미널」 절.
- **https 다**(이슈 #732) — `tlsserve.py` 가 연결마다 TLS/평문을 가르고 평문은 308 로 돌려보낸다. 인증서 발급·배치·게이트는 [`docs/deploy.md`](deploy.md) 「인증서」, 앱·링크는 [`docs/install-app.md`](install-app.md).
- 화면별 노하우(이슈 트래커·결과 리포트·홈 타일·`/work`·`/assist`·fragment 캐시·
  배포 사본) → [`docs/console-screens.md`](console-screens.md) SOT.
- 세션(`claude --bg`) CLI 계약 → [`docs/sessions.md`](sessions.md) SOT.
- **이슈 출처는 `/issues` 에서 보인다**(이슈 #619) — `src_kind` 11종을
  `tracker.create`/`add_log` 목구멍 하나에서 잡아 상세 머리 카드와 로그 줄에
  낸다. CLI 를 새로 만들면 `config.cli_src_headers()` 를 POST 마다 실어라 —
  안 실으면 서버가 사람이 폼에서 친 것으로 기록한다(그물
  `tests/test_cli_src_headers.py`) → [`docs/console-screens.md`](console-screens.md)
  `/issues` 절 SOT.
- **찾기는 검색 창 하나**(이슈 #619 → #1409) — 어느 화면 위에서나 뜨는 창(`/`·Shift 두 번·머리 단추·Ctrl+K 동작)이고
  `/search` 는 같은 부품의 페이지 꼴이다. 이름은 이름 색인(콘솔 메모리), 관제소 갈래와 대화 1층은 본문 색인
  (`~/.watchdog/search`, 이슈 #1382), 대화 2층은 mangru FTS(접두 `~`). 짓는 쪽은 둘이다 — 대화 캐시는
  `talk-index.timer`, 본문·이름 색인은 색인기(콘솔 스레드 + 같은 타이머의 `indexer.py once` 백업 — 이름 색인은 스레드만).
  **검색 경로는 절대 짓거나 갱신하지 않는다**(그물 `tests/test_talk.py`) →
  [`docs/console-screens.md`](console-screens.md) `/search` 절 ·
  [`docs/components.md`](components.md) 「본문 색인」·`talk.py` 절 SOT.
- **세션에 글을 넣는 경로는 둘** — `codesend`(/code 코드 코멘트 바구니, Stop 훅 우편함)와
  `sessionchat`(이슈 화면 세션 대화, 세션 수신 소켓 — 이슈 #807). 둘 다 사용자 행동(보내기)에만.
  콘솔이 띄우는 bg 세션은 wrapper 가 `crossSessionInbound: accept` 를 붙이고, 그 밖의 세션(사람이 띄운 세션과 그
  이어달리기)은 전역 설정 `~/.claude/settings.json` 의 같은 값이 받게 한다(2026-11-27) — 둘 다 없으면 소켓 글이
  승인 창에 붙들려 사람이 없는 세션은 서 있다(2026-09-30 실측). 결정 답·같은 이슈 깨우기 글이 그렇게 붙들리면
  `batch` 가 「전달했다」 대신 「승인 창에 걸렸다」로 적고 알린다(이슈 #2132).

- soft(핵심 `ops` 의 relay 셋 `relay-start`·`relay-stop`·`relay-answer`): `POST /op` + `X-Watchdog-Token` 헤더 → 확인 화면 없이 즉시 실행.
  보관 현황 「지울 것 보기」·「다시 재기」 `retention-plan`(이슈 #20485 — 재기만 하고 지우지 않는다, `POST /op?name=retention-plan&key=` 본문 `token`)도
  soft 다. 성공하면 303 으로 목록 화면 `/retention/clean/<키>/<목록 id>` 에 간다.
- hard(슬롯 종료 slot-down·Claude 계정 전환·지금 업데이트 update-now): `/confirm?name=`(토큰 없는 URL) → 브라우저 확인 폼(서버 주입 토큰)에서
  `confirm=1` 제출 → 실행. `/op` 직접 호출은 `confirm=1` 없으면 400. 동작의 실행 전 검사(`precheck`)에 걸리면 돌리지 않고 409(이슈 #20311).
  보관 현황 지우기 `retention-clean`(이슈 #20485, `POST /op?name=retention-clean&key=<키>&list=<목록 id>` 본문 `token`·`confirm=1`·`skip`)도
  hard 다. 확인 화면은 `/confirm?name=retention-clean&…` 이 따로 그리고, 실행 전 검사에 걸리면 409 로 그 확인 화면을 띠와 함께 다시 그린다.
  성공하면 303 으로 기록 화면 `/retention/cleaned/<번호>` 에 간다.
- 설정 화면의 링크와 플러그인 동작(이슈 #20434): `POST /settings/links/{add,edit,remove,restore,move,relink,look,take}` 와 `POST /settings/plugins/release` 다.
  토큰은 본문 칸 `token` 이고 답은 JSON 이다. 사람이 누를 때 쓰고, 화면이 실린 뒤 스크립트가 부르는 `look` 은 읽기만 한다. `release` 는 멈춘 플러그인의
  기록만 지우고 콘솔을 다시 띄우지 않는다. 자세한 것은 [`docs/console-screens.md`](console-screens.md) 설정 절의 「내 링크」 카드 항목이다.
- 내 도구 이어 붙이기(이슈 #20434 판 4): `POST /api/connect/start`(헤더 토큰, 본문 폼 또는 JSON `folder`)와 설정 카드 폼 `POST /settings/connect`(본문 칸 `token`,
  띄우면 그 이슈로 302)다. 둘 다 사람이 누른 단추·명령이라 확인 화면이 없다. 이슈를 만들고 세션 하나를 띄울 뿐 도구 폴더에는 쓰지 않는다. 명령은
  `watchdog connect`, 링크 단계는 세션이 `watchdog mylink add`(같은 `POST /settings/links/add`)로 한다 — 안내는 [`docs/connect.md`](connect.md) 0절이다.
- 바깥 도구 문(이슈 #20434 판 2): `GET /api/tool/v1/{now,issues}`·`POST /api/tool/v1/{issues,notify}` 는 `Authorization: Bearer` 도구 토큰만 받고
  공유 토큰은 401 이다(`tooldoor.handle` 이 직접 잰다, 사외 길은 404). 도구 토큰 관리 `POST /api/tooltoken/{add,list,off}` 는 `X-Watchdog-Token` 헤더 토큰이고
  CLI 는 `watchdog tool` 이다. 폰 파일 주소 셋(`GET /api/tool/v1/phone-files`·`GET`/`POST /api/tool/v1/phone-deletes`, 이슈 #20704)은 판이 아니라 도구 토큰의 폰 파일 권한을 본다. 권한은 `POST /api/tooltoken/phone`(`watchdog tool phone`)으로 바꾼다. 팀원이 읽는 안내와 예시는 [`docs/connect.md`](connect.md) 6절, 답 꼴의 정본은 `tests/test_tooldoor_contract.py` 다.
- 대화 동작(이슈 #20544): `POST /talk/<번호>/<동작>` 이고 동작은 `promote`·`unpromote`·`rename`·`archive`·`unarchive`·`pin`·`unpin`·`seen`(`plainchat.OPS`)이다. 토큰은 본문 칸 `token`(폼 토큰, URL 에 두지 않는다)이고 답은 JSON 이다 — 됐으면 200 `{"ok": true, "id"}`, 대화였던 적이 없는 번호는 404, 안 되는 상태는 409 와 `error`. 새 대화 `POST /talk/new` 와 같은 사람 행동(단추)이다. 관제소 밖에서 연 세션에 번호를 주는 `POST /talk/open`(본문 칸 `token`·`sid`)도 사람이 행을 눌렀을 때만 간다. CLI `bin/talk-to-issue` 는 같은 `promote` 를 부르고(세션이 부르면 `told`), 알림은 콘솔 15초 고리와 감시 점검이 `plainpush.check` 로 돌린다 — 끄기는 `notify.lane.*`, 결과만 끄기는 `chat.answer_push`. 화면·상태 노하우는 [`docs/components.md`](components.md) `plainchat.py`·`plainlist.py`·`plainpage.py`·`plainpush.py` 행이다.
- 화면: `/infra` 현황 — 첫 탭은 성능(5초 값 갱신), 점검 탭은 `/infra/check`(`snapshot.json`, 30초 자동 갱신, 이슈 #20163). `/claude-run` 은 이슈 #354로 내비 등재가 빠지고 `/inbox` 로 302 한다.
  `/sessions` 는 세션 목록(이슈 #1024)이다(`/sessions/stop`·`/cleanup` POST 는
  남는다 — 끄기 단추는 이슈 없는 백그라운드 세션에만 선다) — 상세 [`docs/console-screens.md`](console-screens.md). 감사: `~/.watchdog/ops.log`.

### 새 버전 저절로 깔기(이슈 #20877)

사람이 누르지 않고 「지금 업데이트」(hard op)와 같은 실행기를 띄우는 길이 하나 있다. `batch.py` 밖의 자동 발사라 같은 세 조건을 지킨다.

- 무엇을 띄울지는 코드가 정한다. 5분 점검의 `autoupdate.tick` 이 `updaterun.start` 만 부르고, 공개 설치가 아니면 아무것도 하지 않는다.
- 설정 화면 「업데이트」의 「새 버전 저절로 깔기」로 언제든 끈다. 공장값이 끔이다. 팀 값으로 걸 때는 확인을 받는다.
- 띄울 때마다 실행 기록(`by: auto`)이 남고 업데이트 화면의 「설치 기록」에 보인다. 끝나면 알림이 간다.

## 찍은 사진(이슈 #20792)

사진이 들어오는 길은 둘이다. 폰 앱은 4MB 조각으로 보내고 브라우저는 한 장을 통째로 보낸다. 브라우저(「사진 붙이기」, 「어디에 넣을까」의 회의와 새 메모)는 `POST /app/share/photo/<묶음>[/<n>]` 에
화면 토큰을 싣고, 폰 앱 문 `/api/app/photo/new`·`part`·`state`·`drop` 은 앱 토큰을 잰다. 플러그인의 POST 는 본문을 글로 읽어 사진을 못 받으므로
핵심 라우트(`photonote.py`, `appdoor.py`)가 받아 플러그인의 제공자에 넘긴다. 저장과 규칙은 [`MEETINGS.md`](../plugins/meetings/MEETINGS.md) 「찍은 사진」.

**글로 옮기는 세션은 가둔다.** 사진 속 글은 남의 말이라 「이렇게 하라」가 적혀 있을 수 있다. 허용 규칙은 더하기뿐이라, 규칙만 좁게 주면 사람의
auto 모드와 허용 규칙, MCP 가 합쳐진다. 그래서 `run_claude(allow=[…], shut=["<묶음 폴더>"])` 로 띄워 그 폴더 읽기, `read/` 쓰기, 끝 명령
`plugins/meetings/bin/photo-done` 만 연다(`components.md` 「`bin/subexec-claude-run`」). 이 세션에 알림이나 그물에 닿는 명령을 열지 않는다. 사진은
이 세션 말고 바깥 서비스로 보내지 않는다. 옮긴 글을 읽는 회의록 정리 세션도 가둔다(이슈 #20882).

## 비밀값 넘기기(이슈 #20726)

세션에 비밀번호, 토큰, 열쇠가 필요하면 사람이 관제소 화면에 넣고 세션은 값을 보지 않은 채 명령에 넘긴다. 설계는
`specs/2026-12-25-secret-handover-20726-design.md` 다.

```bash
watchdog issue-secret <이슈번호> <이름> --why "<어디에 쓰나>"   # 결정 카드와 알림. 카드에는 「값 넣기」 링크만 있다
watchdog secret-run <이슈번호> <이름> -- <명령>                 # 값은 그 명령에만 들어가고 출력에 섞이면 `[가림: 이름]`
```

- 사람은 `/secret/<결정 번호>` 에서 넣거나 「안 넣는다」를 누른다. 그 답이 결정 답이 되어 기다리던 세션이 깨어난다.
- 같은 이름의 카드가 답을 기다리거나 값이 이미 들어 있으면 새 카드를 만들지 않고 그렇게 알린다. 값이 틀렸으면 `--again` 으로 다시 청한다(옛 값은 지운다).
- 다른 관제소가 청한 카드(팀 이슈)는 여기서 값을 받지 않는다. 필요 없는 카드면 「안 넣는다」로 닫는다.
- 값을 넘기는 길은 환경변수(기본), `--stdin`, `--file <변수>`, `--askpass` 다. 쓰는 법은 `watchdog secret-run --help` 다.
- 값은 DB 에 넣지 않는다. 메모리 디스크(`$XDG_RUNTIME_DIR`)의 0700 폴더에 두 조각으로 나눠 두고, 메모리 디스크가 없는 자리에서는 관제소 상태 폴더의
  디스크에 둔다(그때는 PC 를 다시 켜도 남는다). 지우는 때는 설정 `secret.keep` 이고, 길어도 7일이며, 이슈를 닫으면 tick 이 지운다.
- 꺼내는 길(`POST /api/secret/take`)은 `secret-run` 만 부르고 도메인으로 온 요청에는 없는 주소다.

**막는 것**: 화면에 친 값은 관제소의 DB, 이슈 기록, 결정 답, 알림, 요청 로그, 주소에 싣지 않는다. 카드에는 글로 답하는 칸이 없고 관제소와 팀
서버가 그 카드의 글 답을 거절한다. `secret-run` 은 명령 출력에 찍힌 값의 원문과 흔히 바뀌는 꼴(base64, 주소·JSON·HTML·셸 인코딩, 16진)을 가린다.
주소 꼴은 `encodeURIComponent` 와 브라우저·Node 의 `URL` 이 고쳐 적은 것까지다.

**못 막는 것** — 가리기는 실수를 막는 장치이지 경계가 아니다. 세션은 같은 계정으로 돈다.

- 세션이 일부러 꺼내는 것(파일로 적어 읽기, 뒤집거나 잘라 찍기).
- 값을 명령줄 인자로 펼치는 것(`mysql -p$PW`) — 그동안 `ps` 에 보인다.
- 값을 받은 프로그램이 자기 로그나 파일에 적는 것, 터미널(`/dev/tty`)에 바로 쓰는 글.
- 특수 글자가 든 값의 `printf %q` 와 `LC_ALL=C bash -x` 출력, 앞에 다른 글이 붙어 줄을 바꾼 base64, `xxd` 류 덤프.
- 사람이 대화에 직접 적은 값, 브라우저나 폰의 비밀번호 관리자가 물어 사람이 저장한 값.
- `--file`·`--askpass` 로 도는 `secret-run` 이 강제로(SIGKILL) 끊기면 그 0600 파일이 잠깐 남는다. 관제소 PC 는 tick 이 5분 안에 지우고, 다른
  PC 에서는 다음에 `--file`·`--askpass` 를 쓸 때 지운다(메모리 디스크면 PC 를 다시 켤 때도 사라진다).
- 도메인으로 연 화면에서 넣으면 값이 팀 서버의 메모리를 지나간다(화면에 그렇게 적는다). 사내 주소로 열면 지나지 않는다.
- 이 판을 아직 안 받은 팀 서버나 팀원 관제소에는 이 카드가 보통 카드로 보여 글 답 칸이 선다. 올릴 때까지다.

새는 자리는 `node tests/live/secret-leak.mjs` 로 잰다. 사본 콘솔에 가짜 값을 넣고 브라우저 저장소, DB, 로그, 백업, `ps` 의 명령줄을
`tests/live/secret_leak_scan.py` 로 훑는다. 화면, 길, 값 보관을 고치면 다시 돌린다.

### 비밀값으로 보이는 글은 저장하지 않는다(이슈 #20765)

설계는 `specs/2026-12-28-secret-gate-20765-design.md` 다. 콘솔에 오는 POST 는 라우트에 넘기기 앞에서 `secretgate.py` 가 훑는다. 비밀값으로
보이는 글이나 키 파일이 있으면 저장하지 않고 422 를 낸다. 답에는 자리, 줄 번호, 종류만 싣고 값은 싣지 않는다.

**막는 자리**: 새 이슈와 본문 고치기, 이슈 로그, 결정 올리기와 답, 후속·인계·합격선·판 장부·조수 원장, 프로젝트 개요, 대화 보내기·옮기기·새
대화, 세션을 띄우는 지시 글, 여기서 묻기, 인박스와 화면 마킹, 첨부, 권한 요청의 답. 안 훑는 길과 까닭은 `secretgate.ROUTES` 에 있고, 표에
없는 길은 훑는다. 바깥 도구 문의 쓰기(`put_issue`·`notify`)는 422 와 까닭을 돌려준다.

**보는 것**: 커밋 마스커의 패턴, 플러그인과 함께 쓰는 꼴 다섯(`claude-plugin/lib/secretshape.py`), 이 PC 의 실제 비밀값이다. 첨부는 글이면 앞
16MB 를 읽고(UTF-8, UTF-16, CP949), 글이 아니면 이름으로만 본다(`.p12`·`.pfx`·`.jks`·`.keystore`·`.kdbx`·`.ppk`). 파일 이름도 본다.

**막힌 사람이 할 수 있는 일**

- 비밀값 화면에서 넣기 — 이름을 정하면(`PASSWORD`·`TOKEN`·`KEY_FILE`·`SECRET` 가운데 걸린 종류의 것을 미리 채운다) 그 이슈에 값 카드를 만들고 `/secret/<결정 번호>` 를 연다.
  값이 든 이름은 덮지 않고 `PASSWORD_2` 로 넘어가며, 같은 이름의 카드가 답을 기다리면 그 카드를 연다. 이슈 번호가 아직 없는 새 글, 닫힌
  이슈, 팀원 요청 이슈, 글이 아닌 키 저장소에는 단추 대신 까닭 한 줄이 선다.
- 고쳐 쓴다 — 알림을 닫는다. 친 글과 고른 파일은 칸에 그대로다.
- 비밀값이 아니다, 그대로 저장 — 10분 동안 같은 길의 같은 칸에서 같은 값이 걸린 요청이 지나간다. 둘레의 글은 달라져도 된다. 기억은 콘솔
  프로세스에만 있어 콘솔을 다시 띄우면 잊는다. 저장되면 그 이슈의 로그에 `[검사 넘김]` 한 줄이 남는다(이슈가 없는 길과 팀원 요청 이슈는
  남지 않는다).

**명령과 세션**: `issue-log` 같은 명령은 종료 코드 1 과 함께 자리와 종류를 찍는다. 값을 `[가림]` 으로 바꿔 다시 쓴다. 넘기는 길은 사람에게만
있어, 세션 머리나 출처 머리를 단 요청은 사람의 승인이 있어도 막힌다.

화면을 떠나며 보낸 결정 답(`sendBeacon`)이 막히면 알릴 화면이 없어 「결정 답을 저장하지 않았다」 알림이 간다. 결정은 열린 채다.

규칙을 못 읽거나 훑기가 깨지면 저장한다. 콘솔에 오류 줄을 남기고, 규칙이 안 읽히는 것은 자체 점검 `secret_rules` 가 알린다
([`monitoring.md`](monitoring.md)).

**못 잡는 것** — 실수를 막는 장치이지 경계가 아니다.

- 이름과 값 사이에 `:`·`=` 같은 구분 없이 적은 비밀번호(「비번 …」), 값을 다음 줄에 적은 것.
- 압축 파일과 그림 속. 16MB 를 넘는 글의 뒷부분.
- 결과 리포트의 본문과 제목, 커밋 붙이기, `/settings/*` 의 글 칸(폴더 이름으로 이슈를 만드는 `/settings/connect` 포함).
- 모바일 앱의 상태 보고와 녹음 조각, 녹음 자동 수거가 올린 전사, 권한 요청 만들기(`/api/perm`, 세션 도구 호출의 사본).

**화면 쪽**: 알림은 `web/secretgate.js` 하나라 화면은 따로 할 일이 없다. `fetch` 는 이 파일이 감싸 묻고 되보내고, 화면째 나가는 폼은 나가기
전에 `/secret/check` 로 묻는다. `XMLHttpRequest` 로 보내는 화면만 422 에서 `wdSecret.answered`·`ask` 를 부른다(지금 셋 — `web/decsend.js`·
`web/sessionchat.js`·`issue_file_view.UPLOAD_JS`). 「고쳐 쓴다」 뒤에는 부른 화면이 처음 422 를 받으니, 새 화면은 실패했을 때 친 글과 고른
파일을 칸에 남겨야 한다. 알림이 어떻게 서는지는 [`console-screens.md`](console-screens.md) 「비밀값으로 보여 막힌 알림」이다. 알림이나 되보내는
길을 고치면 `node tests/live/secret-gate.mjs` 를 돌린다.

### 명령 출력의 비밀값 가리기(이슈 #20765)

플러그인 훅 `claude-plugin/hooks/env-mask.py` 가 환경을 찍는 Bash 명령(`env`, `printenv`, `set`, `export -p`, `declare -p`, `docker inspect`,
`/proc/<번호>/environ` 읽기 등, `bash -c`·`ssh`·`docker exec` 안도)의 출력에서 비밀 이름의 값, 주소 속 비밀번호, 위의 꼴, 이 PC 의 실제
비밀값을 `[가림: 이름]` 으로 바꾼다. 세션 기록에 남기 전에 가려야 해서 관제소가 아니라 훅이 한다. 3만 자를 넘어 따로 저장된 출력 파일도 그
세션의 `tool-results/` 아래면 고쳐 쓴다. 실패한 명령은 권한을 묻지 않는 모드에서만 `trap` 한 줄을 붙여 「성공 + `[종료 코드 N]` 줄」로 바꿔
가린다.

명령만 보고는 모르는 것(스크립트 파일이 찍은 환경, `echo $PW`)은 값으로 가린다. 훅이 받은 환경에서 비밀 이름의 값(12자 이상, 글자와 숫자가 섞인 것)이
출력에 그대로 나오면 바꾼다. 파일을 여는 명령(`cat`·`sed`·`grep`·`git` 등)은 뺀다 — 가려진 글을 보고 파일을 다시 쓰면 진짜 값이 사라진다. 셸 문이 값을 먼저 찾아보므로 없으면 파이썬을 띄우지 않는다.

**못 가리는 것**

- 묻는 모드의 실패한 명령, 배경으로 돌린 명령의 출력 파일.
- 훅이 받은 환경에 없는 값(컨테이너, 원격)을 스크립트나 `echo $PW` 로 찍는 것, 그런 값이 든 `.env` 파일을 여는 명령, 짧은 값, 일부러 바꿔 찍는 것. 명령줄에 적은 코드(`python3 -c`·`node -e`·`ruby -e`·`perl -e`·`php -r`·`jq`·`awk`, 파이썬 here-doc)가 환경을 통째로 찍는 것은 가린다.
- 실패한 명령 가운데 스크립트 파일 안에서 환경을 찍은 것과 `echo $PW`(실패한 출력은 훅이 못 고친다), `python3 -c` 안에서 `/proc/…/environ` 을 여는 꼴(코드에
  빈칸이 있으면), 64KB 를 넘는 명령, `exec` 가 표준 출력을 파일로 돌리는 명령, `trap` 낱말이 든 명령, `exec` 로 셸을 바꾼 뒤 실패한 명령.
- 훅이 받은 환경에 없는 값(컨테이너와 원격)이 따옴표 없이 여러 줄로 찍힐 때의 둘째 줄부터. 비밀 키는 끝까지 가린다.
- API 모델 구동기의 세션. 이 훅은 Claude Code 에서만 돈다.

화면째 나가는 폼은 묻는 동안 막혔다가 지나가면 같은 폼이 다시 나간다. 그래서 `submit` 듣개는 한 번의 누름에 두 번 불릴 수 있다. 두 가지를 지킨다.

- 한 번 쓰는 표식(확인 창을 거쳤다, 화면째 다시 낸다)을 지닌 듣개는 `form.__sgGo` 가 서 있으면 바로 물러난다(`web/launch.js`·`web/fresh.js`·`web/req_card.js`).
- 폼이 나간 것으로 보고 잠그거나 적는 듣개는 다음 틱에 `e.defaultPrevented` 를 보고, 막혔으면 되돌린다(`web/submit_guard.js`·`web/sessions.js`).

이 약속을 잊은 듣개가 있어도 사람이 한 번 누른 폼을 두 번 묻지는 않는다. 시험은 `tests/test_secretgate_forms_js.py` 가 진짜 듣개를 함께 실어 잰다.

셸 묶음이 없는 리포트 열람과 문서 창에는 `ui.mark_float` 이 같은 알림을 싣는다. 그 문서의 꾸밈과 섞이지 않게 섀도 뿌리에 서고, 셸이 주던 글꼴과 단추 바탕은 `web/secretgate_float.css` 가 준다.

## 일일 브리핑

평일 «개시»·«마감». 켜진 채 심기지만 켜짐과 시각은 배치 화면 `/batch` 가 정본이라, 거기서 끈 관제소에서는 돌지 않는다(이슈 #20226). google 플러그인 몫이라(판 G, 이슈 #1022)
집계와 렌더, 발행은 `plugins/google/briefing.py` 가 하고, 배치 등록은 `plugins/google/gjobs.py` 의
`day-open`/`day-close`, 콘솔 라우트는 `/briefing/<날짜>/<슬롯>` 이다. 배치 세션은 수집, note, 발행을
`bin/briefing` 으로 콘솔에 시킨다. 세션이
따를 note 작성 지침은 `briefing.py guide --slot <슬롯> --day <날짜>` 가 정본이다. 노하우 →
[`docs/components.md`](components.md) `plugins/google/briefing.py` 절 SOT.

## 팀 서버(서버 모듈)

팀 이슈의 원본은 팀 서버(`server/`, `bin/watchdog-server`)가 든다 — 이슈 API·변경 일지·리포트와 첨부·포털·연결 토큰(이슈 #2294).
콘솔 모듈과 플러그인을 import 하지 않는다(`tests/test_server_boundary.py`). 콘솔에서는 `teamapi.py` 와
`watchdog team check` 로 닿는다. 팀 모드(실행기·팀 머지 큐·계정 풀)는 걷었고 되살리지 않는다(그물 `tests/test_no_team_mode.py`).
설치·사이트 키·유닛·nginx·백업과 되돌리기는 [`docs/deploy.md`](deploy.md) 「서버 모듈」, 계약은
`specs/2026-12-03-team-shape-pan-b-server-module.md` 2.3·2.4.

**팀에 드는 길(이슈 #20573)** — 팀원 PC 가 팀에 드는 길은 `bin/install --join <주소> [--code <코드>]` 하나이고, 팀 서버 포털의 「관제소 설치」가 그 명령을 준다.
`bin/install` 은 팀 서버 주소와 연결 토큰을 묻지 않고, `--team-url`·`--team-token-file` 은 2 로 끝난다. 코드를 연결 토큰으로 바꾸고
클론을 팀 버전으로 옮기는 일은 `installjoin.py`, 설치 기록의 갈래와 떠날 때 클론을 `main` 에 세우는 일은 `installrec.py` 몫이다.
이미 든 설치의 갱신은 `--join` 을 다시 치는 것이 아니라 화면의 「지금 업데이트」나 `bin/install --update` 이고(이슈 #20574), 팀 서버가 알려 준 팀 버전을 받는 일은 `teamtake.py` 몫이다.
설치와 배포 차례는 [`docs/deploy.md`](deploy.md) 「팀 설치」와 「서버 배포 차례」.

**팀원 요청(이슈 #20494)** — 팀원이 다른 팀원에게 묻고 답하는 길도 팀 서버가 든다. 요청은 팀 이슈 하나와 `ask` 행 하나이고, 받은 사람은 관제소 없이 포털(`/asks`)에서 폰으로도 답할 수 있다.
터미널의 Claude 가 쓰는 요청 토큰(`wda_`, `conn_token.scope='ask'`)으로는 팀원에게 글을 보내지 못한다. 초안과 답 초안을 올리고, 파일을 달거나 끄고, 받은 답을 끝낼 수만 있다. 서버는 보내기와 공 넘기기를 요청 토큰에 403 `ask_only` 로 막고, 연결 토큰이어도
`src.kind` 가 `web`(로그인한 포털 화면)이 아니면 403 `person_only` 로 막는다. 그래서 요청이 나가는 것은 늘 사람이 포털에서 단추를 누른 뒤다. 못 보는 요청은 일지 받기와 번호 읽기 모두에서
없는 번호와 같게 보이고, 이 판단은 `server/asks.py` 하나가 한다. 팀원 요청 이슈는 서버가 일반 끝점의 쓰기를 409 `use_ask` 로 막고, 사람 손이 아닌 자동 일(정리자·분류 제안·판 깨우기)은
`tracker.by_hand_clause` 로 이 이슈를 고르지 않는다. 세부는 [`docs/components.md`](components.md) 의 `server/asks*.py` 행과 설계서 `specs/2026-12-17-ask-teammate-20492-design.md` 다.

**팀원 요청 — 관제소 쪽(이슈 #20494 판 2)** — 관제소는 요청을 이슈 출처 글(`tracker.ASK_SRC`)이 아니라 일지의 `ask` 줄이 채우는 사본 표 `team_ask` 의 행으로 알아본다(`tracker.is_ask(conn, 이슈)`). 출처 글은 서버가 요청 이슈를 지을 때 싣는 글일 뿐이다 — 글만 흉내 낸 보통 팀 이슈가 요청 행세를 해 정리·알림·열린 결정 셈을 비껴가지 못하게 하려는 것(M-4)이고, 서버도 일반 이슈 만들기 끝점(`POST /issues`)에서 그 출처를 422 `ask_src` 로 거절한다(요청은 `asks.send` 만 만든다). 사본 표 셋(`team_ask`·`ask_wait`·`ask_notice`)은 합류한 콘솔에만 서고 서버 DB 에는 없다.
요청을 내보내는 것은 관제소 화면의 폼 둘뿐이다 — `/asks/draft/<초안>` 의 보내기와 요청 카드의 공 넘기기(`/issues/<번호>/ask-turn`). 명령 출처 머리(`X-Watchdog-Src: cli:…`)나 세션 머리(`X-Watchdog-Session`)가 있는 요청은 서버를 부르지 않고 403 이고, 세션은 `watchdog team-ask` 로 초안까지만 올린다. 서버에 못 닿으면 보낼 칸(`sync_outbox`)에 쌓지 않고 거절한다(503) — 나갔는지 모르는 답을 두지 않기 위해서이고, 같은 `op_id` 로 다시 누르면 서버가 한 번만 받는다. 받은 글을 세션에 넣을 때는 늘 `tooltoken.wrap_teammate` 로 감싼다. 알림(공이 넘어옴·기한)과 답으로 이어 가는 길은 [`sessions.md`](sessions.md) 「팀원 요청 답으로 이어 가기」, 화면은 [`console-screens.md`](console-screens.md) 「팀원 요청 카드와 `/asks`」다.

**자기 PC 에 일을 나누는 것(`pcs`·`pcagent`·`pc_view`·`pcgoes`·`pccheck`·`pcrun`·`pcsnap`·`bin/pc`·`bin/pc-run`, 이슈 #20228)은 팀 모드가 아니다** — 가르는 기준 셋이다. ① 관제소 하나가
자기 PC 를 자기 ssh 키로 부른다. PC 쪽에 서버에서 일을 끌어가는 상주 프로그램이 없고, `pcagent` 는 ssh 강제 명령으로 호출마다 뜨고 끝난다. PC 쪽 실행은 `systemd-run --user` 유닛이다(실행 한 건마다 하나).
② 팀 서버(`server/`)와 `teamapi` 를 거치지 않는다. 남의 PC 는 없다. ③ 계정을 나누지 않는다. PC 마다 사람이 만든 장기 토큰 한 장을 그 PC 에
두고 관제소는 토큰을 들거나 돌리지 않는다. 그물은 `tests/test_pcs_boundary.py`(위 둘을 import 하지 않고 걷은 표를 읽지 않는다).

**팀 주기 작업(이슈 #20223 판 3)** — 팀 저장소(EdgeSquare)의 주기 작업은 팀 서버가 일정과 장부를 들고, 143 호스트의 작업 실행기가 1분마다 차례를 묻는다.
서버는 아무것도 실행하지 않는다. 실행기는 `register`(저장소가 선언한 작업) → `turn`(내 차례?) → `result` 를 밟고, 서버는 기계 토큰(`user.kind='machine'`)만
그 세 끝점에 들인다. 켜고 끄기·일정 고치기·지금 돌리기는 관리자 사람 토큰만 낸다(403 `admin_only`·`machine_not_allowed`·`machine_only`). 기계 토큰은 관리자가
포털 `/token` 에서 발급하고(`watchdog-server machine token <이름> --repo <저장소 키>` 도 같다 — 토큰 하나는 저장소 하나에 묶인다) 143 에 두는 일은 사람이 한다. 실행기를 걷은 팀 실행기와 가르는 세 원칙은 CLAUDE.md 「팀 서버」다.
놓침은 서버가 판정한다 — 차례를 물을 때 유예(15분)를 넘긴 슬롯은 돌리지 않고 「놓침」 이력 한 행으로 남기고, 실행기가 아예 안 온 차례는 목록이 `overdue_slot` 으로 낸다.
결과 없이 시한(`timeout_s`)에 5분을 더해 지난 실행은 서버가 `timeout` 으로 닫는다. 콘솔은 `teamjobs.py` 가 일지를 받아 보관하고(`GET /teamjobs` 로 tick 마다 새로 받고, 도는 중·대기 작업이 있는 동안은 `team-sync` 스레드가 1분에 한 번 더 받는다 — 이슈 #20427)
`/batch` 의 EdgeSquare 자리 「공용 · 팀 서버가 돌린다」 갈래에 보인다. 알림은 서버가 아니라 각 콘솔이 일지의 결과 바뀜(성공 → 실패)과 놓침으로 자기 PC 에서 낸다.
계약은 `specs/2026-12-03-team-shape-pan-b-server-module.md` 2.3·2.4(이슈 #20223 판 3 개정)와 `specs/2026-12-10-periodic-jobs-20223-design.md` 2.4.

**팀 사용량 합계(이슈 #20436 판 4)** — 켠 사람의 콘솔이 날짜마다 접은 토큰 사용량 합계를 팀 서버에 올리고, 보낸 사람끼리 사용량 화면의 「팀」 탭에서 본다(`usageshare.py`·`server/usage_srv.py`). 서버는 받아 두고 돌려줄 뿐 아무것도 실행하지 않고, **일지(`team_change`)에 싣지 않는다** — 일지는 모든 콘솔이 받아 가므로 실으면 보지 말아야 할 사람에게 간다. 보내기는 배치 한 줄(`usage-share`, 09:00·13:00·19:00)이고 위 「명령 경로」의 세 조건을 지킨다. ① 무엇을 올릴지는 코드(`usageshare.ROW_KEYS` 열둘과 `fold`)가 정하고 ② 설정 `usage.team_share`(공장값 「보내지 않음」)와 `/batch` 에서 언제든 끄며 ③ 발사마다 `batch_run` 이력이 남는다. 지우기는 사용량 화면의 확인 카드를 거친 사람 누름(`POST /usage/clear`)만 한다. 누가 보나는 팀 설정 `usage.visibility`(포털 「팀 설정」)다. 화면의 갈래는 [`console-screens.md`](console-screens.md) 「`/usage` 토큰 사용량」 팀 탭 절.

**팀 값(이슈 #20575)** — 팀 관리자가 설정 칸을 팀 기본값이나 잠금으로 걸면 팀 서버가 칸마다 한 행(`console_setting`)을 들고, 합류한 콘솔이 일지로 받아 설정 표의 사본(`team.srv.cs.<키>`)에 둔다. 서버는 값의 뜻을 모르고 아무것도 실행하지 않으며, 읽고 쓰는 것은 모두 콘솔 몫이라 걷은 팀 모드가 아니다(그물 `tests/test_server_boundary.py`·`tests/test_no_team_mode.py` 가 그대로 초록이다).
끝점은 `GET /console-settings`(사람 누구나, 콘솔이 사본을 채울 때 부르고 서버는 이 부름으로 그 토큰을 「받은 관제소」로 센다)와 관리자만 쓰는 `POST /console-settings/<키>`·`/<키>/clear` 다. 콘솔은 걸고 푼 답으로 자기 사본을 바로 고치고, 켜진 다른 콘솔은 30초쯤 안에 받는다. 서버가 끝점을 모르는 옛 판이면 404 로 가려 `team.srv.cs_api=old` 를 남기고, 그 콘솔은 ⋯ 메뉴만 안 서고 나머지는 그대로 돈다(옛 서버는 팀 값을 내지도 않는다).
`release.COMPAT` 은 올리지 않았다. 화면과 값의 차례는 [`console-screens.md`](console-screens.md) 「팀 값」, 서버를 올리는 차례는 [`deploy.md`](deploy.md) 「서버 모듈」이다.

## 위치 글자 자리표시자(「## 배포」 절에서)

**발사문과 문서에 관제소 위치 글자를 적지 않는다**(이슈 #1052). 발사문·대화 글은 f-string 이든 정적 글이든 자리표시자
`{wd_bin}`·`{wd_dir}`·`{wd_ctx}` 로 쓰고 실행기가 실행 직전 `prompt_pieces.fill_machine` 으로 채운다. 사람 글을 끼우는
자리는 `protect` 로 감싼다(이슈 #1153). 화면·CLI 출력으로만 나가는 안내는 `config.CLI_BIN` 을 잇고, 문서는 「관제소 디렉터리」·「배포 자리」라는 이름과 `<관제소>/bin/…` 꼴로 쓴다([`docs/deploy.md`](deploy.md)).

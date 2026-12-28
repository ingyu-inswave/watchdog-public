# diff-report — git 변경을 IDE 없이 보는 리포트

작업 결과를 확인하려고 IDE 를 열거나 `git diff` 를 훑는 것은 느리다. 이 도구는 커밋 범위 하나를
받아 **파일 트리 · 커밋 목록 · 변경 diff · 세션 요약**을 한 페이지로 만든다. 브라우저로 열면 끝이고,
링크로도 첨부로도 보낼 수 있다.

`watchdog:session-report` 스킬이 이 도구를 쓴다 — 절차는 그 스킬이 SOT 이고, 여기는 도구 사용법만 둔다.

## 자리

본체는 관제소 디렉터리 안 `diff-report/` 다(이슈 #1052). 관제소 콘솔의 `/code`·`/git` 이 여기의 렌더 함수를
싣고(`codeview`·`gitlog` 의 `DIFF_REPORT_DIR`), 배포 사본도 `diff-report/*.py`(테스트 빼고)를 함께 옮긴다.
저장소의 옛 자리 `tools/diff-report/` 는 디렉터리로 남아 테스트가 아닌 열한 개(`CLAUDE.md`, `FIGURE.md`,
`LINKS.md`, `PROOF.md`, `RENDER.md`, `capture`, `capture.mjs`, `diff_report.py`, `proof`, `proof.py`, `serve`)를 둔다 —
부르는 셋(`diff_report.py`, `proof`, `serve`)은 이 자리의 파일을 싣는 대리 파일이고(claude-home 은 관제소 트리를
`tools/lib/wdtree.py` 규칙으로만 찾는다, 이슈 #2294), 나머지는 파일 심링크다. 그래서 skills·agents 가 부르는
`~/.claude/tools/diff-report/…` 경로가 그대로 산다. 여기에 추적 파일을 더하면 옛 자리에도 심링크를 더한다
(`tests/test_diff_report_home.py` 가 어긋남을 잡는다).

- 서빙 자리는 `~/.watchdog/diff-report/` 아래 `served/` 와 `.run/` 이다(`serve` 의 `ROOT`·`PIDDIR`, 결정 1103.15 —
  이슈 #1106). 그 전에는 옛 자리 안에 있었다. 첫 `serve` 가 옛 `served/` 의 리포트를 새 자리로 덮지 않고 복사하고,
  옛 pidfile 의 살아 있는 서버를 끄고 같은 포트에서 새 자리를 띄운다 — 리포트 주소의 포트와 지난 링크가 그대로다.
  옛 디렉터리는 지우지 않는다. git 이 무시하는 파일이라, 옛 자리를 디렉터리 심링크로 바꾸는 머지는 그 둘을 말없이
  지운다 — 그래서 파일 심링크다.
- 스크립트는 실제 자리에서 형제를 찾는다(`proof` 는 `readlink -f`, `capture` 는 `realpath`). 관제소 설정을 읽는
  `WATCHDOG_DIR` 도 실제 자리의 부모다.
- 테스트는 이 디렉터리에서 `python3 -m pytest -q` 다. 제 `pytest.ini` 가 rootdir 이라 관제소 conftest 를 싣지
  않는다. 게이트에서는 `bin/claude-test` 의 `diff-report` 레인이 같은 자리를 돈다.

## 만들기

```bash
python3 ~/.claude/tools/diff-report/diff_report.py \
  --repo ~/git/EdgeSquare \
  --range 'origin/develop..develop' \
  --out /tmp/report.html \
  --title "이슈 #10 — 웹탑 개인 카탈로그" \
  --subtitle "2026-08-14 · 로컬 develop 머지 완료" \
  --verdict "웹탑 개인 카탈로그 API 를 붙이고 로컬 develop 에 머지했다. push 는 배치 대기." \
  --next "머지 실행=대기 목록에서 누른다 => /merge" \
  --verify "눈으로=http://h:8182/esq/ → 웹탑 → 내 메뉴에 즐겨찾기 칸이 보인다" \
  --verify "테스트=\$ bin/esq-test --tests '*WebtopMeCatalogTest*'" \
  --summary summary.html
```

| 인자 | 뜻 |
|---|---|
| `--range` | 커밋 범위. 브랜치 작업이면 `develop..<브랜치>`, 머지 후 미push 분이면 `origin/develop..develop` `--proof` 가 있을 때만 생략할 수 있다(diff 없는 작업 — 타일·커밋·파일·diff 절이 빠지고 단계는 「코드 변경 없음」) |
| `--verdict '한 문장'` | 상단 카드의 판정. **200자 상한 — 넘으면 렌더하지 않고 거절한다.** `--verify` 와 짝이라 한쪽만 주면 거절(`--proof` 가 있으면 `--verify` 는 선택이고 접힌 「다시 재 보려면」으로 간다) |
| `--next '라벨=행동'` | **사용자가** 할 일(반복). 세션이 이미 한 일은 여기 안 적는다. 안 주면 「없음」이 명시적으로 박힌다 — *안 적음*과 *없음*은 다르다. **줄마다 처리 자리(그 일을 끝낼 자리로 가는 주소)가 있어야 한다** — 글 안 웹 주소·`#번호`, 아니면 끝의 ` => <주소>`(꼴 `라벨=할 일 => 주소`, 주소는 웹 주소·`/경로`·`#번호`·`file:<절대경로>`·`gmail:<검색어>`·`없음:<이유>`). 글 안 `/경로`·파일 경로는 링크로 치지 않는다. 한 줄이라도 없으면 리포트 전체를 거절하고 꼴을 찍는다. `/경로` 는 `--console` 이 있어야 절대 주소가 되고, `file:` 은 `--code-base` 없이는 거절이다 |
| `--verify '라벨=방법'` | 확인방법(반복). `$ ` 로 시작하면 복붙용 명령 블록(`$` 는 복사에 안 딸려간다), 본문 속 URL 은 링크. **확인이 불가하면 그 사유를 값으로 적는다** — 공란은 못 지나간다 |
| `--proof DIR` | 증거 자리. 카드 아래 **요청별 확인**과 **확인 못 한 것**이 붙고, 「확인됨」은 독립 확인까지 증거를 남긴 요청에만 그려진다. `--verdict` 필수. `proof dir` 이 찍은 경로를 글자 그대로 준다 — 빈 값은 거절한다(셸 변수가 호출 사이에 사라진 흔적). 형식과 규칙은 [PROOF.md](PROOF.md) |
| `--summary` | 상세 HTML 조각. **한 일(요청/결과/확인방법 3열)·검증·남은 일**. 옛 호출은 펼침(이슈 189번 1항), `--proof` 는 접힘(첫 화면은 증거판 몫) — 전환은 상단 '모두 펼치기/접기' |
| `--summary-open` | 효력 없음(호환으로만 받는다) — 펼침·접힘은 `--proof` 유무가 정한다 |
| `--issue-url URL` | 이 작업의 관제소 이슈 URL — 최상단에 '← 관제소 이슈' 복귀 링크가 붙는다. http(s) 밖은 거절 |
| `--console URL` | 관제소 주소(`https://<관제소 주소>:8097`). 머리·파일 헤더·잘린 diff 에 관제소 `/git`·`/code` 링크가 붙는다 — 자리별 목록·근거는 [LINKS.md](LINKS.md) 의 표. **끝점은 sha**, 저장소 키는 관제소 `config.MERGE_REPOS` 에서 자동 해석(등록 밖·설정 없음은 거절). 기본 꺼짐 — 첨부본엔 주지 마라. 상세는 [LINKS.md](LINKS.md) |
| `--commit-body` | 커밋 본문까지 표에 싣는다. 커밋 메시지에 근거를 길게 쓰는 저장소에서 유용하지만 표가 길어진다 |
| `--live '라벨=URL'` | 카드 아래 '라이브 확인' 절에 링크를 싣는다(반복 가능). **떠 있는 게 실제로 있을 때만** — 넣기 전에 `curl` 로 응답을 확인하고, 슬롯 링크엔 관제소 `/infra`(종료 제어) 링크를 짝으로 넣는다 |
| `--image '라벨=경로'` | 카드 아래 **캡처 갤러리**에 실을 이미지(반복). **경로가 디렉터리면 안의 이미지 전부**(이름순·비재귀·dotfile 제외, 라벨은 `접두/파일명`) — 빈 디렉터리는 거절. 긴 변 1600px 로 줄여 base64 로 박고, 썸네일을 누르면 **popover 라이트박스**(이전/다음, **ESC·클릭으로 닫힘**)로 커진다 — 스크립트 없음. **30장·인코딩 합계 6MB 상한, 넘으면 거절.** 없는 파일·이미지 아닌 파일도 거절. Pillow 필요 |
| `--images-from-range` | 범위 diff 에서 추가·수정된 이미지 파일을 자동으로 싣는다(삭제분 제외, **범위 끝 커밋에서 읽는다** — 작업본이 다른 곳을 가리켜도 같다). 옵트인 — 아이콘 같은 UI 자산이 섞일 수 있다. 상한은 `--image` 와 합쳐 센다 |
| `--compare '라벨=전\|후'` | before/after 비교 쌍(반복). 갤러리에서 2열 항목, 라이트박스에서 두 장 나란히(폰은 위아래). 장수 상한에 2장으로 세고 **CLI 순서와 무관하게 단독 장 뒤에 붙는다**. 라이트박스 `i/n` 은 항목 번호(쌍=1항목)라 헤더가 `N항목 · M장` 으로 갈라 보인다. 경로에 `\|` 가 들면 못 쓴다 |
| `--decision-graph URL\|auto` | 그 이슈의 **결정 흐름** 절(사슬·갈래 그림)을 캡처와 통계 사이에 박는다. 그림은 **관제소가 렌더**하고 이 도구는 받아 박기만 한다 — `tracker.db` 는 타워에만 있는데 이 도구는 워크트리·다른 머신에서도 돈다(spec §3.3). `auto` 면 `--issue-url` 에서 base·이슈 번호를 뽑아 `{base}/api/issues/{id}/decision-graph` 를 부른다(헤더는 `X-Watchdog-Token`, 값은 `WATCHDOG_TOKEN` 또는 `~/.watchdog/token`). **못 받으면 절만 안 그리고 리포트는 그대로 난다**: 관제소가 안 떴거나·그릴 게 없거나(204)·응답이 깨졌거나·`auto` 인데 `--issue-url` 이 없거나 다 같은 결말이고 **에러가 아니다**. 조각은 **이미 escape 된 채로 온다**(spec §3.6, 본문 escape 를 이 도구가 지는 계약의 예외) — 다시 escape 하면 그림이 문자열로 보인다 |
| `--figure FILE` | 판정 카드 **바로 아래**에 실을 그림 조각(세션이 그린 정적 SVG). `<figure>` 하나 안에 `role="img"`·`aria-label`·`viewBox` 를 단 `<svg>` 와 주장 한 문장 `<figcaption>`. **넣을 때 검사해서 걸리면 고치지 않고 거절한다** — 걸린 것을 한 번에 모두 알린다(일곱 규칙: 형식, 실행·외부 요소, 외부 참조, style, 고정 색, `fig-` 밖 이름, 150KB·글자 14 미만). 그림이 있을 때만 키트 CSS 가 실린다. `--proof` 인데 그림이 없으면 stderr 경고만 낸다. 그리는 규칙·키트·허용 태그와 속성·뼈대는 [FIGURE.md](FIGURE.md) |
| `--session-id ID\|JSONL` | 세션 절에 실을 세션 — uuid 또는 JSONL 경로. **생략해도 `CLAUDE_CODE_SESSION_ID` 로 자동 감지**된다(발사 세션은 늘 잡힌다). 명시 지정이 안 찾아지면 거절, 자동 감지 실패는 stderr 경고 후 생략 |
| `--no-session` | 세션 절을 뺀다 — 모델·토큰이 회사 밖에 나가면 곤란한 공유본에 |

### 렌더 계약

판정 카드·단계 사다리, 렌더 순서, 범위 형식 눕히기, 빠진 입력 거절, 자체 완결, 캡처 popover 와 크기 상한, 분량 상한,
세션 절, 리네임 렌더 — 리포트가 무엇을 어디에 그리는지는 [`RENDER.md`](RENDER.md) 가 SOT 다.

### 두 다리 — `--code-base`(고치는 축)와 `--console`(읽는 축)

링크 자리, 근거, 기본이 꺼짐인 계약은 [`LINKS.md`](LINKS.md) 가 SOT 다. 첨부본에는 둘 다 주지 마라.

### 증거와 독립 확인 — `--proof`, `proof`, `capture`

요청 항목표, 증거 자리, 독립 확인, 출처 확인과 두 명령은 [`PROOF.md`](PROOF.md) 가 SOT 다.
리뷰가 보류한 작은 결함 55건(#731, 결정 731.5 — 다음에 이 도구를 만질 때 정리)은 [`minors.md`](../../docs/superpowers/evidence/2026-09-23-report-proof-c3/minors.md) 에 있다.

## 건네기

**관제소 이슈가 있는 작업이면 이슈에 붙인다** — 링크가 휘발하지 않는 유일한 길이다.

```bash
<관제소>/bin/issue-report <이슈번호> /tmp/report.html "1차 구현"
```

`<관제소>` 는 관제소 디렉터리다(사이트 설정 `[paths] cli_bin` 의 부모).

리포트 URL 한 줄을 낸다. 보관은 관제소가 하고(`~/.watchdog/reports/`), 이슈 상세의
'결과 리포트' 카드에서 다시 열린다. 절차 SOT 는 `watchdog:session-report` 스킬 ④.

`issue-report` 는 이 도구의 산출물만 받는다 — head 의 generator 마커로 판정한다
(이슈 #238, 게이트는 `tools/watchdog/issue_report.gate_handmade`). 손으로 쓴
HTML 은 거절된다. diff 없는 작업(조사·점검·운영 조치)도 `--range` 없이 `--proof`
로 만들면 마커가 있어 정상 경로로 올라가고, `--plain "<사유>"` 는 diff-report 를
거치지 않은 손글씨 HTML 전용이다.

## 서빙(이슈 없는 작업)

```bash
~/.claude/tools/diff-report/serve /tmp/report.html          # URL 출력
~/.claude/tools/diff-report/serve --stop --port 8120        # 종료
```

**이 서버가 떠 있는 동안만 열린다** — 마지막 `serve` 호출에서 24시간 뒤 스스로 끝나고 재부팅·정리로도
사라지므로, 나중에 다시 볼 것은 위 첨부나 메일 첨부로 남긴다.

- 기본 포트 8120. **남의 리스너를 뺏지 않는다** — 우리 pidfile 이 살아 있으면 재사용하고, 남이
  점유 중이면 다음 포트로 비켜간다(관제소 ttyd 가 8098·8099 를 쓰는 것을 실제로 만났다).
- 호스트는 프로젝트에 `bin/dev-host` 가 있으면 그 판정을 따르고(원격/VPN/로컬 규칙의 SOT),
  없으면 `wg0` 주소, 그것도 없으면 `localhost`. **localhost 로 주면 폰에서 못 연다.**
- 서버(`serve_static.py`)는 그 호스트가 풀리는 주소 하나에만 묶인다(못 풀거나 이 머신의 주소가 아니면
  `127.0.0.1`). 폴더 목록·점 파일·자리 밖 심링크는 404 라, 파일 이름을 아는 링크만 열린다(이슈 #20757).
- 서빙 디렉터리는 `~/.watchdog/diff-report/served/`(누적, `DIFF_REPORT_ROOT` 로 바꾼다). 오래된 리포트는 가끔 지운다.

## 이 도구가 아닌 것

- **문서(가이드) 개정 비교**는 EdgeSquare `bin/docs-compare` 가 한다 — 렌더된 문서를 old↔new
  2단으로 보여주는 것이라 목적이 다르다. 코드가 아니라 문서를 고쳤으면 그쪽을 쓴다.
- 코드 리뷰 도구가 아니다. 리뷰는 `code-reviewer` 에이전트가 하고, 이건 **결과를 보여주는** 표면이다.

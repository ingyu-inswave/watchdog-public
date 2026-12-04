# 관제소의 짜임

이 문서는 발행본을 받은 사람이 관제소가 어떻게 나뉘어 있는지 한 번에 보려고 읽는다. 설치 순서는 [`README.md`](../README.md),
플러그인을 켜고 끄는 법은 [`plugins.md`](plugins.md) 에 있다.

## 핵심과 플러그인

관제소는 늘 켜지는 핵심과, 켜고 끌 수 있는 플러그인으로 나뉜다. 핵심만으로도 관제소는 뜨고 쓸 수 있다.

핵심이 하는 일은 다음과 같다.

- 화면 뼈대, 사이트 설정, 토큰 인증
- 이슈 트래커(결정, 리포트, 프로젝트 포함)
- 세션 발사, 이슈 조정자, 「산 세션은 하나」 가드
- 머지 큐와 머지 뒤 워크트리 백업
- 배치(주기 작업) 엔진
- 알림함과 알림 발송. 기본 발송처는 Discord 웹훅이다
- 코드 뷰어(`/code`, `/git`, `/live`)와 변경 리포트 도구(`diff-report/`)
- 지나간 대화 검색(`/search`)

플러그인은 디렉터리 하나다. 그 안의 `plugin.py` 가 `register(reg)` 함수를 내고, 관제소는 기동할 때 켠 플러그인의 이 함수를
불러 라우트, 메뉴, 배치 잡, DB 테이블, 주기 작업, 화면 조각, 알림 발송처 같은 자리를 채운다. 등록 중에 예외가 난 플러그인은
그것만 꺼지고 알림함에 기록된다. 관제소는 그대로 뜬다.

플러그인 사이에 버전이나 의존 관리는 없다. 서로 기대는 기능은 한 플러그인에 묶는다. 예를 들어 오늘 화면과 브리핑은 캘린더와
메일에 기대므로 `google` 플러그인 하나에 같이 들어 있다.

## 세 층

관제소의 코드는 어디에 살고 누구에게 발행되는지로 세 층으로 나뉜다.

| 층 | 사는 곳 | 발행 | 예 |
|---|---|---|---|
| 핵심 | 관제소 디렉터리(이 레포의 뿌리) | 이 레포에 든다 | 위 「핵심과 플러그인」의 목록 |
| 팀 선택 플러그인 | 이 레포의 `plugins/<이름>/`, 또는 다른 프로젝트 레포 | 이 레포나 그 프로젝트 레포에 든다 | `google`, `meetings`, `ntfy`, `edgesquare` |
| 개인 플러그인 | 각자의 바깥 디렉터리 | 발행하지 않는다 | 소유자의 홈 인프라 감시, 계정 전환 같은 것 |

팀 선택 플러그인은 넷이다.

| 플러그인 | 담는 것 | 켜기 전에 필요한 것 |
|---|---|---|
| `google` | 오늘 화면(홈), 캘린더와 Tasks, 메일 초안, Chat(비서의 채팅 절과 방 화면 `/assist/chat`), 브리핑, 주간 현황 | 각자의 Google OAuth 클라이언트([`plugins/google/README.md`](../plugins/google/README.md)) |
| `meetings` | 회의록, 메모, STT | 음성 인식 도구와 녹음 자리 |
| `ntfy` | ntfy 로 폰 알림 보내기 | 닿을 수 있는 ntfy 서버 |
| `edgesquare` | EdgeSquare 머지 저장소 명세, CI 잡, 개발 슬롯 정보, DB 조회(`/db`), 매뉴얼 화면 | EdgeSquare 체크아웃 |

`edgesquare` 는 이 레포에 없다. EdgeSquare 레포의 `tools/watchdog-plugins/edgesquare/` 로 발행되고, 관제소는 아래
「바깥 플러그인 경로」로 그것을 찾는다. EdgeSquare 를 쓰지 않는 사람은 신경 쓰지 않아도 된다.

개인 플러그인은 본질이 그 사람의 개인 인프라나 개인 계정인 기능이다. 발행본에는 없다. 누구든 자기 개인 플러그인을 만들어
바깥 경로에 두고 켤 수 있다. 개인 값을 걷어 내면 팀 선택 플러그인으로 올릴 수도 있다.

## 바깥 플러그인 경로

관제소는 플러그인을 두 곳에서 찾는다. 하나는 관제소 디렉터리의 `plugins/` 이고, 다른 하나는 사이트 설정
`~/.watchdog/site.toml` 의 `[plugins] path` 에 적은 디렉터리들이다. `path` 의 각 항목은 플러그인 디렉터리 자체가 아니라
**플러그인 디렉터리들을 담은 부모 자리**다.

EdgeSquare 플러그인을 쓰려면 EdgeSquare 체크아웃의 `tools/watchdog-plugins` 를 절대 경로로 적고, `enabled` 에
`edgesquare` 를 더한다. 아래 `<you>` 는 자기 사용자 이름으로 바꾼다.

```toml
[plugins]
enabled = ["edgesquare"]          # 켤 이름을 모두 적는다(google 도 쓰면 "google" 을 더한다)
path = ["/home/<you>/git/EdgeSquare/tools/watchdog-plugins"]

[plugins.edgesquare]
checkout = "~/git/EdgeSquare"
```

`path` 의 항목은 `~` 를 풀어 주지만 절대 경로로 적는 편이 안전하다. 관제소는 배포 사본에서 돌기 때문에 상대 경로는 뜻이
없다. 고친 뒤에는 `bin/install` 을 다시 돌린다. 사이트 설정이 바뀐 것을 보고 관제소를 다시 띄우고, 새로 켠 플러그인의
systemd 유닛도 깐다.

## 세션 쪽 플러그인

위의 플러그인들은 관제소(서버) 쪽이다. 이와 별개로, 관제소가 띄운 Claude 세션 안에서 도는 Claude Code 플러그인 `watchdog`
가 있다. 원본은 이 레포의 `claude-plugin/` 이고, 레포 뿌리의 `.claude-plugin/marketplace.json` 이 그 자리를 가리키는 디렉터리
마켓이다. `bin/install` 이 배포 사본에 옮기고 사용자 범위로 설치한다. 담긴 스킬, 에이전트, 훅은 [`plugins.md`](plugins.md)
「세션 쪽 플러그인 `watchdog`」 절에 있다.

## 디렉터리 지도

| 자리 | 담는 것 |
|---|---|
| 뿌리의 `*.py` | 핵심 모듈. 화면은 `console.py` 가 띄운다 |
| `bin/` | 명령들. `install`, `watchdog`(하위 명령 디스패처), `issue-*`, `merge-*` 등 |
| `plugins/` | 이 레포에 든 팀 선택 플러그인 |
| `claude-plugin/`, `.claude-plugin/` | 세션 쪽 Claude Code 플러그인과 그 마켓 파일 |
| `diff-report/` | 변경 리포트와 증거 도구(`watchdog proof`, `watchdog capture`, `watchdog serve`) |
| `systemd/` | 핵심 유닛 템플릿. 플러그인 몫은 각 플러그인의 `systemd/` 에 있다 |
| `prompts/` | 세션 발사 때 쓰는 역할 지시문 |
| `docs/` | 문서. 관제소 화면 `/docs` 의 「관제소 문서」에도 실린다 |
| `tests/` | pytest 단위 테스트 |
| `site.example.toml` | 사이트 설정의 절과 키, 중립 기본값 |

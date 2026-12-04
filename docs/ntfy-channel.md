# ntfy — 명령 채널, 토픽 관리, 대체 경로

> 폰에서 서버로 명령을 보내는 ntfy 명령 채널, ntfy 토픽의 구성과 캐시 노출 위험, ntfy 가 죽었을 때
> 알림이 어떻게 되는지를 다룹니다. 명령 방향(폰→서버)의 정본입니다. 폰 명령 채널이나 ntfy 설정을
> 고치는 Claude 세션이 읽습니다. `tools/watchdog/CLAUDE.md` 에서 분리한 SOT 이고, ntfy 서버 기동과
> 알림 발송처 설정은 [`deploy.md`](deploy.md), 발행 모듈은 [`components.md`](components.md) 가 맡습니다.

## 이 문서를 읽는 길

| 하려는 일 | 읽을 절 |
|---|---|
| 폰에서 명령을 보내는 형식과 보안 모델을 안다 | [ntfy 명령 채널(`subexec.py`, claude-cmd 토픽 구독)](#ntfy-명령-채널subexecpy-claude-cmd-토픽-구독) |
| 토픽을 더하거나, 폰 ntfy 앱을 설정한다 | [토픽 관리](#토픽-관리) |
| 명령 토픽에 들어간 토큰을 캐시에서 지운다 | [캐시에 남은 토큰 지우기](#캐시에-남은-토큰-지우기) |
| ntfy 가 죽었을 때 알림이 어디로 가는지 본다 | [대체 경로(ntfy 불통)는 없다](#대체-경로ntfy-불통는-없다) |

## ntfy 명령 채널(`subexec.py`, claude-cmd 토픽 구독)

폰이 `claude-cmd` 토픽에 publish 하면 서버의 구독자가 토큰을 검증하고 파싱해 실행한다. 구독자는
`subexec.py` 이고, 지금은 개인 층 `tools/watchdog-personal` 의 home 플러그인(`subexec.py`)에 있다(#1001 에서 home 으로
옮겼다). 상주 유닛은 `subexec.service` 다.

### 메시지 형식

본문 1행은 토큰, 2행부터는 명령 종류다.

```
<토큰>
run: <프롬프트 …멀티라인…>   claude-run: 타워에 인터랙티브 claude 세션(아래)
op: <name> [k=v …]           soft 즉시 / hard는 nonce 발급
confirm: <nonce>             직전 hard op 2-메시지 확인 → 실행
```

- hard 2-메시지 confirm: hard op 는 첫 메시지에서 실행하지 않는다. 단발 nonce(TTL 120초, single-use)를
  발급해 ack 로 돌려주고, `confirm: <nonce>` 가 도착해야 실행한다. 이렇게 해서 ntfy 에서도 공리 2(외부
  영향 행동은 컨펌)를 지킨다.
- claude-run 은 이 채널의 주 기능이다. `ssh localhost → ~/bin/subexec-claude-run` 이 base64 프롬프트를
  디코드해 `claude --bg` 백그라운드 에이전트로 기동한다. ssh 타깃은 `config.CLAUDE_RUN_SSH` 이고,
  2026-08-05 에 노트북에서 타워로 바뀌었다. ack 에는 발사 출력의 8자 세션 id 가 실린다. 그 id 가 상태
  조회, 종료, 터미널 붙기의 유일한 열쇠다.

### 보안 모델

신뢰 경계는 WireGuard 와 정적 토큰이다. 명령 토픽은 서버만 구독해 토큰을 노출하지 않는 것이 설계
의도다. 다만 ntfy 캐시가 익명으로 읽혀 이 불변식은 절반만 맞는다([토픽 관리](#토픽-관리)의 주의).

인증에 실패한 메시지에는 회신하지 않고 로그만 남긴다. 회신이 있으면 토큰을 맞혀 보는 oracle 로 쓰일
수 있어서다. 감사 로그는 `~/.watchdog/subexec.log` 다.

### 폰에서 보내는 길

폰에서 보내는 길은 둘이다. 하나는 ntfy 앱의 publish 화면이고, 다른 하나는 Termux 의 `cmd <종류>: …`
래퍼(`$PREFIX/bin/cmd`)다. 래퍼는 `~/.watchdog-token` 을 1행에 붙여 이 토픽으로 POST 한다.

> **주의**
> 래퍼는 어느 저장소에도 없는 폰 사본이라 ntfy 주소를 옮길 때 함께 고쳐야 한다. 08-11 타워 이전 때
> 이것이 빠져, 6주 동안 옛 노트북 ntfy 로 보내면서도 "보냄" 을 찍었다(이슈 #730). 또 래퍼 이름이
> Android `cmd` 를 가리므로 원격 조회에는 `/system/bin/cmd` 를 쓴다.

## 토픽 관리

ntfy 는 이제 `plugins/ntfy/` 가 등록하는 알림 발송처다. 켜는 값은 환경변수
`WATCHDOG_NOTIFY_SINKS=ntfy` 또는 사이트 설정 `[notify] sinks`(이슈 #1050)이고, 둘 다 없으면 핵심 기본인 Discord 로 간다.

토픽은 소수로, 안정적으로, 신중하게 관리한다. 카테고리는 토픽을 늘리지 않고 태그와 우선순위로 가른다.

### 토픽 세 개

| 토픽 | 쓰임 | 정의된 자리 |
|---|---|---|
| `claude-ask` | 질문 | `plugins/ntfy/topics.py` 의 `TOPICS` |
| `claude-watch` | 감시 알림, 명령 ack | `plugins/ntfy/topics.py` 의 `TOPICS` |
| `claude-cmd` | 명령 채널 | home 플러그인 `homeconf.py` 의 `CMD_URL` |

어떤 발행처도 토픽 문자열을 하드코딩하지 않는다. 예전엔 `TOPICS` 가 세 토픽 모두의 단일 SOT 였지만,
#1001 에서 폰 명령 채널이 home 으로 옮겨 가면서 home 만 구독하는 `claude-cmd` 는 `homeconf.CMD_URL` 로
갔다(옛 `TOPICS["cmd"]`). 발행 토픽 둘은 지금도 `TOPICS` 가 정본이다.

> **주의**
> "명령 토픽은 서버만 구독하니 토큰이 노출되지 않는다"는 절반만 맞다. 구독은 서버만 해도 ntfy 캐시는
> 익명으로 읽힌다. `curl <base>/claude-cmd/json?poll=1&since=all` 이면 메시지 1행의 토큰이 그대로
> 나온다(2026-08-11 실측).

토픽별로 캐시를 끄는 설정이 ntfy 에 없어, `cache-duration` 을 12h 에서 30m 으로 줄여 노출 창을 좁히는
쪽을 택했다(`~/ntfy/etc/server.yml`). 근본 처방(ntfy ACL, 1회용 nonce)은 별도 판으로 남아 있다.

캐시 정책 변경은 소급되지 않는다. 만료 시각은 발행 시점의 정책으로 메시지에 박히므로, 기간을 줄여도
이미 캐시된 메시지는 옛 기간까지 살아 있다. 1분으로 줄여 실증했을 때 변경 뒤 발행분만 1분에 사라지고
기존 12h 분은 그대로였다. 이미 들어간 비밀값을 없애려면 아래
[캐시에 남은 토큰 지우기](#캐시에-남은-토큰-지우기)를 따른다.

### 폰 ntfy 앱 설정

1. ntfy 앱에서 ntfy 서버(site.toml `[plugins.ntfy] server`, 포트 24680)의 `claude-watch` 를 구독한다. 감시 알림과 명령 ack 가 이
   토픽으로 온다.
2. `claude-cmd` 는 구독하지 않고 publish 에만 쓴다. 토큰을 노출하지 않는다는 불변식 때문이다.
3. publish 화면에 토큰 1행 템플릿을 저장해 두면 매번 토큰을 치지 않아도 된다.

적용 확인은 `claude-cmd` 로 명령 하나를 보내 `claude-watch` 로 ack 가 오는 것이다. 서버 쪽에서는
`~/.watchdog/subexec.log` 끝에 그 명령의 줄이 생긴다. ack 가 안 오면 토큰 1행이 맞는지 본다. 인증
실패는 회신 없이 로그에만 남는다. 되돌리기는 앱에서 `claude-watch` 구독을 해제하는 것이다.

### 캐시에 남은 토큰 지우기

> **주의**
> 이 절차는 캐시된 메시지 전부를 지운다. 지운 캐시는 되살릴 수 없고, 폰이 아직 받지 못한 알림도
> 함께 사라진다.

ntfy 는 타워의 docker 컨테이너 `ntfy` 로 돈다. 캐시 파일 `~/ntfy/cache/cache.db` 는 컨테이너 안
`/var/cache/ntfy` 로 마운트되며 root 소유다.

1. `docker stop ntfy`
2. `sudo rm ~/ntfy/cache/cache.db`
3. `docker start ntfy`

적용 확인은 `curl -s <ntfy 주소>/v1/health`(주소는 `[plugins.ntfy] server` 값)가 `{"healthy":true}` 를 내는 것이다. 폰에서
`claude-watch` 알림이 다시 도착하는지도 본다.

## 대체 경로(ntfy 불통)는 없다

ntfy 가 죽으면 알림은 도달하지 않는다. 발행 실패는 stderr(journal)에만 남는다.

옛 `publish.fallback_tts`(노트북에 ssh 해 `phone-say <텍스트>` 를 부르던 것)는 2026-08-11 에 제거했다.
두 겹으로 죽어 있던 코드다.

1. 2026-07-31 TTS 폐지 뒤 `phone-say` 는 `--link` 나 `--alert` 가 없는 인자를 usage 로 떨어뜨려 항상
   rc=1 이었다.
2. 살아 있었어도 phone-say 자신이 같은 ntfy 를 거치므로 ntfy 가 죽으면 함께 죽는다(순환 의존).

"폴백이 있다"는 서술이 오히려 위험했다. 되살리려면 ntfy 를 안 타는 채널(인터넷 경유 웹훅 등)이어야
하고, 그건 새로 놓을 일이지 여기서 되돌릴 일이 아니다. 지금 `plugins/ntfy/tests/test_publish.py` 가
`fallback_tts` 가 다시 생기지 않는지 잰다.

# 설치형 앱 — 관제소 링크를 앱 창으로

> 관제소를 Chrome 의 설치형 앱(PWA)으로 깔고, 터미널이나 Discord, 알림에서 여는 관제소
> 링크가 브라우저 탭이 아니라 앱 창으로 가게 하는 장치를 다룹니다. 타워와 노트북의
> 데스크톱 설치, 폰 설치, 링크를 앱으로 보내는 xdg 핸들러, 아이콘 재생성을 이 문서가
> 맡습니다. 이 장치를 고치거나 새 머신에 까는 Claude 세션이 읽습니다.
> `tools/watchdog/CLAUDE.md` 의 문서 표가 이 문서로 넘기며, 인증서 발급과 배치는
> [`deploy.md`](deploy.md) 「인증서」, 각 모듈의 책임은 [`components.md`](components.md) 가 맡습니다.
> 명령의 `<관제소 주소>` 는 관제소를 띄운 머신의 주소이고, `<노트북>` 과 `<폰 주소>` 는 그 머신에 ssh 로 닿는
> 이름입니다. 타워 기준의 실제 값은 claude-home 의 개인 문서 `tools/watchdog-personal/tower-ops.md` 에 있습니다.

## 이 문서를 읽는 길

| 하려는 일 | 읽을 절 |
|---|---|
| 어느 파일이 무엇을 하는지 찾는다 | [무엇이 어디서 일하나](#무엇이-어디서-일하나) |
| 타워나 노트북에 앱을 깔거나 지운다 | [데스크톱에 깔기와 되돌리기](#데스크톱에-깔기와-되돌리기) |
| 링크가 왜 앱 창으로 가는지, 핸들러 규칙을 고친다 | [링크는 Chrome 이 아니라 xdg 가 앱으로 보낸다](#링크는-chrome-이-아니라-xdg-가-앱으로-보낸다) |
| 링크가 탭으로 열린다 | [링크가 여전히 탭으로 열리면](#링크가-여전히-탭으로-열리면) |
| 폰에 앱을 깐다 | [폰에 앱 깔기](#폰에-앱-깔기) |
| 사내망(VPN) 밖에서 폰에 앱을 깐다, 알림을 사외 앱으로 받는다 | 이 문서의 「사외 길로 폰에 깔기」 |
| https 전환이 남긴 부작용을 확인한다 | [https 로 바뀐 것(이슈 #732)](#https-로-바뀐-것이슈-732), [알려진 결과](#알려진-결과) |
| 앱 아이콘을 바꾼다 | [아이콘을 고치려면](#아이콘을-고치려면) |
| 옛 팀 콘솔 아이콘이 왜 남아 있는지 본다 | [옛 팀 콘솔 상표](#옛-팀-콘솔-상표) |

## 왜 앱이고, 왜 링크마다 새 창인가

관제소 링크를 열 때마다 브라우저 탭이 한 장씩 쌓였다(2026-09-21 사용자 관찰, 이슈 #716).
고친 방향은 "탭을 덜 열자"가 아니라 관제소를 앱으로 만들어 링크가 앱 창으로 가게 하자는
것이었다.

처음엔 그 창 하나를 재사용했다(`navigate-existing`). 그런데 링크를 열면 보고 있던 화면이 그
주소로 바뀌어 사라져 헷갈렸다(2026-09-28 사용자 관찰, 이슈 #776). 그래서 지금은 code-server
처럼 링크마다 새 앱 창을 연다(`navigate-new`). 창이 쌓이는 것은 그 대가로 택했다.

처음엔 데스크톱 둘(타워와 노트북)만 다뤘다. 폰은 「`http://` 관제소 주소」로는 앱이 링크를 못
잡아(이슈 #729) 뒤로 밀렸고, 그 실측이 관제소를 통째로 https 로 옮기는 결정(이슈 #732)으로
이어졌다. 그래서 지금은 데스크톱 둘과 폰 셋이 이 문서 안에 함께 있다. 셋 다 "링크가 탭이 아니라
앱 창으로 간다"는 같은 목표를 https 위에서 이룬다.

## 무엇이 어디서 일하나

| 자리 | 하는 일 |
|---|---|
| `ui.MANIFEST` (`ui.py`) | `display:standalone` 으로 주소창 없는 앱 창을, `launch_handler.client_mode:navigate-new` 로 링크마다 새 앱 창을 선언한다(#776) |
| `ui.page()` head | `<link rel="manifest">`, `<link rel="icon">`, `theme-color` 두 줄(라이트와 다크)을 싣는다. 아이콘과 색은 하나다(아래 [옛 팀 콘솔 상표](#옛-팀-콘솔-상표)) |
| `console.ASSET_STATIC` | 아이콘 6장(개인 `console-icon.svg`, `-192.png`, `-512.png`와 팀 `console-icon-team.svg`, `-team-192.png`, `-team-512.png`)을 모드와 무관하게 `/assets/` 로 서빙한다 |
| `bin/install-console-app` | 머신의 Chrome 에 정책 둘(https 앱 설치, 기본 브라우저 안내 끄기)을 깔고, xdg `http` 와 `https` 핸들러를 둘 다 건다 |
| `bin/console-app-open` | xdg 가 부르는 `http`, `https` 핸들러다. 링크를 가르는 규칙은 [핸들러가 링크를 가르는 규칙](#핸들러가-링크를-가르는-규칙) |
| `tlsserve.py` | 관제소와 미리보기가 함께 쓰는 TLS 서버 부품이다(이슈 #732). 같은 포트로 온 평문 요청은 308 로 https 에 돌려보낸다. 발급, 배치, 게이트는 [`deploy.md`](deploy.md) 「인증서」 |
| `tests/test_pwa.py` | 위 필드들의 그물이다. 아래 변이 9종이 전부 RED 로 잡히는 것을 확인했다(#716 당시) |

`tests/test_pwa.py` 가 잡는 변이 9종은 다음과 같다.

- launch_handler 제거
- `display:browser`
- head link 제거
- NAV 와 어긋난 shortcuts 손목록
- 아이콘 크기 거짓 선언
- 배포 게이트 하한 무력화
- 복사 목록에서 아이콘 누락
- 정책 필드명 오타
- 자산 목록을 손으로 적기

### 창 정책 필드

manifest 의 둘째 필드 `launch_handler` 가 창 정책이다. 이것을 `navigate-existing` 으로 되돌려도
화면은 멀쩡하고 설치도 되므로 눈으로는 회귀를 못 본다. 링크를 연 순간 보던 화면이 사라져야
드러난다. 그래서 그물이 필드 값을 직접 잰다.

값을 바꿔도 `id` 는 그대로라 재설치는 필요 없다. Chrome 이 manifest 를 다시 읽는 시점부터
적용되는데, 앱을 다시 켤 때 확인하며 바로 반영되지 않을 수 있다.

## https 로 바뀐 것(이슈 #732)

관제소는 이제 「`http://` 관제소 주소」가 아니라 https 다. 관제소(8097), 미리보기(8100), ttyd(8098,
8099) 넷이 전용 mkcert leaf 한 장(`~/.watchdog/tls/tower.crt`, `tower.key`)을 함께 싣는다.
클라이언트 쪽은 그 루트(`~/.local/share/mkcert/rootCA.pem`)를 이미 믿는다. 타워와 노트북은
NSS(`~/.pki/nssdb`)와 시스템 CA로, 폰은 사용자 CA로 받아들인다. 발급과 배치는
[`deploy.md`](deploy.md) 「인증서」가 정본이다.

그래서 옛 판의 걸림돌은 사라졌다. 관제소가 http 라 브라우저가 보안 컨텍스트로 치지 않던
문제다. 이 주소 하나만 보안 컨텍스트로 치던 정책도, 폰 `chrome://flags` 의 예외도 이제 필요
없다. 인증서 자체가 보안 컨텍스트를 준다.

manifest 의 `id: "/"` 는 origin 기준이다. origin 이 `http://…` 에서 `https://…` 로 바뀌면 Chrome
눈에는 완전히 다른 앱이라, 데스크톱 둘 다 재설치가 필요했다(아래
[데스크톱에 깔기와 되돌리기](#데스크톱에-깔기와-되돌리기)). 그 과정에서 origin 이 달라진 탓에
`localStorage` 의 두 키(줌 배율, `wd.recent` 최근 목록)가 한 번 비워진다. 이관 장치는 만들지
않았다(설계 결정 D9, `specs/2026-09-23-console-https-design.md`).

## 데스크톱에 깔기와 되돌리기

타워와 노트북의 Chrome 에 관제소 앱을 깔거나 지울 때 읽는 절이다. 머신마다 한 번 돌린다.

> **주의**
> 정책은 머신 전역이다(`/etc/opt/chrome/policies/managed/console-app.json`). 그 머신의 모든 Chrome
> 프로필과 다른 OS 사용자까지 받는다. 정책이 깐 앱은 Chrome UI 로는 못 지우고, 되돌리기는
> `--remove` 뿐이다. xdg 핸들러를 건 뒤에는 그 머신의 모든 https 링크(관제소와 무관한 사이트까지)가
> `console-app-open` 을 지난다.

### 타워에서 깔기

1. 관제소 디렉터리에서 다음을 돌린다.

   ```bash
   bin/install-console-app
   ```

2. 스크립트가 깔 주소를 보여 주고 묻는다. 주소가 `https://<관제소 주소>:8097` 이면 `y` 를 친다.
   다른 주소면(claude-home 이 뒤처진 체크아웃은 `config.OPS_SVC_BASE` 기본값이 옛 호스트일 수
   있다) `y` 를 치지 말고 `WATCHDOG_OPS=https://<관제소 주소>:8097` 을 앞에 붙여 다시 돌린다.
3. sudo 암호를 넣는다. 정책 파일이 이미 있으면 내용을 보여 주고 덮어쓸지 한 번 더 묻는다.
4. Chrome 이 정책을 읽기를 기다린다. Chrome 은 정책 디렉터리를 지켜보다 바뀌면 다시 읽는다.
   타워(Chrome 153)는 재시작 없이 1분 안에 앱이 생겼다(2026-09-21 실측). 몇 분 지나도 앱이
   안 보이면(노트북 Chrome 152 가 그랬다) `chrome://policy` 의 "정책 다시 로드" 를 누르거나
   Chrome 을 완전히 껐다 켠다.

적용 확인은 넷이다.

- `ls ~/.local/share/applications/chrome-*-Default.desktop` 에 바로가기가 하나 보인다. Chrome 이
  앱을 깔며 만든 것이고, 핸들러는 이 파일에서 app-id 와 프로필을 읽는다.
- `chrome://apps` 에 관제소가 보인다.
- `gio mime x-scheme-handler/http` 와 `gio mime x-scheme-handler/https` 두 줄이 모두
  `console-app-open.desktop` 을 기본 앱으로 보인다.
- `xdg-open https://<관제소 주소>:8097/issues` 가 탭이 아니라 주소창 없는 앱 창으로 열린다. 링크마다
  새 앱 창이 뜨는 것이 정상이다(#776). 탭으로 열리면
  [링크가 여전히 탭으로 열리면](#링크가-여전히-탭으로-열리면)으로 간다.

되돌리기는 관제소 디렉터리에서 치는 다음 한 줄이다.

```bash
bin/install-console-app --remove
```

`--remove` 는 먼저 xdg 핸들러를 스킴마다 깔 때 적어 둔 이전 기본 앱으로 돌리고, 정책 파일 내용을
보여 준 뒤 `y` 를 받으면 지운다. Chrome 을 껐다 켜면 설치본도 함께 사라진다. 되돌렸는지는
`gio mime x-scheme-handler/https` 가 이전 기본 앱(보통 `google-chrome.desktop`)을 보이는 것으로 본다.

### 노트북에서 깔기

노트북(`ssh <노트북>`)은 위 명령을 그 자리에서 그냥 돌릴 수 없다. 그 머신의 `~/.claude`
체크아웃은 더 뒤처져 있어서 `tools/watchdog/config.py` 자체가 기본값으로 옛 호스트를 두고,
`bin/install-console-app` 과 `bin/console-app-open` 파일이 아예 없다. 지금 깔려 있는
`~/.local/bin/console-app-open` 은 타워에서 복사해 온 사본이다.

그래서 타워에서 스크립트가 읽는 파일만 같은 뼈대로 노트북 임시 디렉터리에 옮기고 그 자리에서
돌린다. `install-console-app` 은 `$(dirname "$0")/..` 로 옮겨 그 디렉터리의 `config.py` 를
`from config import OPS_SVC_BASE` 로 읽고, `$PWD/bin/console-app-open` 을 설치본 원본으로 삼는다.
그래서 `config.py`, `bin/install-console-app`, `bin/console-app-open` 세 파일만 아래 뼈대로 있으면
저장소 체크아웃 전체 없이도 돈다(2026-09-23 이 절차로 rc 0 을 확인했다).

1. 타워의 `~/.claude` 에서 다음을 돌린다.

   ```bash
   laptop=<노트북>   # ssh 로 닿는 노트북 이름
   tmp="$(ssh "$laptop" mktemp -d)"
   scp tools/watchdog/config.py "$laptop":"$tmp"/config.py
   ssh "$laptop" mkdir -p "$tmp"/bin
   scp tools/watchdog/bin/install-console-app tools/watchdog/bin/console-app-open \
       "$laptop":"$tmp"/bin/
   ssh -t "$laptop" bash "$tmp"/bin/install-console-app
   ```

   `-t` 는 스크립트가 묻는 sudo 암호와 y/N 확인을 받으려면 있어야 한다.
2. 깔 주소가 `https://<관제소 주소>:8097` 인지 보고 `y` 를 친다. 다른 주소면(복사한 `config.py` 가 옛
   호스트를 기본값으로 가진 경우) `n` 을 치고 마지막 줄을
   `ssh -t "$laptop" WATCHDOG_OPS=https://<관제소 주소>:8097 bash "$tmp"/bin/install-console-app` 로
   바꿔 다시 돌린다. `config.OPS_SVC_BASE` 는 환경변수 `WATCHDOG_OPS` 가 있으면 그 값을 쓴다.
3. 노트북 Chrome 이 꺼져 있었다면 정책 앱은 다음 기동 때 깔린다. 켜져 있는데 몇 분이 지나도 앱이
   없으면 `chrome://policy` 의 "정책 다시 로드" 를 누르거나 Chrome 을 완전히 껐다 켠다.

적용 확인은 타워와 같다. 노트북에서 `gio mime x-scheme-handler/http` 와
`gio mime x-scheme-handler/https` 가 둘 다 `console-app-open.desktop` 을 보이고, `~/.local/share/applications/`
에 `chrome-<id>-Default.desktop` 이 생기면 된다. 노트북은 프로필이 둘이라 `Profile 1` 의 옛 앱은 그
프로필을 열 때 같은 정책이 처리한다.

되돌리기는 같은 방식으로 돌리되 마지막 줄만 `bash "$tmp"/bin/install-console-app --remove` 로
바꾼다.

### 정책 URL 이 http 에서 https 로 바뀌었을 때

정책의 `WebAppInstallForceList` URL 이 http 에서 https 로 바뀌면 Chrome 이 옛 http 정책 앱을 스스로
지우고 새 https 앱을 깐다(2026-09-23 실측, 타워 Chrome 154 는 6초, 노트북 Chrome 152 는 기동 뒤
약 10초). Chrome 이 꺼져 있던 머신은 다음 기동 때 바뀌고, 프로필이 둘이면 각 프로필을 열 때 그
프로필의 앱이 바뀐다. 시간이 지나도 옛 앱이 `chrome://apps` 에 남아 있으면 손으로 지운다.

## 링크는 Chrome 이 아니라 xdg 가 앱으로 보낸다

터미널, Discord, VS Code 가 넘긴 관제소 링크가 어떻게 앱 창에 닿는지, 핸들러 규칙을 고칠 때 무엇을
지켜야 하는지 다루는 절이다.

### Chrome 쪽 스위치로 해 본 것

설치와 링크 캡처는 다른 스위치다. 그리고 Chrome 쪽 스위치는 이 일에 안 먹혔다(2026-09-21 타워
Chrome 153 실측, 이슈 #718).

| 해 본 것 | `xdg-open …/issues` 두 번 |
|---|---|
| `chrome://app-settings/<app-id>` 「지원되는 링크 열기 → 관제소」(이미 켜져 있었다) | 둘 다 탭 |
| + `chrome://flags/#enable-user-navigation-capturing-pwa` 「Enabled V1 (On by default)」 + 완전 재시작 | 둘 다 탭 |
| 브라우저 탭 안의 링크 클릭 | 탭 |
| `google-chrome --app-id=<id> --app-launch-url-for-shortcuts-menu-item=<url>` 두 번 | **같은 앱 창 하나** |
| 노트북(Chrome 152, 프로필 둘)에서 핸들러 v1(프로필 없이) | 앱 창은 모이나 탭 갈래가 선택창에 묻힘 |

캡처는 안 잡히고 직접 발사는 앱 창으로 간다. manifest 의 `launch_handler` 자체는 산다는 뜻이다(당시
값 `navigate-existing` 으로 실측해서 "같은 앱 창 하나" 였다). `chrome://flags` 의 그 flag 는
되돌려도 된다. 있으나 없으나 같았다.

그래서 `install-console-app` 이 xdg 층에 셋째 조각을 건다. `bin/console-app-open` 을 `~/.local/bin/` 에
복사하고 `~/.local/share/applications/console-app-open.desktop` 으로 `x-scheme-handler/http` 와
`x-scheme-handler/https` 둘 다의 기본 앱으로 등록한다(이슈 #732). 터미널, Discord, VS Code 가 링크를
`xdg-open` 으로 건네므로 그 자리에서 갈린다.

### 핸들러가 링크를 가르는 규칙

`console-app-open` 은 받은 URL 을 다음처럼 보낸다.

| 받은 링크 | 가는 곳 |
|---|---|
| 관제소 https 주소 | 앱 창(`--app-id` 와 `--profile-directory` 를 박는다) |
| 「`http://` 관제소 주소」(옛 링크) | `to_https` 로 지금 관제소의 https 주소로 고쳐 쓴 뒤 앱 창 |
| 관제소가 아닌 https | 프로필 없이 그대로 Chrome |
| 관제소가 아닌 http | 앱 프로필의 Chrome(이슈 #718 대로) |
| 무엇이든 처리 중 예외가 나면 | 원래 URL 로 Chrome |

규칙마다 이유가 있다.

- http 와 https 를 둘 다 건다. 전환 뒤 관제소가 발행하는 링크는 전부 https 라서, http 만 걸면 그
  링크가 데스크톱에서 탭으로 열린다. 대가는 이 머신의 모든 https 링크가 이 스크립트를 지나게 된다는
  것이다. 그래서 `console-app-open` 의 `main` 은 무엇이든 예외가 나면 원래 URL 로 Chrome 을 띄우는
  폴백을 갖고, 그 폴백은 `tests/test_pwa.py` 가 묶는다.
- 옛 http 관제소 링크는 고쳐서 보낸다. 지난 알림이나 기록 문서에 남은 「`http://` 관제소 주소」를
  탭으로 열어 308 을 받게 하면 앱으로 안 넘어간다. #718 그대로, Chrome 의 링크 캡처가 밖에서 오는
  발사를 안 잡기 때문이다.
- 관제소가 아닌 https 에는 프로필을 박지 않는다. 노트북처럼 프로필이 둘인 머신에서 모든 https
  링크에 앱 프로필을 박으면 다른 프로필로 열려던 링크까지 앱 프로필로 끌려가 「지금처럼」이 깨진다.
  다른 프로필로 열고 싶은, 관제소가 아닌 https 링크는 Chrome 안에서 직접 연다.
- app-id 는 해시로 재현하지 않고 Chrome 이 앱을 깔며 만든 바로가기
  (`~/.local/share/applications/chrome-<id>-<프로필>.desktop`)에서 읽는다.
- 프로필도 그 바로가기에서 읽어 앱 창과, 관제소로 가는 http 탭에 `--profile-directory` 로 박는다.
  노트북(프로필 둘에 시작 시 선택창)에서 프로필 없이 넘긴 example.com 은 선택창에 묻혀 아무것도 안
  떴다(2026-09-21 실측).
- `--remove` 는 스킴마다 깔 때 `.desktop` 안에 적어 둔 이전 기본 앱
  (`X-ESQ-Previous-Handler-http=`, `X-ESQ-Previous-Handler-https=`)으로 되돌린다. 옛 판(스킴 하나만
  걸던 시절)이 남긴 `X-ESQ-Previous-Handler=` 는 http 값으로 읽는다.

### 앱 창 밖으로 나가는 링크

앱 창 밖으로 나가는 링크는 의도다. `8098`(터미널)과 `8100`(미리보기)은 다른 포트라 앱의 scope(`/`)
밖이고, 핸들러도 `/` 경계로 보므로 `:8097` 이 `:80971` 을 접두로 삼키지 않는다.

앱 창 안에서 창이 하나 더 뜨는 자리가 딱 한 곳 있다. 이슈 상세의 리포트 열기(`issue_report.py` 의
`target="_blank"`)다. `launch_handler` 는 바깥에서 들어오는 발사를 다스리지, 화면 안 `_blank` 를
다스리지 않는다(바깥 발사도 지금은 새 창이라 결과는 같아졌다). 실측(2026-09-21)으로는 주소창 없는
앱 모양 창이 하나 더 뜬다. 리포트는 이슈를 옆에 두고 읽는 문서라 그게 의도다. 나머지 `_blank`
스물몇 곳은 전부 다른 포트나 외부 URL 이라 앱 밖이다.

칸이 켜진 앱 창에서 관제소 화면 링크의 Ctrl+클릭·가운데 클릭은 앱 밖 탭이 아니라 뒤에 새 칸이다(#20088). 다른 출처 링크와 `target="_blank"` 링크, 내려받기는 전과 같다. 칸이 무엇이고 언제 켜지는지는
[`console-screens.md`](console-screens.md) 「데스크톱 한 창 여러 칸」에 있다.

## 링크가 여전히 탭으로 열리면

`install-console-app` 을 돌린 뒤에도 관제소 링크가 Chrome 탭으로 열릴 때 읽는 절이다. 원인을
위에서부터 차례로 본다.

- 핸들러가 조용히 빠졌다. Chrome 은 자기가 기본 브라우저가 아니라고 본다(핸들러가 http 와 https 를
  둘 다 가져가니까). 그래서 켤 때마다 "기본으로 설정" 을 묻고, 그 버튼 한 번이
  `~/.config/mimeapps.list` 를 되돌려 핸들러가 조용히 빠진다(노트북 2026-09-21 18:56 실측). 정책
  둘째 줄 `DefaultBrowserSettingEnabled=false` 가 그 안내와 버튼을 끄지만, 정책이 깔리기 전이나 정책을
  지운 뒤라면 다시 생긴다. 되돌아갔는지는 `gio mime x-scheme-handler/http` 와
  `gio mime x-scheme-handler/https` 두 줄로 본다. `xdg-mime query` 가 아니라 GIO 로 보는 이유는 링크를
  실제로 여는 것이 GIO 이기 때문이다. 다시 걸려면 `install-console-app` 을 한 번 더 돌린다.
- 앱이 아직 없다. 정책은 깔렸는데 Chrome 이 앱을 아직 안 만든 사이에는
  `chrome-<id>-<프로필>.desktop` 바로가기가 없어 핸들러가 탭으로라도 연다. `chrome://policy` 의 "정책
  다시 로드" 를 누르거나 Chrome 을 완전히 껐다 켜서 정책을 다시 읽게 한다.
- https 전환 직후다. 머지 2(관제소가 https 로 바뀜)와 컷오버 2 의 데스크톱 재설치 사이에는, 두
  데스크톱에서 새로 여는 관제소 링크가 앱 창이 아니라 Chrome 탭으로 열렸다.
  `install-console-app` 을 다시 돌리기 전까지 `x-scheme-handler/https` 가 여전히 Chrome 을 가리키기
  때문이다. 머지 2 와 컷오버 2 는 https 전환 설계문서(`specs/2026-09-23-console-https-design.md`)의 배포
  순서 이름이다.

## 폰에 앱 깔기

폰(Android Chrome)에 관제소 앱을 깔고, 알림 링크가 앱으로 들어가게 할 때 읽는 절이다.

### 왜 https 여야 했나

이슈 #729(2026-09-23)의 결론은 두 줄이다. 폰 Chrome 이 발급하는 WebAPK 는 manifest 의 범위(scope)를
https 로 받는다. 관제소가 「`http://` 관제소 주소」인 채로는 설치까지는 되지만, 앱이 받는 링크가
https 뿐이라 http 링크를 못 잡고 탭으로 샌다(실측 전문은 git 이력). 그래서 이슈 #732 가 관제소
전체를 https 로 옮겼다. 지금은 https 라 데스크톱과 같은 모양으로 앱이 링크를 잡는다.

https 로 가더라도 남는 사실이 둘 있다.

- Android 12 이상은 검증 안 된 주소의 링크를 기본 브라우저로 보내고, Chrome 도 들어온 링크를 설치
  앱으로 넘겨 주지 않는다(Chromium 129 `LaunchIntentDispatcher` 는 WebAPK 가 명시된 인텐트만 앱으로
  보낸다). 그래서 지원되는 링크 승인은 https 에서도 손으로 켜는 단계다. 데스크톱에서 xdg 핸들러가
  하던 일을 폰에서는 이 승인이 한다.
- Termux 를 sshd 로 붙여 `am start` 로 링크를 쏘는 시험은 판정에 못 쓴다. 뒤에 있는 앱이 화면을
  띄우는 것을 Android 가 조용히 버린다(실측: 폰에 아무 반응이 없었다).

### 깔기

사람이 손으로 하는 다섯 단계다. 설계문서 4절 컷오버 2 에서 2026-09-23 이 순서로 폰 Chrome 153 에서
앱 설치, 링크 한 창, 복구 단추가 모두 됐다.

1. 옛 WebAPK(`org.chromium.webapk.a840794246bb251c8_v2`, 시작 URL 이 http)를 지운다. 범위가 이미
   https 라서 링크는 잡을지도 모르지만, 아이콘으로 열면 옛 시작 URL 이 http 라 탭으로 샌다.
2. `chrome://flags` 의 Insecure origins 예외를 지운다. https 에서는 필요 없다.
3. Chrome 으로 `https://<관제소 주소>:8097/` 을 열고 ⋮ 「앱 설치」를 누른다.
4. 설정 › 애플리케이션 › 관제소 › 기본으로 설정 › 「지원되는 링크 열기」를 켜고 `<관제소 주소>` 를
   체크한다. Android 12 이상은 검증 안 된 링크를 기본 브라우저로 보내기 때문이다(IP 도 승인 대상이다).
5. Termux 스크립트 두 개(`~/.shortcuts/stt-upload.sh`, `stt-check.sh`)를 ssh(`-p 8022 <폰 주소>`)로
   고친다. 주소를 https 로 바꾸고 curl 마다 `--cacert ~/.watchdog-ca.pem` 을 붙인다. 이 파일은 타워
   루트 공개 인증서(`~/.local/share/mkcert/rootCA.pem`)를 복사한 것이다. Termux curl 은 Android 사용자
   CA 를 안 보고 자기 번들만 보기 때문이다.

적용 확인은 폰의 ntfy 알림에 실린 관제소 링크를 눌러 보는 것이다. 탭이 아니라 관제소 앱 창으로
열리면 된다(2026-09-23 사람 판정과 서버 로그의 `GET … 200` 도착으로 확인했다). 앱 서랍에서 관제소
아이콘으로 열었을 때도 https 화면이 앱으로 떠야 한다. Termux 스크립트는 고친 뒤 한 번 돌려 curl 이
인증서 오류 없이 끝나는지 본다.

되돌릴 이전 상태는 없다. 관제소는 https 로만 화면을 내고 평문 요청은 308 로 돌려보내므로, 옛 http
앱으로 돌아가도 링크는 탭으로 샌다. 앱을 지우려면 Android 설정에서 관제소 앱을 삭제한다.

## 사외 길로 폰에 깔기

사내망(VPN) 밖에서도 폰이 자기 콘솔에 닿는 사외 길(판 F, 이슈 #2294)을 쓰는 사람이 앱을 까는 절이다. 길의 구조와 켜는 법은
[`deploy.md`](deploy.md) 「사외 길」이 맡는다. 여기는 폰 쪽만 적는다.

- **주소는 `https://<도메인>/watchdog/c/<아이디>/` 이다.** 아이디는 GitHub 아이디 소문자다. 대문자로 북마크해도 서버가 소문자
  주소로 308 로 돌려보낸다. 처음 열면 팀 서버 포털의 GitHub 로그인이 먼저 나온다.
- **앱 이름은 「관제소 사외」다.** 사내 앱(이름 「관제소」, 콘솔 바인드 주소가 출처)과 출처가 달라 다른 앱이고, 한 폰에 둘이 있을 때
  작업 전환 화면에서 이름으로 갈리게 한 것이다. manifest 의 `id`·`start_url`·`scope`·아이콘·바로가기가 모두
  `/watchdog/c/<아이디>/…` 아래다(`ui.manifest(base, outside=True)`). manifest 는 쿠키를 실어 가져오므로
  (`crossorigin="use-credentials"`) 서버의 문지기가 로그인 화면으로 돌려보내지 않는다.
- **mkcert 루트를 폰에 깔 필요가 없다.** 사외 주소의 인증서는 공인 인증서(Let's Encrypt)라 위 「폰에 앱 깔기」의 5번(Termux `--cacert`)
  같은 CA 단계가 필요 없다. 깔기는 Chrome 으로 위 주소를 열고 ⋮ 「앱 설치」를 누르는 것이 전부다. 앱이 링크를 잡게 하려면
  위 「깔기」 4번의 지원되는 링크 승인을 도메인으로 한 번 더 해야 한다.
- **알림을 사외 앱으로 받으려면** 콘솔 `/settings` 의 「알림 링크」(설정 `relay.links`)를 `outside`(사외 주소로 바꿈)로 둔다.
  기본은 `direct` 라 알림은 그대로 사내 주소다. 사외 길이 켜져 있고(`relay.enabled`) 사외 주소가 설 때만 바뀌고, 하나라도
  안 서면 사내 주소로 간다. 바뀌는 것은 알림 노트의 주소와 `view` 단추의 주소다. 복구 단추(`http` 액션, 헤더 토큰)는 쿠키가 없어
  서버의 문지기를 지나지 못하므로 사내 주소 그대로다. VPN 으로 바로 들어오는 사람은 `direct` 로 둔다.
- 사외 앱에서 못 여는 것: 터미널(ttyd), 화면 미리보기(:8100), code-server 는 콘솔과 다른 서비스·포트라 사외 길로 넘기지 않는다.
  사외 화면에 실린 그 링크는 「사내 망 전용」 안내 화면(`/offsite/…`)으로 바뀌어 원래 주소를 복사할 수 있다
  ([`console-screens.md`](console-screens.md) 「사외 길 응답의 사내 주소」).

## 아이콘을 고치려면

1. `assets/console-icon.svg`(팀은 `console-icon-team.svg`) 만 고친다.
2. `assets/make-icons` 를 돌린다. 두 SVG 마다 PNG 두 장(`-512.png`, `-192.png`)이 다시
   구워진다. 산출물도 커밋한다.

적용 확인은 스크립트가 아이콘마다 `생성: <이름> (512, 512) → 512 / 192` 를 찍고 `python3 -m pytest tests/test_pwa.py`
가 통과하는 것이다. 되돌리기는 커밋 전이라면 `git checkout -- assets/console-icon.svg
assets/console-icon-512.png assets/console-icon-192.png` 이다.

콘솔 런타임은 표준 라이브러리만 쓰므로 서빙 시점에 변환기를 두지 않는다. 아이콘 이름에 내용해시를
안 박는 이유는 manifest 가 이름으로 가리키는 자리라서다. 해시가 끼면 아이콘을 손댈 때마다
manifest 도 함께 갈린다. 대신 캐시 수명이 하루라서, 바뀐 아이콘이 기기에 보이기까지 하루가 걸릴 수
있다.

## 옛 팀 콘솔 상표

팀 콘솔은 탭 제목(`팀 관제소 · 지금`), 앱 이름(`팀 관제소`), 청록 바탕 아이콘, 창 색을 따로 냈다(이슈 #1263). 팀 모드를
이슈 #2294 에서 걷으면서 그 갈래도 걷었고, 콘솔은 늘 개인 상표(`관제소`, 어두운 바탕 레이더)를 낸다. 팀 아이콘 세 장
(`assets/console-icon-team*.{svg,png}`)은 `console.ASSET_STATIC` 이 아직 서빙하지만 그것을 가리키는 화면은 없다.

## 알려진 결과

https 전환과 앱 설치가 남긴, 알고 있으면 덜 헤매는 동작들이다.

- 자동화가 Google Chrome 을 임시 프로필로 띄우면(Playwright `channel: 'chrome'` 등) 이 정책이 그
  프로필에도 앱을 깔고, 바로가기 `chrome-<id>-Default.desktop`(앱 목록과 바탕화면)의 `Exec` 를
  `--user-data-dir=/tmp/…` 와 `--enable-automation` 으로 덮어쓴다. 그러면 아이콘으로 열 때 빈 자동화
  창이 뜬다(2026-09-23 타워 실측). 링크는 영향이 없다. 핸들러는 앱 id 와 프로필 이름만 읽는다. 검증
  자동화는 번들 Chromium 으로 한다(이 정책 디렉터리를 읽지 않는다). 덮였으면 두 파일의 `Exec` 를
  `/opt/google/chrome/google-chrome --profile-directory=<프로필> --app-id=<id>` 로 되돌리고, 바탕화면
  아이콘의 실행 허용 표시가 날아가지 않게 같은 파일에 덮어쓴다.
- POST 는 308 로 못 살린다. urllib 은 308 POST 를 `HTTPError` 로 올리고, OkHttp(ntfy 앱)는 307/308
  POST 를 안 따라간다. 그래서 전환 전에 발행된 알림의 복구 단추는 실패한다. main 을 선병합하지 않은
  워크트리 안의 CLI 로 POST 해도 마찬가지다. 발사 세션은 지침대로
  `config.CLI_BIN` 의 `bin/…`(main 체크아웃)을 부르므로 대부분 영향이 없다.
- 폰에서 「`http://` 관제소 주소」(옛 알림, 기록 문서 속 링크)는 앱이 아니라 Chrome 탭으로 열린다.
  WebAPK 의 링크 필터가 https 범위뿐이라서다. 탭에서는 308 을 따라 https 화면이 뜬다.
- ttyd 의 옛 http 즐겨찾기는 ttyd 가 `301` 로 https 의 같은 주소에 돌려보내 이어진다. origin 이 바뀌어
  기본 인증 로그인 창이 한 번 뜬다.
- ttyd 의 basic-auth 로그인은 origin 별로 기억된다. ttyd 가 https 로 옮기면 터미널 타일들이 브라우저와
  앱 프로필마다 로그인을 한 번 더 요구한다.
- origin 이 바뀌어 `localStorage` 두 키(줌 배율, `wd.recent` 최근 목록)가 한 번 비워진다. 이관 장치는
  만들지 않는다.
- 사외 앱(「관제소 사외」)과 사내 앱(「관제소」)은 출처가 달라 저장소(`localStorage`)가 따로다. 줌 배율, `wd.recent` 최근 목록 같은 값이
  한쪽에서 바꿔도 다른 쪽에 안 보인다. 이관 장치는 만들지 않는다.
- 인증서 파일이 사라지면 콘솔은 기동을 거부하고 systemd 가 5초마다 다시 띄운다. 토큰이 없을 때와
  같다. 조용한 평문 폴백은 두지 않는다.
- 전환 전에 이미 http 로 열려 있던 페이지는, 탭을 한 번 새로고침하기 전까지 백그라운드 요청(fragment
  로드, 라이브 스트림)이 계속 실패한다. http→https 308 은 `fetch`, `XHR`, `EventSource` 에는
  cross-origin 이다. 폼 제출은 브라우저가 다시 보내 준다.
- 머지 2 전에 만들어진 세션 프롬프트 속 `curl -s http://…` 명령은 `-L` 이 없다. 나중에 그대로 돌리면
  308 을 받아 빈 본문(첨부 다운로드는 0바이트 파일)을 받고도 `exit 0` 로 끝난다.

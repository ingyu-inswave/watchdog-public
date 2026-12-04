# 관제소

- 이 레포는 claude-home 에서 발행한 사본이다. 커밋은 발행 도구(`bin/publish`)만 한다.
- 여기에 push 하거나 직접 고치지 마라. 다음 발행이 덮어쓰고, 발행 도구는 누가 push 한 것을 보면 멈춘다.
- 문제나 고칠 점은 소유자에게 알린다.

관제소는 작업 허브다. 이슈를 받아 Claude 세션을 띄우고, 세션이 낸 결과를 머지와 리포트로 닫는다.
팀은 팀 콘솔 하나(`https://esqdev.inswave.kr/watchdog/`)를 같이 쓰고, 세션은 각자 머신의 실행기에서 뜬다.
팀원 머신에는 실행기만 깐다. 자기 머신에 관제소를 하나 더 깔아 혼자 쓰는 개인 콘솔은 원하는 사람만 아래
「개인 콘솔 설치(원하는 사람만)」대로 깐다.

## 시작하기 — 팀 콘솔과 실행기

### 준비물

- Linux, 또는 Windows 의 WSL2. systemd 사용자 서비스(`systemctl --user`)가 돌아야 한다(아래 「WSL2」 절).
- Python 3.11 이상, git
- Claude Code CLI(`claude`). 로그인한 뒤 `claude --dangerously-skip-permissions` 를 한 번 열어 경고를 수락한다.
- tmux. 사람이 세션에 붙는 창구가 tmux 라서, 없으면 붙을 자리가 없다.
- GitHub 계정. 팀 콘솔은 관리자가 허용 목록에 넣은 GitHub 계정만 들인다.

### 순서

1. 관리자에게 GitHub 아이디를 알린다. 관리자가 허용 목록에 넣고, 실행기 토큰(`wde_…`)을 발급해 건네고, 그 실행기를 내
   기본 실행기로 정한다(없으면 첫 발사가 「갈 실행기가 없다」로 거절된다). 토큰은 발급 때 한 번만 보인다.
2. 브라우저로 `https://esqdev.inswave.kr/watchdog/` 를 열어 「GitHub 로 로그인」 한다.
3. 발행 레포를 받고 그 자리에서 실행기를 깐다. 토큰은 표준입력으로 묻고 화면에 찍지 않는다.

   ```bash
   git clone <발행 레포 주소>
   cd <클론 디렉터리>
   bin/watchdog executor install --console https://esqdev.inswave.kr/watchdog
   ```

   설치가 `~/.local/bin/watchdog` 을 풀어 놓은 트리(`~/.local/share/watchdog-executor/`)로 이으므로, 그 뒤의
   `executor repo`·`executor status` 같은 명령은 `watchdog …` 으로 어디서나 부른다. 갱신만은 클론에서 친다 — `git pull`
   뒤 `bin/watchdog executor install --console https://esqdev.inswave.kr/watchdog`(빈 입력이면 지금 토큰 그대로). 풀어 놓은
   트리는 git 체크아웃이 아니라서, 어디서나 부르는 `watchdog executor install` 은 「발행 체크아웃이 아니다」로 멈춘다.
4. 세션을 띄울 저장소 체크아웃마다 한 번 묶고 실행기를 다시 띄운다. 그 체크아웃에서 `claude` 를 한 번 열어 폴더 신뢰도
   수락한다.

   ```bash
   watchdog executor repo <저장소 체크아웃>
   systemctl --user restart watchdog-executor.service
   watchdog executor status          # 마지막 맥박 시각
   ```

5. 팀 콘솔 화면에서 이슈를 만들고 「발사」를 누르면 내 실행기에서 세션이 뜬다.

설치 단계, 실행기 설정 키, 세션 토큰은 [`docs/deploy.md`](docs/deploy.md) 「실행기 설치(이슈 #1159)」에, 제출 방법과 시각은
같은 문서 「팀 머지 큐(이슈 #1161)」에 있다.

## 개인 콘솔 설치(원하는 사람만)

자기 머신에 관제소 전체(화면, 머지 큐, 알림)를 하나 깔아 혼자 쓰는 길이다. 팀 일은 팀 콘솔에서 하므로 없어도 된다.
화면은 브라우저로 열고, 알림은 Discord 채널로 받는다.

### 준비물

- Linux, 또는 Windows 의 WSL2. 어느 쪽이든 systemd 사용자 서비스(`systemctl --user`)가 돌아야 한다.
  WSL2 는 아래 「WSL2」 절을 먼저 본다.
- Python 3.11 이상
- git
- Claude Code CLI(`claude`). PATH 에 없으면 홈 아래 `.local/bin/claude` 도 찾는다.
  로그인한 뒤 `claude --dangerously-skip-permissions` 를 한 번 열어 권한 확인 생략 경고를 수락한다.
  관제소는 세션을 이 모드로 띄우므로, 수락하지 않으면 발사가 거절되고 배치가 실패 알림을 낸다.
  설치는 수락 여부를 1단계에서 보고 안내만 한다.
- 관제소는 세션을 등록한 저장소의 체크아웃에서 띄운다. 설치 뒤 `watchdog repo add …` 로 저장소를 등록하고
  그 체크아웃에서 `watchdog executor repo <체크아웃>` 으로 묶는다. 등록·묶기가 없으면 발사는 사유를 말하며 거절된다.
  그 체크아웃에서 `claude` 를 한 번 열어 폴더 신뢰도 수락한다. 수락하지 않으면 발사가 「Workspace not trusted」로
  거절된다. 신뢰 여부는 `executor repo` 가 묶을 때 재 등록부에 함께 올린다.
- Discord 채널 하나와 그 채널의 웹훅 URL. 만드는 법은 아래 「Discord 웹훅 만들기」 절에 있다.

node 와 Playwright 는 없어도 된다. 없으면 설치가 「화면 캡처 없이 리포트를 쓴다」는 안내만 찍고 이어 간다.

### 처음 설치

```bash
git clone <발행 레포 주소>
cd <클론 디렉터리>
bin/install
```

`bin/install` 은 웹훅 URL 을 묻는다. 붙여 넣은 값은 화면에 보이지 않는다. 묻지 않고 넘기려면 URL 한 줄이 든 파일을
`--webhook-file <경로>` 로 준다. 설치는 여덟 단계를 차례로 돈다.

1. 준비물 확인
2. `~/.watchdog` 디렉터리(권한 700)
3. 토큰 파일. 없을 때만 만들고 값은 어디에도 찍지 않는다
4. 사이트 설정 `~/.watchdog/site.toml` 초안과 웹훅 파일 `~/.watchdog/discord-webhook`
5. 배포 사본. 관제소가 실제로 도는 자리로, 클론과 따로 둔다
6. systemd 사용자 유닛
7. `watchdog` 명령(`~/.local/bin/watchdog`)과 세션 쪽 Claude Code 플러그인 `watchdog`
8. 확인. 관제소를 띄우고, 주소가 200 으로 답하는지 보고, 시험 알림을 1건 보낸 뒤 「Discord 에 도착했나요? [y/N]」를 묻는다

**웹훅이 없으면 4단계에서 멈춘다.** 알림은 관제소의 필수 기능이라서다. 이미 된 단계는 건드리지 않고 그렇다고만 찍으므로,
멈춘 자리를 고치고 같은 명령을 다시 돌리면 된다.

설치가 끝나면 `watchdog url` 이 관제소 주소를 한 줄로 찍는다. 그 주소를 브라우저로 연다.
로그아웃 뒤에도 관제소가 돌게 하려면 설치가 안내하는 `loginctl enable-linger <사용자 이름>` 을 한 번 친다.

### 첫 이슈 만들기

관제소 화면에서는 「새 이슈」 단추를 누르거나 `<관제소 주소>/issues?view=list#new` 를 열어 제목을 적고 등록한다.
터미널에서는 다음 한 줄이다. 크기는 S, M, L 중 하나이고, 성공하면 이슈 번호와 주소를 한 줄로 찍는다.

```bash
watchdog issue-new "<제목>" --size S
```

등록한 이슈에 세션을 띄우는 것도 한 줄이다. 화면의 「발사」 단추와 같은 발사를 하고, 판 짜기 권고는 스스로 넘긴다.

```bash
watchdog issue-launch <이슈 번호>
```

### 갱신

```bash
cd <클론 디렉터리>
git pull
bin/install
```

다시 돌려도 결과가 같다. 바뀐 것만 배포 사본에 옮기고, 사이트 설정이 바뀌었으면 관제소를 다시 띄운다.
세션 쪽 플러그인도 이때 새 판으로 바뀐다.

**`bin/install` 은 갱신을 포함해 돌 때마다 시험 알림을 1건 보낸다.** 8단계가 알림 경로를 매번 확인하기 때문이다.
Discord 채널에 「시험 알림」이 한 번 더 오면 정상이다. `--dry-run` 만 보내지 않는다.

### 다른 기기에서 열기

관제소는 기본으로 이 머신에서만 열린다(`http://127.0.0.1:8097`). 알림의 링크도 이 주소로 나가므로, 폰처럼 다른 기기에서
링크를 누르면 열리지 않는다. 다른 기기에서 열려면 `~/.watchdog/site.toml` 의 주석 처리된 `[console]` 절을 풀어 세 값을 정한다.

- `bind`: 관제소가 받는 주소. 다른 기기가 닿는 이 머신의 주소나 `0.0.0.0`(모든 인터페이스)을 적는다.
  미리보기 서버(8100)도 같은 주소로 열린다
- `url`: 알림과 링크에 적히는 주소. 다른 기기에서 여는 주소(`https://<이 머신의 주소>:8097`)를 적는다.
  이미 쓰던 설치면 같은 절에 `legacy_urls = ["http://127.0.0.1:8097"]` 도 적는다. 그래야 관제소 알림 화면의 옛 알림이
  새 주소로 열린다. 이미 Discord 로 나간 메시지의 링크는 옛 주소 그대로다
- `[tls]`: 루프백이 아닌 `bind` 는 인증서가 있어야 뜬다. 인증서와 키를 `~/.watchdog/tls/console.crt`, `console.key` 에
  두거나 `[tls] cert`, `key` 로 자리를 적는다. 인증서에는 `url` 의 호스트 이름이나 주소를 담고, 다른 기기와 이 머신이
  둘 다 믿는 CA 가 서명해야 한다. 설치 8단계가 이 머신에서 `url` 로 200 을 확인하기 때문이다

인증서는 mkcert 로 만들 수 있다. 처음이면 `mkcert -install` 로 이 머신에 루트 CA 를 깔고, 폰에도 그 루트 CA
(`mkcert -CAROOT` 디렉터리의 `rootCA.pem`)를 설치한다. 그다음 아래처럼 발급한다.

```bash
mkdir -p ~/.watchdog/tls && chmod 700 ~/.watchdog/tls
mkcert -cert-file ~/.watchdog/tls/console.crt -key-file ~/.watchdog/tls/console.key \
    <이 머신의 주소> localhost 127.0.0.1
```

고친 뒤 `bin/install` 을 다시 돌리면 관제소가 다시 뜨고 새 주소로 200 을 확인한다. 이 블록이 생기기 전에 깐 설치는
4단계가 「초안과의 차이」로 이 블록을 보여 준다. 지금 파일은 덮지 않는다. 인증서 게이트와 만료 점검은
[`docs/deploy.md`](docs/deploy.md) 「인증서(이슈 #732)」 절에 있다. 그 절의 발급 명령은 소유자 머신 기준이라
파일 이름(`tower.*`)과 재시작 유닛이 다르다. 여기서는 위 명령과 `bin/install` 을 쓴다.

### 플래그

`bin/install --help` 가 찍는 그대로다.

```text
bin/install [--yes] [--webhook-file <경로>] [--name <이름>] [--email <메일>]
            [--no-systemd] [--no-claude-plugin] [--dry-run]
```

| 플래그 | 뜻 |
|---|---|
| `--webhook-file <경로>` | 웹훅 URL 을 묻지 않고 이 파일의 첫 줄에서 읽는다 |
| `--yes` | 아무것도 묻지 않는다. 웹훅은 파일로만 받고, 도착 질문은 「예」로 친다(Discord 도착은 직접 본다) |
| `--name`, `--email` | 사이트 설정 초안의 `[me]` 값. 없으면 `git config --global` 의 값을 쓴다 |
| `--no-systemd` | 유닛 설치와 관제소 기동을 건너뛴다. 시험 알림은 그대로 보낸다 |
| `--no-claude-plugin` | claude 가 없어도 멈추지 않는다. 세션 쪽 플러그인은 복사만 하고 등록하지 않는다 |
| `--dry-run` | 아무 데도 쓰지 않고 할 일만 찍는다. 시험 알림도 보내지 않는다 |

## WSL2

WSL2 는 기본으로 systemd 를 띄우지 않는다. `bin/install` 은 `systemctl --user` 가 안 되면 아래 설정을 안내하고 멈춘다.

1. WSL2 안에서 `/etc/wsl.conf` 를 관리자 권한으로 열어 아래 두 줄을 넣는다.

   ```ini
   [boot]
   systemd=true
   ```

2. Windows 쪽 PowerShell 에서 `wsl --shutdown` 을 친 뒤 WSL2 를 다시 연다.
3. `systemctl --user is-system-running` 이 `running` 이나 `degraded` 를 찍으면 `bin/install` 을 다시 돌린다.

Windows 브라우저에서 WSL2 안의 관제소 주소(`watchdog url`)가 바로 열리는지는 아직 재지 않았다(미확인).
파일럿에서 재고 이 절을 고친다.

## Discord 웹훅 만들기

알림을 받을 채널을 하나 정한다. 혼자 보는 채널이면 충분하다.

1. Discord 에서 그 서버의 「서버 설정」을 연다. 채널 하나에만 걸려면 채널 이름 옆 톱니(「채널 편집」)를 열어도 된다.
2. 「연동」에서 「웹후크」를 고른다.
3. 「새 웹후크」를 누르고, 알림이 올 채널을 고른다. 이름은 마음대로 짓는다.
4. 「웹후크 URL 복사」를 누른다.
5. 그 URL 을 `bin/install` 이 물을 때 붙여 넣는다. 또는 URL 한 줄을 파일에 적어 `--webhook-file <경로>` 로 준다.

웹훅 URL 은 비밀값이다. 그 URL 만 있으면 누구나 그 채널에 글을 쓸 수 있다. 설치는 그 값을 `~/.watchdog/discord-webhook`
(권한 600)에만 두고 화면에 찍지 않는다. `--webhook-file` 로 준 파일은 설치 뒤에 지워도 된다.

## 문제가 생기면

| 볼 곳 | 명령 |
|---|---|
| 실행기가 떠 있나(팀 콘솔) | `systemctl --user status watchdog-executor` · `watchdog executor status` |
| 실행기 로그 | `journalctl --user -u watchdog-executor -n 100` |
| 관제소가 떠 있나(개인 콘솔) | `systemctl --user status console` |
| 관제소 로그 | `journalctl --user -u console` (최근 것만은 `-n 100`, 따라 보려면 `-f`) |
| 관제소 주소 | `watchdog url` |
| 시험 알림 다시 보내기 | `watchdog notify --test` |
| 할 일만 미리 보기 | `bin/install --dry-run` |

설치가 멈추면 마지막 줄에 「실패:」로 사유와 고칠 자리가 찍힌다. 고친 뒤 `bin/install` 을 다시 돌린다.
그래도 안 되면 위 명령의 출력을 붙여 소유자에게 알린다.

## 더 읽을 것

- [`docs/structure.md`](docs/structure.md): 관제소의 짜임. 핵심과 플러그인, 세 층, 바깥 플러그인 경로
- [`docs/plugins.md`](docs/plugins.md): 플러그인 켜고 끄기, 세션 쪽 플러그인 `watchdog` 의 스킬과 훅
- [`plugins/google/README.md`](plugins/google/README.md): google 플러그인의 OAuth 클라이언트 만들기
- [`docs/deploy.md`](docs/deploy.md) 「실행기 설치」: 실행기의 단계별 세부와 설정 키
- [`docs/deploy.md`](docs/deploy.md) 「팀 설치」: 개인 콘솔 `bin/install` 의 단계별 세부
- [`GLOSSARY.md`](GLOSSARY.md): 화면과 알림에 나오는 말

# 관제소

- 이 레포는 claude-home 에서 발행한 사본이다. 커밋은 발행 도구(`bin/publish`)만 한다.
- 여기에 push 하거나 직접 고치지 마라. 다음 발행이 덮어쓰고, 발행 도구는 누가 push 한 것을 보면 멈춘다.
- 문제나 고칠 점은 소유자에게 알린다.

관제소는 작업 허브다. 이슈를 받아 Claude 세션을 띄우고, 세션이 낸 결과를 머지와 리포트로 닫는다.
각자 자기 머신에 관제소(개인 콘솔)를 깔아 쓴다. 팀 콘솔과 팀원 머신의 실행기는 걷었다(이슈 #2294). 팀 이슈를 한곳에
모으는 일은 서버 모듈(`bin/watchdog-server`)이 맡고, 그 설치와 운영은 [`docs/deploy.md`](docs/deploy.md) 에 있다.

## 시작하기

관제소는 각자 자기 머신에 깔아 쓴다. 아래 설치가 모든 사람의 길이다. 팀 서버는 선택이다.
팀 서버에 붙으면 팀 이슈를 함께 주고받고, 붙지 않아도 혼자 쓰는 관제소(화면, 머지 큐, 알림)로 그대로 돈다.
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
- Discord 채널 하나와 그 채널의 웹훅 URL. 만드는 법은 아래 「Discord 웹훅 만들기」 절에 있다.
- 팀 서버를 쓰면 팀 운영자가 알려 주는 주소와 포털에서 받은 연결 토큰. 받는 법은 바로 아래 절에 있다.

node 와 Playwright 는 없어도 된다. 없으면 설치가 「화면 캡처 없이 리포트를 쓴다」는 안내만 찍고 이어 간다.

### 연결 토큰 받기

팀 서버를 쓰지 않으면 이 절을 건너뛴다.

1. 팀 운영자가 알려 주는 주소의 포털을 브라우저로 열고 GitHub 계정으로 들어간다.
2. 「내 연결 토큰」에서 이 PC 의 이름(예: 집 데스크톱)을 적고 발급한다.
3. 화면에 뜬 토큰(`wdc_` 로 시작)을 파일 한 줄로 저장한다. 평문은 이때 한 번만 보인다. 잃으면 폐기하고 새로 받는다.

설치가 그 파일의 첫 줄을 `~/.watchdog/team-token`(권한 600)으로 옮긴다. 옮긴 뒤 받은 파일은 지워도 된다.

### 처음 설치

```bash
git clone <이 공개 레포의 주소> ~/git/watchdog-public
cd ~/git/watchdog-public && bin/install --team-url <팀 운영자가 알려 주는 주소> --team-token-file <토큰 파일>
```

공개 레포의 주소는 GitHub 의 이 레포(`watchdog-public`) 화면 「Code」 단추에 있다.

서버 없이 혼자 쓰려면 `--team-url`, `--team-token-file` 대신 `--no-team` 을 준다. 셋 다 없으면 설치가 팀 서버 주소를 묻고,
빈 답이면 개인으로만 쓴다.

`bin/install` 은 웹훅 URL 을 묻는다. 붙여 넣은 값은 화면에 보이지 않는다. 묻지 않고 넘기려면 URL 한 줄이 든 파일을
`--webhook-file <경로>` 로 준다. 설치는 아래 단계를 차례로 돈다.

0. 판. 클론의 발행 번호(`r<n>`)와 지난 설치의 발행 번호를 찍는다. 클론이 더 낮으면 「옛 판으로 내린다」를 찍고 이어 간다
1. 준비물 확인. `claude --version` 의 판도 찍는다. claude 설정(`~/.claude/settings.json`)의 `crossSessionInbound` 가
   `"accept"` 가 아니면 넣으라고 안내만 한다. 사람이 띄운 세션이 관제소가 보내는 글을 받으려면 필요하다. 설정 파일은 고치지 않는다
2. `~/.watchdog` 디렉터리(권한 700)
3. 토큰 파일. 없을 때만 만들고 값은 어디에도 찍지 않는다
4. 사이트 설정 `~/.watchdog/site.toml` 초안과 웹훅 파일 `~/.watchdog/discord-webhook`. 팀 서버 주소를 받았으면 초안에
   `[team] url` 도 적는다. 이미 있는 사이트 설정은 덮지 않는다. 다만 `[team]` 절이 아예 없으면 받은 주소로 끝에 두 줄을 덧붙인다(개인으로 깔았다가 나중에 팀 서버에 붙는 길)
   - 4-1 팀 서버. 주소는 `https://` 로 시작해야 한다(이 머신 안의 시험 서버만 `http://127.0.0.1`, `localhost`)
   - 4-2 연결 토큰 `~/.watchdog/team-token`. `--team-token-file` 을 주면 그 첫 줄로 둔다(이미 있어도 바꾼다 — 토큰을 새로 받은 날). 주지 않으면 없을 때만 화면에 안 보이는 입력으로 받는다. 값은 찍지 않는다
   - 4-3 개인 번호대. 이 관제소가 새로 만드는 이슈 번호를 20001 부터로 올린다. 그 아래는 팀 이슈의 번호다.
     이미 쓰던 이슈는 번호 그대로다. 팀 서버를 쓰지 않아도 올리고, 몇 번 돌려도 같다
5. 배포 사본. 관제소가 실제로 도는 자리로, 클론과 따로 둔다
6. systemd 사용자 유닛
7. `watchdog` 명령(`~/.local/bin/watchdog`)과 세션 쪽 Claude Code 플러그인 `watchdog`
8. 확인. 관제소를 띄우고, 주소가 200 으로 답하는지 보고, 시험 알림을 1건 보낸 뒤 「Discord 에 도착했나요? [y/N]」를 묻는다.
   시험 알림을 못 보냈으면 경고 한 줄을 찍고 도착 질문 없이 다음 단계로 간다. 웹훅을 고친 뒤 `watchdog notify --test` 로 다시 보낸다.
   팀 서버를 넣었으면 이어서 `watchdog team check` 로 연결을 재고, 통과하면 `watchdog team join` 으로 합류한다.
   이미 합류했으면 「이미 합류」만 찍는다
9. 기록. `~/.watchdog/install.json` 에 클론 자리와 판을 적는다. 관제소 화면의 갱신 띠가 이것으로 갱신 명령을 적는다

**웹훅이 없으면 4단계에서 멈춘다.** 알림은 관제소의 필수 기능이라서다. 이미 된 단계는 건드리지 않고 그렇다고만 찍으므로,
멈춘 자리를 고치고 같은 명령을 다시 돌리면 된다.

팀 서버 확인은 실패해도 설치를 멈추지 않는다. 서버가 잠시 멈춘 날에도 관제소는 개인 일을 한다. 대신 서버에 못 닿았는지,
토큰이 거절됐는지, 판이 서버가 받는 폭 밖인지를 보고 할 일을 한 줄로 말한다. 고친 뒤 `watchdog team check && watchdog team join`
을 치면 된다. 연결 토큰을 넣지 않고 `--yes` 로 돌렸을 때도 같다.

설치가 끝나면 `watchdog url` 이 관제소 주소를 한 줄로 찍는다. 그 주소를 브라우저로 연다.
화면 쓰는 법은 안내서 여섯 편에 있고, [1편 「관제소 처음 쓰기」](docs/console-guide-1-start.html)부터 읽는다. 관제소 화면에서는
「문서」의 「관제소 쓰는 법」 묶음에서 같은 글이 열린다.
로그아웃 뒤에도 관제소가 돌게 하려면 설치가 안내하는 `loginctl enable-linger <사용자 이름>` 을 한 번 친다.

### 자기 저장소 등록하기

관제소는 세션을 등록한 저장소의 체크아웃에서 띄운다. 설치 뒤 일할 저장소를 하나 이상 등록한다.
origin 이 GitHub 가 아니어도 된다(다른 git 호스트나 이 PC 의 맨 저장소도 받는다). GitHub 에만 있는 링크 같은 기능만 빠진다.

화면에서는 관제소의 「저장소」(`<관제소 주소>/repos`)를 열어 「더하기」를 누르고, 체크아웃 폴더를 찾아 확인한 뒤 더한다.
더하면 그 폴더가 함께 묶인다. 터미널에서는 체크아웃을 묶으면서 등록할 값을 알려 주는 `bind` 부터 친다.

```bash
watchdog repo bind <체크아웃>            # 등록이 없으면 add 에 넣을 값을 알려 준다
watchdog repo add --key <키> --github <bind 가 알려 준 값> --base <기준 브랜치>
watchdog repo bind <체크아웃>
```

등록과 묶기가 없으면 발사는 사유를 말하며 거절된다. 그 체크아웃에서 `claude` 를 한 번 열어 폴더 신뢰도 수락한다.
수락하지 않으면 발사가 「Workspace not trusted」로 거절된다. 신뢰 여부는 `repo bind` 가 묶을 때 재 등록부에 함께 올린다.

세션은 그 체크아웃에서 뜬다. 발사문이 기준 브랜치에 바로 커밋하지 말고 작업 브랜치에서 일하라고 지시하고, 세션이 관제소
머지 큐에 올리면 큐가 기준 브랜치에 `--no-ff` 로 머지한다.

#### 선언 파일 — 없어도 돈다

저장소에 `.watchdog/repo.toml` 이 없으면 기준 브랜치는 등록 값이고(화면으로 더하면 origin 의 기본 브랜치, CLI 는 `--base`
로 친 값), 머지 큐는 시험(게이트) 없이 머지한다. 저장소 화면의 그 줄에는 「게이트 없음 · 선언 쓰는 법」 표지가 서고, 누르면 아래 꼴을 복사할 수 있다.
머지 전에 시험을 돌리려면 저장소에 이 파일을 커밋한다. `cmd` 는 그 저장소의 시험 명령으로 바꾼다.

```toml
schema = 1
[repo]
base = "main"
[gate]
cmd = ["make", "test"]
```

머지는 이 PC 의 체크아웃에만 남는다. 머지한 뒤 origin 으로 바로 올리려면 같은 파일에 다음을 더한다.

```toml
[push]
how = "direct"
after_merge = true
```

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

관제소에 바라는 것(고칠 점, 새 기능)은 포털이 아니라 「관제소」 팀 프로젝트의 팀 이슈로 올린다.

### 갱신과 되돌리기

```bash
cd ~/git/watchdog-public && git pull && bin/install
```

다시 돌려도 결과가 같다. 바뀐 것만 배포 사본에 옮기고, 사이트 설정이 바뀌었으면 관제소를 다시 띄운다.
세션 쪽 플러그인도 이때 새 판으로 바뀐다. 팀 서버 주소는 사이트 설정의 `[team] url` 을 그대로 쓰므로 다시 묻지 않는다.

관제소 화면 머리의 띠가 갱신할 때를 알려 준다. 팀 서버가 이 콘솔보다 새 판이면 띠에 위 갱신 명령이 그대로 적힌다.

발행마다 `r<n>` 태그가 붙는다. 새 판에서 문제가 생기면 앞 판으로 되돌린다.

```bash
cd ~/git/watchdog-public && git checkout r<n> && bin/install
```

설치 0단계가 「옛 판으로 내린다」를 찍고 이어 간다.

### 걷어 내기

관제소를 이 머신에서 걷으려면 같은 클론에서 돌린다.

```bash
cd ~/git/watchdog-public && bin/uninstall --dry-run   # 걷을 것만 먼저 본다
cd ~/git/watchdog-public && bin/uninstall
```

설치가 깐 것(관제소와 timer, `watchdog` 명령, 세션 쪽 플러그인, 배포 사본)을 걷는다. 다른 자리를 가리키는 것은 건드리지 않는다.
이슈와 토큰, 설정이 든 `~/.watchdog` 는 지울지 묻고, Enter 면 남긴다. 남겨 두면 다시 설치할 때 그대로 이어 쓴다.
팀 서버에 등록된 사람과 연결 토큰은 서버에 남으니 그만 쓸 거면 팀 운영자에게 말한다.

**`bin/install` 은 갱신을 포함해 돌 때마다 시험 알림을 1건 보낸다.** 8단계가 알림 경로를 매번 확인하기 때문이다.
Discord 채널에 「시험 알림」이 한 번 더 오면 정상이다. `--dry-run` 만 보내지 않는다.

### 팀 규칙 한 겹

세션 쪽 플러그인 `watchdog` 의 훅이 새 세션, `/clear`, 압축 뒤에 `claude-plugin/rules/team-rules.md` 를 싣고, subagent 에는 짧은 판 `claude-plugin/rules/team-rules-subagent.md` 를 싣는다.
팀이 함께 지키는 규칙 한 겹이다. 개인 `~/.claude` 설정(CLAUDE.md, 훅 등)은 그대로 함께 실린다.
끄려면 환경변수 `WATCHDOG_TEAM_RULES=off` 를 준다.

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
bin/install [--yes] [--webhook-file <경로>] [--name <이름>] [--email <메일>] [--team-url <주소>]
            [--team-token-file <경로>] [--no-team] [--no-systemd] [--no-claude-plugin] [--dry-run]
```

| 플래그 | 뜻 |
|---|---|
| `--webhook-file <경로>` | 웹훅 URL 을 묻지 않고 이 파일의 첫 줄에서 읽는다 |
| `--yes` | 아무것도 묻지 않는다. 웹훅은 파일로만 받고, 도착 질문은 「예」로 친다(Discord 도착은 직접 본다). 팀 서버 주소가 없으면 개인으로 쓴다 |
| `--name`, `--email` | 사이트 설정 초안의 `[me]` 값. 없으면 `git config --global` 의 값을 쓴다 |
| `--team-url <주소>` | 팀 서버 주소. `https://` 로 시작한다(루프백만 `http://`). 없으면 묻는다(`--yes` 면 묻지 않고 개인으로) |
| `--team-token-file <경로>` | 연결 토큰을 이 파일의 첫 줄에서 읽는다 — 이미 있는 `~/.watchdog/team-token` 도 바꾼다 |
| `--no-team` | 팀 서버 단계를 건너뛴다. 개인으로만 쓴다 |
| `--no-systemd` | 유닛 설치와 관제소 기동을 건너뛴다. 시험 알림은 그대로 보낸다. systemd 사용자 인스턴스가 없는 자리(컨테이너, systemd 를 끈 WSL)에서는 세션과 머지 일꾼을 콘솔이 직접 떼어 띄우고, 타이머 유닛의 주기 일(배치·감시 점검·머지 재시도·대화 색인·백업)도 콘솔이 떠 있는 동안 같은 일정으로 돌린다(`python3 timerless.py plan` 으로 확인). 콘솔이 꺼진 동안 놓친 회차는 따라잡지 않는다 |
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
| 관제소가 떠 있나 | `systemctl --user status console` |
| 관제소 로그 | `journalctl --user -u console` (최근 것만은 `-n 100`, 따라 보려면 `-f`) |
| 관제소 주소 | `watchdog url` |
| 시험 알림 다시 보내기 | `watchdog notify --test` |
| 할 일만 미리 보기 | `bin/install --dry-run` |
| 걷을 것만 미리 보기 | `bin/uninstall --dry-run` |

설치가 멈추면 마지막 줄에 「실패:」로 사유와 고칠 자리가 찍힌다. 고친 뒤 `bin/install` 을 다시 돌린다.
그래도 안 되면 위 명령의 출력을 붙여 소유자에게 알린다.

## 더 읽을 것

- [`docs/connect.md`](docs/connect.md): 이미 쓰는 내 대시보드·스크립트·봇을 관제소와 잇는 법, 함께 돌 때 부딪치는 것과 끄는 법
- [`docs/structure.md`](docs/structure.md): 관제소의 짜임. 핵심과 플러그인, 세 층, 바깥 플러그인 경로
- [`docs/plugins.md`](docs/plugins.md): 플러그인 켜고 끄기, 세션 쪽 플러그인 `watchdog` 의 스킬과 훅
- [`plugins/google/README.md`](plugins/google/README.md): google 플러그인의 OAuth 클라이언트 만들기
- [`docs/deploy.md`](docs/deploy.md) 「팀 설치」: 개인 콘솔 `bin/install` 의 단계별 세부
- [`GLOSSARY.md`](GLOSSARY.md): 화면과 알림에 나오는 말

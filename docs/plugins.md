# 플러그인 쓰는 법

관제소의 플러그인은 두 갈래다. 관제소(서버) 쪽 플러그인은 화면과 배치 잡과 알림 발송처를 더한다. 세션 쪽 플러그인 `watchdog` 는
관제소가 띄운 Claude 세션 안에서 스킬과 훅으로 돈다. 두 갈래가 어떻게 나뉘는지는 [`structure.md`](structure.md) 에 있다.

## 관제소 쪽 플러그인 켜고 끄기

켤 플러그인은 사이트 설정 `~/.watchdog/site.toml` 의 `[plugins] enabled` 가 정한다.

```toml
[plugins]
enabled = ["google", "meetings"]
```

- `bin/install` 이 쓰는 초안은 `enabled = []` 이다. 핵심만 켜진다. google, meetings 는 저마다 자격증명이나 서버가 있어야
  돌아서 처음에는 아무것도 켜지 않는다.
- 이름을 더하면 켜지고 빼면 꺼진다. `enabled` 키를 통째로 지우면 찾은 플러그인 전부가 켜지므로, 지우지 말고 빈 목록으로 둔다.
- 고친 뒤에는 `bin/install` 을 다시 돌린다. 사이트 설정이 바뀐 것을 보고 관제소를 다시 띄우고, 켠 플러그인의 systemd 유닛도
  깐다(끈 플러그인의 유닛은 새로 깔지 않는다).
- 플러그인을 꺼도 그 플러그인이 쓰던 DB 표와 데이터는 남는다. 다시 켜면 그대로 보인다.

플러그인마다 자기 값은 `[plugins.<이름>]` 절에 둔다. 어떤 키가 있는지는 레포 뿌리의 `site.example.toml` 에 있다.

| 플러그인 | 켜기 전에 할 일 |
|---|---|
| `google` | OAuth 클라이언트를 만들고 동의를 받는다. [`plugins/google/README.md`](../plugins/google/README.md) |
| `meetings` | 음성 인식 도구를 깐다. 폰 녹음을 가져오려면 Syncthing 으로 받는 폴더를 `[plugins.meetings] rec_folders` 에 적는다(`plugins/meetings/PHONE-SYNCTHING.md`). 정리 세션이 쓸 권한은 관제소가 띄울 때 함께 싣고 정리 규칙 파일도 들어 있어, 내 Claude 설정은 고치지 않는다. [`plugins/meetings/MEETINGS.md`](../plugins/meetings/MEETINGS.md) |
| `gitbench` | `[plugins.gitbench] roots` 에 작업 폴더를 모아 둔 폴더(예: `["~/project/git"]`)를 적는다. 안 적으면 관제소에 등록한 저장소만 보인다. `[plugins] enabled` 키가 없는 사이트에선 켜진다 — 키가 있으면 `"gitbench"` 를 더한다. 읽기·가져오기(fetch)에 더해 push·머지·Pull·선택 업데이트를 미리보기 상자부터 한다(강제 push·체크아웃은 없다, 안전 규칙은 README). [`plugins/gitbench/README.md`](../plugins/gitbench/README.md) |
| `webpush` | 사람이 `WEB_PUSH` 범위 연계 API 토큰을 토큰 파일(기본 `~/.watchdog/webpush-token`, 권한 600)에 쓴다. `[plugins.webpush]` 에 서버·업무 ID·웹 앱 ID 를 적고, `[notify] sinks` 와 `[plugins] enabled` 에 `"webpush"` 를 더한다. 기기마다 `/webpush` 화면에서 구독한다. [`plugins/webpush/README.md`](../plugins/webpush/README.md) |
| `dbbench` | JDK 17 이상을 `~/.jdks` 에 두거나 `[plugins.dbbench] java`(env `WATCHDOG_JAVA` 가 이긴다)로 정하고, `<관제소>/plugins/dbbench/bin/dbbench-deps` 를 돌려 드라이버와 다리를 깐다. 연결·비밀번호는 `~/.watchdog/dbbench/` 에만 산다. 연결의 「SSH 터널」 칸을 쓰려면 이 머신에서 `ssh <사람@호스트>` 가 비밀번호 없이(키 인증) 돼야 한다 |
| `call` | `<관제소>/plugins/call/bin/call-install` 을 한 번 돌려 통화 엔진(받아쓰기와 읽기 모델)을 `~/.watchdog/call-venv` 와 `~/.watchdog/call-models` 에 깐다. 안 깔면 켜 두어도 화면에 통화 단추가 없다. 엔진은 통화를 걸 때 뜨고 마지막 통화가 끝나고 5분 뒤 스스로 꺼진다. 소리는 남기지 않고(사람이 허락한 통화 하나는 예외다, `docs/console-screens.md` 「통화」), 오간 말의 글은 트래커 DB 에 남는다. 통화로는 결정과 권한 카드에 답하지 못한다 |
| `edgesquare` | 아래 「바깥 경로」를 적는다 |

### 바깥 경로

이 레포 밖에 있는 플러그인은 `[plugins] path` 에 그 부모 디렉터리를 적어서 싣는다. EdgeSquare 플러그인이 그렇다.
EdgeSquare 레포의 `tools/watchdog-plugins/` 아래에 발행된다.

```toml
[plugins]
enabled = ["edgesquare"]
path = ["/home/<you>/git/EdgeSquare/tools/watchdog-plugins"]
```

`<you>` 는 자기 사용자 이름이다. 관제소는 배포 사본에서 돌므로 절대 경로로 적는다. EdgeSquare 플러그인은 EdgeSquare 레포의
`git pull` 로 갱신된다. 갱신 뒤에는 관제소를 다시 띄운다(`systemctl --user restart console`).

자기만 쓰는 개인 플러그인도 같은 방법으로 싣는다. 디렉터리 하나에 `plugin.py`(`register(reg)` 함수)를 두고, 그 부모를
`path` 에 더하고, 이름을 `enabled` 에 더한다.

### 내 플러그인 만들기

플러그인은 마지막 길이다. 먼저 [`connect.md`](connect.md) 의 겹침 보기, 메뉴에 링크 달기, 바깥 도구 문(도구 토큰으로 수를 읽고 이슈와 알림을 넣는 길)으로
되는지 본다. 그 길은 코드를 관제소 안에서 돌리지 않고, 관제소가 바뀌어도 약속이 가장 단단하다. 관제소 안에 화면이나 5분마다 도는 일을 들여야
할 때만 플러그인을 만든다.
이미 쓰는 도구 폴더를 Claude 세션에게 읽혀 어느 길이 맞는지 묻고 싶으면 `watchdog connect <도구 폴더>` 를 쓴다([`connect.md`](connect.md) 0절).

본보기는 한 줄로 얻는다.

```bash
watchdog plugin new <이름>
```

이름은 영소문자로 시작하고 영소문자·숫자·밑줄만 쓴다(`[a-z][a-z0-9_]*`). 핵심 모듈과 같은 이름이거나 이미 찾은 플러그인 이름이면 만들지 않는다.
부모 폴더는 홈 아래 `watchdog-plugins` 폴더이고, `--dir <부모>` 로 바꾼다. 그 안에 `<이름>/` 폴더가 생기고 다섯 파일이 든다.

- `plugin.py` 는 화면 하나(`GET /<이름>`), 메뉴 한 칸(「시스템」 묶음, `build` 아이콘), 5분마다 도는 일 하나(`beat`), 설정 항목 하나(인사말 `GREETING`)를 등록한다. 맨 위에 `API = 1` 이 적혀 있다.
- `tests/conftest.py` 는 시험이 운영 상태에 닿지 않게 임시 자리를 먼저 깐다.
- `tests/test_plugin.py` 는 화면과 5분 일을 재는 시험이다.
- `README.md` 는 고치는 곳과 함정을 적은 글이다.
- `.gitignore` 는 파이썬 찌꺼기를 뺀다.

화면은 자기 이름의 주소(`/<이름>`)에 단다. `/issues`, `/settings` 같은 핵심 화면, `/skyline`, `/statusbar` 처럼 메뉴에 없는 핵심 주소, `/work`, `/today` 같은 옛 주소, `/issues/`, `/decisions/`, `/api/` 아래 주소를
가로채는 플러그인은 싣지 않고 그것만 끈다. `/infra/<이름>` 이나 `/fragment/<이름>` 같은 하위 주소는 열려 있다.

본보기를 만들면 명령이 읽기 점검 결과와 사이트 설정에 더할 줄을 먼저 보여 준다. 터미널에서 `[y/N]` 에 y 를 하거나 `--yes` 를 주면 실제로
실어 보고(아래 `--run`), 실린다고 할 때만 사이트 설정을 고치고 관제소를 다시 띄운다. 터미널이 아니고 `--yes` 도 없으면 줄만 보여 주고 끝난다.
핵심 화면과 이름이 겹치는 본보기는 이 실어 보는 단계에서 막혀 사이트 설정에 적히지 않는다.

사이트 설정에 더하는 줄은 `[plugins] path` 에 부모 폴더, `[plugins] enabled` 에 이름이다. 그런데 `enabled` 키가 아예 없는 사이트에 `enabled` 를 새로
적으면 찾은 다른 플러그인이 모두 꺼진다(키가 없으면 찾은 것을 켜되 `OFF_BY_DEFAULT` 파일이 든 것만 빼기 때문이다. 그것은 목록에 적거나
`[plugins.<이름>] enabled = true` 로 켠다). 그래서 키가 없으면 `path` 만 더하고, `enabled` 가 목록일 때만 이름을 더한다.
`enabled` 가 쉼표로 이은 글이거나 여러 줄 배열이면 파일을 건드리지 않고 넣을 줄만 보여 준다. 관제소 소유자 PC 는 사이트 설정의 정본이 따로 있어 배포가
덮어쓰므로, 거기서는 정본을 고쳐야 한다(`CLAUDE.md` 「배포」).

본보기를 고친 뒤에는 시험부터 돌린다.

```bash
python3 -m pytest tests -q          # 플러그인 폴더 안에서
watchdog plugin check <플러그인 폴더> --run
```

시험은 관제소 디렉터리를 `WATCHDOG_TREE` 환경변수나 `watchdog tree` 로 찾는다. 둘 다 없으면 까닭 한 줄을 찍고 멈춘다.

**화면과 5분 일은 프로세스가 다르다.** 5분 일은 감시 timer 가 띄운 `tick.py` 에서 돌고 화면은 콘솔이 그린다. 모듈 변수에 값을 넣어 두어도 화면은
그 값을 보지 못한다. 본보기는 `plugin_api.data_dir(<이름>)` 아래 `last_tick.json` 에 써서 건넨다. 처음 만나는 함정이라 본보기 `README.md` 에도 적혀 있다.

#### 약속(API 1)

관제소는 플러그인이 기대도 되는 것만 약속하고, 그 밖은 약속하지 않는다.

| 묶음 | 약속한 것 |
|---|---|
| 등록 자리(`reg`) | 아래 코드 블록의 여덟 |
| 홈 조각 | `dashboard.section` 하나. `fn(now, acct_fresh)` 가 조각 dict 나 `None` 을 돌려준다(꼴은 `dash_model.py` 머리말) |
| 모듈 | `plugin_api` 와 `sitecfg.section(name)` |
| `plugin_api` | `Spec`(설정 항목 꼴. 팀 관리자가 이 칸을 팀에 걸 때 확인받지 않게 하려면 `team_ask=False`. 모델·effort 를 고르는 select 칸은 `pick="session.model"` 꼴을 준다 — `session`·`short`·`subagent` 의 `.model`·`.effort` 이고, effort 칸 키는 짝 모델 칸 키의 `model` 을 `effort` 로 바꾼 것이다), `setting(spec)`(값 읽기 — 팀 잠금, 내 값, 팀 기본값, 공장값 차례. 5분 일 안에서도 같은 값이다), `page`(관제소 셸을 입힌 화면, 서명은 아래 코드 블록), `section(name)`(`[plugins.<이름>]` 값), `data_dir(name)`(그 플러그인의 자료 폴더, 없으면 만든다), 판 번호 `API` |
| 화면 함수 | GET 은 `fn(path, q, token="")`, POST 는 `fn(path, form, token="")` 이고 둘 다 `(코드, 본문, 콘텐츠 종류 또는 None)` 을 돌려준다 |
| 판 | `plugin.py` 에 `API = 1` 을 적는다 |

서명은 표가 아니라 코드 블록에 둔다. 관제소 문서 화면이 표 안 코드의 `*` 를 기울임으로 읽어 서명이 틀리게 보이기 때문이다.

```python
reg.get(path, fn)
reg.post(path, fn, resp="html", *, max_bytes=None)
reg.prefix(path_prefix, fn)
reg.menu(group, path, label, icon, *, after, hotkey, tab="", instead="")
reg.link(link_id, label, url, *, hotkey="")
reg.tick(name, fn, period_sec=300)
reg.sink(name, send)
reg.setting(spec, *, group=None)

plugin_api.page(title, body, *, active="")
```

「약속 밖」은 써도 되지만 관제소가 바뀔 때 깨질 수 있다는 뜻이다. 위 표에 없는 `reg` 자리 전부, `dashboard.section` 밖의 홈 조각 자리, `plugin_api` 와
`sitecfg` 밖의 핵심 모듈을 직접 import 하는 것, `sitecfg.section` 밖의 `sitecfg` 이름이 그렇다. `plugin check` 가 이것을 찾아 「약속 밖」이라고 말한다.

`reg.menu` 의 `instead` 는 대신할 화면의 경로다. 플러그인을 다 실은 뒤 한쪽만 선다. 그 화면이 메뉴에 서면 이 항목은 걷혀 주소와 검색만 남고,
없거나 숨었으면 이 항목이 자리와 `hotkey` 글자를 받는다(다른 화면이 그 글자를 쓰면 글자 없이 선다). 콘솔이 뜰 때 한 번 정하므로, 어느 쪽이
서는지를 바꾸는 설정은 콘솔을 다시 띄워야 걸린다. `apirun` 이 `/infra/claude` 의 대신으로 `/infra/api` 를 등록한다.

`reg.fragment` 의 조각 자리 `accounts.section`(계정 화면의 목록 아래 카드 하나), `usage.real`(`/usage` 의 실제 금액 한 줄), `usage.told`(그 줄이
말하는 세션이라 「못 센 회차」에서 뺄 것), `settings.card`(설정 카드의 머리나 칸 밑에 붙는 글)는 「약속 밖」이다.
받는 값과 돌려주는 꼴은 `plugin_registry.py` 의 `FRAGMENT_SLOTS` 주석이 정본이다.

`API = 1` 은 이 플러그인이 기대는 약속의 판이다. 안 적으면 지금처럼 실리지만 관제소가 약속을 바꿔도 알아채지 못하므로 적는 것이 좋다. 관제소가
받지 않는 판을 적은 플러그인은 그것만 꺼지고 관제소는 뜬다. 이 판 번호는 서버 API 호환 번호와 따로 센다.

바뀔 때의 약속은 바깥 도구 문과 같다. 자리나 이름을 더하는 것은 판을 올리지 않는다. 빼거나 뜻을 바꿔야 하면 판을 올리고(`API = 2`), 옛 판은 새 판이
나온 뒤 90일 동안 함께 받는다. 약속 표는 관제소 시험(`tests/test_plugin_api_golden.py`)이 박아 두어서 모르고 바꾸면 시험이 진다.

### 켜기 전에 살펴보기

`watchdog plugin check <플러그인 폴더>` 는 코드를 돌리지 않고 `plugin.py` 를 읽어 본다. 놓인 곳, 마지막 커밋, 판, 쓰는 등록 자리를 보이고 걸린 것을
세 갈래로 말한다.

- 막힘은 이대로면 관제소가 이 플러그인을 싣지 않는다는 뜻이다. 이름 꼴이 틀렸거나, `plugin.py` 나 `register` 가 없거나, 받지 않는 판이거나, `plugin.py` 가 문법 오류라 읽히지 않을 때이거나, 핵심 모듈과
  같은 이름의 `.py` 가 있거나, 같은 이름의 다른 플러그인이 먼저 잡히는 경우다. 막힘이 하나라도 있으면 종료 코드 1 이다.
- 약속 밖은 위에서 말한 대로 써도 되지만 깨질 수 있는 곳이다.
- 알림은 `API` 를 안 적었거나 마지막 커밋을 못 읽었다는 것처럼 알아 두면 되는 것이다.

`--run` 을 더하면 따로 띄운 프로세스에서 이 플러그인을 실제로 실어 보고 결과를 「실린다」나 「실리지 않는다」로 말한다. 90초를 넘기면 죽이고 막힘으로 친다.
이때 그 코드가 실제로 돈다는 점을 먼저 알아야 한다. 점검은 이 코드가 내 관제소와 같은 권한(같은 계정·토큰·DB)으로 돈다고 매번 찍어 알려 준다. 이 말은 플러그인을 진짜 관제소에 켰을 때의 권한을 가리키고, `--run` 자체는 아래처럼 따로 둔 상태 자리를 쓴다. 읽어 보고
믿는 코드만 돌린다. `--run` 은 충돌을 잡으려고 내 사이트 설정으로 켜진 다른 플러그인도 모두 함께 싣기 때문에, 그 플러그인들의 `register` 도 따로 띄운 프로세스에서 같이 돈다.

`--run` 이 막는 것은 관제소 상태(이슈 DB·토큰)에 닿는 일뿐이다. 따로 띄운 프로세스는 임시 상태 자리를 쓰고 운영 DB 와 토큰 파일을 가리키는 환경변수를 뺀 채 돌아서,
관제소의 이슈 기록이나 토큰을 건드리지 않는다. 하지만 홈 폴더는 그대로라서 플러그인 코드가 `~/…` 경로를 읽으면 내 진짜 홈이 보인다. 그러니 `--run` 은
실리는지 보는 점검이지 가둔 시험장이 아니다.

`--run` 은 `python3 -I` 로 돌아서 `pip install --user` 로 깐 라이브러리를 못 찾아 「없는 라이브러리」로 나올 수 있다. 실제 관제소는 그 라이브러리를 찾아
멀쩡히 실을 수도 있으니, 이 줄이 뜨면 관제소가 쓰는 파이썬 환경(`systemctl --user cat console` 의 실행 줄. 이름 붙인 벌은 유닛 이름이 `console-<벌 이름>` 이다)에 그 라이브러리가 깔렸는지를 확인한다.

남이 만든 플러그인은 되도록 코드를 들이지 말고 도구 문으로 잇는다. 플러그인은 관제소를 가두지 못하고, 관제소는 바깥 플러그인을 내려받거나 갱신하지
않는다. 그래서 켜기 전에 `plugin check` 를 돌려 코드를 읽고, 믿는 것만 켠다. 이 레포의 `plugins/` 에 든 것만 소유자가 검토한 것이다.

### 팀 공용으로 올리는 조건

내 플러그인을 이 레포의 `plugins/` 에 넣어 팀 모두가 쓰게 하려면 아래 넷이 다 맞아야 한다.

1. 둘 이상이 쓰고 싶어 한다.
2. 개인 값이 없다. 내 경로·계정·서버 주소·토큰이 코드에 박혀 있지 않고 사이트 설정 `[plugins.<이름>]` 이나 설정 화면 항목으로 뺀 상태다.
3. `watchdog plugin check <플러그인 폴더> --run` 이 막힘도 약속 밖도 없이 지난다.
4. 고칠 사람이 정해져 있다. 올린 사람이 맡거나 맡을 사람이 이름으로 적혀 있다.

길은 이렇다. 팀원은 공개 레포에 push 할 수 없으므로 플러그인 저장소를 따로 두고, 「관제소」 팀 프로젝트에 팀 이슈로 그 저장소 주소를 적어 올린다.
소유자가 검토해서 이 레포의 `plugins/` 에 넣는다. 들어간 뒤에도 켜는 것은 각자가 고른다.

특정 프로젝트에 딸린 플러그인(EdgeSquare 플러그인이 그렇다)은 팀 공용으로 올리지 않는다. 그 프로젝트 레포에 두고 위 「바깥 경로」로 켠다.

### 플러그인이 안 켜질 때

모듈 맨 위에 이미 `API` 라는 이름을 다른 뜻(예: 주소 문자열)으로 쓰던 플러그인은 이제 그 값을 계약 판으로 읽어 「계약 판 … 을 받지 않는다」로 꺼진다. 그 변수 이름을 바꾸면 된다.

등록 중에 오류가 나거나 `sys.exit` 를 부른 플러그인은 그것만 꺼지고 관제소는 뜬다. 사유는 설정 화면 맨 위의 「켤 때 빠진 것」 카드와
알림함, 관제소 로그에 남는다.

```bash
journalctl --user -u console | grep -e '플러그인 꺼짐' -e '\[plugin\]'
```

실패한 플러그인은 `플러그인 꺼짐: <이름> — <사유>` 한 줄로 찍힌다.

**켜지다가 멈춘 플러그인.** 등록이 20초 안에 안 끝나면 관제소는 그 이름을 한 번 적어 두고 종료 코드 75 로 끝난다. systemd 가 다시 띄우면
그 플러그인을 건너뛰고 뜬다. 로그에는 `[plugin] <이름> 이 20초 안에 등록을 못 끝냈다` 가 남는다.
디버거로 `register` 안에 중단점을 걸고 20초를 넘겨도 멈춤으로 친다. 그때는 아래처럼 「다시 켜기」를 누른다.

적어 둔 기록은 그 플러그인의 `.py` 파일이 바뀔 때만 저절로 풀린다. 네트워크, 자료 파일, 느린 디스크처럼 다른 것을 고쳤으면 「켤 때 빠진 것」
카드에서 「다시 켜기」를 누른다. 어느 쪽이든 관제소를 다시 띄울 때 실린다(`systemctl --user restart console`).

**플러그인 때문에 관제소가 아예 안 뜰 때.** 프로세스를 통째로 죽이는 플러그인은 관제소가 막지 못한다. 환경변수 `WATCHDOG_PLUGINS` 를 빈 값으로
주면 `site.toml` 의 목록과 상관없이 플러그인 없이 뜬다.

```bash
systemctl --user set-environment WATCHDOG_PLUGINS=
systemctl --user restart console
```

뜬 뒤에는 `[plugins] enabled` 에서 탈 난 이름을 빼고 `systemctl --user unset-environment WATCHDOG_PLUGINS` 로 빈 값을 걷은 다음 다시 띄운다.
순서대로 따라 하는 글은 [`connect.md`](connect.md) 「관제소가 안 뜰 때」에 있다.

### 구동기 플러그인

세션을 실제로 돌리는 둘째 프로그램(`api`)은 플러그인이 넣는다(이슈 #20632). 계약은 `driver.py` 머리말과
[`components.md`](components.md) 「`driver.py`」 절에 있다. 관제소와 함께 오는 플러그인 가운데 구동기를 넣는 것은 `apirun` 하나이고
기본은 꺼짐이다(아래 「`apirun` 켜기」).
등록 자리는 하나다.

```python
reg.driver(obj)      # obj.NAME 은 "api"
```

`reg.driver` 는 위 「약속(API 1)」 표의 약속이 아니다. 관제소가 바뀌면 함께 바뀔 수 있다. 이름이 틀리거나 메서드가 빠졌거나 다른
플러그인이 이미 같은 이름을 넣었으면 그 플러그인만 꺼진다.

플러그인 폴더에 두는 표식 파일은 다섯이다. `FAR_SITE` 말고는 내용이 없어도 된다.

| 파일 | 뜻 | 없으면 |
|---|---|---|
| `DRIVER` | 구동기를 넣는 플러그인이다 | `reg.driver` 를 부르면 그 플러그인을 끈다 |
| `FAR_READ` | 작업자 PC 의 창구가 물을 읽기를 낸다(`reg.far_read(동사, 함수)`, 이슈 #20676). 관제소와 함께 바뀌고 약속이 아니다 | `reg.far_read` 를 부르면 그 플러그인을 끈다 |
| `FAR_DO` | 관제소 PC 가 작업자 PC 에 시킨 일의 몸통을 낸다(`reg.far_do(이름, 함수)`, 이슈 #20676). `FAR_READ` 처럼 약속이 아니다 | `reg.far_do` 를 부르면 그 플러그인을 끈다 |
| `FAR_SITE` | 작업자 PC 에 함께 보낼 제 설정 칸의 이름을 한 줄에 하나씩 적는다. 비밀값과 관제소 PC 의 자리는 적지 않는다(이슈 #20676) | `[plugins.<이름>]` 의 값은 하나도 안 간다 |
| `OFF_BY_DEFAULT` | 켤 목록을 안 적은 관제소에서 켜지 않는다. `[plugins] enabled` 에 적거나 `[plugins.<이름>] enabled = true` 로 켠다 | 찾으면 켠다 |

`DRIVER` 표식이 따로 있는 까닭은 콘솔 밖 때문이다. 세션을 띄우고 읽는 일은 머지 워커와 배치, CLI 도 하는데, 그 프로세스들이
플러그인을 모두 실행해서는 안 된다. 그래서 `driver.others()` 가 처음 불릴 때 `plugin_registry.load_drivers` 가 켠 플러그인 가운데
표식이 든 것만 싣는다. 표식 없이 등록을 받으면 콘솔에서만 있고 콘솔 밖에서는 없는 구동기가 되므로 거절한다. 콘솔처럼
`load_all` 이 이미 돈 프로세스에서는 다시 싣지 않는다.

켜도 저절로 쓰이지 않는다. 설정 「쓸 구동기」(`driver.on`)의 공장값은 Claude 만이다. API 에 맡긴 일인데 플러그인이 꺼졌거나
실리지 못했으면 발사를 거절하고 사유를 돌려주며, Claude 로 넘기지 않는다.

### `apirun` 켜기

`plugins/apirun` 은 OpenAI 꼴의 추론 서버에 붙는 OpenCode 를 bubblewrap 상자에 넣어 세션으로 돌린다(이슈 #20637). 상자가 무엇에
닿고 무엇에 못 닿는지, 세션이 언제 내려가고 지워지는지는 [`components.md`](components.md) 「`plugins/apirun/`」 절에 있다. 리눅스에서만
되고 `bwrap`(bubblewrap 꾸러미)과 `/usr/bin/python3` 가 있어야 한다.

1. 추론 서버의 키를 파일 하나에 적고 권한을 600 으로 둔다. 키를 안 받는 서버면 이 걸음을 건너뛰고 `key_file` 칸을 적지 않는다.
2. 사이트 설정에 플러그인을 켜고 곳(추론 서버)을 한 절씩 적는다.

       [plugins.apirun]
       enabled = true

       [plugins.apirun.places.lab]                   # lab 은 곳 이름이다(소문자, 숫자, -, _)
       base_url = "https://<서버>/v1"                # 끝에 /chat/completions 를 붙이면 부를 수 있는 앞부분
       models = ["<모델 이름>"]
       key_file = "~/.watchdog/apirun-lab-key"
       context = 200000                             # 모델의 문맥 창(토큰 수)
       # price = { in = 1.0, out = 4.0, cached = 0.1 }  # 100만 토큰당 달러(예시 값). 서버가 청구액을 안 줄 때만 쓴다. 0 은 무료라는 뜻이다
       # efforts = ["low", "high"]                  # 이 곳의 모델이 받는 effort. 안 적으면 effort 를 싣지 않는다 — 쓰려면 목록을 적는다
       # model_efforts = { "<모델 이름>" = ["low"] }  # 모델마다 다를 때만. 빈 목록은 effort 를 안 받는 모델이다
       # extra = {}                                 # 요청마다 덧붙일 값

   세션의 모델 이름은 `<곳>/<모델>` 이다. 잘못 적은 곳은 목록에서 빠지지 않고 꺼진 채 까닭을 말한다.
   켠 뒤에는 모델 이름이 발사 설정·새 대화·새 이슈 등 세션을 띄우는 칸의 목록에 서고, 그 모델이 안 받는 effort 는 흐려진다.
3. 콘솔을 다시 띄운다.
4. OpenCode 를 받는다. 관제소 디렉터리에서 `plugins/apirun/bin/apirun-opencode install` 을 친다. npm 등록부에서 이 머신에 맞는 판을
   받아 sha512 를 맞춰 보고, 상자 안에서 실물 점검(`plugins/apirun/probe.py`)이 모두 통과해야 쓰는 판을 바꾼다. 점검이 지면 받은
   판은 남고 쓰는 판은 그대로다. `--version` 으로 판을 고를 수 있고 `status` 가 지금 쓰는 판을 보여 준다. 처음 받은 뒤의 새 판은 밤의
   배치 「OpenCode 새 판 받기」가 따라간다([`components.md`](components.md) 「OpenCode 새 판 따라가기」).
5. 설정 화면의 「쓸 구동기」에서 「API 만」이나 「둘 다」를 고른다. 이미 뜬 세션은 바뀌지 않는다. 이슈 분류와 이슈 요약도 세션과 같은 규칙으로 간다.
   「API 만」이면 상자를 띄우지 않고 추론 서버를 바로 부르고, 그 금액은 「짧은 호출」로 모인다. 설정에 적힌 요약과 분류의 모델이 그 곳에 없으면 첫 곳의
   첫 모델을 쓴다. 「둘 다」면 Claude 세션이 `bin/side-run` 으로 일 하나를 API 모델에 맡길 수 있다([`components.md`](components.md) 「`siderun.py`」).

세션은 팀 규칙과 관제소 스킬, 붙은 이슈를 받고, 이슈 하나를 결정 카드와 이어달리기, 리포트까지 거쳐 스스로 닫는다. Claude 세션과 다른 것은
다음과 같다.

- 머지 등록과 push 를 못 한다. 결과를 읽어 본 사람이 상자 밖에서 한다.
- 새 이슈는 등록만 한다. 띄우는 것은 사람이다.
- 독립 확인자를 스스로 띄우지 못한다. 세션이 청하면 카드가 서고, 사람이 발사문을 읽고 누르면 관제소가 Claude 확인자를 띄운다. 안 누르거나 Claude 를 껐으면
  리포트에 「독립 확인 없음」이 뜬다. 브라우저도 없다.
- 다음 세션에는 커밋한 것과 인계문만 건너간다.
- 맥락의 크기는 곳에 적은 `context` 로 잰다. 안 적으면 「컨텍스트 상한」을 넘어도 세션에 알리지 않는다. 64,000 보다 작게
  적은 곳은 이슈 분류와 요약 같은 짧은 호출만 맡는다.

팀원 요청의 답 초안은 설정 「답 초안 세션 모델」에서 API 모델을 고르면 API 가 쓴다. 팀원이 보낸 글과 첨부, 저장소의 코드가 그 서버로 간다.
「하위 일꾼 모델」을 따로 골라도 초안에는 쓰지 않아 다른 서버로는 가지 않는다. 져도
Claude 로 넘기지 않는다. 「여기서 묻기」는 Claude 만 한다. 「API 만」인 관제소에서는 까닭을 말하고 거절한다.

기본 서버와 모델, 쉬는 시간, 세션 수, 하루 금액, 옛 판 알림 날수, 끝난 상자를 두는 날과 합계 상한은 설정 화면의 카드 「API 모델」에서 정한다. 서버가 지금 답하는지도 거기서 본다.

관제소가 API 모델에 쓴 돈은 계정 화면의 「API 모델」 카드와 자세히 화면 `/infra/api` 에서 본다([`console-screens.md`](console-screens.md)
「`/infra/api` API 모델」). 계정 화면이 메뉴에 없는 관제소(「API 만」, 개인 플러그인 없음)에서는 `/infra/api` 가 그 메뉴 자리를 받는다. 메뉴의
자리는 콘솔이 뜰 때 정하므로, 「쓸 구동기」를 바꿔 계정 화면이 서고 안 서는 것이 달라지면 콘솔을 다시 띄운다.

세션이 한 일은 원래 저장소의 `api/<세션 id 앞 8자>/<브랜치>` 에 있다. 그 브랜치에 직접 커밋하면 관제소는 덮지 않고, 상자의 새 커밋은
상자에만 남는다. 대화 기록에 까닭과 푸는 법이 한 줄 선다. 세션은 10분(설정 「쉬는 세션을 내리는 때」) 쉬면 내려간다. 모델이 뒤로 보낸 명령은 2시간까지 기다리지만
`cmd &` 와 `nohup` 은 기다리지 않으며, 끝낸 명령은 대화 기록에 남는다. 끝난 상자는 설정 「끝난 상자를 두는 날」(`api.box_days`, 공장값 1일)이 지나거나 끝난 상자를 모두 더한 크기가 「끝난 상자를 모두 더한
상한」(`api.box_gb`, 공장값 20GB)을 넘으면 치우지만, 가져오지 못한 일이 든 상자는 지우지 않는다. 그
까닭은 화면이 아니라 세션 파일(`WATCHDOG_HOME` 아래 `apirun/sessions/`)의 `kept` 에 있다.

끄려면 「쓸 구동기」를 「Claude 만」으로 되돌리고, 플러그인까지 빼려면 `enabled = true` 줄을 지운 뒤 콘솔을 다시 띄운다. 상태와 받은
OpenCode 는 `WATCHDOG_HOME` 아래 `apirun/` 에 남는다. 상자 안에서 글이 적힌 이슈는 설정을 되돌린 뒤 저절로 뜨지 않는다
([`components.md`](components.md) 「`driver:api` 표식」).

## 세션 쪽 플러그인 `watchdog`

관제소가 띄운 세션이 결과를 리포트로 남기고, 다음 세션에 일을 넘기고, 관제소 이슈와 이어지게 하는 Claude Code 플러그인이다.
`bin/install` 7단계가 배포 사본의 `claude-plugin/` 을 디렉터리 마켓 `watchdog` 로 등록하고, `watchdog@watchdog` 를 사용자 범위로
설치한다. 새로 여는 세션부터 실린다.

### 스킬과 에이전트

| 이름 | 종류 | 하는 일 |
|---|---|---|
| `watchdog:session-report` | 스킬 | 작업을 마치거나 사람 결정이 필요해 멈출 때, 요청 항목별 증거가 붙은 변경 리포트를 만들어 관제소 이슈에 붙인다 |
| `watchdog:handoff` | 스킬 | 다음 세션에 이어 갈 일을 인계 문서로 남기고, 인계된 일을 다시 집는다 |
| `watchdog:independent-checker` | 에이전트 | 끝난 일을 그 일을 한 세션의 판정이나 증거를 보지 않고 사용자처럼 다시 확인한다. `watchdog proof prompt <증거 자리>` 가 찍는 글로 띄운다 |
| `watchdog:recipient-checker` | 에이전트 | 요건의 받는 사람이 되어, 이 판 계획과 이미 있는 결과물(매뉴얼, 데모 대본과 캡처)을 받으면 무엇을 물을지를 기능·문서·납품물로 갈라 낸다. 일한 세션의 판정과 증거는 받지 않고, 도구는 읽기·찾기·쓰기뿐이다(Bash 없음). `req-check prepare <이슈> --out <새 폴더> --plan <계획 파일> …` 가 찍는 글로 띄우고, 결과는 `req-check record` 로 남긴다 |
| `watchdog:code-reviewer` | 에이전트 | T3 작업을 머지 큐에 올리기 직전에 한 번, 대화 맥락 없이 브랜치 전체를 계획과 코드 규칙에 대어 본다. 고친 뒤의 상태에서 같은 행동이 어떻게 떨어지는지까지 짚는다. T1·T2 는 부르지 않는다(팀 규칙 「작업 규모」) |

세션 안에서 쓰는 명령도 같이 실린다. `handoff-relay`(인계 뒤 새 세션을 띄우는 이어달리기, 조수는 `--ledger <이슈>`), `ctx`(지금 세션의 컨텍스트 사용량),
`watchdog`(관제소 명령으로 넘기는 심)이다.

### 훅

| 시점 | 하는 일 |
|---|---|
| 세션 시작 | 이 세션이 붙은 관제소 이슈를 맥락에 넣는다. 이슈에 붙지 않은 세션에는 아무것도 넣지 않는다 |
| 세션 시작, 작업 자리 바뀜 | 세션이 지금 있는 폴더를 관제소에 적는다. 관제소는 이것으로 코드 코멘트를 받을 세션을 찾는다 |
| 도구 호출 뒤, 프롬프트 입력, 멈춤 | 관제소 코드 뷰어에서 이 세션에 보낸 코드 코멘트를 집어 맥락에 붙인다. 온 것이 없으면 바로 끝난다. 멈춘 세션은 코멘트가 오면 깨어난다 |
| Bash 실행 전 | 머지 큐를 거치지 않고 `git worktree remove` 로 워크트리를 지우려 하면 막는다. 큐를 타면 머지 뒤 백업이 남는다 |
| 세션 시작(새 세션·`/clear`·압축 뒤)과 subagent 시작 | 관제소 팀 규칙 한 겹(`rules/team-rules.md`)을 맥락에 넣는다. subagent 에는 짧은 판(`rules/team-rules-subagent.md`, 이슈 #20340 — 이슈 흐름은 controller 몫이라 뺐다)을 싣는다. 첫 줄이 「관제소 팀 규칙(플러그인 <판>)」(짧은 판은 「…, subagent 짧은 판)」)이라 실렸는지 대화 기록에서 보인다. 끄려면 환경변수 `WATCHDOG_TEAM_RULES=off` |
| subagent 띄우기 전(Agent 도구) | 모델이나 effort 를 적지 않고 띄운 subagent 에 설정 화면 「subagent 모델」 카드의 역할별 값(모델 기본 sonnet, 머지 리뷰·독립 확인은 opus)을 채운다. effort 는 그 칸을 정했을 때만 채운다. 둘은 따로 보며 호출에 적은 값과 표에 없는 종류(Explore·fork 등)는 그대로 둔다. 권한 모드 auto 에서는 채우지 않고 인자를 적어 다시 부르라고 되돌린다 — 훅 없이도 그 값으로 돌 호출(정의가 같은 값을 박은 역할, 전역 기본 `CLAUDE_CODE_SUBAGENT_MODEL` 이 같은 general-purpose)은 그대로 보낸다. 채운 기록은 관제소 홈의 `subagent-model-fills.jsonl`. 끄려면 환경변수 `WATCHDOG_SUBAGENT_MODEL=off`. 설계는 `specs/2026-12-12-subagent-models.md` |
| 멈춤 | 이슈에 붙은 백그라운드 세션이 대화 글로만 물었으면(보기 나열, 「~할까요?」, 「정해 주세요」) 한 번 되돌려 결정 카드로 올리게 한다. 이번 턴에 올린 결정이 있으면 그냥 지나간다. 끄려면 환경변수 `WATCHDOG_ASK_CARD=off` |
| 멈춤 | 이슈에 붙은 백그라운드 세션이 받은 사람 말 가운데 어떻게 했는지 안 남긴 것이 있으면 그 말을 보이며 한 번 되돌린다. 끄려면 설정 화면의 「시킨 말 처리 확인」 |

훅은 관제소를 찾지 못하면 조용히 끝난다. 관제소가 없는 머신에서 이 플러그인이 세션을 막지 않는다.
팀 규칙 훅만은 관제소가 없어도 규칙을 낸다 — 규칙 글이 플러그인 안에 있다.

### 갱신

갱신은 관제소 갱신과 같다. 클론에서 `git pull` 뒤 `bin/install` 을 다시 돌린다. 팀에 든 설치(팀 갈래)는 `git pull` 이 먹지 않으므로 `bin/install --update` 만 친다 — 클론을 팀 버전으로 옮기는 일까지 한다. 플러그인 버전은 발행할 때 정해진다.
플러그인 내용이 지난 발행과 같으면 버전도 그대로고, 바뀌었으면 `0.<발행 날짜>.<원본 커밋 수>` 로 새 버전이 붙는다. install 은
발행본의 버전을 그대로 쓰고 다시 찍지 않는다. 그래서 `claude plugin list` 에 보이는 버전이 발행 버전과 같다. 플러그인은
배포 사본 자리에서 그대로 실려 버전이 아무것도 고정하지 않는다. 판은 클론의 체크아웃이 정한다 — `git pull && bin/install`(팀 갈래는 `bin/install --update`)
뒤 새 세션부터 새 판이고, 이미 떠 있는 세션의 훅도 그 순간부터 새 스크립트를 부른다. 옛 판으로 돌아가려면
`git checkout r<n>` 뒤 `bin/install`. 버전은 `claude plugin list` 에 보이는 표시일 뿐이다.

지금 깔린 판은 다음으로 본다.

```bash
claude plugin list
```

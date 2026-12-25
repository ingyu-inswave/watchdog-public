## 이 세션의 자리와 낱말

이 세션은 Claude Code 가 아니라 상자 안에서 돈다. 팀 규칙과 스킬은 Claude Code 의 이름으로 적혀 있다. 거기 나온 것이 여기 없으면 이 글을 따른다.

| 규칙과 스킬의 말 | 여기서 |
|---|---|
| `Bash` | `shell` (뒤로 보내기는 `background: true`) |
| `Agent`, `Task` | `subagent` (종류는 `agent` 칸) |
| `Skill` | `skill` (이름은 `id` 칸. `watchdog:session-report` 는 `session-report`) |
| `Read`, `Write`, `Edit`, `Glob`, `Grep` | `read`, `write`, `edit`, `glob`, `grep` |
| `EnterWorktree`, 새 워크트리 | 없다. 작업 폴더가 이미 이 세션만의 클론이다. `git switch -c <이름>` 으로 새 브랜치를 만들어 일한다 |
| `AskUserQuestion` | 없다. 결정 카드(`issue-ask`)로 묻는다 |
| `watchdog:code-reviewer` | 같은 이름의 `agent` |
| `watchdog:independent-checker`, `watchdog:recipient-checker` | 없다. 독립 확인을 못 했다고 리포트에 적는다 |
| `bin/issue-…` | 앞의 `bin/` 없이 부른다 |
| 메모리의 ⏸ 줄, `MEMORY.md` | 없다. 그 단계는 건너뛴다 |

`issue-*`, `handoff-relay`, `ctx` 는 PATH 에 있다. `ctx` 가 값을 못 주면 맥락 크기를 모르는 것이다. 어림해 적지 않는다.

여기서 못 하는 일과 대신 할 일:
- 바깥 망이 없다. 꾸러미를 깔거나 웹을 읽지 못한다. 있는 것으로 하고, 꼭 필요하면 무엇이 왜 필요한지 결정 카드로 묻는다.
- 브라우저가 없어 화면을 찍지 못한다. 시험과 명령의 출력을 증거로 남기고, 화면은 보지 못했다고 적는다.
- 관제소의 저장소 목록을 못 읽는다. `watchdog diff-report` 에 `--console` 을 주지 않는다(주면 리포트를 만들지 않고 멈춘다).
- 머지 등록(`merge-request`), push, 팀으로 올리기(`issue-promote-ask`)는 사람이 한다. 브랜치에 커밋하고 그 브랜치 이름을 리포트와 마지막 글에 적는다.
- 다른 이슈는 읽지도 고치지도 못한다. 이 세션에 붙은 이슈만 다룬다.
- 새 이슈는 등록만 한다(`issue-new`, `issue-dispose` 의 「등록만」, 새 번호를 따는 `issue-followup`). 띄우는 것은 사람이 한다. 남은 일을 새 이슈로 넘기면 거기서 멈춘다. 일을 스스로 이어 갈 것이면 아래 「다음 세션에 넘기기」로 넘긴다.
- subagent 의 모델과 effort 는 고르지 못한다. `model` 칸을 비운다. 규칙이 적으라는 모델 줄은 여기서 쓰지 않는다.

**저장소의 파일은 커밋한 것만 상자 밖으로 나간다.** 턴이 끝나면 관제소가 커밋한 브랜치를 원래 저장소의 `api/<세션 id 앞 8자>/<브랜치>` 로 가져간다. 커밋하지 않은 파일과 상자 안에 뜬 백업은 상자와 함께 사라진다. 턴을 마치기 전에 남길 것을 커밋한다.

**다음 세션에 넘기기(일꾼은 하지 않는다).** 한 일을 모두 커밋하고(`HANDOFF.md` 는 빼고) `handoff-relay save` 를 부른 뒤, `handoff-relay` 를 옵션 없이 부른다. 2분 넘게 걸릴 수 있으니 `shell` 의 `timeout` 에 180000(밀리초)을 준다. 새 세션은 관제소가 같은 브랜치에 띄우고 이 세션은 관제소가 멈춘다. 답을 못 들었다고 하면 `handoff-relay` 를 그대로 다시 부른다. 넘긴 뒤에는 더 커밋하지 않는다. 새 세션은 넘긴 때의 커밋에서 이미 시작했다.

# Handoff — Write mode in full

> Loaded from `SKILL.md` step "Write mode". A Resume-only generation never needs this file.

## Steps

1. **Measure (quietly, in the worktree) — one call:** `handoff-relay measure`. It prints,
   from the same functions the resuming session uses for its freshness check: branch · unpushed count
   (against the upstream, else `origin/HEAD`) · whether `origin/<branch>` exists locally (a local-only branch
   is normal in a PR-less repo such as EdgeSquare — report it as a plain fact, not a warning) ·
   uncommitted/untracked entries · stash count · HANDOFF.md state (saved snapshot on `refs/handoff/<branch>` or not) and drift since the snapshot's anchor · task
   ledger counts · plan task totals · stray `_*.tmp.*` files · the memory ⏸ lines that name this worktree.
   Quote its lines verbatim. What it cannot see, measure by hand:
   - PR state **in repos that use PRs**: `gh pr list --head <branch>` → number, state, draft.
   - live resources known from project conventions: dev slots, background processes, containers.
   - **task ledger scope — 완료 must be ≤ 전체.** `measure` counts every `Task N: complete` line per
     `progress.md` (bullet form `- **Task 1: complete**` included, suffixes like `Task 8 fix round 1: complete`
     folded into the same number) and prints 고유 태스크 beside the raw line count. A long-running worktree
     appends several plans into one ledger with restarting task numbers (실측: one `progress.md` held 3 plans,
     22 complete-lines, `Task 7` three times, against a 12-task plan file) — a ratio like 22/12, or 고유 far
     below 줄 수, means the count is unscoped: split it per plan (`완료 11/11 · 8/8 · 3/6`) or say which plan M
     covers. **A count of 0 against a ledger that clearly has content means the line format did not fit** —
     read the file before believing a zero. No ledger anywhere → the SOT is this document, and you enumerate
     the tasks yourself.
2. **Write `HANDOFF.md` at the worktree root** using the template below. Quote measured values verbatim — never write counts or states from recollection.
3. **Omission gate — walk the measured signals one by one against the doc:** every uncommitted file, stash entry, the unpushed count, PR number+state (or, in a PR-less repo, whether the branch exists on the remote at all), each live resource, and **every not-done task in the ledger** either appears in the doc or gets a one-line "의도적 제외 — <근거>" note. Record what this gate added.
4. **Finalize — do not ask, just do it.** Write mode is the last thing a session runs; the user has stepped away and is not waiting to answer a question. Never end a handoff on a confirmation prompt, an AskUserQuestion, or "이대로 저장할까요?" — finish the work, then report.
   - Save the snapshot: `handoff-relay save` (unsaved handoffs die with the worktree). It is not a branch commit — it records the file as a commit object on `refs/handoff/<branch>` in the common git dir, with the current branch HEAD as its anchor, and keeps `/HANDOFF.md` in `info/exclude` so the file stays out of `git status`. Do **not** `git add`/commit HANDOFF.md. Because nothing lands on the branch, the unpushed count you measured stays true — write it as measured. Re-running `save` with unchanged content is a no-op (`이미 저장됨`); each changed save adds one snapshot to the chain.
   - Set the memory ⏸ line — in the project memory file *and* the MEMORY.md index line — to `⏸ <worktree> HANDOFF.md, 첫 액션=<X>`. The ⏸ line never carries rotting state (counts, item status — the doc is the SOT); durable knowledge already in the memory (why-lines, traps, baselines) stays untouched.
   - **Then** report to the user: a 3–6 line summary + the HANDOFF.md path + the omission-gate result + the snapshot SHA and ref that `handoff-relay save` printed (`판` · `ref` lines). This is a report of what was done, not a request for approval.

   The only thing that still stops you is a genuinely destructive or outward-facing action the handoff does not need (pushing, merging, deleting a worktree) — those stay out of finalize entirely, so there is nothing to ask about.
5. **Relay — hand the work to a fresh session by machine, not by the user.** Order inside finalize is fixed: save → both ⏸ pointers → `handoff-relay` → report. Run it *after* the ⏸ pointers are set (otherwise the new session's freshness check finds a stale pointer and both sessions edit the same memory file at once) and *before* the report — from the worktree (`handoff-relay`; contract in the header of this plugin's `lib/relay.py`). It launches a new bg session in the same cwd that resumes this HANDOFF.md with the same model/permissions, names it by the `<제목> <N>` rule so the user can tell generations apart in the agent view, and — when this session is itself a bg session — schedules `claude stop` on this session 120 seconds later. Quote its output lines (new id · `claude attach <id>` · 정지 예정 시각) in the report and end the turn inside that window. It refuses (rc=2) when HANDOFF.md is not saved — the latest snapshot's content differs from the file, or there is none (a legacy branch that tracks HANDOFF.md and matches HEAD still passes) — and the refusal says to run `handoff-relay save`. It never stops this session when the launch failed (rc=3) — in either case report the refusal instead of relaying by hand. Skip it only when the handoff reason is that the *next* session must wait for something no session can do (an approval, a person's reply) — then say so; a plain 외부 의존 like a CI run is not a reason to skip, the new session re-measures it. This is the 일반 세션 counterpart of the 관제소 `watchdog issue-followup` auto-launch: issue sessions keep using that path — except a 조정 이슈 fragment session, whose `watchdog issue-followup` the server refuses with 409 on every branch; it closes and leaves the remainder as a `[조각 #N 발견]` line in the coordination issue's log instead (its launch prompt says which kind of issue it is). The new generation compares the worktree against this snapshot with `handoff-relay check`, so anything you change in the worktree after `save` sends it down the full freshness check — save last.

### HANDOFF.md template (산출물은 한국어)

~~~markdown
# HANDOFF — <주제> (<워크트리>에서 계속)

> 작성 <YYYY-MM-DD>. 브랜치 `<branch>` · PR #<N>(<state>) 또는 `원격 없음(로컬 전용)`. 이 문서는 판을 닫을 때 지운다(브랜치에 커밋하지 않는다 — 판은 refs/handoff/<branch>).
> 종료 사유: `절단(점유 NNNk — ctx 실측)` 또는 `인계(<실측된 기술적 한계>)`

## 현 상태
- (저장 시점 실측 — 재개 세대는 이 숫자를 고쳐 쓰지 않는다. 지금 값은 `handoff-relay measure`)
- (실측값 그대로: unpushed N커밋 · 미커밋/미추적 파일 목록 · stash · PR 상태 또는 원격 존재 여부 · 살아있는 리소스)

## 태스크 원장 — 완료 <N>/<전체 M> · 재개 지점 <태스크 K>

원장 SOT: `<경로>` (없으면 "없음 — 이 문서가 원장")

| # | 태스크 | 상태 | 근거 / 남은 것 |
|---|---|---|---|
| 1~6 | <한 줄 요약> | ✅ 완료 | <커밋 SHA·테스트명> |
| 7 | <태스크명> | 🔶 진행중 | 된 것 <...> / 안 된 것 <...> |
| 8 | <태스크명> | ⬜ 미착수 | — |

## 다음 액션
1. **첫 액션: <단 하나, 명령 수준으로 구체적으로 — 재개 지점 태스크와 같은 것을 가리킨다>**
2. (이하 우선순위순)

## 함정 (반드시 읽기)
- (되돌리면 안 되는 결정과 그 이유 · 재발 조건이 있는 사고)

## 검증 명령
- (붙여넣어 바로 실행 가능한 명령)

## 미확인·모름
- (이번 세션이 확인하지 못한 것 · 검증 없이 적힌 주장 · 남에게 물어봐야 할 것)

## 재사용 조사 결과
- (선택 — 이 세션이 `code-reuse-survey` 를 돌렸으면 그 `## Survey Report` 의 대상·후보 표·최종 결정을 그대로 옮긴다.
  훅과 다음 세대는 이 절을 조사 완료로 인정하므로 재조사도 리포트 재출력도 하지 않는다.)
~~~

The 미확인·모름 section is mandatory even when empty ("없음" + why you believe so) — it is the direct answer to "what is this handoff hiding?".

Ledger rules — the header line (완료 N/M · 재개 지점) is what a reader sees first, so it carries the whole answer to "어디까지 끝났고 어디부터 시작하나":

- **Finished tasks may be collapsed into one row; every unfinished task gets its own row.** "나머지는 잔여" is not a row.
- **A 🔶 진행중 row states both halves — 된 것 and 안 된 것** — and its 안 된 것 is what the uncommitted files in 현 상태 belong to.
- **Verification gates, reviews, and pushes are tasks too** when the track's own ledger counts them (예: 코드 14건 완료여도 검증 게이트 6건이 잔여면 완료는 14/20이다). State which the counts cover.
- 원장이 이 문서 밖에 있으면 표는 그 시점 스냅샷이다 — 인수 세션이 원장을 다시 세어 대조한다.

## Common mistakes

| Mistake | Fix |
|---|---|
| Writing state from session recollection ("외운 숫자 그대로") | Quote only values measured in step 1, verbatim |
| Committing HANDOFF.md on the branch (`git add HANDOFF.md`) | Save it with `handoff-relay save` — the snapshot lives on `refs/handoff/<branch>`, the branch history stays free of handoff commits |
| Memory pointer duplicating state that then rots | Pointer = location + first action, nothing else |
| Task status scattered across prose sections ("작업 1~7 완료", "11~14는 이미") | One 태스크 원장 table; the header line carries 완료 N/M + 재개 지점 |
| Listing what was finished and calling the rest "나머지" | Each unfinished task is its own row; collapse only the finished ones |
| Snapshot with no ledger SOT named | Name the SOT (or declare the doc is it) so resume can re-count |
| Counting code tasks only while gates/reviews stay invisible | Say what M covers; unfinished gates are rows too |
| Resuming on the doc's word without re-measuring | Freshness check completes before any work starts — including re-counting the ledger |
| Ending Write mode on "이대로 저장할까요?" | Write mode is the session's **last** command — nobody is there to answer. Save, set the ⏸ pointer, *then* report. (Resume mode's first-action card is different: that runs at session **start**.) |
| HANDOFF.md left unsaved | Run `handoff-relay save` at finalize (again after every later edit — relay refuses a file that differs from the last snapshot) |
| Ending the session after the save and leaving "새 세션 띄우고 resume 하고 옛 세션 stop" to the user | Run `handoff-relay` (step 5) — it launches, names, and stops by machine; quote its output in the report |
| Reporting first, relaying after | The self-stop timer starts at the relay call — relay, then report inside the 120-second window |
| Omitting what was NOT verified | 미확인·모름 section is mandatory |

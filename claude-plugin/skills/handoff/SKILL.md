---
name: handoff
description: Use when pausing work that will continue in a later session — the user says 인계/핸드오프/"오늘 여기까지"/세션 넘기기, context is nearly full mid-task, work is being parked in a worktree, the session cannot close its agreed 합격선 and the reason is a measured technical limit (context exhausted / external dependency / missing access), or the session CAN continue but its context occupancy has grown enough that re-processing the same context every turn costs more than relaying to a fresh session (절단 — cut and relay, not incompletion) — and when picking parked work back up: the user says 이어하기/이어서/재개/resume, or a session starts inside a worktree that contains HANDOFF.md. Same-session recall after an interruption is not this skill — just recap inline.
---

# Handoff — cross-session pause and resume

## Overview

Long tasks span sessions, and handoffs fail four ways: the writing session omits what it knows, the task ledger stays in the writer's head so "몇 개 중 몇 개 끝났고 어디부터"가 산문에 흩어지고, the handoff hides in memory where the user never sees it, and the resuming session trusts stale claims. Core principle: **every factual claim in a handoff is machine-measured or explicitly marked unverified — and both ends of the handoff are shown to the user.**

## When handing off is the right call

The global 작업 경계 rule leaves a session exactly three endings: **완료, 절단, or 인계**. There is no
deferral — work inside the 판 gets done, not postponed, and a ticket is only filed when the user
confirms one. So a handoff is not a convenient exit. It is the *only* exit when the 판 was not
closed in this session, which means its reason has to survive scrutiny.

**절단 (cut and relay)** — the session *could* keep going, but context occupancy has grown to where
every turn re-processes the same huge context, so continuing here costs more than relaying to a
fresh session. This is not incompletion; the reason is cost, not capability. Do NOT shrink the work
to fit the occupancy — cut the session to protect the work. Never fold 절단 into the 인계 criteria
below: they are separate exits, and judging a cut by "is this a measured technical limit?" always
answers "no, so keep going", which is exactly the runaway-context failure 절단 exists to stop.
Quote the occupancy (`ctx`) when cutting, as a fact — not as a
threshold to pass.

**절단도 비용 계산이다 — 두 경우는 자르지 말고 완주한다**. A handoff is
not free: the resume freshness-check plus writing the handoff doc re-processes a large share of
the session's context, and break-even against staying is
about **50 API calls**. So occupancy alone does not decide it:

- **라운드가 도는 중이면 자르지 않는다.** An implementation/review/fix round in flight is the most
  expensive place to cut — the resuming session rebuilds that round's context from nothing. Cut at
  a round boundary (a task closed in the ledger), not inside one.
- **남은 일이 손익분기보다 적으면 완주한다.** Count it from the ledger, don't estimate. Two tasks
  left is almost always cheaper finished here. 완주 means finishing the 판 at full strength —
  it is NOT 마무리 모드, and it is not a licence to shrink the work.

`context-budget-guard` holds its own nudge in both cases — but only when it can *identify and read*
the ledger. A cut notice that fired means one of four things: neither exception applied, the ledger
was missing or stale, **its line format was not recognized**, or the plan could not be identified
(no plan reference on line 1, two live plans in one repo, or task numbers restarting because several
plans share one ledger). So a fired notice is not proof that you should cut. If you believe the
ledger is right and the notice still fired, say which exception you are invoking and keep going;
the hook is advisory. An exception needs the ledger count — "only one edit left" estimated
without a ledger is not one. **Past twice the cut line, 600K at most (the hook's ceiling),
neither exception holds any more** — so with a cut line of 600K or higher there is no exception at all.
The cut line is this session's own limit (`cut_line` in `ctx --json`): the console sets it at launch
from the 컨텍스트 상한 setting, so it differs between sessions.

**A session that parked or closed and is then talked to again is the runaway path** (#861: 9 of
10 issue sessions that passed 600K grew this way, and every cut notice during the conversation went
unmentioned). When a human resumes a session past the cut line, tell them the occupancy in the
first line and propose relaying before taking new work; continue here only when they say so.

**인계 — accepted reasons, all three measured, never estimated:**

- **Context exhausted** — quote the number: `ctx`. A feeling of
  running low is not a reason. 실측 사례: a session switched to wrap-up mode at 30% used, with 70% left.
- **External dependency** — name what is being waited on (a CI run, someone's reply, an approval window).
- **Missing access** — state what you checked and what it returned (permission denied, host unreachable).
  Check before claiming: 실측 사례에서 "환경이 없어 못 함"이라던 검증이 실제로는 자체 서명 인증서로
  JVM 안에서 가능했다.

**Not reasons:** "클 것 같다" · "환경이 없을 것이다" · "다음 세션이 낫다". These name an *unmeasured*
state, not a limit. Measure first — the measurement usually shrinks the work or dissolves it.

## Mode selection

- Args contain `resume`/이어/재개 → Resume mode. Args mention 인계/작성/write → Write mode.
- No args: fresh session + `HANDOFF.md` present in the current worktree + nothing edited this session → Resume mode; otherwise Write mode.
- Announce the chosen mode in your first line so a wrong guess gets corrected immediately.

## Write mode

**Standing secretary session (관제소 조수, its issue is tagged `조수`): stop, this mode is not for you.** It writes no `HANDOFF.md` — update the ledger with `secretary-ledger`, then run `handoff-relay --ledger <its issue number>`. The console refuses the plain relay.

Read `references/write-mode.md` first — it holds the five steps in full, the HANDOFF.md template, the ledger
rules and the mistakes table. The shape, so you know what you are walking into:

1. **Measure** with one call, `handoff-relay measure`, and quote its lines verbatim (PR state
   and live resources are the only things you still measure by hand).
2. **Write `HANDOFF.md`** at the worktree root from the template — measured values only, never recollection.
3. **Omission gate** — every measured signal and every unfinished task is in the doc or has a one-line
   "의도적 제외 — <근거>".
4. **Finalize without asking** — save the doc as a snapshot with `handoff-relay save` (no branch commit), set both memory ⏸ pointers, then report.
5. **Relay by machine** — `handoff-relay` from the worktree, inside the finalize order save → ⏸ → relay → report.

## Resume mode

1. **Locate:** the launch prompt names a worktree (a `handoff-relay` session opens with "이 세션은 bg 세션 … 에서 이어달리기로 넘어온 N세대 세션이다" and the path) or the user/caller named one → use that worktree's `HANDOFF.md`. Else `HANDOFF.md` in the current worktree → use it. Otherwise scan `git worktree list` roots for HANDOFF.md files and cross-check memory ⏸ pointers; several candidates → user picks via option card.

   **Relay fast path.** When the launch prompt opens with the 이어달리기 header, run `cat <worktree>/HANDOFF.md; handoff-relay check` as one call. If its first line says `어긋남 0`, the saved snapshot still matches the worktree (HANDOFF.md content, HEAD, uncommitted content, stash) — skip steps 2–3 entirely: no `measure`, no ledger recount, no ⏸ comparison, no re-measuring the doc's claims, no doc corrections. Brief in two lines (the doc's `완료 N/M · 재개 지점 …` line and the `check` line), then go to steps 4–5. Verify a factual claim only when a step depends on it, and only that claim; before any hard-to-reverse or outward-facing action, read the current state first. If `check` says `어긋남` or `판정 불가`, do steps 2–3 in full. Sessions not launched by `handoff-relay` always do steps 2–3 in full.

   **Round launched after a merge.** The console names `handoff-relay restore` in the 「이번 회차」 section only when the merge it points at did not close a 판: after an intermediate merge or on an issue with only a 합격선, and on a 판's date wake whose last merge did not close a 판. After a landing that closed a 판 (head 「앞 회차가 판 k 을 머지했다」), or a date wake that follows one, the branch's `refs/handoff/<branch>` holds the closed 판's handoff, so no restore line is given: start the next 판 from the 판 장부 and the handoff in the launch prompt, and do not restore it yourself. When the line is there, the old worktree is usually gone. Run that command as written (`handoff-relay restore <branch> --base <base>`): it creates a new worktree from the base and writes the saved snapshot's HANDOFF.md into it. Then `EnterWorktree(path)` with the printed path — this round starts in the main checkout, so step 4's no-`EnterWorktree` rule does not apply — and do steps 2–3 in full. Never take the fast path here: the restored doc's 현 상태 describes the old branch, not the new worktree. If it prints `인계문 판 없음`, continue from the 판 장부 and the handoff in the launch prompt.

2. **Freshness check — re-measure every factual claim before believing it, with one call:** `handoff-relay measure` prints unpushed count, remote-branch existence (where the repo has no PRs), uncommitted files, stash, drift past the last saved snapshot — commits after its anchor, the branch HEAD at save time (another session may have worked here; a legacy branch that still tracks HANDOFF.md falls back to the commit that last touched it), ledger counts and the memory ⏸ lines — from the same functions the writing session used, so `인계문: N → 실측: M` compares like with like. PR state (in repos that use PRs) is the one thing you still run by hand. The drift check only detects *other sessions*; a doc can be stale with zero drift (e.g. a commit made just before the save changed the counts), so the re-measurements are authoritative either way. If the doc lists live resources, confirm reachability read-only (`curl`, `ss`) — never restart or stop anything here. Claims about external side effects (mail/Discord sends, deployments) are unverifiable from the repo: keep them marked unverified, do not re-execute them. An uncommitted/untracked file the doc neither lists nor excludes is itself a mismatch. **Re-count the task ledger from its SOT** the same way the writing session did (`grep -c` on the ledger file / the spec table's 완료 rows) and compare to the doc's 완료 N/M header — another session may have finished tasks without touching HANDOFF.md. When the doc is itself the ledger, cross-check its 잔여 rows against `git log <anchor>..HEAD` (the anchor `measure` prints). Also compare both memory ⏸ pointers — the project memory file's ⏸ line and the MEMORY.md index line — against the doc. Report each mismatch explicitly: `인계문: 7커밋 앞섬 → 실측: 9`, `인계문: 완료 12/20 → 실측: 14/20`.
3. **Correct, then brief:** the doc is the SOT and wins over memory — fix stale claims inside HANDOFF.md first, and refresh the memory ⏸ line if it rotted (still location + first action only; durable knowledge stays). Save the corrected doc with `handoff-relay save` — a snapshot is not a branch commit, so it does not change the unpushed count. Then brief the user, **opening with the ledger line — `완료 N/M · 재개 지점 <태스크 K> · 그 태스크에서 안 된 것 <...>`** — before the corrected state, the 함정 section restated, and the first action. When a person reads this briefing live, also invoke the `visual-explainer` skill with `project-recap <period since the snapshot's anchor> <HANDOFF.md path>` and put the page link right under the ledger line. Skip it when no person reads it live: a `handoff-relay` generation, a relay or console-launched session, or a console auto-resume round. The doc stays the SOT: the page draws the corrected state, so make it after the corrections above.
4. **Do not redo what the doc carries.** A `## 재사용 조사 결과` (or `## Survey Report`) section in HANDOFF.md is the previous generation's code-reuse survey — read it, do not re-run `code-reuse-survey` and do not re-print the report; the survey hooks honor that section (and the relay prompt says so). Likewise the cwd already *is* the worktree: never call `EnterWorktree` from a relay generation — it creates a second worktree.
5. **First-action card:** AskUserQuestion over the 잔여 tasks (재개 지점 first). Each option label names the task, so the choice is "which remaining task", not "which vague activity". **Exception — a session launched by `handoff-relay`** (its prompt opens with the 이어달리기 header): skip the card and execute the doc's 첫 액션 directly. The previous session is already scheduled to stop, so nobody is there to answer a card; a card would turn the machine relay back into a wait for a person.

## Boundaries

- Same-session recall → recap inline. Cross-session pause/resume → this skill.
- When the 판 closes, remove the worktree file (`rm HANDOFF.md`) — a leftover file makes the next session in this worktree resume the closed 판. The file is untracked (`/HANDOFF.md` in `info/exclude`), so there is no deletion commit; a legacy branch that already tracks HANDOFF.md still needs the deletion commit before merge. The template header states this contract.
- HANDOFF.md is not a do-not-clean signal: the merge queue removes a worktree without checking for it, and the queue's backup copies only non-ignored untracked files, so the excluded file is not in it. Only a hand-typed `git worktree remove` is checked: the `worktree-archive-guard.py` hook refuses when HANDOFF.md differs from its saved snapshot, until `handoff-relay save` or the backup command it prints has kept the file. What survives a worktree removal is the snapshot ref `refs/handoff/<branch>` (`git show refs/handoff/<branch>:HANDOFF.md`).
- Write-mode detail, the template and the mistakes table live in `references/write-mode.md`; `SKILL.md` alone is what a Resume generation needs.

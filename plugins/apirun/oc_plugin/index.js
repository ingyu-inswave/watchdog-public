// 상자 안의 OpenCode 플러그인(이슈 #20643) — Claude Code 의 훅 두 가지를 대신한다.
//
// - 모델 요청마다 감독이 적어 둔 글을 시스템 글 끝에 싣는다. 주 세션과 일꾼의 글이 다르다. 짓는 것은 상자 밖의 `ar_rules.py` 다.
// - `shell` 앞에서 Claude 의 막이 스크립트(`worktree-archive-guard.py`)를 같은 JSON 으로 부른다. 막으라고 하면 그 까닭을 던진다. 던진 글이
//   도구의 오류로 모델에게 간다.
//
// 경계가 아니라 도움이다. 상자 안의 모델은 이것을 피해 갈 수 있고, 벽은 상자와 중계다. 그래서 막으라는 답을 받았을 때 말고는 던지지 않는다.
// 파일이 없거나, 막이가 깨지거나 늦거나, OpenCode 의 모양이 바뀌면 조용히 지나간다. 모양이 바뀐 것은 `probe.py` 가 잡는다.
import { spawn } from "node:child_process"
import fs from "node:fs"
import os from "node:os"
import path from "node:path"

const GUARD_MS = 15000 // `claude-plugin/hooks/hooks.json` 이 이 막이에 주는 시한과 같다

const read = (dir, name) => {
  try {
    return fs.readFileSync(path.join(dir, name), "utf8")
  } catch {
    return ""
  }
}

// 막이의 표준출력. 못 돌리거나 시한을 넘기면 빈 글이다.
const ask = (guard, env, data) =>
  new Promise((done) => {
    const p = spawn("/usr/bin/python3", [guard], { env: { ...process.env, ...env }, stdio: ["pipe", "pipe", "ignore"] })
    const late = setTimeout(() => {
      p.kill("SIGKILL")
      done("")
    }, GUARD_MS)
    const end = (text) => {
      clearTimeout(late)
      done(text)
    }
    let out = ""
    p.stdout.setEncoding("utf8")
    p.stdout.on("data", (d) => (out += d))
    p.stdin.on("error", () => {})
    p.on("error", () => end(""))
    p.on("close", () => end(out))
    p.stdin.end(JSON.stringify(data))
  })

// 셸 도구가 도는 폴더. 모델은 `workdir` 에 `~/…` 도 적는다. 여기서 안 풀면 막이가 상대 경로를 엉뚱한 자리에서 찾고, 못 찾은 대상은
// 지킬 것이 아닌 것으로 지나간다.
const at = (cwd, workdir) => path.resolve(cwd, (workdir || ".").replace(/^~(?=\/|$)/, () => os.homedir()))

// 막을 까닭. 막지 않으면 빈 글이다.
const refusal = async (o, cwd, e) => {
  try {
    if (e.tool !== "shell" || !o.guard || typeof e.input?.command !== "string") return ""
    const out = await ask(o.guard, o.env, {
      hook_event_name: "PreToolUse",
      tool_name: "Bash",
      tool_input: { command: e.input.command },
      cwd: at(cwd, e.input.workdir),
      session_id: process.env.CLAUDE_CODE_SESSION_ID || "",
    })
    const got = out.trim() ? JSON.parse(out).hookSpecificOutput : null
    return got?.permissionDecision === "deny" ? String(got.permissionDecisionReason || "막혔다") : ""
  } catch {
    return ""
  }
}

export default {
  id: "watchdog",
  async setup(ctx) {
    const o = ctx.options ?? {}
    const cwd = ctx.location?.directory || process.cwd()
    try {
      await ctx.session.hook("context", (e) => {
        try {
          const main = read(o.dir, "main-session").trim()
          const text = read(o.dir, !main || e.sessionID === main ? "rules-main.md" : "rules-sub.md")
          if (text) e.system.push({ type: "text", text })
        } catch {}
      })
    } catch {}
    try {
      await ctx.tool.hook("execute.before", async (e) => {
        const why = await refusal(o, cwd, e)
        if (why) throw new Error(why)
      })
    } catch {}
  },
}

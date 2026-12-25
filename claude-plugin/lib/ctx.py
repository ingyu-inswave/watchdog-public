#!/usr/bin/env python3
"""ctx — 현재 세션의 컨텍스트 사용량을 실측한다.

왜 있나: 컨텍스트 잔량을 *감으로* 추정하면 조기 종료가 난다. 실측 기록(2026-07-31):
30% 소진 시점에 마무리 모드로 전환한 사례가 있었다 — 70%가 남아 있었다.
transcript 에는 매 assistant 메시지의 usage 가 그대로 기록되므로 읽으면 된다.

한계: transcript 는 *직전 턴까지*만 기록돼 있어 항상 한 턴 뒤처진다.
판정에는 충분하지만(한 턴이 수만 토큰씩 뛰지는 않는다) 정확한 실시간 값은 아니다.

`WATCHDOG_CTX_FILE` 이 있으면 transcript 대신 그 파일을 읽는다(이슈 #20643). 제 기록을 못 보는 세션에 관제소가 재어 적어 주는 것이다:
`{"session", "model", "turns", "used", "limit", "cut"}`, 모르는 칸은 null.
"""
import argparse
import glob
import json
import os
import sys

# 세션 기록 자리 — `CLAUDE_CONFIG_DIR` 이 있으면 그 아래(플러그인 사본, 5단계 판 B 결정 1103.13).
_CFG = os.environ.get("CLAUDE_CONFIG_DIR", "").strip()
PROJECTS = os.path.join(_CFG, "projects") if _CFG else os.path.expanduser("~/.claude/projects")
STD_LIMIT = 200_000
BIG_LIMIT = 1_000_000
# 절단선 — 세션에 정한 맥락 상한이다(이슈 #20692). 관제소가 발사 때 준 `ESQ_CTX_BUDGET`, 없으면 관제소가 내보낸 설정
# 기본값(`subagent-brake.json` 의 `session_cut`)이고, 아래 수는 둘 다 못 읽을 때만 쓴다. hooks/context-budget-guard.py 의
# `session_cut` 과 같은 규칙이다.
# %가 「아직 여유」로 읽혀 절단 통보를 무시한 사례가 있다(#861: 298K 를 「29.9% — 절단
# 기준에서 멀다」). 그래서 넘었으면 % 와 따로 그 사실을 낸다.
CUT_LINE = 250_000
CUT_RANGE = (100_000, 900_000)      # 관제소 설정이 받는 폭(10~90%) — 밖이면 못 읽은 것으로 친다


def cut_line(env=None):
    """이 세션의 절단선(토큰)."""
    env = os.environ if env is None else env
    raw = env.get("ESQ_CTX_BUDGET") or ""
    if raw.isdecimal():
        return int(raw)
    try:
        home = env.get("WATCHDOG_HOME") or os.path.expanduser("~/.watchdog")
        with open(os.path.join(home, "subagent-brake.json"), encoding="utf-8") as f:
            v = json.load(f)["session_cut"]
        if type(v) is int and CUT_RANGE[0] <= v <= CUT_RANGE[1]:
            return v
    except Exception:
        pass
    return CUT_LINE


def occupancy(usage):
    """맥락 크기. advisor 같은 서버 도구 요청은 top-level usage 가 실행 반복을 합산하므로
    (#861 실측: 320K 가 637K) 마지막 실행 반복(type message)을 쓴다."""
    its = [i for i in (usage.get("iterations") or [])
           if isinstance(i, dict) and i.get("type") == "message"]
    src = its[-1] if its else usage
    return sum(src.get(k, 0) for k in
               ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
# 모델명이 이 표기를 담고 있으면 확장 창이 확실하다. 다만 없는 경우가 있어
# (`claude-opus-5` 가 1M 창인 세션을 2026-08-15 실측) 표기 부재는 근거가 아니다.
BIG_MARKERS = ("[1m]", "-1m")


def resolve_limit(used, model, explicit=None, env=None):
    """(한도, 단정 가능 여부) — **모르면 모른다고 말한다.**

    옛 판은 `used > STD_LIMIT` 하나로 갈라 1M 창 세션을 200k 눈금으로 쟀다.
    그래서 그 세션은 200k 를 넘기 전까지, 즉 **위험 구간(60~99%)을 통째로**
    거짓 경보로 지나간다 — 2026-08-15 관제소 이슈 #36 세션이 실제로 80.9% 를
    보고 인계했는데 실제 잔량은 83% 였고, 그 인계가 중복 세션 발사까지
    불렀다. 눈금이 틀린 게 아니라 **모르는 것을 단정한 것**이 결함이다.

    단정 가능: 명시 지정(--limit) · 환경변수(CTX_LIMIT) · 모델명 표기 ·
    관측값이 이미 200k 를 넘음(그 세션은 확장 창이 확실하다).
    그 밖(200k 이하 + 표기 없음)은 표준일 수도 확장일 수도 있다 — 보수적으로
    STD_LIMIT 을 쓰되 known=False 로 알려, 호출자가 이 수치만으로 인계하지
    않게 한다."""
    if explicit:
        return explicit, True
    if env:
        return env, True
    if any(k in (model or "").lower() for k in BIG_MARKERS):
        return BIG_LIMIT, True
    if used > STD_LIMIT:
        return BIG_LIMIT, True
    return STD_LIMIT, False


def find_transcript(sid):
    hits = glob.glob(os.path.join(PROJECTS, "*", f"{sid}.jsonl"))
    return hits[0] if hits else None


def newest_transcript():
    hits = glob.glob(os.path.join(PROJECTS, "*", "*.jsonl"))
    return max(hits, key=os.path.getmtime) if hits else None


def is_user_turn(r):
    """사용자가 실제로 입력한 발화만 센다.

    type=user 에는 엔진의 tool_result 응답도 섞여 있어 그대로 세면 몇 배로 부풀려진다
    (실측: 발화 20여 회인 세션이 172 로 나왔다). 판정 조건은 statusline-command.sh 와 동일하게 맞춘다.
    """
    if r.get("type") == "attachment":
        return (r.get("attachment") or {}).get("type") == "queued_command"
    if r.get("type") != "user" or r.get("isMeta"):
        return False
    c = (r.get("message") or {}).get("content")
    if isinstance(c, str):
        return True
    if isinstance(c, list):
        return any(b.get("type") != "tool_result" for b in c if isinstance(b, dict))
    return False


def read_usage(path):
    """마지막 assistant usage + 모델명 + 사용자 턴 수."""
    last_usage, model, turns = None, None, 0
    with open(path, "r", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                continue
            if is_user_turn(r):
                turns += 1
            if r.get("type") != "assistant":
                continue
            msg = r.get("message") or {}
            u = msg.get("usage")
            if u:
                last_usage = u
                model = msg.get("model") or model
    return last_usage, model, turns


def boxed(path, limit=None, as_json=False):
    """관제소가 적어 준 크기를 낸다. 모르는 것은 모른다고 말하고 어림하지 않는다."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = None
    d = d if isinstance(d, dict) else {}
    used, model, turns, cut = d.get("used"), d.get("model"), d.get("turns") or 0, d.get("cut")
    if type(used) is not int:
        print("맥락 크기를 모른다 — 아직 끝난 답이 없거나 모델 서버가 토큰 수를 주지 않았다. 어림해 적지 마라", file=sys.stderr)
        return 1
    limit = limit or d.get("limit")
    past = bool(cut) and used >= cut
    pct = 100.0 * used / limit if limit else None
    left = max(0, limit - used) if limit else None
    notes = [f"⚠ 이 세션에 정한 상한 {cut // 1000}K 를 넘었다(handoff 스킬 「절단」)"] if past else []
    if not limit:
        notes.append("이 모델의 맥락 한도를 모른다 — 관제소 설정의 그 곳에 `context` 가 없다. 남은 양을 어림해 적지 마라")
    notes.append("마지막으로 끝난 답까지의 크기다 — 한 답 뒤처진다")
    if as_json:
        print(json.dumps({"session": d.get("session"), "model": model, "turns": turns, "used": used, "limit": limit, "left": left,
                          "used_pct": None if pct is None else round(pct, 1), "limit_known": bool(limit), "guessed_session": False,
                          "note": " · ".join(notes), "cut_line": cut, "past_cut_line": past}, ensure_ascii=False))
        return 0
    if limit:
        print(f"{bar_of(pct)}  {pct:.1f}%")
        print(f"사용 {used:,} / {limit:,} 토큰 · 남음 {left:,} ({100 - pct:.1f}%)")
    else:
        print(f"사용 {used:,} 토큰 · 한도 모름")
    print(f"{str(d.get('session') or '?')[:8]} · {model or '?'} · 사용자 턴 {turns}")
    print("\n".join(notes))
    return 0


def bar_of(pct, n=24):
    filled = min(n, int(round(n * pct / 100)))
    return "█" * filled + "·" * (n - filled)


def main():
    ap = argparse.ArgumentParser(description="현재 세션의 컨텍스트 사용량 실측")
    ap.add_argument("session", nargs="?", help="세션 ID (생략 시 $CLAUDE_CODE_SESSION_ID, 그것도 없으면 최근 세션)")
    ap.add_argument("--limit", type=int, help="컨텍스트 한도 토큰 수 (생략 시 자동 추정)")
    ap.add_argument("--json", action="store_true", help="기계 판독용 JSON 출력")
    args = ap.parse_args()

    sid = args.session or os.environ.get("CLAUDE_CODE_SESSION_ID")
    box = os.environ.get("WATCHDOG_CTX_FILE")
    if box and (not args.session or args.session == os.environ.get("CLAUDE_CODE_SESSION_ID")):
        return boxed(box, args.limit, args.json)
    path = find_transcript(sid) if sid else None
    guessed = False
    if not path:
        path = newest_transcript()
        guessed = True
    if not path:
        print("transcript 를 찾지 못했다", file=sys.stderr)
        return 1

    usage, model, turns = read_usage(path)
    if not usage:
        print(f"usage 기록이 없다: {path}", file=sys.stderr)
        return 1

    used = occupancy(usage)
    cut = cut_line()
    past_cut = used >= cut
    env_limit = os.environ.get("CTX_LIMIT")
    limit, known = resolve_limit(
        used, model, explicit=args.limit,
        env=int(env_limit) if (env_limit or "").isdecimal() else None)
    left = max(0, limit - used)
    pct = 100.0 * used / limit if limit else 0.0
    # 한도가 미확정이면 낙관 쪽(확장 창) 수치도 함께 낸다 — 한 숫자만 내면
    # 그 숫자가 곧 단정이 되고, 그게 조기 인계를 만든 결함이다.
    alt_pct = round(100.0 * used / BIG_LIMIT, 1) if not known else None
    note = "transcript 는 직전 턴까지 — 한 턴 뒤처진다"
    if not known:
        note += (f" · 한도 미확정: 표준(200k) 기준 {pct:.1f}%, 확장(1M) 기준 "
                 f"{alt_pct}%. **이 수치만으로 인계하지 마라** — 확장 창이면 "
                 "실제 잔량은 훨씬 많다. 확정하려면 --limit 또는 CTX_LIMIT")

    if args.json:
        out = {
            "session": os.path.basename(path)[:-6], "model": model, "turns": turns,
            "used": used, "limit": limit, "left": left, "used_pct": round(pct, 1),
            "limit_known": known,
            "guessed_session": guessed, "note": note,
            "cut_line": cut, "past_cut_line": past_cut,
        }
        if not known:
            out["used_pct_if_big"] = alt_pct
        if past_cut:
            out["note"] = (f"⚠ 이 세션에 정한 상한 {cut // 1000}K 를 넘었다"
                           "(handoff 스킬 「절단」) · " + note)
        print(json.dumps(out, ensure_ascii=False))
        return 0

    print(f"{bar_of(pct)}  {pct:.1f}%")
    print(f"사용 {used:,} / {limit:,} 토큰 · 남음 {left:,} ({100-pct:.1f}%)")
    tail = "  ⚠ 세션 추정(env 없음)" if guessed else ""
    print(f"{os.path.basename(path)[:8]} · {model or '?'} · 사용자 턴 {turns}{tail}")
    if not known:
        print(f"⚠ 한도 미확정 — 확장(1M) 창이면 {alt_pct}% 다. "
              "이 수치만으로 인계하지 마라(--limit/CTX_LIMIT 로 확정).")
    if past_cut:
        print(f"⚠ 이 세션에 정한 상한 {cut // 1000}K 를 넘었다(handoff 스킬 「절단」)")
    print("(transcript 기준 — 직전 턴까지 반영, 한 턴 뒤처짐)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""게이트 로그 보기(이슈 #1328 라운드 2) — `/merge/<id>/gate` 화면과 그 받기 끝점 `/merge/<id>/gate.json`.

평문 `/merge/<id>/log` 는 그대로 두고(기계가 읽는 길 — `bin/merge-status log`, API `log` 칸), 사람이 보는 화면만
여기로 옮긴다(결정 20). 화면 결정의 정본은 `specs/2026-10-27-merge-progress-mockups/decisions.md` 결정 18~24·30·32·
33·36 과 구현자 검토 10~14 다. 자료는 `merge_progress.gate_view` 가 준다 — 여기는 그림과 로그 조각 가르기만 한다.

- 로그는 덧붙임으로만 받는다(결정 24). 받기 하나에 이번 조각을 **단계별로 갈라** 준다 — 단계 위치(`offset`)는
  원본 파일의 바이트 자리인데 ANSI 색 부호를 지우면 글자 자리가 어긋나므로, 가르기는 지우기 전 바이트에서 한다.
- 화면이 가진 갈림(`sig` — 받은 바이트 안에 선 단계 경계)과 틀(`layout` — 블록 목록)이 서버의 지금 값과 다르면,
  또는 끝으로 바뀌었으면(`live=1` 로 받던 화면이 `final` 을 봄) 처음부터 한 번 다시 준다(`rebuild`). 끝난 파일은
  정본으로 덮여 바이트가 바뀌고(구현자 검토 노트), 경계 사건이 줄보다 늦게 적히면 앞서 받은 줄이 이전 단계에 들어가
  있을 수 있어서다.
- 머리 띠는 이슈 상세·패널(옛 「지금」도)과 같은 그리기 함수 `merge_band.band_html` 이 그린다(결정 3) — 단추 없는 꼴
  (`place="panel"`, 와이어프레임 「머지 띠(단추 없음)」). `.mp-slot` 자리로 감싸지 않아 `web/merge_band.js` 의 받기가
  붙지 않는다 — 이 쪽의 받기는 `gate.json` 하나이고(구현자 검토 13), 그 응답의 `band_html` 로 띠를 갈아 끼운다.
  경과(`data-mpel`)를 1초마다 세는 것과 갱신 끊김(`.mp[data-mplive]` 에 `is-stale`) 은 `web/gatelog.js` 가 한다.
"""
import json

import config
import gatelog
import gate_stages as gs
import merge_band
import merge_progress as mp
import pcmark
import tracker
import ui

POLL_SEC = 4                 # 받기 간격(손맛 값 표 — console-screens.md 877행 재조회 4초)
STALE_AFTER = 2              # 받기가 이만큼 잇달아 실패하면 「갱신 끊김」(결정 32)
FOLLOW_BREAK_PX = 8          # 위로 이만큼 밀면 따라가기를 끈다(결정 23 — Android touch slop)
FOLLOW_RESUME_PX = 48        # 맨 아래에서 이 안으로 오면 다시 켠다(결정 23 — 경험값, 눈 게이트 질문 6)
CHUNK_MAX = mp.CHUNK_MAX
LIVE = ("waiting", "approved", "running")
BAND_PLACE = "panel"         # 공용 띠의 단추 없는 꼴 — 로그 보기 안에서 「게이트 로그」 단추는 제자리 링크다

# 단계 상태 → (아이콘, 낱말) — 아이콘 표(결정 19). close 는 실패한 게이트의 못 간 단계(결정 36)
STAGE_LOOK = {"done": ("check_circle", "끝남"), "run": ("progress_activity", "도는 중"),
              "fail": ("warning", "실패"), "todo": ("schedule", "아직"), "close": ("close", "안 함")}
REMOTE_NOTE = "원격 게이트 — 끝나면 한꺼번에 온다"
WAIT_NOTE = "아직 차례 전이다 — 게이트가 시작되면 단계마다 줄이 여기로 흐른다. 단계 목록은 지난 머지된 게이트 그대로다."
NO_SPLIT = "단계 구분 없음"


# ── 글자 ───────────────────────────────────────────────────────────────────

def dur(sec):
    """초 → 「n초」·「n분 n초」·「n분」·「n시간 n분」(시안 band.js `dur` 와 같다)."""
    if sec is None:
        return ""
    s = max(0, int(round(sec)))
    m, r = divmod(s, 60)
    if m >= 60:
        return f"{m // 60}시간 {m % 60}분"
    if m:
        return f"{m}분 {r}초" if r else f"{m}분"
    return f"{r}초"


def _num(text):
    return f'<span class="num">{ui.esc(text)}</span>'


def _since(epoch, sec, tag="span"):
    """1초마다 화면이 다시 세는 「n째」 — `data-gl-since` 는 그 시작 epoch(초)."""
    if epoch is None:
        return f'<{tag} class="num">{ui.esc(dur(sec))}째</{tag}>'
    return f'<{tag} class="num" data-gl-since="{epoch:.0f}">{ui.esc(dur(sec))}째</{tag}>'


# ── 단계 블록 ────────────────────────────────────────────────────────────────

def split(view):
    """로그를 단계 블록으로 가르나. 단계 자료가 없으면(원격 옛 요청·배포 전·팀 실행기 — 띠가 칸 셋으로 접힌 요청) 한
    덩이다(구현자 검토 11). 도는 동안은 아직 위치가 없어도 단계 블록을 세운다(claude 는 레인이 끝나야 그 줄이 온다).
    끝난 요청은 위치가 하나라도 있어야 가른다."""
    b = view["band"]
    if b.get("no_stage_data", True) or not view["stages"]:
        return False
    if view["state"] in LIVE:
        return True
    return view["verdict"]["present"] or any(s.get("offset") is not None for s in view["stages"] + view["lanes"])


def _blocks(view):
    """로그 본문의 블록 목록 → [(key, 종류, 단계 사전|None)]. 종류: stage(번호) · lane(같이 도는 레인) · verdict · all."""
    if not split(view):
        return [("all", "all", None)]
    out = [(f's{s["n"]}', "stage", s) for s in view["stages"]]
    out += [(f'l{i}', "lane", s) for i, s in enumerate(view["lanes"])]
    if view["verdict"]["present"]:
        out.append(("verdict", "verdict", None))
    return out


def _fallback_key(view):
    """경계가 아직 하나도 없을 때 줄을 받을 블록 — 도는 단계, 없으면 실패 단계, 없으면 준비 다음 단계."""
    st = view["stages"]
    hit = next((s for s in st if s["state"] == "run"), None) or next((s for s in st if s["state"] == "fail"), None)
    if hit is None:
        hit = st[1] if len(st) > 1 else st[0]
    return f's{hit["n"]}'


def _bounds(view):
    """로그 바이트 경계 → [(offset, key)], 위치 순. 같은 위치면 블록 순서가 뒤인 쪽이 그 줄을 갖는다(edge 의 표지 없이
    지나간 단계는 시작=끝이라 다음 단계와 위치가 같다). 첫 경계는 0 으로 둔다 — 그 앞 바이트(게이트 출력 앞 머리 줄)도
    첫 블록이 갖는다. 갈랐는데 경계가 아직 없으면 `_fallback_key` 하나다. 안 가르면 빈 목록(한 덩이)."""
    if not split(view):
        return []
    out = []
    for order, (key, kind, s) in enumerate(_blocks(view)):
        off = view["verdict"]["offset"] if kind == "verdict" else (s or {}).get("offset")
        if off is not None:
            out.append((int(off), order, key))
    out.sort()
    bounds = [(off, key) for off, _o, key in out]
    if not bounds:
        return [(0, _fallback_key(view))]
    bounds[0] = (0, bounds[0][1])
    return bounds


def _layout(view):
    mode = "remote" if view["remote_batch"] else ("wait" if view["state"] in ("waiting", "approved") else "log")
    return mode + ":" + ",".join(k for k, _kind, _s in _blocks(view))


def _sig(bounds, upto):
    """화면이 이미 받은 바이트(`upto` 앞) 안에 선 경계 — 다음 받기에서 서버 값과 다르면 처음부터 다시 준다."""
    return ",".join(f"{k}:{o}" for o, k in bounds if o < upto) or "-"


def _owner_ranges(bounds, size):
    """경계 → [(시작, 끝, key)]. 경계가 없으면 한 덩이 `all`."""
    if not bounds:
        return [(0, size, "all")]
    out = []
    for i, (off, key) in enumerate(bounds):
        a = off
        b = bounds[i + 1][0] if i + 1 < len(bounds) else size
        out.append((a, max(a, b), key))
    return out


def read_log(rid):
    """게이트 로그 원본 바이트 — 없으면 None."""
    try:
        with open(gatelog.path(rid), "rb") as f:
            return f.read()
    except OSError:
        return None


def split_parts(data, start, final, bounds, cap=CHUNK_MAX):
    """로그 바이트를 `start` 부터 블록별로 가른다 → {"parts": [{key, text}], "start", "end", "limit", "size", "reset",
    "missing", "lines": {key: 줄 수}}. 다음 받기는 `end` 부터다.

    `merge_progress.read_chunk` 와 같은 규칙이다: 도는 중(`final` 거짓)에는 마지막 줄바꿈까지만 낸다(`limit`), `start` 가
    파일보다 크면 처음부터(`reset`), 한 번에 `cap` 바이트까지(줄 끝에서). 다른 점은 색 부호를 **가른 뒤** 지운다는 것 —
    단계 위치는 원본 바이트 자리라서다. 줄 수는 받을 수 있는 데까지 전체를 블록별로 센다(단계 머리 「n줄」)."""
    if data is None:
        return {"parts": [], "start": 0, "end": 0, "limit": 0, "size": 0, "reset": False, "missing": True,
                "lines": {}}
    size = len(data)
    reset = start < 0 or start > size
    start = 0 if reset else start
    limit = size if final else data.rfind(b"\n") + 1
    end = min(limit, start + cap)
    if end < limit:
        k = data.rfind(b"\n", start, end)
        end = k + 1 if k >= 0 else end
    end = max(end, start)
    lines, parts = {}, []
    for a, b, key in _owner_ranges(bounds, size):
        seg = data[a:min(b, limit)] if a < limit else b""
        lines[key] = lines.get(key, 0) + seg.count(b"\n") + (1 if seg and not seg.endswith(b"\n") else 0)
        lo, hi = max(a, start), min(b, end)
        if lo < hi:
            parts.append({"key": key, "text": gs.strip_ansi(data[lo:hi].decode("utf-8", "replace"))})
    return {"parts": parts, "start": start, "end": end, "limit": limit, "size": size, "reset": reset,
            "missing": False, "lines": lines}


def _right(s, lines):
    """단계 머리 오른쪽 — 줄 수 · 걸린 시간, 도는 행은 「n째 · 보통 n」(결정 21·M4)."""
    st = s["state"]
    if st == "todo":
        return "아직"
    if st == "close":
        return "안 함"
    bits = [f"{lines}줄"] if lines else []
    if st == "run":
        bits.append(_since(s.get("started_epoch"), s.get("elapsed_sec")))
        if s.get("normal_sec"):
            bits.append(f'보통 {_num(dur(s["normal_sec"]))}')
    elif s.get("took_sec") is not None:
        bits.append(_num(dur(s["took_sec"])))
    return " · ".join(bits) or STAGE_LOOK[st][1]


def head_html(key, kind, s, lines, view):
    """블록 머리(`<summary>` 안) 한 줄."""
    if kind == "verdict":
        return (f'{ui.icon("description")} <b>판정 줄</b> · 단계 아님'
                f'<span class="gl-d">{_num(f"{lines}줄") if lines else ""}</span>')
    if kind == "all":
        return (f'{ui.icon("description")} <b>{NO_SPLIT}</b>'
                f'<span class="gl-d">{_num(f"{lines}줄") if lines else ""}</span>')
    icn, word = STAGE_LOOK.get(s["state"], ("schedule", s["state"]))
    lane = " · 같이 도는 레인" if kind == "lane" else ""
    return (f'{ui.icon(icn)} <b>{ui.esc(s["name"])}</b> · {word}{lane}'
            f'<span class="gl-d">{_right(s, lines)}</span>')


def _block_state(kind, s, view):
    if kind == "verdict":
        return "verdict"
    if kind == "all":
        return "all"
    return s["state"]


def _default_open(kind, s, view):
    """사람이 손대지 않은 블록의 열림(결정 21): 도는 단계·실패 단계는 연다, 끝난 단계는 닫는다(다음 단계가 섰으므로),
    판정 줄은 끝나면 연다, 한 덩이는 연다."""
    if kind == "verdict":
        return not view["running"]
    if kind == "all":
        return True
    return s["state"] in ("run", "fail")


def skeleton_html(view, lines=None, texts=None):
    """로그 본문의 틀 — 안내 글 + 블록마다 접이 머리와 본문. 받기 응답의 틀은 글이 비어 있고(`parts` 가 채운다),
    처음 그림은 지금까지의 글을 담는다."""
    lines, texts = lines or {}, texts or {}
    out = []
    if view["remote_batch"]:
        out.append(f'<p class="gl-note">{REMOTE_NOTE}</p>')
    elif view["state"] in ("waiting", "approved"):
        out.append(f'<p class="gl-note">{WAIT_NOTE}</p>')
    for key, kind, s in _blocks(view):
        st = _block_state(kind, s, view)
        op = " open" if _default_open(kind, s, view) else ""
        bid = "verdict" if kind == "verdict" else "gl-" + key
        text = texts.get(key, "")
        hid = "" if text else " hidden"
        out.append(f'<details class="gl-s {st}" id="{bid}" data-gl-key="{key}"{op}><summary>'
                   f'{head_html(key, kind, s, lines.get(key, 0), view)}</summary>'
                   f'<pre class="gl-pre" data-gl-text{hid}>{ui.esc(text)}</pre></details>')
    return "".join(out)


def _index_rows(view, lines, menu=False):
    """단계 목록(넓은 화면 왼쪽 240px) · 좁은 화면의 메뉴 — 번호 단계, 구분선 아래 같이 도는 레인과 판정 줄(결정 22)."""
    if not view["stages"]:
        return ""
    jump = split(view)
    rows = []
    for s in view["stages"]:
        icn = STAGE_LOOK.get(s["state"], ("schedule", ""))[0]
        if s["state"] == "run":
            right = _since(s.get("started_epoch"), s.get("elapsed_sec"))
        elif s["state"] in ("todo", "close"):
            right = STAGE_LOOK[s["state"]][1]
        else:
            right = _num(dur(s.get("took_sec"))) if s.get("took_sec") is not None else STAGE_LOOK[s["state"]][1]
        cur = ' aria-current="true"' if s["state"] == "run" else ""
        inner = f'{ui.icon(icn)} {_num(str(s["n"]))} {ui.esc(s["name"])}<span class="gl-d">{right}</span>'
        if jump:
            rows.append(f'<a href="#gl-s{s["n"]}" class="gl-row st-{s["state"]}" data-gl-jump="s{s["n"]}"{cur}>'
                        f'{inner}</a>')
        else:                                   # 한 덩이 — 갈 블록이 없다
            rows.append(f'<span class="gl-row st-{s["state"]}"{cur}>{inner}</span>')
    if view["lanes"]:
        rows.append('<p class="gl-sep">같이 도는 레인 — 번호 밖</p>')
        for i, s in enumerate(view["lanes"]):
            icn = STAGE_LOOK.get(s["state"], ("schedule", ""))[0]
            right = (_since(s.get("started_epoch"), s.get("elapsed_sec")) if s["state"] == "run"
                     else (_num(dur(s["took_sec"])) if s.get("took_sec") is not None else STAGE_LOOK[s["state"]][1]))
            rows.append(f'<a href="#gl-l{i}" class="gl-row st-{s["state"]}" data-gl-jump="l{i}">{ui.icon(icn)} '
                        f'{ui.esc(s["name"])}<span class="gl-d">{right}</span></a>')
    if split(view):
        rows.append('<p class="gl-sep">게이트 판정</p>')
        if view["verdict"]["present"]:
            n = lines.get("verdict", 0)
            rows.append(f'<a href="#verdict" class="gl-row st-verdict" data-gl-jump="verdict">{ui.icon("description")}'
                        f' 판정 줄<span class="gl-d">{_num(f"{n}줄")}</span></a>')
        else:
            rows.append(f'<span class="gl-row st-todo">{ui.icon("description")} 판정 줄'
                        f'<span class="gl-d">끝에</span></span>')
    return "".join(rows)


def pick_label(view):
    """좁은 화면 도구 줄 왼쪽 메뉴 단추 글 — 「<단계> · n/N 단계」(결정 22·H2)."""
    b = view["band"]
    total = len(view["stages"])
    if view["state"] in ("waiting", "approved"):
        return f"시작 전 · 0/{total} 단계"
    if view["state"] == "merged":
        return f"끝남 · {total}/{total} 단계"
    cur = next((s for s in view["stages"] if s["state"] == "run"), None)
    if cur is None and view["state"] == "failed":
        cur = next((s for s in view["stages"] if s["state"] == "fail"), None)
    if cur is None:
        return f'{view["word"]} · {b.get("idx") or 0}/{total} 단계'
    return f'{cur["name"]} · {cur["n"]}/{total} 단계'


def end_html(view, short=""):
    """끝난 뒤 도구 줄 오른쪽 — 「머지됨 HH:MM · 판정 줄로」(결정 23). 판정 줄이 없는 실패는 실패 단계로 간다. `short` 는 로그의 뒤가 빠졌을 수
    있다는 말이다(`gatelog.standing`)."""
    return _end(view) + (f" · {ui.esc(short)}" if short else "")


def _end(view):
    b = view["band"]
    hm = b.get("finished_hm") or ""
    if view["state"] == "merged":
        head = f'{ui.icon("check_circle")} 머지됨 {_num(hm)}'
    elif view["state"] == "failed":
        head = f'{ui.icon("warning")} 머지 실패 {_num(hm)}'
    else:
        return ui.esc(view["word"])
    if view["verdict"]["present"]:
        return f'{head} · <a href="#verdict" data-gl-jump="verdict">판정 줄로</a>'
    failed = next((s for s in view["stages"] if s["state"] == "fail"), None)
    if failed is not None and split(view):
        return f'{head} · <a href="#gl-s{failed["n"]}" data-gl-jump="s{failed["n"]}">실패 단계로</a>'
    return head


def _stage_json(s):
    return {k: s.get(k) for k in ("n", "name", "state", "started_at", "ended_at", "took_sec", "elapsed_sec",
                                  "started_epoch", "normal_sec", "offset")}


# ── 공개: 받기 끝점 ──────────────────────────────────────────────────────────

def poll(conn, rid, *, start=0, sig=None, layout=None, live=False, now=None, texts_out=None):
    """`/merge/<id>/gate.json` 의 사전 — 없는 요청은 None.

    인자(화면이 가진 것): `start` 다음에 받을 바이트, `sig`·`layout` 직전 응답이 준 값 그대로, `live` 화면이 도는 중으로
    알고 있었나. 응답의 `rebuild` 가 참이면 화면은 틀(`skeleton`)로 갈아 끼우고 `parts` 로 처음부터 다시 채운다.

    읽는 차례가 뜻이다: 상태 → 로그 파일 → 진행 모델. 단계 경계 사건은 워커가 그 줄을 쓴 **뒤에** 적으므로, 파일을 먼저
    읽으면 받은 줄의 경계는 대개 이미 적혀 있다. 그래도 늦게 적힌 경계가 이미 보낸 바이트 안에 서면 다음 받기의 `sig` 가
    달라져 처음부터 다시 준다. 끝났는지(`final`)는 파일을 읽기 **전** 상태와 모델 상태가 둘 다 끝일 때만 참이다 — 끝으로
    바뀌는 사이에 읽은 파일은 정본이 아닐 수 있다. 작업자가 돈 게이트의 로그는 상태보다 늦게 오므로 그 끝까지 와야 끝이다(이슈 #20676) —
    그 전에는 `wait` 가 무엇을 기다리는지 말하고 화면은 계속 묻는다."""
    row = tracker.merge_req(conn, rid)
    if row is None:
        return None
    final0 = row["state"] not in LIVE
    whole, note = gatelog.standing(rid, row.get("gate_log") or "", mp._sec(mp._dt(row["updated"]), mp._now(now))) if final0 \
        else (True, gatelog.blocked(row.get("gate_log") or ""))
    data = read_log(rid)
    view = mp.gate_view(conn, rid, now)
    if view is None:
        return None
    final = final0 and whole and view["state"] not in LIVE
    bounds = _bounds(view)
    lay = _layout(view)
    rebuild = (bool(live) and final) or (layout is not None and layout != lay) \
        or (sig is not None and sig != _sig(bounds, start))
    chunk = split_parts(data, 0 if rebuild else start, final, bounds)
    rebuild = rebuild or chunk["reset"]
    lines = chunk["lines"]
    heads = {key: {"html": head_html(key, kind, s, lines.get(key, 0), view), "state": _block_state(kind, s, view),
                   "open": _default_open(kind, s, view)}
             for key, kind, s in _blocks(view)}
    b = view["band"]
    lost = "" if final else pcmark.lost_home(view["repo"])          # 집이 안 닿는다(이슈 #20676) — 아직 도는지 모른다
    merge_band.attach_spot(conn, [b], merge_band.line_reader(conn, now))   # 시험 줄에서 기다리면 머리 띠는 줄의 말(이슈 #2669)
    if texts_out is not None:
        for p in chunk["parts"]:
            texts_out[p["key"]] = texts_out.get(p["key"], "") + p["text"]
    return {
        "rid": rid, "issue": view["issue"], "repo": view["repo"], "branch": view["branch"],
        "state": view["state"], "word": view["word"], "kind": b.get("kind") or "",
        "live": not final, "running": view["running"], "final": final,
        "remote_batch": view["remote_batch"], "no_stage_split": not split(view),
        "band_html": ui.stale_chip(lost, "아직 도는지 모른다. 이어지면 저절로 이어 받는다") if lost else merge_band.band_html(b, place=BAND_PLACE),
        "stages": [_stage_json(s) for s in view["stages"]], "lanes": [_stage_json(s) for s in view["lanes"]],
        "idx": b.get("idx"), "total": b.get("total"),
        "verdict": view["verdict"], "has_log": view["has_log"],
        "layout": lay, "rebuild": rebuild,
        "skeleton": skeleton_html(view, lines) if rebuild else None,
        "parts": chunk["parts"], "start": chunk["start"], "end": chunk["end"], "size": chunk["size"],
        "more": chunk["end"] < chunk["limit"], "missing": chunk["missing"],
        "sig": _sig(bounds, chunk["end"]), "lines": lines, "heads": heads,
        "index_html": _index_rows(view, lines), "pick": pick_label(view),
        "end_html": end_html(view, note) if final else None,
        "wait": "" if final else note,
        "now_epoch": b.get("now_epoch"), "poll_sec": POLL_SEC,
        "_view": view,
    }


def _public(out):
    return {k: v for k, v in out.items() if not k.startswith("_")}


def poll_json(conn, rid, query, now=None):
    """쿼리(`from`·`sig`·`layout`·`live`) → (상태, JSON 글)."""
    def one(k):
        return (query.get(k) or [None])[0]
    raw = one("from") or "0"
    start = int(raw) if raw.isdecimal() else 0
    out = poll(conn, rid, start=start, sig=one("sig"), layout=one("layout"), live=one("live") == "1", now=now)
    if out is None:
        return 404, json.dumps({"error": "머지 요청이 없다"}, ensure_ascii=False)
    pub = _public(out)
    # 로그 줄은 화면이 `<pre>` 에 글자로 잇는다 — 처음 그림과 같게 주소를 쓴 대로 보낸다
    parts = config.json_as_written(json.dumps(pub.pop("parts"), ensure_ascii=False))
    return 200, f'{json.dumps(pub, ensure_ascii=False)[:-1]}, "parts": {parts}}}'


# ── 공개: 화면 ──────────────────────────────────────────────────────────────

def render_page(conn, rid, now=None):
    """`/merge/<id>/gate` → (상태, HTML). 처음 그림에 지금까지의 로그가 다 들어 있다 — 스크립트는 덧붙임만 받는다.
    끝난 요청은 로그가 받기 하나의 상한(`CHUNK_MAX`)을 넘을 때만 나머지를 이어 받는다(`data-gl-more`, 이슈 #20819)."""
    texts = {}
    out = poll(conn, rid, start=0, now=now, texts_out=texts)
    if out is None:
        return 404, ui.page("게이트 로그", ui.alert("머지 요청이 없다", f"요청 {int(rid)} 은 머지 큐에 없다."),
                            active="/merge")
    view, live, remote = out["_view"], out["live"], out["remote_batch"]
    follow = live and not remote
    iid = int(out["issue"])
    back = (f'<p class="gl-back"><a href="{ui.base()}/issues/{iid}">{ui.icon("arrow_back")} #{iid} 으로</a>'
            + (f' · {ui.esc(out["repo"])}' if out["repo"] else "")
            + f' · 브랜치 <code>{ui.esc(out["branch"])}</code>'
            + (f' · {pcmark.label(home)} 에서 돈다' if live and (home := (config.MERGE_REPOS.get(out["repo"]) or {}).get("home")) else "")
            + f' · <a href="{ui.base()}/merge/{int(rid)}/log">{ui.icon("description")} 원문 텍스트</a></p>')
    sw = ('<label class="gl-sw" data-gl-swl><input type="checkbox" role="switch" checked data-gl-follow>'
          ' 새 줄 따라가기</label>') if follow else ""
    endw = (f'<span class="gl-endw" data-gl-endw>{out["end_html"]}</span>' if out["end_html"]
            else '<span class="gl-endw" data-gl-endw hidden></span>')
    tail = (f'<div class="gl-tail" data-gl-tail><span data-gl-wait>{ui.esc(out["wait"] and out["wait"] + " · ")}</span>'
            f'마지막으로 받은 시각 <span class="num" data-gl-seen></span> · '
            f'{POLL_SEC}초마다 이어 받는다</div>') if live else ""
    fab = '<button class="btn gl-fab" type="button" data-gl-fab hidden>맨 아래로</button>' if follow else ""
    idx = out["index_html"]
    pick = (f'<details class="gl-pick"><summary class="btn ghost" data-gl-pickl>{ui.esc(out["pick"])}</summary>'
            f'<div class="gl-menu" data-gl-menu>{idx}</div></details>') if idx else ""
    attrs = (("data-gl-root", ""), ("data-gl-poll", f"{ui.base()}/merge/{int(rid)}/gate.json"),
             ("data-gl-end", str(out["end"])), ("data-gl-sig", out["sig"]), ("data-gl-layout", out["layout"]),
             ("data-gl-live", "1" if live else "0"), ("data-gl-more", "1" if out["more"] else "0"), ("data-gl-state", out["state"]),
             ("data-gl-now", f'{out["now_epoch"] or 0:.0f}'), ("data-gl-poll-sec", str(POLL_SEC)),
             ("data-gl-stale-after", str(STALE_AFTER)), ("data-gl-break", str(FOLLOW_BREAK_PX)),
             ("data-gl-resume", str(FOLLOW_RESUME_PX)))
    attr = "".join(f' {k}="{ui.esc(v)}"' if v != "" else f" {k}" for k, v in attrs)
    grid = (f'<div class="gl-idx" role="navigation" aria-label="단계" data-gl-idx>{idx}</div>' if idx else "")
    body = (f'<style>{ui.GATELOG_CSS}</style>'
            f'<div class="gl"{attr}>{back}'
            f'<div data-gl-band>{out["band_html"]}</div>'
            f'<div class="gl-grid{"" if idx else " no-idx"}">{grid}'
            f'<div class="gl-main"><div class="gl-bar">{pick}<span class="gl-sp"></span>{sw}{endw}</div>'
            f'<div class="gl-body" tabindex="0" data-gl-body>{skeleton_html(view, out["lines"], texts)}</div>'
            f'{tail}{fab}</div></div></div>'
            f'<script>{ui.GATELOG_JS}</script>')
    return 200, ui.page(f"게이트 로그 · 요청 {int(rid)}", body, active="/merge", recent=f"게이트 로그 {int(rid)}")


def parse_path(path):
    """`/merge/<id>/gate` · `/merge/<id>/gate.json` 이면 (id, 'page'|'json'), 아니면 (None, '')."""
    parts = path.strip("/").split("/")
    if len(parts) != 3 or parts[0] != "merge" or not parts[1].isdecimal() or parts[2] not in ("gate", "gate.json"):
        return None, ""
    try:
        return int(parts[1]), ("json" if parts[2] == "gate.json" else "page")
    except ValueError:
        return None, ""

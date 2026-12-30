"""결정 흐름 조각(이슈 #457) — 이슈 사슬과 결정 갈래를 한 그림으로 낸다.

리포트 CSP(`console.py:REPORT_CSP`)는 **스크립트가 0**이다. 그래서 좌표를 여기서
계산해 inline `<svg>` 로 내고, 펼침/접힘은 `<details>` 로만 한다. 조각의 무해함도
여기가 책임진다 — 리포트 본문 escape 를 diff-report 가 진다는 계약의 예외다(spec §3.6).

클래스는 전부 `dg-` 접두다. 리포트 CSS 에 이미 `.row` 가 있어, 접두가 없으면
조각과 리포트 스타일이 조용히 서로를 덮는다.

좌표와 문구는 시안 E(`evidence/2026-09-09-decision-graph/`)에서 그대로 옮겼다 —
실제 관제소 데이터로 렌더해 사용자 눈으로 검증한 값이다. 새로 짜지 마라.
"""
import html

import settle
import tracker

# 시안이 실제 데이터로 눈 검증한 좌표계다 — W 는 viewBox 의 좌표계라
# 줄이면 그림 전체가 확대되고 `fit()` 이 제목을 더 일찍 자른다.
W, PAD = 940, 16


def esc(s):
    return html.escape(str(s or ""))


def load(conn, root):
    """root 를 뿌리로 하는 이슈 사슬 전체(자손 포함) + 각 이슈의 결정."""
    # 표가 아니라 `issue_task` 뷰를 본다 — 인박스 조각(`kind='idea'`)이
    # 사슬에 붙어 있으면 리포트 그림에 그 제목이 그대로 실린다. 같은 계보를
    # 걷는 `tracker.chain_of`(tracker.py:1262)도 뷰로 자식을 훑고,
    # `test_no_new_raw_list_queries` 가 이 계약을 기계로 강제한다.
    rows = conn.execute("""
      WITH RECURSIVE t(id,parent_id,title,state,lv) AS (
        SELECT id,parent_id,title,state,0 FROM issue_task WHERE id=?
        UNION ALL
        SELECT i.id,i.parent_id,i.title,i.state,t.lv+1
          FROM issue_task i JOIN t ON i.parent_id=t.id)
      SELECT * FROM t ORDER BY lv, id""", (root,)).fetchall()
    chain = [dict(r) for r in rows]
    if not chain:
        return []
    ids = [r["id"] for r in chain]
    q = ",".join("?" * len(ids))
    ds = conn.execute(f"""
      SELECT id,issue_id,seq,title,body,options,default_opt,state,
             answer,answer_opt,answered_by,carried_from,carried_to,created
      FROM issue_decision WHERE issue_id IN ({q}) ORDER BY issue_id, seq""",
                      ids).fetchall()
    by = {}
    for r in ds:
        d = dict(r)
        d["options"] = tracker.decision_options(d)
        by.setdefault(d["issue_id"], []).append(d)
    _resolve_carried(conn, by)
    _resolve_flips(conn, by)
    for r in chain:
        r["decisions"] = by.get(r["id"], [])
        r["kids"] = [x["id"] for x in chain if x["parent_id"] == r["id"]]
    return chain


def _resolve_carried(conn, by):
    """`carried_to` 를 **도착 이슈 번호**(`carried_issue`)로 푼다.

    칸에 든 값은 이슈 id 가 아니라 **결정 id** 다 — `issues.py` 의
    `link_decision_carried(conn, e["id"], new_id)` 가 후속 이슈에 새로 만든
    결정 행의 id 를 묶는다. 안 풀면 그림이 도착지를 모르는 채 화살표를 긋게
    되고, '첫 자식으로 넘어갔다'는 그럴듯한 거짓이 남는다(라이브 실측: 이월
    48건 중 2건이 엉뚱한 이슈에 그려지고 있었다 — 결정 68 은 #249 인데
    #247 에, 129 는 #422 인데 #415 에).

    도착 결정은 **이 사슬 밖일 수 있다** — 결정 129 의 도착 이슈 #422 는
    부모가 #419 라 #398 의 자손이 아니다. 사슬 안에서 만든 색인으로는 못
    풀어서 DB 를 한 번 더 본다. 밴드가 없는 도착지엔 화살표를 못 그으므로
    그 자리는 `_svg` 가 글자로 적는다."""
    tos = sorted({d["carried_to"] for ds in by.values() for d in ds
                  if d.get("carried_to")})
    dest = {}
    if tos:
        q = ",".join("?" * len(tos))
        dest = {r["id"]: r["issue_id"] for r in conn.execute(
            f"SELECT id, issue_id FROM issue_decision WHERE id IN ({q})", tos)}
    for ds in by.values():
        for d in ds:
            # 도착 행이 지워졌으면 None — 없는 곳을 가리키느니 화살표도 글자도
            # 안 낸다(`decisions._carried_to_ref` 가 id 로 물러서는 것과 같은 판단).
            d["carried_issue"] = dest.get(d["carried_to"])


def _resolve_flips(conn, by):
    """사람이 뒤집은 것(이슈 #20794)을 뒤집은 결정의 주소로 푼다 — 결정이면 `flipped_to`(주소 글자), 승인 묶음 속 갈림길이면
    `flipped_subs`([(물음 번호, 주소)]). 세션이 고쳐 남겨 물러난 것(`settle.replaced`)은 사람이 뒤집은 것이 아니라 `replaced_by` 다. 뒤집은 결정은 후속 이슈에 있을 수 있어 사슬이 아니라 DB 에서 찾는다."""
    all_ = {d["id"]: d for ds in by.values() for d in ds}
    if not all_:
        return
    for r in conn.execute("SELECT s.did, s.q, s.kind, s.mode, s.flip_did, d.issue_id, d.seq FROM settled s JOIN issue_decision d ON d.id=s.flip_did"
                          f" WHERE s.did IN ({','.join('?' * len(all_))}) ORDER BY s.did, s.q", list(all_)).fetchall():
        to = f"{r['issue_id']}.{r['seq']}"
        if r["q"]:
            all_[r["did"]].setdefault("flipped_subs", []).append((r["q"], to))
        else:
            all_[r["did"]]["replaced_by" if settle.replaced(r) else "flipped_to"] = to


def _carry_off(dec, by_id):
    """이 그림에 밴드가 없는 이월 도착 이슈 번호 — 안이면(또는 못 풀었으면) None.

    None 이면 화살표가 도착지를 말한다. 번호가 나오면 그을 밴드가 없으니
    부르는 쪽이 글자로 적는다. 셋 중 이것만 정직하다 — 신호를 지우면 이월됐다는
    유일한 증거가 사라지고, 첫 자식에 그으면 거짓이 그대로 남는다."""
    to = dec.get("carried_issue")
    return None if (to is None or to in by_id) else to


def outcome(d):
    """결정의 '귀결' — 이것이 곧 "이쪽/저쪽"의 실체다(spec §3.2). 뒤집힌 것이 먼저다: 누가 정했든 지금은 그 답이 아니다."""
    st = d["state"]
    by = d.get("answered_by") or ""
    if d.get("flipped_to") and st == "answered":
        return ("flipped", f"뒤집혔다 → 결정 {d['flipped_to']}", "↺")
    if st == "carried":
        return ("carried", "다음 이슈로 이월", "→")
    if st == "open":
        return ("open", "아직 열림", "…")
    if st == "expired":
        # 「기본값으로 흘렀다」 는 **기본값이 있을 때만** 참이다. 라이브 사본
        # 실측: expired 71건 중 39건엔 `default_opt` 가 없고(그중 23건은
        # 선택지조차 없다), 그 39건에 기본값을 말하면 없는 것을 고른 것처럼
        # 그리는 게 된다(spec §1.3 — 그림은 이 공백을 숨기지 않는다).
        if d.get("answer_opt") or d.get("default_opt"):
            return ("auto", "기본값으로 흘렀다", "▽")
        return ("auto", "답 없이 닫혔다", "▽")
    if by == "session-decided":
        return ("session", f"세션이 고쳐 남겼다 → 결정 {d['replaced_by']}" if d.get("replaced_by") else "세션이 정했다", "●")
    if by in ("default-auto", "session-default"):
        return ("auto", "기본값으로 흘렀다", "▽")
    if by in ("user", "user-via-session"):
        return ("user", "사용자가 골랐다", "●")
    if by == "backfill":
        # 옛 `[결정 필요]` 로그를 휴리스틱으로 되짚어 심은 행이다
        # (`decisions.backfill`, 답 문구가 "(옛 로그 판정)"). **아무도 안 골랐다** —
        # 라이브 `answered` 35건 중 30건이 이 모양인데 사용자 파랑과 색이 같아,
        # 스트립에서 사람이 고른 것과 바이트 단위로 구분이 안 됐다.
        return ("backfill", "옛 로그에서 되짚었다", "◐")
    return ("answered", "답함", "●")


def _cw(ch, size):
    """글자 하나의 대략 폭 — 한글·전각은 1.0em, 그 외 0.55em."""
    o = ord(ch)
    wide = (0x1100 <= o <= 0x115F or 0x2E80 <= o <= 0xA4CF or
            0xAC00 <= o <= 0xD7A3 or 0xF900 <= o <= 0xFAFF or
            0xFF00 <= o <= 0xFF60)
    return size * (1.0 if wide else 0.55)


def fit(s, maxpx, size):
    """maxpx 안에 들어가게 자르고 넘치면 … 를 붙인다."""
    s = str(s or "")
    acc, out = 0.0, []
    for ch in s:
        w = _cw(ch, size)
        if acc + w > maxpx - size:
            return "".join(out) + "…"
        acc += w
        out.append(ch)
    return "".join(out)


def _lead(r, order, by_id):
    """트리 모양 접두 문자 — └ ├ │ 로 사슬을 잇는다."""
    d, parts = [], []
    cur = r
    while cur["parent_id"] in by_id:
        p = by_id[cur["parent_id"]]
        d.append(p["kids"][-1] != cur["id"])   # 형제가 뒤에 더 있나
        cur = p
    d.reverse()
    for i, more in enumerate(d):
        last = (i == len(d) - 1)
        if last:
            parts.append("├ " if more else "└ ")
        else:
            parts.append("│ " if more else "  ")
    return "".join(parts)


def _svg(chain):
    """결정 흐름도(inline SVG). 결정마다 선택지가 실제로 갈라지는 선으로 그려진다.
    CSP 아래 스크립트가 0이므로 좌표는 파이썬이 전부 계산한다(한글 폭 추정 포함)."""
    by_id = {r["id"]: r for r in chain}
    order, depth = [], {}

    def walk(r, d):
        depth[r["id"]] = d
        order.append(r)
        for k in r["kids"]:
            walk(by_id[k], d + 1)
    walk(chain[0], 0)

    parts, y = [], PAD
    anchors = {}          # 이슈 id -> 밴드 상단 y (이월 화살표 도착점)
    carry_src = []        # (from_y, from_x, to_issue) 이월 화살표

    for r in order:
        d = depth[r["id"]]
        x = PAD + d * 26
        bw = W - x - PAD
        done = (r["state"] == "done")
        col = "var(--dg-done)" if done else "var(--dg-open)"
        anchors[r["id"]] = y

        # 부모와 잇는 선
        if r["parent_id"] in anchors:
            px = PAD + depth[r["parent_id"]] * 26 + 10
            parts.append(f'<path d="M{px} {anchors[r["parent_id"]]+40} '
                         f'V{y+20} H{x}" fill="none" stroke="var(--dg-line)" stroke-width="1"/>')

        # 이슈 밴드
        label = "완료" if done else "열림"
        parts.append(
            f'<rect x="{x}" y="{y}" width="{bw}" height="34" rx="6" '
            f'fill="var(--dg-soft)" stroke="var(--dg-line)"/>'
            f'<rect x="{x}" y="{y}" width="3" height="34" rx="1.5" fill="{col}"/>'
            f'<text x="{x+12}" y="{y+22}" font-size="13" font-weight="600" fill="var(--dg-ink)">'
            f'<tspan fill="var(--dg-dim)" font-weight="500">#{r["id"]}</tspan> '
            f'{esc(fit(r["title"], bw - 90, 13))}</text>'
            f'<text x="{x+bw-12}" y="{y+22}" font-size="11" text-anchor="end" fill="{col}">{label}</text>')
        y += 34

        for dec in r["decisions"]:
            kind, why, _ = outcome(dec)
            dx = x + 24
            y += 14
            # 승계된 결정은 여정의 '중간 홉'이다 — 같은 선택지를 이슈마다 다시 그리지 않고
            # 한 줄로 지나간다. 갈래는 여정이 끝나는 이슈에서 한 번만 편다.
            midhop = bool(dec.get("carried_from")) and bool(dec.get("carried_to"))
            if midhop or (dec.get("carried_to") and kind == "carried"):
                off = _carry_off(dec, by_id)
                tail = (f" — 답을 안 해 #{off} 로 넘어갔다(이 사슬 밖)" if off
                        else " — 답을 안 해 다음 이슈로 넘어갔다")
                parts.append(
                    f'<circle cx="{dx}" cy="{y+7}" r="3" fill="var(--dg-carry)" opacity="0.5"/>'
                    f'<text x="{dx+14}" y="{y+11}" font-size="11.5" fill="var(--dg-dim)">'
                    f'<tspan fill="var(--dg-dim)">결정 {dec["seq"]}</tspan>  '
                    f'{esc(fit(dec["title"], bw - 220, 11.5))}'
                    f'<tspan fill="var(--dg-carry)">{esc(tail)}</tspan></text>')
                carry_src.append((y + 7, dx, dec.get("carried_issue")))
                y += 22
                continue
            # 결정 질문
            parts.append(
                f'<circle cx="{dx}" cy="{y+7}" r="4" fill="var(--dg-bg)" stroke="var(--dg-dim)" stroke-width="1.5"/>'
                f'<text x="{dx+14}" y="{y+11}" font-size="12" fill="var(--dg-ink)">'
                f'<tspan fill="var(--dg-dim)">결정 {dec["seq"]}</tspan>  '
                f'{esc(fit(dec["title"], bw - 150, 12))}</text>')
            top = y + 7
            y += 18

            # 선택지 — 고른 길은 실선, 안 고른 길은 점선.
            # 어느 길로 갔나는 기록의 강도가 셋이다: ① answer_opt ② 끝났고 default_opt 만 있으면
            # 그 기본값으로 굳은 것 ③ 둘 다 없으면 «기록 없음» — 없는 것을 고른 것처럼 그리지 않는다.
            settled = kind not in ("carried", "open")
            pick_i = dec.get("answer_opt")
            via_default = False
            if pick_i is None and settled and dec.get("default_opt"):
                pick_i, via_default = dec["default_opt"], True
            opts = dec["options"] or []
            for i, o in enumerate(opts, 1):
                picked = (pick_i == i)
                is_def = (dec.get("default_opt") == i and not settled)
                if picked:
                    # 세션이 정한 길은 남색이다(spec §3.2) — 사용자 파랑으로
                    # 칠하면 그림이 «누가 정했나»를 못 낸다.
                    # 누가 골랐는지 기록 없는 답(answered)은 흐린 선에 속 빈 고리다 —
                    # 스트립 점·범례 견본과 같은 모양이라야 펼쳐도 «사람이 골랐다» 로
                    # 안 읽힌다(#763). 라이트에선 --dg-auto 와 값이 같아 색만으론 못 가른다.
                    ocol = ("var(--dg-auto)"
                            if (via_default or kind in ("auto", "expired"))
                            else "var(--dg-session)" if kind == "session"
                            else "var(--dg-backfill)" if kind == "backfill"
                            else "var(--dg-dim)" if kind in ("answered", "flipped")
                            else "var(--dg-user)")
                    dash, weight, tcol = "", "600", "var(--dg-ink)"
                else:
                    ocol, dash, weight, tcol = "var(--dg-line)", ' stroke-dasharray="3 3"', "400", "var(--dg-auto)"
                filled = picked and kind not in ("answered", "flipped")
                oy = y + 9
                parts.append(
                    f'<path d="M{dx} {top} V{oy-8} q0 8 8 8 H{dx+18}" fill="none" '
                    f'stroke="{ocol}" stroke-width="{2 if picked else 1}"{dash}/>'
                    f'<circle cx="{dx+22}" cy="{oy}" r="3.5" fill="{ocol if filled else "var(--dg-bg)"}" '
                    f'stroke="{ocol}" stroke-width="1.5"/>'
                    f'<text x="{dx+32}" y="{oy+4}" font-size="11.5" font-weight="{weight}" fill="{tcol}">'
                    f'{esc(fit(o, bw - 200, 11.5))}'
                    + (' <tspan fill="var(--dg-auto)" font-size="10.5">(무응답 시 기본값)</tspan>' if is_def
                       else ' <tspan fill="var(--dg-auto)" font-size="10.5">(답이 없어 기본값으로 굳었다)</tspan>'
                            if (picked and via_default) else '')
                    + '</text>')
                y += 22
                top = oy

            # 귀결
            # 공백을 적는 조건은 **선택지 유무와 무관**하다 — 걸어 둘 선택지가
            # 없다고 공백이 사라지는 게 아니다. `and opts` 가 붙어 있던 동안
            # 라이브 23건이 이 줄 없이 「기본값으로 흘렀다」만 달고 있었고,
            # 16건은 이 줄과 그 문구를 **함께** 달아 스스로를 부정했다.
            if settled and pick_i is None:
                gap = ("어느 선택지로 굳었는지는 기록에 없다" if opts
                       else "선택지도 고른 길도 기록에 없다")
                parts.append(f'<text x="{dx+32}" y="{y+8}" font-size="10.5" fill="var(--dg-auto)">'
                             f'{gap} — 세션이 보태야 채워지는 자리다</text>')
                y += 15
            wcol = {"user": "var(--dg-user)", "session": "var(--dg-session)",
                    "carried": "var(--dg-carry)", "backfill": "var(--dg-backfill)",
                    "open": "var(--dg-open)"}.get(kind, "var(--dg-dim)")
            parts.append(f'<text x="{dx+32}" y="{y+8}" font-size="11" fill="{wcol}" '
                         f'font-weight="{"600" if kind in ("carried","open","user","session") else "400"}">↳ {esc(why)}</text>')
            for n, to in dec.get("flipped_subs", ()):
                y += 15
                parts.append(f'<text x="{dx+32}" y="{y+8}" font-size="11" fill="var(--dg-dim)">↳ 물음 {n} 은 뒤집혔다 → 결정 {to}</text>')
            if kind == "carried" and dec.get("carried_to"):
                carry_src.append((y + 4, dx + 22, dec.get("carried_issue")))
            y += 16
        y += 12

    # 이월 화살표 — 결정에서 **실제 도착 이슈** 밴드로. `kids[0]` 추측은 버렸다
    # (`_resolve_carried` docstring 의 실측 2건이 그 추측의 값이다). 밴드가 없는
    # 도착지는 위에서 이미 글자로 적었으니 여기선 조용히 건너뛴다.
    for (sy, sx, to_issue) in carry_src:
        if to_issue not in anchors:
            continue
        ty = anchors[to_issue]
        tx = PAD + depth[to_issue] * 26
        parts.append(
            f'<path d="M{sx} {sy} C{sx-30} {sy+20} {tx-40} {ty-16} {tx-6} {ty+17}" '
            f'fill="none" stroke="var(--dg-carry)" stroke-width="1.5" stroke-dasharray="4 3"/>'
            f'<path d="M{tx-6} {ty+17} l-7 -3.5 v7 z" fill="var(--dg-carry)"/>')

    h = y + PAD
    svg = (f'<svg viewBox="0 0 {W} {h}" width="100%" '
           f'style="max-width:{W}px;display:block;height:auto" xmlns="http://www.w3.org/2000/svg" '
           f'font-family="-apple-system,BlinkMacSystemFont,Segoe UI,Noto Sans KR,sans-serif">'
           + "".join(parts) + "</svg>")
    return svg          # 범례는 fragment() 가 details 밖에서 한 번만 단다


CSS = """
:root{
  --dg-bg:#fff; --dg-ink:#1a1d21; --dg-dim:#6b7280; --dg-line:#d7dbe0; --dg-soft:#f6f7f9;
  --dg-done:#16a34a; --dg-open:#ea580c; --dg-user:#2563eb; --dg-auto:#6b7280;
  --dg-carry:#d97706; --dg-session:#1e3a8a; --dg-backfill:#0d9488;
}
.dg-legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12px;color:var(--dg-dim);
  margin:0 0 18px}
.dg-legend b{font-weight:600;color:var(--dg-ink)}
.dg-sw{display:inline-block;width:9px;height:9px;border-radius:50%;
  vertical-align:-1px;margin-right:4px}
.dg-row{display:flex;align-items:center;gap:8px;padding:0;border-top:1px solid #eef0f3}
.dg-row:first-child{border-top:0}
.dg-row .dg-lead{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;
  color:var(--dg-line);white-space:pre;flex:none}
.dg-row .dg-iid{font-size:12px;color:var(--dg-dim);flex:none;min-width:38px}
.dg-row .dg-ttl{font-size:13px;flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.dg-row .dg-dots{flex:none;display:flex;gap:3px;align-items:center}
.dg-dot{width:8px;height:8px;border-radius:50%;display:inline-block}
.dg-dot.dg-user{background:var(--dg-user)} .dg-dot.dg-auto{background:var(--dg-auto)}
.dg-dot.dg-carried{background:var(--dg-carry)} .dg-dot.dg-open{background:var(--dg-open)}
.dg-dot.dg-expired{background:var(--dg-auto)}
/* 출처를 모르는 잔여 버킷 — 사용자 파랑을 주면 사람이 고른 것으로 읽히고, auto 와 같은
   회색이면 「사람이 안 골랐다」로 읽힌다. 라이트의 --dg-auto 가 글자 대비(#760 A/B ④)로
   --dg-dim 과 같은 값이 된 뒤로는 색으로 못 가른다 — 8px 점이라 모양(속 빈 고리)으로
   가른다. 범례 견본(.dg-sw.dg-ring)은 사슬에 이 점이 있을 때만 _legend() 가 단다. */
.dg-dot.dg-answered,.dg-sw.dg-ring{background:transparent;box-shadow:inset 0 0 0 2px var(--dg-dim)}
/* 옛 로그에서 되짚은 행 — 사용자 파랑과도 세션 남색과도 갈려야 한다 */
.dg-dot.dg-backfill{background:var(--dg-backfill)}
/* 세션이 정했다(spec §3.2) — outcome() 이 새로 가른 귀결이라, 색을 안 주면
   스트립의 점이 배경 없이 사라진다. */
.dg-dot.dg-session{background:var(--dg-session)}
/* 사람이 뒤집었다(이슈 #20794) — 지금은 그 답이 아니라 속을 비우고, 「기록 없음」 고리와는 점선으로 가른다 */
.dg-dot.dg-flipped,.dg-sw.dg-flipped{box-sizing:border-box;background:transparent;border:2px dotted var(--dg-dim)}
.dg-row .dg-st{flex:none;font-size:11px;min-width:30px;text-align:right}
.dg-st.dg-done{color:var(--dg-done)} .dg-st.dg-open{color:var(--dg-open)}
.dg-fold{border:1px solid var(--dg-line);border-radius:10px;background:var(--dg-bg);overflow:hidden}
.dg-fold > summary{list-style:none;cursor:pointer;padding:0;display:block}
.dg-fold > summary::-webkit-details-marker{display:none}
.dg-fold .dg-bar{display:flex;align-items:center;gap:10px;padding:9px 14px;
  border-bottom:1px solid var(--dg-line);background:var(--dg-soft);font-size:12px;color:var(--dg-dim)}
.dg-fold .dg-bar b{color:var(--dg-ink);font-size:13px}
.dg-fold .dg-bar .dg-sp{flex:1}
.dg-fold .dg-bar .dg-hint::before{content:"▾ 접기 — 사슬 한눈에 보기"}
.dg-fold:not([open]) .dg-bar .dg-hint::before{content:"▸ 펼치기 — 결정 갈래까지 보기"}
.dg-fold .dg-bar .dg-hint{font-size:11.5px;color:var(--dg-user);white-space:nowrap}
.dg-fold .dg-strip{padding:0}
/* 펼치면 스트립을 감춘다 — 그림의 이슈 밴드가 같은 목록이라 둘을 함께 두면 중복이다.
   접힘=스트립(사슬 한눈에) · 펼침=그림(갈래까지)로 역할이 갈린다. */
.dg-fold[open] .dg-strip{display:none}
.dg-fold .dg-svgwrap{padding:14px}
.dg-fold .dg-row{padding:6px 14px}
.dg-fold .dg-row .dg-ttl{font-size:12.5px}
/* 다크(#760 SYS-D) — 리포트는 다크를 OS 어두움 질의로만 가르는데(diff_report 의
   CSS 가 같은 방식이다) 이 조각엔 그 블록이 없어서, 범례 굵은 글자가 짙은 잉크 그대로
   다크 바탕 위 1.12:1 이었고 그림 상자는 흰 카드로 튀었다. 값은 diff_report 다크 팔레트
   (바탕·카드·글자·흐린 글자·선)와 맞췄고, 글자로도 쓰이는 색 토큰은 다크 바탕·옅은 바탕
   둘 다에서 4.5:1 을 넘긴다(tests/test_ux_r3_p2.py 가 대비를 잰다). auto 는 라이트처럼
   흐린 쪽이다 — 안 고른 길이 고른 길보다 먼저 읽히면 안 된다.
   셸 화면은 뿌리 `data-scheme`(이슈 #20317)을 따르고, 그 속성이 없는 결과 리포트(판단 22 — `diff-report` 가 API 로 이 조각을
   받아 싣는다)는 OS 질의 폴백이 같은 값을 건다. 두 덩이는 같은 선언이다(`tests/test_ux_r3_p2.py`). */
:root[data-scheme=dark]{
  --dg-bg:#0d1117; --dg-ink:#e6edf3; --dg-dim:#9198a1; --dg-line:#3d444d; --dg-soft:#151b23;
  --dg-done:#3fb950; --dg-open:#f0883e; --dg-user:#4493f8; --dg-auto:#7d8590;
  --dg-carry:#d29922; --dg-session:#a5b4fc; --dg-backfill:#2dd4bf;
}
:root[data-scheme=dark] .dg-row{border-top-color:#21262d}
@media (prefers-color-scheme:dark){
:root:not([data-scheme]){
  --dg-bg:#0d1117; --dg-ink:#e6edf3; --dg-dim:#9198a1; --dg-line:#3d444d; --dg-soft:#151b23;
  --dg-done:#3fb950; --dg-open:#f0883e; --dg-user:#4493f8; --dg-auto:#7d8590;
  --dg-carry:#d29922; --dg-session:#a5b4fc; --dg-backfill:#2dd4bf;
}
:root:not([data-scheme]) .dg-row{border-top-color:#21262d}
}
/* 좁은 폭(#760 G2-16) — viewBox 가 940 이라 폰 326px 칸에 통째로 맞추면 0.35배로 줄어
   13px 제목이 4px 대가 됐다. 그림은 줄이지 않고 최소 폭을 두어 칸 안에서 가로로 민다.
   W(940)를 줄이는 길은 막혀 있다 — 좌표계라 fit() 이 제목을 더 일찍 자른다(W 주석). */
@media (max-width:700px){
.dg-fold .dg-svgwrap{overflow-x:auto}
.dg-fold .dg-svgwrap svg{min-width:640px}
}
"""


def _legend(answered=False, flipped=False):
    """`answered`(누가 골랐는지 기록 없는 답)와 `flipped`(뒤집혔다) 견본은 그 점이 사슬에 있을 때만 단다 —
    옛 잔여 버킷이라 모든 리포트에 달면 설명할 점이 없는 칸이 는다."""
    return ('<div class="dg-legend">'
            '<span><i class="dg-sw" style="background:var(--dg-user)"></i>'
            '<b>사용자가 골랐다</b></span>'
            '<span><i class="dg-sw" style="background:var(--dg-session)"></i>'
            '세션이 정했다</span>'
            '<span><i class="dg-sw" style="background:var(--dg-backfill)"></i>'
            '옛 로그에서 되짚었다</span>'
            '<span><i class="dg-sw" style="background:var(--dg-auto)"></i>'
            '사람이 안 골랐다</span>'
            + ('<span><i class="dg-sw dg-ring"></i>누가 골랐는지 기록 없음</span>'
               if answered else '')
            + ('<span><i class="dg-sw dg-flipped"></i>뒤집혔다</span>' if flipped else '')
            + '<span><i class="dg-sw" style="background:var(--dg-carry)"></i>'
            '다음 이슈로 이월</span>'
            '<span><i class="dg-sw" style="background:var(--dg-open)"></i>'
            '아직 열림</span>'
            '</div>')


def fragment(conn, root, *, fold="open", skip_said=False):
    """리포트·이슈 화면이 그대로 박을 조각. 결정도 후속도 없으면 None 을 낸다.

    접힘=스트립(사슬 한눈에), 펼침=SVG 갈래. 접기 단위를 이슈가 아니라 그림
    전체로 두는 이유는 이월 곡선이 이슈 사이를 넘나들기 때문이다 — 이슈별로
    쪼개면 그 화살표가 끊긴다."""
    chain = load(conn, root)
    if not chain:
        return None
    if skip_said:       # 리포트가 「시킨 말과 다르게 한 것」 절에 이미 실은 것(이슈 #20836) — 뿌리 이슈 몫만이다
        ids = tracker.talk_ids(conn, root)
        lines = conn.execute(f"SELECT did, kind, flip_did FROM settled WHERE issue_id IN ({','.join('?' * len(ids))})", ids).fetchall()
        # 그 줄과 사람이 뒤집은 결정(`flip_did`) — 절이 줄의 지금 상태를 말한다. 다시 뒤집어 물러난 뒤집기(`settleflip._supersede`, 종류 없음)도 따라간다
        told = {did for r in lines if r["kind"] == "said" for did in (r["did"], r["flip_did"]) if did}
        while more := {r["did"] for r in lines if not r["kind"] and r["flip_did"] in told} - told:
            told |= more
        for r in chain:
            r["decisions"] = [d for d in r["decisions"] if d["id"] not in told]
    nd = sum(len(r["decisions"]) for r in chain)
    if nd == 0 and len(chain) == 1:
        return None          # 그릴 것이 없다 — 절을 통째로 안 그린다(spec §3.3)
    by_id = {r["id"]: r for r in chain}
    order = []

    def walk(r):
        order.append(r)
        for k in r["kids"]:
            walk(by_id[k])
    walk(chain[0])

    ncar = sum(1 for r in order for d in r["decisions"]
               if d["state"] == "carried")

    rows = []
    for r in order:
        done = (r["state"] == "done")
        dots = "".join(f'<i class="dg-dot dg-{outcome(d)[0]}"></i>'
                       for d in r["decisions"])
        rows.append(
            f'<div class="dg-row" style="display:flex;align-items:center;gap:8px">'
            f'<span class="dg-lead">{_lead(r, order, by_id)}</span>'
            f'<span class="dg-iid">#{r["id"]}</span>'
            f'<span class="dg-ttl">{esc(r["title"])}</span>'
            f'<span class="dg-dots">{dots}</span>'
            f'<span class="dg-st {"dg-done" if done else "dg-open"}">'
            f'{"완료" if done else "열림"}</span></div>')

    bar = (f'<div class="dg-bar"><b>결정 흐름</b>'
           f'<span>이슈 {len(order)}건 · 결정 {nd}건'
           + (f' · 그중 {ncar}건이 다음 이슈로 넘어갔다' if ncar else '') +
           f'</span><span class="dg-sp"></span><span class="dg-hint"></span></div>')

    kinds = {outcome(d)[0] for r in order for d in r["decisions"]}
    h = (_legend("answered" in kinds, "flipped" in kinds)
         + f'<details class="dg-fold"{" open" if fold == "open" else ""}>'
           f'<summary>{bar}'
           f'<div class="dg-strip">{"".join(rows)}</div></summary>'
           f'<div class="dg-svgwrap">{_svg(chain)}</div></details>')
    return {"html": h, "css": CSS, "issues": len(chain), "decisions": nd}

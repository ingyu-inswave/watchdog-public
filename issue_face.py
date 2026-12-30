"""이슈 상세 정보 면의 작은 사실(이슈 #20621 판 3) — DB 와 파일을 읽어 값만 낸다. 그리는 것은 부른 쪽이다.

`report_facts` 는 리포트 행의 「확인됨 a/n · 확인 못 한 것 u」와 「내 할 일 n」(결정 17), `result_line` 은 닫힌 이슈의 결과 한 문장
(결정 16), `code_state` 는 그 이슈의 코드가 어디까지 왔는지(결정 13)다. `issues`·`next_view` 를 import 하지 않는다."""
import html
import re
import sys

import boxreport
import codestage as cs
import issue_report
import tracker

HEAD_BYTES = 65536          # 확인 수 줄은 판정 카드 안이라 파일 앞쪽에 있다 — 리포트는 몇 MB 라 통째로 안 읽는다
RESULT_MAX = 200
_SUMLINE = re.compile(r'<div class="sumline">(.*?)</div>', re.S)
_TAG = re.compile(r"<[^>]+>")
_OK = re.compile(r"확인됨 (\d+)/(\d+)")
_UN = re.compile(r"확인 못 한 것 (\d+)")


def _sumline(iid, rid):
    """저장된 리포트의 (확인됨, 전체, 확인 못 한 것, API 세션의 리포트인데 독립 확인이 없나). 파일이 없거나 줄이 없거나 글이 다르면 앞 셋이
    None. API 세션의 리포트는 첫 줄이 관제소가 센 것이다(`boxreport`). 이 콘솔에 있는 파일만 읽는다 — 팀 서버에서 새로 받지 않는다."""
    try:
        with open(issue_report.path_for(iid, rid), "rb") as f:
            raw = f.read(HEAD_BYTES)
    except OSError:
        return None, None, None, False
    strip, _rest = boxreport.split(raw)
    head = (raw if strip is None else strip).decode("utf-8", "replace")
    m = _SUMLINE.search(head)
    text = html.unescape(_TAG.sub("", m.group(1))) if m else ""
    ok = _OK.search(text)
    if not ok:
        return None, None, None, raw.startswith(boxreport.HEAD)
    un = _UN.search(text)
    return int(ok.group(1)), int(ok.group(2)), int(un.group(1)) if un else 0, False


def report_facts(conn, iid, reports, *, read=1):
    """{리포트 id: {"ok", "n", "un", "todo", "first"}} — `reports` 는 새것부터(`tracker.reports_for`)다. 파일은 앞 `read` 건만
    읽고 나머지의 확인 수는 None 이다. `todo` 는 그 리포트의 안 끝난 「당신이 할 일」 수, `first` 는 그 첫 행의 id(링크의 착지)다. API 세션의
    리포트인데 독립 확인이 없으면 `none` 이 참이고, 그 밖에는 그 칸이 없다."""
    reports = list(reports or [])
    if not reports:
        return {}
    ids = [int(r["id"]) for r in reports]
    todos = {row[0]: (row[1], row[2]) for row in conn.execute(
        "SELECT report_id, COUNT(*), MIN(id) FROM human_todo WHERE done_at IS NULL"
        f" AND report_id IN ({','.join('?' * len(ids))}) GROUP BY report_id", ids)}
    out = {}
    for i, rid in enumerate(ids):
        ok, n, un, none = _sumline(iid, rid) if i < read else (None, None, None, False)
        todo, first = todos.get(rid, (0, None))
        out[rid] = {"ok": ok, "n": n, "un": un, "todo": todo, "first": first, **({"none": True} if none else {})}
    return out


def _one_line(text):
    """첫 뜻 있는 줄의 빈칸을 모으고 `RESULT_MAX` 글자에서 끊는다."""
    line = next((s for s in (" ".join(x.split()) for x in text.splitlines()) if s), "")
    return line if len(line) <= RESULT_MAX else line[:RESULT_MAX].rstrip() + "…"


def _tagged(conn, iid, *tags):
    """머리표가 `tags` 가운데 하나인 가장 늦은 기록의 글(머리표를 뗀 한 줄). 글이 빈 기록은 건너뛴다. 없으면 빈 글."""
    where = " OR ".join("substr(text,1,?)=?" for _ in tags)
    args = [int(iid)]
    for t in tags:
        args += [len(t) + 2, f"[{t}]"]
    for row in conn.execute(f"SELECT text FROM issue_log WHERE issue_id=? AND ({where}) ORDER BY id DESC", args):
        line = _one_line(row[0].split("]", 1)[1])
        if line:
            return line
    return ""


def result_line(conn, row):
    """닫힌 이슈의 결과 한 문장 — 끝난 방식(`end_kind`)과 같은 머리표의 가장 늦은 기록이 먼저고, 없으면 `[완료]`,
    `[인계]`·`[절단]`, 최신 리포트의 판정 차례다. 셋 다 없거나 열린 이슈면 빈 글."""
    if row["state"] != "done":
        return ""
    iid = int(row["id"])
    kind = (row["end_kind"] if "end_kind" in row.keys() else "") or ""
    for tags in ((kind,) if kind else ()), ("완료",), ("인계", "절단"):
        line = _tagged(conn, iid, *tags) if tags else ""
        if line:
            return line
    rep = conn.execute("SELECT verdict FROM issue_report WHERE issue_id=? ORDER BY id DESC LIMIT 1", (iid,)).fetchone()
    return _one_line(rep[0] or "") if rep else ""


# ── 코드 ──

_DONE_VERB = {cs.CHECK: "배포", cs.PUSH: "push", cs.GATE: "머지"}      # 끝 단계 → 쓸 수 있게 된 일
# 끝난 요청은 머지 큐 기본 목록에 최근 것만 실린다 — 그 행이 든 쪽으로 보낸다(이슈 #20252). 실패는 해소되기 전까지 활성 쪽이다
_CLOSED_REQ = ("merged", "canceled")


def _stamp(at, now):
    """오늘이면 「23:08」, 아니면 「12-18 23:08」. 못 읽으면 빈 글 — 요일은 한 주가 지나면 어느 날인지 모른다."""
    hm = cs.hm(at)
    return hm if not hm or at[:10] == now.date().isoformat() else f"{at[5:10]} {hm}"


def code_row(item, req, now):
    """`codestage` 의 저장소별 판정에 화면이 더 쓰는 값을 얹는다 — `text`(진단에 설 한 줄), `when`(코드 줄 끝의 시각, 까닭에 이미 있으면
    빈 글), `queue`(머지 큐의 그 행). `req` 는 판정한 머지 요청 행이다."""
    pan, rid = int(req.get("pan") or 0), int(req["id"])
    if item["k"] == "ok":
        at = _stamp(item.get("at") or "", now)
        text = (f"판 {pan} 까지 " if pan else "") + f"{cs.USABLE} — {item['label']} {at + ' ' if at else ''}{_DONE_VERB.get(item['end'], '머지')}"
    else:
        text = f"{item['word']} — {item['det']}"
    at = next((s[3] for s in reversed(item.get("steps") or ()) if s[0] == item["k"] and s[3]), "")
    when = _stamp(at, now) if cs.hm(at) not in item["det"] else ""
    return dict(item, text=text, when=when, queue="/merge" + (f"?all=1&at={rid}" if req["state"] in _CLOSED_REQ else "") + f"#mq{rid}")


def _spoken(item, bands):
    """머지 띠가 이 판정을 이미 말하나 — 「머지됨」 띠는 그 뒤의 실패(배포·push 전 시험)를 말하지 않는다."""
    b = next((b for b in bands if int(b["rid"]) == item["rid"]), None)
    return b is not None and not (b["state"] == "merged" and item["k"] == "fail")


def code_state(conn, iid, now, *, bands=()):
    """그 이슈의 코드가 어디까지 왔나 — `{"now", "line": [행], "facts": [행]}`(행은 `code_row`). `line` 은 안 끝났거나 실패해 「지금 할 일」
    아래에 설 저장소, `facts` 는 진단에 설 저장소(쓸 수 있음·단계 모름·머지 띠가 이미 말하는 것)다. bands: 그 화면에 선 머지 띠
    (`merge_progress.issue_bands`). 머지 요청이 없으면 재지 않고 None, 셈이 터지면 None 이고 까닭은 stderr 한 줄이다."""
    try:
        reqs = {int(r["id"]): r for r in tracker.merge_reqs_for(conn, iid)}
        if not reqs:
            return None
        import codestage_facts      # 늦은 import — 머지 요청이 있는 이슈를 열 때만 싣는다
        stage = codestage_facts.for_issues(conn, [iid], now).get(int(iid))
        if not stage:
            return None
        line, facts = [], []
        for it in stage["items"]:
            row = code_row(it, reqs.get(it["rid"]) or {"id": it["rid"], "state": ""}, now)
            if it["fix"] in ("deploy", "back"):      # 제 쪽의 그 기록 줄로 간다
                row["log"] = _deploy_log(conn, iid, it["repo"])
            (facts if it["k"] in ("ok", "none") or _spoken(it, bands) else line).append(row)
        if not stage["items"]:      # 요청을 모두 취소했다 — 코드가 할 일은 없으니 사실로만 적는다
            facts.append(code_row({"k": "none", "word": stage["word"], "det": stage["det"], "steps": (), "rid": max(reqs)},
                                  reqs[max(reqs)], now))
            if not stage["det"]:
                facts[0]["text"] = stage["word"]
        return {"now": now, "line": line, "facts": facts}
    except Exception as e:  # noqa: BLE001 — 단계 셈 하나가 머리 줄을 죽이면 안 된다
        print(f"[issue_face] 단계 셈 실패(#{iid}): {type(e).__name__}: {' '.join(str(e).split())}", file=sys.stderr, flush=True)
        return None


def _deploy_log(conn, iid, repo):
    """그 저장소의 마지막 `[배포]`·`[배포 실패]`·`[배포 되돌림]` 기록의 id, 없으면 None."""
    r = conn.execute("SELECT MAX(id) FROM issue_log WHERE issue_id=? AND (text LIKE ? OR text LIKE ? OR text LIKE ?)",
                     (int(iid), f"[배포] {repo} —%", f"[배포 실패] {repo} —%", f"[배포 되돌림] {repo} —%")).fetchone()
    return r[0]

"""주간 현황 4블록 조립(순수). 발송·DB 는 weekly_report.py 몫."""
import datetime as _dt

import reserve
import tracker

KIND_ORDER = {"urgent": 0, "dated": 1, "unblock": 2, "normal": 3}


def _fmt(r):
    kind = r.get("kind") or "normal"
    bits = [f"[{tracker.KIND_LABEL.get(kind, kind)}] #{r['id']} {r['title']}"]
    meta = [x for x in (r.get("requester") or None,
                        f"약속 {r['promised']}" if r.get("promised") else None,
                        f"마감 {r['due']}" if r.get("due") else None) if x]
    if meta:
        bits.append(f"({', '.join(meta)})")
    return "- " + " ".join(bits)


def build_report(rows, last_logs, today):
    d = _dt.date.fromisoformat(today)
    week_ago = (d - _dt.timedelta(days=7)).isoformat()
    done = [r for r in rows if r["state"] == "done"
            and (r.get("done_at") or "")[:10] >= week_ago]
    booked = {r["id"] for r in rows if reserve.row_date(r)}     # 예약은 그날까지 안 움직인다 — 보류와 함께 「막힘」에 선다
    doing = [r for r in rows if r["state"] == "doing" and r["id"] not in booked]
    queued = sorted([r for r in rows if r["state"] == "open" and r["id"] not in booked],
                    key=lambda r: (KIND_ORDER.get(r.get("kind") or "normal", 3),
                                   r.get("due") or r.get("promised") or "9999",
                                   r["id"]))
    hold = [r for r in rows if r["state"] == "hold" or r["id"] in booked]

    def block(title, items, fmt):
        lines = [f"## {title}"]
        lines += [fmt(r) for r in items] if items else ["없음."]
        return "\n".join(lines)

    def q_fmt(r):
        return _fmt(r) + (" [4주+]" if tracker.is_stale(r, day=today) else "")

    def h_fmt(r):
        notes = [x for x in (reserve.state_word(r) if r["id"] in booked else "", last_logs.get(r["id"])) if x]
        return _fmt(r) + (f" — {' · '.join(notes)}" if notes else "")

    body = "\n\n".join([
        block("완료(최근 7일)", done, _fmt),
        block("진행 중", doing, _fmt),
        block("대기열(순서대로)", queued, q_fmt),
        block("막힘", hold, h_fmt)])
    return f"주간 업무 현황 ({d.month}/{d.day})", body + "\n"

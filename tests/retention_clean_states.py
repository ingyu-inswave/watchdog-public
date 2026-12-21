"""보관 현황 비우기 화면의 상태를 한 벌씩 그려 내는 시험 도우미(이슈 #20588) — 지우는 자리와 옮기는 자리가 같은 장면을 쓴다.

목록·기록 파일은 손으로 짓지 않고 `op_plan`→`run_plan`→`op_apply`→`run_apply` 를 지나서 만든다(자리 칸이 파일을 거쳐 화면까지
가는 길이 함께 재어진다). 시계는 `NOW` 로 세우고 자리·디스크·유닛은 대역이다.
"""
import datetime as dt
import re
import time

import retention
import retention_clean as rc
import retention_clean_page as page
import retention_page

NOW = dt.datetime(2026, 12, 21, 15, 24).timestamp()
TOK = "tok"
GB = 10 ** 9
HDD = "/mnt/hdd"


def _plan(**kw):
    todo = [{"key": f"k{i}", "path": f"/p/k{i}", "label": f"이름{i}", "bytes": (20 - i) * GB, "age_days": 8.0, "kind": "보통"}
            for i in range(4)]
    return {"criteria": ["기준 한 줄"], "exact": [("K", 7)], "todo": todo, "over": {"n": 2, "bytes": 3 * GB},
            "kept": [{"key": "f1", "label": "남의 것", "bytes": GB, "why": "쓰는 중", "why_key": "foreign"}],
            "kept_counts": {"기준 나이 안": 7}, "early": {"n": 3, "bytes": GB, "by_horizon": {"n": 1, "bytes": GB}},
            "unseen": 2, "blocked": "", **kw}


ZERO = {"todo": [], "over": {"n": 0, "bytes": 0}, "unseen": 0}


class Scene:
    """자리 하나(`cj`)를 세우고 상태마다 화면을 낸다. `spec` 은 `make_place` 에 더할 칸(옮기는 자리면 `clean_verb`·`clean_to`)."""

    def __init__(self, monkeypatch, tmp_path, **spec):
        self.mp, self.tmp = monkeypatch, tmp_path
        self.plan, self.job, self.alive = _plan(), True, False
        self.results, self.res = {}, {}
        self.why = "/mnt/hdd/자리/{key}.20261221-152610/data" if spec else ""
        self.place = retention.make_place("cj", {
            "label": "보관 자리", "path": str(tmp_path), "runner": "batch:cj-sweep", "owner": "시험", "disposal": "비우기",
            "clean": {"plan": lambda *a, **k: self.plan, "apply": self._apply, "lock": lambda: str(tmp_path / "없는 잠금")},
            **spec}, source="core")
        self.ledger = [self.place]
        rows = {"/": {"path": "/", "pct": 85, "used": 1700 * GB, "size": 2100 * GB, "avail": 300 * GB},
                HDD: {"path": HDD, "pct": 57, "used": 570 * GB, "size": 1000 * GB, "avail": 430 * GB}}
        mount = lambda p: HDD if str(p).startswith(HDD) else "/"  # noqa: E731
        for obj, name, val in (
                (time, "time", lambda: NOW), (retention, "places", lambda errors=None: self.ledger),
                (retention, "job_views", lambda pl: {"cj": {"enabled": self.job, "name": "비우기 잡", "href": "/batch"}}),
                (retention, "next_at", lambda p, now: dt.datetime(2026, 12, 22, 4, 10)),
                (retention, "_load_plugins", lambda: None), (retention, "_mount_of", mount),
                (retention, "df_row", lambda p: rows[mount(p)]),
                (rc, "SPAWN", lambda argv, unit: (True, "")), (rc, "unit_alive", lambda unit: self.alive)):
            monkeypatch.setattr(obj, name, val)
        self._no = 0
        monkeypatch.setattr(rc, "new_list_id", self._list_id)

    def _list_id(self, key, now):
        self._no += 1
        return f"{key}-20261221-152400-{self._no:04x}"

    def _apply(self, items, *, on_item):
        for k in items:
            result, why = self.results.get(k, ("removed", self.why.format(key=k)))
            if result:
                on_item(k, result, why, 5 * GB)
        return self.res

    # ── 목록 ──
    def planning(self):
        return rc.op_plan("cj")[0].rsplit("/", 1)[1]

    def ready(self, **plan):
        self.plan = _plan(**plan)
        lid = self.planning()
        rc.run_plan("cj", lid)
        return lid

    def edit(self, lid, **kw):
        rc.write_list({**rc.read_list(lid), **kw})
        return lid

    def list(self, lid):
        return page.handle_get(f"/retention/clean/cj/{lid}", TOK, now=NOW)[1]

    # ── 확인 ──
    def confirm(self, lid, skip="", refused=""):
        return page.confirm_page(TOK, {"key": "cj", "list": lid, "skip": skip}, refused=refused)

    # ── 기록 ──
    def apply(self, results=None, res=None, skip=(), end=True):
        """목록을 새로 재 지우고(옮기고) 기록 번호를 낸다. `results` 는 {키: (결과, 까닭)}, `end` 가 거짓이면 끝 줄 없이 멈춘다."""
        self.results, self.res = results or {}, res or {}
        no = int(rc.op_apply("cj", self.ready(), skip)[0].rsplit("/", 1)[1])
        if end:
            rc.run_apply(no)
        else:
            for k, (result, why) in self.results.items():
                rc.append({"no": no, "kind": "item", "key": k, "result": result, "why": why, "bytes": 5 * GB})
        return no

    def record(self, no, now=NOW):
        return page.handle_get(f"/retention/cleaned/{no}", TOK, now=now)[1]

    def ledger_page(self, now=NOW):
        return retention_page.render(now=now, token=TOK)


def every_state(s):
    """{상태 이름: 화면 HTML} — 목록 여덟, 확인 다섯, 기록 일곱, 보관 현황 넷."""
    out = {}
    moved = ("removed", s.why.format(key="k0"))
    out["보관 현황 · 기록 없음"] = s.ledger_page()
    out["목록 · 재는 중"] = s.list(s.planning())
    out["목록 · 선 목록"] = s.list(s.ready())
    out["목록 · 10분 지남"] = s.list(s.edit(s.ready(), ready_at=NOW - 601))
    out["목록 · 0개"] = s.list(s.ready(**ZERO))
    out["목록 · 재기 멈춤"] = s.list(s.edit(s.ready(), status="failed", err="까닭"))
    out["목록 · 재기 시간 상한"] = s.list(s.edit(s.planning(), started_at=NOW - 3600))
    out["목록 · 보호 목록 실패"] = s.list(s.ready(blocked="docker 없음"))
    out["목록 · 이미 씀, 번호 없음"] = s.list(s.edit(s.ready(), status="used"))
    lid = s.ready()
    s.job = False
    out["목록 · 정리 잡 꺼짐"] = s.list(lid)
    out["보관 현황 · 정리 잡 꺼짐"] = s.ledger_page()
    s.job = True
    out["확인 · 그대로"] = s.confirm(lid)
    out["확인 · 뺀 것 있음"] = s.confirm(lid, skip="1")
    out["확인 · 모두 뺌"] = s.confirm(lid, skip="0,1,2,3")
    out["확인 · 목록 없음"] = s.confirm("cj-20261221-152400-ffff")
    no = s.apply(end=False)
    out["확인 · 이미 씀"] = s.confirm(f"cj-20261221-152400-{s._no:04x}")
    rc.append({"no": no, "kind": "item", "key": "k0", "result": "removed", "why": moved[1], "bytes": 5 * GB})
    s.alive = True
    out["기록 · 도는 중"] = s.record(no)
    out["보관 현황 · 도는 중"] = s.ledger_page()
    s.alive = False
    out["기록 · 중간에 멈춤"] = s.record(no)
    out["기록 · 끝남"] = s.record(s.apply({"k3": ("gone", ""), "k2": ("kept", "다시 쓰는 중")}, skip=(1,)))
    out["기록 · 일부 실패"] = s.record(s.apply({"k1": ("failed", "권한이 없다")}))
    out["기록 · 물러섬"] = s.record(s.apply(dict.fromkeys(("k0", "k1", "k2", "k3"), ("", "")), {"busy": True}))
    out["기록 · 막힘, 0개"] = s.record(s.apply(dict.fromkeys(("k0", "k1", "k2", "k3"), ("", "")), {"blocked": "보호 목록 실패"}))
    out["기록 · 막힘, 일부 한 뒤"] = s.record(s.apply(dict.fromkeys(("k1", "k2", "k3"), ("", "")), {"blocked": "보호 목록 실패"}))
    s.apply(dict.fromkeys(("k0", "k1", "k2", "k3"), ("gone", "")))
    s.apply()
    out["보관 현황 · 기록 여럿"] = s.ledger_page()
    return out


def markup(s, html):
    """화면 고유의 몸통 HTML — 콘솔 껍데기·CSS·스크립트를 떼고, 도는 때(`ui.ts`)와 임시 경로를 자리표로 바꾼다."""
    title = re.search(r"<title>(.*?)</title>", html)
    body = re.sub(r"<style>.*?</style>", "", html, flags=re.S)
    i = body.find('<div class="rc">')
    if i >= 0:
        body = body[i:body.index("<script", i)]
    body = re.sub(r'<span class="ts".*?</span>', "〈때〉", body)
    return ((title.group(1) + "\n") if title else "") + body.replace(str(s.tmp), "〈자리〉")


VERB = re.compile("지[우울운움웠워]|비[우운]|되돌릴|손댄|닫힌|옮|HDD")


def copy_lines(s, html):
    """화면 글 가운데 지우기·옮기기를 말하는 줄만(겹치는 줄은 한 번) — 글 마디와 읽는 이름(`aria-label`)."""
    text = re.sub(r'<[^>]*?aria-label="([^"]*)"[^>]*>', r"\n[\1]\n", markup(s, html))
    lines = (" ".join(ln.split()) for ln in re.sub(r"<[^>]+>", "\n", text).splitlines())
    return list(dict.fromkeys(ln for ln in lines if VERB.search(ln)))


def copy_sheet(s, states):
    """상태마다 `copy_lines` 를 이은 글 한 장 — `fixtures/retention_clean_delete_copy.txt` 의 꼴."""
    return "\n".join(f"## {name}\n" + "".join(f"{ln}\n" for ln in copy_lines(s, html)) for name, html in states.items())

"""사람이 고를 때만 지우는 자리(`clean_hand`, 이슈 #20846)의 시험 대역 — 가짜 실행기만 있고 아무것도 지우지 않는다.

목록은 두 줄이다: #2003(든 것 셋)과 #1866(`t2003` 을 함께 골라야 한다). 남기는 것도 두 줄이다.
"""
import copy

import retention
import retention_clean as rc

GB = 10 ** 9
HAND = {"lost": "디스크에 깔고 맞춰 둔 것과 안에 남긴 파일이 함께 사라진다.", "age": "닫힌 지"}
CRITERIA = "이슈가 닫힌 지 14일이 지났고, 꺼져 있고, 열린 이슈의 글이 이름을 말하지 않는 가상 PC 와 디스크다."
NOTE = "#2003의 디스크가 이 위에 서 있다 — #2003도 골라야 지울 수 있다"
TODO = [
    {"key": "t2003", "label": "#2003 스튜디오 시험", "bytes": 31_400_000_000, "age_days": 36,
     "parts": [{"kind": "가상 PC", "name": "win11-studio-t2003"},
               {"kind": "디스크", "name": "t2003-os", "bytes": 27_200_000_000},
               {"kind": "디스크", "name": "t2003a", "bytes": 4_200_000_000}]},
    {"key": "t1866", "label": "#1866 설치 시험", "bytes": 15_500_000_000, "age_days": 22,
     "parts": [{"kind": "디스크", "name": "t1866", "bytes": 15_500_000_000}], "needs": ["t2003"], "note": NOTE},
]
KEPT = [
    {"key": "t2663", "label": "#2663 새 디스크", "bytes": 20 * GB, "why": "이슈가 닫힌 지 14일이 안 지났다", "why_key": "early"},
    {"key": "t2647", "label": "#2647 덧씌움", "bytes": 27_600_000_000,
     "why": "다른 가상 PC 가 이 디스크 위에 서 있다 — t2663", "why_key": "under"},
]


def plan_of(**kw):
    return {"criteria": [CRITERIA], "exact": [("기한", "14일")], "todo": copy.deepcopy(TODO), "over": {"n": 0, "bytes": 0},
            "kept": copy.deepcopy(KEPT), "kept_counts": {}, "early": {"n": 0, "bytes": None, "by_horizon": {"n": 0, "bytes": 0}},
            "unseen": 0, "blocked": "", **kw}


def spec(tmp_path, **over):
    return {"label": "가상 PC 디스크", "path": str(tmp_path), "disposal": "비우기", "clean_hand": dict(HAND),
            "clean": {"plan": lambda *a, **k: plan_of(), "apply": lambda items, *, on_item: {},
                      "lock": lambda: str(tmp_path / "vm.lock")}, **over}


def setup(monkeypatch, tmp_path):
    """자리 `vm` 하나를 세운다 → (자리, 부른 것, 고칠 수 있는 상태). 디스크·유닛은 대역이다. 정리 잡이 있는 것처럼 꾸민 대역을
    두어, 손 자리가 그 값을 안 읽는 것까지 잰다."""
    calls = {"apply": [], "spawn": []}
    state = {"plan": plan_of(), "results": {}, "res": {}}

    def apply(items, *, on_item):
        calls["apply"].append(list(items))
        for k in items:
            result, why = state["results"].get(k, ("removed", ""))
            if result:
                on_item(k, result, why, next((t["bytes"] for t in TODO if t["key"] == k), GB))
        return state["res"]

    place = retention.make_place("vm", spec(tmp_path, clean={
        "plan": lambda *a, **k: state["plan"], "apply": apply, "lock": lambda: str(tmp_path / "vm.lock")}), source="core")
    row = {"path": "/", "pct": 83, "used": 1600 * GB, "size": 2000 * GB, "avail": 323_100_000_000}
    for obj, name, val in (
            (retention, "places", lambda errors=None, known=None: [place]), (retention, "job_views", lambda pl: {}),
            (retention, "next_at", lambda p, now: __import__("datetime").datetime(2030, 1, 1, 4, 10)),
            (retention, "_load_plugins", lambda: None), (retention, "df_row", lambda p: dict(row)),
            (retention, "_mount_of", lambda p: "/"),
            (rc, "SPAWN", lambda argv, unit: calls["spawn"].append((argv, unit)) or (True, ""))):
        monkeypatch.setattr(obj, name, val)
    return place, calls, state


def ready(**plan_state):
    lid = rc.op_plan("vm")[0].rsplit("/", 1)[1]
    rc.run_plan("vm", lid)
    return lid

"""앱 안 이름표 자리(이슈 #20594 판 2 고침 1회차) — 진짜 콘솔을 터치 폰 꼴 브라우저로 열어 잰다(`tests/live/app-name.mjs`).

`wdNative.many === true` 일 때 ① 이슈 화면의 작업 탭에는 첫 묶음 머리(「내 차례」) 오른쪽 끝에(폰 단계 껍데기의 첫 단계는 칸 문서가, 보통 화면은 머리의
이름표가 놓는다. 탭 줄은 폭을 다 쓰고 부제는 없다), ② 둘째 단계(머리가 선다)에는 머리 오른쪽에 이름이 서고, 어느 것도 줄 높이를 늘리거나 다른 것을 덮지 않는다.
짧은 이름(집·회사)은 360 에서도 통째로 선다. `many` 가 아니면 아무것도 안 선다. 브라우저가 없으면 건너뛴다."""
import json
import os
import subprocess

import pytest

from test_decpanel_js import PW, needs_browser
from test_phone_top import FIX, live, repo  # noqa: F401 — 시험 콘솔(고정 자료 심기·바깥 연결 막이)을 그대로 쓴다

JS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "live", "app-name.mjs")
needs_js = pytest.mark.skipif(not os.path.isfile(JS), reason="tests/live/app-name.mjs 없음(발행 트리)")
LONG, SHORT = "사무실 타워 관제소 서울 본점 하나", "집"


def _runs(live, tmp_path, runs):
    f = tmp_path / "spec.json"
    f.write_text(json.dumps({"base": live.base, "runs": runs}, ensure_ascii=False), encoding="utf-8")
    p = subprocess.run(["node", JS, str(f)], capture_output=True, text=True, timeout=300,
                       env={**os.environ, "HOME": os.path.expanduser("~"), "PLAYWRIGHT_MODULE": PW})
    assert p.returncode == 0, p.stderr[-3000:]
    return {r["name"]: r for r in json.loads(p.stdout.strip().splitlines()[-1])["runs"]}


@needs_browser
@needs_js
def test_the_name_stands_on_the_first_stage_step_the_head_and_the_plain_issue_head(live, tmp_path):
    runs = []
    for w in (390, 360):
        for tag, nm in (("long", LONG), ("short", SHORT)):
            runs += [dict(name=f"first-{w}-{tag}", w=w, path="/issues", stage=1, many=True, native_name=nm, cell=1),
                     dict(name=f"plain-{w}-{tag}", w=w, path="/issues", stage=0, many=True, native_name=nm)]
        runs += [dict(name=f"first-{w}-one", w=w, path="/issues", stage=1, many=False, native_name="A", cell=1),
                 dict(name=f"plain-{w}-one", w=w, path="/issues", stage=0, many=False, native_name="A"),
                 dict(name=f"plain-{w}-old", w=w, path="/issues", stage=0),
                 dict(name=f"head-{w}-long", w=w, path=f"/issues/{FIX['issue']}", stage=1, many=True, native_name=LONG),
                 dict(name=f"head-{w}-cut", w=w, path=f"/issues/{FIX['issue']}", stage=1, many=True, native_name=LONG, title="제목이 길어서 머리 한 줄에 다 못 들어가는 이슈다 " * 3),
                 dict(name=f"head-{w}-one", w=w, path=f"/issues/{FIX['issue']}", stage=1, many=False, native_name="A")]
    got = _runs(live, tmp_path, runs)
    for w in (390, 360):
        for tag, nm in (("long", LONG), ("short", SHORT)):
            for kind in ("first", "plain"):
                r, one = got[f"{kind}-{w}-{tag}"], got[f"{kind}-{w}-one"]
                if kind == "first":
                    assert r["shell"]["label"] is None and r["shell"]["faces"] == one["shell"]["faces"]      # 하나만 보인다. 탭 높이가 그대로다
                    r, one = r["cell"], one["cell"]
                    assert (r["rowH"], r["docH"]) == (one["rowH"], one["docH"])          # 묶음 머리와 문서 높이가 안 는다
                else:
                    assert r["heights"] == one["heights"] and r["faces"] == one["faces"] and r["row"] == one["row"], (w, r, one)
                    assert r["row"][1] <= r["label"]["box"][1] and r["label"]["box"][3] <= r["row"][3]      # 첫 묶음 머리 안이다(새 줄이 아니다)
                assert r["label"], (kind, w, tag, r)                                   # 이름이 보인다
                if tag == "short":
                    assert r["label"]["text"] == "집"                                  # 짧은 이름은 360 에서도 통째로
                else:
                    assert r["label"]["text"] == LONG                                   # 스무 자까지 다 싣고, 자리가 모자라면 말줄임(CSS)
                assert r["label"]["nm"] == "ab"
                assert r["over"] == [], (kind, w, tag, r["over"])                      # 아무것도 안 덮는다
                assert r["scroll"][0] == r["scroll"][1]                                # 가로 넘침 없음
        for k in ("one", "old"):
            for kind in ("first", "plain"):
                r = got.get(f"{kind}-{w}-{k}")
                if r:
                    assert (r["cell"] if kind == "first" else r)["label"] is None, (kind, w, k)                            # many 가 아니면 아무것도 안 는다
        hd, one = got[f"head-{w}-long"], got[f"head-{w}-one"]
        assert hd["label"] and hd["label"]["nm"] == "head" and hd["heights"][0] == one["heights"][0] and hd["over"] == []
        assert one["label"] is None
        ct = got[f"head-{w}-cut"]                                                      # 말줄임된 제목 — 「…」 까지가 제목이다(이슈 #20750)
        assert ct["title"]["cut"] and ct["label"]["cut"] and ct["label"]["box"][0] >= ct["title"]["right"], (w, ct)
        assert ct["heights"][0] == one["heights"][0]


@needs_browser
@needs_js
def test_the_name_stands_in_the_marked_row_of_the_decisions_and_merge_queue_cells(live, tmp_path):
    """껍데기 첫 단계에 면 줄·요약 줄이 없는 결정·머지 큐는 칸 문서가 제 표지 줄(결정: 칩 줄, 머지 큐: 첫 카드 「줄」 제목줄) 오른쪽에 이름을 놓는다.
    줄 높이·문서 높이는 many=false 와 같고 표지 줄의 글자·칩을 안 덮으며, 껍데기는 이름을 따로 안 보인다(하나만). 현황은 표지가 없어 안 선다."""
    runs = []
    for w in (390, 360):
        for path, key in (("/decisions", "dec"), ("/merge", "mq")):
            for tag, nm in (("long", LONG), ("short", SHORT)):
                runs.append(dict(name=f"{key}-{w}-{tag}", w=w, path=path, stage=1, many=True, native_name=nm, cell=1))
            runs += [dict(name=f"{key}-{w}-one", w=w, path=path, stage=1, many=False, native_name="A", cell=1),
                     dict(name=f"{key}-{w}-old", w=w, path=path, stage=1, cell=1)]
    runs.append(dict(name="infra-390", w=390, path="/infra", stage=1, many=True, native_name=LONG, cell=1))
    got = _runs(live, tmp_path, runs)
    for w in (390, 360):
        for key in ("dec", "mq"):
            one = got[f"{key}-{w}-one"]["cell"]
            assert one["hasRow"] and one["label"] is None
            assert got[f"{key}-{w}-old"]["cell"]["label"] is None
            for tag in ("long", "short"):
                r = got[f"{key}-{w}-{tag}"]
                c = r["cell"]
                assert c["label"], (key, w, tag, c)                                     # 이름이 보인다
                assert c["label"]["nm"] == "ab" and c["over"] == [], (key, w, tag, c["over"])      # 표지 줄의 것을 안 덮는다
                assert (c["rowH"], c["docH"]) == (one["rowH"], one["docH"]), (key, w, tag, c, one)   # 줄·문서 높이가 안 는다
                assert c["scroll"][0] == c["scroll"][1]
                assert r["shell"]["label"] is None                                       # 껍데기와 둘이 보이지 않는다
                if tag == "short":
                    assert c["label"]["text"] == "집"
                else:
                    assert c["label"]["text"] == LONG
    assert got["infra-390"]["cell"]["hasRow"] is False and got["infra-390"]["cell"]["label"] is None      # 현황은 표지가 없다


@needs_browser
@needs_js
def test_the_name_stands_in_the_count_line_of_the_made_view(live, tmp_path):
    """이슈 화면 「만든 순」의 첫 단계는 면 줄(제목 탭 다섯)이 폭을 다 써 이름이 설 자리가 없다 — 칸 문서가 목록 머리 줄(「n건 · 최신 번호부터 …」) 오른쪽에 이름을 놓는다. 작업 탭에서 눌러 넘어와도,
    다시 돌아가도 이름은 하나만 선다(껍데기의 이름표가 늦게 감춰져도 칸이 다시 잰다)."""
    runs = []
    for w in (390, 360):
        runs += [dict(name=f"made-{w}-{tag}", w=w, path="/issues?view=made", stage=1, many=True, native_name=nm, cell=1) for tag, nm in (("long", LONG), ("short", SHORT))]
        runs += [dict(name=f"made-{w}-one", w=w, path="/issues?view=made", stage=1, many=False, native_name="A", cell=1),
                 dict(name=f"tap-{w}", w=w, path="/issues", stage=1, many=True, native_name=SHORT, cell=1, taps=["만든 순"]),
                 dict(name=f"back-{w}", w=w, path="/issues", stage=1, many=True, native_name=SHORT, cell=1, taps=["만든 순", "작업"])]
    got = _runs(live, tmp_path, runs)
    for w in (390, 360):
        one = got[f"made-{w}-one"]["cell"]
        assert one["hasRow"] and one["label"] is None
        for tag in ("long", "short"):
            r = got[f"made-{w}-{tag}"]
            c = r["cell"]
            assert c["label"] and c["label"]["nm"] == "ab" and c["over"] == [], (w, tag, r)
            assert (c["rowH"], c["docH"]) == (one["rowH"], one["docH"]) and c["scroll"][0] == c["scroll"][1]
            assert r["shell"]["label"] is None
        assert got[f"tap-{w}"]["cell"]["label"] and got[f"tap-{w}"]["shell"]["label"] is None, got[f"tap-{w}"]
        assert got[f"back-{w}"]["cell"]["label"] and got[f"back-{w}"]["shell"]["label"] is None and got[f"back-{w}"]["cell"]["over"] == [], got[f"back-{w}"]

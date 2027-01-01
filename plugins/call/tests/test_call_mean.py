"""뜻 줄 읽기와 판정자의 답 접기(이슈 #20871 설계 4.1, 4.2). 진짜 claude 는 안 띄운다."""
import json
import os
import subprocess
import sys
import threading

import pytest

_PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _PLUGIN)
sys.path.insert(0, os.path.dirname(os.path.dirname(_PLUGIN)))    # 핵심
import call_mean  # noqa: E402
from call_mean import Mean, fold, parse  # noqa: E402


def _r(t, k=""):
    return {"t": t, "k": k}


@pytest.mark.parametrize("raw,want", [
    ("네, 전할게요.\n[뜻] 시험을 다시 돌린다\n[넘김]", Mean([_r("시험을 다시 돌린다")], False)),
    ("네.\n[뜻] 시험을 돌린다\n[뜻 위험] 운영에 배포한다\n[넘김]", Mean([_r("시험을 돌린다"), _r("운영에 배포한다", "card")], False)),
    ("화면에서 눌러 주세요.\n[뜻 결정] 「깐다」로 정하려 한다", Mean([_r("「깐다」로 정하려 한다", "pick")], False)),
    ("다시 말해 주세요.\n[뜻] 모름", Mean([], True)),
    ("다시 말해 주세요.\n[뜻] 모름.", Mean([], True)),
    ("다시 말해 주세요.\n[뜻 모름]", Mean([], True)),
    ("네, 전할게요.\n[넘김]", Mean([], False)),
    # 한 줄에 붙어 와도, 꾸밈이나 번호가 붙어도, 넘김이 같은 줄에 와도
    ("네. [뜻] 시험을 돌린다 [뜻] 문서를 고친다 [넘김]", Mean([_r("시험을 돌린다"), _r("문서를 고친다")], False)),
    ("네.\n- [ 뜻 ]: 1. **시험**을 돌린다\n[뜻] 시험을 돌린다", Mean([_r("시험을 돌린다")], False)),
    ("네.\n[뜻] 2시간 뒤에 돌린다\n[뜻]\n[뜻] the person asks to run", Mean([_r("2시간 뒤에 돌린다")], False)),
    ("네.\n[뜻] 모름\n[뜻] 시험을 돌린다", Mean([_r("시험을 돌린다")], False)),
    ("네.\n[뜻] 몇 개 \ufffd쟀는지 묻는다", Mean([_r("몇 개 쟀는지 묻는다")], False)),
    ("네.\n[뜻] 넷\n[뜻] 다섯\n[뜻] 여섯\n[뜻] 일곱", Mean([_r("넷"), _r("다섯"), _r("여섯"), _r("일곱")], False)),    # 넘쳐도 자르지 않는다
    ("네.\n[뜻] " + "가" * 400, Mean([_r("가" * 400)], False)),
    ("네.\n[뜻] " + "가" * 300 + "\n[뜻] " + "나" * 101, Mean([], False)),      # 합이 400자를 넘으면 못 적은 것이다
    ("네, 이따 봬요.\n[뜻] 없음", Mean([], False)),
    ("", Mean([], False)),
])
def test_parse(raw, want):
    assert parse(raw) == want


def test_a_decision_answer_mixed_with_a_request_is_left_out_of_what_is_handed():
    raw = "네.\n[뜻 결정] 「깐다」로 정하려 한다\n[뜻] 시험을 돌린다\n[넘김]"
    assert parse(raw, True).rows == [_r("시험을 돌린다")] and len(parse(raw).rows) == 2
    assert parse("네.\n[뜻 결정] 「깐다」로 정하려 한다\n[넘김]", True).rows == [_r("「깐다」로 정하려 한다", "pick")]     # 그것뿐이면 방이 보고 안 맡긴다


def test_question_carries_both_hearings_only_when_they_differ():
    q = call_mean.question("100부터 뜨고", "백업부터 뜨고")
    assert q.startswith("100부터 뜨고\n") and "백업부터 뜨고" in q
    assert call_mean.question("시험 돌려 줘", "") == "시험 돌려 줘" == call_mean.question("시험 돌려 줘", "시험 돌려줘.")
    assert call_mean.question("시험 돌려 줘", None) == "시험 돌려 줘"


OLD = [_r("까닭을 확인한다"), _r("100%로 배포한다", "card")]


@pytest.mark.parametrize("answer,want", [
    ("1 그대로\n2 그대로", ("same", OLD)),
    ("[뜻] 1 그대로\n[뜻] 2 고침 백업한 뒤 배포한다", ("diff", [_r("까닭을 확인한다"), {"t": "백업한 뒤 배포한다", "was": "100%로 배포한다", "k": "card"}])),
    ("1. 그대로\n2: 고침: 「백업한 뒤 배포한다」", ("diff", [_r("까닭을 확인한다"), {"t": "백업한 뒤 배포한다", "was": "100%로 배포한다", "k": "card"}])),
    ("2 뺌\n1 그대로\n더함 백업을 뜬다", ("diff", [_r("까닭을 확인한다"), {"t": "", "was": "100%로 배포한다", "k": "card"}, {"t": "백업을 뜬다", "was": "", "k": ""}])),
    ("1 그대로\n2 고침 100%로 배포한다.", ("same", OLD)),                     # 글자가 같은 고침은 고침이 아니다
    ("1 그대로\n2 고침 백업을 뜬다\n2 고침 배포한다", ("diff", [_r("까닭을 확인한다"), {"t": "백업을 뜬다", "was": "100%로 배포한다", "k": "card"},
                                                         {"t": "배포한다", "was": "", "k": "card"}])),     # 한 줄을 둘로 가른 것
    ("모름", ("lost", [])),
    ("1 뺌\n2 뺌", ("lost", [])),                                       # 남은 것이 없으면 맡길 것도 없다
    ("1 그대로", ("none", [])),                                         # 빠뜨린 줄이 있으면 못 읽은 것이다
    ("1 그대로\n2 고침", ("none", [])),
    ("1 그대로\n2 그대로\n3 그대로", ("none", [])),
    ("둘 다 맞습니다.", ("none", [])),
    ("1 그대로\n2 고침 " + "가" * 400, ("none", [])),
    ("", ("none", [])),
])
def test_fold(answer, want):
    assert fold(OLD, answer) == want


FAKE = r'''
import json, sys, time
log = open(sys.argv[1], "a")
def out(o): print(json.dumps(o, ensure_ascii=False), flush=True)
for line in sys.stdin:
    log.write(line); log.flush()
    out({"type": "system", "subtype": "init"})
    if "잠잠" in line:
        time.sleep(60)
    for t in ("1 그", "대로\n2 고침 백업한 ", "뒤 배포한다"):
        out({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": t}}})
    out({"type": "result", "subtype": "success", "is_error": False})
'''


@pytest.fixture
def judge(tmp_path):
    (tmp_path / "fake.py").write_text(FAKE)
    procs = []

    def spawn(argv, env, cwd):
        procs.append((argv, subprocess.Popen([sys.executable, str(tmp_path / "fake.py"), str(tmp_path / "in.log")], stdin=subprocess.PIPE,
                                             stdout=subprocess.PIPE, text=True, encoding="utf-8")))
        return procs[-1][1]

    j = call_mean.Judge(spawn=spawn)
    j.procs, j.log = procs, tmp_path / "in.log"
    yield j
    j.close()
    for _, p in procs:
        p.wait(5)


def _compare(j, rows, exact):
    got, ev = [], threading.Event()
    j.compare(rows, exact, lambda *a: (got.append(a), ev.set()))
    assert ev.wait(5)
    return got


def test_judge_is_warm_and_reads_the_answer(judge):
    judge.warm()
    assert len(judge.procs) == 1 and not judge.log.exists()        # 물음 없이 띄우기만 한다
    assert _compare(judge, OLD, "왜 안 됐는지 보고 백업부터 뜨고 배포해") == [("diff", [_r("까닭을 확인한다"), {"t": "백업한 뒤 배포한다", "was": "100%로 배포한다", "k": "card"}])]
    argv = judge.procs[0][0]
    assert argv[argv.index("--model") + 1] == "sonnet" and argv[argv.index("--system-prompt") + 1] == call_mean.JUDGE
    sent = judge.log.read_text()
    assert "[뜻] 2 100%로 배포한다" in sent and "백업부터 뜨고" in sent and "사람의 말" not in sent


def test_judge_reads_the_first_ear_and_the_talk_before(judge):
    """정확한 글의 낱말이 틀렸는지는 그 글만으로는 모른다 — 뜻을 적을 때 읽은 글과 앞 대화를 함께 준다(「진행 중인」이 「유행 중인」으로 바뀌어 간 통화)."""
    got, ev = [], threading.Event()
    judge.compare(OLD, "백업부터 뜨고 배포해", lambda *a: (got.append(a), ev.set()), "100부터 뜨고 배포해", ["사람: 남은 작업 있어?", "너: 하나 남았어요."])
    assert ev.wait(5)
    sent = json.loads(judge.log.read_text().splitlines()[-1])["message"]["content"]
    sent = sent if isinstance(sent, str) else sent[0]["text"]
    order = [sent.index(x) for x in ("너: 하나 남았어요.", "[뜻] 1 ", "빠른 글: 100부터 뜨고 배포해", "정확한 글: 백업부터 뜨고 배포해")]
    assert order == sorted(order) and "머지 큐" in call_mean.JUDGE and "@" not in call_mean.JUDGE


def test_judge_that_does_not_answer_is_none(judge):
    judge.brain.timeout = 0.5
    assert _compare(judge, OLD, "잠잠") == [("none", [])]


def test_closed_judge_is_none(judge):
    judge.close()
    assert _compare(judge, OLD, "배포해") == [("none", [])]

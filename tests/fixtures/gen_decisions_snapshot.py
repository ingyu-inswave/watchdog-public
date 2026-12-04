"""합성 결정 본문 세트를 파서에 태워 스냅샷을 뜬다(이슈 #404, 결정 1083.8).

    python3 tests/fixtures/gen_decisions_snapshot.py [본문 세트] [스냅샷]

인자를 안 주면 이 디렉터리의 `decisions-corpus.txt` 를 읽어 `decisions-snapshot.json` 에 쓴다.
`test_synthetic_corpus_snapshot_matches` 가 같은 함수(`build`)로 대조한다.

**손으로 고치지 마라.** 파서를 바꿔 해석이 달라졌다면 그건 회귀이거나
의도한 개선이다 — 어느 쪽인지 사람이 판단한 뒤 이 스크립트를 다시 돌린다.
라이브 `tracker.db` 와 대조하는 실데이터 판은 개인 쪽(`watchdog-personal` 의 `home` 플러그인 테스트)에 있다.
"""
import json
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(os.path.dirname(_HERE)))
import tracker  # noqa: E402

CORPUS = os.path.join(_HERE, "decisions-corpus.txt")
OUT = os.path.join(_HERE, "decisions-snapshot.json")


def load_corpus(path=CORPUS):
    """`(로그 번호, 이슈 번호, 본문)` 목록. 한 줄이 `<이슈 번호> <본문>` 이고 `#` 줄·빈 줄은 건너뛴다.
    로그 번호는 결정의 순번(1부터)이다. 모양이 틀린 줄은 조용히 버리지 않고 멈춘다."""
    out = []
    with open(path, encoding="utf-8") as f:
        for no, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            issue, _, text = line.partition(" ")
            if not issue.isdigit() or not text.startswith(tracker.DECISION_PREFIX):
                raise ValueError(f"{path}:{no}: `<이슈 번호> {tracker.DECISION_PREFIX} …` 꼴이 아니다")
            out.append((len(out) + 1, int(issue), text))
    return out


def build(entries):
    out = []
    for log_id, issue_id, text in entries:
        d = tracker.parse_decision(text)
        out.append({"log_id": log_id, "issue_id": issue_id,
                    "title": d["title"], "n_options": len(d["options"]),
                    "default_opt": d["default_opt"],
                    "carried_from": d["carried_from"]})
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    src = argv[0] if argv else CORPUS
    dst = argv[1] if len(argv) > 1 else OUT
    out = build(load_corpus(src))
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
        f.write("\n")
    print(f"{len(out)}건 → {dst}")


if __name__ == "__main__":
    main()

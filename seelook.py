"""결정 카드에 단 주소를 올리기 전에 폰 폭으로 열어 본다(이슈 #20827) — 빈 화면이나 깨진 자리가 있으면 카드를 올리지 않는다.

세션은 자기 PC 에서 찍은 캡처로만 시안을 보고 올렸고, 사람은 폰에서 빈 상자를 봤다. `bin/issue-ask` 와 `bin/issue-log`(「[결정 필요]」 글)가
관제소에 닿기 전에 `gate` 를 부른다. 여는 일은 `diff-report/capture look`(Node Playwright)이 맡고, 여기는 무엇을 열지와 무엇을 말할지만 정한다.

- 여는 것: 글 속 주소 가운데 관제소의 격리 문서(`relayproto.isolated_prefix` — `/show/`·`/code/…/preview/`·리포트 첨부·`/screen/`)와 이 머신의
  포트(`config.port_origin`). 작업자 PC 가 루프백으로 적은 제 포트는 관제소가 어느 PC 의 것인지 정하는 몫이라 열지 않는다. 관제소의 보통 화면과 바깥 주소는 열지 않는다. `(사내 전용)` 이 든 칸은 `showreg.card_refusals` 처럼 건너뛴다.
- 막는 것은 `bad`(문서 4xx·5xx, 빈 화면, 빈 iframe, 깨진 그림)뿐이다. Playwright 가 없거나 시한을 넘거나 자격이 없어 못 열었으면 알리기만
  하고 올린다 — 결정을 못 묻게 되는 쪽이 더 나쁘다. 뜻한 빈 자리면 `--no-look "<까닭>"` 으로 건너뛴다."""
import json
import os
import re
import signal
import subprocess
import sys
import urllib.parse

import config
import relayproto

CAPTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "diff-report", "capture")
TIMEOUT = 100           # 초 — 주소가 여럿이어도 카드 하나를 이보다 오래 붙들지 않는다
MAX_URLS = 8            # 한 카드에서 여는 주소의 상한
SKIP_HELP = '--no-look "<까닭>"'
INTERNAL_ONLY_MARK = "(사내 전용)"      # `showreg.INTERNAL_ONLY_MARK` — 그 모듈은 DB 를 끌고 와 세션 명령이 싣지 않는다
# 사람이 누를 수 있는 만큼만 주소다 — 화면의 링크 규칙(`ui._URL_RE`)과 같은 글자에서 끊는다. 조사·괄호·굵은 글 표지가 붙은 주소를 열면 404 가 되어
# 멀쩡한 카드를 막는다.
_CH = r"[^\s<>\"'()「」『』`*·…|가-힣ㄱ-ㆎ]"
_URL = re.compile(rf"https?://{_CH}+|(?<![\w/.:%-])/(?:show|code|issues|screen)/{_CH}+")
_TAIL = ".,;:"
_SHOW = re.compile(r"/show/(?![0-9a-f]{32}/)")       # 열쇠 꼴이 아닌 `/show/…` 는 설명 글이다


def targets(text, base):
    """글 속에서 열어 볼 주소들(나온 차례, 겹침 없이). `base` 는 이 명령이 부르는 관제소 주소다."""
    base = base.rstrip("/")
    roots = [b.rstrip("/") for b in (base, config.cli_link(base), *config.console_bases()) if b]
    out = []
    for seg in (text or "").split(" — "):
        if INTERNAL_ONLY_MARK in seg:
            continue
        for u in _URL.findall(seg):
            u = u.rstrip(_TAIL).split("#", 1)[0]
            path = u if u.startswith("/") else next((u[len(r):] for r in roots if u.startswith(r + "/")), "")
            if path:
                got = base + path if relayproto.isolated_prefix(path) is not None and not _SHOW.match(path) else ""
            else:
                try:
                    p = urllib.parse.urlsplit(u)
                    got = u if config.port_origin(p.scheme, p.netloc) else ""
                except ValueError:
                    got = ""
            if got and got not in out:
                out.append(got)
    return out


def look(urls, timeout=TIMEOUT):
    """`capture look` 을 부른다 → (결과 목록, 못 연 까닭). 까닭이 있으면 목록은 비었다."""
    try:
        p = subprocess.Popen([sys.executable, CAPTURE, "look", "--json", *(x for u in urls for x in ("--url", u))],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop(p)
            return [], f"{timeout}초 안에 다 못 열었다"
        except BaseException:           # Ctrl-C 도 브라우저를 남기지 않는다
            _stop(p)
            raise
        if p.returncode == 0:
            return json.loads(out), ""
        return [], ((err or out).strip().splitlines() or [f"종료 코드 {p.returncode}"])[-1][:200]
    except (OSError, ValueError) as e:
        return [], f"{type(e).__name__}: {e}"[:200]


def _stop(p):
    """`capture`·node 를 함께 끝낸다. node 가 TERM 을 받아야 Playwright 가 브라우저까지 거둔다 — 브라우저는 제 프로세스 그룹에 있다."""
    for sig, sec in ((signal.SIGTERM, 8), (signal.SIGKILL, 5)):
        try:
            os.killpg(p.pid, sig)
        except ProcessLookupError:
            pass
        try:
            p.communicate(timeout=sec)
            return
        except subprocess.TimeoutExpired:
            continue


def gate(text, base, opener=None):
    """→ (거절문 또는 '', 알릴 줄 목록). 거절문이 있으면 부르는 쪽은 올리지 않는다."""
    every = targets(text, base)
    urls, notes = every[:MAX_URLS], []
    if not urls:
        return "", []
    if len(every) > len(urls):
        notes.append(f"주소 {len(every)}개 가운데 앞의 {len(urls)}개만 열어 봤다")
    got, why = (opener or look)(urls)
    if why:
        return "", [f"볼 것을 폰 폭으로 열어 보지 못하고 올린다({why}) — 폰에서 보이는지 직접 확인한다"]
    bad = []
    for r in got:
        if r["verdict"] == "bad":
            bad.append("\n".join([f"- {r['url']}", *(f"    {w}" for w in r["why"])]))
        elif r["verdict"] == "unknown":
            notes.append(f"열어 보지 못했다: {r['url']} ({'; '.join(r['why'])})")
        notes += [f"{r['url']} — {n}" for n in r["notes"]]
    if not bad:
        return "", notes
    return ("카드를 올리지 않았다 — 카드에 단 주소를 폰 폭(390)으로 열어 보니 사람이 볼 수 없는 자리가 있다.\n" + "\n".join(bad)
            + f"\n고친 뒤 같은 명령으로 다시 부른다. 눈으로 보려면 `diff-report/capture look --url <주소> --out <폴더>` 다. 일부러 비운 "
              f"자리(누르면 채우는 틀처럼)면 {SKIP_HELP} 를 더한다."), notes


def stop_if_bad(text, base, skip=None):
    """CLI 의 한 줄 — 막을 것이 있으면 까닭을 찍고 끝낸다(종료 코드 1). `skip` 이 있으면 열지 않는다."""
    if skip:
        return
    refusal, notes = gate(text, base)
    for n in notes:
        print(n, file=sys.stderr)
    if refusal:
        sys.exit(refusal)

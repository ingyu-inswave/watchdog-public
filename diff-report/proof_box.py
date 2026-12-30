"""상자(API 세션) 안의 `proof prompt` 와 `proof wait`(이슈 #20731) — 확인자를 스스로 띄우지 않고 관제소에 청하고, 답을 받아 온다.

상자는 관제소가 확인할 것(요청과 `proof._ITEM_KEYS`)만 보낸다. 사람이 관제소 화면에서 읽고 누르면 상자 밖에서 확인자가 돈다.
결과는 상자가 물을 때 관제소 쪽(`ar_proof`)이 `<자리>/<이슈>-<회차>/` 에 놓는다. `outcome.json` 하나와 확인자의 캡처이고, 상자는 읽기만 한다.

    <증거 자리>/asked.json      이 자리가 청한 이슈와 회차. 어느 답을 읽을지만 정한다

여기서 읽은 판정은 상자가 만드는 리포트의 글일 뿐이다. 관제소는 리포트를 받을 때 제가 둔 것으로 다시 센다(`boxreport`)."""
import json
import os
import re
import sys
import time
import urllib.error

import proof

SEC, MAX_SEC = 600, 1800
POLL_SEC = 5
OK, BAD, USAGE, REFUSED, WAITING = 0, 1, 2, 3, 4
ASKED = 'asked.json'
_SAY = {'asked': '사람이 확인자를 띄울지 아직 정하지 않았다', 'running': '확인자가 아직 돌고 있다'}
AFTER = {'asked': '턴을 마친다. 사람이 정하면 관제소가 이 세션을 깨운다. 그때 `watchdog proof wait` 를 다시 부른다.',
         'running': '확인자가 끝나도 이 세션을 깨우지 않는다. `watchdog proof wait` 를 다시 부른다.'}


def here():
    """상자 안인가. 경계가 아니라 길 고르기다."""
    return os.environ.get('WATCHDOG_DRIVER') == 'api'


def root():
    return os.environ.get('WATCHDOG_PROOF_DIR') or '/run/wd/proof'


def _call(path, data=None):
    """관제소에 한 번 묻는다 → (코드, JSON 사전이나 거절한 까닭). 못 닿으면 코드가 0 이다."""
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        import config
        h = {'Content-Type': 'application/json'} if data is not None else {}
        try:
            with config.cli_request('proof', path, data=data, headers=h, timeout=120) as r:
                code, raw = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, raw = e.code, e.read()
        except (urllib.error.URLError, OSError) as e:
            return 0, f'관제소에 닿지 못했다({e})'
    finally:
        sys.path.pop()
    try:
        got = json.loads(raw)
    except ValueError:
        got = None
    if code == 200:
        return (200, got) if isinstance(got, dict) else (502, '관제소의 답을 못 읽었다')
    why = got.get('error') if isinstance(got, dict) else raw.decode('utf-8', 'replace').strip()
    return code, str(why or f'HTTP {code}')


def _issue(pdir, given):
    n = str(given or '').lstrip('#') or (re.match(r'([0-9]+)-', os.path.basename(os.path.realpath(pdir))) or ['', ''])[1]
    if not re.fullmatch(r'[1-9][0-9]{0,8}', n):
        raise proof.ProofError(['어느 이슈의 확인인지 모른다 — `proof dir --issue <이슈번호>` 로 만든 자리를 쓰거나 --issue 로 준다'])
    return int(n)


def _note(pdir, iid, n):
    with open(os.path.join(pdir, ASKED), 'w', encoding='utf-8') as f:
        json.dump({'issue': iid, 'n': n}, f)


def ask(pdir, widths=None, issue=None):
    """항목표를 재고 관제소에 독립 확인을 청한다 → 종료 코드."""
    iid, doc = _issue(pdir, issue), proof.load_items(pdir)
    proof._warn_where(doc, pdir)
    doc = proof.validate(doc, pdir, widths=widths)
    code, got = _call(f'/issues/{iid}/proof-ask', json.dumps({**proof.ask_doc(doc), **({'widths': list(widths)} if widths else {})}).encode())
    if code != 200:
        print(f'독립 확인을 청하지 못했다: {got}\n그대로 마치면 리포트에 「독립 확인 없음」으로 남는다.', file=sys.stderr)
        return BAD
    _note(pdir, iid, got['n'])
    for w in got.get('warn') or []:
        print(w, file=sys.stderr)
    print(f'결정 카드 {got["addr"]} 를 올렸다.' if got['new'] else f'같은 항목표로 올린 결정 카드 {got["addr"]} 가 이미 있다. 새로 올리지 않았다.')
    print('사람이 관제소에서 발사문을 읽고 「확인자 띄우기」를 눌러야 확인자가 돈다. 이 세션은 확인자를 띄우지 못한다.\n'
          f'{AFTER["asked"]}\n    watchdog proof wait {pdir}')
    return OK


def wait(pdir, sec=SEC, issue=None):
    """관제소의 답을 `sec` 초까지 기다린다 → 종료 코드(0 끝남, 3 안 띄웠거나 못 마쳤다, 4 아직)."""
    if not here():
        print('proof wait 는 API 세션의 상자 안에서만 쓴다', file=sys.stderr)
        return USAGE
    if not 1 <= sec <= MAX_SEC:
        print(f'--sec 는 1 부터 {MAX_SEC} 까지다', file=sys.stderr)
        return USAGE
    iid, until = _issue(pdir, issue), time.monotonic() + sec
    while True:
        code, got = _call(f'/issues/{iid}/proof-ask')
        state = got.get('state') if code == 200 else ''
        if code == 200 and state not in _SAY:
            break
        if code and code != 200 and code < 500:         # 다시 물어도 같은 답이다
            print(f'확인 결과를 못 받는다: {got}', file=sys.stderr)
            return BAD
        if time.monotonic() + POLL_SEC > until:
            if not state:
                print(f'확인 결과를 못 물었다: {got}', file=sys.stderr)
                return BAD
            print(f'{_SAY[state]}.\n{AFTER[state]}')
            return WAITING
        time.sleep(POLL_SEC)
    _note(pdir, iid, got['n'])
    if state != 'done':
        print(f'독립 확인이 없다: {got.get("reason") or state}\n그대로 리포트를 만들면 「독립 확인 없음」으로 남는다.')
        return REFUSED
    print(f'확인자가 마쳤다. 판정과 캡처: {got.get("at_box") or root()}')
    for it in got['items']:
        tail = ' — '.join(x for x in (it.get('saw'), it.get('why') or it.get('reason')) if x)
        print(f'{it["id"]}번 {proof.VERDICTS.get(it["verdict"], "판정 없음")} · {it["ask"]}' + (f' — {tail}' if tail else ''))
    for m in got.get('missing') or []:
        print(f'항목표에 없는 요청(확인자가 찾음) — {m}')
    if got.get('lost'):
        print(f'캡처 {got["lost"]}장은 너무 크거나 많아 받지 못했다')
    print(f'리포트는 `watchdog diff-report --proof {pdir} …` 가 이 판정으로 만든다. 항목표를 고치면 다시 청한다.')
    return OK


def round_of(pdir, doc):
    """이 자리가 청한 회차를 `proof.evaluate` 가 읽는 꼴로 → (회차 목록, 출처 확인, 확인받은 항목표의 sha256). 청한 적이 없으면 빈 것이다."""
    note, _err = proof._read_json(os.path.join(pdir, ASKED))
    if not isinstance(note, dict) or not all(type(note.get(k)) is int for k in ('issue', 'n')):
        return [], {}, ''
    n, own = note['n'], os.path.join(root(), f'{note["issue"]}-{note["n"]}')
    got, err = proof._read_json(os.path.join(own, 'outcome.json'))
    rnd = {'n': n, 'dir': own, 'prompt': None, 'result': None, 'error': err or '관제소의 답을 아직 안 받았다(`watchdog proof wait`)', 'judged': True}
    if not isinstance(got, dict):
        return [rnd], {}, ''
    if got.get('state') != 'done':
        rnd['error'] = got.get('reason') or '확인자가 마치지 않았다'
        return [rnd], {}, ''
    rnd.update(error=None, prompt={'items': got['items']}, result={'items': got['items'], 'missing': got.get('missing')})
    same = got.get('sum') == proof.ask_sum(doc)
    return [rnd], {'ok': same, 'round': n, 'late': set(), 'record': None,
                   'reason': None if same else '확인을 청한 뒤 항목표가 바뀌었다. 다시 청한다'}, got['sum'] if same else ''

/* 「내가 할 일」 매주 하는 일의 손(이슈 #20152 판 3 작업 7, 계획이 정한 것 9~11). 표식은 flow_view.py(`_week_lines`·`_week_end`)와
   mine_view.py(`_memo`)가 단다.
   - 매주 쓰기 폼 `form[data-mw]`(`POST /issues/<번호>/week`) — 판 바닥(`wend`), 판 줄(`wend`·`wdays`·`wjob`·`wskip`), 폰 시트(원래 단추를
     누르거나 고르개 폼은 복제본이 제 값으로 낸다, web/swipe.js), 펼친 메모 곁(`wend`). 어디서 낸 폼이든 문서 위임 submit 하나가 받는다.
     JS 가 없으면 폼이 그대로 나가 서버가 302 `/issues?t=mine` 로 돌려보낸다.
   - 보내는 칸: 폼의 칸 전부(`token`·`back`·`do`·`was`, 고르개면 `job`) + 누른 단추의 name=value(요일 줄의 `day`) + `fmt=json`. 보내기는
     판 1 의 `window._mineKit.post`(web/minememo.js) — 빈 값은 싣지 않는다. 「없음 — 직접 쓴다」의 빈 `job` 은 빠진 칸으로 가고 서버가
     떼기로 읽는다(선행 점검 F7).
   - 받아지면 알림 「#n <서버 글>」에 10초 되돌리기(답의 `undo` 칸 `undo`·`snap`·`lid`·`was` 를 같은 주소로 되보낸다). 목록을 다시 받고
     (판이 그 행 것이면 판도 — flow.js `_wfStay`, 판의 지문 `was` 가 새것이어야 다음 누름이 「그새 바뀜」이 아니다), 다 받은 뒤
     `window._mineLanded(번호, 구획)` 가 그 행을 2초 짚는다(web/minedrag.js). 거절(`ok` 거짓)이면 「#n <서버 글>」(그새 바뀜 `stale` 이면
     목록을 다시 받는다), 서버 오류(500·글 아닌 답)는 「#n 바꾸지 못했다. 아무것도 바뀌지 않았다」, 끊김이면 「#n 보냈는지 모른다 — 목록을
     다시 받았다」.
   - 고르개 줄(`wjob`)은 「바꾸기」를 눌러야 낸다(고르기만으로는 안 나간다). 골라져 있는 선택지가 고를 수 없는 것(`disabled` — 지금 쥔
     작업이 꺼졌을 때)이면 내지 않는다 — 브라우저가 그 값을 폼에 안 실어 서버가 「떼기」로 읽는다.
   - `window._mineWeekEnd(행)` — 그 행의 「이번 차례 끝」 폼(`form[data-mw][data-pl=wend]`)을 바로 낸다. 폰 왼쪽 밀기(web/minememo.js
     `bindSwipe`)가 매주 행(`[data-mw-row]`)에서 부른다 — 이슈를 닫지 않으니 10초 기다리지 않고 바로 저장하고, 되돌리기가 거꾸로 쓴다
     (계획이 정한 것 11, 판단 54 — 판 1 「완료」 밀기의 10초 뒤 보내기와 다르다).
   - 「반복 그만두기」(`data-pl=wstop`)는 `/issues/<번호>/state` 닫기 폼이라 이 파일이 아니라 web/flow.js 의 JSON 길(`done` 과 같다 —
     `end=완료`·10초 되돌리기)이 받는다.
   이벤트는 문서 위임만 쓰고 자리는 data 속성으로 찾는다(flow.js 머리 규칙). */
(function(){
  if (window._mineWeek || typeof document === 'undefined' || !document.documentElement) return;
  window._mineWeek = 1;
  var LOST = '보냈는지 모른다 — 목록을 다시 받았다', FAIL = '바꾸지 못했다. 아무것도 바뀌지 않았다';

  function iidOf(f){
    try { var m = /\/issues\/(\d+)\/week$/.exec(new URL(f.getAttribute('action') || '', location.href).pathname); return m ? m[1] : ''; }
    catch (e) { return ''; }
  }
  /* 폼의 칸 + 누른 단추의 name=value + fmt=json */
  function fieldsOf(f, by){
    var o = {};
    new FormData(f).forEach(function(v, n){ if (typeof v === 'string') o[n] = v; });
    if (by && by.name && by.form === f) o[by.name] = by.value;
    o.fmt = 'json';
    return o;
  }
  /* 골라져 있는 선택지가 고를 수 없는 것인가(고르개 줄) */
  function offPick(f){
    var s = f.querySelector('select'), o = s && s.selectedIndex >= 0 ? s.options[s.selectedIndex] : null;
    return !!(o && o.disabled);
  }
  /* 목록을 다시 받는다 — 판이 그 행 것이면 판도(flow.js `_wfStay`), 아니면 목록만(force: 글 칸에 포커스가 있어도) */
  function reget(iid, force){
    var K = window._mineKit, p = window._wfStay && window._wfStay('issue-' + iid);
    return p && p.then ? p : K.again(force);
  }
  function send(f, by){
    var K = window._mineKit, iid = iidOf(f);
    if (!K || !iid || f._mwBusy) return false;
    var url = f.getAttribute('action'), fields = fieldsOf(f, by);
    f._mwBusy = true;
    K.post(url, fields).then(function(j){
      f._mwBusy = false;
      if (!j || j.ok !== true) {
        K.say('#' + iid + ' ' + (j && j.said && !(j.http >= 500) ? j.said : FAIL));
        if (j && j.stale) K.again(false);                 /* 그새 바뀜(409) — 새 목록을 받는다 */
        return;
      }
      var text = '#' + iid + ' ' + (j.said || ''), un = j.undo ? function(){ undo(iid, url, fields.token, j.undo); } : null;
      K.say(text, un);
      reget(iid, true).then(function(){
        if (window._mineLanded) window._mineLanded(iid, j.sec, function(tail){ K.say(text + tail, un); });
      });
    }, function(){ f._mwBusy = false; K.say('#' + iid + ' ' + LOST); K.again(false); });
    return true;
  }
  function undo(iid, url, token, back){
    var K = window._mineKit, f = {token: token, fmt: 'json'};
    Object.keys(back).forEach(function(n){ f[n] = back[n]; });
    K.post(url, f).then(function(j){
      K.say('#' + iid + ' ' + (j && j.ok === true ? j.said || '되돌렸다' : '되돌리지 못했다 — ' + ((j && j.said) || FAIL)));
      reget(iid, false);
    }, function(){ K.say('#' + iid + ' ' + LOST); K.again(false); });
  }

  document.addEventListener('submit', function(e){
    var f = e.target;
    if (e.defaultPrevented || !f || !f.matches || !f.matches('form[data-mw]') || !window._mineKit || !window.fetch || !window.FormData) return;
    e.preventDefault();
    if (f.getAttribute('data-pl') === 'wjob' && offPick(f)) return;   /* 고를 수 없는 선택지 — 내지 않는다(머리 주석) */
    send(f, e.submitter || null);
  });

  /* 폰 왼쪽 밀기 — 그 행의 「이번 차례 끝」을 바로 낸다 */
  window._mineWeekEnd = function(row){
    var f = row && row.querySelector ? row.querySelector('form[data-mw][data-pl=wend]') : null;
    return f ? send(f, null) : false;
  };
})();

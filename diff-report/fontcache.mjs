// 구글 글꼴을 이 PC 의 사본으로 답한다(이슈 #20845) — 새 브라우저 문맥은 캐시가 비어 시안 하나를 열 때마다 아이콘 폰트 5MB 를 다시 받았다.
// 처음 보는 주소만 인터넷에서 받아 `~/.cache/watchdog-fonts`(env `WATCHDOG_FONT_CACHE`)에 두고 다음부터 그것을 준다.
//
//   import { cacheFonts } from '<관제소>/diff-report/fontcache.mjs';      // .cjs 는 const { cacheFonts } = await import('…')
//   await cacheFonts(context);                                            // 쪽을 열기 전에 한 번
//
// 같은 쪽에 `page.route('**/*')` 를 또 거는 스크립트는 `r.continue()` 대신 `r.fallback()` 으로 넘겨야 여기까지 온다.
import { createHash, randomBytes } from 'node:crypto';
import { mkdir, readFile, readdir, rename, rm, stat, utimes, writeFile } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';

const HOSTS = /^https:\/\/fonts\.(googleapis|gstatic)\.com\//;
const DAY = 86400e3;
const CSS_FRESH = DAY;        // 구글이 스타일시트에 다는 max-age 와 같다 — 글꼴이 새 판이 되면 하루 안에 따라간다
const UNUSED = 30 * DAY;      // 이만큼 안 쓴 사본은 지운다 — 새 판이 나올 때마다 5MB 가 쌓인다
const home = () => process.env.WATCHDOG_FONT_CACHE || path.join(os.homedir(), '.cache/watchdog-fonts');
const going = new Map();      // 한 프로세스에서 같은 주소를 동시에 여러 쪽이 부르면 한 번만 받는다

async function download(url, ua, file) {
  const r = await fetch(url, { headers: { 'user-agent': ua }, signal: AbortSignal.timeout(20000) });
  const got = { status: r.status, type: r.headers.get('content-type') || '', body: Buffer.from(await r.arrayBuffer()) };
  if (r.status !== 200) return got;
  try {                       // 못 적어도 받은 것은 준다. 이름을 바꿔 놓아 다른 프로세스가 반쪽을 읽지 않는다
    await mkdir(path.dirname(file), { recursive: true });
    const tmp = `${file}.${randomBytes(6).toString('hex')}.tmp`;
    await writeFile(tmp, got.body);
    await rename(tmp, file);
    for (const n of await readdir(path.dirname(file))) {
      const p = path.join(path.dirname(file), n), s = await stat(p).catch(() => null);
      if (s && Date.now() - s.atimeMs > UNUSED) await rm(p, { force: true });
    }
  } catch { /* 디스크가 찼거나 못 쓰는 자리 */ }
  return got;
}

async function answer(url, ua) {
  const css = url.startsWith('https://fonts.googleapis.com/');      // 스타일시트는 브라우저마다 다른 글꼴 주소를 준다
  const file = path.join(home(), createHash('sha256').update(css ? `${url}\n${ua}` : url).digest('hex') + (css ? '.css' : '.font'));
  const s = await stat(file).catch(() => null);
  const kept = async () => {
    const body = await readFile(file);
    await utimes(file, new Date(), s.mtime).catch(() => {});        // 쓴 때는 atime, 받은 때는 mtime
    return { status: 200, type: css ? 'text/css; charset=utf-8' : 'font/woff2', body };
  };
  if (s && (!css || Date.now() - s.mtimeMs < CSS_FRESH)) return kept();
  if (!going.has(file)) going.set(file, download(url, ua, file).finally(() => going.delete(file)));
  try {
    const got = await going.get(file);
    return s && got.status !== 200 ? kept() : got;
  } catch (e) {
    if (s) return kept();                                           // 인터넷이 끊겼으면 묵은 스타일시트라도 쓴다
    throw e;
  }
}

export async function cacheFonts(context) {
  await context.route(HOSTS, async (r) => {
    const q = r.request();
    if (q.method() !== 'GET') return r.continue();
    let got;
    try { got = await answer(q.url(), q.headers()['user-agent'] || ''); } catch { return r.continue().catch(() => {}); }
    await r.fulfill({ status: got.status, body: got.body, headers: { 'content-type': got.type, 'access-control-allow-origin': '*' } })
      .catch(() => {});                                             // 받는 사이 쪽이 닫혔다
  });
}

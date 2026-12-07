// 지역 입력란 자동완성 브라우저 검사. /api/regions·/api/chat 응답은 모의하고 실제 서버·외부 API는 쓰지 않는다.
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium } = require('playwright');
const root = path.resolve(__dirname, '../frontend');
const server = http.createServer(async (req, res) => {
  const file = path.resolve(root, '.' + new URL(req.url, 'http://localhost').pathname);
  if (!file.startsWith(root + path.sep)) return res.writeHead(404).end();
  try {
    const types = { '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css' };
    res.writeHead(200, { 'Content-Type': types[path.extname(file)] || 'application/octet-stream' }).end(await fs.readFile(file));
  } catch { res.writeHead(404).end(); }
});

const REGIONS = {
  '동구': { status: 'ambiguous', name: null, label: null, candidates: [
    { name: '대구광역시 동구', label: '대구광역시 동구' },
    { name: '인천광역시 제물포구', label: '인천광역시 제물포구 (옛 인천 동구)' }] },
  '인천 동구': { status: 'ok', name: '인천광역시 제물포구', label: '인천광역시 제물포구 (옛 인천 동구)', candidates: [] },
  '없는지역': { status: 'not_found', name: null, label: null, candidates: [] },
};
const reply = { reply: '외과 진료를 안내합니다.', emergency: false, need_more_info: false,
  departments: [{ name: '외과', score: 0.8, reason: '복통', sources: ['외과.md'] }], hospitals: [] };

(async () => {
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  let browser;
  try {
    browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_CHANNEL ? { channel: process.env.PLAYWRIGHT_CHANNEL } : {}) });
    const context = await browser.newContext({ viewport: { width: 360, height: 800 } });
    const regionRequests = [], chatRequests = [];
    let regionsDown = false;
    let chatReply = reply;
    await context.route('**/*', async route => {
      const request = route.request();
      if (!request.url().startsWith(base)) return route.abort();
      if (request.url().endsWith('/api/regions')) {
        assert.equal(request.method(), 'POST');                // 위치를 URL(접속 로그)에 남기지 않는다
        assert.equal(new URL(request.url()).search, '');
        const body = request.postDataJSON();
        regionRequests.push(body);
        if (regionsDown) return route.fulfill({ status: 500, body: 'down' });
        return route.fulfill({ json: REGIONS[body.q] || { status: 'not_found', candidates: [] } });
      }
      if (request.url().endsWith('/api/chat')) {
        chatRequests.push(request.postDataJSON());
        return route.fulfill({ json: chatReply });
      }
      return route.continue();
    });
    const page = await context.newPage();
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    await page.goto(base + '/chat.html');

    // 후보를 보여 주되 전송을 막지 않는다. 서버가 triage 후 필요하면 지역을 되묻는다.
    await page.locator('#region').fill('동구');
    await page.locator('.region-option').first().waitFor();
    assert.deepEqual(await page.locator('.region-option').allTextContents(), ['대구광역시 동구', '인천광역시 제물포구 (옛 인천 동구)']);
    assert.match(await page.locator('#location-status').innerText(), /여러 곳이에요/);
    chatReply = { reply: '지역 후보를 골라 주세요.', emergency: false, need_more_info: true, departments: [], hospitals: [] };
    await page.locator('#message').fill('배가 아파요');
    await page.locator('#send').click();
    await page.waitForFunction(() => document.querySelector('#chat-status').textContent === '추가 질문에 답해 주세요.');
    assert.equal(chatRequests.length, 1);
    assert.equal(chatRequests[0].region, '동구');
    assert.equal(chatRequests[0].lat, null);
    assert.equal(chatRequests[0].lng, null);
    assert.equal(await page.locator('#results-link').isVisible(), false);
    assert.equal(await page.locator('#region-suggestions').isVisible(), true);

    // 후보를 고르면 입력란이 정확한 이름으로 바뀌고 그대로 전송된다
    await page.locator('.region-option', { hasText: '제물포구' }).click();
    assert.equal(await page.locator('#region').inputValue(), '인천광역시 제물포구');
    assert.equal(await page.locator('#region-suggestions').isVisible(), false);
    assert.match(await page.locator('#location-status').innerText(), /확인된 지역: 인천광역시 제물포구 \(옛 인천 동구\)/);
    chatReply = reply;
    await page.locator('#message').fill('배가 아파요');
    await page.locator('#send').click();
    await page.locator('#results-link').waitFor({ state: 'visible' });
    assert.equal(chatRequests.at(-1).region, '인천광역시 제물포구');
    console.log('PASS ambiguous region: candidates, server confirmation without GPS, pick fills exact name');

    // 옛 이름은 새 이름으로 확인해 주고, 모르는 지역은 고치게 한다
    await page.locator('#region').fill('인천 동구');
    await page.waitForFunction(() => document.querySelector('#location-status').textContent.includes('확인된 지역'));
    assert.match(await page.locator('#location-status').innerText(), /인천광역시 제물포구 \(옛 인천 동구\)/);
    await page.locator('#region').fill('없는지역');
    await page.waitForFunction(() => document.querySelector('#location-status').textContent.includes('찾지 못했어요'));
    const before = chatRequests.length;
    chatReply = { reply: '지역을 찾지 못했어요. 입력란을 확인해 주세요.', emergency: false, need_more_info: true, departments: [], hospitals: [] };
    await page.locator('#message').fill('배가 아파요');
    await page.locator('#send').click();
    await page.waitForFunction(() => document.querySelector('#chat-status').textContent === '추가 질문에 답해 주세요.');
    assert.equal(chatRequests.length, before + 1);
    assert.equal(chatRequests.at(-1).region, '없는지역');
    assert.match(await page.locator('#conversation .ai').last().innerText(), /지역을 찾지 못했어요/);
    assert.equal(await page.locator('#results-link').isVisible(), false);
    console.log('PASS old district name label and unknown region sent for server confirmation');

    // 한 글자는 묻지 않고, 지역 확인이 실패해도 전송은 막지 않는다(서버가 채팅으로 확인)
    const asked = regionRequests.length;
    await page.locator('#region').fill('동');
    await page.waitForTimeout(500);
    assert.equal(regionRequests.length, asked);
    regionsDown = true;
    await page.locator('#region').fill('동구');
    await page.waitForTimeout(600);
    assert.equal(await page.locator('#region-suggestions').isVisible(), false);
    chatReply = reply;
    await page.locator('#message').fill('배가 아파요');
    await page.locator('#send').click();
    await page.locator('#results-link').waitFor({ state: 'visible' });
    assert.equal(chatRequests.at(-1).region, '동구');
    assert.deepEqual(errors, []);
    console.log('PASS short input skipped and lookup failure falls back to chat confirmation');

    // 목록은 새 탭으로 열고, '문진으로 돌아가기'는 그 탭을 닫아 원래 문진(대화)으로 돌아간다
    const messages = await page.locator('#conversation .msg').count();
    await page.locator('#results-link').waitFor({ state: 'visible' });
    const [list] = await Promise.all([context.waitForEvent('page'), page.locator('#results-link').click()]);
    await list.waitForLoadState();
    assert.match(list.url(), /hospitals\.html$/);
    assert.match(await list.locator('#search-context').innerText(), /요청 지역: 동구 · 참고 진료과 후보: 외과/);  // 결과 저장소 복사됨
    assert.match(page.url(), /chat\.html$/);
    assert.equal(await page.locator('#conversation .msg').count(), messages);
    const [again] = await Promise.all([context.waitForEvent('page'), page.locator('#results-link').click()]);
    await again.waitForLoadState();
    assert.equal(list.isClosed(), true);                     // 이전 목록 탭은 닫고 새로 연다
    await Promise.all([again.waitForEvent('close'), again.locator('.page-heading a', { hasText: 'AI 문진으로 돌아가기' }).click()]);
    assert.equal(await page.locator('#conversation .msg').count(), messages);
    // 목록을 직접 연 경우에는 기존처럼 문진 페이지로 이동한다
    const direct = await context.newPage();
    await direct.goto(base + '/hospitals.html');
    await direct.locator('.page-heading a', { hasText: 'AI 문진으로 돌아가기' }).click();
    await direct.waitForURL('**/chat.html');
    assert.deepEqual(errors, []);
    console.log('PASS results open in a new tab, back closes it and keeps the conversation');
  } finally { if (browser) await browser.close(); await new Promise(resolve => server.close(resolve)); }
})().catch(error => { console.error(error); process.exitCode = 1; });

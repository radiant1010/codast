// Verifies 4-theme switcher, scroll preservation across dashboard/settings, 480x500 composer height, and zero external requests.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({ headless: true, channel: 'msedge' });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const errors = [];
  const external = [];
  page.on('pageerror', (error) => errors.push(error.message));
  page.on('request', (request) => {
    if (!request.url().startsWith('http://harness.test/')) external.push(request.url());
  });

  const chatA = 'a'.repeat(32);
  const chatB = 'b'.repeat(32);
  const tasks = [
    { id: chatA, task: '결제 API 리팩토링', count: 12, status: 'active' },
    { id: chatB, task: 'SSO 세션 필터 정리', count: 4, status: 'paused' },
  ];
  const materials = Array.from({ length: 10 }, (_, i) => ({
    id: String(i + 1).padStart(32, '0'),
    label: '검증용-첨부-' + (i + 1) + '.md',
    mode: i % 2 === 0 ? 'text' : 'original',
    status: 'ready',
    level: 'strong',
  }));
  const messages = Array.from({ length: 10 }, (_, i) => ({
    id: i + 1,
    task: tasks[0].task,
    text: '요청 ' + (i + 1) + ': 결제 승인 API 중복 요청 방어 검증',
    created_at: '2026-12-01T09:00:00Z',
    run_id: 'run-' + (i + 1),
    status: 'completed',
    adapter: 'codex',
    output: '응답 ' + (i + 1) + ': 멱등성 키 조회와 분산 락 경계를 확인했습니다.\n'.repeat(6),
    metadata: { elapsed_seconds: 8, execution_model: 'gpt-5.3-codex' },
  }));

  await page.route('http://harness.test/**', async (route) => {
    const pathname = new URL(route.request().url()).pathname;
    if (pathname === '/') {
      return route.fulfill({ contentType: 'text/html', body: fs.readFileSync('app/web/templates/index.html', 'utf8') });
    }
    if (pathname.startsWith('/static/')) {
      const file = 'app/web' + pathname;
      const contentType = pathname.endsWith('.css')
        ? 'text/css'
        : pathname.endsWith('.svg')
          ? 'image/svg+xml'
          : pathname.endsWith('.woff2')
            ? 'font/woff2'
            : 'application/javascript';
      return route.fulfill({ contentType, body: fs.readFileSync(file) });
    }
    const replies = {
      '/api/onboarding': { status: 'deferred', project: 'harness' },
      '/api/projects': { projects: ['harness'], names: { harness: 'codast-harness' } },
      '/api/clients': {
        clients: [
          { client: 'codex', state: 'installed', auth: 'ready', path: 'codex.exe', login: { state: 'idle' } },
          { client: 'claude', state: 'installed', auth: 'ready', path: 'claude.exe', login: { state: 'idle' } },
        ],
      },
      '/api/clients/codex/status': {
        state: 'available',
        default_model: 'gpt-5.3-codex',
        models: [{ model: 'gpt-5.3-codex', displayName: 'gpt-5.3-codex', supportedReasoningEfforts: [{ reasoningEffort: 'high' }] }],
        limits: [],
      },
      '/api/clients/claude/options': {
        state: 'available',
        version: '2.1.300',
        ultracode: true,
        default_model: 'claude-sonnet-4-6',
        models: [{ model: 'claude-sonnet-4-6', displayName: 'claude-sonnet-4-6', supportedReasoningEfforts: [{ reasoningEffort: 'high' }, { reasoningEffort: 'xhigh' }] }],
      },
      '/api/notifications': { events: [], cursor: 0, has_more: false },
      '/api/session-overview': { sessions: [], running: [], usage: [] },
      '/api/projects/harness/workspace': { path: 'C:/DEV/workspace/harness' },
      '/api/projects/harness/settings': { client: 'codex', model: null, reasoning_effort: 'high', mode: 'read-only', cwd: '.', context_paths: [] },
      '/api/projects/harness/tasks': { tasks },
      '/api/projects/harness/messages': { messages },
      '/api/projects/harness/runs': { runs: [] },
      '/api/projects/harness/rules': { rules: [] },
      '/api/projects/harness/questions': { messages: [] },
      '/api/projects/harness/materials': { materials },
      '/api/projects/harness/guard': { level: 'strong', privacy_mode: 'replace', fields: [] },
      '/api/projects/harness/work-items': { items: [] },
      '/api/projects/harness/plan': { items: [] },
      '/api/projects/harness/environment': { git: { state: 'available', branch: 'feat/ui-redesign-4themes' }, docker: { state: 'not_installed' }, ports: { values: [] } },
      '/api/projects/harness/document-vault': { binding: null, suggested_base_path: 'C:/DEV/workspace/harness-docs' },
      '/api/projects/harness/plugins/codex': {
        plugins: [
          { id: 'superpowers', name: 'superpowers', version: '1.4.2', description: '개발 워크플로 스킬 묶음', scope: 'user', enabled: true, marketplace: 'official', components: { skills: ['brainstorming', 'tdd'], agents: ['reviewer'] }, actions: { remove: true } },
        ],
      },
      '/api/projects/harness/plugins/claude': {
        plugins: [
          { id: 'stitch', name: 'stitch', version: '2.1.0', description: 'Google Stitch 디자인 연동', scope: 'user', enabled: true, marketplace: 'official', components: { mcp: ['StitchMCP'], skills: ['explore-designs'] }, actions: { enable: true, disable: true, update: true, remove: true } },
        ],
      },
      '/api/toolchain': {
        catalog_version: 1,
        clients: { codex: { state: 'installed', auth: 'ready' }, claude: { state: 'installed', auth: 'ready' } },
        tools: [
          { id: 'superpowers', name: 'superpowers', default: true, kind: 'plugin', description: '공통 개발 스킬', url: 'https://example.invalid', clients: { codex: { state: 'installed', versions: ['1.4.2'], connection: 'not_required', guide: '연결 완료' }, claude: { state: 'installed', versions: ['1.4.2'], connection: 'not_required', guide: '연결 완료' } } },
        ],
        errors: [],
      },
    };
    return route.fulfill({ json: replies[pathname] || {} });
  });

  const shotDir = process.env.UI_VERIFY_SHOTS || '';
  if (shotDir) fs.mkdirSync(shotDir, { recursive: true });

  try {
    await page.goto('http://harness.test/#chat/' + chatA);
    await page.locator('#startup-loading').waitFor({ state: 'hidden' });
    await page.locator('#messages .message').first().waitFor();

    // 1. Verify all 4 themes switch cleanly and persist across reload.
    for (const [id, label, expectedBs] of [
      ['matte-yellow', '블랙 옐로우', 'dark'],
      ['swiss-red', '화이트 레드', 'light'],
      ['light', '라이트', 'light'],
      ['dark', '다크', 'dark'],
    ]) {
      await page.locator('#theme-switcher').getByRole('button', { name: label, exact: true }).click();
      const state = await page.evaluate(() => ({
        theme: document.documentElement.dataset.codastTheme,
        bs: document.documentElement.dataset.bsTheme,
        bg: getComputedStyle(document.body).backgroundColor,
      }));
      assert.equal(state.theme, id);
      assert.equal(state.bs, expectedBs);
      if (shotDir && (id === 'matte-yellow' || id === 'swiss-red')) {
        await page.screenshot({ path: path.join(shotDir, 'chat-' + id + '.png') });
      }
    }

    await page.locator('#theme-switcher').getByRole('button', { name: '블랙 옐로우', exact: true }).click();
    await page.reload();
    await page.locator('#startup-loading').waitFor({ state: 'hidden' });
    assert.equal(await page.evaluate(() => document.documentElement.dataset.codastTheme), 'matte-yellow');

    // 2. Verify scroll position survives dashboard round-trip and settings round-trip.
    await page.locator('#messages .message').first().waitFor();
    const savedScroll = await page.locator('#messages').evaluate((node) => {
      node.scrollTop = 240;
      return node.scrollTop;
    });
    assert.ok(savedScroll >= 200, 'messages must be scrollable, got ' + savedScroll);

    await page.locator('#open-dashboard').click();
    await page.locator('#session-dashboard-page').waitFor({ state: 'visible' });
    if (shotDir) {
      await page.locator('#theme-switcher').getByRole('button', { name: '화이트 레드', exact: true }).click();
      await page.screenshot({ path: path.join(shotDir, 'dashboard-swiss-red.png') });
      await page.locator('#theme-switcher').getByRole('button', { name: '블랙 옐로우', exact: true }).click();
    }
    await page.getByRole('button', { name: '결제 API 리팩토링 채팅 열기', exact: true }).click();
    await page.locator('#messages .message').first().waitFor();
    const afterDashboard = await page.locator('#messages').evaluate((node) => node.scrollTop);
    assert.equal(afterDashboard, savedScroll, 'scroll lost after dashboard round-trip');

    await page.locator('#open-settings').click();
    await page.locator('#settings-page').waitFor({ state: 'visible' });
    await page.getByRole('link', { name: '플러그인', exact: true }).click();
    await page.locator('#plugins-panel').waitFor({ state: 'visible' });
    if (shotDir) {
      await page.locator('#theme-switcher').getByRole('button', { name: '화이트 레드', exact: true }).click();
      await page.screenshot({ path: path.join(shotDir, 'plugins-swiss-red.png') });
      await page.locator('#theme-switcher').getByRole('button', { name: '블랙 옐로우', exact: true }).click();
    }
    await page.getByRole('button', { name: '← 작업실', exact: true }).click();
    await page.locator('#settings-page').waitFor({ state: 'hidden' });
    const afterSettings = await page.locator('#messages').evaluate((node) => node.scrollTop);
    assert.equal(afterSettings, savedScroll, 'scroll lost after settings round-trip');

    // 3. Verify 480x500 small viewport with 10 attachments + 60-line draft keeps #messages >= 90px.
    await page.fill('#text', '작성 중인 긴 초안 내용입니다.\n'.repeat(60));
    await page.evaluate((ids) => window.materialGuard.restore('harness', ids), materials.map((m) => m.id));
    await page.locator('#attachment-chips .attachment-chip').nth(9).waitFor();
    await page.setViewportSize({ width: 480, height: 500 });
    await page.waitForTimeout(150);
    const metrics = await page.evaluate(() => {
      const msg = document.getElementById('messages');
      const send = document.getElementById('send').getBoundingClientRect();
      return {
        messagesHeight: msg.clientHeight,
        overflowX: document.documentElement.scrollWidth > window.innerWidth + 1,
        sendVisible: send.bottom <= window.innerHeight + 1 && send.right <= window.innerWidth + 1,
        barOverflow: document.getElementById('app-bar').scrollWidth > document.getElementById('app-bar').clientWidth + 1,
      };
    });
    assert.ok(metrics.messagesHeight >= 90, '480x500 messages height too small: ' + JSON.stringify(metrics));
    assert.equal(metrics.overflowX, false, '480x500 horizontal overflow: ' + JSON.stringify(metrics));
    assert.equal(metrics.sendVisible, true, '480x500 send button clipped: ' + JSON.stringify(metrics));
    assert.equal(metrics.barOverflow, false, '480x500 app bar overflow: ' + JSON.stringify(metrics));
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, 'compact-480x500.png') });
    }

    // 4. Verify 390px compact theme menu toggle has zero overflow.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(150);
    assert.equal(await page.locator('#theme-menu-toggle').isVisible(), true);
    assert.equal(await page.locator('#app-bar').evaluate((node) => node.scrollWidth <= node.clientWidth + 1), true);

    assert.deepEqual(external, [], 'No external requests allowed');
    assert.deepEqual(errors, [], 'Zero page errors');
    console.log('PASS: 4 themes + persistence, dashboard/settings scroll restore (' + savedScroll + 'px), 480x500 messagesHeight=' + metrics.messagesHeight + 'px (>=90px), 390px compact menu, zero external requests');
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});

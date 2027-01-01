// Verifies 4-theme switcher, scroll preservation across dashboard/settings, 480x500 composer height, and zero external requests.
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const { chromium } = require('playwright');

(async () => {
  const browser = await chromium.launch({
    headless: true,
    channel: 'msedge',
    args: ['--unsafely-treat-insecure-origin-as-secure=http://harness.test'],
  });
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
    bytes: 1024,
    findings: [],
    ocr_findings: [],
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
        plan_type: 'plus',
        default_model: 'gpt-5.3-codex',
        models: [
          { model: 'gpt-5.3-codex', displayName: 'gpt-5.3-codex', available: true, supportedReasoningEfforts: [{ reasoningEffort: 'high' }] },
          { model: 'gpt-pro-locked', displayName: 'GPT-Pro-Locked', available: false, unavailableReason: '무료 플랜 (결제 필요)', supportedReasoningEfforts: [{ reasoningEffort: 'high' }] },
        ],
        limits: [],
      },
      '/api/clients/claude/options': {
        state: 'available',
        plan_type: 'pro',
        version: '2.1.300',
        ultracode: true,
        default_model: 'claude-sonnet-4-6',
        models: [{ model: 'claude-sonnet-4-6', displayName: 'claude-sonnet-4-6', available: true, supportedReasoningEfforts: [{ reasoningEffort: 'high' }, { reasoningEffort: 'xhigh' }] }],
      },
      '/api/clients/antigravity/options': {
        state: 'available',
        models: [
          { model: 'gemini-4-neon-high', displayName: 'Gemini Neon (High)', available: true, supportedReasoningEfforts: [{ reasoningEffort: 'high' }, { reasoningEffort: 'xhigh' }] },
        ],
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
      '/api/projects/harness/environment': { git: { state: 'available', branch: 'feat/ui-structural-overhaul' }, docker: { state: 'not_installed' }, ports: { values: [] } },
      '/api/projects/harness/document-vault': { binding: { connection_id: 'fixture-vault', path: 'C:/DEV/workspace/harness-docs' }, suggested_base_path: 'C:/DEV/workspace/harness-docs' },
      '/api/projects/harness/document-vault/documents': {
        documents: [
          { id: 'DOC-001', title: '결제 API 리팩토링 요구사항 명세', approved: 1, pending: null, has_draft: false },
          { id: 'DOC-002', title: 'SSO 세션 경계 검증 테스트 케이스', approved: 1, pending: 2, has_draft: true },
        ],
        issues: [],
      },
      '/api/projects/harness/workflows': [
        { id: 'CDS-WF-001', title: '결제 API 리팩토링 파이프라인', status: 'review', kind: 'sequential' },
        { id: 'CDS-WF-002', title: '인증 모듈 병렬 설계와 테스트', status: 'running', kind: 'parallel' },
      ],
      '/api/projects/harness/workflows/CDS-WF-001': {
        id: 'CDS-WF-001',
        title: '결제 API 리팩토링 파이프라인',
        status: 'review',
        kind: 'sequential',
        revision: 2,
        current: 1,
        materials: [
          { id: 'mat-1', role: '요구사항', label: 'payment-refactor-spec.md', mode: 'text' },
          { id: 'mat-2', role: '화면', label: 'checkout-flow-v2.png', mode: 'original' },
        ],
        steps: [
          { title: '화면과 요구사항 연결', client: 'codex', mode: 'read-only', model: 'gpt-5.3-codex', instruction: '화면과 요구사항을 매핑하라.', approved: 1, attempts: [{ version: 1, client: 'codex', mode: 'read-only', status: 'approved', storage_status: 'saved', run_id: 'wf-run-1', output: 'REQ-001 매핑 완료', metadata: { elapsed_seconds: 12, execution_model: 'gpt-5.3-codex' } }] },
          { title: '테스트 케이스 도출', client: 'claude', mode: 'read-only', model: 'claude-sonnet-4-6', instruction: '정상, 오류, 경계 조건의 테스트 케이스를 표로 도출하라.', approved: null, attempts: [{ version: 1, client: 'claude', mode: 'read-only', status: 'review', storage_status: 'saved', run_id: 'wf-run-2', output: '| 케이스 ID | 검증 시나리오 | 기대 결과 |\n|---|---|---|\n| TC-001 | 중복 멱등성 키 재요청 | 동일 transactionId 반환 |\n| TC-002 | 최소 결제 금액 0원 입력 | 400 Bad Request |', metadata: { elapsed_seconds: 42, execution_model: 'claude-sonnet-4-6' } }] },
          { title: '병렬 설계 및 테스트', client: 'codex', mode: 'workspace-write', model: null, instruction: '설계와 테스트를 진행하라.', approved: null, attempts: [] },
        ],
      },
      '/api/projects/harness/code/tree': { path: '', entries: [{ name: 'app', kind: 'directory', path: 'app' }, { name: 'README.md', kind: 'file', path: 'README.md' }] },
      '/api/projects/harness/ide': { ide: 'vscode' },
      '/api/ides': { ides: [{ ide: 'vscode', label: 'VS Code', state: 'detected', path: 'code.exe', candidates: [] }] },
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
      '/api/projects/harness/plugins/antigravity': {
        plugins: [
          { id: 'stitch', name: 'Stitch', version: '2.1.0', description: 'Antigravity Stitch 디자인 플러그인', scope: 'user', enabled: true, marketplace: 'antigravity-marketplace', components: { mcp: ['StitchMCP'], skills: ['explore-designs', 'design-to-code'] }, actions: { enable: false, disable: false, update: false, remove: false }, reason: 'Antigravity 앱의 플러그인 관리자에서 변경하세요.' },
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
    await page.waitForTimeout(350);
    // Verify overview strip & live search filter on dashboard
    assert.equal(await page.locator('.session-overview-strip .overview-card').count(), 3);
    await page.fill('#session-list-search', '결제');
    assert.equal(await page.locator('.session-workspace-table tbody tr').count(), 1);
    await page.fill('#session-list-search', '');
    assert.equal(await page.locator('.session-workspace-table tbody tr').count(), 2);
    if (shotDir) {
      await page.locator('#theme-switcher').getByRole('button', { name: '화이트 레드', exact: true }).click();
      await page.screenshot({ path: path.join(shotDir, 'dashboard-swiss-red.png') });
      await page.locator('#theme-switcher').getByRole('button', { name: '블랙 옐로우', exact: true }).click();
    }
    await page.getByRole('button', { name: '결제 API 리팩토링 채팅 열기', exact: true }).click();
    await page.locator('#messages .message').first().waitFor();
    const afterDashboard = await page.locator('#messages').evaluate((node) => node.scrollTop);
    assert.equal(afterDashboard, savedScroll, 'scroll lost after dashboard round-trip');

    // Verify Code Viewer quick toggle in chat header
    await page.locator('#toggle-code-viewer').click();
    await page.locator('#code-viewer').waitFor({ state: 'visible' });
    assert.equal(await page.locator('#toggle-code-viewer').getAttribute('aria-pressed'), 'true');
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, 'chat-code-matte-yellow.png') });
    }
    await page.locator('#toggle-code-viewer').click();
    await page.locator('#code-viewer').waitFor({ state: 'hidden' });

    // Verify Workflow Studio full-page 3-zone view via unified left rail
    await page.locator('#nav-workflows').click();
    await page.waitForURL('**/#workflows');
    await page.locator('#workflow-dialog').waitFor({ state: 'visible' });
    await page.getByRole('button', { name: '결제 API 리팩토링 파이프라인 — 결과 검토', exact: true }).click();
    await page.locator('.wf-stepper .wf-stepper-item').nth(2).waitFor();
    assert.equal(await page.locator('.wf-saved-rail').isVisible(), true);
    assert.equal(await page.locator('.wf-studio-inspector').isVisible(), true);
    assert.equal(await page.locator('.wf-approval-gate').isVisible(), true);
    if (shotDir) {
      await page.screenshot({ path: path.join(shotDir, 'workflow-fullpage-matte-yellow.png') });
    }
    await page.getByRole('button', { name: '워크플로 닫기', exact: true }).click();
    await page.locator('#workflow-dialog').waitFor({ state: 'hidden' });

    // Verify full-page Unified Plugins & Toolchain Hub via unified left rail
    await page.locator('#nav-plugins').click();
    await page.waitForURL('**/#plugins');
    await page.locator('#plugins-hub-page').waitFor({ state: 'visible' });
    await page.locator('#plugins-panel').waitFor({ state: 'visible' });
    await page.locator('.plugin-component-chips .plugin-comp-chip').first().waitFor({ state: 'visible' });
    assert.equal(await page.locator('.plugin-inspector').first().isVisible(), true);
    await page.locator('#plugin-tab-antigravity').click();
    await page.locator('#plugin-pane-antigravity .plugin-card').first().waitFor({ state: 'visible' });
    assert.equal(await page.locator('#plugin-pane-antigravity .plugin-inspector').isVisible(), true);
    await page.locator('#plugin-tab-codex').click();
    await page.locator('#hub-tab-tools').click();
    await page.waitForURL('**/#plugins/tools');
    await page.locator('#toolchain-panel .tool-account').nth(2).waitFor({ state: 'visible' });
    assert.equal(await page.locator('#hub-tab-tools').getAttribute('aria-selected'), 'true');
    assert.equal(await page.locator('#hub-tab-plugins').getAttribute('aria-selected'), 'false');
    if (shotDir) {
      await page.locator('#theme-switcher').getByRole('button', { name: '화이트 레드', exact: true }).click();
      await page.screenshot({ path: path.join(shotDir, 'toolchain-fullpage-swiss-red.png') });
      await page.locator('#hub-tab-plugins').click();
      await page.waitForURL('**/#plugins');
      await page.locator('#plugins-panel').waitFor({ state: 'visible' });
      await page.screenshot({ path: path.join(shotDir, 'plugins-fullpage-swiss-red.png') });
      await page.locator('#nav-documents').click();
      await page.locator('#documents-page').waitFor({ state: 'visible' });
      await page.locator('#document-vault-panel .vault-list article').first().waitFor({ state: 'visible' });
      await page.screenshot({ path: path.join(shotDir, 'documents-fullpage-swiss-red.png') });
      await page.locator('#theme-switcher').getByRole('button', { name: '블랙 옐로우', exact: true }).click();
    }

    // Verify settings round-trip still preserves chat scroll
    await page.locator('#nav-chat').click();
    await page.locator('#messages .message').first().waitFor();
    await page.locator('#messages').evaluate((node) => { node.scrollTop = 240; });
    await page.locator('#open-settings').click();
    await page.locator('#settings-page').waitFor({ state: 'visible' });
    await page.getByRole('button', { name: '← 작업실', exact: true }).click();
    await page.locator('#settings-page').waitFor({ state: 'hidden' });
    const afterSettings = await page.locator('#messages').evaluate((node) => node.scrollTop);
    assert.equal(afterSettings, savedScroll, 'scroll lost after settings round-trip');

    // 3. Verify 2-column cascading AI/Model menu (unclipped, all connected AIs, disabled unpaid model), permission pill toggle, attachment overflow, and 480x500 height >= 90px.
    await page.locator('#execution-summary').click();
    await page.locator('.exec-cascade').waitFor({ state: 'visible' });
    const menuBox = await page.locator('#execution-menu').boundingBox();
    assert.ok(menuBox.y > 0 && menuBox.height >= 160, 'execution menu must not be clipped: ' + JSON.stringify(menuBox));
    const lockedItem = page.locator('.exec-model-list').getByRole('menuitemradio', { name: /GPT-Pro-Locked/ });
    assert.equal(await lockedItem.isDisabled(), true);
    assert.match(await lockedItem.textContent(), /무료 플랜/);
    await page.locator('.exec-agent-col').getByRole('menuitemradio', { name: /Antigravity/ }).click();
    const agyMenuBox = await page.locator('#execution-menu').boundingBox();
    assert.equal(Math.round(agyMenuBox.height), Math.round(menuBox.height), 'execution menu height must stay fixed across agents');
    assert.equal(Math.round(agyMenuBox.y), Math.round(menuBox.y), 'execution menu y must not jump across agents');
    await page.locator('.exec-model-list').getByRole('menuitemradio', { name: /Gemini Neon \(High\)/ }).first().click();
    assert.equal(await page.locator('#client').inputValue(), 'antigravity');
    assert.equal(await page.locator('#execution-summary').textContent(), 'Antigravity / Gemini Neon (High)');
    await page.locator('#execution-summary').click();
    await page.locator('.exec-agent-col').getByRole('menuitemradio', { name: /Claude/ }).click();
    await page.locator('.exec-model-list').getByRole('menuitemradio', { name: /claude-sonnet-4-6/ }).first().click();
    assert.equal(await page.locator('#client').inputValue(), 'claude');
    assert.equal(await page.locator('#model-picker').evaluate((n) => n.open), false);
    await page.locator('#execution-summary').click();
    await page.locator('.exec-agent-col').getByRole('menuitemradio', { name: /Codex/ }).click();
    await page.locator('.exec-model-list').getByRole('menuitemradio', { name: /gpt-5\.3-codex/ }).first().click();
    assert.equal(await page.locator('#client').inputValue(), 'codex');
    await page.locator('.mode-segmented').getByRole('button', { name: '수정 허용', exact: true }).click();
    assert.equal(await page.locator('#mode').inputValue(), 'workspace-write');
    await page.locator('.mode-segmented').getByRole('button', { name: '읽기 전용', exact: true }).click();
    assert.equal(await page.locator('#mode').inputValue(), 'read-only');
    await page.fill('#text', '작성 중인 긴 초안 내용입니다.\n'.repeat(60));
    await page.evaluate((ids) => window.materialGuard.restore('harness', ids), materials.map((m) => m.id));
    await page.locator('#attachment-chips .attachment-chip').nth(9).waitFor();
    await page.locator('#attachment-overflow-btn').waitFor({ state: 'visible' });
    assert.equal(await page.locator('#attachment-overflow-btn').textContent(), '첨부 10개 …');
    await page.locator('#attachment-overflow-btn').click();
    assert.equal(await page.locator('#attachment-overflow-btn').textContent(), '접기');
    await page.locator('#attachment-overflow-btn').click();
    assert.equal(await page.locator('#attachment-overflow-btn').textContent(), '첨부 10개 …');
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

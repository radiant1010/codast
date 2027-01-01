/* Connection dialog: one card per subscription CLI, its state, the one next step, and the folded manual settings. */
const fs=require('node:fs');
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const ORIGIN='http://localhost',INSTALL='irm https://antigravity.google/cli/install.ps1 | iex';
const TYPES={'.css':'text/css','.svg':'image/svg+xml','.woff2':'font/woff2','.js':'application/javascript'};
(async()=>{
 const browser=await chromium.launch({headless:true,channel:'msedge'});
 try{
  const context=await browser.newContext({viewport:{width:1200,height:900},permissions:['clipboard-read','clipboard-write']});
  const page=await context.newPage(),errors=[],calls=[];
  page.on('pageerror',error=>errors.push(error.message));
  const idle={state:'idle',message:''};
  const rows={codex:{state:'installed',auth:'ready',path:'C:/fixture/codex.exe'},claude:{state:'installed',auth:'check_required',path:'C:/fixture/claude.exe'},
   antigravity:{state:'missing',path:'',detail:'Antigravity 실행 파일을 찾지 못했습니다.',install_command:INSTALL}};
  const view=client=>({client,login:idle,...rows[client]});
  let chosen={status:'deferred',project:'sample',client:'codex'};
  const check=()=>{
   const row=view(chosen.client),ready=row.auth==='ready';
   const step=row.state!=='installed'?'client':!ready?'authentication':chosen.project?'complete':'project';
   return {...chosen,status:step==='complete'?'completed':'in_progress',step,connection:row};
  };
  const project={'/settings':{client:'codex',mode:'read-only',cwd:'.',context_paths:[]},'/workspace':{path:'C:/fixture/sample'},
   '/tasks':{tasks:[]},'/work-items':{items:[]},'/environment':{git:{state:'available',branch:'test'},ports:{values:[]},docker:{state:'available',containers:[]}},
   '/messages':{messages:[]},'/runs':{runs:[]},'/questions':{messages:[]},'/rules':{rules:[]},'/materials':{materials:[]},'/guard':{level:'strong',privacy_mode:'replace',fields:[]}};
  const replies={'/api/projects':{projects:['sample']},'/api/session-overview':{sessions:[],running:[],usage:[]},
   '/api/notifications':{events:[],cursor:0,has_more:false},'/api/clients/claude/options':{models:[]},
   '/api/clients/codex/status':{state:'available',limits:[],models:[]},'/api/clients/claude/status':{state:'token_expired',limits:[],models:[]}};
  await page.route(ORIGIN+'/**',async route=>{
   const path=new URL(route.request().url()).pathname,method=route.request().method();
   if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('app/web/templates/index.html','utf8')});
   if(path.startsWith('/static/'))return route.fulfill({contentType:TYPES[path.slice(path.lastIndexOf('.'))],body:fs.readFileSync('app/web'+path)});
   if(method!=='GET')calls.push(method+' '+path);
   if(path==='/api/onboarding'&&method==='PUT')chosen={...chosen,...route.request().postDataJSON()};
   if(path==='/api/onboarding')return route.fulfill({json:chosen});
   if(path==='/api/onboarding/check')return route.fulfill({json:check()});
   if(path==='/api/clients')return route.fulfill({json:{clients:Object.keys(rows).map(view)}});
   const [,client,action]=path.match(/^\/api\/clients\/(\w+)(?:\/([\w-]+))?$/)||[];
   if(action==='login'){rows[client].login={state:'waiting',message:'로그인 창에서 인증을 완료하세요.'};return route.fulfill({json:rows[client].login});}
   if(action==='login-instructions')return route.fulfill({json:{argv:[rows[client].path,'auth','login']}});
   if(client&&!action)return route.fulfill({json:{client,path:''}});
   if(path.startsWith('/api/projects/sample/'))return route.fulfill({json:project[path.slice('/api/projects/sample'.length)]||{}});
   return route.fulfill({json:replies[path]||{}});
  });
  await page.goto(ORIGIN+'/');
  await page.locator('#startup-loading').waitFor({state:'hidden'});
  // An agent nobody installed is a choice, not an alert; a usage lookup problem is not a login problem either.
  await page.locator('#login-claude').waitFor({state:'attached'});
  assert.deepEqual(await page.locator('#auth-alerts .client-auth-row>span').allTextContents(),['Claude: 로그인이 필요합니다.']);

  await page.evaluate(()=>window.openConnections());
  const dialog=page.getByRole('dialog',{name:'최초 연결 설정'}),group=dialog.getByRole('group',{name:'구독, 추가 요금 없음'});
  const card=name=>group.getByRole('radio',{name}),badges=()=>group.locator('.agent-badge').allTextContents();
  const action=name=>dialog.getByRole('button',{name,exact:true});
  const settled=async name=>{await page.waitForFunction(label=>{
   const input=[...document.querySelectorAll('#onboarding-dialog input[type=radio]')].find(node=>node.closest('label').textContent.includes(label));
   return input.checked&&!input.disabled;},name);};
  await dialog.getByRole('heading',{name:'프로젝트 선택'}).waitFor();
  assert.equal(await group.getByRole('radio').count(),3);
  assert.deepEqual(await group.locator('.agent-card-name').allInnerTexts(),['Claude 구독\nClaude Code','ChatGPT 구독\nCodex CLI','Gemini 구독\nAntigravity CLI']);
  assert.deepEqual(await badges(),['로그인 안 됨','로그인됨','설치 안 됨']);
  assert.equal(await card(/ChatGPT 구독/).isChecked(),true);
  for(const name of ['로그인','설치 명령 복사','다시 확인'])assert.equal(await action(name).isVisible(),false,name);

  // Manual settings stay folded until asked for.
  const path=dialog.getByLabel('CLI 실행 파일 경로'),advanced=dialog.getByText('고급 경로 및 수동 설정',{exact:true});
  assert.equal(await path.isVisible(),false);
  await advanced.focus();await page.keyboard.press('Enter');
  await path.waitFor();assert.equal(await path.inputValue(),'C:/fixture/codex.exe');
  for(const name of ['CLI 실행 파일 선택','CLI 자동 검색','경로 저장 및 연결 확인'])assert.equal(await action(name).isVisible(),true,name);
  await page.keyboard.press('Enter');await path.waitFor({state:'hidden'});

  // Arrow keys move the choice and keep the focus on it.
  await settled('ChatGPT 구독');await card(/ChatGPT 구독/).focus();await page.keyboard.press('ArrowDown');
  await settled('Gemini 구독');
  assert.equal(await card(/Gemini 구독/).isChecked(),true);
  assert.equal(await page.evaluate(()=>document.activeElement.value),'antigravity');
  assert.equal(chosen.client,'antigravity');
  await action('설치 명령 복사').waitFor();
  assert.equal(await dialog.locator('.agent-install code').innerText(),INSTALL);
  assert.equal(await action('로그인').isVisible(),false);assert.equal(await dialog.getByRole('heading',{name:'프로젝트 선택'}).isVisible(),false);
  await action('설치 명령 복사').click();
  await page.waitForFunction(()=>document.querySelector('#onboarding-dialog [role=status]').textContent.includes('복사했습니다'));
  assert.equal(await page.evaluate(()=>navigator.clipboard.readText()),INSTALL);

  // Installed now: the same button finds it and the next step becomes the login.
  rows.antigravity={state:'installed',auth:'unknown',path:'C:/fixture/agy.exe'};
  await action('다시 확인').click();await action('로그인').waitFor();
  assert.deepEqual(await badges(),['로그인 안 됨','로그인됨','확인 실패']);
  assert.equal(await action('설치 명령 복사').isVisible(),false);
  await action('로그인').click();
  await page.waitForFunction(()=>document.querySelector('#onboarding-dialog [role=status]').textContent.includes('인증을 완료하세요'));
  assert.deepEqual(calls.filter(call=>call.endsWith('/login')),['POST /api/clients/antigravity/login']);
  assert.equal(await action('로그인').isDisabled(),true);
  rows.antigravity={...rows.antigravity,auth:'ready',login:{state:'ready',message:'로그인을 확인했습니다.'}};
  await dialog.getByRole('heading',{name:'프로젝트 선택'}).waitFor({timeout:10000});
  assert.deepEqual(await badges(),['로그인 안 됨','로그인됨','로그인됨']);

  // A CLI that does not answer can only be checked again.
  rows.claude={state:'error',auth:'unknown',path:'C:/fixture/claude.exe',detail:'CLI 확인에 실패했습니다.'};
  await settled('Gemini 구독');await card(/Claude 구독/).check();await settled('Claude 구독');
  assert.deepEqual(await badges(),['확인 실패','로그인됨','로그인됨']);
  assert.equal(await action('다시 확인').isVisible(),true);assert.equal(await action('로그인').isVisible(),false);

  fs.mkdirSync('docs/internal/screenshots',{recursive:true});
  for(const [width,unfold] of [[1200,false],[390,false],[390,true]]){
   await page.setViewportSize({width,height:844});
   await dialog.locator('details').evaluate((node,open)=>{node.open=open;},unfold);
   const wide=await dialog.evaluate(node=>[node,...node.querySelectorAll('*')].filter(item=>item.scrollWidth>item.clientWidth+1&&getComputedStyle(item).overflowX!=='visible'||item.getBoundingClientRect().right>innerWidth).map(item=>item.tagName+'.'+item.className));
   assert.deepEqual(wide,[],'no sideways scrolling at '+width);
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
   await dialog.screenshot({path:`docs/internal/screenshots/connection-cards-${width}${unfold?'-open':''}.png`});
  }
  await page.setViewportSize({width:1200,height:900});
  await settled('Claude 구독');await card(/Gemini 구독/).check();await settled('Gemini 구독');
  await action('선택한 프로젝트에서 시작').click();await dialog.waitFor({state:'hidden'});
  assert.equal(await page.locator('#client').inputValue(),'antigravity');
  assert.match(await page.locator('#execution-summary').textContent(),/^Antigravity \//);
  assert.deepEqual(errors,[]);
  console.log('Connection card browser checks passed: three cards, four badges, one next step, folded manual settings, keyboard, 390px layout');
 }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exit(1);});

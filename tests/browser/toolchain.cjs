const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require('playwright');
(async()=>{
  const browser=await chromium.launch({headless:true,channel:'msedge'});
  const page=await browser.newPage({viewport:{width:1360,height:1000}});
  const errors=[],mutations=[];
  page.on('pageerror',error=>errors.push(error.message));
  const catalog=JSON.parse(fs.readFileSync('app/defaults/tool-catalog.json','utf8'));
  const report=()=>({catalog_version:1,clients:{codex:{state:'installed',auth:'ready'},claude:{state:'installed',auth:'check_required'}},
    tools:catalog.tools.map(item=>({...item,clients:Object.fromEntries(['codex','claude'].map(client=>[client,{state:client==='codex'?'installed':'missing',versions:client==='codex'?['1.0']:[],connection:item.account?'not_verified':'not_required',guide:item.clients[client].guide}]))}))});
  await page.route('http://harness.test/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path==='/')return route.fulfill({contentType:'text/html',body:fs.readFileSync('app/web/templates/index.html','utf8')});
    if(path.startsWith('/static/'))return route.fulfill({contentType:path.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync('app/web'+path)});
    if(route.request().method()!=='GET')mutations.push(path);
    if(path==='/api/toolchain')return route.fulfill({json:report()});
    const replies={'/api/projects':{projects:[]},'/api/onboarding':{status:'deferred'},'/api/notifications':{events:[],cursor:0,has_more:false},'/api/session-overview':{sessions:[],running:[],usage:[]}};
    return route.fulfill({json:replies[path]||{}});
  });
  try{
    await page.goto('http://harness.test/#settings/tools');
    await page.locator('#tool-card-github').waitFor();
    await page.locator('#tool-refresh').waitFor({state:'visible'});
    assert.match(await page.locator('.tool-accounts').innerText(),/로그인 필요/);
    assert.deepEqual(await page.locator('.tool-card h2').allInnerTexts(),['GitHub','Notion','문서 작업']);
    await page.locator('#tool-guide-github-codex').click();
    assert.match(await page.locator('#tool-help').innerText(),/GitHub/);
    await page.locator('#tool-guide-notion-claude').click();
    assert.match(await page.locator('#tool-help').innerText(),/Notion/);
    assert.doesNotMatch(await page.locator('#tool-help').innerText(),/GitHub/);
    assert.equal(page.context().pages().length,1);
    await page.locator('#tool-help button').click();
    assert.equal(await page.evaluate(()=>document.activeElement.id),'tool-guide-notion-claude');
    await page.locator('#tool-refresh').click();
    await page.locator('#toolchain-panel[aria-busy=false]').waitFor();
    assert.deepEqual(mutations,[]);
    fs.mkdirSync('docs/internal/screenshots',{recursive:true});
    await page.screenshot({path:'docs/internal/screenshots/toolchain-desktop.png',fullPage:true});
    await page.setViewportSize({width:390,height:844});
    await page.screenshot({path:'docs/internal/screenshots/toolchain-mobile.png',fullPage:true});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>window.innerWidth),false);
    assert.deepEqual(errors,[]);
    console.log('PASS: tool status per CLI, selected guide, refresh, mobile layout; nothing installed and no login popup.');
  }finally{await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});

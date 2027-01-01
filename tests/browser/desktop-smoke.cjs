/* Real Electron, a real first-run setup and a real CODAST server in a temporary copy of the project.
   Run: NODE_PATH="$APPDATA/npm/node_modules" node tests/browser/desktop-smoke.cjs
   CODAST_DESKTOP_EXE tests the packaged app instead of desktop/. */
const assert=require('node:assert/strict'),fs=require('node:fs'),net=require('node:net'),os=require('node:os'),path=require('node:path');
const {spawn,execFileSync}=require('node:child_process');
const {_electron}=require('playwright');

const repo=path.resolve(__dirname,'../..'),base=fs.mkdtempSync(path.join(os.tmpdir(),'codast 데스크톱 '));
const home=path.join(base,'project'),data=path.join(base,'user data'),record=path.join(home,'.local/server.json');
const executablePath=process.env.CODAST_DESKTOP_EXE||path.join(repo,'desktop/node_modules/electron/dist/electron.exe');
const args=[...(process.env.CODAST_DESKTOP_EXE?[]:[path.join(repo,'desktop')]),'--user-data-dir='+data];
const logFile=path.join(data,'logs/desktop.log'),started=[];
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const alive=pid=>{try{process.kill(pid,0);return true;}catch{return false;}};
async function until(check,message,limit=15000){const end=Date.now()+limit;for(;;){const value=await check();if(value)return value;assert.ok(Date.now()<end,message);await sleep(50);}}
const serverPid=()=>{try{return JSON.parse(fs.readFileSync(record)).pid;}catch{return 0;}};
const freePort=()=>new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const {port}=s.address();s.close(()=>r(port));});});
let env;
async function launch(){const app=await _electron.launch({executablePath,args,env,timeout:30000});app.pid=await app.evaluate(()=>process.pid);started.push(app.pid);app.context().setDefaultTimeout(10000);return app;}
const find=(app,test,message,limit)=>until(()=>app.windows().find(w=>!w.isClosed()&&test(w.url())),message,limit);
const splashOf=app=>find(app,url=>url.startsWith('file:'),'splash window');
async function mainOf(app,limit=180000){
  const page=await find(app,url=>url.startsWith('http://127.0.0.1:'),'main window',limit);
  await page.locator('#startup-loading').waitFor({state:'hidden'});
  await until(async()=>app.windows().length===1,'splash must close');return page;
}
async function closeAll(app){const pid=serverPid();await app.evaluate(({app})=>{app.quit();}).catch(()=>{});await until(()=>!alive(app.pid),'the app must exit');return pid;}
async function step(name,work){const from=Date.now();await work();console.log('ok',name,((Date.now()-from)/1000).toFixed(1)+'s');}

(async()=>{
  fs.mkdirSync(home);
  // A filter keeps cpSync off its native path. Like rmSync, that aborts Node 24 on Korean folder names.
  const copy=name=>fs.cpSync(path.join(repo,name),path.join(home,name),{recursive:true,filter:file=>path.basename(file)!=='__pycache__'});
  ['app','start.py','codast.ps1','pyproject.toml','uv.lock','.python-version'].forEach(copy);
  if(fs.existsSync(path.join(repo,'.local/ocr')))copy('.local/ocr');
  const port=await freePort();env={...process.env,CODAST_HOME:home,CODAST_PORT:String(port)};
  for(const name of ['HARNESS_WORKSPACES','HARNESS_DB','ELECTRON_RUN_AS_NODE','VIRTUAL_ENV','UV_PROJECT_ENVIRONMENT'])delete env[name];
  const origin='http://127.0.0.1:'+port,venv=path.join(home,'.venv');
  const lock=fs.readFileSync(path.join(home,'uv.lock'));

  await step('a failed first setup explains itself and a retry completes it',async()=>{
    fs.writeFileSync(path.join(home,'uv.lock'),'broken lock file');
    const app=await launch(),splash=await splashOf(app),retry=splash.getByRole('button',{name:'다시 시도',exact:true});
    await retry.waitFor({state:'visible',timeout:60000});
    assert.match(await splash.locator('#title').textContent(),/설치하지 못했습니다/);
    assert.match(await splash.locator('#detail').textContent(),/인터넷 연결/);
    assert.equal(await splash.evaluate(()=>getComputedStyle(document.body).backgroundColor),'rgb(14, 14, 14)','the splash style must load');
    assert.match(await splash.locator('#line').textContent(),/\S/);
    assert.equal(await splash.locator('#log').textContent(),logFile);
    assert.ok(!fs.existsSync(record),'no server may start after a failed setup');
    fs.writeFileSync(path.join(home,'uv.lock'),lock);await retry.click();
    await splash.getByText('Python과 패키지를 설치하는 중입니다',{exact:false}).waitFor({timeout:30000});
    const page=await mainOf(app);assert.ok(fs.existsSync(path.join(venv,'Scripts/python.exe')));
    assert.equal(new URL(page.url()).origin,origin);

    // The page is isolated, reaches only the local server and can change data through the origin check.
    assert.deepEqual(await page.evaluate(()=>[typeof require,typeof process,typeof codastDesktop,typeof codastSplash]),['undefined','undefined','object','undefined']);
    assert.equal(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isMenuBarVisible()),false);
    const requests=[];page.on('request',request=>requests.push(request.url()));
    await page.evaluate(()=>api('/projects','POST',{name:'smoke'}));await page.reload();await page.locator('#startup-loading').waitFor({state:'hidden'});
    assert.ok(requests.length>10&&requests.every(url=>url.startsWith(origin+'/')||url.startsWith('data:')),'external request');
    assert.equal(await page.evaluate(async()=>(await navigator.permissions.query({name:'clipboard-write'})).state),'granted');
    assert.equal(await page.evaluate(()=>Notification.requestPermission()),'denied');

    // Links: web links go to the default browser, everything else stays closed.
    await app.evaluate(({shell})=>{global.opened=[];shell.openExternal=async url=>{global.opened.push(url);};});
    await page.evaluate(()=>{for(const url of ['https://example.com/a','file:///C:/Windows/System32/calc.exe','ms-settings:'])window.open(url);location.href='https://example.com/b';});
    await sleep(500);
    assert.deepEqual(await app.evaluate(()=>global.opened),['https://example.com/a']);
    assert.equal(new URL(page.url()).origin,origin);assert.equal(app.windows().length,1);
    // Playwright keeps waiting for the navigation that the app refused.
    await page.reload();await page.locator('#startup-loading').waitFor({state:'hidden'});

    // Electron has no prompt(): the page dialog answers, and Escape cancels.
    const ask=()=>page.evaluate(()=>{window.answer='waiting';askText('새 채팅 이름','기존').then(value=>{window.answer=value;});});
    const answered=async()=>{await page.waitForFunction(()=>window.answer!=='waiting');return page.evaluate(()=>window.answer);};
    const input=page.getByRole('textbox',{name:'새 채팅 이름',exact:true});
    await ask();assert.equal(await input.inputValue(),'기존');await input.fill('바꾼 이름');await input.press('Enter');
    assert.equal(await answered(),'바꾼 이름');
    await ask();await input.press('Escape');assert.equal(await answered(),null);assert.equal(await page.locator('#ask-text-value').count(),0);

    // A second start focuses the running window instead of opening another one.
    const before=serverPid();
    await app.evaluate(({BrowserWindow})=>{const w=BrowserWindow.getAllWindows()[0];w.setBounds({x:60,y:50,width:1000,height:700});w.minimize();});
    await until(()=>app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].isMinimized()),'window must minimize');
    const second=spawn(executablePath,args,{env,stdio:'ignore'});
    assert.equal(await new Promise(r=>second.once('exit',r)),0);
    await until(()=>app.evaluate(({BrowserWindow})=>{const all=BrowserWindow.getAllWindows();return all.length===1&&!all[0].isMinimized()&&all[0].isVisible();}),'the first window must come back');
    assert.equal(serverPid(),before);

    // An unsaved document asks before closing; staying keeps both the window and the server.
    await page.evaluate(()=>{window.addEventListener('beforeunload',window.hold=event=>{event.preventDefault();event.returnValue='';});});
    await page.mouse.click(5,5);
    await app.evaluate(({dialog})=>{global.asked=0;dialog.showMessageBoxSync=()=>{global.asked++;return 1;};});
    await app.evaluate(({app})=>{app.quit();});
    await until(()=>app.evaluate(()=>global.asked===1),'unsaved work must ask');
    assert.ok(alive(before)&&!page.isClosed());
    await page.evaluate(()=>window.removeEventListener('beforeunload',window.hold));
    const pid=await closeAll(app);assert.equal(pid,before);assert.ok(!alive(pid),'python.exe must not outlive the app');assert.ok(!fs.existsSync(record));
  });

  await step('the second start skips setup and restores the window',async()=>{
    const app=await launch(),page=await mainOf(app);
    assert.doesNotMatch(fs.readFileSync(logFile,'utf8'),/Preparing Python/);
    assert.match(fs.readFileSync(path.join(data,'logs/desktop.previous.log'),'utf8'),/Preparing Python/);
    assert.deepEqual(await app.evaluate(({BrowserWindow})=>BrowserWindow.getAllWindows()[0].getBounds()),{x:60,y:50,width:1000,height:700});

    // The server dies: explain it, and recover without restarting the app.
    process.kill(serverPid());
    const splash=await splashOf(app);await splash.getByText('서버가 예기치 않게 종료되었습니다',{exact:false}).waitFor();
    assert.ok(page.isClosed());await splash.getByRole('button',{name:'다시 시도',exact:true}).click();
    await mainOf(app);const pid=serverPid();assert.ok(alive(pid));

    // The app itself is killed: the server must notice and stop.
    process.kill(app.pid);await until(()=>!alive(pid),'python.exe must not outlive a crashed app');
  });

  await step('an idle server from a terminal is replaced on the same port',async()=>{
    const old=spawn(path.join(venv,'Scripts/python.exe'),['start.py','--port',String(port)],{cwd:home,stdio:'ignore',windowsHide:true});started.push(old.pid);
    const pid=await until(async()=>{try{return (await fetch(origin+'/api/projects')).ok&&serverPid();}catch{return 0;}},'terminal server',30000);
    const app=await launch(),page=await mainOf(app);
    assert.ok(!alive(pid));assert.notEqual(serverPid(),pid);assert.equal(new URL(page.url()).origin,origin);
    await closeAll(app);
  });

  await step('a server with running work is stopped only after confirmation',async()=>{
    const calls=path.join(base,'calls.txt');
    const busy=spawn(process.execPath,['-e',`const fs=require('fs');require('http').createServer((q,s)=>{fs.appendFileSync(${JSON.stringify(calls)},q.method+' '+q.url+'\\n');s.end(JSON.stringify({running:[{id:'r1',project:'smoke',cancellable:true}]}));}).listen(${port},'127.0.0.1',()=>fs.writeFileSync(${JSON.stringify(record)},JSON.stringify({pid:process.pid,port:${port}})))`],{stdio:'ignore'});
    started.push(busy.pid);await until(()=>serverPid()===busy.pid,'fake server');
    let app=await launch(),splash=await splashOf(app);
    await splash.getByText('진행 중인 작업 1개가 중단됩니다',{exact:false}).waitFor();
    await splash.getByRole('button',{name:'취소',exact:true}).click().catch(()=>{});await until(()=>!alive(app.pid),'the app must exit');
    assert.ok(alive(busy.pid),'cancelling must leave the previous server alone');assert.doesNotMatch(fs.readFileSync(calls,'utf8'),/POST/);
    app=await launch();splash=await splashOf(app);
    await splash.getByRole('button',{name:'종료하고 새로 시작',exact:true}).click();
    await mainOf(app);assert.ok(!alive(busy.pid));assert.match(fs.readFileSync(calls,'utf8'),/POST \/api\/projects\/smoke\/runs\/r1\/cancel/);
    const pid=await closeAll(app);assert.ok(!alive(pid));
  });

  await step('another program on the port is left alone',async()=>{
    const other=net.createServer();await new Promise(r=>other.listen(port,'127.0.0.1',r));
    const app=await launch(),page=await mainOf(app),used=Number(new URL(page.url()).port);
    assert.ok(used>port&&used<port+20);await closeAll(app);other.close();
  });
})().then(()=>console.log('desktop smoke passed'),error=>{console.error(error);try{console.error(fs.readFileSync(logFile,'utf8').slice(-3000));}catch{}process.exitCode=1;}).finally(async()=>{
  for(const pid of [...started,serverPid()])if(pid&&alive(pid))try{execFileSync('taskkill',['/PID',String(pid),'/T','/F'],{stdio:'ignore'});}catch{}
  await sleep(300);await fs.promises.rm(base,{recursive:true,force:true,maxRetries:10,retryDelay:200});process.exit();
});

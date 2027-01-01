/* The real installer on this Windows account: install, first start without uv, update, uninstall.
   Run: npm --prefix desktop run installer, then NODE_PATH="$APPDATA/npm/node_modules" node tests/browser/installer-smoke.cjs
   It uses the real install and data folders, so it refuses to run where CODAST is installed or has data. */
const assert=require('node:assert/strict'),fs=require('node:fs'),net=require('node:net'),os=require('node:os'),path=require('node:path');
const {execFileSync}=require('node:child_process');
const {_electron}=require('playwright');

const repo=path.resolve(__dirname,'../..'),{version}=require('../../desktop/package.json');
const setup=path.join(repo,'desktop/dist',`CODAST-Setup-${version}.exe`);
const program=path.join(process.env.LOCALAPPDATA,'Programs/codast-desktop'),data=path.join(process.env.LOCALAPPDATA,'CODAST');
const exe=path.join(program,'CODAST.exe'),uninstaller=path.join(program,'Uninstall CODAST.exe'),record=path.join(data,'.local/server.json');
const shortcut=path.join(process.env.APPDATA,'Microsoft/Windows/Start Menu/Programs/CODAST.lnk');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
const alive=pid=>{try{process.kill(pid,0);return true;}catch{return false;}};
async function until(check,message,limit=30000){const end=Date.now()+limit;for(;;){const value=await check();if(value)return value;assert.ok(Date.now()<end,message);await sleep(100);}}
const serverPid=()=>{try{return JSON.parse(fs.readFileSync(record)).pid;}catch{return 0;}};
const files=root=>fs.readdirSync(root,{recursive:true,withFileTypes:true}).filter(e=>e.isFile()).map(e=>path.relative(root,path.join(e.parentPath,e.name)).replaceAll('\\','/')).sort();
// uv hard-links packages from its cache, so the same file must count once.
const size=root=>{const seen=new Map();for(const name of files(root)){const {ino,size}=fs.statSync(path.join(root,name),{bigint:true});seen.set(ino,Number(size));}return ([...seen.values()].reduce((a,b)=>a+b,0)/1e6).toFixed(0)+' MB';};
async function step(name,work){const from=Date.now();await work();console.log('ok',name,((Date.now()-from)/1000).toFixed(1)+'s');}

if(fs.existsSync(program)||fs.existsSync(data)){console.error(`CODAST가 이미 설치되어 있거나 데이터가 있어 검사를 시작하지 않습니다: ${program}, ${data}`);process.exit(1);}
const base=fs.mkdtempSync(path.join(os.tmpdir(),'codast installer ')),log=path.join(base,'user data/logs/desktop.log');
const system=process.env.SystemRoot,env={...process.env};
for(const name of Object.keys(env))if(/^(path|uv_.*|codast_.*|harness_.*|virtual_env|electron_run_as_node)$/i.test(name))delete env[name];
// Only Windows itself: no uv, Python, Git or Node.js.
env.PATH=[path.join(system,'System32'),system,path.join(system,'System32/WindowsPowerShell/v1.0')].join(';');
async function launch(limit){
  const app=await _electron.launch({executablePath:exe,args:['--user-data-dir='+path.join(base,'user data')],env,timeout:30000});
  const pid=await app.evaluate(()=>process.pid);
  const page=await until(async()=>{
    const splash=app.windows().find(w=>!w.isClosed()&&w.url().startsWith('file:'));
    assert.notEqual(await splash?.evaluate(()=>document.body.className).catch(()=>''),'error','the splash window reports a failure');
    return app.windows().find(w=>!w.isClosed()&&w.url().startsWith('http://127.0.0.1:'));
  },'main window',limit);
  await until(()=>app.windows().length===1,'splash must close');await page.locator('#startup-loading').waitFor({state:'hidden'});
  return {app,page,pid,server:serverPid()};
}
const install=()=>{execFileSync(setup,['/S'],{env,timeout:120000});assert.ok(fs.existsSync(exe),'the program must be installed');};

(async()=>{
  env.CODAST_PORT=String(await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const {port}=s.address();s.close(()=>r(port));});}));
  let running;const workspaces=path.join(data,'workspaces'),outside=path.join(base,'outside');

  await step('the installer needs no administrator and carries exactly the tracked source',async()=>{
    install();assert.ok(!fs.existsSync(data),'installing alone must not create data');
    assert.ok(fs.existsSync(shortcut));assert.ok(!fs.existsSync(path.join(process.env.LOCALAPPDATA,'codast-desktop-updater')),'no second copy of the installer');
    const tracked=execFileSync('git',['ls-files','-z','app','docs/development-guide.md','start.py','codast.ps1','pyproject.toml','uv.lock','.python-version'],{cwd:repo,encoding:'utf8'});
    assert.deepEqual(files(path.join(program,'resources/codast')),tracked.split('\0').filter(Boolean).sort());
    console.log('   installer',(fs.statSync(setup).size/1e6).toFixed(1)+' MB, installed',size(program));
  });

  await step('the first start downloads uv, Python and packages into the data folder',async()=>{
    running=await launch(400000);const text=fs.readFileSync(log,'utf8');
    assert.match(text,/Installing uv from astral\.sh/);assert.ok(fs.existsSync(path.join(data,'.local/uv/uv.exe')));
    assert.match(fs.readFileSync(path.join(data,'.venv/pyvenv.cfg'),'utf8'),new RegExp('home = '+path.join(data,'.local','uv-python').replace(/[\\.]/g,'\\$&'),'i'),'Python must be its own download');
    await running.page.evaluate(()=>api('/projects','POST',{name:'설치-검사'}));
    assert.match(await running.page.evaluate(async()=>JSON.stringify(await api('/projects'))),/설치-검사/);
    console.log('   data folder',size(data));
  });

  await step('updating while the app runs keeps packages and records',async()=>{
    const packages=fs.statSync(path.join(data,'.venv/pyvenv.cfg')).mtimeMs;
    install();assert.ok(!alive(running.pid));await until(()=>!alive(running.server),'the server must stop');
    assert.equal(fs.statSync(path.join(data,'.venv/pyvenv.cfg')).mtimeMs,packages);
    running=await launch(60000);assert.doesNotMatch(fs.readFileSync(log,'utf8'),/Preparing Python/);
    assert.match(await running.page.evaluate(async()=>JSON.stringify(await api('/projects'))),/설치-검사/);
  });

  await step('closing the window stops the server',async()=>{
    await running.app.evaluate(({app})=>{app.quit();}).catch(()=>{});
    await until(()=>!alive(running.pid)&&!alive(running.server),'nothing may keep running');assert.ok(!fs.existsSync(record));
  });

  await step('uninstalling while the app runs removes the program and packages, never records or linked folders',async()=>{
    fs.mkdirSync(outside);fs.writeFileSync(path.join(outside,'mine.txt'),'mine');
    fs.symlinkSync(outside,path.join(data,'.local/link'),'junction');fs.symlinkSync(outside,path.join(data,'app/link'),'junction');
    running=await launch(60000);const before=files(workspaces);assert.ok(before.some(name=>name.endsWith('harness.sqlite3')));
    execFileSync(uninstaller,['/S'],{env}); // It continues in a copy of itself, so wait for the result.
    await until(()=>!fs.existsSync(program)&&!alive(running.server),'the program must be removed',60000);
    assert.deepEqual(fs.readdirSync(data),['workspaces']);await until(()=>!fs.existsSync(shortcut),'the shortcut must be removed');
    const database=name=>/sqlite3-(wal|shm)$/.test(name);
    assert.deepEqual(files(workspaces).filter(name=>!database(name)),before.filter(name=>!database(name)));
    assert.equal(fs.readFileSync(path.join(outside,'mine.txt'),'utf8'),'mine');
  });
})().then(()=>console.log('installer smoke passed'),error=>{console.error(error);try{console.error(fs.readFileSync(log,'utf8').slice(-3000));}catch{}process.exitCode=1;}).finally(async()=>{
  // Both folders were absent at the start, so everything in them belongs to this check.
  if(fs.existsSync(uninstaller)){try{execFileSync(uninstaller,['/S'],{env});}catch{}await until(()=>!fs.existsSync(program),'cleanup',60000).catch(error=>console.error(error.message));}
  await sleep(500);for(const folder of [data,base])await fs.promises.rm(folder,{recursive:true,force:true,maxRetries:10,retryDelay:200}).catch(error=>console.error(error.message));
  process.exit();
});

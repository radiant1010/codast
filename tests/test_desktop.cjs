// Desktop wrapper logic that needs no Electron: setup, ports, the previous server, shutdown, links and window bounds.
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),http=require('node:http'),net=require('node:net'),os=require('node:os'),path=require('node:path');
const {spawn}=require('node:child_process');
const backend=require('../desktop/backend.js'),{restoreBounds,sameOrigin,webLink}=require('../desktop/window.js');
const windows={skip:process.platform!=='win32'&&'Windows processes'};

function project(t,files={}){
  const root=fs.mkdtempSync(path.join(os.tmpdir(),'codast desktop '));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true,maxRetries:10,retryDelay:100}));
  for(const [name,text] of Object.entries(files)){fs.mkdirSync(path.dirname(path.join(root,name)),{recursive:true});fs.writeFileSync(path.join(root,name),text);}
  return root;
}
const log=(t,root)=>{const file=path.join(root,'desktop.log'),fd=fs.openSync(file,'a');t.after(()=>fs.closeSync(fd));return {file,fd};};
const alive=pid=>{try{process.kill(pid,0);return true;}catch{return false;}};
const gone=async pid=>{for(let i=0;i<60&&alive(pid);i++)await new Promise(r=>setTimeout(r,50));return !alive(pid);};
async function child(t,code,stdio=['pipe','pipe','ignore']){
  const started=spawn(process.execPath,['-e',code],{stdio,windowsHide:true});t.after(()=>started.kill());
  const line=await new Promise(resolve=>started.stdout.once('data',data=>resolve(String(data).trim())));
  return {child:started,line};
}
async function server(t,handler){
  const listener=http.createServer(handler);await new Promise(r=>listener.listen(0,'127.0.0.1',r));
  t.after(()=>{listener.closeAllConnections();listener.close();});return listener.address().port;
}
const freePort=()=>new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const {port}=s.address();s.close(()=>r(port));});});

test('the checkout is found from the packaged folder and nowhere else',t=>{
  const files={'start.py':'','codast.ps1':'','app/main.py':'','desktop/dist/win-unpacked/CODAST.exe':''};
  const root=project(t,files);
  assert.equal(backend.findRoot(path.join(root,'desktop/dist/win-unpacked')),root);
  assert.equal(backend.findRoot(project(t,{'start.py':''})),null);
});

test('the default port is used when free, otherwise the next ones in order',async t=>{
  const first=await freePort();
  assert.equal(await backend.choosePort(first),first);
  const taken=net.createServer();await new Promise(r=>taken.listen(first,'127.0.0.1',r));t.after(()=>taken.close());
  const next=await backend.choosePort(first);
  assert.ok(next>first&&next<first+20,String(next));
});

test('a previous server counts only when the recorded process owns the recorded port',windows,async t=>{
  const {child:running,line}=await child(t,"const s=require('http').createServer().listen(0,'127.0.0.1',()=>console.log(s.address().port))");
  const port=Number(line),root=project(t,{'.local/server.json':JSON.stringify({pid:running.pid,port})});
  const record=value=>fs.writeFileSync(path.join(root,'.local/server.json'),value);
  assert.deepEqual(await backend.previousServer(root),{pid:running.pid,port});
  record(JSON.stringify({pid:process.pid,port}));assert.equal(await backend.previousServer(root),null);
  record(JSON.stringify({pid:running.pid,port:await freePort()}));assert.equal(await backend.previousServer(root),null);
  record('{broken');assert.equal(await backend.previousServer(root),null);
  assert.equal(await backend.previousServer(project(t)),null);
});

test('only runs that the previous server can still cancel count as running work',async t=>{
  const port=await server(t,(request,response)=>{
    assert.equal(request.url,'/api/session-overview');
    response.end(JSON.stringify({running:[{id:'r1',project:'한글 이름',cancellable:true},{id:'r2',project:'old',cancellable:false}]}));
  });
  assert.deepEqual(await backend.runningJobs(port),[{id:'r1',project:'한글 이름'}]);
  assert.equal(await backend.runningJobs(await freePort()),null);
  const silent=await server(t,()=>{});
  assert.equal(await backend.runningJobs(silent,200),null);
});

test('replacing a server cancels its work first and leaves the programs it opened alone',windows,async t=>{
  const calls=[];
  const api=await server(t,(request,response)=>{calls.push(request.method+' '+request.url);response.end('{}');});
  const {child:old,line}=await child(t,"const c=require('child_process').spawn(process.execPath,['-e','setTimeout(()=>{},20000)'],{detached:true,stdio:'ignore'});console.log(c.pid);setInterval(()=>{},1e3)");
  const opened=Number(line);t.after(()=>{try{process.kill(opened);}catch{}});
  await backend.replaceServer({pid:old.pid,port:api},[{id:'r1',project:'한글'}]);
  assert.deepEqual(calls,['POST /api/projects/'+encodeURIComponent('한글')+'/runs/r1/cancel']);
  assert.ok(await gone(old.pid));assert.ok(alive(opened),'an IDE opened from CODAST must survive');
});

test('a server that does not answer is stopped together with its workers',windows,async t=>{
  const {child:old,line}=await child(t,"const c=require('child_process').spawn(process.execPath,['-e','setTimeout(()=>{},20000)'],{stdio:'ignore'});console.log(c.pid);setInterval(()=>{},1e3)");
  await backend.replaceServer({pid:old.pid,port:await freePort()},null);
  assert.ok(await gone(old.pid));assert.ok(await gone(Number(line)));
});

// node.exe stands in for uv.exe: "node sync ..." runs the fixture file named "sync" in the project folder.
function fakeUv(root,code){
  const uv=path.join(root,'.local/uv/uv.exe');fs.mkdirSync(path.dirname(uv),{recursive:true});
  try{fs.linkSync(process.execPath,uv);}catch{fs.copyFileSync(process.execPath,uv);}
  fs.writeFileSync(path.join(root,'sync'),`require('fs').writeFileSync('args.json',JSON.stringify([process.argv.slice(2),process.env.UV_PROJECT_ENVIRONMENT]));
    require('fs').writeFileSync('own.json',JSON.stringify(['UV_MANAGED_PYTHON','UV_PYTHON_INSTALL_DIR','UV_CACHE_DIR'].map(name=>process.env[name])));process.exit(${code})`);
}
test('setup is skipped only when Python exists and uv reports a synchronised environment',windows,async t=>{
  const root=project(t);fakeUv(root,0);
  assert.equal(await backend.environmentReady(root),false,'no Python yet');
  const python=path.join(root,'.venv/Scripts/python.exe');fs.mkdirSync(path.dirname(python),{recursive:true});fs.writeFileSync(python,'');
  assert.equal(await backend.environmentReady(root),true);
  assert.deepEqual(JSON.parse(fs.readFileSync(path.join(root,'args.json'))),[['--locked','--inexact','--check'],path.join(root,'.venv')]);
  fakeUv(root,1);assert.equal(await backend.environmentReady(root),false,'the lock file changed');
});

test('an installed app replaces its own files and keeps packages and records',async t=>{
  const source=project(t,{'start.py':'new','app/main.py':'new','app/한글/파일.txt':'x'}),read=(...names)=>fs.readFileSync(path.join(root,...names),'utf8');
  const root=project(t,{'start.py':'old','app/main.py':'old','app/removed.py':'old','.venv/a':'1','.local/ocr/model':'2','workspaces/.harness/harness.sqlite3':'3'});
  await backend.installSource(source,root,'1');
  assert.deepEqual([read('start.py'),read('app/main.py'),read('app/한글/파일.txt')],['new','new','x']);
  assert.ok(!fs.existsSync(path.join(root,'app/removed.py')),'a file the new version dropped must not stay');
  assert.deepEqual([read('.venv/a'),read('.local/ocr/model'),read('workspaces/.harness/harness.sqlite3')],['1','2','3']);
  fs.writeFileSync(path.join(root,'start.py'),'kept');
  await backend.installSource(source,root,'1');assert.equal(read('start.py'),'kept','the same version is copied once');
  await backend.installSource(source,root,'2');assert.equal(read('start.py'),'new');
  fs.writeFileSync(path.join(root,'start.py'),'kept');fs.utimesSync(source,1,1);
  await backend.installSource(source,root,'2');assert.equal(read('start.py'),'new','a rebuilt or reinstalled app counts as new');
});

test('the data folder is created on the first start, and an interrupted copy is repeated',windows,async t=>{
  const source=project(t,{'start.py':'new','app/main.py':'new'}),root=path.join(project(t),'new folder','CODAST');
  await backend.installSource(source,root,'1');
  const {child:holder}=await child(t,`process.chdir(${JSON.stringify(path.join(root,'app'))});console.log(1);setInterval(()=>{},1e3)`);
  await assert.rejects(backend.installSource(source,root,'2'));
  holder.kill();assert.ok(await gone(holder.pid));
  await backend.installSource(source,root,'1');
  assert.equal(fs.readFileSync(path.join(root,'app/main.py'),'utf8'),'new','a half replaced folder must not pass as version 1');
});

test('only an installed app keeps Python and the uv cache in its own folder',windows,async t=>{
  const names=['UV_MANAGED_PYTHON','UV_PYTHON_INSTALL_DIR','UV_CACHE_DIR'],shared=names.map(name=>process.env[name]??null);
  const root=project(t,{'.venv/Scripts/python.exe':'','codast.ps1':'param($Command)\n"'+names.map(name=>'$env:'+name).join('|')+'"'});fakeUv(root,0);
  const check=async()=>{await backend.environmentReady(root);return JSON.parse(fs.readFileSync(path.join(root,'own.json')));};
  const {file,fd}=log(t,root),setup=async()=>{await backend.finished(backend.startSetup(root,fd));return backend.lastLine(file);};
  assert.deepEqual(await check(),shared);assert.equal(await setup(),shared.map(value=>value??'').join('|'));
  await backend.installSource(project(t),root,'1');
  const own=['1',path.join(root,'.local','uv-python'),path.join(root,'.local','uv-cache')];
  assert.deepEqual(await check(),own);assert.equal(await setup(),own.join('|'));
});

test('setup runs the shared launcher, logs Korean text intact and reports its exit code',windows,async t=>{
  const script=code=>'param($Command)\nWrite-Host "$Command \uD55C\uAE00 \uB85C\uADF8"\nexit '+code;
  const root=project(t,{'codast.ps1':'\ufeff'+script(0)}),{file,fd}=log(t,root);
  await backend.finished(backend.startSetup(root,fd));
  assert.match(fs.readFileSync(file,'utf8'),/setup 한글 로그/);assert.equal(backend.lastLine(file),'setup 한글 로그');
  fs.writeFileSync(path.join(root,'codast.ps1'),'\ufeff'+script(7));
  await assert.rejects(backend.finished(backend.startSetup(root,fd)),/7/);
});

test('the last log line skips blank lines, colours and a missing file',t=>{
  const root=project(t,{'a.log':'first\n\u001b[32mINFO\u001b[0m:  second\n\n'});
  assert.equal(backend.lastLine(path.join(root,'a.log')),'INFO:  second');assert.equal(backend.lastLine(path.join(root,'none.log')),'');
});

test('readiness waits for the project API and fails as soon as the server exits',async t=>{
  let requests=0;
  const port=await server(t,(request,response)=>{requests++;response.statusCode=request.url==='/api/projects'&&requests>2?200:503;response.end('[]');});
  const {child:running}=await child(t,'console.log(1);setInterval(()=>{},1e3)');
  await backend.waitReady(port,running);assert.equal(requests,3);
  const {child:dying}=await child(t,'console.log(1);setTimeout(()=>process.exit(3),100)');
  await assert.rejects(backend.waitReady(await freePort(),dying),/3/);
});

test('closing stdin is enough for a healthy server',async t=>{
  const {child:running}=await child(t,"console.log(1);process.stdin.resume().on('end',()=>process.exit(0))");
  await backend.stop(running,5000);assert.equal(running.exitCode,0);
  await backend.stop(running,5000);
});

test('a server that ignores the request is stopped with its whole tree',windows,async t=>{
  const {child:running,line}=await child(t,"const c=require('child_process').spawn(process.execPath,['-e','setTimeout(()=>{},20000)'],{stdio:'ignore'});console.log(c.pid);setInterval(()=>{},1e3)");
  await backend.stop(running,200);
  assert.ok(await gone(running.pid));assert.ok(await gone(Number(line)));
});

test('only the local server is internal and only web links leave the app',()=>{
  const origin='http://127.0.0.1:8765';
  assert.ok(sameOrigin('http://127.0.0.1:8765/#a',origin));
  for(const url of ['http://127.0.0.1:8766/','http://127.0.0.1:8765.evil.test/','https://127.0.0.1:8765/','file:///C:/a','nope'])assert.equal(sameOrigin(url,origin),false,url);
  assert.ok(webLink('https://example.com/a')&&webLink('http://example.com'));
  for(const url of ['file:///C:/Windows/System32/calc.exe','ms-settings:','javascript:alert(1)','mailto:a@b.c','nope'])assert.equal(webLink(url),false,url);
});

test('window bounds are restored only when they are valid and still on a screen',()=>{
  const screens=[{x:0,y:0,width:1920,height:1040}],saved={x:100,y:80,width:1200,height:800,maximized:true};
  assert.deepEqual(restoreBounds(saved,screens),saved);
  const fallback={width:1360,height:900,maximized:false};
  for(const value of [null,{},{...saved,width:'x'},{...saved,x:5000},{...saved,y:-2000},{...saved,width:10}])assert.deepEqual(restoreBounds(value,screens),fallback);
});

test('closing the app during setup stops the installer at once',windows,async t=>{
  const {child:running}=await child(t,'console.log(1);setInterval(()=>{},1e3)',['ignore','pipe','ignore']),from=Date.now();
  await backend.stop(running);
  assert.ok(await gone(running.pid));assert.ok(Date.now()-from<4000,'setup has no stdin to close, so waiting is pointless');
});

test('the notices name the exact versions that the installer is built from',()=>{
  const folder=path.join(__dirname,'../desktop'),{devDependencies}=require('../desktop/package.json');
  const text=fs.readFileSync(path.join(folder,'THIRD-PARTY-NOTICES.txt'),'utf8').toLowerCase();
  for(const [name,version] of Object.entries(devDependencies))assert.ok(text.includes(name+' '+version),`THIRD-PARTY-NOTICES.txt must be reviewed for ${name} ${version}`);
});

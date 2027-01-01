/* What the built installer carries: every program file must be named in the notices it ships. Nothing is installed.
   Run: npm --prefix desktop run installer, then node tests/browser/installer-contents.cjs */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {execFileSync}=require('node:child_process');

const desktop=path.resolve(__dirname,'../../desktop'),{version}=require(path.join(desktop,'package.json'));
const seven=path.join(desktop,'node_modules/electron-winstaller/vendor/7z-x64.exe');
const run=(...args)=>execFileSync(seven,args,{encoding:'utf8',maxBuffer:1<<26});
const list=archive=>[...run('l','-slt','-ba',archive).matchAll(/^Path = (.+?)\r?$/gm)].map(match=>match[1].replaceAll('\\','/'));

const work=fs.mkdtempSync(path.join(os.tmpdir(),'codast-contents-'));
try{
  const setup=process.argv[2]||path.join(desktop,'dist',`CODAST-Setup-${version}.exe`),outer=list(setup);
  const inner=outer.find(name=>name.endsWith('.7z'));assert.ok(inner,'the program archive must be in the installer');
  run('e',setup,inner,'-o'+work,'-y');const archive=path.join(work,path.basename(inner)),program=list(archive);
  for(const name of ['LICENSE.txt','THIRD-PARTY-NOTICES.txt','LICENSE.electron.txt','LICENSES.chromium.html','resources/codast/app/web/static/vendor/NOTICE.txt'])assert.ok(program.includes(name),name+' must be installed');
  run('e',archive,'THIRD-PARTY-NOTICES.txt','-o'+work,'-y');
  const notices=fs.readFileSync(path.join(work,'THIRD-PARTY-NOTICES.txt'),'utf8');
  const binaries=[...outer,...program].filter(name=>/\.(dll|exe|node|sys)$/i.test(name)).map(name=>path.basename(name));
  const ours=['CODAST.exe','Uninstall CODAST.exe'],unnamed=binaries.filter(name=>!ours.includes(name)&&!notices.includes(name));
  assert.deepEqual(unnamed,[],'program files without a notice');
  assert.ok(!binaries.includes('elevate.exe'));
  console.log('installer contents passed:',[...new Set(binaries)].sort().join(', '));
}finally{fs.rmSync(work,{recursive:true,force:true});}

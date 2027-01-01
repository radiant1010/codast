const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const source=fs.readFileSync('app/web/static/client-auth.js','utf8');
const installed=(client,auth,extra={})=>({client,state:'installed',auth,login:{state:'idle',message:''},...extra});
// Only what the notice uses: two lists of rows, each with one sentence and one button.
async function screen(clients,usage={}){
  class Node{
    constructor(tag,text=''){this.tag=tag;this.text=text??'';this.children=[];this.attributes={};}
    append(...nodes){this.children.push(...nodes);}
    prepend(...nodes){this.children.unshift(...nodes);}
    before(...nodes){page.append(...nodes);}
    replaceChildren(...nodes){this.children=nodes;}
    setAttribute(name,value){this.attributes[name]=value;}
    contains(){return false;}
    set textContent(value){this.text=value;}
    get textContent(){return [this.text,...this.children.map(node=>node.textContent)].join(' ').trim();}
  }
  const page=new Node('body');
  const context={window:{accountAuthStates:usage},el:(tag,text)=>new Node(tag,text),$:()=>page,
    button:(text,click)=>Object.assign(new Node('button',text),{click}),setTimeout(){},clearTimeout(){},
    document:{hidden:false,activeElement:null,addEventListener(){},querySelector:()=>page,querySelectorAll:()=>[]},
    api:async()=>({clients})};
  vm.runInNewContext(source,context);await context.window.clientAuth.check();
  const alerts=page.children.find(node=>node.id==='auth-alerts');
  return {auth:context.window.clientAuth,lines:alerts.children.map(line=>line.textContent)};
}

for(const state of ['token_expired','credentials_unavailable','error','rate_limited','unsupported'])test('a usage lookup that ends as '+state+' is not a login problem',async()=>{
  const ui=await screen([installed('codex','ready'),installed('claude','ready')],{codex:'available',claude:state});
  assert.deepEqual(ui.lines,[]);assert.equal(ui.auth.needsLogin('claude'),false);assert.equal(ui.auth.noticeCount(),0);
});
test('a refused sign-in still asks for a new login',async()=>{
  const ui=await screen([installed('codex','ready'),installed('claude','ready')],{claude:'login_required'});
  assert.deepEqual(ui.lines,['Claude: 로그인이 만료되었습니다. 로그인']);
});
test('a sign-in that could not be confirmed can be renewed from the notice',async()=>{
  const ui=await screen([installed('claude','unknown'),installed('codex','check_required')]);
  assert.deepEqual(ui.lines,['Claude: 로그인 상태를 확인하지 못했습니다. 로그인','Codex: 로그인이 필요합니다. 로그인']);
});
test('an unusable CLI leads to the connection settings instead of a login',async()=>{
  const ui=await screen([{client:'codex',state:'missing'},{client:'claude',state:'error',auth:'unknown'}]);
  assert.deepEqual(ui.lines,['Codex: CLI 설치 또는 경로 확인이 필요합니다. 연결 설정','Claude: CLI 상태를 확인하지 못했습니다. 연결 설정']);
});
test('Antigravity is announced only once it is installed',async()=>{
  const missing=await screen([installed('codex','ready'),{client:'antigravity',state:'missing',auth:undefined}]);
  assert.deepEqual(missing.lines,[]);assert.equal(missing.auth.noticeCount(),0);
  const signedOut=await screen([installed('antigravity','check_required')]);
  assert.deepEqual(signedOut.lines,['Antigravity: 로그인이 필요합니다. 로그인']);
});

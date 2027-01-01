const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),vm=require('node:vm');
const file='app/web/static/toolchain.js';
function screen(api){
  const nodes={};let page;
  class Node{
    constructor(tag,text='',cls=''){this.tag=tag;this.textContent=text;this.className=cls;this.children=[];this.attributes={};this.events={};this.value='';this.hidden=false;this.classList={add:()=>{}};}
    set id(value){this._id=value;nodes[value]=this;}get id(){return this._id;}
    append(...items){this.children.push(...items);}replaceChildren(...items){this.children=items;}
    setAttribute(key,value){this.attributes[key]=value;}addEventListener(key,fn){this.events[key]=fn;}
    async fire(key,event={}){await this['on'+key]?.(event);await this.events[key]?.(event);}focus(){}
  }
  const el=(...args)=>new Node(...args),button=(label,fn)=>{const n=el('button',label);n.onclick=fn;return n;};
  const context={el,button,api,window:{settingsPage:{register(key,label,node){page=node;}},openConnections(){}},console};
  vm.createContext(context);if(fs.existsSync(file))vm.runInContext(fs.readFileSync(file,'utf8'),context);
  const all=(n=page)=>n?[n,...n.children.flatMap(c=>all(c))]:[];
  return {nodes,all,get page(){return page;},open:()=>page?.fire('settings-open')};
}
const row=(id,state)=>({id,name:id,description:'description',url:'https://example.com',clients:Object.fromEntries(['codex','claude'].map(c=>[c,{state,connection:'not_verified',guide:id+' guide'}]))});
const report=()=>({clients:{codex:{state:'installed',auth:'ready'},claude:{state:'installed',auth:'check_required'}},tools:[row('github','missing'),row('notion','installed')]});
const says=(ui,text,node)=>ui.all(node).some(n=>String(n.textContent).includes(text));

test('opening the screen only reads and shows each tool with its state',async()=>{
  const calls=[];const ui=screen(async(...args)=>{calls.push(args);return report();});
  assert.ok(ui.page);await ui.open();
  assert.deepEqual(calls,[['/toolchain']]);
  assert.ok(says(ui,'로그인 필요'));
  assert.ok(says(ui,'설치 필요',ui.nodes['tool-card-github']));assert.ok(says(ui,'설치됨',ui.nodes['tool-card-notion']));
  assert.ok(says(ui,'자동으로 설치하거나 연결하지 않습니다'));
  assert.equal(ui.nodes['tool-install'],undefined);
});

test('connection instructions replace one pane without opening login windows',async()=>{
  const ui=screen(async()=>report());await ui.open();
  await ui.nodes['tool-guide-github-codex'].fire('click');
  assert.equal(ui.nodes['tool-help'].hidden,false);
  assert.ok(says(ui,'github guide',ui.nodes['tool-help']));
  await ui.nodes['tool-guide-notion-claude'].fire('click');
  assert.ok(!says(ui,'github guide',ui.nodes['tool-help']));
  assert.ok(says(ui,'notion guide',ui.nodes['tool-help']));
});

test('refreshing ignores a second click and keeps the reason of a failure',async()=>{
  let fail,calls=0;const ui=screen(async()=>{if(++calls===1)return report();return new Promise((resolve,reject)=>fail=reject);});
  await ui.open();const run=ui.nodes['tool-refresh'].fire('click');
  assert.equal(ui.nodes['tool-refresh'].disabled,true);
  await ui.nodes['tool-refresh'].fire('click');
  fail(new Error('연결 끊김'));await run;
  assert.equal(calls,2);assert.equal(ui.nodes['tool-refresh'].disabled,false);
  assert.ok(says(ui,'연결 끊김'));
});

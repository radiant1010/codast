const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('app/web/static/chat-state.js','utf8');
function screen(storage=new Map()){
  const nodes=Object.fromEntries(['text','client','cwd','mode','fresh','action','messages','task-name'].map(id=>[id,{value:'',checked:false,scrollTop:0}]));
  const context={window:{addEventListener(){}},document:{addEventListener(){}},
    localStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v)},
    sessionStorage:{getItem:()=>null,removeItem(){}},
    $:id=>nodes[id],selectedPaths:()=>context.paths,paths:[],offset:0,notice:()=>{},actionHint:()=>{}};
  context.window.loadModelChoices=async(model,reasoning_effort=null,ultracode=null)=>{context.model=model;context.reasoning={reasoning_effort,ultracode};};
  context.window.selectedConfiguredModel=()=>context.model;
  context.window.selectedReasoningSettings=()=>context.reasoning;
  vm.createContext(context);vm.runInContext(source,context);
  return {context,nodes,state:context.window.chatState,storage};
}
const defaults={client:'codex',model:null,cwd:'.',mode:'read-only',context_paths:[]};
async function open(ui,project,task){ui.state.pause();const result=await ui.state.restore(project,task,defaults);if(result){ui.context.paths=result.state.paths;ui.state.finish(result);}return result;}

test('chat switching and reload preserve independent effort and Ultracode choices',async()=>{
  const ui=screen();await open(ui,'one','A');ui.nodes.client.value='claude';ui.context.model='claude-opus-5';
  ui.context.reasoning={reasoning_effort:'medium',ultracode:true};
  await open(ui,'one','B');assert.equal(ui.context.reasoning.reasoning_effort,null);
  ui.context.reasoning={reasoning_effort:'ultra',ultracode:null};
  await open(ui,'one','A');assert.equal(ui.context.reasoning.reasoning_effort,'medium');assert.equal(ui.context.reasoning.ultracode,true);
  const reloaded=screen(ui.storage);await open(reloaded,'one','B');
  assert.equal(reloaded.context.reasoning.reasoning_effort,'ultra');assert.equal(reloaded.context.reasoning.ultracode,null);
});

test('legacy chat settings do not inherit newly added project reasoning overrides',async()=>{
  const storage=new Map([['codast.chat-state.v1',JSON.stringify({projects:{one:{chats:{'"A"':{client:'codex',model:null,text:'keep'}}}}})]]);
  const ui=screen(storage);const result=await ui.state.restore('one','A',{...defaults,client:'claude',reasoning_effort:'max',ultracode:true});
  ui.state.finish(result);
  assert.equal(ui.nodes.client.value,'codex');assert.equal(ui.context.reasoning.reasoning_effort,null);assert.equal(ui.context.reasoning.ultracode,null);
});

test('chat/project switching and reload preserve draft, settings, files and scroll',async()=>{
  const ui=screen();await open(ui,'one','A');
  ui.nodes.text.value='draft A';ui.nodes.client.value='codex';ui.context.model='selected-model';
  ui.context.paths=['docs/notes.md'];ui.nodes.mode.value='workspace-write';ui.nodes.messages.scrollTop=120;ui.context.offset=20;
  await open(ui,'one','B');assert.equal(ui.nodes.text.value,'');assert.equal(ui.nodes.client.value,'codex');
  ui.nodes.text.value='draft B';await open(ui,'two','A');ui.nodes.text.value='other project';
  await open(ui,'one','A');assert.equal(ui.nodes.text.value,'draft A');assert.equal(ui.nodes.client.value,'codex');
  assert.equal(ui.context.model,'selected-model');assert.equal(ui.context.paths[0],'docs/notes.md');
  assert.equal(ui.nodes.messages.scrollTop,120);assert.equal(ui.context.offset,20);
  const reloaded=screen(ui.storage);assert.equal(reloaded.state.lastProject(),'one');
  await open(reloaded,'one',reloaded.state.selected('one'));assert.equal(reloaded.nodes.text.value,'draft A');
  assert.ok(reloaded.state.drafts('one').includes('B'));
});

test('send clears only the submitted text; failure or a newer draft survives',async()=>{
  const ui=screen();await open(ui,'one','A');ui.nodes.text.value='submitted';ui.state.save();
  await open(ui,'one','B');ui.state.sent('one','A','submitted');await open(ui,'one','A');assert.equal(ui.nodes.text.value,'');
  ui.nodes.text.value='new text';ui.state.save();ui.state.sent('one','A','submitted');
  await open(ui,'one','B');await open(ui,'one','A');assert.equal(ui.nodes.text.value,'new text');
});

test('late model lookup cannot finish an obsolete chat restoration',async()=>{
  const ui=screen();let resolve;
  ui.context.window.loadModelChoices=()=>new Promise(done=>{resolve=done;});
  const old=ui.state.restore('one','old',defaults);
  ui.context.window.loadModelChoices=async()=>{};
  await open(ui,'one','new');ui.nodes.text.value='keep';ui.state.save();resolve();
  ui.state.finish(await old);assert.equal(ui.nodes.text.value,'keep');assert.equal(ui.state.selected('one'),'new');
});

test('broken browser storage does not prevent in-tab switching',async()=>{
  const storage=new Map([['codast.chat-state.v1','{broken']]);const ui=screen(storage);
  ui.context.localStorage.setItem=()=>{throw Error('quota');};
  await open(ui,'constructor','A');ui.nodes.text.value='recoverable';await open(ui,'constructor','B');
  await open(ui,'constructor','A');assert.equal(ui.nodes.text.value,'recoverable');
});

test('rename moves the draft and duplicate draft names are rejected',async()=>{
  const ui=screen();await open(ui,'one','A');ui.nodes.text.value='draft';
  ui.state.rename('one','A','A');await open(ui,'one','A');assert.equal(ui.nodes.text.value,'draft');
  ui.state.rename('one','A','renamed');await open(ui,'one','renamed');assert.equal(ui.nodes.text.value,'draft');
  assert.ok(!ui.state.drafts('one').includes('A'));
  await open(ui,'one','B');ui.nodes.text.value='other';ui.state.save();
  assert.throws(()=>ui.state.checkRename('one','renamed','B'),/같은 이름/);
});

test('request retries retain identity across reload and acknowledgement rotates it',async()=>{
  const ui=screen();ui.context.crypto=require('node:crypto').webcrypto;
  const payload={text:'run',task:'A',client:'mock'};
  const first=ui.state.request('one','A',payload);
  const reloaded=screen(ui.storage);reloaded.context.crypto=require('node:crypto').webcrypto;
  assert.equal(reloaded.state.request('one','A',payload),first);
  assert.notEqual(reloaded.state.request('one','B',payload),first);
  reloaded.state.acknowledge('one','A','unrelated');
  assert.equal(reloaded.state.request('one','A',payload),first);
  reloaded.state.acknowledge('one','A',first);
  assert.notEqual(reloaded.state.request('one','A',payload),first);
  assert.notEqual(reloaded.state.request('one','A',{...payload,text:'changed'}),first);
});

test('legacy mock drafts retain text but restore a real agent and clear mock model',async()=>{
  const ui=screen();await open(ui,'one','A');ui.nodes.text.value='keep draft';ui.nodes.client.value='mock';ui.context.model='test-only';ui.state.save();
  const result=await ui.state.restore('one','A',{...defaults,client:'claude'});ui.state.finish(result);
  assert.equal(ui.nodes.text.value,'keep draft');assert.equal(ui.nodes.client.value,'claude');assert.equal(ui.context.model,null);
  await open(ui,'one','B');ui.nodes.client.value='mock';ui.state.save();
  const fallback=await ui.state.restore('one','B',{...defaults,client:'mock'});ui.state.finish(fallback);
  assert.equal(ui.nodes.client.value,'codex');
});


test('stable IDs migrate drafts and retries, survive external rename and old title reuse',async()=>{
  const ui=screen();ui.context.crypto=require('node:crypto').webcrypto;
  await open(ui,'one','A');ui.nodes.text.value='keep';ui.state.save();
  const payload={text:'run',task:'A',client:'claude'};
  const request=ui.state.request('one','A',payload);
  ui.state.bind('one',[{id:'identity-one',task:'A'}]);
  assert.equal(ui.state.request('one','A',{...payload,chat_id:'identity-one'}),request);
  const reloaded=screen(ui.storage);reloaded.context.crypto=require('node:crypto').webcrypto;
  reloaded.state.bind('one',[{id:'identity-one',task:'renamed'},{id:'identity-two',task:'A'}]);
  assert.equal(reloaded.state.selected('one'),'renamed');
  await open(reloaded,'one','renamed');assert.equal(reloaded.nodes.text.value,'keep');
  assert.equal(reloaded.state.request('one','renamed',{...payload,task:'renamed',chat_id:'identity-one'}),request);
  await open(reloaded,'one','A');assert.equal(reloaded.nodes.text.value,'');
  reloaded.state.bind('two',[{id:'other-project',task:'renamed'}]);
  await open(reloaded,'two','renamed');assert.equal(reloaded.nodes.text.value,'');
});

test('accepted attachments clear only the originating draft and preserve new attachments',async()=>{
  const ui=screen();let selected=[];
  ui.context.window.materialGuard={selected:()=>selected,restore:(name,ids)=>{selected=[...ids];},consumed:ids=>{selected=selected.filter(x=>!ids.includes(x));}};
  await open(ui,'one','A');selected=['sent'];ui.nodes.text.value='request';ui.state.save();
  selected.push('new');ui.nodes.text.value='next request';ui.state.save();
  ui.state.sent('one','A','request',['sent']);assert.deepEqual(selected,['new']);
  await open(ui,'one','B');selected=['other'];ui.state.save();
  ui.state.sent('one','A','request',['new']);assert.deepEqual(selected,['other']);
  await open(ui,'one','A');assert.deepEqual(selected,[]);assert.equal(ui.nodes.text.value,'next request');
  const reloaded=screen(ui.storage);const restored=await reloaded.state.restore('one','A',defaults);
  assert.equal(restored.state.material_ids.length,0);
});

test('edits during remote restoration survive failure without losing the saved scroll',async()=>{
  for(const client of ['codex','claude']){
    const ui=screen();await open(ui,'one','A');ui.nodes.client.value=client;ui.nodes.messages.scrollTop=240;ui.state.save();ui.state.pause();
    ui.nodes.messages.scrollTop=0;const pending=await ui.state.restore('one','A',defaults);
    ui.nodes.text.value='typed before remote reads finish';ui.state.save();
    await open(ui,'one','B');await open(ui,'one','A');
    assert.equal(ui.nodes.text.value,'typed before remote reads finish');assert.equal(ui.nodes.client.value,client);
    assert.equal(ui.nodes.messages.scrollTop,240);
    ui.state.finish(pending);assert.equal(ui.nodes.text.value,'typed before remote reads finish');
  }
});

test('a chat keeps Antigravity after a reload',async()=>{
  const ui=screen();await open(ui,'one','A');ui.nodes.client.value='antigravity';ui.state.save();
  const reloaded=screen(ui.storage);await open(reloaded,'one','A');
  assert.equal(reloaded.nodes.client.value,'antigravity');
});

test('hidden message container does not overwrite saved scroll position with zero',async()=>{
  const ui=screen();ui.nodes.messages.clientHeight=400;
  await open(ui,'one','A');
  ui.nodes.messages.scrollTop=240;ui.state.save();
  // Simulate leaving chat for dashboard/settings where #console is hidden (clientHeight=0, scrollTop=0).
  ui.nodes.messages.clientHeight=0;ui.nodes.messages.scrollTop=0;
  ui.state.save();ui.state.pause();
  // Reopening while still hidden keeps pending scroll until visible again.
  const restored=await ui.state.restore('one','A',defaults);
  assert.equal(restored.state.scroll,240);
  ui.state.finish(restored);
  ui.nodes.messages.clientHeight=400;
  ui.state.applyPendingScroll();
  assert.equal(ui.nodes.messages.scrollTop,240);
});

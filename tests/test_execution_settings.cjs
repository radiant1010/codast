const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('app/web/static/execution-settings.js','utf8');
// Small DOM fixture for async settings transitions, without a browser dependency.
function screen(api,now=Date.now){
  const nodes={};
  class Element {
    constructor(tag='div',text=''){this.tag=tag;this.textContent=text;this.options=[];this.listeners={};this._value='';this.checked=false;}
    set id(value){nodes[value]=this;this._id=value;} get id(){return this._id;}
    set value(value){this._value=value;} get value(){return this._value;}
    get selectedOptions(){return this.options.filter(o=>o.value===this.value);}
    setAttribute(){} append(){} after(){} focus(){} contains(){return false;}
    addEventListener(name,fn){this.listeners[name]=fn;}
    replaceChildren(...items){this.options=items;this.value=items[0]?.value||'';}
    add(item){this.options.push(item);}
    change(value){this.value=value;return this.listeners.change?.();}
    toggle(checked){this.checked=checked;return this.listeners.change?.();}
  }
  for(const id of ['client','text','execution-menu','model-picker','execution-summary','project','cwd','task-name','fresh']){const n=new Element();n.id=id;}
  nodes.client.value='codex';
  const context={window:{chatState:{save(){}}},document:{addEventListener(){}},$:id=>nodes[id],
    el:(tag,text)=>new Element(tag,text),Option:class{constructor(text,value){this.textContent=text;this.value=value;this.disabled=false;}},
    api,Date:{now},notice(){},act:fn=>fn()};
  vm.runInNewContext(source,context);return {nodes,settings:context.window};
}
const row=(model,efforts,extra={})=>({model,displayName:model,supportedReasoningEfforts:efforts.map(reasoningEffort=>({reasoningEffort})),...extra});

test('resolved default is named without changing the inherited execution setting',async()=>{
  let request;
  const ui=screen(async path=>{request=path;return {default_model:'configured-model',models:[row('catalog-model',['high'],{isDefault:true})]};});
  ui.nodes.project.value='한글 프로젝트';ui.nodes.cwd.value='sub folder';
  await ui.settings.loadModelChoices();
  assert.match(request,/project=%ED%95%9C%EA%B8%80%20%ED%94%84%EB%A1%9C%EC%A0%9D%ED%8A%B8&cwd=sub%20folder/);
  assert.equal(ui.nodes['execution-summary'].textContent,'Codex / configured-model (기본)');
  assert.equal(ui.settings.selectedConfiguredModel(),null);
  assert.equal(ui.settings.selectedExecutionModel(),null);
  assert.equal(ui.nodes['execution-model'].value,'');
});

test('recent measured model is scoped to the current chat and never overrides an explicit choice',async()=>{
  const ui=screen(async()=>({models:[row('explicit-model',[])]}));
  ui.nodes.client.value='claude';ui.nodes.project.value='one';ui.nodes['task-name'].value='chat';
  await ui.settings.loadModelChoices();
  ui.settings.updateExecutionModels([
    {project:'other',task:'chat',client:'claude',execution_model:'wrong-project'},
    {project:'one',task:'other',client:'claude',execution_model:'wrong-chat'},
    {project:'one',task:'chat',client:'codex',execution_model:'wrong-agent'},
    {project:'one',task:'chat',client:'claude',execution_model:'measured-model'}]);
  assert.equal(ui.nodes['execution-summary'].textContent,'Claude / measured-model (최근 실행)');
  assert.equal(ui.settings.selectedExecutionModel(),null);
  ui.nodes['execution-model'].change('explicit-model');
  ui.settings.updateExecutionModels([]);
  assert.equal(ui.nodes['execution-summary'].textContent,'Claude / explicit-model');
  await ui.settings.loadModelChoices();
  assert.match(ui.nodes['execution-summary'].textContent,/모델 확인 필요/);
  assert.match(ui.nodes['execution-hint'].textContent,/모델을 선택/);
});

test('failed lookup and new conversations do not invent a default model',async()=>{
  const ui=screen(async()=>{throw Error('offline');});
  ui.nodes.project.value='one';ui.nodes['task-name'].value='chat';ui.nodes.fresh.checked=true;
  await ui.settings.loadModelChoices();
  ui.settings.updateExecutionModels([{project:'one',task:'chat',client:'codex',execution_model:'old-model'}]);
  assert.equal(ui.nodes['execution-summary'].textContent,'Codex / 모델 확인 필요');
  assert.equal(ui.nodes['execution-model'].disabled,false);
  assert.equal(ui.settings.selectedExecutionModel(),null);
});

test('inherited model exposes ordered effort grades and shows the effective default without changing it',async()=>{
  const ui=screen(async()=>({default_model:'strong',models:[row('strong',['ultra','high','xhigh','low'],{effectiveReasoningEffort:'xhigh'})]}));
  await ui.settings.loadModelChoices();
  const effort=ui.nodes['reasoning-effort'];
  assert.equal(effort.selectedOptions[0].textContent,'추론: 매우 높음 (기본)');
  assert.deepEqual(Array.from(effort.options,option=>option.value),['','none','minimal','low','medium','high','xhigh','max','ultra']);
  assert.equal(effort.options.find(option=>option.value==='medium').disabled,true);
  assert.equal(effort.options.find(option=>option.value==='ultra').disabled,false);
  assert.equal(ui.settings.selectedReasoningSettings().reasoning_effort,null);
  effort.change('high');
  assert.equal(ui.settings.selectedReasoningSettings(true).reasoning_effort,'high');
  assert.doesNotThrow(ui.settings.validateExecutionSettings);
});

test('Claude grades keep provider limits and do not guess a default effort',async()=>{
  const ui=screen(async()=>({version:'2.1.284',ultracode:true,models:[row('claude-model',['low','medium','high','xhigh','max'])]}));
  ui.nodes.client.value='claude';await ui.settings.loadModelChoices('claude-model','max');
  const effort=ui.nodes['reasoning-effort'];
  assert.deepEqual(Array.from(effort.options,option=>option.value),['','low','medium','high','xhigh','max']);
  assert.equal(effort.selectedOptions[0].textContent,'추론: 최대');
  assert.equal(effort.options[0].textContent,'추론: 자동 (미확인)');
  assert.equal(ui.settings.selectedReasoningSettings(true).reasoning_effort,'max');
  await ui.settings.loadModelChoices();
  assert.ok(effort.options.slice(1).every(option=>option.disabled));
  assert.match(effort.title,/모델/);
});

test('model switch removes unsupported effort and cross-provider commands do not inherit settings',async()=>{
  const ui=screen(async()=>({models:[row('strong',['high','ultra']),row('small',['low','high'])]}));
  await ui.settings.loadModelChoices('strong','ultra');
  assert.equal(ui.settings.selectedReasoningSettings().reasoning_effort,'ultra');
  ui.nodes['execution-model'].change('small');
  assert.equal(ui.settings.selectedReasoningSettings().reasoning_effort,null);
  ui.nodes['reasoning-effort'].value='high';ui.nodes.text.value='/claude hello';
  assert.equal(ui.settings.selectedExecutionModel(),null);
  assert.equal(ui.settings.selectedReasoningSettings(true).reasoning_effort,null);
});

test('late lookup cannot replace a newer agent, model or effort',async()=>{
  let resolve;
  const ui=screen(path=>path.includes('codex')?new Promise(done=>{resolve=done;}):Promise.resolve({version:'2.1.284',ultracode:true,models:[row('opus',['medium','xhigh'])]}));
  const old=ui.settings.loadModelChoices('old','ultra');
  ui.nodes.client.value='claude';await ui.settings.loadModelChoices('opus','medium',true);
  resolve({models:[row('old',['ultra'])]});await old;
  assert.equal(ui.settings.selectedConfiguredModel(),'opus');
  assert.equal(ui.settings.selectedReasoningSettings().reasoning_effort,'medium');
  assert.equal(ui.settings.selectedReasoningSettings().ultracode,true);
  assert.doesNotThrow(ui.settings.validateExecutionSettings);
});

test('failed lookup preserves saved settings but blocks unverified explicit effort',async()=>{
  const ui=screen(async()=>{throw Error('offline');});
  await ui.settings.loadModelChoices('saved','high');
  assert.equal(ui.settings.selectedConfiguredModel(),'saved');
  assert.equal(ui.settings.selectedReasoningSettings().reasoning_effort,'high');
  assert.throws(ui.settings.validateExecutionSettings,/지원 여부/);
  ui.nodes['reasoning-effort'].value='';assert.doesNotThrow(ui.settings.validateExecutionSettings);
});

test('Claude Ultracode stays independent and unavailable versions cannot dispatch it',async()=>{
  const ui=screen(async()=>({version:'2.1.284',ultracode:true,models:[row('opus',['low','xhigh'])]}));
  ui.nodes.client.value='claude';await ui.settings.loadModelChoices('opus','low',true);
  assert.equal(ui.settings.selectedReasoningSettings().reasoning_effort,'low');
  assert.equal(ui.settings.selectedReasoningSettings().ultracode,true);
  ui.nodes.ultracode.toggle(false);ui.nodes['execution-model'].change('');
  assert.equal(ui.settings.selectedReasoningSettings().ultracode,false);
  const old=screen(async()=>({version:'2.1.273',ultracode:false,models:[row('opus',['low','xhigh'])]}));
  old.nodes.client.value='claude';await old.settings.loadModelChoices('opus','low',true);
  assert.throws(old.settings.validateExecutionSettings,/2.1.284/);
  assert.equal(old.nodes.ultracode.disabled,false);
  old.nodes.ultracode.toggle(false);assert.doesNotThrow(old.settings.validateExecutionSettings);
  assert.equal(old.settings.selectedReasoningSettings(true).ultracode,false);
  assert.equal(old.nodes.ultracode.disabled,true);
});

test('Claude starts with Ultracode off and toggles serialize explicit booleans',async()=>{
  const ui=screen(async()=>({version:'2.1.284',ultracode:true,models:[row('opus',['medium','xhigh'])]}));
  ui.nodes.client.value='claude';await ui.settings.loadModelChoices('opus','medium');
  assert.equal(ui.settings.selectedReasoningSettings(true).ultracode,false);
  assert.equal(ui.nodes.ultracode.checked,false);
  ui.nodes.ultracode.toggle(true);
  assert.equal(ui.settings.selectedReasoningSettings(true).ultracode,true);
  assert.equal(ui.settings.selectedReasoningSettings(true).reasoning_effort,'medium');
  ui.nodes.ultracode.toggle(false);
  assert.equal(ui.settings.selectedReasoningSettings(true).ultracode,false);
  ui.nodes.text.value='/codex hello';
  assert.equal(ui.settings.selectedReasoningSettings(true).ultracode,null);
});

test('failed capability lookup still lets a saved Ultracode preference be turned off',async()=>{
  const ui=screen(async()=>{throw Error('offline');});
  ui.nodes.client.value='claude';await ui.settings.loadModelChoices(null,null,true);
  assert.throws(ui.settings.validateExecutionSettings,/Ultracode/);
  assert.equal(ui.nodes.ultracode.disabled,false);
  ui.nodes.ultracode.toggle(false);
  assert.doesNotThrow(ui.settings.validateExecutionSettings);
  assert.equal(ui.settings.selectedReasoningSettings(true).ultracode,false);
});

test('Codex does not validate or retain a hidden Claude preference',async()=>{
  const ui=screen(async()=>({models:[row('codex-model',['high'])]}));
  await ui.settings.loadModelChoices('codex-model','high',true);
  assert.doesNotThrow(ui.settings.validateExecutionSettings);
  assert.equal(ui.settings.selectedReasoningSettings().ultracode,null);
});

test('Antigravity loads live models when available and falls back to the CLI default model on failure',async()=>{
  const seen=[];
  const live=screen(async path=>{
    seen.push(path);
    return {state:'available',models:[row('gemini-4-neon-high',['low','medium','high','xhigh','max'],{displayName:'Gemini Neon (High)'})]};
  });
  live.nodes.client.value='antigravity';await live.settings.loadModelChoices('gemini-4-neon-high','high');
  assert.deepEqual(seen,['/clients/antigravity/options']);
  assert.equal(live.nodes['execution-summary'].textContent,'Antigravity / Gemini Neon (High)');
  assert.equal(live.settings.selectedConfiguredModel(),'gemini-4-neon-high');
  assert.deepEqual(live.nodes['reasoning-effort'].options.filter(o=>!o.disabled).map(o=>o.value),['','low','medium','high','xhigh','max']);
  assert.doesNotThrow(()=>live.settings.validateExecutionSettings());

  const fallback=screen(async()=>{throw Error('missing');});
  fallback.nodes.client.value='antigravity';await fallback.settings.loadModelChoices(null,'high');
  assert.equal(fallback.nodes['execution-summary'].textContent,'Antigravity / CLI 기본 모델');
  assert.match(fallback.nodes['execution-hint'].textContent,/Antigravity CLI/);
  assert.deepEqual(fallback.nodes['reasoning-effort'].options.filter(o=>!o.disabled).map(o=>o.value),['','low','medium','high','xhigh','max']);
  assert.equal(fallback.settings.selectedReasoningSettings().reasoning_effort,'high');
  assert.doesNotThrow(()=>fallback.settings.validateExecutionSettings());
  await fallback.settings.loadModelChoices('gemini-saved');assert.equal(fallback.settings.selectedConfiguredModel(),'gemini-saved');
});

test('unpaid free plan disables models, labels the summary, and blocks execution',async()=>{
  const ui=screen(async()=>({
    plan_type:'free',default_model:'gpt-6-astra',
    models:[row('gpt-6-luna',['high'],{available:false,unavailableReason:'무료 플랜 (결제 필요)'})],
  }));
  await ui.settings.loadModelChoices();
  assert.equal(ui.nodes['execution-summary'].textContent,'Codex / 무료 플랜 (결제 필요)');
  assert.equal(ui.nodes['execution-model'].options[1].disabled,true);
  assert.throws(ui.settings.validateExecutionSettings,/무료 플랜/);

  const unauth=screen(async()=>({
    plan_type:'unauthenticated',version:'2.1.300',ultracode:true,
    models:[row('claude-opus-5-5',['high'],{available:false,unavailableReason:'로그인 필요'})],
  }));
  unauth.nodes.client.value='claude';
  await unauth.settings.loadModelChoices();
  assert.equal(unauth.nodes['execution-summary'].textContent,'Claude / 로그인 필요');
  assert.throws(unauth.settings.validateExecutionSettings,/로그인 필요/);
});

for(const [command,matches] of [['/agy 요청',true],['/antigravity 요청',true],['/claude 요청',false]])test(command+' uses the Antigravity settings only when it names Antigravity',async()=>{
  const ui=screen(async()=>({models:[]}));
  ui.nodes.client.value='antigravity';await ui.settings.loadModelChoices('gemini-saved');ui.nodes.text.value=command;
  assert.equal(ui.settings.selectedExecutionModel(),matches?'gemini-saved':null);
});

test('refresh coalesces requests, preserves a removed model and rechecks effort',async()=>{
  const paths=[];
  let resolve;
  const ui=screen(path=>{
    paths.push(path);
    if(paths.length===1)return Promise.resolve({models:[row('first',['high'])]});
    return new Promise(done=>{resolve=done;});
  });
  ui.nodes.project.value='sample';
  await ui.settings.loadModelChoices('first','high');
  const refresh=ui.nodes['refresh-models'];
  const pending=refresh.listeners.click();
  assert.equal(refresh.disabled,true);
  refresh.listeners.click();
  resolve({models:[row('second',['low'])]});
  await pending;
  assert.equal(paths.length,2);
  assert.match(paths[1],/project=sample&cwd=\.&refresh=true$/);
  assert.equal(refresh.disabled,false);
  assert.equal(ui.settings.selectedExecutionModel(),'first');
  assert.equal(ui.nodes['execution-model'].options[1].value,'second');
  assert.match(ui.nodes['execution-summary'].textContent,/지원 미확인/);
  assert.throws(()=>ui.settings.validateExecutionSettings(),/지원 여부/);
});

test('empty or failed lookup shows the previous list only in the same workspace',async()=>{
  let result={models:[row('saved',['high'])]};
  const ui=screen(async()=>{if(!result)throw Error('offline');return result;});
  await ui.settings.loadModelChoices('saved','high');
  for(result of [{models:[]},null]){
    await ui.nodes['refresh-models'].listeners.click();
    assert.match(ui.nodes['execution-hint'].textContent,/마지막/);
    assert.equal(ui.settings.selectedConfiguredModel(),'saved');
    assert.throws(()=>ui.settings.validateExecutionSettings(),/지원 여부/);
  }
  ui.nodes.project.value='another';
  await ui.settings.loadModelChoices();
  assert.doesNotMatch(ui.nodes['execution-hint'].textContent,/마지막/);
  assert.equal(ui.nodes['execution-model'].options.length,1);
});

test('Claude refresh uses the new CLI version without silently unchecking Ultracode',async()=>{
  let version='2.1.284';
  const ui=screen(async()=>({version,ultracode:version==='2.1.284',models:[row('opus',['xhigh'])]}));
  ui.nodes.client.value='claude';
  await ui.settings.loadModelChoices('opus','xhigh',true);
  version='2.1.200';
  await ui.nodes['refresh-models'].listeners.click();
  assert.equal(ui.settings.selectedReasoningSettings().ultracode,true);
  assert.match(ui.nodes['execution-hint'].textContent,/2\.1\.200/);
  assert.throws(()=>ui.settings.validateExecutionSettings(),/Ultracode/);
});

test('reopening the picker rechecks expired catalogs only and backs off on failure',async()=>{
  let now=100000,calls=0;
  const ui=screen(async path=>{
    if(!path.includes('/codex/'))return {models:[row('other',[])]};
    calls++;
    if(calls===2)throw Error('offline');
    return {models:[row('model-'+calls,[])]};
  },()=>now);
  await ui.settings.loadModelChoices();
  const picker=ui.nodes['model-picker'];
  picker.open=true;
  async function openAfter(ms){
    now+=ms;picker.listeners.toggle();await new Promise(resolve=>setImmediate(resolve));
  }
  await openAfter(59000);assert.equal(calls,1);
  await openAfter(1001);assert.equal(calls,2);
  await openAfter(10000);assert.equal(calls,2);
  await openAfter(5001);assert.equal(calls,3);
  assert.equal(ui.nodes['execution-model'].options[1].value,'model-3');
});

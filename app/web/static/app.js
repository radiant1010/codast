const $=id=>document.getElementById(id);
let projectDefaults={}, chatLoading=false, projectReady=false;
let projectNames={};
function projectLabel(name){return Object.hasOwn(projectNames,name)?projectNames[name]:name;}
let epoch=0, conversationTicket=0, filter=null, offset=0, historyOffset=0, groups=[], busy=false;
const statusNames={running:'실행 중 / 종료 미확인',completed:'완료',failed:'실패',interrupted:'중단'};
const taskStates={active:'진행',paused:'보류',done:'완료'};
function el(tag,text,cls){
  const n=document.createElement(tag);
  if(text!==undefined)n.textContent=text;
  const styles={button:'btn btn-outline-secondary',select:'form-select',textarea:'form-control'};
  n.className=[styles[tag],cls].filter(Boolean).join(' ');
  return n;
}
// Electron has no prompt(), so the desktop app asks in a page dialog. Browsers keep the native one.
function askText(message,value=''){
  if(!window.codastDesktop)return Promise.resolve(prompt(message,value));
  return new Promise(resolve=>{
    const dialog=el('dialog'),form=el('form',undefined,'modal-form'),field=el('div',undefined,'form-field'),label=el('label',message),input=el('input',undefined,'form-control'),actions=el('div',undefined,'action-row'),cancel=el('button','취소');
    input.id='ask-text-value';input.value=value;label.htmlFor=input.id;dialog.setAttribute('aria-label',message);
    cancel.type='button';cancel.onclick=()=>dialog.close();
    form.onsubmit=event=>{event.preventDefault();dialog.close('ok');};
    dialog.onclose=()=>{dialog.remove();resolve(dialog.returnValue==='ok'?input.value:null);};
    field.append(label,input);actions.append(cancel,el('button','확인'));form.append(field,actions);dialog.append(form);
    document.body.append(dialog);dialog.showModal();input.select();
  });
}
// Presentation only: keep the original response on the node and in storage.
function consoleText(value){
  const lines=String(value).split('\n'),hidden=new Set();
  for(let i=0;i<lines.length;i++){
    const opening=lines[i].match(/^ {0,3}(`{3,}(?!`)|~{3,}(?!~))([^\r]*)\r?$/);
    if(!opening||(opening[1][0]==='`'&&opening[2].includes('`')))continue;
    const closing=new RegExp('^ {0,3}'+opening[1][0]+'{'+opening[1].length+',}[ \t]*\r?$');
    for(let j=i+1;j<lines.length;j++)if(closing.test(lines[j])){
      hidden.add(i);hidden.add(j);i=j;break;
    }
  }
  return lines.filter((_,i)=>!hidden.has(i)).join('\n');
}
function setConsoleOutput(node,text){node.consoleSource=String(text);if(!window.renderMarkdown?.(node,node.consoleSource))node.textContent=consoleText(node.consoleSource);}
function consoleOutput(text,cls='console-output'){
  const node=el('div',undefined,cls+' plain-output');setConsoleOutput(node,text);return node;
}
function base(){if(!$('project').value)throw Error('프로젝트를 선택하세요.');return '/projects/'+encodeURIComponent($('project').value);}
function valid(b,e=epoch){return e===epoch&&$('project').value&&b==='/projects/'+encodeURIComponent($('project').value);}
let noticeTimer;
function notice(text,error=false,{persistent=false,success=false}={}){
  clearTimeout(noticeTimer);
  const inline=$('status'),toast=$('status-toast');
  inline.textContent=error||persistent?text:'';inline.classList.toggle('error',error);
  toast.classList.toggle('is-success',success&&!error);toast.classList.toggle('is-error',error);
  // Inline status already announces errors; avoid reading the same message twice.
  toast.setAttribute('aria-hidden',String(error));toast.textContent=persistent?'':text;
  // Dialogs and menus sit in the top layer above any z-index; re-open the toast popover so it lands above them.
  if(toast.textContent&&toast.showPopover&&document.querySelector('dialog:modal,[popover]:popover-open:not(#status-toast)')){
    if(toast.matches(':popover-open'))toast.hidePopover();toast.showPopover();
  }
  if(toast.textContent)noticeTimer=setTimeout(()=>{toast.textContent='';},4000);
}
const projectNameError='프로젝트 이름 형식 오류: 한글, 영문 또는 숫자로 시작하는 1~64자 이름이 필요합니다. 하이픈(-)과 밑줄(_)도 사용할 수 있습니다. 예: 아호이';
function apiErrorMessage(detail,path,status){
  if(status===405)return '지원하지 않는 요청 (405): 실행 중인 서버에서 이 작업을 처리할 수 없습니다. 서버를 재시작한 뒤 화면을 새로고침하고 다시 시도하세요.';
  if(typeof detail==='string'&&/[가-힣]/.test(detail)&&!/^\s*[\[{<]/.test(detail))return detail;
  if(Array.isArray(detail)&&detail.length){
    const labels={name:'이름',path:'경로',filename:'파일 이름',text:'메시지',task:'채팅 이름',model:'모델',client:'에이전트',mode:'권한',answer:'답변'};
    return [...new Set(detail.map(issue=>{
      const field=Array.isArray(issue?.loc)?issue.loc.at(-1):null;
      if(field==='name'&&/^\/(?:workspaces|projects(?:\/[^/]+)?)$/.test(path)&&issue.type==='string_pattern_mismatch')return projectNameError;
      let reason='입력한 값이 허용된 형식이나 범위에 맞지 않습니다.';
      if(issue?.type==='missing')reason='필수 항목이 비어 있습니다.';
      else if(issue?.type==='string_too_long'&&Number.isInteger(issue.ctx?.max_length))reason=issue.ctx.max_length.toLocaleString('ko-KR')+'자까지 입력할 수 있습니다.';
      else if(issue?.type==='string_too_short'&&Number.isInteger(issue.ctx?.min_length))reason=issue.ctx.min_length.toLocaleString('ko-KR')+'자 이상 입력해야 합니다.';
      else if(issue?.type==='literal_error')reason='선택 가능한 항목 중 하나가 필요합니다.';
      else if(issue?.type==='extra_forbidden')reason='지원하지 않는 항목이 포함되어 있습니다. 화면을 새로고침한 뒤 다시 시도해 주세요.';
      else if(issue?.type==='value_error'&&typeof issue.msg==='string'&&/[가-힣]/.test(issue.msg))reason=issue.msg.replace(/^Value error, /,'');
      return (labels[field]?labels[field]+' 입력 오류':'입력값 오류')+': '+reason;
    }))].join('\n');
  }
  if(status>=500)return `서버 처리 오류 (${status}): 요청을 완료하지 못했습니다. 잠시 후 다시 시도하고, 계속되면 서버 상태를 확인하세요.`;
  if(status===401)return '로그인이 필요합니다. 연결 계정을 확인하고 다시 로그인하세요.';
  if(status===403)return '이 작업을 수행할 권한이 없습니다. 계정과 접근 권한을 확인하세요.';
  if(status===404)return '요청한 항목을 찾지 못했습니다. 목록을 새로고침하고 다시 선택하세요.';
  if(status===429)return '요청 한도에 도달했습니다. 잠시 기다린 뒤 다시 시도하세요.';
  return `요청 처리 오류 (${status}): 요청을 완료하지 못했습니다. 입력값을 확인하고 다시 시도하세요.`;
}
const requestErrors=[];
function requestError(message,path,options,status,raw){
  const error=Error(message);error.status=status;
  requestErrors.unshift({time:new Date().toLocaleString(),method:options.method||'GET',path,status,message,raw});
  requestErrors.length=Math.min(requestErrors.length,20);
  window.dispatchEvent(new Event('request-error'));
  return error;
}
async function request(path,options={},type='json'){
  let response,raw;
  try{
    response=await fetch('/api'+path,options);
    if(response.ok&&type==='blob')return await response.blob();
    raw=await response.text();
  }catch(error){
    if(error.name==='AbortError')throw error;
    throw requestError('서버와 연결하지 못했거나 응답이 끊겼습니다. 서버 실행 상태와 네트워크를 확인하고 다시 시도하세요.',path,options,response?.status||0,String(error));
  }
  let data;try{data=JSON.parse(raw);}catch{}
  if(!response.ok&&data?.sensitive&&window.materialGuard){
    // The server stored and sent nothing yet. Repeat the same request only with the person's choice.
    const choice=await window.materialGuard.hold(data.sensitive,data.detail);
    if(choice)return request(path,{...options,headers:{...options.headers,'X-Sensitive-Text':choice}},type);
    throw Object.assign(Error(data.detail),{status:response.status});
  }
  if(!response.ok)throw requestError(apiErrorMessage(data?.detail,path,response.status),path,options,response.status,raw);
  if(response.status===204)return null;
  if(data===null||typeof data!=='object')throw requestError('서버 응답 형식을 확인할 수 없습니다. 화면을 새로고침하고, 계속되면 서버 상태를 확인하세요.',path,options,response.status,raw);
  return data;
}
async function api(path,method='GET',body){return request(path,{method,headers:{'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)});}
async function act(fn){try{await fn();}catch(e){notice(e.message,true);}}
function button(label,fn,cls){const n=el('button',label,cls);n.type='button';n.onclick=()=>act(fn);if(cls==='secondary'||cls==='icon-action')window.decorateAction?.(n,label);return n;}
function iconButton(kind,label,fn){const n=button('',fn);window.actionIcon(n,kind,label);return n;}
function selectedPaths(){return [];}
let streams=[];

function closeStreams(){for(const stream of streams)stream.close();streams=[];}
function atBottom(){const n=$('messages');return n.scrollHeight-n.scrollTop-n.clientHeight<80;}
function followOutput(follow){if(follow){$('messages').scrollTop=$('messages').scrollHeight;$('new-output').hidden=true;}else $('new-output').hidden=false;}
function streamRun(id,b,container,refresh){
  let last=0,reconnecting=false,closed=false;const generation=epoch;
  const runtime=container.runtime;
  const source=new EventSource('/api'+b+'/runs/'+id+'/events');
  const close=()=>{if(closed)return;closed=true;source.close();runtime?.stop();};streams.push({close});
  source.addEventListener('runtime',event=>{
    if(!valid(b,generation)||!container.isConnected){close();return;}
    runtime?.update(JSON.parse(event.data));
    if(reconnecting){reconnecting=false;notice('실행 상태 연결이 복구되었습니다.');}
  });
  source.addEventListener('run_event',event=>{
    if(!valid(b,generation)||!container.isConnected){close();return;}
    const row=JSON.parse(event.data);if(row.seq<=last)return;last=row.seq;
    if(row.kind==='plan'){window.planPanel?.planEvent();return;}
    const follow=atBottom(),previous=container.lastElementChild;
    if(row.kind==='assistant'&&previous?.dataset.kind==='assistant')setConsoleOutput(previous,previous.consoleSource+row.text);
    else{const line=row.kind==='assistant'?consoleOutput(row.text,'event assistant console-output'):el('pre',row.text,'event '+row.kind);line.dataset.kind=row.kind;container.append(line);}
    followOutput(follow);
  });
  source.addEventListener('end',()=>{close();if(refresh&&valid(b,generation)&&container.isConnected)void act(async()=>{await conversation(b);if(valid(b,generation))notice('실행이 종료되었습니다. 결과와 실행 과정을 확인하세요.');});});
  source.addEventListener('detached',()=>{if(valid(b,generation)&&container.isConnected)runtime?.connection('detached');close();if(refresh&&valid(b,generation)&&container.isConnected)void act(async()=>{await conversation(b);if(valid(b,generation))notice('서버 연결이 바뀌었습니다. 실행 종료 여부를 확인한 뒤 기록을 정리하세요.',true);});});
  source.onerror=()=>{if(!closed&&valid(b,generation)&&container.isConnected){reconnecting=true;runtime?.connection('disconnected');notice(source.readyState===EventSource.CLOSED?'응답 연결이 종료되었습니다. 대화 새로고침으로 실행 상태를 확인하세요.':'응답 연결이 끊겼습니다. 같은 실행의 상태를 다시 확인하고 있습니다.',false,{persistent:true});}};
}
$('toggle-sidebar').onclick=()=>{const collapsed=$('workspace').classList.toggle('collapsed');$('toggle-sidebar').setAttribute('aria-expanded',String(!collapsed));$('toggle-sidebar').title=collapsed?'제어판 펼치기':'제어판 접기';$('toggle-sidebar').setAttribute('aria-label',$('toggle-sidebar').title);};
$('new-output').onclick=()=>followOutput(true);
$('messages').onscroll=()=>{if(atBottom())$('new-output').hidden=true;};
$('history-panel').ontoggle=()=>{if($('history-panel').open&&$('project').value)void act(()=>history());};
async function projects(selected=''){const d=await api('/projects');projectNames=d.names||{};$('project').replaceChildren(new Option('선택하세요',''));for(const p of d.projects)$('project').add(new Option(projectLabel(p),p));$('project').value=selected;window.dispatchEvent(new Event('project-names-changed'));}
function drawTasks(){
  $('task-list').replaceChildren();$('task-names').replaceChildren();$('archived-chats').replaceChildren();
  const drafts=window.chatState.drafts($('project').value).filter(task=>!groups.some(g=>g.task===task)).map(task=>({task,label:task+', 작성 중'}));
  const visible=groups.filter(g=>g.task&&!g.archived).sort((a,b)=>Number(b.pinned)-Number(a.pinned));
  const choices=[...visible,...drafts];
  for(const g of choices){
    const row=el('div',undefined,'chat-list-row');row.dataset.task=g.task??'';
    const b=button(g.label||g.task,async()=>{await switchChat(g.task);},'task'+(filter===g.task?' active':''));b.title=g.task||g.label;b.setAttribute('aria-label',g.task||g.label);if(filter===g.task)b.setAttribute('aria-current','page');row.append(b);
    if(g.task){
      $('task-names').append(new Option(g.task,g.task));
      if(groups.some(item=>item.task===g.task)){
        const actions=el('div',undefined,'chat-row-actions');
        const pin=button('',()=>updateChatPreference(g.task,{pinned:!g.pinned}));window.actionIcon(pin,'pin',g.pinned?'채팅 고정 해제':'채팅 고정');pin.setAttribute('aria-pressed',String(Boolean(g.pinned)));pin.classList.toggle('is-pinned',Boolean(g.pinned));
        const rename=button('',()=>renameChat(g.task));window.actionIcon(rename,'edit','채팅 이름 변경');
        const archive=button('',()=>updateChatPreference(g.task,{archived:true}));window.actionIcon(archive,'archive','채팅 보관');actions.append(pin,rename,archive);row.append(actions);
      }
    }
    $('task-list').append(row);
  }
  const archived=groups.filter(g=>g.task&&g.archived);
  $('archive-label').textContent='보관된 채팅'+(archived.length?', '+archived.length:'');
  for(const g of archived){const row=el('div',undefined,'archived-chat-row'),restore=button('',()=>updateChatPreference(g.task,{archived:false}));window.actionIcon(restore,'restore',g.task+' 채팅 복원');row.append(el('span',g.task),restore);$('archived-chats').append(row);}
  if(!archived.length)$('archived-chats').append(el('p','보관된 채팅이 없습니다.','hint'));
  $('chat-title').textContent=filter||'채팅 선택';window.sessionWorkspace?.decorateTasks();window.refreshSetup?.();
}
async function updateChatPreference(task,change){
  const b=base(),e=epoch;window.chatState.save();await api(b+'/tasks','PATCH',{task,chat_id:window.chatState.identity($('project').value,task),...change});if(!valid(b,e))return;
  if(change.archived&&filter===task)await switchChat(null);else await conversation(b);
  notice(change.archived===true?'채팅을 보관했습니다. 보관된 채팅에서 복원할 수 있습니다.':change.archived===false?'채팅을 복원했습니다.':change.pinned?'채팅을 고정했습니다.':'채팅 고정을 해제했습니다.',false,{success:true});
}
async function renameChat(task){
  const answer=await askText('새 채팅 이름',task);if(answer===null)return;
  const title=answer.trim();if(!title)throw Error('채팅 이름을 입력하세요.');if(title===task)return;
  if(groups.some(g=>g.task===title)||window.chatState.drafts($('project').value).includes(title))throw Error('같은 이름의 채팅이 있습니다. 다른 이름을 입력하세요.');
  const b=base(),e=epoch,name=$('project').value;window.chatState.save();
  window.chatState.checkRename(name,task,title);
  await api(b+'/tasks','PATCH',{task,title,chat_id:window.chatState.identity(name,task)});window.chatState.rename(name,task,title);if(!valid(b,e))return;
  if(filter===task)await switchChat(title);else await switchChat(filter);notice('채팅 이름을 변경했습니다.',false,{success:true});
}
function routeView(route){$('routing').replaceChildren(el('span',(route.task?'작업: '+route.task+', ':'')+route.reason));for(const name of route.candidates||[])$('routing').append(button(name,async()=>{$('task-name').value=name;notice('작업을 선택했습니다. 전송하면 실행이 시작됩니다.');}));}
function metadata(value){try{return typeof value==='string'?JSON.parse(value):value||{};}catch{return {};}}
function tokenCount(usage,adapter){
  const count=n=>typeof n==='number'&&Number.isFinite(n)&&n>=0;
  if(count(usage?.total_tokens))return usage.total_tokens;
  if(!count(usage?.input_tokens)||!count(usage?.output_tokens))return null;
  let total=usage.input_tokens+usage.output_tokens;
  if(adapter==='claude')for(const key of ['cache_read_input_tokens','cache_creation_input_tokens']){
    if(usage[key]!==undefined&&!count(usage[key]))return null;
    total+=usage[key]??0;
  }
  return total;
}
function messageCard(m,b){
  const card=el('article',undefined,'message'),meta=el('div',undefined,'meta');
  card.dataset.messageId=m.id;
  const questionInfo=metadata(m.metadata),awaitingAnswer=questionInfo.question&&!questionInfo.reply_run_id&&!questionInfo.superseded_by;
  const runningLabel=m.cancellable?'실행 중':'종료 확인 필요';
  meta.append(el('span',m.task||'미분류'),el('span',new Date(m.created_at).toLocaleString()));card.append(meta,el('pre',m.text,'user'));
  if(questionInfo.guard&&window.materialGuard)card.append(window.materialGuard.historyAttachments(questionInfo.guard,b),window.materialGuard.auditCard(questionInfo.guard));
  if(m.run_id){
    const answer=el('div',undefined,'answer'),info=metadata(m.metadata);
    answer.dataset.client=m.adapter||'';answer.dataset.status=m.status||'';
    const detail=el('details',undefined,'run-details'),detailBody=el('div',undefined,'run-details-body'),log=el('div',undefined,'stream');
    if(m.status==='running'&&window.runRuntime){log.runtime=window.runRuntime.create(m.run_id);answer.append(log.runtime.node);}
    const state=m.status==='running'?runningLabel:awaitingAnswer?'답변 대기':statusNames[m.status];
    const tokens=tokenCount(info.usage,m.adapter),agent={codex:'Codex',claude:'Claude',antigravity:'Antigravity'}[m.adapter]||m.adapter||'클라이언트';
    const head=el('div',undefined,'answer-head'),agentPill=el('span',agent,'answer-agent-pill'),statePill=el('span',state,'answer-status-pill'),metrics=el('div',undefined,'answer-metrics');
    agentPill.dataset.client=m.adapter||'';statePill.dataset.status=awaitingAnswer?'question':m.status||'';
    head.append(agentPill,statePill);
    const modelName=info.execution_model||info.requested_model;
    if(modelName)head.append(el('span',modelName,'answer-meta-chip wf-mono'));
    if(info.elapsed_seconds!==undefined)metrics.append(el('span',info.elapsed_seconds+'초','answer-meta-chip'));
    if(tokens!==null)metrics.append(el('span',tokens.toLocaleString('ko-KR')+' 토큰','answer-meta-chip'));
    if(metrics.children.length)head.append(metrics);
    answer.append(head);
    const summary=el('summary',agent+', '+state+(info.elapsed_seconds!==undefined?', '+info.elapsed_seconds+'초':'')+', '+(tokens===null?'토큰 사용량 미수신':'토큰 사용량 '+tokens.toLocaleString('ko-KR')+'개'),'state '+m.status);
    summary.title='실행 과정과 사용량 펼치기';
    detail.append(summary,detailBody);
    if('requested_reasoning_effort' in info){
      detailBody.append(el('h4','요청한 실행 설정'),el('p','모델: '+(info.requested_model||'CLI 기본')+', 추론: '+(info.requested_reasoning_effort||'CLI 기본')+(m.adapter==='claude'?', Ultracode: '+(info.requested_ultracode===null?'CLI 기본':info.requested_ultracode?'켜기':'끄기'):''),'run-usage'));
      if(info.execution_model)detailBody.append(el('p','CLI가 보고한 모델: '+info.execution_model,'run-usage'));
    }
    if(info.usage)detailBody.append(el('h4','사용량'),el('pre',JSON.stringify(info.usage,null,2),'run-usage'));
    if('timeout_seconds' in info)detailBody.append(el('p','시작할 때 적용한 실행 시간: '+(info.timeout_seconds===null?'제한 없음':info.timeout_seconds+'초'),'run-usage'));
    if(info.error_detail)detailBody.append(el('h4','오류 상세 로그, 원문'),el('pre',info.error_detail,'error-detail'));
    detailBody.append(el('h4',m.status==='running'&&m.cancellable?'실시간 실행 과정':'저장된 실행 과정'),log);
    answer.append(detail,consoleOutput(m.output||m.error||(m.cancellable?'에이전트가 작업 중입니다. 위에서 실행 과정을 펼쳐 볼 수 있습니다.':'서버가 이 실행을 관리하고 있지 않습니다. 프로세스가 종료됐는지 확인해 주세요.')));
    if(m.status==='running')answer.append(button(m.cancellable?'실행 취소':'종료 확인 후 기록 정리',async()=>{
      const run=await api(b+'/runs/'+m.run_id);if(!valid(b))return;
      if(run.status!=='running'){await conversation();return;}
      if(run.cancellable!==m.cancellable){await conversation();notice('실행 상태가 바뀌었습니다. 표시된 동작을 다시 확인하세요.');return;}
      if(run.cancellable){if(confirm('이 실행을 취소할까요? 이미 변경된 파일은 유지됩니다.')){await api(b+'/runs/'+m.run_id+'/cancel','POST');await conversation();}}
      else if(confirm('이 서버가 관리하는 실행이 아닙니다. 다른 서버나 CLI 프로세스가 종료된 것을 확인했나요? 확인하면 기록만 중단으로 정리합니다.')){await api(b+'/runs/'+m.run_id+'/reconcile','POST');await conversation();}
    },'secondary'));card.append(answer);
    if(m.status==='running'){queueMicrotask(()=>{if(log.isConnected)streamRun(m.run_id,b,log,m.cancellable);});}
    else{let loaded=false;detail.ontoggle=()=>{if(detail.open&&!loaded){loaded=true;streamRun(m.run_id,b,log,false);}};}
  }
  if(m.status==='completed'){const question=window.questionCard?.(m,b,conversation);if(question){const output=card.querySelector('.answer>.console-output');if(output)output.hidden=true;card.append(question);}}
  return card;
}
async function conversation(b=base()){
  const ticket=++conversationTicket,e=epoch,chatId=window.chatState.identity($('project').value,filter),query=chatId?'&chat_id='+chatId:'&task='+encodeURIComponent(filter||'');
  const [t,d,r,q]=await Promise.all([api(b+'/tasks'),filter?api(b+'/messages?limit=20&offset='+offset+query):Promise.resolve({messages:[]}),api(b+'/runs?limit=20'),chatId?api(b+'/questions?chat_id='+chatId):Promise.resolve({messages:[]})]);
  if(!valid(b,e)||ticket!==conversationTicket)return;const follow=atBottom(),scroll=$('messages').scrollTop;closeStreams();groups=t.tasks;window.chatState.bind($('project').value,groups);if(chatId){filter=groups.find(g=>g.id===chatId)?.task||filter;$('task-name').value=filter||'';}drawTasks();$('messages').replaceChildren();
  for(const m of [...d.messages].reverse())$('messages').append(messageCard(m,b));
  for(const pending of q.messages||[])if(!d.messages.some(m=>m.run_id===pending.run_id))$('messages').append(messageCard(pending,b));
  if(!d.messages.length)$('messages').append(el('div',filter?'아직 대화가 없습니다. 아래 입력창에서 첫 요청을 보낼 수 있습니다.':'왼쪽에서 채팅을 선택하거나 새 채팅을 만드세요.','empty'));
  $('messages-prev').disabled=offset===0;$('messages-next').disabled=d.messages.length<20;$('page-number').textContent=d.messages.length?(offset+1)+'–'+(offset+d.messages.length):'0개';
  const running=r.runs.filter(x=>x.status==='running');
  $('connection').textContent=running.length?'클라이언트 실행 중':'로컬 작업 기록';drawOverview(r.runs);window.refreshSessionView?.(r.runs);
  window.sessionWorkspace?.conversationChanged(d.messages,chatId);
  window.planPanel?.chatChanged(chatId);
  if(follow)followOutput(true);else $('messages').scrollTop=scroll;
}
function drawOverview(runs){$('overview').replaceChildren();const stats=el('div',undefined,'stats');for(const [label,count] of [['작업',groups.filter(g=>g.task).length],['보류',groups.filter(g=>g.status==='paused').length],['최근 실패',runs.filter(r=>r.status==='failed').length]]){const s=el('div',label,'stat');s.append(el('strong',String(count)));stats.append(s);}$('overview').append(stats,el('p','최근 실행 20개가 표시되며, 작업을 선택하면 관련 대화와 결과를 확인할 수 있습니다.','hint'));for(const g of groups.filter(g=>g.task))$('overview').append(button(g.task+', '+taskStates[g.status],async()=>{await switchChat(g.task);},'task'));}
async function switchChat(task,{navigate=true}={}){
  if(!projectReady){notice('프로젝트를 먼저 불러와야 합니다. 대화 새로고침으로 다시 시도하세요.',true);return false;}
  const navigationHash=location.hash;let navigated=false;
  window.chatState.pause();epoch++;conversationTicket++;closeStreams();chatLoading=true;$('send').disabled=true;
  $('routing').replaceChildren();$('new-output').hidden=true;$('messages').replaceChildren(el('div','대화를 불러오는 중…','empty'));
  task=task||null;filter=task;const b=base(),e=epoch;
  try{const restored=await window.chatState.restore($('project').value,task,projectDefaults);
    if(!valid(b,e)||!restored)return;
    // Draft capture must stay active even while remote reads fail or remain pending.
    $('composer').inert=false;actionHint();drawTasks();
    if(!navigate||window.chatState.identity($('project').value,task)){
      window.sessionWorkspace?.chatSelected(task,{navigate});navigated=navigate;
    }
    const results=await Promise.allSettled([loadRules(b),conversation(b)]);
    if(!valid(b,e))return;
    if(results[1].status==='fulfilled'){
      window.chatState.finish(restored);
      if(navigate&&!navigated&&location.hash===navigationHash)window.sessionWorkspace?.chatSelected(filter);
    }
    const failures=results.map((result,index)=>result.status==='rejected'?(index===0?'룰북':'대화')+' 조회 실패: '+result.reason.message:null).filter(Boolean);
    chatLoading=failures.length>0;$('send').disabled=busy||chatLoading;
    if(failures.length){if(results[1].status==='rejected')$('messages').replaceChildren(el('div','대화를 불러오지 못했습니다. 대화 새로고침으로 다시 시도하세요.','empty'));notice(failures.join('. ')+'. 대화 새로고침으로 다시 시도하세요. 작성 내용은 유지됩니다.',true);return false;}
    notice('');return true;
  }catch(error){if(valid(b,e)){notice('채팅 복원 실패: '+error.message+'. 대화 새로고침으로 다시 시도하세요.',true);return false;}}
}
async function loadProject(){
  window.chatState.pause();window.materialGuard?.restore('',[]);projectReady=false;projectDefaults={};chatLoading=true;$('send').disabled=true;$('composer').inert=true;
  epoch++;conversationTicket++;closeStreams();filter=null;offset=0;historyOffset=0;groups=[];$('text').value='';$('task-name').value='';$('routing').replaceChildren();$('messages').replaceChildren();$('history').replaceChildren();$('rules').textContent='프로젝트 선택 대기';$('workspace-root').value='';drawTasks();window.refreshSetup?.();
  window.workItems?.projectChanged();
  window.sessionWorkspace?.projectChanged();
  window.codeViewer?.projectChanged();
  if(!$('project').value){chatLoading=false;notice('프로젝트를 선택하세요.');return;}
  const b=base(),e=epoch;
  try{
    const [s,workspace,t]=await Promise.all([api(b+'/settings'),api(b+'/workspace'),api(b+'/tasks')]);if(!valid(b,e))return;$('workspace-root').value=workspace.path;projectDefaults=s;window.runRuntime?.loadSettings(s);groups=t.tasks;window.chatState.bind($('project').value,groups);projectReady=true;
    window.documentVault?.projectReady();
    await switchChat(window.chatState.selected($('project').value),{navigate:false});if(valid(b)){window.refreshSetup?.();window.workItems?.projectReady();window.sessionWorkspace?.projectReady();}
  }catch(error){if(valid(b,e)){chatLoading=false;window.sessionWorkspace?.projectFailed(error);notice('프로젝트 조회 실패: '+error.message+'. 다시 불러오거나 다른 프로젝트를 선택하세요. 저장된 초안은 유지됩니다.',true);}}
}
async function loadRules(b=base()){
  const e=epoch,rules=await api(b+'/rules?cwd='+encodeURIComponent($('cwd').value));if(!valid(b,e))return;
  window.renderRulebook?.(rules);
  $('rules').textContent=rules.rules.map(r=>'# '+r.path+'\n'+r.content).join('\n')||'적용된 룰북이 없습니다.';
}

async function history(){const b=base(),e=epoch,d=await api(b+'/runs?limit=20&offset='+historyOffset);if(!valid(b,e))return;$('history').replaceChildren();for(const r of d.runs){const item=el('details');item.append(el('summary',new Date(r.started_at).toLocaleString()+', '+r.adapter+', '+statusNames[r.status]+', '+r.command.text.slice(0,60)),consoleOutput(r.output||r.error||'실행 중 / 종료 미확인'));$('history').append(item);}if(!d.runs.length)$('history').textContent='실행 기록이 없습니다.';$('history-prev').disabled=historyOffset===0;$('history-next').disabled=d.runs.length<20;}
$('composer').onsubmit=e=>{e.preventDefault();if(busy||chatLoading)return;void act(async()=>{
  if(window.materialGuard?.isUploading())throw Error('첨부 자료 검사 완료 후 보내세요.');
  if(window.materialGuard?.isUnresolved())throw Error('첨부 방식을 확인하지 못했습니다. 보관된 첨부 관리를 다시 열어 확인하거나 첨부를 제거하세요.');
  window.validateExecutionSettings?.();
  const b=base(),generation=epoch,sentProject=$('project').value,sentTask=filter,sentText=$('text').value;window.chatState.save();busy=true;$('send').disabled=true;
  const payload={text:$('text').value,task:$('task-name').value,chat_id:window.chatState.identity(sentProject,$('task-name').value),auto_route:$('auto-route').checked,action:'run',client:$('client').value,mode:$('mode').value,fresh:$('fresh').checked,model:window.selectedExecutionModel?.()||null,...window.selectedReasoningSettings?.(true),cwd:$('cwd').value,context_paths:selectedPaths(),material_ids:window.materialGuard?.selected()||[]};
  try{const requestId=window.chatState.request(sentProject,sentTask,payload);
    const data=await api(b+'/chat','POST',{...payload,request_id:requestId});
    window.chatState.acknowledge(sentProject,sentTask,requestId);
    if(!data.needs_selection)window.chatState.sent(sentProject,sentTask,sentText,payload.material_ids);if(!valid(b,generation))return;routeView(data.routing);if(data.needs_selection){notice('어떤 작업인지 선택한 뒤 다시 보내세요. 아직 실행하지 않았습니다.');return;}
    window.setupRequestSent?.();if($('text').value===sentText)$('text').value='';$('task-name').value=data.routing.task||'';$('fresh').checked=false;actionHint();filter=data.routing.task||'';offset=0;window.chatState.save();await conversation(b);notice(data.run_id?'요청을 접수했습니다. 실행 상태는 대화에 표시됩니다.':'메시지를 저장했습니다.',false,{success:true});
  }finally{busy=false;$('send').disabled=chatLoading;}
});};
$('preview-route').onclick=()=>act(async()=>{const b=base(),text=$('text').value,route=await api(b+'/route','POST',{text});if(valid(b)&&text===$('text').value)routeView(route);});
function actionHint(){window.resizeComposer?.();}
for(const id of ['action','client','mode'])$(id).onchange=actionHint;
// Keep the toast's live region open in the top layer; notice() re-raises it above later dialogs.
$('status-toast').showPopover();
// A message from before a dialog opened would stay half hidden behind it; one raised inside a dialog lands above it.
document.addEventListener('beforetoggle',event=>{if(event.newState==='open'&&event.target.matches('dialog')){clearTimeout(noticeTimer);$('status-toast').textContent='';}},true);
$('text').oninput=actionHint;
$('text').onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();$('composer').requestSubmit();}};
actionHint();
$('project').onchange=()=>act(loadProject);
$('home').onclick=event=>{event.preventDefault();void act(async()=>{
  window.chatState.pause();$('project').value='';await loadProject();window.refreshSessionView?.();
});};
for(const id of ['name','workspace-name']){
  const input=$(id);
  input.oninvalid=event=>{event.preventDefault();if(id==='workspace-name')$('folder-status').textContent=projectNameError;else notice(projectNameError,true);input.focus();};
  input.oninput=()=>{if(id==='workspace-name'&&$('folder-status').textContent===projectNameError)$('folder-status').textContent='';else if(id==='name'&&$('status').textContent===projectNameError)notice('');};
}
$('create').onsubmit=e=>{e.preventDefault();void act(async()=>{const name=$('name').value;await api('/projects','POST',{name});await projects(name);await loadProject();});};
$('reload').onclick=()=>act(()=>projectReady?switchChat(filter):loadProject());$('reload-rules').onclick=()=>act(()=>loadRules());
$('messages-prev').onclick=()=>act(async()=>{offset=Math.max(0,offset-20);await conversation();});$('messages-next').onclick=()=>act(async()=>{offset+=20;await conversation();});
$('history-prev').onclick=()=>act(async()=>{historyOffset=Math.max(0,historyOffset-20);await history();});$('history-next').onclick=()=>act(async()=>{historyOffset+=20;await history();});
$('save-settings').onclick=()=>act(async()=>{const b=base(),e=epoch;const saved=await api(b+'/settings','PUT',{cwd:$('cwd').value,context_paths:selectedPaths(),client:$('client').value,mode:$('mode').value,model:window.selectedConfiguredModel?.()||null,...window.selectedReasoningSettings?.(),...window.runRuntime?.settings()});if(!valid(b,e))return;projectDefaults=saved;window.runRuntime?.loadSettings(saved);window.setupSettingsSaved?.();notice('설정을 저장했습니다. 새 실행부터 적용됩니다.',false,{success:true});});
$('probe-clients').onclick=()=>act(async()=>{
  $('probe-clients').disabled=true;$('clients').textContent='확인 중…';try{const d=await api('/clients');$('clients').replaceChildren();for(const c of d.clients){const card=el('div',undefined,'client-card');card.append(el('h3',{codex:'Codex',claude:'Claude',antigravity:'Antigravity'}[c.client]),el('p',({installed:'설치 확인',missing:'설치 필요',error:'확인 실패'}[c.state]||c.state)+(c.version?', '+c.version:'')),el('p',c.detail||(c.auth==='ready'?'인증 확인 완료':c.auth==='check_required'?'터미널에서 로그인 상태를 확인하세요.':'인증은 실제 실행 시 확인합니다.'),'hint'));const input=el('input',undefined,'form-control');input.value=c.path||'';input.placeholder='실행 파일 경로 (비우면 PATH에서 탐색)';input.setAttribute('aria-label',c.client+' 실행 파일 경로');const pathRow=el('div',undefined,'client-path-row');pathRow.append(input,button('경로 등록',async()=>{await api('/clients/'+c.client,'PUT',{path:input.value});notice('CLI 경로를 저장했습니다. 다시 확인 버튼으로 연결 상태를 확인할 수 있습니다.',false,{success:true});},'icon-action'));card.append(pathRow);$('clients').append(card);}}finally{$('probe-clients').disabled=false;}
});


async function trash(){
  const d=await api('/deleted-projects');Object.assign(projectNames,d.names||{});$('deleted-projects').replaceChildren();
  for(const name of d.projects){const row=el('div',undefined,'action-row');row.append(el('span',projectLabel(name)),button('복원',async()=>{await api('/deleted-projects/'+encodeURIComponent(name)+'/restore','POST');await projects(name);await loadProject();await trash();notice('프로젝트와 기존 기록을 복원했습니다.',false,{success:true});},'icon-action'));$('deleted-projects').append(row);}
  if(!d.projects.length)$('deleted-projects').textContent='삭제한 프로젝트가 없습니다.';
}
$('trash-panel').ontoggle=()=>{if($('trash-panel').open)void act(trash);};
$('delete-project').onclick=()=>act(async()=>{
  const b=base(),name=$('project').value;
  if(!confirm('“'+projectLabel(name)+'” 프로젝트를 삭제할까요?\n목록에서 제거하며 파일과 대화, 실행 기록은 휴지통에서 복원할 수 있습니다.'))return;
  await api(b,'DELETE');
  await projects();await loadProject();await trash();notice('프로젝트를 삭제했습니다. 왼쪽 휴지통에서 복원할 수 있습니다.',false,{success:true});
});

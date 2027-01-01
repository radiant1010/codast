/* Server-backed setup. Credentials remain owned by each native CLI. */
(()=>{
  let connecting=false;
  const tones={busy:'#7ab8ff',good:'#9bd4b9',wait:'#e5bf72',bad:'#ef9292'};
  function say(text,tone){status.textContent='● '+text;status.style.color=tones[tone];}
  async function runConnection(fn){
    if(connecting)return;connecting=true;
    const focused=document.activeElement,controls=()=>dialog.querySelectorAll('button,input,select');
    controls().forEach(n=>n.disabled=true);
    try{await fn();}catch(e){say(e.message,'bad');}
    finally{
      connecting=false;controls().forEach(n=>n.disabled=false);renderConnection();
      // Disabling a control drops the focus; give it back, or to the chosen card if that control is gone.
      if(dialog.open&&dialog.contains(focused)&&!dialog.contains(document.activeElement)){
        focused.focus();if(document.activeElement!==focused)cards.querySelector('input:checked').focus();
      }
    }
  }
  const icon=(kind,label,fn)=>{const b=button('',()=>runConnection(fn));window.actionIcon(b,kind,label);return b;};
  const dialog=el('dialog',undefined,'session-drawer');dialog.id='onboarding-dialog';dialog.setAttribute('aria-label','최초 연결 설정');
  const head=el('div',undefined,'account-dialog-header');head.append(el('h2','작업실 연결'),icon('close','설정 나중에 하기',defer));
  const project=el('select');project.setAttribute('aria-label','연결할 프로젝트');
  const agents={claude:['Claude 구독','Claude Code','claude.exe'],codex:['ChatGPT 구독','Codex CLI','codex.exe'],antigravity:['Gemini 구독','Antigravity CLI','agy.exe']};
  const client={value:'codex'},observations={},draftPaths={};
  const cards=el('fieldset',undefined,'agent-cards');cards.append(el('legend','구독, 추가 요금 없음'));
  for(const [value,[subscription,cli]] of Object.entries(agents)){
    const card=el('label',undefined,'agent-card'),choice=el('input',undefined,'form-check-input'),name=el('span',undefined,'agent-card-name');
    choice.type='radio';choice.name='onboarding-agent';choice.value=value;
    choice.onchange=()=>runConnection(async()=>{draftPaths[client.value]=path.value;client.value=value;path.value=draftPaths[value]??observations[value]?.path??'';renderConnection();await inspect();});
    name.append(el('strong',subscription),el('span',cli));card.append(choice,name,el('span',undefined,'agent-badge'));cards.append(card);
  }
  function connectionBadge(row){
    if(!row)return ['확인 중','checking'];
    if(row.state==='missing')return ['설치 안 됨','missing'];
    if(row.state==='installed'&&row.auth==='ready')return ['로그인됨','ready'];
    return row.state==='installed'&&row.auth==='check_required'?['로그인 안 됨','login']:['확인 실패','error'];
  }
  // The chosen card leads to one next step: sign in, install, check again or pick a project.
  function renderConnection(){
    for(const choice of cards.querySelectorAll('input')){
      const badge=choice.closest('.agent-card').querySelector('.agent-badge');
      choice.checked=choice.value===client.value;[badge.textContent,badge.dataset.state]=connectionBadge(observations[choice.value]);
    }
    const row=observations[client.value];
    login.hidden=row?.state!=='installed'||row.auth==='ready';
    login.disabled=connecting||['checking','waiting','verifying'].includes(row?.login?.state);
    install.hidden=copyInstall.hidden=row?.state!=='missing';installCommand.textContent=row?.install_command||'';
    recheck.hidden=!row||row.state==='installed';
    projectStep.hidden=row?.auth!=='ready';
  }
  const path=el('input',undefined,'form-control');path.id='onboarding-cli-path';path.setAttribute('aria-label','CLI 실행 파일 경로');path.placeholder='자동 검색 또는 실행 파일의 전체 경로';
  const status=el('p');status.setAttribute('role','status');const commands=el('pre');commands.style.whiteSpace='pre-wrap';
  const pathRow=el('div',undefined,'client-path-row');pathRow.append(path,icon('folder','CLI 실행 파일 선택',async()=>{say('Windows 파일 선택 창에서 '+agents[client.value][2]+'를 선택하세요. 최대 60초 후 대기를 종료합니다.','busy');const chosen=await api('/clients/'+client.value+'/executable-picker','POST');if(!chosen.path){say('파일 선택을 취소했습니다. 기존 연결은 유지됩니다.','busy');return;}path.value=chosen.path;draftPaths[client.value]=chosen.path;await api('/clients/'+client.value,'PUT',{path:chosen.path});await inspect();}));
  const pathLabel=el('label','CLI 실행 파일');pathLabel.htmlFor=path.id;
  const pathField=el('div',undefined,'form-field');pathField.append(pathLabel,pathRow);
  const autoFind=icon('restore','CLI 자동 검색',async()=>{path.value='';draftPaths[client.value]='';await api('/clients/'+client.value,'PUT',{path:''});await inspect();});
  const controls=el('div',undefined,'client-path-row');controls.append(autoFind,icon('plug','경로 저장 및 연결 확인',async()=>{await api('/clients/'+client.value,'PUT',{path:path.value.trim()});await inspect();}));
  const login=button('로그인',()=>window.clientAuth.start(client.value));
  const install=el('div',undefined,'agent-install'),installCommand=el('code');
  install.append(el('p','아래 명령을 PowerShell에서 실행해 설치한 뒤 다시 확인하세요.','hint'),installCommand);
  const copyInstall=button('설치 명령 복사',async()=>{
    try{await navigator.clipboard.writeText(installCommand.textContent);say('설치 명령을 복사했습니다. PowerShell에 붙여 넣어 실행하세요.','good');}
    catch{say('명령을 복사하지 못했습니다. 표시된 명령을 직접 선택해 복사하세요.','bad');}
  });
  const recheck=button('다시 확인',()=>runConnection(inspect));
  const actions=el('div',undefined,'agent-actions');actions.append(login,copyInstall,recheck);
  const finishRow=el('div',undefined,'client-path-row');finishRow.append(icon('check','선택한 프로젝트에서 시작',finish));
  const projectRow=el('div',undefined,'client-path-row');project.style.flex='1';project.style.minWidth='0';
  projectRow.append(project,icon('folder','프로젝트 등록 열기',async()=>{await api('/onboarding','PUT',selection());dialog.close();$('add-workspace').click();}));
  const projectStep=el('section');projectStep.append(el('h3','프로젝트 선택'),projectRow);
  const newProject=el('input',undefined,'form-control');newProject.placeholder='새 프로젝트 이름';newProject.setAttribute('aria-label','새 프로젝트 이름');
  const createRow=el('div',undefined,'client-path-row');createRow.append(newProject,icon('plus','새 프로젝트 생성',async()=>{
    const name=newProject.value.trim();await api('/projects','POST',{name});project.add(new Option(name,name));project.value=name;newProject.value='';await inspect();
  }));projectStep.append(createRow,finishRow);
  const advanced=el('details',undefined,'agent-advanced');
  advanced.append(el('summary','고급 경로 및 수동 설정'),pathField,el('p','자동 검색은 PATH와 기본 설치 위치를 확인하며, 직접 입력한 경로는 연결 확인 버튼으로 저장합니다.','hint'),controls,commands);
  dialog.append(head,el('p','사용 중인 구독의 CLI를 하나만 연결해도 작업을 시작할 수 있습니다. 로그인 정보는 각 CLI가 보관합니다.','hint'),
    cards,status,install,actions,advanced,projectStep);
  dialog.append(button('기본 도구 설치와 연결 안내',()=>{dialog.close();window.settingsPage.open('tools');}));
  renderConnection();
  document.body.append(dialog);
  let state=null;
  const selection=()=>({project:project.value||null,client:client.value});
  async function defer(){await api('/onboarding','PUT',{...selection(),deferred:true});dialog.close();}
  dialog.addEventListener('cancel',event=>{event.preventDefault();if(!connecting)void runConnection(defer);});
  const nextStep=row=>({project:'에이전트가 연결되었습니다. 프로젝트를 선택하거나 새로 만들면 연결 설정이 완료됩니다.',
    client:row?.detail||'CLI를 자동으로 찾지 못했습니다. 실행 파일을 직접 선택하거나 자동 검색을 다시 실행할 수 있습니다.',
    authentication:row?.auth==='check_required'?'로그인이 필요합니다. 로그인 버튼을 누르면 CLI 로그인 창이 열립니다.':'로그인 상태를 확인하지 못했습니다. 로그인 버튼으로 다시 인증할 수 있습니다.'});
  async function inspect(){
    say('연결 확인 중','busy');commands.textContent='';
    await api('/onboarding','PUT',selection());
    state=await api('/onboarding/check','POST');
    const row=state.connection,ok=state.status==='completed';
    observations[client.value]=row;renderConnection();
    say(ok?'로그인이 확인되어 선택한 프로젝트에서 시작할 수 있습니다.':nextStep(row)[state.step],ok?'good':'wait');
    if(row?.path){path.value=row.path;draftPaths[client.value]=path.value;}
    if(state.step==='authentication'){
      const data=await api('/clients/'+client.value+'/login-instructions');
      const quote=value=>"'"+value.replaceAll("'","''")+"'";
      commands.textContent='로그인 버튼으로 CLI 인증 절차를 시작하며, 인증이 끝나면 로그인 상태를 자동으로 확인합니다.\n\n직접 실행하려면 PowerShell에서:\n& '+data.argv.map(quote).join(' ');
    }
  }
  async function finish(){
    await inspect();if(state.status!=='completed')return;
    await projects(project.value);await loadProject();$('client').value=client.value;await window.loadModelChoices();
    const settings=await api(base()+'/settings');
    const saved=await api(base()+'/settings','PUT',{cwd:$('cwd').value,context_paths:selectedPaths(),client:client.value,mode:$('mode').value,model:null,timeout_seconds:settings.timeout_seconds});
    window.runRuntime?.loadSettings(saved);
    actionHint();dialog.close();notice('연결 설정이 완료되어 모델과 채팅을 선택하고 요청을 보낼 수 있습니다.',false,{success:true});
  }
  async function open(selectedClient=null){
    if(!dialog.open)dialog.showModal();say('설치 경로와 로그인 상태를 자동으로 확인 중…','busy');
    await runConnection(async()=>{const [saved,list,connections]=await Promise.all([api('/onboarding'),api('/projects'),api('/clients')]);state=saved;
    project.replaceChildren(new Option('프로젝트 선택',''));for(const name of list.projects)project.add(new Option(list.names?.[name]||name,name));
    project.value=saved.project||$('project').value||'';client.value=selectedClient||saved.client||'codex';
    for(const row of connections.clients){observations[row.client]=row;draftPaths[row.client]=row.path||'';}
    renderConnection();path.value=draftPaths[client.value]||'';await inspect();});
  }
  window.openConnections=open;
  window.refreshConnectionsAuth=rows=>{
    const previous=observations[client.value]?.auth;
    for(const row of rows)observations[row.client]=row;
    renderConnection();const row=observations[client.value];
    if(!dialog.open||!row)return;
    if(row.login?.message)say(row.login.message,row.auth==='ready'?'good':'wait');
    if(row.auth==='ready'&&previous!=='ready'&&!connecting)void runConnection(inspect);
  };
  window.refreshSetup=()=>{const chosen=!!$('project').value;$('welcome').hidden=chosen;$('messages').hidden=!chosen;$('composer').hidden=!chosen||!filter;$('messages-prev').closest('.pagination').hidden=!chosen||!filter;for(const id of ['delete-project','rename-project','manage-project-name'])$(id).disabled=!chosen;};
  window.setupSettingsSaved=()=>{};window.setupRequestSent=()=>{};
  $('setup-steps').replaceChildren(...[
    ['에이전트 연결','설치된 Codex, Claude 또는 Antigravity CLI의 연결과 로그인 상태를 확인합니다.'],
    ['프로젝트 선택','작업할 폴더를 연결하거나 빈 프로젝트를 만듭니다.'],
    ['룰북과 실행 설정','필요한 규정과 코드 수정 권한을 확인합니다.'],
    ['새 채팅 시작','채팅을 만들고 요청을 입력합니다. Ctrl+Enter로 전송할 수 있습니다.']
  ].map(([title,description])=>{const item=el('li');item.append(el('h3',title),el('p',description));return item;}));
  $('setup-progress').textContent='';$('setup-detail').textContent='에이전트 연결을 마친 경우에는 프로젝트를 선택하고 새 채팅에서 작업을 시작할 수 있습니다.';
  $('setup-next').onclick=()=>act(async()=>{$('setup-guide').closest('dialog').close();await open();});window.actionIcon($('setup-next'),'plug','에이전트 연결 열기');
  $('setup-skip').hidden=true;$('welcome-start').textContent='처음 시작하기';$('welcome-start').onclick=()=>act(open);
  window.refreshSetup();
  void startWorkspace();
})();

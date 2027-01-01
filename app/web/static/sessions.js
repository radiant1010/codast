/* Session workspace. Reuse the existing task-to-native-session contract. */
(()=>{
  function queryStatus(panel,label,refresh){
    const retry=button('',refresh);window.actionIcon(retry,'restore',label+' 다시 조회');
    retry.classList.add('query-refresh');
    panel.querySelector('.section-header-actions').append(retry);
    const head=panel.firstElementChild;
    const body=el('div',undefined,'dashboard-body');
    body.tabIndex=0;body.setAttribute('role','region');body.setAttribute('aria-label',label+' 내용');
    while(head.nextSibling)body.append(head.nextSibling);
    panel.append(body);
    return (state,text)=>{retry.dataset.state=state;retry.title=label+' 다시 조회, '+text;retry.setAttribute('aria-description',text);retry.disabled=state==='loading';};
  }
  const side=$('sidebar').querySelector('.side-content');
  $('sidebar').querySelector('.brand span')?.remove();
  function closeIcon(label,handler){const node=button('',handler,'account-dialog-close');window.actionIcon(node,'close',label);return node;}
  const sectionDialogs=new Map();
  function sectionDialog(node,label){
    const dialog=el('dialog',undefined,'session-drawer menu-dialog');dialog.id=node.id+'-dialog';
    const heading=el('header'),title=el('h2',label);title.id=dialog.id+'-title';dialog.setAttribute('aria-labelledby',title.id);
    heading.append(title,closeIcon(label+' 닫기',async()=>dialog.close()));dialog.append(heading,node);document.body.append(dialog);
    node.classList.add('menu-dialog-content');sectionDialogs.set(node,dialog);return dialog;
  }
  const connectionIntro=el('div',undefined,'client-connection-intro');
  const connectionHint=$('clients-panel').querySelector('.hint');connectionHint.before(connectionIntro);connectionIntro.append(connectionHint,$('probe-clients'));
  const workspaceHeader=el('div',undefined,'account-dialog-header');
  const workspaceTitle=$('workspace-dialog-title');workspaceTitle.before(workspaceHeader);workspaceHeader.append(workspaceTitle,$('cancel-workspace'));
  $('cancel-workspace').classList.add('account-dialog-close');window.actionIcon($('cancel-workspace'),'close','프로젝트 연결 닫기');
  function openSection(node){if(node.dataset.settingsKey){window.settingsPage.open(node.dataset.settingsKey);return;}const dialog=sectionDialogs.get(node);node.open=true;dialog.showModal();dialog.scrollTop=0;if(node.id==='rules-panel')void act(()=>window.openRulebook?.());}
  const project=$('project-panel');project.querySelector('summary').textContent='프로젝트';
  project.querySelector('label[for=project]').remove();$('project').setAttribute('aria-label','프로젝트 선택');
  const projectCaption=el('div',undefined,'project-caption');projectCaption.append(el('span','프로젝트'),$('rename-project'),$('add-workspace'));
  project.querySelector('summary').after(projectCaption);
  const projectName=el('p','프로젝트를 선택하세요.','project-fullname');project.querySelector('.project-picker').after(projectName);
  const chats=el('section',undefined,'chat-navigation');
  const title=el('div',undefined,'side-title');const titleActions=el('div',undefined,'section-header-actions');titleActions.append($('reload'));title.append(el('h2','채팅 세션'),titleActions);chats.append(title);
  const createChat=el('dialog',undefined,'session-drawer'),chatForm=el('form');
  const chatLabel=el('label','새 채팅 이름'),chatInput=el('input',undefined,'form-control');chatInput.id='new-chat-name';chatInput.maxLength=120;chatInput.required=true;chatLabel.htmlFor=chatInput.id;
  const createButton=el('button');createButton.type='submit';window.actionIcon(createButton,'plus','새 채팅 만들기');
  const chatHeader=el('div',undefined,'account-dialog-header');chatHeader.append(el('h2','새 채팅'),closeIcon('새 채팅 닫기',async()=>createChat.close()));
  const chatRow=el('div',undefined,'field-action-row');chatRow.append(chatInput,createButton);
  const chatField=el('div',undefined,'form-field');chatField.append(chatLabel,chatRow);
  chatForm.className='modal-form';chatForm.append(chatHeader,chatField);createChat.append(chatForm);document.body.append(createChat);
  chatForm.onsubmit=event=>{event.preventDefault();void act(async()=>{
    const name=chatInput.value.trim();if(!name)throw Error('채팅 이름을 입력하세요.');
    if(groups.some(g=>g.task===name)||window.chatState.drafts($('project').value).includes(name))throw Error('같은 이름의 채팅이 있습니다. 목록에서 선택하세요.');
    await api(base()+'/tasks','POST',{task:name});createChat.close();await switchChat(name);$('text').focus();notice('새 채팅을 저장했습니다. 작성 중인 내용도 이 브라우저에 보관됩니다.',false,{success:true});
  });};
  const newChat=button('',async()=>{
    if(!$('project').value)throw Error('프로젝트를 먼저 선택하세요.');
    chatInput.value='';createChat.showModal();chatInput.focus();
  },'new-chat');
  window.actionIcon(newChat,'plus','새 작업');newChat.classList.replace('action-icon','button-with-icon');newChat.append(document.createTextNode('새 작업'));
  chats.append(newChat,$('task-list'),$('chat-archive'));
  project.querySelector('.side-title').remove();
  const projectTools=el('details');projectTools.id='project-tools';projectTools.append(el('summary','프로젝트 관리'),$('project-management'),$('create'));projectTools.dataset.settingsKey='projects';
  const path=el('p','프로젝트를 선택하세요.','project-location');project.append(path);
  const menu=el('div',undefined,'workspace-menu');menu.setAttribute('role','group');menu.setAttribute('aria-label','도움말과 작업 도구');
  for(const [id,label] of [['setup-guide','시작 도움말'],['rules-panel','작업 룰북']]){
    const node=$(id);sectionDialog(node,label);menu.append(button(label,async()=>openSection(node)));
  }
  $('open-settings').onclick=()=>window.settingsPage.open();
  document.querySelector('.settings-layout>nav').append(menu);
  for(const [key,label,node] of [['execution','실행 설정',$('settings-panel')],['agents','에이전트 연결',$('clients-panel')],['projects','프로젝트 관리',projectTools],['history','실행 기록',$('history-panel')]]){
    node.dataset.settingsKey=key;window.settingsPage.register(key,label,node);
  }
  $('clients-panel').append(button('에이전트 연결 도우미',()=>window.openConnections()));
  const overview=$('overview').closest('details');projectTools.append(overview);
  side.replaceChildren(project,chats);$('setup-guide').open=false;
  const sidebar=$('sidebar'),navToggle=$('toggle-sidebar'),compact=matchMedia('(max-width:760px)'),desktopToggle=navToggle.onclick;
  const navClose=button('닫기',()=>{});navClose.id='close-sidebar';navClose.autofocus=true;navClose.setAttribute('aria-label','프로젝트와 채팅 목록 닫기');
  navClose.setAttribute('popovertarget','sidebar');navClose.setAttribute('popovertargetaction','hide');sidebar.querySelector('.brand').append(navClose);
  sidebar.setAttribute('aria-label','프로젝트와 채팅 목록');
  const navLabel=open=>{navToggle.setAttribute('aria-expanded',String(open));navToggle.title=open?'프로젝트와 채팅 목록 접기':'프로젝트와 채팅 목록 열기';navToggle.setAttribute('aria-label',navToggle.title);};
  const closeSidebar=()=>{if(sidebar.matches(':popover-open'))sidebar.hidePopover();};
  function resizeSidebar(){
    const hadFocus=sidebar.contains(document.activeElement);closeSidebar();$('workspace').classList.remove('collapsed');navClose.hidden=!compact.matches;
    if(compact.matches){sidebar.setAttribute('popover','auto');navToggle.setAttribute('popovertarget','sidebar');if(hadFocus)navToggle.focus();}
    else{sidebar.removeAttribute('popover');navToggle.removeAttribute('popovertarget');}
    navLabel(!compact.matches&&!sidebar.hidden);
  }
  navToggle.onclick=()=>{if(!compact.matches){desktopToggle();navLabel(!$('workspace').classList.contains('collapsed'));}};
  sidebar.addEventListener('toggle',()=>{if(compact.matches)navLabel(sidebar.matches(':popover-open'));});
  sidebar.addEventListener('click',event=>{
    if(sidebar.matches(':popover-open')&&event.target.closest('.task,.new-chat,#open-settings,.brand a,#rename-project,#add-workspace,#import-sessions,#open-session-search,.codast-rail-nav a,.codast-rail-nav button')){closeSidebar();navToggle.focus();}
  },true);
  compact.addEventListener('change',resizeSidebar);resizeSidebar();
  window.setChatNavigation=()=>{closeSidebar();sidebar.hidden=false;navToggle.disabled=false;navLabel(!compact.matches&&!$('workspace').classList.contains('collapsed'));};

  const importDialog=el('dialog',undefined,'session-drawer');
  const importHead=el('div',undefined,'account-dialog-header'),importClose=button('',async()=>importDialog.close());
  window.actionIcon(importClose,'close','세션 내용 불러오기 닫기');importHead.append(el('h2','세션 내용 불러오기'),importClose);
  const importList=el('div'),importPreview=el('div'),importStatus=el('p',undefined,'hint');importStatus.setAttribute('role','status');
  const importClient=el('div',undefined,'agent-segment');importClient.setAttribute('role','group');importClient.setAttribute('aria-label','불러올 세션 에이전트');
  let selectedImportClient='codex';
  for(const [value,label] of [['codex','Codex'],['claude','Claude']]){
    const choice=button(label,async()=>{
      if(selectedImportClient===value)return;
      selectedImportClient=value;
      for(const item of importClient.children)item.setAttribute('aria-pressed',String(item===choice));
      importCursor=null;nextThreads.hidden=true;importList.replaceChildren();importPreview.replaceChildren();await loadThreads();
    });choice.setAttribute('aria-pressed',String(value===selectedImportClient));importClient.append(choice);
  }
  const nextThreads=button('다음 목록 ›',async()=>loadThreads(true));nextThreads.title='다음 20개 세션 보기';nextThreads.hidden=true;
  const importScope=el('p',undefined,'hint');
  importDialog.append(importHead,importScope,importClient,el('p','현재 프로젝트와 작업 경로가 같은 세션만 표시하며, 미리보기에서 내용을 확인한 뒤 연결할 수 있습니다.','hint'),importStatus,importList,nextThreads,importPreview);document.body.append(importDialog);
  let importProject='',importCursor=null;
  window.openStoredSession=async(agent,thread,selected)=>{
    if($('project').value!==selected)throw Error('프로젝트가 변경되었습니다. 다시 검색하세요.');
    importProject=selected;selectedImportClient=agent;importCursor=null;nextThreads.hidden=true;importList.replaceChildren();importPreview.replaceChildren();
    for(const choice of importClient.children)choice.setAttribute('aria-pressed',String(choice.textContent.toLowerCase()===agent));
    importScope.textContent=projectLabel(selected)+' 프로젝트';importDialog.showModal();await previewThread(thread,selected,agent);
  };
  async function loadThreads(more=false){
    const selected=importProject,agent=selectedImportClient;importStatus.textContent='조회 중…';nextThreads.disabled=true;
    try{const data=await api('/projects/'+encodeURIComponent(selected)+'/native-threads/'+agent+(more&&importCursor?'?cursor='+encodeURIComponent(importCursor):''));
      if(selected!==importProject||agent!==selectedImportClient)return;importList.replaceChildren();importPreview.replaceChildren();
      for(const thread of data.threads){const row=el('div',undefined,'native-thread-choice'),label=el('span',thread.name||thread.preview?.slice(0,100)||'이름 없는 세션');
        const view=button('선택',async()=>previewThread(thread,selected,agent));view.title='선택한 세션 내용 미리보기';row.append(label,view);importList.append(row);}
      importCursor=data.next_cursor;nextThreads.hidden=!importCursor;importStatus.textContent=data.threads.length?data.threads.length+'개 세션, 현재 프로젝트의 저장 기록':'현재 프로젝트에 불러올 '+(agent==='codex'?'Codex':'Claude')+' 세션이 없습니다.';
    }catch(error){importStatus.textContent=error.message;}finally{nextThreads.disabled=false;}
  }
  async function previewThread(thread,selected,agent){
    importStatus.textContent='대화 조회 중…';importPreview.replaceChildren();
    try{const data=await api('/projects/'+encodeURIComponent(selected)+'/native-threads/'+agent+'/'+encodeURIComponent(thread.id));
      if(selected!==importProject||agent!==selectedImportClient)return;importStatus.textContent=data.preview_scope;
      const transcript=el('div',undefined,'native-thread-preview');for(const message of data.messages){transcript.append(el('strong',message.role==='user'?'사용자':agent==='codex'?'Codex':'Claude'),el('pre',message.text));if(message.delivery_details){const details=el('details');details.append(el('summary','전달 내용 상세'+(message.details_truncated?', 일부 표시':'')),el('pre',message.delivery_details));transcript.append(details);}}
      if(!data.messages.length)transcript.append(el('p','표시할 저장 메시지가 없습니다.'));
      const name=el('input',undefined,'form-control');name.maxLength=120;name.value=(thread.name||'불러온 세션').slice(0,120);name.setAttribute('aria-label','연결할 새 채팅 이름');
      const ack=el('input',undefined,'form-check-input');ack.type='checkbox';const ackLabel=el('label',undefined,'check');ackLabel.append(ack,document.createTextNode('다른 창과 CLI에서 이 세션의 실행 종료를 확인했으며, 연결 후에도 동시에 실행하지 않습니다.'));
      const attach=button('선택',async()=>{if(!ack.checked)return;attach.disabled=true;
        try{if($('project').value!==selected||agent!==selectedImportClient)throw Error('프로젝트가 변경되었습니다. 다시 열어 주세요.');
          window.chatState.save();
          const linked=await api('/projects/'+encodeURIComponent(selected)+'/native-threads/'+agent+'/'+encodeURIComponent(thread.id)+'/attach','POST',{task:name.value});
          if($('project').value!==selected)throw Error('세션이 원래 프로젝트에 연결되었습니다. 해당 프로젝트의 채팅 목록에서 확인할 수 있습니다.');window.chatState.seed(selected,linked.task,{client:linked.client,cwd:'.',mode:'read-only',model:null,paths:[],fresh:false,action:'run'});importDialog.close();await switchChat(linked.task);actionHint();notice('대화를 연결했습니다. 다음 메시지부터 선택한 에이전트와 이어서 작업합니다.',false,{success:true});
        }catch(error){importStatus.textContent=error.message;}finally{attach.disabled=!ack.checked;}});
      attach.title='선택한 세션을 새 채팅에 연결';attach.disabled=true;ack.onchange=()=>attach.disabled=!ack.checked;
      const entry=el('div',undefined,'client-path-row');entry.append(name,attach);importPreview.append(transcript,ackLabel,entry);
    }catch(error){importStatus.textContent=error.message;}
  }
  const findThreads=button('',async()=>{if(!$('project').value)throw Error('프로젝트를 먼저 선택하세요.');importProject=$('project').value;importScope.textContent='조회 범위, '+projectLabel(importProject)+' 프로젝트';importCursor=null;importPreview.replaceChildren();importList.replaceChildren();importDialog.showModal();await loadThreads();});
  findThreads.id='import-sessions';window.actionIcon(findThreads,'importDocument','세션 내용 불러오기');titleActions.append(findThreads);
  const top=el('section',undefined,'session-dashboard');top.setAttribute('aria-label','에이전트와 실행 중인 세션');

  const usage=el('section',undefined,'usage-panel');
  const usageHeading=el('div',undefined,'usage-heading');usageHeading.append(el('h2','지금까지 사용한 토큰'));usage.append(usageHeading);
  for(const [client,name] of [['codex','Codex'],['claude','Claude'],['antigravity','Antigravity']]){
    const row=el('div',undefined,'usage-row');row.append(el('strong',name));
    const detail=el('p','현재 프로젝트 기록 없음','hint');detail.id='usage-'+client;row.append(detail);usage.append(row);
  }
  usage.append(el('p','현재 프로젝트에서 기록한 사용량입니다. 계정의 남은 사용량이나 대화에 남은 공간과는 다릅니다.','hint'));
  const usageDetails=el('section',undefined,'session-usage-details');usageDetails.id='recent-session-usage';usageDetails.hidden=true;
  usageDetails.append(el('p','에이전트별 최근 실행 채팅 3개를 표시하며, 완료된 채팅도 포함합니다.','hint'));
  const toggleUsage=button('',async()=>{usageDetails.hidden=!usageDetails.hidden;window.actionIcon(toggleUsage,usageDetails.hidden?'plus':'minus',usageDetails.hidden?'최근 세션 사용량 펼치기':'최근 세션 사용량 접기');toggleUsage.setAttribute('aria-expanded',String(!usageDetails.hidden));});
  window.actionIcon(toggleUsage,'plus','최근 세션 사용량 펼치기');
  toggleUsage.setAttribute('aria-label','최근 세션 사용량 펼치기');toggleUsage.setAttribute('aria-expanded','false');toggleUsage.setAttribute('aria-controls',usageDetails.id);usageHeading.append(toggleUsage);
  const usageList=el('div');usageList.id='session-usage-list';usageDetails.append(usageList);usage.append(usageDetails);
  const alerts=$('session-notifications'),runningToggle=$('running-toggle'),runningMenu=$('running-menu'),alertMenu=$('alert-menu'),list=$('running-sessions');
  for(const [toggle,menu] of [[runningToggle,runningMenu],[alerts,alertMenu]]){
    menu.addEventListener('beforetoggle',event=>{
      const open=event.newState==='open';toggle.setAttribute('aria-expanded',String(open));
      if(open&&menu===alertMenu){window.runNotifications.read();renderNotifications();}
    });
    toggle.addEventListener('keydown',event=>{
      if(!['ArrowDown','ArrowUp'].includes(event.key))return;event.preventDefault();
      menu.showPopover();const choices=menu.querySelectorAll('button');(event.key==='ArrowDown'?choices[0]:choices[choices.length-1])?.focus();
    });
    menu.addEventListener('keydown',event=>{
      if(!['ArrowDown','ArrowUp','Home','End'].includes(event.key))return;
      const choices=[...menu.querySelectorAll('button')];if(!choices.length)return;event.preventDefault();
      const index=choices.indexOf(document.activeElement),next=event.key==='Home'?0:event.key==='End'?choices.length-1:(index+(event.key==='ArrowDown'?1:-1)+choices.length)%choices.length;choices[next].focus();
    });
  }
  window.addEventListener('hashchange',()=>{for(const menu of [runningMenu,alertMenu])if(menu.matches(':popover-open'))menu.hidePopover();closeSidebar();});
  $('console').querySelector('header').after(top);
  const account=el('section',undefined,'codex-account-summary');
  const accountLabel=el('h2','계정 사용량');
  const accountDetails=el('dialog',undefined,'session-drawer');
  const accountHeader=el('div',undefined,'account-dialog-header');
  const accountClose=closeIcon('조회 정보 닫기',async()=>accountDetails.close());
  accountHeader.append(el('h2','모델과 사용 한도'),accountClose);accountDetails.append(accountHeader);
  const accountBody=el('div');accountDetails.append(accountBody);document.body.append(accountDetails);
  const accountHead=el('div',undefined,'compact-panel-head'),accountActions=el('div',undefined,'section-header-actions');
  const accountDetail=button('모델과 사용 한도',async()=>accountDetails.showModal());accountDetail.title='모델과 사용 한도 보기';
  accountActions.append(accountDetail);accountHead.append(accountLabel,accountActions);account.append(accountHead);
  const accountTable=el('table',undefined,'dashboard-table account-table'),accountThead=el('thead'),accountTitles=el('tr');
  for(const name of ['AI','한도 사용률','초기화'])accountTitles.append(el('th',name));
  accountThead.append(accountTitles);const accountRows=el('tbody');accountTable.append(accountThead,accountRows);account.append(accountTable);
  function accountPlaceholder(client,text){const row=el('tr');row.setAttribute('data-account-client',client.toLowerCase());row.hidden=Boolean(window.clientAuth?.needsLogin(client.toLowerCase()));row.append(el('td',client),el('td',text),el('td','—'));return row;}
  accountRows.append(accountPlaceholder('Codex','조회 중…'),accountPlaceholder('Claude','조회 중…'));
  const metrics=el('section');
  metrics.append(usage);window.settingsPage.register('usage','사용량',metrics);
  usageDetails.hidden=false;toggleUsage.remove();

  const sessionsPanel=el('section',undefined,'compact-session-panel');
  const sessionsHead=el('div',undefined,'compact-panel-head'),sessionActions=el('div',undefined,'section-header-actions');
  sessionsHead.append(el('h2','AI 세션'),sessionActions);
  const table=el('table',undefined,'compact-session-table'),thead=el('thead'),tr=el('tr');
  for(const name of ['AI / 채팅','상태','컨텍스트','누적 토큰','실행 모델']){
    const th=el('th',name);if(name==='컨텍스트')th.title='마지막 측정값, 수치에 마우스를 올리면 토큰 수와 측정 시간이 표시됩니다.';tr.append(th);
  }
  thead.append(tr);const sessionRows=el('tbody');table.append(thead,sessionRows);sessionsPanel.append(sessionsHead,table);
  const environment=el('section',undefined,'compact-environment'),envHead=el('div',undefined,'compact-panel-head');
  envHead.append(el('h2','실행 환경'),el('div',undefined,'section-header-actions'));environment.append(envHead);
  const envProject=el('span','프로젝트를 선택하세요.','environment-project');envHead.insertBefore(envProject,envHead.lastChild);
  const envValues=el('table',undefined,'dashboard-table environment-table'),envTitles=el('tr'),envThead=el('thead'),envRows=el('tbody'),envFields={},envStates={};
  for(const name of ['항목','상태','값'])envTitles.append(el('th',name));envThead.append(envTitles);envValues.append(envThead,envRows);
  for(const name of ['Git','Docker','포트']){const row=el('tr'),value=el('td','—','environment-value'),state=el('td','● 선택 대기','environment-state');envFields[name]=value;envStates[name]=state;row.append(el('td',name),state,value);envRows.append(row);}environment.append(envValues);
  function environmentState(name,text,kind='idle'){envStates[name].textContent='● '+text;envStates[name].dataset.state=kind;}
  let envBusy=false,envProjectKey=null,envTicket=0;
  const envStatus=queryStatus(environment,'실행 환경',refreshEnvironment);
  async function refreshEnvironment(){
    const projectName=$('project').value;
    envProject.textContent=projectLabel(projectName)||'프로젝트를 선택하세요.';
    if(projectName!==envProjectKey){envProjectKey=projectName;envTicket++;envBusy=false;for(const [name,value] of Object.entries(envFields)){value.textContent='—';value.title='';environmentState(name,projectName?'확인 중':'선택 대기',projectName?'loading':'idle');}}

    if(!projectName){envStatus('idle','프로젝트 선택 대기');return;}if(envBusy)return;envBusy=true;
    envStatus('loading','실행 환경 확인 중');
    const ticket=++envTicket;
    try{
      const data=await api('/projects/'+encodeURIComponent(projectName)+'/environment');
      if($('project').value!==projectName||ticket!==envTicket)return;
      const state={not_installed:'미설치',not_repository:'저장소 아님',error:'조회 실패',unavailable:'엔진 연결 불가'};
      envFields.Git.textContent=data.git.state==='available'?(data.git.branch||'브랜치 미확인')+', '+(data.git.changed_entries?'변경 '+data.git.changed_entries+'건':'변경 없음'):state[data.git.state]||'확인 불가';

      envFields.Git.title=envFields.Git.textContent;
      envFields.Docker.textContent=data.docker.state==='available'?(data.docker.containers.length?data.docker.containers.filter(c=>c.state==='running').length+'개 실행 / '+data.docker.containers.length+'개 연결':'연결된 Compose 없음'):state[data.docker.state]||'확인 불가';
      envFields.Docker.title='선택 프로젝트 경로와 Compose 작업 경로가 정확히 일치하는 컨테이너만 표시';
      envFields['포트'].textContent=data.ports.values.length?data.ports.values.join(', '):'호스트 미수집';
      envFields['포트'].title='Docker 포트: '+(data.ports.values.join(', ')||'확인된 포트 없음')+', 일반 개발 서버 포트는 아직 미수집';
      for(const [name,result] of [['Git',data.git],['Docker',data.docker]]){
        const ok=result.state==='available';environmentState(name,ok?'정상':state[result.state]||'미확인',ok?'ready':['error','unavailable'].includes(result.state)?'error':'idle');
        if(!ok)envFields[name].textContent='—';
      }
      environmentState('포트',data.ports.values.length?'Docker':'미수집',data.ports.values.length?'ready':'idle');
      if(!data.ports.values.length)envFields['포트'].textContent='—';
      for(const field of [envFields.Git,envFields['포트']])field.title=field.title||field.textContent;
      const failed=['error','unavailable'].includes(data.git.state)||['error','unavailable'].includes(data.docker.state);
      envStatus(failed?'error':'ready',failed?'일부 정보를 불러오지 못했습니다. 다시 시도해 주세요.':'확인 '+new Date().toLocaleTimeString());
    }catch(error){if($('project').value===projectName&&ticket===envTicket){for(const name of Object.keys(envStates))environmentState(name,'조회 실패','error');envStatus('error','정보를 불러오지 못했습니다. 다시 시도해 주세요.');}}finally{if(ticket===envTicket)envBusy=false;}
  }
  setInterval(()=>{if(!document.hidden)void refreshEnvironment();},15000);
  top.replaceChildren(sessionsPanel,account,environment);
  $('console').querySelector('header').append($('messages-prev').closest('.pagination'));
  let statusBusy=false;
  const accountSnapshots={};
  const accountStatus=queryStatus(account,'계정 정보',refreshAccount);
  async function refreshAccount(){
    if(statusBusy)return;statusBusy=true;
    accountStatus('loading','계정 정보 확인 중');
    try{
      const results=await Promise.all(['codex','claude'].map(async client=>{
        try{return {client,models:[],limits:[],...await api('/clients/'+client+'/status')};}
        catch{return {client,state:'error',models:[],limits:[]};}
      }));
      window.accountAuthStates=Object.fromEntries(results.map(row=>[row.client,row.state]));window.clientAuth?.refreshNotices();
      accountBody.replaceChildren();accountRows.replaceChildren();
      const duration=minutes=>minutes===10080?'주간':minutes===300?'5시간':minutes?minutes+'분':'기간 미제공';
      const labels={not_installed:'CLI 미설치',login_required:'로그인 필요',permission_required:'로그인 권한 확인 필요',
        credentials_unavailable:'인증정보 확인 필요',unsupported:'구독 계정 조회 미지원',rate_limited:'조회 제한, 잠시 후 재시도',token_expired:'Claude 실행 시 인증 갱신',error:'조회 실패'};
      for(const data of results){
        const client=data.client,label=client==='claude'?'Claude':'Codex',stateLabel=client==='claude'&&data.state==='login_required'?'로그인 필요 (로그인 만료)':labels[data.state];
        const previous=['error','rate_limited','token_expired'].includes(data.state)?accountSnapshots[client]:null;
        if(['available','partial'].includes(data.state))accountSnapshots[client]=data;
        else if(!previous)delete accountSnapshots[client];
        const observed=previous||data,rows=observed.limits.filter(row=>row.bucket===client);
        for(const limit of rows){
          const row=el('tr'),known=typeof limit.usedPercent==='number'&&Number.isFinite(limit.usedPercent);row.setAttribute('data-account-client',client);row.hidden=Boolean(window.clientAuth?.needsLogin(client));
          const value=el('td',duration(limit.windowDurationMins)+' '+(known?limit.usedPercent+'%':'미수신')+(previous?' (마지막 조회)':''));
          const reset=limit.resetsAt!=null?new Date(limit.resetsAt*1000):null;
          row.append(el('td',limit.name||label),value,el('td',reset&&!Number.isNaN(reset.getTime())?reset.toLocaleString('ko-KR',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}):'미제공'));accountRows.append(row);
        }
        if(previous||!rows.length)accountRows.append(accountPlaceholder(label,stateLabel||'한도 미제공'));
        accountBody.append(el('h3',label));
        if(previous)accountBody.append(el('p',(stateLabel||'조회 실패')+'. 마지막으로 확인한 값을 표시합니다.','hint'));
        const limits=el('div',undefined,'account-limits');
        for(const row of [...observed.limits].sort((a,b)=>(a.bucket===client?0:1)-(b.bucket===client?0:1))){
          const card=el('section',undefined,'account-limit');
          const name=(row.name||(row.bucket===client?label:row.bucket))+', '+duration(row.windowDurationMins);
          card.append(el('h3',name));
          const meter=el('div',undefined,'account-limit-meter');
          const known=typeof row.usedPercent==='number'&&Number.isFinite(row.usedPercent);
          if(known){const bar=el('progress');bar.max=100;bar.value=Math.max(0,Math.min(100,row.usedPercent));bar.setAttribute('aria-label',name+' 사용률');meter.append(bar);}
          meter.append(el('span',known?row.usedPercent+'% 사용':'사용률 미제공'));card.append(meter);
          const reset=row.resetsAt!=null?new Date(row.resetsAt*1000):null;
          card.append(el('p','초기화, '+(reset&&!Number.isNaN(reset.getTime())?reset.toLocaleString('ko-KR',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'}):'미제공'),'account-limit-reset'));limits.append(card);
        }
        if(!observed.limits.length)limits.append(el('p',stateLabel||'한도 정보를 받지 못했습니다.','hint'));
        accountBody.append(limits);
        if(client==='codex'){
          accountBody.append(el('h3','사용 가능한 Codex 모델'));
          for(const model of observed.models)accountBody.append(el('p',(model.displayName||model.model)+(model.isDefault?', 목록 기본값':'')));
          if(!observed.models.length)accountBody.append(el('p','모델 목록을 받지 못했습니다.'));
        }
        if(observed.checked_at)accountBody.append(el('p','계정 정보 출처: '+observed.source+'. 마지막 확인: '+new Date(observed.checked_at).toLocaleString()+'. 정상 조회 결과는 최대 60초간 재사용합니다.','hint'));
      }
      accountBody.append(el('p','실행 모델과 마지막 컨텍스트 측정값은 AI 세션 표에서 확인할 수 있습니다.','hint'));
      const failed=results.some(data=>!['available','partial'].includes(data.state));
      accountStatus(failed?'error':'ready',failed?'일부 계정 정보를 불러오지 못했습니다. 각 AI의 상태를 확인하세요.':'확인 '+new Date().toLocaleTimeString());
    }catch(error){accountRows.replaceChildren(accountPlaceholder('Codex','조회 실패'),accountPlaceholder('Claude','조회 실패'));accountStatus('error','정보를 불러오지 못했습니다. 다시 시도해 주세요.');}finally{statusBusy=false;}
  }
  window.refreshAccountStatus=refreshAccount;
  void refreshAccount();setInterval(()=>{if(!document.hidden)void refreshAccount();},60000);
  const alertBox=$('system-alerts');
  const composer=$('composer'),picker=el('details',undefined,'model-picker');picker.id='model-picker';
  const summary=el('summary','모델 선택');summary.id='execution-summary';
  const modelMenu=el('div',undefined,'execution-menu');modelMenu.id='execution-menu';
  const label=el('label','AI 에이전트');label.htmlFor='client';modelMenu.append(label,$('client'));picker.append(summary,modelMenu);
  const oldLabel=$('settings-panel').querySelector('label[for="client"]');oldLabel.remove();
  $('action').value='run';$('auto-route').checked=false;
  const options=$('composer').querySelector('.composer-options');options.hidden=true;
  const entry=el('div',undefined,'command-entry'),toolbar=el('div',undefined,'composer-toolbar');toolbar.id='composer-toolbar';
  $('text').before(entry);toolbar.append(picker,$('send'));entry.append($('text'),toolbar);
  const sendBtn=$('send');sendBtn.append(el('span','보내기','send-label'));
  // One permission control: pill toggle in chats synced to #mode; native select moves into settings when open.
  const mode=$('mode'),modeLabel=$('settings-panel').querySelector('label[for="mode"]'),modeHome=()=>toolbar.insertBefore(mode,sendBtn);
  const modeToggle=el('div',undefined,'mode-segmented');modeToggle.setAttribute('role','group');modeToggle.setAttribute('aria-label','실행 권한 선택');
  const modeButtons=[['read-only','읽기 전용'],['workspace-write','수정 허용']].map(([val,text])=>{
    const b=button(text,()=>{if(mode.value===val)return;mode.value=val;mode.dispatchEvent(new Event('change',{bubbles:true}));},'mode-seg-btn');
    b.dataset.modeValue=val;modeToggle.append(b);return b;
  });
  const syncModeToggle=()=>{for(const b of modeButtons)b.setAttribute('aria-pressed',String(mode.value===b.dataset.modeValue));};
  window.syncModeToggle=syncModeToggle;
  toolbar.insertBefore(modeToggle,sendBtn);
  mode.setAttribute('aria-label','실행 권한');mode.title='다음 요청부터 적용됩니다. 파일 읽기만 허용은 파일을 읽고 답변이나 계획만 작성하며, Claude는 계획 모드로 실행합니다. 코드 수정 허용은 작업 폴더의 파일을 수정할 수 있습니다.';
  modeHome();syncModeToggle();
  mode.addEventListener('change',()=>{syncModeToggle();notice('실행 권한: '+mode.selectedOptions[0].textContent+'. 다음 요청부터 적용됩니다.');});
  $('settings-panel').addEventListener('settings-open',()=>modeLabel.after(mode));
  window.addEventListener('hashchange',()=>{if(!location.hash.startsWith('#settings')){modeHome();syncModeToggle();}});
  const overflowWrap=el('div',undefined,'attachment-overflow-wrap');overflowWrap.hidden=true;
  const overflowBtn=button('',()=>{
    const expanded=entry.classList.toggle('is-chips-expanded');
    overflowBtn.setAttribute('aria-expanded',String(expanded));
    syncChipOverflow();
  },'attachment-overflow-btn');
  overflowBtn.id='attachment-overflow-btn';overflowBtn.setAttribute('aria-expanded','false');
  overflowWrap.append(overflowBtn);
  function syncChipOverflow(){
    const chips=$('attachment-chips'),count=chips?.children.length||0,expanded=entry.classList.contains('is-chips-expanded');
    if(count<=2){entry.classList.remove('is-chips-expanded');overflowWrap.hidden=true;overflowBtn.setAttribute('aria-expanded','false');return;}
    overflowWrap.hidden=false;
    overflowBtn.textContent=expanded?'접기':'첨부 '+count+'개 …';
    overflowBtn.title=expanded?'첨부 목록 한 줄로 접기':'첨부된 '+count+'개 파일 모두 보기';
  }
  window.addEventListener('load',()=>{
    const chips=$('attachment-chips');if(!chips)return;
    chips.after(overflowWrap);
    new MutationObserver(syncChipOverflow).observe(chips,{childList:true});
    syncChipOverflow();
  });
  $('text').placeholder='선택한 에이전트에게 메시지를 보내세요. Ctrl+Enter로 전송';$('text').rows=2;$('text').setAttribute('aria-label','요청 내용');
  // Grow with the draft, including restored text and wrapping after width changes.
  const input=$('text');let resizeFrame=0,lastInputWidth=0;
  window.resizeComposer=()=>{
    cancelAnimationFrame(resizeFrame);
    resizeFrame=requestAnimationFrame(()=>{
      if(!input.getClientRects().length)return;
      const scroll=input.scrollTop,style=getComputedStyle(input);
      input.style.height='auto';
      input.style.height=Math.max(parseFloat(style.minHeight),Math.min(input.scrollHeight,parseFloat(style.maxHeight)))+'px';
      input.scrollTop=scroll;
    });
  };
  const inputSize=new ResizeObserver(entries=>{
    const width=entries[0].contentRect.width;
    if(width!==lastInputWidth){lastInputWidth=width;window.resizeComposer();}
  });
  inputSize.observe(input);window.addEventListener('resize',window.resizeComposer);window.resizeComposer();
  $('task-name').placeholder='채팅 이름';$('task-name').parentElement.firstChild.textContent='대상 채팅';
  $('welcome').querySelector('h2').textContent='프로젝트를 연결하면 채팅을 시작할 수 있습니다.';
  $('welcome').querySelector('p').textContent='채팅 기록과 에이전트 세션을 한곳에서 이어갑니다.';
  // A named chat is required for native resume; no silent topic classification.
  composer.addEventListener('submit',event=>{
    if(!$('task-name').value.trim()){
      event.preventDefault();event.stopImmediatePropagation();notice('새 채팅을 만들거나 기존 채팅을 선택하면 요청을 입력할 수 있습니다.',true);
    }
  },true);
  let snapshot={sessions:[],running:[]},inFlight=false;
  const sessionStatus=queryStatus(sessionsPanel,'세션 현황',refresh);
  async function openChat(projectName,task,chatId){
    window.settingsPage.close();
    if($('project').value!==projectName){$('project').value=projectName;await loadProject();}
    if(!projectReady||$('project').value!==projectName)throw Error('프로젝트를 불러오지 못했습니다. 프로젝트를 다시 선택해 주세요.');
    const b=base(),e=epoch,data=await api(b+'/tasks');if(!valid(b,e))return;
    const chats=data.tasks;window.chatState.bind(projectName,chats);
    const current=chats.find(chat=>chatId?chat.id===chatId:chat.task===task);
    if(!current)throw Error('연결된 채팅을 찾을 수 없습니다. 채팅 목록을 다시 확인해 주세요.');
    await switchChat(current.task);
  }
  function renderProjectLabels(){
    path.textContent=$('workspace-root').value||'프로젝트를 선택하세요.';path.title=path.textContent;
    projectName.textContent=projectLabel($('project').value)||'프로젝트를 선택하세요.';projectName.title=projectName.textContent;$('project').title=projectName.textContent;
  }
  function contextCell(usage){
    const used=usage?.used_tokens,windowSize=usage?.window_tokens;
    const valid=Number.isSafeInteger(used)&&used>=0,hasWindow=Number.isSafeInteger(windowSize)&&windowSize>0;
    const cell=el('td',valid?(hasWindow?(used/windowSize*100).toFixed(1)+'%':used.toLocaleString()+' 토큰'):'측정값 없음');
    cell.title=valid?'마지막 측정 '+used.toLocaleString()+' / '+(hasWindow?windowSize.toLocaleString():'최대 크기 미제공')+' 토큰'+
      (usage.observed_at?', '+new Date(usage.observed_at).toLocaleString():''):'CLI가 제공한 컨텍스트 기록이 없습니다.';
    return cell;
  }
  function applyMetrics(row,metrics,identity){
    if(!metrics)return;
    const current=Date.parse(row.context_usage?.observed_at),incoming=Date.parse(metrics.context_usage?.observed_at);
    if(row.session_id===identity&&current&&incoming&&incoming<current)return;
    if(row.session_id!==identity){row.execution_model=null;row.context_usage=null;}
    if(metrics.execution_model&&metrics.execution_model!==row.execution_model&&!('context_usage' in metrics))row.context_usage=null;
    row.session_id=identity;
    for(const field of ['execution_model','context_usage'])if(field in metrics)row[field]=metrics[field];
  }
  function renderUsage(){
    const rows=(snapshot.usage||[]).filter(row=>row.project===$('project').value);
    envProject.textContent=projectLabel($('project').value)||'프로젝트를 선택하세요.';
    for(const client of ['codex','claude','antigravity']){
      const agentRows=rows.filter(row=>row.client===client);
      const total=kind=>agentRows.some(r=>r[kind+'_reports']>0)?agentRows.reduce((n,r)=>n+(r[kind+'_tokens']??0),0).toLocaleString():'미수신';
      $('usage-'+client).textContent=agentRows.length?'입력 '+total('input')+' / 출력 '+total('output')+', '+agentRows.reduce((n,r)=>n+r.runs,0)+'회 실행':'수집된 토큰 정보 없음';
    }
    usageList.replaceChildren();
    const chatsByAgent=new Map();
    for(const row of rows){
      const key=JSON.stringify([row.client,row.task]);
      if(!chatsByAgent.has(key))chatsByAgent.set(key,{...row});
      else{const chat=chatsByAgent.get(key);for(const field of ['runs','running','input_reports','output_reports'])chat[field]+=row[field];
        for(const field of ['input_tokens','output_tokens'])if(row[field]!==null)chat[field]=(chat[field]??0)+row[field];
        if((row.last_started_at||'')>=(chat.last_started_at||'')){
          for(const field of ['last_started_at','session_id','execution_model','context_usage'])chat[field]=row[field];
        }
      }
    }
    const counts=new Map();
    const summaries=new Map([...chatsByAgent].map(([key,row])=>[key,{...row}]));
    for(const session of snapshot.sessions.filter(s=>s.project===$('project').value).sort((a,b)=>(a.metrics?.context_usage?.observed_at||'').localeCompare(b.metrics?.context_usage?.observed_at||''))){
      const key=JSON.stringify([session.client,session.task]);
      const row=summaries.get(key)||{...session,input_tokens:null,output_tokens:null,runs:0,input_reports:0,output_reports:0};
      if(row.runs&&row.session_id&&row.session_id!==session.session_id)continue;
      applyMetrics(row,session.metrics,session.session_id);summaries.set(key,row);
    }
    for(const run of snapshot.running.filter(r=>r.project===$('project').value)){
      const client=run.command.client||run.adapter,task=run.command.task||'',key=JSON.stringify([client,task]);
      const row=summaries.get(key)||{client,task,project:run.project,input_tokens:null,output_tokens:null,runs:0,input_reports:0,output_reports:0};
      row.liveState=run.cancellable?'실행 중':'종료 확인 필요';summaries.set(key,row);
      applyMetrics(row,run.metrics,run.metadata?.session_id||null);
    }
    window.updateExecutionModels?.([...summaries.values()]);
    sessionRows.replaceChildren();
    for(const row of [...summaries.values()].sort((a,b)=>Number(Boolean(b.liveState))-Number(Boolean(a.liveState))||(b.last_started_at||'').localeCompare(a.last_started_at||''))){
      const tr=el('tr'),name=el('td');name.append(button(row.client+', '+(row.task||'미분류'),()=>openChat(row.project,row.task)));tr.append(name,el('td',row.liveState||'실행 없음'),contextCell(row.context_usage));
      const known=row.input_tokens!==null&&row.output_tokens!==null;
      const complete=known&&row.input_reports===row.runs&&row.output_reports===row.runs;
      const token=el('td',known?(row.input_tokens+row.output_tokens).toLocaleString()+(complete?'':' (일부)'):'미수신');
      token.title='현재 프로젝트, 해당 AI/채팅의 저장된 누적 입력+출력';tr.append(token,el('td',row.execution_model||'모델 정보 없음'));sessionRows.append(tr);
    }
    if(!summaries.size){const empty=el('td',$('project').value?'아직 실행 기록이 없습니다.':'프로젝트를 선택하면 세션이 표시됩니다.');empty.colSpan=5;sessionRows.append(el('tr'));sessionRows.lastChild.append(empty);}
    for(const row of [...chatsByAgent.values()].sort((a,b)=>a.client.localeCompare(b.client)||(b.last_started_at||'').localeCompare(a.last_started_at||''))){
      const count=counts.get(row.client)||0;if(count>=3)continue;counts.set(row.client,count+1);
      const item=el('div',undefined,'session-usage-item');
      item.classList.toggle('selected',row.task===filter);
      item.append(button((row.task||'미분류')+', '+row.client,()=>openChat(row.project,row.task)));
      item.append(el('p','입력 '+(row.input_tokens===null?'미수신':row.input_tokens.toLocaleString())+' / 출력 '+(row.output_tokens===null?'미수신':row.output_tokens.toLocaleString())+' 토큰','usage-count'));
      item.append(el('p',row.runs+'회 실행, 입력 수신 '+row.input_reports+'/'+row.runs+', 출력 수신 '+row.output_reports+'/'+row.runs+(row.running?', 실행 중 '+row.running+'회':''),'hint'));
      item.append(el('p','마지막 실행 '+(row.last_started_at?new Date(row.last_started_at).toLocaleString():'확인 불가'),'hint'));usageList.append(item);
    }
    if(!rows.length)usageList.append(el('p','프로젝트를 선택하고 실행하면 세션별 사용량이 표시됩니다.','hint'));
    window.sessionWorkspace?.metricsChanged([...summaries.values()],snapshot.running.filter(run=>run.project===$('project').value));
  }
  window.refreshSessionView=()=>{
    void refreshEnvironment();
    renderUsage();
    renderProjectLabels();void refresh();
  };
  async function refresh(){
    if(inFlight)return;inFlight=true;
    sessionStatus('loading','세션 현황 확인 중');
    try{
      const next=await api('/session-overview');snapshot=next;window.sessionWorkspace?.overviewChanged(next.running);runningToggle.textContent='실행 중 '+next.running.length;runningToggle.title='모든 프로젝트의 실행 중 세션';$('running-menu-status').replaceChildren();
      const focused=document.activeElement.dataset.runId;list.replaceChildren();
      for(const run of next.running){
        const client=run.command.client||run.adapter,seconds=Math.max(0,Math.floor((Date.now()-Date.parse(run.started_at))/1000));
        const elapsed=Number.isFinite(seconds)?(seconds>=60?Math.floor(seconds/60)+'분 ':'')+seconds%60+'초 경과':'시작 시간 미확인';
        const item=button('',()=>openChat(run.project,run.command.task||'',run.command.chat_id),'shell-menu-item');item.dataset.runId=run.id;
        item.append(el('strong',run.command.task||'미분류'),el('span',projectLabel(run.project)+', '+(({codex:'Codex',claude:'Claude',antigravity:'Antigravity'})[client]||client)+', '+elapsed+(run.cancellable?'':', 종료 확인 필요')));list.append(item);
      }
      if(!next.running.length)list.append(el('p','실행 중인 세션이 없습니다.','hint'));
      if(focused)([...list.children].find(item=>item.dataset.runId===focused)||runningToggle).focus({preventScroll:true});
      renderProjectLabels();renderUsage();
      sessionStatus('ready','확인 '+new Date().toLocaleTimeString());
    }catch(error){runningToggle.title='실행 중 세션 조회 실패';$('running-menu-status').replaceChildren(el('span','실행 중 세션을 불러오지 못했습니다. '),button('다시 조회',refresh));sessionStatus('error','정보를 불러오지 못했습니다. 다시 시도해 주세요.');}finally{inFlight=false;}
    try{await window.runNotifications.refresh();renderNotifications();}catch{alerts.title='알림을 불러오지 못했습니다. 다시 연결되면 확인합니다.';}
  }
  function renderNotifications(){
    const state=window.runNotifications.snapshot(),focused=document.activeElement.dataset.notificationId;
    const count=state.unread+(window.clientAuth?.noticeCount()||0);alerts.setAttribute('aria-label','시스템 알림 '+count);$('notification-count').textContent=count;$('notification-count').hidden=!count;alerts.title='최근 실행 종료 알림 100개';alertBox.replaceChildren();
    for(const row of [...state.events].reverse()){const item=button('프로젝트 '+projectLabel(row.project)+', '+(row.task||'미분류')+' 채팅, '+(row.awaiting_answer?'답변 대기':statusNames[row.status]||row.status),async()=>{
      await openChat(row.project,row.task,row.chat_id);if(alertMenu.matches(':popover-open'))alertMenu.hidePopover();
    },'shell-menu-item');item.dataset.notificationId=row.run_id;alertBox.append(item);}
    if(!state.events.length)alertBox.append(el('p','저장된 종료 알림이 없습니다.'));
    if(focused)([...alertBox.children].find(item=>item.dataset.notificationId===focused)||alerts).focus({preventScroll:true});
  }
  window.refreshSystemNotifications=renderNotifications;renderNotifications();
  window.addEventListener('project-names-changed',()=>{envProject.textContent=projectLabel($('project').value)||'프로젝트를 선택하세요.';renderProjectLabels();importScope.textContent='조회 범위, '+projectLabel(importProject)+' 프로젝트';renderNotifications();void refresh();});
  window.addEventListener('online',refresh);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)void refresh();});
  $('project').addEventListener('change',()=>{void refreshEnvironment();for(const c of ['codex','claude','antigravity'])$('usage-'+c).textContent='수집된 토큰 정보 없음';});
  $('welcome-start').onclick=()=>openSection(projectTools);
  void refresh();setInterval(()=>{if(!document.hidden)void refresh();},5000);actionHint();
})();

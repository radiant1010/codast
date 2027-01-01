/* Browser-local drafts. No credentials or native conversation copies are stored. */
(()=>{
  const key='codast.chat-state.v1';
  let data={projects:{},lastProject:''},active=null,ready=false,pendingScroll=null;
  try{const saved=JSON.parse(localStorage.getItem(key)||sessionStorage.getItem(key));if(saved?.projects&&typeof saved.projects==='object')data=saved;}catch{}
  const project=name=>{
    if(!Object.hasOwn(data.projects,name)||!data.projects[name]?.chats)data.projects[name]={chats:{},selected:null};
    return data.projects[name];
  };
  const chatId=(name,task)=>Object.entries(project(name).identities||{}).find(([,title])=>title===task)?.[0];
  const id=(name,task)=>chatId(name,task)?'@'+chatId(name,task):JSON.stringify(task);
  const fingerprint=payload=>JSON.stringify(Object.fromEntries(Object.entries({material_ids:[],reasoning_effort:null,ultracode:null,...payload,...(payload.chat_id?{task:''}:{})}).sort(([a],[b])=>a.localeCompare(b))));
  function persist(){try{localStorage.setItem(key,JSON.stringify(data));sessionStorage.removeItem(key);}catch{notice('브라우저 저장이 불가능합니다. 이 탭에서만 작성 내용을 유지합니다.',true);}}
  function isMessagesHidden(){const node=$('messages');return typeof node?.clientHeight==='number'&&node.clientHeight===0;}
  function capture(){return {text:$('text').value,client:$('client').value,model:window.selectedConfiguredModel?.()||null,
    ...window.selectedReasoningSettings?.(),
    cwd:$('cwd').value,mode:$('mode').value,paths:selectedPaths(),fresh:$('fresh').checked,
    material_ids:window.materialGuard?.selected()||[],action:$('action').value,offset,scroll:$('messages').scrollTop};}
  function save(){
    if(!ready||!active)return;
    const state=capture(),chats=project(active.project).chats,slot=id(active.project,active.task);
    if(pendingScroll!==null)state.scroll=pendingScroll;
    else if(isMessagesHidden()&&typeof chats[slot]?.scroll==='number')state.scroll=chats[slot].scroll;
    chats[slot]=state;persist();
  }
  window.chatState={
    save,
    identity:chatId,
    bind(name,rows){
      save();const p=project(name);p.identities??={};
      for(const row of rows){
        if(!row.id)continue;
        const old=p.identities[row.id]||row.task,legacy=JSON.stringify(old),stable='@'+row.id;
        for(const collection of [p.chats,p.requests])if(collection&&Object.hasOwn(collection,legacy)){
          if(!Object.hasOwn(collection,stable))collection[stable]=collection[legacy];delete collection[legacy];
        }
        const pending=p.requests?.[stable];
        if(pending){try{const payload=JSON.parse(pending.fingerprint);pending.fingerprint=fingerprint({...payload,chat_id:row.id});}catch{}}
        if(p.selectedId===row.id||(!p.selectedId&&p.selected===old)){p.selected=row.task;p.selectedId=row.id;}
        if(active?.project===name&&active.task===old)active.task=row.task;
        p.identities[row.id]=row.task;
      }
      persist();
    },
    request(name,task,payload){
      const p=project(name);p.requests??={};const signature=fingerprint(payload),prior=p.requests[id(name,task)];
      if(prior){try{if(fingerprint(JSON.parse(prior.fingerprint))===signature)return prior.key;}catch{}}
      const key=crypto.randomUUID();p.requests[id(name,task)]={fingerprint:signature,key};persist();return key;
    },
    acknowledge(name,task,key){const p=project(name);if(p.requests?.[id(name,task)]?.key===key){delete p.requests[id(name,task)];persist();}},
    pause(){save();ready=false;pendingScroll=null;},
    lastProject:()=>data.lastProject,
    selected:name=>project(name).selected,
    drafts:name=>Object.keys(project(name).chats).map(key=>key.startsWith('@')?project(name).identities?.[key.slice(1)]:JSON.parse(key)).filter(task=>typeof task==='string'&&task),
    async restore(name,task,defaults){
      ready=false;active={project:name,task};
      const current=active,p=project(name),saved=p.chats[id(name,task)]||{};
      p.selected=task;p.selectedId=chatId(name,task)||null;data.lastProject=name;persist();
      const state={text:'',client:defaults.client,model:defaults.model,cwd:defaults.cwd,mode:defaults.mode,
        reasoning_effort:defaults.reasoning_effort??null,ultracode:defaults.ultracode??null,
        paths:defaults.context_paths||[],fresh:false,action:'run',offset:0,scroll:0,...saved};
      if(Object.keys(saved).length){state.reasoning_effort=saved.reasoning_effort??null;state.ultracode=saved.ultracode??null;}
      if(state.client!=='claude')state.ultracode=null;
      const agents=['codex','claude','antigravity'];
      if(!agents.includes(state.client)){state.client=agents.includes(defaults.client)?defaults.client:'codex';state.model=null;state.reasoning_effort=null;state.ultracode=null;}
      p.chats[id(name,task)]=state;persist();
      $('text').value=state.text;$('task-name').value=task||'';$('client').value=state.client;
      $('cwd').value=state.cwd;$('mode').value=state.mode;window.syncModeToggle?.();$('fresh').checked=state.fresh;$('action').value='run';
      offset=state.offset;
      window.materialGuard?.restore(name,state.material_ids||[]);
      window.loadModelChoices?.(state.model,state.reasoning_effort,state.ultracode);
      if(active!==current)return null;
      pendingScroll=state.scroll;ready=true;
      return {state,current};
    },
    finish(result){
      if(!result||active!==result.current)return;
      ready=true;
      if(isMessagesHidden()){pendingScroll=result.state.scroll;actionHint();save();return;}
      $('messages').scrollTop=result.state.scroll;pendingScroll=null;actionHint();save();
    },
    applyPendingScroll(){
      if(!ready||pendingScroll===null||isMessagesHidden())return;
      $('messages').scrollTop=pendingScroll;pendingScroll=null;
    },
    seed(name,task,state){project(name).chats[id(name,task)]={...state,text:'',offset:0,scroll:0};persist();},
    checkRename(name,oldTask,newTask){save();const p=project(name);if(oldTask!==newTask&&Object.hasOwn(p.chats,id(name,newTask)))throw Error('같은 이름의 채팅 초안이 있습니다. 다른 이름을 입력하세요.');},
    rename(name,oldTask,newTask){
      save();if(oldTask===newTask)return;const p=project(name),stable=chatId(name,oldTask);
      if(stable)p.identities[stable]=newTask;
      else for(const collection of [p.chats,p.requests])if(collection&&Object.hasOwn(collection,id(name,oldTask))){collection[id(name,newTask)]=collection[id(name,oldTask)];delete collection[id(name,oldTask)];}
      if(p.selected===oldTask)p.selected=newTask;if(active?.project===name&&active.task===oldTask)active.task=newTask;
      ready=false;persist();
    },
    sent(name,task,text,materialIds=[]){
      const draft=project(name).chats[id(name,task)];
      if(draft){if(draft.text===text){draft.text='';draft.fresh=false;}
        draft.material_ids=(draft.material_ids||[]).filter(value=>!materialIds.includes(value));}
      if(active?.project===name&&active.task===task)window.materialGuard?.consumed(materialIds);
      persist();
    }
  };
  document.addEventListener('input',save);document.addEventListener('change',save);
  window.addEventListener('pagehide',save);
})();

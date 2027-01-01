/* Per-chat choices with 2-column all-AI cascading picker; unpaid/free or unsupported models stay disabled. */
(()=>{
  const model=el('select');model.id='execution-model';model.setAttribute('aria-label','실행 모델');
  const modelLabel=el('label','모델');modelLabel.htmlFor=model.id;
  const hint=el('p',undefined,'hint');hint.id='execution-hint';hint.setAttribute('role','status');
  const cascade=el('div',undefined,'exec-cascade'),agentCol=el('div',undefined,'exec-agent-col'),modelCol=el('div',undefined,'exec-model-col'),modelHead=el('div',undefined,'exec-model-head'),modelList=el('div',undefined,'exec-model-list');
  agentCol.setAttribute('role','menu');agentCol.setAttribute('aria-label','AI 에이전트');
  modelList.setAttribute('role','menu');modelList.setAttribute('aria-label','실행 모델');
  modelCol.append(modelHead,modelList,hint);cascade.append(agentCol,modelCol);
  const nativeBox=el('div',undefined,'exec-native-hidden');
  nativeBox.append(modelLabel,model);
  $('execution-menu').append(cascade,nativeBox);
  const effort=el('select');effort.id='reasoning-effort';effort.setAttribute('aria-label','추론 강도');
  const ultra=el('input',undefined,'form-check-input');ultra.type='checkbox';ultra.id='ultracode';ultra.setAttribute('role','switch');ultra.setAttribute('aria-label','Ultracode');
  const ultraLabel=el('label',undefined,'form-check form-switch ultracode-toggle');ultraLabel.htmlFor=ultra.id;
  const ultraState=el('span','꺼짐','ultracode-state');ultraState.setAttribute('aria-hidden','true');
  ultraLabel.append(ultra,el('span','Ultracode'),ultraState);
  $('model-picker').after(effort,ultraLabel);
  const labels={none:'없음',minimal:'최소',low:'낮음',medium:'보통',high:'높음',xhigh:'매우 높음',max:'최대',ultra:'울트라'};
  const names={codex:'Codex',claude:'Claude',antigravity:'Antigravity'};
  const agyFallback={models:[{supportedReasoningEfforts:['low','medium','high','xhigh','max'].map(reasoningEffort=>({reasoningEffort}))}]};
  let modelClient='',previewClient='',ticket=0,rows=[],capabilities={},loading=false,measured=[];
  const catalogCache={},catalogFailed={},inflight={};
  const scopeKey=()=>($('project').value||'')+'|'+($('cwd').value||'.');
  const currentRow=()=>rows.find(row=>row.model===(model.value||capabilities.default_model))||(modelClient==='antigravity'?agyFallback.models[0]:null);
  const supported=()=>currentRow()?.available===false?[]:(currentRow()?.supportedReasoningEfforts||[]).map(row=>row.reasoningEffort).filter(value=>value in labels);
  const ultraSupported=()=>modelClient==='claude'&&capabilities.ultracode&&supported().includes('xhigh');
  const unpaidReason=data=>data?.plan_type==='free'?'무료 플랜 (결제 필요)':data?.plan_type==='unauthenticated'?'로그인 필요':null;

  function fetchCatalog(client){
    const key=client+':'+scopeKey();
    if(catalogCache[key])return Promise.resolve(catalogCache[key]);
    if(inflight[key])return inflight[key];
    delete catalogFailed[key];
    const scope=$('project').value?'?project='+encodeURIComponent($('project').value)+'&cwd='+encodeURIComponent($('cwd').value||'.'):'';
    const path=client==='codex'?'/clients/codex/status'+scope:client==='claude'?'/clients/claude/options':'/clients/antigravity/options';
    inflight[key]=api(path).then(data=>{
      const normalized=client==='antigravity'&&(!data?.models?.length)&&data?.plan_type!=='unauthenticated'?{...data,...agyFallback}:(data||{models:[]});
      catalogCache[key]=normalized;return normalized;
    }).catch(error=>{
      catalogFailed[key]=true;throw error;
    }).finally(()=>{delete inflight[key];});
    return inflight[key];
  }

  const agentButtons=[];
  let hoverTimer=null;
  function updateAgentBadges(){
    const activeClient=modelClient||$('client').value||'codex';
    const shown=previewClient||activeClient;
    for(const [key,btn,badge] of agentButtons){
      btn.setAttribute('aria-checked',String(key===shown));
      btn.setAttribute('data-active-client',String(key===activeClient));
      const cached=catalogCache[key+':'+scopeKey()]||(key===activeClient?capabilities:null);
      const plan=cached?.plan_type;
      if(plan==='free'){badge.textContent='무료';badge.setAttribute('data-plan','free');badge.hidden=false;}
      else if(plan==='unauthenticated'){badge.textContent='로그인';badge.setAttribute('data-plan','unauth');badge.hidden=false;}
      else if(plan){badge.textContent=plan.toUpperCase();badge.setAttribute('data-plan','paid');badge.hidden=false;}
      else badge.hidden=true;
    }
  }
  for(const [key,title] of Object.entries(names)){
    const item=el('button',undefined,'exec-agent-item');item.setAttribute('type','button');item.setAttribute('role','menuitemradio');item.setAttribute('data-client',key);
    const dot=el('span','','exec-agent-dot');dot.setAttribute('data-client',key);
    const badge=el('span','','exec-agent-plan');badge.hidden=true;
    const arrow=el('span','›','exec-agent-chevron');arrow.setAttribute('aria-hidden','true');
    item.append(dot,el('span',title,'exec-agent-name'),badge,arrow);
    const showAgent=()=>{
      if(hoverTimer){clearTimeout(hoverTimer);hoverTimer=null;}
      const cacheKey=key+':'+scopeKey();
      const changed=previewClient!==key;
      previewClient=key;
      if(changed)renderCascade();
      if(!catalogCache[cacheKey]&&!inflight[cacheKey])void fetchCatalog(key).then(()=>{if(previewClient===key)renderCascade();else updateAgentBadges();}).catch(()=>{if(previewClient===key)renderCascade();});
    };
    item.addEventListener('click',showAgent);
    item.addEventListener('mouseenter',()=>{
      if(!$('model-picker').open||previewClient===key)return;
      if(hoverTimer)clearTimeout(hoverTimer);
      hoverTimer=setTimeout(()=>{hoverTimer=null;if($('model-picker').open)showAgent();},120);
    });
    item.addEventListener('mouseleave',()=>{if(hoverTimer){clearTimeout(hoverTimer);hoverTimer=null;}});
    agentCol.append(item);agentButtons.push([key,item,badge]);
  }

  function applyClientAndModel(targetClient,val,data){
    const switched=$('client').value!==targetClient||modelClient!==targetClient;
    if(switched){
      $('client').value=targetClient;modelClient=targetClient;ticket++;
      capabilities=data||{};rows=data?.models||[];loading=false;
      populateNativeSelect(val);
    }else{
      model.value=val;
    }
    const ultracode=targetClient==='claude'&&ultra.checked&&ultraSupported();
    renderEffort(supported().includes(effort.value)?effort.value:null,ultracode);
    $('model-picker').open=false;$('execution-summary').focus();window.chatState.save();
  }

  function defaultLabelFor(client,data,isLoading){
    const recent=!$('fresh').checked&&measured.find(row=>row.project===$('project').value&&row.task===$('task-name').value&&row.client===client)?.execution_model;
    return isLoading?'모델 확인 중':data?.default_model?data.default_model+' (기본)':recent?recent+' (최근 실행)':client==='antigravity'?'CLI 기본 모델':'모델 확인 필요';
  }

  function hintTextFor(client,data,selectedValue,isLoading){
    const reason=unpaidReason(data);
    if(reason)return (names[client]||client)+' 계정이 '+reason+' 상태입니다. 결제 또는 로그인 후 모델을 선택할 수 있습니다.';
    if(client==='antigravity')return (data?.models?.length>1?'Antigravity CLI에서 확인된 '+data.models.length+'개 모델입니다. ':'')+'Antigravity CLI 모델과 추론 강도를 선택할 수 있습니다.';
    const recent=!$('fresh').checked&&measured.find(row=>row.project===$('project').value&&row.task===$('task-name').value&&row.client===client)?.execution_model;
    const modelHint=selectedValue?'':data?.default_model?'기본 설정의 모델입니다. 이어진 대화는 기존 세션의 모델을 따를 수 있습니다. '
      :recent?'이 대화에서 마지막으로 확인된 모델입니다. 다음 실행의 모델은 설정에 따라 달라질 수 있습니다. '
      :isLoading?'모델명을 확인하고 있습니다. ':'기본 모델을 확인하지 못했습니다. 목록에서 모델을 선택하면 사용할 모델을 지정할 수 있습니다. ';
    return modelHint+(client==='claude'
      ?'Claude Code '+(data?.version||'버전 확인 중')+'. 모델은 계정과 연결 환경에 따라 제공됩니다. '+(!data?.ultracode?'Ultracode 켜기는 2.1.284 이상에서 지원합니다.':'Ultracode는 추론 강도와 별도 설정이며 기본은 꺼짐입니다.')
      :'모델을 선택하면 지원하는 추론 강도가 표시됩니다.');
  }

  function populateNativeSelect(selected){
    model.replaceChildren(new Option('모델 확인 중',''));
    for(const row of rows)if(row.model){
      const reason=row.unavailableReason||(row.minimumVersion?row.minimumVersion+' 이상 필요':'사용 불가');
      const option=new Option((row.displayName||row.model)+(row.available===false?' ('+reason+')':''),row.model);
      option.disabled=row.available===false;model.add(option);
    }
    if(selected&&!Array.from(model.options).some(option=>option.value===selected))model.add(new Option(selected+' (저장됨, 지원 미확인)',selected));
    model.value=selected||'';
    model.disabled=false;
  }

  function renderCascade(){
    const activeClient=modelClient||$('client').value||'codex';
    const shown=previewClient||activeClient;
    updateAgentBadges();
    const isSame=shown===activeClient;
    const cacheKey=shown+':'+scopeKey();
    const failed=!isSame&&Boolean(catalogFailed[cacheKey])&&!catalogCache[cacheKey];
    const data=isSame?capabilities:(catalogCache[cacheKey]||(failed&&shown==='antigravity'?agyFallback:null));
    const isFetching=isSame?loading:Boolean(inflight[cacheKey]);
    modelHead.textContent=(names[shown]||shown)+' 모델'+(data?.models?.length?' ('+data.models.filter(r=>r.model).length+')':'');
    const items=[];
    if(!data&&failed){
      items.push(el('p','연결된 모델 정보를 확인하지 못했습니다','exec-model-empty'));
    }else if((isFetching&&!(data?.models?.length))||(!data&&!isSame)){
      items.push(el('p','모델 목록을 불러오는 중…','exec-model-empty'));
    }else{
      const planBlocked=unpaidReason(data);
      const defaultRow=el('button',undefined,'exec-model-item');defaultRow.setAttribute('type','button');defaultRow.setAttribute('role','menuitemradio');
      const defDisabled=Boolean(planBlocked||isFetching);
      const defSelected=isSame&&!model.value;
      defaultRow.disabled=defDisabled;defaultRow.setAttribute('aria-checked',String(defSelected));
      defaultRow.append(el('span',defaultLabelFor(shown,data,isFetching),'exec-model-label'));
      if(planBlocked)defaultRow.append(el('span',planBlocked,'exec-model-tag'));
      else defaultRow.append(el('span',defSelected?'✓':'','exec-model-check'));
      defaultRow.addEventListener('click',()=>{if(!defaultRow.disabled)applyClientAndModel(shown,'',data);});
      items.push(defaultRow);
      for(const row of (data?.models||[]))if(row.model){
        const btn=el('button',undefined,'exec-model-item');btn.setAttribute('type','button');btn.setAttribute('role','menuitemradio');
        const unavailable=row.available===false||Boolean(planBlocked);
        const reason=row.unavailableReason||planBlocked||(row.minimumVersion?row.minimumVersion+' 이상 필요':'사용 불가');
        const selected=isSame&&model.value===row.model;
        btn.disabled=unavailable;btn.setAttribute('aria-checked',String(selected));
        btn.append(el('span',row.displayName||row.model,'exec-model-label'));
        if(unavailable)btn.append(el('span',reason,'exec-model-tag'));
        else btn.append(el('span',selected?'✓':'','exec-model-check'));
        btn.addEventListener('click',()=>{if(!btn.disabled)applyClientAndModel(shown,row.model,data);});
        items.push(btn);
      }
    }
    modelList.replaceChildren(...items);
    if(!isSame)hint.textContent=hintTextFor(shown,data,'',isFetching);
  }

  function renderModel(skipCascade=false){
    const defaultLabel=defaultLabelFor(modelClient,capabilities,loading);
    model.options[0].textContent=defaultLabel;
    const name=model.selectedOptions[0]?.textContent||defaultLabel;
    const blocked=unpaidReason(capabilities);
    $('execution-summary').textContent=names[modelClient]+' / '+(blocked||name);
    $('execution-summary').title=blocked||model.value||defaultLabel;
    if(!$('model-picker').open){
      previewClient=modelClient;
      hint.textContent=hintTextFor(modelClient,capabilities,model.value,loading);
    }
    if(!skipCascade&&(!$('model-picker').open||previewClient===modelClient))renderCascade();
  }

  window.updateExecutionModels=values=>{measured=values;if(model.options.length)renderModel(Boolean($('model-picker').open));};
  function renderEffort(selected=null,ultracode=null){
    if(modelClient!=='claude')ultracode=null;
    const available=supported(),defaultEffort=currentRow()?.effectiveReasoningEffort;
    const knownDefault=available.includes(defaultEffort)?defaultEffort:null;
    effort.replaceChildren(new Option(loading?'추론: 확인 중':knownDefault?'추론: '+labels[knownDefault]+' (기본)':'추론: 자동 (미확인)',''));
    const grades=Object.keys(labels).filter(value=>modelClient==='codex'||!['none','minimal','ultra'].includes(value));
    for(const value of grades){
      const option=new Option('추론: '+labels[value]+(!available.includes(value)?' (지원 확인 필요)':''),value);
      option.disabled=!available.includes(value);effort.add(option);
    }
    if(selected&&!grades.includes(selected)){
      const option=new Option('추론: '+(labels[selected]||selected)+' (지원 확인 필요)',selected);option.disabled=true;effort.add(option);
    }
    effort.value=selected||'';effort.disabled=loading;
    effort.title=selected?(labels[selected]||selected)+' ('+selected+')':knownDefault?'기본 설정: '+labels[knownDefault]+' ('+knownDefault+')'
      :'기본 추론 등급을 확인하지 못했습니다. 모델을 선택한 뒤 지원하는 등급을 지정할 수 있습니다.';
    ultraLabel.hidden=modelClient!=='claude';ultra.checked=ultracode===true;
    ultra.disabled=loading||(!ultraSupported()&&!ultra.checked);
    ultraState.textContent=ultra.checked?'켜짐':'꺼짐';
    ultraLabel.title=ultraSupported()?'추론 강도와 별도로 설정합니다. 기본은 꺼짐입니다.':'Ultracode를 켜려면 Claude Code 2.1.284 이상, 매우 높음(xhigh) 지원 모델이 필요합니다.';
    renderModel();
  }

  window.loadModelChoices=async(selected=null,reasoning=null,ultracode=null)=>{
    const client=$('client').value,request=++ticket;
    modelClient=client;previewClient=client;rows=[];capabilities={};loading=true;
    model.replaceChildren(new Option('모델 확인 중',''));
    if(selected){model.add(new Option(selected+' (저장됨, 확인 중)',selected));model.value=selected;}
    model.disabled=true;renderEffort(reasoning,ultracode);
    try{
      const key=client+':'+scopeKey();
      delete catalogCache[key];
      const data=await fetchCatalog(client);
      if(request!==ticket||client!==$('client').value)return;
      capabilities=data;rows=data.models||[];
      populateNativeSelect(selected);
    }catch(error){
      if(request===ticket){
        if(client==='antigravity'){capabilities=agyFallback;rows=agyFallback.models;populateNativeSelect(selected);}
        else notice('모델 목록 조회 실패: '+error.message,true);
      }
    }finally{if(request===ticket){loading=false;model.disabled=false;renderEffort(reasoning,ultracode);}}
  };

  const matchesRoute=()=>{
    const explicit=$('text').value.trim().match(/^\/(codex|claude|antigravity|agy)(?:\s|$)/)?.[1];
    return (!explicit||(explicit==='agy'?'antigravity':explicit)===modelClient)&&modelClient===$('client').value;
  };
  window.selectedConfiguredModel=()=>modelClient===$('client').value?model.value||null:null;
  window.selectedExecutionModel=()=>matchesRoute()?model.value||null:null;
  window.selectedReasoningSettings=(execution=false)=>({
    reasoning_effort:(!execution||matchesRoute())?effort.value||null:null,
    ultracode:modelClient==='claude'&&(!execution||matchesRoute())?ultra.checked:null
  });
  window.validateExecutionSettings=()=>{
    if(!matchesRoute())return;
    const blocked=unpaidReason(capabilities);
    if(blocked)throw Error((names[modelClient]||modelClient)+' 계정은 '+blocked+' 상태라 실행할 수 없습니다.');
    if(currentRow()?.available===false)throw Error(currentRow().unavailableReason||('선택한 모델을 사용하려면 Claude Code '+currentRow().minimumVersion+' 이상이 필요합니다.'));
    if(effort.value&&(loading||!supported().includes(effort.value)))throw Error('선택한 추론 등급의 지원 여부를 확인할 수 없습니다. 모델을 다시 선택하거나 추론을 자동으로 설정해야 합니다.');
    if(ultra.checked&&(loading||!ultraSupported()))throw Error('Ultracode를 켜려면 Claude Code 2.1.284 이상과 지원 모델이 필요합니다. 토글을 끄면 실행할 수 있습니다.');
  };

  $('client').addEventListener('change',()=>act(()=>window.loadModelChoices()));
  $('cwd').addEventListener('change',()=>act(()=>window.loadModelChoices(model.value,effort.value,ultra.checked)));
  $('fresh').addEventListener('change',()=>{if(model.options.length)renderModel();});
  model.addEventListener('change',()=>{
    const ultracode=ultra.checked&&ultraSupported();
    renderEffort(supported().includes(effort.value)?effort.value:null,ultracode);
    $('model-picker').open=false;$('execution-summary').focus();window.chatState.save();
  });
  $('model-picker').addEventListener('toggle',()=>{
    if(!$('model-picker').open){if(hoverTimer){clearTimeout(hoverTimer);hoverTimer=null;}return;}
    previewClient=modelClient||$('client').value||'codex';
    renderCascade();
    for(const key of Object.keys(names)){
      if(!catalogCache[key+':'+scopeKey()])void fetchCatalog(key).then(()=>{if($('model-picker').open){if(previewClient===key)renderCascade();else updateAgentBadges();}}).catch(()=>{if($('model-picker').open&&previewClient===key)renderCascade();});
    }
  });
  ultra.addEventListener('change',()=>renderEffort(effort.value,ultra.checked));
  effort.addEventListener('change',()=>renderEffort(effort.value,ultra.checked));
  document.addEventListener('click',event=>{if(!$('model-picker').contains(event.target))$('model-picker').open=false;});
  $('model-picker').addEventListener('keydown',event=>{if(event.key==='Escape'){$('model-picker').open=false;$('execution-summary').focus();}});
})();

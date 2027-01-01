/* Settings navigation preserves the live workspace; Plugins, Tools, and Documents render as full-page hubs. */
(()=>{
  const pages=new Map(),hubPanels=new Map(),shell=el('section',undefined,'settings-page');shell.id='settings-page';shell.hidden=true;
  const back=button('← 작업실',()=>window.settingsPage.close(),'settings-back');
  const layout=el('div',undefined,'settings-layout'),nav=el('nav'),content=el('main'),heading=el('h1');
  nav.setAttribute('aria-label','설정 메뉴');content.append(heading);layout.append(nav,content);shell.append(layout);$('workspace').append(shell);
  const context=el('p',undefined,'settings-context');nav.append(back,context);

  const pluginsHub=el('main',undefined,'hub-page plugins-hub-page');pluginsHub.id='plugins-hub-page';pluginsHub.hidden=true;
  const pluginsHeader=el('header',undefined,'hub-page-header');
  const pluginsTitleWrap=el('div',undefined,'hub-page-title');
  const pluginsTitle=el('h1','통합 플러그인 및 기본 도구');
  const pluginsScope=el('span','프로젝트 선택 전','hub-scope-pill');
  pluginsTitleWrap.append(pluginsTitle,pluginsScope);
  const pluginsSwitch=el('div',undefined,'hub-segmented-tabs');pluginsSwitch.setAttribute('role','tablist');pluginsSwitch.setAttribute('aria-label','플러그인 허브 보기');
  const tabPlugins=button('설치된 플러그인',()=>{location.hash='#plugins';},'hub-seg-btn');tabPlugins.id='hub-tab-plugins';tabPlugins.setAttribute('role','tab');
  const tabTools=button('기본 도구',()=>{location.hash='#plugins/tools';},'hub-seg-btn');tabTools.id='hub-tab-tools';tabTools.setAttribute('role','tab');
  pluginsSwitch.append(tabPlugins,tabTools);
  pluginsHeader.append(pluginsTitleWrap,pluginsSwitch);
  const pluginsBody=el('div',undefined,'hub-page-body');
  pluginsHub.append(pluginsHeader,pluginsBody);
  $('workspace').append(pluginsHub);

  const docsPage=el('main',undefined,'hub-page documents-hub-page');docsPage.id='documents-page';docsPage.hidden=true;
  const docsHeader=el('header',undefined,'hub-page-header');
  const docsTitleWrap=el('div',undefined,'hub-page-title');
  const docsScope=el('span','프로젝트 선택 전','hub-scope-pill');
  docsTitleWrap.append(el('h1','산출물 문서함'),docsScope);
  docsHeader.append(docsTitleWrap);
  const docsBody=el('div',undefined,'hub-page-body');
  docsPage.append(docsHeader,docsBody);
  $('workspace').append(docsPage);

  function updateContext(){
    const label=$('project').value?projectLabel($('project').value):'프로젝트 선택 전';
    context.textContent=$('project').value?'프로젝트, '+label:label;
    pluginsScope.textContent=label;
    docsScope.textContent=label;
  }

  let workspaceScroll=0,last='execution',wasOpen=false,statusHome=null,returnHash='';
  function matchRoute(hash){
    if(hash==='#plugins'||hash==='#settings/plugins')return {kind:'hub',key:'plugins'};
    if(hash==='#plugins/tools'||hash==='#settings/tools')return {kind:'hub',key:'tools'};
    if(hash==='#documents'||hash==='#settings/documents')return {kind:'docs',key:'documents'};
    if(hash==='#settings')return {kind:'redirect',to:'#settings/'+last};
    const m=hash.match(/^#settings\/([a-z-]+)$/);
    if(m&&pages.has(m[1]))return {kind:'settings',key:m[1]};
    return null;
  }
  function render(){
    const route=matchRoute(location.hash);
    if(route?.kind==='redirect'){location.replace(route.to);return;}
    pluginsHub.hidden=route?.kind!=='hub';
    docsPage.hidden=route?.kind!=='docs';
    if(!route||route.kind!=='settings'){
      if(wasOpen){
        shell.hidden=true;
        statusHome?.parent.insertBefore($('status'),statusHome.next);
        if(!location.hash||location.hash.startsWith('#chat/'))$('console').hidden=false;
        $('messages').scrollTop=workspaceScroll;back.blur();
        if(!route)($('open-settings').getClientRects().length?$('open-settings'):$('toggle-sidebar')).focus();
        wasOpen=false;
      }
      if(route?.kind==='hub'){
        updateContext();
        const active=route.key;
        tabPlugins.setAttribute('aria-selected',String(active==='plugins'));
        tabTools.setAttribute('aria-selected',String(active==='tools'));
        for(const key of ['plugins','tools']){
          const node=hubPanels.get(key);
          if(node)node.hidden=key!==active;
        }
        hubPanels.get(active)?.dispatchEvent(new Event('settings-open'));
      }else if(route?.kind==='docs'){
        updateContext();
        const node=hubPanels.get('documents');
        if(node){node.hidden=false;node.dispatchEvent(new Event('settings-open'));}
      }
      return;
    }
    const selected=pages.get(route.key);
    if(!wasOpen){window.chatState.save();workspaceScroll=$('messages').scrollTop;statusHome={parent:$('status').parentNode,next:$('status').nextSibling};shell.append($('status'));}
    wasOpen=true;last=route.key;shell.hidden=false;
    $('console').hidden=true;if($('session-dashboard-page'))$('session-dashboard-page').hidden=true;
    updateContext();heading.textContent=selected.label;heading.tabIndex=-1;
    for(const [key,page] of pages){page.node.hidden=key!==last;page.link.setAttribute('aria-current',key===last?'page':'false');}
    if(selected.node.tagName==='DETAILS')selected.node.open=true;
    if(last==='history'&&$('project').value)void act(()=>history());
    content.scrollTop=0;heading.focus();selected.node.dispatchEvent(new Event('settings-open'));
  }
  window.settingsPage={
    register(key,label,node){
      if(key==='plugins'||key==='tools'){
        node.classList.add('hub-panel-content');node.hidden=true;pluginsBody.append(node);hubPanels.set(key,node);return;
      }
      if(key==='documents'){
        node.classList.add('hub-panel-content');node.hidden=true;docsBody.append(node);hubPanels.set(key,node);return;
      }
      const link=el('a',label);link.href='#settings/'+key;nav.insertBefore(link,nav.querySelector('.workspace-menu'));node.classList.add('settings-content');node.hidden=true;content.append(node);pages.set(key,{label,node,link});
    },
    open(key=last){
      if(key==='plugins'){location.hash='#plugins';window.sessionWorkspace?.renderPath();return;}
      if(key==='tools'){location.hash='#plugins/tools';window.sessionWorkspace?.renderPath();return;}
      if(key==='documents'){location.hash='#documents';window.sessionWorkspace?.renderPath();return;}
      if(!location.hash.startsWith('#settings'))returnHash=location.hash;
      const hash='#settings/'+key;if(location.hash===hash)render();else location.hash=hash;window.sessionWorkspace?.renderPath();
    },
    close(){if(wasOpen){location.hash=returnHash&&!returnHash.startsWith('#settings')?returnHash:'';}},
  };
  const errors=el('section'),errorList=el('div');errors.id='request-errors';
  errors.append(el('p','이 화면을 연 뒤 발생한 최근 요청 오류 20건입니다. 새로고침하면 지워집니다. 에이전트 실행 오류는 해당 채팅의 실행 과정에 저장됩니다.','hint'),errorList);
  function renderErrors(){
    errorList.replaceChildren();
    if(!requestErrors.length)errorList.append(el('p','기록된 요청 오류가 없습니다.','hint'));
    for(const entry of requestErrors){
      const detail=el('details');detail.append(el('summary',entry.time+', '+entry.message),el('pre',entry.method+' /api'+entry.path+'\n상태: '+(entry.status||'연결 실패')+'\n\n'+(entry.raw||'(빈 응답)'),'error-detail'));errorList.append(detail);
    }
  }
  window.addEventListener('request-error',renderErrors);
  window.addEventListener('hashchange',render);
  window.addEventListener('project-names-changed',updateContext);
  $('project').addEventListener('change',updateContext);
  window.addEventListener('load',()=>{window.settingsPage.register('errors','오류 상세 로그',errors);renderErrors();render();});
})();

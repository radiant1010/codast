/* Settings navigation preserves the live workspace and its running streams. */
(()=>{
  const pages=new Map(),shell=el('section',undefined,'settings-page');shell.id='settings-page';shell.hidden=true;
  const back=button('← 작업실',()=>window.settingsPage.close(),'settings-back');
  const layout=el('div',undefined,'settings-layout'),nav=el('nav'),content=el('main'),heading=el('h1');
  nav.setAttribute('aria-label','설정 메뉴');content.append(heading);layout.append(nav,content);shell.append(layout);$('workspace').append(shell);
  const context=el('p',undefined,'settings-context');nav.append(back,context);
  let workspaceScroll=0,last='execution',wasOpen=false,statusHome=null,returnHash='';
  function render(){
    if(location.hash==='#settings'){location.replace('#settings/'+last);return;}
    const match=location.hash.match(/^#settings\/([a-z-]+)$/),selected=match&&pages.get(match[1]);
    if(!selected){
      if(wasOpen){shell.hidden=true;
        statusHome?.parent.insertBefore($('status'),statusHome.next);
        if(!location.hash||location.hash.startsWith('#chat/'))$('console').hidden=false;
        $('messages').scrollTop=workspaceScroll;back.blur();($('open-settings').getClientRects().length?$('open-settings'):$('toggle-sidebar')).focus();wasOpen=false;}
      return;
    }
    if(!wasOpen){window.chatState.save();workspaceScroll=$('messages').scrollTop;statusHome={parent:$('status').parentNode,next:$('status').nextSibling};shell.append($('status'));}
    wasOpen=true;last=match[1];shell.hidden=false;
    $('console').hidden=true;if($('session-dashboard-page'))$('session-dashboard-page').hidden=true;
    context.textContent=$('project').value?'프로젝트, '+projectLabel($('project').value):'프로젝트 선택 전';heading.textContent=selected.label;heading.tabIndex=-1;
    for(const [key,page] of pages){page.node.hidden=key!==last;page.link.setAttribute('aria-current',key===last?'page':'false');}
    if(selected.node.tagName==='DETAILS')selected.node.open=true;
    if(last==='history'&&$('project').value)void act(()=>history());
    content.scrollTop=0;heading.focus();selected.node.dispatchEvent(new Event('settings-open'));
  }
  window.settingsPage={
    register(key,label,node){const link=el('a',label);link.href='#settings/'+key;nav.insertBefore(link,nav.querySelector('.workspace-menu'));node.classList.add('settings-content');node.hidden=true;content.append(node);pages.set(key,{label,node,link});},
    open(key=last){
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
  window.addEventListener('project-names-changed',()=>{context.textContent=$('project').value?'프로젝트, '+projectLabel($('project').value):'프로젝트 선택 전';});
  window.addEventListener('load',()=>{window.settingsPage.register('errors','오류 상세 로그',errors);renderErrors();render();});
})();

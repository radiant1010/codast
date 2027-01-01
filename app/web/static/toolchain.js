/* Shows what the user installed and how to connect it; nothing here installs a tool or starts a login. */
(()=>{
  const panel=el('section');panel.id='toolchain-panel';
  const status=el('p','','hint');status.id='tool-status';status.setAttribute('role','status');
  const accounts=el('div',undefined,'tool-accounts');
  const list=el('div',undefined,'tool-list');list.id='tool-list';
  const help=el('section',undefined,'tool-help');help.id='tool-help';help.hidden=true;help.tabIndex=-1;help.setAttribute('aria-label','선택한 도구의 연결 안내');
  let busy=false;
  const labels={installed:'설치됨',disabled:'설치됨, 꺼짐',partial:'일부 설치됨',missing:'설치 필요',unknown:'설치 미확인'};
  const names={codex:'Codex',claude:'Claude'};
  const refresh=button('상태 새로고침',()=>load());refresh.id='tool-refresh';
  const toolbar=el('div',undefined,'tool-toolbar');toolbar.append(refresh);
  function showHelp(item,client,origin){
    const value=item.clients[client];
    const link=el('a','공식 안내 보기');link.href=item.url;link.target='_blank';link.rel='noopener noreferrer';
    help.replaceChildren(el('h2',item.name+' / '+names[client]),el('p',value.guide),
      el('p','이 화면은 연결 절차만 안내하며 로그인이나 설치를 시작하지 않습니다. 해당 도구에서 연결과 인증을 마친 뒤 상태 새로고침으로 설치 상태를 확인할 수 있습니다. 실제 도구 실행은 해당 도구에서 별도로 확인합니다.','hint'),
      link,button('안내 닫기',()=>{help.hidden=true;origin.focus();}));
    help.hidden=false;help.focus();
  }
  function render(data){
    accounts.replaceChildren();list.replaceChildren();
    for(const [client,value] of Object.entries(data.clients)){
      const label=value.state!=='installed'?'CLI 연결 필요':value.auth==='ready'?'CLI 인증 확인':value.auth==='check_required'?'로그인 필요':'CLI 인증 미확인';
      const accountCard=el('div',undefined,'tool-account');
      accountCard.setAttribute('data-auth',value.state!=='installed'?'missing':value.auth||'unknown');
      accountCard.append(el('strong',names[client]+' CLI'),el('span',names[client]+': '+label,'tool-account-state'));
      accounts.append(accountCard);
    }
    for(const item of data.tools){
      const card=el('article',undefined,'tool-card');card.id='tool-card-'+item.id;
      card.append(el('h2',item.name),el('p',item.description,'hint'));
      const clients=el('div',undefined,'tool-clients');
      for(const [client,value] of Object.entries(item.clients)){
        const row=el('div',undefined,'tool-client'),detail=el('div');
        const stateBadge=el('span',labels[value.state]||'확인 필요','tool-state');
        stateBadge.setAttribute('data-state',value.state||'unknown');
        detail.append(el('strong',names[client]),stateBadge);
        if(value.versions?.length)detail.append(el('span','버전 '+[...new Set(value.versions)].join(', '),'tool-version'));
        if(value.connection==='not_verified')detail.append(el('span','서비스 인증 미확인','tool-version tool-warn'));
        const guide=button('연결 안내',()=>showHelp(item,client,guide));guide.id='tool-guide-'+item.id+'-'+client;guide.setAttribute('aria-label',item.name+' '+names[client]+' 연결 안내');
        row.append(detail,guide);clients.append(row);
      }
      card.append(clients);list.append(card);
    }
  }
  async function load(){
    if(busy)return;busy=true;panel.setAttribute('aria-busy','true');refresh.disabled=true;
    status.textContent='양쪽 CLI의 설치 상태를 확인하고 있습니다.';
    try{
      render(await api('/toolchain'));
      status.textContent='설치 상태를 확인했습니다. 실제 작업 실행은 별도 확인이 필요합니다.';
    }catch(error){status.textContent=error.message+' 상태 새로고침으로 다시 확인할 수 있습니다.';}
    finally{busy=false;panel.setAttribute('aria-busy','false');refresh.disabled=false;}
  }
  panel.append(el('p','CODAST는 도구를 자동으로 설치하거나 연결하지 않습니다. 필요한 도구만 골라 사용하는 CLI의 연결 안내에 따라 직접 준비하세요.','hint'),
    accounts,toolbar,status,help,list,
    el('p','서비스 로그인과 실제 실행 여부는 설치 상태와 별도로 확인합니다. 프로젝트별로 적용된 플러그인은 플러그인 화면에 표시됩니다.','hint'));
  panel.addEventListener('settings-open',()=>load());
  window.settingsPage.register('tools','기본 도구',panel);
})();

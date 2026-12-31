/* Original attachments and protected text have separate delivery semantics. */
(()=>{
  const levels={strong:'강력',medium:'중간',low:'낮음',allow:'보호하지 않음 (키도 그대로 전송)'},
    kinds={secret:'비밀 키와 비밀번호',private_key:'인증용 개인 키',identity:'주민번호 등 식별정보',name:'이름',phone:'전화번호',email:'이메일',user_id:'사용자 ID'},
    actions={raw:'그대로 보냄',masked:'일부 가림',redacted:'전체 가림',blocked:'전송 차단',pseudonymized:'가상 값으로 변경'},
    privacyModes={replace:'완전 변경',partial:'일부 마스킹 (홍*동, 010-****-5678)',raw:'원본 그대로'};
  const privacyValue=prefs=>prefs.privacy_mode||(prefs.level==='medium'?'partial':['low','allow'].includes(prefs.level)?'raw':'replace');
  let project='',selected=new Set(),rows=[],options=null,generation=0,contextVersion=0,uploading=false;
  const page=el('section'),intro=el('p','텍스트 변환으로 첨부한 파일과 직접 입력해 보내는 글에 개인정보와 비밀 키 보호 설정을 적용합니다. 글에서 찾으면 보내기 전에 멈추고 확인합니다. 원본 파일, 이전 대화, 작업 규칙과 에이전트가 직접 읽는 파일은 적용 대상이 아니며, 설정을 바꿔도 이미 보낸 정보는 회수되지 않습니다.','hint');
  const badge=el('span',undefined,'hint'),toolbar=el('div',undefined,'attachment-toolbar'),chips=el('div',undefined,'attachment-chips');chips.id='attachment-chips';
  const icon=iconButton,labelled=(kind,label,fn)=>{const node=icon(kind,label,fn);node.classList.replace('action-icon','button-with-icon');node.append(label);return node;};
  $('text').before(chips);$('composer-toolbar').prepend(toolbar);
  const form=el('form',undefined,'modal-form'),levelLabel=el('label','비밀 키와 비밀번호'),level=el('select');level.id='guard-level';levelLabel.htmlFor=level.id;
  for(const [value,label] of Object.entries({strong:'가리기 (개인키 첨부 차단)',allow:'원본 그대로 전송'})){const opt=el('option',label);opt.value=value;level.append(opt);}
  const privacyLabel=el('label','개인정보 처리 방식'),privacy=el('select'),privacyHint=el('p',undefined,'hint');privacy.id='guard-privacy-mode';privacyLabel.htmlFor=privacy.id;
  for(const [value,label] of Object.entries(privacyModes)){const opt=el('option',label);opt.value=value;privacy.append(opt);}
  const warning=el('p',undefined,'hint'),fields=el('div',undefined,'modal-form');
  function fieldRow(value='',kind='name'){
    const row=el('div',undefined,'field-action-row'),input=el('input',undefined,'form-control'),select=el('select');input.value=value;input.maxLength=60;input.placeholder='예: 담당자명';input.setAttribute('aria-label','보호할 열 또는 항목 이름');
    for(const [key,label] of Object.entries(kinds))if(key!=='private_key'){const option=el('option',label);option.value=key;select.append(option);}select.value=kind;select.setAttribute('aria-label','정보 유형');
    row.append(input,select,icon('trash','보호할 항목 삭제',()=>row.remove()));fields.append(row);
  }
  const termsLabel=el('label','추가 보호 단어'),terms=el('textarea',undefined,'form-control'),termsHint=el('p','담당자명이나 고객사명처럼 본문 어디에 있든 가릴 단어를 한 줄에 하나씩, 최대 100개까지 입력합니다. 이름과 같은 방식으로 처리하며 개인정보 처리 방식이 원본 그대로이면 가리지 않습니다. 입력한 단어 목록은 이 컴퓨터의 보호 설정에 그대로 저장됩니다.','hint');
  terms.id='guard-custom-terms';terms.rows=4;termsLabel.htmlFor=terms.id;termsHint.id='guard-custom-terms-hint';terms.setAttribute('aria-describedby',termsHint.id);
  function customTerms(){
    const words=Array.from(new Set(terms.value.split('\n').map(word=>word.trim().replace(/\s+/g,' ')).filter(Boolean)));
    if(words.length>100)throw Error('추가 보호 단어는 100개까지 입력할 수 있습니다.');
    if(words.some(word=>Array.from(word).length>60))throw Error('추가 보호 단어는 한 줄에 60자까지 입력할 수 있습니다.');
    return words;
  }
  const save=icon('save','파일 보호 설정 저장',()=>form.requestSubmit());
  const saveStatus=el('p',undefined,'hint');saveStatus.id='guard-save-status';saveStatus.setAttribute('role','status');
  const excel=el('details'),excelBody=el('div',undefined,'modal-form'),sheetRows=el('div',undefined,'modal-form');sheetRows.id='guard-excel-sheets';let sheetSerial=0;
  function columnName(value){let label='';while(value){value--;label=String.fromCharCode(65+value%26)+label;value=Math.floor(value/26);}return label;}
  function sheetRow(value={sheet:1,columns:[]}){
    const row=el('div',undefined,'modal-form'),number=el('input',undefined,'form-control'),columns=el('input',undefined,'form-control');
    number.type='number';number.min='1';number.max='1000';number.required=true;number.value=value.sheet;number.dataset.sheet='';
    columns.value=(value.columns||[]).map(columnName).join(', ');columns.placeholder='예: A, C, D (비우면 모든 열)';columns.maxLength=5000;columns.dataset.columns='';
    const serial=++sheetSerial;
    for(const [input,title,key] of [[number,'시트 번호','sheet'],[columns,'보낼 열','columns']]){
      input.id='guard-excel-'+key+'-'+serial;
      const field=el('div',undefined,'form-field'),label=el('label',title);label.htmlFor=input.id;field.append(label);
      if(key==='sheet'){const line=el('div',undefined,'field-action-row');line.append(input,icon('trash','엑셀 시트 선택 삭제',()=>row.remove()));field.append(line);}else field.append(input);
      row.append(field);
    }
    sheetRows.append(row);
  }
  function excelSelection(){
    const seen=new Set();return Array.from(sheetRows.children).map(row=>{
      const sheet=Number(row.querySelector('[data-sheet]').value),text=row.querySelector('[data-columns]').value.trim();
      if(!Number.isInteger(sheet)||sheet<1||sheet>1000||seen.has(sheet))throw Error('시트 번호는 1부터 1000까지 중복 없이 입력하세요.');seen.add(sheet);
      const columns=text?text.split(',').map(item=>{const name=item.trim().toUpperCase();if(!/^[A-Z]{1,3}$/.test(name))throw Error('열은 A, C, D처럼 쉼표로 구분하세요. 범위 표기는 지원하지 않습니다.');const value=Array.from(name).reduce((n,c)=>n*26+c.charCodeAt(0)-64,0);if(value>1000)throw Error('열은 A부터 ALL까지 지정할 수 있습니다.');return value;}):[];
      return {sheet,columns:Array.from(new Set(columns)).sort((a,b)=>a-b)};
    });
  }
  excel.append(el('summary','엑셀에서 보낼 시트와 열 선택'),excelBody);
  excelBody.append(el('p','이 설정은 프로젝트에 첨부하는 XLSX 파일에 적용됩니다. 선택을 추가하면 지정한 시트와 열만 보내고, 선택이 없으면 숨기지 않은 모든 시트와 열을 읽습니다. 시트 번호는 숨김 시트를 포함한 파일 내 순서로 1부터 시작하지만, 숨김 시트 자체는 전송할 수 없습니다.','hint'),sheetRows,labelled('plus','엑셀 시트 선택 추가',()=>{if(sheetRows.children.length<50)sheetRow({sheet:sheetRows.children.length+1,columns:[]});}),el('p','예를 들어 시트 번호 1과 열 A, C를 지정하면 해당 셀에 선택한 개인정보 처리 방식을 적용합니다. 열 이름은 위쪽 15행 안에서 찾고 수식은 엑셀에 저장된 계산값을 사용하며, 다른 파일 형식에는 적용하지 않습니다. 설정은 저장 후 첨부하는 파일부터 적용됩니다.','hint'));
  form.append(privacyLabel,privacy,privacyHint,levelLabel,level,warning,el('p','추가로 가릴 항목은 필드 이름과 정보 유형으로 지정합니다. 예를 들어 필드 이름을 “담당자명”, 정보 유형을 “이름”으로 설정하면 같은 이름의 엑셀 열과 “담당자명: 홍길동” 형식의 본문에 적용됩니다.','hint'),fields,labelled('plus','보호할 항목 추가',()=>{if(fields.children.length<30)fieldRow();}),termsLabel,terms,termsHint,excel,save);
  const picker=el('input',undefined,'form-control');picker.type='file';picker.id='attachment-picker';picker.multiple=true;picker.accept='.txt,.md,.csv,.xlsx,.docx,.pptx,.pdf';picker.hidden=true;
  const testLabel=el('label',undefined,'check'),test=el('input',undefined,'form-check-input');test.type='checkbox';test.id='guard-test-data';testLabel.append(test,document.createTextNode('테스트용 자료로 표시 (보호 설정은 그대로 적용)'));
  const upload=icon('plus','파일 첨부',()=>{if(!project)throw Error('프로젝트를 선택하세요.');picker.click();});
  const hint=el('span','파일을 놓아 첨부','hint attachment-drop-hint');
  toolbar.append(upload,hint,picker);badge.classList.add('attachment-notice');$('composer-toolbar').after(badge);
  const notices=el('div',undefined,'hint');notices.id='attachment-notices';notices.hidden=true;notices.setAttribute('role','status');badge.after(notices);
  const list=el('div');list.id='guard-materials';const error=el('p',undefined,'error');
  const saveRow=el('div',undefined,'field-action-row');saveRow.append(save,saveStatus);form.append(testLabel,saveRow);
  page.append(intro,form);
  const dialog=el('dialog',undefined,'session-drawer'),header=el('div',undefined,'account-dialog-header');dialog.id='attachment-dialog';dialog.setAttribute('aria-label','첨부 자료');
  header.append(el('h2','첨부 자료'),icon('close','첨부 자료 닫기',()=>dialog.close()));
  dialog.append(header,el('p','텍스트, Markdown, CSV, 엑셀, 워드, PowerPoint, PDF를 파일당 최대 8 MiB까지 첨부할 수 있습니다. 원본은 경로를 전달하며 보호 설정을 적용하지 않습니다. 텍스트 변환은 질문에 따라 전체 또는 관련 부분을 전달하며, 문서 속 이미지와 스캔 페이지는 이 컴퓨터에서 글자를 읽어 가린 이미지로 연결합니다. 변경된 보호 설정을 텍스트 자료에 적용하려면 다시 첨부하세요.','hint'),list);document.body.append(dialog);
  toolbar.append(icon('file','보관된 첨부 관리',async()=>{await refresh();dialog.showModal();}));
  const historyDialog=el('dialog',undefined,'session-drawer'),historyHeader=el('div',undefined,'account-dialog-header'),historyTitle=el('h2'),historyInfo=el('p',undefined,'hint'),historyReport=el('div'),historyContent=el('pre'),historyImages=el('div');
  historyDialog.id='sent-attachment-dialog';historyDialog.setAttribute('aria-label','보낸 첨부 내용');let historyTicket=0;
  historyHeader.append(historyTitle,icon('close','보낸 첨부 닫기',()=>historyDialog.close()));
  historyDialog.append(historyHeader,historyInfo,historyReport,historyImages,historyContent);document.body.append(historyDialog);
  const viewer=el('dialog',undefined,'session-drawer'),viewerHeader=el('div',undefined,'account-dialog-header'),viewerTitle=el('h2'),viewerBody=el('div',undefined,'masked-image-scroll');
  viewer.id='masked-image-dialog';viewerTitle.id='masked-image-title';viewer.setAttribute('aria-labelledby',viewerTitle.id);viewerBody.tabIndex=0;viewerBody.setAttribute('role','group');viewerBody.setAttribute('aria-label','원본 크기 이미지, 방향키로 이동');
  viewerHeader.append(viewerTitle,icon('close','이미지 닫기',()=>viewer.close()));viewer.append(viewerHeader,viewerBody);viewer.addEventListener('close',()=>viewerBody.replaceChildren());document.body.append(viewer);
  // Typed text with personal data: nothing is sent until one of these is chosen.
  const heldDialog=el('dialog',undefined,'session-drawer'),heldTitle=el('h2','보내기 전에 확인하세요'),heldKinds=el('p'),heldHint=el('p',undefined,'hint'),heldText=el('pre'),heldActions=el('div',undefined,'field-action-row');
  heldDialog.id='sensitive-text-dialog';heldTitle.id='sensitive-text-title';heldDialog.setAttribute('aria-labelledby',heldTitle.id);
  heldDialog.append(heldTitle,heldKinds,heldHint,heldText,heldActions);document.body.append(heldDialog);
  const counted=findings=>{const counts=new Map();for(const f of findings)counts.set(f.kind,(counts.get(f.kind)||0)+f.count);return Array.from(counts,([kind,count])=>kinds[kind]+' '+count+'건').join(', ');};
  function hold(report,detail){
    return new Promise(resolve=>{
      let choice=null;const choose=value=>()=>{choice=value;heldDialog.close();};
      heldKinds.textContent=detail+' 찾은 정보: '+counted(report.findings);
      heldHint.textContent=report.blocked?'':'가려서 보내면 아래 내용이 저장되고 전달됩니다.';
      heldText.textContent=Object.values(report.text).filter(Boolean).join('\n\n');heldText.hidden=report.blocked;
      heldActions.replaceChildren(...report.blocked?[]:[button('가려서 보내기',choose('mask'),'btn-primary'),button('그대로 보내기',choose('send'))],button('고치기',choose(null)));
      heldActions.firstChild.autofocus=true;
      heldDialog.onclose=()=>resolve(choice);heldDialog.showModal();
    });
  }
  // Text recognition finds what the person may not have noticed in a picture.
  function pictured(report){
    const [hidden,shown]=[false,true].map(raw=>(report.ocr_findings||[]).filter(f=>(f.action==='raw')===raw)),total=findings=>findings.reduce((sum,f)=>sum+f.count,0);
    return [hidden.length&&'이미지에서 개인정보 '+total(hidden)+'건을 찾아 가렸습니다: '+counted(hidden)+'.',shown.length&&'이미지에서 개인정보 '+total(shown)+'건을 찾았지만 보호 설정에 따라 가리지 않았습니다: '+counted(shown)+'.',...report.notices||[]].filter(Boolean);
  }
  function gallery(report,b,ids){
    const box=el('div',undefined,'attachment-images'),failed='이미지를 불러오지 못했습니다. 자료를 다시 첨부하세요.';
    for(const asset of report.assets||[]){
      if(ids&&!ids.includes(asset.id))continue;
      const name=asset.label+' 마스킹 이미지',picture=()=>{const image=el('img');image.alt=name;image.width=asset.width;image.height=asset.height;image.loading='lazy';image.src='/api'+b+'/materials/'+encodeURIComponent(report.id)+'/assets/'+encodeURIComponent(asset.id);return image;};
      const open=button('',()=>{const image=picture();image.onerror=()=>image.replaceWith(el('p',failed));viewerTitle.textContent=name;viewerBody.replaceChildren(image);viewer.showModal();},'attachment-image'),thumbnail=picture();
      thumbnail.onerror=()=>open.replaceWith(el('p',failed,'hint'));open.setAttribute('aria-label',name+' 크게 보기');open.append(thumbnail,el('span',asset.label));box.append(open);
    }
    return box;
  }
  // The stored copy keeps the link that agents follow; a person only needs to know which picture stands here.
  const readable=text=>text.replace(/!\[([^\]]*)\]\(asset:[0-9a-f]{32}\.png\)/g,'[연결 이미지: $1]');
  historyDialog.addEventListener('close',()=>{historyTicket++;});
  async function openHistory(report,audit,b){
    const ticket=++historyTicket,owner=contextVersion;
    historyTitle.textContent=report.label;historyContent.textContent='첨부 내용을 불러오는 중…';historyImages.replaceChildren();
    historyInfo.textContent=(report.delivery?.mode==='excerpt'?'이 요청에 선택된 발췌 내용입니다. 표시한 위치는 보관된 가공본의 문자 위치입니다. ':'이 요청에 첨부한 가공본 전체입니다. ')+(audit.state==='dispatch_attempted'?'에이전트 전달을 시도한 자료입니다.':'실행 준비 시 연결한 자료이며 전달 여부는 확인되지 않았습니다.');
    historyReport.replaceChildren(reportCard(report));if(!historyDialog.open)historyDialog.showModal();
    if(report.mode==='original'){
      historyInfo.textContent=window.attachmentFiles.notice+' '+(audit.state==='dispatch_attempted'?'원본 경로 전달을 시도했습니다. 실제 읽은 범위는 실행 결과를 확인하세요.':'실행 준비에 연결한 원본이며 전달 여부는 확인되지 않았습니다.');
      historyContent.textContent='';historyReport.append(button('원본 내려받기',()=>window.attachmentFiles.download(b,report.id)));return;
    }
    try{const result=await api(b+'/materials/'+encodeURIComponent(report.id));
      if(ticket===historyTicket&&owner===contextVersion&&historyDialog.open){
        const chars=Array.from(result.content||'');
        historyContent.textContent=readable(report.delivery?.mode==='excerpt'?report.delivery.ranges.map(([start,end])=>'[문자 '+(start+1)+'-'+end+']\n'+chars.slice(start,end).join('')).join('\n\n'):result.content||'표시할 내용이 없습니다.');
        historyImages.replaceChildren(gallery(report,b,report.delivery?.assets));
      }
    }catch(e){if(ticket===historyTicket&&owner===contextVersion&&historyDialog.open)historyContent.textContent='첨부 내용을 불러오지 못했습니다. 자료가 삭제되었거나 서버에 연결할 수 없습니다. 닫은 뒤 다시 열어 주세요.';}
  }
  error.setAttribute('role','status');$('composer').append(error);
  window.settingsPage.register('materials','개인정보 보호',page);
  function url(){if(!project)throw Error('프로젝트를 선택하세요.');return '/projects/'+encodeURIComponent(project);}
  function describe(){
    privacyHint.textContent=privacy.value==='replace'?'개인정보를 [인물_01], [전화_01]처럼 종류와 번호만 보이는 가상 라벨로 바꿉니다. 같은 프로젝트에서는 파일이나 시트가 달라도 같은 원문에 같은 번호를 사용합니다.':privacy.value==='partial'?'항목별 형식을 유지해 가독성을 높이지만 생년월일, 끝자리, 도메인 등 일부 정보가 남습니다. 높은 보안이 필요하면 완전 변경을 사용하세요.':'찾은 개인정보를 가리지 않고 저장하고 전달합니다. 비밀 키와 비밀번호는 아래 설정을 따릅니다.';
    if(options&&!options.privacy_mode)privacyHint.textContent+=' 현재 저장된 설정은 이전 '+levels[options.level]+' 방식입니다. 저장하면 위에서 선택한 새 방식으로 적용합니다.';
    privacyHint.classList.toggle('error',privacy.value==='raw');
    warning.textContent=level.value==='allow'?'비밀 키와 비밀번호도 원본 그대로 저장하고 전달합니다. 개인정보는 위에서 선택한 방식으로 처리합니다.':'개인정보 처리 방식과 별도로 비밀 키와 비밀번호를 가리며, 인증용 개인 키가 포함된 첨부는 차단합니다.';
    warning.classList.toggle('error',level.value==='allow');
  }
  level.onchange=describe;privacy.onchange=describe;
  function policyLabel(prefs){return prefs.privacy_mode?'개인정보: '+privacyModes[prefs.privacy_mode]+', 키: '+(prefs.level==='allow'?'원본':'가림'):levels[prefs.level];}
  function reportCard(report){
    if(report.mode==='original'){
      const detail=el('details');detail.append(el('summary',report.label+', 원본 파일'),el('p',window.attachmentFiles.notice,'hint'),el('p',report.bytes.toLocaleString()+' bytes'+(report.test_data?', 테스트용 자료':'')+' / 원본 경로 전달, 실제 읽은 범위는 실행 결과 확인','hint'));return detail;
    }
    const detail=el('details');detail.append(el('summary',report.label+', '+policyLabel(report)+', '+(report.status==='blocked'?'차단':report.stale?'다시 첨부해 주세요':'검사 완료')));
    const located=el('details');located.append(el('summary','상세 탐지 위치 보기'),el('p','검사 규칙: '+report.rule_version,'hint'));
    if(report.test_data)detail.append(el('p','테스트용 자료','hint'));
    if(report.delivery){const d=report.delivery;detail.append(el('p',(d.mode==='excerpt'?'관련 부분 발췌':'전체 전달')+': '+d.source_chars.toLocaleString()+'자 중 '+d.sent_chars.toLocaleString()+'자 전달'+(d.mode==='excerpt'?' (안내 포함, '+Math.round(100*(1-d.sent_chars/d.source_chars))+'% 감소)':'')+'. 문자 수이며 실제 토큰 수와 다릅니다.','hint'));}
    const masked=(title,findings,suffix='')=>{
      const lines=place=>{const counts=new Map();for(const f of findings){const key=(place?f.location+': ':'')+kinds[f.kind]+' ('+actions[f.action]+')';counts.set(key,(counts.get(key)||0)+f.count);}return Array.from(counts,([key,count])=>key+' '+count+'건');};
      detail.append(el('p',title+': '+findings.reduce((sum,f)=>sum+f.count,0)+'건'+suffix),el('p',lines(false).join(', ')||'가릴 정보를 찾지 못했습니다. 자동 검사는 일부 정보를 놓칠 수 있습니다.','hint'));
      if(findings.length)located.append(el('p',title),el('pre',lines(true).join('\n')));
    };
    masked('텍스트 마스킹',report.findings);
    if(report.assets?.length||report.ocr_findings?.length)masked('이미지 OCR 마스킹',report.ocr_findings||[],', 연결한 이미지 '+(report.assets||[]).length+'개');
    if(report.notices?.length){detail.append(el('p','알림'));const list=el('ul',undefined,'attachment-report-notices');for(const text of report.notices)list.append(el('li',text));detail.append(list);}
    if(report.omissions?.length)detail.append(el('p',report.omissions.join(' / '),'hint'));
    detail.append(located);return detail;
  }
  function render(){
    badge.textContent=options?.level==='allow'&&!options.privacy_mode?'보호 꺼짐: 키도 그대로 보냅니다':options?'파일 보호: '+policyLabel(options):'파일 보호 설정을 확인해 주세요';badge.classList.toggle('error',options?.level==='allow'||options?.privacy_mode==='raw');badge.hidden=!selected.size&&options?.level!=='allow'&&options?.privacy_mode!=='raw';
    if(Array.from(selected).some(id=>rows.find(r=>r.id===id)?.mode==='original')){badge.textContent=window.attachmentFiles.notice;badge.hidden=false;badge.classList.add('error');}
    if(Array.from(selected).some(id=>!rows.find(r=>r.id===id))){badge.textContent='첨부 방식을 확인 중입니다. 확인되기 전에는 보낼 수 없습니다.';badge.hidden=false;}
    chips.replaceChildren();
    const announced=rows.filter(row=>selected.has(row.id)).flatMap(row=>pictured(row).map(text=>el('p',row.label+': '+text)));
    notices.replaceChildren(...announced);notices.hidden=!announced.length;
    for(const id of selected){const row=rows.find(r=>r.id===id),chip=el('div',undefined,'attachment-chip');
      const title=(row?.label||'첨부 자료')+' ('+window.attachmentFiles.label(row)+')',state=row?.stale?', 다시 첨부해 주세요':row?.status==='blocked'?', 차단':'';
      const show=button(title+state,()=>{dialog.showModal();const detail=document.getElementById('material-'+id);if(detail){detail.open=true;detail.scrollIntoView({block:'nearest'});}});
      show.className='attachment-title';chip.append(show,icon('close',title+' 첨부 제거',()=>{selected.delete(id);render();window.chatState.save();}));chips.append(chip);
    }
    list.replaceChildren();for(const row of rows){
      const card=el('article',undefined,'message');
      const detail=reportCard(row),preview=el('pre'),images=el('div');detail.id='material-'+row.id;
      card.append(detail,labelled('file',row.mode==='original'?'원본 내려받기':'보관된 내용 보기',async()=>{const b=url(),g=generation;if(row.mode==='original')return window.attachmentFiles.download(b,row.id);const result=await api(b+'/materials/'+row.id);if(g===generation){preview.textContent=readable(result.content||'차단되어 전달할 내용이 없습니다.');images.replaceChildren(gallery(row,b));images.scrollIntoView({block:'nearest'});}}),images,preview);
      if(!selected.has(row.id)&&row.status==='ready'&&!row.stale)card.append(button('다시 첨부',()=>{if(selected.size>=10)throw Error('자료는 최대 10개 첨부할 수 있습니다.');selected.add(row.id);render();window.chatState.save();}));
      card.append(icon('trash',row.label+' 보관 파일 삭제',async()=>{if(!window.confirm('보관 파일을 삭제하면 이전 대화와 워크플로에서도 다시 읽을 수 없습니다. 삭제할까요?'))return;const b=url(),owner=contextVersion;await api(b+'/materials/'+row.id,'DELETE');if(owner!==contextVersion)return;selected.delete(row.id);window.chatState.save();await refresh();}));list.append(card);
    }
  }

  async function refresh(){
    const b=url(),g=++generation;error.textContent='';
    try{const [prefs,result]=await Promise.all([api(b+'/guard'),api(b+'/materials')]);if(g!==generation)return;
      if(!levels[prefs.level]||!Array.isArray(result.materials))throw Error('파일 보호 설정을 불러오지 못했습니다.');
      options=prefs;rows=result.materials;test.checked=!!prefs.test_data;level.value=prefs.level==='allow'?'allow':'strong';privacy.value=privacyValue(prefs);fields.replaceChildren();for(const item of prefs.fields||[])fieldRow(item.field,item.kind);sheetRows.replaceChildren();for(const item of prefs.excel_sheets||[])sheetRow(item);terms.value=(prefs.custom_terms||[]).join('\n');describe();render();return true;
    }catch(e){if(g===generation){options=null;rows=[];render();error.textContent=e.message;}return false;}
  }
  form.onsubmit=e=>{e.preventDefault();if(save.disabled)return;void act(async()=>{const b=url(),g=generation;
    save.disabled=true;saveStatus.classList.remove('error');saveStatus.textContent='저장 중…';
    try{
    const extra=Array.from(fields.children).map(row=>({field:row.querySelector('input').value.trim(),kind:row.querySelector('select').value}));
    await api(b+'/guard','PUT',{level:level.value,privacy_mode:privacy.value,test_data:test.checked,fields:extra,custom_terms:customTerms(),excel_sheets:excelSelection()});if(g!==generation)return;
    const owner=contextVersion,loaded=await refresh();if(owner!==contextVersion)return;
    // This line stands beside the button that was pressed, so no other message repeats it.
    saveStatus.textContent=loaded?'파일 보호 설정을 저장했습니다. 다음에 첨부하는 파일과 보내는 글부터 적용됩니다.':'저장은 완료됐지만 결과를 다시 불러오지 못했습니다. 화면을 새로고침해 주세요.';
    }catch(e){if(g!==generation)throw e;saveStatus.textContent=e.message;saveStatus.classList.add('error');}finally{save.disabled=false;}
  });};
  let uploadController=null;
  const progress=el('div',undefined,'attachment-progress field-action-row'),progressText=el('span');
  progress.id='attachment-progress';progress.hidden=true;progressText.setAttribute('role','status');
  const cancelUpload=icon('close','첨부 처리 취소',()=>{uploadController?.abort();cancelUpload.disabled=true;progressText.textContent='취소 중…';});
  progress.append(progressText,cancelUpload);$('composer-toolbar').after(progress);
  async function uploadFiles(files){
    if(!files.length)return;
    if(uploading)throw Error('현재 첨부 자료를 검사 중입니다.');
    const b=url(),owner=contextVersion;
    if(files.length+selected.size>10)throw Error('자료는 최대 10개 첨부할 수 있습니다.');
    uploading=true;upload.disabled=true;error.textContent='';progress.hidden=false;let completed=0;
    try{
      const choices=await window.attachmentFiles.choose(files);if(owner!==contextVersion)return;
      for(const [index,{file,mode}] of choices.entries()){
        if(owner!==contextVersion)break;
        uploadController=new AbortController();const controller=uploadController;cancelUpload.disabled=false;
        progressText.textContent=(index+1)+' / '+files.length+' 파일 전달 및 검사 중…';
        try{
          if(file.size>8*1024*1024)throw Error('파일은 8 MiB 이하만 지원합니다.');
          const prepared=await request(b+'/material-preparations?filename='+encodeURIComponent(file.name)+'&test_data='+test.checked+'&mode='+mode,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file,signal:controller.signal});
          if(controller.signal.aborted||owner!==contextVersion){await api(b+'/material-preparations/'+prepared.token,'DELETE');break;}
          cancelUpload.disabled=true;progressText.textContent=(index+1)+' / '+files.length+' 검사 완료, 저장 중…';
          const result=await api(b+'/material-preparations/'+prepared.token+'/commit','POST');
          completed++;
          if(owner!==contextVersion)break;
          await refresh();if(owner!==contextVersion)break;
          const current=rows.find(row=>row.id===result.id);
          if(current?.status==='ready'&&!current.stale){if(selected.size>=10)throw Error('자료는 보관했지만 첨부 한도 10개에 도달했습니다. 기존 첨부를 제거하세요.');selected.add(result.id);render();window.chatState.save();error.textContent='';if(pictured(current).length)notice(pictured(current).join(' '));}
          else{error.textContent=current?.status==='blocked'?'개인키가 포함된 자료를 차단했습니다. 해당 정보를 제거한 파일로 다시 첨부하세요.':'보호 설정이 변경되었거나 검사 결과를 불러오지 못해 재첨부가 필요합니다.';break;}
        }catch(e){if(owner===contextVersion)error.textContent=controller.signal.aborted?'첨부 처리를 취소했습니다. 이미 완료한 '+completed+'개 파일은 유지합니다.':e.message;break;}
      }
    }finally{uploadController=null;uploading=false;upload.disabled=false;progress.hidden=true;}
  }
  picker.onchange=()=>{const files=Array.from(picker.files);picker.value='';void act(()=>uploadFiles(files));};
  const composer=$('composer');let dragDepth=0;
  const hasFiles=event=>Array.from(event.dataTransfer?.types||[]).includes('Files');
  composer.addEventListener('dragenter',event=>{if(!hasFiles(event))return;event.preventDefault();dragDepth++;composer.classList.add('attachment-dragover');});
  composer.addEventListener('dragover',event=>{if(!hasFiles(event))return;event.preventDefault();event.dataTransfer.dropEffect=uploading?'none':'copy';});
  composer.addEventListener('dragleave',event=>{if(!hasFiles(event))return;if(--dragDepth<=0){dragDepth=0;composer.classList.remove('attachment-dragover');}});
  composer.addEventListener('drop',event=>{if(!hasFiles(event))return;event.preventDefault();dragDepth=0;composer.classList.remove('attachment-dragover');void act(()=>uploadFiles(Array.from(event.dataTransfer.files)));});
  // Dropping outside the input must not navigate away and lose the draft.
  document.addEventListener('dragover',event=>{if(hasFiles(event))event.preventDefault();});
  document.addEventListener('drop',event=>{if(hasFiles(event))event.preventDefault();});
  window.materialGuard={hold,historyAttachments(audit,b){const attachments=el('div',undefined,'attachment-chips sent-attachments');attachments.setAttribute('aria-label','이 메시지의 첨부');
      for(const report of audit.materials||[]){const chip=el('div',undefined,'attachment-chip'),open=icon('file',report.label+' 내용 보기',()=>openHistory(report,audit,b));chip.append(open,button(report.label+' ('+window.attachmentFiles.label(report)+')',()=>openHistory(report,audit,b),'attachment-title'));attachments.append(chip);}return attachments;},
    consumed(ids){for(const id of ids)selected.delete(id);render();},selected:()=>Array.from(selected),isUploading:()=>uploading,restore(name,ids){uploadController?.abort();window.attachmentFiles.cancelChoice();contextVersion++;viewer.close();dialog.close();historyDialog.close();historyTicket++;error.textContent='';saveStatus.textContent='';project=name;selected=new Set(ids);options=null;rows=[];render();if(name)void refresh();else generation++;},
    isUnresolved:()=>Array.from(selected).some(id=>!rows.find(r=>r.id===id)),
    auditCard(audit){const card=el('details');card.append(el('summary','첨부 파일 전송 내역'+((audit.materials||[]).some(r=>r.mode==='original'||r.level==='allow')?', 원본 정보 포함':'')+', '+(audit.state==='dispatch_attempted'?'전달 시도':'실행 준비')));for(const report of audit.materials||[])card.append(reportCard(report));return card;}};
  describe();
})();

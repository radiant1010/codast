/* Real Edge UI against a real isolated CODAST server. Synthetic documents only; no AI client is started. */
const assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {spawn,execFileSync}=require('node:child_process');
const {chromium}=require('playwright');
const python=process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python';
const root=fs.mkdtempSync(path.join(os.tmpdir(),'codast-hybrid-')),shots='work/hybrid-browser';
const fixtures=`
import sys
from pathlib import Path
from tests.test_image_guard import drawn, encoded
from tests.test_office_extraction import saved, visual_book, workbook
from tests.test_pdf_materials import TABLE, pdf_bytes
from tests.test_pdf_pages import joined, scanned
from tests.test_protected_assets import docx
root = Path(sys.argv[1])
(root/'visual.xlsx').write_bytes(saved(visual_book()))
secrets = ['주민번호 900101-1234567', '전화번호 010-1234-5678', '이메일 user@example.com', 'user@example.com으로 회신', '배송 요청 안내']
(root/'pages.pdf').write_bytes(joined(pdf_bytes([TABLE]), scanned(*secrets)))
damaged = encoded(drawn(['깨진 그림']))
damaged = damaged[:100]+bytes(len(damaged)-200)+damaged[-100:]
(root/'broken.docx').write_bytes(docx(encoded(drawn(['안내'])), damaged))
(root/'formula.xlsx').write_bytes(saved(workbook([['항목', '금액'], ['합계', '=1+1']])))
`;
const reader=`
import sys
from pathlib import Path
from tests.test_image_guard import seen
if __name__ == '__main__': print('\\n'.join(seen(Path(sys.argv[1]).read_bytes())))
`;
const serve=`
import socket, sys
from pathlib import Path
import uvicorn
from app.main import create_app
listener = socket.socket(); listener.bind(('127.0.0.1', 0)); listener.listen()
print('PORT', listener.getsockname()[1], flush=True)
app = create_app(Path(sys.argv[1])/'ws')
# The signed-in plan on this computer decides whether the composer may send, so never read the real account.
for service in (app.state.codex_status, app.state.claude_status):
    service.read = lambda *args, **kwargs: {'state': 'unavailable', 'limits': [], 'models': [], 'source': 'synthetic fixture'}
uvicorn.Server(uvicorn.Config(app, log_level='error')).run(sockets=[listener])
`;
async function main(){
 let browser,server;
 try{
  fs.mkdirSync(shots,{recursive:true});
  execFileSync(python,['-c',fixtures,root],{env:{...process.env,PYTHONPATH:'.',PYTHONUTF8:'1'}});
  server=spawn(python,['-c',serve,root],{env:{...process.env,PYTHONPATH:'.',PYTHONUTF8:'1'},stdio:['ignore','pipe','inherit']});
  const port=await new Promise((resolve,reject)=>{server.on('exit',code=>reject(Error('server exited '+code)));server.stdout.on('data',data=>{const match=/PORT (\d+)/.exec(data);if(match)resolve(match[1]);});});
  const origin='http://127.0.0.1:'+port,base='/projects/sample';
  const api=async(url,method='GET',data)=>{const r=await fetch(origin+'/api'+url,{method,headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});const value=await r.json();assert.ok(r.ok,JSON.stringify(value));return value;};
  await api('/projects','POST',{name:'sample'});await api('/onboarding','PUT',{deferred:true});
  const chat=await api(base+'/tasks','POST',{task:'보호 첨부'});
  browser=await chromium.launch({channel:'msedge',headless:true});
  const page=await browser.newPage({viewport:{width:1280,height:900}}),errors=[];page.on('pageerror',error=>errors.push(error.message));page.setDefaultTimeout(10000);
  await page.goto(origin);await page.locator('#startup-loading').waitFor({state:'hidden'});await page.selectOption('#project','sample');
  const openChat=async()=>{await page.getByRole('button',{name:'보호 첨부 채팅 열기',exact:true}).click();await page.locator('#text').waitFor({state:'visible'});await page.waitForFunction(()=>projectReady&&!chatLoading);};
  await openChat();
  const box=target=>target.evaluate(node=>{const {top,bottom,left,right}=node.getBoundingClientRect();return {top,bottom,left,right};});

  // Protected words: validated, saved as settings and applied to ordinary sentences.
  await page.evaluate(()=>window.settingsPage.open('materials'));
  const terms=page.getByLabel('추가 보호 단어',{exact:true}),save=page.getByRole('button',{name:'파일 보호 설정 저장',exact:true});
  await terms.fill('가'.repeat(61));await save.click();
  await page.locator('#guard-save-status').filter({hasText:'60자'}).waitFor();
  assert.deepEqual((await api(base+'/guard')).custom_terms,[]);
  await terms.fill(' 가나다상사 \n\n김담당\n김담당');await page.selectOption('#guard-privacy-mode','replace');await save.click();
  await page.locator('#guard-save-status').filter({hasText:'저장했습니다'}).waitFor();
  assert.deepEqual((await api(base+'/guard')).custom_terms,['가나다상사','김담당']);
  assert.equal(await terms.inputValue(),'가나다상사\n김담당');
  assert.match(await page.locator('#settings-page').innerText(),/\[인물_01\]/);
  // The line beside the save button already says so; a second copy only covers the page.
  assert.equal(await page.locator('#status-toast').innerText(),'');
  for(const [name,text] of [['보호할 항목 추가','보호할 항목 추가'],['엑셀 시트 선택 추가','엑셀 시트 선택 추가']])assert.equal((await page.locator('#settings-page').getByRole('button',{name,exact:true,includeHidden:true}).textContent()).trim(),text);
  await page.locator('#settings-page summary').filter({hasText:'엑셀에서 보낼'}).click();
  // A field whose name is cut off by the header must bring that name into view when it gets the focus.
  await page.evaluate(()=>{const main=document.querySelector('.settings-layout>main');main.scrollTop+=document.getElementById('guard-level').getBoundingClientRect().top-main.getBoundingClientRect().top-20;});await page.locator('#guard-level').focus();
  const levelLabel=await box(page.locator('label[for=guard-level]')),main=await box(page.locator('.settings-layout>main'));assert.ok(levelLabel.top>=main.top,JSON.stringify([levelLabel,main]));
  await page.screenshot({path:shots+'/protected-words.png',fullPage:true});
  assert.deepEqual(await page.locator('#guard-privacy-mode option').allTextContents(),['완전 변경','일부 마스킹 (홍*동, 010-****-5678)','원본 그대로']);
  await page.selectOption('#guard-privacy-mode','partial');
  await page.locator('#settings-page').getByText('항목별 형식을 유지해 가독성을 높이지만 생년월일, 끝자리, 도메인 등 일부 정보가 남습니다. 높은 보안이 필요하면 완전 변경을 사용하세요.').waitFor();
  await page.screenshot({path:shots+'/partial-setting.png'});await page.selectOption('#guard-privacy-mode','replace');
  await page.evaluate(()=>window.settingsPage.close());
  if(!await page.locator('#text').isVisible())await openChat();

  const attach=async files=>{
   const before=await page.evaluate(()=>window.materialGuard.selected().length);
   await page.locator('#attachment-picker').setInputFiles(files);await page.locator('#attachment-mode-dialog[open]').waitFor();
   for(const select of await page.locator('#attachment-mode-dialog select').all())await select.selectOption('text');
   await page.locator('#attachment-mode-confirm').click();
   await page.waitForFunction(count=>window.materialGuard.selected().length>count&&!window.materialGuard.isUploading(),before);
   return (await api(base+'/materials')).materials[0];
  };
  const note=await attach({name:'note.txt',mimeType:'text/plain',buffer:Buffer.from('김담당 님이 가나다상사를 방문, 이메일user@example.com으로 회신')});
  assert.equal((await api(base+'/materials/'+note.id)).content,'[인물_01] 님이 [인물_02]를 방문, 이메일[이메일_01]으로 회신');
  const banner=page.locator('#attachment-notices');assert.equal(await banner.isVisible(),false);

  // Elements that a text copy cannot carry are announced, listed while attached and kept in the report.
  await attach(path.join(root,'visual.xlsx'));
  await page.locator('#status-toast').filter({hasText:'시트 2에서 이미지 1건'}).waitFor();
  assert.equal(await banner.getAttribute('role'),'status');assert.match(await banner.innerText(),/시트 2에서 이미지 1건을 감지해 패턴 B/);assert.match(await banner.innerText(),/시트 2에 차트 1건/);
  await attach(path.join(root,'formula.xlsx'));assert.match(await banner.innerText(),/수식 셀 1개에 저장된 계산값이 없습니다/);
  const toast=page.locator('#status-toast'),tabs=page.locator('.session-tabs').first();
  await toast.filter({hasText:'수식 셀'}).waitFor();assert.ok((await box(toast)).top>=(await box(tabs)).bottom,JSON.stringify([await box(toast),await box(tabs)]));
  await page.screenshot({path:shots+'/notices.png',fullPage:true});
  // A message from before a dialog would show half hidden behind it.
  await page.locator('#attachment-chips .attachment-title').nth(1).click();assert.equal(await toast.innerText(),'');
  await page.locator('#guard-materials details[open] .attachment-report-notices').filter({hasText:'시트 2에서 이미지 1건'}).waitFor();
  await page.keyboard.press('Escape');
  await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await page.evaluate(()=>notice('좁은 화면 알림'));assert.ok((await box(toast)).top>=(await box(tabs)).bottom,JSON.stringify([await box(toast),await box(tabs)]));
  await page.setViewportSize({width:1280,height:900});
  for(const button of await page.locator('#attachment-chips button[aria-label$="첨부 제거"]').all())await page.locator('#attachment-chips button[aria-label$="첨부 제거"]').first().click();
  assert.equal(await banner.isVisible(),false);

  // Pages turned into pictures: the person can look at exactly what is hidden before sending.
  const pdf=await attach(path.join(root,'pages.pdf'));assert.equal(pdf.assets.length,1);
  await page.locator('#status-toast').filter({hasText:'PDF 2페이지 중 1페이지(2쪽)를 패턴 B 마스킹 이미지로 전환했습니다.'}).waitFor();
  // Personal data that only the text recognition found is announced by kind and count, never by value.
  await page.locator('#status-toast').filter({hasText:'이미지에서 개인정보 4건을 찾아 가렸습니다'}).waitFor();
  assert.match(await banner.innerText(),/이미지에서 개인정보 4건을 찾아 가렸습니다: .*전화번호 1건/);assert.doesNotMatch(await banner.innerText(),/900101|5678|user@/);
  await page.locator('#attachment-chips .attachment-title').click();
  const card=page.locator('#guard-materials article').first(),facts=await card.locator('details').first().innerText();
  assert.match(facts,/텍스트 마스킹: 1건/);assert.match(facts,/이미지 OCR 마스킹: 4건, 연결한 이미지 1개/);assert.match(facts,/알림/);assert.match(facts,/2쪽/);
  assert.doesNotMatch(facts,/Sample|900101|5678|user@/);
  // Codes are for looking something up, so they wait behind their own heading.
  const codes=/kr-attachments|P1T1R2C1|P2I1/;assert.doesNotMatch(facts,codes);assert.match(facts,/주민번호 등 식별정보 \(가상 값으로 변경\) 1건/);
  await card.getByText('상세 탐지 위치 보기',{exact:true}).click();const located=await card.locator('details').first().innerText();for(const code of ['kr-attachments','P1T1R2C1','P2I1'])assert.ok(located.includes(code),code);
  await card.getByText('상세 탐지 위치 보기',{exact:true}).click();
  const view=card.getByRole('button',{name:'보관된 내용 보기',exact:true});assert.equal((await view.innerText()).trim(),'보관된 내용 보기');await view.click();
  const thumb=card.getByRole('button',{name:'PDF 2/2페이지 마스킹 이미지 크게 보기',exact:true}),image=thumb.locator('img');
  const loaded=async target=>{await target.waitFor();await target.evaluate(node=>node.complete&&node.naturalWidth?null:new Promise((resolve,reject)=>{node.onload=resolve;node.onerror=()=>reject(Error('image failed'));}));return target.evaluate(node=>node.naturalWidth);};
  assert.ok(await loaded(image)>1000);
  const shape=await image.evaluate(node=>{const {width,height}=node.getBoundingClientRect();return [width/height,node.naturalWidth/node.naturalHeight];});assert.ok(Math.abs(shape[0]-shape[1])<.1,JSON.stringify(shape));
 assert.equal(await image.getAttribute('alt'),'PDF 2/2페이지 마스킹 이미지');
  const copy=await card.locator(':scope>pre').innerText();assert.match(copy,/\[연결 이미지: PDF 2\/2페이지\]/);assert.doesNotMatch(copy,/asset:|!\[/);
  assert.match((await api(base+'/materials/'+pdf.id)).content,/!\[PDF 2\/2페이지\]\(asset:[0-9a-f]{32}\.png\)/);
  const [small,text,dialogBox]=[await box(thumb),await box(card.locator(':scope>pre')),await box(page.locator('#attachment-dialog'))];
  assert.ok(small.bottom<=text.top&&small.top>=dialogBox.top&&small.bottom<=dialogBox.bottom,JSON.stringify([small,text,dialogBox]));
  await page.screenshot({path:shots+'/preview.png'});
  // Read the picture the page shows with the same OCR: no original value may be left, and labels match the text file.
  const shown=path.join(root,'shown.png');fs.writeFileSync(shown,Buffer.from(await (await fetch(new URL(await image.getAttribute('src'),origin))).arrayBuffer()));
  const reread=execFileSync(python,['-c',reader,shown],{env:{...process.env,PYTHONPATH:'.',PYTHONUTF8:'1'},encoding:'utf8'});
  assert.doesNotMatch(reread,/@|user|example|900101|5678/);assert.match(reread,/이메일 ?:? ?\[이메일_01\]/);assert.match(reread,/\[이메일_01\] ?으로 ?회신/);assert.match(reread,/배송 요청 안내/);
  const viewer=page.locator('#masked-image-dialog');await thumb.focus();await page.keyboard.press('Enter');
  assert.ok(await loaded(viewer.locator('img'))>1000);assert.match(await viewer.innerText(),/PDF 2\/2페이지/);
  await page.screenshot({path:shots+'/full-size.png'});
  await page.keyboard.press('Escape');assert.equal(await viewer.evaluate(node=>node.open),false);
  assert.equal(await page.locator('#attachment-dialog').evaluate(node=>node.open),true);
  assert.equal(await thumb.evaluate(node=>node===document.activeElement),true);
  await page.setViewportSize({width:390,height:844});await thumb.click();await loaded(viewer.locator('img'));
  assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  const close=viewer.getByRole('button',{name:'이미지 닫기',exact:true});assert.equal(await close.isVisible(),true);await close.click();
  await page.setViewportSize({width:1280,height:900});await page.keyboard.press('Escape');

  // One damaged picture is named and left out, the rest of the document stays usable.
  const broken=await attach(path.join(root,'broken.docx'));assert.equal(broken.assets.length,1);
  assert.match(await banner.innerText(),/워드 문서 이미지 2/);
  assert.match((await api(base+'/materials/'+broken.id)).content,/워드 문서 이미지 2: [^\]]*제외/);

  // Typed text goes through the same settings: held first, then sent the way the person chooses.
  for(const button of await page.locator('#attachment-chips button[aria-label$="첨부 제거"]').all())await page.locator('#attachment-chips button[aria-label$="첨부 제거"]').first().click();
  const attempts=[],held=page.locator('#sensitive-text-dialog'),input=page.locator('#text'),runs=async()=>(await api(base+'/runs')).runs.length;
  await page.route('**/chat',async route=>{const headers=route.request().headers();attempts.push(headers['x-sensitive-text']||'');
   // Only the stand-in agent may run here, whatever the composer has selected.
   await route.continue({postData:JSON.stringify({...route.request().postDataJSON(),client:'mock',model:null,reasoning_effort:null,ultracode:null})});});
  await input.fill('김담당 고객 010-1234-5678 환불 문구 써줘');await page.locator('#send').click();await held.waitFor();
  assert.equal(await runs(),0);assert.match(await held.innerText(),/이름 1건/);assert.match(await held.innerText(),/전화번호 1건/);
  assert.match(await held.locator('pre').innerText(),/^\[인물_01\] 고객 \[전화_\d+\] 환불 문구 써줘$/);
  const centered=async()=>{const at=await box(held),size=page.viewportSize();assert.ok(Math.abs(at.left+at.right-size.width)<=2&&Math.abs(at.top+at.bottom-size.height)<=2,JSON.stringify([at,size]));};
  await centered();assert.equal(await toast.innerText(),'');
  const look=target=>target.evaluate(node=>{const style=getComputedStyle(node);return {fill:style.backgroundColor,line:parseFloat(style.borderTopWidth),room:parseFloat(style.paddingLeft)};});
  const [sheet,sample,first,second]=[await look(held),await look(held.locator('pre')),await look(held.getByRole('button',{name:'가려서 보내기'})),await look(held.getByRole('button',{name:'그대로 보내기'}))];
  assert.ok(sample.fill!==sheet.fill&&sample.line>=1&&sample.room>=8,JSON.stringify([sheet,sample]));assert.notEqual(first.fill,second.fill);
  assert.equal(await held.getByRole('button',{name:'가려서 보내기'}).evaluate(node=>node===document.activeElement),true);
  await page.screenshot({path:shots+'/held-text.png'});
  await page.setViewportSize({width:390,height:844});assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);await centered();await page.setViewportSize({width:1280,height:900});
  await page.keyboard.press('Escape');await held.waitFor({state:'hidden'});
  assert.equal(await input.inputValue(),'김담당 고객 010-1234-5678 환불 문구 써줘');assert.equal(await runs(),0);assert.deepEqual(attempts,['']);
  await page.locator('#status').filter({hasText:'보내지 않았습니다'}).waitFor();
  await input.fill('-----BEGIN PRIVATE KEY----- 이 키로 접속해줘');await page.locator('#send').click();await held.waitFor();
  assert.deepEqual(await held.getByRole('button').allInnerTexts(),['고치기']);await held.getByRole('button',{name:'고치기'}).click();
  await input.fill('김담당 고객 010-1234-5678 환불 문구 써줘');await page.locator('#send').click();await held.getByRole('button',{name:'가려서 보내기'}).click();
  await page.locator('#messages').getByText(/\[인물_01\] 고객 \[전화_\d+\] 환불 문구 써줘/).first().waitFor();
  assert.equal(await input.inputValue(),'');assert.equal(await runs(),1);assert.deepEqual(attempts,['','','','mask']);
  await input.fill('def login(password: str): 이 함수 고쳐줘');await page.locator('#send').click();await page.locator('#messages').getByText('def login(password: str)').first().waitFor();
  assert.equal(attempts.at(-1),'');assert.equal(await held.isVisible(),false);await page.unroute('**/chat');
  // Other forms share the request function, so a goal is held the same way.
  const goal=page.evaluate(()=>api(base()+'/work-items','POST',{title:'환불 처리',goal:'user@example.com 고객에게 회신',done_criteria:'회신 확인'}));
  await held.waitFor();assert.match(await held.locator('pre').innerText(),/환불 처리\n\n\[이메일_\d+\] 고객에게 회신\n\n회신 확인/);
  await held.getByRole('button',{name:'가려서 보내기'}).click();assert.match((await goal).goal,/^\[이메일_\d+\] 고객에게 회신$/);

  // Sent history shows the pictures that went with the message, and says so when they are gone.
  await api(base+'/chat','POST',{chat_id:chat.id,task:'보호 첨부',text:'그림을 확인해 주세요',client:'mock',action:'run',material_ids:[pdf.id]});
  await page.reload();await page.locator('#startup-loading').waitFor({state:'hidden'});if(!await page.locator('#text').isVisible())await openChat();
  const sent=page.locator('#messages .sent-attachments .attachment-title').first(),history=page.locator('#sent-attachment-dialog');await sent.click();
  assert.ok(await loaded(history.locator('img'))>1000);assert.match(await history.locator('pre').last().innerText(),/\[연결 이미지: PDF 2\/2페이지\]/);
  await page.screenshot({path:shots+'/sent-history.png'});
  await history.getByRole('button',{name:'PDF 2/2페이지 마스킹 이미지 크게 보기',exact:true}).click();await loaded(viewer.locator('img'));await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await page.route('**/assets/*',route=>route.fulfill({status:404,contentType:'application/json',body:'{}'}));
  await sent.click();await history.getByText('이미지를 불러오지 못했습니다. 자료를 다시 첨부하세요.',{exact:true}).waitFor();
  assert.deepEqual(errors,[]);console.log('PASS protected words, conversion notices, report card, masked previews, held typed text, sent history and narrow layout');
 }finally{
  await browser?.close();
  if(server&&server.exitCode===null){server.removeAllListeners('exit');const gone=new Promise(resolve=>server.once('exit',()=>resolve(true)));
   // The server may still be asking Docker for the project status; end that child too or the folder stays locked.
   // taskkill also reports failure when such a child ends by itself first, so check the server instead of its result.
   if(process.platform==='win32')try{execFileSync('taskkill',['/PID',String(server.pid),'/T','/F'],{stdio:'ignore'});}catch{}else server.kill();
   assert.ok(await Promise.race([gone,new Promise(resolve=>setTimeout(resolve,5000))]),'server is still running: '+server.pid);}
  fs.rmSync(root,{recursive:true,force:true,maxRetries:15,retryDelay:200});
 }
}
main().catch(error=>{console.error(error);process.exitCode=1;});

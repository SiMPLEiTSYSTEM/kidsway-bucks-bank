'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const money = n => Number(n).toLocaleString();
let state = {view:'bank',overview:null,account:null,mode:'earn',cards:[],cardFilter:'available',batch:'',page:0,password:false};
let operator = sessionStorage.getItem('kidsway-volunteer') || '';
let lastFailed = null;
const newKey = () => [...crypto.getRandomValues(new Uint8Array(16))].map(v=>v.toString(16).padStart(2,'0')).join('');
async function api(url, data, key) {
  const options = data === undefined ? {} : {method:'POST',headers:{'Content-Type':'application/json','X-Bank-Request':'1','X-Bank-Epoch':state.overview?.epoch||'','Idempotency-Key':key || newKey()},body:JSON.stringify(data)};
  let response;
  try { response = await fetch(url, options); } catch { throw new Error('Connection lost. Check the connection, then retry the same action.'); }
  const result = await response.json();
  if (!response.ok) {
    if(response.status===401 && url!=='/api/login') loginScreen();
    throw new Error(result.error || 'Something went wrong.');
  }
  return result;
}
function toast(message) { $('#toast').textContent=message; $('#toast').classList.add('show'); clearTimeout(window.toastTimer); window.toastTimer=setTimeout(()=>$('#toast').classList.remove('show'),4000); }
function bind(selector,event,fn){ const el=$(selector); if(el) el.addEventListener(event,fn); }
const cameraDialog = $('#camera-dialog');
let cameraReturnFocus = null;
let cameraOnScan = null;
const camera = new KidswayCamera({
 createVideo:()=>{const video=document.createElement('video');video.autoplay=true;video.muted=true;video.playsInline=true;video.setAttribute('aria-label','Live camera preview');$('#camera-stage').replaceChildren(video);return video;},
 onStatus:message=>{$('#camera-status').textContent=message;},
 onError:message=>{$('#camera-error').textContent=message;$('#camera-status').textContent='';$('#retry-camera').hidden=false;$('#camera-select').disabled=false;},
 onDevices:(devices,active)=>{const select=$('#camera-select');select.replaceChildren(...devices.map((d,i)=>{const option=document.createElement('option');option.value=d.deviceId;option.textContent=d.label||`Camera ${i+1}`;return option;}));if(active)select.value=active;select.disabled=false;$('#camera-picker').hidden=devices.length<2;},
 onScan:code=>{const onScan=cameraOnScan;closeCamera();onScan?.(code);}
});
function closeCamera(){camera.stop();if(cameraDialog.open)cameraDialog.close();cameraReturnFocus?.focus();}
function startCamera(deviceId){$('#camera-error').textContent='';$('#retry-camera').hidden=true;$('#camera-select').disabled=true;void camera.start(deviceId);}
function openCamera(onScan,returnFocus){cameraOnScan=onScan;cameraReturnFocus=returnFocus;$('#camera-picker').hidden=true;$('#camera-stage').replaceChildren();cameraDialog.showModal();startCamera();}
bind('#close-camera','click',closeCamera);bind('#cancel-camera','click',closeCamera);
cameraDialog.addEventListener('close',()=>camera.stop());
cameraDialog.addEventListener('cancel',e=>{e.preventDefault();closeCamera();});
bind('#retry-camera','click',()=>startCamera());
bind('#camera-select','change',e=>startCamera(e.target.value));
document.addEventListener('visibilitychange',()=>{if(document.hidden&&cameraDialog.open)closeCamera();});
window.addEventListener('pagehide',()=>camera.stop());
function formData(form){ return Object.fromEntries(new FormData(form)); }
function currentOperator(){ operator=$('#operator')?.value.trim() || operator.trim(); if(!operator) throw new Error('Enter your volunteer name in the sidebar first.'); sessionStorage.setItem('kidsway-volunteer',operator); return operator; }
// Preserve a request key and identical body when retrying an uncertain network result.
async function mutation(route,data) {
  data.operator=currentOperator();
  const serial=JSON.stringify([route,data]);
  const key=lastFailed?.serial===serial ? lastFailed.key : newKey();
  lastFailed={serial,key};
  const result=await api(route,data,key); lastFailed=null; return result;
}
async function refresh(){state.overview=await api('/api/overview');}
function shell(content){
 if(cameraDialog.open)closeCamera();
 const o=state.overview, s=o.settings;
 document.title=s.title;
 $('#app').innerHTML=`<div class="shell"><aside class="sidebar"><div class="brand"><img src="${esc(s.logo)}" alt="KidsWay Studios logo"><div><strong>KidsWay<br>Bucks Bank</strong><span>VOLUNTEER DESK</span></div></div><nav class="nav" aria-label="Main navigation">${[['bank','▥','Bank desk'],['accounts','◎','Accounts'],['cards','▤','Cards & printing'],['settings','⚙','Manage bank']].map(([v,i,l])=>`<button data-nav="${v}" class="${state.view===v?'active':''}" ${state.view===v?'aria-current="page"':''}><span class="navicon" aria-hidden="true">${i}</span>${l}</button>`).join('')}</nav><div class="sidebar-footer"><label for="operator">Volunteer name</label><input id="operator" autocomplete="name" placeholder="Your name" maxlength="60" value="${esc(operator)}"><p>Every change carries your name.</p>${state.password?'<button id="logout" class="link">Sign out</button>':''}</div></aside><main class="main"><header class="topbar row between"><strong>${esc(s.title)}</strong><span class="pill">Volunteer banking</span></header><div class="content">${content}</div></main></div>`;
 document.querySelectorAll('[data-nav]').forEach(b=>b.onclick=()=>navigate(b.dataset.nav));
 bind('#operator','input',e=>{operator=e.target.value;sessionStorage.setItem('kidsway-volunteer',operator);});
 bind('#logout','click',async()=>{await api('/api/logout',{});loginScreen();});
}
async function navigate(view){
 state.view=view;state.account=null;
 try{await refresh(); if(view==='bank') bank(); if(view==='accounts') await accounts(); if(view==='cards') await cards(); if(view==='settings') settings();}catch(e){toast(e.message);}
}
function bank(){
 const o=state.overview;
 shell(`<section class="hero"><div class="hero-copy"><p class="eyebrow">Welcome to the bank</p><h1>${esc(o.settings.welcome)}</h1><p>A little encouragement goes a long way.<br>Let’s celebrate what our kids are learning.</p></div><div class="hero-art"><img src="${esc(o.settings.splash)}" alt="KidsWay Studios ministry artwork"></div></section><div class="stats">${[[o.stats.kids,'Kids with accounts'],[o.stats.bucks,'Bucks in the bank'],[o.stats.available,'Cards ready to give'],[o.stats.transactions,'Bucks transactions']].map(([n,t])=>`<div class="stat"><span>${t}</span><strong>${money(n)}</strong></div>`).join('')}</div><div class="workspace"><section class="panel scan-panel"><div class="scan-icon" aria-hidden="true">▥</div><h2>Every card has a story.</h2><p class="muted">Scan a KidsWay Card to open a child’s account.</p><form id="scan-form" class="scan-form"><label class="sr-only" for="scan">Card number</label><input id="scan" name="code" inputmode="numeric" autocomplete="off" placeholder="Scan or enter card number" maxlength="10" required pattern="[0-9]{10}" aria-label="10-digit card number"><button type="submit">Open account</button></form><button type="button" id="scan-camera" class="secondary camera-button">Scan with camera</button><div id="scan-error" class="form-error" role="alert"></div><p class="hint small">Use your camera, scan with a handheld scanner, or enter the 10-digit number.</p><div class="steps"><span class="step">Scan a card</span><span class="step">Add or spend Bucks</span><span class="step">Finish & next child</span></div></section><aside class="panel reward-panel"><p class="eyebrow">Seen. Heard. Loved. Discipled.</p><h2>Small rewards.<br>Growing faith.</h2><p>Forgotten card? Find their account by name, then check the group or distinguishing note.</p><button id="find-child" class="secondary">Find a child</button></aside></div><p class="footnote">New card? Scan it to register a child. Lost card? Find the account and choose Replace card.</p>`);
 bind('#scan-form','submit',async e=>{e.preventDefault();await lookup($('#scan').value.trim(),'#scan-error');});
 bind('#scan-camera','click',()=>openCamera(code=>{$('#scan').value=code;void lookup(code,'#scan-error');},$('#scan')));
 bind('#find-child','click',()=>navigate('accounts'));$('#scan').focus();
}
async function lookup(code,error){
 try{const result=await api('/api/lookup?code='+encodeURIComponent(code)); if(result.account){state.account=result.account;accountScreen();}else enroll(code);}catch(e){$(error).textContent=e.message;}
}
function showDialog(content){$('#dialog-content').innerHTML=`<button class="dialog-x" id="close-dialog" aria-label="Close dialog">×</button>${content}`;$('#dialog').showModal();bind('#close-dialog','click',()=>$('#dialog').close());}
function closeDialog(){$('#dialog').close();}
function dialogForm(title, description, fields, submit, action){
 showDialog(`<h2>${title}</h2><p class="muted">${description}</p><form id="modal-form">${fields}<div class="form-error" id="modal-error" role="alert"></div><div class="actions"><button type="button" id="cancel-dialog" class="secondary">Cancel</button><button type="submit">${submit}</button></div></form>`);
 bind('#cancel-dialog','click',closeDialog);
 bind('#modal-form','submit',async e=>{e.preventDefault();const button=e.submitter;button.disabled=true;try{await action(formData(e.target));}catch(err){$('#modal-error').textContent=err.message;}finally{button.disabled=false;}});
}
function enroll(code){
 dialogForm('A fresh start.',`Card ${esc(code)} is ready for a child. Check for an existing account first to avoid duplicates.`, `<div class="field"><label for="name">Child’s name</label><input id="name" name="name" maxlength="100" required></div><div class="field"><label for="group">Group / distinguishing note</label><input id="group" name="group_name" placeholder="e.g. Grade 2 · Blue room" maxlength="80"><small>Use this to tell children with the same name apart.</small></div><div class="field"><label for="opening">Opening balance</label><input id="opening" name="opening" type="number" min="0" max="100000" step="1" value="0" required><small>Use the child’s existing paper Bucks balance.</small></div><label class="checkline"><input type="checkbox" required> I checked that this child has no existing account.</label>`, 'Create account', async f=>{
 state.account=await mutation('/api/enroll',{...f,code,opening:Number(f.opening)});closeDialog();await refresh();accountScreen();toast('Account created. Write the child’s name on their card.');
 });
}
function accountScreen(){
 const k=state.account;
 shell(`<div class="row between page-heading wrap"><div><p class="eyebrow muted">Bank desk / child’s account</p></div><button id="finish" class="secondary">Finish & next child</button></div><section class="account-banner"><div><h1>${esc(k.name)}</h1><p class="muted">${esc(k.group_name||'No group or distinguishing note')}</p><span class="mono small muted">Card ${esc(k.code)}</span></div><div class="balance"><strong>${money(k.balance)}</strong><span>KidsWay Bucks</span></div></section><div class="grid2"><section class="panel"><h2>Make their day.</h2><p class="muted">Choose an action, then confirm the amount.</p><div class="tabs" role="group" aria-label="Transaction type"><button id="earn" class="earn ${state.mode==='earn'?'selected':''}" aria-pressed="${state.mode==='earn'}">Add Bucks</button><button id="spend" class="spend ${state.mode==='spend'?'selected':''}" aria-pressed="${state.mode==='spend'}">Spend Bucks</button></div><form id="transaction-form"><div class="field"><label for="amount">How many Bucks?</label><input id="amount" name="amount" type="number" min="1" max="100000" step="1" required value="5"></div><div class="amount-presets">${[1,5,10,20].map(n=>`<button type="button" data-amount="${n}" class="secondary">${n}</button>`).join('')}</div><div class="field"><label for="reason">${state.mode==='earn'?'What are we celebrating?':'Reward / reason'}</label><input id="reason" name="reason" maxlength="200" required placeholder="${state.mode==='earn'?'e.g. Memory verse, brought a friend':'e.g. Prize shop · Sticker pack'}"></div><div class="preview"><span>Balance after ${state.mode==='earn'?'adding':'spending'}</span><strong id="balance-preview"></strong></div><button class="full" type="submit">Review ${state.mode==='earn'?'addition':'purchase'}</button></form></section><section class="panel"><div class="row between"><h2>Account tools</h2><span class="badge active">Active card</span></div><p class="muted">The account stays with the child, even when their card changes.</p><div class="stack"><button id="replace-card" class="secondary">Replace a lost card</button><button id="edit-account" class="secondary">Edit name or group</button><button id="refresh-account" class="soft">Refresh account</button></div><div class="note" style="margin-top:22px">Check the child’s name and group before making a change. Never identify a child by their balance alone.</div></section></div><section class="panel" style="margin-top:22px"><div class="row between"><h2>Recent activity</h2><span class="small">Latest 50 entries · local time</span></div><div class="table-wrap"><table><thead><tr><th>Activity</th><th>Bucks</th><th>Balance</th><th>Volunteer</th><th>Correction</th></tr></thead><tbody>${k.history.length?k.history.map(t=>`<tr><td><strong>${esc(t.reason)}</strong><span class="small">${esc(new Date(t.created).toLocaleString())}</span></td><td class="${t.delta>0?'positive':'negative'}">${t.delta>0?'+':''}${money(t.delta)}</td><td>${money(t.balance_after)}</td><td>${esc(t.operator)}</td><td>${t.reversed?'<span class="badge">Reversed</span>':t.reversal_of?'<span class="badge">Correction</span>':`<button class="tiny secondary" data-reverse="${t.id}">Reverse</button>`}</td></tr>`).join(''):'<tr><td colspan="5" class="empty">A fresh account. Their story starts here.</td></tr>'}</tbody></table></div></section>`);
 const updatePreview=()=>{$('#balance-preview').textContent=money(k.balance+(state.mode==='earn'?1:-1)*Number($('#amount').value||0))+' Bucks';};updatePreview();
 bind('#amount','input',updatePreview);
 document.querySelectorAll('[data-amount]').forEach(b=>b.onclick=()=>{$('#amount').value=b.dataset.amount;updatePreview();});
 bind('#earn','click',()=>{state.mode='earn';accountScreen();});bind('#spend','click',()=>{state.mode='spend';accountScreen();});
 bind('#finish','click',()=>{state.mode='earn';navigate('bank');});
 bind('#refresh-account','click',async()=>{try{state.account=await api('/api/account?id='+k.id);accountScreen();toast('Account refreshed.');}catch(e){toast(e.message);}});
 bind('#transaction-form','submit',e=>{e.preventDefault();const f=formData(e.target),delta=Number(f.amount)*(state.mode==='earn'?1:-1);if(k.balance+delta<0)return toast('Not enough Bucks for this purchase.');
 dialogForm('Ready to confirm?',`${delta>0?'Add':'Spend'} ${money(Math.abs(delta))} Bucks ${delta>0?'for':'from'} ${esc(k.name)}.`, `<div class="note">${esc(f.reason)}<br>New balance: <strong>${money(k.balance+delta)} Bucks</strong></div>`, 'Confirm transaction',async()=>{
 state.account=await mutation('/api/transaction',{kid_id:k.id,version:k.version,code:k.code,delta,reason:f.reason});closeDialog();await refresh();accountScreen();toast('Saved. Ready for the next child when you are.');});});
 bind('#replace-card','click',()=>{
 dialogForm('Replace their KidsWay Card',`The old card (${esc(k.code)}) will be disabled. ${esc(k.name)} keeps all ${money(k.balance)} Bucks and their full history.`, `<div class="field"><label for="new-card">Scan or enter an available replacement card</label><input id="new-card" name="code" inputmode="numeric" pattern="[0-9]{10}" maxlength="10" required autocomplete="off"></div><button type="button" id="replacement-camera" class="secondary camera-button">Scan with camera</button>`, 'Replace card',async f=>{state.account=await mutation('/api/replace',{...f,kid_id:k.id,version:k.version});closeDialog();accountScreen();toast('New card linked. Old card disabled.');});
 bind('#replacement-camera','click',()=>openCamera(code=>{$('#new-card').value=code;$('#new-card').focus();},$('#new-card')));
 });
 bind('#edit-account','click',()=>dialogForm('Edit account details','Balances are changed through Bucks transactions.',`<div class="field"><label for="edit-name">Child’s name</label><input id="edit-name" name="name" value="${esc(k.name)}" maxlength="100" required></div><div class="field"><label for="edit-group">Group / distinguishing note</label><input id="edit-group" name="group_name" value="${esc(k.group_name)}" maxlength="80"></div>`,'Save details',async f=>{state.account=await mutation('/api/edit',{...f,kid_id:k.id,version:k.version});closeDialog();accountScreen();toast('Details updated.');}));
 document.querySelectorAll('[data-reverse]').forEach(b=>b.onclick=()=>{
 const t=k.history.find(x=>x.id===b.dataset.reverse);
 dialogForm('Correct a transaction',`Reverse ${t.delta>0?'+':''}${money(t.delta)} Bucks: ${esc(t.reason)}. The original entry stays in the history.`,`<div class="field"><label for="correction">Why is this being corrected?</label><input id="correction" name="reason" maxlength="150" required></div>`,'Confirm reversal',async f=>{state.account=await mutation('/api/reverse',{...f,kid_id:k.id,version:k.version,transaction_id:t.id});closeDialog();accountScreen();toast('Correction saved.');});});
}
async function accounts(){
 shell(`<div class="page-heading"><p class="eyebrow muted">A place for every child</p><h1>Accounts</h1><p class="muted">Find a child, check their balance, or replace a missing card.</p></div><div class="panel"><div class="toolbar"><label class="sr-only" for="search">Search accounts</label><input id="search" placeholder="Search by name, group, or card number" autocomplete="off"><a class="button secondary" href="/api/report.xlsx">Download Excel report</a></div><p class="small">For a new child, scan an available card at the Bank desk. Use a group note to distinguish matching names.</p><div id="account-results"></div></div>`);
 let searchSerial=0;
 async function results(){const serial=++searchSerial;try{const rows=await api('/api/accounts?q='+encodeURIComponent($('#search').value));if(serial!==searchSerial||state.view!=='accounts')return;$('#account-results').innerHTML=`<div class="table-wrap"><table><thead><tr><th>Child</th><th>Card</th><th>Balance</th><th></th></tr></thead><tbody>${rows.length?rows.map(k=>`<tr><td><strong>${esc(k.name)}</strong><span class="small">${esc(k.group_name||'No group note')}</span></td><td class="mono">${esc(k.code)}</td><td><strong>${money(k.balance)} Bucks</strong></td><td><button class="tiny secondary" data-account="${k.id}">Open account</button></td></tr>`).join(''):'<tr><td colspan="4" class="empty">No accounts found. Scan a fresh card at the Bank desk to register a child.</td></tr>'}</tbody></table></div>`;document.querySelectorAll('[data-account]').forEach(b=>b.onclick=async()=>{try{state.account=await api('/api/account?id='+b.dataset.account);accountScreen();}catch(e){toast(e.message);}});}catch(e){toast(e.message);}}
 bind('#search','input',()=>{clearTimeout(window.searchTimer);window.searchTimer=setTimeout(results,180);});await results();$('#search').focus();
}
async function cards(){
 state.cards=await api('/api/cards');
 const batches=[...new Set(state.cards.map(c=>c.batch))];
 shell(`<div class="page-heading row between wrap"><div><p class="eyebrow muted">Their ticket to little rewards</p><h1>KidsWay Cards</h1><p class="muted">Print a batch, laminate it, and write names as cards are assigned.</p></div><button id="generate-cards">Create more cards</button></div><div class="panel"><div class="toolbar no-print"><label for="card-status">Show</label><select id="card-status"><option value="available">Available cards</option><option value="active">Active cards</option><option value="revoked">Disabled cards</option><option value="">All cards</option></select><label for="card-batch">Batch</label><select id="card-batch"><option value="">All batches</option>${batches.map(b=>`<option value="${b}">${b}</option>`).join('')}</select><button id="print-cards" class="secondary">Print this page</button><button id="print-all" class="secondary">Print all filtered cards</button></div><div class="note no-print">Credit-card size: 85.6 × 53.98 mm. Print at 100% / Actual size, turn off browser headers and footers, and scan a test card before printing all 500. Barcode type: Code 39.</div><div id="card-pages" class="row between no-print" style="margin:20px 0"></div><div id="cards-grid" class="print-grid"></div></div>`);
 $('#card-status').value=state.cardFilter;$('#card-batch').value=state.batch;
 function filtered(){return state.cards.filter(c=>(!state.cardFilter||c.status===state.cardFilter)&&(!state.batch||c.batch===state.batch));}
 function cardMarkup(c){return `<article class="bank-card"><div class="card-top"><img class="card-logo" src="${esc(state.overview.settings.logo)}" alt="KidsWay Studios logo"><div class="card-title">KIDSWAY CARD<small>KIDSWAY BUCKS BANK</small></div><div class="card-mark"></div></div><img class="barcode" src="/barcode/${c.code}" alt="Barcode ${c.code}"><div class="code">${c.code}</div><div class="name-line">Name: ${esc(c.name||'')}</div></article>`;}
 function render(all=false){const rows=filtered(),pages=Math.max(1,Math.ceil(rows.length/8));state.page=Math.min(state.page,pages-1);$('#card-pages').innerHTML=`<span class="small">${money(rows.length)} cards · Page ${state.page+1} of ${pages}</span><div class="row"><button id="prev-page" class="tiny secondary" ${state.page===0?'disabled':''}>Previous</button><button id="next-page" class="tiny secondary" ${state.page>=pages-1?'disabled':''}>Next</button></div>`;$('#cards-grid').innerHTML=rows.length?(all?rows:rows.slice(state.page*8,state.page*8+8)).map(cardMarkup).join(''):'<p class="empty">No cards match this filter.</p>';bind('#prev-page','click',()=>{state.page--;render();});bind('#next-page','click',()=>{state.page++;render();});}
 bind('#card-status','change',e=>{state.cardFilter=e.target.value;state.page=0;render();});bind('#card-batch','change',e=>{state.batch=e.target.value;state.page=0;render();});
 async function print(all){render(all);await Promise.all([...document.querySelectorAll('#cards-grid img')].map(img=>img.decode().catch(()=>{})));window.print();render();}
 bind('#print-cards','click',()=>print(false));bind('#print-all','click',()=>print(true));
 bind('#generate-cards','click',()=>dialogForm('Make room for more stories.','New random card numbers will be added to your inventory. Existing cards stay the same.',`<div class="field"><label for="card-count">How many new cards?</label><input id="card-count" name="count" type="number" min="1" max="1000" value="100" required></div>`,'Generate cards',async f=>{const r=await mutation('/api/cards/generate',{count:Number(f.count)});state.batch=r.batch;state.cardFilter='available';state.page=0;closeDialog();await refresh();await cards();toast(`${r.codes.length} new cards ready to print.`);}));render();
}
function settings(){
 const o=state.overview;
 shell(`<div class="page-heading"><p class="eyebrow muted">Behind the scenes</p><h1>Manage the bank</h1><p class="muted">Keep the look current and the records cared for.</p></div><div class="grid2"><section class="panel"><h2>A familiar face.</h2><p class="muted">Update the welcome screen without editing files. Uploaded logos display as supplied.</p><form id="branding-form"><div class="field"><label for="bank-title">Bank title</label><input id="bank-title" name="title" value="${esc(o.settings.title)}" maxlength="120" required></div><div class="field"><label for="welcome">Welcome headline</label><input id="welcome" name="welcome" value="${esc(o.settings.welcome)}" maxlength="120" required></div><div class="field"><label for="logo-file">Logo · PNG, JPG or WebP</label><img class="branding-preview" src="${esc(o.settings.logo)}" alt="Current logo"><input id="logo-file" type="file" accept="image/png,image/jpeg,image/webp"><small>Full logo is shown without cropping or recoloring. Maximum 5 MB.</small></div><div class="field"><label for="splash-file">Welcome artwork · PNG, JPG or WebP</label><img class="branding-preview" src="${esc(o.settings.splash)}" alt="Current welcome artwork"><input id="splash-file" type="file" accept="image/png,image/jpeg,image/webp"></div><div id="branding-error" class="form-error" role="alert"></div><button type="submit">Save branding</button></form></section><div class="stack"><section class="panel"><h2>Records, ready to share.</h2><p class="muted">The Excel report includes accounts, cards, transactions and an audit log. Manage live records here in the bank.</p><a class="button full secondary" href="/api/report.xlsx">Download Excel report</a><div class="note" style="margin-top:18px">Spreadsheet edits do not update the bank. This protects transactions from being overwritten by synced copies.</div></section><section class="panel"><h2>Export & restore</h2><p class="muted">Keep a complete copy of your bank before a major update or a move to another server.</p><a class="button full secondary" href="/api/backup.zip">Download bank backup</a><p class="small" style="margin-top:14px">Includes accounts, balances, cards, transaction history and custom branding. Save the ZIP somewhere safe.</p><hr class="restore-divider"><h3>Restore a bank backup</h3><p class="small">Choose a KidsWay backup ZIP to review before restoring. Restoring replaces the current bank; changes made since that backup will be lost.</p><form id="restore-form"><div class="field"><label for="restore-file">Bank backup ZIP · up to 20 MB</label><input id="restore-file" type="file" accept=".zip,application/zip" required></div><div id="restore-error" class="form-error" role="alert"></div><button type="submit" class="soft full">Check backup & preview</button></form>${o.recovery_available?'<div class="note" style="margin-top:18px">A copy of the bank from before the last restore is available. It will be replaced by the next restore.<br><a href="/api/recovery.zip">Download pre-restore recovery copy</a></div>':''}</section><section class="panel"><h2>Volunteer access</h2><p class="muted">Shared password: <strong>${state.password?'Enabled':'Disabled'}</strong></p><p class="small">Enable or disable the password in Docker configuration. With it disabled, anyone who can reach this app can see and change records. See the setup guide.</p></section></div></div>`);
 async function fileData(id){const f=$(id).files[0];if(!f)return undefined;if(f.size>5_000_000)throw new Error('Images must be under 5 MB.');return await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=()=>reject(new Error('Could not read image.'));r.readAsDataURL(f);});}
 bind('#branding-form','submit',async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;try{const f=formData(e.target);f.logo_data=await fileData('#logo-file');f.splash_data=await fileData('#splash-file');await mutation('/api/settings',f);await refresh();settings();toast('Branding updated.');}catch(err){$('#branding-error').textContent=err.message;}finally{b.disabled=false;}});
 bind('#restore-form','submit',async e=>{
 e.preventDefault();const button=e.submitter;button.disabled=true;button.textContent='Checking backup…';$('#restore-error').textContent='';
 try{
   const operator=currentOperator(),file=$('#restore-file').files[0];
   if(!file||file.size>20_000_000)throw new Error('Choose a bank backup ZIP under 20 MB.');
   const backup_data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(new Error('The backup file could not be read.'));reader.readAsDataURL(file);});
   const preview=await api('/api/restore/preview',{backup_data,operator});const p=preview.summary;
   dialogForm('Restore this bank?',`You are restoring ${esc(file.name)}. Pause banking at other stations until the restore is complete.`, `<div class="note"><strong>${money(p.accounts)} accounts · ${money(p.bucks)} Bucks</strong><br>${money(p.cards)} cards · ${money(p.transactions)} transactions<br>Backup date: ${p.created?esc(new Date(p.created).toLocaleString()):'Not recorded in this older backup'}</div><p class="small" style="margin-top:16px">This replaces the current bank. A recovery copy of the current bank will be saved first. Volunteers will need to reload and sign in again if a password is enabled.</p><div class="field"><label for="restore-confirmation">Type RESTORE to confirm</label><input id="restore-confirmation" name="confirmation" autocomplete="off" pattern="RESTORE" required></div>`, 'Restore bank',async f=>{
     await api('/api/restore/apply',{backup_data,token:preview.token,confirmation:f.confirmation,operator:currentOperator()});
     closeDialog();state.account=null;lastFailed=null;await start();toast('Bank restored. Sign in again if prompted.');
   });
 }catch(error){$('#restore-error').textContent=error.message;}
 finally{button.disabled=false;button.textContent='Check backup & preview';}
 });
}
function loginScreen(){
 $('#app').innerHTML=`<main class="login"><p class="eyebrow muted">KidsWay Bucks Bank</p><h1>Welcome, team.</h1><p class="muted">Sign in to open the volunteer desk.</p><form id="login-form"><div class="field"><label for="password">Shared bank password</label><input id="password" type="password" autocomplete="current-password" required></div><div class="form-error" id="login-error" role="alert"></div><button class="full" type="submit">Open the bank</button></form></main>`;
 bind('#login-form','submit',async e=>{e.preventDefault();e.submitter.disabled=true;try{await api('/api/login',{password:$('#password').value});await start();}catch(err){$('#login-error').textContent=err.message;e.submitter.disabled=false;}});$('#password').focus();
}
async function start(){try{const session=await api('/api/session');state.password=session.password_enabled;if(!session.authenticated)return loginScreen();await refresh();state.view='bank';bank();}catch(e){$('#app').innerHTML=`<p class="error">${esc(e.message)} Reload this page to try again.</p>`;}}
start();

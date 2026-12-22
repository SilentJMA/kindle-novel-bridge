const $=id=>document.getElementById(id);
$('opdsurl').textContent=location.origin+'/opds';

function esc(s){return String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function toast(m){const t=$('toast');t.textContent=m;t.style.display='block';clearTimeout(t._h);t._h=setTimeout(()=>t.style.display='none',3000)}
function fmtSize(n){return n>=1048576?(n/1048576).toFixed(1)+' MB':Math.max(1,Math.round(n/1024))+' KB'}
function fmtTime(ts){return new Date(ts*1000).toLocaleString()}
function hostOf(url){try{return new URL(url).hostname}catch{return String(url)}}
const reduceMotion=matchMedia('(prefers-reduced-motion:reduce)').matches;

function legacyCopy(text){
  const prev=document.activeElement;
  const field=Object.assign(document.createElement('textarea'),{value:text});
  field.setAttribute('readonly','');
  field.style.cssText='position:fixed;inset-block-start:0;opacity:0';
  document.body.append(field);
  field.select();
  try{return document.execCommand('copy')}
  catch{return false}
  finally{field.remove();if(prev&&prev.focus)prev.focus({preventScroll:true})}
}
function selectText(node){
  const range=document.createRange();
  range.selectNodeContents(node);
  const sel=getSelection();
  sel.removeAllRanges();
  sel.addRange(range);
}
function copyFailure(){
  selectText($('opdsurl'));
  $('opds-copy').focus();
  toast('Could not copy automatically — the catalog link is selected, press Cmd+C / Ctrl+C');
}
$('opds-copy').addEventListener('click',()=>{
  const text=location.origin+'/opds';
  if(navigator.clipboard){
    navigator.clipboard.writeText(text).then(()=>toast('Catalog URL copied — paste it in KOReader'),copyFailure);
    return;
  }
  if(legacyCopy(text))toast('Catalog URL copied — paste it in KOReader');
  else copyFailure();
});

const tabs=[$('tab-search'),$('tab-paste')];
let activeTab=0;
function selectTab(index,focus){
  activeTab=(index+tabs.length)%tabs.length;
  tabs.forEach((tab,i)=>{
    const selected=i===activeTab;
    tab.setAttribute('aria-selected',selected?'true':'false');
    tab.tabIndex=selected?0:-1;
    $(tab.getAttribute('aria-controls')).hidden=!selected;
  });
  if(focus)tabs[activeTab].focus();
}
function switchTabKey(e){
  const last=tabs.length-1;
  let next=null;
  if(e.key==='ArrowRight')next=activeTab===last?0:activeTab+1;
  else if(e.key==='ArrowLeft')next=activeTab===0?last:activeTab-1;
  else if(e.key==='Home')next=0;
  else if(e.key==='End')next=last;
  else if(e.key==='Enter'||e.key===' '){e.preventDefault();selectTab(activeTab,false);return}
  if(next===null)return;
  e.preventDefault();
  selectTab(next,true);
}
for(const tab of tabs){tab.addEventListener('keydown',switchTabKey)}
document.querySelector('[role=tablist]').addEventListener('click',e=>{
  const tab=e.target.closest('[role=tab]');
  if(tab)selectTab(tabs.indexOf(tab),false);
});

let lastBooks=[];
let lastLibSig='';
let editingName=null;
let editDraft={title:'',author:''};

function bookActionsHtml(b){
  const name=esc(b.name);
  return '<div class="book-actions">'
    +'<a class="button-like" href="/epub/'+encodeURIComponent(b.name)+'">EPUB</a>'
    +'<button type="button" class="btn-secondary btn-sm" data-edit="'+name+'">Edit details</button>'
    +'<button type="button" class="btn-danger btn-sm" data-del-book="'+name+'">Delete</button>'
    +'</div>';
}
function bookEditFormHtml(b,i){
  const name=esc(b.name);
  return '<form class="edit-form" data-edit-form="'+name+'">'
    +'<div class="field"><label for="edit-title-'+i+'">Title</label>'
    +'<input type="text" id="edit-title-'+i+'" name="title" maxlength="200" required value="'+esc(editDraft.title)+'"></div>'
    +'<div class="field"><label for="edit-author-'+i+'">Author</label>'
    +'<input type="text" id="edit-author-'+i+'" name="author" maxlength="200" value="'+esc(editDraft.author)+'"></div>'
    +'<p class="err-text small edit-error" hidden></p>'
    +'<div class="row"><button type="submit">Save details</button>'
    +'<button type="button" class="btn-secondary" data-edit-cancel>Cancel</button></div>'
    +'</form>';
}
function bookRowHtml(b,i){
  const author=b.author?esc(b.author):'unknown author';
  const meta='<div class="book-meta">'+author+' · '+fmtSize(b.size)+' · added '+fmtTime(b.mtime)+'</div>';
  let html='<li class="book"><div class="book-head"><div class="book-title">'+esc(b.title)+meta+'</div>'+bookActionsHtml(b)+'</div>';
  if(editingName===b.name)html+=bookEditFormHtml(b,i);
  return html+'</li>';
}
function libSignature(){return JSON.stringify([editingName,lastBooks.map(b=>[b.name,b.title,b.author,b.size,b.mtime])])}
function renderLibrary(){
  if(editingName&&!lastBooks.some(b=>b.name===editingName))editingName=null;
  $('lib-count').textContent=lastBooks.length?'('+lastBooks.length+')':'';
  $('lib').innerHTML=lastBooks.length
    ?lastBooks.map(bookRowHtml).join('')
    :'<li class="empty">No books yet — search providers or paste a URL above.</li>';
  lastLibSig=libSignature();
}
function openEdit(name){
  const b=lastBooks.find(x=>x.name===name);
  if(!b)return;
  editingName=name;
  editDraft={title:b.title,author:b.author||''};
  renderLibrary();
  const input=document.querySelector('form[data-edit-form] input[name=title]');
  if(input)input.focus();
}
function closeEdit(){editingName=null;renderLibrary()}
async function saveEdit(name,form){
  const title=form.querySelector('input[name=title]').value.trim();
  const author=form.querySelector('input[name=author]').value.trim();
  const err=form.querySelector('.edit-error');
  const body={};
  if(title)body.title=title;
  if(author)body.author=author;
  if(!body.title&&!body.author){
    err.textContent='Enter a title or an author (or both).';
    err.hidden=false;
    return;
  }
  const btn=form.querySelector('button[type=submit]');
  btn.disabled=true;
  err.hidden=true;
  try{
    const res=await fetch('/api/library/'+encodeURIComponent(name)+'/edit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const d=await res.json().catch(()=>({}));
    if(res.ok&&d.ok){
      editingName=null;
      toast('Book details saved');
      await refresh();
      const edit=$('lib').querySelector('button[data-edit="'+CSS.escape(name)+'"]');
      if(edit)edit.focus();
    }
    else{
      err.textContent=d.error||('Save failed (HTTP '+res.status+')');
      err.hidden=false;
      toast('Could not save details');
    }
  }catch(ex){
    err.textContent='Network error — could not save.';
    err.hidden=false;
  }finally{btn.disabled=false}
}
$('lib').addEventListener('click',e=>{
  const edit=e.target.closest('button[data-edit]');
  if(edit){openEdit(edit.dataset.edit);return}
  if(e.target.closest('button[data-edit-cancel]')){closeEdit();return}
  const del=e.target.closest('button[data-del-book]');
  if(del)askBookDelete(del.dataset.delBook);
});
$('lib').addEventListener('submit',e=>{
  const form=e.target.closest('form[data-edit-form]');
  if(!form)return;
  e.preventDefault();
  saveEdit(form.dataset.editForm,form);
});
$('lib').addEventListener('input',e=>{
  const form=e.target.closest('form[data-edit-form]');
  if(!form)return;
  if(e.target.name==='title')editDraft.title=e.target.value;
  if(e.target.name==='author')editDraft.author=e.target.value;
});

$('url-form').addEventListener('submit',async e=>{
  e.preventDefault();
  const input=$('url'),err=$('url-error'),btn=$('url-submit');
  const url=input.value.trim();
  err.hidden=true;
  input.removeAttribute('aria-invalid');
  if(!/^https?:\/\//i.test(url)){
    err.textContent='Enter a full http(s) URL, e.g. https://www.royalroad.com/fiction/12345/my-novel';
    err.hidden=false;
    input.setAttribute('aria-invalid','true');
    input.focus();
    return;
  }
  btn.disabled=true;
  try{
    const res=await fetch('/api/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url,title:$('url-title').value.trim()})});
    const d=await res.json().catch(()=>({}));
    if(res.ok&&!d.error){
      input.value='';
      $('url-title').value='';
      toast('Queued — watch Downloads below');
      refresh();
    }else{
      err.textContent=d.error||('Could not queue the download (HTTP '+res.status+')');
      err.hidden=false;
      input.setAttribute('aria-invalid','true');
    }
  }catch(ex){
    err.textContent='Network error — could not queue the download.';
    err.hidden=false;
  }finally{btn.disabled=false}
});

$('search-form').addEventListener('submit',async e=>{
  e.preventDefault();
  const q=$('q').value.trim();
  if(!q)return;
  const btn=$('search-submit');
  btn.disabled=true;
  $('results').innerHTML='<span class="spinner"></span> <span class="muted">Searching providers (up to ~90 s)…</span>';
  try{
    const src=$('src').value;
    const d=await(await fetch('/api/search?q='+encodeURIComponent(q)+(src?'&src='+encodeURIComponent(src):''))).json();
    const r=d.results||[];
    $('results').innerHTML=r.length?r.map(x=>'<div class="result"><div><div>'+esc(x.title)+'</div><div class="muted small">'+esc(x.source)+'</div></div><button type="button" class="btn-secondary btn-sm" data-queue-url="'+esc(x.url)+'" data-queue-title="'+esc(x.title)+'">Queue</button></div>').join(''):'<div class="empty">No results — try another title or provider, or paste a URL.</div>';
  }catch(ex){
    $('results').innerHTML='<div class="empty err-text">Search failed — is the server still running?</div>';
  }finally{btn.disabled=false}
});
$('results').addEventListener('click',e=>{
  const b=e.target.closest('button[data-queue-url]');
  if(b)queue(b.dataset.queueUrl,b.dataset.queueTitle);
});
async function queue(url,title){
  const res=await fetch('/api/add',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({url,title:title||''})});
  const d=await res.json().catch(()=>({}));
  if(res.ok&&!d.error){toast('Queued — watch Downloads below');refresh()}
  else toast(d.error||('Could not queue (HTTP '+res.status+')'));
}

const CONTROL_LABEL={pause:'Stop',resume:'Resume',restart:'Restart',delete:'Delete'};
const STATUS_RANK={running:0,queued:1,paused:2,failed:3,interrupted:3,done:4};
const CONTROL_CLASS={pause:'btn-secondary',resume:'btn-secondary',restart:'btn-secondary',delete:'btn-danger'};
let lastJobs=[];
let lastJobsSig='';
let prevStatus={};
let statusSeen=false;
const openLogs=new Set();

function statusRank(status){return status in STATUS_RANK?STATUS_RANK[status]:5}
function sortJobs(jobs){
  return jobs.map((job,index)=>({job,index})).sort((a,b)=>{
    const rank=statusRank(a.job.status)-statusRank(b.job.status);
    if(rank!==0)return rank;
    const created=(Number(b.job.created)||0)-(Number(a.job.created)||0);
    if(created!==0)return created;
    return a.index-b.index;
  }).map(x=>x.job);
}
function isFinished(j){return j.status==='done'}
function doneLabel(j){
  const name=j.file;
  const kept=name&&lastBooks.some(b=>b.name===name);
  return kept||!name?'Finished — book saved to My books':'Finished — book removed from My books';
}
function chapterLine(done,total){
  if(total==null||!Number.isFinite(total))return done+' chapter'+(done===1?'':'s')+' cached';
  return done+' / '+total+' chapters';
}
function jobProgressHtml(j){
  if(isFinished(j))return '<div class="job-meta ok-text">'+doneLabel(j)+'</div>';
  if(j.status!=='running'&&j.status!=='paused')return '';
  const p=j.progress||{};
  const done=Number(p.chapters_done)||0;
  const total=p.chapters_total==null?null:Number(p.chapters_total);
  const label='Chapter progress for '+j.title;
  if(j.status==='paused'){
    const max=total&&Number.isFinite(total)?total:Math.max(done,1);
    const value=total&&Number.isFinite(total)?Math.min(done,total):max;
    return '<progress class="is-muted" value="'+value+'" max="'+max+'" aria-label="'+esc(label)+'" aria-valuetext="Paused at '+done+(total?' of '+total:'')+' chapters"></progress>'
      +'<div class="job-meta">'+chapterLine(done,total)+'</div>';
  }
  if(total==null||!Number.isFinite(total)){
    return '<progress class="indeterminate-active" aria-label="'+esc(label)+'"></progress>'
      +'<div class="job-meta">'+chapterLine(done,null)+'</div>';
  }
  return '<progress value="'+done+'" max="'+total+'" aria-label="'+esc(label)+'"></progress>'
    +'<div class="job-meta">'+chapterLine(done,total)+'</div>';
}
function jobControlsHtml(j){
  const controls=(j.controls||[]).map(c=>{
    const cls=CONTROL_CLASS[c]||'btn-secondary';
    return '<button type="button" class="'+cls+' btn-sm" data-control="'+esc(c)+'" data-id="'+esc(j.id)+'">'+(CONTROL_LABEL[c]||esc(c))+'</button>';
  }).join('');
  return controls?'<div class="job-controls">'+controls+'</div>':'';
}
function jobLogHtml(j){
  if(!j.log)return '';
  return '<details class="job-log" data-log-for="'+esc(j.id)+'"'+(openLogs.has(j.id)?' open':'')+'><summary>Log</summary><pre>'+esc(j.log)+'</pre></details>';
}
function jobHtml(j){
  const reason=j.fail_reason?'<div class="job-meta err-text">'+esc(j.fail_reason)+'</div>':'';
  return '<div class="job" data-job="'+esc(j.id)+'"><div class="job-head">'
    +'<span class="pill '+esc(j.status)+'">'+esc(j.status)+'</span>'
    +'<span class="job-title">'+esc(j.title)+'</span>'
    +'<span class="job-time">'+fmtTime(j.created)+'</span>'
    +jobControlsHtml(j)
    +'</div><div class="job-body">'+jobProgressHtml(j)+reason+'</div>'
    +jobLogHtml(j)+'</div>';
}
function renderJobs(){
  const ordered=sortJobs(lastJobs);
  $('jobs').innerHTML=ordered.length?ordered.map(jobHtml).join(''):'<div class="empty">No downloads yet.</div>';
  if(statusSeen){
    const changed=lastJobs.filter(j=>prevStatus[j.id]&&prevStatus[j.id]!==j.status);
    if(changed.length)$('job-status-live').textContent=changed.map(j=>j.title+': '+j.status).join('; ');
  }
  prevStatus={};
  for(const j of lastJobs)prevStatus[j.id]=j.status;
  statusSeen=true;
}
function trackLogs(){
  const root=$('jobs');
  for(const d of root.querySelectorAll('details[data-log-for]')){
    if(d.open)openLogs.add(d.dataset.logFor);
    else openLogs.delete(d.dataset.logFor);
    if(!d._logBound){
      d._logBound=true;
      d.addEventListener('toggle',()=>{
        if(d.open)openLogs.add(d.dataset.logFor);
        else openLogs.delete(d.dataset.logFor);
      });
    }
  }
}
function focusedControl(){
  const el=document.activeElement;
  if(!el||!el.matches('button[data-control]'))return null;
  const box=el.closest('[data-job]');
  return box?{key:'[data-control="'+el.dataset.control+'"]',id:box.dataset.job}:null;
}
function restoreControl(ref){
  if(!ref)return;
  const root=$('jobs').querySelector('[data-job="'+CSS.escape(ref.id)+'"]');
  const target=root?root.querySelector(ref.key):null;
  if(target)return target.focus({preventScroll:true});
  const fallback=root?root.querySelector('[data-control]'):$('jobs').querySelector('[data-control]');
  (fallback||$('jobs-h')).focus({preventScroll:true});
}
async function handleJobResponse(res,action){
  const d=await res.json().catch(()=>({}));
  if(res.ok){toast(action+' accepted');refresh()}
  else toast(d.error||(action+' failed (HTTP '+res.status+')'));
}
async function jobControl(id,control){
  if(control==='delete'){askJobDelete(id);return}
  const res=await fetch('/api/jobs/'+encodeURIComponent(id)+'/'+control,{method:'POST'});
  await handleJobResponse(res,control);
}
$('jobs').addEventListener('click',e=>{
  const b=e.target.closest('button[data-control]');
  if(b)jobControl(b.dataset.id,b.dataset.control);
});

let pendingConfirm=null;
function askConfirm(opts){
  pendingConfirm=opts;
  $('confirm-title').textContent=opts.title;
  $('confirm-message').textContent=opts.message;
  $('confirm-accept').textContent=opts.acceptLabel;
  $('confirm-dialog').showModal();
}
$('confirm-dialog').addEventListener('close',async()=>{
  const confirmed=$('confirm-dialog').returnValue==='confirm';
  $('confirm-dialog').returnValue='';
  const pending=pendingConfirm;
  pendingConfirm=null;
  if(confirmed&&pending)await pending.onConfirm();
});
function askJobDelete(id){
  const job=lastJobs.find(j=>j.id===id);
  const title=(job?job.title:id)||id;
  const done=job&&job.status==='done';
  askConfirm({
    title:'Delete download',
    message:done
      ?'Remove "'+title+'" from this list? The finished book stays in My books.'
      :'Delete "'+title+'" and its cached chapters? This cannot be undone.',
    acceptLabel:done?'Remove from list':'Delete job & cached chapters',
    onConfirm:async()=>{
      const res=await fetch('/api/jobs/'+encodeURIComponent(id)+'/delete',{method:'POST'});
      await handleJobResponse(res,'delete');
    }
  });
}
function askBookDelete(name){
  const b=lastBooks.find(x=>x.name===name);
  askConfirm({
    title:'Delete book',
    message:'Delete "'+(b?b.title:name)+'" from the server? This cannot be undone.',
    acceptLabel:'Delete book',
    onConfirm:async()=>{
      const res=await fetch('/api/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({name})});
      const d=await res.json().catch(()=>({}));
      if(res.ok&&d.deleted){toast('Book deleted');refresh()}
      else toast(d.error||('Delete failed (HTTP '+res.status+')'));
    }
  });
}
function askClearFinished(doneJobs){
  askConfirm({
    title:'Clear finished downloads',
    message:'Remove '+doneJobs.length+' finished download'+(doneJobs.length===1?'':'s')+' from this list? The books stay in My books.',
    acceptLabel:'Clear finished',
    onConfirm:()=>clearFinished(doneJobs)
  });
}
async function clearFinished(doneJobs){
  let failed=0;
  for(const job of doneJobs){
    try{
      const res=await fetch('/api/jobs/'+encodeURIComponent(job.id)+'/delete',{method:'POST'});
      if(!res.ok)failed++;
    }catch{failed++}
  }
  await refresh();
  const total=doneJobs.length;
  if(failed===0)toast('Cleared '+total+' finished download'+(total===1?'':'s'));
  else toast('Cleared '+(total-failed)+' of '+total+' — some could not be removed');
}
$('clear-finished').addEventListener('click',()=>{
  const doneJobs=lastJobs.filter(isFinished);
  if(doneJobs.length)askClearFinished(doneJobs);
});

function showFsStatus(status){
  const s=String(status??'unknown');
  const el=$('fs-status');
  el.textContent='Status: '+s;
  el.className='muted'+(s==='ok'?' ok-text':s.startsWith('error')?' err-text':'');
}
async function loadSettings(){
  const d=await getJson('/api/settings');
  if(!d)return;
  const fs=d.flaresolverr||{};
  $('fs-enabled').checked=!!fs.enabled;
  $('fs-host').value=fs.host??'';
  $('fs-port').value=fs.port??'';
  showFsStatus(fs.status);
}
async function postSettings(){
  const body={flaresolverr:{enabled:$('fs-enabled').checked,host:$('fs-host').value.trim(),port:Number($('fs-port').value)}};
  const res=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  const d=await res.json().catch(()=>({}));
  if(!res.ok){toast(d.error||('Save failed (HTTP '+res.status+')'));return null}
  return d.flaresolverr||null;
}
$('fs-form').addEventListener('submit',async e=>{
  e.preventDefault();
  const fs=await postSettings();
  if(fs){showFsStatus(fs.status);toast('Settings saved')}
});
$('fs-test').addEventListener('click',async()=>{
  if(!$('fs-form').reportValidity())return;
  const btn=$('fs-test'),pend=$('fs-pending');
  btn.disabled=true;pend.hidden=false;
  showFsStatus('testing…');
  const ctrl=new AbortController();
  const timer=setTimeout(()=>ctrl.abort(),12000);
  try{
    const saved=await postSettings();
    if(!saved)return;
    const res=await fetch('/api/settings/flaresolverr/test',{method:'POST',signal:ctrl.signal});
    const d=await res.json().catch(()=>({}));
    const status=d.flaresolverr?.status??('HTTP '+res.status);
    showFsStatus(status);
    toast(status==='ok'?'FlareSolverr reachable':'FlareSolverr test failed — see status line');
  }catch(err){
    const msg=err.name==='AbortError'?'error: timed out after 12 s (server allows up to 10 s)':'error: '+err.message;
    showFsStatus(msg);
    toast('Test failed — '+msg);
  }finally{
    clearTimeout(timer);btn.disabled=false;pend.hidden=true;
  }
});

async function loadSources(){
  const d=await getJson('/api/sources');
  if(!d)return;
  $('src').innerHTML='<option value="">All providers</option>'+d.sources.filter(s=>s.searchable).map(s=>`<option value="${esc(hostOf(s.url))}">${esc(s.name)}</option>`).join('');
}
let allSources=[];
async function loadSourcesList(){
  const d=await getJson('/api/sources');
  if(!d)return;
  allSources=d.sources||[];
  renderSources();
}
function renderSources(){
  const f=$('src-filter').value.trim().toLowerCase();
  const list=allSources.filter(s=>!f||s.name.toLowerCase().includes(f)||s.url.toLowerCase().includes(f));
  const searchable=allSources.filter(s=>s.searchable).length;
  $('src-count').textContent=list.length+' of '+allSources.length+' providers ('+searchable+' searchable)';
  $('sources').innerHTML=list.length?list.map(s=>{
    const host=hostOf(s.url);
    const action=s.searchable
      ?'<button type="button" class="btn-secondary btn-sm" data-search-host="'+esc(host)+'">Search</button>'
      :'<span class="muted small">paste URL above</span>';
    const flag=s.unhealthy?' <span class="pill unhealthy">unhealthy</span>':'';
    return '<div class="source-row"><div class="source-name">'+esc(s.name)+flag+'</div>'
      +'<div class="muted small">'+esc(host)+'</div>'
      +'<div class="source-action">'+action+'</div></div>';
  }).join(''):'<div class="empty">No providers match the filter.</div>';
}
$('src-filter').addEventListener('input',renderSources);
function searchProvider(host){
  const sel=$('src');
  if([...sel.options].some(o=>o.value===host))sel.value=host;
  selectTab(0,false);
  $('q').focus();
  $('q').scrollIntoView({block:'center',behavior:reduceMotion?'auto':'smooth'});
}
$('sources').addEventListener('click',e=>{
  const b=e.target.closest('button[data-search-host]');
  if(b)searchProvider(b.dataset.searchHost);
});

function jobSignature(list){
  return JSON.stringify(list.map(j=>[j.id,j.status,j.title,j.created,j.fail_reason,j.log,(j.controls||[]).join(','),j.progress&&j.progress.chapters_done,j.progress&&j.progress.chapters_total,isFinished(j)?doneLabel(j):'']));
}
function renderJobsIfChanged(){
  const sig=jobSignature(lastJobs);
  if(sig===lastJobsSig&&$('jobs').querySelector('[data-job]'))return false;
  lastJobsSig=sig;
  renderJobs();
  trackLogs();
  return true;
}
function syncClearFinished(){
  $('clear-finished').hidden=!lastJobs.some(isFinished);
}
async function getJson(path){
  try{
    const res=await fetch(path);
    if(!res.ok)return null;
    return await res.json();
  }catch{
    return null;
  }
}
async function refresh(){
  const focused=focusedControl();
  const lib=await getJson('/api/library');
  if(lib){
    lastBooks=lib.books||[];
    if(libSignature()!==lastLibSig)renderLibrary();
  }
  const jobs=await getJson('/api/jobs');
  if(jobs){
    lastJobs=jobs.jobs||[];
    syncClearFinished();
    if(renderJobsIfChanged())restoreControl(focused);
  }
}
loadSettings();loadSources();loadSourcesList();refresh();setInterval(refresh,5000);

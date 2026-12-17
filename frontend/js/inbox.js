// Уведомления: строятся из задач API, прочитанное хранится в браузере.
const inboxKey='synq.inbox.v1'
function readJSON(key,fallback){
 try{return JSON.parse(localStorage.getItem(key))??fallback}catch{return fallback}
}
function persist(key,value){
 try{localStorage.setItem(key,JSON.stringify(value));return true}
 catch{alert('Не удалось сохранить изменения. Проверьте доступ к хранилищу браузера.');return false}
}
function inbox(){
 const read=readJSON(inboxKey,[])
 return state.tasks.filter(t=>['block','review','late','revision'].includes(t.status)).map(t=>({
  // status в id: смена статуса снова показывает уведомление непрочитанным
  id:'task-'+t.id+'-'+t.status,task:t.id,title:labels[t.status],body:t.title,project:t.project,status:t.status,read:read.includes('task-'+t.id+'-'+t.status),
 }))
}
function readEvents(id){
 const ids=inbox().filter(e=>!id||e.id===id).map(e=>e.id)
 if(!ids.length)return
 persist(inboxKey,[...new Set([...readJSON(inboxKey,[]),...ids])])
}
function notifications(tab){
 const list=inbox()
 const count=list.filter(e=>!e.read).length
 const entries=tab==='new'?list.filter(e=>!e.read):list
 const tabs=['all','new'].map((key,i)=>`<button data-tab="${key}" aria-pressed="${tab===key}">${i?'Новые'+(count?' · '+count:''):'Все'}</button>`).join('')
 const rows=entries.map(e=>{
  const status=['late','review','block','revision','done'].includes(e.status)?e.status:'work'
  return `<a class="event" href="/task/${encodeURIComponent(e.task)}" data-event="${esc(e.id)}">
  <span class="symbol ${status}">${icon(status==='block'?'warning':status==='late'?'time':status==='done'||status==='review'?'check':'bell')}</span>
  <span><b>${esc(e.title)}</b><small>${esc(e.body)}</small><small>Проект «${esc(e.project)}»</small></span>
  ${e.read?'':'<span class="unread" aria-label="Новое"></span>'}</a>`
 }).join('')
 return `<div class="panel-title"><h2>Уведомления</h2>${closeButton()}</div>
 <div class="inbox-tabs">${tabs}${count?'<button data-ui="read">Отметить все прочитанными</button>':''}</div>
 <div class="event-list">${rows||'<div class="caught">'+icon('bell')+'<b>Новых уведомлений нет</b><small>Здесь появятся обновления по поручениям.</small></div>'}</div>
 ${isManager()?'<a class="btn summary-link" href="/morning">Открыть утреннюю сводку</a>':''}`
}

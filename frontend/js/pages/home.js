function attentionCards(list,phone){
 if(!list.length)return ''
 return list.slice(0,3).map((_,slot)=>{
  const index=(attentionOffset+slot)%list.length
  const t=list[index]
  const note=esc(t.reason||(t.deadline?'Срок '+t.due:'Без срока'))
  const dots=list.map((_,position)=>`<button type="button" class="dot" data-step="${position-slot}" aria-label="Поручение ${position+1} из ${list.length}" aria-pressed="${position===index}"></button>`).join('')
  const controls=list.length>1?`<button type="button" class="card-next" data-step="${attentionOffset+1}" aria-label="Следующее поручение">›</button><div class="dots" aria-label="Выбор поручения">${dots}</div>`:''
  return `<article class="card" data-slot="${slot}"><a class="card-content" href="/task/${t.id}">${badge(t.status,labels[t.status])}<b>${esc(t.title)}</b><small>${note}</small></a>${controls}</article>`
 }).join('')
}
let employeeFilter=-1
function timeLeft(t){
 if(t.status==='block')return 'Ждём ответа'
 if(!t.deadline)return 'Без срока'
 const min=(new Date(t.deadline).getTime()-Date.now())/60000
 if(min<=0)return 'Срок истёк'
 if(min>2880)return 'Осталось '+Math.floor(min/1440)+' дн.'
 return Math.floor(min/60)+' ч '+Math.floor(min%60)+' мин'
}
function employeeHome(){
 const list=state.tasks.filter(t=>t.status!=='done').sort((a,b)=>(a.deadline||'9999').localeCompare(b.deadline||'9999'))
 const filters=[
  ['На доработку','revision',t=>t.status==='revision'],
  ['Горит сегодня','late',t=>t.status==='late'||(t.deadline&&new Date(t.deadline).toDateString()===new Date().toDateString())],
  ['Приостановлены','block',t=>t.status==='block'],
  ['В работе','work',t=>t.status==='work'||t.status==='late'],
 ]
 const shown=employeeFilter<0?list:list.filter(filters[employeeFilter][2])
 const revisions=shown.filter(t=>t.status==='revision')
 const other=shown.filter(t=>t.status!=='revision')
 const today=new Date().toLocaleDateString('ru',{weekday:'long',day:'numeric',month:'long',timeZone:'Europe/Kaliningrad'})
 return heading('Мой фокус',today[0].toUpperCase()+today.slice(1)+' · Активных поручений — '+list.length)+
 `<div class="stats">${filters.map(([label,cls,test],i)=>`<button type="button" data-emp-filter="${i}" aria-pressed="${employeeFilter===i}" class="${employeeFilter<0&&i===0&&revisions.length?'accent':employeeFilter===i?'accent':''}">${label}${badge(cls,list.filter(test).length)}</button>`).join('')}</div>`+
 (employeeFilter>=0?'<button type="button" class="link" data-emp-reset="1">Сбросить фильтр ×</button>':'')+
 (revisions.length?'<h2>Сначала исправить</h2>'+revisions.map(t=>`<article class="revision-card"><div><div class="meta">${badge(t.status)}<span>${esc(t.project)} · ${esc(t.due)}</span></div><h3>${esc(t.title)}</h3><small>${esc(t.comment||'Есть замечания руководителя')}</small></div><button type="button" class="btn blue" data-go="task/${t.id}">Сдать исправление</button></article>`).join(''):'')+
 (other.length?'<h2>Следующие задачи</h2>'+other.map(t=>`<a class="focus-row" href="/task/${t.id}"><div><strong>${esc(t.title)}</strong><small>${esc(t.project)}</small></div>${badge(t.status)}<span>${esc(t.due)}</span><b class="${t.status==='block'||t.status==='late'?'warm':'cool'}">${timeLeft(t)}</b><span>›</span></a>`).join(''):'')+
 (!shown.length?`<section class="empty"><h2>${list.length?'Нет подходящих задач':'Всё готово'}</h2><a class="link" href="/tasks">Все задачи и архив →</a></section>`:'')
}
function managerHome(){
 const phone=isPhone()
 const list=attentionTasks()
 const cards=attentionCards(list,phone)
 const title=heading('Обзор',phone?clockLabel('long'):'Что требует внимания команды сегодня',phone?'':newButton())
 return (phone?title.replace('<p>','<p data-clock="long">'):title)+
 (cards?'<h2>Требуют внимания</h2><section class="cards">'+cards+'</section>':'')+
 '<h2>Все поручения</h2>'+(phone?taskRows(state.tasks.slice(0,1))+button('Открыть список','tasks'):
 filters(state.tasks,true)+taskRows(filtered(state.tasks),true)+'<p class="updated" data-clock="updated">'+clockLabel('updated')+'</p>')
}
function bindEmployeeHome(){
 document.querySelectorAll('[data-emp-filter]').forEach(el=>el.onclick=()=>{
  const index=Number(el.dataset.empFilter)
  employeeFilter=employeeFilter===index?-1:index
  render()
 })
 const reset=document.querySelector('[data-emp-reset]')
 if(reset)reset.onclick=()=>{employeeFilter=-1;render()}
}
function bindPage(){
 if(!isManager())bindEmployeeHome()
}
function home(){
 if(!isManager())return employeeHome()
 return managerHome()
}

function pageSection(){
 return 'home'
}
function pageContent(){
 return home()
}

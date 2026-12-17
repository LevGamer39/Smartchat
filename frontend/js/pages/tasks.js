const initialParams=new URLSearchParams(location.search)
const initialTab=initialParams.get('tab')
let empTab=['active','review','done','groups'].includes(initialTab)?initialTab:'active',empProject=initialParams.get('project')||'',empQuery=''
function employeeTasks(){
 const tabs={active:'Активные',review:'Ждут приёмки',done:'Принятые',groups:'По проектам'}
 if(!Object.hasOwn(tabs,empTab))empTab='active'
 const projectNames=[...new Set(state.tasks.map(t=>t.project).filter(Boolean))]
 const list=state.tasks.filter(t=>{
  if(empProject&&t.project!==empProject)return false
  if(empQuery&&!t.title.toLowerCase().includes(empQuery.toLowerCase().trim()))return false
  if(empTab==='groups')return true
  if(empTab==='active')return !['review','done'].includes(t.status)
  return t.status===empTab
 })
 function result(t){
  const sub=t.submissions.at(-1)
  if(sub?.download_url)return `<button type="button" class="link" data-download="${esc(sub.download_url)}" data-name="${esc(sub.file_name||'result')}">${esc(sub.file_name||'Результат')} ↓</button>`
  if(t.submitted_file)return `<a class="link" href="/document?task=${t.id}">${esc(t.submitted_file)} ↓</a>`
  return badge(t.status)
 }
 function table(items,archive=false){
  return `<div class="table-row head"><span>Поручение</span><span>Проект</span><span>${archive?'Принято':'Срок'}</span><span>${archive?'Результат':'Статус'}</span></div>`+
   items.map(t=>`<div class="table-row"><a href="/task/${t.id}"><strong>${esc(t.title)}</strong></a><span>${esc(t.project)}</span><span>${esc(archive?shortDateTime(t.updated_at):t.due)}</span>${archive?result(t):badge(t.status)}</div>`).join('')
 }
 const body=!list.length?'<div class="empty"><h2>Ничего не найдено</h2><p>Измените запрос или выберите другой фильтр.</p></div>':
  empTab==='groups'
   ?projectNames.map(name=>{const items=list.filter(t=>t.project===name);return items.length?`<h2>${esc(name)}</h2>`+table(items,true):''}).join('')
   :table(list,empTab==='done')
 return heading('Все задачи и архив','Мои поручения и совместная работа')+
  `<div class="pair"><label>Поиск по названию<input type="search" name="emp-query" placeholder="Найти задачу" value="${esc(empQuery)}"></label><label>Проект<select name="emp-project"><option value="">Все проекты</option>${projectNames.map(p=>`<option ${p===empProject?'selected':''}>${esc(p)}</option>`).join('')}</select></label></div>`+
  `<div class="tabs">${Object.entries(tabs).map(([id,label])=>`<button type="button" data-emp-tab="${id}" class="${empTab===id?'selected':''}">${label}</button>`).join('')}</div>`+
  `<section id="emp-results">${body}</section>`
}
function bindEmployeeTasks(){
 const q=document.querySelector('[name="emp-query"]')
 const p=document.querySelector('[name="emp-project"]')
 if(q)q.oninput=()=>{empQuery=q.value;const pos=q.selectionStart;render();const next=document.querySelector('[name="emp-query"]');next.focus();next.setSelectionRange(pos,pos)}
 if(p)p.onchange=()=>{empProject=p.value;render()}
 document.querySelectorAll('[data-emp-tab]').forEach(el=>el.onclick=()=>{empTab=el.dataset.empTab;render()})
}
function bindPage(){
 if(!isManager())bindEmployeeTasks()
}
function backlog(){
 if(!isManager())return employeeTasks()
 const phone=isPhone(),search=route==='search',block=phone&&filter==='block'
 const sub=search?'Результаты поиска':phone?(block?'С препятствиями':'Общий список команды'):'Все поручения команды'
 const toolbar=phone?(block?button('Все поручения','tasks','blue'):newButton()):`<form id="search" class="actions">
 <input type="search" name="query" aria-label="Поиск по названию" placeholder="Поиск по названию" value="${esc(query)}">
 ${search?button('Сбросить','tasks'):button(esc(project||'Все проекты')+' &nbsp;▾','choose')}</form>`
 return heading('Поручения',sub,phone||search?'':newButton())+toolbar+(!search&&!block?filters(state.tasks):'')+
 '<section id="results">'+taskRows(['error','empty'].includes(route)?[]:filtered(state.tasks),false,route==='error')+'</section>'
}

function pageSection(){
 return 'tasks'
}
function pageContent(){
 return backlog()
}

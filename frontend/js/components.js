function shell(section,content){
 const phone=isPhone(),bot=route.startsWith('bot/')
 const keys=phone?(isManager()?['home','tasks','team','mine']:['home','tasks','personal']):Object.keys(nav)
 const links=keys.map(id=>
  `<a href="/${id}" ${section===id?'aria-current="page"':''}>${nav[id]}</a>`).join('')
 const bar=`<nav aria-label="Основные разделы" style="width: 100%;">${links}</nav>`
 const tools=`<div class="tools">${toolButtons()}</div><section id="flyout" aria-label="Меню" tabindex="-1"></section>`
 const header=phone?`<header><button class="sections" data-panel="sections" aria-label="Меню разделов" aria-expanded="false" aria-controls="flyout">${icon('menu')} Договорённости</button>${tools}</header>`:
 `<header><time data-clock="short">${clockLabel('short')}</time>${bar}${tools}</header>`
 return `<div class="${phone?'phone':'desktop'} ${bot?'bot':''} ${!isManager()?'employee':''} ${route==='home'?'focus':''}">${header}<main>${content}</main>${phone&&!bot?'<footer>'+bar+'</footer>':''}</div>`
}
function table(headers,rows,kind='',empty=''){
 return `<div class="table ${kind}"><table><thead><tr>${headers.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>
 ${rows.map(([link,...cells])=>`<tr ${link?'data-go="'+link+'"':''}>${cells.map((c,i)=>`<td>${i===0&&link?'<a href="/'+link+'">'+c+'</a>':c}</td>`).join('')}</tr>`).join('')}
 </tbody></table>${empty}</div>`
}
function taskRows(list,focus=false,failed=false){
 const empty=failed?`<div class="empty">Не удалось загрузить поручения${button('Повторить','tasks','blue')}</div>`:
 !list.length?'<div class="empty">На текущий момент всё разобрано</div>':''
 const rows=list.map(t=>{
  const tag=badge(t.status,labels[t.status])
  const statusTag=isManager()&&t.next_statuses?.length
   ? `<button type="button" class="status-button" aria-label="Статус · ${esc(t.title)}" data-go="status:${esc(t.id)}">${tag}</button>`
   : tag
  if(isPhone())return `<article class="row" data-go="task/${t.id}"><a href="/task/${t.id}">${esc(t.title)}</a><small>${esc(t.owner)} · ${esc(t.due)}</small>${statusTag}<i>›</i></article>`
  return ['task/'+t.id,esc(t.title)+(t.status==='block'&&t.reason?'<small>'+esc(t.reason)+'</small>':''),esc(t.project),esc(t.owner),esc(t.due),statusTag]
 })
 return isPhone()?rows.join('')+empty:table(['Поручение','Проект','Исполнитель','Срок','Статус'],rows,'tasks',empty)
}
function filters(list,focus=false){
 const choices={all:'Все',block:'Приостановлены',review:'На приёмке',late:focus?'Срок сегодня':'Просрочено'}
 if(isPhone())delete choices.late
 return '<div class="filters">'+Object.entries(choices).map(([k,label])=>{
  const count=focus?' '+list.filter(t=>k==='all'||t.status===k).length:''
  return `<button data-filter="${k}" aria-pressed="${filter===k}">${label+count}</button>`
 }).join('')+'</div>'
}
function filtered(items){
 const q=query.toLowerCase().trim().replace(/смета/g,'смет')
 return items.filter(t=>(filter==='all'||t.status===filter)&&(!project||project===t.project)&&t.title.toLowerCase().includes(q))
}
function notFound(){
 return heading('404')+'<div class="box missing"><h2>Страница не найдена</h2>Возможно, ссылка устарела или страница была перемещена.'+button('На обзор','home','blue')+'</div>'
}
function directory(type){
 const team=type==='team',choose=type==='choose'
 const headers=choose?['Проект','Активные поручения']:team?['Сотрудник','В работе','Ждут приёмки','Риски']:['Проект','Активные поручения','На приёмке','Требуют внимания']
 const entries=team
  ?state.team.map(member=>({key:member.id,name:member.full_name}))
  :state.projects.map(item=>({key:item.id,name:item.name}))
 const rows=entries.map(entry=>{
  const items=active().filter(t=>String(team?t.owner_id:t.project_id)===String(entry.key))
  const count=s=>items.filter(t=>t.status===s).length
  const risk=[count('block')?count('block')+' препятствие':'',count('late')?count('late')+' просрочено':''].filter(Boolean).join(' · ')
  const n=items.length-(team?count('review'):0)
  const link=choose?'tasks?project='+encodeURIComponent(entry.name):type+'/'+entry.key
  if(isPhone()){
   const info=[n?n+(n===1?' поручение в работе':' поручения'):'',count('review')?count('review')+' на приёмке':'',risk].filter(Boolean).join(' · ')
   return `<a class="row" href="/${link}">${esc(entry.name)}<small>${info||'—'}</small><i>›</i></a>`
  }
  const cells=choose?[esc(entry.name),n]:[esc(entry.name),n||'—',count('review')||'—',risk||'—']
  cells[cells.length-1]+='<i>›</i>'
  return [link,...cells]
 })
 const sub=choose?'Выберите проект':team?(isPhone()?'Активные поручения и риски':'Загрузка команды и поручения с риском'):'Поручения по проектам'
 return heading(choose?'Поручения':nav[type],sub)+(isPhone()?rows.join(''):table(headers,rows,type))
}

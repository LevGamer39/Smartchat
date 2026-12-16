function about(t){
 return '<aside class="box"><h2>О поручении</h2>'+[['Исполнитель',t.owner||'—'],['Проект',t.project],['Срок',t.due],['Ожидаемый результат',t.expected_result||'—']].map(([k,v])=>'<small>'+k+'</small><b>'+esc(v)+'</b>').join('')+'</aside>'
}
function historyBlock(t){
 const events=(t.events||[]).slice().reverse()
 if(!events.length)return ''
 return '<section class="history"><h2>История</h2>'+events.map(event=>{
  const when=shortDateTime(event.created_at)
  return '<p>'+esc(when+(event.author?' · '+event.author:'')+' · '+event.text)+'</p>'
 }).join('')+'</section>'
}
const BACKEND_STATUS={work:'in_progress',late:'in_progress',block:'blocked',review:'pending_acceptance',revision:'revision',done:'done'}
const NEXT_STATUSES={in_progress:['blocked','pending_acceptance'],blocked:['in_progress','pending_acceptance'],pending_acceptance:['done','revision'],revision:['pending_acceptance','in_progress'],done:[]}
const STATUS_TITLES={in_progress:'В работе',blocked:'Есть препятствие',pending_acceptance:'На приёмке',revision:'На доработке',done:'Принято'}
function statusEditor(t,tag){
 const current=BACKEND_STATUS[t.status]||'in_progress'
 const next=NEXT_STATUSES[current]||[]
 if(!next.length)return ''
 const options=next.map(status=>`<option value="${status}">${STATUS_TITLES[status]}</option>`).join('')
 return `<form id="task-status" class="status-editor">
  <div class="status-controls">
   ${tag}
   <select name="status" aria-label="Статус поручения" required>${options}</select>
   <button type="submit" class="btn blue">Подтвердить</button>
  </div>
  <p id="status-result" role="status"></p>
 </form>`
}
function reviewCard(t){
 const events=(t.events||[]).filter(event=>!event.text.startsWith('Статус:')&&event.text!=='Поручение создано')
 const last=events.at(-1)
 return `<section class="compare"><div><h2>Ожидали</h2><p>${esc(t.expected_result||'—')}</p></div>
 <div><h2>Получили</h2>${fileLink(t)}${t.submitted_result?'<small>'+esc(t.submitted_result)+'</small>':''}</div>
 ${last?'<small>'+esc(t.owner)+', '+clock.format(new Date(last.created_at))+'<br>«'+esc(last.text)+'».</small>':''}</section>
 <div class="actions">${button(isPhone()?'Принять':'Принять результат','accept','blue')+button('На доработку','revision')}</div>`
}
function detail(t){
 if(!t)return notFound()
 const phone=isPhone(),tag=badge(t.status,t.status==='block'?'Приостановлен':labels[t.status])
 const sub=t.project+(t.owner?' · '+t.owner:'')
 const editor=statusEditor(t,tag)
 let body
 if(t.status==='review'){
  body=reviewCard(t)
 }else if(t.status==='block'){
  const events=(t.events||[]).filter(event=>!event.text.startsWith('Статус:')&&event.text!=='Поручение создано')
  const quote=events.at(-1)?'<div class="quote"><span>Комментарий · '+clock.format(new Date(events.at(-1).created_at))+'</span>«'+esc(events.at(-1).text)+'»</div>':''
  body='<section class="issue"><h2>'+esc(t.reason||'Есть препятствие')+'</h2>'+(t.description?'<p>'+esc(t.description)+'</p>':'')+quote+
   '<div class="actions">'+button('Продолжить работу','approve','blue')+button('Уточнить','clarify')+'</div></section>'+historyBlock(t)
 }else if(t.status==='revision'){
  body='<h2>Замечания к результату</h2><p>«'+esc(t.comment||'')+'»</p>'+historyBlock(t)+button('К приёмке','review','blue')
 }else if(t.status==='done'){
  body=tag+'<h2>Результат принят</h2><p>Поручение закрыто и осталось в истории.</p>'+fileLink(t)+historyBlock(t)+button('К поручениям','tasks','blue')
 }else{
  body=(t.description?'<p>'+esc(t.description)+'</p>':'')+historyBlock(t)+button('К поручениям','tasks')
 }
 return heading(t.title,sub)+'<div class="detail"><div>'+editor+body+'</div>'+(phone?'':about(t))+'</div>'
}

function pageSection(){
 const t=task(route.split('/')[1])
 if(!t)return 'tasks'
 if(isPhone())return 'tasks'
 if(t.status==='review')return 'review'
 if(state.user&&t.owner===state.user.full_name)return 'mine'
 return 'tasks'
}
function pageContent(){
 return detail(task(route.split('/')[1]))
}

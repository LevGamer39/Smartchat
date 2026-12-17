function about(t){
 return '<aside class="box"><h2>О поручении</h2>'+[
  ['Постановщик',t.author||'—'],
  ['Исполнитель',t.owner||'—'],
  ['Проект',t.project||'—'],
  ['Срок',t.due],
  ['Ожидаемый результат',t.expected_result||'—'],
 ].map(([k,v])=>'<small>'+k+'</small><b>'+esc(v)+'</b>').join('')+'</aside>'
}
function historyBlock(t){
 const events=(t.events||[]).slice().reverse()
 if(!events.length)return ''
 return '<section class="history"><h2>История</h2>'+events.map(event=>{
  const when=shortDateTime(event.created_at)
  return '<p>'+esc(when+(event.author?' · '+event.author:'')+' · '+event.text)+'</p>'
 }).join('')+'</section>'
}
function managerStatusEditor(t,tag){
 const next=t.next_statuses||[]
 if(!next.length)return tag
 const options=next.map(status=>`<option value="${status}">${rawStatusLabels[status]||status}</option>`).join('')
 return `<form id="task-status" class="status-editor">
  <div class="status-controls">
   ${tag}
   <select name="status" aria-label="Статус поручения" required><option value="" selected disabled>Выберите статус</option>${options}</select>
   <button type="submit" class="btn blue">Подтвердить</button>
  </div>
  <p id="status-result" role="status"></p>
 </form>`
}
function submissionList(t){
 const items=(t.submissions||[]).slice().reverse()
 const legacy=!items.length&&t.submitted_file?`<section class="card version"><small>${esc(t.submitted_result||'Результат')}</small><a class="file" href="/document?task=${t.id}">${esc(t.submitted_file)}<img src="/assets/open.png" alt=""></a></section>`:''
 if(!items.length&&!legacy)return ''
 return '<h2>Результат</h2>'+items.map((sub,i)=>`<section class="card version">
  <small>Версия ${items.length-i} · ${esc(shortDateTime(sub.created_at))}${sub.author?' · '+esc(sub.author):''}</small>
  ${sub.comment?'<p>'+esc(sub.comment)+'</p>':''}
  ${sub.link?`<a class="link" href="${esc(sub.link)}" target="_blank" rel="noopener noreferrer">${esc(sub.link)} ↗</a>`:''}
  ${sub.download_url?`<button type="button" class="link" data-download="${esc(sub.download_url)}" data-name="${esc(sub.file_name||'result')}">${esc(sub.file_name||'Файл')} ↓</button>`:''}
 </section>`).join('')+legacy
}
function deadlineNotice(t){
 if(!t.requested_deadline)return ''
 const when=dueLabel(t.requested_deadline)
 if(isManager()){
  return `<div class="notice review"><b>Запрос на перенос · ${esc(when)}</b><p>${esc(t.request_reason||'')}</p>
   <div class="actions"><button type="button" class="btn blue" data-deadline="approve">Согласовать перенос</button><button type="button" class="btn" data-deadline="reject">Отклонить</button></div></div>`
 }
 return `<div class="notice review"><b>Перенос запрошен</b><p>Запрос на ${esc(when)} отправлен. Действует прежний срок.</p><p>${esc(t.request_reason||'')}</p></div>`
}
function reviewCard(t){
 const last=(t.submissions||[]).at(-1)
 const payload=last?.comment||t.submitted_result||''
 return `<section class="compare"><div><h2>Ожидали</h2><p>${esc(t.expected_result||'—')}</p></div>
 <div><h2>Получили</h2>${fileLink(t)}${last?.link?`<a class="link" href="${esc(last.link)}" target="_blank" rel="noopener noreferrer">${esc(last.link)} ↗</a>`:''}${payload?'<small>'+esc(payload)+'</small>':''}</div></section>
 <div class="actions">${button(isPhone()?'Принять':'Принять результат','accept','blue')+button('На доработку','revision')}</div>`
}
function managerDetail(t,editor,tag){
 const sub=t.project+(t.owner?' · '+t.owner:'')
 let body
 if(t.status==='review'){
  body=editor+reviewCard(t)
 }else if(t.status==='block'){
  const quote=t.reason?'<div class="quote"><span>Причина</span>«'+esc(t.reason)+'»</div>':''
  body=editor+'<section class="issue"><h2>Приостановлено</h2><p>'+(t.description?esc(t.description):'Исполнитель сообщил о препятствии.')+'</p>'+quote+
   '<div class="actions">'+button('Продолжить работу','approve','blue')+button('Уточнить','clarify')+'</div></section>'+historyBlock(t)
 }else if(t.status==='revision'){
  body=editor+'<h2>Замечания к результату</h2><p>«'+esc(t.comment||'')+'»</p>'+historyBlock(t)
 }else if(t.status==='done'){
  body=tag+'<h2>Результат принят</h2><p>Поручение закрыто и осталось в истории.</p>'+submissionList(t)+historyBlock(t)+button('К поручениям','tasks','blue')
 }else{
  body=editor+(t.description?'<p>'+esc(t.description)+'</p>':'')+submissionList(t)+historyBlock(t)+button('К поручениям','tasks')
 }
 return heading(t.title,sub)+'<div class="detail"><div>'+deadlineNotice(t)+body+'</div>'+about(t)+'</div>'
}
function employeeDetail(t,tag){
 const actions=[]
 if(!['review','done'].includes(t.status)){
  actions.push(`<button type="button" class="btn blue" data-go="send">${t.status==='revision'?'Сдать исправление':'Сдать результат'}</button>`)
  if(t.status!=='block')actions.push('<button type="button" class="btn" data-go="block">Есть препятствие</button>')
  if(!t.requested_deadline)actions.push('<button type="button" class="btn" data-go="move">Запросить перенос</button>')
 }
 if(t.status!=='done')actions.push('<button type="button" class="btn" data-go="ask">Задать вопрос</button>')
 const notices=[
  t.status==='revision'?'<div class="notice block"><b>Замечания руководителя</b><p>«'+esc(t.comment||'')+'»</p></div>':'',
  t.status==='block'?'<div class="notice block"><b>Приостановлено</b><p>'+esc(t.reason||'Ждём ответа от руководителя')+'</p></div>':'',
  t.status==='review'?'<div class="notice review"><b>На приёмке</b><p>Ждём решения руководителя.</p></div>':'',
  deadlineNotice(t),
  t.status==='done'?'<div class="notice done"><b>Результат принят</b><p>Поручение закрыто · '+esc(shortDateTime(t.updated_at))+'</p></div>':'',
 ].join('')
 const goal='<div class="card goal"><h3>Что ждут на выходе</h3>'+esc(t.expected_result||'—')+'</div>'
 const buttons=actions.length?`<div class="actions" style="margin-top:1rem">${actions.join('')}</div>`:''
 const archive=t.status==='done'?'<div class="actions" style="margin-top:1rem">'+button('К архиву','tasks?tab=done')+'</div>':''
 return heading(t.title,t.project+(t.owner?' · '+t.owner:''))+tag+
  `<div class="detail"><div>${goal}${notices}<h2>Результат</h2>${submissionList(t).replace(/^<h2>Результат<\/h2>/,'')||'<small>Нет отправленных версий</small>'}${buttons}<h2>История</h2>${historyBlock(t).replace(/^<section class="history"><h2>История<\/h2>/,'').replace(/<\/section>$/,'')}${archive}</div>${about(t)}</div>`
}
function detail(t){
 if(!t)return notFound()
 const phone=isPhone()
 const tag=badge(t.status,t.status==='block'?'Приостановлено':labels[t.status])
 if(!isManager())return employeeDetail(t,tag)
 const editor=managerStatusEditor(t,tag)
 return managerDetail(t,editor,tag)
}
function pageSection(){
 const t=task(route.split('/')[1])
 if(!t||!isManager())return 'tasks'
 return t.status==='review'?'review':'tasks'
}
function pageContent(){
 return detail(task(route.split('/')[1]))
}

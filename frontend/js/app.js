const route=location.pathname.slice(1).replace(/\/$/,'')
const params=new URLSearchParams(location.search)
let attentionOffset=0
let filter=['block','late','review'].includes(params.get('filter'))?params.get('filter'):'all'
let project=''
let query=''

function managerOnlyRoute(){
 return ['review','mine','new','choose','team','projects','morning','demo','clarify','revision'].includes(route)||route.startsWith('team/')||route.startsWith('projects/')
}
function render(){
 openPanel=''
 const guarded=!isManager()&&managerOnlyRoute()
 const content=guarded?roleDenied():pageContent()
 app.innerHTML=shell(guarded?'home':pageSection(),content)
 document.title=app.querySelector('h1').textContent+' · Договорённости'
 if(typeof bindPage==='function')bindPage()
}
function go(path){
 location.assign('/'+path)
}
function showError(error){
 popup.className=''
 popup.innerHTML='<h2>Не получилось</h2><p>'+esc(error.message)+'</p>'+button('Закрыть','close')
 if(!popup.open)popup.showModal()
}
async function reload(){
 await bootstrap()
 render()
 refreshClocks()
}
async function changeStatus(status,comment){
 const id=route.split('/')[1]||params.get('task')
 const t=task(id)
 if(!t)return
 try{
  await api('/tasks/'+t.id+'/status',{method:'POST',body:{status,comment}})
  if(popup.open)popup.close()
  await reload()
 }catch(error){
  showError(error)
 }
}
function openStatusModal(t){
 const options=(t.next_statuses||[]).map(status=>`<option value="${status}">${rawStatusLabels[status]||status}</option>`).join('')
 if(!options)return
 modal('Изменить статус',`<p>${esc(t.title)}</p>
  <form data-task-form="status" data-task="${esc(t.id)}">
   <label>Статус поручения<select name="status" required><option value="" selected disabled>Выберите статус</option>${options}</select></label>
   <div role="alert"></div>
   <div class="buttons"><button type="submit" class="btn blue">Подтвердить</button><button type="button" class="btn" data-ui="cancel">Отмена</button></div>
  </form>`)
}
function openTaskAction(kind){
 const t=task(route.split('/')[1])
 if(!t)return
 const title=kind==='send'?(t.status==='revision'?'Сдать исправление':'Сдать результат'):{block:'Есть препятствие',move:'Запросить перенос',ask:'Задать вопрос'}[kind]
 let fields=''
 if(kind==='send'){
  fields=`<label class="drop">＋ Выбрать файл или фото<small>Или перетащите сюда · до 20 МБ</small><input type="file" name="file"></label>
   <label>Ссылка<input type="url" name="link" placeholder="https://"></label>
   <label>Комментарий или отчёт<textarea name="comment" maxlength="3000"></textarea></label>`
 }else if(kind==='move'){
  const base=t.deadline?Math.max(Date.now(),new Date(t.deadline).getTime()):Date.now()
  fields=`<p>Действующий срок · ${esc(t.due)}</p>
   <label>Новый срок<input type="datetime-local" name="deadline" required min="${nowInput()}" value="${localInput(new Date(base+86400000))}"></label>
   <label>Причина переноса<textarea name="reason" maxlength="2000" required></textarea></label>`
 }else{
  const label=kind==='block'?'Что мешает продолжить?':'Вопрос постановщику'
  fields=`<p>${esc(t.title)} · ${esc(t.project)}</p><label>${label}<textarea name="comment" maxlength="2000" required></textarea></label>`
 }
 modal(title,`<form data-task-action="${kind}" data-task="${esc(t.id)}">${fields}<div role="alert"></div>
  <div class="buttons"><button type="submit" class="btn blue">${kind==='send'?title:'Отправить'}</button><button type="button" class="btn" data-ui="cancel">Отмена</button></div></form>`)
 if(kind==='send'){
  const form=popup.querySelector('form'),drop=form.querySelector('.drop'),input=form.querySelector('[name="file"]')
  drop.addEventListener('dragover',event=>event.preventDefault())
  drop.addEventListener('drop',event=>{event.preventDefault();input.files=event.dataTransfer.files})
 }
}
function openDeadlineDecision(approve){
 const t=task(route.split('/')[1])
 if(!t)return
 modal(approve?'Согласовать перенос':'Отклонить перенос',`<p>${esc(t.title)} · новый срок ${esc(dueLabel(t.requested_deadline))}</p>
  <form data-task-action="deadline" data-task="${esc(t.id)}" data-approve="${approve}">
   <label>Комментарий<input name="comment" maxlength="2000"></label>
   <div role="alert"></div>
   <div class="buttons"><button type="submit" class="btn blue">${approve?'Согласовать':'Отклонить'}</button><button type="button" class="btn" data-ui="cancel">Отмена</button></div>
  </form>`)
}
function action(path){
 if(path.startsWith('status:')){
  const t=task(path.slice(7))
  if(t)openStatusModal(t)
  return
 }
 if(['send','block','move','ask'].includes(path)){
  openTaskAction(path)
  return
 }
 popup.close()
 const id=route.split('/')[1]||params.get('task')
 switch(path){
  case 'close':return
  case 'logout':clearToken();return location.replace('/login')
  case 'accept':return changeStatus('done')
  case 'approve':return changeStatus('in_progress')
  case 'revision':return go('revision?task='+id)
  case 'clarify':return go('clarify?task='+id)
  default:go(path)
 }
}
popup.addEventListener('submit',async event=>{
 const form=event.target
 const actionName=form.dataset.taskAction
 const statusForm=form.dataset.taskForm==='status'
 if(!actionName&&!statusForm)return
 event.preventDefault()
 if(!form.reportValidity())return
 const id=form.dataset.task
 const alert=form.querySelector('[role=alert]')
 const fail=message=>{if(alert)alert.textContent=message;else alert?.focus()}
 try{
  if(statusForm){
   const status=form.elements.status.value
   if(!status)return
   if(status==='revision'){popup.close();return go('revision?task='+id)}
   return await changeStatus(status)
  }
  if(actionName==='send'){
   const file=form.elements.file.files[0]
   const link=form.elements.link.value.trim()
   const comment=form.elements.comment.value.trim()
   if(!file&&!link&&!comment)return fail('Добавьте файл, ссылку или отчёт.')
   if(file&&file.size>20*1024*1024)return fail('Файл больше 20 МБ')
   const body=new FormData()
   if(comment)body.append('comment',comment)
   if(link)body.append('link',link)
   if(file)body.append('file',file)
   await api('/tasks/'+id+'/result',{method:'POST',body})
   popup.close()
   await reload()
   notice('Отправлено на приёмку','Результат сохранён. Решение за руководителем.')
   return
  }
  if(actionName==='block'){
   const comment=form.elements.comment.value.trim()
   if(!comment)return fail('Опишите, что мешает продолжить.')
   await api('/tasks/'+id+'/status',{method:'POST',body:{status:'blocked',comment}})
   popup.close();await reload();return
  }
  if(actionName==='ask'){
   const comment=form.elements.comment.value.trim()
   if(!comment)return fail('Напишите вопрос.')
   await api('/tasks/'+id+'/status',{method:'POST',body:{comment}})
   popup.close();await reload();return
  }
  if(actionName==='move'){
   const raw=form.elements.deadline.value
   const reason=form.elements.reason.value.trim()
   if(!raw)return fail('Выберите дату и время.')
   if(!reason)return fail('Укажите причину переноса.')
   const target=new Date(raw)
   const currentTask=task(id)
   if(target<=new Date())return fail('Новый срок должен быть позже текущего времени.')
   if(currentTask?.deadline&&target<=new Date(currentTask.deadline))return fail('Новый срок должен быть позже действующего срока.')
   await api('/tasks/'+id+'/deadline-request',{method:'POST',body:{deadline:target.toISOString(),reason}})
   popup.close();await reload();return
  }
  if(actionName==='deadline'){
   const comment=form.elements.comment.value.trim()
   await api('/tasks/'+id+'/deadline-decision',{method:'POST',body:{approve:form.dataset.approve==='true',comment:comment||null}})
   popup.close();await reload();return
  }
 }catch(error){
  if(alert)alert.textContent=error.message
  else showError(error)
 }
})
document.addEventListener('click',event=>{
 const download=event.target.closest('[data-download]')
 if(download){
  event.preventDefault()
  downloadFile(download.dataset.download,download.dataset.name).catch(showError)
  return
 }
 const deadline=event.target.closest('[data-deadline]')
 if(deadline){
  event.preventDefault()
  openDeadlineDecision(deadline.dataset.deadline==='approve')
  return
 }
 const target=event.target.closest('[data-step],[data-filter],[data-go],a')
 if(!target||target.tagName==='A')return
 event.preventDefault()
 if(target.hasAttribute('data-step')){
  const cards=target.closest('.cards')
  const slot=target.closest('.card').dataset.slot
  const list=attentionTasks()
  const step=Number(target.dataset.step)
  attentionOffset=((step%list.length)+list.length)%list.length
  cards.innerHTML=attentionCards(list,isPhone())
  const focusSelector=target.matches('.dot')?'.dot[aria-pressed=true]':'.card-next'
  cards.querySelector('[data-slot="'+slot+'"] '+focusSelector)?.focus({preventScroll:true})
 }else if(target.dataset.filter){
  filter=target.dataset.filter
  if(['empty','error'].includes(route))return go('tasks?filter='+filter)
  if(route==='tasks'){
   const url=new URL(location.href)
   url.searchParams.set('filter',filter)
   history.replaceState(null,'',url)
  }
  render()
  app.querySelector('[aria-pressed=true]')?.focus({preventScroll:true})
 }else action(target.dataset.go)
})
app.addEventListener('input',event=>{
 const field=event.target
 field.setCustomValidity?.('')
 if(field.name==='query'){
  query=field.value
  document.querySelector('#results').innerHTML=taskRows(filtered(active()))
 }
 if(field.form?.id==='task-status')app.querySelector('#status-result').textContent=''
 if(field.form?.id==='revision'){
  state.draft=field.value
  sessionStorage.setItem('smartchat.revision',field.value)
 }
})
app.addEventListener('submit',async event=>{
 if(event.defaultPrevented)return
 event.preventDefault()
 const form=event.target
 for(const field of form.querySelectorAll('[required]')){
  if(!field.value.trim()){field.setCustomValidity('Заполните поле');field.reportValidity();return}
 }
 const values=Object.fromEntries([...new FormData(form)].map(([k,v])=>[k,v.trim()]))
 const id=params.get('task')
 try{
  switch(form.id){
   case 'search':return go(values.query?'search?q='+encodeURIComponent(values.query):'tasks')
   case 'create':{
    await api('/tasks',{method:'POST',body:{
     name:values.name,
     description:values.description||null,
     employee_id:values.employee_id||null,
     project_id:values.project_id,
     deadline:values.deadline?new Date(values.deadline).toISOString():null,
     expected_result:values.expected_result||null,
    }})
    return go('tasks')
   }
   case 'clarify':
    await api('/tasks/'+id+'/status',{method:'POST',body:{comment:values.comment}})
    return go('task/'+id)
   case 'revision':
    await api('/tasks/'+id+'/status',{method:'POST',body:{status:'revision',comment:values.comment}})
    sessionStorage.removeItem('smartchat.revision');delete state.draft
    return go('task/'+id)
   case 'task-status':
    if(values.status==='revision')return go('revision?task='+id)
    return changeStatus(values.status)
   case 'composer':{
    const text=values.message
    const page=/https?:\/\//i.test(text)?'submit':/жду|не прислал|застрял|есть препятствие|нет цен/i.test(text)?'voice':'ok'
    state.messages.push({page,text})
    saveMessages()
    return go('bot/'+page)
   }
  }
 }catch(error){
  showError(error)
 }
})
small.addEventListener('change',()=>{
 const form=app.querySelector('form')
 const fields=form?Object.fromEntries(new FormData(form)):{}
 render()
 for(const [key,value] of Object.entries(fields)){
  const field=app.querySelector('[name="'+key+'"]')
  if(field)field.value=value
 }
})
window.addEventListener('pageshow',event=>{
 if(event.persisted)location.reload()
})

function refreshClocks(){
 const now=new Date()
 for(const element of app.querySelectorAll('[data-clock]')){
  const label=clockLabel(element.dataset.clock,now)
  if(element.textContent!==label)element.textContent=label
 }
}
setInterval(refreshClocks,1000)
document.addEventListener('visibilitychange',refreshClocks)

async function init(){
 try{
  await bootstrap()
 }catch(error){
  if(error.status===401)return
  app.innerHTML='<div class="desktop"><main><div class="box missing"><h2>Сервис недоступен</h2><p>'+esc(error.message)+'</p>'+button('Повторить','home','blue')+'</div></main></div>'
  return
 }
 project=params.get('project')||''
 query=params.get('q')||(route==='search'?'смета':'')
 if(route==='revision')state.draft=sessionStorage.getItem('smartchat.revision')??state.draft
 render()
 refreshClocks()
}
init()

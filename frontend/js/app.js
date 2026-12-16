const route=location.pathname.slice(1).replace(/\/$/,'')
const params=new URLSearchParams(location.search)
let attentionOffset=0
let filter=['block','late','review'].includes(params.get('filter'))?params.get('filter'):'all'
let project=''
let query=''

function render(){
 openPanel=''
 const content=pageContent()
 app.innerHTML=shell(pageSection(),content)
 document.title=app.querySelector('h1').textContent+' · Договорённости'
}
function go(path){
 location.assign('/'+path)
}
function showError(error){
 popup.className=''
 popup.innerHTML='<h2>Не получилось</h2><p>'+esc(error.message)+'</p>'+button('Закрыть','close')
 if(!popup.open)popup.showModal()
}
async function changeStatus(status,comment){
 const t=task(route.split('/')[1])
 if(!t)return
 try{
  await api('/tasks/'+t.id+'/status',{method:'POST',body:{status,comment}})
  go('task/'+t.id)
 }catch(error){
  showError(error)
 }
}
function action(path){
 popup.close()
 const id=route.split('/')[1]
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
document.addEventListener('click',event=>{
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
 if(field.form?.id==='revision'){
  state.draft=field.value
  sessionStorage.setItem('smartchat.revision',field.value)
 }
})
app.addEventListener('submit',async event=>{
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

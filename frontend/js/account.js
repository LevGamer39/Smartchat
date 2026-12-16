// Меню профиля и панели настроек. Данные профиля — из /api/bootstrap, тема и расписание — в браузере.
const app=document.querySelector('#app')
const popup=document.querySelector('#popup')
const accountKey='synq.account.v1'
const account=()=>({
 name:state.user?.full_name||'Пользователь',
 email:state.user?.email||'',
 telegram:Boolean(state.user?.telegram_id),
 request:'12:00',summary:'09:00',ahead:'24',
 ...readJSON(accountKey,{})
})
const initials=()=>esc(account().name.trim().split(/\s+/).slice(0,2).map(p=>p[0]).join('').toUpperCase())
const glyphs={
 bell:'M4 17h16l-2-3V9a6 6 0 0 0-12 0v5z M10 20q2 3 4 0',
 profile:'M16 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2',
 password:'M5 10h14v11H5z M8 10V7a4 4 0 0 1 8 0v3M12 14v3',
 email:'M3 5h18v14H3z M3 6l9 7 9-7',
 telegram:'M3 11l18-8-4 18-7-6 7-8-9 7z M10 15v5l3-3',
 time:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 6v6l4 2',
 theme:'M19 15A8 8 0 0 1 9 4a9 9 0 1 0 10 11z',
 logout:'M10 4H4v16h6 M9 12h12m-5-5 5 5-5 5',
 check:'M4 12l5 5L20 6',warning:'M12 3 2 21h20z M12 10v4m0 3v.2',
 close:'M6 6l12 12M6 18 18 6',menu:'M3 6h18M3 12h18M3 18h18',next:'M9 6l6 6-6 6'
}
function icon(name){
 return `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${glyphs[name]}"/></svg>`
}
const closeButton=()=>'<button class="dismiss" data-ui="cancel" aria-label="Закрыть">'+icon('close')+'</button>'
function toolButtons(){
 const n=inbox().filter(e=>!e.read).length
 return `<button class="bell" data-panel="alerts" aria-expanded="false" aria-controls="flyout" aria-label="Уведомления, непрочитанных: ${n}">${icon('bell')}${n?'<sup class="notification-count">'+n+'</sup>':''}</button>
 <button class="avatar" data-panel="account" aria-expanded="false" aria-controls="flyout" aria-label="Меню профиля">${initials()}</button>`
}
function profileMenu(){
 const u=account()
 const rows=[['profile','Мой профиль',u.name],['password','Пароль','Смена пароля'],['email','Почта',u.email||'Не указана'],['telegram','Telegram',u.telegram?'Подключён':'Не подключён'],['time','Чек-ины команды','Расписание и каналы'],['theme','Тема',document.documentElement.dataset.theme==='dark'?'Тёмная':'Светлая'],['logout','Выйти','']]
 return `<div class="identity"><span class="avatar">${initials()}</span><div><b>${esc(u.name)}</b><small>${esc(u.email||'')}</small><small>${esc(state.user?.role_description||'')}</small></div>${closeButton()}</div>`+
 rows.map(([key,title,sub])=>`<button class="menu-line" data-ui="${key}">${icon(key)}<span><b>${title}</b><small>${esc(sub)}</small></span>${icon('next')}</button>`).join('')
}
function sectionMenu(){
 return '<div class="panel-title"><h2>Разделы</h2>'+closeButton()+'</div>'+
 Object.entries({...nav,new:'Новое поручение',morning:'Утренняя сводка',settings:'Настройки',demo:'Демо'}).map(([id,title])=>`<a href="/${id}" class="section-link">${title}${icon('next')}</a>`).join('')
}
let openPanel='',inboxTab='new'
function hidePanel(restore=false){
 if(!openPanel)return
 const trigger=app.querySelector('[data-panel="'+openPanel+'"]')
 trigger?.setAttribute('aria-expanded','false')
 if(restore)trigger?.focus()
 app.querySelector('#flyout')?.replaceChildren()
 openPanel=''
}
function showPanel(key,focus=true){
 const box=app.querySelector('#flyout')
 const trigger=app.querySelector('[data-panel="'+key+'"]')
 if(!box||!trigger)return
 hidePanel()
 openPanel=key
 trigger.setAttribute('aria-expanded','true')
 box.className='panel '+key
 box.innerHTML=key==='account'?profileMenu():key==='alerts'?notifications(inboxTab):sectionMenu()
 if(focus)box.focus()
}
function updateTools(){
 const tools=app.querySelector('.tools')
 if(tools)tools.innerHTML=toolButtons()
 if(openPanel)showPanel(openPanel,false)
}
function modal(title,content){
 popup.className='account-dialog'
 popup.setAttribute('aria-labelledby','modal-title')
 popup.innerHTML='<div class="panel-title"><h2 id="modal-title">'+title+'</h2>'+closeButton()+'</div>'+content
 if(!popup.open)popup.showModal()
 popup.querySelector('input:not([type=radio]),input:checked,button[type=submit]')?.focus()
}
function edit(id,title,fields,submit='Сохранить'){
 modal(title,`<form data-edit="${id}">${fields}<div class="actions"><button type="submit" class="btn blue">${submit}</button><button type="button" class="btn" data-ui="cancel">Отмена</button></div></form>`)
}
function notice(title,message){
 modal(title,'<p>'+esc(message)+'</p><button class="btn blue" data-ui="cancel">Готово</button>')
}
function ui(key){
 const u=account()
 if(key==='cancel'){if(popup.open)popup.close();else hidePanel(true);return}
 if(key==='read'){readEvents();inboxTab='new';updateTools();app.querySelector('[data-tab=new]')?.focus();return}
 hidePanel(true)
 switch(key){
  case 'profile':return edit(key,'Мой профиль',`<div class="identity"><span class="avatar">${initials()}</span><div><b>${esc(u.name)}</b><small>${esc(state.user?.role_description||'')}</small></div></div><label>Имя и фамилия<input name="name" autocomplete="name" required maxlength="70" pattern=".*\\S.*" value="${esc(u.name)}"></label>`)
  case 'theme':return edit(key,'Оформление',['light','dark'].map((mode,i)=>`<label class="mode"><input type="radio" name="mode" value="${mode}" ${document.documentElement.dataset.theme===mode?'checked':''}>${i?'Тёмная':'Светлая'}</label>`).join(''),'Готово')
  case 'time':return modal('Чек-ины команды',schedule()+'<button class="btn" data-ui="cancel">Готово</button>')
  case 'request':case 'summary':return edit(key,'Расписание чек-ина',`<p>${key==='request'?'Запрос статуса по будням':'Утренняя сводка'}</p><label>Время по Калининграду<input type="time" required name="value" value="${esc(u[key])}"></label>`)
  case 'ahead':return edit(key,'Чек-ин перед дедлайном',`<label>За сколько часов до срока<input type="number" min="1" max="168" required name="value" value="${esc(u.ahead)}"></label>`)
  case 'password':
   if(!u.email)return notice('Смена пароля','Сначала добавьте и подтвердите почту в разделе «Почта».')
   return edit(key,'Смена пароля',`<p>Ссылка для смены пароля придёт на ${esc(u.email)} и будет действовать 24 часа.</p><label>Текущий пароль<input type="password" name="current_password" autocomplete="current-password" required maxlength="72"></label>`,'Отправить ссылку')
  case 'email':return edit(key,u.email?'Смена почты':'Добавление почты',`<p>${u.email?'Текущая почта · '+esc(u.email):'Почта не указана'}.</p><label>Новая почта<input type="email" name="email" autocomplete="email" required maxlength="255" placeholder="name@example.com"></label>`,'Отправить письмо')
  case 'telegram':return edit(key,u.telegram?'Смена Telegram':'Подключение Telegram',`<p>Откройте Telegram-бота SmartChat и нажмите кнопку «Получить код». Затем введите 6-значный код из сообщения бота.</p><label>Код из Telegram<input name="code" inputmode="numeric" pattern="\\d{6}" required maxlength="6" autocomplete="one-time-code" placeholder="123456"></label>`,'Подключить')
  case 'logout':return edit(key,'Выйти из аккаунта?','<p>Текущая сессия завершится на этом устройстве.</p>','Выйти')
 }
}
function schedule(){
 const u=account()
 const when=(id,text)=>`<button class="when" data-ui="${id}">${esc(text)} ${icon('next')}</button>`
 return '<p>Калининград · UTC+2</p>'+table(['Событие','Когда','Канал'],[
 [null,'Запрос статуса',when('request','По будням · '+u.request),'Telegram'],
 [null,'Чек-ин перед дедлайном',when('ahead','За '+u.ahead+' ч'),'Telegram'],
 [null,'Сообщение о препятствии','Сразу','Telegram'],
 [null,'Утренняя сводка',when('summary',u.summary),'Telegram и кабинет']],'settings')
}
popup.addEventListener('change',e=>{if(e.target.name==='mode')applyTheme(e.target.value)})
popup.addEventListener('close',()=>{
 if(!popup.open){applyTheme(storedTheme());popup.className='';popup.removeAttribute('aria-labelledby');popup.replaceChildren()}
})
popup.addEventListener('submit',async e=>{
 e.preventDefault()
 const id=e.target.dataset.edit,values=Object.fromEntries(new FormData(e.target)),u=account()
 switch(id){
  case 'theme':
   try{localStorage.setItem('synq.theme',values.mode)}catch{alert('Не удалось сохранить тему');return}
   applyTheme(values.mode);popup.close();return
  case 'profile':{
   const name=values.name.trim()
   if(!name)return
   const parts=name.split(/\s+/),first=parts[0],last=parts.slice(1).join(' ')
   try{
    await api('/auth/me',{method:'PATCH',body:{first_name:first,last_name:last}})
    await bootstrap()
   }catch(error){showError(error);return}
   updateTools()
   if(['settings','mine','morning'].includes(route))render()
   notice('Мой профиль','Изменения сохранены.')
   return
  }
  case 'email':{
   const email=values.email.trim()
   try{await api('/auth/email/request',{method:'POST',body:{email}})}catch(error){showError(error);return}
   notice('Письмо отправлено','Ссылка для подтверждения почты отправлена на '+email+'. Она действует 24 часа.')
   return
  }
  case 'password':{
   try{await api('/auth/password/request',{method:'POST',body:{current_password:values.current_password}})}catch(error){showError(error);return}
   notice('Письмо отправлено','Ссылка для смены пароля отправлена на '+(state.user?.email||'вашу почту')+'. Она действует 24 часа.')
   return
  }
  case 'telegram':{
   try{
    await api('/auth/telegram/link',{method:'POST',body:{code:values.code.trim()}})
    await bootstrap()
   }catch(error){showError(error);return}
   updateTools()
   if(['settings','mine','morning'].includes(route))render()
   notice('Telegram','Telegram подключён к профилю.')
   return
  }
  case 'request':case 'summary':case 'ahead':{
   const stored=readJSON(accountKey,{})
   stored[id]=values.value
   if(!persist(accountKey,stored))return
   updateTools()
   if(['settings','morning'].includes(route))render()
   return ui('time')
  }
  case 'logout':
   clearToken();location.replace('/login');return
  default:return
 }
})
document.addEventListener('click',e=>{
 const target=e.target.closest('[data-panel],[data-ui],[data-tab],[data-event]')
 if(!target){if(!e.target.closest('#flyout'))hidePanel();return}
 const {panel,ui:cmd,tab,event}=target.dataset
 if(panel){
  if(panel===openPanel)return hidePanel(true)
  inboxTab='new';return showPanel(panel)
 }
 if(cmd)return ui(cmd)
 if(tab){inboxTab=tab;showPanel('alerts',false);app.querySelector('[data-tab="'+tab+'"]').focus();return}
 if(event){readEvents(event);hidePanel();updateTools()}
})
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&openPanel)hidePanel(true)})
document.addEventListener('focusin',e=>{if(openPanel&&!e.target.closest('#flyout,[data-panel]'))hidePanel()})

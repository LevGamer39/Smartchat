let profileAliases=[]
function telegramCard(){
 const u=state.user
 if(u.telegram_id)return `<section class="profile-card" id="telegram-card"><h2>Telegram</h2>
  <p>● Подключён${u.tg_username?' @'+esc(u.tg_username):' · ID '+esc(u.telegram_id)}</p>
  <button type="button" class="btn" id="unlink-telegram">Отвязать Telegram</button></section>`
 return `<section class="profile-card" id="telegram-card"><h2>Telegram</h2>
  <p>Пока не подключён. Получите код в Telegram-боте и введите его здесь.</p>
  <form id="tg-link-form"><label>Код из Telegram<input name="code" inputmode="numeric" pattern="\\d{6}" maxlength="6" required placeholder="123456"></label>
  <div role="alert"></div><button type="submit" class="btn blue">Подключить Telegram</button></form></section>`
}
function profileView(){
 const u=state.user
 return heading('Мой профиль',u.role_description||(u.role==='manager'?'Руководитель':'Сотрудник'))+
 `<div class="profile-grid"><section class="profile-card">
  <h2>Личные данные</h2>
  <form id="profile-form">
   <div class="two"><label>Имя<input name="first_name" required maxlength="255" value="${esc(u.first_name)}"></label>
   <label>Фамилия<input name="last_name" maxlength="255" value="${esc(u.last_name||'')}"></label></div>
   <label>Должность<input name="role_description" maxlength="255" value="${esc(u.role_description||'')}"></label>
   <label>Как меня называют в сообщениях<span class="tag-list" id="aliases"></span></label>
   <div class="actions"><input id="alias-input" maxlength="255" placeholder="Новый алиас"><button type="button" class="btn" id="add-alias">＋ Добавить</button></div>
   <div class="two"><label>Рабочие часы · с<input type="time" name="work_start" required value="${esc(u.work_start||'09:00')}"></label>
   <label>до<input type="time" name="work_end" required value="${esc(u.work_end||'18:00')}"></label></div>
   <div role="alert"></div>
   <div class="actions"><button type="submit" class="btn blue">Сохранить изменения</button></div>
  </form></section>
  <div class="stack">${telegramCard()}
   <section class="profile-card"><h2>Безопасность</h2>
    <p>Почта: ${esc(u.email||'не указана')}</p>
    <div class="actions"><button type="button" class="btn" data-ui="email">${u.email?'Сменить почту':'Добавить почту'}</button>
    <button type="button" class="btn" data-ui="password">Сменить пароль</button></div>
   </section>
  </div></div>`
}
function bindProfile(){
 profileAliases=[...(state.user.aliases||[])]
 const tags=document.querySelector('#aliases')
 function paintTags(){
  tags.innerHTML=profileAliases.map((value,index)=>`<button type="button" class="tag" data-alias-index="${index}">${esc(value)} ×</button>`).join('')||'<small>Пока не добавлены</small>'
 }
 paintTags()
 tags.onclick=event=>{
  const item=event.target.closest('[data-alias-index]')
  if(!item)return
  profileAliases.splice(Number(item.dataset.aliasIndex),1)
  paintTags()
 }
 const aliasInput=document.querySelector('#alias-input')
 const addAlias=()=>{
  const value=aliasInput.value.trim()
  if(value&&!profileAliases.includes(value)){profileAliases.push(value);paintTags()}
  aliasInput.value=''
  aliasInput.focus()
 }
 document.querySelector('#add-alias').onclick=addAlias
 aliasInput.onkeydown=event=>{if(event.key==='Enter'){event.preventDefault();addAlias()}}
 const form=document.querySelector('#profile-form')
 form.onsubmit=async event=>{
  event.preventDefault()
  if(!form.reportValidity())return
  const values=Object.fromEntries(new FormData(form))
  const alert=form.querySelector('[role=alert]')
  alert.textContent=''
  if(values.work_start===values.work_end){alert.textContent='Начало и конец рабочего дня должны различаться';return}
  try{
   await api('/auth/me',{method:'PATCH',body:{
    first_name:values.first_name.trim(),
    last_name:values.last_name.trim(),
    role_description:values.role_description.trim()||null,
    work_start:values.work_start,
    work_end:values.work_end,
    aliases:profileAliases,
   }})
   await bootstrap();render()
   notice('Мой профиль','Изменения сохранены.')
  }catch(error){alert.textContent=error.message}
 }
 const unlink=document.querySelector('#unlink-telegram')
 if(unlink)unlink.onclick=async()=>{
  try{
   await api('/auth/telegram',{method:'DELETE'})
   await bootstrap();render()
   notice('Telegram','Telegram отвязан от профиля.')
  }catch(error){showError(error)}
 }
 const tgForm=document.querySelector('#tg-link-form')
 if(tgForm)tgForm.onsubmit=async event=>{
  event.preventDefault()
  if(!tgForm.reportValidity())return
  const code=new FormData(tgForm).get('code').trim()
  try{
   await api('/auth/telegram/link',{method:'POST',body:{code}})
   await bootstrap();render()
   notice('Telegram','Telegram подключён к профилю.')
  }catch(error){const slot=tgForm.querySelector('[role=alert]');if(slot)slot.textContent=error.message;else showError(error)}
 }
}
function pageSection(){
 return ''
}
function bindPage(){
 bindProfile()
}
function pageContent(){
 return profileView()
}

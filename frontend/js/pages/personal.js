function personalView(){
 const rows=state.notes.length?state.notes.map(note=>`<div class="note-row ${note.done?'done':''}">
  <input type="checkbox" aria-label="Выполнено" ${note.done?'checked':''} data-note-done="${esc(note.id)}">
  <button type="button" class="note-title" data-note-edit="${esc(note.id)}">${esc(note.title)}</button>
  <small>${note.remind_at?esc(dueLabel(note.remind_at)):'Без срока'}</small>
  <button type="button" class="delete" aria-label="Удалить" data-note-delete="${esc(note.id)}">×</button>
 </div>`).join(''):'<p class="empty-line">Личных дел пока нет</p>'
 return heading('Мои дела','Видно только мне · Личные напоминания')+
 `<form class="reminder-form" id="note-form">
  <label>Новое дело<input maxlength="255" name="title" required placeholder="Проверить размеры исходника"></label>
  <label>Напомнить<input type="datetime-local" name="remind_at"></label>
  <button type="submit" class="btn blue">Добавить</button>
 </form><section id="notes">${rows}</section>`
}
function bindPersonal(){
 const form=document.querySelector('#note-form')
 if(form){
  form.onsubmit=async event=>{
   event.preventDefault()
   if(!form.reportValidity())return
   const values=Object.fromEntries(new FormData(form))
   const title=(values.title||'').trim()
   if(!title)return
   try{
    await api('/personal',{method:'POST',body:{title,remind_at:values.remind_at?new Date(values.remind_at).toISOString():null}})
    await bootstrap();render()
   }catch(error){showError(error)}
  }
 }
 const list=document.querySelector('#notes')
 if(!list)return
 list.onchange=async event=>{
  const id=event.target.dataset.noteDone
  if(!id)return
  try{
   await api('/personal/'+id,{method:'PATCH',body:{done:event.target.checked}})
   await bootstrap();render()
  }catch(error){showError(error)}
 }
 list.onclick=async event=>{
  const remove=event.target.closest('[data-note-delete]')
  const edit=event.target.closest('[data-note-edit]')
  if(remove){
   try{
    await api('/personal/'+remove.dataset.noteDelete,{method:'DELETE'})
    await bootstrap();render()
   }catch(error){showError(error)}
   return
  }
  if(!edit)return
  const note=state.notes.find(item=>String(item.id)===edit.dataset.noteEdit)
  if(!note)return
  const value=note.remind_at?localInput(new Date(note.remind_at)):''
  modal('Личное напоминание',`<form id="note-edit">
   <label>Дело<input maxlength="255" name="title" required value="${esc(note.title)}"></label>
   <label>Напомнить<input type="datetime-local" name="remind_at" value="${esc(value)}"></label>
   <div role="alert"></div>
   <div class="buttons"><button type="submit" class="btn blue">Сохранить</button><button type="button" class="btn" data-ui="cancel">Отмена</button></div></form>`)
  const editForm=popup.querySelector('#note-edit')
  editForm.onsubmit=async submitEvent=>{
   submitEvent.preventDefault()
   if(!editForm.reportValidity())return
   const values=Object.fromEntries(new FormData(editForm))
   const title=(values.title||'').trim()
   if(!title)return
   try{
    await api('/personal/'+note.id,{method:'PATCH',body:{title,remind_at:values.remind_at?new Date(values.remind_at).toISOString():null}})
    popup.close();await bootstrap();render()
   }catch(error){
    const slot=editForm.querySelector('[role=alert]')
    if(slot)slot.textContent=error.message
    else showError(error)
   }
  }
 }
}
function pageSection(){
 return 'personal'
}
function bindPage(){
 bindPersonal()
}
function pageContent(){
 return personalView()
}

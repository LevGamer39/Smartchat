const resetForm=document.querySelector('#reset-form')
const resetError=resetForm.querySelector('[role=alert]')
const resetTitle=document.querySelector('#action-title')
const resetText=document.querySelector('#action-text')
const resetToken=new URLSearchParams(location.search).get('token')||''

document.addEventListener('click',event=>{
 const eye=event.target.closest('[data-eye]')
 if(!eye)return
 const input=eye.closest('.secret')?.querySelector('input')||resetForm.elements[eye.dataset.eye]
 if(!input)return
 input.type=input.type==='password'?'text':'password'
 eye.setAttribute('aria-label',input.type==='text'?'Скрыть пароль':'Показать пароль')
})

resetForm.addEventListener('submit',async event=>{
 event.preventDefault()
 resetError.textContent=''
 if(!resetForm.reportValidity())return
 const values=Object.fromEntries(new FormData(resetForm))
 if(values.password!==values.confirm){resetError.textContent='Пароли не совпадают';return}
 if(!resetToken){resetError.textContent='Ссылка недействительна или истекла';return}
 try{
  await api('/auth/password/confirm',{method:'POST',body:{token:resetToken,new_password:values.password}})
  resetForm.hidden=true
  resetTitle.textContent='Пароль изменён'
  resetText.textContent='Теперь можно войти с новым паролем.'
 }catch(error){
  resetError.textContent=error.message
 }
})

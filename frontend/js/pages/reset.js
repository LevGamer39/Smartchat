const resetRequestForm=document.querySelector('#reset-form')
const resetRequestError=resetRequestForm.querySelector('[role=alert]')
const resetRequestTitle=document.querySelector('#action-title')
const resetRequestText=document.querySelector('#action-text')

resetRequestForm.addEventListener('submit',async event=>{
 event.preventDefault()
 resetRequestError.textContent=''
 if(!resetRequestForm.reportValidity())return
 const values=Object.fromEntries(new FormData(resetRequestForm))
 try{
  await api('/auth/password/forgot',{method:'POST',body:{email:values.email.trim()}})
  resetRequestForm.hidden=true
  resetRequestTitle.textContent='Проверьте почту'
  resetRequestText.textContent='Если аккаунт с такой почтой существует, мы отправили ссылку для сброса пароля. Она действует 24 часа.'
 }catch(error){
  resetRequestError.textContent=error.message
 }
})

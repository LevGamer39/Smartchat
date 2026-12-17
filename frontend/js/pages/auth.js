const authForm=document.querySelector('.auth-screen form')
const authError=authForm.querySelector('[role=alert]')

document.addEventListener('click',event=>{
 const eye=event.target.closest('[data-eye]')
 if(!eye)return
 const input=eye.closest('.secret')?.querySelector('input')||authForm.elements[eye.dataset.eye]
 if(!input)return
 input.type=input.type==='password'?'text':'password'
 eye.setAttribute('aria-label',input.type==='text'?'Скрыть пароль':'Показать пароль')
})

authForm.addEventListener('submit',async event=>{
 event.preventDefault()
 authError.textContent=''
 if(!authForm.reportValidity())return
 const values=Object.fromEntries(new FormData(authForm))
 const isRegister=authForm.dataset.action==='/auth/register'
 let body
 if(isRegister){
  if(values.password!==values.repeat){authError.textContent='Пароли не совпадают';return}
  const parts=(values.name||'').trim().split(/\s+/).filter(Boolean)
  if(parts.length<2){authError.textContent='Укажите имя и фамилию';return}
  body={
   first_name:parts[0],
   last_name:parts.slice(1).join(' '),
   email:values.email.trim(),
   password:values.password,
   role:values.role||'employee',
  }
 }else{
  body={login:values.login.trim(),password:values.password}
 }
 try{
  const data=await api(authForm.dataset.action,{method:'POST',body})
  setToken(data.access_token)
  const next=new URLSearchParams(location.search).get('next')
  location.replace(next&&next.startsWith('/')&&!next.startsWith('//')?next:'/home')
 }catch(error){
  authError.textContent=error.message
 }
})

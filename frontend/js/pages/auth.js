const authForm=document.querySelector('.auth form')
const authError=document.querySelector('.auth .error')

function authFail(message){
 authError.textContent=message
}
authForm.addEventListener('submit',async event=>{
 event.preventDefault()
 authError.textContent=''
 if(!authForm.reportValidity())return
 const values=Object.fromEntries(new FormData(authForm))
 if(values.confirm!==undefined&&values.confirm!==values.password)return authFail('Пароли не совпадают')
 const body={...values}
 delete body.confirm
 for(const key of Object.keys(body))if(!body[key])delete body[key]
 try{
  const data=await api(authForm.dataset.action,{method:'POST',body})
  setToken(data.access_token)
  const next=new URLSearchParams(location.search).get('next')
  location.replace(next&&next.startsWith('/')&&!next.startsWith('//')?next:'/home')
 }catch(error){
  authFail(error.message)
 }
})

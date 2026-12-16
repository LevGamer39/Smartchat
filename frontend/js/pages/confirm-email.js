const title=document.querySelector('#action-title')
const text=document.querySelector('#action-text')
const error=document.querySelector('.auth .error')
const goHome=document.querySelector('#go-home')
const switchAccount=document.querySelector('#switch-account')
const confirmToken=new URLSearchParams(location.search).get('token')||''

function loginUrl(){
 return '/login?next='+encodeURIComponent(location.pathname+location.search)
}

goHome.addEventListener('click',()=>location.assign('/home'))
switchAccount.addEventListener('click',()=>{
 clearToken()
 location.assign(loginUrl())
})

async function confirmEmail(){
 if(!confirmToken){error.textContent='Ссылка недействительна или истекла.';return}
 if(!localStorage.getItem('smartchat.token')){
  location.replace(loginUrl())
  return
 }
 try{
  const user=await api('/auth/email/confirm',{method:'POST',body:{token:confirmToken}})
  title.textContent='Почта подтверждена'
  text.textContent='Текущая почта: '+(user.email||'')
  goHome.hidden=false
 }catch(err){
  error.textContent=err.message
  switchAccount.hidden=false
 }
}
confirmEmail()

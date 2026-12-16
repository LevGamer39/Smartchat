function group(){
 const id=route.split('/')[1]
 const member=state.team.find(m=>String(m.id)===String(id))
 if(!member)return notFound()
 const items=active().filter(t=>t.owner===member.full_name)
 const n=items.length
 const count=n+' '+(['активных поручений','активное поручение','активных поручения','активных поручения','активных поручения'][n]||'активных поручений')
 const risk=items.some(t=>t.status==='block')?'　 1 препятствие':''
 return heading(member.full_name,member.role_description||'Сотрудник')+'<p class="stats">'+count+risk+'</p>'+taskRows(items)
}

function pageSection(){
 return 'team'
}
function pageContent(){
 return group()
}

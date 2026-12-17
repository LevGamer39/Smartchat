function group(){
 const id=route.split('/')[1]
 const item=state.projects.find(p=>String(p.id)===String(id))
 if(!item)return notFound()
 const items=active().filter(t=>t.project_id===item.id)
 const n=items.length
 const count=n+' '+(['активных поручений','активное поручение','активных поручения','активных поручения','активных поручения'][n]||'активных поручений')
 return heading(item.name,count)+taskRows(items)
}

function pageSection(){
 return 'projects'
}
function pageContent(){
 return group()
}

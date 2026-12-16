function documentView(){
 const t=task(params.get('task')||'')
 const back=t?'task/'+t.id:'tasks'
 return heading(t?.submitted_file||'Документ',t?.title||'')+'<article class="box paper"><h2>Договор поставки</h2>4.2. Оплата производится в течение 15 дней.<h3>Приложение 2. График поставок</h3><p>Партия 1 — 18 декабря. Партия 2 — 24 декабря.</p></article>'+button('К результату',back)
}

function pageSection(){
 return isPhone()?'tasks':'review'
}
function pageContent(){
 return documentView()
}

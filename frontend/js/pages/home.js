function attentionCards(list,phone){
 return list.slice(0,3).map((_,slot)=>{
  const index=(attentionOffset+slot)%list.length
  const t=list[index]
  const note=esc(t.reason||(t.deadline?'Срок '+t.due:'Без срока'))
  const dots=list.map((_,position)=>`<button type="button" class="dot" data-step="${position-slot}" aria-label="Поручение ${position+1} из ${list.length}" aria-pressed="${position===index}"></button>`).join('')
  const controls=list.length>1?`<button type="button" class="card-next" data-step="${attentionOffset+1}" aria-label="Следующее поручение">›</button><div class="dots" aria-label="Выбор поручения">${dots}</div>`:''
  return `<article class="card" data-slot="${slot}"><a class="card-content" href="/task/${t.id}">${badge(t.status,t.status==='block'?'Приостановлен':labels[t.status])}<b>${esc(t.title)}</b><small>${note}</small></a>${controls}</article>`
 }).join('')
}
function home(){
 const phone=isPhone()
 const list=attentionTasks()
 const cards=attentionCards(list,phone)
 const title=heading('Обзор',phone?clockLabel('long'):'Что требует внимания команды сегодня',phone?'':newButton())
 return (phone?title.replace('<p>','<p data-clock="long">'):title)+
 (cards?'<h2>Требуют внимания</h2><section class="cards">'+cards+'</section>':'')+
 '<h2>Все поручения</h2>'+(phone?taskRows(active().slice(0,1))+button('Открыть список','tasks'):
 filters(list,true)+taskRows(filtered(list),true)+'<p class="updated" data-clock="updated">'+clockLabel('updated')+'</p>')
}

function pageSection(){
 return 'home'
}
function pageContent(){
 return home()
}

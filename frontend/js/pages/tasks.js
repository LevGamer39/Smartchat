function backlog(){
 const phone=isPhone(),search=route==='search',block=phone&&filter==='block'
 const sub=search?'Результаты поиска':phone?(block?'С препятствиями':'Общий список команды'):'Все поручения команды'
 const toolbar=phone?(block?button('Все поручения','tasks','blue'):newButton()):`<form id="search" class="actions">
 <input type="search" name="query" aria-label="Поиск по названию" placeholder="Поиск по названию" value="${esc(query)}">
 ${search?button('Сбросить','tasks'):button(esc(project||'Все проекты')+' &nbsp;▾','choose')}</form>`
 return heading('Поручения',sub,phone||search?'':newButton())+toolbar+(!search&&!block?filters(active()):'')+
 '<section id="results">'+taskRows(['error','empty'].includes(route)?[]:filtered(active()),false,route==='error')+'</section>'
}

function pageSection(){
 return 'tasks'
}
function pageContent(){
 return backlog()
}

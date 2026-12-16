function chat(page){
 if(!Object.hasOwn(botCopy,page))return notFound()
 const [title,sub,copy]=botCopy[page]
 const bubble=(text,own=false)=>'<div class="bubble '+(own?'reply':'')+'">'+esc(text)+'</div>'
 const last=state.messages.at(-1)
 let body=bubble(copy)
 if(page==='request')body+='<div class="quick">'+button('Всё по плану','bot/ok')+button('Есть препятствие','bot/voice')+button('Сдать результат','bot/submit')+'</div>'+button('Ответить голосом','bot/voice','blue voice')
 else if(page==='voice')body=bubble(last?.page===page?last.text:'Голосовое · 0:09\n«Бухгалтерия ещё не прислала закупочные цены. Жду от них».',true)+body+button('Напомнить бухгалтерии','bot/remind','blue')+button('Запросить перенос срока','bot/delay')+button('К обзору руководителя','home')
 else if(page==='submit')body+=bubble(last?.page===page?last.text:'Прайс_новые_позиции.xlsx',true)+bubble('Прайс отправлен руководителю на проверку.')+button('К демонстрации','demo')
 else if(page==='ok')body=(last?.page===page?bubble(last.text,true):'')+body+button('Вернуться к демонстрации','demo')
 else body+=button('К поручению','bot/request')
 return heading(title,sub)+body+'<form id="composer"><input name="message" aria-label="Написать сообщение" placeholder="Написать сообщение…" maxlength="1200" required><button aria-label="Отправить">↑</button></form>'
}

function pageSection(){
 return 'tasks'
}
function pageContent(){
 return chat(route.split('/')[1])
}

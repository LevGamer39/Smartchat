function pageSection(){
 return 'home'
}
function pageContent(){
 return heading('Демо','Сценарии для проверки')+'<section class="demo">'+button('Симулировать утро 09:00','morning','blue')+button('Запустить чек-ин перед дедлайном','bot/request')+button('Закрыть','home')+'</section>' 
}

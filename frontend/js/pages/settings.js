function settings(){
 const user=state.user
 return heading('Настройки','Напоминания и статусы')+
 `<div class="box account"><h2>Учётная запись</h2><p>${esc(user.full_name)} · ${esc(user.login)} · ${esc(user.role_description||'')}</p>${button('Выйти','logout')}</div>`+
 table(['Событие','Когда','Канал'],[
 [null,'Запрос статуса','По рабочим дням · 12:00','Telegram'],
 [null,'Чек-ин перед дедлайном','За 24 часа','Telegram'],
 [null,'Сообщение о препятствии','Сразу','Telegram'],
 [null,'Утренняя сводка','09:00','Telegram и кабинет']],'settings')
}

function pageSection(){
 return ''
}
function pageContent(){
 return settings()
}

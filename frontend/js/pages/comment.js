function commentForm(revision){
 const phone=isPhone()
 const t=task(params.get('task')||'')
 if(!t)return notFound()
 const actions='<div class="actions"><button class="btn blue">'+(revision&&!phone?'Отправить на доработку':'Отправить')+'</button>'+button('Отмена','task/'+t.id)+'</div>'
 const context=revision?'<aside><b>'+(phone?'Документ':'Что отправили на проверку')+'</b>'+fileLink(t)+'<p>'+(phone?'После отправки<br>'+esc(t.owner)+' получит комментарий.<br>Поручение вернётся в работу.':'Ожидали<br>'+esc(t.expected_result||'—'))+'</p></aside>':''
 const draft=state.draft??(revision?(phone?'':feedback):'')
 return (revision?heading('На доработку',phone?t.project+' · '+t.owner:t.title+' · '+t.owner):heading('Уточнить у '+t.owner,t.title+' · '+t.project))+
 `<form class="comment" id="${revision?'revision':'clarify'}"><div><label>${revision?'Что нужно изменить?':'Сообщение'}<textarea required maxlength="1500" name="comment">${esc(draft)}</textarea></label>
 ${phone?'':actions}${revision&&!phone?'<b>Комментарий получит '+esc(t.owner)+'. Поручение вернётся в работу.</b>':''}</div>${context}${phone?actions:''}</form>`
}

function pageSection(){
 return route==='revision'&&!isPhone()?'review':'tasks'
}
function pageContent(){
 return commentForm(route==='revision')
}

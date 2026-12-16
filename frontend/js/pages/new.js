function newTask(){
 const phone=isPhone()
 const team=state.team.map(member=>[member.id,member.full_name])
 const projectList=state.projects.map(item=>[item.id,item.name])
 const options=(list,selected)=>list.map(([id,label])=>`<option value="${id}" ${id===selected?'selected':''}>${esc(label)}</option>`).join('')
 return heading('Новое поручение',phone?'Поручения команды':'Добавьте задачу команде')+
 '<form id="create">'+
 `<label>Название<input required maxlength="120" name="name" value="${esc(price.title)}"></label>`+
 `<label>Исполнитель<select required name="employee_id">${options(team,team[0]?.[0])}</select></label>`+
 `<label>Проект<select required name="project_id">${options(projectList,projectList[0]?.[0])}</select></label>`+
 `<label>Срок<input type="datetime-local" name="deadline" value="${defaultDeadline()}"></label>`+
 (phone?'':`<label>Ожидаемый результат<input maxlength="255" name="expected_result" value="${esc(price.result)}"></label>`)+
 '<div class="actions"><button class="btn blue">Создать поручение</button>'+(phone?'':button('Отмена','tasks'))+'</div></form>'
}

function pageSection(){
 return 'tasks'
}
function pageContent(){
 return newTask()
}

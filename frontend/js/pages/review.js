function pageSection(){
 return isPhone()?'tasks':'review'
}
function pageContent(){
 return heading(nav.review,'Результаты, которые команда отправила на проверку')+taskRows(active().filter(t=>t.status==='review'))
}

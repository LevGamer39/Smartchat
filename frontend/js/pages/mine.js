function pageContent(){
 const user=state.user
 return heading(nav.mine,user.full_name+(isPhone()?'':' · Назначенные вам задачи и обещания из переписки'))+taskRows(active().filter(t=>t.owner===user.full_name))
}

function pageSection(){
 return 'mine'
}

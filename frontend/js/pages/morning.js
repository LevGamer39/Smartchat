function morning(){
 const sections=[['Критические препятствия','block'],['Ждут приёмки','review'],['Мои обещания','late']]
 return heading('Утренняя сводка',longDate.format(new Date())+' · 09:00')+sections.map(([title,status])=>'<h3>'+title+'</h3>'+taskRows(attentionTasks().filter(t=>t.status===status))).join('')+button('Открыть обзор','home','blue')
}

function pageSection(){
 return 'home'
}
function pageContent(){
 return morning()
}

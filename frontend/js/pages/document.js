function documentView(){
 const t=task(params.get('task')||'')
 if(!t)return notFound()
 const sub=(t.submissions||[]).at(-1)
 const name=sub?.file_name||t.submitted_file||'Документ'
 const payload=sub?.comment||t.submitted_result||'Файл приложен к результату поручения.'
 const download=sub?.download_url
  ? `<button type="button" class="btn blue" data-download="${esc(sub.download_url)}" data-name="${esc(name)}">Скачать файл</button>`
  : ''
 return heading(name,t.title)+`<article class="box paper"><h2>${esc(name)}</h2><p>${esc(payload)}</p>${sub?.link?`<p><a class="link" href="${esc(sub.link)}" target="_blank" rel="noopener noreferrer">${esc(sub.link)} ↗</a></p>`:''}</article>`+
  `<div class="actions">${download}${button('К результату','task/'+t.id)}</div>`
}

function pageSection(){
 return isPhone()||!isManager()?'tasks':'review'
}
function pageContent(){
 return documentView()
}

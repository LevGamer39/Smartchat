// Тема применяется до первой отрисовки, включая прямые ссылки и историю браузера.
function applyTheme(mode){
 document.documentElement.dataset.theme=mode==='dark'?'dark':'light'
}
function storedTheme(){
 try{return localStorage.getItem('synq.theme')}catch{return 'light'}
}
applyTheme(storedTheme())

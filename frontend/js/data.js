// Данные страниц: /api/bootstrap, форматирование дат и общие подписи.
const API = '/api'
const tokenKey = 'smartchat.token'
let token = localStorage.getItem(tokenKey)

const state = {user: null, tasks: [], team: [], projects: [], updatedAt: null, draft: undefined}
state.messages = loadMessages()

let people = []
let projects = []

const labels = {
  block: 'Есть препятствие',
  review: 'На приёмке',
  late: 'Просрочено',
  work: 'В работе',
  revision: 'На доработке',
  done: 'Принято',
}
const price = {title: 'Обновить прайс по новым позициям', result: 'Таблица с закупочными ценами'}
const feedback = 'Верни срок оплаты в 10 дней и проверь график поставок.'

async function api(path, options = {}) {
  const headers = {Accept: 'application/json'}
  if (options.body !== undefined) headers['Content-Type'] = 'application/json'
  if (token) headers.Authorization = 'Bearer ' + token
  const response = await fetch(API + path, {
    method: options.method || 'GET',
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  })
  const data = await response.json().catch(() => null)
  if (response.status === 401 && !path.startsWith('/auth/')) {
    clearToken()
    location.replace('/login')
    throw Object.assign(new Error('Войдите в систему'), {status: 401})
  }
  if (!response.ok) {
    const detail = data?.detail
    const message = typeof detail === 'string' ? detail : 'Проверьте заполненные поля'
    throw Object.assign(new Error(message), {status: response.status})
  }
  return data
}

function setToken(value) {
  token = value
  localStorage.setItem(tokenKey, value)
}
function clearToken() {
  token = null
  localStorage.removeItem(tokenKey)
}

async function bootstrap() {
  const data = await api('/bootstrap')
  state.user = data.user
  state.team = data.team
  state.projects = data.projects
  people = data.team.map(member => member.full_name)
  projects = data.projects.map(project => project.name)
  state.tasks = data.tasks.map(task => ({
    ...task,
    due: dueLabel(task.deadline),
    created: task.events.length ? shortDateTime(task.events[0].created_at) : 'Только что',
  }))
  state.updatedAt = data.updated_at
}

function loadMessages() {
  try { return JSON.parse(sessionStorage.getItem('smartchat.messages')) || [] } catch { return [] }
}
function saveMessages() {
  try { sessionStorage.setItem('smartchat.messages', JSON.stringify(state.messages)) } catch {}
}

const kaliningrad = {timeZone: 'Europe/Kaliningrad'}
const shortDate = new Intl.DateTimeFormat('ru-RU', {...kaliningrad, day: '2-digit', month: '2-digit', year: 'numeric'})
const longDate = new Intl.DateTimeFormat('ru-RU', {...kaliningrad, day: 'numeric', month: 'long'})
const dayMonth = new Intl.DateTimeFormat('ru-RU', {...kaliningrad, day: 'numeric', month: 'short'})
const clock = new Intl.DateTimeFormat('ru-RU', {...kaliningrad, hour: '2-digit', minute: '2-digit', hourCycle: 'h23'})

function dueLabel(iso) {
  if (!iso) return '—'
  const date = new Date(iso)
  return dayMonth.format(date) + ' · ' + clock.format(date)
}
function shortDateTime(iso) {
  const date = new Date(iso)
  return shortDate.format(date) + ' · ' + clock.format(date)
}
function clockLabel(format, now = new Date()) {
  const updated = state.updatedAt ? new Date(state.updatedAt) : now
  if (format === 'updated') {
    const date = shortDate.format(updated)
    const day = date === shortDate.format(now) ? 'сегодня' : date
    return 'Последнее обновление · ' + day + ' в ' + clock.format(updated)
  }
  const date = (format === 'long' ? longDate : shortDate).format(now)
  return date + (format === 'long' ? ' · ' : ' • ') + clock.format(now)
}

const task = id => state.tasks.find(t => String(t.id) === String(id))
const active = () => state.tasks.filter(t => t.status !== 'done')
const attentionTasks = () => active().filter(t => ['block', 'review', 'late'].includes(t.status))
const esc = v => String(v ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;')
const nav = {home: 'Обзор', tasks: 'Поручения', mine: 'Мои задачи', review: 'Приёмка', team: 'Команда', projects: 'Проекты'}
const small = matchMedia('(max-width: 760px)')
const isPhone = () => small.matches || ['demo', 'morning'].includes(route) || route.startsWith('bot/')
const button = (title, to, cls = '') => `<button type="button" class="btn ${cls}" data-go="${to}">${title}</button>`
const badge = (status, title = labels[status]) => `<span class="badge ${status}">${title}</span>`
const heading = (title, sub = '', action = '') => `<div class="heading"><div><h1>${esc(title)}</h1><p>${esc(sub)}</p></div>${action}</div>`
const newButton = () => button('Новое поручение', 'new', 'blue create')
const fileLink = item => item?.submitted_file
  ? `<a href="/document?task=${item.id}${route === 'revision' ? '&from=revision' : ''}" class="file">${esc(item.submitted_file)}<img src="/assets/open.png" alt=""></a>`
  : ''
const initials = () => {
  const user = state.user
  if (!user) return ''
  return ((user.first_name[0] || '') + (user.last_name[0] || '')).toUpperCase()
}

// shortcut: срок вводится в локальном поясе браузера, показывается в Europe/Kaliningrad (как в макете)
function localInput(date) {
  const pad = number => String(number).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}
function defaultDeadline() {
  const date = new Date()
  date.setDate(date.getDate() + 1)
  date.setHours(16, 0, 0, 0)
  return localInput(date)
}

const botCopy = {
  request: ['Запрос статуса', 'Чек-ин · за 24 часа до срока', 'Саша, как с прайсом по новым позициям? Срок завтра в 16:00. Можно ответить голосом.'],
  voice: ['Ответ голосом', price.title, 'Записал: ждём закупочные цены от бухгалтерии. Руководитель увидит препятствие в обзоре.'],
  remind: ['Напоминание отправлено', price.title, 'Напомнил бухгалтерии о закупочных ценах. Препятствие остаётся открытым.'],
  delay: ['Запрос на перенос', price.title, 'Запрос передан руководителю. Пока действует срок 16 декабря, 16:00.'],
  ok: ['Ответ записан', price.title, 'Статус обновлён. Если что-то изменится, ответь в этом чате.'],
  submit: ['Сдать результат', price.title, 'Пришли готовый файл или ссылку. Я передам их на приёмку.'],
}

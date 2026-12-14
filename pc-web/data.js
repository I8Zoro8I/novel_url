'use strict'
const mobile = !!window.Native
const $ = id => document.getElementById(id)
const local = (key, fallback) => localStorage.getItem(key) === null ? fallback : JSON.parse(localStorage.getItem(key))
const save = (key, obj) => localStorage.setItem(key, JSON.stringify(obj))
const device = local('device', Math.random().toString(36).slice(2))
save('device', device)
let address = local('address', ''), token = local('token', '')
if (!mobile && location.hash) {
  token = location.hash.slice(1)
  save('token', token)
  history.replaceState(null, '', location.pathname)
}
let info = local('info', null)
let online = false, syncing = false, reconnect, sequence = 0
const calls = new Map()
window.receive = (id, status, data) => {
  const cb = calls.get(id)
  calls.delete(id)
  if(cb) cb({status, text: async () => data})
}

async function request(path, body, method = body ? 'POST' : 'GET', binary = false) {
  if (!token) throw Error('请先填写连接码')
  let res
  try {
    const payload = body ? JSON.stringify(body) : undefined
    if (mobile) {
      res = await new Promise(resolve => {
        const id = ++sequence
        calls.set(id, resolve)
        Native.request(id, address + '/api' + path, token, method, payload || '')
      })
    } else {
      res = await fetch('/api' + path, {method, body: payload, headers: {
        Authorization: 'Bearer ' + token, 'Content-Type': 'application/json'
      }})
    }
    if (!res.status) throw Error()
  } catch {
    setOnline(false)
    throw Error('未连接到电脑，请检查地址、网络和服务')
  }
  if (binary && res.status === 200) return res.blob()
  const data = await res.text()
  if (res.status >= 400) {
    let message
    try { message = JSON.parse(data).detail } catch {}
    throw Error(typeof message === 'string' ? message : '请求失败 ' + res.status)
  }
  return JSON.parse(data)
}

function setOnline(value) {
  online = value
  $('status').textContent = online ? '● 已连接' : '○ 离线'
  $('status').className = online ? 'on' : ''
}
const states = local('states', {})
let cursor = local('cursor', 0)
function state(key) { return states[key] && states[key].value }
function put(key, value) {
  states[key] = {key, value, device, stamp: Math.max(Date.now(), ((states[key] || {}).stamp || 0) + 1), dirty: true}
  save('states', states)
  clearTimeout(reconnect)
  reconnect = setTimeout(() => synchronize().catch(() => {}), 850)
}
async function synchronize(full = false) {
  if (syncing || !token) return
  syncing = true
  try {
    const remote = await request('/info')
    if (info && info.library !== remote.library) {
      throw Error('连接到不同书库，请先在设置中确认切换')
    }
    info = remote
    save('info', info)
    const changes = Object.values(states).filter(v => v.dirty)
    // Include the server's winning values when an offline edit loses a conflict.
    const result = await request('/sync', {since: full || changes.length ? 0 : cursor, changes})
    for (const v of result.changes) {
      const current = states[v.key]
      if (!current || !current.dirty || changes.includes(current)) states[v.key] = v
    }
    save('states', states)
    cursor = result.cursor
    save('cursor', cursor)
    save('lastSync', Date.now())
    setOnline(true)
  } catch (err) {
    setOnline(false)
    throw err
  } finally { syncing = false }
}

let database
function openCache() {
  if (!database) database = new Promise((resolve,reject) => {
    const open = indexedDB.open('shijuan', 1)
    open.onupgradeneeded = () => {
      open.result.createObjectStore('books')
      open.result.createObjectStore('bodies')
    }
    open.onsuccess = () => resolve(open.result)
    open.onerror = () => reject(open.error)
  })
  return database
}
async function cache(table, action, ...args) {
  const db = await openCache()
  return new Promise((resolve, reject) => {
    const tx = db.transaction(table, ['get','getAll','getAllKeys'].includes(action) ? 'readonly' : 'readwrite')
    const req = tx.objectStore(table)[action](...args)
    tx.oncomplete = () => resolve(req.result)
    tx.onabort = () => reject(tx.error || Error('本地存储失败'))
  })
}
async function hash(text) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text))
  return Array.from(new Uint8Array(bytes), v => v.toString(16).padStart(2,'0')).join('')
}
let transferring = false
async function downloadBook(id) {
  if (transferring) throw Error('已有同步任务正在运行')
  transferring = true
  try {
    const book = await request('/books/' + id)
    const keys = new Set(await cache('bodies','getAllKeys'))
    const list = book.chapters.map(c => c.sha)
    const missing = []
    for (const sha of list) {
      if (!keys.has(sha) || await hash(await cache('bodies','get',sha)) !== sha) missing.push(sha)
    }
    for (let i=0; i<missing.length; i+=8) {
      toast('正在同步 ' + (list.length - missing.length + i) + ' / ' + list.length, 20000)
      const batch = missing.slice(i,i+8)
      const bodies = await request('/bodies',{hashes:batch})
      for (const key of batch) {
        if (typeof bodies[key] !== 'string' || await hash(bodies[key]) !== key) throw Error('章节校验失败')
        await cache('bodies','put',bodies[key],key)
      }
    }
    await cache('books','put',book,id)
    toast('已存到手机 · 新增 ' + missing.length + ' 章')
  } finally { transferring = false }
}
async function removeLocal(id) {
  if (transferring) throw Error('请等待同步完成')
  await cache('books','delete',id)
  const keep = new Set((await cache('books','getAll')).flatMap(b => b.chapters.map(c => c.sha)))
  for (const sha of await cache('bodies','getAllKeys')) {
    if (!keep.has(sha)) await cache('bodies','delete',sha)
  }
}
setInterval(() => {
  if (token && !document.hidden) synchronize().catch(() => {})
}, 18000)
window.addEventListener('online', () => synchronize().catch(() => {}))

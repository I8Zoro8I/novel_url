'use strict'
const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const nameOf = b => b.alias || b.title
const date = t => t ? new Date(t).toLocaleString('zh-CN',{hour12:false}) : '尚未同步'
const btn = (label, action, arg='', css='') => `<button class="${css}" data-act="${action}" data-id="${esc(arg)}">${esc(label)}</button>`
let route = '', books = [], current, search = '', category = '', notice, tab = 'all'
const tabs = mobile ? {home:'我的书架',remote:'PC 书库',settings:'同步设置'} : {home:'我的书架',jobs:'下载管理',settings:'设置'}
function toast(text, delay = 3000) {
  if ($('popup').open) {
    let notice = $('modalNotice')
    if (!notice) { notice=document.createElement('p'); notice.id='modalNotice'; notice.className='danger'; $('popup').append(notice) }
    notice.textContent=text
    return
  }
  $('toast').textContent = text
  $('toast').hidden = false
  clearTimeout(notice)
  notice = setTimeout(() => $('toast').hidden = true, delay)
}
function dialog(title, body) {
  $('popup').innerHTML = `<div class="row"><h2>${esc(title)}</h2>${btn('关闭','close','','link')}</div>` + body
  $('popup').showModal()
}
function head(title, actions='') {
  return `<div class="row heading"><h1>${esc(title)}</h1><div class="actions">${actions}</div></div>`
}
const progress = id => state('progress:'+id) || {}
const favorite = id => !!state('favorite:'+id)
async function go(next) {
  $('popup').close()
  route = next
  $('nav').innerHTML = Object.keys(tabs).map(key => btn(tabs[key], 'go', key, key===route?'selected':'')).join('')
  $('view').innerHTML = '<p class="hint">正在读取…</p>'
  window.scrollTo(0,0)
  try {
    if (route === 'settings') return settings()
    if (route === 'jobs') return await jobs()
    const remote = route==='remote'
    const rows = mobile && !remote ? await cache('books','getAll') : await request('/books')
    if (route !== next) return
    books = rows
    search = category = ''
    tab = 'all'
    const cats = [...new Set(books.map(b=>b.category).filter(Boolean))]
    const actions = remote ? btn('刷新','go','remote') : mobile ? btn('同步本地书籍','updateAll') :
      btn('全部更新','updateAll') + btn('＋ 添加小说','add','','primary')
    $('view').innerHTML = head(tabs[next],actions) +
      `<div class="tools"><div id="filters"></div><div><input id="search" placeholder="搜索书名、作者" type="search">
      <select id="category"><option value="">全部分类</option>${cats.map(c=>`<option>${esc(c)}</option>`).join('')}</select></div></div>
      <div id="shelf"></div>`
    $('search').oninput = e => { search = e.target.value; shelf() }
    $('category').onchange = e => { category = e.target.value; shelf() }
    shelf()
  } catch(err) {
    $('view').innerHTML = `<div class="empty">${esc(err.message)}<p>${btn('连接设置','go','settings')}</p></div>`
  }
}
function shelf() {
  $('filters').innerHTML = [['all','全部'],['recent','最近阅读'],['fav','收藏']].map(([v,t]) =>
    btn(t,'filter',v,tab===v?'pill active':'pill')).join('')
  let list = books.filter(b => (!category || category === b.category) &&
    [b.alias,b.title,b.author].join(' ').toLowerCase().includes(search.toLowerCase()))
  if (tab==='recent') list = list.filter(b=>progress(b.id).time).sort((a,b)=>progress(b.id).time-progress(a.id).time)
  if (tab==='fav') list = list.filter(b=>favorite(b.id))
  if (!list.length) {
    $('shelf').innerHTML = `<div class="empty"><div class="seal">卷</div><h2>${books.length?'没有匹配的书籍':'书架还是空的'}</h2>
      ${books.length?'试试其他关键词或分类':mobile?(route==='remote'?'请先在电脑上添加小说':btn('去 PC 书库下载','go','remote','primary')):'粘贴目录页或章节页地址，保存为可离线阅读的书。<p>'+btn('添加第一本书','add','','primary')+'</p>'}</div>`
    return
  }
  $('shelf').innerHTML = `<div class="grid">${list.map(b=>{
    const p = progress(b.id)
    const remote = route==='remote'
    const color = ['#42645c','#835343','#4f6076','#826933','#67556d'][parseInt(b.id[0],16)%5]
    return `<section class="book">
      <button class="cover" style="background-color:${color}" data-act="${remote?'download':'detail'}" data-id="${b.id}">
        <span>${esc(nameOf(b).slice(0,14))}</span><small>拾卷藏书</small></button>
      <div class="meta"><small>${esc(b.category || '未分类')} · ${b.total} 章</small>
      <h2>${esc(nameOf(b))}</h2><p>${esc(b.author || '佚名')}</p>
      <div class="sub">${p.time?'已读 '+p.percent+'%':esc(b.latest)}</div>
      <div class="actions">${remote?btn('下载 / 更新','download',b.id,'primary'):btn(p.time?'继续阅读':'开始阅读','read',b.id,'primary')+btn('目录','detail',b.id,'link')}</div></div></section>`
  }).join('')}</div>`
}
async function loadBook(id) {
  return mobile ? cache('books','get',id) : request('/books/'+id)
}
async function detail(id) {
  current = await loadBook(id)
  const b = current
  route='detail'
  $('view').innerHTML = btn('‹ 我的书架','go','home','link') + head(nameOf(b),
    btn('继续阅读','read',id,'primary') + btn(favorite(id)?'★ 已收藏':'☆ 收藏','favorite',id) +
    (mobile ? btn('同步到手机','download',id) : btn('增量更新','update',id) + btn('管理','manage'))) +
    `<div class="panel"><b>${esc(b.author||'佚名')}</b> · ${esc(b.site)} · ${b.total} 章 · ${esc(date(b.updated))}
    <p>${esc(b.summary)}</p><div class="actions">${mobile ? btn('移除本地副本','remove',id,'danger') :
      btn('导出 TXT / JS','exportOptions','', 'primary') + btn('导出 HTML','export','html')}</div></div>
    <div class="row"><h2>章节目录</h2><input id="find" type="search" placeholder="查找章节"></div><div id="chapters"></div>`
  chapterList('')
  $('find').oninput = e => chapterList(e.target.value)
}
function chapterList(query) {
  $('chapters').innerHTML = current.chapters.map((c,i)=>c.title.includes(query)?
    btn(c.title,'chapter',i,progress(current.id).chapter===c.id?'chapter active':'chapter'):'').join('')
}
function manage() {
  const b = current
  dialog('书籍管理', `<form id="edit"><label>书名<input name="alias" maxlength="160" value="${esc(nameOf(b))}"></label>
    <label>分类<input name="category" maxlength="60" value="${esc(b.category)}"></label>
    <button class="primary">保存更改</button></form><hr><small>来源 · ${esc(b.url)}<br>文件 · ${esc(b.path)}</small>
    <div class="actions">${btn('重新下载','fresh',b.id)+btn('删除书籍','remove',b.id,'danger')}</div>`)
}
function add() {
  dialog('添加小说', `<form id="add"><label>小说网址<input name="url" type="url" placeholder="https://" required autofocus></label>
    <p>请仅下载允许个人保存的公开作品。</p>
    ${btn('填入《三国演义》示例','sample','','link')} <button class="primary">开始下载</button></form>`)
}
function exportOptions() {
  if (mobile) return toast('请在电脑端导出小说文件')
  const total = current.chapters.length
  dialog('分组导出', `<form id="export"><label>导出格式
      <select name="format" data-export-field="format"><option value="txt">TXT</option><option value="js">JS</option></select>
    </label><label>每个文件包含章节数
      <input name="group" data-export-field="group" type="number" min="1" step="1" value="5" required>
    </label><p>预计生成文件数量：<b id="exportCount">${Math.ceil(total / 5)}</b></p>
    <p id="exportStatus" class="hint">导出会生成 ZIP 文件，原书库内容不会改变。</p>
    <button class="primary">开始导出</button></form>`)
  const updateCount = () => {
    const value = Number($('export').elements.group.value)
    $('exportCount').textContent = Number.isInteger(value) && value > 0 ? Math.ceil(total / value) : '—'
  }
  $('export').elements.group.oninput = updateCount
}
const prompted = new Set()
async function jobs() {
  const rows = await request('/jobs')
  if (route !== 'jobs') return
  const names = {downloading:'下载中',analyzing:'正在分析',resuming:'正在恢复',pending:'排队中',paused:'已暂停',cancelled:'已取消',failed:'失败',completed:'已完成',
    verification_required:'待人工验证',verification_queued:'验证排队中',verification_opening:'正在打开验证窗口',verifying:'等待验证确认'}
  const canVerify = ['localhost','127.0.0.1','[::1]'].includes(location.hostname)
  const verificationWindow = ['verification_queued','verification_opening','verifying']
  const waiting = rows.find(j=>j.verification_phase==='verification_required' && !prompted.has(j.id))
  if (canVerify && waiting && !$('popup').open) {
    prompted.add(waiting.id)
    dialog('需要人工验证', `<p>${esc(waiting.title)}</p><p>${esc(new URL(waiting.url).hostname)}</p>
      <div class="actions">${btn('打开验证窗口','verify',waiting.id,'primary')}${btn('稍后验证','close')}</div>`)
  }
  $('view').innerHTML = head('下载管理',btn('＋ 添加小说','add','','primary')) +
    (rows.map(j=>`<div class="panel"><div class="row"><b>${esc(j.title)}</b><small>${names[j.verification_phase||j.state]}</small></div>
      <progress max="${j.total||1}" value="${j.done}"></progress>
      <div class="row"><span>${j.done} / ${j.total} 章　失败 ${j.failed}　${(j.speed/1024).toFixed(1)} KB/s</span><div class="actions">
      ${['downloading','analyzing','resuming','pending'].includes(j.state)?btn('暂停','pause',j.id):''}
      ${['paused','failed'].includes(j.state)?btn(j.state==='failed'?'重试':'继续','resume',j.id):''}
      ${canVerify && j.verification_phase==='verification_required'?btn('打开验证窗口','verify',j.id,'primary'):''}
      ${canVerify && j.verification_phase==='verifying'?btn('我已验证，继续下载','verified',j.id,'primary'):''}
      ${canVerify && verificationWindow.includes(j.verification_phase)?btn('稍后验证','defer_verification',j.id):''}
      ${['paused','downloading','analyzing','resuming','pending','waiting_verification'].includes(j.state)?btn('取消','cancel',j.id,'danger'):''}
      ${j.state==='completed'?btn('查看书籍','detail',j.book):''}</div></div>
      ${!canVerify && j.state==='waiting_verification'?'<p>请在运行拾卷的电脑上打开本机书库完成验证。</p>':''}
      ${j.error?`<p class="danger">${esc(j.error)}</p>`:''}</div>`).join('') || '<div class="empty">暂无下载任务</div>')
}
function settings() {
  $('view').innerHTML = head(tabs.settings) + `<div class="panel"><h2>连接电脑</h2>
    <form id="connect">${mobile?`<label>PC 局域网地址<input type="url" name="address" required placeholder="http://192.168.1.8:8765" value="${esc(address)}"></label>`:
    `<p>手机填写以下地址，连接码见启动窗口。</p><b>${esc(info && info.addresses && info.addresses.join('　') || '本机访问')}</b>`}
    <label>连接码<input name="token" type="password" value="${esc(token)}" required autocomplete="off"></label>
    <button class="primary">连接并同步</button></form>
    <p>上次同步　${date(local('lastSync',0))}　·　待上传 ${Object.values(states).filter(s=>s.dirty).length} 项</p>
    ${btn('全量同步阅读记录','sync')}</div>
    ${mobile?'':`<div class="panel"><div class="row"><h2>网站解析器</h2>${btn('编辑规则','rules')}</div>${(info && info.parsers||[]).map(p=>`<p><b>${esc(p.name)}</b>　${esc(p.hosts.join('、') || '其他站点自动尝试')}</p>`).join('')}
    <small>扩展规则见项目 docs/parsers.md。请在可信网络中使用本服务。</small></div>`}`
}
async function editRules() {
  const rows = await request('/rules')
  dialog('自定义解析器',`<form id="rules"><p>每个域名一条规则，保存后优先使用。请输入 JSON 数组，删除规则可移除对应条目。</p>
    <textarea name="rules" rows="12" required>${esc(JSON.stringify(rows,null,2))}</textarea>
    <p><small>例如 [{"host":"books.example","links":".list a","content":"article"}]</small></p>
    <button class="primary">校验并保存</button><p id="ruleError" class="danger"></p></form>`)
}
async function submit(form) {
  const data = Object.fromEntries(new FormData(form))
  if(form.id==='rules') {
    try {
      await request('/rules',JSON.parse(data.rules),'PUT')
      await synchronize(true)
      $('popup').close()
      settings()
    } catch(e) { $('ruleError').textContent=e.message }
  } else if (form.id==='add') {
    await request('/jobs',data)
    await go('jobs')
  } else if (form.id==='export') {
    const status = $('exportStatus')
    const group = Number(data.group)
    if (!Number.isInteger(group) || group < 1) throw Error('每个文件的章节数必须是正整数')
    status.textContent = '正在生成导出文件…'
    try {
      const blob = await request('/books/'+current.id+'/export/'+data.format+'?group='+group,null,'GET',true)
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = nameOf(current)+'-'+data.format+'-'+group+'.zip'
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),10000)
      $('popup').close()
      toast('导出完成')
    } catch (err) {
      status.textContent = '导出失败：' + err.message
      throw err
    }
  } else if (form.id==='edit') {
    await request('/books/'+current.id,data,'PATCH')
    $('popup').close()
    await detail(current.id)
  } else if (form.id==='connect') {
    const old = [address,token]
    if (mobile) address = data.address.trim().replace(/\/+$/,'')
    token = data.token.trim()
    try {
      const remote = await request('/info')
      if (info && info.library !== remote.library) {
        if (transferring || !confirm('切换书库将清除本设备的离线副本和未同步记录，确定切换？')) throw Error('已取消切换')
        if (mobile) for (const table of ['books','bodies']) await cache(table,'clear')
        for (const k of Object.keys(states)) delete states[k]
        cursor = 0
        info = null
        for (const k of ['states','cursor','info']) localStorage.removeItem(k)
      }
      save('address',address)
      save('token',token)
    } catch (e) { [address,token]=old; throw e }
    await synchronize(true)
    await go(mobile?'remote':'home')
  }
}
async function action(a,id) {
  switch(a) {
    case 'go': return go(id)
    case 'close': return $('popup').close()
    case 'theme': {
      const choices = [['system','跟随系统'],['light','浅色'],['dark','深色']]
      return dialog('外观', '<div class="actions themeChoices">' + choices.map(([mode,label]) =>
        `<button type="button" data-act="setTheme" data-id="${mode}" aria-pressed="${mode === appearance.mode}">${label}</button>`).join('') + '</div>')
    }
    case 'setTheme': appearance.set(id); return $('popup').close()
    case 'filter': tab=id; return shelf()
    case 'add': return add()
    case 'sample': $('add').elements.url.value='https://www.gushiwen.cn/guwen/book_7c943e528bd4.aspx'; return
    case 'detail': return detail(id)
    case 'exportOptions': return exportOptions()
    case 'rules': return editRules()
    case 'manage': return manage()
    case 'read': current=await loadBook(id); return read()
    case 'chapter': return read(Number(id),0)
    case 'favorite': put('favorite:'+id,!favorite(id)); return detail(id)
    case 'sync': await synchronize(true); settings(); return toast('阅读记录已同步')
    case 'download': await downloadBook(id); if(route==='detail') await detail(id); return
    case 'updateAll':
      if (!books.length) return toast('书架暂无书籍')
      if (!confirm('确认更新全部 '+books.length+' 本书？')) return
      for (const b of books) mobile ? await downloadBook(b.id) : await request('/jobs',{url:b.url})
      return go(mobile?'home':'jobs')
    case 'fresh': case 'update':
      if (a==='fresh' && !confirm('重新抓取所有章节？')) return
      await request('/jobs',{url:current.url,fresh:a==='fresh'})
      return go('jobs')
    case 'remove':
      if (!confirm(mobile?'移除本机副本？PC 书库仍会保留。':'从电脑删除书籍和导出文件？')) return
      if(mobile) await removeLocal(id)
      else await request('/books/'+id,undefined,'DELETE')
      return go('home')
    case 'export': {
      const blob = await request('/books/'+current.id+'/export/'+id,null,'GET',true)
      const link = document.createElement('a')
      link.href = URL.createObjectURL(blob)
      link.download = nameOf(current)+'.'+id
      link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),10000)
      return
    }
    case 'pause': case 'resume': case 'cancel': case 'verify': case 'verified': case 'defer_verification':
      if (a==='cancel' && !confirm('取消此任务？已校验章节可在下次更新时复用。')) return
      await request('/jobs/'+id+'/'+a,{})
      if (a==='verify') $('popup').close()
      return jobs()
    default: return readerAction(a,id)
  }
}
document.addEventListener('click',e=>{
  const b=e.target.closest('[data-act]')
  if (!b) return
  e.preventDefault()
  action(b.dataset.act,b.dataset.id).catch(err=>toast(err.message))
})
document.addEventListener('submit',e=>{
  e.preventDefault()
  submit(e.target).catch(err=>toast(err.message))
})
setInterval(()=>{if(route==='jobs' && !document.hidden) jobs().catch(()=>{})},2000)
window.addEventListener('DOMContentLoaded', async ()=>{
  setOnline(false)
  if (!mobile && token) await synchronize().catch(e=>toast(e.message))
  await go(!token?'settings':'home')
  if (mobile && token) synchronize().catch(()=>{})
})

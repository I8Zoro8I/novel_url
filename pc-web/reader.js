'use strict'
let index = 0, full = false, scrollTimer, loadId = 0, chapterText = ''
const reader = $('reader')
function prefs() {
  return {size:21,line:1.95,font:'serif',theme:'paper',format:'html',...state('settings')}
}
function styleReader() {
  const s = prefs()
  reader.className = s.theme
  Object.assign($('text').style,{fontSize:s.size+'px',fontFamily:s.font,lineHeight:s.line})
}
function position() {
  const el = $('page')
  return el.scrollTop / Math.max(1,el.scrollHeight-el.clientHeight)
}
function saveProgress() {
  if(reader.hidden) return
  clearTimeout(scrollTimer)
  const pos = position()
  const percent = Math.min(100,Math.round(1000*(index+pos)/current.chapters.length)/10)
  $('percent').textContent = percent+'%'
  put('progress:'+current.id,{chapter:current.chapters[index].id,pos,percent,time:Date.now()})
}
function drawText() {
  const area = $('text')
  area.textContent=''
  if (prefs().format==='txt') area.textContent = chapterText
  else for(const line of chapterText.split('\n')) {
    const p=document.createElement('p')
    p.textContent=line
    area.append(p)
  }
}
async function read(next,offset) {
  const id=++loadId, chs=current.chapters
  const p=progress(current.id)
  if(next===undefined) {
    next=Math.max(0,chs.findIndex(c=>c.id===p.chapter))
    offset=chs[next].id===p.chapter?p.pos:0
  }
  if(!chs[next]) return toast('已到首章或末章')
  const ch=chs[next]
  const body=mobile ? await cache('bodies','get',ch.sha) : (await request('/bodies',{hashes:[ch.sha]}))[ch.sha]
  if(!body || (mobile && await hash(body)!==ch.sha)) throw Error('本地章节缺失，请重新同步')
  if(id!==loadId) return
  $('popup').close()
  clearTimeout(scrollTimer)
  index=next
  chapterText=body
  reader.hidden=false
  if(mobile) Native.brightness(local('brightness',-1))
  document.body.style.overflow='hidden'
  reader.innerHTML=`<div class="readerBar">${btn('‹ 返回','back')}<small id="percent"></small>
    <div>${btn('目录','toc')}${btn('书签','marks')}${btn('排版','prefs')}</div></div>
    <div id="page"><article><small>${esc(nameOf(current))}　/　第 ${index+1} 章</small>
    <h1>${esc(ch.title)}</h1><div id="text"></div>
    <div class="row turn">${btn('上一章','prev')}${btn('下一章','next')}</div></article></div>`
  styleReader()
  drawText()
  const pane=$('page')
  pane.scrollTop=(offset||0)*(pane.scrollHeight-pane.clientHeight)
  saveProgress()
  pane.onscroll=()=>{
    clearTimeout(scrollTimer)
    scrollTimer=setTimeout(saveProgress,200)
  }
}
function preferences() {
  const s=prefs()
  function select(key,label,items) {
    const options=items.map(([k,t])=>`<option value="${k}" ${s[key]===k?'selected':''}>${t}</option>`).join('')
    return `<label>${label}<select data-pref="${key}">${options}</select></label>`
  }
  dialog('阅读排版',
    `<label>字号<input type="range" min="15" max="36" data-pref="size" value="${Number(s.size)}"></label>
    <label>行距<input type="range" min="1.3" max="2.6" step=".05" data-pref="line" value="${Number(s.line)}"></label>`+
    select('font','字体',[['serif','宋体 / 衬线'],['sans-serif','黑体 / 无衬线'],['monospace','等宽']])+
    select('theme','背景',[['paper','暖纸'],['white','日间'],['green','青瓷'],['night','夜间']])+
    select('format','阅读格式',[['html','HTML 段落'],['txt','TXT 纯文本']])+
    (mobile?`<label>屏幕亮度<input type="range" min=".04" max="1" step=".02" value="${Number(local('brightness',.5))}" id="brightness"></label>${btn(full?'退出全屏':'全屏阅读','full')}`:''))
  $('popup').oninput=e=>{
    if(e.target.id==='brightness'){
      Native.brightness(+e.target.value)
      save('brightness',+e.target.value)
      return
    }
    const key=e.target.dataset.pref
    if(!key) return
    const pos=position()
    put('settings',{...prefs(),[key]:e.target.type==='range'?+e.target.value:e.target.value})
    if(key==='format') drawText()
    styleReader()
    $('page').scrollTop=pos*($('page').scrollHeight-$('page').clientHeight)
  }
}
function marks() {
  const keys=Object.keys(states).filter(k=>k.startsWith('mark:'+current.id+':') && state(k))
  const rows=keys.map(k=>`<div class="row mark">${btn(state(k).title,'jump',k,'link')}${btn('删除','unmark',k,'danger')}</div>`)
  dialog('书签',btn('＋ 标记当前位置','mark','','primary')+rows.join(''))
}
async function readerAction(a,id) {
  switch(a) {
    case 'back':
      saveProgress()
      loadId++
      reader.hidden=true
      document.body.style.overflow=''
      if(mobile){ Native.fullscreen(false); Native.brightness(-1); full=false }
      if(route==='detail') await detail(current.id)
      else shelf()
      return
    case 'prev': return read(index-1,0)
    case 'next': return read(index+1,0)
    case 'prefs': return preferences()
    case 'full': full=!full; Native.fullscreen(full); $('popup').close(); return
    case 'toc':
      dialog('章节目录',`<select id="jump">${current.chapters.map((c,i)=>
        `<option value="${i}" ${i===index?'selected':''}>${esc(c.title)}</option>`).join('')}</select><p>${btn('跳转','goto','','primary')}</p>`)
      return
    case 'goto': return read(+$('jump').value,0)
    case 'marks': return marks()
    case 'mark': {
      const c=current.chapters[index]
      put('mark:'+current.id+':'+device+'-'+Date.now(),{chapter:c.id,pos:position(),title:c.title+' · '+Math.round(position()*100)+'%'})
      return marks()
    }
    case 'jump': {
      const m=state(id)
      return read(current.chapters.findIndex(c=>c.id===m.chapter),m.pos)
    }
    case 'unmark': if(confirm('删除此书签？')) {put(id,null);marks()} return
  }
}
window.backPressed=()=>{
  if($('popup').open) $('popup').close()
  else if(!reader.hidden) readerAction('back')
  else if(route!=='home') go('home')
  else Native.minimize()
}
document.addEventListener('visibilitychange',()=>{if(document.hidden) saveProgress()})
window.addEventListener('pagehide',saveProgress)
document.addEventListener('keydown',e=>{
  if(!reader.hidden && !$('popup').open){
    const a={ArrowRight:'next',ArrowLeft:'prev',Escape:'back'}[e.key]
    if(a) readerAction(a).catch(err=>toast(err.message))
  }
})

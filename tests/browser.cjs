// Use a throwaway library with at least two chapters. Pass its PC URL and token via environment.
const { chromium }=require('playwright')
const assert=require('node:assert/strict')
const host=process.env.TEST_HOST, token=process.env.TEST_TOKEN
async function main(){
  const browser=await chromium.launch({channel:process.env.BROWSER || 'chrome',headless:true})
  const errors=[]
  async function page(width) {
    const p=await browser.newPage({viewport:{width,height:840}})
    p.setDefaultTimeout(8000)
    p.on('pageerror',ex=>{errors.push(ex.message);console.error(ex.message)})
    return p
  }
  try {
    const pc=await page(1280)
    const click=(p,act)=>p.locator(`[data-act="${act}"]`).first().click()
    await pc.goto(host+'/#'+token)
    await pc.locator('[data-act=go][data-id=jobs]').click()
    await pc.getByText('已完成',{exact:true}).waitFor()
    await click(pc,'detail')
    await pc.locator('.chapter').nth(1).waitFor()
    await click(pc,'chapter')
    await pc.locator('#text').waitFor()
    await click(pc,'next')
    await pc.waitForFunction(()=>index===1)
    await click(pc,'prefs')
    await pc.selectOption('[data-pref="theme"]','night')
    await pc.selectOption('[data-pref="format"]','txt')
    await click(pc,'close')
    assert(await pc.locator('#reader.night').count())
    await click(pc,'back')
    await pc.evaluate(()=>synchronize(true))
    if(process.env.SHOTS) await pc.screenshot({path:process.env.SHOTS+'/detail.png'})
    const phone=await page(390)
    await phone.addInitScript(()=>{
      window.Native={brightness(){},fullscreen(){},async request(i,url,t,m,b){
        try {
          if(window.disconnected) throw Error()
          const res=await fetch(url,{method:m,headers:{Authorization:'Bearer '+t,'Content-Type':'application/json'},body:b||undefined})
          receive(i,res.status,await res.text())
        } catch { receive(i,0,'') }
      }}
    })
    await phone.goto(host)
    await phone.fill('[name=address]',host)
    await phone.fill('[name=token]',token)
    await phone.click('#connect button')
    await click(phone,'download')
    await phone.waitForFunction(()=>document.querySelector('#toast').textContent.includes('已存到手机'),null,{timeout:60000})
    await phone.evaluate(()=>downloadBook(books[0].id))
    assert.match(await phone.innerText('#toast'),/新增 0 章/)
    await phone.addInitScript(()=>{window.disconnected=true})
    await phone.reload()
    await phone.locator('[data-act=read]').first().waitFor()
    if(process.env.SHOTS) await phone.screenshot({path:process.env.SHOTS+'/phone.png'})
    await click(phone,'read')
    await phone.waitForFunction(()=>index===1)
    await click(phone,'marks')
    await click(phone,'mark')
    await click(phone,'close')
    await click(phone,'back')
    await phone.evaluate(async()=>{window.disconnected=false;await synchronize(true)})
    assert(await pc.evaluate(async()=>{await synchronize(true);return Object.keys(states).some(k=>k.startsWith('mark:'))}))
    assert.deepEqual(errors,[])
    console.log('PC reader, two-device sync, incremental cache, offline reload and bookmarks passed')
  } finally { await browser.close() }
}
main().catch(e=>{console.error(e);process.exitCode=1})

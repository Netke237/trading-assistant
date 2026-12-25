// Adapt the Lane A probe to a new output directory. Never rewrite historical artifacts.
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const {execFileSync} = require('node:child_process')
const sha = data => require('node:crypto').createHash('sha256').update(data).digest('hex')
const frontend = path.resolve(__dirname, '../../../../frontend')
const req = require('node:module').createRequire(frontend+'/package.json')
process.chdir(frontend)
req('ts-node').register({transpileOnly:true, compilerOptions:{module:'CommonJS',moduleResolution:'node'}})
const {chromium,expect} = req('@playwright/test')
const {setupApiMocks,MOCK_SCAN_CANDIDATE} = req('./e2e/fixtures/api-mocks.ts')
const audit = '../../../superpowers/audits/app-audit/APP-AUDIT-INVENTORY/'
const inventory = require(audit+'inventory.json')
const base = 'http://127.0.0.1:3192'
const output = __dirname+'/before/'
const screens = [], ledger = []
fs.mkdirSync(output,{recursive:true})

async function capture(page,id,details={}) {
  const name = id.replaceAll(':','-')
  const inventory = details.ids ?? {
    integrated:['I05'], options:['I03','I10','I17'], stocks:['I04','I10'],
    report:['I06','I07'], tuning:['I15'], chart:['I11']
  }[id.split(':')[0]]
  assert(inventory, id)
  const controls = await page.evaluate(()=>Array.from(document.querySelectorAll(
    'button,a[href],input,select,textarea,summary,canvas,[tabindex],[role="switch"],[role="tab"],[role="checkbox"],[role="button"],[contenteditable]'
  )).filter(n=>n.checkVisibility({visibilityProperty:true})).map(n=>[
    n.closest('aside')?'rail':'page', n.getAttribute('role')||n.type||n.localName,
    n.getAttribute('aria-label')||n.title||n.labels?.[0]?.innerText||n.placeholder||n.innerText.trim().slice(0,120)||n.name||n.id||'unlabelled',
    n.getAttribute('href'),n.matches(':disabled,[aria-disabled=true]'),
    n.getAttribute('aria-expanded')??n.getAttribute('aria-pressed')??n.getAttribute('aria-checked')??
      (n.type==='checkbox'||n.type==='radio'?n.checked:n.localName==='summary'?n.parentNode.open:n.value??null),
    n===document.activeElement
  ]))
  assert(controls.length, name)
  const rows = controls.map((control,i)=>JSON.stringify([name,i+1,...control]))
  ledger.push(...rows)
  const bytes = await page.screenshot({path:output+name+'.png',animations:'disabled'})
  screens.push({name,inventory,path:new URL(page.url()).pathname,
    fixture:details.fixture_identity??details.fixture_identities??name,
    observation:details.assertion??'rendered',export:details.export,
    png:sha(bytes),controls:rows.length,ledger:sha(rows.join('\n'))})
  console.log(name, controls.length, (await page.locator('body').innerText()).slice(-120).replaceAll('\n',' '))
}

async function run(browser,suite) {
  screens.length=ledger.length=0
  const context = await browser.newContext({viewport:{width:1440,height:1000},serviceWorkers:'block',
    locale:'en-US',timezoneId:'Europe/Berlin'})
  await context.routeWebSocket(/.*/,socket=>socket.close())
  await context.route('**/*',route=>{
    const r=route.request(), url=new URL(r.url())
    if(url.origin===base && r.method()==='GET' && !url.pathname.startsWith('/api/')) return route.continue()
    return route.abort()
  })
  const page = await context.newPage()
  page.on('pageerror',e=>console.error(e.message))
  page.setDefaultTimeout(25000)
  page.setDefaultNavigationTimeout(120000)
  // The fixture's non-POST scan handler uses continue. Send it through our deny rule.
  await setupApiMocks({route:(pattern,handler)=>page.route(pattern,route=>
    handler({request:()=>route.request(),fulfill:opts=>route.fulfill(opts),continue:()=>route.fallback()}))})
  const json = (url,body,status=200)=>page.route('**'+url,r=>r.fulfill({status,json:body}))
  for(const type of ['scan','stock-scan']){
    await json('/api/'+type+'/last',null)
    await json('/api/'+type+'/last-run',{status:'IDLE',updated_at:null})
  }
  await page.addInitScript(()=>{
    const seed=sessionStorage.getItem('audit-next-scan-seed')
    if(seed){
      localStorage.setItem('bamendjou-scan-store',seed)
      sessionStorage.removeItem('audit-next-scan-seed')
    }
  })
  const seed = state=>page.evaluate(state=>sessionStorage.setItem('audit-next-scan-seed',
    JSON.stringify({version:19,state})),state)
  const settled = async()=>{await page.waitForLoadState(); await page.waitForTimeout(900)}
  const goto = async url=>{assert((await page.goto(base+url)).ok(),url);await settled()}
  const shot = (name,ids,assertion,extra)=>capture(page,name,{ids,assertion,...extra})
  const button = name=>page.getByRole('button',{name})
  const step = n=>goto('/screener/step-'+n)
  const common = {scanState:'COMPLETED',context:{universe:'Custom',direction:'Bullish',
    horizon:'Swing (5-20d)',holdMin:5,holdMax:20}}
  if(suite==='classic'){
    await step('4-ranking')
    await expect(page.getByText(/Run a scan to see ranked candidates/)).toBeVisible()
    await shot('empty',['I09'],'No scan yet')
    await seed({...common,screenerMode:'options',scanResult:{scan_id:'test',timestamp:'2026-10-12T08:00:00Z',
      candidates:[MOCK_SCAN_CANDIDATE],rejected:[]}})
    await step('4-ranking')
    const [file]=await Promise.all([page.waitForEvent('download'),button('Export .xlsx').click()])
    const xml=execFileSync('unzip',['-p',await file.path(),'xl/worksheets/sheet1.xml'],{encoding:'utf8'})
    assert.match(xml,/r="B2"[^>]*><v>AAPL<\/v>/)
    assert.match(xml,/r="E2"[^>]*><v>82<\/v>/)
    await shot('ranking',['I02','I03','I09'],'Downloaded Rankings B2 and E2',{export:['AAPL',82]})
    await step('5-vol-events')
    await shot('volatility',['I10'])
    const harness={page,goto,json,settled,inventory,capture,MOCK_SCAN_CANDIDATE,
      mode:screenerMode=>seed({screenerMode}),storage:async()=>({}),
      surface:name=>inventory.definitions.find(d=>d.component===name)?.id,
      attempt:async(id,fn)=>{
        if(['tooltips:css-hover-focus','setup:populated-row-disclosures','boundary:position-card-minwidth'].includes(id))return
        console.log(id)
        await fn()
        if(id==='stocks:populated-position'){
          for(const [name,n] of [['stocks','4-stocks'],['backtest','6-backtest']]){
            await step(n)
            await expect(name==='stocks'?page.getByRole('heading',{name:'Choose a strategy'}):page.getByText(/MSFT/).first()).toBeVisible()
            await shot(name,['I04','I10'])
          }
        }
      }}
    await require(audit+'runtime/followup.cjs')(harness)
  }else if(suite==='setup'){
    await json('/settings/risk',{portfolioValue:100000,maxSinglePositionPct:0.05,maxLossPerTradePct:0.01,
      maxTotalExposurePct:0.25,maxSingleStockPositionPct:0.2,maxTotalStockExposurePct:1,
      maxConcurrentPositions:10,maxDailyRecommendations:5,premiumStopPct:0.5})
    await page.addInitScript(()=>localStorage.setItem('bamendjou:universe',JSON.stringify({version:1,state:{pick:'Custom',pickChosen:true,customRaw:''}})))
    await require(audit+'runtime/integrated-actions.cjs')({page,goto,json,capture,surface:()=>null,attempt:(_,fn)=>fn()})
    await page.locator('textarea').first().fill('')
    await button(/^Run Scan$/).click()
    await expect(page.getByText(/Custom universe is empty/)).toBeVisible()
    await shot('error',['I05'],'Run with blank Custom universe')
  }else if(suite==='populated'){
    await require('./populated.cjs')({page,shot,goto,json,expect,seed,common})
  }else if(suite==='followup'){
    await goto('/dashboard')
    await require('./more.cjs')({page,shot,step,goto,seed,button,expect,common,reportOnly:true})
    await require('./followup.cjs')({page,shot,goto,capture,step,seed,button,expect,json,common,MOCK_SCAN_CANDIDATE})
  }else if(suite==='other'){
    await goto('/dashboard')
    await require('./more.cjs')({page,shot,step,goto,seed,button,expect,common})
  }else{
    assert.equal(suite,'phone')
    await require('./phone.cjs')({page,shot,goto,json,expect})
  }
  await context.close()
  fs.writeFileSync(__dirname+'/'+suite+'-screens.json',JSON.stringify(screens,null,2)+'\n')
  fs.writeFileSync(__dirname+'/'+suite+'-controls.jsonl',ledger.join('\n')+'\n')
}
chromium.launch({executablePath:'/usr/bin/chromium'}).then(async browser=>{
  console.log(browser.version())
  try{for(const suite of process.argv.length>2?process.argv.slice(2):['classic','setup','other','phone','populated','followup'])await run(browser,suite)}finally{await browser.close()}
})

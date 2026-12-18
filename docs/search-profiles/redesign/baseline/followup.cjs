const assert = require('node:assert/strict')
const fs = require('node:fs')

module.exports=async({page,shot,goto,capture,step,seed,button,expect,json,common,MOCK_SCAN_CANDIDATE})=>{
  const date='2026-10-12T08:00:00Z'
  await seed({...common,screenerMode:'options',scanResult:{scan_id:'export-fixture',
    timestamp:date,candidates:[MOCK_SCAN_CANDIDATE],rejected:[]}})
  await step('7-trade-card')
  const exportJson=button('Export JSON')
  const [file]=await Promise.all([page.waitForEvent('download'),exportJson.click()])
  assert.equal(file.suggestedFilename(),'AAPL-trade-card.json')
  const exported=JSON.parse(fs.readFileSync(await file.path(),'utf8'))
  assert.equal(exported.symbol,MOCK_SCAN_CANDIDATE.symbol)
  assert.equal(exported.contract,MOCK_SCAN_CANDIDATE.contract)
  await shot('trade-card-json',['I10'],'Downloaded JSON preserves the synthetic symbol and contract',
    {export:[file.suggestedFilename(),exported.symbol,exported.contract]})

  const pair={stop:1,target:2}
  const profile={id:'fixture-profile',name:'Synthetic Swing',created_at:date,updated_at:date,schema_version:5,
    snapshot:{mode:'options',universe:{pick:'Custom',customRaw:'AAPL',minPriceRaw:'',maxPriceRaw:'',
      minCapRaw:'',maxCapRaw:'',capUnit:'B'},direction:'Bullish',horizonPreset:'Swing',holdMin:5,holdMax:15,
    scanOverrides:{min_stock_score:71},scanSettings:{confidenceGate:{enabled:false,cautionBelow:50,
      rejectBelow:40,atrMult:{intraday:pair,swing:pair,position:pair}}}}}
  await json('/api/search-profiles',[profile])
  await json('/api/scan-reports/latest/options',{category:'options',latest_attempt:null,previous_report:null})
  await json('/api/config/contract-rules',{min_stock_score:60})
  await seed({...common,screenerMode:'options',scanResult:null})
  await step('3-direction')
  const select=page.getByLabel('Search profile',{exact:true})
  await select.selectOption(profile.id)
  await expect(select).toHaveValue(profile.id)
  await shot('search-profile-loaded',['I01','I17'],'Applied the synthetic Swing search profile')
  await button('Execution Parameters').click()
  const override=page.getByRole('spinbutton',{name:'Min stock score',exact:true})
  await expect(override).toHaveValue('71')
  await override.scrollIntoViewIfNeeded()
  await shot('search-profile-override',['I01','I17'],'Loaded min stock score override of 71')
  await button('Reset to defaults').click()
  await expect(override).toHaveValue('35')
  await override.scrollIntoViewIfNeeded()
  await shot('search-profile-reset',['I01','I17'],'Reset restores the minimum score default of 35')

  const candles=JSON.parse(fs.readFileSync('../backend/tests/fixtures/AAPL_candles.json','utf8'))
  await page.context().route('**/api/candles/AAPL',route=>route.fulfill({json:candles}))
  await goto('/chart?symbol=AAPL')
  await expect(page.getByRole('textbox',{name:'Symbol'})).toHaveValue('AAPL')
  const [popup]=await Promise.all([page.waitForEvent('popup'),button(/Pop out/).click()])
  await expect(popup).toHaveURL(/\/chart\/standalone\?symbol=AAPL&interval=/)
  await expect(popup.getByRole('textbox',{name:'Symbol'})).toHaveValue('AAPL')
  await expect(popup.locator('canvas').first()).toBeVisible()
  await capture(popup,'chart-standalone',{ids:['I11'],fixture_identity:'AAPL',assertion:'Pop out opens a separate AAPL chart'})
  await popup.close()
}

module.exports=async({page,shot,step,goto,seed,button,expect,common,reportOnly=false})=>{
  const result={
    scan_id:'empty',timestamp:'2026-10-12T08:00:00Z',candidates:[],
    rejected:[{symbol:'DAY',reason:'insufficient history'}],
    pipeline:{scanned:1,failed_history:1,failed_score:0,failed_direction:0,failed_direction_unmeasured:0,
      failed_regime:0,failed_signal:0,failed_backtest:0,failed_shortlist:0,other_rejected:0,candidates:0}
  }
  await seed({...common,screenerMode:'stocks',stockScanResult:{...result,report_run_id:'fixture'}})
  await page.route('**/api/scan-reports/latest/stocks',r=>r.fulfill({json:{
    category:'stocks',previous_report:null,latest_attempt:{
      category:'stocks',run_id:'fixture',generation:1,status:reportOnly?'complete':'completed',trigger:'manual',persistence:'saved',
      started_at:result.timestamp,ended_at:result.timestamp,inputs:{request:{symbols:['DAY']}},
      diagnostics_available:true,diagnostics:{pipeline:result.pipeline,rejected:result.rejected,accepted_symbols:[]},
      result:{candidates:[]}
    }
  }}))
  await step('6-backtest')
  const opener=button(/Filter Breakdown/)
  await opener.press('Enter')
  const inspector=page.getByRole('dialog',{name:'Saved scan report'})
  if(reportOnly) await expect(inspector.getByText('stocks · complete · manual · generation 1 · saved')).toBeVisible()
  await inspector.getByRole('textbox').fill('DAY')
  await expect(inspector.getByRole('status').filter({hasText:'insufficient history'})).toContainText('insufficient history')
  await shot(reportOnly?'inspector-complete':'inspector',['I04','I06'],'Enter opens inspector, DAY lookup yields insufficient history')
  await page.keyboard.press('Escape')
  await expect(inspector).toHaveCount(0)
  await expect(opener).toBeFocused()
  await shot(reportOnly?'keyboard-complete':'keyboard',['I04','I06'],'Escape closes inspector and restores focus')
  if(reportOnly)return
  await seed({screenerMode:'options'})
  for(const name of ['1-regime','2-universe','3-direction']){
    await step(name)
    await shot(name,['I01','I06'])
  }
  for(const [name,id] of Object.entries({analysis:'I11',portfolio:'I12',journal:'I12',
    'strategy-watch':'I13',alerts:'I13',settings:'I17'})){
    await goto('/'+name)
    await shot(name,[id])
  }
  for(const [label,id] of Object.entries({'Scan':'I01','Strategy scan':'I04',Risk:'I10',
    Notifications:'I14',Data:'I16','Strategy Tuning':'I15'})){
    await page.locator('aside button').filter({has:page.getByText(label,{exact:true})}).click()
    await page.waitForTimeout(300)
    await shot('settings-'+label.toLowerCase().replace(' ','-'),[id])
  }
  await page.setViewportSize({width:390,height:844})
  await page.route('**/api/mobile-auth/session',r=>r.fulfill({status:401,json:{ok:false}}))
  const id='a'.repeat(32)
  await goto('/m#/scan/'+id)
  await expect(page.getByRole('heading',{name:'Locked'})).toBeVisible()
  await shot('mobile',['I14'],'Locked on 401')
  await page.route('**/api/mobile-auth/session',r=>r.fulfill({json:{ok:true}}))
  await page.route('**/api/scan-jobs/'+id,r=>r.fulfill({json:{
    id,origin:'phone',entry_id:'fixture',mode:'options',status:'succeeded',result_unavailable:false,
    summary:'Synthetic options',candidate_count:1,status_counts:{PASS:1,CAUTION:0,REJECT:0},
    finished_at:'2026-10-12T08:00:00Z',stale:true,error:null,
    candidates:[{symbol:'AAPL',price:185.2,score:82,status:'PASS',regime_alignment:null,
      iv_rank:null,event_days:null,event_label:null,event_veto:null,reward_risk:null}]
  }}))
  await page.reload()
  await expect(page.getByText('AAPL',{exact:true})).toBeVisible()
  await expect(page.getByRole('note')).toBeVisible()
  await shot('mobile-stale',['I08','I14'],'Synthetic successful session and stale phone result')
}

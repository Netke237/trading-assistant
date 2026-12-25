module.exports=async({page,shot,goto,json,expect,seed,common})=>{
  const date='2026-10-12T08:00:00Z'
  for(const path of ['/alerts/rules**','/api/watched-contracts/detail','/api/search-profiles','/api/data-sources'])await json(path,[])
  const supportedTypes=['TP_HIT','STOP_REACHED','STRUCTURAL_STOP_BREACHED','PREMIUM_STOP','TIME_STOP','EVENT_RISK','REGIME_CHANGE']
  await json('/settings/alert-delivery',{configured:true,masterEnabled:false,supportedTypes,
    enabledTypes:['STOP_REACHED'],dedupWindowMinutes:17,reminderIntervalHours:4,retentionDays:30,
    positionAlertRetentionDays:30,checkIntervalSeconds:60,positionSustainMinutes:0})
  await json('/settings/risk',{portfolioValue:100000,maxSinglePositionPct:0.05,maxLossPerTradePct:0.01,
    maxTotalExposurePct:0.25,maxSingleStockPositionPct:0.2,maxTotalStockExposurePct:1,
    maxConcurrentPositions:10,maxDailyRecommendations:5,premiumStopPct:0.5})
  await json('/broker/attempts',{attempts:[]})
  await json('/api/portfolio',[{recId:'REC-1',symbol:'AAPL',contract:'AAPL|STOCK',direction:'Bullish',
    entryDate:'2026-10-12',entryPrice:190,currentPrice:195,qty:10,stop:182,pnlDollar:50,pnlPct:2.63,
    targets:[{id:'T1',stockPrice:205,targetPrice:205,status:'PENDING'}]}])
  await json('/api/portfolio/history',[])
  await json('/api/portfolio/performance',{realizedToday:0,realizedWeek:0,realizedMonth:0,realizedYear:0,
    realizedCurve:[],equityCurve:[],openPnlCurve:[],lastSnapshotDate:null,snapshotSkippedOn:null,snapshotSkippedContracts:[]})
  await json('/api/alerts/episodes',{gapHours:24,retentionDays:30,generatedAt:date,episodes:[]})
  await json('/journal/entries**',[{id:'example',user_id:'fixture',entry_type:'trade',symbol:'AAPL',
    entry_date:date,instrument_type:'stock',direction:'long',entry_price:190,position_size:10,
    stop_loss:182,risk_dollars:80,execution_grade:4,status:'open',strategy_tag:'Pullback',
    thesis:'Synthetic journal trade',mistake_tags:[],created_at:date,updated_at:date,
    exit_price:null,net_pnl:null,lessons_learned:null,notes:null}])
  await json('/api/strategy-watch/',[{id:'test',symbol:'MSFT',strategy_key:'pullback_ema',
    direction:'Bullish',params_override:{},params_horizon:'Quarterly',hold_max_days:60,
    enabled:true,created_at:date,last_state:{phase:'idle',direction:null,entry_price:null,
      stop_price:null,target_price:null,last_event:null,last_event_at:null}}])
  await json('/api/strategy-watch/schedule',{enabled:false,mode:'eod',eod_time:'16:15',poll_hours:1,sustain_minutes:5})
  await json('/api/symbol/MSFT/info',{symbol:'MSFT',name:'Synthetic company'})
  for(const name of ['portfolio','journal','strategy-watch','alerts']){
    await goto('/'+name)
    const main=page.locator('#workspace')
    await expect(main).not.toContainText(/Failed to fetch|Delivery settings unavailable/i)
    if(name==='alerts'){
      await expect(main.locator('input[type=number][value="17"]')).toBeEnabled()
    }else{
      await expect(main).toContainText(name==='strategy-watch'?'MSFT':'AAPL')
    }
    await shot(name+'-populated',[['portfolio','journal'].includes(name)?'I12':'I13'],{
      portfolio:'AAPL stock position',journal:'AAPL journal trade','strategy-watch':'MSFT watch',
      alerts:'Delivery loaded with 17 minute deduplication window'
    }[name])
  }
  await json('/settings/scheduling',{timezone:'Europe/Berlin'})
  await json('/settings/scheduled-scan-retention',{scheduledScanRunRetentionDays:30})
  await json('/api/scan-schedule',[])
  const schedule={enabled:false,time:'03:00',next_run:null}
  await json('/api/data/ingest/schedule',schedule)
  await json('/api/data/edgar/schedule',schedule)
  await json('/api/data/sp500/schedule',{...schedule,days_of_week:[5],timezone:null,membership_enabled:false})
  await json('/api/data/index-lists/report',{last_run:null,last_skip:null})
  await json('/api/data/confidence/schedule',{...schedule,timezone:'Europe/Berlin',next_run_et:null,time_et:null})
  await json('/api/data/confidence/status',{status:'idle',total:0,done:0,failed:0,no_data:0,
    current_symbol:null,started_at:null,elapsed_secs:0})
  await json('/api/strategy-tuning/schedule',{...schedule,days_of_week:[5]})
  await json('/api/strategy-tuning/jobs',{count:0,completed:0,failed:0,running:0})
  await json('/api/data/ingest/status',{status:'completed',total:1,done:1,failed:0,
    started_at:date,finished_at:'2026-10-12T08:01:00Z',error:null,tiingo_usage:{
      requests_per_hour:{used:1,limit:50,nightly_stop_at:50,window:'rolling 1 h'},
      requests_per_day:{used:1,limit:1000,nightly_stop_at:900,window:'rolling 24 h'},
      symbols_per_month:{used:1,limit:500,nightly_stop_at:475,window:'rolling 31 d'},
      bytes_per_month:{used:1000,limit:1000000000,nightly_stop_at:900000000,window:'rolling 31 d'}
    }})
  await json('/api/stocks/horizon-cells/**',{state_version:'example',
    cell_verdict:{state:'UNVALIDATED',failed_criteria:[],evidence_ref:null}})
  await goto('/settings')
  const section=async label=>{
    await page.locator('aside button').filter({has:page.getByText(label,{exact:true})}).click()
    await page.waitForTimeout(500)
  }
  await section('Scan')
  await expect(page.getByText(/Failed to load timezone|Could not reach the backend/)).toHaveCount(0)
  await page.getByText('Operator timezone',{exact:true}).first().scrollIntoViewIfNeeded()
  await shot('scan-settings-ready',['I01','I14'],'Timezone and empty schedule')
  await section('Data')
  await expect(page.getByRole('meter')).toHaveCount(4)
  await shot('data-ready',['I16'],'Four usage meters after completed synthetic run')
  await section('Strategy Tuning')
  await expect(page.getByTestId('cell-verdict-state')).toContainText(/unvalidated/i)
  await shot('tuning-ready',['I15'],'Unvalidated cell returned')
  await json('/api/scan-reports/latest/options',{category:'options',latest_attempt:null,previous_report:null})
  await json('/api/config/contract-rules',{min_stock_score:60})
  await seed({...common,screenerMode:'options'})
  await goto('/screener/step-3-direction')
  await expect(page.getByText('No saved report available.')).toBeVisible()
  await shot('direction-ready',['I01','I06'],'No saved report after successful read')
  const stock={symbol:'AAPL',price:150,company:'Synthetic company',direction:'Bullish'}
  await json('/api/scan/prebreakout',[{...stock,confidence:75,metrics:{atr_ratio:0.7,vol_ratio:0.8,proximity_pct:2}}])
  await json('/api/analyze-stock',{...stock,stock_score:0,stock_status:'REJECT',is_index:false,
    strategy:null,backtest:null,confidence:null,confidence_text:null,sentiment:null,fundamentals:null,
    next_event_days:null,next_event_label:null,rules:[],gate_flags:[{gate:'score',status:'REJECT',detail:'Score below minimum'}],
    ema_trend:null,iv_rank:null,regime_by_horizon:{},sector:null,sector_rs:null,
    market_backdrop:{overall:'CAUTION',direction:'Bullish',vix:null}})
  await json('/api/scan-reports/latest/prebreakout',{category:'prebreakout',latest_attempt:null,previous_report:null})
  await json('/api/news?**',[])
  await seed({...common,screenerMode:'prebreakout'})
  await goto('/screener/step-4-prebreakout')
  await page.locator('textarea').first().fill('AAPL')
  await page.getByRole('button',{name:'Run Scan',exact:true}).click()
  await page.getByRole('button',{name:'Select AAPL',exact:true}).click()
  await page.locator('summary').filter({hasText:'Stock Qualification'}).click()
  const score=page.getByRole('region',{name:'Selected stock score context',exact:true})
  await expect(score.getByText('Stock score: 0 / 100',{exact:true})).toBeVisible()
  await score.getByText('Stock score: 0 / 100',{exact:true}).scrollIntoViewIfNeeded()
  await shot('setup-context-ready',['I05','I02'],'Supplementary AAPL analysis returns measured zero')
}

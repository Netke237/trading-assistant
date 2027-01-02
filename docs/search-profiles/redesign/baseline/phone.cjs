const {orderCardWire,cardBody,JOB_ID}=require('../../../../frontend/__mocks__/mobileScanFakes.ts')
module.exports=async({page,shot,goto,json,expect})=>{
  await page.setViewportSize({width:390,height:844})
  await json('/api/mobile-auth/session',{ok:true})
  const card=orderCardWire({contract:'AAPL|195|2027-01-15|C'})
  const url='/api/scan-jobs/'+JOB_ID+'/card/AAPL'
  const wrap=value=>cardBody('options',value,{origin:'phone',id:JOB_ID,scan_id:null})
  await json(url,wrap(card))
  await goto('/m#/scan/'+JOB_ID+'/AAPL')
  await expect(page.getByText(card.contract,{exact:true})).toBeVisible()
  await expect(page.getByText('2027-01-15',{exact:true})).toBeVisible()
  await shot('mobile-card',['I08'],'Returned pipe label and expiry displayed')
  await json(url,wrap({...card,contract:null,contractDetails:{...card.contractDetails,expiry:null}}))
  await page.reload()
  await expect(page.getByText(/Contract name not stored for background runs/)).toBeVisible()
  await expect(page.getByText('Expiry',{exact:true}).locator('..')).toContainText('—')
  await shot('mobile-missing',['I08'],'Stripped label warning and missing expiry')
}

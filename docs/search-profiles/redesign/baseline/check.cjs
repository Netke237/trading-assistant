const assert = require('node:assert/strict')
const fs = require('node:fs')
process.chdir(__dirname)
const suites = ['classic','setup','other','phone','populated','followup']
const rows = suites.flatMap(s=>JSON.parse(fs.readFileSync(s+'-screens.json')))
for (const name of ['portfolio-populated','journal-populated','strategy-watch-populated','alerts-populated','ranking','empty','error','stocks','inspector','keyboard','mobile','mobile-stale','mobile-card','mobile-missing','options-contract-explanation','backtest','report-legacy-empty',
  ...['prebreakout','pullback','fib'].flatMap(mode => ['AAPL','MSFT'].flatMap(symbol =>
    ['open','closed'].map(state => 'integrated-'+mode+'-'+symbol+'-raw-'+state)))]) {
  assert(rows.some(row => row.name === name), name)
}
for (let i=1;i<=17;i++) {
  const id = 'I'+String(i).padStart(2,'0')
  assert(rows.some(row => row.inventory.includes(id)),id)
}
assert(rows.find(row=>row.name==='ranking').export.includes('AAPL'))
const sha = value=>require('node:crypto').createHash('sha256').update(value).digest('hex')
const controls = suites.flatMap(s=>fs.readFileSync(s+'-controls.jsonl','utf8').trimEnd().split('\n').map(l=>JSON.parse(l)))
assert.equal(new Set(rows.map(r=>r.name)).size,rows.length)
for(const row of rows){
  const filename='before/'+row.name+'.png'
  assert.equal(sha(fs.readFileSync(filename)),row.png,filename)
  const found=controls.filter(c=>c[0]===row.name)
  assert(found.length>0 && found.length===row.controls,row.name)
  assert.equal(sha(found.map(c=>JSON.stringify(c)).join('\n')),row.ledger,row.name)
}
assert.equal(controls.length,rows.reduce((n,r)=>n+r.controls,0))
assert.deepEqual(rows.find(r=>r.name==='ranking').export,['AAPL',82])
assert(controls.some(c=>c[0]==='keyboard' && c[4].includes('Filter Breakdown') && c[8]))
assert(controls.some(c=>c[0]==='ranking' && c[4]==='Export .xlsx' && !c[6]))
assert(controls.some(c=>c[0]==='3-direction' && c[2]==='rail'))
assert(controls.some(c=>c[0]==='mobile-stale' && c[4]==='Open trade card for AAPL'))
assert(controls.some(c=>c[0]==='portfolio-populated' && c[4]==='Edit AAPL|STOCK'))
assert(controls.some(c=>c[0]==='journal-populated' && c[4].includes('AAPL') && c[4].includes('Pullback')))
assert(controls.some(c=>c[0]==='strategy-watch-populated' && c[4]==='Remove'))
assert(controls.some(c=>c[0]==='alerts-populated' && c[7]==='17' && !c[6]))
for(const name of ['scan-settings-ready','data-ready','tuning-ready','direction-ready','setup-context-ready']){
  assert(rows.some(r=>r.name===name),name)
}
for(const name of ['inspector-complete','keyboard-complete','trade-card-json','search-profile-loaded',
  'search-profile-override','search-profile-reset','chart-standalone']){
  assert(rows.some(r=>r.name===name),name)
}
assert.deepEqual(rows.find(r=>r.name==='trade-card-json').export,
  ['AAPL-trade-card.json','AAPL','AAPL|185|2025-05-16|C'])
assert(controls.some(c=>c[0]==='trade-card-json' && c[4]==='Export JSON' && !c[6]))
assert(controls.some(c=>c[0]==='keyboard-complete' && c[4].includes('Filter Breakdown') && c[8]))
assert(controls.some(c=>c[0]==='search-profile-loaded' && c[7]==='fixture-profile'))
assert(controls.some(c=>c[0]==='search-profile-override' && c[4]==='Min stock score' && c[7]==='71'))
assert(controls.some(c=>c[0]==='search-profile-reset' && c[4]==='Min stock score' && c[7]==='35'))
assert.equal(rows.find(r=>r.name==='chart-standalone').path,'/chart/standalone')
assert.deepEqual(fs.readdirSync('before').sort(),rows.map(r=>r.name+'.png').sort())
console.log(rows.length,'screens,',controls.length,'controls')

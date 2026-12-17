const assert = require('node:assert/strict')
const fs = require('node:fs')
const {spawnSync} = require('node:child_process')
const path = require('node:path')
const dir = fs.mkdtempSync(path.join(require('node:os').tmpdir(),'p00-'))
try {
  for(const name of fs.readdirSync(__dirname)){
    if(name==='before'||name.endsWith('.jsonl')||name.endsWith('-screens.json')||name==='check.cjs')
      fs.cpSync(path.join(__dirname,name),path.join(dir,name),{recursive:true})
  }
  const check=()=>spawnSync(process.execPath,['check.cjs'],{cwd:dir,encoding:'utf8'})
  assert.equal(check().status,0)
  fs.unlinkSync(path.join(dir,'before/ranking.png'))
  assert.match(check().stderr,/ranking.png/)
  fs.copyFileSync(path.join(__dirname,'before/ranking.png'),path.join(dir,'before/ranking.png'))
  const file=path.join(dir,'classic-controls.jsonl')
  fs.writeFileSync(file,fs.readFileSync(file,'utf8').split('\n').filter(l=>!l.includes('Export .xlsx')).join('\n'))
  assert.match(check().stderr,/ranking/)
} finally {
  fs.rmSync(dir,{recursive:true})
}

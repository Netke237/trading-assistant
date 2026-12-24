import {act, fireEvent, render, screen, within} from '@testing-library/react';
import Page from '../page';
import {rememberScan, type ScanSnapshot} from '../scanThresholds';
import {api, type StockAnalysis} from '@/lib/api';
import {useScanStore} from '@/lib/scanStore';
import {useUniverseStore} from '@/lib/universeStore';
import {useRiskStore} from '@/lib/riskStore';
jest.mock('@/lib/api',()=>({api:{analyzeStock:jest.fn(),getCandles:jest.fn(()=>Promise.resolve([]))}}));
jest.mock('@/components/organisms/SavedScanReportInspector',()=>({SavedScanReportInspector:()=>null}));
jest.mock('../SelectedSetupChart',()=>({SelectedSetupChart:()=>null}));
const rows=()=>[{symbol:'AAA',direction:'Bearish',confidence:0,metrics:{}},{symbol:'BBB',direction:'Bullish',confidence:80,metrics:{}}];
const snapshot:ScanSnapshot={scope:{mode:'prebreakout',direction:'Bearish',horizon:'Position (2–6 months)',symbols:['AAA','BBB'],universe:undefined,runId:'RUN'}};
const analysis=(symbol='AAA',direction='Bearish'):StockAnalysis=>({symbol,direction,company:`Company ${symbol}`,price:12,stock_score:0,stock_status:'REJECT',is_index:false,strategy:null,backtest:null,confidence:null,confidence_text:null,sentiment:null,fundamentals:null,next_event_days:null,next_event_label:null,rules:[],gate_flags:[{gate:'score',status:'REJECT',detail:'Score below minimum'}],ema_trend:null,iv_rank:null,regime_by_horizon:{},sector:null,sector_rs:null,market_backdrop:{overall:'CAUTION',direction:'Bullish',vix:0}});
function select(symbol='AAA'){fireEvent.click(screen.getByRole('button',{name:`Select ${symbol}`}));}
beforeEach(()=>{jest.clearAllMocks();useUniverseStore.setState({pick:'SP500'});const r=rows();rememberScan(r,snapshot);useScanStore.setState({context:null,preBreakoutResults:r,fibPullbackResults:[]});useRiskStore.setState({riskStatus:'ready',limits:{...useRiskStore.getState().limits,portfolioValue:54321,maxLossPerTradePct:.007}});(api.analyzeStock as jest.Mock).mockResolvedValue(analysis());});
test('scoped live request uses selected direction/captured horizon and real risk; panels follow amended placement',async()=>{
 renderPage();await act(async()=>select());
 expect(api.analyzeStock).toHaveBeenCalledWith(expect.objectContaining({symbol:'AAA',direction:'Bearish',horizon:'Position',strategy:'pullback_ema',account_size:54321,risk_pct:.007}));
 const top=screen.getByRole('region',{name:'Selected sentiment and fundamentals'}),score=screen.getByRole('region',{name:'Selected stock score context'});
 expect(screen.getByRole('button',{name:'Run Scan'}).compareDocumentPosition(top)&Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
 expect(top.compareDocumentPosition(screen.getByRole('button',{name:'Select AAA'}))&Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
 expect(screen.getByRole('region',{name:'Selected setup chart'}).compareDocumentPosition(score)&Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
 expect(within(score).getByText(/Stock score: 0/)).toBeInTheDocument();expect(within(score).getByText(/Historical signal confidence: Unavailable/)).toBeInTheDocument();
 expect(screen.getAllByText(/Separately fetched/).length).toBeGreaterThan(0);expect(screen.getAllByText(/Historical matched setup evidence unavailable/).length).toBeGreaterThan(0);
 expect(within(top).getByText(/Market backdrop.*Bullish.*CAUTION/)).toBeInTheDocument();
 expect(screen.getAllByText(/Score below minimum/).length).toBeGreaterThan(0);
});
test('legacy scope never falls back to live controls or launches analysis',async()=>{useScanStore.setState({preBreakoutResults:rows()});renderPage();await act(async()=>select());expect(api.analyzeStock).not.toHaveBeenCalled();expect(screen.getAllByText(/Captured horizon unavailable/).length).toBeGreaterThan(0);});
test('late response and stale fields are refused across symbol and result-array identity',async()=>{
 const pending:Array<(a:StockAnalysis)=>void>=[];(api.analyzeStock as jest.Mock).mockImplementation(()=>new Promise(resolve=>pending.push(resolve)));renderPage();await act(async()=>select());await act(async()=>select('BBB'));
 await act(async()=>pending[0](analysis()));expect(screen.queryByText('Company AAA')).not.toBeInTheDocument();await act(async()=>pending[1](analysis('BBB','Bullish')));expect(screen.getAllByText(/Company BBB/).length).toBeGreaterThan(0);
 const replacement=rows();rememberScan(replacement,snapshot);act(()=>useScanStore.setState({preBreakoutResults:replacement}));expect(screen.queryByText(/Company BBB/)).not.toBeInTheDocument();
 await act(async()=>{});await act(async()=>pending[2](analysis('BBB','Bullish')));expect(screen.getAllByText(/Company BBB/).length).toBeGreaterThan(0);
});
test.each([analysis('OTHER'),analysis('AAA','Bullish')])('mismatched response identity exposes no fields',async(response)=>{(api.analyzeStock as jest.Mock).mockResolvedValue(response);renderPage();await act(async()=>select());expect(screen.queryByText(/Stock score: 0/)).not.toBeInTheDocument();expect(screen.getAllByText(/Response identity mismatch/).length).toBeGreaterThan(0);});
test('live horizon control changes cannot relabel existing captured context',async()=>{renderPage();await act(async()=>select());act(()=>useScanStore.setState({context:{direction:'Bullish',horizon:'Intraday'} as never}));expect(api.analyzeStock).toHaveBeenCalledTimes(1);expect(screen.getAllByText(/requested horizon Position/).length).toBeGreaterThan(0);});

import {compatibleExplanation, SelectedStockScores, SelectedSentimentFundamentals} from '../SelectedStockContext';
import type {StockExplanation} from '@/types/domain';
const evidence=():StockExplanation=>({version:1,symbol:'AAA',direction:'Bearish',horizon:'Position',scoring_mode:'stock',iv_basis:'none',evaluated_at:'2026-10-14T00:00:00Z',score:0,status:'CAUTION',raw_status:'REJECT',unrounded_score:0.123456,rounding:'python_round_ties_to_even',pass_threshold:65,caution_threshold:45,weights:{trend:.3,pullback:.2,trigger:.2,event:.2,vol:.1},components:Object.fromEntries(['trend','pullback','trigger','event','vol'].map(name=>[name,{name,wire_name:name,raw_score:0,status:'REJECT',measured:name!=='trigger',weight:0,contribution:0,detail:{note:'Actual observation',nullable:null},config:{threshold:0}}])),caps:[{name:'safety',status:'CAUTION',before:'PASS',after:'CAUTION',detail:{note:'Actual safety cap'},config:{threshold:0}}],gate_config:{confidence:{reject_below:0},unknown:null}} as StockExplanation);
test('complete live explanation preserves zero, qualification, notes, weights, caps and gate data',()=>{
 const data={...analysis(),stock_explanation:evidence()};render(<SelectedStockScores context={{row:rows()[0],mode:'prebreakout',snapshot,reason:'',live:{request:{symbol:'AAA',direction:'Bearish',horizon:'Position',strategy:'pullback_ema',account_size:54321,risk_pct:.007},data,fetchedAt:'2026-10-14T01:00:00Z'}}}/>);
 expect(screen.getByText(/raw total 0\.123456/)).toHaveTextContent('raw status REJECT');
 expect(screen.getAllByText('Weight 0 · Contribution 0')).toHaveLength(5);expect(screen.getByText('Unmeasured')).toBeInTheDocument();
 expect(screen.getByText('Raw data: Scorer caps and safety explanations').parentElement).toHaveTextContent('Actual safety cap');
 expect(screen.getByText('Raw data: Applied gate configuration').parentElement).toHaveTextContent('reject_below');
 expect(screen.getByLabelText('trend component')).toHaveTextContent('nullable');
});
test.each([{symbol:'OTHER'},{direction:'Bullish'},{horizon:'Swing'},{score:10},{scoring_mode:'options'},{version:2}])('incompatible explanation is unavailable: %j',(change)=>{
 const bad={...evidence(),...change} as StockExplanation;expect(compatibleExplanation(bad,'AAA','Bearish','Position',0)).toBeNull();
 render(<SelectedStockScores context={{row:rows()[0],mode:'prebreakout',snapshot,reason:'',live:{request:{symbol:'AAA',direction:'Bearish',horizon:'Position',strategy:'pullback_ema'},data:{...analysis(),stock_explanation:bad},fetchedAt:'now'}}}/>);
 expect(screen.getByText(/Complete score evidence unavailable/)).toBeInTheDocument();expect(screen.queryByText(/raw total 0\.123456/)).not.toBeInTheDocument();
});
test('original Pullback evidence wins over live data and fundamentals safety/zero remain accessible',()=>{
 const original={...analysis(),strategy:{strategy:'pullback_ema'},backtest:{passes_gate:false},confidence:0,confidence_text:'Unvalidated original',shares:1,dollar_risk:1,dollar_size:1,stock_explanation:evidence(),fundamentals:{score:0,quality_label:'Weak',risk_label:'High',growth_score:0,quality_score:0,risk_score:0,safety_flags:['negative_equity'],detail:{observed:0}},sentiment:{horizon:'Position',timeframe:'Daily',state:'Bear',p_stay:0,stability:'Low',regime_age_days:0,avg_regime_duration:0,conviction_pct:-30,conviction_label:'Strong Bearish',interpretation:'Bearish measured context',hmm_state:null,alignment:'Unavailable',insufficient_data:false}} as never;
 const c={row:original,mode:'pullback' as const,snapshot:{...snapshot,scope:{...snapshot.scope,mode:'pullback' as const}},reason:'',live:{request:{symbol:'AAA',direction:'Bearish' as const,horizon:'Position' as const,strategy:'pullback_ema' as const},data:{...analysis(),stock_score:99},fetchedAt:'now'}};
 render(<><SelectedSentimentFundamentals context={c}/><SelectedStockScores context={c}/></>);
 expect(screen.getByText('Stock score: 0 / 100')).toBeInTheDocument();expect(screen.queryByText(/Stock score: 99/)).not.toBeInTheDocument();expect(screen.getByText('Historical signal confidence: 0')).toBeInTheDocument();
 expect(screen.getAllByText(/negative equity/).length).toBeGreaterThan(0);expect(screen.getAllByText(/Strong Bearish/).length).toBeGreaterThan(0);expect(screen.getByText('Raw data: Complete original Pullback disclosure').parentElement).toHaveTextContent('Unvalidated original');
});
test('zero supplied risk is refused instead of defaulting to positive analysis sizing',async()=>{useRiskStore.setState({limits:{...useRiskStore.getState().limits,maxLossPerTradePct:0}});renderPage();await act(async()=>select());expect(api.analyzeStock).not.toHaveBeenCalled();expect(screen.getAllByText(/positive account size and risk/).length).toBeGreaterThan(0);});
test('missing original Pullback components stay unavailable alongside distinctly scoped live components and total',()=>{
 const original={...analysis(),stock_score:15,stock_explanation:null,strategy:{strategy:'pullback_ema'},backtest:{passes_gate:false},confidence:0,shares:1,dollar_risk:1,dollar_size:1} as never;
 const c={row:original,mode:'pullback' as const,snapshot:{...snapshot,scope:{...snapshot.scope,mode:'pullback' as const}},reason:'',live:{request:{symbol:'AAA',direction:'Bearish' as const,horizon:'Position' as const,strategy:'pullback_ema' as const},data:{...analysis(),stock_explanation:evidence()},fetchedAt:'2026-10-14T00:00:00Z'}};
 render(<SelectedStockScores context={c}/>);const primary=screen.getByRole('region',{name:'Selected stock score context'}),supplement=screen.getByRole('region',{name:'Supplementary live stock score context'});
 expect(primary).toHaveTextContent('Stock score: 15');expect(primary).toHaveTextContent('Historical signal confidence: 0');expect(primary).toHaveTextContent('Complete score evidence unavailable');
 expect(supplement).toHaveTextContent('Stock score: 0');expect(supplement).toHaveTextContent('raw total 0.123456');expect(supplement).toHaveTextContent('Separately fetched');expect(supplement).toHaveTextContent('Historical matched setup evidence unavailable');
});
test('late failure cannot erase a newer symbol success',async()=>{
 let rejectOld!:(e:Error)=>void;(api.analyzeStock as jest.Mock).mockImplementationOnce(()=>new Promise((_resolve,reject)=>{rejectOld=reject;})).mockResolvedValueOnce(analysis('BBB','Bullish'));
 renderPage();await act(async()=>select());await act(async()=>select('BBB'));await act(async()=>rejectOld(new Error('Old failure')));
 expect(screen.getAllByText(/Company BBB/).length).toBeGreaterThan(0);expect(screen.queryByText(/analysis request failed/)).not.toBeInTheDocument();
});
test('live sentiment for another horizon is unavailable while same-symbol fundamentals remain supplied',async()=>{
 const data={...analysis(),sentiment:{horizon:'Swing',timeframe:'Daily',state:'Bear',p_stay:0,stability:'Low',regime_age_days:0,avg_regime_duration:0,conviction_pct:-30,conviction_label:'Strong Bearish',interpretation:'Wrong horizon',hmm_state:null,alignment:'Unavailable',insufficient_data:false},fundamentals:{score:0,quality_label:'Weak',risk_label:'High',growth_score:0,quality_score:0,risk_score:0,safety_flags:[],detail:{observed:0}}};(api.analyzeStock as jest.Mock).mockResolvedValue(data);
 renderPage();await act(async()=>select());expect(screen.queryByText(/Wrong horizon/)).not.toBeInTheDocument();expect(screen.getByText(/Selected-stock sentiment unavailable/)).toBeInTheDocument();expect(screen.getByText('Raw data: Complete fundamental evidence and safety flags').parentElement).toHaveTextContent('observed');
});
test.each([[25,'Supports selected direction'],[-25,'Opposes selected direction']] as const)('Bearish source conviction %s is already direction-aligned',(conviction_pct,label)=>{
 const data={...analysis(),sentiment:{horizon:'Position',timeframe:'Daily',state:'Bear',p_stay:0,stability:'Low',regime_age_days:0,avg_regime_duration:0,conviction_pct,conviction_label:'Source conviction',interpretation:'Direction-aligned source',hmm_state:null,alignment:'Unavailable',insufficient_data:false}};
 render(<SelectedSentimentFundamentals context={{row:rows()[0],mode:'prebreakout',snapshot,reason:'',live:{request:{symbol:'AAA',direction:'Bearish',horizon:'Position',strategy:'pullback_ema'},data,fetchedAt:'now'}}}/>);
 expect(screen.getByText(new RegExp(label))).toBeInTheDocument();expect(screen.getByText(new RegExp(`Source conviction.*${conviction_pct}%`))).toHaveTextContent(`${conviction_pct}% conviction`);
});

test('supplementary raw disclosure stays open for unchanged source and closes for new evidence',()=>{
 const c={row:rows()[0],mode:'prebreakout' as const,snapshot,reason:'',live:{request:{symbol:'AAA',direction:'Bearish' as const,horizon:'Position' as const,strategy:'pullback_ema' as const},data:analysis(),fetchedAt:'now'}};
 const view=render(<SelectedStockScores context={c}/>);
 const summary=()=>screen.getByText('Raw data: Complete live score rules and qualification flags');
 fireEvent.click(summary());expect(summary().closest('details')!.open).toBe(true);
 view.rerender(<SelectedStockScores context={{...c}}/>);expect(summary().closest('details')!.open).toBe(true);
 view.rerender(<SelectedStockScores context={{...c,live:{...c.live,data:{...c.live.data,earnings_days:7}}}}/>);
 expect(summary().closest('details')!.open).toBe(false);
 expect(JSON.parse(summary().closest('details')!.querySelector('pre')!.textContent!).earnings_days).toBe(7);
});

function renderPage(){const view=render(<Page/>);fireEvent.click(screen.getByText('Stock Qualification'));return view;}

/* EARNINGS-HOLD-TIERS E7 — the earnings line says what the zone means. */
const WINDOW={rejectDays:21,vetoDays:21,holdCautionDays:105};
const liveContext=(over:Partial<StockAnalysis>)=>({row:rows()[0],mode:'prebreakout' as const,snapshot,reason:'',live:{request:{symbol:'AAA',direction:'Bearish' as const,horizon:'Position' as const,strategy:'pullback_ema' as const},data:{...analysis(),...over},fetchedAt:new Date().toISOString()}});
const pullbackContext=(over:object)=>({row:{...analysis(),shares:1,dollar_risk:1,dollar_size:1,...over} as never,mode:'pullback' as const,snapshot:{...snapshot,scope:{...snapshot.scope,mode:'pullback' as const},earningsWindow:WINDOW,scanTimestamp:new Date().toISOString()},reason:'',live:null});
test.each([
 [{earnings_days:5,earnings_veto:true},'Earnings in 5d — inside the 21d reject window'],
 [{earnings_days:63,earnings_hold:true},'Earnings in 63d — You will hold through earnings'],
 [{earnings_days:200},'Earnings in 200d'],
 [{earnings_days:null},'Earnings date not on file'],
])('original Pullback earnings line %j',(over,line)=>{
 render(<SelectedStockScores context={pullbackContext(over)}/>);
 expect(screen.getByText(line)).toBeInTheDocument();expect(screen.queryByText(/Earnings days:/)).not.toBeInTheDocument();
});
test.each([
 [{earnings_days:5,earnings_veto:true},'Earnings in 5d — inside the reject window'],
 [{earnings_days:63,earnings_hold:true},'Earnings in 63d — You will hold through earnings'],
 [{earnings_days:63},'Earnings in 63d'],
 [{},'Earnings date not on file'],
])('live context without a scan window states no window number: %j',(over,line)=>{
 render(<SelectedStockScores context={liveContext(over)}/>);
 expect(screen.getByText(line)).toBeInTheDocument();
});
test('a Pullback scan keeps its earnings window for the selected row',async()=>{
 const row={...analysis('AAA','Bearish'),earnings_days:63,earnings_veto:true,shares:1,dollar_risk:1,dollar_size:1,strategy:{strategy:'pullback_ema',stop_price:1,target_price:2,targets:[]},backtest:{passes_gate:false,win_rate:0,n_trades:0,expectancy:0,total_return_pct:0,max_drawdown_pct:0,sharpe:0},confidence:0};
 (api as unknown as {postStockScan:jest.Mock}).postStockScan=jest.fn().mockResolvedValue({scan_id:'S',timestamp:new Date().toISOString(),candidates:[row],rejected:[],reject_days:21,veto_days:105});
 useUniverseStore.setState({pick:'Custom',customRaw:'AAA'});
 render(<Page/>);
 fireEvent.click(screen.getByRole('button',{name:/^Pullback/}));
 await act(async()=>{fireEvent.click(screen.getByRole('button',{name:'Run Scan'}));});
 await act(async()=>select());
 fireEvent.click(screen.getByText('Stock Qualification'));
 expect(screen.getByText('Earnings in 63d — inside your 105d hold')).toBeInTheDocument();
});

/* The hold set in Step 3 reaches both requests; without it the backend assumes the preset hold. */
test('a Pullback scan and the selected row analysis both carry the Step 3 hold',async()=>{
 const row={...analysis('AAA','Bearish'),shares:1,dollar_risk:1,dollar_size:1,strategy:{strategy:'pullback_ema',stop_price:1,target_price:2,targets:[]},backtest:{passes_gate:false,win_rate:0,n_trades:0,expectancy:0,total_return_pct:0,max_drawdown_pct:0,sharpe:0},confidence:0};
 const post=jest.fn().mockResolvedValue({scan_id:'S',timestamp:new Date().toISOString(),candidates:[row],rejected:[]});
 (api as unknown as {postStockScan:jest.Mock}).postStockScan=post;
 useUniverseStore.setState({pick:'Custom',customRaw:'AAA'});
 useScanStore.setState({context:{direction:'Bearish',horizon:'Position (90–105d)',holdMin:90,holdMax:105} as never});
 render(<Page/>);
 fireEvent.click(screen.getByRole('button',{name:/^Pullback/}));
 await act(async()=>{fireEvent.click(screen.getByRole('button',{name:'Run Scan'}));});
 expect(post).toHaveBeenCalledWith(expect.objectContaining({horizon:'Position',hold_max_days:105}));
 await act(async()=>select());
 expect(api.analyzeStock).toHaveBeenCalledWith(expect.objectContaining({symbol:'AAA',hold_max_days:105}));
});
test('the analysis request carries the hold captured with the scan, not the current one',async()=>{
 const r=rows();rememberScan(r,{...snapshot,holdMaxDays:105});
 useScanStore.setState({preBreakoutResults:r,context:{direction:'Bearish',horizon:'Position (45–60d)',holdMin:45,holdMax:60} as never});
 render(<Page/>);await act(async()=>select());
 expect(api.analyzeStock).toHaveBeenCalledWith(expect.objectContaining({hold_max_days:105}));
});

const withheldFundamentals={score:null,quality_label:null,risk_label:null,growth_score:null,quality_score:null,risk_score:null,safety_flags:[],detail:{}};
test.each([['all labels withheld',withheldFundamentals],['an unrecognised label',{...withheldFundamentals,quality_label:'Other'}]])('withheld fundamentals never print null: %s',(_name,fundamentals)=>{
 const data={...analysis(),fundamentals} as unknown as StockAnalysis;
 render(<SelectedSentimentFundamentals context={{row:rows()[0],mode:'prebreakout',snapshot,reason:'',live:{request:{symbol:'AAA',direction:'Bearish',horizon:'Position',strategy:'pullback_ema'},data,fetchedAt:'now'}}}/>);
 const card=screen.getByText('Fundamental Health · AAA').parentElement!.cloneNode(true) as HTMLElement;
 card.querySelectorAll('details').forEach(d=>{if(d.textContent?.startsWith('Raw data'))d.remove();});
 expect(card).toHaveTextContent('Not enough data');expect(card).toHaveTextContent('not rated');expect(card).not.toHaveTextContent(/null/);
});

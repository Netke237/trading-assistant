/** MOBILE-P0 T3b-2: no pullback scan, no live-context request and no sizing
 *  unless the backend's risk limits are loaded; "Risk limits unavailable" instead. */
import {act, fireEvent, render, screen} from '@testing-library/react';
import Page from '../page';
import {rememberScan, type ScanSnapshot} from '../scanThresholds';
import {api} from '@/lib/api';
import {useScanStore} from '@/lib/scanStore';
import {useUniverseStore} from '@/lib/universeStore';
import {useRiskStore} from '@/lib/riskStore';
jest.mock('@/lib/api',()=>({api:{analyzeStock:jest.fn(),postStockScan:jest.fn(),getCandles:jest.fn(()=>Promise.resolve([]))}}));
jest.mock('@/components/organisms/SavedScanReportInspector',()=>({SavedScanReportInspector:()=>null}));
jest.mock('../SelectedSetupChart',()=>({SelectedSetupChart:()=>null}));
const rows=()=>[{symbol:'AAA',direction:'Bearish',confidence:0,metrics:{}}];
const snapshot:ScanSnapshot={scope:{mode:'prebreakout',direction:'Bearish',horizon:'Position (2–6 months)',symbols:['AAA'],universe:undefined,runId:'RUN'}};
const LIMITS={maxSingleTradeExposurePct:.05,maxTotalExposurePct:.25,maxConcurrentPositions:10,maxDailyRecommendations:5,portfolioValue:54321,maxLossPerTradePct:.007,maxSingleStockPositionPct:.2,maxTotalStockExposurePct:1};
beforeEach(()=>{jest.clearAllMocks();useUniverseStore.setState({pick:'SP500'});const r=rows();rememberScan(r,snapshot);useScanStore.setState({context:null,preBreakoutResults:r,fibPullbackResults:[]});useRiskStore.setState({limits:{...LIMITS}});});
afterEach(()=>{useRiskStore.setState({riskStatus:'ready'});});

describe.each(['loading','unavailable'] as const)('step-4-prebreakout while riskStatus is %s',(status)=>{
  beforeEach(()=>{useRiskStore.setState({riskStatus:status});});
  it('pullback mode: message shown, Run Scan disabled, no scan request sent',()=>{
    render(<Page/>);fireEvent.click(screen.getByRole('button',{name:/^Pullback to EMA/}));
    expect(screen.getAllByText('Risk limits unavailable').length).toBeGreaterThan(0);
    const run=screen.getByRole('button',{name:'Run Scan'});expect(run).toBeDisabled();fireEvent.click(run);
    expect(api.postStockScan).not.toHaveBeenCalled();
  });
  it('selecting a candidate sends no live-context request (no account_size / risk_pct)',async()=>{
    render(<Page/>);fireEvent.click(screen.getByText('Stock Qualification'));
    await act(async()=>{fireEvent.click(screen.getByRole('button',{name:'Select AAA'}));});
    expect(api.analyzeStock).not.toHaveBeenCalled();
    expect(screen.getAllByText('Risk limits unavailable').length).toBeGreaterThan(0);
  });
});

it('ready: the live-context request carries the backend limits',async()=>{
  (api.analyzeStock as jest.Mock).mockResolvedValue(null);
  render(<Page/>);fireEvent.click(screen.getByText('Stock Qualification'));
  fireEvent.click(screen.getByRole('button',{name:/^Pullback to EMA/}));
  expect(screen.getByRole('button',{name:'Run Scan'})).toBeEnabled();
  fireEvent.click(screen.getByRole('button',{name:/^Pre-Breakout/}));
  await act(async()=>{fireEvent.click(screen.getByRole('button',{name:'Select AAA'}));});
  expect(api.analyzeStock).toHaveBeenCalledWith(expect.objectContaining({account_size:54321,risk_pct:.007}));
});

import sys, datetime as dt, tempfile, os
# Import sibling modules from THIS script's folder (was a '/mnt/data' hack
# that only worked on one machine).
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import option_chain as oc
import pandas as pd

# PCR and Max Pain use the complete supplied strike universe.
full = pd.DataFrame([
 {'strike': 100, 'type':'CE','oi':10,'oi_chg':2,'oi_chg_pct':20,'ltp':5,'symbol':'C100','moneyness':'ITM-1','lot':1,'buildup':'Long Build-up','i_buildup':'Long Build-up','i_oi_chg':2,'price_chg_pct':1,'volume':100},
 {'strike': 100, 'type':'PE','oi':30,'oi_chg':3,'oi_chg_pct':10,'ltp':4,'symbol':'P100','moneyness':'OTM-1','lot':1,'buildup':'Short Build-up','i_buildup':'Short Build-up','i_oi_chg':3,'price_chg_pct':-1,'volume':100},
 {'strike': 110, 'type':'CE','oi':20,'oi_chg':2,'oi_chg_pct':10,'ltp':3,'symbol':'C110','moneyness':'ATM','lot':1,'buildup':'Long Build-up','i_buildup':'Long Build-up','i_oi_chg':2,'price_chg_pct':1,'volume':100},
 {'strike': 110, 'type':'PE','oi':10,'oi_chg':1,'oi_chg_pct':10,'ltp':6,'symbol':'P110','moneyness':'ATM','lot':1,'buildup':'Short Build-up','i_buildup':'Short Build-up','i_oi_chg':1,'price_chg_pct':-1,'volume':100},
])
assert abs(oc.full_expiry_pcr(full) - 40/30) < 1e-9
assert oc.max_pain(full) in (100.0,110.0)
assert len(oc.oi_concentration(full, 105)['CE']) == 2
assert oc.validate_chain(full) == []
assert oc.data_quality_report(full)['coverage_pct'] == 100
assert 'CE bid' in oc.wide_view(full).columns or 'CE ltp' in oc.wide_view(full).columns

# Black-Scholes model returns finite theoretical Greeks.
g = oc.black_scholes_greeks(100, 100, 30/365, .05, .2, 'CE')
assert 0 < g['delta'] < 1 and g['gamma'] > 0 and g['vega'] > 0
assert oc.black_scholes_price(100,100,30/365,.05,.2,'CE') > 0

# Existing analyze() signature still works; optional full_chain expands expiry metrics.
view = oc.analyze(full, 105, .2, 100, 10)
assert 'direction' in view and 'pcr_scope' in view and view['pcr_scope'] == 'SUPPLIED_CHAIN'
view2 = oc.analyze(full, 105, .2, 100, 10, full_chain=full)
assert view2['pcr_scope'] == 'FULL_EXPIRY'

# Research fails closed if no OI wall can be established.
empty_wall_chain = full.iloc[0:0].copy()
mom = {'direction':'BULLISH','roc_pct':.2,'ext_pct':.1,'orb_break':None}
r = oc.research({'direction':'BULLISH','strength':'Strong','pcr':1.2,'resistance':None,'support':None}, full, 100, 100, mom)
room = [c for c in r['checks'] if c['label']=='Room to run'][0]
assert room['ok'] is False

# Cost-aware paper P&L and stats.
with tempfile.TemporaryDirectory() as d:
    book = oc.SignalBook(os.path.join(d,'signals.json'), estimated_cost_per_lot=5, slippage_per_unit=.1)
    sig = {'entry':10,'lot':50,'status':'OPEN','sl_now':8,'t1_hit':False}
    book._close(sig,'TEST EXIT',12,dt.datetime(2026,1,1,12,0))
    assert sig['pnl_gross_per_lot'] == 100
    assert sig['pnl_net_per_lot'] == 85
    assert sig['pnl_per_lot'] == 85
    # Regression (v6): this record has sl_now but NO 'sl'. _close used to
    # raise KeyError: 'sl' because _num(...) is not None is always True
    # (_num returns a bool). 1R falls back to sl_now: (10-8)*50 = 100.
    assert sig['risk_amt'] == 100 and sig['pnl_r'] == 0.85
    stats = oc.simulation_performance([sig])
    assert stats['trades'] == 1 and stats['net_pnl_per_lot'] == 85

assert oc.module_health()['order_execution_enabled'] is False
print('PASS: analytics, compatibility, model Greeks, fail-closed research and paper P&L')

# --- Regression (v6): _close stop-field handling: sl / sl_now-only / neither,
# plus missing entry/lot. None of these may raise; unknown risk/P&L is None.
with tempfile.TemporaryDirectory() as d:
    book = oc.SignalBook(os.path.join(d, 'signals.json'),
                         estimated_cost_per_lot=5, slippage_per_unit=.1)
    now = dt.datetime(2026, 1, 1, 12, 0)
    def close(sig, price=12):
        book._close(sig, 'TEST EXIT', price, now)
        return sig
    # sl only: 1R = (10-8)*50
    s1 = close({'entry': 10, 'lot': 50, 'status': 'OPEN', 'sl': 8, 't1_hit': False})
    assert s1['risk_amt'] == 100 and s1['pnl_r'] == 0.85
    # sl AND trailed sl_now at entry (T1 hit): initial sl still defines 1R
    s2 = close({'entry': 10, 'lot': 50, 'status': 'OPEN', 'sl': 8, 'sl_now': 10,
                't1_hit': True})
    assert s2['risk_amt'] == 100 and s2['pnl_r'] == 0.85
    # neither sl nor sl_now: P&L still computed, risk/R unknown (None)
    s3 = close({'entry': 10, 'lot': 50, 'status': 'OPEN', 't1_hit': False})
    assert s3['pnl_per_lot'] == 85 and s3['risk_amt'] is None and s3['pnl_r'] is None
    # non-numeric sl falls back to sl_now
    s4 = close({'entry': 10, 'lot': 50, 'status': 'OPEN', 'sl': 'n/a', 'sl_now': 8})
    assert s4['risk_amt'] == 100
    # stop at/above entry is not a risk definition
    s5 = close({'entry': 10, 'lot': 50, 'status': 'OPEN', 'sl': 10})
    assert s5['risk_amt'] is None and s5['pnl_r'] is None
    # missing entry / missing lot / missing price: close status, P&L unknown
    for partial in ({'lot': 50, 'sl': 8}, {'entry': 10, 'sl': 8}):
        sp = close(dict(partial, status='OPEN'))
        assert sp['status'] == 'TEST EXIT' and sp['pnl_per_lot'] is None \
            and sp['pnl_r'] is None
    s6 = close({'entry': 10, 'lot': 50, 'status': 'OPEN', 'sl': 8}, price=None)
    assert s6['exit_price'] is None and s6['pnl_per_lot'] is None
    assert s6['risk_amt'] == 100  # risk still known even without an exit price
print('PASS: _close handles sl / sl_now-only / neither / partial records without crashing')

# Stale / timestamp-unknown market data must not pass the research gate.
stale = full.iloc[:1].copy()
stale['quote_age_s'] = 240
q = oc.data_quality_report(stale)
assert q['status'] == 'WARNING' and q['stale_quotes'] == 1
mom_stale = {'direction':'BULLISH','roc_pct':.2,'ext_pct':.1,'orb_break':None}
r_stale = oc.research({'direction':'BULLISH','strength':'Strong','pcr':1.2,'resistance':120,'support':90}, stale, 100, 100, mom_stale)
assert not r_stale['passed']
assert any(c['label'] == 'Market data quality' and not c['ok'] for c in r_stale['checks'])
print('PASS: stale / timestamp-unknown data fail the research quality gate')

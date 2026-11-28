import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import json, tempfile, csv
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from hydra_demo.engine import Candle, aggregate_m5, check_feed, DemoExecutionGate, ema, rsi, candidate_signals, resolve_outcomes, Signal
from hydra_demo.runtime import CandidateMonitor

class EngineTests(unittest.TestCase):
    def make_candles(self,n=65):
        start=datetime(2026,11,18,10,0,tzinfo=timezone.utc)
        return [Candle(start+timedelta(minutes=i),1.1+i*.00001,1.1002+i*.00001,1.0998+i*.00001,1.1001+i*.00001) for i in range(n)]
    def test_feed_continuity(self):
        cs=self.make_candles(); self.assertTrue(check_feed(cs,now=cs[-1].timestamp+timedelta(seconds=20)).ok)
    def test_feed_gap_rejected(self):
        cs=self.make_candles(); cs[-2]=Candle(cs[-2].timestamp-timedelta(minutes=2),cs[-2].open,cs[-2].high,cs[-2].low,cs[-2].close); cs.sort(key=lambda x:x.timestamp)
        self.assertFalse(check_feed(cs,now=cs[-1].timestamp+timedelta(seconds=5)).ok)
    def test_m5_requires_complete_groups(self):
        cs=self.make_candles(12); m5=aggregate_m5(cs); self.assertEqual(len(m5),2); self.assertEqual(m5[0].open,cs[0].open); self.assertEqual(m5[0].close,cs[4].close)
    def test_indicators(self):
        vals=[float(i) for i in range(30)]; self.assertIsNotNone(ema(vals,20)[-1]); self.assertGreater(rsi(vals)[-1],99)
    def test_execution_allowed_without_prior_trade_verification(self):
        gate=DemoExecutionGate()
        ok,reason=gate.can_submit(feed_ok=True,payout=.95,open_positions=0,daily_loss_units=0)
        self.assertTrue(ok, reason)
    def test_execution_risk_limits(self):
        gate=DemoExecutionGate(); self.assertTrue(gate.can_submit(feed_ok=True,payout=.95,open_positions=0,daily_loss_units=0)[0]); self.assertFalse(gate.can_submit(feed_ok=False,payout=.95,open_positions=0,daily_loss_units=0)[0]); self.assertFalse(gate.can_submit(feed_ok=True,payout=.91,open_positions=0,daily_loss_units=0)[0]); self.assertFalse(gate.can_submit(feed_ok=True,payout=.95,open_positions=1,daily_loss_units=0)[0])
    def test_candidate_engine_returns_list_and_does_not_crash(self):
        self.assertEqual(candidate_signals(self.make_candles(65)), [])
    @staticmethod
    def expand_m5(closes, start):
        out=[]; previous=closes[0]
        for i,close in enumerate(closes):
            t=start+timedelta(minutes=5*i); op=previous
            for k in range(5):
                a=op if k==0 else close; b=close
                hi=max(a,b)+.00002; lo=min(a,b)-.00002
                if i==len(closes)-2 and k==0 and getattr(EngineTests,"inflate_last",False):
                    hi=a+.003; lo=a-.003
                out.append(Candle(t+timedelta(minutes=k),a,hi,lo,b))
            previous=close
        return out
    def test_candidate_001_signal(self):
        vals=[1.1+i*.0001 for i in range(150)]; vals[-1]=vals[-2]-.00001; vals.append(vals[-1]+.00001)
        EngineTests.inflate_last=True
        try: signals=candidate_signals(self.expand_m5(vals,datetime(2026,1,1,tzinfo=timezone.utc)))
        finally: EngineTests.inflate_last=False
        self.assertIn("CAND-001",{x.candidate_id for x in signals})
    def test_candidate_012_signal(self):
        vals=[1.1+i*.00015 for i in range(100)]
        for _ in range(100): vals.append(vals[-1]-.00025)
        vals.append(vals[-1]-.0001)
        signals=candidate_signals(self.expand_m5(vals,datetime(2026,1,1,tzinfo=timezone.utc)))
        self.assertIn("CAND-012",{x.candidate_id for x in signals})
    def test_candidate_008_weekly_sweep(self):
        # Complete FX week: Mon-Thu full UTC days; Friday ends at 17:00 New York.
        start=datetime(2026,1,5,tzinfo=timezone.utc); bars=[]
        for day in range(5):
            day_start=start+timedelta(days=day)
            count=264 if day==4 else 288
            for j in range(count):
                t=day_start+timedelta(minutes=5*j); price=1.1000
                lo=1.0990 if day==0 and j==0 else 1.0998
                for k in range(5):
                    bars.append(Candle(t+timedelta(minutes=k),price,1.1002,lo,price))
        # First M5 of the following week sweeps and reclaims the completed low.
        t=start+timedelta(days=7)
        for k in range(5):
            op=1.1000; close=1.1001
            bars.append(Candle(t+timedelta(minutes=k),op,1.1002,1.0988,close))
        # First M1 of the next M5 bucket is the entry reference.
        bars.append(Candle(t+timedelta(minutes=5),1.1001,1.1002,1.1000,1.1001))
        signals=candidate_signals(bars)
        self.assertIn("CAND-008",{x.candidate_id for x in signals})
    def test_candidate_010_does_not_need_ema_warmup(self):
        start=datetime(2026,1,5,tzinfo=timezone.utc); bars=[]
        # One complete prior UTC day.
        for j in range(288):
            t=start+timedelta(minutes=5*j)
            for k in range(5):
                bars.append(Candle(t+timedelta(minutes=k),1.1000,1.1002,1.0990 if j==0 else 1.0998,1.1000))
        # A gap resets EMA warm-up; two consecutive M5 bars still form a valid breakdown.
        t=start+timedelta(days=1,minutes=10)
        for k in range(5): bars.append(Candle(t+timedelta(minutes=k),1.1000,1.1002,1.0998,1.1000))
        t2=t+timedelta(minutes=5)
        for k in range(5): bars.append(Candle(t2+timedelta(minutes=k),1.1000,1.1001,1.0987,1.0988))
        entry=t2+timedelta(minutes=5)
        bars.append(Candle(entry,1.0988,1.0990,1.0987,1.0989))
        signals=candidate_signals(bars)
        self.assertIn("CAND-010",{x.candidate_id for x in signals})

    def test_incomplete_previous_day_is_not_used_for_cand010(self):
        start=datetime(2026,1,5,tzinfo=timezone.utc); bars=[]
        for j in range(288):
            t=start+timedelta(minutes=5*j)
            for k in range(5):
                if j==100 and k==2: continue
                bars.append(Candle(t+timedelta(minutes=k),1.1000,1.1002,1.0990 if j==0 else 1.0998,1.1000))
        t=start+timedelta(days=1)
        for k in range(5): bars.append(Candle(t+timedelta(minutes=k),1.1000,1.1002,1.0998,1.1000))
        t2=t+timedelta(minutes=5)
        for k in range(5): bars.append(Candle(t2+timedelta(minutes=k),1.1000,1.1001,1.0987,1.0988))
        bars.append(Candle(t2+timedelta(minutes=5),1.0988,1.0990,1.0987,1.0989))
        signals=candidate_signals(bars)
        self.assertNotIn("CAND-010",{x.candidate_id for x in signals})

    def test_candidate_010_daily_breakdown(self):
        start=datetime(2026,1,5,tzinfo=timezone.utc); bars=[]
        for i in range(2*24*12+2):
            t=start+timedelta(minutes=5*i); op=1.1000; close=1.1000; lo=1.0990 if i==0 else 1.0998; hi=1.1002
            if i==24*12: close=1.0988
            for k in range(5):
                a=op if k==0 else close; b=close
                bars.append(Candle(t+timedelta(minutes=k),a,max(hi,a,b),min(lo,a,b),b))
        signals=candidate_signals(bars)
        self.assertIn("CAND-010",{x.candidate_id for x in signals})
    def test_candidate_014_ny_shock(self):
        ny=ZoneInfo("America/New_York"); bars=[]; base_day=datetime(2026,1,5).date()
        for session in range(21):
            sid=base_day+timedelta(days=session+1)
            start=datetime.combine(sid-timedelta(days=1),datetime.min.time().replace(hour=18),ny)
            price=1.10
            end_price=price*(.99 if session==20 else 1.0001)
            for minute in range(1380):
                local=start+timedelta(minutes=minute); t=local.astimezone(timezone.utc)
                close=price if minute<1379 else end_price
                bars.append(Candle(t,price,max(price,close)+.00001,min(price,close)-.00001,close))
            if session==20:
                entry_local=datetime.combine(sid,datetime.min.time().replace(hour=18),ny)
                t=entry_local.astimezone(timezone.utc)
                bars.append(Candle(t,end_price,end_price+.00001,end_price-.00001,end_price))
        signals=candidate_signals(bars)
        self.assertIn("CAND-014",{x.candidate_id for x in signals})
    def test_missing_expiry_candle_is_void_not_a_later_price(self):
        start=datetime(2026,11,18,10,0,tzinfo=timezone.utc)
        cs=[Candle(start,1.1,1.101,1.099,1.1),Candle(start+timedelta(minutes=6),1.1,1.101,1.099,1.101)]
        s=Signal("CAND-008","test","CALL",start.isoformat(),start.isoformat(),5,1.1,"test")
        out=resolve_outcomes(cs,[s],.92)
        self.assertEqual(out[0].result,"VOID_MISSING_EXPIRY")
        self.assertIsNone(out[0].exit_price)
    def test_runtime_monitor_logs_all_enabled_candidates_and_suppresses_duplicates(self):
        registry=json.loads((Path(__file__).resolve().parents[1]/"hydra_demo"/"candidate_registry.json").read_text(encoding="utf-8"))
        self.assertEqual({x["id"] for x in registry["candidates"] if x["runtime_enabled"]},{"CAND-001","CAND-008","CAND-010","CAND-012","CAND-014"})
        vals=[1.1+i*.00015 for i in range(100)]
        for _ in range(100): vals.append(vals[-1]-.00025)
        vals.append(vals[-1]-.0001)
        candles=self.expand_m5(vals,datetime(2026,1,1,tzinfo=timezone.utc))
        with tempfile.TemporaryDirectory() as folder:
            monitor=CandidateMonitor(folder,started_at=datetime(2025,12,31,tzinfo=timezone.utc))
            first=monitor.process(candles,feed_ok=True)
            second=monitor.process(candles,feed_ok=True)
            self.assertGreaterEqual(first["new_signals"],1)
            self.assertEqual(second["new_signals"],0)
            with open(Path(folder)/"candidate_signals.csv",newline="",encoding="utf-8") as f:
                rows=list(csv.DictReader(f))
            self.assertTrue(any(r["candidate_id"]=="CAND-012" for r in rows))
            self.assertTrue(all("regime" in r for r in rows))
    def test_outcome_expiry_uses_expiry_minute_close(self):
        start=datetime(2026,11,18,10,0,tzinfo=timezone.utc)
        cs=[Candle(start+timedelta(minutes=i),1.1,1.101,1.099,1.101 if i==4 else 1.100) for i in range(5)]
        s=Signal("CAND-001","test","CALL",start.isoformat(),start.isoformat(),5,1.1,"test")
        out=resolve_outcomes(cs,[s],.92); self.assertEqual(len(out),1); self.assertEqual(out[0].result,"WIN"); self.assertEqual(out[0].net_units,.92)


    def test_runtime_blocks_stale_feed(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor=CandidateMonitor(folder)
            result=monitor.process(self.make_candles(65),feed_ok=False)
            self.assertEqual(result["selected_candidate"],None)
            self.assertEqual(result["regime"],"UNKNOWN")

    def test_runtime_migrates_legacy_signal_csv(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"candidate_signals.csv"
            path.write_text("candidate_id,candidate_name,direction,signal_time,entry_time,expiry_minutes,entry_reference,reason\nCAND-001,test,CALL,2026-01-01T00:00:00+00:00,2026-01-01T00:01:00+00:00,5,1.1,legacy\n",encoding="utf-8")
            CandidateMonitor(folder)
            with path.open("r",newline="",encoding="utf-8") as f:
                rows=list(csv.DictReader(f))
            self.assertEqual(rows[0]["regime"],"UNKNOWN")


    def test_forward_stats_rebuilds_drawdown_and_excludes_voids(self):
        with tempfile.TemporaryDirectory() as folder:
            monitor=CandidateMonitor(folder)
            with (Path(folder)/"candidate_signals.csv").open("w",newline="",encoding="utf-8") as f:
                w=csv.DictWriter(f,fieldnames=["candidate_id","signal_time","regime"]); w.writeheader(); w.writerow({"candidate_id":"CAND-001","signal_time":"s1","regime":"TREND"})
            with (Path(folder)/"candidate_outcomes.csv").open("w",newline="",encoding="utf-8") as f:
                fields=["candidate_id","signal_time","expiry_time","result","net_units","payout"]
                w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
                for i,(result,net) in enumerate([("WIN",.92),("LOSS",-1),("LOSS",-1),("WIN",.92),("DRAW",0),("VOID_MISSING_EXPIRY",0)]):
                    w.writerow({"candidate_id":"CAND-001","signal_time":"s1","expiry_time":f"2026-01-01T00:{i:02d}:00+00:00","result":result,"net_units":net,"payout":.92})
            stats=monitor._forward_stats()
            self.assertEqual(len(stats),1)
            self.assertEqual((stats[0].wins,stats[0].losses,stats[0].draws),(2,2,1))
            self.assertAlmostEqual(stats[0].max_drawdown_units,2.0)


    def test_real_mode_is_always_blocked(self):
        gate = DemoExecutionGate(
            account_mode="REAL",
            explicit_live_authorization=True
        )
        ok, reason = gate.can_submit(
            feed_ok=True, payout=.95,
            open_positions=0, daily_loss_units=0
        )
        self.assertFalse(ok)
        self.assertIn("account mode must be DEMO", reason)
        self.assertFalse(gate.can_submit_real())

    def test_can_submit_real_never_authorizes_real_trading(self):
        gate = DemoExecutionGate(
            account_mode="REAL",
            explicit_live_authorization=True
        )
        self.assertFalse(gate.can_submit_real())

    def test_demo_low_payout_requires_explicit_test_flag(self):
        gate = DemoExecutionGate()
        self.assertFalse(gate.can_submit(
            feed_ok=True, payout=.84, open_positions=0,
            daily_loss_units=0
        )[0])
        self.assertTrue(gate.can_submit(
            feed_ok=True, payout=.84, open_positions=0,
            daily_loss_units=0, allow_low_payout=True
        )[0])

    def test_invalid_payout_never_passes_even_in_test_mode(self):
        gate = DemoExecutionGate()
        for payout in (None, float("nan"), float("inf"), -0.01, 1.01):
            with self.subTest(payout=payout):
                ok, reason = gate.can_submit(
                    feed_ok=True, payout=payout,
                    open_positions=0, daily_loss_units=0,
                    allow_low_payout=True
                )
                self.assertFalse(ok)
                self.assertIn("payout", reason)
if __name__=="__main__": unittest.main()

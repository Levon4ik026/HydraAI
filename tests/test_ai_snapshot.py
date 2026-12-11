from unittest.mock import patch
import hydra_ai_analyzer as ai
import hydra_technical_metrics as metrics

def test_shared_source():
    assert ai.CSV_FILE == metrics.CSV_FILE
    assert ai.CSV_FILE.name == 'eurusd_verified_candles.csv'

def test_snapshot_no_second_read():
    snapshot = {'status':'STALE','candles':[], 'report':{'rows_total':0,'rows_invalid':0,'duplicates':0,'gaps':[],'errors':[]}}
    with patch.object(metrics,'load_and_check',side_effect=AssertionError('second read')):
        import pytest
        with pytest.raises(RuntimeError,match='Technical calculation failed'):
            ai.get_technical_metrics(snapshot)

def test_same_snapshot_passed():
    snapshot = object()
    def fake(value):
        assert value is snapshot
        print('report')
        return 0
    with patch.object(metrics,'main',fake):
        assert ai.get_technical_metrics(snapshot)=='report'

def test_empty_report_rejected():
    import pytest
    with patch.object(metrics,'main',return_value=0):
        with pytest.raises(RuntimeError):
            ai.get_technical_metrics({})

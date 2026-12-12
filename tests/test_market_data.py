import pandas as pd
import pytest
from app.market_data.tradingview_csv_provider import norm_tf, tf_label, resample
from app.market_data import fetchers


def test_norm_tf():
    assert [norm_tf(x) for x in ('5', '1H', 'H1', '60', '4H', 'D', '1D', 'W')] == ['5', '60', '60', '60', '240', '1440', '1440', '10080']
    with pytest.raises(ValueError):
        norm_tf('banana')


def test_tf_label():
    assert (tf_label('60'), tf_label('240'), tf_label('1440'), tf_label('15')) == ('1H', '4H', 'D', '15m')


def test_resample_15m_from_5m():
    idx = pd.date_range('2026-10-05 12:00', periods=6, freq='5min', tz='UTC')
    df = pd.DataFrame({'Open': range(6), 'High': [5, 6, 7, 8, 9, 10], 'Low': [0, 1, 2, 3, 4, 5], 'Close': range(1, 7), 'Volume': 1}, index=idx)
    out = resample(df, 15)
    assert len(out) == 2 and out['High'].iloc[0] == 7 and out['Close'].iloc[0] == 3 and out['Volume'].iloc[0] == 3


def test_offline_blocks_downloads():
    with pytest.raises(ConnectionError, match='Offline'):
        fetchers.fetch('BTCUSDT', '60', pd.Timestamp('2026-10-01', tz='UTC'), pd.Timestamp('2026-10-02', tz='UTC'))

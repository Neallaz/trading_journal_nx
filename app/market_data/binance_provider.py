import pandas as pd, ccxt
TF={'1':'1m','5':'5m','15':'15m','30':'30m','60':'1h','120':'2h','240':'4h','360':'6h','720':'12h','1d':'1d','1w':'1w'}
def norm_symbol(s):
 s=str(s).upper().strip().split(':')[-1].replace('.P','').replace('PERP','')
 if '/' in s:return s
 for q in ('USDT','USDC','BUSD','FDUSD','BTC','ETH','EUR','USD','BNB'):
  if s.endswith(q) and len(s)>len(q):return s[:-len(q)]+'/'+q
 return s
def mins(tf):return {'1m':1,'5m':5,'15m':15,'30m':30,'1h':60,'2h':120,'4h':240,'6h':360,'12h':720,'1d':1440,'1w':10080}[tf]
class BinanceProvider:
 def __init__(self,market_type='spot'):self.ex=ccxt.binance({'enableRateLimit':True,'options':{'defaultType':market_type}})
 def fetch_window(self,symbol,timeframe,entry_time,exit_time=None,before=100,after=30,exchange_symbol=None):
  tf=TF.get(str(timeframe))
  if not tf:raise ValueError(f'Unsupported timeframe: {timeframe}; use {list(TF)}')
  market=exchange_symbol or norm_symbol(symbol); entry=pd.Timestamp(entry_time); entry=entry.tz_localize('UTC') if entry.tzinfo is None else entry.tz_convert('UTC')
  exitt=pd.Timestamp(exit_time) if exit_time else None
  if exitt is not None: exitt=exitt.tz_localize('UTC') if exitt.tzinfo is None else exitt.tz_convert('UTC')
  start=int((entry-pd.Timedelta(minutes=mins(tf)*(before+5))).timestamp()*1000)
  end_time=(exitt if exitt is not None else entry+pd.Timedelta(minutes=mins(tf)*after))+pd.Timedelta(minutes=mins(tf)*(after+5)); end=int(end_time.timestamp()*1000)
  allrows=[]; cursor=start
  while cursor<end:
   batch=self.ex.fetch_ohlcv(market,timeframe=tf,since=cursor,limit=1000)
   if not batch:break
   allrows.extend(batch); nxt=batch[-1][0]+1
   if nxt<=cursor:break
   cursor=nxt
   if len(batch)<1000:break
  if not allrows:raise ValueError(f'No OHLCV for {market}; verify symbol and Binance market')
  df=pd.DataFrame(allrows,columns=['timestamp','Open','High','Low','Close','Volume']).drop_duplicates('timestamp').sort_values('timestamp')
  df['Date']=pd.to_datetime(df.timestamp,unit='ms',utc=True);df=df.set_index('Date')
  ix=df.index.get_indexer([entry],method='pad')[0]
  if ix<0:raise ValueError('Entry time is older than available candle data')
  start_ix=max(0,ix-before)
  if exitt is not None:
   exix=df.index.get_indexer([exitt],method='pad')[0]; end_ix=min(len(df),max(ix+after+1,exix+after+1))
  else:end_ix=min(len(df),ix+after+1)
  out=df.iloc[start_ix:end_ix].copy();out.attrs['entry_time']=entry;out.attrs['exit_time']=exitt;return out

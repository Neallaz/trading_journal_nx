from dataclasses import dataclass,asdict
from typing import Optional
@dataclass
class Trade:
 external_id:str; symbol:str; side:str
 quantity:Optional[float]=None; entry_price:Optional[float]=None; exit_price:Optional[float]=None
 entry_time:Optional[str]=None; exit_time:Optional[str]=None; stop_loss:Optional[float]=None; take_profit:Optional[float]=None
 pnl:Optional[float]=None; pnl_pct:Optional[float]=None; duration_seconds:Optional[float]=None; exchange_symbol:Optional[str]=None
 strategy:str=''; setup:str=''; emotion:str=''; mistake:str=''; lesson:str=''; notes:str=''
 def to_dict(self): return asdict(self)

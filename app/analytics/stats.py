from statistics import mean
def calculate(rows):
 p=[float(r['pnl']) for r in rows if r['pnl'] is not None]; w=[x for x in p if x>0]; l=[x for x in p if x<0]; gp=sum(w); gl=abs(sum(l)); eq=peak=dd=0
 for x in p: eq+=x; peak=max(peak,eq); dd=max(dd,peak-eq)
 return {'total_trades':len(rows),'win_rate':len(w)/len(p)*100 if p else 0,'net_pnl':sum(p),'average_win':mean(w) if w else 0,'average_loss':mean(l) if l else 0,'profit_factor':gp/gl if gl else 0,'expectancy':mean(p) if p else 0,'max_drawdown':dd}

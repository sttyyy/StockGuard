from pathlib import Path
import pandas as pd,json
out=Path('runtime/history');out.mkdir(exist_ok=True)
cols='sec_code trade_date open close low high volume tradestatus'.split()
d=pd.read_csv('runtime/trusted.csv',header=None,usecols=[0,1,5,6,7,8,9],dtype={0:str})
d.columns=['sec_code','trade_date','open','high','low','close','volume']
assert not d.duplicated(cols[:2]).any()
d.sort_values(cols[:2],inplace=True)
stats=pd.read_csv('data/model/secstats.csv',header=None,dtype={0:str}).set_index(0)[3]
diff=d.groupby('sec_code').size().sub(stats,fill_value=0)
print(len(d),diff[diff!=0].head(),flush=True)
assert len(d)==4837780 and not diff.any()
cal=dict(zip(sorted(d.trade_date.unique()),range(d.trade_date.nunique())))
prev=d.groupby('sec_code').close.shift()
gap=d.trade_date.map(cal).groupby(d.sec_code).diff()
d['raw11']=((d.close-prev).abs()>prev*.11+1e-9)&(gap==1)
d[d.raw11][cols[:2]].to_csv('runtime/raw11.csv',index=False)
for code,g in d.groupby('sec_code'):
 g[['trade_date','open','close','low','high','volume','raw11']].to_json(out/(code+'.json'),orient='values')
print(len(list(out.glob('*.json'))),d.raw11.sum())


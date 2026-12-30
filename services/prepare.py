import pandas as pd,json
from pathlib import Path
d=pd.read_parquet('data/model/test_scores_2025.parquet')
d['trade_date']=d.trade_date.astype(str)
codes=sorted(d.groupby('sec_code').size().loc[lambda s:s==243].index)[:100]
out={}
for chunk in pd.read_csv('runtime/trusted.csv',header=None,chunksize=200000,dtype={0:str,1:str}):
 for r in chunk[chunk[0].isin(codes)&(chunk[1]>='2024-11-01')].values:
  out.setdefault(r[1],{})[r[0]]=[str(x) for x in r[5:11]]+[r[2]]
days=sorted(out)[-264:]
assert all(len(out[k])==100 for k in days)
raw={}
for name in ['hf','sina']:
 for file in sorted(Path('data/shards_'+name).glob('part*.csv')):
  frame=pd.read_csv(file,dtype={'sec_code':str},usecols='sec_code trade_date open high low close volume'.split())
  for r in frame[frame.sec_code.isin(codes)&frame.trade_date.isin(days)].itertuples():
   raw.setdefault(r.trade_date,{}).setdefault(r.sec_code,{})[name]=[str(r.open),str(r.high),str(r.low),str(r.close),str(r.volume)]
Path('runtime/events.json').write_text(json.dumps(dict(days=days,prices=out,raw=raw)))
d[d.sec_code.isin(codes)].to_csv('runtime/reference.csv',index=False)
print(len(codes),days[21],days[-1])

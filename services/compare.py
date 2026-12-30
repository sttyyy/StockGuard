from test_api import *
from cluster import remote,P
import time,statistics,csv
print(get('model?id=alert:3001602025-07-02'))
print(get('audit?id=test:smoke'))
for endpoint in ['history?code=000006','list']:
 times=[]
 for _ in range(30):
  t=time.perf_counter();get(endpoint);times.append((time.perf_counter()-t)*1000)
 print(endpoint,'p95 ms',sorted(times)[28])
batch=P('runtime/jobname').read_text()
assert batch.startswith('sg') and batch[2:].isdigit()
remote('hdfs dfs -cat "/data/stock/'+batch+'/rawalert/part*"','runtime/hdfs_raw.csv',60)
a={tuple(row[:2]) for row in csv.reader(open('runtime/hdfs_raw.csv'))}
b={tuple(row[:2]) for row in list(csv.reader(open('runtime/raw11.csv')))[1:]}
print('raw11',len(a),len(b),len(a^b))
assert a==b

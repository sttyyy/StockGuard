import asyncio,threading,time,json,csv,secrets,requests,pymysql,uuid,random
from pathlib import Path
from fastapi import FastAPI,WebSocket,HTTPException,Header
from confluent_kafka import Producer,Consumer,TopicPartition
app=FastAPI()
token=secrets.token_hex(32)
feed_token=secrets.token_hex(32)
if __name__!='__main__':Path('runtime/feed.key').write_text(feed_token)
if __name__!='__main__':Path('runtime/stream.key').write_text(token)
data=json.loads(Path('runtime/events.json').read_text())
days=data['days']
ref={(r['sec_code'],r['trade_date']):r for r in csv.DictReader(open('runtime/reference.csv'))}
cols='r amplitude vol_ratio amount_ratio hist_std abs_z'.split()
broker={'bootstrap.servers':'127.0.0.1:19092'}
cfg=json.load(open('runtime/config.json'))
lock=threading.Lock()
state={'status':'idle','recent':[],'day':'','n':0,'alerts':0,'bad':0,'maxError':0,'points':[]}
run=None
def connect():
 return pymysql.connect(host='127.0.0.1',port=13306,user='guard',password=cfg['db'],database='guard',charset='utf8mb4')
def replay(start,end,speed,mode,scenario):
 global state
 db=connect()
 c=db.cursor()
 c.execute('create table if not exists stream_results(batch char(12), code char(6),daystr char(10), score double, hits varchar(3), err double, mismatch int, primary key(batch,code,daystr))')
 c.execute('create table if not exists stream_runs(batch char(12) primary key,summary json)')
 bid=uuid.uuid4().hex[:12]
 state=dict(id=bid,status='running',recent=[],day='',n=0,alerts=0,bad=0,maxError=0,points=[],sent=0,expected=(end-start)*100,mode=mode,scenario=scenario,issues=0,dead=0,duplicates=0)
 producer=Producer({**broker,'enable.idempotence':True})
 k=Consumer({**broker,'group.id':bid,'enable.auto.commit':False})
 parts=[]
 for topic in ['features','quality.issue','deadletter']:
  tp=TopicPartition('stock.'+topic,0)
  tp.offset=k.get_watermark_offsets(tp,timeout=5)[1]
  parts.append(tp)
 k.assign(parts)
 seen=set();summary={};pending=[];clock=int(time.time()*1000)*1000
 def send(i):
  day=days[i]
  ts=clock+i
  events=[]
  for code,v in data['prices'][day].items():
   sources={'hf':v[:5]} if mode=='trusted' else data['raw'][day][code]
   for source,quote in sources.items():
    events.append((code,','.join([bid,code,str(ts),day,source,*quote,v[5],str(i),str(time.time_ns()//1000000)])))
  if scenario=='fault':
   random.Random(i+42).shuffle(events)
   events.extend(events[:3])
   if i==start+21:
    producer.produce('stock.raw',f'{bid},bad,{ts},invalid',key='bad')
    for src,px in [('hf',10),('sina',20)]:
     producer.produce('stock.raw',f'{bid},999999,{ts},{day},{src},{px},20,10,15,20,100,0,0',key='999999')
  for code,v in events:producer.produce('stock.raw',v,key=code)
  producer.produce('stock.raw','WM,'+str(ts))
  if scenario=='fault' and i==start+21:producer.produce('stock.raw',events[0][1],key=events[0][0])
  if producer.flush(8):raise RuntimeError('Kafka timeout')
  state.update(sent=state['sent']+len(events),day=day)
 def consume():
  for m in k.consume(2000,timeout=.08):
   if m.error():continue
   f=m.value().decode().split(',')
   if f[0]!=bid:continue
   if m.topic()!='stock.features':
    state['dead' if m.topic().endswith('deadletter') else 'issues']+=1;continue
   key=tuple(f[1:3])
   if key in seen:state['duplicates']+=1;continue
   seen.add(key);pending.append(f)
  if not pending:return
  inp=[dict(zip(cols,map(float,f[3:9]))) for f in pending]
  try:
   result=requests.post('http://127.0.0.1:8021/score',json=inp,timeout=6).json()
   scores=result['scores'];state['model']=result['version'][:12]
  except Exception:
   state['model']='等待服务恢复';return
  records=[];new=[]
  for f,x,score,flag in zip(pending,inp,scores,result['flags']):
   code,day=f[1:3];base=ref[code,day]
   err=max([abs(x[j]-float(base[j])) for j in cols]+[abs(score-float(base['if_score']))])
   hits=''.join(j for j,v in zip('ABC',[abs(x['r'])>.11,x['abs_z']>3,flag]) if v)
   mismatch=int(err>1e-6 or hits!=''.join(j for j in 'ABC' if base['flag_'+j]=='1'))
   records.append((bid,code,day,score,hits,err,mismatch))
   summary[day]=summary.get(day,0)+int(bool(hits))
   if hits:new.append(dict(code=code,name=data['prices'][day][code][-1],day=day,hits=hits,score=round(score,4),r=round(x['r']*100,2)))
  c.executemany('insert ignore into stream_results values(%s,%s,%s,%s,%s,%s,%s)',records);db.commit()
  for item in new:producer.produce('stock.risk.alert',json.dumps(dict(batch=bid,**item)),key=item['code'])
  state.update(n=len(seen),alerts=state['alerts']+len(new),recent=(new[::-1]+state['recent'])[:30],bad=state['bad']+sum(r[-1] for r in records),maxError=max(state['maxError'],max(r[-2] for r in records)),points=list(sorted(summary.items())),latency=int(time.time()*1000)-int(pending[-1][-1]))
  pending.clear()
 try:
  for i in range(start,end+21):
   while state['status']=='paused':
    consume();time.sleep(.1)
   if state['status']=='stopped':break
   send(i)
   if i>=start+21 and speed<100:
    until=time.monotonic()+1/speed
    while time.monotonic()<until:consume()
   elif i%15==0:consume()
   if state['status']=='step':state['status']='paused'
  deadline=time.time()+100
  while state['n']<state['expected'] and time.time()<deadline and state['status']!='stopped':consume()
  consume();producer.flush(5)
  if state['status']!='stopped':state['status']='done' if state['n']==state['expected'] and not state['bad'] else 'incomplete'
  state['finished']=time.time()
  c.execute('insert into stream_runs values(%s,%s)',(bid,json.dumps(state)));db.commit()
 finally:k.close();db.close()
def safe(*args):
 try:replay(*args)
 except Exception as e:
  state.update(status='error',error=type(e).__name__)
  import traceback;traceback.print_exc()
@app.post('/control')
def control(opts:dict,x_key:str=Header()):
 global run
 if not secrets.compare_digest(x_key,token):raise HTTPException(403)
 with lock:
  op=opts.get('op')
  if op=='start':
   if run and run.is_alive():raise HTTPException(409)
   n=int(opts.get('days',60));speed=int(opts.get('speed',5));start=int(opts.get('start',0))
   if not (1<=n<=243 and 0<=start<=243-n and speed in (1,5,20,100)):raise HTTPException(400)
   run=threading.Thread(target=safe,args=(start,start+n,speed,opts.get('mode','trusted'),opts.get('scenario','normal')),daemon=True);run.start()
  elif run and run.is_alive() and op in ('paused','step','running','stopped'):state['status']=op
 return {'ok':True}
@app.websocket('/feed')
async def feed(ws:WebSocket):
 if ws.headers.get('origin') not in ['http://127.0.0.1:8020','http://localhost:8020']:return
 await ws.accept()
 try:
  if not secrets.compare_digest(await asyncio.wait_for(ws.receive_text(),4),feed_token):return
  while True:
   await ws.send_json(state);await asyncio.sleep(.4)
 except Exception:pass
@app.on_event("startup")
def restore():
 global state
 db=connect()
 try:
  with db.cursor() as cur:
   cur.execute("select summary from stream_runs order by cast(json_unquote(json_extract(summary,'$.finished')) as unsigned) desc limit 1")
   last=cur.fetchone()
   if last:state=json.loads(last[0])
 except pymysql.err.ProgrammingError:pass
 finally:db.close()
if __name__=='__main__':
 import sys
 replay(0,int(sys.argv[1]),100,sys.argv[2],sys.argv[3])
 print({k:v for k,v in state.items() if k not in ['points','recent']})



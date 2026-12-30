import json,csv,pymysql,hashlib,pathlib
P=pathlib.Path
cfg=json.load(open('runtime/config.json'))
db=pymysql.connect(host='127.0.0.1',port=13306,user='guard',password=cfg['db'],database='guard',charset='utf8mb4')
c=db.cursor()
c.execute("create table if not exists caseset(id varchar(50) primary key,kind varchar(12),code char(6),daystr char(10),name varchar(120),industry varchar(180),hit varchar(32),score double,detail json,status varchar(40) default '待复核',rev int default 0,index(kind,score),index(code,daystr))")
c.execute("create table if not exists audit(id varchar(50),rev int,status varchar(40),note text,actor varchar(60),stamp timestamp default current_timestamp,primary key(id,rev))")
c.execute('create table if not exists batches(name varchar(50) primary key,digest char(64),n int)')
for kind,path,n in [('alert','model/market_alert_2025',36302),('blind','model/review_sheet',190),('quality','decision/quality_review',20)]:
 f=P('data/'+path+'.csv')
 digest=hashlib.sha256(f.read_bytes()).hexdigest()
 rows=[]
 for r in csv.DictReader(f.open(encoding='utf-8-sig')):
  code,date=r['sec_code'],r['trade_date']
  rows.append((kind+':'+r.get('record_id',code+date),kind,code,date,r.get('sec_name',''),r.get('industry',''),r.get('hit',r.get('reason','')),float(r.get('if_score',0)),json.dumps(r,ensure_ascii=False)))
 assert len(rows)==len(set(i[0] for i in rows))==n
 c.execute('select digest from batches where name=%s',kind)
 existing=c.fetchone()
 if existing:
  assert existing[0]==digest,'Snapshot changed; create a new batch'
  continue
 c.executemany('insert into caseset(id,kind,code,daystr,name,industry,hit,score,detail) values(%s,%s,%s,%s,%s,%s,%s,%s,%s)',rows)
 c.execute('insert into batches values(%s,%s,%s)',(kind,digest,n))
db.commit()
c.execute('select kind,count(*) from caseset group by kind')
print(c.fetchall())

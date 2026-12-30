import subprocess as sp,pathlib,json,sys,time,requests,os
P=pathlib.Path
host='master'
def remote(cmd,file,timeout):
 k=P.home()/'.ssh/known_hosts'
 with open(file,'wb') as f:
  sp.run(['ssh','-i',str(P.home()/'.ssh/id_ed25519'),'-o','UserKnownHostsFile='+str(k),'-o','StrictHostKeyChecking=yes','-o','BatchMode=yes','-o','ConnectTimeout=5','hadoop@'+host,'set -e; source ~/hadoop-lab/env.sh; '+cmd],stdout=f,timeout=timeout,check=True)
if __name__=='__main__':
 if sys.argv[1]=='history':
  remote('hdfs dfs -cat "/data/stock/trusted/normal/part*"','runtime/trusted.csv',240)
 elif sys.argv[1]=='sync':
  remote('hostname; jps; hdfs dfs -count /data/stock/trusted/normal; yarn node -list','runtime/check.tmp',28)
  s=P('runtime/check.tmp').read_text()
  assert 'master' in s and '621746230' in s and s.count('RUNNING')>=2
  os.replace('runtime/check.tmp','runtime/check.txt')
 else:
  from topology import main
  main()

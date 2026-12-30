import subprocess as sp,time
from cluster import P
k=P.home()/'.ssh/known_hosts'
ssh=['ssh','-i',str(P.home()/'.ssh/id_ed25519'),'-o','UserKnownHostsFile='+str(k),'-o','StrictHostKeyChecking=yes','-o','BatchMode=yes','-o','ConnectTimeout=5','hadoop@master']
batch='sg'+str(int(time.time()))
P('runtime/jobname').write_text(batch)
cmd='''set -e
source ~/hadoop-lab/env.sh
mkdir -p ~/final_project/sg
cd ~/final_project/sg
mkdir BATCH
cd BATCH
cat > FeatureBuilder.java
javac -encoding UTF-8 -classpath "$(hadoop classpath)" FeatureBuilder.java
jar cf feature.jar *.class
hadoop jar feature.jar FeatureBuilder /data/stock/trusted/normal /data/stock/BATCH 3
hdfs dfs -count /data/stock/BATCH/rawalert
'''.replace('BATCH',batch)
sp.run(ssh+[cmd],input=P('src/metrics/FeatureBuilder.java').read_bytes(),check=True)

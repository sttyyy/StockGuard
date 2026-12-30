#!/usr/bin/env bash
source ~/hadoop-lab/env.sh
export HIVE_HOME=/home/hadoop/hive-2.1.0
export PATH="$HIVE_HOME/bin:$PATH"
cd ~/hive-2.1.0
schematool -dbType derby -initSchema > /tmp/hive_schematool.log 2>&1
echo "exit=$?"
tail -20 /tmp/hive_schematool.log

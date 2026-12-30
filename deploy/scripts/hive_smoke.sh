#!/usr/bin/env bash
source ~/hadoop-lab/env.sh
export HIVE_HOME=/home/hadoop/hive-2.1.0
export PATH="$HIVE_HOME/bin:$PATH"
cd ~
hive -e "show databases;" > /tmp/hive_smoke.log 2>&1
echo "exit=$?"
tail -25 /tmp/hive_smoke.log

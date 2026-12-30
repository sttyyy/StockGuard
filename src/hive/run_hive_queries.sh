#!/usr/bin/env bash
source ~/hadoop-lab/env.sh
export HIVE_HOME=/home/hadoop/hive-2.1.0
export PATH="$HIVE_HOME/bin:$PATH"
cd ~/final_project/hive || exit 1
rm -rf ~/hive_out
mkdir -p ~/hive_out
hive -f 02_queries.sql > ~/final_project/logs/hive_queries.log 2>&1
echo "QUERIES exit=$?"
ls ~/hive_out
for d in ~/hive_out/*; do echo "== $(basename $d)"; wc -l $d/* 2>/dev/null; head -2 $d/* 2>/dev/null; done

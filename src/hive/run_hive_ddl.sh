#!/usr/bin/env bash
source ~/hadoop-lab/env.sh
export HIVE_HOME=/home/hadoop/hive-2.1.0
export PATH="$HIVE_HOME/bin:$PATH"
cd ~/final_project/hive || exit 1
mkdir -p ~/final_project/logs
hive -f 01_ddl.sql > ~/final_project/logs/hive_ddl.log 2>&1
echo "DDL exit=$?"
hive -e "use stock_dw; show tables; select count(*) as alerts from ads_alerts_2025;" > ~/final_project/logs/hive_show.log 2>&1
echo "SHOW exit=$?"
grep -vE "^SLF4J|^Logging initialized" ~/final_project/logs/hive_show.log | tail -22

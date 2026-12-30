-- =====================================================================
-- Hive 结果层 HQL：聚合 → 写入 LOCALS 目录（master 本地 ~/hive_out/q*），随后由 Python 转 JSON
-- 引擎：MapReduce（hive.execution.engine=mr，在 hive-site.xml 中设置）
-- =====================================================================
USE stock_dw;
SET hive.exec.mode.local.auto=true;
SET hive.exec.mode.local.auto.inputbytes.max=268435456;
SET hive.exec.mode.local.auto.input.files.max=8;
SET hive.exec.reducers.bytes.per.reducer=268435456;
SET hive.auto.convert.join=true;
SET hive.mapjoin.smalltable.filesize=30000000;
SET mapreduce.job.name=hive-stock-dw;
SET hive.cli.print.header=false;

-- Q1 年度×板块：可评分证券日的收益/波动画像（dwd_features 4.63M 行）
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q1_year_board'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT substr(trade_date,1,4) AS yr, board,
       COUNT(1) AS scoreable_days,
       ROUND(AVG(r)*100,3) AS avg_ret_pct,
       ROUND(AVG(CASE WHEN r>0 THEN 1.0 ELSE 0.0 END)*100,2) AS up_ratio_pct,
       ROUND(AVG(amplitude)*100,3) AS avg_amp_pct,
       ROUND(AVG(abs_z),3) AS avg_absz,
       ROUND(SUM(CASE WHEN abs_z>3 THEN 1 ELSE 0 END)*100.0/COUNT(1),2) AS z3_share_pct,
       ROUND(AVG(vol_ratio),2) AS avg_vol_ratio
FROM dwd_features
GROUP BY substr(trade_date,1,4), board;

-- Q2 2025 告警按板块×方法（ads_alerts_2025 36,302 行）
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q2_alerts_board'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT board, COUNT(1) AS alerts, SUM(flag_A) AS a, SUM(flag_B) AS b, SUM(flag_C) AS c,
       ROUND(AVG(r)*100,2) AS avg_ret_pct, ROUND(AVG(abs_z),2) AS avg_absz,
       ROUND(AVG(if_score),3) AS avg_score,
       ROUND(SUM(CASE WHEN hit='ABC' THEN 1 ELSE 0 END)*100.0/COUNT(1),1) AS abc_share_pct
FROM ads_alerts_2025 GROUP BY board ORDER BY alerts DESC;

-- Q3 告警行业 Top14
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q3_industry_top'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT industry, COUNT(1) AS cnt, COUNT(DISTINCT sec_code) AS stocks,
       ROUND(AVG(r)*100,2) AS avg_ret_pct, ROUND(AVG(vol_ratio),2) AS avg_vr,
       ROUND(AVG(if_score),3) AS avg_score
FROM ads_alerts_2025 GROUP BY industry ORDER BY cnt DESC LIMIT 14;

-- Q4 命中组合画像（用于雷达图）
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q4_hit_profile'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT hit, COUNT(1) AS cnt, ROUND(AVG(r)*100,2) AS avg_ret_pct,
       ROUND(AVG(amplitude)*100,2) AS avg_amp_pct, ROUND(AVG(vol_ratio),2) AS avg_vr,
       ROUND(AVG(amount_ratio),2) AS avg_ar, ROUND(AVG(abs_z),2) AS avg_absz,
       ROUND(AVG(if_score),3) AS avg_score
FROM ads_alerts_2025 GROUP BY hit ORDER BY cnt DESC;

-- Q5 月度告警趋势
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q5_month_alerts'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT substr(trade_date,1,7) AS ym, COUNT(1) AS cnt, SUM(flag_A) AS a, SUM(flag_B) AS b,
       SUM(flag_C) AS c, ROUND(AVG(abs_z),2) AS avg_absz, COUNT(DISTINCT trade_date) AS days
FROM ads_alerts_2025 GROUP BY substr(trade_date,1,7) ORDER BY ym;

-- Q6 可信底稿年度来源结构（ods_trusted 4.84M 行）
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q6_trusted_year'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT substr(trade_date,1,4) AS yr, baseline, COUNT(1) AS cnt
FROM ods_trusted GROUP BY substr(trade_date,1,4), baseline;

-- Q7 告警最多的证券（join dws_secstats）
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q7_top_stocks'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT a.sec_code, MAX(a.sec_name) AS nm, MAX(a.industry) AS industry, COUNT(1) AS cnt,
       ROUND(MAX(a.if_score),3) AS max_score, ROUND(AVG(a.abs_z),2) AS avg_absz,
       MAX(s.valid_days) AS valid_days, MAX(s.scoreable_days) AS scoreable_days
FROM ads_alerts_2025 a JOIN dws_secstats s ON a.sec_code = s.sec_code
GROUP BY a.sec_code ORDER BY cnt DESC LIMIT 15;

-- Q8 2025 行业维度：可评分证券日 / |r| / |Z|（join dim_universe）
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q8_industry_features'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT u.industry, COUNT(1) AS scoreable_days, COUNT(DISTINCT f.sec_code) AS stocks,
       ROUND(AVG(ABS(f.r))*100,3) AS avg_absret_pct, ROUND(AVG(f.abs_z),3) AS avg_absz,
       ROUND(SUM(CASE WHEN f.abs_z>3 THEN 1 ELSE 0 END)*100.0/COUNT(1),2) AS z3_share_pct
FROM dwd_features f JOIN dim_universe u ON f.sec_code = u.sec_code
WHERE f.trade_date >= '2025-01-01'
GROUP BY u.industry ORDER BY scoreable_days DESC LIMIT 16;

-- Q9 对账校验：Hive 行数 vs Java Counters
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q9_validation'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT 'trusted' AS metric, COUNT(1) AS v FROM ods_trusted
UNION ALL SELECT 'features', COUNT(1) FROM dwd_features
UNION ALL SELECT 'secstats', COUNT(1) FROM dws_secstats
UNION ALL SELECT 'skip', COUNT(1) FROM dwd_skip
UNION ALL SELECT 'alerts', COUNT(1) FROM ads_alerts_2025
UNION ALL SELECT 'universe', COUNT(1) FROM dim_universe;

-- Q10 跳过原因分布（对账 Job2）
INSERT OVERWRITE LOCAL DIRECTORY '/home/hadoop/hive_out/q10_skip_reason'
ROW FORMAT DELIMITED FIELDS TERMINATED BY '\t'
SELECT reason, COUNT(1) AS cnt FROM dwd_skip GROUP BY reason ORDER BY cnt DESC;

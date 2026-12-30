-- =====================================================================
-- 多源证券行情治理与异常波动检测 · Hive 结果层 DDL（Hive 2.1.0 / Derby metastore / MR 引擎）
-- 说明：全部为 EXTERNAL TABLE，直接指向 HDFS 上既有结果目录，不复制数据；
--      列名为便于查询做了安全重命名（open_px/close_px/vol/amt），按位置映射文本列。
-- =====================================================================
CREATE DATABASE IF NOT EXISTS stock_dw;
USE stock_dw;

DROP TABLE IF EXISTS ods_trusted;
CREATE EXTERNAL TABLE ods_trusted (
  sec_code string, trade_date string, sec_name string, industry string, board string,
  open_px double, high_px double, low_px double, close_px double, vol bigint, amt double,
  baseline string
) ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION '/data/stock/trusted/normal';

DROP TABLE IF EXISTS dwd_features;
CREATE EXTERNAL TABLE dwd_features (
  sec_code string, trade_date string, board string, r double, amplitude double, vol_ratio double,
  amount_ratio double, hist_std double, abs_z double, close_px double, vol bigint, amt double, z double
) ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION '/data/stock/features/features';

DROP TABLE IF EXISTS dws_secstats;
CREATE EXTERNAL TABLE dws_secstats (
  sec_code string, sec_name string, board string, valid_days int, scoreable_days int,
  skip_no_base int, skip_gap int, skip_ex_rights int, skip_short_history int, skip_no_amount int,
  skip_zero_std int, first_date string, last_date string, mean_ret double, std_ret double,
  max_abs_ret double
) ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION '/data/stock/features/secstats';

DROP TABLE IF EXISTS dwd_skip;
CREATE EXTERNAL TABLE dwd_skip (sec_code string, trade_date string, reason string)
ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION '/data/stock/features/skip';

DROP TABLE IF EXISTS ads_alerts_2025;
CREATE EXTERNAL TABLE ads_alerts_2025 (
  sec_code string, trade_date string, board string, r double, amplitude double, vol_ratio double,
  amount_ratio double, hist_std double, abs_z double, z double, close_px double, vol bigint,
  amt double, if_score double, flag_A int, flag_B int, flag_C int, sec_name string,
  industry string, hit string, event string, review_status string
) ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION '/data/stock/results/alerts_2025'
TBLPROPERTIES ('skip.header.line.count'='1');

DROP TABLE IF EXISTS dim_universe;
CREATE EXTERNAL TABLE dim_universe (
  sec_code string, sec_name string, industry string, board string, exch string,
  ipoDate string, outDate string, status_at_fetch string, is_st string, hf_rows bigint, has_hf string
) ROW FORMAT DELIMITED FIELDS TERMINATED BY ','
STORED AS TEXTFILE
LOCATION '/data/stock/results/dim/universe'
TBLPROPERTIES ('skip.header.line.count'='1');

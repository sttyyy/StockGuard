# StockGuard · 多源证券行情治理与异常检测

同一只股票同一天出现两个收盘价，应该先核查数据源，还是直接发出波动告警？StockGuard 先用 Hadoop 对齐两路日行情，标记价格错误和来源冲突，再用固定阈值、滚动 Z 分数和孤立森林筛选值得人工复核的记录。

![StockGuard 研究工作台，展示每日告警量与优先复核名单](docs/overview.png)

原实验覆盖 2022–2025 年的 5,351 只证券。2025 年共有 1,236,800 条可评分样本，三种方法合并去重后得到 36,302 条候选记录。候选记录用于人工核查，数量不代表已确认的异常数。

## 在本地查看实验结果

仓库带有六页静态看板和实验快照。使用 Node.js 22 和 npm，在仓库根目录运行以下命令。只需首次安装依赖时联网。

```sh
npm ci --prefix frontend --ignore-scripts
node -e "require('fs').copyFileSync('frontend/node_modules/echarts/dist/echarts.min.js','src/web/assets/echarts.min.js')"
```

用浏览器打开 [src/web/index.html](src/web/index.html)。从「数据质量」查看哪些记录被隔离，再到「异常检测对比」观察三种方法的差异，最后在「性能与扩容」查看分布式实验结果。更换设备或重新克隆后需重新执行上述命令。

截图展示的是连接后端的新版研究工作台。静态看板使用独立布局，支持离线查看历史图表。实时监控、行情回放和复核写入依赖完整服务。

## 从原始行情到复核名单

| 环节 | 源码入口 | 关注点 |
| --- | --- | --- |
| 采集与分片 | [ingest](src/ingest) · [storage](src/storage) | 获取日行情、整理分片 |
| 清洗与审计 | [TrustBuilder](src/clean/TrustBuilder.java) · [MarketAuditJob](src/clean/MarketAuditJob.java) | 双源比对、有效交易日统计与涨跌幅审计 |
| 特征与评估 | [FeatureBuilder](src/metrics/FeatureBuilder.java) · [模型实验](src/model/run.py) · [独立校验](services/audit_validate.py) | 构造历史特征、比较告警、复核边界值 |
| 分析与查询 | [Hive SQL](src/hive) · [基准测试](src/bench) | 按年份、板块等维度汇总，比较作业性能 |
| 实时回放 | [Kafka / Flink](streaming/Stream.java) · [回放服务](services/replay.py) | 历史行情事件、窗口计算和 WebSocket 推送 |
| 研究工作台 | [Vue / React](frontend) · [Spring Boot](backend/src/main/java/sg/Guard.java) · [FastAPI](services/model.py) | 浏览告警、模型复算、角色权限和集群遥测 |

## 构建与部署范围

完成上述依赖安装后，运行 `npm run build --prefix frontend`。构建脚本会从静态看板生成实验报告模块，并输出到 `frontend/dist/`。Python 源码可用 `python -m compileall -q services src` 检查。

本仓库是精简源码版。完整部署还需要以下准备工作。

- 批处理使用 HDFS、YARN、MapReduce 和 Hive。参考 [作业脚本](deploy/scripts)，按环境修改主机别名、SSH 用户、目录和输出路径。部分脚本会清理已有输出，请先检查目标目录。
- 工作台后端使用 JDK 17、Maven、MySQL 和 Redis。需自行配置 Spring 数据源、导入实验数据，并在本地生成 `runtime/config.json`，为 `db` 和各角色设置独立随机口令。角色见 [Guard.java](backend/src/main/java/sg/Guard.java)。仅在隔离的开发环境中使用演示鉴权。
- Python 依赖见 [requirements.txt](services/requirements.txt)。评分服务读取本地训练生成的 `data/model/iforest.joblib` 和 `model_meta.json`。回放还需 Kafka、Flink 和适配本机的检查点目录。

## 数据来源与隐私

历史实验采用 [zcxi/suju](https://huggingface.co/datasets/zcxi/suju)（[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)）与[新浪财经](https://finance.sina.com.cn/)日行情。仓库中的图表快照经过清洗、聚合和筛选。重新采集前请核对各来源的使用条件。结果仅用于课程实验。

公开版排除了原始行情、模型文件、数据库、运行配置、密钥、日志、课程报告、发布压缩包和依赖目录。提交前请检查 `git diff --cached`，避免把本机配置或身份信息加入版本库。

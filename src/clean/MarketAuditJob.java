import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.regex.Pattern;

import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.FileSystem;
import org.apache.hadoop.fs.Path;
import org.apache.hadoop.io.LongWritable;
import org.apache.hadoop.io.NullWritable;
import org.apache.hadoop.io.Text;
import org.apache.hadoop.io.WritableComparable;
import org.apache.hadoop.io.WritableComparator;
import org.apache.hadoop.mapreduce.Counter;
import org.apache.hadoop.mapreduce.Counters;
import org.apache.hadoop.mapreduce.Job;
import org.apache.hadoop.mapreduce.Mapper;
import org.apache.hadoop.mapreduce.Partitioner;
import org.apache.hadoop.mapreduce.Reducer;
import org.apache.hadoop.mapreduce.lib.input.FileInputFormat;
import org.apache.hadoop.mapreduce.lib.output.FileOutputFormat;
import org.apache.hadoop.mapreduce.lib.output.LazyOutputFormat;
import org.apache.hadoop.mapreduce.lib.output.MultipleOutputs;
import org.apache.hadoop.mapreduce.lib.output.TextOutputFormat;

/**
 * 选题2 独立交付作业：基于 MapReduce 的证券日行情数据清洗审计与有效交易日统计。
 *
 * 输入：args[0] = trusted normal 目录（12 列，无表头/可有表头：
 *        sec_code,trade_date,sec_name,industry,board,open,high,low,close,volume,amount,baseline）
 *       args[2] = trading_calendar.csv（默认 /data/stock/meta/trading_calendar.csv，首行 trade_date，日期升序）
 * 输出：args[1] = 全新目录（已存在则非零退出，不删除旧目录）
 *       normal_by_code/&lt;code&gt;.csv   每证券一个文件（含表头），仅正常可信日
 *       anomaly_by_code/&lt;code&gt;.csv  仅有异动的证券一个文件（含表头），仅异动行
 *       anomalies/part-r-*          合并异常分区（纯数据行，无表头；本地合并时加表头）
 *       valid_days/part-r-*         每证券一行汇总（纯数据行，无表头；本地合并时加表头）
 *       _SUCCESS
 *
 * 二次排序：Mapper key = sec_code + "\t" + trade_date；Partitioner 按 sec_code 哈希；
 * GroupingComparator 仅按 sec_code 分组；默认 Text 排序保证同证券内 trade_date 升序。
 *
 * 口径：
 *   - valid_days：该证券在 trusted normal 中的（格式合法的）总行数，即可信有效交易日。
 *   - r = close / prev_close - 1；prev_close 为上一可信有效日收盘，且要求上一可信有效日
 *     恰为交易日历中的上一交易日；否则不计收益（首日 NO_BASE，非连续 GAP），仍计 valid_days。
 *   - 板块限价：board 为 SH_STAR 或 SZ_CHINEXT -> 20%，其余 -> 10%。
 *   - 异动阈值 = limit - 0.005（主板 9.5%、双创 19.5%）：|r| >= limit - 0.005 判为异动，
 *     r > 0 -> UP_LIMIT，r < 0 -> DOWN_LIMIT（仍保留在异常分区，不删除）。
 *   - |r| > limit + 0.005 同时 special_pending=1（除权/数据异常待核），仍计入 anomaly。
 *   - 判定用全精度 double，按 limit - 0.005 / limit + 0.005 直接比较；r_pct 仅展示保留 4 位小数。
 *   - return_days：实际算出收益的日数（含异动日）；anomaly_days ⊂ return_days；
 *     up_days/down_days 为异动日的方向计数；max_abs_r_pct、mean_r_pct 对全部 return_days 统计
 *     （mean 含异动日），return_days=0 时 max_abs_r_pct、mean_r_pct 留空。
 *   - normal 行 + anomaly 行 = valid_days；normal_rows = valid_days - anomaly_days。
 *
 * 兼容 Hadoop 2.6.2 / JDK8。
 */
public class MarketAuditJob {

    public static final String DEFAULT_CALENDAR = "/data/stock/meta/trading_calendar.csv";
    public static final String COUNTER_GROUP = "AUDIT";

    private static final String NORMAL_HEADER =
            "sec_code,trade_date,sec_name,industry,board,open,high,low,close,volume,amount,baseline,r_pct,limit_pct,anomaly_flag";
    private static final String ANOMALY_HEADER = NORMAL_HEADER;

    private static final Pattern DATE_PATTERN = Pattern.compile("\\d{4}-\\d{2}-\\d{2}");
    private static final Pattern CODE_PATTERN = Pattern.compile("[A-Za-z0-9_-]+");

    private static final double PRICE_LIMIT_MAIN = 0.10;
    private static final double PRICE_LIMIT_GROWTH = 0.20;
    private static final double LIMIT_TOLERANCE = 0.005;

    /**
     * 读取交易日历（HDFS），返回 当日 -> 上一交易日 的映射。首行表头 trade_date 跳过；
     * 要求日期严格升序（否则抛 IOException，作业快速失败）。
     */
    public static Map<String, String> loadPrevCalendar(Configuration conf) throws IOException {
        String p = conf.get("stock.calendar.path", DEFAULT_CALENDAR);
        Path cp = new Path(p);
        FileSystem fs = cp.getFileSystem(conf);
        if (!fs.exists(cp)) {
            throw new IOException("trading calendar not found: " + p);
        }
        Map<String, String> prev = new HashMap<String, String>();
        BufferedReader br = new BufferedReader(new InputStreamReader(fs.open(cp), "UTF-8"));
        try {
            String line;
            String last = null;
            boolean first = true;
            int n = 0;
            while ((line = br.readLine()) != null) {
                line = line.trim();
                if (line.isEmpty()) continue;
                String date = line.split(",", -1)[0].trim();
                if (first) {
                    first = false;
                    if ("trade_date".equalsIgnoreCase(date)) continue;
                }
                if (last != null && date.compareTo(last) <= 0) {
                    throw new IOException("trading calendar is not strictly ascending at " + date + " (prev " + last + ")");
                }
                if (last != null) prev.put(date, last);
                last = date;
                n++;
            }
            if (n == 0 || last == null) {
                throw new IOException("trading calendar is empty: " + p);
            }
        } finally {
            br.close();
        }
        return prev;
    }

    // ------------------------------------------------------------------ Mapper
    public static class AuditMapper extends Mapper<LongWritable, Text, Text, Text> {
        private final Text outKey = new Text();
        private final Text outVal = new Text();
        private Counter cRaw, cHeader, cEmpty, cBad, cInput;

        @Override
        protected void setup(Context context) {
            cRaw = context.getCounter(COUNTER_GROUP, "RAW_ROWS");
            cHeader = context.getCounter(COUNTER_GROUP, "HEADER_SKIPPED");
            cEmpty = context.getCounter(COUNTER_GROUP, "EMPTY_LINES");
            cBad = context.getCounter(COUNTER_GROUP, "BAD_ROWS");
            cInput = context.getCounter(COUNTER_GROUP, "INPUT_ROWS");
        }

        @Override
        public void map(LongWritable key, Text value, Context context) throws IOException, InterruptedException {
            String line = value.toString();
            if (line.endsWith("\r")) line = line.substring(0, line.length() - 1);
            if (line.trim().isEmpty()) {
                cEmpty.increment(1);
                return;
            }
            if (line.startsWith("sec_code,")) {
                cHeader.increment(1);
                return;
            }
            cRaw.increment(1);
            String[] f = line.split(",", -1);
            if (f.length != 12 || !isValidRow(f)) {
                cBad.increment(1);
                return;
            }
            outKey.set(f[0] + "\t" + f[1]);
            outVal.set(line);
            context.write(outKey, outVal);
            cInput.increment(1);
        }

        private static boolean finitePositive(double d) {
            return !Double.isNaN(d) && !Double.isInfinite(d) && d > 0.0;
        }

        private static boolean finiteNonNegative(double d) {
            return !Double.isNaN(d) && !Double.isInfinite(d) && d >= 0.0;
        }

        /** 坏格式行返回 false（计数跳过，不抛异常）。 */
        private static boolean isValidRow(String[] f) {
            try {
                if (!CODE_PATTERN.matcher(f[0]).matches()) return false;
                if (!DATE_PATTERN.matcher(f[1]).matches()) return false;
                if (f[2].trim().isEmpty() || f[4].trim().isEmpty() || f[11].trim().isEmpty()) return false;
                double o = Double.parseDouble(f[5]);
                double h = Double.parseDouble(f[6]);
                double l = Double.parseDouble(f[7]);
                double c = Double.parseDouble(f[8]);
                if (!finitePositive(o) || !finitePositive(h) || !finitePositive(l) || !finitePositive(c)) return false;
                if (!finiteNonNegative(Double.parseDouble(f[9]))) return false;
                if (!f[10].isEmpty() && !finiteNonNegative(Double.parseDouble(f[10]))) return false;
                return true;
            } catch (RuntimeException e) {
                return false;
            }
        }
    }

    // ------------------------------------------------------------------ Partitioner / Grouping
    public static class SecPartitioner extends Partitioner<Text, Text> {
        @Override
        public int getPartition(Text key, Text value, int numPartitions) {
            String s = key.toString();
            int tab = s.indexOf('\t');
            String code = tab > 0 ? s.substring(0, tab) : s;
            return (code.hashCode() & Integer.MAX_VALUE) % numPartitions;
        }
    }

    public static class SecGroupingComparator extends WritableComparator {
        protected SecGroupingComparator() {
            super(Text.class, true);
        }

        @Override
        public int compare(WritableComparable a, WritableComparable b) {
            String sa = a.toString();
            String sb = b.toString();
            int ia = sa.indexOf('\t');
            int ib = sb.indexOf('\t');
            return (ia > 0 ? sa.substring(0, ia) : sa).compareTo(ib > 0 ? sb.substring(0, ib) : sb);
        }
    }

    // ------------------------------------------------------------------ Reducer
    public static class AuditReducer extends Reducer<Text, Text, NullWritable, Text> {
        private MultipleOutputs<NullWritable, Text> mos;
        private Map<String, String> prevCal;
        private FileSystem fs;
        private Path outDir;

        private Counter cValidDays, cSecurities, cReturnDays, cNoBase, cGap, cDateNotInCal,
                cAnomalies, cUp, cDown, cSpecial, cNormalRows, cNormalFiles, cAnomalyFiles,
                cSummaryRows, cReduceBad;

        @Override
        protected void setup(Context context) throws IOException, InterruptedException {
            Configuration conf = context.getConfiguration();
            prevCal = loadPrevCalendar(conf);
            fs = FileSystem.get(conf);
            outDir = FileOutputFormat.getOutputPath(context);
            if (outDir == null) {
                throw new IOException("output path is not configured (mapreduce.output.fileoutputformat.outputdir)");
            }
            mos = new MultipleOutputs<NullWritable, Text>(context);
            cValidDays = context.getCounter(COUNTER_GROUP, "VALID_DAYS");
            cSecurities = context.getCounter(COUNTER_GROUP, "SECURITIES");
            cReturnDays = context.getCounter(COUNTER_GROUP, "RETURN_DAYS");
            cNoBase = context.getCounter(COUNTER_GROUP, "NO_BASE");
            cGap = context.getCounter(COUNTER_GROUP, "GAP");
            cDateNotInCal = context.getCounter(COUNTER_GROUP, "DATE_NOT_IN_CALENDAR");
            cAnomalies = context.getCounter(COUNTER_GROUP, "ANOMALIES");
            cUp = context.getCounter(COUNTER_GROUP, "UP_LIMIT");
            cDown = context.getCounter(COUNTER_GROUP, "DOWN_LIMIT");
            cSpecial = context.getCounter(COUNTER_GROUP, "SPECIAL_PENDING");
            cNormalRows = context.getCounter(COUNTER_GROUP, "NORMAL_ROWS");
            cNormalFiles = context.getCounter(COUNTER_GROUP, "NORMAL_FILES");
            cAnomalyFiles = context.getCounter(COUNTER_GROUP, "ANOMALY_FILES");
            cSummaryRows = context.getCounter(COUNTER_GROUP, "SUMMARY_ROWS");
            cReduceBad = context.getCounter(COUNTER_GROUP, "REDUCE_BAD_ROWS");
        }

        private static String fmt4(double v) {
            String s = String.format(Locale.US, "%.4f", v);
            if ("-0.0000".equals(s)) s = "0.0000";
            return s;
        }

        /** 打开 normal_by_code/&lt;code&gt;.csv（含表头），返回 writer；调用方保证一证券只开一次。 */
        private BufferedWriter openCodeFile(String dir, String code, String header) throws IOException {
            Path p = new Path(new Path(outDir, dir), code + ".csv");
            BufferedWriter w = new BufferedWriter(
                    new OutputStreamWriter(fs.create(p, true), "UTF-8"), 32 * 1024);
            w.write(header);
            w.write('\n');
            return w;
        }

        @Override
        public void reduce(Text key, Iterable<Text> values, Context context) throws IOException, InterruptedException {
            String k = key.toString();
            int tab = k.indexOf('\t');
            String code = tab > 0 ? k.substring(0, tab) : k;

            String secName = "";
            String board = "";
            String firstDate = null;
            String lastDate = null;

            String prevDate = null;
            double prevClose = Double.NaN;
            String prevCloseStr = null;

            long validDays = 0L;
            long returnDays = 0L;
            long anomalyDays = 0L;
            long upDays = 0L;
            long downDays = 0L;
            long specialDays = 0L;
            double sumR = 0.0;
            double maxAbsR = 0.0;

            BufferedWriter normalW = null;
            BufferedWriter anomalyW = null;
            boolean normalOpened = false;
            boolean anomalyOpened = false;

            try {
                for (Text val : values) {
                    String line = val.toString();
                    String[] f = line.split(",", -1);
                    if (f.length != 12) {
                        cReduceBad.increment(1);
                        continue;
                    }
                    double open, high, low, close, volume;
                    try {
                        open = Double.parseDouble(f[5]);
                        high = Double.parseDouble(f[6]);
                        low = Double.parseDouble(f[7]);
                        close = Double.parseDouble(f[8]);
                        volume = Double.parseDouble(f[9]);
                    } catch (RuntimeException e) {
                        cReduceBad.increment(1);
                        continue;
                    }
                    if (Double.isNaN(close) || Double.isInfinite(close) || close <= 0.0) {
                        cReduceBad.increment(1);
                        continue;
                    }

                    String date = f[1];
                    String rowSecName = f[2];
                    String rowBoard = f[4];
                    if (firstDate == null) {
                        firstDate = date;
                        secName = rowSecName;
                        board = rowBoard;
                    }
                    lastDate = date;

                    validDays++;
                    cValidDays.increment(1);

                    boolean anomaly = false;
                    boolean special = false;
                    String anomalyType = "";
                    Double r = null;

                    if (prevDate == null) {
                        // 首个可信有效日：无前收，不计收益
                        cNoBase.increment(1);
                    } else {
                        String calPrev = prevCal.get(date);
                        if (calPrev != null && calPrev.equals(prevDate)) {
                            double rr = close / prevClose - 1.0;
                            if (Double.isNaN(rr) || Double.isInfinite(rr)) {
                                // 理论上不会发生（close > 0），防御性按 GAP 处理
                                cGap.increment(1);
                            } else {
                                r = Double.valueOf(rr);
                                double absR = Math.abs(rr);
                                double limit = ("SH_STAR".equals(rowBoard) || "SZ_CHINEXT".equals(rowBoard))
                                        ? PRICE_LIMIT_GROWTH : PRICE_LIMIT_MAIN;
                                // 直接按 limit - 0.005 / limit + 0.005 做全精度 double 比较
                                if (absR >= limit - LIMIT_TOLERANCE) {
                                    anomaly = true;
                                    anomalyDays++;
                                    cAnomalies.increment(1);
                                    if (rr > 0.0) {
                                        upDays++;
                                        anomalyType = "UP_LIMIT";
                                        cUp.increment(1);
                                    } else {
                                        downDays++;
                                        anomalyType = "DOWN_LIMIT";
                                        cDown.increment(1);
                                    }
                                    if (absR > limit + LIMIT_TOLERANCE) {
                                        special = true;
                                        specialDays++;
                                        cSpecial.increment(1);
                                    }
                                }
                                returnDays++;
                                cReturnDays.increment(1);
                                sumR += rr;
                                if (absR > maxAbsR) maxAbsR = absR;
                            }
                        } else {
                            // 上一可信有效日不是日历中的上一交易日（停牌/缺行/日期不在日历）→ GAP
                            cGap.increment(1);
                            if (calPrev == null) cDateNotInCal.increment(1);
                        }
                    }

                    String limitStr = ("SH_STAR".equals(rowBoard) || "SZ_CHINEXT".equals(rowBoard))
                            ? "20.00" : "10.00";
                    String rStr = (r == null) ? "" : fmt4(r.doubleValue() * 100.0);

                    if (anomaly) {
                        // 1) anomaly_by_code/<code>.csv（含表头，列同 normal_by_code）
                        if (!anomalyOpened) {
                            anomalyW = openCodeFile("anomaly_by_code", code, ANOMALY_HEADER);
                            anomalyOpened = true;
                        }
                        anomalyW.write(code + "," + date + "," + rowSecName + "," + f[3] + "," + rowBoard
                                + "," + f[5] + "," + f[6] + "," + f[7] + "," + f[8] + "," + f[9] + "," + f[10]
                                + "," + f[11] + "," + rStr + "," + limitStr + ",1");
                        anomalyW.write('\n');

                        // 2) anomalies/part-r-*（合并异常分区，纯数据无表头）
                        String ano = code + "," + date + "," + rowSecName + "," + f[3] + "," + rowBoard
                                + "," + prevDate + "," + prevCloseStr
                                + "," + f[5] + "," + f[6] + "," + f[7] + "," + f[8] + "," + f[9] + "," + f[10]
                                + "," + rStr + "," + limitStr + "," + anomalyType + "," + (special ? "1" : "0");
                        mos.write("anomalies", NullWritable.get(), new Text(ano), "anomalies/part");
                    } else {
                        // normal_by_code/<code>.csv（含表头）
                        if (!normalOpened) {
                            normalW = openCodeFile("normal_by_code", code, NORMAL_HEADER);
                            normalOpened = true;
                        }
                        normalW.write(code + "," + date + "," + rowSecName + "," + f[3] + "," + rowBoard
                                + "," + f[5] + "," + f[6] + "," + f[7] + "," + f[8] + "," + f[9] + "," + f[10]
                                + "," + f[11] + "," + rStr + "," + limitStr + ",0");
                        normalW.write('\n');
                        cNormalRows.increment(1);
                    }

                    prevDate = date;
                    prevClose = close;
                    prevCloseStr = f[8];
                }
            } finally {
                if (normalW != null) {
                    normalW.close();
                }
                if (anomalyW != null) {
                    anomalyW.close();
                }
            }

            if (normalOpened) cNormalFiles.increment(1);
            if (anomalyOpened) cAnomalyFiles.increment(1);

            // valid_days/part-r-*：每证券一行汇总（纯数据无表头）
            String maxStr = (returnDays > 0) ? fmt4(maxAbsR * 100.0) : "";
            String meanStr = (returnDays > 0) ? fmt4((sumR / (double) returnDays) * 100.0) : "";
            String summary = code + "," + secName + "," + board + "," + validDays + "," + returnDays + ","
                    + anomalyDays + "," + upDays + "," + downDays + "," + specialDays + ","
                    + (firstDate == null ? "" : firstDate) + "," + (lastDate == null ? "" : lastDate) + ","
                    + maxStr + "," + meanStr;
            mos.write("validDays", NullWritable.get(), new Text(summary), "valid_days/part");

            cSummaryRows.increment(1);
            cSecurities.increment(1);
        }

        @Override
        protected void cleanup(Context context) throws IOException, InterruptedException {
            if (mos != null) mos.close();
        }
    }

    // ------------------------------------------------------------------ main
    private static void usage() {
        System.err.println("Usage: MarketAuditJob <trustedNormalInputDir> <newOutputDir> [tradingCalendarCsv] [numReducers=3]");
        System.err.println("  - Output dir must NOT exist; the job refuses to overwrite or delete an existing path.");
        System.err.println("  - Optional -Dstock.calendar.path=... also accepted (args[2] takes precedence when given).");
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 2) {
            usage();
            System.exit(2);
        }
        String input = args[0];
        String outStr = args[1];
        String calendar = (args.length >= 3 && !args[2].trim().isEmpty()) ? args[2].trim() : DEFAULT_CALENDAR;

        int reducers = 3;
        if (args.length >= 4 && !args[3].trim().isEmpty()) {
            try {
                reducers = Integer.parseInt(args[3].trim());
            } catch (NumberFormatException e) {
                System.err.println("ERROR: numReducers is not an integer: " + args[3]);
                System.exit(2);
            }
        }
        if (reducers < 1) {
            System.err.println("ERROR: numReducers must be >= 1, got " + reducers);
            System.exit(2);
        }

        Configuration conf = new Configuration();
        conf.set("stock.calendar.path", calendar);
        // 本作业在 Reducer 内直写 10k 级小文件：关闭推测执行，避免重复尝试并发写同名文件
        conf.setBoolean("mapreduce.map.speculative", false);
        conf.setBoolean("mapreduce.reduce.speculative", false);

        // 1) 输出目录必须为新目录：已存在直接非零退出，绝不删除旧目录
        Path out = new Path(outStr);
        FileSystem outFs = out.getFileSystem(conf);
        if (outFs.exists(out)) {
            System.err.println("ERROR: output path already exists, refusing to overwrite/delete: " + outStr);
            System.err.println("       choose a new output directory (e.g. /data/stock/audit_s2_<timestamp>).");
            System.exit(3);
        }

        // 2) 预检输入与交易日历，快速失败
        Path in = new Path(input);
        FileSystem inFs = in.getFileSystem(conf);
        if (!inFs.exists(in)) {
            System.err.println("ERROR: input path does not exist: " + input);
            System.exit(4);
        }
        try {
            loadPrevCalendar(conf);
        } catch (IOException e) {
            System.err.println("ERROR: invalid trading calendar (" + calendar + "): " + e.getMessage());
            System.exit(4);
        }

        Job job = Job.getInstance(conf, "MarketAuditJob S2 - trusted daily audit, per-code partitions & valid-day stats");
        job.setJarByClass(MarketAuditJob.class);
        job.setMapperClass(AuditMapper.class);
        job.setReducerClass(AuditReducer.class);
        job.setPartitionerClass(SecPartitioner.class);
        job.setGroupingComparatorClass(SecGroupingComparator.class);
        job.setMapOutputKeyClass(Text.class);
        job.setMapOutputValueClass(Text.class);
        job.setOutputKeyClass(NullWritable.class);
        job.setOutputValueClass(Text.class);
        job.setNumReduceTasks(reducers);

        FileInputFormat.addInputPath(job, in);
        FileOutputFormat.setOutputPath(job, out);

        // 合并异常分区与汇总分区通过 MultipleOutputs 输出到各自目录（part-r-*）；
        // 按代码文件（normal_by_code/、anomaly_by_code/）由 Reducer 用 FileSystem 流式写出，
        // 以获得干净的 <code>.csv 命名（一证券一文件）。
        MultipleOutputs.addNamedOutput(job, "anomalies", TextOutputFormat.class, NullWritable.class, Text.class);
        MultipleOutputs.addNamedOutput(job, "validDays", TextOutputFormat.class, NullWritable.class, Text.class);

        // 默认输出不写记录：用 LazyOutputFormat 避免在输出根目录生成空的 part-r-* 占位文件
        LazyOutputFormat.setOutputFormatClass(job, TextOutputFormat.class);

        System.out.println("MARKET_AUDIT_INPUT=" + input);
        System.out.println("MARKET_AUDIT_OUTPUT=" + outStr);
        System.out.println("MARKET_AUDIT_CALENDAR=" + calendar);
        System.out.println("MARKET_AUDIT_REDUCERS=" + reducers);
        long t0 = System.currentTimeMillis();
        boolean ok = job.waitForCompletion(true);
        long elapsedMs = System.currentTimeMillis() - t0;

        if (!ok) {
            System.err.println("MARKET_AUDIT_RESULT=FAILED");
            System.exit(1);
        }

        Counters counters = job.getCounters();
        String[] names = {
            "RAW_ROWS", "HEADER_SKIPPED", "EMPTY_LINES", "BAD_ROWS", "INPUT_ROWS",
            "VALID_DAYS", "SECURITIES", "RETURN_DAYS", "NO_BASE", "GAP", "DATE_NOT_IN_CALENDAR",
            "ANOMALIES", "UP_LIMIT", "DOWN_LIMIT", "SPECIAL_PENDING", "NORMAL_ROWS",
            "NORMAL_FILES", "ANOMALY_FILES", "SUMMARY_ROWS", "REDUCE_BAD_ROWS"
        };
        System.out.println("MARKET_AUDIT_RESULT=SUCCESS");
        System.out.println("MARKET_AUDIT_JOB_ID=" + job.getJobID().toString());
        System.out.println("MARKET_AUDIT_OUTPUT=" + outStr);
        System.out.println("MARKET_AUDIT_ELAPSED_MS=" + elapsedMs);
        for (int i = 0; i < names.length; i++) {
            Counter c = counters.findCounter(COUNTER_GROUP, names[i]);
            long v = (c == null) ? -1L : c.getValue();
            System.out.println("MARKET_AUDIT_COUNTER\t" + COUNTER_GROUP + "/" + names[i] + "=" + v);
        }
        System.exit(0);
    }
}

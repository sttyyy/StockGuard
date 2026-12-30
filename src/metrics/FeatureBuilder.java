import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.net.URI;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashMap;

import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.FileSystem;
import org.apache.hadoop.fs.Path;
import org.apache.hadoop.io.LongWritable;
import org.apache.hadoop.io.NullWritable;
import org.apache.hadoop.io.Text;
import org.apache.hadoop.io.WritableComparable;
import org.apache.hadoop.io.WritableComparator;
import org.apache.hadoop.mapreduce.Job;
import org.apache.hadoop.mapreduce.Mapper;
import org.apache.hadoop.mapreduce.Partitioner;
import org.apache.hadoop.mapreduce.Reducer;
import org.apache.hadoop.mapreduce.lib.input.FileInputFormat;
import org.apache.hadoop.mapreduce.lib.output.FileOutputFormat;
import org.apache.hadoop.mapreduce.lib.output.MultipleOutputs;
import org.apache.hadoop.mapreduce.lib.output.TextOutputFormat;

/**
 * Job2：按证券分区、日期升序二次排序，流式计算“有效交易日统计 + 20 日窗口时序特征”。
 *
 * 输入：/data/stock/trusted/normal/part-*（可信底稿：sec_code,trade_date,sec_name,industry,board,open,high,low,close,volume,amount,baseline）
 * 参数：-Dstock.calendar.path=/data/stock/meta/trading_calendar.csv
 * 输出（MultipleOutputs）：
 *   features/  可评分证券日 6 维特征：sec_code,trade_date,board,r,amplitude,vol_ratio,amount_ratio,hist_std,abs_z,close,volume,amount
 *   skip/     待核/跳过明细：sec_code,trade_date,reason
 *   secstats/  每证券有效交易日统计：sec_code,sec_name,board,valid_days,scoreable_days,skip_*,first_date,last_date,mean_ret,std_ret,max_abs_ret
 *
 * 口径（V2.0 5.6）：
 *   - 基准：前收盘=上一交易日的收盘价（要求上一有效观测恰为上一交易日，否则 GAP 待核；首日 NO_BASE）。
 *   - 涨跌幅 r = close / pre_close - 1；|r| > 板块涨跌停幅度 + 0.5%（主板10%、双创20%）→ SPECIAL_PENDING 待核。
 *   - 窗口：最近 20 个“可比有效收益观测”（r 已知且未待核），先算当日特征、再把当日加入窗口。
 *   - 六维特征：r、amplitude=(high-low)/pre_close、vol_ratio=volume/median(window.volume)、
 *     amount_ratio=amount/median(window.amount)、hist_std=窗口 r 的样本标准差、abs_z=|(r-mean)/std|。
 *   - 前史不足 20 个可比收益观测 → SHORT_HISTORY；窗口标准差≈0 → ZERO_STD；辅源缺成交额 → NO_AMOUNT。
 */
public class FeatureBuilder {

    private static final int WINDOW = 20;

    // ------------------------------------------------------------------ Mapper
    public static class FMapper extends Mapper<LongWritable, Text, Text, Text> {
        private final Text outKey = new Text();
        private final Text outVal = new Text();

        @Override
        public void map(LongWritable key, Text value, Context context) throws IOException, InterruptedException {
            String line = value.toString();
            if (line.isEmpty() || line.startsWith("sec_code,")) return;
            String[] f = line.split(",", -1);
            if (f.length < 12) return;
            outKey.set(f[0] + "\t" + f[1]);
            outVal.set(line);
            context.write(outKey, outVal);
        }
    }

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
        protected SecGroupingComparator() { super(Text.class, true); }

        @Override
        public int compare(WritableComparable a, WritableComparable b) {
            String sa = a.toString(), sb = b.toString();
            int ia = sa.indexOf('\t'), ib = sb.indexOf('\t');
            return (ia > 0 ? sa.substring(0, ia) : sa).compareTo(ib > 0 ? sb.substring(0, ib) : sb);
        }
    }

    // ------------------------------------------------------------------ Reducer
    public static class FReducer extends Reducer<Text, Text, NullWritable, Text> {
        private MultipleOutputs<NullWritable, Text> mos;
        private HashMap<String, String> prevCal = new HashMap<String, String>(); // date -> previous trading date

        @Override
        protected void setup(Context context) throws IOException {
            mos = new MultipleOutputs<NullWritable, Text>(context);
            Configuration conf = context.getConfiguration();
            String p = conf.get("stock.calendar.path", "");
            if (p.isEmpty()) throw new IOException("stock.calendar.path is not set");
            FileSystem fs = FileSystem.get(conf);
            BufferedReader br = new BufferedReader(new InputStreamReader(fs.open(new Path(p)), "UTF-8"));
            String line;
            String last = null;
            while ((line = br.readLine()) != null) {
                line = line.trim();
                if (line.isEmpty() || line.startsWith("trade_date")) continue;
                String date = line.split(",")[0];
                if (last != null) prevCal.put(date, last);
                last = date;
            }
            br.close();
        }

        private void emit(String named, String base, String line) throws IOException, InterruptedException {
            mos.write(named, NullWritable.get(), new Text(line), base);
        }

        private static double median(double[] a) {
            double[] t = a.clone();
            Arrays.sort(t);
            int n = t.length;
            return (n % 2 == 1) ? t[n / 2] : (t[n / 2 - 1] + t[n / 2]) / 2.0;
        }

        private static double fmt(double v) { return Double.parseDouble(String.format("%.6f", v)); }

        @Override
        public void reduce(Text key, Iterable<Text> values, Context context) throws IOException, InterruptedException {
            String code = key.toString().split("\t")[0];
            String secName = "", board = "";
            // 窗口：每个元素 {r, volume, amount}
            ArrayList<double[]> win = new ArrayList<double[]>();
            String prevValidDate = null;
            double prevClose = Double.NaN;

            long validDays = 0, scoreable = 0;
            long skipNoBase = 0, skipGap = 0, skipExRights = 0, skipShort = 0, skipNoAmount = 0, skipZeroStd = 0;
            String firstDate = null, lastDate = null;
            double sumR = 0, sumR2 = 0, maxAbsR = 0;

            for (Text val : values) {
                String[] f = val.toString().split(",", -1);
                if (f.length < 12) continue;
                String date = f[1];
                if (firstDate == null) firstDate = date;
                lastDate = date;
                if (secName.isEmpty()) secName = f[2];
                if (board.isEmpty()) board = f[4];
                double o = Double.parseDouble(f[5]);
                double h = Double.parseDouble(f[6]);
                double l = Double.parseDouble(f[7]);
                double c = Double.parseDouble(f[8]);
                double v = Double.parseDouble(f[9]);
                double amt = f[10].isEmpty() ? Double.NaN : Double.parseDouble(f[10]);
                validDays++;

                Double r = null;
                String reason = null;
                if (prevValidDate == null) {
                    reason = "NO_BASE";
                } else if (!prevValidDate.equals(prevCal.get(date))) {
                    reason = "GAP";
                } else {
                    r = c / prevClose - 1.0;
                    // Record the raw threshold before applying comparability gates.
                    if (Math.abs(c-prevClose)>0.11*prevClose+1e-9) {
                        emit("rawalert","rawalert/part",code+","+date+","+r);
                        context.getCounter("FEATURE","RAW11").increment(1);
                    }
                    double limit = ("SH_STAR".equals(board) || "SZ_CHINEXT".equals(board)) ? 0.20 : 0.10;
                    if (Math.abs(r) > limit + 0.005) reason = "SPECIAL_PENDING";
                }
                if (reason == null && Double.isNaN(amt)) reason = "NO_AMOUNT";
                if (reason == null && win.size() < WINDOW) reason = "SHORT_HISTORY";

                double mean = 0, std = 0;
                if (reason == null) {
                    double[] rets = new double[WINDOW];
                    double[] vols = new double[WINDOW];
                    double[] amts = new double[WINDOW];
                    for (int i = 0; i < WINDOW; i++) {
                        double[] w = win.get(i);
                        rets[i] = w[0]; vols[i] = w[1]; amts[i] = w[2];
                        mean += rets[i];
                    }
                    mean /= WINDOW;
                    double ss = 0;
                    for (int i = 0; i < WINDOW; i++) ss += (rets[i] - mean) * (rets[i] - mean);
                    std = Math.sqrt(ss / (WINDOW - 1));
                    if (std <= 1e-12) {
                        reason = "ZERO_STD";
                    } else {
                        double volMed = median(vols);
                        double amtMed = median(amts);
                        if (volMed <= 0 || amtMed <= 0) {
                            reason = "ZERO_BASE";
                        } else {
                            double amplitude = (h - l) / prevClose;    // 振幅 = (最高-最低)/前收盘
                            double volRatio = v / volMed;
                            double amtRatio = amt / amtMed;
                            double z = (r - mean) / std;
                            double absZ = Math.abs(z);
                            // 末列附 signed z（供扰动实验由 r、z、hist_std 反推 mean 后重算 z'）；模型特征仍用 abs_z
                            String out = code + "," + date + "," + board + "," + fmt(r) + "," + fmt(amplitude) + ","
                                    + fmt(volRatio) + "," + fmt(amtRatio) + "," + fmt(std) + "," + fmt(absZ) + ","
                                    + fmt(c) + "," + (long) v + "," + String.format("%.2f", amt) + "," + fmt(z);
                            emit("features", "features/part", out);
                            scoreable++;
                            sumR += r; sumR2 += r * r;
                            if (Math.abs(r) > maxAbsR) maxAbsR = Math.abs(r);
                            double[] nw = {r, v, amt};
                            win.add(nw);
                            if (win.size() > WINDOW) win.remove(0);
                            prevValidDate = date; prevClose = c;
                            context.getCounter("FEATURE", "SCOREABLE").increment(1);
                            continue;
                        }
                    }
                }
                // 未评分：计数 + 明细 + 必要时入窗
                if ("NO_BASE".equals(reason)) skipNoBase++;
                else if ("GAP".equals(reason)) skipGap++;
                else if ("SPECIAL_PENDING".equals(reason)) skipExRights++;
                else if ("SHORT_HISTORY".equals(reason)) skipShort++;
                else if ("NO_AMOUNT".equals(reason)) skipNoAmount++;
                else if ("ZERO_STD".equals(reason) || "ZERO_BASE".equals(reason)) skipZeroStd++;
                context.getCounter("FEATURE", "SKIP_" + reason).increment(1);
                emit("skip", "skip/part", code + "," + date + "," + reason);
                // 只有“可比收益已知”的观测才入窗（SHORT_HISTORY 日 r 已知，入窗）
                if (r != null && !"SPECIAL_PENDING".equals(reason) && !"NO_AMOUNT".equals(reason)) {
                    double[] nw = {r, v, amt};
                    win.add(nw);
                    if (win.size() > WINDOW) win.remove(0);
                }
                prevValidDate = date; prevClose = c;
            }
            String stats = code + "," + secName + "," + board + "," + validDays + "," + scoreable + ","
                    + skipNoBase + "," + skipGap + "," + skipExRights + "," + skipShort + "," + skipNoAmount + "," + skipZeroStd + ","
                    + (firstDate == null ? "" : firstDate) + "," + (lastDate == null ? "" : lastDate) + ","
                    + (scoreable > 0 ? fmt(sumR / scoreable) : "") + ","
                    + (scoreable > 1 ? fmt(Math.sqrt(Math.max(0.0, (sumR2 - sumR * sumR / scoreable) / (scoreable - 1)))) : "") + ","
                    + (scoreable > 0 ? fmt(maxAbsR) : "");
            emit("secstats", "secstats/part", stats);
            context.getCounter("FEATURE", "SECURITIES").increment(1);
        }

        @Override
        protected void cleanup(Context context) throws IOException, InterruptedException {
            mos.close();
        }
    }

    // ------------------------------------------------------------------ main
    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("Usage: FeatureBuilder <normalInputDir> <outputDir> <numReducers>");
            System.exit(2);
        }
        Configuration conf = new Configuration();
        conf.set("stock.calendar.path", "/data/stock/meta/trading_calendar.csv");
        Job job = Job.getInstance(conf, "FeatureBuilder Job2 - valid-day stats & 20d window features");
        job.setJarByClass(FeatureBuilder.class);
        job.setMapperClass(FMapper.class);
        job.setReducerClass(FReducer.class);
        job.setPartitionerClass(SecPartitioner.class);
        job.setGroupingComparatorClass(SecGroupingComparator.class);
        job.setMapOutputKeyClass(Text.class);
        job.setMapOutputValueClass(Text.class);
        job.setOutputKeyClass(NullWritable.class);
        job.setOutputValueClass(Text.class);
        job.setNumReduceTasks(Integer.parseInt(args[2]));
        FileInputFormat.addInputPath(job, new Path(args[0]));
        Path out = new Path(args[1]);
        FileSystem fs = out.getFileSystem(conf);
        if (fs.exists(out)) throw new IOException("Use a new batch path");
        FileOutputFormat.setOutputPath(job, out);
        MultipleOutputs.addNamedOutput(job, "rawalert", TextOutputFormat.class, NullWritable.class, Text.class);
        MultipleOutputs.addNamedOutput(job, "features", TextOutputFormat.class, NullWritable.class, Text.class);
        MultipleOutputs.addNamedOutput(job, "skip", TextOutputFormat.class, NullWritable.class, Text.class);
        MultipleOutputs.addNamedOutput(job, "secstats", TextOutputFormat.class, NullWritable.class, Text.class);
        System.exit(job.waitForCompletion(true) ? 0 : 1);
    }
}


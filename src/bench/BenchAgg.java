import java.io.IOException;

import org.apache.hadoop.conf.Configuration;
import org.apache.hadoop.fs.FileSystem;
import org.apache.hadoop.fs.Path;
import org.apache.hadoop.io.LongWritable;
import org.apache.hadoop.io.Text;
import org.apache.hadoop.mapreduce.Job;
import org.apache.hadoop.mapreduce.Mapper;
import org.apache.hadoop.mapreduce.Reducer;
import org.apache.hadoop.mapreduce.lib.input.FileInputFormat;
import org.apache.hadoop.mapreduce.lib.output.FileOutputFormat;

/**
 * 性能基准作业 BenchAgg（P1–P4 共用）：与主清洗流程同规则的字段校验 + 按证券聚合。
 *
 * Map：解析 17 列标准 schema；字段/代码日期/正价格/OHLC 合法性/成交量/停牌 校验（与 TrustBuilder 相同规则）；
 *      合法行输出 (sec_code, "1\tamount\tvolume")。
 * Combiner/Reducer：按证券累加 有效行数、成交额、成交量（按 sec_code 哈希分区）。
 * 输出：sec_code,valid_rows,total_amount,total_volume
 *
 * 用途：作为 P1 规模对照、P2 Reducer 并行度、P3 输入布局、P4 Map 输出压缩的同一基准作业；
 *      与单机 Python 基线（single_bench.py）执行同样的校验与聚合规则。
 */
public class BenchAgg {

    public static class BM extends Mapper<LongWritable, Text, Text, Text> {
        private final Text outKey = new Text();
        private final Text outVal = new Text();

        @Override
        public void map(LongWritable key, Text value, Context context) throws IOException, InterruptedException {
            String line = value.toString();
            if (line.isEmpty() || line.startsWith("source,")) return;
            String[] f = line.split(",", -1);
            if (f.length != 17) { context.getCounter("BENCH", "BAD_FIELD").increment(1); return; }
            String src = f[0].trim(), date = f[1].trim(), code = f[2].trim();
            if (!("SRC_HF".equals(src) || "SRC_SINA".equals(src)) || !code.matches("\\d{6}")
                    || !date.matches("\\d{4}-\\d{2}-\\d{2}")) {
                context.getCounter("BENCH", "BAD_FIELD").increment(1); return;
            }
            double o, h, l, c, amt = 0.0;
            long vol;
            int ts;
            try {
                o = Double.parseDouble(f[6]); h = Double.parseDouble(f[7]);
                l = Double.parseDouble(f[8]); c = Double.parseDouble(f[9]);
                vol = Long.parseLong(f[12].trim());
                if (!f[13].trim().isEmpty()) amt = Double.parseDouble(f[13].trim());
                String tsStr = f[14].trim();
                ts = tsStr.isEmpty() ? (vol > 0 ? 1 : 0) : Integer.parseInt(tsStr);
            } catch (NumberFormatException e) {
                context.getCounter("BENCH", "BAD_FIELD").increment(1); return;
            }
            if (o <= 0 || h <= 0 || l <= 0 || c <= 0) { context.getCounter("BENCH", "BAD_PRICE").increment(1); return; }
            if (h < l || h < Math.max(o, c) || l > Math.min(o, c)) { context.getCounter("BENCH", "BAD_OHLC").increment(1); return; }
            if (vol < 0) { context.getCounter("BENCH", "BAD_VOLUME").increment(1); return; }
            if (ts == 0) { context.getCounter("BENCH", "SUSPENDED").increment(1); return; }
            outKey.set(code);
            outVal.set("1\t" + amt + "\t" + vol);
            context.write(outKey, outVal);
            context.getCounter("BENCH", "VALID_ROWS").increment(1);
        }
    }

    public static class BR extends Reducer<Text, Text, Text, Text> {
        private final Text outVal = new Text();

        @Override
        public void reduce(Text key, Iterable<Text> values, Context context) throws IOException, InterruptedException {
            long cnt = 0;
            double amt = 0.0;
            long vol = 0;
            for (Text v : values) {
                String[] p = v.toString().split("\t");
                cnt += Long.parseLong(p[0]);
                amt += Double.parseDouble(p[1]);
                vol += Long.parseLong(p[2]);
            }
            outVal.set(cnt + "\t" + String.format("%.2f", amt) + "\t" + vol);
            context.write(key, outVal);
        }
    }

    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("Usage: BenchAgg <inputPaths> <outputDir> <numReducers>");
            System.exit(2);
        }
        Configuration conf = new Configuration();
        // 允许在末尾追加 key=value 形式的作业配置（如 mapreduce.map.output.compress=true），用于 P4 压缩对照
        for (int i = 3; i < args.length; i++) {
            int eq = args[i].indexOf('=');
            if (eq > 0) conf.set(args[i].substring(0, eq), args[i].substring(eq + 1));
        }
        Job job = Job.getInstance(conf, "BenchAgg - validation & per-security aggregation benchmark");
        job.setJarByClass(BenchAgg.class);
        job.setMapperClass(BM.class);
        job.setCombinerClass(BR.class);
        job.setReducerClass(BR.class);
        job.setMapOutputKeyClass(Text.class);
        job.setMapOutputValueClass(Text.class);
        job.setOutputKeyClass(Text.class);
        job.setOutputValueClass(Text.class);
        job.setNumReduceTasks(Integer.parseInt(args[2]));
        FileInputFormat.addInputPaths(job, args[0]);
        Path out = new Path(args[1]);
        FileSystem fs = out.getFileSystem(conf);
        if (fs.exists(out)) fs.delete(out, true);
        FileOutputFormat.setOutputPath(job, out);
        System.exit(job.waitForCompletion(true) ? 0 : 1);
    }
}

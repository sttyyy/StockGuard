import java.io.IOException;
import java.util.ArrayList;
import java.util.List;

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
import org.apache.hadoop.mapreduce.lib.input.CombineTextInputFormat;
import org.apache.hadoop.mapreduce.lib.input.FileInputFormat;
import org.apache.hadoop.mapreduce.lib.input.FileSplit;
import org.apache.hadoop.mapreduce.lib.output.FileOutputFormat;
import org.apache.hadoop.mapreduce.lib.output.MultipleOutputs;
import org.apache.hadoop.mapreduce.lib.output.TextOutputFormat;

/**
 * Job1：多源行情数据治理 —— 跨文件全局去重 + 双源裁决 + 异常分流。
 *
 * 输入：/data/stock/raw/src=SRC_HF 与 src=SRC_SINA 下的 CSV 分片（17 列标准 schema）。
 * 输出（MultipleOutputs）：
 *   normal/    可信底稿（每证券日一行）：sec_code,trade_date,sec_name,industry,board,open,high,low,close,volume,amount,baseline
 *              baseline = DUAL_OK | SINGLE_HF | SINGLE_SINA
 *   abnormal/  质量不合格/停牌：sec_code,trade_date,source,reason,detail,line_no
 *   duplicate/ 同源重复：sec_code,trade_date,source,kept_line_no,dup_line_no
 *   conflict/  未决冲突：sec_code,trade_date,conflict_type,detail
 *
 * 二次排序：key = sec_code \t trade_date \t source \t line_no(zero padded)
 *   Partitioner 按 sec_code 哈希；GroupingComparator 仅按 sec_code 分组；Reducer 内按日期流式处理，
 *   不缓存整只股票。
 *
 * 规则（V2.0 5.5 / 5.2）：
 *   - 字段校验：字段数/日期/代码/数值格式 → BAD_FIELD
 *   - 价格合法性：任一价格<=0 → BAD_PRICE；high<low 或 high<max(open,close) 或 low>min(open,close) → BAD_OHLC
 *   - 停牌：tradestatus=0 → SUSPENDED（不计入有效日，单列）
 *   - 同源重复：同值留一份，其余进 duplicate；异值 → SAME_SOURCE_CONFLICT（当日未决，不计有效日）
 *   - 双源裁决：任一 OHLC 相对差 > 0.1% 或成交量相对差 > 0.5% → SRC_DIFF（未决，不计有效日）
 *   - 只有主源(HF)合格 → SINGLE_HF；只有辅源(SINA)合格 → SINGLE_SINA；两源一致 → DUAL_OK
 */
public class TrustBuilder {

    private static final double PRICE_DIFF_TH = 0.001;   // 0.1%
    private static final double VOL_DIFF_TH = 0.005;     // 0.5%

    static boolean isBadOhlc(double o, double h, double l, double c) {
        return h < l || h < Math.max(o, c) || l > Math.min(o, c);
    }

    // ------------------------------------------------------------------ Mapper
    public static class TrustMapper extends Mapper<LongWritable, Text, Text, Text> {
        private final Text outKey = new Text();
        private final Text outVal = new Text();
        @SuppressWarnings("rawtypes")
        private MultipleOutputs mos;
        private String fileName = "";

        @Override
        @SuppressWarnings({"unchecked", "rawtypes"})
        protected void setup(Context context) {
            // Mapper 的 context 输出类型是 (Text, Text)，而分流写出用 (NullWritable, Text)：
            // 使用原始类型绕过泛型约束（Hadoop 2.6 MultipleOutputs 的常见用法）。
            mos = new MultipleOutputs(context);
            fileName = ((FileSplit) context.getInputSplit()).getPath().getName();
        }

        private void abn(Context ctx, String code, String date, String src, String reason, String detail, long lineNo) {
            ctx.getCounter("TRUST", "ABNORMAL_" + reason).increment(1);
            try {
                mos.write("abnormal", NullWritable.get(),
                        new Text(code + "," + date + "," + src + "," + reason + "," + detail + "," + lineNo),
                        "abnormal/part");
            } catch (IOException | InterruptedException e) {
                throw new RuntimeException(e);
            }
        }

        @Override
        public void map(LongWritable key, Text value, Context context) throws IOException, InterruptedException {
            String line = value.toString();
            if (line.isEmpty() || line.startsWith("source,")) return;
            context.getCounter("TRUST", "INPUT_LINES").increment(1);
            long lineNo = key.get();
            String[] f = line.split(",", -1);
            if (f.length != 17) {
                String code = f.length > 2 ? f[2] : "";
                String date = f.length > 1 ? f[1] : "";
                abn(context, code, date, "", "BAD_FIELD", "field_count=" + f.length, lineNo);
                return;
            }
            String src = f[0].trim(), date = f[1].trim(), code = f[2].trim();
            if (!("SRC_HF".equals(src) || "SRC_SINA".equals(src))) {
                abn(context, code, date, src, "BAD_FIELD", "unknown_source", lineNo); return;
            }
            if (!code.matches("\\d{6}") || !date.matches("\\d{4}-\\d{2}-\\d{2}")) {
                abn(context, code, date, src, "BAD_FIELD", "bad_code_or_date", lineNo); return;
            }
            double o, h, l, c;
            long vol;
            double amount = Double.NaN;
            int ts;
            try {
                o = Double.parseDouble(f[6]); h = Double.parseDouble(f[7]);
                l = Double.parseDouble(f[8]); c = Double.parseDouble(f[9]);
                vol = Long.parseLong(f[12].trim());
                if (!f[13].trim().isEmpty()) amount = Double.parseDouble(f[13].trim());
                String tsStr = f[14].trim();
                ts = tsStr.isEmpty() ? (vol > 0 ? 1 : 0) : Integer.parseInt(tsStr);
            } catch (NumberFormatException e) {
                abn(context, code, date, src, "BAD_FIELD", "number_format", lineNo); return;
            }
            if (Double.isNaN(o) || Double.isNaN(h) || Double.isNaN(l) || Double.isNaN(c)) {
                abn(context, code, date, src, "BAD_FIELD", "missing_price", lineNo); return;
            }
            if (o <= 0 || h <= 0 || l <= 0 || c <= 0) {
                abn(context, code, date, src, "BAD_PRICE", "o=" + o + ",h=" + h + ",l=" + l + ",c=" + c, lineNo); return;
            }
            if (isBadOhlc(o, h, l, c)) {
                abn(context, code, date, src, "BAD_OHLC", "o=" + o + ",h=" + h + ",l=" + l + ",c=" + c, lineNo); return;
            }
            if (vol < 0) {
                abn(context, code, date, src, "BAD_VOLUME", "vol=" + vol, lineNo); return;
            }
            if ("SRC_HF".equals(src) && (Double.isNaN(amount) || amount < 0)) {
                abn(context, code, date, src, "BAD_FIELD", "missing_amount", lineNo); return;
            }
            if (ts == 0) {
                abn(context, code, date, src, "SUSPENDED", "tradestatus=0,vol=" + vol, lineNo); return;
            }
            // key: sec_code \t date \t source \t line_no;  value: all fields tab-joined
            outKey.set(code + "\t" + date + "\t" + src + "\t" + String.format("%012d", lineNo));
            StringBuilder sb = new StringBuilder();
            sb.append(src).append('\t').append(date).append('\t').append(code).append('\t')
              .append(f[3]).append('\t').append(f[4]).append('\t').append(f[5]).append('\t')
              .append(f[6]).append('\t').append(f[7]).append('\t').append(f[8]).append('\t').append(f[9]).append('\t')
              .append(f[12]).append('\t').append(f[13]).append('\t').append(f[14]).append('\t')
              .append(f[15]).append('\t').append(fileName).append('\t').append(lineNo);
            outVal.set(sb.toString());
            context.write(outKey, outVal);
            context.getCounter("TRUST", "MAP_VALID").increment(1);
        }

        @Override
        protected void cleanup(Context context) throws IOException, InterruptedException {
            mos.close();
        }
    }

    // ------------------------------------------------------------------ Partitioner & Grouping
    public static class SecCodePartitioner extends Partitioner<Text, Text> {
        @Override
        public int getPartition(Text key, Text value, int numPartitions) {
            String s = key.toString();
            int tab = s.indexOf('\t');
            String code = tab > 0 ? s.substring(0, tab) : s;
            return (code.hashCode() & Integer.MAX_VALUE) % numPartitions;
        }
    }

    public static class SecCodeGroupingComparator extends WritableComparator {
        protected SecCodeGroupingComparator() { super(Text.class, true); }

        @Override
        public int compare(WritableComparable a, WritableComparable b) {
            String sa = a.toString(), sb = b.toString();
            int ia = sa.indexOf('\t'), ib = sb.indexOf('\t');
            String ca = ia > 0 ? sa.substring(0, ia) : sa;
            String cb = ib > 0 ? sb.substring(0, ib) : sb;
            return ca.compareTo(cb);
        }
    }

    // ------------------------------------------------------------------ Reducer
    public static class TrustReducer extends Reducer<Text, Text, NullWritable, Text> {
        private MultipleOutputs<NullWritable, Text> mos;

        @Override
        protected void setup(Context context) {
            mos = new MultipleOutputs<NullWritable, Text>(context);
        }

        private static class Rec {
            String src, date, code, name, industry, board;
            String o, h, l, c, vol, amount, ts, batch, file, lineNo;
            double od, hd, ld, cd, vold;
            boolean valid;
        }

        private Rec parse(String v) {
            String[] p = v.split("\t", -1);
            Rec r = new Rec();
            r.src = p[0]; r.date = p[1]; r.code = p[2]; r.name = p[3]; r.industry = p[4]; r.board = p[5];
            r.o = p[6]; r.h = p[7]; r.l = p[8]; r.c = p[9]; r.vol = p[10]; r.amount = p[11];
            r.ts = p[12]; r.batch = p[13]; r.file = p[14]; r.lineNo = p[15];
            try {
                r.od = Double.parseDouble(r.o); r.hd = Double.parseDouble(r.h);
                r.ld = Double.parseDouble(r.l); r.cd = Double.parseDouble(r.c);
                r.vold = Double.parseDouble(r.vol);
                r.valid = true;
            } catch (NumberFormatException e) {
                r.valid = false;
            }
            return r;
        }

        private void write(String named, String path, String line, Context ctx) throws IOException, InterruptedException {
            mos.write(named, NullWritable.get(), new Text(line), path);
        }

        /** 处理同源多条：返回保留记录（若同值重复）；若有异值冲突返回 null 并已写 conflict。 */
        private Rec sameSource(List<Rec> list, String source, Context ctx, String code, String date) throws IOException, InterruptedException {
            if (list.isEmpty()) return null;
            Rec keep = list.get(0);
            if (list.size() == 1) return keep;
            boolean identical = true;
            for (int i = 1; i < list.size(); i++) {
                Rec r = list.get(i);
                if (Math.abs(r.od - keep.od) > 1e-9 || Math.abs(r.hd - keep.hd) > 1e-9
                        || Math.abs(r.ld - keep.ld) > 1e-9 || Math.abs(r.cd - keep.cd) > 1e-9
                        || Math.abs(r.vold - keep.vold) > 1e-6) {
                    identical = false; break;
                }
                if ("SRC_HF".equals(source)) {
                    double a1 = keep.amount.isEmpty() ? Double.NaN : Double.parseDouble(keep.amount);
                    double a2 = r.amount.isEmpty() ? Double.NaN : Double.parseDouble(r.amount);
                    if (!(Double.isNaN(a1) && Double.isNaN(a2)) && Math.abs(a1 - a2) > 1e-6) { identical = false; break; }
                }
            }
            if (identical) {
                for (int i = 1; i < list.size(); i++) {
                    write("duplicate", "duplicate/part",
                            code + "," + date + "," + source + "," + keep.lineNo + "," + list.get(i).lineNo, ctx);
                    ctx.getCounter("TRUST", "DUPLICATE_ROWS").increment(1);
                }
                ctx.getCounter("TRUST", "SAME_SOURCE_DUP_GROUPS").increment(1);
                return keep;
            } else {
                write("conflict", "conflict/part",
                        code + "," + date + ",SAME_SOURCE_CONFLICT,source=" + source + ",rows=" + list.size()
                                + ",lines=" + collectLines(list), ctx);
                ctx.getCounter("TRUST", "CONFLICT_SAME_SOURCE").increment(1);
                return null;
            }
        }

        private static String collectLines(List<Rec> list) {
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < list.size(); i++) {
                if (i > 0) sb.append('|');
                sb.append(list.get(i).lineNo);
            }
            return sb.toString();
        }

        private void processDay(String code, String date, List<Rec> hf, List<Rec> sina, Context ctx)
                throws IOException, InterruptedException {
            Rec hfKeep = sameSource(hf, "SRC_HF", ctx, code, date);
            Rec sinaKeep = sameSource(sina, "SRC_SINA", ctx, code, date);
            boolean hfConflict = (hf.size() > 1 && hfKeep == null);
            boolean sinaConflict = (sina.size() > 1 && sinaKeep == null);
            if (hfConflict || sinaConflict) return;   // 未决冲突 → 不计有效日

            Rec chosen; String baseline;
            if (hfKeep != null && sinaKeep != null) {
                StringBuilder diff = new StringBuilder();
                double[] h = {hfKeep.od, hfKeep.hd, hfKeep.ld, hfKeep.cd};
                double[] s = {sinaKeep.od, sinaKeep.hd, sinaKeep.ld, sinaKeep.cd};
                String[] names = {"open", "high", "low", "close"};
                boolean bad = false;
                for (int i = 0; i < 4; i++) {
                    double rel = Math.abs(h[i] - s[i]) / h[i];
                    if (rel > PRICE_DIFF_TH) {
                        bad = true;
                        diff.append(names[i]).append(" hf=").append(h[i]).append(" sina=").append(s[i])
                            .append(" rel=").append(String.format("%.5f", rel)).append(";");
                    }
                }
                double vrel = Math.abs(hfKeep.vold - sinaKeep.vold) / hfKeep.vold;
                if (vrel > VOL_DIFF_TH) {
                    bad = true;
                    diff.append("vol hf=").append(hfKeep.vol).append(" sina=").append(sinaKeep.vol)
                        .append(" rel=").append(String.format("%.5f", vrel)).append(";");
                }
                if (bad) {
                    write("conflict", "conflict/part", code + "," + date + ",SRC_DIFF," + diff.toString(), ctx);
                    ctx.getCounter("TRUST", "CONFLICT_SRC_DIFF").increment(1);
                    return;
                }
                chosen = hfKeep; baseline = "DUAL_OK";
                ctx.getCounter("TRUST", "NORMAL_DUAL").increment(1);
            } else if (hfKeep != null) {
                chosen = hfKeep; baseline = "SINGLE_HF";
                ctx.getCounter("TRUST", "NORMAL_SINGLE_HF").increment(1);
            } else if (sinaKeep != null) {
                chosen = sinaKeep; baseline = "SINGLE_SINA";
                ctx.getCounter("TRUST", "NORMAL_SINGLE_SINA").increment(1);
            } else {
                return;
            }
            String out = code + "," + date + "," + chosen.name + "," + chosen.industry + "," + chosen.board + ","
                    + chosen.o + "," + chosen.h + "," + chosen.l + "," + chosen.c + "," + chosen.vol + ","
                    + chosen.amount + "," + baseline;
            write("normal", "normal/part", out, ctx);
            ctx.getCounter("TRUST", "NORMAL_ROWS").increment(1);
        }

        @Override
        public void reduce(Text key, Iterable<Text> values, Context context) throws IOException, InterruptedException {
            List<Rec> hf = new ArrayList<Rec>();
            List<Rec> sina = new ArrayList<Rec>();
            String curDate = null;
            String code = "";
            for (Text tx : values) {
                Rec r = parse(tx.toString());
                if (!r.valid) continue;
                if (curDate == null) { curDate = r.date; code = r.code; }
                if (!curDate.equals(r.date)) {
                    processDay(code, curDate, hf, sina, context);
                    hf = new ArrayList<Rec>(); sina = new ArrayList<Rec>();
                    curDate = r.date; code = r.code;
                }
                if ("SRC_HF".equals(r.src)) hf.add(r); else sina.add(r);
            }
            if (curDate != null) processDay(code, curDate, hf, sina, context);
        }

        @Override
        protected void cleanup(Context context) throws IOException, InterruptedException {
            mos.close();
        }
    }

    // ------------------------------------------------------------------ main
    public static void main(String[] args) throws Exception {
        if (args.length < 3) {
            System.err.println("Usage: TrustBuilder <inputPathsCommaSeparated> <outputDir> <numReducers>");
            System.exit(2);
        }
        Configuration conf = new Configuration();
        conf.set("mapreduce.job.reduces", args[2]);
        Job job = Job.getInstance(conf, "TrustBuilder Job1 - quality & dual-source arbitration");
        job.setJarByClass(TrustBuilder.class);
        job.setMapperClass(TrustMapper.class);
        job.setReducerClass(TrustReducer.class);
        job.setPartitionerClass(SecCodePartitioner.class);
        job.setGroupingComparatorClass(SecCodeGroupingComparator.class);
        job.setMapOutputKeyClass(Text.class);
        job.setMapOutputValueClass(Text.class);
        job.setOutputKeyClass(NullWritable.class);
        job.setOutputValueClass(Text.class);
        job.setNumReduceTasks(Integer.parseInt(args[2]));

        FileInputFormat.addInputPaths(job, args[0]);
        // 可选：合并小分片输入（CombineTextInputFormat，128MB 分片）——用于减少 Map 启动开销（P3 对照用）
        if (args.length > 3 && "combine".equals(args[3])) {
            job.setInputFormatClass(CombineTextInputFormat.class);
            CombineTextInputFormat.setMaxInputSplitSize(job, 134217728L);
            CombineTextInputFormat.setMinInputSplitSize(job, 67108864L);
        }
        Path out = new Path(args[1]);
        FileSystem fs = out.getFileSystem(conf);
        if (fs.exists(out)) fs.delete(out, true);
        FileOutputFormat.setOutputPath(job, out);

        MultipleOutputs.addNamedOutput(job, "normal", TextOutputFormat.class, NullWritable.class, Text.class);
        MultipleOutputs.addNamedOutput(job, "abnormal", TextOutputFormat.class, NullWritable.class, Text.class);
        MultipleOutputs.addNamedOutput(job, "duplicate", TextOutputFormat.class, NullWritable.class, Text.class);
        MultipleOutputs.addNamedOutput(job, "conflict", TextOutputFormat.class, NullWritable.class, Text.class);

        boolean ok = job.waitForCompletion(true);
        System.exit(ok ? 0 : 1);
    }
}

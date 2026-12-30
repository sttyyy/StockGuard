import org.apache.flink.streaming.api.environment.StreamExecutionEnvironment;
import org.apache.flink.streaming.api.functions.source.RichParallelSourceFunction;
import org.apache.flink.streaming.api.functions.sink.RichSinkFunction;
import org.apache.flink.streaming.api.functions.KeyedProcessFunction;
import org.apache.flink.streaming.api.watermark.Watermark;
import org.apache.flink.streaming.api.checkpoint.CheckpointedFunction;
import org.apache.flink.runtime.state.*;
import org.apache.flink.api.common.state.*;
import org.apache.flink.util.Collector;
import org.apache.kafka.clients.consumer.*;
import org.apache.kafka.clients.producer.*;
import org.apache.kafka.common.TopicPartition;
import java.time.Duration;
import java.util.*;
public class Stream {
 static final String BROKER="127.0.0.1:19092";
 static class Input extends RichParallelSourceFunction<String> implements CheckpointedFunction{
  volatile boolean live=true;long next=0; transient ListState<Long> offsets;
  public void initializeState(FunctionInitializationContext c)throws Exception{
   offsets=c.getOperatorStateStore().getListState(new ListStateDescriptor<>("offset",Long.class));
   for(long i:offsets.get())next=i;
  }
  public void snapshotState(FunctionSnapshotContext c)throws Exception{offsets.update(Collections.singletonList(next));}
  public void cancel(){live=false;}
  public void run(SourceContext<String> ctx){
   var opt=new Properties();opt.put("bootstrap.servers",BROKER);opt.put("enable.auto.commit","false");opt.put("auto.offset.reset","earliest");
   try(var k=new KafkaConsumer<String,String>(opt,new org.apache.kafka.common.serialization.StringDeserializer(),new org.apache.kafka.common.serialization.StringDeserializer())){
    var tp=new TopicPartition("stock.raw",0);k.assign(List.of(tp));k.seek(tp,next);
    while(live)for(var msg:k.poll(Duration.ofMillis(350)))synchronized(ctx.getCheckpointLock()){
     String v=msg.value();
     if(v.startsWith("WM,"))ctx.emitWatermark(new Watermark(Long.parseLong(v.substring(3))));
     else ctx.collectWithTimestamp(v,Long.parseLong(v.split(",")[2]));
     next=msg.offset()+1;
    }
   }
  }
 }
 static class Window extends KeyedProcessFunction<String,String,String>{
  transient MapState<Long,String> pending;transient ValueState<String> history;
  public void open(org.apache.flink.configuration.Configuration c){
   pending=getRuntimeContext().getMapState(new MapStateDescriptor<>("events",Long.class,String.class));
   history=getRuntimeContext().getState(new ValueStateDescriptor<>("window",String.class));
  }
  public void processElement(String v,Context ctx,Collector<String> out)throws Exception{
   long t=ctx.timestamp();String[] f=v.split(",");
   if(f.length!=13){out.collect("deadletter,"+v);return;}
   if(t<=ctx.timerService().currentWatermark()){out.collect("quality.issue,"+v+",late");return;}
   String prev=pending.get(t);
   if(prev==null)pending.put(t,v);
   else if(!Arrays.asList(prev.split(";")).contains(v))pending.put(t,prev+";"+v);
   ctx.timerService().registerEventTimeTimer(t);
  }
  static double median(double[] a){Arrays.sort(a);return (a[9]+a[10])/2;}
  static String fmt(double n){return String.format(Locale.ROOT,"%.6f",n);}
  public void onTimer(long t,OnTimerContext ctx,Collector<String> out)throws Exception{
   String[] pair=pending.get(t).split(";");pending.remove(t);
   Arrays.sort(pair,Comparator.comparing(x->x.split(",")[4]));
   String[] f=pair[0].split(",");
   String key=String.join(",",f[0],f[1],f[3]);
   boolean bad=pair.length>2;
   if(pair.length==2){
    String[] b=pair[1].split(",");
    bad|=f[4].equals(b[4]);
    for(int i=5;i<=9;i++)bad|=Math.abs(Double.parseDouble(b[i])/Double.parseDouble(f[i])-1)>(i==9?.005:.001);
   }
   if(bad){out.collect("quality.issue,"+key+",conflict");return;}
   out.collect("cleaned,"+pair[0]);
   String h=history.value();
   double close=Double.parseDouble(f[8]),vol=Double.parseDouble(f[9]),amt=Double.parseDouble(f[10]);
   if(h==null){history.update(f[8]);return;}
   String[] days=h.split(";");double base=Double.parseDouble(days[0]),r=close/base-1;
   StringBuilder buf=new StringBuilder(f[8]);
   if(days.length==21){
    double[] vs=new double[20],as=new double[20],rs=new double[20];double mean=0,ss=0;
    for(int i=0;i<20;i++){String[] row=days[i+1].split(":");rs[i]=Double.parseDouble(row[0]);mean+=rs[i];vs[i]=Double.parseDouble(row[1]);as[i]=Double.parseDouble(row[2]);}
    mean/=20;for(double x:rs)ss+=(x-mean)*(x-mean);
    double sd=Math.sqrt(ss/19),z=Math.abs((r-mean)/sd);
    if(sd>0)out.collect("features,"+key+","+String.join(",",fmt(r),fmt((Double.parseDouble(f[6])-Double.parseDouble(f[7]))/base),fmt(vol/median(vs)),fmt(amt/median(as)),fmt(sd),fmt(z),f[11],f[12]));
   }
   for(int i=days.length==21?2:1;i<days.length;i++)buf.append(";").append(days[i]);
   history.update(buf+";"+r+":"+vol+":"+amt);
  }
 }
 static class Output extends RichSinkFunction<String> implements CheckpointedFunction {
  transient KafkaProducer<String,String> k;
  public void open(org.apache.flink.configuration.Configuration c){
   Properties p=new Properties();p.put("bootstrap.servers",BROKER);p.put("acks","all");
   k=new KafkaProducer<>(p,new org.apache.kafka.common.serialization.StringSerializer(),new org.apache.kafka.common.serialization.StringSerializer());
  }
  public void invoke(String v,Context c){String[] f=v.split(",",3);k.send(new ProducerRecord<>("stock."+f[0],f[2].split(",")[0],v.substring(v.indexOf(',')+1)));}
  public void snapshotState(FunctionSnapshotContext c){k.flush();}
  public void initializeState(FunctionInitializationContext c){}
  public void close(){if(k!=null)k.close();}
 }
 public static void main(String[] args)throws Exception{
  var conf=new org.apache.flink.configuration.Configuration();
  conf.setString("rest.bind-address","127.0.0.1");
  if(args.length>0)conf.setString("execution.savepoint.path",args[0]);
  var env=StreamExecutionEnvironment.createLocalEnvironment(1,conf);
  env.enableCheckpointing(10000);
  env.getCheckpointConfig().setCheckpointStorage("file:///D:/StockGuardRuntime/checkpoints");
  env.addSource(new Input()).uid("raw").keyBy(v->v.split(",")[0]+":"+v.split(",")[1]).process(new Window()).uid("rolling").addSink(new Output()).uid("sink");
  env.execute("StockGuard historical replay");
 }
}

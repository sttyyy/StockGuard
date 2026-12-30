package sg;
import org.springframework.boot.*;
import org.springframework.boot.autoconfigure.*;
import org.springframework.context.annotation.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.security.core.userdetails.*;
import org.springframework.security.provisioning.InMemoryUserDetailsManager;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.csrf.CsrfToken;
import java.util.*;
import java.nio.file.*;
import java.time.Duration;
import java.security.Principal;
import com.fasterxml.jackson.databind.ObjectMapper;
@SpringBootApplication
@RestController
@RequestMapping("/api")
public class Guard {
 public static void main(String[] args){SpringApplication.run(Guard.class,args);}
 @org.springframework.beans.factory.annotation.Autowired JdbcTemplate db;
 @org.springframework.beans.factory.annotation.Autowired StringRedisTemplate cache;
 ObjectMapper mapper=new ObjectMapper();
 @Bean UserDetailsService users() throws Exception{
  var cfg=mapper.readTree(Files.readString(Path.of("runtime/config.json")));
  var mgr=new InMemoryUserDetailsManager();
  for(String role:List.of("admin","viewer","reviewer","engineer","governor"))
   mgr.createUser(User.withUsername(role).password("{noop}"+cfg.get(role).asText()).roles(role).build());
  return mgr;
 }
 @Bean SecurityFilterChain security(HttpSecurity h)throws Exception{
  return h.authorizeHttpRequests(a->a.requestMatchers("/api/sync","/api/replay").hasAnyRole("admin","engineer").anyRequest().authenticated()).httpBasic(b->{}).build();
 }
 @GetMapping("/me") Map<String,String> me(Principal p,CsrfToken token){return Map.of("user",p.getName(),"csrf",token.getToken());}
 @GetMapping("/list") Map<String,Object> list(@RequestParam(defaultValue="alert") String kind,@RequestParam(defaultValue="") String q,@RequestParam(defaultValue="") String hit,@RequestParam(defaultValue="") String date,@RequestParam(defaultValue="") String status,@RequestParam(defaultValue="1") int page,@RequestParam(defaultValue="false") boolean export){
  String where=" from caseset where kind=? and concat(code,name,industry) like ? and hit like ? and daystr like ? and status like ?";
  Object[] args={kind,"%"+q+"%",hit.startsWith("=")?hit.substring(1):"%"+hit+"%",date+"%",status+"%"};
  if(q.isBlank()&&date.isBlank()&&status.isBlank()&&hit.isBlank()){
   where=" from caseset where kind=?";
   args=new Object[]{kind};
  }
  String order=switch(hit){case "A"->"abs(detail->>'$.r')";case "B"->"cast(detail->>'$.abs_z' as decimal(16,6))";default->kind.equals("blind")?"id":"score";};
  return Map.of("total",db.queryForObject("select count(*)"+where,Integer.class,args),"rows",db.queryForList("select id,code,name,industry,daystr,status,rev,hit"+(export?"":",detail")+where+" order by "+order+" desc,id desc limit "+(export?50000:25)+" offset "+Math.max(0,(page-1)*25),args));
 }
 @GetMapping("/audit") Object audit(@RequestParam String id){return db.queryForList("select * from audit where id=? order by rev desc",id);}
 record Decision(String id,int rev,String status,String note){}
 @PostMapping("/review") @Transactional public Object review(@RequestBody Decision d,Principal p){
  if(!Set.of("admin",d.id.startsWith("quality:")?"governor":"reviewer").contains(p.getName()))throw new ResponseStatusException(HttpStatus.FORBIDDEN);
  if(d.note.isBlank()||d.note.length()>2000||!Set.of("确认异动","正常波动","数据问题","公司事件","证据不足","待复核").contains(d.status))throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
  if(db.update("update caseset set rev=rev+1,status=? where id=? and rev=?",d.status,d.id,d.rev)!=1)throw new ResponseStatusException(HttpStatus.CONFLICT);
  db.update("insert into audit(id,rev,status,note,actor) values(?,?,?,?,?)",d.id,d.rev+1,d.status,d.note,p.getName());
  return audit(d.id);
 }
 @GetMapping(value="/history",produces="application/json") String history(@RequestParam String code)throws Exception{
  if(!code.matches("[0-9]{6}"))throw new ResponseStatusException(HttpStatus.BAD_REQUEST);
  String key="sg:v2:"+code;
  try{String v=cache.opsForValue().get(key);if(v!=null)return v;}catch(Exception ignored){}
  Path f=Path.of("runtime/history/"+code+".json");
  if(!Files.exists(f))return "[]";
  String value=Files.readString(f);
  try{cache.opsForValue().set(key,value,Duration.ofMinutes(15));}catch(Exception ignored){}
  return value;
 }
 @GetMapping("/model") Object model(@RequestParam String id)throws Exception{
  var row=mapper.readTree(db.queryForObject("select detail from caseset where kind='alert' and id=?",String.class,id));
  var x=new HashMap<String,Double>();
  for(var k:List.of("r","amplitude","vol_ratio","amount_ratio","hist_std","abs_z")) x.put(k,row.get(k).asDouble());
  try{
   var req=java.net.http.HttpRequest.newBuilder(java.net.URI.create("http://127.0.0.1:8021/score")).timeout(Duration.ofSeconds(4)).header("Content-Type","application/json").POST(java.net.http.HttpRequest.BodyPublishers.ofString(mapper.writeValueAsString(List.of(x)))).build();
   var result=java.net.http.HttpClient.newBuilder().version(java.net.http.HttpClient.Version.HTTP_1_1).build().send(req,java.net.http.HttpResponse.BodyHandlers.ofString());
   if(result.statusCode()==200)return mapper.readTree(result.body());
  }catch(Exception ignored){}
  return Map.of("offline",true);
 }
 @GetMapping("/feed") Object feed()throws Exception{
   return Map.of("ticket",Files.readString(Path.of("runtime/feed.key")));
 }
 @PostMapping("/replay") Object replay(@RequestBody Map<String,Object> cmd)throws Exception{
   var request=java.net.http.HttpRequest.newBuilder(java.net.URI.create("http://127.0.0.1:8022/control"))
    .version(java.net.http.HttpClient.Version.HTTP_1_1).timeout(Duration.ofSeconds(5))
    .header("Content-Type","application/json").header("X-Key",Files.readString(Path.of("runtime/stream.key")))
    .POST(java.net.http.HttpRequest.BodyPublishers.ofString(mapper.writeValueAsString(cmd))).build();
   var r=java.net.http.HttpClient.newHttpClient().send(request,java.net.http.HttpResponse.BodyHandlers.ofString());
   if(r.statusCode()!=200)throw new ResponseStatusException(HttpStatus.valueOf(r.statusCode()));
   return Map.of("ok",true);
 }
 @GetMapping("/stats") Object stats(){return db.queryForList("select kind,status,count(*) n from caseset group by kind,status");}
 @GetMapping("/cluster") Object cluster()throws Exception{
  Path f=Path.of("runtime/cluster.json");
  return Files.exists(f)?mapper.readTree(Files.readString(f)):Map.of("state","离线");
 }
 @PostMapping("/sync") public synchronized Object sync()throws Exception{
  Process proc=new ProcessBuilder("python","services/cluster.py","sync").redirectErrorStream(true).redirectOutput(Path.of("runtime/sync.log").toFile()).start();
  if(!proc.waitFor(35,java.util.concurrent.TimeUnit.SECONDS)){proc.destroy();throw new ResponseStatusException(HttpStatus.GATEWAY_TIMEOUT);}
  return Map.of("ok",proc.exitValue()==0);
 }
}





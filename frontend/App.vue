<script setup lang="ts">
import {defineAsyncComponent,ref,computed,onMounted,nextTick,watch,onBeforeUnmount} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {defineStore} from 'pinia'
import {ElMessage} from 'element-plus'
import {
  LayoutDashboard,PlayCircle,FlaskConical,BellRing,ScanEye,ShieldCheck,Network,
  Search,CalendarDays,Download,RotateCcw,ChevronLeft,ChevronRight,ChevronDown,Server,
  Database,Cpu,Activity,Clock,Menu,X,Inbox,CircleAlert,RefreshCw,ListFilter,
  ClipboardCheck,Gauge,ShieldAlert,ArrowUpRight,Info,CircleDot,Layers,ScanLine,ChartNoAxesCombined
} from 'lucide-vue-next'
import * as ec from 'echarts'

const store=defineStore('session',{state:()=>({user:'',csrf:''})})()
const Reports=defineAsyncComponent(()=>import('./Reports.vue'))
const Topology=defineAsyncComponent(()=>import('./Topology.vue'))
const Desk=defineAsyncComponent(()=>import('./bridge.js'))

const navGroups:any[]=[
  {label:'研究工作台',short:'研究',items:[
    {key:'home',label:'综合驾驶舱',icon:LayoutDashboard,hint:'市场风险总览与优先复核名单'},
    {key:'replay',label:'行情回放',icon:PlayCircle,hint:'Kafka → Flink 历史日线回放'},
    {key:'experiments',label:'算法与实验',icon:FlaskConical,hint:'5 组离线实验与可复现证据'},
  ]},
  {label:'复核流水线',short:'复核',items:[
    {key:'alert',label:'市场告警',icon:BellRing,hint:'异常候选复核队列'},
    {key:'blind',label:'盲审样本',icon:ScanEye,hint:'含未告警对照的盲审样本'},
    {key:'quality',label:'质量核查',icon:ShieldCheck,hint:'价格 / 停牌 / 来源冲突证据'},
  ]},
  {label:'运行监控',short:'运行',items:[
    {key:'cluster',label:'集群监控',icon:Network,hint:'三节点实时遥测 + Docker 部署栈'},
  ]},
]
const navTitle:any={home:'综合驾驶舱',replay:'行情回放',experiments:'算法与实验',alert:'市场告警',blind:'盲审样本',quality:'质量核查',cluster:'集群监控'}
const tabTitles:any={anomaly:'算法对比',performance:'分布式性能',hive:'Hive 对账',quality:'治理实验',index:'市场统计'}
const VALID_PAGES=['home','replay','experiments','alert','blind','quality','cluster']
const route=useRoute(),router=useRouter()
const kind=computed(()=>{const p=String(route.params.page||'home');return VALID_PAGES.includes(p)?p:'home'})
const isList=computed(()=>['alert','blind','quality'].includes(kind.value))

const metaMap:any={
  alert:{
    eyebrow:'REVIEW WORKBENCH / 异常候选复核',title:'市场告警',
    lead:'先核对行情质量，再追踪异常波动。当前展示 2025 年去重候选，算法命中仅作复核线索，不替代人工判断。',
    queueLabel:'条告警待复核',listKicker:'ALERT QUEUE',listTitle:'告警复核队列',detailKicker:'ALERT CASE / 告警个案',
    searchLabel:'关键词',searchHint:'证券代码 / 名称 / 行业',emptyTitle:'没有符合条件的告警',
    emptyText:'试试放宽关键词、交易日或命中方法，或清除全部筛选重新查看。',
    heroMeta:[
      {icon:Database,text:'2025 年去重候选'},
      {icon:Activity,text:'A 涨跌超 11% · B |Z| > 3 · C IF > 0.713'},
      {icon:Clock,text:'历史快照 2022–2025'},
    ],
  },
  blind:{
    eyebrow:'BLIND REVIEW / 盲审样本',title:'盲审样本',
    lead:'盲审样本包含未报警对照。复核员在不知晓算法命中标记的前提下，依据量价证据独立给出判断。',
    queueLabel:'份盲审样本待复核',listKicker:'BLIND QUEUE',listTitle:'盲审样本队列',detailKicker:'BLIND SAMPLE / 盲审样本',
    searchLabel:'关键词',searchHint:'证券代码 / 名称 / 行业',emptyTitle:'没有符合条件的盲审样本',
    emptyText:'试试放宽关键词或交易日，或清除全部筛选重新查看。',
    heroMeta:[
      {icon:Database,text:'盲审抽样 · 含未告警对照'},
      {icon:ScanEye,text:'不展示算法命中标记'},
      {icon:Clock,text:'历史快照 2022–2025'},
    ],
  },
  quality:{
    eyebrow:'DATA QUALITY / 行情质量证据',title:'质量核查',
    lead:'价格错误、停牌与来源冲突的质量证据台账。逐条核对原始证据与处置意见，并给出人工裁决。',
    queueLabel:'条质量问题待复核',listKicker:'QUALITY LEDGER',listTitle:'质量问题队列',detailKicker:'QUALITY RECORD / 质量记录',
    searchLabel:'关键词',searchHint:'证券代码 / 名称 / 原因码',emptyTitle:'没有符合条件的质量问题',
    emptyText:'试试放宽关键词或交易日，或清除全部筛选重新查看。',
    heroMeta:[
      {icon:Database,text:'双源比对 · 价格 / 停牌 / 来源冲突'},
      {icon:ShieldCheck,text:'逐条核对原始证据'},
      {icon:Clock,text:'历史快照 2022–2025'},
    ],
  },
}
const meta=computed(()=>metaMap[kind.value]||metaMap.alert)

const q=ref(''),date=ref(''),hit=ref(''),status=ref(''),page=ref(1),rows=ref<any[]>([]),total=ref(0),active=ref<any>(null),logs=ref<any[]>([]),note=ref(''),decision=ref('证据不足'),chart=ref<any>(null),cluster=ref<any>({}),stats=ref<any[]>([]),loading=ref(false),detailLoading=ref(false),error=ref(''),exporting=ref(false),saving=ref(false),scoring=ref(false),clusterLoading=ref(false)
const nowSec=ref(Math.floor(Date.now()/1000)),menuOpen=ref(false),historyEmpty=ref(false)
const qualityNames=ref<any>({});let namesPromise:Promise<any>|null=null
let graph:any=null,ro:ResizeObserver|null=null,seq=0,selSeq=0,timer:any,tick:any
const PAGE_SIZE=25
const decisions=['确认异动','正常波动','数据问题','公司事件','证据不足','待复核']
const methodRules=[
  {key:'A',name:'固定阈值',rule:'|r| > 11%'},
  {key:'B',name:'滚动 Z',rule:'|Z| > 3'},
  {key:'C',name:'孤立森林',rule:'IF > 0.713'},
]
const REASON_CN:any={BAD_PRICE:'开盘价异常',SUSPENDED:'停牌/无成交',SRC_DIFF:'源间成交量冲突'}
const REASON_SHORT:any={BAD_PRICE:'价格异常',SUSPENDED:'停牌',SRC_DIFF:'源冲突'}
const BOARD_CN:any={SH_STAR:'科创板',SZ_CHINEXT:'创业板',SH_MAIN:'沪市主板',SZ_MAIN:'深市主板',BJ:'北交所'}

function setTitle(){
  const k=kind.value
  const page=k==='experiments'?('算法与实验 · '+(tabTitles[String(route.query.tab)]||'算法对比')):(navTitle[k]||'行情复核')
  document.title=page+' · StockGuard'
}
async function ensureQualityNames(){
  if(!namesPromise)namesPromise=fetch('/quality_names.json').then(r=>r.ok?r.json():{}).catch(()=>({}))
  const m=await namesPromise;if(m&&typeof m==='object')qualityNames.value=m
}
async function api(path:string,body?:any,quiet=false){
  const r=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json','X-CSRF-TOKEN':store.csrf},body:JSON.stringify(body)}:{})
  if(!r.ok){if(!quiet)ElMessage.error(({403:'无操作权限',409:'记录已更新，请刷新重试'} as any)[r.status]||'请求失败 '+r.status);throw Error(String(r.status))}
  return r.json()
}
const url=(n:number)=>'list?'+new URLSearchParams({kind:kind.value,q:q.value,date:date.value,hit:hit.value,status:status.value,page:String(n)})

/* ---------------- 筛选 / 列表 ---------------- */
const activeFilters=computed(()=>{
  const out:any[]=[]
  if(q.value.trim())out.push({key:'q',label:'关键词',value:q.value.trim()})
  if(date.value)out.push({key:'date',label:'交易日',value:date.value})
  if(hit.value)out.push({key:'hit',label:'命中方法',value:hitLabel(hit.value)})
  if(status.value)out.push({key:'status',label:'复核状态',value:status.value})
  return out
})
function hitLabel(v:string){return ({'=C':'仅孤立森林','=ABC':'三者共同',A:'A 固定阈值',B:'B 滚动 Z',C:'C 孤立森林'} as any)[v]||v}
function applyRouteFilters(){
  q.value=String(route.query.q||route.query.code||'')
  date.value=String(route.query.date||'')
  hit.value='';status.value='';page.value=1;error.value=''
}
function removeFilter(key:string){
  if(key==='q')q.value='';if(key==='date')date.value='';if(key==='hit')hit.value='';if(key==='status')status.value=''
  load(1)
}
function resetFilters(){
  q.value='';date.value='';hit.value='';status.value='';error.value=''
  if(Object.keys(route.query).length){router.replace({path:'/'+kind.value})}else{load(1)}
}
async function load(n=1){
  const i=++seq;page.value=n;loading.value=true;error.value=''
  try{
    const r=await api(url(n));if(i!==seq)return
    rows.value=r.rows.map((x:any)=>({...x,d:JSON.parse(x.detail)}));total.value=r.total
    if(kind.value==='quality'){await ensureQualityNames();if(i!==seq)return;rows.value.forEach((x:any)=>{const m=qualityNames.value[x.code];if(m){x.name=x.name||m.name||'';x.industry=x.industry||m.industry||''}})}
    try{stats.value=await api('stats',undefined,true)}catch{}
    if(rows.value.length){await select(rows.value[0])}
    else{active.value=null;logs.value=[];disposeChart();historyEmpty.value=false}
  }catch(e){
    if(i===seq){error.value='服务暂时无法返回列表数据，请稍后重试。';rows.value=[];active.value=null;logs.value=[];disposeChart()}
  }finally{if(i===seq)loading.value=false}
}

/* ---------------- 详情 / ECharts ---------------- */
function disposeChart(){try{ro?.disconnect()}catch{};ro=null;try{graph?.dispose()}catch{};graph=null}
function drawChart(h:any[],x:any){
  const el=chart.value;if(!el)return
  const days=(Array.isArray(h)?h:[]).filter((v:any)=>v[0]<=x.daystr).slice(-60)
  historyEmpty.value=days.length===0
  if(!days.length){return}
  if(!graph||graph.getDom()!==el){disposeChart();graph=ec.init(el);ro=new ResizeObserver(()=>{try{graph?.resize()}catch{}});ro.observe(el)}
  const dates=days.map((v:any)=>v[0]);const up='#B8403D',down='#0E7765'
  graph.setOption({
    animationDuration:320,animationDurationUpdate:200,
    tooltip:{trigger:'axis',backgroundColor:'#FFFDF8',borderColor:'#DDD9CE',borderWidth:1,padding:[9,11],textStyle:{color:'#14251F',fontSize:12},extraCssText:'box-shadow:0 12px 30px -14px rgba(15,61,53,.35);border-radius:10px;',
      formatter:(ps:any)=>{const idx=ps?.[0]?.dataIndex;const v=days[idx];if(!v)return '';const r=+v[4]-+v[1];const pct=v[1]?r/+v[1]*100:0;return `<div style="font-weight:700;margin-bottom:4px">${v[0]}</div><div style="display:grid;grid-template-columns:auto auto;gap:2px 14px;font-size:12px"><span>开盘</span><b>${v[1]}</b><span>最高</span><b>${v[2]}</b><span>最低</span><b>${v[3]}</b><span>收盘</span><b>${v[4]}</b><span>涨跌</span><b style="color:${r>=0?up:down}">${r>=0?'+':''}${r.toFixed(2)} (${pct>=0?'+':''}${pct.toFixed(2)}%)</b><span>成交量</span><b>${Number(v[5]).toLocaleString('en-US')}</b></div>`}
    },
    grid:[{left:50,right:12,top:14,height:'58%'},{left:50,right:12,top:'74%',height:'15%'}],
    xAxis:[{type:'category',data:dates,axisLine:{lineStyle:{color:'#D5D0C4'}},axisTick:{show:false},axisLabel:{show:false},axisPointer:{label:{show:false}}},
      {type:'category',gridIndex:1,data:dates,axisLine:{lineStyle:{color:'#D5D0C4'}},axisTick:{show:false},axisLabel:{color:'#5B6C65',fontSize:10.5,formatter:(s)=>s.slice(5),hideOverlap:true,margin:8}}],
    yAxis:[{scale:true,splitNumber:3,axisLine:{show:false},axisTick:{show:false},axisLabel:{color:'#5B6C65',fontSize:10.5,margin:8},splitLine:{lineStyle:{color:'#ECE8DE'}}},
      {gridIndex:1,splitNumber:1,axisLine:{show:false},axisTick:{show:false},axisLabel:{show:false},splitLine:{show:false}}],
    series:[
      {name:'K 线',type:'candlestick',data:days.map((v:any)=>v.slice(1,5)),itemStyle:{color:up,color0:down,borderColor:up,borderColor0:down,borderWidth:1.2},barMaxWidth:9},
      {name:'成交量',type:'bar',xAxisIndex:1,yAxisIndex:1,data:days.map((v:any)=>v[5]),itemStyle:{color:'#AFC2BC',borderRadius:[2,2,0,0]},barMaxWidth:9,emphasis:{itemStyle:{color:'#2F5D8A'}}}
    ]
  },true)
}
async function select(x:any){
  const token=++selSeq
  active.value=x;note.value='';decision.value='证据不足';logs.value=[];detailLoading.value=true;historyEmpty.value=false
  try{
    const [a,h]=await Promise.all([
      api('audit?id='+encodeURIComponent(x.id),undefined,true).catch(()=>[]),
      api('history?code='+x.code,undefined,true).catch(()=>[]),
    ])
    if(token!==selSeq||active.value?.id!==x.id)return
    logs.value=Array.isArray(a)?a:[]
    await nextTick()
    if(token!==selSeq||active.value?.id!==x.id)return
    drawChart(h||[],x)
  }finally{if(token===selSeq)detailLoading.value=false}
}
async function score(){
  if(!active.value||scoring.value)return
  scoring.value=true
  try{
    const v=await api('model?id='+encodeURIComponent(active.value.id))
    ElMessage.info(v.offline?'模型服务暂不可用，保留历史分数':'复算 IF '+v.scores[0].toFixed(6)+' · '+v.version.slice(0,10))
  }catch{}finally{scoring.value=false}
}
async function save(){
  const x=active.value;if(!x)return
  if(!note.value.trim()){ElMessage.warning('请填写复核依据');return}
  if(saving.value)return
  saving.value=true
  try{
    logs.value=await api('review',{id:x.id,rev:x.rev,note:note.value,status:decision.value})
    x.rev++;x.status=decision.value;note.value='';stats.value=await api('stats',undefined,true);ElMessage.success('已保存复核结论')
  }catch{}finally{saving.value=false}
}
async function download(){
  if(exporting.value)return
  exporting.value=true
  try{
    const r=await api(url(1)+'&export=true')
    const lines=['代码,日期,名称,状态,命中']
    for(const x of r.rows)lines.push([x.code,x.daystr,x.name,x.status,kind.value==='blind'?'':x.hit].join(','))
    const link=document.createElement('a');link.href=URL.createObjectURL(new Blob(['\ufeff'+lines.join('\n')],{type:'text/csv;charset=utf-8'}));link.download='StockGuard.csv';link.click();URL.revokeObjectURL(link.href)
    ElMessage.success('已导出 '+r.rows.length.toLocaleString()+' 条记录')
  }catch{}finally{exporting.value=false}
}

/* ---------------- 文本 / 展示辅助 ---------------- */
function reasonText(d:any){const r=d?.reason||'';return r?((REASON_CN[r]||r)+'（'+r+'）'):'—'}
function reasonShort(d:any){const r=d?.reason||'';return REASON_SHORT[r]||r||'—'}
function reasonClass(d:any){return d?.reason==='SRC_DIFF'?'warn':d?.reason==='SUSPENDED'?'muted':'bad'}
function evidenceText(d:any){
  const reason=d?.reason,raw=String(d?.evidence??'').trim()
  if(!raw||raw==='nan'||raw==='NaN')return '—'
  if(reason==='SUSPENDED')return '交易状态=0（停牌），成交量=0'
  if(reason==='BAD_PRICE'){const m=raw.match(/o=([\d.]+),h=([\d.]+),l=([\d.]+),c=([\d.]+)/);if(m)return '开='+m[1]+' 高='+m[2]+' 低='+m[3]+' 收='+m[4]+'（开盘/最高/最低价为 0，价格非法）'}
  if(reason==='SRC_DIFF'){const m=raw.match(/hf=(\d+)\s+sina=(\d+)\s+rel=([\d.]+)/);if(m){const hf=+m[1],sn=+m[2],diff=Math.abs(sn-hf*100),pct=sn?diff/sn*100:0;const tail=diff===0?'×100 归一后完全一致':'×100 归一后仅差 '+diff.toLocaleString('en-US')+' 股（相对差 '+pct.toFixed(7)+'%），属单位差异而非数据错误';return '成交量 HF '+hf.toLocaleString('en-US')+' 手 vs 新浪 '+sn.toLocaleString('en-US')+' 股（约 ×100 单位差）；'+tail}}
  return raw
}
function lineText(d:any){const s=String(d?.line_no??'').trim();if(!s||s==='nan'||s==='NaN')return '—';const n=Number(s);return Number.isFinite(n)&&Number.isInteger(n)?String(n):s}
function hitLetters(v:any){return String(v||'').split('').filter((c:string)=>'ABC'.includes(c))}
function boardLabel(b:any){return BOARD_CN[b]||b||''}
function statusKey(s:any){return ({'待复核':'pending','确认异动':'danger','正常波动':'ok','数据问题':'info','公司事件':'slate','证据不足':'muted'} as any)[s]||'muted'}
function fmtNum(v:any,d=2,fallback='—'){const n=Number(v);return Number.isFinite(n)?n.toFixed(d):fallback}
function fmtPct(v:any){const n=Number(v);return Number.isFinite(n)?(n>0?'+':'')+n.toFixed(2)+'%':'—'}
function signedPct(n:number){return (n>0?'+':'')+n.toFixed(2)+'%'}
function formatClock(stamp:any){const n=Number(stamp);if(!Number.isFinite(n)||n<=0)return '等待采样…';const d=new Date(n*1000);return d.toLocaleTimeString('zh-CN',{hour12:false})}
function agoText(stamp:any){const n=Number(stamp);if(!Number.isFinite(n)||n<=0)return '—';const s=Math.max(0,nowSec.value-n);return s<1?'刚刚':s<60?s+' 秒前':Math.floor(s/60)+' 分 '+s%60+' 秒前'}

/* ---------------- 统计 / 摘要 ---------------- */
const kindStats=computed(()=>stats.value.filter((s:any)=>s.kind===kind.value))
const pendingCount=computed(()=>kindStats.value.find((s:any)=>s.status==='待复核')?.n??0)
const reviewedCount=computed(()=>kindStats.value.filter((s:any)=>s.status!=='待复核').reduce((a:number,b:any)=>a+(Number(b.n)||0),0))
const pageCounts=computed(()=>{
  const c:any={A:0,B:0,C:0,ABC:0,sumZ:0,n:0,reasons:{SRC_DIFF:0,SUSPENDED:0,BAD_PRICE:0}}
  for(const x of rows.value){
    const hit=String(x.hit||'')
    if(kind.value==='alert'){for(const ch of ['A','B','C'])if(hit.includes(ch))c[ch]++;if(hit==='ABC')c.ABC++}
    if(kind.value==='quality'){const r=String(x.d?.reason||x.hit||'');if(c.reasons[r]!=null)c.reasons[r]++}
    if(kind.value==='blind'){const z=Number(x.d?.abs_z);if(Number.isFinite(z)){c.sumZ+=z;c.n++}}
  }
  c.avgZ=c.n?(c.sumZ/c.n).toFixed(2):'—'
  return c
})
const summaryTiles=computed(()=>{
  const k=kind.value,pc=pageCounts.value
  const base:any[]=[
    {label:'待复核',value:pendingCount.value.toLocaleString(),sub:'复核队列中的未决记录',icon:CircleDot,tone:'brass'},
    {label:'当前筛选结果',value:total.value.toLocaleString(),sub:activeFilters.value.length?('已应用 '+activeFilters.value.length+' 项筛选条件'):'未应用筛选 · 全部候选',icon:ListFilter,tone:'forest'},
  ]
  if(k==='alert')base.push({label:'本页三法共同命中',value:pc.ABC,sub:'当前页 '+rows.value.length+' 条 · A∩B∩C',icon:Activity,tone:'blue'})
  else if(k==='blind')base.push({label:'本页平均 |Z|',value:pc.avgZ,sub:'仅统计本页可见量价证据 · 盲审不展示命中',icon:Gauge,tone:'blue'})
  else base.push({label:'本页质量原因',value:`源冲突 ${pc.reasons.SRC_DIFF} · 停牌 ${pc.reasons.SUSPENDED} · 价格 ${pc.reasons.BAD_PRICE}`,sub:'按当前页记录统计原因分布',icon:ShieldAlert,tone:'blue',text:true})
  base.push({label:'已保存复核',value:reviewedCount.value.toLocaleString(),sub:reviewedCount.value?'确认 / 正常 / 数据问题等结论':'尚未产生复核结论',icon:ClipboardCheck,tone:'slate'})
  return base
})
const pageCount=computed(()=>Math.max(1,Math.ceil(total.value/PAGE_SIZE)))
const pageFrom=computed(()=>total.value?(page.value-1)*PAGE_SIZE+1:0)
const pageTo=computed(()=>Math.min(total.value,page.value*PAGE_SIZE))

const metricTiles=computed(()=>{
  const d=active.value?.d||{}
  if(kind.value==='alert'){
    const r=Number(d.r)*100
    return [
      {label:'涨跌幅',value:signedPct(r),tone:r>0?'up':r<0?'down':'',sub:'当日收盘涨跌'},
      {label:'量比',value:fmtNum(d.vol_ratio),sub:'成交量 / 近期均量'},
      {label:'|Z|',value:fmtNum(d.abs_z||Math.abs(Number(d.z)),2),sub:'滚动 Z 分数'},
      {label:'IF 分数',value:fmtNum(d.if_score,3),sub:'孤立森林 · 阈值 0.713'},
    ]
  }
  const r=Number(d.r_pct)
  return [
    {label:'涨跌幅',value:fmtPct(r),tone:r>0?'up':r<0?'down':'',sub:'当日收盘涨跌'},
    {label:'量比',value:fmtNum(d.vol_ratio),sub:'成交量 / 近期均量'},
    {label:'|Z|',value:fmtNum(d.abs_z),sub:'滚动 Z 分数'},
    {label:'IF 分数',value:fmtNum(d.if_score,3),sub:'孤立森林 · 阈值 '+(d.if_threshold||'0.713')},
  ]
})
const industryText=computed(()=>active.value?.industry||active.value?.d?.industry||'')
const qualityEvidence=computed(()=>active.value?.d||{})

/* ---------------- 集群遥测 ---------------- */
const staleNow=computed(()=>{const s=Number(cluster.value?.stamp)||0;return !s||nowSec.value-s>30||cluster.value?.state==='已过期'})
const liveTone=computed(()=>{
  if(!cluster.value||!Object.keys(cluster.value).length)return 'loading'
  if(cluster.value.state==='不可达')return 'down'
  if(staleNow.value)return 'warn'
  return cluster.value.state==='在线'?'ok':cluster.value.state==='降级'?'warn':'down'
})
const liveText=computed(()=>{
  if(liveTone.value==='loading')return '连接中'
  if(liveTone.value==='down')return cluster.value.state==='不可达'?'不可达':'离线'
  if(liveTone.value==='warn')return staleNow.value?'采样过期':'降级'
  return '在线'
})
const liveDetail=computed(()=>{
  if(liveTone.value==='loading')return '遥测连接中'
  if(liveTone.value==='down')return '集群遥测'
  const c:any=cluster.value||{}
  const n=c.onlineNodes??c.live??c.activeNodes
  return (n!=null?n+' 节点在线':'集群遥测')
})
const dockerSummary=computed(()=>{
  const d:any=cluster.value?.docker
  if(!d)return 'Docker 待采集'
  if(!d.available)return 'Docker 不可用'
  return 'Docker '+ (d.running??0)+'/'+(d.total??0)+' 运行'
})
const lastSampleText=computed(()=>cluster.value?.stamp?formatClock(cluster.value.stamp):'等待采样…')
const userInitial=computed(()=>String(store.user||'?').trim().charAt(0).toUpperCase()||'?')

async function monitor(manual=false){
  if(manual)clusterLoading.value=true
  try{const d=await api('cluster',undefined,true);cluster.value=d&&typeof d==='object'?d:{state:'不可达'}}
  catch{cluster.value={state:'不可达'}}
  finally{if(manual)clusterLoading.value=false;nowSec.value=Math.floor(Date.now()/1000)}
}
function manualRefresh(){monitor(true)}
async function check(){
  if(clusterLoading.value)return
  clusterLoading.value=true
  try{ElMessage.info('正在执行 SSH 核验');ElMessage.info((await api('sync',{})).ok?'节点与底稿大小核验通过':'检查未通过，查看 sync.log')}
  catch{}finally{clusterLoading.value=false}
}

/* ---------------- 路由 / 生命周期 ---------------- */
async function onRoute(){
  menuOpen.value=false;setTitle();window.scrollTo(0,0)
  if(isList.value){
    disposeChart();rows.value=[];total.value=0;active.value=null;logs.value=[];historyEmpty.value=false
    applyRouteFilters();await load(1)
  }else if(kind.value==='cluster'){monitor(false)}
}
function onKey(e:KeyboardEvent){if(e.key==='Escape'&&menuOpen.value)menuOpen.value=false}
watch(()=>route.fullPath,onRoute)
watch(menuOpen,v=>{document.body.style.overflow=v?'hidden':''})
onMounted(async()=>{
  setTitle()
  try{Object.assign(store,await api('me',undefined,true))}catch{}
  nowSec.value=Math.floor(Date.now()/1000)
  monitor(false)
  timer=setInterval(()=>monitor(false),10000)
  tick=setInterval(()=>{nowSec.value=Math.floor(Date.now()/1000)},1000)
  window.addEventListener('keydown',onKey)
  if(isList.value){applyRouteFilters();load(1)}
})
onBeforeUnmount(()=>{
  clearInterval(timer);clearInterval(tick);window.removeEventListener('keydown',onKey)
  document.body.style.overflow='';disposeChart()
})
</script>

<template>
<a class="skip-link" href="#main">跳到主要内容</a>
<header class="topbar">
  <div class="topbar-inner">
    <router-link to="/home" class="brand" aria-label="StockGuard 首页">
      <svg class="brand-mark" viewBox="0 0 40 40" aria-hidden="true">
        <rect x="1" y="1" width="38" height="38" rx="11" fill="#F3E7D2" fill-opacity=".1" stroke="#D9A65C" stroke-opacity=".7"/>
        <path d="M10.5 26 16.2 19.6 20.6 22.8 29 13.6" fill="none" stroke="#F0C980" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M23.8 13.6H29v5.2" fill="none" stroke="#F0C980" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/>
        <path d="M11.5 29.4h17" stroke="#F3E7D2" stroke-opacity=".42" stroke-width="1.5" stroke-linecap="round"/>
        <circle cx="10.5" cy="26" r="1.7" fill="#F3E7D2"/>
      </svg>
      <span class="brand-text">
        <span class="brand-name">StockGuard</span>
        <span class="brand-sub">RESEARCH DESK · 行情治理</span>
      </span>
    </router-link>

    <nav class="mainnav" aria-label="主导航">
      <div v-for="g in navGroups" :key="g.label" class="nav-group">
        <span class="nav-group-label" aria-hidden="true">{{g.short}}</span>
        <router-link v-for="it in g.items" :key="it.key" :to="'/'+it.key" class="nav-link" :class="{on:kind===it.key}" :aria-current="kind===it.key?'page':undefined" :title="it.hint">
          <component :is="it.icon" :size="15" :stroke-width="1.8"/><span>{{it.label}}</span>
        </router-link>
      </div>
    </nav>

    <div class="topbar-right">
      <router-link to="/cluster" class="live-pill" :class="'is-'+liveTone" :title="'集群状态：'+liveText+' · '+liveDetail">
        <span class="live-dot" aria-hidden="true"></span><span>{{liveText}}</span><span class="live-extra">{{liveDetail}}</span>
      </router-link>
      <span class="user-chip" :title="store.user?('当前用户 '+store.user):''">
        <span class="user-avatar" aria-hidden="true">{{userInitial}}</span>
        <span class="user-meta"><span class="user-name">{{store.user||'—'}}</span><span class="user-role">管理员 / 复核员</span></span>
      </span>
      <button class="menu-btn" type="button" :aria-expanded="menuOpen" aria-controls="mobile-nav" :aria-label="menuOpen?'关闭导航菜单':'打开导航菜单'" @click="menuOpen=!menuOpen">
        <X v-if="menuOpen" :size="20"/><Menu v-else :size="20"/>
      </button>
    </div>
  </div>
</header>

<transition name="drawer">
<nav v-if="menuOpen" id="mobile-nav" class="mobile-drawer" aria-label="移动端主导航">
  <div class="drawer-status">
    <span class="live-pill" :class="'is-'+liveTone"><span class="live-dot" aria-hidden="true"></span><span>{{liveText}}</span><span class="live-extra">{{liveDetail}}</span></span>
    <span class="drawer-user"><span class="user-avatar" aria-hidden="true">{{userInitial}}</span>{{store.user||'—'}}</span>
  </div>
  <div v-for="g in navGroups" :key="g.label" class="drawer-group">
    <p class="drawer-label">{{g.label}}</p>
    <router-link v-for="it in g.items" :key="it.key" :to="'/'+it.key" class="drawer-link" :class="{on:kind===it.key}" :aria-current="kind===it.key?'page':undefined" @click="menuOpen=false">
      <span class="drawer-icon"><component :is="it.icon" :size="17"/></span>
      <span class="drawer-link-text"><b>{{it.label}}</b><small>{{it.hint}}</small></span>
      <ChevronRight :size="16" class="drawer-chev"/>
    </router-link>
  </div>
  <p class="drawer-foot">StockGuard · 2022–2025 历史快照 · Hadoop 2.6.2</p>
</nav>
</transition>

<main id="main" class="shell" :class="'page-'+kind" tabindex="-1">
  <!-- 首页 / 回放（React Desk） -->
  <template v-if="kind==='home'||kind==='replay'">
    <Suspense>
      <Desk :key="kind" :api="api" :replay="kind==='replay'"/>
      <template #fallback><div class="page-loading" role="status" aria-live="polite"><span class="skeleton" style="width:180px;height:12px"></span><span class="skeleton" style="width:min(420px,80%);height:40px;margin-top:14px"></span><span class="skeleton" style="width:min(560px,90%);height:14px;margin-top:14px"></span><div class="loading-grid"><span class="skeleton" v-for="i in 4" :key="i" style="height:104px;border-radius:14px"></span></div></div></template>
    </Suspense>
  </template>

  <!-- 实验 -->
  <template v-else-if="kind==='experiments'">
    <Suspense>
      <Reports/>
      <template #fallback><div class="page-loading" role="status" aria-live="polite"><span class="skeleton" style="width:180px;height:12px"></span><span class="skeleton" style="width:min(360px,70%);height:40px;margin-top:14px"></span><span class="skeleton" style="width:min(560px,90%);height:14px;margin-top:14px"></span><div class="loading-grid"><span class="skeleton" v-for="i in 4" :key="i" style="height:104px;border-radius:14px"></span></div></div></template>
    </Suspense>
  </template>

  <!-- 集群监控 -->
  <template v-else-if="kind==='cluster'">
    <section class="hero hero-compact" aria-labelledby="cluster-title">
      <div class="hero-copy">
        <p class="eyebrow">CONTROL ROOM / HADOOP 2.6.2 · 10 秒遥测采样</p>
        <h1 id="cluster-title">集群监控</h1>
        <p class="hero-lead">三节点实时遥测与 Docker 部署栈态势。YARN 资源、HDFS 容量、心跳与作业记录均来自真实采样；采样超过 30 秒将自动标记为过期。</p>
        <ul class="hero-meta">
          <li><Server :size="14"/>master · slave1 · slave2</li>
          <li><Activity :size="14"/>YARN · HDFS · JobHistory · Docker</li>
          <li><Clock :size="14"/>最后采样 {{lastSampleText}} <span class="meta-sep" aria-hidden="true">·</span> {{agoText(cluster.stamp)}}</li>
        </ul>
      </div>
      <div class="hero-folio hero-folio-state">
        <span>CLUSTER STATE</span>
        <strong :class="'state-'+liveTone">{{liveText}}</strong>
        <small>{{liveDetail}} · {{dockerSummary}}</small>
      </div>
    </section>
    <Suspense>
      <Topology :data="cluster" :refreshing="clusterLoading" @refresh="manualRefresh" @check="check"/>
      <template #fallback><div class="page-loading" role="status" aria-live="polite"><div class="loading-grid"><span class="skeleton" v-for="i in 4" :key="i" style="height:96px;border-radius:14px"></span></div><span class="skeleton" style="height:380px;border-radius:16px;margin-top:14px"></span></div></template>
    </Suspense>
  </template>

  <!-- 告警 / 盲审 / 质量 -->
  <template v-else>
    <section class="hero" aria-labelledby="page-title">
      <div class="hero-copy">
        <p class="eyebrow">{{meta.eyebrow}}</p>
        <h1 id="page-title">{{meta.title}}</h1>
        <p class="hero-lead">{{meta.lead}}</p>
        <ul class="hero-meta">
          <li v-for="(m,i) in meta.heroMeta" :key="i"><component :is="m.icon" :size="14"/>{{m.text}}</li>
        </ul>
      </div>
      <div class="hero-folio" aria-label="待复核概览">
        <span>PENDING REVIEW</span>
        <strong>{{pendingCount.toLocaleString()}}</strong>
        <small>{{meta.queueLabel}} · {{reviewedCount?'已复核 '+reviewedCount.toLocaleString():'等待复核'}}</small>
      </div>
    </section>

    <!-- 统计摘要 -->
    <section class="summary" aria-label="统计摘要">
      <article v-for="t in summaryTiles" :key="t.label" class="stat" :class="'tone-'+t.tone">
        <div class="stat-top"><span class="stat-label">{{t.label}}</span><span class="stat-icon"><component :is="t.icon" :size="15"/></span></div>
        <div class="stat-value" :class="{ 'is-text': t.text }">{{t.value}}</div>
        <div class="stat-sub">{{t.sub}}</div>
      </article>
    </section>

    <!-- 筛选工具条 -->
    <section class="toolbar" aria-label="筛选与导出">
      <form class="filter-form" @submit.prevent="load(1)" role="search" :aria-label="meta.title+'筛选'">
        <div class="field is-search">
          <label for="f-q">{{meta.searchLabel}}</label>
          <div class="control-wrap has-icon">
            <Search :size="15" aria-hidden="true"/>
            <input id="f-q" v-model="q" class="input" type="search" autocomplete="off" :placeholder="meta.searchHint" aria-label="按证券代码、名称或行业搜索"/>
          </div>
        </div>
        <div class="field">
          <label for="f-date">交易日</label>
          <div class="control-wrap"><input id="f-date" v-model="date" class="input" type="date" aria-label="按交易日筛选"/></div>
        </div>
        <div v-if="kind==='alert'" class="field">
          <label for="f-hit">命中方法</label>
          <div class="control-wrap has-caret">
            <select id="f-hit" v-model="hit" class="select" aria-label="按命中方法筛选">
              <option value="">全部方法</option>
              <option value="A">A 固定阈值</option>
              <option value="B">B 滚动 Z</option>
              <option value="C">C 孤立森林</option>
              <option value="=C">仅孤立森林</option>
              <option value="=ABC">三者共同</option>
            </select>
          </div>
        </div>
        <div class="field">
          <label for="f-status">复核状态</label>
          <div class="control-wrap has-caret">
            <select id="f-status" v-model="status" class="select" aria-label="按复核状态筛选">
              <option value="">全部状态</option>
              <option v-for="v in ['待复核','确认异动','正常波动','数据问题','公司事件','证据不足']" :key="v" :value="v">{{v}}</option>
            </select>
          </div>
        </div>
        <div class="filter-actions">
          <button type="submit" class="btn btn-primary" :aria-busy="loading"><Search :size="15"/>{{loading?'查询中…':'查询'}}</button>
          <button type="button" class="btn btn-secondary" @click="resetFilters"><RotateCcw :size="15"/>重置</button>
          <button type="button" class="btn btn-secondary" :disabled="exporting" :aria-busy="exporting" @click="download"><Download :size="15"/>{{exporting?'导出中…':'导出 CSV'}}</button>
        </div>
      </form>
      <div v-if="activeFilters.length" class="applied" aria-label="已应用的筛选条件">
        <span class="applied-label">已应用</span>
        <span v-for="f in activeFilters" :key="f.key" class="filter-chip"><span>{{f.label}}：{{f.value}}</span><button type="button" :aria-label="'移除筛选 '+f.label" @click="removeFilter(f.key)"><X :size="12"/></button></span>
        <button type="button" class="applied-clear" @click="resetFilters">全部清除</button>
      </div>
    </section>

    <!-- 列表 + 详情 -->
    <div class="workbench" :class="{'is-empty': !loading && !active}">
      <section class="panel list-panel" :class="{ 'is-loading': loading && rows.length }" aria-labelledby="queue-title" :aria-busy="loading">
        <div v-if="loading && rows.length" class="loading-line" aria-hidden="true"></div>
        <div class="panel-head">
          <div><p class="panel-kicker">{{meta.listKicker}}</p><h2 id="queue-title">{{meta.listTitle}}</h2></div>
          <span class="count-badge" aria-live="polite">{{loading&&!rows.length?'加载中…':total.toLocaleString()+' 条'}}</span>
        </div>

        <div v-if="!error && (rows.length || loading)" class="table-scroll" :class="{ 'is-skeleton': loading && !rows.length }">
          <table class="queue" :aria-label="meta.listTitle">
            <caption class="sr-only">{{meta.listTitle}}，共 {{total}} 条；使用 Tab 聚焦行并按 Enter 查看详情</caption>
            <thead>
              <tr>
                <th scope="col">证券</th>
                <th scope="col">交易日</th>
                <th v-if="kind!=='blind'" scope="col">{{kind==='quality'?'质量问题':'标记'}}</th>
                <th scope="col">状态</th>
                <th scope="col" class="col-chev"><span class="sr-only">查看详情</span></th>
              </tr>
            </thead>
            <tbody v-if="loading && !rows.length">
              <tr v-for="i in 7" :key="'sk'+i" class="skeleton-row" aria-hidden="true">
                <td><span class="skeleton" :style="{width:(70+i*4)+'%',height:'13px'}"></span><span class="skeleton" :style="{width:'38%',height:'10px',marginTop:'7px'}"></span></td>
                <td><span class="skeleton" style="width:78px;height:12px"></span></td>
                <td v-if="kind!=='blind'"><span class="skeleton" style="width:54px;height:20px;border-radius:999px"></span></td>
                <td><span class="skeleton" style="width:58px;height:20px;border-radius:999px"></span></td>
                <td></td>
              </tr>
            </tbody>
            <tbody v-else>
              <tr v-for="x in rows" :key="x.id" :class="{selected: active?.id===x.id}" tabindex="0" :aria-selected="active?.id===x.id" :aria-label="(x.name||x.code)+' '+x.daystr+' '+x.status+'，按回车查看详情'" @click="select(x)" @keydown.enter.prevent="select(x)" @keydown.space.prevent="select(x)">
                <td>
                  <div class="sec-cell"><span class="sec-name">{{x.name||'—'}}</span><span class="sec-code">{{x.code}}</span></div>
                </td>
                <td class="day-cell">{{x.daystr}}</td>
                <td v-if="kind==='alert'">
                  <span class="hit-set" :aria-label="'命中方法 '+hitLetters(x.hit).join(' ')">
                    <span v-for="ch in hitLetters(x.hit)" :key="ch" class="hit" :class="'hit-'+ch">{{ch}}</span>
                    <span v-if="!hitLetters(x.hit).length" class="dash">—</span>
                  </span>
                </td>
                <td v-else-if="kind==='quality'">
                  <span class="reason-chip sm" :class="reasonClass(x.d)" :title="reasonText(x.d)"><i></i>{{reasonShort(x.d)}}</span>
                </td>
                <td v-if="kind!=='blind'"><span class="status-chip" :class="'st-'+statusKey(x.status)"><i></i>{{x.status}}</span></td>
                <td v-else><span class="status-chip" :class="'st-'+statusKey(x.status)"><i></i>{{x.status}}</span></td>
                <td class="col-chev" aria-hidden="true"><ChevronRight :size="15"/></td>
              </tr>
            </tbody>
          </table>
        </div>

        <!-- 空态 / 错误态 -->
        <div v-if="error" class="empty-state error-state" role="alert">
          <div class="empty-icon"><CircleAlert :size="24"/></div>
          <h3>数据加载失败</h3><p>{{error}}</p>
          <button type="button" class="btn btn-primary" @click="load(page)"><RefreshCw :size="15"/>重试</button>
        </div>
        <div v-else-if="!loading && !rows.length" class="empty-state">
          <div class="empty-icon"><Inbox :size="24"/></div>
          <h3>{{meta.emptyTitle}}</h3><p>{{meta.emptyText}}</p>
          <button type="button" class="btn btn-primary" @click="resetFilters"><RotateCcw :size="15"/>清除全部筛选</button>
        </div>

        <div v-if="!error && total>0" class="pager" aria-label="分页">
          <span class="pager-info">第 <b>{{pageFrom}}–{{pageTo}}</b> 条 · 共 <b>{{total.toLocaleString()}}</b> 条 · 每页 {{PAGE_SIZE}} 条</span>
          <div class="pager-btns">
            <button type="button" class="pager-btn" :disabled="page<=1||loading" aria-label="上一页" @click="load(page-1)"><ChevronLeft :size="15"/>上一页</button>
            <span class="pager-page" aria-live="polite">{{page}} / {{pageCount}}</span>
            <button type="button" class="pager-btn" :disabled="page>=pageCount||loading" aria-label="下一页" @click="load(page+1)">下一页<ChevronRight :size="15"/></button>
          </div>
        </div>
      </section>

      <!-- 详情卡 -->
      <section v-if="active" class="panel detail-panel" aria-labelledby="detail-title" :aria-busy="detailLoading">
        <div class="detail-head">
          <div class="detail-title-wrap">
            <p class="panel-kicker">{{meta.detailKicker}}</p>
            <h2 id="detail-title">{{active.name||(kind==='quality'?'未命名证券':'—')}}<span class="code">{{active.code}}</span></h2>
            <div class="detail-sub">
              <span><CalendarDays :size="13"/>{{active.daystr}}</span>
              <span v-if="industryText"><Layers :size="13"/>{{industryText}}</span>
              <span v-if="kind==='alert'&&active.d?.board" class="mono">{{boardLabel(active.d.board)}}</span>
              <span v-if="kind==='quality'" class="mono">{{active.id}}</span>
            </div>
          </div>
          <span class="status-chip" :class="'st-'+statusKey(active.status)"><i></i>{{active.status}}</span>
        </div>

        <div class="detail-body">
          <!-- 告警 / 盲审：量化指标 -->
          <div v-if="kind!=='quality'" class="metric-grid">
            <div v-for="m in metricTiles" :key="m.label" class="metric">
              <span class="metric-label">{{m.label}}</span>
              <span class="metric-value" :class="m.tone">{{m.value}}</span>
              <span class="metric-sub">{{m.sub}}</span>
            </div>
          </div>

          <!-- 证据区 -->
          <div v-if="kind==='alert'" class="evidence-block">
            <div class="evidence-head">
              <h3><Activity :size="15"/>命中证据 <span class="ev-tag">{{active.d.event||'异常波动'}}</span></h3>
              <button type="button" class="btn btn-sm btn-brass" :disabled="scoring" :aria-busy="scoring" @click="score"><RefreshCw :size="13" :class="{spin:scoring}"/>{{scoring?'复算中…':'模型复算'}}</button>
            </div>
            <ul class="rule-list">
              <li v-for="r in methodRules" :key="r.key" :class="{'is-hit': hitLetters(active.hit).includes(r.key)}">
                <span class="hit" :class="'hit-'+r.key">{{r.key}}</span>
                <span class="rule-name">{{r.name}}</span><small>{{r.rule}}</small>
                <span class="rule-state">{{hitLetters(active.hit).includes(r.key)?'命中':'未命中'}}</span>
              </li>
            </ul>
            <p class="evidence-note"><Info :size="12"/>算法规则仅作复核线索，请结合公告与量价独立判断。</p>
          </div>

          <div v-else-if="kind==='blind'" class="evidence-block">
            <div class="evidence-head">
              <h3><ScanEye :size="15"/>量价证据</h3>
              <span class="blind-badge"><ScanEye :size="12"/>盲审模式 · 不展示算法命中标记</span>
            </div>
            <p class="evidence-text">{{active.d.evidence||'—'}}</p>
            <dl class="mini-facts">
              <div><dt>振幅</dt><dd>{{fmtPct(active.d.amplitude_pct)}}</dd></div>
              <div><dt>额比</dt><dd>{{fmtNum(active.d.amount_ratio)}}</dd></div>
              <div><dt>历史波动</dt><dd>{{fmtPct(active.d.hist_std_pct)}}</dd></div>
              <div><dt>复核提示</dt><dd>{{active.d.desk_check||'—'}}</dd></div>
            </dl>
          </div>

          <div v-else class="evidence-block quality-block">
            <div class="evidence-head">
              <h3><ShieldCheck :size="15"/>质量证据</h3>
              <span class="reason-chip" :class="reasonClass(qualityEvidence)" :title="'原始原因码：'+(qualityEvidence.reason||'')+'；原始证据：'+(qualityEvidence.evidence||'')"><i></i>{{reasonText(qualityEvidence)}}</span>
            </div>
            <p class="evidence-text">{{evidenceText(qualityEvidence)}}</p>
            <div class="disposition"><Info :size="14"/><span>{{qualityEvidence.disposition||'—'}}</span></div>
            <dl class="mini-facts">
              <div><dt>记录编号</dt><dd class="mono">{{qualityEvidence.record_id||'—'}}</dd></div>
              <div><dt>原始原因码</dt><dd class="mono">{{qualityEvidence.reason||'—'}}</dd></div>
              <div><dt>数据来源</dt><dd class="mono">{{qualityEvidence.source||'—'}}</dd></div>
              <div><dt>行号 / 位置</dt><dd>{{lineText(qualityEvidence)}}</dd></div>
            </dl>
          </div>

          <!-- 60 日 K 线 -->
          <div class="chart-block">
            <div class="chart-head">
              <span class="chart-title"><ChartNoAxesCombined :size="14"/>近 60 个可信交易日 <small>截至 {{active.daystr}}</small></span>
              <span class="chart-legend"><span><i class="lg-dot up"></i>涨</span><span><i class="lg-dot down"></i>跌</span><span><i class="lg-dot vol"></i>成交量</span></span>
            </div>
            <div ref="chart" id="price-chart" class="chart-canvas" :class="{ 'is-fetching': detailLoading, 'is-empty': historyEmpty }" role="img" :aria-label="(active.name||active.code)+' 截至 '+active.daystr+' 的近 60 个可信交易日 K 线与成交量图'"></div>
            <div v-if="historyEmpty && !detailLoading" class="chart-empty-inline"><Inbox :size="15"/>该证券在所选日期之前暂无可用行情序列</div>
            <div v-else-if="detailLoading" class="chart-loading-inline" role="status">正在读取行情序列…</div>
            <p class="chart-caption">{{kind==='quality'?'该记录为质量核对对象，价格序列仅作上下文参考。':'价格 / 成交量 · 数据口径为可信交易日行情快照。'}}</p>
          </div>

          <!-- 人工复核表单 -->
          <form class="review-form" @submit.prevent="save">
            <div class="form-head"><h3><ClipboardCheck :size="16"/>人工复核</h3><span class="rev-chip">版本 {{active.rev}}</span></div>
            <div class="field-vert">
              <label for="review-note">复核依据<span class="label-hint">必填 · 记录来源与判断逻辑</span><span class="char-count">{{note.length}} / 2000</span></label>
              <textarea id="review-note" v-model="note" class="textarea" maxlength="2000" rows="3" placeholder="记录依据、来源和判断…（例如：核对公告与量价数据后给出结论）"></textarea>
            </div>
            <div class="form-row">
              <div class="field-vert decision-field">
                <label for="review-decision">复核结论</label>
                <div class="control-wrap has-caret"><select id="review-decision" v-model="decision" class="select"><option v-for="v in decisions" :key="v" :value="v">{{v}}</option></select></div>
              </div>
              <button type="submit" class="btn btn-primary save-btn" :disabled="saving" :aria-busy="saving"><CircleCheck :size="15"/>{{saving?'保存中…':'保存结论'}}</button>
            </div>
            <p class="form-hint"><Info :size="12"/>保存后写入复核审计记录，并更新当前状态与版本号。</p>
          </form>

          <!-- 审计记录 -->
          <section class="audit" aria-labelledby="audit-title">
            <div class="audit-head"><h3 id="audit-title"><ClipboardCheck :size="16"/>审计记录</h3><span class="rev-chip">{{logs.length}} 条</span></div>
            <ol v-if="logs.length" class="audit-list">
              <li v-for="(l,i) in logs" :key="i" class="audit-item">
                <div class="audit-meta"><b>{{l.actor||'—'}}</b><span class="status-chip sm" :class="'st-'+statusKey(l.status)"><i></i>{{l.status||'—'}}</span><span class="audit-stamp">{{l.stamp||''}}</span></div>
                <p class="audit-note">{{l.note||'—'}}</p>
              </li>
            </ol>
            <p v-else-if="detailLoading" class="audit-empty" role="status">正在读取审计记录…</p>
            <p v-else class="audit-empty"><ClipboardCheck :size="15"/>尚无复核记录；保存结论后将在此显示审计轨迹。</p>
          </section>
        </div>
      </section>

      <section v-else-if="loading" class="panel detail-panel detail-skeleton" aria-hidden="true">
        <div class="detail-head"><div style="flex:1"><span class="skeleton" style="width:120px;height:10px"></span><span class="skeleton" style="width:56%;height:28px;margin-top:12px"></span><span class="skeleton" style="width:38%;height:12px;margin-top:12px"></span></div></div>
        <div class="detail-body">
          <div class="metric-grid"><span class="skeleton" v-for="i in 4" :key="i" style="height:72px;border-radius:10px"></span></div>
          <span class="skeleton" style="height:76px;border-radius:12px"></span>
          <span class="skeleton" style="height:226px;border-radius:12px"></span>
          <span class="skeleton" style="height:150px;border-radius:12px"></span>
        </div>
      </section>
    </div>
  </template>

  <footer class="site-footer">
    <div class="foot-brand"><span class="foot-mark" aria-hidden="true">◈</span><b>StockGuard</b><span>多源证券日行情治理与异常复核研究台</span></div>
    <div class="foot-meta"><span>数据快照 2022–2025</span><span class="foot-dot" aria-hidden="true">·</span><span>Hadoop 2.6.2 / Hive 2.1.0</span><span class="foot-dot" aria-hidden="true">·</span><span>课程设计演示 · 离线实验与实时遥测分离</span></div>
  </footer>
</main>
</template>

<style>
/* ==========================================================================
   App 壳层样式：header / hero / 摘要 / 工具条 / 列表详情 / 空态 / 响应式
   ========================================================================== */
.topbar{position:sticky;top:0;z-index:80;height:var(--header-h);background:linear-gradient(180deg,#134137 0%,#0F3D35 100%);color:#E9EFEA;border-top:3px solid #B8863B;border-bottom:1px solid rgba(243,231,210,.16);box-shadow:0 10px 26px -22px rgba(7,32,27,.95)}
.topbar-inner{max-width:1480px;height:100%;margin:0 auto;padding:0 32px;display:flex;align-items:center;gap:20px}
.brand{display:inline-flex;align-items:center;gap:11px;flex:none;color:#FFF9EB;text-decoration:none;border-radius:10px}
.brand-mark{width:36px;height:36px;flex:none}
.brand-text{display:flex;flex-direction:column;line-height:1;gap:4px}
.brand-name{font-family:var(--font-serif);font-weight:700;font-size:22px;letter-spacing:.01em;color:#FFF9EB}
.brand-sub{font:600 9px/1 var(--font-latin);letter-spacing:.18em;color:#AFC0B9;white-space:nowrap}
.mainnav{display:flex;align-items:center;gap:2px;margin-left:6px;min-width:0}
.nav-group{display:flex;align-items:center;gap:1px}
.nav-group+.nav-group{padding-left:10px;margin-left:10px;border-left:1px solid rgba(243,231,210,.16)}
.nav-group-label{font:600 10px/1 var(--font-ui);letter-spacing:.14em;color:#96ACA3;margin:0 5px 0 3px;white-space:nowrap}
.nav-link{position:relative;display:inline-flex;align-items:center;gap:6px;height:38px;padding:0 10px;border-radius:8px;color:#CDDAD4;font-size:13.5px;font-weight:500;white-space:nowrap;text-decoration:none;transition:background .16s var(--ease),color .16s var(--ease)}
.nav-link svg{opacity:.7;flex:none}
.nav-link:hover{color:#FFF9EB;background:rgba(243,231,210,.08)}
.nav-link.on{color:#FFF9EB;background:rgba(243,231,210,.12);box-shadow:inset 0 -2px 0 var(--brass-bright)}
.nav-link.on svg{opacity:1;color:var(--brass-light)}
.topbar-right{margin-left:auto;display:flex;align-items:center;gap:12px;flex:none}
.live-pill{display:inline-flex;align-items:center;gap:7px;height:32px;padding:0 11px;border-radius:999px;border:1px solid rgba(243,231,210,.2);background:rgba(4,22,19,.28);color:#E3ECE7;font-size:12px;font-weight:500;white-space:nowrap;text-decoration:none;transition:border-color .16s var(--ease),background .16s var(--ease)}
.live-pill:hover{border-color:rgba(243,231,210,.45);background:rgba(4,22,19,.42)}
.live-dot{width:7px;height:7px;flex:none;border-radius:50%;background:#62D6C2;box-shadow:0 0 0 3px rgba(98,214,194,.16);animation:live-pulse 2.8s ease-out infinite}
.live-pill.is-warn .live-dot{background:#E9BD72;box-shadow:0 0 0 3px rgba(233,189,114,.16);animation:none}
.live-pill.is-down .live-dot{background:#FF9A94;box-shadow:0 0 0 3px rgba(255,154,148,.18);animation:none}
.live-pill.is-loading .live-dot{background:#A9BDB5;animation:none}
.live-extra{color:#A9BDB5;font-size:11.5px}
.user-chip{display:inline-flex;align-items:center;gap:8px;min-width:0}
.user-avatar{width:30px;height:30px;flex:none;border-radius:50%;display:grid;place-items:center;background:var(--brass-soft);color:#5B3C0C;font:700 15px/1 Georgia,var(--font-serif)}
.user-meta{display:flex;flex-direction:column;line-height:1.15;gap:2px}
.user-name{font-size:13px;font-weight:600;color:#F3F6F2;max-width:120px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.user-role{font-size:10px;color:#A9BDB5;letter-spacing:.04em;white-space:nowrap}
.menu-btn{display:none;align-items:center;justify-content:center;width:40px;height:40px;border-radius:9px;border:1px solid rgba(243,231,210,.25);background:rgba(243,231,210,.07);color:#F3E7D2}
.menu-btn:hover{background:rgba(243,231,210,.14)}

.mobile-drawer{position:fixed;left:0;right:0;top:var(--header-h);bottom:0;z-index:75;background:var(--paper);background-image:radial-gradient(rgba(20,37,31,.035) 0.7px,transparent 0.7px);background-size:22px 22px;overflow-y:auto;padding:14px 16px 36px;box-shadow:0 24px 40px -20px rgba(7,32,27,.5)}
.drawer-enter-active,.drawer-leave-active{transition:opacity .18s var(--ease),transform .18s var(--ease)}
.drawer-enter-from,.drawer-leave-to{opacity:0;transform:translateY(-8px)}
.drawer-status{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px 4px 14px;border-bottom:1px solid var(--hairline)}
.drawer-status .live-pill{color:var(--ink);background:var(--surface);border-color:var(--hairline)}
.drawer-status .live-extra{color:var(--muted)}
.drawer-user{display:inline-flex;align-items:center;gap:8px;font-size:13px;font-weight:600;color:var(--ink)}
.drawer-user .user-avatar{width:28px;height:28px;background:var(--forest);color:var(--brass-light);font-size:13px}
.drawer-group{padding:16px 0 4px}
.drawer-label{margin:0 0 6px 4px;font:600 10.5px/1.2 var(--font-latin);letter-spacing:.16em;color:var(--brass-deep);text-transform:uppercase}
.drawer-link{display:flex;align-items:center;gap:11px;min-height:54px;padding:8px 10px;border-radius:11px;color:var(--ink);text-decoration:none;border:1px solid transparent}
.drawer-link+.drawer-link{margin-top:3px}
.drawer-link:hover{background:var(--surface);border-color:var(--hairline)}
.drawer-link.on{background:var(--forest);color:#FFF9EB;border-color:var(--forest)}
.drawer-icon{width:34px;height:34px;flex:none;display:grid;place-items:center;border-radius:9px;background:var(--surface);border:1px solid var(--hairline);color:var(--forest)}
.drawer-link.on .drawer-icon{background:rgba(243,231,210,.14);border-color:rgba(243,231,210,.24);color:var(--brass-light)}
.drawer-link-text{display:flex;flex-direction:column;gap:2px;min-width:0;flex:1}
.drawer-link-text b{font-size:14px;font-weight:600}
.drawer-link-text small{font-size:11.5px;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.drawer-link.on .drawer-link-text small{color:#C9D8D2}
.drawer-chev{color:var(--muted);flex:none}
.drawer-link.on .drawer-chev{color:var(--brass-light)}
.drawer-foot{margin:18px 4px 0;font-size:11.5px;color:var(--muted)}

.shell{max-width:1480px;margin:0 auto;padding:0 32px;outline:none}
.page-loading{display:flex;flex-direction:column;padding:26px 0}
.loading-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-top:20px;width:100%}
.skeleton{display:block;border-radius:6px;background:linear-gradient(90deg,#EAE5DA 25%,#F7F4ED 37%,#EAE5DA 63%);background-size:400% 100%;animation:shimmer 1.5s ease infinite}

/* ---------- Hero ---------- */
.hero{display:flex;align-items:flex-end;justify-content:space-between;gap:32px;padding:26px 0 22px;margin-bottom:18px;border-bottom:1px solid var(--hairline);position:relative}
.hero::after{content:"";position:absolute;left:0;bottom:-1px;width:64px;height:2px;background:var(--brass)}
.hero-copy{min-width:0}
.eyebrow{display:flex;align-items:center;gap:10px;margin:0 0 11px;font:600 11px/1.35 var(--font-latin);letter-spacing:.16em;text-transform:uppercase;color:var(--brass-deep)}
.eyebrow::before{content:"";width:22px;height:1px;flex:none;background:var(--brass)}
.hero h1{font-family:var(--font-serif);font-weight:700;font-size:clamp(34px,3.2vw,46px);line-height:1.12;letter-spacing:.015em;color:var(--ink);margin:0}
.hero-lead{margin:11px 0 0;max-width:72ch;font-size:14.5px;line-height:1.75;color:var(--muted)}
.hero-meta{display:flex;flex-wrap:wrap;gap:7px 18px;list-style:none;margin:14px 0 0;padding:0;font-size:12.5px;color:var(--ink-2)}
.hero-meta li{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.hero-meta svg{color:var(--forest-bright);flex:none}
.meta-sep{color:var(--hairline-strong);margin:0 2px}
.hero-folio{flex:none;min-width:150px;border-left:2px solid var(--brass);padding:2px 0 2px 18px;text-align:left}
.hero-folio>span{display:block;font:600 10px/1.2 var(--font-latin);letter-spacing:.16em;color:var(--muted);text-transform:uppercase}
.hero-folio strong{display:block;font:700 46px/1.05 var(--font-num);color:var(--forest);margin:6px 0 4px;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.hero-folio small{display:block;font-size:12px;color:var(--muted);line-height:1.5}
.hero-folio-state strong{font-size:40px;font-family:var(--font-serif)}
.hero-folio-state strong.state-ok{color:var(--ok)}
.hero-folio-state strong.state-warn{color:var(--warn)}
.hero-folio-state strong.state-down{color:var(--danger)}
.hero-folio-state strong.state-loading{color:var(--muted)}
.hero-compact{padding:10px 0 9px;margin-bottom:11px}
.hero-compact::after{width:52px}
.hero-compact .eyebrow{margin-bottom:6px}
.hero-compact h1{font-size:clamp(29px,2.5vw,34px)}
.hero-compact .hero-lead{margin-top:5px;font-size:13px;line-height:1.6;max-width:1180px}
.hero-compact .hero-meta{margin-top:7px;font-size:12px}
.hero-compact .hero-folio{padding-left:16px;padding-top:0;padding-bottom:0}
.hero-compact .hero-folio strong{font-size:30px;margin:3px 0 2px}
.hero-compact .hero-folio small{font-size:11.5px}

/* ---------- 统计摘要 ---------- */
.summary{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:12px;margin-bottom:12px}
.stat{position:relative;background:var(--surface);border:1px solid var(--hairline);border-radius:var(--r-card);padding:14px 16px 13px;box-shadow:var(--shadow-1);min-width:0;overflow:hidden;--accent:var(--forest)}
.stat::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--accent)}
.stat.tone-brass{--accent:var(--brass)}
.stat.tone-forest{--accent:var(--forest-bright)}
.stat.tone-blue{--accent:var(--b)}
.stat.tone-slate{--accent:var(--slate)}
.stat-top{display:flex;align-items:center;justify-content:space-between;gap:8px}
.stat-label{font-size:12px;font-weight:600;color:var(--muted);letter-spacing:.02em}
.stat-icon{width:28px;height:28px;flex:none;display:grid;place-items:center;border-radius:8px;background:var(--surface-2);border:1px solid var(--hairline);color:var(--accent)}
.stat-value{font:700 clamp(25px,2.2vw,32px)/1.1 var(--font-num);color:var(--ink);margin:8px 0 4px;font-variant-numeric:tabular-nums;letter-spacing:-.01em}
.stat-value.is-text{font-family:var(--font-ui);font-size:17px;font-weight:700;line-height:1.4;letter-spacing:0;margin:11px 0 7px;display:flex;flex-wrap:wrap;gap:2px 10px}
.stat-sub{font-size:11.5px;color:var(--muted);line-height:1.5}

/* ---------- 筛选工具条 ---------- */
.toolbar{background:var(--surface);border:1px solid var(--hairline);border-radius:var(--r-card);padding:13px 16px 12px;box-shadow:var(--shadow-1);margin-bottom:12px}
.filter-form{display:flex;flex-wrap:wrap;align-items:flex-end;gap:11px}
.field{display:flex;flex-direction:column;gap:6px;min-width:0;flex:1 1 136px}
.field.is-search{flex:2.2 1 250px}
.field>label,.field-vert>label{display:flex;align-items:center;gap:6px;font-size:11.5px;font-weight:600;letter-spacing:.03em;color:var(--muted);line-height:1.2}
.control-wrap{position:relative;display:flex;align-items:center;min-width:0}
.control-wrap>svg{position:absolute;left:11px;color:var(--muted);pointer-events:none;z-index:1}
.control-wrap.has-caret::after{content:"";position:absolute;right:13px;top:50%;width:6px;height:6px;border-right:1.6px solid var(--muted);border-bottom:1.6px solid var(--muted);transform:translateY(-70%) rotate(45deg);pointer-events:none}
.input,.select{width:100%;height:42px;min-width:0;border:1px solid var(--hairline-strong);border-radius:var(--r-ctl);background:var(--surface-2);color:var(--ink);font:14px/1.2 var(--font-ui);padding:0 12px;transition:border-color .15s var(--ease),background .15s var(--ease),box-shadow .15s var(--ease);appearance:none;-webkit-appearance:none}
.control-wrap.has-icon .input{padding-left:34px}
.control-wrap.has-caret .select{padding-right:32px;cursor:pointer}
.input::placeholder{color:#79857F}
.input:hover,.select:hover{border-color:#A9A293;background:#fff}
.input:focus,.select:focus{border-color:var(--forest-bright);background:#fff;box-shadow:0 0 0 3px rgba(11,107,92,.15)}
.input:focus-visible,.select:focus-visible{outline:2px solid var(--focus);outline-offset:1px}
.input[type=search]::-webkit-search-cancel-button{cursor:pointer}
.input[type=date]{font-family:var(--font-ui);font-variant-numeric:tabular-nums}
.filter-actions{display:flex;align-items:center;gap:7px;margin-left:auto;flex:none}
.filter-actions .btn{min-height:42px;padding:0 14px}
.applied{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:11px;padding-top:10px;border-top:1px dashed var(--hairline)}
.applied-label{font-size:11.5px;color:var(--muted);font-weight:600}
.filter-chip{display:inline-flex;align-items:center;gap:5px;height:27px;padding:0 5px 0 10px;border-radius:999px;border:1px solid var(--hairline);background:var(--surface-2);font-size:12px;color:var(--ink-2)}
.filter-chip button{display:grid;place-items:center;width:19px;height:19px;border:0;border-radius:50%;background:transparent;color:var(--muted);padding:0}
.filter-chip button:hover{background:var(--paper-3);color:var(--ink)}
.applied-clear{border:0;background:transparent;color:var(--forest-bright);font:600 12px var(--font-ui);padding:4px 6px;border-radius:6px;text-decoration:underline;text-underline-offset:3px}

/* ---------- 工作台 ---------- */
.workbench{display:grid;grid-template-columns:minmax(0,1.04fr) minmax(0,1fr);gap:14px;align-items:start}
.workbench.is-empty{grid-template-columns:minmax(0,1fr)}
.panel{background:var(--surface);border:1px solid var(--hairline);border-radius:var(--r-card);box-shadow:var(--shadow-1);min-width:0}
.list-panel{position:relative;display:flex;flex-direction:column;min-height:600px;overflow:hidden}
.loading-line{position:absolute;left:0;right:0;top:0;height:2px;z-index:4;overflow:hidden;background:var(--brass-soft)}
.loading-line::after{content:"";position:absolute;left:-40%;top:0;width:40%;height:100%;background:var(--brass);animation:load-slide 1.1s ease-in-out infinite}
@keyframes load-slide{to{left:100%}}
.panel-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:16px 20px 12px}
.panel-kicker{margin:0 0 5px;font:600 10px/1.2 var(--font-latin);letter-spacing:.16em;text-transform:uppercase;color:var(--brass-deep)}
.panel-head h2{margin:0;font-family:var(--font-serif);font-weight:700;font-size:21px;line-height:1.25;letter-spacing:.01em;color:var(--ink)}
.count-badge{flex:none;display:inline-flex;align-items:center;height:28px;padding:0 10px;border-radius:999px;background:var(--surface-2);border:1px solid var(--hairline);font:600 12px/1 var(--font-latin);color:var(--ink-2);white-space:nowrap;font-variant-numeric:tabular-nums}
.table-scroll{overflow:auto;max-height:594px;border-top:1px solid var(--hairline);border-bottom:1px solid var(--hairline);scrollbar-gutter:stable}
.queue{width:100%;border-collapse:separate;border-spacing:0;text-align:left;font-size:13.5px;min-width:480px}
.queue thead th{position:sticky;top:0;z-index:3;background:var(--surface-2);color:var(--muted);font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;padding:10px 12px;border-bottom:1px solid var(--hairline);white-space:nowrap}
.queue thead th:first-child{padding-left:20px}
.queue tbody tr{cursor:pointer;outline-offset:-2px;transition:background .12s var(--ease)}
.queue tbody td{padding:11px 12px;border-bottom:1px solid #EEEAE1;vertical-align:middle;color:var(--ink-2)}
.queue tbody td:first-child{padding-left:20px}
.queue tbody tr:last-child td{border-bottom:0}
.queue tbody tr:hover{background:#FAF7EF}
.queue tbody tr.selected{background:#F1F5F1;box-shadow:inset 3px 0 0 var(--brass)}
.queue tbody tr:focus-visible{outline:2px solid var(--focus);outline-offset:-2px;background:#F3F8F5}
.queue tbody tr.skeleton-row{cursor:default}
.queue tbody tr.skeleton-row:hover{background:transparent}
.sec-cell{display:flex;flex-direction:column;gap:3px;min-width:0}
.sec-name{font-size:14px;font-weight:600;color:var(--ink);line-height:1.3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:210px}
.sec-code{font:500 11.5px/1.2 var(--font-mono);color:var(--muted);letter-spacing:.02em}
.day-cell{font-variant-numeric:tabular-nums;color:var(--ink-2);white-space:nowrap;font-size:13px}
.col-chev{width:28px;padding-left:2px!important;padding-right:10px!important;color:#A8A192;text-align:right}
.queue tbody tr.selected .col-chev{color:var(--brass-deep)}
.dash{color:var(--muted)}
.hit-set{display:inline-flex;gap:3px;align-items:center}
.hit{display:inline-grid;place-items:center;width:21px;height:21px;border-radius:5px;font:700 10.5px/1 var(--font-latin);letter-spacing:0;border:1px solid transparent;flex:none}
.hit-A{background:var(--a-soft);color:var(--a-ink);border-color:var(--a-line)}
.hit-B{background:var(--b-soft);color:var(--b-ink);border-color:var(--b-line)}
.hit-C{background:var(--c-soft);color:var(--c-ink);border-color:var(--c-line)}
.status-chip{display:inline-flex;align-items:center;gap:5px;height:24px;padding:0 9px;border-radius:999px;font-size:11.5px;font-weight:600;white-space:nowrap;border:1px solid transparent;line-height:1}
.status-chip i{width:5px;height:5px;border-radius:50%;background:currentColor;flex:none}
.status-chip.sm{height:21px;padding:0 7px;font-size:10.5px}
.st-pending{background:var(--brass-soft);color:var(--a-ink);border-color:var(--a-line)}
.st-danger{background:var(--danger-soft);color:var(--danger);border-color:#EBC6C9}
.st-ok{background:var(--ok-soft);color:var(--ok);border-color:#C5DFD3}
.st-info{background:var(--b-soft);color:var(--b-ink);border-color:var(--b-line)}
.st-slate{background:var(--slate-soft);color:var(--slate);border-color:#D3DEDC}
.st-muted{background:var(--surface-3);color:var(--muted);border-color:var(--hairline)}
.reason-chip{display:inline-flex;align-items:center;gap:6px;height:25px;padding:0 10px;border-radius:999px;font-size:12px;font-weight:600;white-space:nowrap;border:1px solid transparent}
.reason-chip i{width:6px;height:6px;border-radius:50%;background:currentColor;flex:none}
.reason-chip.sm{height:23px;padding:0 8px;font-size:11px;gap:5px}
.reason-chip.warn{background:var(--warn-soft);color:var(--warn);border-color:#EAD3AE}
.reason-chip.bad{background:var(--danger-soft);color:var(--danger);border-color:#EBC6C9}
.reason-chip.muted{background:var(--surface-3);color:var(--muted);border-color:var(--hairline)}

.pager{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;padding:12px 18px;margin-top:auto}
.pager-info{font-size:12px;color:var(--muted);font-variant-numeric:tabular-nums}
.pager-info b{color:var(--ink);font-weight:600}
.pager-btns{display:flex;align-items:center;gap:4px}
.pager-btn{display:inline-flex;align-items:center;justify-content:center;gap:3px;height:36px;padding:0 10px;border-radius:8px;border:1px solid var(--hairline-strong);background:var(--surface);color:var(--ink);font:600 12.5px/1 var(--font-ui);white-space:nowrap;transition:border-color .15s,color .15s,background .15s}
.pager-btn:hover:not(:disabled){border-color:var(--forest);color:var(--forest);background:var(--surface-2)}
.pager-btn:disabled{opacity:.4;cursor:not-allowed}
.pager-page{min-width:54px;text-align:center;font:600 12.5px/1 var(--font-latin);color:var(--ink-2);font-variant-numeric:tabular-nums;padding:0 4px}

.empty-state{display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;padding:54px 24px 58px;flex:1}
.empty-icon{width:54px;height:54px;display:grid;place-items:center;border-radius:50%;border:1px dashed var(--hairline-strong);background:var(--surface-2);color:var(--brass);margin-bottom:12px}
.empty-state h3{margin:0;font-family:var(--font-serif);font-size:21px;font-weight:700;color:var(--ink)}
.empty-state p{margin:6px 0 16px;max-width:380px;font-size:13px;line-height:1.7;color:var(--muted)}
.error-state .empty-icon{color:var(--danger);border-color:#E2BFC1;background:var(--danger-soft)}

/* ---------- 详情卡 ---------- */
.detail-panel{position:sticky;top:calc(var(--header-h) + 14px);overflow:hidden}
.detail-head{display:flex;align-items:flex-start;justify-content:space-between;gap:12px;padding:16px 20px 13px;border-bottom:1px solid var(--hairline);background:linear-gradient(180deg,#FDFCF8,#FFFFFF)}
.detail-title-wrap{min-width:0}
.detail-head h2{margin:2px 0 4px;font-family:var(--font-serif);font-weight:700;font-size:27px;line-height:1.2;letter-spacing:.01em;color:var(--ink);overflow-wrap:anywhere}
.detail-head h2 .code{font:600 13.5px/1 var(--font-mono);letter-spacing:.02em;color:var(--muted);margin-left:9px;vertical-align:middle;white-space:nowrap}
.detail-sub{display:flex;flex-wrap:wrap;align-items:center;gap:4px 12px;margin-top:5px;font-size:12px;color:var(--muted)}
.detail-sub>span{display:inline-flex;align-items:center;gap:4px;min-width:0}
.detail-sub svg{flex:none;color:var(--brass)}
.mono{font-family:var(--font-mono);font-size:11.5px;letter-spacing:.01em}
.detail-body{padding:15px 20px 20px;display:flex;flex-direction:column;gap:14px}
.metric-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}
.metric{background:var(--surface-2);border:1px solid var(--hairline);border-radius:10px;padding:9px 10px 8px;min-width:0}
.metric-label{display:block;font-size:10.5px;font-weight:600;letter-spacing:.04em;color:var(--muted);margin-bottom:3px}
.metric-value{display:block;font:700 20px/1.12 var(--font-num);letter-spacing:-.01em;color:var(--ink);font-variant-numeric:tabular-nums;white-space:nowrap}
.metric-value.up{color:var(--up)}
.metric-value.down{color:var(--down)}
.metric-sub{display:block;margin-top:3px;font-size:10px;color:var(--muted);line-height:1.35;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}

.evidence-block{border:1px solid var(--hairline);border-radius:12px;padding:11px 13px 12px;background:var(--surface)}
.evidence-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-bottom:8px}
.evidence-head h3{display:flex;align-items:center;gap:6px;margin:0;font-size:13px;font-weight:700;color:var(--ink);letter-spacing:.01em}
.evidence-head h3 svg{color:var(--brass)}
.ev-tag{margin-left:3px;padding:2px 7px;border-radius:6px;background:var(--danger-soft);color:var(--danger);font-size:11px;font-weight:600}
.rule-list{list-style:none;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:6px;margin:0 0 8px;padding:0}
.rule-list li{display:flex;flex-wrap:wrap;align-items:center;align-content:center;gap:4px 6px;min-width:0;min-height:42px;padding:6px 8px;border-radius:9px;border:1px solid var(--hairline);background:var(--surface-2);list-style:none}
.rule-list li.is-hit{background:#fff;border-color:var(--hairline-strong);box-shadow:var(--shadow-1)}
.rule-name{font-size:11.5px;font-weight:600;color:var(--ink);white-space:nowrap}
.rule-list small{font:500 10.5px/1.3 var(--font-mono);color:var(--muted);white-space:nowrap}
.rule-state{margin-left:auto;font-size:10.5px;font-weight:600;color:var(--muted);white-space:nowrap}
.rule-list li.is-hit .rule-state{color:var(--ok)}
.evidence-note{display:flex;align-items:center;gap:5px;margin:0;font-size:11px;line-height:1.5;color:var(--muted)}
.evidence-note svg{flex:none}
.evidence-text{margin:0 0 9px;font-size:13px;line-height:1.75;color:var(--ink-2);overflow-wrap:anywhere}
.blind-badge{display:inline-flex;align-items:center;gap:4px;font-size:10.5px;font-weight:600;color:var(--b-ink);background:var(--b-soft);border:1px solid var(--b-line);border-radius:999px;padding:3px 8px;white-space:nowrap}
.disposition{display:flex;align-items:flex-start;gap:6px;margin:0 0 9px;padding:8px 10px;border-radius:9px;background:var(--brass-soft);border:1px solid var(--a-line);font-size:12px;line-height:1.6;color:var(--a-ink)}
.disposition svg{flex:none;margin-top:2px}
.mini-facts{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1px;margin:0;border:1px solid var(--hairline);border-radius:9px;overflow:hidden;background:var(--hairline)}
.mini-facts>div{display:flex;align-items:baseline;justify-content:space-between;gap:8px;padding:6px 9px;background:var(--surface-2);min-width:0}
.mini-facts dt{flex:none;font-size:10.5px;color:var(--muted);white-space:nowrap}
.mini-facts dd{margin:0;font-size:12px;font-weight:600;color:var(--ink-2);text-align:right;overflow-wrap:anywhere;line-height:1.45}
.mini-facts dd.mono{font-weight:500;font-size:11px}

.chart-block{border:1px solid var(--hairline);border-radius:12px;background:var(--surface-2);padding:10px 10px 7px}
.chart-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:0 3px 4px}
.chart-title{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;color:var(--ink-2);white-space:nowrap}
.chart-title svg{color:var(--brass)}
.chart-title small{font-weight:500;color:var(--muted);font-size:11px;margin-left:2px}
.chart-legend{display:inline-flex;align-items:center;gap:9px;font-size:10.5px;color:var(--muted);white-space:nowrap}
.chart-legend>span{display:inline-flex;align-items:center;gap:3px}
.lg-dot{display:inline-block;width:7px;height:7px;border-radius:2px}
.lg-dot.up{background:var(--up)}
.lg-dot.down{background:var(--down)}
.lg-dot.vol{background:#8FA8A1}
.chart-canvas{width:100%;height:206px;transition:opacity .18s var(--ease)}
.chart-canvas.is-fetching{opacity:.42}
.chart-loading-inline,.chart-empty-inline{display:flex;align-items:center;justify-content:center;gap:6px;font-size:11.5px;color:var(--muted);padding:2px 0 4px}
.chart-empty-inline{color:var(--muted)}
.chart-caption{margin:4px 3px 0;font-size:10.5px;color:var(--muted);line-height:1.5}

.review-form{border-top:1px solid var(--hairline);padding-top:13px}
.form-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px}
.form-head h3,.audit-head h3{display:flex;align-items:center;gap:6px;margin:0;font-family:var(--font-serif);font-size:17px;font-weight:700;color:var(--ink)}
.form-head h3 svg,.audit-head h3 svg{color:var(--brass)}
.rev-chip{display:inline-flex;align-items:center;height:23px;padding:0 8px;border-radius:999px;border:1px solid var(--hairline);background:var(--surface-2);font:600 11px/1 var(--font-latin);color:var(--muted);white-space:nowrap;font-variant-numeric:tabular-nums}
.field-vert{display:flex;flex-direction:column;gap:5px;margin-bottom:9px;min-width:0}
.field-vert>label{justify-content:flex-start}
.label-hint{font-weight:500;color:var(--muted);font-size:11px}
.char-count{margin-left:auto;font:500 10.5px/1 var(--font-latin);color:var(--muted);font-variant-numeric:tabular-nums}
.textarea{width:100%;min-height:82px;resize:vertical;border:1px solid var(--hairline-strong);border-radius:var(--r-ctl);background:var(--surface-2);color:var(--ink);font:13.5px/1.65 var(--font-ui);padding:9px 11px;transition:border-color .15s,background .15s,box-shadow .15s}
.textarea::placeholder{color:#79857F}
.textarea:hover{border-color:#A9A293;background:#fff}
.textarea:focus{border-color:var(--forest-bright);background:#fff;box-shadow:0 0 0 3px rgba(11,107,92,.15);outline:2px solid var(--focus);outline-offset:1px}
.form-row{display:flex;align-items:flex-end;gap:8px;flex-wrap:wrap}
.form-row .decision-field{flex:1 1 150px;margin-bottom:0}
.save-btn{flex:none;min-height:42px;padding:0 18px}
.form-hint{display:flex;align-items:center;gap:5px;margin:8px 0 0;font-size:10.5px;line-height:1.5;color:var(--muted)}
.form-hint svg{flex:none}

.audit{border-top:1px solid var(--hairline);padding-top:13px}
.audit-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:9px}
.audit-list{list-style:none;display:flex;flex-direction:column;gap:7px;margin:0;padding:0}
.audit-item{position:relative;padding:8px 10px 8px 21px;border:1px solid var(--hairline);border-radius:10px;background:var(--surface-2)}
.audit-item::before{content:"";position:absolute;left:9px;top:13px;width:6px;height:6px;border-radius:50%;background:var(--brass)}
.audit-meta{display:flex;flex-wrap:wrap;align-items:center;gap:4px 7px;font-size:11.5px}
.audit-meta b{font-size:11.5px;color:var(--ink);font-weight:700}
.audit-stamp{margin-left:auto;font:500 10.5px/1 var(--font-latin);color:var(--muted);font-variant-numeric:tabular-nums}
.audit-note{margin:5px 0 0;font-size:12.5px;line-height:1.65;color:var(--ink-2);overflow-wrap:anywhere}
.audit-empty{display:flex;align-items:center;gap:6px;margin:0;padding:12px 12px;border:1px dashed var(--hairline-strong);border-radius:10px;background:var(--surface-2);font-size:12px;line-height:1.6;color:var(--muted)}
.audit-empty svg{flex:none;color:var(--brass)}
.detail-skeleton .detail-body{gap:12px}
.detail-skeleton .skeleton{display:block}

/* ---------- 页脚 ---------- */
.site-footer{display:flex;align-items:center;justify-content:space-between;gap:12px 24px;flex-wrap:wrap;margin-top:30px;padding:18px 0 26px;border-top:1px solid var(--hairline);font-size:11.5px;color:var(--muted)}
.foot-brand{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
.foot-mark{color:var(--brass)}
.foot-brand b{font-family:var(--font-serif);font-size:14px;color:var(--ink);letter-spacing:.01em}
.foot-meta{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.foot-dot{color:var(--hairline-strong)}

/* ---------- 响应式 ---------- */
@media(max-width:1280px){
  .topbar-inner{padding:0 24px;gap:12px}
  .shell{padding:0 24px}
  .nav-group-label{display:none}
  .nav-group+.nav-group{padding-left:6px;margin-left:6px}
  .nav-link{padding:0 9px;gap:5px}
  .live-extra{display:none}
}
@media(max-width:1120px){
  :root{--header-h:58px}
  .topbar-inner{padding:0 18px;gap:10px}
  .mainnav{display:none}
  .menu-btn{display:inline-flex}
  .user-meta{display:none}
  .topbar-right{gap:8px}
  .brand-sub{display:none}
  .brand-name{font-size:21px}
  .brand-mark{width:32px;height:32px}
  .shell{padding:0 20px}
}
@media(max-width:960px){
  .workbench{grid-template-columns:minmax(0,1fr)}
  .workbench.is-empty{grid-template-columns:minmax(0,1fr)}
  .detail-panel{position:static}
  .list-panel{min-height:0}
  .table-scroll{max-height:440px}
  .detail-head{padding:14px 16px 12px}
  .detail-body{padding:13px 16px 18px}
  .summary{grid-template-columns:repeat(2,minmax(0,1fr))}
  .hero{align-items:flex-start}
}
@media(max-width:760px){
  .shell{padding:0 14px}
  .hero{flex-direction:column;align-items:stretch;gap:12px;padding:18px 0 14px;margin-bottom:14px}
  .hero h1{font-size:31px}
  .hero-lead{font-size:13.5px;line-height:1.7;margin-top:8px}
  .hero-meta{gap:6px 12px;font-size:11.5px;margin-top:11px}
  .hero-meta li{white-space:normal}
  .hero-folio{border-left:0;border-top:1px solid var(--hairline);padding:10px 0 0;min-width:0;display:flex;align-items:baseline;flex-wrap:wrap;gap:4px 10px}
  .hero-folio>span{width:100%;margin-bottom:1px}
  .hero-folio strong{font-size:29px;margin:0}
  .hero-folio small{margin:0}
  .hero-compact{padding:16px 0 13px}
  .hero-compact h1{font-size:29px}
  .hero-compact .hero-folio strong{font-size:27px}
  .summary{gap:8px}
  .stat{padding:11px 12px 10px;border-radius:12px}
  .stat-icon{width:25px;height:25px}
  .stat-value{font-size:25px;margin:6px 0 3px}
  .stat-value.is-text{font-size:14.5px;margin:8px 0 5px;gap:1px 8px}
  .stat-sub{font-size:10.5px}
  .toolbar{padding:11px 12px 10px;border-radius:12px}
  .filter-form{gap:9px}
  .field{flex:1 1 calc(50% - 5px)}
  .field.is-search{flex:1 1 100%}
  .filter-actions{flex:1 1 100%;margin-left:0;gap:6px}
  .filter-actions .btn{flex:1 1 0;padding:0 10px;min-height:42px}
  .panel-head{padding:13px 14px 10px}
  .panel-head h2{font-size:19px}
  .queue{min-width:330px}
  .queue .col-chev{display:none}
  .queue thead th{padding:9px 7px}
  .queue tbody td{padding:10px 7px}
  .queue thead th:first-child{padding-left:13px}
  .queue tbody td:first-child{padding-left:13px}
  .sec-name{max-width:126px;font-size:13.5px}
  .day-cell{font-size:12.5px}
  .table-scroll{max-height:390px}
  .pager{padding:10px 12px}
  .pager-info{font-size:11px;flex:1 1 100%}
  .pager-btns{flex:1 1 100%;justify-content:space-between}
  .metric-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
  .metric-value{font-size:20px}
  .detail-head h2{font-size:24px}
  .rule-list{grid-template-columns:minmax(0,1fr)}
  .rule-list li{padding:6px 9px}
  .chart-canvas{height:190px}
  .mini-facts{grid-template-columns:minmax(0,1fr)}
  .form-row .decision-field{flex:1 1 100%}
  .save-btn{flex:1 1 100%}
  .empty-state{padding:40px 16px 44px}
  .site-footer{margin-top:22px;padding:14px 0 22px;flex-direction:column;align-items:flex-start}
  .loading-grid{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:400px){
  .topbar-inner{padding:0 12px;gap:6px}
  .brand{gap:8px}
  .brand-name{font-size:19px}
  .brand-mark{width:29px;height:29px}
  .live-pill{height:30px;padding:0 9px;gap:5px;font-size:11px}
  .topbar-right{gap:6px}
  .user-avatar{width:27px;height:27px;font-size:13px}
  .menu-btn{width:36px;height:36px}
  .summary{grid-template-columns:repeat(2,minmax(0,1fr))}
  .stat-label{font-size:11px}
  .stat-value{font-size:23px}
}
</style>

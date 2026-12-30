<script setup>
import {ref,computed,onMounted,onBeforeUnmount,watch} from 'vue'
import {
  Pause,Play,RefreshCw,Server,Activity,Database,Cpu,ArrowUpRight,Network,Clock,
  HardDrive,MemoryStick,Boxes,Terminal,ChevronRight,Layers,ShieldCheck,Inbox,CircleAlert,Info
} from 'lucide-vue-next'

const props=defineProps({data:{type:Object,default:()=>({})},refreshing:{type:Boolean,default:false}})
const emit=defineEmits(['refresh','check'])

/* ---------- 动效偏好 / 时钟 ---------- */
const pause=ref(false)
try{pause.value=localStorage.sgMotion==='off'||window.matchMedia('(prefers-reduced-motion: reduce)').matches}catch{}
function toggle(){pause.value=!pause.value;try{localStorage.sgMotion=pause.value?'off':'on'}catch{}}
const nowMs=ref(Date.now());let timer
onMounted(()=>{timer=setInterval(()=>{nowMs.value=Date.now()},1000)})
onBeforeUnmount(()=>clearInterval(timer))
const nowSec=computed(()=>Math.floor(nowMs.value/1000))
const chosen=ref('slave1')

/* ---------- 数据规整（对旧 cluster.json 容错） ---------- */
const D=computed(()=>props.data&&typeof props.data==='object'?props.data:{})
const hasData=computed(()=>!!(D.value.stamp||D.value.state==='不可达'))
const unreachable=computed(()=>D.value.state==='不可达'&&!D.value.stamp)
const stale=computed(()=>{if(!hasData.value||unreachable.value)return false;const s=Number(D.value.stamp)||0;return !s||nowSec.value-s>30||D.value.state==='已过期'})
const nodes=computed(()=>{
  const arr=Array.isArray(D.value.nodes)?D.value.nodes:[]
  if(arr.length)return arr.map((n,i)=>({...n,name:n.name||('node'+(i+1)),ip:n.ip||'',role:n.role||'',status:n.status||'未知',yarn:n.yarn||{},dfs:n.dfs||{}}))
  const w=Array.isArray(D.value.workers)?D.value.workers:[]
  return w.map((n,i)=>({...n,name:n.name||('slave'+(i+1)),ip:n.ip||'',role:n.role||'DataNode · NodeManager',status:n.status||'未知',yarn:n.yarn||{},dfs:n.dfs||{}}))
})
const sel=computed(()=>nodes.value.find(n=>n.name===chosen.value)||nodes.value[0]||{name:'—',ip:'',role:'',status:'未知',yarn:{},dfs:{}})
watch(nodes,list=>{if(list.length&&!list.some(n=>n.name===chosen.value))chosen.value=list[0].name},{immediate:true})
const history=computed(()=>Array.isArray(D.value.history)?D.value.history.slice(-60):[])

const stateText=computed(()=>{if(!hasData.value)return '读取遥测';if(unreachable.value)return '遥测不可达';if(stale.value)return '采样过期';return D.value.state==='在线'?'在线':D.value.state==='降级'?'降级':D.value.state==='不可达'?'不可达':(D.value.state||'等待采样')})
const stateTone=computed(()=>{if(!hasData.value)return 'loading';if(unreachable.value||stateText.value==='不可达')return 'down';if(stale.value||stateText.value==='降级')return 'warn';return 'ok'})

/* ---------- 格式化 ---------- */
const fmt=n=>{if(n==null||n==='')return '—';const v=Number(n);return Number.isFinite(v)?v.toLocaleString('en-US'):'—'}
const gb=n=>{if(n==null)return '—';const v=Number(n);return Number.isFinite(v)?(v/1073741824).toFixed(2):'—'}
const yarnTotal=n=>(Number(n.yarn?.usedMemoryMB)||0)+(Number(n.yarn?.availMemoryMB)||0)
const pct=(used,free)=>{const u=Number(used)||0,f=Number(free)||0;return u+f>0?Math.min(100,Math.max(0,100*u/(u+f))):0}
const dfsPct=(used,cap)=>{const u=Number(used)||0,c=Number(cap)||0;return c>0?Math.min(100,Math.max(0,100*u/c)):0}
const clock=t=>{const n=Number(t);if(!n)return '—';const ms=n>1e12?n:n*1000;return new Date(ms).toLocaleTimeString('zh-CN',{hour12:false})}
const clockFull=t=>{const n=Number(t);if(!n)return '—';const ms=n>1e12?n:n*1000;return new Date(ms).toLocaleString('zh-CN',{hour12:false})}
const agoText=computed(()=>{const s=Number(D.value.stamp)||0;if(!s)return '—';const d=Math.max(0,nowSec.value-s);return d<2?'刚刚':d+' 秒前'})
const sampleAt=computed(()=>D.value.stamp?clock(D.value.stamp):'—')

function nodeTone(n){if(stale.value)return 'warn';if(n.status==='在线')return 'ok';if(n.status==='降级')return 'warn';return 'down'}
function nodeStatus(n){return {text:stale.value?'过期':(n.status||'未知'),tone:nodeTone(n)}}
function posClass(n){return n.is_master||n.name==='master'?'at-master':n.name==='slave1'?'at-slave1':'at-slave2'}

/* ---------- 三节点指标摘要 ---------- */
const counters=computed(()=>{
  const d=D.value,ready=hasData.value&&!unreachable.value
  return [
    {icon:Server,label:'在线节点',value:ready?fmt(d.onlineNodes??d.live??d.activeNodes):'—',unit:ready?'/ '+fmt(d.activeNodes??nodes.value.length)+' 节点':'',sub:ready?'master · slave1 · slave2':'等待集群采样',tone:'forest'},
    {icon:MemoryStick,label:'YARN 内存已分配',value:ready?fmt(d.allocatedMB):'—',unit:ready?'/ '+fmt(d.totalMB)+' MB':'',sub:ready?'vCore '+fmt(d.allocatedVirtualCores)+' / '+fmt(d.totalVirtualCores)+' · 容器 '+fmt(d.containersAllocated):'YARN ResourceManager',tone:'brass'},
    {icon:HardDrive,label:'HDFS 已用空间',value:ready?gb(d.dfsUsed):'—',unit:ready?'/ '+gb(d.dfsCapacity)+' GB':'',sub:ready?'剩余 '+gb(d.dfsRemaining)+' GB · 数据块 '+fmt(d.blocks):'HDFS NameNode',tone:'blue'},
    {icon:Boxes,label:'运行中应用',value:ready?fmt(d.appsRunning):'—',unit:ready?'应用':'',sub:ready?'容器 '+fmt(d.containersAllocated)+' · 最近作业 '+fmt((d.jobs||[]).length)+' 条':'JobHistory',tone:'slate'},
  ]
})

/* ---------- Sparkline（history，纯 SVG，不重建 ECharts） ---------- */
const PAD=3
function sparkPath(values,w,h){
  const vals=(Array.isArray(values)?values:[]).map(Number).filter(Number.isFinite)
  if(!vals.length)return {line:'',area:'',pt:null}
  const n=vals.length,mn=Math.min(...vals),mx=Math.max(...vals)
  let pts
  if(n===1){pts=[[w-PAD-2,h/2]]}
  else{const step=(w-PAD*2)/(n-1);pts=vals.map((v,i)=>[PAD+i*step,mx===mn?h/2:PAD+(1-(v-mn)/(mx-mn))*(h-PAD*2)])}
  const line=pts.map((p,i)=>(i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1)).join(' ')
  const first=pts[0],last=pts[pts.length-1]
  const area=line+' L'+last[0].toFixed(1)+' '+(h-1)+' L'+first[0].toFixed(1)+' '+(h-1)+' Z'
  return {line,area,pt:[+last[0].toFixed(1),+last[1].toFixed(1)]}
}
function nodeHist(name){return history.value.map(h=>h?.nodes?.[name]).filter(Boolean)}
const nodeSparkMap=computed(()=>{const out={};for(const n of nodes.value)out[n.name]=sparkPath(nodeHist(n.name).map(x=>Number(x.usedGB)||0),110,24);return out})
const nodeSpark=n=>nodeSparkMap.value[n]||{line:'',area:'',pt:null}
const inspectorSparks=computed(()=>{
  const hs=nodeHist(sel.value.name)
  const lastOf=(key,unit,digits=0)=>{if(!hs.length)return '—';const v=Number(hs[hs.length-1][key]);return Number.isFinite(v)?v.toFixed(digits)+' '+unit:'—'}
  return [
    {key:'mem',label:'YARN 已分配内存',color:'#0B6B5C',last:lastOf('mem','MB'),spark:sparkPath(hs.map(x=>Number(x.mem)||0),220,36)},
    {key:'usedGB',label:'HDFS 已用空间',color:'#AE7B2E',last:lastOf('usedGB','GB',2),spark:sparkPath(hs.map(x=>Number(x.usedGB)||0),220,36)},
    {key:'containers',label:'运行容器数',color:'#2F5D8A',last:hs.length?String(hs[hs.length-1].containers??'—'):'—',spark:sparkPath(hs.map(x=>Number(x.containers)||0),220,36)},
  ]
})
const sourceItems=[{key:'yarn',label:'YARN'},{key:'nodes',label:'节点'},{key:'dfs',label:'HDFS'},{key:'blocks',label:'块'},{key:'jobs',label:'作业'}]

/* ---------- Docker 部署栈 ---------- */
const docker=computed(()=>{const x=D.value.docker;return x&&typeof x==='object'?x:{available:false,running:0,total:0,projects:{},containers:[],engine:null,error:null}})
const containers=computed(()=>Array.isArray(docker.value.containers)?docker.value.containers:[])
const dockerTotal=computed(()=>{const t=Number(docker.value.total);return Number.isFinite(t)&&docker.value.total!==null?t:containers.value.length})
const dockerRunning=computed(()=>{const r=Number(docker.value.running);return Number.isFinite(r)&&docker.value.running!==null?r:containers.value.filter(c=>String(c.state||'').toLowerCase()==='running').length})
const dockerProjects=computed(()=>Object.entries(docker.value.projects||{}).map(([name,n])=>({name,n:Number(n)||0})))
const dockerMissing=computed(()=>!D.value.docker)
const dockerGuide=computed(()=>{
  const d=docker.value
  if(!hasData.value||unreachable.value)return null
  if(dockerMissing.value)return {tone:'info',title:'Docker 部署栈等待采集',text:'当前采样尚未返回 docker 字段；采集器恢复后会自动显示引擎、项目与容器状态。'}
  if(!d.available)return {tone:'danger',title:'未检测到 Docker 引擎',text:'请先启动 Docker Desktop 并确认 docker info 可用；随后运行 StockGuard-Monitor.cmd 或下方 compose 命令拉起监控栈。'}
  if(dockerTotal.value===0||containers.value.length===0)return {tone:'warn',title:'监控栈尚未部署',text:'运行 StockGuard-Monitor.cmd 或执行以下命令，启动 Prometheus + Grafana + Exporter 监控栈。'}
  if(dockerRunning.value===0)return {tone:'warn',title:'Docker 引擎在线，监控栈当前未运行（0 / '+dockerTotal.value+'）',text:'运行 StockGuard-Monitor.cmd 或执行以下命令启动监控容器；启动后本面板随 10 秒采样自动更新。'}
  if(dockerRunning.value<dockerTotal.value)return {tone:'warn',title:'监控栈部分运行（'+dockerRunning.value+' / '+dockerTotal.value+'）',text:'仍有容器未运行；可运行 StockGuard-Monitor.cmd 或 compose 命令补拉起。'}
  return null
})
function serviceName(c){if(c.service)return c.service;let s=String(c.name||'');const p=String(c.project||'');if(p&&s.startsWith(p+'-'))s=s.slice(p.length+1);s=s.replace(/-\d+$/,'');return s||'—'}
function toneOfState(s){s=String(s||'').toLowerCase();if(s==='running')return 'ok';if(['exited','created','dead'].includes(s))return 'off';if(['restarting','paused'].includes(s))return 'warn';if(s==='failed')return 'danger';return 'info'}

/* ---------- 最近 MR 作业 ---------- */
const jobs=computed(()=>Array.isArray(D.value.jobs)?D.value.jobs.slice(0,8):[])
function jobTone(s){s=String(s||'').toUpperCase();if(s==='SUCCEEDED')return 'ok';if(['FAILED','KILLED','ERROR'].includes(s))return 'danger';if(s==='RUNNING')return 'info';return 'off'}
function jobDuration(j){const a=Number(j.startTime),b=Number(j.finishTime);if(!a||!b||b<a)return '—';const s=(b-a)/1000;return s<60?s.toFixed(1)+' s':(s/60).toFixed(1)+' min'}
function jobTime(t){const n=Number(t);if(!n)return '—';return new Date(n).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})}
function jobFullTime(t){const n=Number(t);if(!n)return '—';return new Date(n).toLocaleString('zh-CN',{hour12:false})}
</script>

<template>
<div class="topo">
  <!-- 工具条 -->
  <div class="topo-bar">
    <div class="topo-bar-info">
      <span class="sampling-dot" :class="'is-'+stateTone" aria-hidden="true"></span>
      <span class="sampling-text">Hadoop 2.6.2<i aria-hidden="true">/</i>每 10 秒采样<i aria-hidden="true">/</i>最后更新 <b>{{sampleAt}}</b> <span class="ago">（{{agoText}}）</span></span>
      <span v-if="stateTone!=='ok'" class="state-badge" :class="'is-'+stateTone"><i aria-hidden="true"></i>{{stateText}}</span>
    </div>
    <div class="topo-actions">
      <button type="button" class="btn btn-secondary topo-btn" :aria-pressed="pause" @click="toggle"><component :is="pause?Play:Pause" :size="15"/>{{pause?'开启动画':'暂停动画'}}</button>
      <button type="button" class="btn btn-primary topo-btn" :disabled="refreshing" :aria-busy="refreshing" @click="emit('refresh')"><RefreshCw :size="15" :class="{spin:refreshing}"/>{{refreshing?'刷新中…':'刷新'}}</button>
      <button type="button" class="btn btn-secondary topo-btn" :disabled="refreshing" @click="emit('check')"><ShieldCheck :size="15"/>SSH 核验底稿</button>
    </div>
  </div>

  <div v-if="stale&&hasData&&!unreachable" class="stale-banner" role="status">
    <CircleAlert :size="15"/><span>采样已过期：最后采样于 <b>{{sampleAt}}</b>（{{agoText}}，超过 30 秒未更新）。以下为最后一次采样值，请点击“刷新”重试。</span>
  </div>

  <!-- 摘要计数 -->
  <div class="counters" aria-label="集群关键指标">
    <article v-for="c in counters" :key="c.label" class="counter" :class="'tone-'+c.tone">
      <span class="counter-icon"><component :is="c.icon" :size="17"/></span>
      <div class="counter-body">
        <span class="counter-label">{{c.label}}</span>
        <div class="counter-value"><b>{{c.value}}</b><span v-if="c.unit">{{c.unit}}</span></div>
        <span class="counter-sub">{{c.sub}}</span>
      </div>
    </article>
  </div>

  <!-- 加载态 -->
  <div v-if="!hasData" class="topo-state" role="status" aria-live="polite">
    <div class="topo-state-card">
      <span class="skeleton" style="width:180px;height:12px"></span>
      <span class="skeleton" style="width:min(420px,70%);height:34px;margin-top:14px"></span>
      <div class="topo-skel-grid"><span class="skeleton" v-for="i in 3" :key="i" style="height:140px;border-radius:12px"></span></div>
      <p>正在读取集群遥测（master · slave1 · slave2 与 Docker 部署栈）…</p>
    </div>
  </div>

  <!-- 错误态 -->
  <div v-else-if="unreachable" class="topo-state" role="alert">
    <div class="topo-state-card error">
      <div class="state-icon"><CircleAlert :size="24"/></div>
      <h3>集群遥测暂不可达</h3>
      <p>未能从 <code>runtime/cluster.json</code> 读取有效采样。请确认 8020 后端与集群采集器正在运行，然后重试。</p>
      <button type="button" class="btn btn-primary" :disabled="refreshing" @click="emit('refresh')"><RefreshCw :size="15" :class="{spin:refreshing}"/>重新读取遥测</button>
    </div>
  </div>

  <template v-else>
    <!-- 三节点拓扑 + 节点详情 -->
    <div class="netlayout">
      <section class="stage" :class="{freeze:pause||stale}" aria-label="三节点实时拓扑：master、slave1、slave2">
        <div class="stage-head">
          <div class="stage-title"><Network :size="17"/><b>三节点实时拓扑</b><small>master · slave1 · slave2</small></div>
          <span class="stage-room">CONTROL ROOM / LIVE</span>
        </div>
        <div class="topo-map">
          <svg class="topo-links" viewBox="0 0 1000 300" preserveAspectRatio="none" aria-hidden="true">
            <defs>
              <linearGradient id="sgLink" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8AD9CB"/><stop offset="1" stop-color="#4EBBAA"/></linearGradient>
            </defs>
            <g v-for="(n,i) in nodes.filter(x=>!x.is_master&&x.name!=='master')" :key="'ln-'+n.name">
              <path :d="i===0?'M500 136 C 500 150, 172 146, 172 160':'M500 136 C 500 150, 828 146, 828 160'" fill="none" stroke="#8AD9CB" stroke-opacity=".34" stroke-width="1.4" vector-effect="non-scaling-stroke"/>
              <path v-if="nodeTone(n)==='ok'&&stateTone==='ok'" :d="i===0?'M500 136 C 500 150, 172 146, 172 160':'M500 136 C 500 150, 828 146, 828 160'" fill="none" stroke="url(#sgLink)" stroke-width="2" stroke-linecap="round" stroke-dasharray="14 170" class="signal" vector-effect="non-scaling-stroke"/>
            </g>
            <circle cx="500" cy="135" r="3" fill="#8AD9CB"/>
            <circle cx="172" cy="160" r="2.8" fill="#8AD9CB" fill-opacity=".8"/>
            <circle cx="828" cy="160" r="2.8" fill="#8AD9CB" fill-opacity=".8"/>
          </svg>

          <button v-for="n in nodes" :key="n.name" type="button" class="node-card" :class="[posClass(n),{chosen:chosen===n.name,'is-stale':stale,'is-off':nodeTone(n)!=='ok'}]" :aria-pressed="chosen===n.name" :aria-label="n.name+' '+nodeStatus(n).text+'，'+n.role+'，点击查看节点详情'" @click="chosen=n.name">
            <span class="node-head">
              <span class="node-id">
                <span class="node-glyph" aria-hidden="true">{{(n.name||'?').slice(0,1).toUpperCase()}}</span>
                <span class="node-name">{{n.name}}</span>
                <span class="node-ip">{{n.ip}}</span>
              </span>
              <span class="node-state" :class="'ns-'+nodeStatus(n).tone"><i aria-hidden="true"></i>{{nodeStatus(n).text}}</span>
            </span>
            <span class="node-role" :title="n.role">{{n.role||'—'}}</span>
            <span class="node-metrics">
              <span class="nm"><small>YARN 内存</small><b>{{fmt(n.yarn.usedMemoryMB)}} / {{fmt(yarnTotal(n))}} <em>MB</em></b></span>
              <span class="nm"><small>vCore / 容器</small><b>{{fmt(n.yarn.usedVirtualCores)}} / {{fmt(n.yarn.numContainers)}}</b></span>
              <span class="nm"><small>HDFS 用量</small><b>{{gb(n.dfs.usedSpace)}} <em>GB</em></b></span>
              <span class="nm"><small>HDFS 剩余</small><b>{{gb(n.dfs.remaining)}} <em>GB</em></b></span>
              <span class="nm"><small>数据块</small><b>{{fmt(n.dfs.numBlocks)}} <em>块</em></b></span>
              <span class="nm"><small>心跳</small><b>{{fmt(n.dfs.lastContact)}} <em>s 前</em></b></span>
            </span>
            <span class="node-foot">
              <span class="node-spark"><svg viewBox="0 0 110 24" preserveAspectRatio="none" aria-hidden="true"><path :d="nodeSpark(n.name).area" class="sp-area"/><path :d="nodeSpark(n.name).line" class="sp-line"/><circle v-if="nodeSpark(n.name).pt" :cx="nodeSpark(n.name).pt[0]" :cy="nodeSpark(n.name).pt[1]" r="2.1" class="sp-dot"/></svg></span>
              <span class="node-trend-label">HDFS 趋势</span>
              <span class="node-open">节点详情 <ChevronRight :size="12"/></span>
            </span>
          </button>
        </div>
        <div class="stage-foot">
          <div class="legend"><span><i class="lg-dot teal"></i>在线心跳</span><span><i class="lg-dot amber"></i>容器运行</span><span><i class="lg-line"></i>调度关系（非流量）</span></div>
          <span class="stage-note">历史样本 {{history.length}} / 60 · 采样间隔 10s</span>
        </div>
      </section>

      <!-- 节点详情 -->
      <aside class="inspector panel" aria-label="选中节点详情">
        <div class="insp-head">
          <div class="insp-head-main">
            <p class="panel-kicker">NODE INSPECTOR / 节点详情</p>
            <h2>{{sel.name}}<span class="insp-state" :class="'ns-'+nodeStatus(sel).tone"><i aria-hidden="true"></i>{{nodeStatus(sel).text}}</span></h2>
            <p class="insp-role" :title="sel.role">{{sel.role||'—'}}</p>
          </div>
          <span class="insp-ip">{{sel.ip||'—'}}</span>
        </div>
        <div class="node-switch" role="group" aria-label="切换选中节点">
          <button v-for="n in nodes" :key="n.name" type="button" :class="{on:chosen===n.name}" :aria-pressed="chosen===n.name" @click="chosen=n.name">{{n.name}}</button>
        </div>

        <div class="insp-sec">
          <div class="insp-sec-head"><span><Cpu :size="14"/>YARN · NodeManager</span><span class="mini-chip" :class="'mc-'+nodeTone(sel)">{{sel.yarn.state||'—'}}</span></div>
          <div class="bar-row"><span>已分配内存 / 节点可用</span><b>{{fmt(sel.yarn.usedMemoryMB)}} / {{fmt(yarnTotal(sel))}} MB</b></div>
          <div class="meter" role="progressbar" :aria-valuenow="Math.round(pct(sel.yarn.usedMemoryMB,sel.yarn.availMemoryMB))" aria-valuemin="0" aria-valuemax="100" aria-label="YARN 内存使用率"><i :style="{width:pct(sel.yarn.usedMemoryMB,sel.yarn.availMemoryMB)+'%'}"></i></div>
          <div class="kv-grid">
            <div><small>已用 vCore</small><b>{{fmt(sel.yarn.usedVirtualCores)}}</b></div>
            <div><small>运行容器</small><b>{{fmt(sel.yarn.numContainers)}}</b></div>
            <div><small>健康上报</small><b>{{clock(sel.yarn.lastHealthUpdate)}}</b></div>
          </div>
        </div>

        <div class="insp-sec">
          <div class="insp-sec-head"><span><HardDrive :size="14"/>HDFS · DataNode</span><span class="mini-chip" :class="'mc-'+nodeTone(sel)">{{sel.dfs.adminState||'—'}}</span></div>
          <div class="bar-row"><span>已用 / 容量</span><b>{{gb(sel.dfs.usedSpace)}} / {{gb(sel.dfs.capacity)}} GB</b></div>
          <div class="meter brass" role="progressbar" :aria-valuenow="Math.round(dfsPct(sel.dfs.usedSpace,sel.dfs.capacity))" aria-valuemin="0" aria-valuemax="100" aria-label="HDFS 空间使用率"><i :style="{width:dfsPct(sel.dfs.usedSpace,sel.dfs.capacity)+'%'}"></i></div>
          <div class="kv-grid">
            <div><small>剩余空间</small><b>{{gb(sel.dfs.remaining)}} GB</b></div>
            <div><small>数据块</small><b>{{fmt(sel.dfs.numBlocks)}} 块</b></div>
            <div><small>最近心跳</small><b>{{fmt(sel.dfs.lastContact)}} 秒前</b></div>
          </div>
        </div>

        <div class="spark-panel">
          <div class="spark-head"><span>历史趋势 <small>最近 {{history.length}} 个采样</small></span><span class="spark-node">{{sel.name}}</span></div>
          <div v-if="history.length" class="insp-sparks">
            <div v-for="s in inspectorSparks" :key="s.key" class="insp-spark">
              <div class="insp-spark-top"><span class="sp-label"><i :style="{background:s.color}" aria-hidden="true"></i>{{s.label}}</span><b>{{s.last}}</b></div>
              <svg viewBox="0 0 220 36" preserveAspectRatio="none" aria-hidden="true">
                <path v-if="s.spark.area" :d="s.spark.area" :fill="s.color" fill-opacity=".11"/>
                <path :d="s.spark.line" :stroke="s.color" fill="none" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
                <circle v-if="s.spark.pt" :cx="s.spark.pt[0]" :cy="s.spark.pt[1]" r="2.4" :fill="s.color"/>
              </svg>
            </div>
          </div>
          <p v-else class="spark-empty"><Clock :size="13"/>暂无历史样本；下一轮 10 秒采样后自动绘制趋势。</p>
        </div>

        <div v-if="stale" class="insp-warn"><Info :size="13"/>采样已过期，以上为最后一次采样值。</div>
        <div v-else-if="D.under" class="insp-warn"><Info :size="13"/>全局副本不足 {{D.under}} 块，请核查 HDFS 路径。</div>
        <div v-else-if="D.state&&D.state!=='在线'" class="insp-warn"><Info :size="13"/>采集不完整（{{D.state}}），请检查管理节点与数据源。</div>
        <div class="sources"><span class="src-label">数据源</span><span v-for="s in sourceItems" :key="s.key" class="src" :class="{ok:D.sources?.[s.key]}"><i aria-hidden="true"></i>{{s.label}}</span><span class="src-time">采样于 {{sampleAt}}</span></div>
      </aside>
    </div>

    <!-- Docker 部署栈 + 最近 MR 作业 -->
    <div class="lower">
      <section class="panel docker-panel" aria-labelledby="docker-title">
        <div class="lower-head">
          <div><p class="panel-kicker">DEPLOYMENT STACK / 部署栈</p><h2 id="docker-title"><Boxes :size="18"/>Docker 部署栈</h2></div>
          <div class="docker-badges">
            <span class="mini-chip engine-chip" :class="docker.available?'mc-ok':'mc-off'"><i aria-hidden="true"></i>{{docker.available?('Docker Engine'+(docker.engine?' v'+docker.engine:'')):'Docker 引擎不可用'}}</span>
            <span class="docker-count"><b>{{dockerRunning}}</b> / {{dockerTotal}} <small>运行中</small></span>
          </div>
        </div>
        <div class="docker-body">
          <div v-if="dockerGuide" class="docker-guide" :class="'guide-'+dockerGuide.tone" role="status">
            <span class="guide-icon"><Terminal :size="17"/></span>
            <div class="guide-copy">
              <b>{{dockerGuide.title}}</b>
              <p>{{dockerGuide.text}}</p>
              <div class="guide-cmds"><span>启动：</span><code>StockGuard-Monitor.cmd</code><span>或</span><code>docker compose -f deploy/observability/compose.yaml up -d</code></div>
              <small v-if="docker.error" class="guide-err">{{docker.error}}</small>
            </div>
          </div>
          <div v-if="dockerProjects.length||containers.length" class="docker-meta">
            <span v-for="p in dockerProjects" :key="p.name" class="proj"><b>{{p.name}}</b><small>{{p.n}} 个容器</small></span>
            <span class="docker-sub">引擎 {{docker.available?(docker.engine||'在线'):'未连接'}} · 运行 {{dockerRunning}} / 总计 {{dockerTotal}}</span>
          </div>
          <template v-if="containers.length">
            <ul class="ctr-list" aria-label="Docker 容器列表">
              <li v-for="c in containers" :key="c.name" class="ctr-card" :class="'st-'+toneOfState(c.state)">
                <div class="ctr-top">
                  <span class="ctr-main"><i class="ctr-dot" :class="'dot-'+toneOfState(c.state)" aria-hidden="true"></i><b class="ctr-svc">{{serviceName(c)}}</b><span class="ctr-project" :title="'项目 '+(c.project||'—')">{{c.project||'—'}}</span></span>
                  <span class="ctr-badges"><span class="mini-chip" :class="'mc-'+toneOfState(c.state)"><i aria-hidden="true"></i>{{c.state||'unknown'}}</span><span v-if="c.health" class="health">health: {{c.health}}</span></span>
                </div>
                <div class="ctr-name" :title="c.name+' · '+(c.status||'')"><span class="ctr-fullname">{{c.name}}</span><span v-if="c.status" class="ctr-status-text">· {{c.status}}</span></div>
                <div class="ctr-meta">
                  <span class="ctr-image" :title="'镜像 '+(c.image||'—')"><span class="m-label">镜像</span>{{c.image||'—'}}</span>
                  <span class="ctr-ports" :title="'端口 '+(c.ports||'—')"><span class="m-label">端口</span>{{c.ports||'—'}}</span>
                </div>
              </li>
            </ul>
          </template>
          <div v-else class="docker-empty"><Inbox :size="18"/><span>{{docker.available?'当前没有 Docker 容器记录。':'未能读取容器列表。'}} 启动监控栈后，将在此显示 stockguard-app / stockguard-monitor 的真实容器、镜像与状态。</span></div>
        </div>
      </section>

      <section class="panel jobs-panel" aria-labelledby="jobs-title">
        <div class="lower-head">
          <div><p class="panel-kicker">MAPREDUCE / JOB HISTORY</p><h2 id="jobs-title"><Layers :size="18"/>最近 MR 作业</h2></div>
          <router-link class="mini-link" to="/experiments?tab=performance">性能实验 <ArrowUpRight :size="13"/></router-link>
        </div>
        <div v-if="jobs.length" class="jobs-scroll">
          <table class="jobs-table" aria-label="最近 MapReduce 作业">
            <thead><tr><th>作业</th><th>状态</th><th class="num">Map / Reduce</th><th class="num col-dur">耗时</th><th class="num col-finish">完成</th></tr></thead>
            <tbody>
              <tr v-for="j in jobs" :key="j.id">
                <td><span class="job-name" :title="j.name">{{j.name}}</span><small class="job-id" :title="j.id">{{j.id}}</small><span class="job-mobile-meta">{{jobDuration(j)}} · {{jobTime(j.finishTime)}}</span></td>
                <td><span class="mini-chip" :class="'mc-'+jobTone(j.state)"><i aria-hidden="true"></i>{{j.state||'—'}}</span></td>
                <td class="num">{{fmt(j.mapsCompleted)}} / {{fmt(j.reducesCompleted)}}</td>
                <td class="num col-dur">{{jobDuration(j)}}</td>
                <td class="num job-time col-finish" :title="jobFullTime(j.finishTime)">{{jobTime(j.finishTime)}}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div v-else class="jobs-empty"><Inbox :size="17"/><span>暂无可用作业记录；MapReduce 作业完成后会出现在这里。</span></div>
      </section>
    </div>
  </template>
</div>
</template>

<style scoped>
.topo{font-variant-numeric:tabular-nums;min-width:0}
.topo button{font-family:var(--font-ui)}
.topo-bar{display:flex;align-items:center;justify-content:space-between;gap:8px 14px;flex-wrap:wrap;margin-bottom:10px}
.topo-bar-info{display:flex;align-items:center;flex-wrap:wrap;gap:6px 10px;font-size:12px;color:var(--muted);min-width:0}
.sampling-dot{width:7px;height:7px;flex:none;border-radius:50%;background:#62D6C2;box-shadow:0 0 0 3px rgba(98,214,194,.16)}
.sampling-dot.is-ok{background:var(--ok);box-shadow:0 0 0 3px rgba(29,122,90,.16);animation:live-pulse 2.8s ease-out infinite}
.sampling-dot.is-warn{background:#C58A2B;box-shadow:0 0 0 3px rgba(197,138,43,.16)}
.sampling-dot.is-down{background:var(--danger);box-shadow:0 0 0 3px rgba(166,55,63,.16)}
.sampling-dot.is-loading{background:#A9BDB5}
.sampling-text{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sampling-text i{font-style:normal;color:var(--hairline-strong);margin:0 5px}
.sampling-text b{color:var(--ink);font-weight:600;font-variant-numeric:tabular-nums}
.sampling-text .ago{color:var(--muted)}
.state-badge{display:inline-flex;align-items:center;gap:5px;height:23px;padding:0 8px;border-radius:999px;font-size:11px;font-weight:600;white-space:nowrap;border:1px solid var(--hairline);background:var(--surface-2);color:var(--muted)}
.state-badge i{width:5px;height:5px;border-radius:50%;background:currentColor}
.state-badge.is-ok{background:var(--ok-soft);color:var(--ok);border-color:#C5DFD3}
.state-badge.is-warn{background:var(--warn-soft);color:var(--warn);border-color:#EAD3AE}
.state-badge.is-down{background:var(--danger-soft);color:var(--danger);border-color:#EBC6C9}
.topo-actions{display:flex;align-items:center;gap:6px;flex-wrap:wrap}
.topo-btn{min-height:40px;padding:0 12px;font-size:12.5px;gap:6px}
.stale-banner{display:flex;align-items:flex-start;gap:7px;margin-bottom:10px;padding:8px 11px;border:1px solid #EAD3AE;border-radius:10px;background:var(--warn-soft);color:var(--warn);font-size:12px;line-height:1.6}
.stale-banner svg{flex:none;margin-top:2px}
.stale-banner b{font-variant-numeric:tabular-nums}

/* 摘要 */
.counters{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin-bottom:8px}
.counter{display:flex;align-items:center;gap:8px;min-width:0;background:var(--surface);border:1px solid var(--hairline);border-radius:12px;padding:8px 11px;box-shadow:var(--shadow-1);position:relative;overflow:hidden}
.counter::before{content:"";position:absolute;left:0;top:0;bottom:0;width:3px;background:var(--forest-bright)}
.counter.tone-brass::before{background:var(--brass)}
.counter.tone-blue::before{background:var(--b)}
.counter.tone-slate::before{background:var(--slate)}
.counter-icon{width:28px;height:28px;flex:none;border-radius:8px;display:grid;place-items:center;background:var(--surface-2);border:1px solid var(--hairline);color:var(--forest-bright)}
.counter.tone-brass .counter-icon{color:var(--a-ink)}
.counter.tone-blue .counter-icon{color:var(--b-ink)}
.counter.tone-slate .counter-icon{color:var(--slate)}
.counter-body{min-width:0;display:flex;flex-direction:column;gap:1px}
.counter-label{font-size:10.5px;font-weight:600;color:var(--muted);letter-spacing:.02em;line-height:1.3;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.counter-value{display:flex;align-items:baseline;gap:4px;flex-wrap:wrap;line-height:1.15}
.counter-value b{font:700 23px/1.12 var(--font-num);color:var(--ink);letter-spacing:-.01em}
.counter-value span{font-size:10.5px;color:var(--muted);white-space:nowrap}
.counter-sub{font-size:9.5px;color:var(--muted);line-height:1.4;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}

/* 加载 / 错误态 */
.topo-state{display:flex;justify-content:center;padding:20px 0 8px}
.topo-state-card{width:100%;max-width:920px;min-height:300px;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;gap:6px;background:var(--surface);border:1px solid var(--hairline);border-radius:16px;padding:28px 22px}
.topo-state-card p{font-size:12.5px;color:var(--muted);line-height:1.7;margin:6px 0 0;max-width:56ch}
.topo-state-card h3{font-family:var(--font-serif);font-size:23px;margin:2px 0 0;color:var(--ink)}
.topo-state-card code{font:500 11px var(--font-mono);background:var(--surface-3);border:1px solid var(--hairline);border-radius:5px;padding:1px 5px;color:var(--ink-2)}
.topo-state-card.error .state-icon{width:52px;height:52px;border-radius:50%;display:grid;place-items:center;background:var(--danger-soft);color:var(--danger);border:1px solid #EBC6C9;margin-bottom:4px}
.topo-state-card.error .btn{margin-top:12px}
.topo-skel-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;width:100%;margin-top:16px}

/* 拓扑舞台 */
.netlayout{display:grid;grid-template-columns:minmax(0,1.72fr) minmax(300px,1fr);gap:10px;align-items:stretch;margin-bottom:10px}
.stage{position:relative;display:flex;flex-direction:column;min-width:0;overflow:hidden;border-radius:16px;padding:10px 14px 7px;color:#EEF3EF;border:1px solid #1D4E44;box-shadow:0 20px 38px -28px rgba(7,32,27,.8);
  background-color:#0A2A25;
  background-image:radial-gradient(ellipse at 50% 12%,rgba(36,112,96,.56),transparent 64%),linear-gradient(rgba(243,231,210,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(243,231,210,.045) 1px,transparent 1px);
  background-size:auto,32px 32px,32px 32px;background-position:center top,center,center}
.stage-head{display:flex;align-items:center;justify-content:space-between;gap:8px;flex:none}
.stage-title{display:flex;align-items:center;gap:7px;min-width:0}
.stage-title svg{color:#F0C980;flex:none}
.stage-title b{font-family:var(--font-serif);font-size:16px;font-weight:700;color:#FFF9EB;letter-spacing:.02em;white-space:nowrap}
.stage-title small{font-size:10.5px;color:#B9C7C1;margin-left:3px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.stage-room{font:600 8.5px/1 var(--font-latin);letter-spacing:.16em;color:#E3BD7A;border:1px solid rgba(240,201,128,.32);border-radius:6px;padding:4px 7px;white-space:nowrap;flex:none}
.topo-map{position:relative;height:300px;margin:1px 0 0;flex:none}
.topo-links{position:absolute;inset:0;width:100%;height:100%;overflow:visible;pointer-events:none}
.signal{animation:signalFlow 3.2s linear infinite}
@keyframes signalFlow{to{stroke-dashoffset:-368}}
.stage.freeze .signal,.stage.freeze .sampling-dot{animation-play-state:paused}
.stage.freeze .signal{opacity:.55}
.node-card{position:absolute;display:flex;flex-direction:column;gap:2px;text-align:left;padding:6px 10px 5px;border-radius:12px;color:#EEF3EF;cursor:pointer;z-index:2;
  background:linear-gradient(180deg,rgba(23,66,57,.97),rgba(11,40,35,.98));
  border:1px solid rgba(138,217,203,.26);box-shadow:0 12px 26px -18px rgba(0,0,0,.85),inset 0 1px 0 rgba(255,255,255,.05);
  transition:border-color .18s var(--ease),box-shadow .18s var(--ease),transform .18s var(--ease),background .18s var(--ease)}
.node-card:hover{border-color:rgba(138,217,203,.62);transform:translateY(-1px);background:linear-gradient(180deg,rgba(27,76,66,.98),rgba(12,44,38,.99))}
.node-card.chosen{border-color:#E3BD7A;box-shadow:0 0 0 1px #E3BD7A,0 16px 30px -18px rgba(0,0,0,.9),inset 0 0 0 1px rgba(240,201,128,.14)}
.node-card:focus-visible{outline:2px solid var(--focus-on-dark);outline-offset:3px}
.node-card.is-off{border-color:rgba(240,201,128,.42)}
.node-card.at-master{top:0;left:50%;width:288px;margin-left:-144px}
.node-card.at-slave1{top:158px;left:2.5%;width:min(256px,44%)}
.node-card.at-slave2{top:158px;right:2.5%;width:min(256px,44%)}
.node-head{display:flex;align-items:center;justify-content:space-between;gap:6px;min-width:0}
.node-id{display:inline-flex;align-items:center;gap:5px;min-width:0}
.node-glyph{width:21px;height:21px;flex:none;display:grid;place-items:center;border-radius:6px;background:rgba(243,231,210,.09);border:1px solid rgba(243,231,210,.22);color:#F0C980;font:700 11px/1 Georgia,var(--font-serif)}
.node-name{font-family:var(--font-serif);font-size:15.5px;font-weight:700;color:#FFF9EB;letter-spacing:.02em;line-height:1.2}
.node-ip{font:500 9px/1 var(--font-mono);color:#A9BDB5;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.node-state{display:inline-flex;align-items:center;gap:4px;height:20px;padding:0 6px;border-radius:999px;font:600 10px/1 var(--font-ui);white-space:nowrap;flex:none;border:1px solid rgba(138,217,203,.28);color:#8AD9CB;background:rgba(138,217,203,.08)}
.node-state i{width:5px;height:5px;border-radius:50%;background:currentColor}
.node-state.ns-warn{color:#F0C980;border-color:rgba(240,201,128,.34);background:rgba(240,201,128,.08)}
.node-state.ns-down{color:#FF9A94;border-color:rgba(255,154,148,.34);background:rgba(255,154,148,.08)}
.node-role{display:block;font-size:9px;line-height:1.3;color:#B9C7C1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;letter-spacing:0}
.node-metrics{display:grid;grid-template-columns:1fr 1fr;gap:1px 9px;margin-top:2px}
.nm{display:flex;align-items:baseline;justify-content:space-between;gap:3px;min-width:0}
.nm small{font-size:9px;color:#9FB5AD;white-space:nowrap;line-height:1.5}
.nm b{font:600 10.5px/1.5 var(--font-latin);color:#F3F6F2;white-space:nowrap;font-variant-numeric:tabular-nums;overflow:hidden;text-overflow:ellipsis}
.nm em{font-style:normal;font-weight:500;font-size:8.5px;color:#A9BDB5;margin-left:1px}
.node-foot{display:flex;align-items:center;gap:5px;margin-top:2px;padding-top:3px;border-top:1px solid rgba(243,231,210,.1);min-width:0}
.node-spark{width:62px;height:20px;flex:none}
.node-spark svg{width:100%;height:100%;display:block;overflow:visible}
.sp-area{fill:rgba(138,217,203,.16)}
.sp-line{fill:none;stroke:#8AD9CB;stroke-width:1.5;vector-effect:non-scaling-stroke;stroke-linejoin:round;stroke-linecap:round}
.sp-dot{fill:#F0C980}
.node-trend-label{font-size:9px;color:#9FB5AD;white-space:nowrap}
.node-open{margin-left:auto;display:inline-flex;align-items:center;gap:1px;font-size:9.5px;font-weight:600;color:#F0C980;white-space:nowrap}
.stage-foot{display:flex;align-items:center;justify-content:space-between;gap:4px 12px;flex-wrap:wrap;margin-top:auto;padding-top:6px}
.legend{display:flex;align-items:center;gap:10px;flex-wrap:wrap;font-size:9.5px;color:#C7D6D0}
.legend>span{display:inline-flex;align-items:center;gap:4px;white-space:nowrap}
.lg-dot{width:6px;height:6px;border-radius:50%;display:inline-block}
.lg-dot.teal{background:#8AD9CB}
.lg-dot.amber{background:#F0C980}
.lg-line{display:inline-block;width:14px;height:1px;background:#8AD9CB}
.stage-note{font-size:9.5px;color:#A9BDB5;white-space:nowrap}

/* 节点详情 */
.inspector{padding:8px 13px 6px;display:flex;flex-direction:column;gap:5px;min-width:0;overflow:hidden}
.insp-head{display:flex;justify-content:space-between;align-items:flex-start;gap:8px}
.insp-head-main{min-width:0}
.panel-kicker{margin:0 0 3px;font:600 9.5px/1.2 var(--font-latin);letter-spacing:.15em;text-transform:uppercase;color:var(--brass-deep)}
.insp-head h2{font-family:var(--font-serif);font-weight:700;font-size:22px;line-height:1.12;margin:0 0 1px;display:flex;align-items:center;gap:7px;color:var(--ink);flex-wrap:wrap}
.insp-state{display:inline-flex;align-items:center;gap:4px;height:22px;padding:0 7px;border-radius:999px;font:600 10px/1 var(--font-ui);white-space:nowrap;border:1px solid #C5DFD3;background:var(--ok-soft);color:var(--ok)}
.insp-state i{width:5px;height:5px;border-radius:50%;background:currentColor}
.insp-state.ns-warn{background:var(--warn-soft);color:var(--warn);border-color:#EAD3AE}
.insp-state.ns-down{background:var(--danger-soft);color:var(--danger);border-color:#EBC6C9}
.insp-role{margin:0;font-size:10px;line-height:1.4;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.insp-ip{flex:none;font:500 9.5px/1 var(--font-mono);color:var(--muted);padding-top:3px;white-space:nowrap}
.node-switch{display:grid;grid-template-columns:repeat(3,1fr);gap:3px;padding:3px;background:var(--surface-2);border:1px solid var(--hairline);border-radius:10px;flex:none}
.node-switch button{height:32px;border:0;border-radius:7px;background:transparent;color:var(--muted);font-size:12px;font-weight:600;letter-spacing:.02em;transition:background .15s,color .15s}
.node-switch button:hover{color:var(--forest);background:rgba(15,61,53,.06)}
.node-switch button.on{background:var(--forest);color:#FFF9EB;box-shadow:0 4px 10px -6px rgba(15,61,53,.65)}
.insp-sec{border:1px solid var(--hairline);border-radius:10px;padding:5px 9px 5px;background:var(--surface-2);min-width:0}
.insp-sec-head{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:11px;font-weight:700;color:var(--ink);margin-bottom:3px}
.insp-sec-head>span:first-child{display:inline-flex;align-items:center;gap:5px;white-space:nowrap}
.insp-sec-head svg{color:var(--brass);flex:none}
.mini-chip{display:inline-flex;align-items:center;gap:4px;height:19px;padding:0 6px;border-radius:999px;border:1px solid var(--hairline);background:var(--surface);font:600 9px/1 var(--font-latin);color:var(--muted);white-space:nowrap}
.mini-chip i{width:5px;height:5px;border-radius:50%;background:currentColor;flex:none}
.mini-chip.mc-ok{background:var(--ok-soft);color:var(--ok);border-color:#C5DFD3}
.mini-chip.mc-warn{background:var(--warn-soft);color:var(--warn);border-color:#EAD3AE}
.mini-chip.mc-off{background:var(--surface-3);color:var(--muted);border-color:var(--hairline)}
.mini-chip.mc-danger{background:var(--danger-soft);color:var(--danger);border-color:#EBC6C9}
.mini-chip.mc-info{background:var(--b-soft);color:var(--b-ink);border-color:var(--b-line)}
.bar-row{display:flex;align-items:baseline;justify-content:space-between;gap:8px;font-size:10px;color:var(--muted);line-height:1.5}
.bar-row b{font:600 10.5px/1.4 var(--font-latin);color:var(--ink-2);font-variant-numeric:tabular-nums;white-space:nowrap}
.meter{height:5px;border-radius:999px;background:#E6E1D4;overflow:hidden;margin:2px 0 4px}
.meter i{display:block;height:100%;border-radius:999px;background:var(--forest-bright);min-width:0;transition:width .4s var(--ease)}
.meter.brass i{background:var(--brass)}
.kv-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:2px 9px}
.kv-grid>div{display:flex;flex-direction:row;align-items:baseline;justify-content:space-between;min-width:0;gap:3px}
.kv-grid small{font-size:9px;color:var(--muted);line-height:1.4;white-space:nowrap}
.kv-grid b{font-size:10.5px;font-weight:600;color:var(--ink-2);line-height:1.4;white-space:nowrap;font-variant-numeric:tabular-nums;overflow:hidden;text-overflow:ellipsis}
.spark-panel{border:1px solid var(--hairline);border-radius:10px;padding:4px 9px 3px;background:#fff;min-width:0}
.spark-head{display:flex;align-items:baseline;justify-content:space-between;gap:6px;font-size:10.5px;font-weight:700;color:var(--ink);margin-bottom:1px}
.spark-head small{font-size:9px;font-weight:500;color:var(--muted);margin-left:3px}
.spark-node{font:500 9px var(--font-mono);color:var(--muted)}
.insp-sparks{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px}
.insp-spark{min-width:0}
.insp-spark-top{display:flex;align-items:baseline;justify-content:space-between;gap:3px}
.sp-label{display:inline-flex;align-items:center;gap:3px;font-size:8.5px;color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sp-label i{width:5px;height:5px;border-radius:50%;flex:none}
.insp-spark-top b{font:600 10px/1.3 Georgia,var(--font-num);color:var(--ink);white-space:nowrap;font-variant-numeric:tabular-nums}
.insp-spark svg{width:100%;height:22px;display:block;overflow:visible;margin-top:1px}
.spark-empty{display:flex;align-items:center;gap:5px;margin:4px 0;font-size:10px;color:var(--muted);line-height:1.5}
.spark-empty svg{flex:none;color:var(--brass)}
.insp-warn{display:flex;align-items:flex-start;gap:5px;padding:5px 8px;border-radius:8px;background:var(--warn-soft);border:1px solid #EAD3AE;color:var(--warn);font-size:10px;line-height:1.5}
.insp-warn svg{flex:none;margin-top:1px}
.sources{display:flex;align-items:center;flex-wrap:wrap;gap:4px 8px;font-size:9.5px;color:var(--muted)}
.src-label{font-weight:600;color:var(--muted)}
.src{display:inline-flex;align-items:center;gap:3px;white-space:nowrap}
.src i{width:5px;height:5px;border-radius:50%;background:#C5BFB1}
.src.ok{color:var(--ok)}
.src.ok i{background:var(--ok)}
.src-time{margin-left:auto;font-variant-numeric:tabular-nums;white-space:nowrap}

/* Docker + 作业 */
.lower{display:grid;grid-template-columns:minmax(0,1.42fr) minmax(0,1fr);gap:10px;align-items:start}
.docker-panel,.jobs-panel{padding:9px 14px 9px;min-width:0}
.lower-head{display:flex;align-items:flex-start;justify-content:space-between;gap:4px 10px;flex-wrap:wrap;margin-bottom:4px}
.lower-head h2{display:flex;align-items:center;gap:6px;margin:0;font-family:var(--font-serif);font-weight:700;font-size:18px;line-height:1.2;letter-spacing:.01em;color:var(--ink)}
.lower-head h2 svg{color:var(--brass);flex:none}
.docker-badges{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
.engine-chip{height:23px;padding:0 8px;font-size:9.5px}
.docker-count{display:inline-flex;align-items:baseline;gap:2px;font:600 12px/1 var(--font-latin);color:var(--ink-2);font-variant-numeric:tabular-nums;white-space:nowrap}
.docker-count b{font:700 19px/1 Georgia,var(--font-num);color:var(--forest)}
.docker-count small{font-size:9.5px;font-weight:500;color:var(--muted);margin-left:3px}
.docker-guide{display:flex;gap:8px;padding:6px 9px;border-radius:10px;border:1px solid #EAD3AE;background:#FBF5E8;margin-bottom:5px}
.docker-guide.guide-danger{border-color:#EBC6C9;background:#FCF1F0}
.docker-guide.guide-info{border-color:var(--b-line);background:var(--b-soft)}
.guide-icon{flex:none;width:28px;height:28px;border-radius:8px;display:grid;place-items:center;background:#fff;border:1px solid rgba(154,90,20,.22);color:var(--warn)}
.guide-danger .guide-icon{color:var(--danger);border-color:#EBC6C9}
.guide-info .guide-icon{color:var(--b-ink);border-color:var(--b-line)}
.guide-copy{min-width:0;flex:1}
.guide-copy b{display:block;font-size:11.5px;font-weight:700;color:var(--ink);line-height:1.4}
.guide-copy p{margin:1px 0 4px;font-size:10.5px;line-height:1.55;color:var(--muted)}
.guide-cmds{display:flex;align-items:center;gap:4px 5px;flex-wrap:wrap;font-size:9.5px;color:var(--muted)}
.guide-cmds code{font:500 9.5px/1.5 var(--font-mono);background:#fff;border:1px solid var(--hairline);border-radius:5px;padding:1px 5px;color:var(--a-ink);overflow-wrap:anywhere}
.guide-err{display:block;margin-top:3px;font:500 9.5px/1.4 var(--font-mono);color:var(--danger);overflow-wrap:anywhere}
.docker-meta{display:flex;align-items:center;flex-wrap:wrap;gap:4px 6px;margin-bottom:4px}
.proj{display:inline-flex;align-items:center;gap:4px;height:22px;padding:0 7px;border-radius:6px;background:var(--surface-2);border:1px solid var(--hairline);font-size:9.5px;color:var(--muted);white-space:nowrap}
.proj b{font-size:9.5px;font-weight:600;color:var(--ink-2);font-family:var(--font-mono)}
.docker-sub{margin-left:auto;font-size:9.5px;color:var(--muted);white-space:nowrap}
.ctr-list{list-style:none;margin:0;padding:0;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:3px 7px}
.ctr-card{min-width:0;padding:3px 8px 2px;border:1px solid var(--hairline);border-radius:8px;background:var(--surface-2);display:flex;flex-direction:column;gap:0}
.ctr-card.st-ok{background:#FBFDFC;border-color:#D8E8E0}
.ctr-top{display:flex;align-items:center;justify-content:space-between;gap:4px;min-width:0}
.ctr-main{display:inline-flex;align-items:center;gap:5px;min-width:0}
.ctr-dot{width:6px;height:6px;flex:none;border-radius:50%;background:#B9B3A5}
.ctr-dot.dot-ok{background:var(--ok);box-shadow:0 0 0 2px rgba(29,122,90,.13)}
.ctr-dot.dot-warn{background:#C58A2B}
.ctr-dot.dot-danger{background:var(--danger)}
.ctr-svc{font-size:11px;font-weight:700;color:var(--ink);white-space:nowrap;line-height:1.25}
.ctr-project{font:500 8px/1.2 var(--font-mono);color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.ctr-badges{display:inline-flex;align-items:center;gap:3px;flex:none}
.ctr-badges .mini-chip{height:17px;padding:0 5px;font-size:8px}
.health{font-size:8px;font-weight:600;color:var(--ok);white-space:nowrap}
.ctr-name{display:flex;align-items:baseline;gap:4px;min-width:0;font:500 8.5px/1.35 var(--font-mono);color:var(--ink-2);white-space:nowrap;overflow:hidden}
.ctr-fullname{overflow:hidden;text-overflow:ellipsis;flex:0 1 auto}
.ctr-status-text{color:var(--muted);overflow:hidden;text-overflow:ellipsis;flex:1 1 0;min-width:0}
.ctr-meta{display:flex;align-items:baseline;gap:7px;min-width:0;font:500 8px/1.35 var(--font-mono);color:var(--muted);white-space:nowrap;overflow:hidden}
.ctr-image{overflow:hidden;text-overflow:ellipsis;color:var(--ink-2);flex:0 1 auto;min-width:0}
.ctr-ports{overflow:hidden;text-overflow:ellipsis;flex:1 1 0;text-align:right;min-width:0}
.m-label{display:none}
.docker-empty,.jobs-empty{display:flex;align-items:center;gap:7px;padding:12px 10px;border:1px dashed var(--hairline-strong);border-radius:10px;background:var(--surface-2);font-size:11px;line-height:1.6;color:var(--muted)}
.docker-empty svg,.jobs-empty svg{flex:none;color:var(--brass)}
.mini-link{display:inline-flex;align-items:center;gap:3px;padding:5px 3px;border-radius:6px;font-size:11px;font-weight:600;color:var(--forest-bright);white-space:nowrap}
.mini-link:hover{color:var(--forest);text-decoration:underline;text-underline-offset:3px}
.jobs-scroll{overflow:auto;max-height:222px;border-top:1px solid var(--hairline);margin:0 -3px}
.jobs-table{width:100%;border-collapse:collapse;min-width:440px;font-size:10.5px}
.jobs-table th{position:sticky;top:0;z-index:2;background:var(--surface-2);color:var(--muted);font-size:8.5px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;text-align:left;padding:6px 5px;border-bottom:1px solid var(--hairline);white-space:nowrap}
.jobs-table td{padding:6px 5px;border-bottom:1px solid #F0ECE3;vertical-align:middle;color:var(--ink-2)}
.jobs-table tr:last-child td{border-bottom:0}
.jobs-table .num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.job-name{display:block;max-width:190px;font-size:10.5px;font-weight:600;color:var(--ink);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;line-height:1.35}
.job-id{display:block;max-width:190px;font:500 8.5px/1.35 var(--font-mono);color:var(--muted);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.job-time{font-size:9px;color:var(--muted)}
.job-mobile-meta{display:none}

/* 响应式 */
@media(max-width:1180px){
  .counters{gap:8px}
  .counter{padding:8px 9px;gap:7px}
  .counter-icon{width:26px;height:26px}
  .counter-value b{font-size:22px}
  .netlayout{grid-template-columns:minmax(0,1.55fr) minmax(280px,1fr)}
  .lower{grid-template-columns:minmax(0,1.25fr) minmax(0,1fr)}
  .insp-sparks{grid-template-columns:repeat(2,minmax(0,1fr))}
  .insp-spark:last-child{display:none}
}
@media(max-width:1020px){
  .netlayout{grid-template-columns:minmax(0,1fr)}
  .lower{grid-template-columns:minmax(0,1fr)}
  .insp-sparks{grid-template-columns:repeat(3,minmax(0,1fr))}
  .insp-spark:last-child{display:block}
}
@media(max-width:900px){
  .counters{grid-template-columns:repeat(2,minmax(0,1fr))}
}
@media(max-width:760px){
  .topo-bar-info{font-size:11px}
  .sampling-text{white-space:normal;overflow:visible}
  .topo-actions{width:100%;gap:5px}
  .topo-btn{flex:1 1 auto;min-height:42px;padding:0 8px;font-size:12px}
  .counters{gap:8px}
  .counter{padding:9px 9px;gap:7px;border-radius:11px}
  .counter-icon{width:27px;height:27px}
  .counter-value b{font-size:21px}
  .counter-label{font-size:10px}
  .counter-sub{font-size:9px}
  .stage{padding:10px 10px 8px;border-radius:14px}
  .stage-title b{font-size:15px}
  .stage-title small{display:none}
  .stage-room{display:none}
  .topo-map{height:auto;display:flex;flex-direction:column;gap:8px;padding:7px 0 4px;margin:0}
  .topo-links{display:none}
  .node-card.at-master,.node-card.at-slave1,.node-card.at-slave2{position:static;width:100%;margin:0;top:auto;left:auto;right:auto}
  .node-card{padding:9px 11px 8px}
  .node-role{white-space:normal;font-size:10px}
  .node-metrics{gap:3px 14px}
  .nm small{font-size:9.5px}
  .nm b{font-size:11.5px}
  .stage-foot{padding-top:2px}
  .inspector{padding:11px 12px 9px}
  .insp-head h2{font-size:22px}
  .insp-sparks{grid-template-columns:repeat(3,minmax(0,1fr));gap:7px}
  .insp-spark svg{height:32px}
  .kv-grid{grid-template-columns:repeat(3,minmax(0,1fr))}
  .ctr-list{grid-template-columns:minmax(0,1fr);gap:6px;margin-top:3px}
  .ctr-card{padding:8px 10px;gap:3px;border-radius:9px}
  .ctr-top{gap:6px}
  .ctr-svc{font-size:12.5px}
  .ctr-project{font-size:9.5px}
  .ctr-badges .mini-chip{height:20px;padding:0 6px;font-size:9.5px}
  .health{font-size:9.5px}
  .ctr-dot{width:7px;height:7px}
  .ctr-name{font-size:10px;white-space:normal;flex-wrap:wrap;gap:2px 5px}
  .ctr-fullname{overflow:visible;white-space:normal;overflow-wrap:anywhere;flex:none}
  .ctr-status-text{flex:none;white-space:normal;overflow:visible}
  .ctr-meta{font-size:9.5px;white-space:normal;flex-wrap:wrap;gap:3px 8px}
  .ctr-image{overflow:visible;white-space:normal;overflow-wrap:anywhere;flex:none}
  .ctr-ports{overflow:visible;white-space:normal;overflow-wrap:anywhere;flex:none;text-align:left}
  .m-label{display:inline;flex:none;font:600 9px var(--font-ui);color:var(--muted);margin-right:3px}
  .jobs-table{min-width:0}
  .jobs-table th,.jobs-table td{padding:7px 4px}
  .jobs-table .col-dur,.jobs-table .col-finish{display:none}
  .job-name{max-width:none;white-space:normal;overflow:visible;font-size:11px}
  .job-id{max-width:none;overflow:visible;white-space:normal;overflow-wrap:anywhere;font-size:8.5px}
  .job-mobile-meta{display:block;margin-top:2px;font:500 8.5px/1.4 var(--font-mono);color:var(--muted);white-space:nowrap}
  .jobs-scroll{max-height:300px}
  .lower-head h2{font-size:18px}
  .docker-count b{font-size:17px}
  .guide-cmds code{font-size:9px}
  .topo-skel-grid{grid-template-columns:1fr}
}
@media(max-width:400px){
  .insp-sparks{grid-template-columns:repeat(2,minmax(0,1fr))}
  .insp-spark:last-child{display:none}
  .node-metrics{gap:3px 10px}
  .counter-value b{font-size:19px}
  .counter-value span{font-size:9px}
  .docker-badges{gap:4px}
  .topo-actions .topo-btn{flex:1 1 46%;min-height:40px}
  .topo-actions .topo-btn:last-child{flex:1 1 100%}
  .insp-ip{font-size:8.5px}
}
@media(prefers-reduced-motion:reduce){
  .signal,.sampling-dot.is-ok{animation:none!important}
}
</style>

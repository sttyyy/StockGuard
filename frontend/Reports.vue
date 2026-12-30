<script setup lang="ts">
import {computed,ref,watch,onMounted,onBeforeUnmount,nextTick} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {markup,draw} from './reports.generated.js'
import {Clock,Database,ShieldCheck,FlaskConical,ArrowUpRight} from 'lucide-vue-next'

const route=useRoute(),router=useRouter(),root=ref<any>(null),charts:any[]=[]
const TABS=[
  {id:'anomaly',label:'算法对比'},
  {id:'performance',label:'分布式性能'},
  {id:'hive',label:'Hive 对账'},
  {id:'quality',label:'治理实验'},
  {id:'index',label:'市场统计'},
]
const tabs:any=Object.fromEntries(TABS.map(t=>[t.id,t.label]))
const key=computed(()=>Object.hasOwn(tabs,String(route.query.tab))?String(route.query.tab):'anomaly')
let lastKey=''
function clear(){charts.splice(0).forEach(c=>{try{c.dispose()}catch{}})}
function resize(){charts.forEach(c=>{try{c.resize()}catch{}})}
async function show(){
  const changed=lastKey!==''&&lastKey!==key.value
  lastKey=key.value
  clear();await nextTick()
  if(root.value){
    try{draw(root.value,key.value,charts)}catch(e){console.error('report draw failed',e)}
  }
  // 切 tab 后回到报告顶部（否则会落在新报告中段，标题/KPI 全被跳过）
  if(changed){window.scrollTo(0,0);await nextTick();resize()}
}
function goNext(i:number,dir:number){
  const n=(i+dir+TABS.length)%TABS.length
  router.push({path:'/experiments',query:{tab:TABS[n].id}})
  nextTick(()=>{const el=root.value?.querySelectorAll('.rep-tab')?.[n];el?.focus?.()})
}
watch(key,show)
onMounted(()=>{show();window.addEventListener('resize',resize)})
onBeforeUnmount(()=>{clear();window.removeEventListener('resize',resize)})
</script>

<template>
<div class="reports" ref="root">
  <header class="rep-hero">
    <div class="rep-hero-copy">
      <p class="eyebrow">ALGORITHM LAB / 离线实验快照 · 2022–2025</p>
      <h1>算法与实验</h1>
      <p class="rep-lead">同一批可评分证券日上的三种异常检测方法、分布式作业性能、Hive 对账与治理实验；全部数据与口径来自可复现的离线快照，图表可交互、可复算。</p>
      <ul class="rep-meta">
        <li><Clock :size="14"/>离线快照生成于 <span id="gen">—</span></li>
        <li><Database :size="14"/>训练 2022–2023 · 校准 2024 · 测试 2025</li>
        <li><ShieldCheck :size="14"/>口径不变 · 切 tab 自动回顶</li>
      </ul>
    </div>
    <div class="rep-folio" aria-label="共 5 组离线实验">
      <span>EXPERIMENT SET</span>
      <strong>05</strong>
      <small>组可复现实验 · 离线快照</small>
    </div>
  </header>

  <div class="rep-tabs-bar">
    <nav class="rep-tabs" role="tablist" aria-label="实验报告切换">
      <router-link v-for="(t,i) in TABS" :key="t.id" :to="{path:'/experiments',query:{tab:t.id}}" class="rep-tab" :class="{chosen:key===t.id}" role="tab" :aria-selected="key===t.id" :aria-current="key===t.id?'page':undefined" :tabindex="key===t.id?0:-1" @keydown.right.prevent="goNext(i,1)" @keydown.left.prevent="goNext(i,-1)">
        <span class="tab-no">{{String(i+1).padStart(2,'0')}}</span><span class="tab-name">{{t.label}}</span>
      </router-link>
    </nav>
    <span class="rep-tabs-note"><FlaskConical :size="13"/>5 组离线证据 · 切换不重载页面</span>
  </div>

  <div class="rep-context">
    <div class="rep-context-main">
      <p v-if="key==='anomaly'"><i class="ctx-dot" aria-hidden="true"></i>2022–2023 年训练，2024 年校准。孤立森林阈值固定为 <b id="th"></b>，2025 年测试。</p>
      <p v-if="key==='performance'"><i class="ctx-dot" aria-hidden="true"></i>P1–P4 基准实验：Python 单机基线 vs Hadoop MapReduce，同输入、同口径；数据规模与运行参数见各图题注。</p>
      <p v-if="key==='hive'"><i class="ctx-dot" aria-hidden="true"></i>Hive 2.1.0 · Derby metastore · MR 引擎 · 6 张 EXTERNAL 表 · 10 条 HQL 对账查询。</p>
      <p v-if="key==='quality'"><i class="ctx-dot" aria-hidden="true"></i>双源可比行情一致率 <b id="cr"></b> · 逐项核对去重、缺失注入、状态分解与源间一致性。</p>
      <p v-if="key==='index'"><i class="ctx-dot" aria-hidden="true"></i>2022–2025 全市场总览：数据漏斗、年度规模、告警分布、行业结构与关键质量指标。</p>
    </div>
    <router-link class="rep-cta" :to="key==='quality'?'/quality':'/alert'">{{key==='quality'?'核查质量问题':'查看完整告警'}}<ArrowUpRight :size="14"/></router-link>
  </div>

  <div :key="key" class="rep-body" v-html="markup[key]"></div>
</div>
</template>

<style>
/* ==========================================================================
   Reports：5 个实验 tab 的排版 / KPI / 图表卡片节奏（沿用 v-html 报告内容与图数据）
   ========================================================================== */
.reports{font-family:var(--font-ui);color:var(--ink);font-size:14px;line-height:1.6;font-variant-numeric:tabular-nums;min-width:0}
.reports a{color:inherit;text-decoration:none}
.reports p{margin:8px 0;color:var(--ink-2)}
.reports h2,.reports h4{margin:14px 0 8px;font-family:var(--font-serif);color:var(--ink)}

/* Hero（与 App 列表页 / Desk 保持同一编辑式头部） */
.rep-hero{display:flex;align-items:flex-end;justify-content:space-between;gap:32px;padding:26px 0 22px;margin-bottom:14px;border-bottom:1px solid var(--hairline);position:relative}
.rep-hero::after{content:"";position:absolute;left:0;bottom:-1px;width:64px;height:2px;background:var(--brass)}
.rep-hero-copy{min-width:0}
.rep-hero .eyebrow{display:flex;align-items:center;gap:10px;margin:0 0 11px;font:600 11px/1.35 var(--font-latin);letter-spacing:.16em;text-transform:uppercase;color:var(--brass-deep)}
.rep-hero .eyebrow::before{content:"";width:22px;height:1px;flex:none;background:var(--brass)}
.rep-hero h1{margin:0;font-family:var(--font-serif);font-weight:700;font-size:clamp(34px,3.2vw,46px);line-height:1.12;letter-spacing:.015em;color:var(--ink)}
.rep-lead{margin:11px 0 0!important;max-width:76ch;font-size:14.5px;line-height:1.75;color:var(--muted)!important}
.rep-meta{display:flex;flex-wrap:wrap;gap:7px 18px;list-style:none;margin:14px 0 0;padding:0;font-size:12.5px;color:var(--ink-2)}
.rep-meta li{display:inline-flex;align-items:center;gap:6px;white-space:nowrap}
.rep-meta svg{color:var(--forest-bright);flex:none}
.rep-meta #gen{font-variant-numeric:tabular-nums;font-weight:600;color:var(--ink-2)}
.rep-folio{flex:none;min-width:150px;border-left:2px solid var(--brass);padding:2px 0 2px 18px}
.rep-folio>span{display:block;font:600 10px/1.2 var(--font-latin);letter-spacing:.16em;text-transform:uppercase;color:var(--muted)}
.rep-folio strong{display:block;font:700 46px/1.05 var(--font-num);color:var(--forest);margin:6px 0 4px;letter-spacing:-.02em;font-variant-numeric:tabular-nums}
.rep-folio small{display:block;font-size:12px;color:var(--muted);line-height:1.5}

/* Tab 分段控制（sticky，键盘左右切换；移动端横向滚动） */
.rep-tabs-bar{position:sticky;top:var(--header-h);z-index:40;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:10px 0 9px;margin-bottom:10px;background:var(--paper);border-bottom:1px solid var(--hairline)}
.rep-tabs{display:flex;align-items:center;gap:3px;padding:4px;background:var(--surface-2);border:1px solid var(--hairline);border-radius:12px;max-width:100%;overflow-x:auto;scrollbar-width:none}
.rep-tabs::-webkit-scrollbar{display:none}
.rep-tab{display:inline-flex;align-items:center;gap:7px;height:38px;padding:0 14px 0 11px;border-radius:9px;color:var(--ink-2);font-size:13px;font-weight:600;letter-spacing:.01em;white-space:nowrap;flex:none;transition:background .16s var(--ease),color .16s var(--ease),box-shadow .16s var(--ease)}
.rep-tab .tab-no{font:600 9.5px/1 var(--font-latin);letter-spacing:.06em;color:var(--muted);padding:3px 4px;border-radius:4px;background:rgba(20,37,31,.05)}
.rep-tab:hover{background:#fff;color:var(--forest)}
.rep-tab.chosen{background:var(--forest);color:#FFF9EB;box-shadow:0 6px 14px -10px rgba(15,61,53,.7)}
.rep-tab.chosen .tab-no{color:#F0C980;background:rgba(243,231,210,.14)}
.rep-tabs-note{display:inline-flex;align-items:center;gap:5px;font-size:11px;color:var(--muted);white-space:nowrap;flex:none}
.rep-tabs-note svg{color:var(--brass)}

/* 上下文提示条 */
.rep-context{display:flex;align-items:center;justify-content:space-between;gap:8px 16px;flex-wrap:wrap;margin-bottom:14px;padding:9px 13px;border:1px solid var(--hairline);border-radius:11px;background:rgba(255,255,255,.6)}
.rep-context-main{min-width:0}
.rep-context p{display:flex;align-items:center;gap:7px;flex-wrap:wrap;margin:0!important;font-size:12.5px;line-height:1.65;color:var(--ink-2)!important}
.rep-context b{color:var(--a-ink);font-weight:700;font-variant-numeric:tabular-nums}
.ctx-dot{width:6px;height:6px;flex:none;border-radius:50%;background:var(--brass)}
.rep-cta{display:inline-flex;align-items:center;gap:4px;height:32px;padding:0 8px;border-radius:7px;font-size:12px;font-weight:600;color:var(--forest-bright);white-space:nowrap}
.rep-cta:hover{color:var(--forest);text-decoration:underline;text-underline-offset:3px}

/* KPI 卡片 */
.reports .kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(186px,1fr));gap:11px;margin:0 0 14px}
.reports .kpi{position:relative;overflow:hidden;background:var(--surface);border:1px solid var(--hairline);border-radius:var(--r-card);padding:14px 15px 12px;min-width:0;box-shadow:var(--shadow-1);--kpi-accent:var(--forest);--kpi-ink:var(--forest)}
.reports .kpi::before{content:"";position:absolute;left:0;right:0;top:0;height:3px;background:var(--kpi-accent)}
.reports .kpi.cyan{--kpi-accent:var(--forest-bright);--kpi-ink:var(--forest-bright)}
.reports .kpi.gold{--kpi-accent:var(--a);--kpi-ink:var(--a-ink)}
.reports .kpi.blue{--kpi-accent:var(--b);--kpi-ink:var(--b-ink)}
.reports .kpi.pink{--kpi-accent:var(--c);--kpi-ink:var(--c-ink)}
.reports .kpi.green{--kpi-accent:var(--ok);--kpi-ink:var(--ok)}
.reports .kpi.purple{--kpi-accent:var(--slate);--kpi-ink:var(--slate)}
.reports .kpi.red{--kpi-accent:var(--danger);--kpi-ink:var(--danger)}
.reports .kpi .label{font-size:11.5px;font-weight:600;color:var(--muted);letter-spacing:.02em;line-height:1.45;padding-right:4px}
.reports .value{font:700 clamp(23px,2.05vw,30px)/1.15 var(--font-num);color:var(--kpi-ink);margin:6px 0 4px;letter-spacing:-.01em;font-variant-numeric:tabular-nums}
.reports .kpi .sub{font-size:11.5px;line-height:1.55;color:var(--muted)}

/* 图表网格与面板 */
.reports .grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-bottom:14px}
.reports .grid.g2{grid-template-columns:repeat(2,minmax(0,1fr))}
.reports .grid.g3{grid-template-columns:repeat(3,minmax(0,1fr))}
.reports .grid.g23{grid-template-columns:1.15fr .85fr}
.reports .grid.g23c{grid-template-columns:1.35fr 1fr}
.reports .panel{background:var(--surface);padding:16px 17px 14px;border:1px solid var(--hairline);border-radius:var(--r-card);min-width:0;overflow:hidden;box-shadow:var(--shadow-1)}
.reports .panel>h3{display:flex;flex-wrap:wrap;align-items:center;gap:4px 6px;margin:0 0 5px;font-family:var(--font-ui);font-size:15px;font-weight:700;line-height:1.45;letter-spacing:.005em;color:var(--ink)}
.reports .panel>h3 .tag{margin-left:2px}
.reports .note,.reports .sub{font-size:12px;color:var(--muted);line-height:1.65}
.reports .panel>.note{margin:0 0 6px}
.reports .tag{display:inline-flex;align-items:center;margin-left:6px;font-weight:500;font-size:10.5px;color:var(--muted);background:var(--surface-2);border:1px solid var(--hairline);border-radius:999px;padding:1px 8px;vertical-align:middle;line-height:1.65;letter-spacing:.01em}
.reports .chart{width:100%;height:310px}
.reports .chart.sm{height:266px}
.reports .chart.lg{height:338px}
.reports .chart.xl,.reports .chart.xxl{height:470px}

/* 段落、表格、脚注 */
.reports .section-title{display:flex;align-items:center;gap:8px;margin:24px 0 10px;padding-left:11px;border-left:3px solid var(--brass);font-family:var(--font-serif);font-size:16px;font-weight:700;letter-spacing:.01em;color:var(--ink)}
.reports .section-title small{font-family:var(--font-ui);font-size:11.5px;font-weight:500;color:var(--muted)}
.reports .bullets{margin:6px 0 0;padding-left:19px;color:var(--ink-2);font-size:12.5px;line-height:1.9}
.reports .bullets li{padding-left:2px;margin-bottom:2px}
.reports .bullets li::marker{color:var(--brass);font-size:.85em}
.reports .bullets b{color:var(--a-ink);font-weight:600}
.reports .hl{color:var(--forest-bright);font-weight:600}
.reports code{background:var(--surface-3);color:var(--ink-2);padding:1px 5px;border-radius:4px;font-size:.9em;font-family:var(--font-mono);border:1px solid var(--hairline)}
.reports .tbl-wrap{overflow-x:auto;overflow-y:hidden;max-width:100%;border:1px solid var(--hairline);border-radius:11px;background:var(--surface);margin-top:8px;-webkit-overflow-scrolling:touch}
.reports .tbl{width:100%;border-collapse:collapse;font-size:12.5px;min-width:560px}
.reports .tbl th{position:sticky;top:0;z-index:2;background:var(--surface-2);color:var(--muted);text-align:left;font-weight:600;font-size:11px;letter-spacing:.02em;white-space:nowrap;border-bottom:1px solid var(--hairline);padding:9px 10px}
.reports .tbl th:first-child,.reports .tbl td:first-child{padding-left:13px}
.reports .tbl th:last-child,.reports .tbl td:last-child{padding-right:13px}
.reports .tbl td{color:var(--ink-2);border-bottom:1px solid #F0ECE3;vertical-align:top;padding:8px 10px;line-height:1.65;white-space:normal}
.reports .tbl tbody tr:last-child td{border-bottom:0}
.reports .tbl tbody tr:nth-child(even){background:#FCFBF8}
.reports .tbl tbody tr:hover{background:#F6F8F4}
.reports .tbl td b{color:var(--ink);font-weight:650}
.reports .tbl td.num,.reports .tbl th.num{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.reports #qtable td:nth-child(3),.reports #qtable td:nth-child(7){white-space:nowrap}
.reports #qtable td:nth-child(6){min-width:280px}
.reports .num{text-align:right;font-variant-numeric:tabular-nums}

/* A/B/C 与语义 pill：全站同色 */
.reports .pill{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:600;line-height:1.55;letter-spacing:.01em;white-space:nowrap;background:var(--surface-3);color:var(--ink-2);border:1px solid var(--hairline)}
.reports .pill.A{background:var(--a-soft);color:var(--a-ink);border-color:var(--a-line)}
.reports .pill.B{background:var(--b-soft);color:var(--b-ink);border-color:var(--b-line)}
.reports .pill.C{background:var(--c-soft);color:var(--c-ink);border-color:var(--c-line)}
.reports .pill.red{background:var(--danger-soft);color:var(--danger);border-color:#EBC6C9}
.reports .pill.green{background:var(--ok-soft);color:var(--ok);border-color:#C5DFD3}
.reports .pill.muted{background:var(--surface-3);color:var(--muted);border-color:var(--hairline)}
.reports .foot{margin-top:20px;padding:11px 14px;border:1px solid var(--hairline);border-radius:11px;background:var(--surface-2);font-size:11.5px;line-height:1.8;color:var(--muted)}
.reports .foot b{color:var(--ink-2);font-weight:600}
.reports .foot a{color:var(--forest-bright);font-weight:600}

/* 响应式 */
@media(max-width:1240px){
  .reports .panel{padding:14px 14px 12px}
  .reports .chart.lg{height:310px}
  .reports .chart.xl,.reports .chart.xxl{height:430px}
}
@media(max-width:1120px){
  .reports .grid,.reports .grid.g2,.reports .grid.g3,.reports .grid.g23,.reports .grid.g23c{grid-template-columns:minmax(0,1fr)}
  .reports .chart,.reports .chart.xl,.reports .chart.xxl{height:340px}
  .reports .chart.sm{height:280px}
  .reports .chart.lg{height:330px}
  .rep-tabs-note{display:none}
}
@media(max-width:760px){
  .rep-hero{flex-direction:column;align-items:stretch;gap:12px;padding:18px 0 14px;margin-bottom:12px}
  .rep-hero h1{font-size:31px}
  .rep-lead{font-size:13.5px;line-height:1.7;margin-top:8px!important}
  .rep-meta{gap:6px 12px;font-size:11.5px;margin-top:11px}
  .rep-meta li{white-space:normal}
  .rep-folio{border-left:0;border-top:1px solid var(--hairline);padding:9px 0 0;display:flex;align-items:baseline;flex-wrap:wrap;gap:3px 9px;min-width:0}
  .rep-folio>span{width:100%}
  .rep-folio strong{font-size:28px;margin:0}
  .rep-folio small{margin:0}
  .rep-tabs-bar{padding:8px 0 7px;margin-bottom:10px;gap:6px}
  .rep-tabs{width:100%;border-radius:11px;padding:3px;gap:2px}
  .rep-tab{height:38px;padding:0 11px;font-size:12.5px;gap:5px;flex:1 0 auto;justify-content:center}
  .rep-context{padding:8px 10px;border-radius:10px;margin-bottom:10px}
  .rep-context p{font-size:11.5px;gap:5px}
  .rep-cta{height:28px;font-size:11.5px}
  .reports .kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:10px}
  .reports .kpi{padding:11px 11px 10px;border-radius:12px}
  .reports .kpi .label{font-size:10.5px}
  .reports .value{font-size:22px;margin:5px 0 3px}
  .reports .kpi .sub{font-size:10.5px;line-height:1.5}
  .reports .grid{gap:10px;margin-bottom:10px}
  .reports .panel{padding:12px 11px 10px;border-radius:12px}
  .reports .panel>h3{font-size:14px;line-height:1.45;gap:3px 5px}
  .reports .tag{font-size:9.5px;padding:1px 6px;margin-left:2px}
  .reports .note{font-size:11px;line-height:1.6}
  .reports .chart,.reports .chart.sm,.reports .chart.lg,.reports .chart.xl,.reports .chart.xxl{height:256px}
  .reports .chart.lg{height:280px}
  .reports .chart.xl,.reports .chart.xxl{height:330px}
  .reports .section-title{font-size:14px;margin:18px 0 8px;gap:5px;flex-wrap:wrap}
  .reports .section-title small{font-size:10.5px}
  .reports .bullets{font-size:12px;line-height:1.8;padding-left:17px}
  .reports .tbl{min-width:620px;font-size:11.5px}
  .reports .tbl th,.reports .tbl td{padding:7px 8px}
  /* 热力图/12 月密集图在 390 下保留可读宽度：卡片内横向滚动，不压缩到不可读 */
  .reports .panel{overflow-x:auto;overflow-y:hidden}
  .reports #monthHeat,.reports #yearBoardHeat,.reports #skipHeat{min-width:660px}
  .reports #hiveMonth{min-width:600px}
  .reports .foot{padding:9px 10px;font-size:10.5px;line-height:1.7;margin-top:14px}
  .reports #qtable td:nth-child(6){min-width:240px}
}
@media(max-width:400px){
  .rep-hero h1{font-size:29px}
  .reports .kpi{padding:10px 9px 9px}
  .reports .value{font-size:20px}
  .reports .kpi .label{font-size:10px}
  .reports .panel{padding:11px 9px 9px}
  .rep-tab{padding:0 9px;font-size:12px}
}
</style>

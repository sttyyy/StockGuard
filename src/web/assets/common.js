/* 公共：导航 / KPI / 状态条 / 图表工具（v2 美化版） */
const PAL = {cyan:'#22d3ee',blue:'#60a5fa',green:'#34d399',gold:'#fbbf24',pink:'#f472b6',purple:'#a78bfa',red:'#fb7185',muted:'#94a3b8'};
const NAV = [
  ['index.html','总览'],['quality.html','数据质量'],['anomaly.html','异常检测对比'],
  ['alerts.html','告警与复核'],['performance.html','性能与扩容'],['hive.html','Hive 结果层']
];
function renderNav(active){
  var el=document.getElementById('nav'); if(!el) return;
  el.innerHTML = NAV.map(function(x){
    return '<a href="'+x[0]+'" class="'+(x[0]===active?'active':'')+'">'+x[1]+'</a>';
  }).join('');
}
function renderChips(){
  var el=document.getElementById('chips'); if(!el) return;
  var chips=[
    ['c','HDFS 2 Live DataNode · 2 副本 · 128MB 块'],
    ['', 'YARN 2 NodeManager · 4 vCore / 5GB'],
    ['p','Hive 2.1.0 · Derby metastore · MR 引擎'],
    ['g','窗口 2022-01-04 ~ 2025-12-31 · 969 交易日'],
    ['c','双源 9,578,764 行 → 可信 4,837,780 → 可评分 4,629,734']
  ];
  el.innerHTML = chips.map(function(c){return '<span class="chip '+c[0]+'"><i></i>'+c[1]+'</span>';}).join('');
}
function renderKpis(id, list){
  var el=document.getElementById(id); if(!el) return;
  el.innerHTML = list.map(function(k){
    return '<div class="kpi '+(k.accent||'')+'"><div class="label">'+k.label+'</div><div class="value">'+k.value+
      '</div><div class="sub">'+(k.sub||'')+'</div></div>';
  }).join('');
}
function chart(id, option){
  var el=document.getElementById(id); if(!el) return null;
  var c=echarts.init(el); c.setOption(option);
  window.addEventListener('resize', function(){ c.resize(); });
  return c;
}
var axisL = {axisLine:{lineStyle:{color:'rgba(148,163,184,.28)'}}, axisTick:{show:false}, axisLabel:{color:'#94a3b8',fontSize:11}, splitLine:{lineStyle:{color:'rgba(148,163,184,.1)'}}};
var tip = {backgroundColor:'rgba(10,20,36,.96)', borderColor:'rgba(34,211,238,.35)', textStyle:{color:'#e6edf7',fontSize:12}, confine:true, extraCssText:'box-shadow:0 8px 30px rgba(0,0,0,.45);border-radius:9px;'};
var leg = {textStyle:{color:'#94a3b8',fontSize:11}, itemWidth:10, itemHeight:8, top:0, right:4};
function barSeries(name, data, color){ return {name:name,type:'bar',data:data,itemStyle:{color:color,borderRadius:[4,4,0,0]},barMaxWidth:24}; }
function pct(v){ return (v==null? '—' : Number(v).toFixed(1)+'%'); }
function intf(n){ return (n==null? '—' : Number(n).toLocaleString('en-US')); }
function grad(c1, c2, vertical){
  return new echarts.graphic.LinearGradient(0,0,vertical?0:1,vertical?1:0,[{offset:0,color:c1},{offset:1,color:c2}]);
}

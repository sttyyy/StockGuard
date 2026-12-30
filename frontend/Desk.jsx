import React,{useEffect,useState,useRef} from 'react'
import {createRoot} from 'react-dom/client'
import {Layers,ShieldCheck,Activity,Radio,ScanLine,ArrowUpRight,Play,Pause,StepForward,Square,ChartNoAxesCombined,CalendarDays,WifiOff,Clock,TriangleAlert,Inbox,ChevronRight} from 'lucide-react'
import * as ec from 'echarts'
import './desk.css'

const num=n=>(n==null||!Number.isFinite(Number(n))?0:Number(n)).toLocaleString('en-US')

/* 趋势图：只初始化一次，ResizeObserver 负责自适应，卸载时 dispose；点击数据点可选日期 */
function Trend({data,select,replay}){
  const node=useRef(null),instance=useRef(null),selectRef=useRef(select)
  selectRef.current=select
  useEffect(()=>{
    const el=node.current;if(!el)return
    const c=ec.init(el);instance.current=c
    const res=new ResizeObserver(()=>{try{c.resize()}catch{}});res.observe(el)
    c.on('click',p=>{if(p&&p.name)selectRef.current?.(p.name)})
    return ()=>{res.disconnect();c.dispose();instance.current=null}
  },[])
  useEffect(()=>{
    const c=instance.current;if(!c)return
    const names=replay?['去重候选']:['A 固定阈值','B 滚动 Z','C 孤立森林']
    const palette=replay?['#0B6B5C']:['#B27A26','#2F5D8A','#A14E6B']
    const series=names.map((name,i)=>({
      name,type:'line',symbol:'circle',symbolSize:5.5,showSymbol:data.length<24,smooth:.16,
      lineStyle:{width:2,color:palette[i]},itemStyle:{color:palette[i],borderColor:'#FFFDF8',borderWidth:1.4},
      emphasis:{focus:'series'},
      areaStyle:replay
        ?{color:new ec.graphic.LinearGradient(0,0,0,1,[{offset:0,color:'rgba(11,107,92,.2)'},{offset:1,color:'rgba(11,107,92,.01)'}])}
        :{opacity:.055,color:palette[i]},
      data:data.map(x=>+x[i+1])
    }))
    c.setOption({
      animationDuration:360,
      color:palette,
      series,
      tooltip:{trigger:'axis',backgroundColor:'#FFFDF8',borderColor:'#DDD9CE',borderWidth:1,padding:[8,10],textStyle:{color:'#14251F',fontSize:12},axisPointer:{type:'line',lineStyle:{color:'#B9B2A2',type:'dashed'}},extraCssText:'box-shadow:0 12px 28px -14px rgba(15,61,53,.35);border-radius:10px;'},
      legend:{top:0,left:0,itemWidth:12,itemHeight:6,itemGap:16,icon:'roundRect',textStyle:{color:'#33443E',fontSize:11.5}},
      grid:{left:46,right:16,bottom:28,top:42},
      xAxis:{type:'category',data:data.map(v=>v[0]),axisLabel:{hideOverlap:true,formatter:s=>s.slice(5),color:'#5B6C65',fontSize:10.5,margin:10},axisLine:{lineStyle:{color:'#D5D0C4'}},axisTick:{show:false}},
      yAxis:{type:'value',minInterval:1,splitLine:{lineStyle:{color:'#ECE8DE'}},axisLabel:{color:'#5B6C65',fontSize:10.5},axisLine:{show:false},axisTick:{show:false}}
    },true)
  },[data,replay])
  return <div ref={node} className="trend-chart" role="img" aria-label={replay?'回放候选趋势折线图':'每日告警量折线图：A 固定阈值、B 滚动 Z、C 孤立森林'}/>
}

function Tiles({items}){
  return <div className="tiles">{items.map(([label,value,sub,Icon,tone])=>
    <article key={label} className={'tile tone-'+(tone||'forest')}>
      <div className="tile-top"><span className="tile-label">{label}</span><span className="tile-icon"><Icon size={16} strokeWidth={1.8}/></span></div>
      <b className="tile-value">{value}</b>
      <small className="tile-sub">{sub}</small>
    </article>)}
  </div>
}

function Desk({api,replay}){
  const [dates,D]=useState([]),[day,choose]=useState('2025-12-31')
  const [rows,R]=useState([]),[listLoading,setListLoading]=useState(false)
  const [stats,T]=useState([]),[statsReady,setStatsReady]=useState(false)
  const [online,O]=useState(false),[connecting,setConnecting]=useState(true),[msg,M]=useState('')
  const [cfg,C]=useState({days:60,start:0,speed:5,mode:'dual',scenario:'normal'})
  const [s,S]=useState({})

  /* 日期序列（真实 daily.csv）与待复核统计 */
  useEffect(()=>{
    let live=true
    fetch('/daily.csv').then(r=>r.text()).then(txt=>{if(!live)return;D(txt.trim().split(/\r?\n/).slice(1).map(r=>{const a=r.split(',');return [a[0],...a.slice(4,7)]}).filter(x=>x[0]))}).catch(()=>{if(live)D([])})
    if(!replay){api('stats',undefined,true).then(v=>{if(live){T(Array.isArray(v)?v:[]);setStatsReady(true)}}).catch(()=>{if(live)setStatsReady(true)})}
    return ()=>{live=false}
  },[replay])

  /* 首页：按所选日期读取「滚动 Z 命中」优先复核名单（真实 API） */
  useEffect(()=>{
    if(replay)return
    let live=true;setListLoading(true)
    api('list?hit=B&date='+encodeURIComponent(day),undefined,true).then(v=>{
      if(!live)return
      R((v.rows||[]).slice(0,8).map(x=>({...x,d:JSON.parse(x.detail)})))
    }).catch(()=>{if(live)R([])}).finally(()=>{if(live)setListLoading(false)})
    return ()=>{live=false}
  },[day,replay])

  /* 回放：只连接真实流服务；离线时明确降级，不生成任何伪造数据 */
  useEffect(()=>{
    if(!replay)return
    let ws,timer,done=false
    async function connect(){
      try{
        const {ticket}=await api('feed',undefined,true);if(done)return
        const host=location.hostname||'127.0.0.1'
        ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+host+':8022/feed')
        ws.onopen=()=>{if(!done)setConnecting(false);ws.send(ticket)}
        ws.onmessage=e=>{if(done)return;setConnecting(false);O(true);try{S(JSON.parse(e.data))}catch{}}
        ws.onclose=()=>{O(false);setConnecting(false);if(!done)timer=setTimeout(connect,3000)}
        ws.onerror=()=>{setConnecting(false)}
      }catch{if(!done){setConnecting(false);O(false);timer=setTimeout(connect,5000)}}
    }
    connect()
    return ()=>{done=true;clearTimeout(timer);try{ws?.close()}catch{}}
  },[])

  const op=async op=>{M('');try{await api('replay',{op,...cfg})}catch{M('操作失败：请检查工程师权限及当前回放状态')}}
  const running=['running','paused','step'].includes(s.status)
  const end=dates.findIndex(x=>x[0]===day)
  const lastDate=dates.length?dates[dates.length-1][0]:''
  const trendData=end>=0?dates.slice(Math.max(0,end-39),end+1):[]
  const feed=replay?(online?(s.recent||[]):[]):rows
  const statusText=online?({running:'回放中',paused:'已暂停',done:'对账完成',incomplete:'差异待查',error:'运行失败',stopped:'已停止'}[s.status]||'已连接'):(connecting?'连接中':'离线')
  const statusTone=online?(['error'].includes(s.status)?'danger':running?'ok':'info'):(connecting?'loading':'off')
  const pctVal=Math.min(100,Math.max(0,100*(Number(s.n)||0)/(Number(s.expected)||1)))

  /* 真实统计值；未就绪或离线时使用破折号，不显示假 0 */
  const blindPending=statsReady?(stats.find(x=>x.kind==='blind'&&x.status==='待复核')?.n??0):null
  const tiles=replay?[
    ['输入事件',online?num(s.sent):'—',online?'含预热及重复事件':'等待流服务连接',Layers,'forest'],
    ['已对账',online?num(s.n):'—',online?'目标 '+num(s.expected)+' 个证券日':'等待流服务连接',ScanLine,'blue'],
    ['异动候选',online?num(s.alerts):'—',online?'按证券日去重':'等待流服务连接',Activity,'brass'],
    ['批流差异',online?num(s.bad):'—',online?'特征、分数及命中':'等待流服务连接',ShieldCheck,'slate'],
  ]:[
    ['可信证券日','4,837,780','2022–2025 · 5,351 只证券',Layers,'forest'],
    ['可评分样本','1,236,800','2025 · 243 个交易日',ScanLine,'blue'],
    ['市场候选','36,302','三种方法合并去重',Activity,'brass'],
    ['盲审待核',blindPending==null?'—':num(blindPending),'含未告警对照',ShieldCheck,'slate'],
  ]

  const fields=[
    ['mode','输入',{dual:'原始双源',trusted:'可信底稿'}],
    ['scenario','场景',{normal:'正常回放',fault:'故障注入'}],
    ['start','起始日',Object.fromEntries(dates.slice(0,Math.max(0,244-cfg.days)).map((v,i)=>[i,v[0]]))],
    ['days','交易日',{20:'20 日',60:'60 日',243:'全年'}],
    ['speed','速度',{1:'1 日 / 秒',5:'5 日 / 秒',20:'20 日 / 秒',100:'全速'}],
  ]

  return <div className="desk">
    <header className="desk-hero">
      <div className="desk-hero-copy">
        <p className="eyebrow">{replay?'STREAM LAB / 历史日线模拟':'MARKET INTELLIGENCE / 2025 年度'}</p>
        <h1>{replay?'行情回放':'市场风险总览'}</h1>
        <p className="desk-lead">{replay?'100 只全年可评分证券 · 21 日预热 · Kafka → Flink → 孤立森林；回放结果与正式告警隔离。':'区分源间冲突与真实波动，按历史偏离程度优先核查。先核对行情质量，再追踪异常波动。'}</p>
        <ul className="desk-meta">
          {replay?<>
            <li><Radio size={14}/>100 只全年可评分证券</li>
            <li><Clock size={14}/>21 日预热 · 10s 级实时对账</li>
            <li><ShieldCheck size={14}/>历史回放与正式告警隔离</li>
          </>:<>
            <li><CalendarDays size={14}/>数据截至 {lastDate||'2025-12-31'}</li>
            <li><Layers size={14}/>2022–2025 历史快照 · 5,351 只证券</li>
            <li><Clock size={14}/>2025 年 · 243 个交易日 · 1,236,800 可评分样本</li>
          </>}
        </ul>
        {!replay&&<div className="abc-key" aria-label="方法颜色图例：A 琥珀、B 墨蓝、C 玫紫">
          <span className="abc-key-label">方法色</span>
          <span><i className="abc-dot a"/>A 固定阈值</span>
          <span><i className="abc-dot b"/>B 滚动 Z</span>
          <span><i className="abc-dot c"/>C 孤立森林</span>
        </div>}
      </div>
      <div className="desk-hero-aside">
        <div className="desk-folio">
          <span>{replay?'STREAM STATUS':'DATA THROUGH'}</span>
          <strong className={replay?'is-word '+(online?'is-ok':'is-off'):''}>{replay?statusText:(lastDate||'—')}</strong>
          <small>{replay?(online?'流服务 :8022 已连接':'本机流服务 :8022 未连接'):'2022–2025 历史快照'}</small>
        </div>
        {!replay&&<a className="btn btn-primary desk-cta" href="#/replay"><Radio size={16}/>打开行情回放<ArrowUpRight size={15}/></a>}
      </div>
    </header>

    {replay&&<section className="controls-sheet" aria-label="回放控制台">
      <div className="controls-head">
        <div><h3><Radio size={18}/>回放控制台</h3><p className="sheet-sub">配置输入与节奏后开始回放；单步仅在暂停时可用，停止后可重新开始。</p></div>
        <span className={'status-pill tone-'+statusTone} role="status"><i className="status-dot" aria-hidden="true"/>{statusText}</span>
      </div>
      {!online&&<div className="offline-note" role="status">
        <WifiOff size={18}/>
        <div><b>{connecting?'正在连接流服务…':'流服务未连接 · 已降级为空态'}</b><p>请启动 <code>StockGuard-Stream.cmd</code>，连接恢复后本页自动更新；离线期间不展示任何回放指标或候选数据。</p></div>
      </div>}
      <div className="control-grid">
        {fields.map(([k,label,opt])=>
          <label key={k} htmlFor={'desk-'+k}><span className="control-label">{label}</span>
            <span className="select-wrap"><select id={'desk-'+k} disabled={running||(k==='start'&&!dates.length)} value={cfg[k]} onChange={e=>C({...cfg,...(k==='days'?{start:0}:{}),[k]:['days','start','speed'].includes(k)?+e.target.value:e.target.value})}>
              {Object.entries(opt).map(([v,n])=><option value={v} key={v}>{n}</option>)}
            </select></span>
          </label>)}
      </div>
      <div className="control-actions">
        <button type="button" className="btn btn-primary" disabled={!online} onClick={()=>op(!running?'start':s.status==='paused'?'running':'paused')}>
          {running&&s.status!=='paused'?<Pause size={15}/>:<Play size={15}/>}{!running?'开始回放':s.status==='paused'?'继续':'暂停'}
        </button>
        <button type="button" className="btn btn-secondary" disabled={!online||s.status!=='paused'} onClick={()=>op('step')}><StepForward size={15}/>单步</button>
        <button type="button" className="btn btn-secondary" disabled={!online||!running} onClick={()=>op('stopped')}><Square size={14}/>停止</button>
        {msg&&<span className="control-msg" role="alert"><TriangleAlert size={14}/>{msg}</span>}
        <span className="control-hint">{online?'历史回放与正式告警隔离 · 操作写入回放审计日志':'离线时控件已禁用；请先启动流服务'}</span>
      </div>
    </section>}

    <Tiles items={tiles}/>

    <div className="columns">
      <section className="sheet trend-sheet">
        <div className="sheet-head">
          <div><h3><ChartNoAxesCombined size={18}/>{replay?'回放候选趋势':'每日告警量'}</h3>
            <p className="sheet-sub">{replay?(online?('交易日 '+(s.day||'—')+' · 按证券日去重'):'等待流服务 · 离线不展示数据'):(trendData.length?('区间 '+trendData[0][0].slice(5)+' – '+day.slice(5)+' · 点击数据点切换日期'):'正在读取交易日历…')}</p></div>
          <span className="sheet-tag">{replay?(online?'LIVE':'OFFLINE'):'A / B / C'}</span>
        </div>
        {replay?(
          online?(
            (s.points&&s.points.length)
              ?<Trend data={s.points} replay={true}/>
              :<div className="chart-empty"><Activity size={22}/><b>等待回放事件</b><p>回放开始后，每日候选数量将在此绘制趋势；未收到事件前不展示任何模拟数据。</p></div>
          ):(
            <div className="chart-empty offline"><WifiOff size={22}/><b>回放服务离线</b><p>启动 <code>StockGuard-Stream.cmd</code> 后自动连接；离线时图表保持空态，不显示模拟曲线。</p></div>
          )
        ):(
          trendData.length?<Trend data={trendData} select={choose} replay={false}/>:<div className="chart-empty"><CalendarDays size={22}/><b>正在准备交易日历</b><p>从 daily.csv 读取真实交易日序列…</p></div>
        )}
        {replay?(
          online&&<>
            <div className="progress-row"><span>对账进度</span><b>{num(s.n)} / {num(s.expected)}</b></div>
            <div className="progress" role="progressbar" aria-valuemin="0" aria-valuemax={Number(s.expected)||1} aria-valuenow={Number(s.n)||0} aria-label="回放对账进度"><i style={{width:pctVal+'%'}}/></div>
            <p className="trend-meta">{s.mode==='dual'?'双源':'底稿'} · {s.scenario==='fault'?'故障注入':'正常'} · 批次 <b>{s.id||'—'}</b> · 模型 <b>{s.model||'—'}</b> · 最近处理 <b>{s.latency||0} ms</b></p>
          </>
        ):(
          <div className="chart-foot">
            <label htmlFor="desk-day"><CalendarDays size={15}/>选择日期查看优先复核名单</label>
            <span className="select-wrap"><select id="desk-day" value={day} onChange={e=>choose(e.target.value)}>{dates.map(([d])=><option key={d} value={d}>{d}</option>)}</select></span>
          </div>
        )}
      </section>

      <section className="sheet list-sheet">
        <div className="sheet-head">
          <div><h3><Activity size={18}/>{replay?'最近异动':'优先复核 · 滚动 Z'}</h3>
            <p className="sheet-sub">{replay?(online?'最新候选 · 开盘前优先关注':'等待流服务'):('交易日 '+day+' · 按 |Z| 降序')}</p></div>
          <a className="sheet-link" href={'#/alert?date='+(replay?(online?(s.day||''):''):day)}>查看告警 <ArrowUpRight size={14}/></a>
        </div>
        {feed.length?(
          <div className="table-wrap">
            <table>
              <thead><tr><th scope="col">证券</th><th scope="col">{replay?'交易日':'代码'}</th><th scope="col" className="num">涨跌幅</th><th scope="col" className="num">{replay?'命中':'|Z|'}</th></tr></thead>
              <tbody>{feed.slice(0,8).map(x=>{
                const r=replay?Number(x.r):Number(x.d?.r||0)*100
                const up=r>0,down=r<0
                return <tr key={x.code+(x.day||x.daystr||'')}>
                  <td><a className="sec-link" href={'#/alert?code='+x.code+'&date='+(replay?x.day:day)}><span className="sec-name">{x.name}</span><span className="sec-code">{x.code}</span></a></td>
                  <td className="mono-cell">{replay?x.day:x.code}</td>
                  <td className={'num chg '+(up?'up':down?'down':'')}>{up?'+':''}{(Number.isFinite(r)?r:0).toFixed(2)}%</td>
                  <td className="num z-cnt">{replay?x.hits:Number(x.d?.abs_z||0).toFixed(2)}</td>
                </tr>
              })}</tbody>
            </table>
          </div>
        ):(
          <div className={'mini-empty'+(replay&&!online?' offline':'')}>
            {replay&&!online?<WifiOff size={18}/>:<Inbox size={18}/>}
            <span>{replay?(online?'当前没有候选记录':'流服务离线，暂无候选数据；连接恢复后自动刷新。'):(listLoading?'正在读取优先复核名单…':'当前没有候选记录')}</span>
          </div>
        )}
        {!replay&&<p className="table-note">数据口径：2025 年可评分证券日，滚动 Z 命中且涨跌方向优先；点击证券进入告警复核。</p>}
      </section>
    </div>

    {replay?(
      <div className="footline replay-foot">
        <div className="foot-stats">
          <span>质量旁路 <b>{online?num(s.issues):'—'}</b></span>
          <span>坏消息 <b>{online?num(s.dead):'—'}</b></span>
          <span>重复特征 <b>{online?num(s.duplicates):'—'}</b></span>
          <span>最大偏差 <b>{online?(s.maxError??0):'—'}</b></span>
        </div>
        <span className="foot-note"><ShieldCheck size={13}/>历史回放与正式告警隔离{online?'':' · 离线时统计留空'}</span>
      </div>
    ):(
      <nav className="quick-links" aria-label="快捷入口">
        <a href="#/quality"><span className="ql-text"><span className="ql-kicker">DATA QUALITY</span><span className="ql-title">核对双源冲突</span></span><ArrowUpRight size={16}/></a>
        <a href="#/blind"><span className="ql-text"><span className="ql-kicker">BLIND REVIEW</span><span className="ql-title">进入盲审</span></span><ArrowUpRight size={16}/></a>
        <a href="#/experiments"><span className="ql-text"><span className="ql-kicker">EXPERIMENTS</span><span className="ql-title">查看模型实验</span></span><ArrowUpRight size={16}/></a>
      </nav>
    )}
  </div>
}
export function mount(node,api,replay){const root=createRoot(node);root.render(<Desk api={api} replay={replay}/>);return ()=>root.unmount()}

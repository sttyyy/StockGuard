import {readFileSync,writeFileSync} from 'node:fs'
const read=file=>readFileSync(new URL('../src/web/'+file,import.meta.url),'utf8')
const common=read('assets/common.js')
const helpers=common.slice(0,common.indexOf('const NAV'))+common.slice(common.indexOf('function renderKpis'))

/* ---------------------------------------------------------------------------
 * 旧版六页大屏是深色主题；Reports 在浅色工作台里复用它们的 HTML/ECharts 脚本。
 * 这里把深色主题的“全部”颜色字面量映射成浅色可读 token（含 ECharts 的
 * axisLabel / label / legend / gauge title,detail / tooltip / 内联样式）。
 * 2026-12-19 修复：原 localize 只替换 6 个色值，残留 #cbd7e8×37、#64748b×22、
 * #f1f7ff（仪表盘读数）、#93a7c2（仪表盘标题）等，白底对比度仅 1.08–1.46:1。
 * ------------------------------------------------------------------------- */
// 2026-12-20 全站焕新：热力图/桑基色带统一到「日间研究台」暖纸—琥珀体系
// 说明：热力图单元格内文字为深墨色 #14251F，色带最深处仍保持 ≥5:1 对比度
const RAMP6=['#F7F3EB','#F0E8D8','#E8D8BA','#DEBF8B','#D6AA66','#CE9550']
const RAMP7=['#F7F3EB','#F2ECDF','#EBE1CC','#E3D4B4','#DCC79C','#D5B983','#CEAB6B']
// 年度来源 Sunburst：低饱和暖纸/鼠尾草/雾蓝/玫粉，深色标签始终可读
const SUN=['#E9D6AE','#C4DACF','#E9C8A8','#CFD8E3','#E2C2CC','#D7DFC4','#EAD9B8','#C9D4D0']

const LIGHT={
  // —— 文字：旧深色主题的浅字 → 浅底深字（白底对比度均 ≥ 4.5:1） ——
  '#cbd7e8':'#33443E',   // 10.31:1（坐标轴/柱顶数值/表格内联）
  '#e6edf7':'#263E56',   // 11.02:1
  '#e8eef9':'#14251F',   // 15.98:1
  '#f1f7ff':'#0F3D35',   // 12.07:1（仪表盘 detail 读数）
  '#eef6ff':'#14251F',   // 桑基图节点标签
  '#93a7c2':'#5B6C65',   // 5.56:1（仪表盘 title）
  '#64748b':'#5B6C65',   // 5.56:1（nameTextStyle / 轴名）
  '#8fa3bd':'#5B6C65',
  '#9fb3cd':'#33443E',
  '#94a3b8':'#5B6C65',   // 5.56:1（axisL / legend / tooltip 文本）
  '#c6d7ec':'#33443E',
  // —— 数据色：旧霓虹色 → 浅底可读的深一档语义色 ——
  // —— A/B/C 全站统一色（与 App / Desk 的 --a/--b/--c 完全一致；文字用更深一档保证 ≥4.5:1） ——
  '#22d3ee':'#0B6B5C',   // 6.42:1 森林绿（品牌强调）
  '#34d399':'#1D7A5A',   // 5.27:1 成功绿
  '#fbbf24':'#B27A26',   // A 方法 · 琥珀 #B27A26（填充/线/点；label 文本自动换 #8A5A14）
  '#60a5fa':'#2F5D8A',   // B 方法 · 墨蓝 #2F5D8A
  '#f472b6':'#A14E6B',   // C 方法 · 玫紫 #A14E6B
  '#fb7185':'#B8403D',   // 5.47:1 涨/危险红
  '#a78bfa':'#4F6F73',   // 5.45:1 灰青（辅助类别色，替代紫色）
  '#0ea5e9':'#2F5D8A',
  '#3b82f6':'#2F5D8A',
  '#2f6fb7':'#2F5D8A',
  '#38bdf8':'#2F5D8A',
  '#7dd3fc':'#274E76',   // 8.61:1（P1 吞吐/成本柱顶标签）
  '#6366f1':'#0F3D35',   // 渐变端 → 深墨绿
  '#f59e0b':'#B27A26',
  '#0e7490':'#0F3D35',   // P1 成本效率渐变端
  '#0891b2':'#0B6B5C',
  '#155e75':'#0F3D35',
  // —— 旧深色背景/边框 → 浅色分隔（白卡片上用白色缝隙或浅色底） ——
  '#0b1324':'#FFFFFF',
  '#111c31':'#FFFFFF',
  '#13253d':'#F3EFE6',
  '#1e3a5f':'#E4EEE9',
  '#123a55':'#E4EEE9',
  // —— rgba：旧半透明深色/霓虹色 → 浅底对应色 ——
  'rgba(148,163,184,.28)':'rgba(91,108,101,.42)',  // 坐标轴线
  'rgba(148,163,184,.18)':'rgba(91,108,101,.24)',  // 雷达 splitLine
  'rgba(148,163,184,.13)':'rgba(20,37,31,.12)',    // 仪表盘 axisLine 底轨
  'rgba(148,163,184,.1)':'rgba(20,37,31,.09)',     // 网格 splitLine
  'rgba(148,163,184,.03)':'rgba(20,37,31,.03)',
  'rgba(148,163,184,.07)':'rgba(20,37,31,.06)',
  'rgba(148,163,184,.35)':'rgba(91,108,101,.5)',   // 散点“未告警”
  'rgba(34,211,238,.35)':'rgba(11,107,92,.4)',     // tooltip 边框
  'rgba(34,211,238,.18)':'rgba(11,107,92,.14)',    // 箱线图填充
  'rgba(34,211,238,.12)':'rgba(11,107,92,.10)',    // 面积
  'rgba(34,211,238,.08)':'rgba(11,107,92,.08)',
  'rgba(34,211,238,.6)':'rgba(11,107,92,.35)',     // heatmap emphasis shadow
  'rgba(251,191,36,.12)':'rgba(178,122,38,.12)',
  'rgba(251,191,36,.85)':'rgba(178,122,38,.9)',
  'rgba(96,165,250,.16)':'rgba(47,93,138,.15)',
  'rgba(96,165,250,.72)':'rgba(47,93,138,.82)',
  'rgba(244,114,182,.12)':'rgba(161,78,107,.11)',
  'rgba(244,114,182,.85)':'rgba(161,78,107,.9)',
  'rgba(7,13,25,.72)':'rgba(255,253,248,.95)',     // 桑基图节点标签底
  'rgba(255,255,255,.18)':'rgba(20,37,31,.16)',    // 桑基图节点描边
  'rgba(255,255,255,.25)':'rgba(20,37,31,.18)',    // 行业气泡描边
  'rgba(0,0,0,.45)':'rgba(20,37,31,.12)',          // tooltip 阴影
  'rgba(10,20,36,.96)':'rgba(255,253,248,.98)',    // tooltip 背景（原映射保留）
}

const esc=s=>s.replace(/[.*+?^${}()|[\]\\]/g,'\\$&')
const colorRe=new RegExp(Object.keys(LIGHT).sort((a,b)=>b.length-a.length).map(esc).join('|'),'gi')
const localize=s=>{
  let out=s
    // 热力图 inRange：旧深色→霓虹渐变，改成浅底顺序色带（越深/越暖越大，深色标签始终可读）
    .replace(/inRange:\{color:\[[^\]]*\]\}/g,m=>{
      const ramp=(m.match(/#/g)||[]).length>=7?RAMP7:RAMP6
      return 'inRange:{color:['+ramp.map(c=>"'"+c+"'").join(',')+']}'
    })
    // 年度来源 Sunburst 调色板 → 浅色系（与深色标签配套）
    .replace("color:['#22d3ee','#fbbf24','#34d399','#a78bfa','#60a5fa','#f472b6','#0ea5e9','#f59e0b']",
             'color:['+SUN.map(c=>"'"+c+"'").join(',')+']')
    // 等预算 Top-20 对照：扩大右侧留白并把「随机 1%」基线标签放到线尾外侧，避免被图表右缘裁切
    .replace("chart('eqChart', {\n  grid:{left:50,right:20,top:30,bottom:26},", "chart('eqChart', {\n  grid:{left:50,right:66,top:30,bottom:26},")
    .replace("data:[{yAxis:1, label:{formatter:'随机 1%', color:'#fb7185'}}]", "data:[{yAxis:1, label:{formatter:'随机 1%', color:'#fb7185', position:'end', distance:[5,0]}}]")
    // 旧热力/桑基是“越亮越大”，浅色映射后改为“越深越大”
    .replaceAll('颜色越亮','颜色越深')
    // 旧 Sunburst 外环深色标签（#0b1324）在浅色调色板上保持深字
    .replaceAll("label:{color:'#0b1324'","label:{color:'#14283C'")
    // ECharts 在 SPA 里挂到 Reports 根节点，而不是整页 document
    .replaceAll('document.getElementById(', 'find(').replaceAll('document.querySelector(', 'root.querySelector(').replaceAll('window.DASH','snapshot')
    // 旧 chart() 自己 window.addEventListener('resize') 会泄漏；改为把实例交给 Vue 统一 resize/dispose
    .replace(/window.addEventListener\('resize'.*?\n/,'charts.push(c);\n')
  out=out.replace(colorRe,m=>LIGHT[m.toLowerCase()]??m)
  // A 方法琥珀 #B27A26 用于填充/线/点；作为文字（label 等）时改更深一档 #8A5A14（白底 5.91:1）
  out=out.replace(/\b(label|axisLabel|nameTextStyle|textStyle|detail|title|axisName):\{([^{}]*?)\bcolor:'#B27A26'/g,"$1:{$2color:'#8A5A14'")
  return out
}

const html={},renders=[]
for(const key of ['anomaly','performance','hive','quality','index']){
 const text=read(key+'.html')
 html[key]=localize(text.split('<main>')[1].split('</main>')[0])
 const script=text.split('<script>')[1].split('</script>')[0].replace(/renderNav.*renderChips\(\);/,'')
 renders.push(key+'(){'+localize(script)+'\n}')
}
const generated=`
import * as echarts from 'echarts'
const snapshot=${read('data/data.js').split('window.DASH = ')[1]}
export const markup=${JSON.stringify(html)}
export function draw(root,key,charts){
 const find=id=>root.querySelector('#'+id)
 ${localize(helpers)}
 const reports={${renders.join(',\n')}}
 reports[key]()
}`

/* ----------------------------- 生成后自检 ----------------------------- */
const FORBIDDEN=['#cbd7e8','#f1f7ff','#93a7c2','#64748b','#e8eef9','#e6edf7','#eef6ff','#9fb3cd','#8fa3bd',
  '#13253d','#1e3a5f','#155e75','#0e7490','#0b1324','#111c31','#22d3ee','#fbbf24','#60a5fa','#34d399','#a78bfa',
  '#0ea5e9','#3b82f6','#38bdf8','#7dd3fc','#f59e0b','#2f6fb7','#6366f1','#123a55','#0891b2',
  'rgba(148,163,184','rgba(34,211,238','rgba(251,191,36','rgba(96,165,250','rgba(244,114,182','rgba(7,13,25','rgba(0,0,0','rgba(255,255,255,.18','rgba(255,255,255,.25)']
const low=generated.toLowerCase()
const residual=FORBIDDEN.filter(c=>low.includes(c))
if(residual.length) throw new Error('reports.mjs: 仍残留旧深色主题颜色: '+residual.join(', '))

const srgb=c=>{c/=255; return c<=0.03928?c/12.92:Math.pow((c+0.055)/1.055,2.4)}
const luminance=h=>{const n=parseInt(h.slice(1),16); return .2126*srgb(n>>16&255)+.7152*srgb(n>>8&255)+.0722*srgb(n&255)}
const contrast=h=>{const a=luminance(h),b=1; return (Math.max(a,b)+.05)/(Math.min(a,b)+.05)}
const labelRe=/\b(label|axisLabel|nameTextStyle|textStyle|detail|title|axisName):\{[^{}]*?\bcolor:'(#[0-9a-fA-F]{6})'/g
let m,checked=0,min=99,minColor='',fails=[]
while((m=labelRe.exec(generated))){
  checked++; const c=m[2].toUpperCase(), r=contrast(c)
  if(r<min){min=r;minColor=c+' ('+m[1]+')'}
  if(r<4.5) fails.push(m[1]+':'+c+'='+r.toFixed(2))
}
if(fails.length) throw new Error('reports.mjs: 文本颜色白底对比度不足 4.5:1 -> '+Array.from(new Set(fails)).join('; '))
if(checked<40) throw new Error('reports.mjs: 文本颜色自检数量异常 '+checked)

writeFileSync(new URL('./reports.generated.js',import.meta.url),generated)
console.log('reports.generated.js written',generated.length,'chars; label colors checked',checked,'min contrast',min.toFixed(2),minColor,'; residual dark colors: 0')

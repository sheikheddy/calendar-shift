from pathlib import Path
import ast, base64, json
import numpy as np
source = Path('switching-scenario-eight-context.py').read_text()
ns = {}
exec(source.split('def draw_panel(', 1)[0], ns)
plans = ast.literal_eval(next(x.split('=', 1)[1].strip() for x in source.splitlines() if x.startswith('plans = ')))
dates, hist_dates, future = ns['dates'], ns['hist_dates'], ns['future']
hist, ext = ns['hist'], ns['extensions']
windows = [('Early 06-09', 24, 36), ('Afternoon 13-17', 52, 68), ('Evening 18-22', 72, 88)]
easier = ['Flexible timing may fit better than an imagined 08:30 grantmaker-job start in early March, if available.', 'A negotiable startup handoff may fit better than imagined 16-18 duties around August and September.', 'Asynchronous research may fit better than imagined fixed 14-18 calls.', 'Flexible fellowship hours may fit better than the imagined 13-17 commitment in late spring or early summer, if available.', 'A flexible family breakfast may fit better than the assumed 06-08 breakfast.', 'Flexible coworking hours may fit better than imagined 08-10 desk time in late year; relocation itself is not assessed.', 'A flexible fitness session may fit better than noon in late August.', 'Later community or mentoring plans may fit better than fixed 07-09 plans in the late-year band.']
panels, summaries = [], []
for k in range(8):
    a = np.full((len(dates), 96), np.nan)
    a[dates.get_indexer(hist_dates)] = hist
    a[dates.get_indexer(future)] = ext[k]
    q = np.where(np.isfinite(a), np.clip(np.rint(a * 100), 0, 100), 255).astype(np.uint8)
    panels.append(base64.b64encode(q.tobytes()).decode('ascii'))
    stats = []
    for _, lo, hi in windows:
        v = ext[k][:, lo:hi]
        monthly = [float(np.mean(v[future.month == m])) for m in range(1, 13)]
        stats.append([float(np.mean(v)), min(monthly), max(monthly)])
    summaries.append(stats)
payload = {'dates': [d.strftime('%Y-%m-%d') for d in dates], 'panels': panels, 'summaries': summaries, 'plans': [(p.replace('\n', ' / '), d) for p, d, _ in plans], 'easier': easier}
img = base64.b64encode(Path('sleep-scenarios-eight-context-2027.png').read_bytes()).decode('ascii')
data = json.dumps(payload, separators=(',', ':')).replace('</', '<\\/')
html = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Hoverable sleep scenarios</title><style>
body{margin:0;background:#f5f6f8;color:#20232d;font:15px/1.5 -apple-system,BlinkMacSystemFont,sans-serif}
main{max-width:1450px;margin:auto;padding:20px}h1{font-size:24px;margin:0 0 4px}h2{font-size:18px;margin:28px 0 8px}.note{color:#4a5261;max-width:1100px}
#figure{position:relative;width:100%;margin:18px auto 0}#figure img{display:block;width:100%;height:auto}.zone{position:absolute;cursor:crosshair;outline:none}.zone:focus{outline:3px solid #7b4dc1;outline-offset:2px}
#tip{display:none;position:fixed;z-index:5;width:min(330px,80vw);background:#20232d;color:white;padding:12px 14px;border-radius:9px;box-shadow:0 5px 24px #0005;pointer-events:none;font-size:13px;line-height:1.4}#tip strong{display:block;color:#e5d5ff}#tip p{margin:7px 0 0}
.weights{display:flex;gap:15px;flex-wrap:wrap;margin:14px 0}label{background:white;border:1px solid #ccd1da;border-radius:8px;padding:8px 10px}select{margin-left:8px;padding:3px}
table{border-collapse:collapse;background:white;width:100%;font-size:14px}th,td{border-bottom:1px solid #d9dde4;text-align:left;padding:9px}th{background:#e9ebf0}td.num{font-variant-numeric:tabular-nums}#best{font-weight:600;color:#56348c}small{color:#586171}
</style></head><body><main><h1>Eight hypothetical sleep scenarios</h1>
<p class="note">Hover a heatmap for its date, 15-minute bin and smoothed score, plus the conditional schedule comparison. Tab to a panel for its description. Historical bands are smoothed; 2027 bands are synthetic draws, not forecasts or effects of the plans.</p>
<div id="figure"><img alt="Eight scenario heatmaps with the same observed history and hypothetical extensions" src="data:image/png;base64,__IMG__"></div>
<div id="tip" role="status"><strong id="tipTitle"></strong><p id="tipPoint"></p><p id="tipPlan"></p><p id="tipFit"></p><p>No goal achievement is established by the band alone.</p></div>
<h2>Ramadan context</h2>
<p>Approximate calendar windows: March 11-April 9, 2024; March 1-29, 2025; February 18-March 19, 2026; and February 8-March 9, 2027 (tentative, with dates varying by local practice). Ramadan 2024 is marked in gray because it predates the recorded data. The 14-day-smoothed 04-06 score during Ramadan was similar to the preceding 28 days in 2025; in 2026 it was higher than the preceding 30 days and similar to the following 30 days. Missing records, smoothing across boundaries, and other changes limit this comparison; it does not identify a Ramadan effect. The imagined early-March 8:30 job start falls within the tentative 2027 window; suhoor and iftar may add constraints, but exact practices vary. The synthetic paths and schedule scores are not conditioned on Ramadan. <a href="https://www.timeanddate.com/holidays/canada/ramadan-begins">Calendar source</a>.</p>
<h2>Illustrative schedule-fit comparison</h2>
<p class="note">Choose priorities for example fixed availability windows. Lower simulated score means less overlap with that assumed window, all else equal. Equal weights are only a starting example, not your stated priorities. This is not a count of goals achieved, a success probability, or an overall judgment of work, relocation, family, fitness or community. Monthly ranges show that the annual average can hide conflict.</p>
<div class="weights"><label>Early 06-09 <select class="weight"><option>0</option><option selected>1</option><option>2</option><option>3</option></select></label><label>Afternoon 13-17 <select class="weight"><option>0</option><option selected>1</option><option>2</option><option>3</option></select></label><label>Evening 18-22 <select class="weight"><option>0</option><option selected>1</option><option>2</option><option>3</option></select></label></div>
<p id="best"></p><table><thead><tr><th>Scenario</th><th>Early mean (monthly range)</th><th>Afternoon mean (monthly range)</th><th>Evening mean (monthly range)</th><th>Weighted mean</th></tr></thead><tbody id="rows"></tbody></table>
<p><small>Weights: 0 excludes a window; 3 gives it more importance. Scores average 14-day-smoothed synthetic 2027 scores, not exact sleep intervals. The scenario narratives and HR bits were selected post hoc and were not model inputs.</small></p>
</main><script>
const D=__DATA__; const N=D.dates.length; const arrays=D.panels.map(s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0))); const fig=document.getElementById('figure'),tip=document.getElementById('tip');
const title=document.getElementById('tipTitle'),point=document.getElementById('tipPoint'),plan=document.getElementById('tipPlan'),fit=document.getElementById('tipFit');
function show(k,e,focus=false){
  title.textContent='Scenario '+(k+1)+' — '+D.plans[k][0]; plan.textContent=D.plans[k][1]; fit.textContent='Conditional fit: '+D.easier[k];
  if(focus){point.textContent='Move over the heatmap to inspect a date and time bin.'}
  else{
    const r=e.currentTarget.getBoundingClientRect(),x=Math.max(0,Math.min(.999999,(e.clientX-r.left)/r.width)),y=Math.max(0,Math.min(.999999,(r.bottom-e.clientY)/r.height));
    const di=Math.floor(x*N),bin=Math.floor(y*96),v=arrays[k][di*96+bin],h=Math.floor(bin/4),m=(bin%4)*15,t=String(h).padStart(2,'0')+':'+String(m).padStart(2,'0');
    point.textContent=D.dates[di]+' · '+t+'–'+String(Math.floor((bin+1)/4)).padStart(2,'0')+':'+String(((bin+1)%4)*15).padStart(2,'0')+' · '+(D.dates[di]>='2027-01-01'?'simulated':'historical')+' score: '+(v===255?'no score':(v/100).toFixed(2));
  }
  tip.style.display='block'; const X=focus?e.currentTarget.getBoundingClientRect().left:e.clientX+14,Y=focus?e.currentTarget.getBoundingClientRect().bottom:e.clientY+14;
  tip.style.left=Math.max(4,Math.min(X,innerWidth-tip.offsetWidth-8))+'px'; tip.style.top=Math.max(4,Math.min(Y,innerHeight-tip.offsetHeight-8))+'px';
}
for(let k=0;k<8;k++){
  let row=Math.floor(k/2),col=k%2,z=document.createElement('div'); z.className='zone'; z.tabIndex=0; z.setAttribute('aria-label','Scenario '+(k+1)+' '+D.plans[k][0]);
  z.style.left=(5.5+46*col)+'%'; z.style.top=(100*(1-(.755-.177*row)-.118))+'%'; z.style.width='27.5%'; z.style.height='11.8%';
  z.addEventListener('pointermove',e=>show(k,e)); z.addEventListener('pointerleave',()=>tip.style.display='none'); z.addEventListener('focus',e=>show(k,e,true)); z.addEventListener('blur',()=>tip.style.display='none'); fig.appendChild(z);
}
function fmt(s){return s[0].toFixed(2)+' ('+s[1].toFixed(2)+'–'+s[2].toFixed(2)+')'}
function render(){
  const w=[...document.querySelectorAll('.weight')].map(e=>+e.value),sum=w.reduce((a,b)=>a+b,0),all=D.summaries.map((s,k)=>({k,score:sum?s.reduce((a,v,i)=>a+v[0]*w[i],0)/sum:null}));
  all.sort((a,b)=>sum?a.score-b.score:a.k-b.k);
  document.getElementById('best').textContent=sum?'Lowest weighted illustrative overlap: Scenario '+(all[0].k+1)+'. This does not establish goal achievement.':'Choose at least one nonzero weight to compare.';
  document.getElementById('rows').innerHTML=all.map(o=>'<tr><td>Scenario '+(o.k+1)+' — '+D.plans[o.k][0]+'</td>'+D.summaries[o.k].map(s=>'<td class="num">'+fmt(s)+'</td>').join('')+'<td class="num">'+(sum?o.score.toFixed(2):'—')+'</td></tr>').join('');
}
document.querySelectorAll('.weight').forEach(e=>e.addEventListener('change',render)); render();
</script></body></html>'''
Path('sleep-scenarios-eight-hoverable.html').write_text(html.replace('__IMG__', img).replace('__DATA__', data))
print('Wrote hoverable HTML:', len(dates), 'days,', len(panels), 'panels')

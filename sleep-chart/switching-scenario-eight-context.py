import csv
from bisect import bisect_left
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit, logit
import matplotlib.pyplot as plt
import matplotlib.patheffects as pe
import textwrap

B = np.load("sleep-h200-bundle-20261225.npz")
origins = [int(x) for x in B["origins"]]
base = np.datetime64(B["future_dates"][0], "D") - np.timedelta64(int(B["final_id"]) + 1, "D")
base_date = date.fromisoformat(str(base))
H = (np.arange(96) + 0.5) / 4
M = 192
rows = list(csv.DictReader((Path.home() / "Downloads/Sleep Analysis.csv").open()))
def dt(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")
beds = sorted((dt(r["Start"]), dt(r["End"])) for r in rows if r["Sources"] == "Oura" and r["Value"] == "In Bed")
stages = sorted((dt(r["Start"]), dt(r["End"])) for r in rows if r["Sources"] == "Oura" and r["Value"] in ("Core", "Deep", "REM", "Asleep"))
starts = [s for s, _ in stages]
episodes = defaultdict(list)
for start, end in beds:
    lo, hi = bisect_left(starts, start), bisect_left(starts, end)
    asleep = [(s, e) for s, e in stages[lo:hi] if e <= end]
    if not asleep:
        continue
    onset = asleep[0][0]
    dur = (end - onset).total_seconds() / 3600
    if not 0 < dur < 24:
        continue
    clock = onset.hour + onset.minute / 60 + onset.second / 3600
    day = (onset.date() - base_date).days
    offsets = [((s-onset).total_seconds()/3600, (e-onset).total_seconds()/3600) for s, e in asleep]
    template_t = (np.arange(M) + 0.5) * dur / M
    label_t = (H - clock) % 24
    template = np.zeros(M, dtype=bool)
    label = np.zeros(len(H), dtype=bool)
    for lo2, hi2 in offsets:
        template |= (template_t >= lo2) & (template_t < hi2)
        label |= (label_t >= lo2) & (label_t < hi2)
    key = (day, round(clock*3600), round(dur*3600))
    episodes[day].append((clock, dur, template, label, key))

import pandas as pd
import matplotlib.dates as mdates
from matplotlib.colors import ListedColormap
from datetime import timedelta
cutoff = date(2026,12,24)
records = [(day,e[3]) for day,vals in episodes.items() for e in vals if base_date + timedelta(days=int(day)) <= cutoff]
obs_days = np.array([r[0] for r in records])
obs = np.stack([r[1] for r in records]).astype(float)
hist_dates = pd.date_range(max(base_date + timedelta(days=int(obs_days.min())), date(2024,5,1)), cutoff, freq='D')
hist_idx = np.array([(d.date()-base_date).days for d in hist_dates])
diff = hist_idx[:,None]-obs_days[None,:]
nearby = np.abs(diff)<=42
w = np.exp(-.5*(diff/14.)**2)*nearby
hist = (w @ obs)/np.maximum(w.sum(axis=1,keepdims=True),1e-12)
hist[nearby.sum(axis=1)<5] = np.nan
z = np.load('h200-results/switching-state-eight.npz')
future = pd.date_range('2027-01-01','2027-12-31',freq='D')
assert np.array_equal(z['dates'].astype('datetime64[D]'), future.values.astype('datetime64[D]'))
dates = pd.date_range(pd.Timestamp("2024-03-01"), '2027-12-31', freq='D')
image = np.full((len(dates),96), np.nan)
image[dates.get_indexer(hist_dates)] = hist
image[dates.get_indexer(future)] = z['switch']
paths = z['paths']
assert image.shape[1] == 96 and paths.shape == (365,8,5) and np.isfinite(z['switch']).all()
from scipy.ndimage import gaussian_filter1d
from matplotlib.backends.backend_pdf import PdfPages
template = z['template']
assert template.shape == (192,)
extensions = []
for k in range(8):
    po = paths[:,k,3]
    do = paths[:,k,4]
    delta = (H[None,:]-po[:,None])%24
    bins = np.minimum((delta/do[:,None]*len(template)).astype(int),len(template)-1)
    raw = template[bins]*(delta<do[:,None])
    ext = gaussian_filter1d(raw,14,axis=0,mode='nearest',truncate=3)
    assert ext.shape==(365,96) and np.isfinite(ext).all()
    extensions.append(ext)
extensions = np.stack(extensions)
cmap = plt.get_cmap('viridis_r').copy()
cmap.set_bad('#e7e9ed')
extent = [mdates.date2num(dates[0]),mdates.date2num(dates[-1]+pd.Timedelta(days=1)),0,24]
boundary = pd.Timestamp('2027-01-01')
examples = ('temporary schedule change', 'later work shifts', 'ending overnight shifts', 'starting night shifts', 'variable evening plans', 'changing routine')
def draw_panel(ax,k,compact=False):
    a = np.full((len(dates),96),np.nan)
    a[dates.get_indexer(hist_dates)] = hist
    a[dates.get_indexer(future)] = extensions[k]
    im = ax.imshow(a.T,origin='lower',aspect='auto',interpolation='nearest',cmap=cmap,vmin=0,vmax=1,extent=extent)
    for start, end in [("2024-03-11", "2024-04-10"), ("2025-03-01", "2025-03-30"), ("2026-02-18", "2026-03-20"), ("2027-02-08", "2027-03-10")]:
        span = ax.axvspan(pd.Timestamp(start), pd.Timestamp(end), facecolor="none", edgecolor="#9138aa", linewidth=1.4, zorder=4)
        span.set_path_effects([pe.Stroke(linewidth=2.6, foreground="white"), pe.Normal()])
    ax.axvline(boundary,color='white',lw=1.5,ls='--')
    ax.xaxis_date()
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=6 if compact else 3))
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y-%m'))
    ax.set_yticks([0,12,24] if compact else [0,6,12,18,24])
    ax.tick_params(labelsize=8 if compact else 10,length=2)
    if compact:
        ax.set_title('Scenario '+str(k+1)+'  |  2027 simulated',loc='left',fontsize=11,fontweight='bold')
    else:
        ax.set_title('Smoothed history',loc='left',fontsize=12,fontweight='bold')
        ax.text(.735,1.02,'2027 scenario '+str(k+1)+' (simulated)',transform=ax.transAxes,fontsize=12,fontweight='bold')
    return im
plt.rcParams.update({'axes.spines.top':False,'axes.spines.right':False})
import matplotlib.patheffects as pe
import textwrap
plans = [('Grantmaker job\nHR 31', 'If a grantmaker job substantially changed work hours, an imagined 8:30 am start could clash with the early-March band. HR 31 does not set the hours.', (0.77, 0.35)), ('Startup work\nHR 31', 'If startup work substantially changed your hours, an imagined 4 to 6 pm handoff could clash around August and September; overlap varies later. HR 31 does not set the hours.', (0.9, 0.72)), ('Visiting researcher\nHR 31', 'If a visiting researcher role substantially changed work conditions, imagined 2 to 6 pm calls could clash with the band. Asynchronous work might fit better; HR 31 gives no times.', (0.82, 0.78)), ('Fellowship\nHR 31', 'If a fellowship substantially changed work hours, an imagined 1 to 5 pm commitment could clash in late spring or early summer. HR 31 does not set the hours.', (0.86, 0.625)), ('Family time\nHR 39, 41', 'If a holiday brings a major change in family gatherings, an imagined 6 to 8 am breakfast could clash with the late-year band. HR 39 and 41 give no times.', (0.95, 0.23)), ('Downtown coworking\nHR 32', 'If you move downtown and use a coworking space, imagined 8 to 10 am desk time could clash with the late-year band. HR 32 assumes a change of residence, not times.', (0.94, 0.25)), ('Fitness time\nHR 34', 'If recreation changes substantially and includes noon fitness, it could clash with the band in late August. HR 34 gives no times.', (0.9, 0.5)), ('Community time\nHR 34, 36', 'If recreation and social activities change substantially and include 7 to 9 am community or mentorship plans, they could clash with the late-year band. HR 34 and 36 give no times.', (0.94, 0.25))]

fig = plt.figure(figsize=(20,16.5), facecolor='white')
fig.text(.055,.970,'Eight hypothetical extensions of the sleep history',fontsize=20,fontweight='bold',color='#20323d')
fig.text(.055,.952,'Shared recorded sleep history, followed by eight simulated 2027 extensions.',fontsize=12,color='#394a59')
fig.text(.055,.920,'Holmes-Rahe (HR) items were chosen afterwards to illustrate the stories, not as inferred causes or forecasts. A year without an HR event is also possible.',fontsize=11,color='#394a59')
fig.text(.055,.938,'The dashed line marks the start of simulated 2027. Opportunities and times are hypothetical, not confirmed offers or schedules; the patterns are not modeled effects of the stories.',fontsize=12,color='#394a59')
accent = '#71409a'
fig.text(.055,.902,"Purple outlines: approximate Ramadan windows 2024-27 (2027 tentative Feb 8-Mar 9). Gray: no data for Ramadan 2024. Suhoor/iftar timing varies; effects are not modeled.",fontsize=11,color="#713a89")
for k, (plan, detail, target) in enumerate(plans):
    row, col = divmod(k, 2)
    x, y = .055 + col*.460, .755 - row*.177
    ax = fig.add_axes([x,y,.275,.118])
    im = draw_panel(ax,k,compact=True)
    ax.set_title('Scenario '+str(k+1)+'  |  '+plan.split('\n')[0],loc='left',fontsize=13,fontweight='bold',color='#20323d')
    if col == 0: ax.set_ylabel('Hour',fontsize=10)
    label_x = x + .304
    fig.text(label_x,y+.114,plan.split('\n')[-1],fontsize=13,fontweight='bold',color=accent,va='top',linespacing=1.15)
    detail = '\n'.join(textwrap.wrap(detail.replace('\n',' '), width=27))
    fig.text(label_x,y+.079,detail,fontsize=11.2,color='#394a59',va='top',linespacing=1.32)
    ax.plot(*target,transform=ax.transAxes,marker='o',markersize=5,markerfacecolor='white',markeredgecolor=accent,markeredgewidth=1.0,zorder=6)
    link = ax.annotate('',xy=target,xycoords='axes fraction',xytext=(label_x-.006,y+.057),textcoords=fig.transFigure,arrowprops=dict(arrowstyle='->',color=accent,lw=1.7,mutation_scale=14,connectionstyle='arc3,rad=.10',shrinkA=0,shrinkB=3),annotation_clip=False)
    link.arrow_patch.set_path_effects([pe.Stroke(linewidth=3.5,foreground='white'),pe.Normal()])
cax = fig.add_axes([.971,.224,.010,.649])
fig.colorbar(im,cax=cax,label='Observed fraction / simulated score')
fig.text(.055,.175,'Arrows indicate approximate features; bands are 14-day-smoothed scores, not exact sleep intervals. 0 and 24 meet at midnight.',fontsize=11,color='#394a59')
fig.text(.055,.158,'HR bits: 1 assumed, others 0 by design; HR38 describes more or less sleep, not just timing. Hypothetical duty overlaps are tension, not probabilities; plans and bits were not model inputs.',fontsize=11,color='#8c3927')
fig.text(.055,.141,'Travel and time-zone response were not simulated; a move requires a destination, date and clock conversion.',fontsize=11,color='#394a59')
fig.text(.055,.124,'These are synthetic draws, not observed future stages or scenario probabilities; year-ahead skill is unvalidated.',fontsize=11,color='#394a59')
fig.text(.055,.107,'Velocity-switching prototype has no separate instantaneous jump component; it underperformed the static baseline on four overlapping 90-day holdouts.',fontsize=11,color='#8c3927')
fig.text(.055,.090,'HR event key and full 43-bit vectors: holmes-rahe-event-vectors-context.csv | Source: stress.org/self-assessments/holmes-rahe-life-stress-inventory/',fontsize=11,color='#394a59')
fig.savefig('sleep-scenarios-eight-context-2027.png',dpi=160,facecolor='white')
fig.savefig('sleep-scenarios-eight-context-2027.svg',facecolor='white')
print('saved direct callouts')

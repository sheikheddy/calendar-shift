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
plans = [('Grantmaker job', '', (0.77, 0.35)), ('MTS job', '', (0.9, 0.72)), ('AI lab contract', '', (0.82, 0.78)), ('Fellowship in London', '', (0.86, 0.625)), ('Independent research', '', (0.95, 0.23)), ('Visiting affiliation', '', (0.94, 0.25)), ('Startup accelerator', '', (0.9, 0.5)), ('Fellowship in Berkeley', '', (0.94, 0.25))]

fig = plt.figure(figsize=(20,16.5), facecolor='white')
fig.text(.055,.970,'Eight hypothetical sleep scenarios',fontsize=20,fontweight='bold',color='#20323d')
fig.text(.055,.952,'Shared recorded sleep history, followed by eight simulated 2027 extensions.',fontsize=12,color='#394a59')
fig.text(.055,.920,'Annotations show 2027 mean simulated scores for three time windows, not probabilities or effects of plans.',fontsize=11,color='#394a59')
fig.text(.055,.938,'The dashed line marks the start of simulated 2027. Opportunities and times are hypothetical, not confirmed offers or schedules; the patterns are not modeled effects of the stories.',fontsize=12,color='#394a59')
accent = '#71409a'
fig.text(.055,.902,'Gray: no recorded data before observed coverage.',fontsize=11,color='#555555')
for k, (plan, detail, target) in enumerate(plans):
    row, col = divmod(k, 2)
    x, y = .055 + col*.460, .755 - row*.177
    ax = fig.add_axes([x,y,.275,.118])
    im = draw_panel(ax,k,compact=True)
    ax.set_title('Scenario '+str(k+1)+'  |  '+plan.split('\n')[0],loc='left',fontsize=13,fontweight='bold',color='#20323d')
    if col == 0: ax.set_ylabel('Hour',fontsize=10)
    label_x = x + .304
    fig.text(label_x,y+.114,'2027 mean score',fontsize=13,fontweight='bold',color=accent,va='top')
    m = [float(np.mean(extensions[k,:,lo:hi])) for lo,hi in [(24,36),(52,68),(72,88)]]
    detail = f'06-09: {m[0]:.2f}\n13-17: {m[1]:.2f}\n18-22: {m[2]:.2f}'
    fig.text(label_x,y+.079,detail,fontsize=11.2,color='#394a59',va='top',linespacing=1.32)



cax = fig.add_axes([.971,.224,.010,.649])
fig.colorbar(im,cax=cax,label='Observed fraction / simulated score')
fig.text(.055,.175,'Window means average all 15-minute scores in each window across the 2027 draw. Bands are 14-day-smoothed, not exact sleep intervals.',fontsize=11,color='#394a59')
fig.text(.055,.158,'Scores are descriptive, not probabilities; plans and hypothetical hours were not model inputs.',fontsize=11,color='#8c3927')
fig.text(.055,.141,'Travel and time-zone response were not simulated; a move requires a destination, date and clock conversion.',fontsize=11,color='#394a59')
fig.text(.055,.124,'These are synthetic draws, not observed future stages or scenario probabilities; year-ahead skill is unvalidated.',fontsize=11,color='#394a59')
fig.text(.055,.107,'Velocity-switching prototype has no separate instantaneous jump component; it underperformed the static baseline on four overlapping 90-day holdouts.',fontsize=11,color='#8c3927')
fig.text(.055,.090,'Early = 06-09; afternoon = 13-17; evening = 18-22. Higher scores reflect more simulated sleep-band intensity.',fontsize=11,color='#394a59')
fig.savefig('sleep-scenarios-eight-context-2027.png',dpi=160,facecolor='white')
fig.savefig('sleep-scenarios-eight-context-2027.svg',facecolor='white')
print('saved direct callouts')

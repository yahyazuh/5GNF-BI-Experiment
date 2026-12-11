"""Deterministic leave-one-out sensitivity of the Step 73 workload model.
Run from the experiment root; no database or new timings are required.
Ranges are not confidence intervals. One observation is omitted independently
from each runtime group. No independence or sampling model is assumed.
"""
import math
from pathlib import Path
import numpy as np
import pandas as pd

q = pd.read_csv('results/tpch_scalability_raw.csv')
q = q[q.ScaleFactor == 0.1]
m = pd.read_csv('results/tpch_maintenance_raw.csv')
assert q.groupby('System').size().eq(10).all()
assert m.groupby(['Operation','System']).size().eq(21).all()
assert set(q.System) == set(m.System) == {'A','B','C'}
assert q.CorrectKPIs.eq(700).all() and m.KPIValidation.eq(True).all()

def group(df, s):
    return df.loc[df.System == s, 'Time_ms'].to_numpy(dtype=float)

def loo(x):
    return (x.sum() - x) / (len(x) - 1)

def diff(df, s, b):
    a, z = group(df,s), group(df,b)
    u, v = loo(a), loo(z)
    return a.mean()-z.mean(), u.min()-v.max(), u.max()-v.min()

rows = []
for s,b in [('B','A'),('C','A'),('B','C')]:
    d, dl, dh = diff(q,s,b)
    r, rl, rh = diff(m[m.Operation=='Rename'],b,s)
    c, cl, ch = diff(m[m.Operation=='Correction'],s,b)
    for C in [0,100,1000]:
        Q=1000
        row=dict(Comparison=f'{s} vs {b}',Queries=Q,Corrections=C,
                 QueryPenalty_ms=d,QueryPenalty_LOO_Min_ms=dl,QueryPenalty_LOO_Max_ms=dh,
                 RenameSaving_ms=r,RenameSaving_LOO_Min_ms=rl,RenameSaving_LOO_Max_ms=rh,
                 CorrectionPenalty_ms=c,CorrectionPenalty_LOO_Min_ms=cl,CorrectionPenalty_LOO_Max_ms=ch)
        # Independent extrema over the leave-one-out runtime groups.
        # Valid for a strictly positive rename saving; clipping at zero
        # handles workloads already cheaper without renaming.
        if r>0 and rl>0:
            row.update(RequiredRenames=max(0,math.ceil((Q*d+C*c)/r)),
                       LOO_Min=max(0,math.ceil((Q*dl+C*cl)/rh)),
                       LOO_Max=max(0,math.ceil((Q*dh+C*ch)/rl)))
        else:
            row.update(RequiredRenames='No rename-driven break-even',LOO_Min='NA',LOO_Max='NA')
        rows.append(row)
result=pd.DataFrame(rows)
result.to_csv('results/tpch_break_even_sensitivity.csv',index=False)
print(result[['Comparison','Queries','Corrections','RequiredRenames','LOO_Min','LOO_Max']].to_string(index=False))
print('\nSF 0.1 query timing summary (ms):')
print(q.groupby('System').Time_ms.agg(['count','mean','std','min','max']).round(2).to_string())

"""Screen generated candidates using prior days only. Never alter the live model."""
import json,math,sqlite3,itertools
from collections import defaultdict
from datetime import date
from statistics import mean
import venues,players
LABELS=['Rest days','Games in 7 days','Games in 14 days','Travel miles','Last 5 scoring margin','Last 5 win rate','Season scoring margin','Season win rate']
def sample(db,league):
    # Predeclare seasons. Never read the final test or current season.
    games=db.execute("""SELECT season,day,away,home,away_pts,home_pts,neutral FROM results
        WHERE league=? AND season BETWEEN 2021 AND 2024 ORDER BY season,day""",(league,))
    for year,seas in itertools.groupby(games,lambda r:r[0]):
        prior=defaultdict(list)
        for d,group in itertools.groupby(seas,lambda r:r[1]):
            batch=list(group)
            day=date.fromisoformat(d)
            for _,_,a,h,x,y,n in batch:
                if n or x==y or min(len(prior[h]),len(prior[a]))<3:continue
                def vec(t):
                    p=prior[t]
                    last=p[-5:]
                    return [min(14,(day-p[-1][0]).days)-1,
                            *[sum((day-r[0]).days<=w for r in p) for w in (7,14)],
                            venues.distance(league,p[-1][2],h) if p[-1][2] else 0,
                            *[m for part in (last,p) for m in (mean(r[1] for r in part),mean((r[1]>0)+.5*(r[1]==0) for r in part))]]
                if not prior[h][-1][2] or not prior[a][-1][2]:continue
                delta=[u-v for u,v in zip(vec(h),vec(a))]
                yield year,int(y>x),[delta[-1]]+delta[:-1]+[delta[i]*delta[j] for i,j in itertools.combinations(range(8),2)]
            for _,_,a,h,x,y,n in batch:
                for t,m in [(h,y-x),(a,x-y)]:prior[t].append((day,m,None if n else h))

def metrics(data,col):
    # Fixed L2-regularized logistic model. Newton updates for 2 or 3 coefficients.
    tr=[r for r in data if r[0]<2024]
    cols=[0] if col==0 else [0,col]
    mu=[mean(r[2][i] for r in tr) for i in cols]
    sd=[mean((r[2][i]-m)**2 for r in tr)**.5 or 1 for i,m in zip(cols,mu)]
    rows=[(s,y,[1.]+[max(-5,min(5,(f[i]-m)/z)) for i,m,z in zip(cols,mu,sd)]) for s,y,f in data]
    k=len(cols)+1
    w=[0.]*k
    def predict(x):
        return 1/(1+math.exp(-max(-25,min(25,sum(a*b for a,b in zip(w,x))))))
    for _ in range(7):
        A=[[0.]*(k+1) for i in range(k)]
        for s,y,x in rows:
            if s==2024:continue
            p=predict(x)
            for i in range(k):
                A[i][k]+=(y-p)*x[i]
                for j in range(k):A[i][j]+=p*(1-p)*x[i]*x[j]
        for i in range(1,k):A[i][i]+=5;A[i][k]-=5*w[i]
        for i in range(k):
            A[i]=[a/A[i][i] for a in A[i]]
            for j in range(k):
                if i!=j:A[j]=[b-A[j][i]*a for a,b in zip(A[i],A[j])]
        w=[v+a[-1] for v,a in zip(w,A)]
        if max(abs(a[-1]) for a in A)<1e-7:break
    pairs=[(y,predict(x)) for s,y,x in rows if s==2024]
    return dict(brier=round(mean((y-p)**2 for y,p in pairs),6),loss=round(mean(-math.log(p if y else 1-p) for y,p in pairs),6))

def run(db):
    names=[LABELS[-1]]+LABELS[:-1]+[a+' × '+b for a,b in itertools.combinations(LABELS,2)]
    report={}
    for l in ('NBA','NFL'):
        data=list(sample(db,l))
        base=metrics(data,0)
        trials=[dict(name=names[i],**metrics(data,i)) for i in range(1,len(names))]
        report[l]=dict(train=sum(s<2024 for s,*_ in data),validation=sum(s==2024 for s,*_ in data),baseline=base,
            candidates=sorted(trials,key=lambda r:r['brier']))
        print(l,base,report[l]['candidates'][:2],flush=True)
    temp=players.ROOT/'screen.tmp'
    temp.write_text(json.dumps(report,indent=2))
    temp.replace(players.ROOT/'screen.json')
if __name__=='__main__':
    players.bootstrap()
    run(sqlite3.connect(players.ROOT/'history.sqlite'))

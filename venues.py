"""Approximate home market centers for schedule-based travel estimates."""
import math
from zoneinfo import ZoneInfo

CITIES={}
for row in """ATL 33.75 -84.39 E
BOS 42.37 -71.06 E
BKN 40.68 -73.98 E
CHA 35.22 -80.84 E
CHI 41.88 -87.65 C
CLE 41.50 -81.69 E
DAL 32.79 -96.81 C
DEN 39.75 -105.01 M
DET 42.34 -83.05 E
GSW 37.77 -122.39 P
HOU 29.75 -95.36 C
IND 39.76 -86.16 E
LAC 33.94 -118.34 P
LAL 34.04 -118.27 P
MEM 35.14 -90.05 C
MIA 25.78 -80.19 E
MIL 43.05 -87.92 C
MIN 44.98 -93.27 C
NOP 29.95 -90.08 C
NYK 40.75 -73.99 E
OKC 35.46 -97.52 C
ORL 28.54 -81.38 E
PHI 39.90 -75.17 E
PHX 33.45 -112.07 A
POR 45.53 -122.67 P
SAC 38.58 -121.50 P
SAS 29.43 -98.44 C
TOR 43.64 -79.38 E
UTA 40.77 -111.90 M
WAS 38.90 -77.02 E
ARI 33.53 -112.26 A
BAL 39.28 -76.62 E
BUF 42.77 -78.79 E
CAR 35.23 -80.85 E
CIN 39.10 -84.52 E
GB 44.50 -88.06 C
JAX 30.32 -81.64 E
KC 39.05 -94.48 C
LAR 33.95 -118.34 P
LV 36.09 -115.18 P
NE 42.09 -71.26 E
NO 29.95 -90.08 C
NYG 40.81 -74.07 E
NYJ 40.81 -74.07 E
PIT 40.45 -80.02 E
SEA 47.60 -122.33 P
SF 37.40 -121.97 P
TB 27.98 -82.50 E
TEN 36.17 -86.77 C""".splitlines():
    code,lat,lon,tz=row.split()
    CITIES[code]=(float(lat),float(lon),ZoneInfo('America/'+dict(E='New_York',C='Chicago',P='Los_Angeles',M='Denver',A='Phoenix')[tz]))
def city(l,t):
    x,y,z=CITIES[t]
    if l=='NFL':
        x,y=dict(DAL=(32.75,-97.09),MIA=(25.96,-80.24),WAS=(38.91,-76.86),CHI=(41.86,-87.62),HOU=(29.68,-95.41)).get(t,(x,y))
    return x,y,z

def distance(l,a,b):
    x,y,_=city(l,a)
    u,v,_=city(l,b)
    x,y,u,v=map(math.radians,[x,y,u,v])
    return 7918*math.asin(math.sqrt(math.sin((x-u)/2)**2+math.cos(x)*math.cos(u)*math.sin((y-v)/2)**2))

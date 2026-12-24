import math,json,pickle
from shapely.geometry import Polygon,box,LineString,Point
from shapely.ops import unary_union
W,Lm,WP,N=1.134,2.382,730,18
TILT=10;G=.02
D2=(2*Lm+G)*math.cos(math.radians(TILT)); T9=9*(W+G)-G
GAP=1.5;TG=.5
plots={
'A':dict(name='RESERVED LAND SOUTH',cn='预留地（南）',poly=[(-80.3,-33.5),(-78.5,-94.1),(-75.4,-101.8),(-66.5,-105.8),(-13.3,-105.8),(-5.6,-101),(-6.8,-91),(-6.8,-64),(-5.5,-62),(-5.5,-33),(-7,-27),(-13.3,-24.3),(-71.3,-24.3),(-77.3,-26.6)]),
'B':dict(name='RESERVED LAND CENTRE',cn='预留地（中）',poly=[(-82.4,38),(-81.1,-7.5),(-78.8,-13.3),(-72.1,-16.3),(-13.3,-16.3),(-7.4,-14.1),(-5.5,-7.3),(-5.5,38.2),(-6.5,44.1),(-13.3,47.2),(-73.4,47.2),(-79.4,44.9)]),
'C':dict(name='RESERVED LAND NORTH',cn='预留地（北）',poly=[(-89.5,56.0),(-72.4,55.2),(-13.3,55.2),(-9.8,56.5),(-9.8,92.0)]),
}
hazard={ # 户外工艺/易燃设施 (假定 15 m)
'TANK FARM':box(16.2,14.5,64.4,44.5),'LOADING CANOPY':box(31.2,1.0,54.4,11.0),'WASTE GAS TREATMENT':box(9.5,8,29,14.5),
'ISO TANK LOADING':box(-0.5,-83.5,3.2,-70.5),'HAZARDOUS WASTE STORE':box(17.2,90.5,31.2,98.8),
'NATURAL GAS STATION':Polygon([(-85.2,-108.6),(-82.8,-105.4),(-78.0,-109.1),(-80.5,-112.2)]),
'EMERGENCY TANK':box(67,14.2,72,41.2),'WASTEWATER / ACCIDENT TANK':box(5.5,-59.8,8.5,-51.8)}
BUF=15
buf=unary_union([h.buffer(BUF) for h in hazard.values()])
tables=[] # zone,kind,x0,y0,x1,y1,nx,ny  (plan rect); grid of modules nx along x, ny along y
for z,p in plots.items():
    P=Polygon(p['poly']).buffer(-2.0,join_style=2).difference(buf.buffer(.05))
    best=[]
    P0=P
    ys=[q[1] for q in p['poly']]
    for m in ([min(ys)+5+3*i for i in range(int((max(ys)-min(ys)-10)/3))] if z in 'AB' else [None]):
        P=P0 if m is None else P0.difference(box(-100,m-1.5,0,m+1.5))
        for ox in [i*.4 for i in range(int((D2+GAP)/.4)+1)]:
            out=[];x=-92+ox
            while x<-5:
                g=P.intersection(box(x,-200,x+D2,200))
                # 该列可用 y 区间：四角同时在内
                segs=[]
                la=P.intersection(LineString([(x+.001,-200),(x+.001,200)]));lb=P.intersection(LineString([(x+D2-.001,-200),(x+D2-.001,200)]))
                iv=lambda l:[(q.bounds[1],q.bounds[3]) for q in getattr(l,'geoms',[l]) if not q.is_empty]
                for a0,a1 in iv(la):
                    for b0,b1 in iv(lb):
                        u,v=max(a0,b0),min(a1,b1)
                        n=int((v-u+TG)//(T9+TG))
                        if n>0:
                            if m is not None and u>m: st=u
                            elif m is not None: st=v-n*(T9+TG)+TG
                            else: st=u
                            for i in range(n):
                                bb=box(x,st+i*(T9+TG),x+D2,st+i*(T9+TG)+T9)
                                if P.buffer(.02).contains(bb): out.append((x,st+i*(T9+TG)))
                x+=D2+GAP
            if len(out)>len(best): best=out
    for x,y in best: tables.append((z,'G',x,y,x+D2,y+T9,2,9))
# 车棚
def cp(z,x,y,nx,ny,mx,my): tables.append((z,'C',x,y,x+nx*(mx+G)-G,y+ny*(my+G)-G,nx,ny))
for i in range(3): cp('D',19.3+i*9*(W+G),-120.2,9,2,W,Lm)
cp('D',-25.2,-118.3,9,2,W,Lm)
for i in range(2): cp('D',-9.2,66.0+i*9*(W+G),2,9,Lm,W)
for i in range(4): cp('E',82.45,-107.3+i*6*(Lm+G),3,6,W,Lm)
for i in range(3): cp('E',82.45,-43.0+i*6*(Lm+G),3,6,W,Lm)
keep=[t for t in tables if not box(*t[2:6]).intersects(buf)]
print('removed carport',len(tables)-len(keep)); tables=keep
# 路灯
routes={'R1 WEST RING':[(-72,-104.6+0),( -79.0,-100.5)], }
routes={
'R1':[(-12,55.9),(-72.4,55.9),(-80,54),(-86,48),(-90.5,41),(-91.1,36.7),(-87.2,-94),(-85.5,-101.5)],
'R2':[(-6.3,45),(-6.3,-106)],
'R3':[(-72,-15.6),(-14,-15.6)],
'R4':[(-68,-105.1),(-14,-105.1)],
'R5':[(86.25,82),(86.25,-121)],
'R6':[(3,89.9),(80,89.9)],
'R7':[(12,46.6),(68,46.6)],
'R8':[(12,-121.2),(62,-121.2)],
'R9':[(14,-23.2),(68,-23.2)]}
lights=[]
for r,p in routes.items():
    L=LineString(p);n=int(L.length//30);o=(L.length-30*n)/2
    if r=='R8': pass
    for i in range(n+1):
        q=L.interpolate(o+30*i); lights.append([r,q.x,q.y,'B' if buf.contains(q) else 'A'])
arr=unary_union([box(*t[2:6]) for t in tables])
for l in lights:
    d=arr.distance(Point(l[1],l[2]))
    if d<.25: print('CLASH',l,d)
for a in range(len(lights)):
    for b in range(a):
        d=math.dist(lights[a][1:3],lights[b][1:3])
        if d<20: print('close',lights[a],lights[b],round(d,1))
zones={}
for t in tables: zones.setdefault(t[0],0);zones[t[0]]+=1
S=sum(zones.values())
print(zones,S,'strings',S*18,'mods',S*18*WP/1000,'kWp', 'lights',len(lights),sum(l[3]=='B' for l in lights))
ws=box(9.5,-104,69.6,-25.5)
for z in zones: 
    a=unary_union([box(*t[2:6]) for t in tables if t[0]==z]); print(z,'to workshop',round(a.distance(ws),1),'to nearest hazard',min((round(a.distance(h),1),k) for k,h in hazard.items()))
for z in 'ABC': print(z,'area',round(Polygon(plots[z]['poly']).area), Polygon(plots[z]['poly']).is_valid)
site=Polygon([(87.2,-127.3),(-33.1,-127.3),(-55.2,-141.1),(-91.4,-114.1),(-96.6,58.5),(43.1,121.5),(50.8,121.1),(87.2,137.5)])
print('site',site.area, all(site.contains(box(*t[2:6])) for t in tables),all(site.contains(Point(l[1],l[2])) for l in lights))
pickle.dump(dict(tables=tables,lights=lights,zones=zones,plots=plots,hazard=hazard,buf=buf,routes=routes,site=site),open('lay.pkl','wb'))

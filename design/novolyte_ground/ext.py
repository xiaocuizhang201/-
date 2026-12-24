import json,math,pickle
d=json.load(open('db.json'))
br={b['name']:b for b in d['tables']['BLOCK_RECORD']['entries']}
off={l['name'] for l in d['tables']['LAYER']['entries'] if l.get('off') or l.get('frozen')}
polys=[];texts=[];ins=[]
import collections
miss=collections.Counter()
def T(m,p): a,b,c,d_,e,f=m; return (a*p[0]+c*p[1]+e, b*p[0]+d_*p[1]+f)
def mul(m,n): # m after n
    a,b,c,d_,e,f=m; A,B,C,D,E,F=n
    return (a*A+c*B,b*A+d_*B,a*C+c*D,b*C+d_*D,a*E+c*F+e,b*E+d_*F+f)
def arc(c,r,s,e,n=None):
    if e<=s: e+=2*math.pi
    n=max(3,int((e-s)/0.15)+1)
    return [(c[0]+r*math.cos(s+(e-s)*i/n),c[1]+r*math.sin(s+(e-s)*i/n)) for i in range(n+1)]
def bulge(vs,closed):
    out=[];n=len(vs)
    for i in range(n if closed else n-1):
        a,b=vs[i],vs[(i+1)%n];p=(a['x'],a['y']);q=(b['x'],b['y']);B=a.get('bulge') or 0
        out.append(p)
        if abs(B)>1e-6 and p!=q:
            th=4*math.atan(B);dx,dy=q[0]-p[0],q[1]-p[1];k=(1/B-B)/4*1.0
            cx=(p[0]+q[0])/2-dy*k;cy=(p[1]+q[1])/2+dx*k
            r=math.hypot(p[0]-cx,p[1]-cy);a0=math.atan2(p[1]-cy,p[0]-cx);N=max(2,int(abs(th)/0.15))
            out+=[(cx+r*math.cos(a0+th*j/N),cy+r*math.sin(a0+th*j/N)) for j in range(1,N)]
    if n: v=vs[0] if closed else vs[-1]; out.append((v['x'],v['y']))
    return out
def walk(name,m,depth,lay,root):
    for e in br[name]['entities']:
        t=e['type'];L=e['layer'] if e['layer']!='0' else lay
        if e['layer'] in off or e.get('isVisible') is False: continue
        P=None;cl=False
        g=lambda k:(e[k]['x'],e[k]['y'])
        try:
            if t=='LINE': P=[g('startPoint'),g('endPoint')]
            elif t=='ARC': P=arc(g('center'),e['radius'],e['startAngle'],e['endAngle'])
            elif t=='CIRCLE': P=arc(g('center'),e['radius'],0,2*math.pi);cl=True
            elif t in('LWPOLYLINE','POLYLINE2D'): 
                cl=bool(e.get('flag',0)&(512|1)); P=bulge(e['vertices'],cl)
                if len(P)>2 and math.dist(P[0],P[-1])<1e-3*1: cl=True
            elif t in('TEXT','MTEXT'):
                p=g('startPoint') if 'startPoint' in e else g('insertionPoint'); q=T(m,p)
                texts.append((L.split('$')[-1],e['text'],q[0],q[1],e.get('textHeight',0)*math.hypot(m[0],m[1]),root))
            elif t=='SPLINE': 
                P=[(p['x'],p['y']) for p in (e.get('fitPoints') or e.get('controlPoints'))]
            elif t=='ELLIPSE':
                c=g('center');M=g('majorAxisEndPoint');k=e['axisRatio'];s,en=e['startAngle'],e['endAngle']
                if en<=s: en+=2*math.pi
                P=[(c[0]+M[0]*math.cos(u)-M[1]*k*math.sin(u),c[1]+M[1]*math.cos(u)+M[0]*k*math.sin(u)) for u in [s+(en-s)*i/24 for i in range(25)]]
            elif t=='INSERT' and depth<8 and e['name'] in br:
                bp=br[e['name']].get('basePoint') or {'x':0,'y':0}
                r=e.get('rotation',0) or 0;sx=e.get('xScale',1);sy=e.get('yScale',1);co,si=math.cos(r),math.sin(r)
                n=(co*sx,si*sx,-si*sy,co*sy,*g('insertionPoint'))
                n=mul(n,(1,0,0,1,-bp['x'],-bp['y']))
                mm=mul(m,n)
                if depth>=1: ins.append((L.split('$')[-1],e['name'],mm[4],mm[5],depth))
                walk(e['name'],mm,depth+1,L,root if depth else e['name'])
            elif t=='DIMENSION': continue
            else: miss[t]+=1
        except (KeyError,TypeError) as x: miss[t+repr(x)[:40]]+=1
        if P and len(P)>1: polys.append((L.split('$')[-1],cl,[T(m,p) for p in P],root,depth))
walk('*Model_Space',(1,0,0,1,0,0),0,'0','MS')
print(len(polys),len(texts),miss,len(off))
pickle.dump((polys,texts,ins),open('geo.pkl','wb'))
c=collections.Counter(p[0] for p in polys);print(c.most_common(90))

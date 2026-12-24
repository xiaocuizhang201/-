import sys,os,math,pickle
sys.path.insert(0,'/home/user/-/design'); import design_engine as de
from reportlab.pdfgen import canvas
from reportlab.lib.units import mm
from reportlab.lib.colors import HexColor as H,white,black
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from PIL import Image
P_,T_,I_=pickle.load(open('g2.pkl','rb'));D=pickle.load(open('lay.pkl','rb'))
cjk=de._cjk_font(); DATE='24/12/2026'
Z=D['zones'];KW=lambda s:s*18*.73
TOT=sum(Z.values());P1=TOT-Z['B']
assert (Z['A'],Z['B'],Z['C'],Z['D'],Z['E'])==(61,54,10,6,7)
BLUE,BLUED,RED,MAG,CYAN,YEL,GRN=H('#2160AE'),H('#0A2A57'),H('#E3201B'),H('#FF00FF'),H('#00FFFF'),H('#FFFF00'),H('#22C322')
CPC=H('#0E8A7D')
class S:
    def __init__(s,c): s.c=c
    def rect(s,x,y,w,h,stroke=black,fill=None,lw=.3,dash=None): s.poly([(x,y),(x+w,y),(x+w,y+h),(x,y+h)],stroke,fill,lw,dash)
    def poly(s,p,stroke=None,fill=None,lw=.3,dash=None,close=True,alpha=1):
        c=s.c;c.saveState();c.setLineWidth(lw)
        if dash:c.setDash(list(dash))
        if stroke is not None:c.setStrokeColor(stroke)
        if fill is not None:c.setFillColor(fill)
        if alpha<1:c.setFillAlpha(alpha)
        q=c.beginPath();q.moveTo(p[0][0]*mm,p[0][1]*mm)
        for x,y in p[1:]:q.lineTo(x*mm,y*mm)
        if close:q.close()
        c.drawPath(q,stroke=int(stroke is not None),fill=int(fill is not None));c.restoreState()
    def line(s,a,b,x,y,col=black,lw=.3,dash=None): s.poly([(a,b),(x,y)],col,None,lw,dash,False)
    def circ(s,x,y,r,stroke=black,fill=None,lw=.3):
        c=s.c;c.saveState();c.setLineWidth(lw)
        if stroke is not None:c.setStrokeColor(stroke)
        if fill is not None:c.setFillColor(fill)
        c.circle(x*mm,y*mm,r*mm,int(stroke is not None),int(fill is not None));c.restoreState()
    def text(s,x,y,t,size=1.8,b=False,col=black,anchor='l',rot=0,bg=None):
        f='CJK' if any(ord(k)>0x2e7f for k in t) else ('Helvetica-Bold' if b else 'Helvetica')
        c=s.c;c.saveState();c.translate(x*mm,y*mm);c.rotate(rot)
        w=stringWidth(t,f,size*mm);dx={'l':0,'c':-w/2,'r':-w}[anchor]
        if bg is not None:c.setFillColor(bg);c.rect(dx-.6*mm,-.35*size*mm,w+1.2*mm,1.35*size*mm,0,1)
        c.setFillColor(col);c.setFont(f,size*mm);c.drawString(dx,0,t);c.restoreState()
    def wrap(s,x,y,t,w,size=1.5,b=False,col=black,lead=1.3):
        f='Helvetica-Bold' if b else 'Helvetica';cur='';n=[]
        for k in t.split():
            q=(cur+' '+k).strip()
            if stringWidth(q,f,size*mm)>w*mm and cur:n.append(cur);cur=k
            else:cur=q
        n.append(cur)
        for i,l in enumerate(n):s.text(x,y-i*size*lead,l,size,b,col)
        return y-len(n)*size*lead
    def north(s,x,y,r,cw):
        c=s.c;c.saveState();c.translate(x*mm,y*mm);c.rotate(-cw);c.setLineWidth(.4);c.setStrokeColor(black);c.setFillColor(white);c.circle(0,0,r*mm,1,1)
        for sd,k in((-1,black),(1,white)):
            q=c.beginPath();q.moveTo(0,r*1.15*mm);q.lineTo(sd*r*.35*mm,-r*.6*mm);q.lineTo(0,-r*.25*mm);q.close();c.setFillColor(k);c.drawPath(q,1,1)
        c.setFillColor(black);c.setFont('Helvetica-Bold',2.6*mm);c.drawCentredString(0,r*1.35*mm,'N');c.restoreState()
NCW=90-58.8
# 主图: (x,y)->(y,-x) 1:1000
VX,VY,VW,VH=12,20,334,205
def tp(x,y): return (VX+VW/2+(y+2),VY+VH/2-(x+4)-1)
def base(s,light=False):
    c=s.c; s.rect(VX,VY,VW,VH,fill=H('#F6F6F3'),lw=.4)
    c.saveState();q=c.beginPath();q.rect(VX*mm,VY*mm,VW*mm,VH*mm);c.clipPath(q,0,0)
    s.poly([tp(*k) for k in D['site'].exterior.coords],fill=white)
    bl={'Workshop':(9.5,-104,69.6,-25.5),'Utility':(9.5,59.8,70,78.1),'NUR':(-67.6,-122.3,-28.8,-114.7),'Pump':(39.5,91.5,64,98.6),'Haz':(17.2,91.5,31.2,99.5),'ETP':(68.2,91.2,77.2,118.2)}
    for k in bl.values(): s.poly([tp(k[0],k[1]),tp(k[2],k[1]),tp(k[2],k[3]),tp(k[0],k[3])],fill=H('#E1E1DE'))
    skip={'TRINA-标注线','CJP_lay1','TEXT_TAB','G_TEXT_TAB','W-P-RW-雨水口','W-P-雨水口','TBM','Bdist','AXIS','AXIS_NUM','G_ELEV-INNER','0_NORTH'}
    for L,cl,p,r,d in P_:
        if L in skip: continue
        q=[tp(*k) for k in p]
        if all(not(VX-3<a<VX+VW+3 and VY-3<b<VY+VH+3) for a,b in q): continue
        s.poly(q,H('#9A9A9A') if L!='G_ROAD_CURB' else H('#6E6E6E'),None,.14 if L!='G_ROAD_CURB' else .3,None,False)
    s.poly([tp(*k) for k in D['site'].exterior.coords],GRN,None,1.1)
def endbase(s): s.c.restoreState()
def tables(s,muted=False):
    for z,k,x0,y0,x1,y1,nx,ny in D['tables']:
        f=(H('#B9CCE6') if muted else (BLUE if k=='G' else CPC)); st=white if not muted else H('#DDE6F2')
        s.poly([tp(x0,y0),tp(x1,y0),tp(x1,y1),tp(x0,y1)],BLUED if not muted else H('#90A8C8'),f,.25)
        for i in range(1,nx): x=x0+(x1-x0)*i/nx; s.line(*tp(x,y0),*tp(x,y1),st,.12)
        for i in range(1,ny): y=y0+(y1-y0)*i/ny; s.line(*tp(x0,y),*tp(x1,y),st,.12)
def bufs(s):
    g=D['buf'];g=g.geoms if hasattr(g,'geoms') else [g]
    for k in g: s.poly([tp(*q) for q in k.exterior.coords],RED,H('#E3201B'),.8,(4,2.5),True,.06)
def labels(s):
    for t,x,y,z in[('WORKSHOP - NO ROOF PV',38,-62,2.6),('UTILITY STATION - NO ROOF PV',34,69,0),('TANK FARM',40,29.5,2.2),('LOADING CANOPY',43,6,1.4),('NUR (SUBSTATION)',-49,-118.5,0),('ETP',73,105,1.4),('HAZ. WASTE',24.5,95,1.2),('PUMP ROOM',52,95,1.3)]:
        a,b=tp(x,y)
        if t[:3] in('UTI','NUR'): s.text(a+.7,b,t,1.7,True,H('#444444'),'c',90,white)
        else: s.text(a,b,t,z,True,H('#444444'),'c',0,white)
def dim(s,x0,y0,x1,y1,t,off=0,rot=0):
    a=tp(x0,y0);b=tp(x1,y1);s.line(*a,*b,RED,.35)
    for q in(a,b): s.circ(*q,.35,RED,RED)
    s.text((a[0]+b[0])/2,(a[1]+b[1])/2+.8,t,1.6,True,RED,'c',rot,white)
def titleblock(s,title,no,page,legend,notes):
    c=s.c;X,CW=350,62
    s.rect(8,8,404,281,lw=.6);s.rect(X,8,CW,281,lw=.5)
    hl=lambda y:s.line(X,y,X+CW,y,black,.4);hd=lambda y,t:s.text(X+1,y-2.8,t,1.6,True)
    hd(289,'NOTE:');s.wrap(X+1,283.8,'CONFIDENTIAL AND PROPRIETARY INFORMATION. THIS DRAWING SHALL NOT BE COPIED, DISCLOSED, OR USED FOR ANY PURPOSE OTHER THAN THAT FOR WHICH IT WAS ISSUED WITHOUT EXPRESS AUTHORIZATION FROM ANTARES ENERGY SDN BHD.',CW-2,1.35)
    y=274;hl(y);hd(y,'LEGEND :');y-=4.2
    for k,t in legend:
        s.rect(X+1,y-4.4,CW-2,4.4,lw=.2);s.line(X+15,y,X+15,y-4.4,black,.2);m=y-2.2
        if k[0]=='box': s.rect(X+4.5,m-1.2,7,2.4,black,k[1],.2)
        elif k[0]=='line': s.line(X+3,m,X+13,m,k[1],1.1,k[2])
        elif k[0]=='dot': s.circ(X+8,m,1.2,black,k[1])
        s.text(X+16.5,m-.6,t,1.55);y-=4.4
    y-=1.5;hl(y);hd(y,'GENERAL NOTES :');y-=5.5
    for i,n in enumerate(notes):
        s.text(X+1.5,y,f'{i+1}.',1.5,False,RED);y=s.wrap(X+4.5,y,n,CW-6,1.5,False,RED,1.22)-.5
    assert y>112,y
    y=111;hl(y)
    s.text(X+2,y-3,'REV   DATE              DESCRIPTION',1.5,True);s.text(X+3,y-6.2,'0',1.5);s.text(X+8,y-6.2,DATE,1.5);s.text(X+24.5,y-6.2,'PRELIMINARY - FOR PROPOSAL',1.5);hl(y-8)
    y=103;hd(y,'CLIENT :');s.text(X+CW/2,y-7,'NOVOLYTE TECHNOLOGY SDN. BHD.',2,True,anchor='c');s.text(X+CW/2,y-10.2,'KULIM HI-TECH PARK, KEDAH (LOT PT 3982)',1.5,anchor='c')
    y=90;hl(y);hd(y,'PROJECT DEVELOPER :')
    lg=Image.open(os.path.join(de.ASSETS,'antares_logo.png'));w=40;h=w*lg.size[1]/lg.size[0]
    c.drawImage(ImageReader(lg),(X+11)*mm,(y-5-h)*mm,w*mm,h*mm,mask='auto')
    for i,t in enumerate(['ANTARES ENERGY SDN BHD','D-21-07, MENARA MITRALAND, 13A, JALAN PJU 5/1,','PJU 5 KOTA DAMANSARA, 47610 PETALING JAYA, SELANGOR']): s.text(X+CW/2,y-7.5-h-i*2.1,t,1.5 if i==0 else 1.35,i==0,anchor='c')
    y=66;hl(y);hd(y,'PROJECT NAME :');s.wrap(X+1.5,y-6,f'PROPOSAL FOR A {KW(TOT):,.2f} kWp GROUND-MOUNTED & CARPORT SOLAR PV SYSTEM WITH SOLAR STREET LIGHTING AT NOVOLYTE TECHNOLOGY SDN. BHD., KULIM, KEDAH.',CW-3,1.7)
    y=46;hl(y);hd(y,'DRAWING TITLE :');s.text(X+1.5,y-7,title,2,True)
    y=36;hl(y)
    for i,(a,b) in enumerate([('DRAWN BY','JADE'),('CHECKED BY',''),('APPROVED BY',''),('DATE',DATE)]):
        s.text(X+1+i*15.5,y-3,a,1.3);s.text(X+1+i*15.5,y-8,b,1.5)
        if i:s.line(X+i*15.5,y,X+i*15.5,y-11,black,.25)
    y=25;hl(y);s.text(X+1,y-3,'DRAWING NO.',1.3);s.text(X+1,y-10,no,2.2,True);s.line(X+44,y,X+44,8,black,.25);s.line(X+53,y,X+53,8,black,.25)
    for a,b,k in((48.5,'PAGE',page),(57.5,'REV','0')): s.text(X+a,y-3,b,1.3,anchor='c');s.text(X+a,y-10,k,1.9,anchor='c')
def tbl(s,x,y,ws,rows,rh=4.2,size=1.75,head=1):
    for i,r in enumerate(rows):
        xx=x
        for w,t in zip(ws,r):
            s.rect(xx,y-rh,w,rh,H('#777777'),H('#0A2A57') if i<head else (H('#F1F5FA') if i%2 else white),.2)
            s.text(xx+w/2 if xx>x else xx+1.2,y-rh+1.25,t,size,i<head or r[0].startswith('TOTAL'),white if i<head else black,'c' if xx>x else 'l');xx+=w
        y-=rh
    return y
fm=lambda v:f'{v:,.2f}'
INV={'1':'4 x SG150CX + 2 x SG125CX-P2 + 1 x SG50CX-P2','2':'3 x SG150CX + 1 x SG125CX-P2'}
AC1,AC2=900,575
PADS=[('INV-A',(-13.5,-103.5,-9.5,-96.5)),('INV-B',(-32,-14.3,-24,-11.8)),('INV-C',(-14,84.5,-10.8,87.5)),('INV-DE',(51.4,-119.6,53.8,-116))]
ACDB=(-62,-104.0,-52,-101.2)
def sheet1(c):
    s=S(c);base(s);bufs(s);tables(s)
    for n,k in PADS: s.poly([tp(k[0],k[1]),tp(k[2],k[1]),tp(k[2],k[3]),tp(k[0],k[3])],black,MAG,.3)
    k=ACDB;s.poly([tp(k[0],k[1]),tp(k[2],k[1]),tp(k[2],k[3]),tp(k[0],k[3])],black,CYAN,.3)
    k=(-58,-114.6,-52,-112.2);s.poly([tp(k[0],k[1]),tp(k[2],k[1]),tp(k[2],k[3]),tp(k[0],k[3])],black,YEL,.3)
    labels(s)
    for z,x,y,t in(('A',-45,-62,'ZONE A'),('B',-45,17,'ZONE B'),('C',-52,99,'ZONE C')):
        a,b=tp(x,y);s.text(a,b+1,t,4,True,BLUED,'c',0,white);s.text(a,b-3,f"{Z[z]*18:,} pcs / {fm(KW(Z[z]))} kWp",2.1,True,BLUED,'c',0,white)
    for t,x,y,xx,yy in(('ZONE D - CARPORTS (3 LOTS): 108 pcs / 78.84 kWp',51,-112,60,-133),('ZONE E - EAST CARPORT: 126 pcs / 91.98 kWp',87,-55,95,-55)):
        pass
    a,b=tp(93,-52);s.text(a,b,'ZONE E - EAST CARPORT : 126 pcs / 91.98 kWp',2.1,True,CPC,'c',0,white)
    a,b=tp(34,-125);s.text(a,b,'ZONE D1 : 54 pcs',1.8,True,CPC,'c',90,white)
    a,b=tp(-19.7,-122.5);s.text(a,b,'D2 : 18 pcs',1.6,True,CPC,'c',90,white)
    a,b=tp(-7,96);s.text(a,b,'D3 : 36 pcs',1.8,True,CPC,'l',0,white)
    a,b=tp(8,-1.5);s.text(a+2,b-1,'15 m EXCLUSION (ASSUMED)',1.5,True,RED,'r',0,white)
    endbase(s)
    s.north(334,208,6.5,NCW)
    s.text(VX+VW/2,14.2,'SITE PLAN LAYOUT - GROUND-MOUNTED & CARPORT PV',2.8,True,anchor='c');s.text(VX+VW/2,10.4,'SCALE 1:1000 (A3)   |   BASE: CLIENT CAD 02-MLXZB-SITE-Z-PL-00-01 SITE MASTER PLAN',1.7,anchor='c')
    # key plan
    KX,KY,Kw,Kh=12,230,58,55;s.rect(KX,KY,Kw,Kh,fill=H('#BFE3F2'),lw=.4)
    import shapefile
    sf=shapefile.Reader(os.path.join(de.ASSETS,'naturalearth_lowres.shp'));lo0,lo1,la0,la1=99.4,104.6,1,6.0
    kp=lambda a,b:(KX+(a-lo0)/(lo1-lo0)*Kw,KY+(b-la0)/(la1-la0)*Kh)
    c.saveState();q=c.beginPath();q.rect(KX*mm,KY*mm,Kw*mm,Kh*mm);c.clipPath(q,0,0)
    for sh in sf.shapes():
        pr=list(sh.parts)+[len(sh.points)]
        for i in range(len(pr)-1):
            g=sh.points[pr[i]:pr[i+1]]
            if any(97<a<107 and -1<b<9 for a,b in g): s.poly([kp(*k) for k in g],H('#888888'),H('#F2EFE6'),.3)
    c.restoreState()
    for n,a,b in(('KUALA LUMPUR',101.69,3.14),('IPOH',101.08,4.6)): x,y=kp(a,b);s.circ(x,y,.5,None,black);s.text(x+1.2,y-.5,n,1.5)
    x,y=kp(100.5567,5.4588);s.circ(x,y,2,RED,RED);s.text(x+3,y-.6,'SITE - KULIM',1.9,True,RED);s.text(KX+1.5,KY+1.5,'KEY PLAN (NTS)',2,True)
    # tables
    y=tbl(s,74,285,[50,30,24,28],[('ZONE','PV MODULE','STRINGS','kWp'),
      ('A  RESERVED LAND SOUTH (GROUND)',f"{Z['A']*18:,}",str(Z['A']),fm(KW(Z['A']))),('B  RESERVED LAND CENTRE (GROUND)',f"{Z['B']*18:,}",str(Z['B']),fm(KW(Z['B']))),('C  RESERVED LAND NORTH (GROUND)',f"{Z['C']*18:,}",str(Z['C']),fm(KW(Z['C']))),('D  CAR PARK CANOPIES D1-D3',f"{Z['D']*18:,}",str(Z['D']),fm(KW(Z['D']))),('E  EAST CAR PARK CANOPY',f"{Z['E']*18:,}",str(Z['E']),fm(KW(Z['E']))),('TOTAL',f'{TOT*18:,}',str(TOT),fm(KW(TOT)))])
    tbl(s,74,y-2.5,[50,41,41],[('PHASING','PHASE 1 (A+C+D+E)','PHASE 2 (B)'),('DC CAPACITY (kWp)',fm(KW(P1)),fm(KW(Z['B']))),('AC CAPACITY (kWac)',str(AC1),str(AC2)),('DC/AC RATIO',f'{KW(P1)/AC1:.2f}',f"{KW(Z['B'])/AC2:.2f}")])
    tbl(s,210,285,[40,96],[('SITE INFORMATION',''),('COORDINATE','5.458772, 100.556709'),('PV MODULE','JA SOLAR JAM66D46-730/LB, BIFACIAL, 730 Wp'),('TOTAL DC / AC CAPACITY',f'{fm(KW(TOT))} kWp / {AC1+AC2:,} kWac (DC/AC {KW(TOT)/(AC1+AC2):.2f})'),('STRING','18 MODULES PER STRING; 1 TABLE = 2P x 9 = 1 STRING'),('INVERTER - PHASE 1','SUNGROW '+INV['1']),('INVERTER - PHASE 2','SUNGROW '+INV['2']),('TILT / AZIMUTH','10 deg / 149 deg (SSE); CARPORT 5 deg (TBC)'),('ROW SPACING','1.5 m CLEAR AISLE (PITCH 6.21 m)'),('SOLAR STREET LIGHTS','34 NOS @ 30 m (SEE PL-00-02)')],4.2,1.6)
    titleblock(s,'PRELIMINARY PV LAYOUT','AExx-NVL-PL-00-02','1/2',[(('box',BLUE),'GROUND-MOUNTED PV TABLE'),(('box',CPC),'CARPORT PV'),(('line',GRN,None),'LAND BOUNDARY'),(('line',RED,(5,3)),'15 m EXCLUSION ZONE (ASSUMED)'),(('box',MAG),'INVERTER STATION (ASSUMED)'),(('box',CYAN),'PVACDB / PVMSB (ASSUMED)'),(('box',YEL),'TAPPING POINT (ASSUMED, TBC)')],
     ['Preliminary design for proposal only, subject to site survey.','No PV on any process building roof, per client requirement.','15 m exclusion around tank farm, loading, waste gas, hazardous waste, ISO tank, natural gas and accident tanks is an ASSUMPTION. Final distance to follow the plant hazardous area classification (HAC) drawing and QRA.','Zones A, B, C sit on land marked "RESERVED LAND" in the client master plan. Client to confirm the land is released.','Setback 2 m from road kerb. Fire access roads and turning radii are kept clear.','Greening ratio, planning permission and Bomba approval to be confirmed with the local authority.','Soil, flood level, foundation and wind load to be verified by a PE.','Inverter, PVACDB and tapping locations and supply voltage are assumed.'])
def sheet2(c):
    s=S(c);base(s);bufs(s);tables(s,True);labels(s)
    for i,(r,x,y,t) in enumerate(D['lights'],1):
        a,b=tp(x,y);s.circ(a,b,4.2,None,H('#FFE9A8') if t=='A' else H('#FFC9C2'));
    for i,(r,x,y,t) in enumerate(D['lights'],1):
        a,b=tp(x,y);s.circ(a,b,1.25,black,H('#FFB000') if t=='A' else RED,.3);s.text(a,b+1.9,f'L{i:02d}',1.6,True,black,'c')
    a=[l for l in D['lights'] if l[0]=='R1'];dim(s,a[3][1],a[3][2],a[4][1],a[4][2],'30 m')
    a=[l for l in D['lights'] if l[0]=='R5'];dim(s,a[1][1],a[1][2],a[2][1],a[2][2],'30 m')
    endbase(s);s.north(334,208,6.5,NCW)
    s.text(VX+VW/2,14.2,'STREET LIGHTING LAYOUT',2.8,True,anchor='c');s.text(VX+VW/2,10.4,'SCALE 1:1000 (A3)   |   30 m POLE SPACING ALONG EACH ROAD RUN',1.7,anchor='c')
    # 典型断面
    def gnd(x,w,y=234): s.line(x,y,x+w,y,black,.5);[s.line(x+i*2,y,x+i*2-1,y-1.1,H('#888888'),.2) for i in range(int(w/2)+1)]
    k=6.2 # mm/m
    s.text(14,284,'TYPICAL SECTION - GROUND TABLE 2P',2,True);gnd(14,82)
    for x0 in(20,20+6.21*k):
        L=4.71*k;h0=.8*k;h1=h0+.83*k
        s.poly([(x0,234+h1),(x0+L,234+h0),(x0+L,234+h0+.8),(x0,234+h1+.8)],BLUED,BLUE,.3)
        for f in(.22,.78): s.line(x0+L*f,234,x0+L*f,234+h1-(h1-h0)*f,black,.9);s.line(x0+L*f,234,x0+L*f,228,H('#777777'),.9,(1.5,1))
    s.text(34,247.5,'4.71 m',1.6,False,RED,'c');s.text(20+(4.71+.75)*k,247.5,'1.5 m',1.6,False,RED,'c');s.text(22,251.5,'10 deg tilt, facing SSE',1.6);s.text(20+4.71*k+.8,236.2,'0.8 m min',1.4,False,RED)
    s.text(14,225.8+.4,'Ground screw / driven pile (geotech TBC)',1.4)
    s.text(108,284,'TYPICAL SECTION - CARPORT',2,True);gnd(108,46);k=7
    s.line(116,234,116,234+2.9*k,black,1.4);s.line(114,234+2.75*k,114+4.78*k,234+3.15*k,black,.7);s.poly([(114,234+2.85*k),(114+4.78*k,234+3.25*k),(114+4.78*k,234+3.25*k+.8),(114,234+2.85*k+.8)],BLUED,CPC,.3)
    s.rect(121,235,4.6*k-6,1.0*k,H('#777777'),H('#DDDDDD'),.3);s.poly([(126,242),(129,246),(138,246),(142,242)],H('#777777'),H('#EEEEEE'),.3)
    s.text(134,262.5,'2P x 9 (D) / 3 rows landscape (E)',1.5,anchor='c');s.text(118,249.8,'2.7 m min clear height',1.4,False,RED)
    s.text(166,284,'TYPE A - SOLAR LIGHT',2,True);gnd(166,34);k=5
    s.line(180,234,180,234+8*k,black,1.2);s.line(180,234+7.7*k,190,234+7.9*k,black,.8);s.rect(188,234+7.75*k,4.5,1,black,H('#FFB000'));s.poly([(175,234+8.6*k),(185,234+8.05*k),(185,234+8.05*k+.8),(175,234+8.6*k+.8)],BLUED,BLUE,.3);s.text(182,252,'8 m pole',1.5,False,RED)
    n=[l[3] for l in D['lights']]
    tbl(s,206,285,[42,49,49],[('STREET LIGHT SCHEDULE','TYPE A (SOLAR)','TYPE B (IN 15 m ZONE)'),('QUANTITY (34 TOTAL)',f"{n.count('A')} NOS",f"{n.count('B')} NOS"),('LUMINAIRE','60 W LED, IP66','60 W LED, Ex (Zone 2) certified'),('PV PANEL','200 Wp ON POLE','NONE IN ZONE'),('BATTERY','LiFePO4 2.0 kWh (3 NIGHTS)','NONE IN ZONE'),('POWER SUPPLY','STAND-ALONE','GRID / PV SYSTEM, CABLED'),('POLE / SPACING','8 m / 30 m','8 m / 30 m'),('CONTROL','DUSK-DAWN, 50% DIM AFTER 6 h','PHOTOCELL'),('TARGET','10 lx AVERAGE (TO DIALux)','10 lx AVERAGE (TO DIALux)')],4.6,1.6)
    titleblock(s,'STREET LIGHTING LAYOUT & SECTIONS','AExx-NVL-PL-00-02','2/2',[(('dot',H('#FFB000')),'TYPE A - SOLAR STREET LIGHT'),(('dot',RED),'TYPE B - Ex-RATED, GRID-FED'),(('box',H('#B9CCE6')),'PV TABLE / CARPORT'),(('line',GRN,None),'LAND BOUNDARY'),(('line',RED,(5,3)),'15 m EXCLUSION ZONE (ASSUMED)')],
     ['Preliminary design for proposal only, subject to site survey.','Poles are at 30 m centres along each road run. Spacing across junctions differs.','Standard solar lights carry a lithium battery and are not Ex-rated. They shall not be used inside a classified hazardous area.','Type B zone rating and gas group to follow the client HAC drawing.','Existing road lights, underground services and drains to be checked before fixing pole positions.','Lighting levels to be confirmed by DIALux simulation.','Battery sizing: 60 W x 6 h + 30 W x 6 h = 540 Wh per night x 3 nights / 80% DoD = 2.0 kWh.'])
if __name__=='__main__':
    o='/home/user/-/output/novolyte-ground/AExx-NVL-PL-00-02_Ground_PV_and_Lighting_Layout.pdf'
    c=canvas.Canvas(o,pagesize=(420*mm,297*mm));c.setTitle('Novolyte Kulim - Ground PV & Lighting Preliminary Layout');sheet1(c);c.showPage();sheet2(c);c.showPage();c.save()
    os.system(f"pdftoppm -r 200 -png '{o}' sh")

import pickle,ezdxf
d=pickle.load(open('../dwg/lay.pkl','rb'))
O=(-50700281.7,-25098920.0);ux=(-0.9904881313965573,-0.1375981888055076);uy=(0.1375981888055076,-0.9904881313965573)
F=lambda x,y:(O[0]+x*ux[0]+y*uy[0],O[1]+x*ux[1]+y*uy[1])
D=ezdxf.new('R2010',setup=True);D.header['$INSUNITS']=6;m=D.modelspace()
for n,c in(('PV-GROUND-TABLE',5),('PV-CARPORT',3),('PV-MODULE',8),('PV-EXCLUSION-15M',1),('LIGHT-TYPE-A-SOLAR',2),('LIGHT-TYPE-B-EX',1),('PV-BOUNDARY',3),('PV-TEXT',7)): D.layers.add(n,color=c)
R=lambda a,b,c,e,l:m.add_lwpolyline([F(a,b),F(c,b),F(c,e),F(a,e)],close=True,dxfattribs={'layer':l})
import math
rot=math.degrees(math.atan2(ux[1],ux[0]))
for z,k,x0,y0,x1,y1,nx,ny in d['tables']:
    R(x0,y0,x1,y1,'PV-GROUND-TABLE' if k=='G' else 'PV-CARPORT')
    for i in range(nx):
        for j in range(ny): R(x0+(x1-x0)*i/nx,y0+(y1-y0)*j/ny,x0+(x1-x0)*(i+1)/nx,y0+(y1-y0)*(j+1)/ny,'PV-MODULE')
for g in d['buf'].geoms: m.add_lwpolyline([F(*p) for p in g.exterior.coords],close=True,dxfattribs={'layer':'PV-EXCLUSION-15M'})
m.add_lwpolyline([F(*p) for p in d['site'].exterior.coords],close=True,dxfattribs={'layer':'PV-BOUNDARY'})
for i,(r,x,y,t) in enumerate(d['lights'],1):
    m.add_circle(F(x,y),.5,dxfattribs={'layer':'LIGHT-TYPE-A-SOLAR' if t=='A' else 'LIGHT-TYPE-B-EX'});m.add_text(f'L{i:02d}',height=1.2,rotation=rot,dxfattribs={'layer':'PV-TEXT','insert':F(x+.8,y+.8)})
for z,x,y in(('ZONE A',-45,-60),('ZONE B',-45,18),('ZONE C',-40,84),('ZONE D',30,-125),('ZONE E',90,-50)): m.add_text(z,height=3,rotation=rot,dxfattribs={'layer':'PV-TEXT','insert':F(x,y)})
D.saveas('/home/user/-/output/novolyte-ground/Novolyte_Ground_PV_Lighting_CAD.dxf')
q=ezdxf.readfile('/home/user/-/output/novolyte-ground/Novolyte_Ground_PV_Lighting_CAD.dxf').modelspace().query('LWPOLYLINE[layer=="PV-MODULE"]');print(len(q))

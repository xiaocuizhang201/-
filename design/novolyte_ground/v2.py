import pickle,sys,math
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt, matplotlib.font_manager as fm
from matplotlib.collections import LineCollection
fp=fm.FontProperties(fname=[f for f in fm.findSystemFonts() if 'wqy' in f.lower()][0])
polys,texts,ins=pickle.load(open('geo.pkl','rb'))
O=(-50700281.7,-25098920.0);ux=(-0.9904881313965573,-0.1375981888055076);uy=(0.1375981888055076,-0.9904881313965573)
F=lambda p:((p[0]-O[0])*ux[0]+(p[1]-O[1])*ux[1],(p[0]-O[0])*uy[0]+(p[1]-O[1])*uy[1])
P=[(L,c,[F(q) for q in p],r,d) for L,c,p,r,d in polys];T=[(L,s,*F((x,y)),h,r) for L,s,x,y,h,r in texts]
pickle.dump((P,T,[(L,n,*F((x,y)),d) for L,n,x,y,d in ins]),open('g2.pkl','wb'))
if __name__=='__main__':
  hl={'BLDG':'k','红线1':'r','围墙':'m','绿化线':'g','G_ROAD_CURB':'b','CARPARK':'c','PKNG-TSRP':'c','摩托车位':'c','STPM_RBEAM_THICK':'orange','dl':'lime','parit':'teal','W-P-RW-雨水沟':'brown','S-PILE_DASH':'pink','挡土墙':'red','G_ROAD_OTHER':'gold','PRECOM LOT':'lightgrey'}
  x0,x1,y0,y1=[float(a) for a in sys.argv[1:5]]
  fig=plt.figure(figsize=(18,18*(y1-y0)/(x1-x0)));ax=fig.add_axes([0,0,1,1])
  for L in set(p[0] for p in P):
    ax.add_collection(LineCollection([p[2] for p in P if p[0]==L],colors=hl.get(L,'#999'),lw=1.4 if L in hl else .3))
  for L,s,x,y,h,r in T:
    if x0<x<x1 and y0<y<y1 and L in('G-TEXT','TRINA-建筑名称','二期建筑','文字','建筑名称（英文）'): ax.text(x,y,s[:26],fontproperties=fp,fontsize=8,color='navy')
  ax.set_xlim(x0,x1);ax.set_ylim(y0,y1);ax.set_aspect('equal')
  ax.set_xticks(range(int(x0),int(x1),20));ax.grid(alpha=.3)
  for g in range(int(x0),int(x1),20): ax.text(g,y0+1,g,fontsize=8)
  for g in range(int(y0),int(y1),20): ax.text(x0+1,g,g,fontsize=8)
  fig.savefig(sys.argv[5],dpi=100)

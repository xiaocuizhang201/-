import math,numpy as np
from PIL import Image,ImageDraw,ImageFont
L='/home/user/-/design/design_assets/antares_logo.png'
import glob
fb=glob.glob('/usr/share/fonts/**/DejaVuSans-Bold.ttf',recursive=True)[0];fr=fb.replace('-Bold','');zh='/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc'
F=lambda p,s:ImageFont.truetype(p,s)
cam=np.array([-150,170,265.]);tg=np.array([-2,0,8.]);W,H=2400,1350
f=tg-cam;f/=np.linalg.norm(f);r=np.cross(f,[0,1,0]);r/=np.linalg.norm(r);u=np.cross(r,f);k=H/2/math.tan(math.radians(17.5))
def pj(x,y,z=1.5):
    v=np.array([x,z,-y])-cam;d=v@f;return W/2+k*(v@r)/d,H/2-k*(v@u)/d
def go(src,out,title,sub,labs):
    im=Image.open(src).convert('RGB');c=Image.new('RGB',(W,H+190),'white');c.paste(im,(0,0));d=ImageDraw.Draw(c)
    for (a,b),(bx,by),t,s in labs:
        x,y=pj(*a)
        w=max(d.textlength(t,F(fb,27)),d.textlength(s,F(zh,25)))+28
        cx=bx+w/2;cy=by+76 if y>by else by
        d.line([cx,cy,x,y],fill='white',width=3);d.ellipse([x-8,y-8,x+8,y+8],fill='#E3201B',outline='white',width=3)
        d.rounded_rectangle([bx,by,bx+w,by+76],10,fill='#0A1F3D',outline='white',width=2);d.text((bx+14,by+7),t,font=F(fb,27),fill='white');d.text((bx+14,by+42),s,font=F(zh,25),fill='#FFD76A')
    d.rectangle([0,H,W,H+7],fill='#E3201B');d.text((45,H+28),title,font=F(fb,46),fill='#0A1F3D')
    d.text((45,H+88),'NOVOLYTE TECHNOLOGY SDN. BHD.  |  KULIM HI-TECH PARK, KEDAH',font=F(fr,30),fill='#222');d.text((45,H+136),sub,font=F(fr,25),fill='#555')
    lg=Image.open(L).convert('RGBA');w=430;lg=lg.resize((w,int(w*lg.size[1]/lg.size[0])));c.paste(lg,(W-w-50,H+55),lg);c.save(out,quality=92)
O='/home/user/-/output/novolyte-ground/'
go('day.png',O+'Rendering_Day.png','PROPOSED 1,813.32 kWp GROUND-MOUNTED & CARPORT PV','2,484 x JA SOLAR 730 Wp  |  NO PV ON PROCESS ROOFS  |  3D MODEL FROM CLIENT CAD - ARTIST\'S IMPRESSION',
[
 (((-60,-62),0),(120,860),'ZONE A','801.54 kWp  预留地（南）'),(((-70,20),0),(90,470),'ZONE B','709.56 kWp  预留地（中）'),(((-45,65),0),(330,130),'ZONE C','131.40 kWp  预留地（北）'),(((35,-117.7,3.2),0),(1850,1190),'ZONE D  CARPORT','78.84 kWp  车棚'),(((84,-104,3.2),0),(2030,560),'ZONE E  CARPORT','91.98 kWp  东侧车棚')])
go('night.png',O+'Rendering_Night.png','STREET LIGHTING EVERY 30 m - 34 POLES','25 SOLAR LIGHTS + 9 Ex-RATED GRID-FED LIGHTS NEAR HAZARDOUS AREAS  |  ARTIST\'S IMPRESSION',[])
c=Image.open('close.png').convert('RGB');c.save(O+'Rendering_Closeup.png')

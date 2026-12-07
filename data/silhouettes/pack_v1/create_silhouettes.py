from PIL import Image, ImageDraw, ImageFont
import random, math, json, csv, zipfile, os, hashlib
from pathlib import Path

OUT=Path('/mnt/data/silhouette_keyframes')
W,H=540,960
BLACK,WHITE=0,255
BASE=776

SCENES=[
 ('paris_afterfall','ruined_europe','tower','smoke_rise','Paris Afterfall'),
 ('megablocks','brutalist','monolith','drone_swarm','Megablocks'),
 ('iron_spires','gothic','cathedral','moon_rise','Iron Spires'),
 ('refinery_zero','industrial','refinery','smoke_rise','Refinery Zero'),
 ('neon_without_light','asian_futurist','pagoda','drone_swarm','Neon Without Light'),
 ('sunken_quarters','coastal','lighthouse','flood_rise','Sunken Quarters'),
 ('cliff_tenements','cliff','terrace','dust_storm','Cliff Tenements'),
 ('desert_citadel','ancient','citadel','moon_rise','Desert Citadel'),
 ('terminal_harbor','port','crane','smoke_rise','Terminal Harbor'),
 ('flyover_city','highway','viaduct','drone_swarm','Flyover City'),
 ('stacked_slums','vertical_slums','stack','searchlights','Stacked Slums'),
 ('orbitals','science_fiction','orbital','drone_swarm','Orbitals'),
 ('crystal_district','alien','crystal','moon_rise','Crystal District'),
 ('stairwell_city','ancient','terrace','dust_storm','Stairwell City'),
 ('the_arcology','brutalist','arcology','searchlights','The Arcology'),
 ('wire_forest','electrical','antenna','searchlights','Wire Forest'),
 ('the_domes','science_fiction','dome','moon_rise','The Domes'),
 ('underdeep','cavern','cavegate','drone_swarm','Underdeep'),
 ('lava_bastion','volcanic','citadel','smoke_rise','Lava Bastion'),
 ('dead_fairground','amusement','wheel','dust_storm','Dead Fairground'),
 ('retro_sector','retrofuturist','orbital','drone_swarm','Retro Sector'),
 ('blackout_grid','electrical','pylon','searchlights','Blackout Grid'),
 ('cathedral_row','gothic','cathedral','moon_rise','Cathedral Row'),
 ('floodwall_nine','coastal','viaduct','flood_rise','Floodwall Nine'),
 ('forest_of_spires','alien','spire','moon_rise','Forest of Spires'),
 ('container_nation','modular','stack','drone_swarm','Container Nation'),
 ('ghost_shipyard','port','ship','smoke_rise','Ghost Shipyard'),
 ('radio_silence','electrical','antenna','searchlights','Radio Silence'),
 ('bridge_town','highway','bridge','drone_swarm','Bridge Town'),
 ('aerial_colonies','floating','floating','moon_rise','Aerial Colonies'),
 ('spore_capital','organic','mushroom','dust_storm','Spore Capital'),
 ('windward','rural','windmill','dust_storm','Windward'),
 ('watcher_city','surveillance','watchtower','searchlights','Watcher City'),
 ('rooftop_labyrinth','vertical_slums','stack','drone_swarm','Rooftop Labyrinth'),
 ('halo_city','science_fiction','orbital','moon_rise','Halo City'),
 ('ice_frontier','ice','dome','dust_storm','Ice Frontier')
]

FAMILY={
 'ruined_europe':['ruin','gothic','tower','ruin','chimney'],
 'brutalist':['brutalist','brutalist','tower','monolith'],
 'gothic':['gothic','gothic','ruin','tower','church'],
 'industrial':['industrial','chimney','tank','sawtooth','crane'],
 'asian_futurist':['pagoda','tower','tower','antenna','stack'],
 'coastal':['house','dome','tower','lighthouse','ruin'],
 'cliff':['terrace','house','stack','brutalist'],
 'ancient':['citadel','terrace','dome','house','spire'],
 'port':['crane','industrial','sawtooth','chimney','tower'],
 'highway':['tower','brutalist','stack','industrial'],
 'vertical_slums':['stack','stack','house','antenna'],
 'science_fiction':['dome','spire','monolith','tower','antenna'],
 'alien':['crystal','spire','monolith','crystal'],
 'electrical':['antenna','pylon','industrial','tower','stack'],
 'cavern':['gothic','tower','spire','stack','dome'],
 'volcanic':['citadel','gothic','spire','ruin'],
 'amusement':['tower','ruin','house','stack'],
 'retrofuturist':['dome','tower','antenna','spire','saucer'],
 'modular':['stack','stack','brutalist','sawtooth'],
 'floating':['dome','spire','terrace','tower'],
 'organic':['mushroom','organic','spire','mushroom'],
 'rural':['house','windmill','church','house'],
 'surveillance':['brutalist','watchtower','tower','antenna'],
 'ice':['dome','monolith','industrial','spire']
}

class DrawWorld:
 def __init__(self, d, camx, camy, zoom):
  self.d=d;self.cx=camx;self.cy=camy;self.z=zoom
 def p(self,x,y):return (int(round((x-self.cx)*self.z+W/2)),int(round((y-self.cy)*self.z+H/2)))
 def poly(self,pts,c=BLACK):self.d.polygon([self.p(*v) for v in pts],fill=c)
 def rect(self,bb,c=BLACK):
  x1,y1,x2,y2=bb; x1,y1=self.p(x1,y1); x2,y2=self.p(x2,y2)
  if x2>=x1 and y2>=y1:self.d.rectangle((x1,y1,x2,y2),fill=c)
 def ellipse(self,bb,c=BLACK):
  a,b=self.p(bb[0],bb[1]);c1,d=self.p(bb[2],bb[3]);
  if c1>=a and d>=b:self.d.ellipse((a,b,c1,d),fill=c)
 def line(self,pts,w=3,c=BLACK):self.d.line([self.p(*v) for v in pts],fill=c,width=max(1,int(w*self.z)),joint='curve')
 def arc(self,bb,a,b,w=3,c=BLACK):
  p1=self.p(bb[0],bb[1]);p2=self.p(bb[2],bb[3]);self.d.arc((*p1,*p2),a,b,fill=c,width=max(1,int(w*self.z)))

def building(g,typ,x,y,w,h,r,damage=0):
 l=x-w/2; rr=x+w/2; top=y-h
 if typ=='tower':
  g.poly([(l,y),(l,top+h*.27),(x-w*.36,top+h*.27),(x-w*.36,top+h*.14),(x-w*.25,top+h*.14),(x-w*.25,top),(x+w*.23,top),(x+w*.23,top+h*.11),(x+w*.36,top+h*.11),(x+w*.36,y)])
  if r.random()<.75: g.line([(x,top),(x,top-r.uniform(30,92))],max(3,w*.035));g.ellipse((x-5,top-60,x+5,top-50))
 elif typ=='brutalist':
  g.poly([(l,y),(l,top+h*.26),(x-w*.39,top+h*.26),(x-w*.39,top+h*.08),(x-w*.14,top+h*.08),(x-w*.14,top),(x+w*.31,top),(x+w*.31,top+h*.12),(rr,top+h*.12),(rr,y)])
  if r.random()<.7:g.rect((x-w*.47,top+h*.4,rr+w*.09,top+h*.52))
 elif typ=='monolith':
  g.poly([(l,y),(l,top+h*.14),(x-w*.34,top),(x+w*.36,top-h*.04),(rr,top+h*.2),(rr,y)])
 elif typ=='ruin':
  n=8; pts=[(l,y),(l,top+h*.31)]
  for j in range(n):
   xx=l+(j+1)*w/n; yy=top+h*r.uniform(.08,.39)
   pts += [(xx-w/n*.4,yy+h*.09),(xx,yy)]
  pts += [(rr,y)];g.poly(pts)
  if w>50 and r.random()<.75:
   for off in [-.19,.19]:g.rect((x+w*off-w*.065,top+h*.58,x+w*off+w*.065,top+h*.81),WHITE)
 elif typ in ['gothic','church','cathedral']:
  g.rect((l,top+h*.36,rr,y))
  roof=top+h*.31;g.poly([(l-7,roof+h*.08),(x,top+h*.16),(rr+8,roof+h*.08)])
  for xx in [x-w*.32,x+w*.31]:
   tw=w*.17;g.rect((xx-tw,top+h*.12,xx+tw,y));g.poly([(xx-tw*1.2,top+h*.12),(xx,top-h*.28),(xx+tw*1.2,top+h*.12)])
  g.poly([(x-w*.075,top+h*.42),(x,top+h*.27),(x+w*.075,top+h*.42)])
  if w>80:g.ellipse((x-w*.13,top+h*.56,x+w*.13,top+h*.71),WHITE)
 elif typ in ['industrial','sawtooth']:
  n=r.randint(3,5)
  g.rect((l,top+h*.3,rr,y))
  if typ=='sawtooth':
   pts=[(l,top+h*.3)]
   for j in range(n):
    bx=l+j*w/n;pts.extend([(bx+w/n*.1,top+h*.3),(bx+w/n*.33,top+h*.04),(bx+w/n*.9,top+h*.3)])
   pts.append((rr,top+h*.3));g.poly(pts)
  else:
   g.poly([(l-10,top+h*.31),(x,top+h*.1),(rr+10,top+h*.31)])
  for j in range(r.randint(1,3)):
   xx=l+w*(.13+j*.31);g.rect((xx-w*.055,top-h*(.05+j*.17),xx+w*.055,top+h*.34))
 elif typ=='chimney':
  for xx,scale in [(x-w*.25,.95),(x+w*.25,.75)]:
   ww=w*.18;g.poly([(xx-ww,y),(xx-ww*.82,top+h*(1-scale)),(xx+ww*.72,top+h*(1-scale)),(xx+ww,y)])
  g.rect((l,top+h*.7,rr,y))
 elif typ=='tank':
  g.rect((l,top+h*.37,rr,y));g.ellipse((l,top+h*.10,rr,top+h*.64));g.rect((l,top+h*.38,rr,y))
 elif typ=='pagoda':
  g.rect((x-w*.33,top+h*.18,x+w*.33,y))
  n=r.randint(3,5)
  for j in range(n):
   yy=top+j*h*.19;wid=w*(.58-.06*j)
   g.poly([(x-wid,yy+h*.09),(x-wid*.65,yy),(x+wid*.65,yy),(x+wid,yy+h*.09),(x,yy+h*.16)])
  g.line([(x,top),(x,top-h*.17)],3)
 elif typ=='dome':
  g.rect((l,top+h*.55,rr,y));g.ellipse((l,top+h*.03,rr,top+h*1.07));g.rect((l,top+h*.55,rr,y))
  if r.random()<.65:g.rect((x-w*.06,top-h*.13,x+w*.06,top+h*.3))
 elif typ=='lighthouse':
  g.poly([(x-w*.25,y),(x-w*.18,top+h*.15),(x+w*.18,top+h*.15),(x+w*.25,y)])
  g.rect((x-w*.37,top+h*.13,x+w*.37,top+h*.23));g.rect((x-w*.22,top-h*.05,x+w*.22,top+h*.14));g.poly([(x-w*.28,top-h*.05),(x,top-h*.25),(x+w*.28,top-h*.05)])
 elif typ=='house':
  g.rect((l,top+h*.3,rr,y));g.poly([(l-w*.11,top+h*.3),(x,top),(rr+w*.11,top+h*.3)])
  if r.random()<.55:g.rect((x+w*.26,top-h*.1,x+w*.36,top+h*.17))
 elif typ in ['stack','terrace']:
  levels=r.randint(3,6);widths=[]
  for j in range(levels):
   ww=w*r.uniform(.48,.95);shift=r.uniform(-w*.14,w*.14); yy=y-h*j/levels
   g.rect((x+shift-ww/2,yy-h/levels*.9,x+shift+ww/2,yy))
   if typ=='stack' and j>0 and r.random()<.8:g.rect((x+shift-ww*.6,yy-h/levels*.9,x+shift+ww*.6,yy-h/levels*.79))
 elif typ in ['citadel','arcology']:
  g.poly([(l,y),(l,top+h*.52),(x-w*.4,top+h*.52),(x-w*.4,top+h*.22),(x-w*.21,top+h*.22),(x-w*.21,top+h*.07),(x+w*.22,top+h*.07),(x+w*.22,top+h*.19),(x+w*.41,top+h*.19),(x+w*.41,top+h*.48),(rr,top+h*.48),(rr,y)])
  for xx in [x-w*.39,x,x+w*.39]:
   if typ=='citadel':g.poly([(xx-w*.075,top+h*.2),(xx,top-h*.13),(xx+w*.075,top+h*.2)])
  if typ=='arcology':g.rect((l-w*.12,top+h*.52,rr+w*.12,top+h*.61))
 elif typ in ['antenna','pylon']:
  g.poly([(x-w*.5,y),(x-w*.075,top),(x+w*.075,top),(x+w*.5,y),(x+w*.28,y),(x,y-h*.67),(x-w*.28,y)])
  for yy in [top+h*.26,top+h*.52,top+h*.72]:
   xx=w*(yy-top)/h*.33
   g.line([(x-xx,yy),(x+xx,yy)],max(3,w*.06))
  for yy in [top+h*.3,top+h*.57]:g.line([(x-w*.34,yy+h*.17),(x+w*.34,yy-h*.17)],max(2,w*.035))
  if typ=='antenna':g.line([(x,top),(x,top-h*.4)],max(2,w*.03))
 elif typ in ['spire','crystal']:
  if typ=='spire':g.poly([(l,y),(x-w*.19,top+h*.42),(x,top-h*.29),(x+w*.13,top+h*.31),(rr,y)])
  else:g.poly([(l,y),(x-w*.43,top+h*.4),(x-w*.09,top-h*.17),(x+w*.21,top+h*.08),(rr,top+h*.49),(rr,y)])
 elif typ=='mushroom':
  g.poly([(x-w*.21,y),(x-w*.12,top+h*.37),(x+w*.12,top+h*.37),(x+w*.2,y)])
  g.ellipse((l,top,rr,top+h*.66));g.rect((l,top+h*.36,rr,top+h*.5))
 elif typ=='organic':
  g.poly([(l,y),(x-w*.41,top+h*.44),(x-w*.34,top+h*.16),(x,top-h*.07),(x+w*.34,top+h*.2),(rr,top+h*.58),(rr,y)])
  for i in range(3):
   xx=x+w*r.uniform(-.35,.35);g.line([(xx,top+h*.38),(xx+w*r.uniform(-.3,.3),top-h*r.uniform(.1,.35))],max(2,w*.07))
 elif typ=='windmill':
  g.poly([(x-w*.19,y),(x-w*.12,top+h*.17),(x+w*.12,top+h*.17),(x+w*.19,y)])
  ox,oy=x,top+h*.13
  for a in (0,math.pi/2,math.pi,3*math.pi/2):
   dx,dy=math.cos(a),math.sin(a);vx,vy=-dy,dx
   g.poly([(ox+dx*w*.05,oy+dy*w*.05),(ox+dx*w*.75+vx*w*.07,oy+dy*w*.75+vy*w*.07),(ox+dx*w*.87-vx*w*.16,oy+dy*w*.87-vy*w*.16),(ox,oy)])
 elif typ=='watchtower':
  g.rect((x-w*.19,top+h*.26,x+w*.19,y));g.rect((l,top+h*.18,rr,top+h*.42));g.poly([(l-w*.12,top+h*.18),(x,top-h*.1),(rr+w*.12,top+h*.18)])
 elif typ=='saucer':
  g.ellipse((l,top+h*.19,rr,top+h*.58));g.ellipse((x-w*.29,top,x+w*.29,top+h*.55));g.rect((x-w*.08,top+h*.55,x+w*.08,y))
 elif typ=='crane':
  g.poly([(x-w*.19,y),(x-w*.09,top+h*.12),(x+w*.09,top+h*.12),(x+w*.19,y)])
  g.rect((x-w*.5,top+h*.05,x+w*.9,top+h*.12));g.line([(x,top),(x+w*.8,top+h*.07)],max(2,w*.04));g.line([(x,top),(x-w*.39,top+h*.07)],max(2,w*.04));g.line([(x+w*.65,top+h*.1),(x+w*.65,top+h*.62)],2)
 elif typ=='wheel':
  R=w*.48;yc=top+h*.5;g.ellipse((x-R,yc-R,x+R,yc+R));g.ellipse((x-R+w*.08,yc-R+w*.08,x+R-w*.08,yc+R-w*.08),WHITE)
  for j in range(10):
   a=j*math.pi/5;g.line([(x,yc),(x+R*math.cos(a),yc+R*math.sin(a))],max(2,w*.026))
  g.line([(x,yc),(x-w*.27,y)],max(3,w*.045));g.line([(x,yc),(x+w*.27,y)],max(3,w*.045))
 elif typ=='ship':
  g.poly([(l,y-h*.3),(rr,y-h*.3),(x+w*.32,y),(x-w*.35,y)]);g.rect((x-w*.15,top+h*.38,x+w*.22,y-h*.28));g.line([(x-w*.25,top+h*.39),(x-w*.25,top-h*.28)],4);g.line([(x+w*.14,top+h*.38),(x+w*.14,top-h*.03)],3)
 else:g.rect((l,top,rr,y))


def draw_landmark(g, typ, x, y, w, h, r):
 if typ=='tower':
  g.poly([(x-w*.25,y),(x-w*.06,y-h*.9),(x-w*.14,y-h*.9),(x,y-h*1.1),(x+w*.14,y-h*.9),(x+w*.06,y-h*.9),(x+w*.25,y)])
  for yy in [y-h*.68,y-h*.4]:
   ww=w*(.15 + .12*(1-(y-yy)/h));g.rect((x-ww*1.6,yy,x+ww*1.6,yy+h*.035))
  g.line([(x,y-h*1.1),(x,y-h*1.23)],3)
 elif typ=='cathedral':
  building(g,'cathedral',x,y,w,h,r)
  g.poly([(x-w*.12,y-h*.9),(x,y-h*1.22),(x+w*.12,y-h*.9)])
 elif typ=='refinery':
  building(g,'industrial',x,y,w,h*.77,r)
  for dx,sc in [(-.31,1.18),(.05,1.39),(.34,1.04)]:
   xx=x+w*dx;ww=w*.07;g.poly([(xx-ww,y),(xx-ww*.75,y-h*sc),(xx+ww*.75,y-h*sc),(xx+ww,y)])
  for yy in [y-h*.36,y-h*.61]:g.line([(x-w*.55,yy),(x+w*.55,yy)],8)
 elif typ=='viaduct' or typ=='bridge':
  y2=y-h*.42
  g.poly([(x-w*.85,y2),(x+w*.85,y2-h*.15),(x+w*.85,y2+h*.08),(x-w*.85,y2+h*.17)])
  for dx in [-.65,-.22,.25,.69]:
   xx=x+w*dx;g.poly([(xx-w*.075,y2),(xx+w*.075,y2),(xx+w*.13,y),(xx-w*.13,y)])
  if typ=='bridge':
   for xx in [x-w*.39,x+w*.39]:g.rect((xx-w*.035,y2-h*.74,xx+w*.035,y2))
   for i in range(-5,6):
    xx=x+i*w*.115;g.line([(xx,y2),(xx,y2-h*(.29+.32*(1-abs(i)/6)))],max(2,w*.012))
 elif typ=='orbital':
  building(g,'dome',x,y,w*.55,h*.75,r)
  g.ellipse((x-w*.85,y-h*.98,x+w*.85,y-h*.14));g.ellipse((x-w*.74,y-h*.88,x+w*.74,y-h*.24),WHITE)
  g.ellipse((x-w*.11,y-h*.92,x+w*.11,y-h*.78))
 elif typ=='cavegate':
  g.ellipse((x-w*.8,y-h*.8,x+w*.8,y+h*.65))
  g.ellipse((x-w*.49,y-h*.46,x+w*.49,y+h*.38),WHITE)
  g.rect((x-w*.49,y-h*.01,x+w*.49,y+h*.6),WHITE)
  building(g,'gothic',x,y,w*.35,h*.6,r)
 elif typ=='floating':
  for dx,dy,scale in [(-.35,-.09,1.0),(.31,-.45,.8),(.04,.24,.6)]:
   xx=x+w*dx;yy=y+h*dy;ww=w*.57*scale
   g.poly([(xx-ww*.6,yy-h*.3),(xx+ww*.6,yy-h*.3),(xx+ww*.37,yy+h*.04),(xx,yy+h*.3),(xx-ww*.32,yy+h*.04)])
   building(g,'dome',xx,yy-h*.29,ww*.48,h*.5*scale,r)
 elif typ in ['crystal','spire','dome','citadel','arcology','monolith','antenna','pylon','pagoda','stack','lighthouse','terrace','ship','mushroom','windmill','watchtower','wheel','crane']:
  building(g,typ,x,y,w,h,r)
 else:building(g,'tower',x,y,w,h,r)


def ground(g,scene,r,t):
 family=scene['family'];horizon=BASE
 if family in ['coastal','port']:
  g.poly([(-1200,829),(1800,824),(1800,1600),(-1200,1600)])
  for i in range(16):
   xx=r.uniform(-400,1300); yy=r.uniform(800,900);g.line([(xx,yy),(xx+r.uniform(18,85),yy)],r.randint(1,5),WHITE)
 elif family=='floating':
  for j in range(6):
   xx=j*260-440; yy=850+math.sin(j*1.9)*32;g.poly([(xx-185,yy),(xx+150,yy-45),(xx+90,yy+44),(xx-88,yy+67)])
 elif family=='cavern':
  g.rect((-1800,886,1800,1600))
 elif family=='ice':
  pts=[(-1800,820)]; xx=-1800
  while xx<2000:
   pts.append((xx, r.uniform(766,840)));xx+=r.uniform(47,100)
  pts+=[(2000,1600),(-1800,1600)];g.poly(pts)
 elif family in ['cliff','ancient','volcanic']:
  pts=[(-1800,815)];xx=-1800
  while xx<2000:
   pts.append((xx,r.uniform(730,830)));xx+=r.randint(90,170)
  pts.extend([(2000,1600),(-1800,1600)]);g.poly(pts)
 else:
  g.rect((-1800,808,1800,1600))

def skyline(g,scene,seed):
 r=random.Random(seed);fam=scene['family'];types=FAMILY[fam]
 for layer in range(3):
  base= 710+layer*53
  x=-1700
  while x<2000:
   width=r.uniform(46,155) * (1 if layer==0 else 1.12 if layer==1 else 1.27)
   height=r.uniform(80,280)*(0.69 if layer==0 else 1.1 if layer==1 else 1.43)
   typ=r.choice(types)
   if abs(x-scene['hero_x'])<scene['hero_width']*.70 and layer>=1:
    x+=width*.85;continue
   building(g,typ,x,base,width,height,r)
   x+=width*r.uniform(.71,1.18)


def sky(g,scene,t):
 r=random.Random(scene['seed']+77)
 fam=scene['family']; event=scene['event']; hx=scene['hero_x']
 if event=='moon_rise':
  mx=hx-230+t*45;my=194-t*70;R=77
  g.ellipse((mx-R,my-R,mx+R,my+R))
  g.ellipse((mx-R*.75+31,my-R*.80-9,mx+R*.85+31,my+R*.73-9),WHITE)
 if event in ['smoke_rise','flood_rise','dust_storm']:
  for i in range(4 if event=='smoke_rise' else 6):
   bx=hx+[-235,120,385,-490,40,580][i]; by=395-i*40 -t*(80+i*12)
   if event=='smoke_rise':
    for j in range(5):
     xx=bx+math.sin(j*.9+i*1.1+t*2)*27;yy=by-j*44
     rr=22+j*9+t*7
     g.ellipse((xx-rr,yy-rr,xx+rr,yy+rr))
   if event=='dust_storm':
    for j in range(3):
     yy=220+i*48+j*9+t*35;xx=bx-140+t*90
     g.poly([(xx,yy),(xx+35,yy-5),(xx+118,yy+3),(xx+145,yy+8),(xx+65,yy+10)])
   if event=='flood_rise':
    pass
 if event=='searchlights':
  for j in range(3):
   xx=hx+(j-1)*290
   g.poly([(xx,350),(xx+(j-1)*60+t*80,100),(xx+(j-1)*60+t*80+5,100),(xx+8,350)])
 if event=='drone_swarm':
  for j in range(8):
   xx=hx-380+j*115+(t-.5)*230;yy=220+((j*73)%165)+int(math.sin(j+t*4)*20)
   s=r.randint(9,16)
   g.poly([(xx-s*1.8,yy),(xx-s*.48,yy-s*.54),(xx,yy-s*.22),(xx+s*.48,yy-s*.54),(xx+s*1.8,yy),(xx,yy+s*.5)])


def overlay_scene(g,scene,t):
 r=random.Random(scene['seed']+99);fam=scene['family']; hx=scene['hero_x']
 if fam in ['industrial','port','electrical','modular','highway']:
  for j in range(3):
   xx=hx+j*290-480;yy=498+j*33
   g.line([(xx-280,yy+10),(xx+250,yy-40)],max(3,9-j*2))
 if fam in ['highway','vertical_slums','surveillance']:
  for j in range(2):
   x0=hx-750;x1=hx+880;yy=620+j*85
   g.poly([(x0,yy),(x1,yy-18),(x1,yy+22),(x0,yy+35)])
   for i in range(14):
    xx=x0+i*130;g.line([(xx,yy+20),(xx+25,yy+170)],max(5,9-j*2))
 if fam=='cavern':
  g.poly([(-1800,-700),(2100,-700),(2100,90),(1450,210),(1230,45),(1030,190),(830,110),(610,230),(440,80),(300,205),(100,50),(-100,185),(-340,75),(-590,240),(-780,45),(-1800,120)])
  for i in range(7):
   xx=hx+(i-3)*160;g.poly([(xx-70,-100),(xx+64,-100),(xx,210+r.randint(-30,90))])
 if fam=='volcanic':
  g.poly([(hx-1040,735),(hx-710,380),(hx-370,745)])
  g.poly([(hx+500,735),(hx+920,330),(hx+1210,745)])
 if fam=='cliff':
  g.poly([(hx-1100,725),(hx-890,350),(hx-690,445),(hx-510,800)])
  g.poly([(hx+560,780),(hx+800,430),(hx+1040,510),(hx+1370,840)])
 if fam=='alien':
  for j in range(12):
   xx=hx+(j-5)*95;g.poly([(xx-23,840),(xx+4,490-((j*53)%220)),(xx+27,840)])
 if fam=='organic':
  for j in range(9):
   xx=hx-680+j*185;yy=710;rj=25+(j*7)%43
   building(g,'mushroom',xx,yy,70+rj,110+rj*2,r)
 if fam=='coastal' and scene['event']=='flood_rise':
  for j in range(6):
   xx=hx-700+j*230;yy=760-t*36+j%2*9
   g.line([(xx,yy),(xx+150,yy-7)],max(3,int(7+t*5)))


def foreground(g,scene,seed,t):
 r=random.Random(seed+412);fam=scene['family']
 for side in (-1,1):
  bx=scene['hero_x']+side*650
  for j in range(3):
   x=bx+side*j*105; typ=r.choice(FAMILY[fam]);w=r.uniform(100,190);h=r.uniform(180,420)
   building(g,typ,x,900,w,h,r)
 if fam in ['industrial','ruined_europe','gothic','vertical_slums','surveillance','cavern']:
  for j in range(3):
   xx=scene['hero_x']+(j-1)*540
   g.line([(xx,20),(xx+80,940)],r.randint(3,5))
 if fam in ['coastal','port','floating']:
  for j in range(4):
   xx=scene['hero_x']-700+j*440
   g.poly([(xx-70,933),(xx-5,832),(xx+19,940)])

def render(scene,idx):
 phases=[
  {'zoom':.73,'cam_dx':-136,'cam_y':465,'t':0.0,'label':'ESTABLISH','shot':'establishing_wide'},
  {'zoom':.97,'cam_dx':16,'cam_y':468,'t':.5,'label':'APPROACH','shot':'medium_reveal'},
  {'zoom':1.23,'cam_dx':137,'cam_y':430,'t':1.0,'label':'REVEAL','shot':'close_climax'}]
 ph=phases[idx];seed=scene['seed'];r=random.Random(seed+55)
 im=Image.new('L',(W,H),WHITE);d=ImageDraw.Draw(im)
 g=DrawWorld(d,scene['hero_x']+ph['cam_dx']*(1 if scene['flip']==1 else -1),ph['cam_y'],ph['zoom'])
 sky(g,scene,ph['t'])
 skyline(g,scene,seed)
 draw_landmark(g,scene['hero'],scene['hero_x'],790,scene['hero_width'],scene['hero_height'],r)
 overlay_scene(g,scene,ph['t'])
 ground(g,scene,r,ph['t'])
 foreground(g,scene,seed,ph['t'])
 if scene['family'] in ['cavern']:
  g.poly([(-1600,950),(-1600,1300),(2000,1300),(2000,915),(scene['hero_x']+390,950),(scene['hero_x']+110,858),(scene['hero_x']-120,935),(scene['hero_x']-360,870)])
 if scene['family'] in ['floating']:
  pass
 im=im.point(lambda p: 255 if p>=128 else 0,mode='L')
 return im,ph


def main():
 (OUT/'images').mkdir(parents=True,exist_ok=True)
 rows=[];cities=[]
 order=list(range(len(SCENES)))
 rng=random.Random(20261025);rng.shuffle(order)
 test=set(order[:4]);val=set(order[4:10])
 for n,(slug,fam,hero,event,title) in enumerate(SCENES):
  seed=420100+n*1337
  r=random.Random(seed)
  scene={'scene_id':f'city_{n+1:03d}_{slug}','name':title,'family':fam,'hero':hero,'event':event,
   'seed':seed,'hero_x':r.randint(390,550),'hero_width':r.randint(130,260),'hero_height':r.randint(290,485),
   'flip':r.choice([-1,1])}
  split='test' if n in test else 'val' if n in val else 'train'
  scene['split']=split
  cities.append(scene)
  for frame in range(3):
   im,ph=render(scene,frame)
   fn=f"{scene['scene_id']}__kf{frame+1:02d}.png"
   p=OUT/'images'/fn;im.save(p,optimize=True)
   rows.append({'file':f'images/{fn}','scene_id':scene['scene_id'],'scene_title':title,
    'family':fam,'hero':hero,'event':event,'split':split,'keyframe':frame+1,'beat':ph['label'],
    'shot':ph['shot'],'camera_zoom':ph['zoom'],'camera_offset_x':ph['cam_dx']*scene['flip'],
    'camera_world_y':ph['cam_y'],'time_normalized':ph['t'],
    'width':W,'height':H,'pixel_values':[0,255],'foreground':0,'background':255,
    'seed':seed,'black_pixel_fraction':round(sum(1 for x in im.getdata() if x==0)/(W*H),4)})
  print(n+1,title,split,flush=True)
 with (OUT/'manifest.jsonl').open('w') as f:
  for row in rows:f.write(json.dumps(row,ensure_ascii=False)+'\n')
 with (OUT/'cities.json').open('w') as f:json.dump(cities,f,indent=2,ensure_ascii=False)
 with (OUT/'dataset.csv').open('w',newline='') as f:
  w=csv.DictWriter(f,fieldnames=[x for x in rows[0] if x!='pixel_values']);w.writeheader();w.writerows([{k:v for k,v in row.items() if k!='pixel_values'} for row in rows])
 try: font=ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',21)
 except:font=ImageFont.load_default()
 cover=None
 for page in range(6):
  csc=cities[page*6:(page+1)*6]
  tw,th=198,352;pad=14;header=40;label=38
  sw=pad*4+tw*3;sh=pad+len(csc)*(th+label+pad)
  sheet=Image.new('RGB',(sw,sh),'#e5e5e5');sd=ImageDraw.Draw(sheet)
  for j,sc in enumerate(csc):
   yy=pad+j*(th+label+pad)
   sd.text((pad,yy),f'{page*6+j+1:02d}  {sc["name"]}  [{sc["family"]}]',font=font,fill='#111111')
   yy+=label
   for frame in range(3):
    im=Image.open(OUT/'images'/f"{sc['scene_id']}__kf{frame+1:02d}.png")
    im=im.resize((tw,th),Image.Resampling.NEAREST)
    xx=pad+frame*(tw+pad)
    sheet.paste(im,(xx,yy))
    sd.rectangle((xx,yy,xx+tw-1,yy+th-1),outline='#888888',width=1)
  sheet.save(OUT/f'contact_sheet_{page+1:02d}.png',optimize=True)
  if page==0:cover=sheet.copy()
 cover.save('/mnt/data/silhouette_pack_preview.png')
 readme=f'''# City Silhouette Keyframes · Binary Dataset v1

36 coherent city sequences × 3 compositional keyframes = 108 images.

- Resolution: {W} × {H} px, 9:16 portrait.
- `images/`: individual grayscale PNGs with strictly two values: 0 (black silhouettes) and 255 (white background).
- `manifest.jsonl`: one label row per frame, including camera progression, cinematic beat, architectural family, event, seeds, split and black-pixel occupancy.
- `cities.json`: scene-level parameters.
- `dataset.csv`: flat index for model training and pipeline validation.
- `contact_sheet_01.png`…`contact_sheet_06.png`: 6-city previews, left to right K1/K2/K3.
- `create_silhouettes.py`: procedural source to reproduce or extend the dataset.

## Keyframes

- K1 `ESTABLISH`: wide shot, introduces the silhouette of the urban environment.
- K2 `APPROACH`: camera moves closer, hero object develops visual prominence.
- K3 `REVEAL`: closer, asymmetrical composition with progressive events (smoke, drones, sky, etc.).

All 3 frames of a sequence share exactly the same procedural city seed and architectural structures. Changes derive from camera transform and procedural event time, not independently regenerated imagery.

## Train / validation / test

- Train: {sum(c['split']=='train' for c in cities)} cities = {sum(c['split']=='train' for c in cities)*3} frames.
- Validation: {sum(c['split']=='val' for c in cities)} cities = {sum(c['split']=='val' for c in cities)*3} frames.
- Test: {sum(c['split']=='test' for c in cities)} cities = {sum(c['split']=='test' for c in cities)*3} frames.

Split grouping is by *city sequence*, not frame. This prevents leakage of visually similar adjacent keyframes between train and validation. However this small procedural dataset is suitable for pipeline smoke tests, constrained compositional learning experiments and validation of representation, not as a sufficient dataset for training a robust general-purpose generative vision model.

## Constraints and limitations

These are 2D composition masks, not depth maps, instance masks, segmentation masks, camera-calibrated 3D reconstructions or physically realistic animation keyframes. Overlapping shapes can merge into single regions. Motion between the 3 poses is not an actual motion field. If you want full 3D reconstruction, you need additional conditioning (e.g., depth, instance IDs, scene graph, landmark anchors) and a procedural-to-Blender translation layer.

## Reproduction

`python create_silhouettes.py`

Install requirements: `pip install pillow`. The procedural source generates the files in `/mnt/data/silhouette_keyframes` by default; adjust `OUT` for local use.
'''
 (OUT/'README.md').write_text(readme)
 import shutil
 shutil.copy('/mnt/data/create_silhouettes.py',OUT/'create_silhouettes.py')
 zip_path=Path('/mnt/data/city_silhouette_keyframes_36x3.zip')
 with zipfile.ZipFile(zip_path,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
  for f in sorted(OUT.rglob('*')):
   if f.is_file():z.write(f,arcname=str(f.relative_to(OUT)))
 assert len(rows)==108
 vals=set()
 for row in rows:
  im=Image.open(OUT/row['file']);vals|=set(im.getdata())
 assert vals=={0,255},vals
 print('DONE',zip_path,'size_MB',round(zip_path.stat().st_size/1e6,2),'pixels',vals)

if __name__=='__main__':main()

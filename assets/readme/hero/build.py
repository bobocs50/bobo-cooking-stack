"""Sea, foam, type and motion around the traced layers. python build.py <work folder> (needs numpy, scipy, Pillow, fontTools, brotli, uharfbuzz)"""
import sys,io,base64,pathlib,numpy as np
from PIL import Image
from scipy import ndimage as nd
W=pathlib.Path(sys.argv[1]);sys.path.insert(0,str(W/'pylib'));HERE=pathlib.Path(__file__).parent
from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
import uharfbuzz as hb
FW,FH,T=900,520,14;SWELL=7
SP,CP=.72,.694
sm=lambda a,b,v:(lambda t:t*t*(3-2*t))(np.clip((v-a)/(b-a),0,1))
def uri(im,q=80,aq=90):
    o=io.BytesIO();im.save(o,'WEBP',quality=q,alpha_quality=aq,method=6);print(f'  {im.size} {o.tell()/1e3:.0f} KB');return 'data:image/webp;base64,'+base64.b64encode(o.getvalue()).decode()
def rgba(rgb,a):return Image.fromarray((np.dstack([np.broadcast_to(np.asarray(rgb,float).reshape((1,1,3)) if np.ndim(rgb)<3 else rgb,a.shape+(3,)),a]).clip(0,1)*255+.5).astype('u1'),'RGBA')
def spectrum(w,h,px,fn,seed,t=0):   # noise that repeats in both directions; w,h in units, px pixels per unit; fn(kx,kz) amplitude
    n,m=int(w*px),int(h*px);r=np.random.default_rng(seed);f=np.fft.fft2(r.standard_normal((m,n)))
    kx=np.fft.fftfreq(n,1/px)[None]*2*np.pi;kz=np.fft.fftfreq(m,SP/px)[:,None]*2*np.pi
    F=f*fn(kx,kz);F[0,0]=0
    if t:   # each wave runs at its own speed, rounded so that all of them close after one loop
        k=np.hypot(kx,kz);o=np.round(np.sqrt(55*k)*SWELL/2/np.pi)*2*np.pi;F=F*np.exp(-1j*o*t*np.sign(kx+.6*kz+1e-6))
    a=np.fft.ifft2(F).real;s=a.std()
    return a/s,np.fft.ifft2(1j*kx*F).real/s,np.fft.ifft2(1j*kz*F).real/s
def waves(lo,hi,dx,dz,sp):
    def f(kx,kz):
        k=np.hypot(kx,kz)+1e-9;l=2*np.pi/k;c=np.abs(kx*dx+kz*dz)/k
        return np.exp(-(lo/l)**4)*k**-sp*np.exp(-(l/hi)**2)*(.12+c**2)
    return f
# --- the sea -------------------------------------------------------------
SW=840;px=2
def ocean(t):
 h,sx,sz=spectrum(SW,FH,px,waves(3.2,60,.8,.6,1.9),3,t)
 h2,tx,tz=spectrum(SW,FH,px,waves(60,300,.5,.85,1.4),4,t)
 k=.26/np.hypot(sx,sz).std()*.62;nx,nz=-(sx*k+tx*.9),-(sz*k+tz*.9);ny=np.ones_like(nx);l=np.sqrt(nx*nx+nz*nz+1);nx,nz,ny=nx/l,nz/l,ny/l
 V=np.array([0,SP,CP]);c=np.clip(ny*V[1]+nz*V[2],0,1);F=.02+.98*(1-c)**5
 ry=2*c*ny-V[1];rx=2*c*nx;rz=2*c*nz-V[2]
 sky=np.array([.60,.82,1.])+(np.array([.10,.36,.88])-np.array([.60,.82,1.]))*np.clip(ry,0,1)[...,None]**.6
 S=np.array([-.70,.60,-.42]);S/=np.linalg.norm(S)
 lit=np.clip(nx*S[0]+ny*S[1]+nz*S[2],0,1)
 crest=sm(-.5,2.4,h+.55*h2+1.3*(nz*CP))
 body=np.array([0.,.085,.36])+(np.array([.0,.36,.66])-np.array([0.,.085,.36]))*crest[...,None]
 col=body*(.45+.95*lit[...,None])+sky*(F*1.9)[...,None]
 return Image.fromarray(((col.clip(0,1)**(1/2.2))*255).astype('u1'))
seas=[ocean(j/3) for j in range(3)]
# glitter: small facets that catch the sun; a second layer at another speed, so the water never repeats
GW=700
g,gx,gz=spectrum(GW,FH,px,waves(2.6,15,.6,.8,1.1),8);e,_,_=spectrum(GW,FH,px,waves(50,220,.9,.4,1.),9)
gl=sm(2.35,3.1,g+.55*e)
soft=sm(.7,3.2,spectrum(GW,FH,px,waves(16,70,.3,.95,1.5),10)[0]+.3*e)
glit=rgba([1,1,1],np.maximum(gl*.95,soft*.17))
twk=rgba([1,1,1],np.roll(gl[::-1],(200,300),(0,1))*.95)
# a long cross swell that runs down to the left, light on its crests and dark in its troughs
cs=spectrum(FW,FH,.6,waves(45,170,-.35,.95,1.2),12)[0]
swell=rgba(np.where((cs>0)[...,None],np.array([.25,.80,.95]),np.array([0.,.04,.26])),np.clip(np.abs(cs)-.25,0,2)*.17)
# --- foam ----------------------------------------------------------------
def lace(seed,s):
    a=spectrum(SW,FH,px,lambda kx,kz:np.exp(-((np.hypot(kx*1.5,kz*.8)*s)**2)/2)*1.,seed)[0];b=spectrum(SW,FH,px,lambda kx,kz:np.exp(-((np.hypot(kx*1.5,kz*.8)*s*.45)**2)/2),seed+1)[0]
    return np.maximum(sm(.50,.08,np.abs(a)),.85*sm(.42,.04,np.abs(b)))
foam=np.maximum(lace(21,4.2),.9*sm(.6,1.6,spectrum(SW,FH,px,lambda kx,kz:np.exp(-((np.hypot(kx*1.4,kz*.8)*2.2)**2)/2),30)[0]))
foam2=rgba([.96,.995,1.],np.roll(foam[::-1],(310,420),(0,1)));foam=rgba([.96,.995,1.],foam)
# --- placing -------------------------------------------------------------
EX,EY=224,345                         # where the egg's middle sits
TUG=[(600,196),(650,284),(650,372),(600,460)];YAW=[.27,.09,-.09,-.27];TW=110   # four tugs, one per skill, on the same arc as before, 88 apart
NAMES=['glendonize','grilling','whiteboard','firstboat']
CA,CB=np.array([176.,14.,-158.]),np.array([196.,15.,160.])
def scr(p):return EX+p[0],EY+p[2]*SP-p[1]*CP
hook=[scr(CA+(CB-CA)*((i+.5)/len(TUG))+np.array([4,3,0])) for i in range(len(TUG))]   # the ropes sit evenly along the beam
K=2;gy,gx2=np.mgrid[0:FH*K,0:FW*K];PX,PY=(gx2+.5)/K,(gy+.5)/K
def put(im,cx,cy,w):
    hgt=w*im.height/im.width;im=im.resize((round(w*K),round(hgt*K)),Image.LANCZOS);o=Image.new(im.mode,(FW*K,FH*K),0 if im.mode!='L' else 255);o.paste(im,(round((cx-w/2)*K),round((cy-hgt/2)*K)));return o
egg=Image.open(W/'egg.png')
EA=np.asarray(put(egg.getchannel('A'),EX,EY,660).convert('L'),float)/255
pad=Image.new('L',egg.size,0);pad.paste(egg.getchannel('A'));big=Image.new('L',(FW*K,FH*K),0);t=pad.resize((660*K,520*K));big.paste(t,(round((EX-330)*K),round((EY-260)*K)));EA=np.clip(np.asarray(big,float)/255/.6,0,1)   # the thin white lets the water through; here it counts as solid
shade=Image.new('L',(FW*K,FH*K),255);shade.paste(Image.open(W/'eggshade.png').convert('L').resize((660*K,520*K),Image.LANCZOS),(round((EX-330)*K),round((EY-260)*K)));shade=1-np.asarray(shade,float)/255
out=nd.distance_transform_edt(EA<.5)/K
# what the egg does to the water below it: light through the shallows, a shadow, a wet white line
glow=.62*np.exp(-out/17)+.42*np.exp(-out/52)
shl=rgba([.16,.86,.90],glow);sha=rgba([0,.05,.20],nd.gaussian_filter(shade,1.5)*.62*(EA<.5))
under=Image.alpha_composite(shl,sha)
def smear(src,decay,spread):      # foam is left behind: carry it to the left while it fades and widens
    o=src.copy();f=np.exp(-1/(decay*K));row=src[:,-1].copy()
    for x in range(FW*K-1,-1,-1):
        row=row*f
        if x%6==0:row=nd.gaussian_filter1d(row,spread)
        row=np.maximum(row,src[:,x]);o[:,x]=row
    return o
edge=np.exp(-((out-1.5)/3.2)**2)*(EA<.6)
m=np.maximum(np.exp(-out/5.5),.55*np.exp(-out/15))*(.62+.38*sm(EX-100,EX+260,PX))
wake=smear(edge*.75,130,1.0)
m=np.maximum(m,wake*.85)
churn=np.zeros_like(m)
for (bx,by),yw in zip(TUG,YAW):
    s=TW/2.8;dx=bx+.95*s-PX;dy=(PY-by)/SP
    w0=.34*s*np.clip(dx/(.6*s),0,1)**.6
    arm=np.where(dx>0,w0+.20*dx,1e3);A=np.exp(-((np.abs(dy)-arm)/(2.6+.05*np.clip(dx,0,None)))**2)*np.exp(-np.clip(dx-60,0,None)/80)*(dx>0)
    st=dx-1.95*s;C=np.exp(-(dy/(.30*s+.05*np.clip(st,0,None)))**2)*np.exp(-np.clip(st-25,0,None)/75)*sm(-8,4,st)
    m=np.maximum(m,np.maximum(A,C));churn=np.maximum(churn,np.maximum(A*np.exp(-np.clip(dx-30,0,None)/60),.9*C*np.exp(-np.clip(st,0,None)/55)))
mask=Image.fromarray((np.clip(m*(EA<.5),0,1)*255).astype('u1'));mask=mask.resize((FW,FH),Image.LANCZOS)
line=rgba([1,1,1],np.maximum(.75*np.exp(-((out-.8)/1.5)**2)*(EA<.6),0))
ring=rgba([1,1,1],np.maximum(.78*np.exp(-((out-1.8)/1.9)**2),.42*np.exp(-((out-7+1.5*np.sin(PX/17)+1.5*np.sin(PY/11))/2.6)**2))*(EA<.6))
ring2=rgba([.9,1,1],.55*np.exp(-((out-14+2.5*np.sin(PX/23+1)+2*np.sin(PY/13))/3.4)**2)*(EA<.6))
# boats' shadows join the same still layer
bs=np.zeros((FH*K,FW*K))
for i,(bx,by) in enumerate(TUG):
    im=Image.open(W/f'tugshade{i}.png').convert('L');w=TW*1.5;im=im.resize((round(w*K),round(w*.75*K)),Image.LANCZOS);o=Image.new('L',(FW*K,FH*K),255);o.paste(im,(round((bx+.3*TW/2.8-w/2)*K),round((by-w*.375)*K)))
    bs=np.maximum(bs,1-np.asarray(o,float)/255)
under=Image.alpha_composite(under,rgba([0,.04,.17],bs*.5));under=Image.alpha_composite(under,rgba([.93,.99,1.],churn*.72))
# --- the yolk trembles: a soft patch of the same picture over itself ------
iy,ix=np.mgrid[0:1040,0:1320]/2.;YX,YY=330-22,260-10*SP-7*CP
q=np.hypot((ix-YX)/122,(iy-YY+12)/92);pa=sm(1.12,.97,q)
yo=np.asarray(egg,float)/255;patch=rgba(yo[...,:3],pa);x0,y0,x1,y1=2*int(YX-140),2*int(YY-122),2*int(YX+140),2*int(YY+98);patch=patch.crop((x0,y0,x1,y1))
# --- type ----------------------------------------------------------------
def face(wght,opsz,wdth):
    f=TTFont(W/'node_modules/@fontsource-variable/bricolage-grotesque/files/bricolage-grotesque-latin-standard-normal.woff2');f=instantiateVariableFont(f,{'wght':wght,'opsz':opsz,'wdth':wdth});f.flavor=None;b=io.BytesIO();f.save(b);return f,hb.Font(hb.Face(b.getvalue()))
def text(s,size,x,y,fc,track=0,anchor=0):
    f,hf=fc;b=hb.Buffer();b.add_str(s);b.guess_segment_properties();hb.shape(hf,b);k=size/f['head'].unitsPerEm;gs=f.getGlyphSet();o=f.getGlyphOrder();cx=0;pen=SVGPathPen(gs,lambda v:f'{v:.2f}'.rstrip('0').rstrip('.'))
    wd=sum(p.x_advance*k+track for p in b.glyph_positions)-track;x-=wd*anchor
    for i,p in zip(b.glyph_infos,b.glyph_positions):gs[o[i.codepoint]].draw(TransformPen(pen,(k,0,0,-k,x+cx+p.x_offset*k,y)));cx+=p.x_advance*k+track
    print(f'  {s}: {wd:.0f} wide');return pen.getCommands()
big_=face(720,96,100);mid=face(500,24,100);lab=face(700,24,100)
title=text('bobo-cooking-stack',80,40,90,big_,-2.2);tag=text('The only way to use agents.',32,44,132,mid,-.2)
labels=[text(n,27,bx+50,by+6,lab,-.1) for n,(bx,by) in zip(NAMES,TUG)]
# --- svg -----------------------------------------------------------------
N=lambda v:f'{v:.1f}'.rstrip('0').rstrip('.')
def pan(u,w,cls,extra='',id=None):
    id=id or cls
    n=int(np.ceil(FW/w))+1;return f'<g class="{cls}"{extra}><image id="{id}i" width="{w}" height="{FH}" preserveAspectRatio="none" href="{u}"/>'+''.join(f'<use href="#{id}i" x="{w*i}"/>' for i in range(1,n))+'</g>'
S=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {FW} {FH}" width="{FW}" height="{FH}" role="img" aria-label="bobo-cooking-stack. The only way to use agents. glendonize, grilling, whiteboard, firstboat"><title>bobo-cooking-stack: The only way to use agents.</title>']
css=f'''@keyframes a{{to{{transform:translateX(-{SW}px)}}}}@keyframes b{{to{{transform:translateX(-{GW}px)}}}}
.s,.f{{animation:a {T}s linear infinite}}.g{{animation:b {T}s linear infinite}}
@keyframes sb{{0%,66.67%,100%{{opacity:0}}33.33%,66.6%{{opacity:1}}}}@keyframes sc{{0%,33.33%,100%{{opacity:0}}66.67%{{opacity:1}}}}
.sb{{animation:sb {SWELL}s linear infinite}}.sc{{animation:sc {SWELL}s linear infinite}}
@keyframes w{{to{{transform:translate(-{FW}px,{FH}px)}}}}.w{{animation:w {T}s linear infinite}}
@keyframes o{{0%,100%{{opacity:1}}50%{{opacity:.12}}}}.o{{animation:o 3.5s ease-in-out infinite}}.o2{{animation:o 3.5s ease-in-out -1.75s infinite}}.o3{{animation:o 7s ease-in-out infinite}}.o4{{animation:o 7s ease-in-out -3.5s infinite}}
@keyframes e{{0%,100%{{transform:rotate(-.42deg)}}50%{{transform:rotate(.42deg)}}}}.e{{animation:e 7s ease-in-out infinite;transform-origin:625px 328px}}
@keyframes y{{0%,100%{{transform:scale(1,1)}}25%{{transform:scale(1.014,.984) skewX(.7deg)}}50%{{transform:scale(.995,1.006) skewX(0deg)}}75%{{transform:scale(1.012,.987) skewX(-.7deg)}}}}
.y{{animation:y 2.8s ease-in-out infinite;transform-origin:{N(EX-22)}px {N(EY+40)}px}}
@keyframes t{{0%,100%{{transform:translateY(-1.3px) rotate(-1.5deg)}}50%{{transform:translateY(1.3px) rotate(1.5deg)}}}}.t{{animation:t 3.5s ease-in-out infinite;transform-box:fill-box;transform-origin:50% 75%}}
@keyframes p{{0%{{transform:translate(0,0) scale(.3);opacity:0}}8%{{opacity:1}}45%{{opacity:.75}}100%{{transform:translate(-70px,-20px) scale(1.9);opacity:0}}}}.p{{animation:p 2.8s linear infinite}}
@media (prefers-reduced-motion:reduce){{*{{animation-play-state:paused!important}}}}'''
S.append(f'<style>{css}</style><defs><clipPath id="c"><rect width="{FW}" height="{FH}" rx="14"/></clipPath><mask id="m" maskUnits="userSpaceOnUse" x="0" y="0" width="{FW}" height="{FH}"><image width="{FW}" height="{FH}" href="{uri(mask,82)}"/></mask>'
 f'<linearGradient id="d" x2="0" y2="1"><stop offset="0" stop-color="#04185c" stop-opacity=".78"/><stop offset=".3" stop-color="#05308f" stop-opacity=".42"/><stop offset=".62" stop-color="#0a6fd0" stop-opacity="0"/><stop offset="1" stop-color="#19c3e6" stop-opacity=".30"/></linearGradient>'
 f'<radialGradient id="q"><stop offset="0" stop-color="#fff" stop-opacity="1"/><stop offset=".5" stop-color="#fff" stop-opacity=".72"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient>'
 f'</defs><g clip-path="url(#c)">')
S.append('<g class="s">'+''.join(f'<g class="{c}"><image id="{c}i" width="{SW}" height="{FH}" preserveAspectRatio="none" href="{uri(im,70)}"/><use href="#{c}i" x="{SW}"/><use href="#{c}i" x="{2*SW}"/></g>' for c,im in zip(('sa','sb','sc'),seas))+'</g>')
S.append(f'<g class="w"><image id="wi" y="-{FH}" width="{FW}" height="{FH}" preserveAspectRatio="none" href="{uri(swell,70,70)}"/><use href="#wi" x="{FW}"/><use href="#wi" y="{FH}"/><use href="#wi" x="{FW}" y="{FH}"/></g>');S.append(f'<rect width="{FW}" height="{FH}" fill="url(#d)"/>');
quiet=np.ones((FH,FW));YY_,XX_=np.mgrid[0:FH,0:FW]
for x0_,y0_,x1_,y1_ in [(40,26,710,138)]+[(bx+53,by-14,bx+198,by+12) for bx,by in TUG]:
    quiet*=1-np.exp(-(np.hypot(np.clip(np.maximum(x0_-XX_,XX_-x1_),0,None),np.clip(np.maximum(y0_-YY_,YY_-y1_),0,None))/11)**2)*.93
S.append(f'<mask id="k" maskUnits="userSpaceOnUse" x="0" y="0" width="{FW}" height="{FH}"><image width="{FW}" height="{FH}" href="{uri(Image.fromarray((quiet*255).astype("u1")),80)}"/></mask><g mask="url(#k)">'+'<g class="o3">'+pan(uri(glit,60,72),GW,'g')+'</g><g class="o4">'+pan(uri(twk,60,72),GW,'g','','h')+'</g></g>')
S.append(f'<image width="{FW}" height="{FH}" href="{uri(under,82,88)}"/>')
S.append(f'<g mask="url(#m)"><g class="o">{pan(uri(foam,60,80),SW,"f")}</g><g class="o2">{pan(uri(foam2,60,80),SW,"f","","f2")}</g></g>')
S.append('<g class="e">'+''.join(f'<g class="{c}"><image width="{FW}" height="{FH}" href="{uri(im,60,80)}"/></g>' for c,im in (('o',ring),('o2',ring2))))
eim=egg.copy();S.append(f'<image x="{EX-330}" y="{EY-260}" width="660" height="520" href="{uri(eim,88,95)}"/>')
S.append(f'<g class="y"><image x="{EX-330+x0/2}" y="{EY-260+y0/2}" width="{(x1-x0)/2}" height="{(y1-y0)/2}" href="{uri(patch,90,92)}"/></g>')
for i,((bx,by),(hx,hy)) in enumerate(zip(TUG,hook)):
    s=TW/2.8;c_,s_=np.cos(YAW[i]),np.sin(YAW[i]);lx=-.58*s;ex,ey=bx+lx*c_,by-lx*s_*SP*1.-.33*s*CP
    mx,my=(hx+ex)/2,(hy+ey)/2+11;d=f'M{N(hx)} {N(hy)}Q{N(mx)} {N(my)} {N(ex)} {N(ey)}'
    S.append(f'<path d="M{N(hx+6)} {N(hy+16)}Q{N(mx+3)} {N(my+9)} {N(ex+3)} {N(ey+12)}" fill="none" stroke="#02163f" stroke-opacity=".28" stroke-width="2"/>')
    S.append(f'<g fill="none" stroke-linecap="round"><path d="{d}" stroke="#6b4a24" stroke-width="2.7"/><path d="{d}" stroke="#f3dca8" stroke-width="1.7" stroke-dasharray="2.6 1.1" stroke-linecap="butt"/></g>')
S.append('</g>')
for i,(bx,by) in enumerate(TUG):
    s=TW/2.8;c_,s_=np.cos(YAW[i]),np.sin(YAW[i])
    im=Image.open(W/f'tug{i}.png').resize((TW*3,round(TW*2.25)),Image.LANCZOS);hg=TW*.75
    fx,fy=-.2*s,-.95*s*CP
    S.append(f'<g class="t" style="animation-delay:-{i*1.3%3.5:.1f}s"><image x="{bx-TW/2}" y="{N(by-.3*s-hg/2)}" width="{TW}" height="{N(hg)}" href="{uri(im,88,95)}"/></g>')
    S.append(f'<g transform="translate({N(bx+fx*c_-2)} {N(by-fx*s_*SP+fy)})">'+''.join(f'<circle class="p" r="12" fill="url(#q)" style="animation-delay:-{j*.7+i*.23:.2f}s"/>' for j in range(4))+'</g>')
S.append(f'<g fill="#03124a" fill-opacity=".5" transform="translate(0 2)">'+''.join(f'<path d="{l}"/>' for l in labels)+f'</g><g fill="#fff"><path d="{title}"/><path d="{tag}"/>'+''.join(f'<path d="{l}"/>' for l in labels)+'</g></g></svg>')
o=''.join(S);(HERE/'banner.svg').write_text(o,encoding='utf8');print(f'banner.svg {len(o)/1e6:.2f} MB')

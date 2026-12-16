"""Grows the fried egg: a height map and a colour map for trace.html. python egg.py <work folder>"""
import sys,numpy as np
from scipy import ndimage as nd
N=1500;HS=660.;u=HS/N;rng=np.random.default_rng(11)
y,x=np.mgrid[0:N,0:N];X=(x+.5)*u-HS/2;Z=(y+.5)*u-HS/2
def noise(scale,seed):
    r=np.random.default_rng(seed);f=nd.gaussian_filter(r.standard_normal((N,N)),scale/u,mode='wrap');return f/f.std()
sm=lambda a,b,v:(lambda t:t*t*(3-2*t))(np.clip((v-a)/(b-a),0,1))
th=np.arctan2(Z,X);r=np.hypot(X,Z)
out=270+13*np.cos(2*th+.2)+9*np.cos(3*th+2.6)+6*np.cos(5*th+3.6)+3*np.cos(7*th+2.2)+3*np.cos(11*th+1)
g=out-r+noise(9,1)*2.6+noise(3.,2)*2.3+noise(1.2,14)*.9
r0=nd.distance_transform_edt(g>0)*u
g=np.where((r0>2.2)&(r0<19)&(noise(1.7,15)+.35*noise(5,16)>1.62+.05*r0),-1,g)   # the lace is full of small holes
d=nd.distance_transform_edt(g>0)*u
rim=sm(40,3,r0+noise(8,3)*6)                       # the crisp lace at the edge
h=1.6+4.6*(1-np.exp(-d/5.))+1.6*np.exp(-((r0-9)/6)**2)+1.5*noise(5,17)*sm(26,3,r0)   # a lip that curls up
yr=np.hypot(X+22,(Z+10)*1.04)
h+=10*sm(225,118,yr+noise(26,4)*13)+4*sm(150,100,yr)
h+=(noise(34,5)*2.2+noise(13,6)*.9)*sm(0,30,d)+noise(2.4,7)*1.1*rim+noise(1.1,8)*.5*rim
brown=rim*np.clip(.80+.28*noise(6,9)+.16*noise(1.8,10),0,1)
for k in range(210):                              # blisters, most of them near the edge
    for _ in range(40):
        i,j=rng.integers(60,N-60,2)
        if d[i,j]>7 and yr[i,j]>122 and (d[i,j]<50 or rng.random()<.07):break
    R=2.+9*rng.random()**2.6*(1.5 if rng.random()<.3 else 1);n=int(R*1.5/u)
    a,b=slice(max(i-n,0),i+n),slice(max(j-n,0),j+n);q=np.hypot(X[a,b]-X[i,j],Z[a,b]-Z[i,j])/R
    h[a,b]+=np.where(d[a,b]>0,1,0)*R*.42*np.sqrt(np.clip(1-q*q,0,1));
    if d[i,j]<45:brown[a,b]=np.maximum(brown[a,b],rng.uniform(.05,.62)*np.exp(-((q-1)/.3)**2))
for k in range(26):                               # holes in the lace
    for _ in range(60):
        i,j=rng.integers(60,N-60,2)
        if 8<r0[i,j]<22:break
    R=rng.uniform(1.5,4.);q=np.hypot(X-X[i,j],Z-Z[i,j])/R;h=np.where(q<1,-2,h);brown=np.maximum(brown,np.exp(-((q-1.1)/.35)**2))
pep=np.zeros((N,N))
for k in range(95):                               # pepper
    i,j=rng.integers(100,N-100,2)
    if d[i,j]<30 or yr[i,j]<112:continue
    R=rng.uniform(.8,2.3);q=np.hypot(X-X[i,j],(Z-Z[i,j])*rng.uniform(.7,1.4))/R;m=sm(1.1,.7,q);pep=np.maximum(pep,m);h+=m*R*.8
h=np.where(g>0,h,-2)
mix=lambda a,b,t:a+(b-a)*t[...,None]
c=np.ones((N,N,3))*[.93,.925,.895]
c=mix(c,np.array([1.,.86,.62]),sm(62,10,d+noise(12,12)*8)*.55)
c=mix(c,np.array([.80,.36,.07]),sm(.25,.65,brown));c=mix(c,np.array([.27,.07,.012]),sm(.62,1,brown))
c=mix(c,np.array([1.,.80,.42]),.5*sm(122,101,yr))
c=mix(c,np.array([.03,.022,.018]),pep)
H=np.zeros((N,N,4),'f4');H[...,0]=h;H[...,1]=np.clip(np.maximum(sm(0,36,r0+noise(10,18)*5),sm(.3,.75,brown)*.9),0,1);A=np.ones((N,N,4),'f4');A[...,:3]=c;A[...,3]=1-.75*np.maximum(pep,sm(.4,.8,brown))
w=sys.argv[1];H.tofile(w+'/h.bin');A.tofile(w+'/a.bin')

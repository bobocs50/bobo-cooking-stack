"""Makes the banner smaller: python shrink.py <banner.svg from build.py> <out.svg>
The two big foam pictures (1680x1040) are re-encoded at WebP quality 40 / alpha 25, the others at 70 / 60; no visible loss. 3.6 MB -> 1.8 MB."""
import sys,re,io,base64
from PIL import Image
src,dst=sys.argv[1:3]
def f(m):
    b=base64.b64decode(m.group(2));big=len(b)>500000
    o=io.BytesIO();Image.open(io.BytesIO(b)).save(o,'WEBP',quality=40 if big else 70,alpha_quality=25 if big else 60,method=6)
    n=o.getvalue();return m.group(1)+base64.b64encode(n if len(n)<len(b) else b).decode()
out=re.sub(r'(href="data:image/webp;base64,)([A-Za-z0-9+/=]+)',f,open(src).read())
open(dst,'w').write(out);print(len(out)/1e6,'MB')

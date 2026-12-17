"""Path traces the layers. python shots.py <work folder> <quality 0.1 to 1> [names]"""
import sys,base64,pathlib,threading,http.server,functools
from playwright.sync_api import sync_playwright
W=pathlib.Path(sys.argv[1]);q=float(sys.argv[2]);only=sys.argv[3:];HERE=pathlib.Path(__file__).parent
class S(http.server.SimpleHTTPRequestHandler):
    def log_message(s,*a):pass
    def translate_path(s,p):p=p.lstrip('/');return str((HERE if p.endswith('.html') else W)/p)
srv=http.server.ThreadingHTTPServer(('127.0.0.1',0),S);threading.Thread(target=srv.serve_forever,daemon=True).start()
n=lambda k:max(8,int(k*q))
YAW=[.27,.09,-.09,-.27]     # one tug per skill, the same as build.py
J={'egg':dict(w=1320,h=1040,wid=660,mode=0,spp=n(700)),'eggshade':dict(w=1320,h=1040,wid=660,mode=1,raw=1,spp=n(260))}
for i,a in enumerate(YAW):
    J[f'tug{i}']=dict(w=720,h=540,wid=2.8,ctr=[0,.3],mode=10,yaw=a,spp=n(700));J[f'tugshade{i}']=dict(w=480,h=360,wid=4.2,ctr=[.3,0],mode=11,raw=1,yaw=a,spp=n(200))
with sync_playwright() as p:
    b=p.chromium.launch(channel='chromium',args=['--mute-audio','--use-angle=d3d11','--enable-gpu','--ignore-gpu-blocklist']);pg=b.new_page()
    pg.goto(f'http://127.0.0.1:{srv.server_port}/trace.html');pg.evaluate('maps()')
    for k,o in J.items():
        if only and k not in only:continue
        (W/f'{k}.png').write_bytes(base64.b64decode(pg.evaluate('o=>render(o)',o).split(',')[1]));print(k,flush=True)
    b.close()

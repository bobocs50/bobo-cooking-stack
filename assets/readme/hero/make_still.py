"""Takes the first moment of banner.svg as still.webp. python make_still.py"""
import io,pathlib
from PIL import Image
from playwright.sync_api import sync_playwright
H=pathlib.Path(__file__).parent
with sync_playwright() as p:
    b=p.chromium.launch(args=['--mute-audio']);g=b.new_page(viewport={'width':900,'height':520},device_scale_factor=2)
    g.set_content('<body style="margin:0;background:#09276a">'+(H/'banner.svg').read_text(encoding='utf8'));g.wait_for_timeout(800)
    g.evaluate('document.getAnimations().forEach(a=>{a.pause();a.currentTime=0})');g.wait_for_timeout(200)
    Image.open(io.BytesIO(g.screenshot())).convert("RGB").save(H/'still.webp',quality=85,method=6);b.close()   # 85: four tugs at 86 came out 1.4 % larger than five
print('still.webp',(H/'still.webp').stat().st_size)

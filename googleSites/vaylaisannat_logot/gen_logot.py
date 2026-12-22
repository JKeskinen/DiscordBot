# Tekee Google Sites -upotuskoodin, jossa on pelkät väyläisäntien logot (ei kortteja, väylänumeroita eikä vapaita väyliä).
# Käyttö: python googleSites/vaylaisannat_logot/gen_logot.py   -> kirjoittaa upotuskoodi.html samaan kansioon
# Logot: logot/vayla_N_Nimi.png, järjestys väylänumeron mukaan. Logoja ei muokata: ne asetetaan sellaisinaan
# valkoiselle pohjalle ja vain tyhjät reunat rajataan pois.
# Vaakamuoto: viisi logoa rinnakkain kahdella rivillä. Kaikki mitat vw-yksiköissä: Google Sites säilyttää upotuksen
# kuvasuhteen mobiilissa, joten korkeus on aina noin 0,25 × leveys.
import base64, glob, html, io, os, re
import numpy as np
from PIL import Image
D = os.path.dirname(os.path.abspath(__file__))

def logot():
    out = []
    for p in glob.glob(os.path.join(D, 'logot', 'vayla_*.png')):
        m = re.match(r'vayla_(\d+)_(.+)\.png$', os.path.basename(p))
        if m:
            out.append((int(m.group(1)), m.group(2), p))
    return sorted(out)

def kuva(p):
    lg = Image.open(p).convert('RGBA')
    bg = Image.new('RGBA', lg.size, (255, 255, 255, 255)); bg.alpha_composite(lg); lg = bg.convert('RGB')
    a = np.array(lg).min(2) < 245; ys, xs = np.where(a)
    lg = lg.crop((xs.min(), ys.min(), xs.max() + 1, ys.max() + 1))
    s = min(1.0, 600 / lg.width, 280 / lg.height)
    if s < 1:
        lg = lg.resize((round(lg.width * s), round(lg.height * s)), Image.LANCZOS)
    b = io.BytesIO(); lg.save(b, 'WEBP', quality=92, method=6)
    return 'data:image/webp;base64,' + base64.b64encode(b.getvalue()).decode()

CSS = """*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:#111;overflow:hidden}
ul{list-style:none;margin:0;padding:2.5vw;display:grid;grid-template-columns:repeat(5,1fr);gap:1.8vw}
li{height:9vw;background:#fff;border-radius:1.2vw;display:flex;align-items:center;justify-content:center;padding:1.3vw 1.8vw;box-shadow:0 .6vw 1.8vw rgb(0 0 0/.45)}
img{max-width:100%;max-height:100%;display:block}
.js li{opacity:0;transform:translateY(2vw) scale(.96);transition:opacity .7s ease,transform .7s cubic-bezier(.2,.7,.2,1);transition-delay:calc(var(--i)*70ms)}
.js li.esiin{opacity:1;transform:none}
@media(prefers-reduced-motion:reduce){.js li{opacity:1;transform:none;transition:none}}"""
JS = """{const d=document.documentElement,k=[...document.querySelectorAll('li')];
if('IntersectionObserver' in window){d.classList.add('js');let kuuli=false;
const io=new IntersectionObserver(es=>{kuuli=true;for(const e of es)if(e.isIntersecting){e.target.classList.add('esiin');io.unobserve(e.target)}},{rootMargin:'0px 0px -8% 0px',threshold:.2});
k.forEach(x=>io.observe(x));setTimeout(()=>{if(!kuuli)k.forEach(x=>x.classList.add('esiin'))},2500)}}"""

rivit = [f'<li style="--i:{i}"><img src="{kuva(p)}" alt="{html.escape(nimi)}"></li>' for i, (_, nimi, p) in enumerate(logot())]
out = f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<style>{CSS}</style></head><body>
<ul aria-label="Ahonkylän radan väyläisännät">
{chr(10).join(rivit)}
</ul>
<script>{JS}</script></body></html>
"""

def main():
    p = os.path.join(D, 'upotuskoodi.html')
    open(p, 'w', encoding='utf-8').write(out)
    print(p, len(out.encode()) // 1024, 'kt,', len(rivit), 'logoa')

if __name__ == '__main__':
    main()

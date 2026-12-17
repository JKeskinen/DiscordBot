# Tekee Ratakumppanit-sivun Google Sites -upotuskoodin.
# Käyttö: python googleSites/ratakumppanit/gen_upotus.py   -> kirjoittaa upotuskoodi.html samaan kansioon
# Väyläisännät: vaylaisannat.json (väylänumero -> nimi), kortit: kortit/vayla_N.jpg tai .png (1080x1350).
# Kortit ovat yhdellä pyyhkäistävällä vaakarivillä, joten upotuslaatikon korkeus on sama kaikilla näytöillä (n. 440 px).
# Johdantoteksti on Google Sitesin omassa tekstilohkossa, ei tässä koodissa.
# Kuvat upotetaan koodiin (base64 WebP), joten ne eivät tarvitse erillistä julkista osoitetta.
import json, base64, io, html, os
from PIL import Image
D=os.path.dirname(os.path.abspath(__file__))
isannat={int(k):v for k,v in json.load(open(os.path.join(D,'vaylaisannat.json'),encoding='utf-8')).items()}
POSTI='info@lakeusdiscgolf.com'
def kuva(n):
    p=next(os.path.join(D,'kortit',f'vayla_{n}{e}') for e in ('.jpg','.png') if os.path.exists(os.path.join(D,'kortit',f'vayla_{n}{e}')))
    im=Image.open(p).convert('RGB').resize((440,550),Image.LANCZOS)
    b=io.BytesIO(); im.save(b,'WEBP',quality=80,method=6)
    return 'data:image/webp;base64,'+base64.b64encode(b.getvalue()).decode()
kortit=[]
for n in range(1,19):
    if n in isannat:
        nimi=html.escape(isannat[n])
        kortit.append(f'<li class="k"><div class="kuva"><img src="{kuva(n)}" alt="Väylän {n} väyläisäntä: {nimi}" width="440" height="550"></div><div class="nro">VÄYLÄ {n}</div><div class="nimi">{nimi}</div></li>')
    else:
        aihe=f'V%C3%A4yl%C3%A4is%C3%A4nnyys%2C%20v%C3%A4yl%C3%A4%20{n}'
        kortit.append(f'<li class="k vapaa"><div class="kuva"><div class="iso"><b>#{n}</b><br>VÄYLÄ</div><p class="t">Yrityksesi logo ja mainos tähän?</p><a class="nappi" href="mailto:{POSTI}?subject={aihe}" target="_blank" rel="noopener">Ota yhteyttä</a></div><div class="nro">VÄYLÄ {n}</div><div class="nimi">Vapaana</div></li>')
CSS="""*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:#111;color:#f9f9f9;font:16px/1.6 Comfortaa,system-ui,sans-serif;overflow:hidden}
.wrap{padding:12px 0 14px}
a{color:#f5c500}
.rivi{display:flex;gap:16px;overflow-x:auto;scroll-snap-type:x mandatory;scroll-padding:0 12px;list-style:none;margin:0;padding:6px 12px 10px;scrollbar-width:none;-webkit-overflow-scrolling:touch}
.rivi::-webkit-scrollbar{display:none}
.k{flex:none;width:220px;scroll-snap-align:start;display:flex;flex-direction:column}
.kuva{width:220px;height:275px;border-radius:10px;overflow:hidden;background:#181a18;box-shadow:0 6px 14px rgb(0 0 0/.45);margin-bottom:10px}
.kuva img{width:100%;height:100%;object-fit:cover;display:block}
.nro{font:700 13px/1.2 'League Spartan',sans-serif;color:#f5c500;letter-spacing:.02em}
.nimi{font-weight:700;font-size:15px;line-height:1.3;height:2.6em;overflow:hidden;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}
.vapaa .kuva{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;padding:16px;text-align:center;border:2px dashed rgb(245 197 0/.55);background:radial-gradient(120% 80% at 50% 0%,#2a2c27,#121311 70%);box-shadow:none}
.vapaa .iso{font:800 34px/1 'League Spartan',sans-serif}.vapaa .iso b{color:#f5c500}
.vapaa .t{font-size:14px;color:#b9bcb8;margin:0}
.vapaa .nimi{color:#b9bcb8;font-weight:400}
.nappi{display:inline-block;padding:10px 16px;border-radius:999px;background:#f5c500;color:#111;font-weight:700;font-size:14px;line-height:1.4;text-decoration:none;white-space:nowrap}
.ohjaus{display:flex;align-items:center;gap:10px;padding:8px 12px 0}
.ohjaus button{width:44px;height:44px;border-radius:50%;border:1px solid rgb(255 255 255/.25);background:transparent;color:#f9f9f9;font:700 20px/1 system-ui,sans-serif;cursor:pointer}
.ohjaus button:disabled{opacity:.3;cursor:default}
.ohjaus .nappi{margin-left:auto}
.nappi:focus-visible,.ohjaus button:focus-visible{outline:3px solid #fff;outline-offset:3px}
@media(prefers-reduced-motion:reduce){.rivi{scroll-behavior:auto}}"""
JS="""{const r=document.getElementById('rivi'),e=document.getElementById('ed'),s=document.getElementById('se');
const askel=()=>Math.max(236,Math.floor(r.clientWidth/236)*236);
const tila=()=>{e.disabled=r.scrollLeft<4;s.disabled=r.scrollLeft+r.clientWidth>=r.scrollWidth-4};
const liiku=d=>r.scrollBy({left:d*askel(),behavior:matchMedia('(prefers-reduced-motion:reduce)').matches?'auto':'smooth'});
e.onclick=()=>liiku(-1);s.onclick=()=>liiku(1);r.addEventListener('scroll',tila,{passive:true});addEventListener('resize',tila);
addEventListener('keydown',k=>{if(k.key==='ArrowLeft')liiku(-1);if(k.key==='ArrowRight')liiku(1)});tila()}"""
out=f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://fonts.googleapis.com/css2?family=Comfortaa:wght@400;700&family=League+Spartan:wght@700;800&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body><div class="wrap">
<ul class="rivi" id="rivi" aria-label="Väyläisännät, väylät 1–18">
{chr(10).join(kortit)}
</ul>
<div class="ohjaus"><button id="ed" type="button" aria-label="Edelliset väylät">&#8249;</button><button id="se" type="button" aria-label="Seuraavat väylät">&#8250;</button><a class="nappi" href="mailto:{POSTI}" target="_blank" rel="noopener">Kiinnostuitko? Ota yhteyttä</a></div>
</div><script>{JS}</script></body></html>
"""
def main():
    p=os.path.join(D,'upotuskoodi.html'); open(p,'w',encoding='utf-8').write(out); print(p, len(out.encode())//1024,'kt')
if __name__=='__main__':
    main()

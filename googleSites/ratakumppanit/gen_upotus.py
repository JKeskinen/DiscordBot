# Tekee Ratakumppanit-sivun Google Sites -upotuskoodin.
# Käyttö: python googleSites/ratakumppanit/gen_upotus.py   -> kirjoittaa upotuskoodi.html samaan kansioon
# Väyläisännät: vaylaisannat.json (väylänumero -> nimi), kortit: kortit/vayla_N.jpg tai .png (1080x1350).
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
html,body{margin:0;background:#111;color:#f9f9f9;font:16px/1.6 Comfortaa,system-ui,sans-serif}
.wrap{max-width:1040px;margin:0 auto;padding:16px 12px 24px}
.intro{max-width:760px;margin:0 0 28px}.intro p{margin:0 0 14px}
a{color:#f5c500}
.grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:28px 22px;list-style:none;margin:0;padding:0}
@media(max-width:820px){.grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
@media(max-width:560px){.grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:20px 12px}.nimi{font-size:14px}.vapaa .t{font-size:13px}.nappi{padding:9px 12px;font-size:13px}}
.k{display:flex;flex-direction:column}
.kuva{aspect-ratio:4/5;border-radius:10px;overflow:hidden;background:#181a18;box-shadow:0 6px 18px rgb(0 0 0/.45);margin-bottom:10px}
.kuva img{width:100%;height:100%;object-fit:cover;display:block}
.nro{font:700 13px/1.2 'League Spartan',sans-serif;color:#f5c500;letter-spacing:.02em}
.nimi{font-weight:700;font-size:16px;line-height:1.3}
.vapaa .kuva{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;padding:16px;text-align:center;border:2px dashed rgb(245 197 0/.55);background:radial-gradient(120% 80% at 50% 0%,#2a2c27,#121311 70%);box-shadow:none}
.vapaa .iso{font:800 clamp(22px,4vw,40px)/1 'League Spartan',sans-serif}.vapaa .iso b{color:#f5c500}
.vapaa .t{font-size:15px;color:#b9bcb8;margin:0}
.vapaa .nimi{color:#b9bcb8;font-weight:400}
.nappi{display:inline-block;padding:11px 18px;border-radius:999px;background:#f5c500;color:#111;font-weight:700;font-size:14px;text-decoration:none}
.nappi:focus-visible{outline:3px solid #fff;outline-offset:3px}
.cta{margin-top:44px;padding:26px;border-radius:14px;background:#1b1d19;display:flex;flex-wrap:wrap;gap:16px 28px;align-items:center;justify-content:space-between}
.cta h2{margin:0 0 4px;font:800 26px/1.1 'League Spartan',sans-serif}.cta p{margin:0;color:#b9bcb8}"""
out=f"""<!DOCTYPE html>
<html lang="fi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<link href="https://fonts.googleapis.com/css2?family=Comfortaa:wght@400;700&family=League+Spartan:wght@700;800&display=swap" rel="stylesheet">
<style>{CSS}</style></head><body><div class="wrap">
<ul class="grid">
{chr(10).join(kortit)}
</ul>
<div class="cta"><div><h2>Kiinnostuitko paikasta?</h2><p>Vapaita väyliä on vielä jäljellä.</p></div><a class="nappi" href="mailto:{POSTI}" target="_blank" rel="noopener">{POSTI}</a></div>
</div></body></html>
"""
def main():
    p=os.path.join(D,'upotuskoodi.html'); open(p,'w',encoding='utf-8').write(out); print(p, len(out.encode())//1024,'kt')
if __name__=='__main__':
    main()

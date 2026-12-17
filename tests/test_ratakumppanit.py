import importlib.util
from pathlib import Path


def test_upotuskoodi_sisaltaa_kaikki_vaylat(tmp_path):
    p = Path(__file__).resolve().parents[1] / "googleSites" / "ratakumppanit" / "gen_upotus.py"
    spec = importlib.util.spec_from_file_location("gen_upotus", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for n in range(1, 19):
        if n in mod.isannat:
            assert f"VÄYLÄ {n}</div>" in mod.out
        else:
            assert f"<b>#{n}</b> VÄYLÄ" in mod.out
    for nimi in mod.isannat.values():
        assert mod.html.escape(nimi) in mod.out
    assert mod.out.count('class="k vapaa"') == 18 - len(mod.isannat)

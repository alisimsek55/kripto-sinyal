"""Gerçek DOGE verisinde sızıntı + seçim denetimi.

a) Tüm ızgara işaretleri: veri T'de kesilince / T sonrası bozulunca 0..T aynı mı?
b) Bağımsız işaretler (t1) teknik.isaretler ile tüm ızgarada aynı mı?
c) Her test yılı seçimi, veri egitim_son'da KESİLİNCE de json'daki kat_secimleri'ni veriyor mu?
d) Para korunumu (maliyetsiz) + değer = coin*kapanış + nakit, tüm ızgarada.
"""
import json
import sys
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd

KOK = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(KOK))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kripto_sinyal.arama import izgara, katlar, sec  # noqa: E402
from kripto_sinyal.simulasyon import Maliyet, Seri, dca  # noqa: E402
from kripto_sinyal.teknik import AILELER, IsaretDeposu, Mum, isaretler, teknik_simule  # noqa: E402
import t1_bagimsiz as B  # noqa: E402

df = pd.read_csv(KOK / "veri" / "DOGEUSDT_1d.csv")
m = Maliyet(100.0, 0.001, 0.0005)
seri = Seri.tablodan(df)
kl = katlar(seri)
j = json.loads((KOK / "sonuc" / "teknik.json").read_text(encoding="utf-8"))
cols = ["acilis", "yuksek", "dusuk", "kapanis", "hacim"]
hata = 0

for aile, (sinif, eksen) in AILELER.items():
    params, komsu = izgara(eksen, sinif)
    anahtarlar = {}
    for p in params:
        anahtarlar.setdefault(p.anahtar(), p)
    tam = {a: isaretler(Mum.tablodan(df), p) for a, p in anahtarlar.items()}
    # b) bağımsız eşleşme
    for a, p in anahtarlar.items():
        s, al = B.isaret(aile, asdict(p))
        if not (np.array_equal(np.array(s), tam[a][0]) and np.array_equal(np.array(al), tam[a][1])):
            hata += 1
            print("BAGIMSIZ FARK", aile, a)
    # a) kesme + bozma
    rng = np.random.default_rng(7)
    for x in kl:
        T = x["egitim_son"]
        kes = df.iloc[:T + 1].reset_index(drop=True)
        boz = df.copy()
        nn = len(df) - T - 1
        boz.loc[T + 1:, cols] = boz.loc[T + 1:, cols].values * rng.uniform(0.2, 5, (nn, 1))
        for a, p in anahtarlar.items():
            for d2 in (kes, boz):
                s, al = isaretler(Mum.tablodan(d2), p)
                if not (np.array_equal(s[:T + 1], tam[a][0][:T + 1]) and
                        np.array_equal(al[:T + 1], tam[a][1][:T + 1])):
                    hata += 1
                    print("SIZINTI", aile, a, T)
    # c) seçim kesik veride
    for x in kl:
        T = x["egitim_son"]
        kes = df.iloc[:T + 1].reset_index(drop=True)
        sk = Seri.tablodan(kes)
        depo = IsaretDeposu(Mum.tablodan(kes))
        V = np.array([teknik_simule(sk, p, m, depo)[1] for p in params])
        p_sec = sec(V, dca(sk, m)[1], komsu, T, params)[0]
        js = next(k["param"] for k in j["coinler"]["DOGE"]["aileler"][aile]["kat_secimleri"]
                  if k["yil"] == x["yil"])
        ok = (None if p_sec is None else asdict(p_sec)) == js
        hata += not ok
        print(f"{aile} {x['yil']}: kesik veride seçim {'AYNI' if ok else 'FARKLI'}")
    # d) para korunumu + değer formülü
    m0 = Maliyet(100.0, 0.0, 0.0)
    depo = IsaretDeposu(Mum.tablodan(df))
    for p in params:
        d0, v0 = teknik_simule(seri, p, m0, depo)
        gelir = sum(f * q for _, t, _, f, q, _ in d0.islemler if t == "sat")
        gider = sum(f * q for _, t, _, f, q, _ in d0.islemler if t == "al")
        if abs(d0.nakit() - (gelir - gider)) > 1e-6 or d0.nakit() < -1e-9:
            hata += 1
            print("PARA", aile, p)
        if abs(v0[-1] - (d0.coin * seri.kapanis[-1] + d0.nakit())) > 1e-9 * v0[-1]:
            hata += 1
            print("DEGER", aile, p)
    print(f"{aile}: {len(anahtarlar)} işaret anahtarı, {len(params)} kombinasyon denetlendi")
print("TOPLAM HATA:", hata)

"""Bağımsız yeniden hesap: DOGE, destek/direnç + BOS/CHoCH (+ FVG, hacim) ileri yürüyüş zinciri.

kripto_sinyal paketinden hiçbir şey içe aktarılmaz. Parametreler sonuc/teknik.json
kat_secimleri'nden okunur; kurallar teknik.py docstring'lerinden, simülasyon
simulasyon.py model açıklamasından yeniden yazıldı.
Çalıştırma: .venv/Scripts/python.exe denetim/teknik/t1_bagimsiz.py
"""
import csv
import json
import sys
from pathlib import Path

KOK = Path(__file__).resolve().parents[2]
KOM, KAY, AYLIK, PARCA, SATIS_ARASI = 0.001, 0.0005, 100.0, 3, 7


def oku():
    with open(KOK / "veri" / "DOGEUSDT_1d.csv", encoding="utf-8") as f:
        r = list(csv.DictReader(f))
    T = [x["tarih"] for x in r]
    O, H, L, C, V = ([float(x[a]) for x in r] for a in ("acilis", "yuksek", "dusuk", "kapanis", "hacim"))
    return T, O, H, L, C, V


T, O, H, L, C, V = oku()
n = len(T)
AYB = [i == 0 or T[i][:7] != T[i - 1][:7] for i in range(n)]


def al_coin(usdt, fiyat):
    return usdt * (1 - KOM) / (fiyat * (1 + KAY))


def sat_usdt(q, fiyat):
    return q * fiyat * (1 - KAY) * (1 - KOM)


# ------------------------------------------------------------ swing: onay günü -> liste
def onaylar(k):
    """c günü kapanışında j=c-k günü swing olarak onaylanır (yalnız 0..c verisi)."""
    out = {}
    for c in range(2 * k, n):
        j = c - k
        sol_h, sag_h = H[j - k:j], H[j + 1:c + 1]
        sol_l, sag_l = L[j - k:j], L[j + 1:c + 1]
        assert len(sag_h) == k and max(j + 1, c) <= c  # hiçbir indeks c'yi geçmez
        if H[j] > max(sol_h) and H[j] >= max(sag_h):
            out.setdefault(c, []).append(("tepe", j, H[j]))
        if L[j] < min(sol_l) and L[j] <= min(sag_l):
            out.setdefault(c, []).append(("dip", j, L[j]))
    return out


def destek_isaret(k, N, z):
    ok = onaylar(k)
    tepeler, dipler = [], []
    r_prev = s_prev = False
    sat, al = [False] * n, [False] * n
    for i in range(n):
        for tur, j, f in ok.get(i, []):
            (tepeler if tur == "tepe" else dipler).append((j, f))
        r = any(j >= i - N and f * (1 - z) <= C[i] <= f for j, f in tepeler)
        s = any(j >= i - N and f <= C[i] <= f * (1 + z) for j, f in dipler)
        sat[i] = r and not r_prev
        al[i] = s and not s_prev
        r_prev, s_prev = r, s
    return sat, al


ikisi_birden = {"sayi": 0}


def yapi_isaret(k, alim):
    ok = onaylar(k)
    H_, L_ = None, None  # [fiyat, kırıldı]
    yon = 0
    sat, al = [False] * n, [False] * n
    for i in range(n):
        for tur, j, f in ok.get(i, []):
            if tur == "tepe":
                H_ = [f, False]
            else:
                L_ = [f, False]
        yuk = H_ is not None and not H_[1] and C[i] > H_[0]
        dus = L_ is not None and not L_[1] and C[i] < L_[0]
        if yuk and dus:
            ikisi_birden["sayi"] += 1
        if yuk:
            choch = yon == -1
            if choch or alim:
                al[i] = True
            yon, H_[1] = 1, True
        elif dus:
            if yon == 1:
                sat[i] = True
            yon, L_[1] = -1, True
    return sat, al


def fvg_isaret(en_az, yas):
    boga, ayi = [], []
    sat, al = [False] * n, [False] * n
    for i in range(n):
        boga = [g for g in boga if i - g[0] <= yas]
        ayi = [g for g in ayi if i - g[0] <= yas]
        if any(C[i] <= ust for _, alt, ust in boga):
            al[i] = True
            boga = [g for g in boga if not C[i] <= g[2]]
        if any(C[i] >= alt for _, alt, ust in ayi):
            sat[i] = True
            ayi = [g for g in ayi if not C[i] >= g[1]]
        if i >= 2:  # bugünkü boşluk yarından itibaren
            if L[i] > H[i - 2] and L[i] - H[i - 2] >= en_az * O[i - 1]:
                boga.append((i, H[i - 2], L[i]))
            if H[i] < L[i - 2] and L[i - 2] - H[i] >= en_az * O[i - 1]:
                ayi.append((i, H[i], L[i - 2]))
    return sat, al


def hacim_isaret(K, kat, r):
    sat, al = [False] * n, [False] * n
    for i in range(K + 1, n):
        ort = sum(V[i - K:i]) / K  # bugün hariç
        if V[i] >= kat * ort:
            g = C[i] / C[i - 1] - 1
            sat[i] = g >= r
            al[i] = g <= -r
    return sat, al


def isaret(aile, p):
    if aile == "destek":
        return destek_isaret(p["k"], p["N"], p["z"])
    if aile == "yapi":
        return yapi_isaret(p["k"], p["alim"])
    if aile == "fvg":
        return fvg_isaret(p["en_az"], p["yas"])
    return hacim_isaret(p["K"], p["kat"], p["r"])


# ------------------------------------------------------------ simülasyon
def dca():
    q, coin, deger = 0.0, [], []
    for i in range(n):
        if AYB[i]:
            q += al_coin(AYLIK, O[i])
        coin.append(q)
        deger.append(q * C[i])
    return coin, deger


def zincir(aile, secimler):
    tc, tv = dca()
    yil_ilk = {}
    for i, t in enumerate(T):
        yil_ilk.setdefault(int(t[:4]), i)
    yil_son = {}
    for i, t in enumerate(T):
        yil_son[int(t[:4])] = i
    S = dict(coin=tc[yil_ilk[secimler[0]["yil"]] - 1], nakit=0.0, son_satis=-1, parca=0,
             kapali=False, bekleyen=[], gelir=0.0, gider=0.0, islem=0)
    yillar, onceki, tum = [], 1.0, []
    for ks in secimler:
        y, p = ks["yil"], ks["param"]
        b, e = yil_ilk[y], yil_son[y]
        if p is None and (S["nakit"] > 1e-9 or any(x[0] == "sat" for x in S["bekleyen"])):
            if S["parca"] == 0:
                S["parca"] = PARCA
            S["kapali"] = True
        sat, al = isaret(aile, p) if p else (None, None)
        islem0 = S["islem"]
        for i in range(b, e + 1):
            o = O[i]
            for tur, oran in S["bekleyen"]:
                if tur == "sat":
                    q = S["coin"] * oran
                    S["coin"] -= q
                    u = sat_usdt(q, o)
                    S["nakit"] += u
                    S["gelir"] += u
                    S["son_satis"], S["parca"] = i, 0
                    S["islem"] += 1
                    if S["kapali"]:
                        S["parca"] = PARCA
                else:
                    u = S["nakit"] * oran
                    if u > 1e-12:
                        S["nakit"] -= u
                        S["gider"] += u
                        S["coin"] += al_coin(u, o)
                        S["islem"] += 1
                    if S["kapali"] and S["nakit"] <= 1e-9:
                        S["nakit"], S["parca"], S["kapali"] = 0.0, 0, False
            S["bekleyen"] = []
            if AYB[i]:
                S["coin"] += al_coin(AYLIK, o)
                if S["nakit"] > 1e-9 and (S["parca"] > 0 or (p is not None and p["t"] > 0 and S["son_satis"] >= 0
                                                             and i - S["son_satis"] >= p["t"])):
                    if S["parca"] == 0:
                        S["parca"] = PARCA
                    u = S["nakit"] / S["parca"]
                    S["nakit"] -= u
                    S["gider"] += u
                    S["coin"] += al_coin(u, o)
                    S["islem"] += 1
                    S["parca"] -= 1
                    if S["parca"] == 0:
                        if S["nakit"] < 1e-9:
                            S["nakit"] = 0.0
                        S["kapali"] = False
            if p is not None and not S["kapali"]:
                if sat[i] and S["coin"] > 0 and (S["son_satis"] < 0 or i - S["son_satis"] >= SATIS_ARASI):
                    S["bekleyen"].append(("sat", p["s"]))
                elif al[i] and S["nakit"] > 1e-9:
                    S["bekleyen"].append(("al", p["b"]))
            v = S["coin"] * C[i] + S["nakit"]
            tum.append((v, tv[i]))
        oran = tum[-1][0] / tv[e]
        yillar.append((y, oran / onceki, S["islem"] - islem0))
        onceki = oran
    # para korunumu: nakit = satış gelirleri - alış harcamaları (kırpılan <1e-9 hariç)
    assert abs(S["nakit"] - (S["gelir"] - S["gider"])) < 1e-6, (S["nakit"], S["gelir"] - S["gider"])
    return {"zincir": tum[-1][0] / tum[-1][1], "yillar": yillar, "islem": S["islem"],
            "nakit": S["nakit"], "coin_oran": S["coin"] / tc[-1]}


def main():
    j = json.loads((KOK / "sonuc" / "teknik.json").read_text(encoding="utf-8"))
    aileler = sys.argv[1:] or ["destek", "yapi", "fvg", "hacim"]
    for a in aileler:
        x = j["coinler"]["DOGE"]["aileler"][a]
        iy = x["ileri_yuruyus"]
        r = zincir(a, x["kat_secimleri"])
        print(f"== {a}: bağımsız zincir {r['zincir']:.6f}  json {iy['zincir_oran']:.6f}  "
              f"fark {r['zincir'] - iy['zincir_oran']:+.2e} | işlem {r['islem']} vs {iy['islem_sayisi']} | "
              f"nakit {r['nakit']:.4f} vs {iy['kalan_nakit']:.4f} | coin_oran {r['coin_oran']:.6f} vs {iy['coin_oran']:.6f}")
        for (y, o, k), jy in zip(r["yillar"], iy["yillar"]):
            print(f"   {y}: {o:.6f} vs {jy['oran']:.6f} (fark {o - jy['oran']:+.1e}) işlem {k} vs {jy['islem']}")
    print("yapi: aynı gün hem yukarı hem aşağı kırılım sayısı:", ikisi_birden["sayi"])


if __name__ == "__main__":
    main()

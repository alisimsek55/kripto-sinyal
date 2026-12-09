"""Teknik kurallar: gelecek sızıntısı yok, para korunur, seçim test yılını görmez."""

import numpy as np
import pandas as pd
import pytest

from kripto_sinyal import teknik
from kripto_sinyal.arama import izgara, katlar, sec
from kripto_sinyal.simulasyon import Maliyet, Seri, dca
from kripto_sinyal.teknik import (AILELER, DestekParam, FvgParam, HacimParam, IsaretDeposu, Mum,
                                  YapiParam, isaretler, swingler, teknik_simule, yapi_olaylari)


def mumlar(bas="2019-07-05", son="2022-06-30", tohum=5):
    tarih = pd.date_range(bas, son, freq="D")
    r = np.random.default_rng(tohum)
    kap = np.exp(np.cumsum(r.normal(0.001, 0.05, len(tarih))))
    ac = np.r_[kap[0], kap[:-1]] * np.exp(r.normal(0, 0.01, len(tarih)))
    yuk = np.maximum(ac, kap) * np.exp(np.abs(r.normal(0, 0.02, len(tarih))))
    dus = np.minimum(ac, kap) * np.exp(-np.abs(r.normal(0, 0.02, len(tarih))))
    hac = np.exp(r.normal(10, 0.6, len(tarih)))
    return pd.DataFrame({"tarih": tarih.strftime("%Y-%m-%d"), "acilis": ac, "yuksek": yuk,
                         "dusuk": dus, "kapanis": kap, "hacim": hac})


ORNEKLER = [DestekParam(3, 90, 0.05, 0.5, 1.0, 0), DestekParam(10, 365, 0.02, 0.2, 0.5, 90),
            HacimParam(20, 1.5, 0.03, 0.5, 1.0, 0), HacimParam(50, 3.0, 0.07, 0.2, 0.5, 180),
            YapiParam(3, 0, 0.5, 1.0, 0), YapiParam(10, 1, 0.2, 0.5, 90),
            FvgParam(0.0, 30, 0.5, 1.0, 0), FvgParam(0.02, 365, 0.2, 0.5, 180)]


def test_swing_ancak_onay_gununde_bilinir():
    df = mumlar()
    j, k = 400, 5
    df.loc[j, "yuksek"] = df["yuksek"].max() * 3  # kesin tepe
    sw = swingler(Mum.tablodan(df), k)
    assert (j + k, j, "tepe", df.loc[j, "yuksek"]) in sw
    for gun in range(j, j + k):  # onaydan önce kesik veride bu tepe yok
        kesik = Mum.tablodan(df.iloc[: gun + 1].reset_index(drop=True))
        assert all(s[1] != j or s[2] != "tepe" for s in swingler(kesik, k))
    assert all(onay == gun + k for onay, gun, _, _ in sw)


@pytest.mark.parametrize("p", ORNEKLER, ids=lambda p: type(p).__name__)
def test_isaretler_gelecegi_gormez(p):
    """T gününe kadarki işaret, T'den sonraki veri değişse de/kesilse de aynı kalmalı."""
    df = mumlar()
    tam_sat, tam_al = isaretler(Mum.tablodan(df), p)
    assert tam_sat.any() or tam_al.any()
    r = np.random.default_rng(1)
    for T in (200, 517, 900):
        kesik = df.iloc[: T + 1].reset_index(drop=True)
        s, a = isaretler(Mum.tablodan(kesik), p)
        assert (s == tam_sat[: T + 1]).all() and (a == tam_al[: T + 1]).all()
        bozuk = df.copy()
        n = len(df) - T - 1
        cols = ["acilis", "yuksek", "dusuk", "kapanis", "hacim"]
        bozuk.loc[T + 1:, cols] = bozuk.loc[T + 1:, cols].values * r.uniform(0.2, 5, (n, 1))
        s, a = isaretler(Mum.tablodan(bozuk), p)
        assert (s[: T + 1] == tam_sat[: T + 1]).all() and (a[: T + 1] == tam_al[: T + 1]).all()


def test_yapi_olaylari_choch_bos_sirasi():
    df = mumlar()
    olaylar = yapi_olaylari(Mum.tablodan(df), 5)
    assert olaylar
    yon = 0
    for tur, _ in olaylar:  # CHoCH yalnız yön değişiminde, BOS aynı yönde
        yeni = 1 if tur.startswith("yukselis") else -1
        assert tur.endswith("choch") == (yon == -yeni)
        yon = yeni


@pytest.mark.parametrize("p", ORNEKLER[::2], ids=lambda p: type(p).__name__)
def test_simulasyon_kesilince_ayni_ve_para_korunur(p):
    m = Maliyet()
    df = mumlar()
    seri, depo = Seri.tablodan(df), IsaretDeposu(Mum.tablodan(df))
    d, v = teknik_simule(seri, p, m, depo)
    assert d.islemler, "kural hiç işlem yapmadı"
    T = 700
    kesik = df.iloc[: T + 1].reset_index(drop=True)
    _, vk = teknik_simule(Seri.tablodan(kesik), p, m, IsaretDeposu(Mum.tablodan(kesik)))
    assert np.allclose(vk, v[: T + 1])
    # Para korunumu: maliyetsiz ortamda nakit = satış gelirleri - alış harcamaları
    m0 = Maliyet(100.0, 0.0, 0.0)
    d0, _ = teknik_simule(seri, p, m0, depo)
    gelir = sum(f * q for _, tur, _, f, q, _ in d0.islemler if tur == "sat")
    gider = sum(f * q for _, tur, _, f, q, _ in d0.islemler if tur == "al")
    assert d0.nakit() == pytest.approx(gelir - gider, abs=1e-6)
    assert d0.nakit() >= -1e-9
    # Sinyal günü kapanışında, işlem ertesi açılışta
    sat, al = depo(p)
    for gun, tur, kural, fiyat, _, _ in d0.islemler:
        assert fiyat == seri.acilis[gun]
        if kural == "kisa":
            assert (sat if tur == "sat" else al)[gun - 1]


def test_kural_yoksa_duz_alim():
    m = Maliyet()
    df = mumlar()
    seri = Seri.tablodan(df)
    _, v = teknik_simule(seri, None, m, IsaretDeposu(Mum.tablodan(df)))
    assert np.allclose(v, dca(seri, m)[1])


def test_secim_test_yilini_gormez():
    """Test yılından sonrası bozulsa da/kesilse de o yılın seçimi aynı kalmalı."""
    m = Maliyet()
    df = mumlar()
    sinif, eksen = AILELER["yapi"]
    params, komsu = izgara(eksen, sinif)

    def secim(tablo, gun):
        seri = Seri.tablodan(tablo)
        depo = IsaretDeposu(Mum.tablodan(tablo))
        V = np.array([teknik_simule(seri, p, m, depo)[1] for p in params])
        return sec(V, dca(seri, m)[1], komsu, gun, params)

    for x in katlar(Seri.tablodan(df)):
        asil = secim(df, x["egitim_son"])
        bozuk = df.copy()
        cols = ["acilis", "yuksek", "dusuk", "kapanis", "hacim"]
        n = len(df) - x["test_bas"]
        bozuk.loc[x["test_bas"]:, cols] = (bozuk.loc[x["test_bas"]:, cols].values
                                          * np.random.default_rng(2).uniform(0.2, 5, (n, 1)))
        assert secim(bozuk, x["egitim_son"]) == asil
        kesik = df.iloc[: x["egitim_son"] + 1].reset_index(drop=True)
        assert secim(kesik, x["egitim_son"]) == asil


def test_aile_analizi_calisir():
    sonuc = teknik.aile_analizi(mumlar(), "fvg", Maliyet())
    assert sonuc["kombinasyon"] == 108
    assert sonuc["ileri_yuruyus"]["zincir_oran"] > 0
    assert len(sonuc["kat_secimleri"]) == len(sonuc["ileri_yuruyus"]["yillar"])

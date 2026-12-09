"""Teknik analiz fikirlerinden kural aileleri: destek/direnç, hacim, BOS/CHoCH, FVG.

Hepsi kısa vade kuralıyla aynı yapıdadır (sat - geri al):
- Aylık düz alım hep sürer; kural yalnız kendi satışından gelen nakitle geri alır.
- t günü kapanışında (yalnız t ve öncesi veriyle) çıkan işaret t+1 açılışında uygulanır.
- Satış işareti gelince elindekinin s'si satılır (iki satış arası en az SATIS_ARASI gün);
  alış işareti gelince nakdin b'siyle geri alınır.
- Satıştan t gün sonra kalan nakit 3 ayda eşit parçalarla geri alınır (t = 0: bekle).
- Seçim, ileri yürüyüş ve kapatma kuralı arama.py'deki kısa/uzun ailelerle aynıdır.

Gelecek sızıntısı: swing (dönüş) noktası j günü, ancak j+k günü kapanışında onaylanır;
o güne kadar hiçbir işarette kullanılmaz. tests/test_teknik.py bunu doğrular.

Fibonacci ve Elliott dalgaları test edilmedi: hangi dip/tepenin ve hangi dalganın
sayılacağı yoruma bağlıdır; tek bir nesnel kurala çevrilemez.
"""

import math
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .arama import izgara, katlar, sec, zincir
from .simulasyon import KADEME_PARCA, Durum, Maliyet, Seri, _al, _sat, coin_al, dca

SATIS_ARASI = 7  # son satış işleminden yeni satış işaretine en az gün (işlemler arası >= 8 gün)

ORTAK = {"s": [0.20, 0.50], "b": [0.50, 1.00], "t": [0, 90, 180]}


@dataclass
class Mum:
    """İşaretlerin kullandığı günlük mum dizileri."""
    acilis: np.ndarray
    yuksek: np.ndarray
    dusuk: np.ndarray
    kapanis: np.ndarray
    hacim: np.ndarray

    @classmethod
    def tablodan(cls, df: pd.DataFrame) -> "Mum":
        return cls(*(df[a].to_numpy(dtype=float) for a in
                     ("acilis", "yuksek", "dusuk", "kapanis", "hacim")))

    def __len__(self):
        return len(self.kapanis)


# ---------------------------------------------------------------- swing noktaları

def swingler(mum: Mum, k: int) -> list[tuple[int, int, str, float]]:
    """(onay_gunu, gun, 'tepe'|'dip', fiyat). j günü tepe: yuksek[j], j-k..j+k aralığının
    en yükseği (solda kesin büyük, sağda büyük-eşit). Onay günü j+k'dir."""
    y, d = mum.yuksek, mum.dusuk
    sonuc = []
    for j in range(k, len(mum) - k):
        if y[j] > y[j - k:j].max() and y[j] >= y[j + 1:j + k + 1].max():
            sonuc.append((j + k, j, "tepe", float(y[j])))
        if d[j] < d[j - k:j].min() and d[j] <= d[j + 1:j + k + 1].min():
            sonuc.append((j + k, j, "dip", float(d[j])))
    return sonuc


def _olaya(kosul: np.ndarray) -> np.ndarray:
    """Koşul bugün doğru, dün yanlışsa olay."""
    onceki = np.r_[False, kosul[:-1]]
    return kosul & ~onceki


# ---------------------------------------------------------------- kural aileleri

@dataclass(frozen=True)
class DestekParam:
    """Destek/direnç: son N gün içinde oluşmuş (ve bugüne kadar onaylanmış) swing tepeleri
    direnç, dipleri destektir.
    Kapanış bir direncin %z altına kadar yaklaşınca (ve direnci geçmemişse) sat;
    bir desteğin %z üstüne kadar inince (ve altına kırmamışsa) geri al."""
    k: int
    N: int
    z: float
    s: float
    b: float
    t: int

    def anahtar(self):
        return ("destek", self.k, self.N, self.z)

    def metin(self) -> str:
        return (f"swing {self.k} gün, son {self.N} gün; dirence %{self.z*100:g} yakın -> "
                f"%{self.s*100:.0f} sat; desteğe %{self.z*100:g} yakın -> geri al "
                f"(nakit %{self.b*100:.0f}); bekleme {_bek(self.t)}")


@dataclass(frozen=True)
class HacimParam:
    """Hacim: bugünkü hacim son K günün ortalamasının en az 'kat' katıysa ve kapanış
    dünkü kapanışa göre en az %r yükseldiyse sat; aynı hacimle en az %r düştüyse geri al."""
    K: int
    kat: float
    r: float
    s: float
    b: float
    t: int

    def anahtar(self):
        return ("hacim", self.K, self.kat, self.r)

    def metin(self) -> str:
        return (f"hacim {self.K} gün ort. x{self.kat:g} ve +%{self.r*100:g} -> %{self.s*100:.0f} sat; "
                f"x{self.kat:g} ve -%{self.r*100:g} -> geri al (nakit %{self.b*100:.0f}); "
                f"bekleme {_bek(self.t)}")


@dataclass(frozen=True)
class YapiParam:
    """Piyasa yapısı (BOS/CHoCH): kapanış son onaylı swing tepesini geçerse yükseliş kırılımı,
    son onaylı swing dibinin altına inerse düşüş kırılımı. Önceki yönün tersine ilk kırılım
    CHoCH, aynı yönde kırılım BOS. Düşüş CHoCH'unda sat; yükseliş CHoCH'unda
    (alim=1 ise yükseliş BOS'unda da) geri al."""
    k: int
    alim: int
    s: float
    b: float
    t: int

    def anahtar(self):
        return ("yapi", self.k, self.alim)

    def metin(self) -> str:
        al = "yükseliş CHoCH/BOS" if self.alim else "yükseliş CHoCH"
        return (f"swing {self.k} gün; düşüş CHoCH -> %{self.s*100:.0f} sat; {al} -> geri al "
                f"(nakit %{self.b*100:.0f}); bekleme {_bek(self.t)}")


@dataclass(frozen=True)
class FvgParam:
    """FVG (3 mum boşluğu): j günü dusuk[j] > yuksek[j-2] ise yükseliş FVG'si
    [yuksek[j-2], dusuk[j]]; yuksek[j] < dusuk[j-2] ise düşüş FVG'si [yuksek[j], dusuk[j-2]].
    Boşluk, orta mumun açılışına göre en az %en_az olmalı ve en fazla 'yas' gün yaşar.
    Kapanış doldurulmamış bir yükseliş FVG'sinin üst kenarına ya da altına inince geri al;
    doldurulmamış bir düşüş FVG'sinin alt kenarına ya da üstüne çıkınca sat. Kullanılan
    boşluk silinir."""
    en_az: float
    yas: int
    s: float
    b: float
    t: int

    def anahtar(self):
        return ("fvg", self.en_az, self.yas)

    def metin(self) -> str:
        return (f"FVG en az %{self.en_az*100:g}, en çok {self.yas} gün; düşüş FVG'sine çıkınca "
                f"%{self.s*100:.0f} sat; yükseliş FVG'sine inince geri al (nakit %{self.b*100:.0f}); "
                f"bekleme {_bek(self.t)}")


def _bek(t: int) -> str:
    return "yok" if t == 0 else f"{t} gün"


AILELER = {
    "destek": (DestekParam, {"k": [3, 5, 10], "N": [90, 180, 365], "z": [0.02, 0.05, 0.10], **ORTAK}),
    "hacim": (HacimParam, {"K": [20, 50], "kat": [1.5, 2.0, 3.0], "r": [0.03, 0.07, 0.15], **ORTAK}),
    "yapi": (YapiParam, {"k": [3, 5, 10], "alim": [0, 1], **ORTAK}),
    "fvg": (FvgParam, {"en_az": [0.0, 0.02, 0.05], "yas": [30, 90, 365], **ORTAK}),
}
AILE_AD = {"destek": "Destek/direnç", "hacim": "Hacim", "yapi": "BOS/CHoCH", "fvg": "FVG"}


# ---------------------------------------------------------------- işaretler

def isaretler(mum: Mum, p) -> tuple[np.ndarray, np.ndarray]:
    """(sat, al) boolean dizileri; i. eleman yalnız 0..i verisiyle hesaplanır."""
    n = len(mum)
    sat = np.zeros(n, bool)
    al = np.zeros(n, bool)
    c = mum.kapanis
    if isinstance(p, DestekParam):
        sw = sorted(swingler(mum, p.k))
        tepe, dip, j = [], [], 0
        yakin_r = np.zeros(n, bool)
        yakin_s = np.zeros(n, bool)
        for i in range(n):
            while j < len(sw) and sw[j][0] <= i:
                (tepe if sw[j][2] == "tepe" else dip).append((sw[j][1], sw[j][3]))
                j += 1
            yakin_r[i] = any(g >= i - p.N and h * (1 - p.z) <= c[i] <= h for g, h in tepe)
            yakin_s[i] = any(g >= i - p.N and lo <= c[i] <= lo * (1 + p.z) for g, lo in dip)
        sat, al = _olaya(yakin_r), _olaya(yakin_s)
    elif isinstance(p, HacimParam):
        h = pd.Series(mum.hacim)
        ort = h.shift(1).rolling(p.K).mean().to_numpy()  # bugünü dahil etmeden son K gün
        with np.errstate(divide="ignore", invalid="ignore"):
            kat = mum.hacim / ort
            getiri = c / np.r_[np.nan, c[:-1]] - 1
        yuksek_hacim = np.nan_to_num(kat, nan=0.0) >= p.kat
        sat = yuksek_hacim & (np.nan_to_num(getiri, nan=0.0) >= p.r)
        al = yuksek_hacim & (np.nan_to_num(getiri, nan=0.0) <= -p.r)
    elif isinstance(p, YapiParam):
        for kind, i in yapi_olaylari(mum, p.k):
            if kind == "dusus_choch":
                sat[i] = True
            elif kind == "yukselis_choch" or (p.alim and kind == "yukselis_bos"):
                al[i] = True
    elif isinstance(p, FvgParam):
        y, d, o = mum.yuksek, mum.dusuk, mum.acilis
        boga, ayi = [], []  # (oluşum günü, alt, üst)
        for i in range(n):
            boga = [f for f in boga if i - f[0] <= p.yas]
            ayi = [f for f in ayi if i - f[0] <= p.yas]
            kalan = [f for f in boga if not c[i] <= f[2]]
            if len(kalan) < len(boga):
                al[i] = True
            boga = kalan
            kalan = [f for f in ayi if not c[i] >= f[1]]
            if len(kalan) < len(ayi):
                sat[i] = True
            ayi = kalan
            # bugün oluşan boşluk ancak yarından itibaren kullanılır
            if i >= 2:
                if d[i] > y[i - 2] and d[i] - y[i - 2] >= p.en_az * o[i - 1]:
                    boga.append((i, y[i - 2], d[i]))
                if y[i] < d[i - 2] and d[i - 2] - y[i] >= p.en_az * o[i - 1]:
                    ayi.append((i, y[i], d[i - 2]))
    else:
        raise TypeError(p)
    return sat, al


def yapi_olaylari(mum: Mum, k: int) -> list[tuple[str, int]]:
    """BOS/CHoCH olayları: (tür, gün). Yalnız o güne kadar onaylanmış swing'ler kullanılır."""
    sw = sorted(swingler(mum, k))
    c = mum.kapanis
    H = L = None  # [fiyat, kırıldı mı]
    yon, j, olaylar = 0, 0, []
    for i in range(len(mum)):
        while j < len(sw) and sw[j][0] <= i:
            if sw[j][2] == "tepe":
                H = [sw[j][3], False]
            else:
                L = [sw[j][3], False]
            j += 1
        if H is not None and not H[1] and c[i] > H[0]:
            olaylar.append(("yukselis_choch" if yon == -1 else "yukselis_bos", i))
            yon, H[1] = 1, True
        elif L is not None and not L[1] and c[i] < L[0]:
            olaylar.append(("dusus_choch" if yon == 1 else "dusus_bos", i))
            yon, L[1] = -1, True
    return olaylar


class IsaretDeposu:
    """İşaretleri gösterge anahtarına göre bir kez hesaplar."""

    def __init__(self, mum: Mum):
        self.mum = mum
        self._d = {}

    def __call__(self, p):
        a = p.anahtar()
        if a not in self._d:
            self._d[a] = isaretler(self.mum, p)
        return self._d[a]


# ---------------------------------------------------------------- simülasyon

def teknik_simule(seri: Seri, p, m: Maliyet, depo: IsaretDeposu, bas: int = 0,
                  son: int | None = None, durum: Durum | None = None):
    """Kısa kural motorunun aynısı; işareti teknik kuraldan alır. Nakit kısa kovada tutulur."""
    son = len(seri) - 1 if son is None else son
    d = durum if durum is not None else Durum()
    kova = d.kisa
    sat, al = depo(p) if p is not None else (None, None)
    deger = np.empty(son - bas + 1)
    for i in range(bas, son + 1):
        o = seri.acilis[i]
        for tur, _, oran, _ in d.bekleyen:
            if tur == "sat":
                _sat(d, kova, oran, o, m, i, "kisa")
                if kova.kapali_giris:
                    kova.parca = KADEME_PARCA
            else:
                _al(d, kova, kova.nakit * oran, o, m, i, "kisa")
                if kova.kapali_giris and kova.nakit <= 1e-9:
                    kova.nakit, kova.parca, kova.kapali_giris = 0.0, 0, False
        d.bekleyen = []

        if seri.ay_basi[i]:
            d.coin += coin_al(m.aylik, o, m)
            if kova.nakit > 1e-9 and (
                    kova.parca > 0 or (p is not None and p.t > 0 and kova.son_satis_gun >= 0
                                       and i - kova.son_satis_gun >= p.t)):
                if kova.parca == 0:
                    kova.parca = KADEME_PARCA
                _al(d, kova, kova.nakit / kova.parca, o, m, i, "kisa-bekleme")
                kova.parca -= 1
                if kova.parca == 0:
                    kova.nakit = 0.0 if kova.nakit < 1e-9 else kova.nakit
                    kova.kapali_giris = False

        if p is not None and not kova.kapali_giris:
            if sat[i] and d.coin > 0 and (kova.son_satis_gun < 0
                                          or i - kova.son_satis_gun >= SATIS_ARASI):
                d.bekleyen.append(("sat", "kisa", p.s, None))
            elif al[i] and kova.nakit > 1e-9:
                d.bekleyen.append(("al", "kisa", p.b, None))
        deger[i - bas] = d.coin * seri.kapanis[i] + d.nakit()
    return d, deger


def _motor(depo: IsaretDeposu):
    def sim(seri, pk, pu, m, bas, son, d):
        return teknik_simule(seri, pk, m, depo, bas, son, d)
    return sim


# ---------------------------------------------------------------- arama + ileri yürüyüş

def aile_analizi(df: pd.DataFrame, aile: str, m: Maliyet, depo: IsaretDeposu | None = None,
                 seri: Seri | None = None) -> dict:
    """Bir aile için: ızgara, yıl yıl seçim (yalnız geçmişle), zincir sonucu."""
    seri = seri or Seri.tablodan(df)
    depo = depo or IsaretDeposu(Mum.tablodan(df))
    sinif, eksen = AILELER[aile]
    _, taban = dca(seri, m)
    kat_listesi = katlar(seri)
    if not kat_listesi:
        raise ValueError("Veri ileri yürüyüş için çok kısa; en az 2 tam takvim yılı gerekli.")
    params, komsu = izgara(eksen, sinif)
    V = np.empty((len(params), len(seri)))
    for j, p in enumerate(params):
        _, V[j] = teknik_simule(seri, p, m, depo)
    secimler = [sec(V, taban, komsu, k["egitim_son"], params)[0] for k in kat_listesi]
    son_p, _, ham = sec(V, taban, komsu, len(seri) - 1, params)
    iy = zincir(seri, kat_listesi, secimler, [None] * len(kat_listesi), m, sim=_motor(depo))
    return {
        "kombinasyon": len(params),
        "secilen": None if son_p is None else asdict(son_p),
        "metin": son_p.metin() if son_p else "kapalı (düz alım)",
        "egitim_ici_oran": math.exp(ham),
        "kat_secimleri": [{"yil": k["yil"], "param": None if p is None else asdict(p)}
                          for k, p in zip(kat_listesi, secimler)],
        "kapali_yil": sum(p is None for p in secimler),
        "ileri_yuruyus": iy,
    }


def coin_teknik(df: pd.DataFrame, m: Maliyet) -> dict:
    """Bir coin için dört ailenin tümü."""
    seri = Seri.tablodan(df)
    depo = IsaretDeposu(Mum.tablodan(df))
    return {"veri_bas": seri.tarih[0], "veri_son": seri.tarih[-1],
            "aileler": {a: aile_analizi(df, a, m, depo, seri) for a in AILELER}}


# ---------------------------------------------------------------- komut

def ozet_tablo(sonuc: dict) -> dict:
    """Her aile: DOGE eğitim içi, DOGE zincir, kaç coinde düz alımı geçti, geometrik ortalama."""
    tablo = {}
    for aile in AILELER:
        oranlar = {c: r["aileler"][aile]["ileri_yuruyus"]["zincir_oran"]
                   for c, r in sonuc.items()}
        doge = sonuc.get("DOGE", {}).get("aileler", {}).get(aile)
        tablo[aile] = {
            "doge_egitim_ici": doge["egitim_ici_oran"] if doge else None,
            "doge_zincir": doge["ileri_yuruyus"]["zincir_oran"] if doge else None,
            "doge_en_iyi_yil_haric": doge["ileri_yuruyus"]["en_iyi_yil_haric"] if doge else None,
            "gecen": sum(o > 1 + 1e-9 for o in oranlar.values()),
            "kapali_kalan": sum(abs(o - 1) <= 1e-9 for o in oranlar.values()),
            "toplam": len(oranlar),
            "geometrik_ortalama": float(np.exp(np.mean(np.log(list(oranlar.values()))))),
            "coinler": oranlar,
        }
    return tablo


def tablo_metni(cikti: dict) -> str:
    s = ["Teknik kurallar - görmediği yıllarda düz aylık alıma oran (1'in üstü = geçti):",
         f"{'Kural':<15}{'DOGE eğitim':>12}{'DOGE görülmeyen':>17}{'en iyi yıl hariç':>18}"
         f"{'geçen coin':>12}{'geo. ort.':>11}"]
    for aile, t in cikti["ozet"].items():
        s.append(f"{AILE_AD[aile]:<15}{t['doge_egitim_ici']:>12.3f}{t['doge_zincir']:>17.3f}"
                 f"{t['doge_en_iyi_yil_haric']:>18.3f}{t['gecen']:>8}/{t['toplam']:<3}"
                 f"{t['geometrik_ortalama']:>11.3f}")
    s.append("Çoklu deneme uyarısı: bu depoda ~40 kural ailesi denendi; birkaçının şans eseri "
             "iyi çıkması beklenir.")
    s.append("Bunlar geçmiş testtir; yatırım tavsiyesi değildir.")
    return "\n".join(s)


def komut_teknik(ayar: dict, guncelle: bool = False) -> dict:
    """Önce DOGE, sonra diğer coinler; sonuc/teknik.json'a yazar."""
    import json
    from datetime import datetime, timezone

    from .ayarlar import yol
    from .coinler import _tablo, semboller

    m = Maliyet(ayar["aylik_tutar"], ayar["komisyon"], ayar["kayma"])
    sira = semboller(ayar)
    sira = {"DOGE": sira.pop("DOGE"), **sira} if "DOGE" in sira else sira
    sonuc, atlanan = {}, []
    for coin, sembol in sira.items():
        df = _tablo(ayar, sembol, guncelle)
        if len(df) == 0:
            atlanan.append(f"{coin} (veri yok)")
            continue
        try:
            sonuc[coin] = coin_teknik(df, m)
        except ValueError:
            atlanan.append(f"{coin} (geçmişi çok kısa)")
            continue
        print(f"{coin}: " + ", ".join(
            f"{AILE_AD[a]} x{r['ileri_yuruyus']['zincir_oran']:.3f}"
            for a, r in sonuc[coin]["aileler"].items()), flush=True)
    cikti = {"tarih": datetime.now(timezone.utc).date().isoformat(),
             "ayarlar": {"komisyon": m.komisyon, "kayma": m.kayma, "satis_arasi": SATIS_ARASI},
             "ozet": ozet_tablo(sonuc), "atlanan": atlanan,
             "coinler": {c: {"veri_bas": r["veri_bas"], "veri_son": r["veri_son"],
                             "aileler": {a: {k: v for k, v in x.items() if k != "ileri_yuruyus"}
                                         | {"ileri_yuruyus": {k: v for k, v in x["ileri_yuruyus"].items()
                                                              if not k.startswith("_") and k != "kalan_nakit"}}
                                         for a, x in r["aileler"].items()}}
                         for c, r in sonuc.items()}}
    hedef = yol(ayar, "sonuc_dosyasi").parent / "teknik.json"
    hedef.parent.mkdir(parents=True, exist_ok=True)
    hedef.write_text(json.dumps(cikti, ensure_ascii=False, indent=1, default=float) + "\n",
                     encoding="utf-8")
    print(tablo_metni(cikti))
    if atlanan:
        print("Atlanan: " + ", ".join(atlanan))
    print(f"Kaydedildi: {hedef}")
    return cikti

"""Plasebo testi: teknik kuralların işaretleri rastgele günlere dağıtılırsa sonuç ne olur?

Her parametre kombinasyonunun sat/al işaret sayısı aynı kalır, yalnız günleri karıştırılır.
Seçim ve ileri yürüyüş aynen yapılır. Gerçek işaretin görülmeyen yıllardaki zincir oranı,
rastgele işaretlerin dağılımının çok üstünde değilse, kazancın kaynağı teknik analiz değil
"sat - nakitte bekle" yapısının o dönemle (ör. düşüş piyasası) uyumudur.

Kullanım: .venv\\Scripts\\python.exe denetim\\teknik_plasebo.py [COIN] [TEKRAR]
"""

import sys
import zlib
from pathlib import Path

import numpy as np

KOK = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KOK))

from kripto_sinyal import veri  # noqa: E402
from kripto_sinyal.simulasyon import Maliyet, Seri  # noqa: E402
from kripto_sinyal.teknik import AILE_AD, AILELER, IsaretDeposu, Mum, aile_analizi  # noqa: E402


class KarisikDepo(IsaretDeposu):
    def __init__(self, mum, tohum):
        super().__init__(mum)
        self.tohum = tohum

    def __call__(self, p):
        a = p.anahtar()
        if a not in self._d:
            sat, al = IsaretDeposu.__call__(self, p)
            r = np.random.default_rng(zlib.crc32(repr((self.tohum, a)).encode()))
            self._d[a] = (r.permutation(sat), r.permutation(al))
        return self._d[a]


def main():
    coin = sys.argv[1] if len(sys.argv) > 1 else "DOGE"
    tekrar = int(sys.argv[2]) if len(sys.argv) > 2 else 20
    df = veri.oku(KOK / "veri", coin + "USDT")
    seri, m = Seri.tablodan(df), Maliyet()
    print(f"{coin}: {df['tarih'].iloc[0]} .. {df['tarih'].iloc[-1]}, {tekrar} rastgele tekrar")
    for aile in AILELER:
        gercek = aile_analizi(df, aile, m, IsaretDeposu(Mum.tablodan(df)), seri)
        g = gercek["ileri_yuruyus"]["zincir_oran"]
        plasebo = []
        for t in range(tekrar):
            depo = KarisikDepo(Mum.tablodan(df), t)
            plasebo.append(aile_analizi(df, aile, m, depo, seri)["ileri_yuruyus"]["zincir_oran"])
        p = np.array(plasebo)
        print(f"{AILE_AD[aile]:<14} gerçek x{g:.3f} | rastgele medyan x{np.median(p):.3f}, "
              f"%10-%90 x{np.quantile(p, .1):.3f}-x{np.quantile(p, .9):.3f}, "
              f"gerçekten iyi ya da eşit: {int((p >= g).sum())}/{tekrar}", flush=True)


if __name__ == "__main__":
    main()

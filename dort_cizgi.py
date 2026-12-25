"""
Dört çizgi kasası — BTC için İKİNCİ sanal izleme kasası (25.12.2026, kullanıcı onayı).

Kural (finans-merkezi Q16b, aday A — "haftalık karar + %2 bant"):
  Dört çizgi, KAPANMIŞ mumlardan: haftalık EMA20, haftalık CDLTRD (HullMA 20), haftalık SMA30 (Weinstein),
  aylık SMA10 (Faber; hafta kapanışında bilinen son kapanmış ay).
  Her çizgi için ayrı durum: haftalık kapanış > çizgi × 1,02 → içeride; < çizgi × 0,98 → dışarıda; arada → önceki durum.
  Hedef pay = içeride olunan çizgi sayısı ÷ 4 (0, ¼, ½, ¾, 1). Karar yalnız hafta kapanışında (pazar 23:59 UTC) değişir;
  motor ertesi gün (pazartesi) kasayı hedefe getirir. İşlem maliyeti %0,1.
Geçmiş test (2008–2024, TL bazlı BTC): 2019–24 yıllık faiz üstü %93, en büyük düşüş %41 (F10: %80 / %68). Portföy
testinde F10'u geçemedi; bu kasa yalnız BTC için İLERİYE DÖNÜK izleme içindir. Ana motora dokunmaz.
Sanal (kağıt üstünde) işlemdir. Gerçek emir göndermez. Yatırım tavsiyesi değildir.
"""
import numpy as np
import pandas as pd

DOSYA = "cuzdan_dort_cizgi.json"
BASLANGIC_NAKIT = 10000.0
BANT = 0.02
MALIYET = 0.001
CIZGILER = [("ema20", "Haftalık EMA20"), ("cdltrd", "Haftalık CDLTRD"), ("sma30", "Haftalık SMA30 (Weinstein)"),
            ("faber", "Aylık SMA10 (Faber)")]


def _wma(s, n):
    w = np.arange(1, n + 1)
    return s.rolling(n).apply(lambda x: np.dot(x, w) / w.sum(), raw=True)


def _hma(s, n=20):
    return _wma(2 * _wma(s, n // 2) - _wma(s, n), int(np.sqrt(n)))


def durumlar(gunluk):
    """Kapanmış günlük mumlardan haftalık durum tablosu. Son satır = son kapanmış hafta."""
    c = gunluk["Close"]
    hafta = c.resample("W-SUN").last().dropna()
    if hafta.index[-1] > c.index[-1]:                      # süren hafta: kapanmamış, at
        hafta = hafta.iloc[:-1]
    ay = c.resample("ME").last().dropna()
    if ay.index[-1] > c.index[-1]:
        ay = ay.iloc[:-1]
    W = pd.DataFrame({"kapanis": hafta,
                      "ema20": hafta.ewm(span=20, adjust=False).mean().where(np.arange(len(hafta)) >= 19),
                      "cdltrd": _hma(hafta), "sma30": hafta.rolling(30).mean()})
    faber = ay.rolling(10).mean()
    faber.index = faber.index + pd.Timedelta(days=1)      # ay kapandıktan sonraki günden bilinir
    W["faber"] = faber.reindex(faber.index.union(W.index)).ffill().reindex(W.index)
    W = W.dropna()
    for k, _ in CIZGILER:
        s, out = 0.0, []
        for kap, L in zip(W["kapanis"], W[k]):
            if kap > L * (1 + BANT):
                s = 1.0
            elif kap < L * (1 - BANT):
                s = 0.0
            out.append(s)
        W[f"{k}_ic"] = out
    W["pay"] = W[[f"{k}_ic" for k, _ in CIZGILER]].sum(axis=1) / 4
    return W


def calistir(gunluk, oku, kaydet, kuru=False):
    """oku(dosya, bos) / kaydet(veri, dosya, mesaj): motorun GitHub cüzdan işlevleri."""
    W = durumlar(gunluk)
    son = W.iloc[-1]
    fiyat = float(gunluk["Close"].iloc[-1])
    gun = gunluk.index[-1].strftime("%Y-%m-%d")
    bos = {"nakit": BASLANGIC_NAKIT, "btc": 0.0, "pay": 0.0, "islem_gecmisi": [], "baslangic": gun}
    cz = oku(DOSYA, bos)
    if cz.get("son_durum", {}).get("gun") == gun:
        print("⏸️ Dört çizgi kasası: bu gün zaten işlendi.")
        return
    hedef = float(son["pay"])
    toplam = cz["nakit"] + cz["btc"] * fiyat
    fark = hedef * toplam - cz["btc"] * fiyat
    islem = None
    if abs(fark) > 1.0:                                   # 1 $'dan küçük farkı yok say
        if fark > 0:
            tutar = min(fark, cz["nakit"] / (1 + MALIYET))
            cz["btc"] += tutar / fiyat
            cz["nakit"] -= tutar * (1 + MALIYET)
            islem = ("AL", tutar)
        else:
            miktar = min(-fark / fiyat, cz["btc"])
            cz["btc"] -= miktar
            cz["nakit"] += miktar * fiyat * (1 - MALIYET)
            islem = ("SAT", miktar * fiyat)
        cz["islem_gecmisi"].append({"Tarih": gun + "T23:59:00", "Tip": f"{islem[0]} (pay {cz.get('pay', 0) * 4:.0f}/4 → "
                                    f"{hedef * 4:.0f}/4)", "Fiyat": fiyat, "Tutar": round(islem[1], 2)})
    cz["pay"] = hedef
    cz["son_durum"] = {
        "gun": gun, "hafta": W.index[-1].strftime("%Y-%m-%d"), "haftalik_kapanis": float(son["kapanis"]),
        "pay": hedef, "fiyat": fiyat, "karar": islem[0] if islem else "YOK",
        "cizgiler": {k: {"ad": ad, "deger": float(son[k]), "icerde": bool(son[f"{k}_ic"])} for k, ad in CIZGILER}}
    toplam = cz["nakit"] + cz["btc"] * fiyat
    print(f"🧮 Dört çizgi kasası (hafta {W.index[-1]:%Y-%m-%d}): pay {hedef * 4:.0f}/4 · "
          + " · ".join(f"{ad.split(' (')[0]} {'✓' if son[f'{k}_ic'] else '✗'}" for k, ad in CIZGILER)
          + f" · karar {islem[0] if islem else 'YOK'} · toplam {toplam:,.2f} $")
    if not kuru:
        kaydet(cz, DOSYA, f"🧮 Dört çizgi kasası {gun}: {islem[0] if islem else 'işlem yok'}")

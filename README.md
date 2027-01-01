# 7/24 Piyasa X Botu

Evdeki bilgisayar kapalıyken bile **GitHub Actions** üzerinde her **15 dakikada bir** çalışan, yerli ve yabancı finans kaynaklarını tarayıp önemli haberleri **X Premium** taslağı olarak **Telegram**'a gönderen ücretsiz (0 TL) bot.

## Taranan Kaynaklar
- **KAP** (anlık şirket bildirimleri, geri alımlar, sözleşmeler, bilançolar)
- **Bloomberg HT**, **CNBC-e**, **ForInvest (`foreks.com`)**, **Investing.com Türkiye**, **Matriks**, **Finnet 2000**
- **Resmî Gazete, TCMB, SPK, BDDK** ve **Aracı Kurum Hedef Fiyat / Bültenleri**
- **Küresel Kaynaklar:** CNBC Markets, Yahoo Finance, Reuters, Bloomberg, The Economist, Goldman Sachs, JPMorgan, Morgan Stanley, Barclays

## Kurulum İçin Tek Yapman Gereken (3 Şifre)
Bu depoda **Settings → Secrets and variables → Actions → New repository secret** yolunu açıp şu 3 anahtarı ekle:

1. `TELEGRAM_TOKEN` — BotFather'dan aldığın şifre
2. `TELEGRAM_CHAT_ID` — Kendi Telegram Chat ID numaran
3. `GEMINI_API_KEY` — Google AI Studio'dan aldığın `AIza...` anahtarı

## İlk Test
Üst menüden **Actions → 7/24 Piyasa X Tarama Botu → Run workflow** tuşuna basıp `test_mode: true` ile çalıştır. 30–60 saniye içinde Telegram'ına ilk test mesajı düşecektir.

## Nasıl Durdurulur?
İstediğin zaman **Actions → 7/24 Piyasa X Tarama Botu → Sağ üstteki `...` → Disable workflow** diyerek durdurabilir, aynı yerden tekrar açabilirsin.

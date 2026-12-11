# Rencana Platform Paper Trading: Meme Coin + Futures

Dibuat: 2026-12-11. Status: rencana, menunggu persetujuan nas.

## 1. Tujuan

Satu platform paper trading (simulasi tanpa uang sungguhan) untuk dua pasar: meme coin (spot DEX Solana) dan futures crypto (perpetual). Platform dipakai untuk menguji strategi secara jujur sebelum ada uang sungguhan. Setelah platform selesai, strategi dibuat dan diuji dengan jurnal minimal 2 bulan, lalu evaluasi 1 bulan.

## 2. Pendekatan

Rekomendasi: **build dari awal** (Python 3.12 + ccxt + pandas + Streamlit), satu codebase untuk dua pasar.

- Alasan: inti platform adalah mesin simulasi yang jujur (slippage meme coin, filter rug, funding dan likuidasi futures) plus satu jurnal dan satu dashboard. Kalau pakai Freqtrade untuk futures, bagian meme coin tetap harus custom, jadi akhirnya merawat dua sistem.
- Freqtrade tetap dipakai sebagai **pembanding validasi** untuk simulasi futures, bukan sebagai basis.
- Alternatif: hybrid (Freqtrade untuk futures + modul meme coin custom). Lebih cepat di futures, tapi dua codebase dan dua jurnal yang harus digabung.

## 3. Fitur MVP (fase build)

1. Data meme coin: DexScreener (pair baru, harga, likuiditas, volume), Helius (transaksi, holder), RugCheck/GoPlus/Honeypot.is (skor risiko).
2. Data futures: Binance public API via ccxt (klines, mark price, funding, open interest).
3. Mesin order simulasi: market/limit, slippage jujur (walk-the-pool / rumus bonding curve; tolak order di atas 1% likuiditas pool; asumsi konservatif 5-10% untuk microcap), fee DEX dan CEX, funding futures, margin isolated dan likuidasi terhadap mark price.
4. Dua dompet virtual terpisah: meme coin dan futures (masing-masing mis. 1.000 USDT virtual).
5. Framework strategi plug-in: strategi ditulis sebagai modul terpisah, gampang tambah dan ganti.
6. Jurnal trade otomatis: entry, exit, alasan, slippage, fee, funding, durasi, hasil; plus log penolakan (sinyal yang ditolak filter dan alasannya).
7. Dashboard Streamlit: portofolio, equity curve, daftar trade, statistik (win rate, profit factor, max drawdown, expectancy), dan tampilan base rate yang jujur.
8. Backtest walk-forward pesimistis + fragility test (hapus 3 trade terbaik, hasil harus tetap tidak negatif).
9. Kill switch dan filter risiko: filter rug pull, batas ukuran posisi, batas kerugian harian.
10. Mode demo/testnet sebagai pembanding (Binance Demo, Bybit Demo): hasil paper trading dibandingkan dengan demo exchange.

## 4. Fitur lanjutan (setelah evaluasi)

- WebSocket harga real-time, alert Telegram.
- Strategi tambahan dan optimasi parameter (dengan guard anti-overfitting).
- Multi-exchange dan multi-chain.
- Export laporan (PDF/Markdown) dan mode paper trading lanjutan.
- Integrasi testnet untuk eksekusi simulasi yang lebih dekat dengan live.

## 5. Arsitektur (6 modul)

1. Ingestion + cache (DexScreener, Helius, Binance public API).
2. Mesin order simulasi.
3. Portofolio (dua dompet virtual).
4. Strategi (plug-in).
5. Manajemen risiko / kill switch.
6. Jurnal + dashboard.

## 6. Roadmap

- Fase 0 setup (1-2 hari): repo, struktur proyek, koneksi API gratis, cek limit.
- Fase 1 build MVP (2-4 minggu): 6 modul di atas, urutan fondasi, data, mesin simulasi, strategi dan jurnal, backtest, forward test 7-14 hari.
- Fase 2 strategi (1 minggu): 2-3 strategi awal (meme coin: filter rug + momentum; futures: trend/momentum + manajemen risiko), parameter ditulis sebelum testing.
- Fase 3 testing + jurnal (2 bulan): paper trading berjalan, jurnal harian, log penolakan, tidak boleh ubah strategi di tengah jalan tanpa mencatatnya sebagai strategi baru.
- Fase 4 evaluasi (1 bulan): analisis hasil, fragility test, bandingkan dengan demo exchange, keputusan: lanjut, iterasi, atau hentikan strategi.
- Fase 5 keputusan lanjut: kalau lolos, putuskan langkah berikut (mis. live kecil, tambah strategi, atau scale up). Kalau tidak lolos, iterasi atau ganti strategi.

Total: sekitar 3,5-4,5 bulan dari mulai build sampai selesai evaluasi.

## 7. Jurnal (yang dicatat)

Setiap trade: tanggal, pasar, token/pair, arah, ukuran, harga entry/exit, alasan entry (sinyal), slippage, fee, funding, durasi, hasil, catatan. Setiap penolakan: sinyal yang ditolak filter + alasan. Setiap hari: kondisi market dan ringkasan. Semua parameter strategi dicatat sebelum testing dimulai.

## 8. Kriteria evaluasi (disepakati sebelum testing)

- Jumlah trade minimal (mis. 30+ per strategi).
- Profit factor di atas 1,2 setelah fee, slippage, dan funding.
- Max drawdown di bawah batas yang disepakati.
- Expectancy positif dan win rate tercatat.
- Fragility test lolos: hapus 3 trade terbaik, hasil tetap tidak negatif.
- Konsisten antar bulan, bukan hanya satu bulan bagus.
- Kriteria ini ditetapkan sebelum testing supaya tidak digeser di tengah jalan.

## 9. Risiko dan jebakan

- Fill di harga close tanpa biaya, overfitting, survivorship dan look-ahead bias, mengabaikan fee/funding/likuidasi, menganggap demo sama dengan live.
- Data meme coin: token mati mendadak, rug pull, likuiditas tipis, sentimen palsu.
- Semua gratis: tidak ada API berbayar, tidak ada VPS berbayar untuk MVP. Build dan uji awal di laptop atau mesin InstaBox dev (izin nas 2026-12-11; mesin ini bukan always-on: auto-pause 30 menit, maks run 120 menit). Always-on saat testing 2 bulan pakai Oracle Always Free.

## 10. Deploy (diputuskan nas 2026-12-11)

- Target deploy: mesin InstaBox `dev` (4 vCPU, 8 GB RAM, 20 GB /data, Python 3.13.5, Node tersedia). Mesin sempat suspended, di-resume Neo 2026-12-11 08:23 WIB dan ready.
- Akses lewat domain: subdomain `paper.nasspace.my.id` via Cloudflare Tunnel (cloudflared di mesin). Tunnel belum dibuat: token Cloudflare saat ini (template Edit Cloudflare Workers) ditolak 403 saat membuat tunnel. Butuh token dengan tambahan Account Cloudflare Tunnel: Edit + Zone DNS: Edit.
- Temuan penting 2026-12-11: dari mesin InstaBox, DexScreener (api + web), GeckoTerminal, dan Solscan TIDAK bisa dijangkau (DNS gagal). Yang bisa: Binance, CoinGecko, Helius (401 = butuh key), Birdeye public-api (301), GitHub. Dampak: sumber data meme coin di InstaBox harus pakai Helius/Birdeye, atau proxy lewat Cloudflare Worker yang mengambil DexScreener/GeckoTerminal.
- Akses hanya jalan selama mesin running (maks 120 menit per run, auto-pause 30 menit idle). Kalau mesin suspend, minta Neo untuk resume.

## 11. Peran

- Neo: orchestrator dan build lead; Exec membantu build modul lewat hub (paralel).
- Nas: pemilik keputusan (pendekatan, kriteria evaluasi, lanjut atau berhenti).

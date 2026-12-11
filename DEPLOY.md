# Deploy Paper Trading MVP

Status: LIVE 2026-12-11 ~09:12 WIB, terverifikasi lewat curl.

- URL: https://paper.nasspace.my.id (HTTP 200, Streamlit shell, `/_stcore/health` = ok)
- Repo: https://github.com/nasmakesfun/paper-trading (publik, akun nasmakesfun)
- Mesin: InstaBox `dev`, id `m_agrfw5cjv5pppnlakw75as53za`, 4 vCPU / 8 GB RAM
- Kode di mesin: `/data/workspace/paper-trading` (persistent, /data)
- Venv di mesin: `/data/workspace/paper-trading/venv` (Python 3.13.5)
- Streamlit: port 8501, `curl http://127.0.0.1:8501/` = 200 di mesin
- cloudflared: 2026.12.0 di `/usr/local/bin/cloudflared`
- Tunnel: id `774c2629-e6e8-46a3-a45b-f9280d84be4f`, nama `paper-trading`
- Kredensial tunnel: `/data/home/.cloudflared/774c2629-e6e8-46a3-a45b-f9280d84be4f.json` (mode 600)
- Config tunnel: `/data/home/.cloudflared/config.yml`, ingress `paper.nasspace.my.id` -> `http://localhost:8501`
- DNS: CNAME `paper.nasspace.my.id` -> `774c2629-e6e8-46a3-a45b-f9280d84be4f.cfargotunnel.com`, proxied, record id `c21cd03d5ec8cf831b17cfad49896444`
- Cloudflare account id `2216b58e11f13527257eff3b1a1f239b`, zone `nasspace.my.id` id `9dc70d52d713bd11eb35148e0af29fdb`
- Token Cloudflare baru (Tunnel Edit + DNS Edit + Zone Read) terverifikasi aktif, id `582a42bb0e84dd78745488256a955f13`. Catatan: token ini TIDAK punya Account:Read, jadi `GET /accounts` return `[]`; pakai account id di atas secara langsung, jangan pakai helper `account_id()`.

## Restart setelah mesin suspend/resume

Mesin bukan always-on: maks run 120 menit, auto-suspend 30 menit idle. Run 2026-12-11 dimulai 08:23 WIB, habis ~10:23 WIB.

```bash
# 1. Resume mesin (dari VM Neo):
python3 ~/workspace/custom-connectors/custom.instabox/bin/instabox.py resume m_agrfw5cjv5pppnlakw75as53za
# 2. Di mesin, jalankan:
bash /data/workspace/paper-trading/scripts/start.sh
```

## Yang sudah jalan

- 6 modul: ingestion (Binance via ccxt public, CoinGecko, Birdeye, DexScreener via proxy Worker), engine (slippage jujur, reject order >1% likuiditas, fee DEX/CEX, funding, likuidasi), portfolio (2 dompet virtual @1000 USDT), risk (batas posisi 20%, daily loss 100 USDT, kill switch, skor rug), journal (SQLite `data/journal.db`), backtest (walk-forward 3 fold + fragility test).
- Data proxy DexScreener/GeckoTerminal LIVE 2026-12-11 ~09:19 WIB: Worker `paper-trading-data-proxy`, URL https://paper-trading-data-proxy.nasstock80.workers.dev, `GET /health` = 200. Ingestion `get_dexscreener_price` dan `get_dexscreener_token_pairs` sudah pakai proxy ini (`config.data_proxy_url`, bisa di-override env `DATA_PROXY_URL`). Terverifikasi lokal: token pairs WSOL return 30 pair, top SOL/USDC $58.12 likuiditas $14.1M; harga pair SOL/USDC $58.20 likuiditas $102,671.
- Strategi: `meme_momentum_rugfilter`, `futures_trend`.
- Dashboard Streamlit: portofolio, equity curve, statistik, tabel trade/rejection, harga live, demo trade, panel backtest, kill switch.
- Test: `python3 -m py_compile app/*.py tests/*.py` OK, `python3 tests/test_smoke.py` passed (lokal dan di mesin).

## Yang masih stub / batasan

- DexScreener langsung tetap tidak bisa dijangkau dari InstaBox (DNS gagal); sekarang lewat proxy Worker di atas. Catatan rate limit: DexScreener sempat return 429 sekali saat tes, retry berhasil, itu rate limit transient upstream, bukan bug. GeckoTerminal via proxy return 429 upstream CoinGecko, itu batasan upstream, bukan blocker.
- Portfolio long-only; futures short hanya di level engine (`check_liquidation` handle short).
- Backtest: tiap fold strategi dipanggil sekali, jadi tiap fold maksimal 1 trade; butuh strategi multi-sinyal untuk hasil walk-forward yang bermakna.
- Walk-forward butuh 51 bar untuk `futures_trend`; panel backtest fetch 300 klines.
- OmniRoute gateway: `~/workspace/omniroute/start.sh`, health ok, model `auto/deepseek` routing ke TokenHarbor `deepseek-v4.1-flash:free`. OpenCode 1.19.6 di `~/workspace/opencode/`, jalankan `opencode run` dengan `< /dev/null`.

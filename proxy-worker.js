// Cloudflare Worker proxy for paper-trading data sources that InstaBox cannot reach.
// Problem (2026-12-11, verified from the InstaBox `dev` machine): DexScreener,
// GeckoTerminal and Solscan fail with DNS errors from InstaBox, while Binance,
// CoinGecko, Helius, Birdeye and GitHub work. This Worker runs on Cloudflare's
// edge, fetches the blocked APIs from there, and serves them to the InstaBox app
// over a workers.dev URL that InstaBox CAN reach.
// Cost: free tier (100k requests/day). No API keys needed, nothing secret in here.
//
// Deploy: Cloudflare dashboard > Workers & Pages > Create > paste this code,
// or `npx wrangler deploy` with a wrangler.toml naming this file. Note the
// deployed URL (https://<name>.<subdomain>.workers.dev) and point the app at it.
//
// Usage from the InstaBox app (instead of calling the blocked hosts directly):
//   GET https://<worker>/dexscreener/latest/dex/pairs/solana/<pairAddress>
//   GET https://<worker>/dexscreener/token-pairs/v1/solana/<tokenAddress>
//   GET https://<worker>/geckoterminal/networks/solana/pools/<poolAddress>
//   GET https://<worker>/health

const UPSTREAMS = {
  "/dexscreener/": "https://api.dexscreener.com/",
  "/geckoterminal/": "https://api.geckoterminal.com/api/v2/",
};

// DexScreener caches ~30-60s server-side; 60s edge cache matches that and
// keeps us well inside the free tier and the upstream rate limits.
const CACHE_TTL_SECONDS = 60;

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);

    if (url.pathname === "/health") {
      return json({ ok: true, service: "paper-trading-data-proxy" });
    }

    if (request.method !== "GET") {
      return json({ error: "only GET is supported" }, 405);
    }

    const prefix = Object.keys(UPSTREAMS).find((p) => url.pathname.startsWith(p));
    if (!prefix) {
      return json({ error: "unknown route; use /dexscreener/ or /geckoterminal/" }, 404);
    }

    const upstream =
      UPSTREAMS[prefix] + url.pathname.slice(prefix.length) + url.search;

    // Edge cache: same URL served for up to 60s without hitting upstream.
    const cache = caches.default;
    const cacheKey = new Request(upstream, { method: "GET" });
    const cached = await cache.match(cacheKey);
    if (cached) return withCors(cached);

    const res = await fetch(upstream, {
      headers: { Accept: "application/json", "User-Agent": "paper-trading-proxy/1.0" },
    });

    const out = new Response(res.body, {
      status: res.status,
      headers: {
        "Content-Type": res.headers.get("Content-Type") || "application/json",
        "Cache-Control": `public, max-age=${CACHE_TTL_SECONDS}`,
      },
    });
    if (res.ok) ctx.waitUntil(cache.put(cacheKey, out.clone()));
    return withCors(out);
  },
};

function json(obj, status = 200) {
  return withCors(
    new Response(JSON.stringify(obj), {
      status,
      headers: { "Content-Type": "application/json" },
    }),
  );
}

function withCors(res) {
  const out = new Response(res.body, res);
  // Tighten this to https://paper.nasspace.my.id once the tunnel is live;
  // "*" is fine while the app is only calling it server-side from InstaBox.
  out.headers.set("Access-Control-Allow-Origin", "*");
  return out;
}

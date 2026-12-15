const ALLOWED_HOSTS = new Set([
  'query1.finance.yahoo.com',
  'www.nseindia.com',
  'fred.stlouisfed.org',
  'datafeed.dukascopy.com',
  'data.alpaca.markets',
  'data-api.binance.vision',
  'api.coingecko.com',
  'api.dexscreener.com',
  'api.geckoterminal.com',
  'api.frankfurter.app',
  'open.er-api.com',
]);

export default async function handler(req, res) {
  res.setHeader('Access-Control-Allow-Origin', '*');
  res.setHeader('Access-Control-Allow-Methods', 'GET, OPTIONS');
  res.setHeader('Access-Control-Allow-Headers', 'Content-Type, APCA-API-KEY-ID, APCA-API-SECRET-KEY');

  if (req.method === 'OPTIONS') {
    return res.status(200).end();
  }

  const targetUrl = req.query.url;
  if (!targetUrl) {
    return res.status(400).json({ error: 'Missing ?url= parameter' });
  }

  let parsed;
  try {
    parsed = new URL(targetUrl);
  } catch {
    return res.status(400).json({ error: 'Invalid URL' });
  }

  if (parsed.protocol !== 'https:' || !ALLOWED_HOSTS.has(parsed.hostname)) {
    return res.status(403).json({ error: 'Host not allowed' });
  }

  try {
    const headers = {
      'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
      'Accept': 'application/json, text/csv, */*',
    };

    if (parsed.hostname === 'www.nseindia.com' && parsed.pathname.startsWith('/api/')) {
      const homeRes = await fetch('https://www.nseindia.com', { headers });
      const cookies = homeRes.headers.get('set-cookie');
      if (cookies) {
        headers['Cookie'] = cookies.split(',').map((c) => c.split(';')[0]).join('; ');
      }
      headers['Referer'] = 'https://www.nseindia.com/';
    }

    if (req.headers['apca-api-key-id']) {
      headers['APCA-API-KEY-ID'] = req.headers['apca-api-key-id'];
      headers['APCA-API-SECRET-KEY'] = req.headers['apca-api-secret-key'] || '';
    }

    const upstream = await fetch(parsed.toString(), { headers });
    const contentType = upstream.headers.get('content-type') || 'application/octet-stream';
    const body = Buffer.from(await upstream.arrayBuffer());

    res.setHeader('Content-Type', contentType);
    res.setHeader('Cache-Control', 's-maxage=10, stale-while-revalidate=30');
    return res.status(upstream.status).send(body);
  } catch (err) {
    return res.status(502).json({ error: 'Upstream fetch failed', detail: err.message });
  }
}

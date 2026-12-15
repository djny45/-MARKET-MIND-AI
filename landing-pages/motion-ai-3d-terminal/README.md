# Market Mind AI — Bloomberg & Exochart Terminal

Complete single-page terminal (`index.html`) paired with a Vercel serverless proxy (`api/proxy.js`) for gated endpoints (Yahoo Finance, NSE India, FRED WTI Crude, Alpaca).

## Deploy to GitHub & Vercel
1. Push `index.html`, `api/proxy.js`, and `vercel.json` to your GitHub repository.
2. Vercel auto-deploys the static frontend and the `/api/proxy` serverless function.
3. On any `*.vercel.app` domain, the terminal automatically routes Yahoo Finance, NSE India, and FRED requests through `/api/proxy?url=`.

# Provider access boundaries — Tredye and Exocharts

Research date: 2026-12-08. This records official public documentation only.
No private endpoint was captured, no credential was used, and no website was
reverse-engineered in violation of its terms.

## Tredye

Official sources reviewed:

- `https://www.tredye.com/`
- `https://www.tredye.com/data-integrity/`
- `https://tredye.com/robots.txt`
- `https://tredye.com/sitemap.xml`

Findings:

- Tredye's data-integrity policy says live prices come only from the user's own
  broker API directly into the browser. Tredye is not an exchange, broker or
  authorised data vendor and does not display live exchange prices publicly.
- Public crypto/gold pages use public exchange and FX feeds. They do not
  establish a licensed Tredye market-data API for this repository.
- `robots.txt` disallows `/api/` and `/broker/callback/`. The previously
  observed `data.tredye.com/data/live.json` and `/api/cfno/okx` endpoints are
  therefore not used.
- No official Tredye server API documentation was found on the public site or
  sitemap.

Implementation status:

- Reuse `exchange_intelligence.py`, `intelligence_research.py`,
  `order_book_research.py`, `trade_flow.py` and the existing worker/skill
  registry.
- Tredye research is implemented as independently calculated analytics over
  official public providers and stored events.
- `tredye_endpoints_used` remains `false`.
- No Tredye code, assets, branding, broker credentials or proprietary formulas
  are copied.

## Exocharts

Official sources reviewed:

- `https://www.exocharts.com/`
- `https://www.exocharts.com/licence.html`
- `https://www.exocharts.com/faq.html`
- `https://help.exocharts.com/hc/en-us`
- Official help-center search results for "API"

Findings:

- Exocharts documents exchange and data-account connections inside Desktop Pro.
  The reviewed material does not establish a public Exocharts server API for
  retrieving Exocharts-hosted order-flow data.
- The EULA prohibits decompiling, de-obfuscating and reverse engineering the
  software. The website `robots.txt` allows only selected public marketing
  pages. No browser capture of the web application was performed.
- Exocharts' own material describes crypto and dxFeed data inside its products;
  that is not authorization for MARKET-MIND-AI to call private Exocharts
  endpoints or redistribute its data.
- No API key, account session, wallet connection or trading credential was
  used. The repository's `EXOCHART_API_KEY` / `EXOCHARTS_API_KEY` variables only
  record local credential presence.

Implementation status:

- No Exocharts market-data adapter is implemented.
- `connection_verified` remains `false` even when a credential variable exists.
- The 3D research operations panel displays this boundary and the credential
  presence separately.
- A future integration requires an official documented API, explicit
  entitlement/authorization, server-side secret handling and provider-specific
  tests. Until then the capability is `UNAVAILABLE`.

## Reverse-engineering tool use

`reverse-api-engineer` 0.17.0 is installed and prior captures were searched;
no Tredye or Exocharts capture existed. No new capture was started because the
task requires authorized documented access and both providers' public terms
and technical boundaries argue against capturing private application traffic.
Official public documentation was used instead.
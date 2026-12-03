# Smart Money Concepts — research integration

## Provenance
This feature is an original, dependency-light implementation inspired by the documented feature vocabulary of the MIT-licensed upstream project:
https://github.com/joshyattridge/smart-money-concepts

No upstream code was copied. The first implementation is limited to confirmed swing highs/lows, close-based BOS/CHoCH events, and three-bar fair-value gaps.

## Application integration
- Module: `backend/app/market_structure.py`
- Tests: `backend/tests/test_market_structure.py`
- Public function: `analyze_market_structure(high, low, close, swing_length=3)`
- Input: chronological, equal-length high/low/close arrays.
- Output: swing levels with both pivot index and confirmation index, close-based structure events, and three-bar FVG observations.

## No-lookahead rule
A swing pivot is not emitted until `swing_length` bars to its right have closed. Its `confirmed_at` value makes the delay explicit. BOS/CHoCH events are only evaluated after the related pivot is confirmed. FVGs are recorded on the close of the third candle, not earlier.

## Limitations
- This is a focused research implementation, not a complete port of Smart Money Concepts.
- It does not estimate institutional intent, hidden orders, or actual order flow.
- Order blocks, liquidity pools/sweeps, premium/discount zones and multi-timeframe logic are not included.
- The results are descriptive features, not forecasts or trade recommendations.

## Safety
`research_only: true`; `broker_execution: false`. No broker API, wallet access, order routing, signing or live execution is introduced.

# AI and Market Analysis Methodology

## 1. Full-Article Interpretation (`qwen2.5:3b`)
Instead of keyword-tagging headlines, NQ Radar fetches accessible article body text and asks `qwen2.5:3b` (JSON mode, `temperature: 0.15`) to explain:
1. What actually happened
2. Plain-English meaning
3. Why it matters to the US economy/equities
4. Affected Nasdaq-100 companies/sectors
5. Bullish, bearish, or mixed reasoning for NQ
6. Time-horizon development
7. Invalidation triggers
8. What an NQ trader should watch next

If a publisher blocks automated fetching (HTTP 401/403/429 or paywall), the story is explicitly tagged `[RSS summary only]`.

## 2. Numeric Validation & Hallucination Guardrails
`src/analysis/guardrails.py` extracts numeric tokens from the AI's JSON response and verifies them against the source article text and verified `yfinance` market quotes. Any response containing invented prices, forecasts, or missing fields is rejected and replaced by the deterministic Python fallback.

## 3. Dual-Horizon Fundamental Bias
`src/analysis/bias.py` computes both **Today's Session** and **Next 1–3 Sessions** bias (`Bullish`, `Bearish`, or `Neutral / Mixed`) with `Low` / `Medium` / `High` confidence by weighing:
- US 10-year Treasury yield (`^TNX`) direction
- VIX volatility regime and DXY dollar trend
- Semiconductor (`SOXX`) and mega-cap tech leadership
- Weighted primary-source and macro/Fed story interpretations

Fundamental bias is explicitly distinguished from intraday price action and never issues trade-entry instructions or guaranteed predictions.

## 4. Economic Scenarios & Deterministic Fallback
- **Economic Scenarios**: Explains Higher / Lower / In-line implications for CPI, PCE, FOMC, NFP, GDP, and PMI, including when strong data can be bearish for NQ (via higher yields).
- **Deterministic Fallback**: If Ollama is offline or times out, `deterministic_fallback_story()` generates structured, verifiable analysis from RSS metadata and market data so daily briefings never halt.

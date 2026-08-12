# C8 delivery — SS signal outcomes

## Delivered

- Read-only `GET /ss/signals/{symbol}` transition and outcome endpoint.
- Separate Strategy and SS marker toggles; existing strategy generator remains intact.
- SS diamonds anchored to `observed_date` (`scrape_date`) with SS-specific details.
- Completed, open, and pending trade states with deterministic adjusted-open fills.
- Holding-session, MFE, MAE, gross return, and AHL fee/net calculations.

## Execution and excursion conventions

The fill is `open_adj` on the first `daily_ohlc` session strictly after the
observation. If that row has no adjusted open, or no later row exists, the fill
is `PENDING_DATA`; no alternate price is used.

For a completed trade, the active range starts at the entry session and ends
immediately before the exit session. MFE uses the maximum non-null `high_adj`
and MAE the minimum non-null `low_adj` in that range, each relative to entry
price. Holding sessions are the number of rows in that same range. OPEN trades
extend through the latest available OHLC session and their excursions are
labelled `UNREALIZED_CURRENT`. The exit session high/low is excluded.

## Costs

The implementation reuses the accepted C7 SS R4 convention of PKR 100,000 per
symbol. Shares are `100000 / entry_price`. Each entry and exit leg applies:

- commission = `max(0.15% × trade value, PKR 0.03 × shares)`
- SST = `15% × commission`
- CDC = `PKR 0.005 × shares`

Slippage is not included. Gross return remains separately exposed and
authoritative.

Fee-adjusted analytics assume a normalized PKR 100,000 position and may use
fractional analytical share quantity. This is a performance-normalization
convention, not an executable PSX order-sizing model. Slippage is excluded.

## Acceptance test matrix

| ID | Requirement | Automated coverage | Manual verification | Result |
|---|---|---|---|---|
| AT-01 | `Sell → Buy` produces exactly one BUY transition. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` asserts the complete event list is exactly `[BUY, SELL]` after repeated Sell observations. | Not required. | PASS |
| AT-02 | `Buy → Sell` produces exactly one SELL transition. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` asserts the same exact event list and therefore one SELL. | Not required. | PASS |
| AT-03 | The first state row is not a transition. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` starts with Sell; the exact two-event assertion excludes a false initial SELL. | Not required. | PASS |
| AT-04 | An older `signal_date` cannot backdate execution. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` gives the BUY a 2026-01-01 signal date, observes it on 2026-01-04, and asserts execution on 2026-01-05. Frontend test `SS marker placement never falls back to execution or signal dates` verifies marker placement also ignores signal/execution dates. | Not required. | PASS |
| AT-05 | BUY executes at the next available session adjusted open. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` asserts BUY execution date 2026-01-05 and derives the asserted 10% return from its 100 adjusted open. | Not required. | PASS |
| AT-06 | SELL executes at the next available session adjusted open. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` observes SELL on 2026-01-07 and asserts a completed 10% return using the 2026-01-08 adjusted open of 110. | Not required. | PASS |
| AT-07 | Weekend/non-session dates are skipped using available OHLC rows. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` observes BUY on Sunday 2026-01-04 and asserts the Monday 2026-01-05 fill. Frontend test `SS markers use observed date and interpolate non-session observations` covers non-session marker positioning. | Not required. | PASS |
| AT-08 | No future OHLC produces `PENDING_DATA`, without fabricated prices. | `SsEvaluationTests.test_no_future_ohlc_is_pending_without_fabricated_fill` explicitly asserts pending status and null execution date, execution price, and gross return. `test_first_post_observation_missing_open_is_pending_without_fallback` separately covers a present row with null `open_adj`. | Not required. | PASS |
| AT-09 | BUY without subsequent SELL remains OPEN. | `SsEvaluationTests.test_open_trade_is_current_through_latest_session` asserts OPEN status, two holding sessions, current/unrealized excursion label, and null completed gross return. | Not required. | PASS |
| AT-10 | Existing `/symbols` and `/ohlcv` contracts remain unchanged. | `ReadOnlyEndpointTests.test_existing_symbol_and_ohlcv_contracts_are_unchanged` asserts their exact fixture responses. | Not required. | PASS |
| AT-11 | Existing Strategy markers remain functional. | Frontend test `chart retains strategy markers and exposes clickable SS metadata` asserts the strategy marker map, independent strategy toggle, and existing `setSelected(s)` click path remain wired. `npm run build` verifies the integrated component compiles. | Code diff confirms the generator body and strategy triangle path were not changed. No browser automation is installed. | PASS |
| AT-12 | Clicking an SS marker displays correct SS metadata. | Frontend test `chart retains strategy markers and exposes clickable SS metadata` asserts the SS marker click selects its event and that observed date, signal date/price, stop level/direction, current price, previous side, and new side are all rendered from that selected event. | No browser automation is installed. | PASS |
| AT-13 | Database remains strictly read-only. | `ReadOnlyEndpointTests.test_endpoint_and_connection_are_read_only` calls the endpoint, then proves an INSERT fails with `sqlite3.OperationalError`. | Production OGDC endpoint query was also performed without mutation. | PASS |
| AT-14 | MFE/MAE calculations are deterministic. | `SsEvaluationTests.test_transitions_fills_holding_excursions_and_costs` asserts completed MFE 20%, MAE -10%, and exclusion of extreme exit-session high/low. `test_open_trade_is_current_through_latest_session` asserts OPEN MFE 15% and MAE -6%. | Not required. | PASS |
| AT-15 | Frontend production build succeeds. | `npm run build` completed with Vite 8.1.5. | Not required. | PASS |

## Verification

Run after `source scripts/activate_local_tools.sh`:

```text
python -m unittest api.test_ss_signals -v  # 7 passed
npm test                                  # 2 suites / 7 test cases passed
npm run lint                              # passed
npm run build                             # passed (Vite 8.1.5)
```

The endpoint was also evaluated against the production database in read-only
mode for OGDC. Its latest BUY (observed 2026-08-10) correctly reports
`PENDING_DATA` because no later OHLC session is available.

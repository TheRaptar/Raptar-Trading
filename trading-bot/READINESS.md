# Raptar readiness review, 31 December 2026

**NO-GO for capital.** Paper only. No broker connection, external order submission, strategy change or retrospective edits. The next review date for the three registered accounts is 21 June 2027 at the earliest. Six months and six qualifying rebalances are necessary. All eight charter gates, the forward-only tests including the three-year rolling criterion, tracking evidence, independent operating and broker sandbox drills and separate owner authorization remain necessary.

## Verified paper session, 30 December

The pre-open orders were [published](https://github.com/TheRaptar/Automated-video-creation-/actions/runs/52606534450) at 01:59:11 IST on 30 December. The [statement and next decisions](https://github.com/TheRaptar/Automated-video-creation-/actions/runs/52810004919) were pushed at 23:46:07 IST the same day. The [retry](https://github.com/TheRaptar/Raptar-Trading/actions/runs/52882040512) reported no replacement or additional execution. The [review](https://github.com/TheRaptar/Raptar-Trading/actions/runs/52882107009) checked the migrated report history. The 23 December opening correction remains a transition, excluded from clean forward evidence.

| Account | 29 Dec financials, cost / marked | 30 Dec cost / marked | Fills | Charges INR | End cash INR | End equity INR | Next decisions |
|---|---|---|---:|---:|---:|---:|---:|
| RSI2 | 20.186% / 19.977% | 20.157% / 20.107% | 5 | 565.58 | 504,787.48 | 987,540.69 | 4 |
| Time stop | 20.186% / 19.977% | 0% / 0% | 7 | 800.76 | 701,905.68 | 986,090.88 | 7 |
| Sector cap | 20.269% / 20.058% | 20.279% / 20.229% | 6 | 678.14 | 314,027.14 | 981,592.19 | 5 |

Reproduce using the [29 December](https://github.com/TheRaptar/Raptar-Trading/tree/00d57645680b6958ac3d608812a7e1908245dc9c/reports/paper) and [30 December](https://github.com/TheRaptar/Raptar-Trading/tree/cfa36fae6786a4382fa5263d8b42702cd11e9914/reports/paper) snapshots, the pinned origins map and NSE Bhavcopy EQ rows from 30 November through 30 December. The audit checks original Git blobs and order SHA-256, every side, symbol and quantity, both closes, next opening price times 1.0005 for buys or 0.9995 for sells, delivery charges and resulting account balances. Tolerance is INR 0.005 per share and INR 0.01 per balance. All 18 paper entries and exits matched. The 16 next decisions are pending. Do not count an empty, short or corrected basket.

The 16 symbols had 22 sessions each. Using prior 20-session mean rupee turnover and 20 daily returns, the illustrative half-spread of 3 bps plus square-root impact at coefficient 0.8 ranged from 3.30 to 5.29 bps. Four estimates exceeded the registered 5 bps. Repeated stocks across accounts are correlated. Daily bars cannot verify opening depth, queues or a broker fill. No separate 30 December NSE CM snapshot was available. Paper equity includes modelled charges and excludes capital gains tax.

## Operational contract

Run `python -m pytest -q` in `trading-bot`. The read-only watchdog now replays the latest nonempty statement through `algo.reconciliation.replay`. Report IDs in this path derive from paper rows. This adds a consistency check and leaves independent credit disabled.

* Scope a complete report stream to the account and session. Supply one frozen CNC intent per symbol with opening and closing cash and holdings. Use incremental trades with unique trade IDs. Preserve the original reports outside the reducer for replay.
* Exact event repeats are idempotent. A reused trade, scope mismatch, late update after final status, oversell, conflicting order link, overfill or closing discrepancy raises. Treat errors as a halt. An empty, missing, rejected, cancelled or partial basket returns HOLD. Never automatically resend unknown orders.
* Aggregate partial trades before assessing the modelled delivery fee. A paper MATCH confirms arithmetic only. A future broker adapter must separately reconcile independent fills, orders, positions, contract notes, cash flows and settlement balances. Test stale feeds, disconnects, cancel races, halts, restart and emergency procedures before any live review.
* Unknown inventory or invalid limits block exposure checks. An unfillable volume slice or missing prior history blocks an impact estimate. The registered flat model remains unchanged.

## Data restrictions and issuer checks

Use only complete, positive, unique gross TRI observations checked against the matching price index. The primary series, session index and universe must match the manifest. Proxies remain exploratory. Nifty 50 is secondary for a Nifty 500 universe. Both official full-history TRI datasets and point-in-time constituent and entitlement coverage remain unresolved. No new strategy backtest is justified.

* [Thermax shareholder FAQ, section B](https://www.thermaxglobal.com/sites/default/files/2026-10/Thermax_Shareholder_FAQ.pdf) identifies redeemable preference shares issued on 16 September 2003. Reject an automatic 1/3 ordinary-equity multiplier for this distribution. Resolve the entitlement dates, valuation, distributions and redemption separately.
* [Tata Steel, September 2004 results, note 4](https://www.tatasteel.com/investors/financial-performance/financial-results-archive/2004-2005/q2/unaudited-financial-results-for-quarter-6-months-ended-30th-september-2004/) supports the 1-for-2 bonus ratio and 12 August issue date. The exchange ex-date still needs confirmation. Do not substitute the issue date.
* Continue reconciling RELIANCE, FEDERALBNK, EIHOTEL and ZODIACLOTH. Empty historical action responses cannot prove absence. Conflicting same-date adjustments and missing exact price dates must never create an automatic compound or shifted adjustment. Preserve prior snapshots.

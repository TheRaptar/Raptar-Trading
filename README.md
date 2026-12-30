# Raptar Trading

Systematic equity research and registered paper accounts for India. No broker connection or live orders.

* [Trading project](trading-bot/README.md) and [research charter](trading-bot/RESEARCH_CHARTER.md)
* [Paper operations](trading-bot/PAPER_OPERATIONS.md) and [integrated review](trading-bot/PLATFORM.md)
* [Paper statements](https://github.com/TheRaptar/Raptar-Trading/tree/workflow-reports/reports/paper)
* [Workflow runs](https://github.com/TheRaptar/Raptar-Trading/actions)

Run tests from trading-bot with Python 3.12, the packages in requirements.txt and
`python -m pytest -q`. The paper workflow is the only scheduled publisher of the three accounts.
The review and watchdog read the reports. GitHub schedules can be delayed.
The paper records and the monitoring checks cannot establish profitability or live execution.

## Repository split

Source [code snapshot](https://github.com/TheRaptar/Automated-video-creation-/tree/30f5d72006c8a841e8c74bbff3619826221228b2/trading-bot)
and [report snapshot](https://github.com/TheRaptar/Automated-video-creation-/tree/4aede328e7f4fb7a06a548138ff5ca57809a9a1a/reports).
The original trading tree was `b6f47cf928e93f374e1bec9d44c8458ca926822c`. The reports tree at migration was
`65935c041ce94b6294a328b8edd2cb7f4dcf16f8` in both repositories.

The reports branch contains only reports. Its 226 imported revisions carry the original
timestamps and identical report subtrees. Their new Git IDs map to the original IDs in
[report-origins.json](trading-bot/report-origins.json). New decisions use native commit IDs.
Historical data, decision hashes, opening corrections and qualification rules are unchanged.
Original CI runs and historical links remain at their original addresses. No runtime depends
on the video repository. This migration does not constitute a new forward session.

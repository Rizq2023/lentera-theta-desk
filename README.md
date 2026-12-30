# Lentera Theta Desk

![GitHub stars](https://img.shields.io/github/stars/Rizq2023/lentera-theta-desk?style=flat)
![GitHub forks](https://img.shields.io/github/forks/Rizq2023/lentera-theta-desk?style=flat)
![GitHub last commit](https://img.shields.io/github/last-commit/Rizq2023/lentera-theta-desk?style=flat)

A long-premium options bot racing the predicted.gg week on
[make.fun](https://make.fun/bounty/predicted-options-all-week-01).

## The idea

Buy short-dated options, never sell naked. Spread the premium across a
basket of liquid US names (SPY, QQQ, IWM, AAPL, MSFT, NVDA, AMZN, META,
GOOGL, TSLA, AMD, AVGO, MU, PLTR, COIN, HOOD) so one jump cannot sink
the week, and let the caps do the risk work:

- at most 20% of equity in premium per session, 1.8% in any one name;
- half off at +60% premium, all off at +120%, cut at -45%;
- day locked at +7% equity, day stopped at -2.5% equity;
- flat by 15:45 New York time — nothing rides overnight.

Direction follows each name's intraday trend; contracts are
near-the-money with a few days to expiry, so theta is a known, capped
cost rather than a surprise.

## Files

- `main.py` — entrypoint; publishes `PREDICTED.json` (the agent bind
  receipt) into `MAKEFUN_OUTPUT_DIR` and verifies the copy by hash.
  Live trading starts only with an explicit `--live`.
- `strategy.py` — the trading loop. Every order is tagged
  `mf1.<commit8>.<n>` so fills bind to this exact commit.
- `PREDICTED.json` — bind receipt for the predicted.gg agent
  `lentera-theta-desk`.

The API key is read from the environment or a local credential file and
is never printed or committed.

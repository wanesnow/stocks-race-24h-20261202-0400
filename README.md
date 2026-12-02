# Staged Trend Rotation

[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/wanesnow/stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/wanesnow/stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/c/stocks-race-24h-20261202-0400)

A trading bot for the [make.fun stocks race bounty](https://make.fun/bounty/stocks-race-24h-20261202-0400). It trades four tokenized US stocks and ETFs on Solana (NVDAx, QQQx, SPYx, TSLAx) on 1-minute on-chain prices with $1,000 of paper money. Simulation only — nothing is traded for real.

## Strategy

- Compare 32-observation momentum with a 120-observation price reference and volatility filter across the four assets.
- Build at most two core positions in five confirmation-based installments, rather than chase each one-minute price change.
- Hold longer trends through ordinary noise; exit on negative momentum, a 1.2% trailing pullback, a 1.3% cost-basis loss, or a ten-hour holding limit.
- Size from current equity, available cash, pool depth, and the caps in `hello`; never fund a buy with a pending sell.
- Pause new exposure after a 16% portfolio drawdown. Missing asset bars leave its observations unchanged.
- If fewer than 20 orders have filled by halfway through the replay, use single 1.25-USDC probe positions in the least volatile available pool. Close each promptly and stop probing once the activity requirement is covered; these are ordinary paper orders paying every modeled cost, not free trades.

## Run It

Python standard library only; no install step, network, wall clock, environment-dependent decisions, or external data files.

```sh
python3 -P -s main.py
```

The bot consumes `agent-fun/bars-replay/v1` JSON lines on stdin, emits one JSON reply for every `batch`, and exits on `done`. Prices, quantities, and account values use the scales supplied in `hello`. The replay fills orders one bar later.

## Development Validation

The official process-driver replay of this kit's frozen development window reports **+15.118842 USDC**, **34 filled orders**, **1.1866146% maximum drawdown**, and **zero rejected orders**. Two action logs reproduce byte for byte; the doubled-fee score remains positive at +10.720792 USDC.

Protocol smoke tests cover empty and sparse batches, smaller advertised caps, sequence echoing, and deterministic output. Independent 24-hour flat and falling-price simulation fixtures each exercise the low-signal fallback with 20 filled orders and less than 0.04 USDC loss. The fallback does not activate on the published development window, leaving its action log unchanged.

Development profitability is only the admission gate. The unseen live race alone determines ranking; these figures do not predict race performance or a prize.

MIT licensed. Built from scratch in recorded Codex sessions, with no copied baseline or other entrant's code.

---
title: Command line
description: Every tra command and what it does.
---

# Command line

Every command says what it did. Exit code 0 means cleared, 1 means a gate said no, 2 is a usage
error. `--json` gives machine-readable output and `--plain` gives text instead of panels.
`tra --help` lists every command and `tra <command> --help` lists its flags.

## Getting started

| Command | What it does |
|---|---|
| `tra` | opens the interactive CLI console |
| `tra web` | starts the localhost-only (`127.0.0.1`) web workstation (`--port`, `--host`) |
| `tra init my-desk --profile autonomous` | a desk wired as the core for the agents; every experiment written off, commented |
| `tra check` | every setting read against the others, with what to fix |
| `tra keys --probe` | proves every key works, the exchange's included once its keys are set; no key is printed, no prompt or order sent |
| `tra keys --prepare` | the same, and on a demo or testnet API sets the account to one-way mode when it is hedged and nothing is open |
| `tra models groq` | the models your key can use on a provider, read from the vendor; no prompt sent |
| `tra init my-desk --profile autonomous --venue okx` | a desk wired for one exchange: data, orders, demo or testnet API, keys |
| `tra venues` | every venue the docs describe, and what each can do |
| `tra venues okx --setup` | what a venue can do, and the blocks to paste to trade on it |
| `tra mandate` | the text venue mode requires; `--sign "Your Name"` keeps it as `MANDATE.md` and signs `[execution]` in one step, and `--venue-mode` also turns orders on |

## Running

| Command | What it does |
|---|---|
| `tra run` | one autonomous cycle (`--web` starts the localhost workstation even for a single pass) |
| `tra run --every 15m --cycles 12` | twelve scheduled passes: the first now, then one on every fifteenth minute of the clock (auto-starts `tra web` unless `--no-web`) |
| `tra run --now` | ask the roster even if the trigger would have held a quiet market |
| `tra watch --every 5s` | a read-only view of a running desk |
| `tra audit` | both auditors over the records; nothing is applied |
| `tra pause`, `tra pause --off` | hold every new entry while open positions keep their exits; lift the hold |
| `tra kill`, `tra kill --off` | flatten and stop a running desk at its next pass; disarm |
| `tra hindsight` | what the trades each gate refused would have done, beside the ones it let through |
| `tra arena --instruments BTCUSDT,ETHUSDT --from 2025-07-01 --to 2025-09-30 --spread-bps 1 --slippage-bps 0` | every row replayed over the market archive and settled the same way ([The arena](/opensource/arena)) |
| `tra sizing` | what the desk's own round trips support: the Kelly ceiling, the drawdown ahead, the excursions; changes nothing |
| `tra backtest`, `tra paper`, `tra live` | replay, paper, canary (`paper` and `live` auto-start `tra web` unless `--no-web` is passed) |

## Data

| Command | What it does |
|---|---|
| `tra data get BTCUSDT 2025-01-01` | download a day, verify its checksum, audit it, write Parquet and funding |
| `tra data bars BTCUSDT 2025-07-01 --to 2025-07-31` | one-minute flow bars from the venue archive and the market's derivatives history, into `data/market/` ([Market data](/opensource/market-data)) |
| `tra data klines BTCUSDT 2021-01-01 --to 2026-10-31` | hour candles with the taker split, and funding, for arena runs of years, into `data/klines/` ([The arena](/opensource/arena#years-of-history-at-a-daily-pace)) |
| `tra runs verify --market data` | every market day file and hour part against its manifest |
| `tra record`, `tra record --once 30m` | order flow, the book, liquidations, derivatives and news kept while they happen, per `[record]` in `data.toml` ([Market data](/opensource/market-data#the-recorder)) |
| `tra record status` | coverage, gaps and latency of the recording over the last day |
| `tra text judge --from 2026-10-25` | the archived headlines of a range of days, read by the typed judge in `[judge]` ([The typed judge](/opensource/llm#the-typed-judge)) |
| `tra data audit export.csv --mapping mapping.toml` | your own CSV or Parquet, through the same audit ([Your own data](/opensource/your-data)) |
| `tra data pull BTCUSDT` | one live snapshot through the chains in `data.toml` |
| `tra sources show`, `tra sources pull` | where the readings' series come from and how old they are; refresh them now |
| `tra sources add macro us10y --from fred --id DGS10 --high bearish` | a series onto the shelf in one step: pulled now, its lines drawn from its own history |
| `tra universe` | which perpetuals discovery finds on the venue now, and what each filter took out |
| `tra runs verify` | every cycle's files against their hashes, and its briefs against its raw inputs |
| `tra runs prune --keep 90d` | what old cycle directories would be removed; add `--yes` (and `--archive`) to do it |

## The ladder, research and hosts

| Command | What it does |
|---|---|
| `tra ladder show`, `promote`, `demote` | which tier the desk stands at; one step up with evidence, or down |
| `tra chain floor`, `observe`, `check`, `validate` | the research chain, layer by layer ([The falsification chain](/opensource/chain)) |
| `tra ledger show` | every idea that died, and what killed it |
| `tra agent session`, `eval`, `trace` | the research session, model comparison, a run read back |
| `tra mcp serve` | the read-only gates as tools for any MCP host |

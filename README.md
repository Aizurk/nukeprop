# NukeProp

Browser-based Kalshi player-prop auto-buyer. Watches live scorer events for a configured match and submits live YES orders when a player hits their goal threshold.

## Features

- One-click **Activate** to arm the watcher
- Watches **Messi 2+** at 70¢ and **every other player 1+** at 55¢
- Up to **$55** max spend per triggered market
- **Safe mode** turns on automatically after a successful buy
- Dark web UI with live score, player watch list, and activity log

## Setup

```bash
cd nukeprop
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
```

Add your Kalshi production API key and private key PEM path to `.env`.

## Run

```bash
source .venv/bin/activate
python run_nukeprop.py
```

Opens at `http://127.0.0.1:8786`.

On macOS you can also double-click `Launch NukeProp.command`.

## How it works

1. Click **Activate** in the browser UI
2. NukeProp resolves the configured Kalshi event and loads qualifying player goal markets
3. It polls live score data every 0.5 seconds
4. On a new scorer event, it submits a live YES order at the configured limit price
5. After a successful buy, safe mode turns on to prevent repeat orders

## Disclaimer

Personal use only. You are responsible for all trades. Test carefully before using live credentials.

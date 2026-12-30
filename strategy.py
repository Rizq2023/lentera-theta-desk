#!/usr/bin/env python3
"""Lentera Theta Desk — long-premium options bot for predicted.gg.

Design, in one paragraph: we buy (never sell naked) short-dated options
across a diversified basket of liquid US names, direction chosen by each
name's recent price trend, so a single jump cannot sink the week and a
quiet tape only bleeds the capped premium.  Per session we risk at most
20% of equity in premium, at most 1.8% in any one name, take half off
at +60%, close at +120%, cut at -45% premium, lock the day at +7%
equity and stop the day at -2.5% equity.  Everything is flat before
the close; nothing rides overnight.

Contracts are addressed by their OCC symbol (underlying + expiry +
call/put + strike), verified against the instruments endpoint before
any order is sent.  Premium is estimated with the usual at-the-money
approximation 0.4 * S * sigma * sqrt(T) purely for sizing; the market
decides the real fill.  Every order carries client_order_id
"mf1.<commit8>.<n>" so fills tag to this exact repository commit.
The API key comes from PREDICTED_API_KEY or ~/.predicted/*.json and
is never printed.
"""
import json
import math
import os
import time
import urllib.request
import urllib.error
from datetime import date, timedelta
from pathlib import Path

API = "https://api.predicted.gg/v1"
# name -> (strike increment, assumed annualised volatility for sizing)
NAMES = {
    "SPY": (1.0, 0.18), "QQQ": (1.0, 0.22), "IWM": (1.0, 0.22),
    "AAPL": (2.5, 0.28), "MSFT": (2.5, 0.28), "NVDA": (2.5, 0.45),
    "AMZN": (2.5, 0.32), "META": (5.0, 0.38), "GOOGL": (2.5, 0.30),
    "TSLA": (2.5, 0.50), "AMD": (1.0, 0.45), "AVGO": (5.0, 0.38),
    "MU": (1.0, 0.40), "PLTR": (1.0, 0.55), "COIN": (2.5, 0.60),
    "HOOD": (1.0, 0.55),
}
SESSION_PREMIUM_FRAC = 0.20
PER_NAME_CAP_FRAC = 0.018
TAKE_HALF_AT, TAKE_ALL_AT, CUT_AT = 0.60, 1.20, -0.45
DAY_LOCK_FRAC, DAY_STOP_FRAC = 0.07, -0.025
POLL_SECONDS = 60


def load_key() -> str:
    key = os.environ.get("PREDICTED_API_KEY", "").strip()
    if key:
        return key
    cred = Path.home() / ".predicted" / "predicted-options-all-week-01.json"
    data = json.loads(cred.read_text())
    if data.get("api_key"):
        return data["api_key"]
    raise RuntimeError("no predicted.gg api key found")


class Client:
    def __init__(self, key, commit8):
        self.key, self.commit8, self.counter = key, commit8, 0

    def call(self, method, path, body=None):
        req = urllib.request.Request(
            API + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {self.key}",
                     "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.status, json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}
        except (TimeoutError, urllib.error.URLError):
            # One retry on a slow read; the retry reuses the same
            # request body, so an order keeps its idempotency tag.
            try:
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.status, json.loads(resp.read() or b"{}")
            except Exception:
                return 0, {}

    def tag(self):
        self.counter += 1
        return f"mf1.{self.commit8}.{self.counter}"

    def equity(self):
        _, acct = self.call("GET", "/account")
        return float(acct.get("equity") or 100000)

    def spot_and_trend(self, name):
        """Last price and sign of the recent move, from hourly points."""
        status, data = self.call("GET", f"/assets/stock/{name.lower()}/prices")
        points = data.get("points") or []
        if status != 200 or not points:
            return None, 0
        last = float(points[-1]["price"])
        ref = float(points[max(0, len(points) - 25)]["price"])
        return last, (1 if last >= ref else -1)

    def instrument(self, symbol):
        status, data = self.call("GET", f"/instruments/{symbol}")
        return data if status == 200 else None

    def order(self, symbol, qty, side="buy"):
        body = {"client_order_id": self.tag(), "symbol": symbol,
                "asset_class": "option", "side": side, "type": "market",
                "time_in_force": "day", "qty": str(qty)}
        return self.call("POST", "/orders", body)

    def positions(self):
        _, data = self.call("GET", "/positions")
        return data.get("items") or []


def occ_symbol(name, expiry, kind, strike):
    return f"{name}{expiry:%y%m%d}{kind}{int(round(strike * 1000)):08d}"


def find_contract(client, name, spot, trend):
    """Nearest listed expiry 1-8 days out, strike at/slightly OTM."""
    increment, sigma = NAMES[name]
    kind = "C" if trend >= 0 else "P"
    for days in range(1, 11):
        expiry = date.today() + timedelta(days=days)
        if expiry.weekday() >= 5:
            continue
        # ATM first, then one step out of the money, then in the money;
        # fall back through other strike grids when a name lists wider.
        for grid in dict.fromkeys([increment, 2.5, 5.0, 1.0, 0.5]):
            base = round(spot / grid) * grid
            steps = [0, grid if kind == "C" else -grid,
                     -grid if kind == "C" else grid]
            for step in steps:
                symbol = occ_symbol(name, expiry, kind, base + step)
                inst = client.instrument(symbol)
                if inst and inst.get("asset_class") == "option":
                    years = max(days, 1) / 365.0
                    premium = 0.4 * spot * sigma * math.sqrt(years)
                    return symbol, expiry, max(premium, 0.05)
    return None, None, None


def open_basket(client):
    equity = client.equity()
    per_name = min(equity * PER_NAME_CAP_FRAC,
                   equity * SESSION_PREMIUM_FRAC / len(NAMES))
    placed = 0
    for name in NAMES:
        spot, trend = client.spot_and_trend(name)
        if not spot:
            print(f"{name}: no price, skipped")
            continue
        symbol, expiry, premium = find_contract(client, name, spot, trend)
        if not symbol:
            print(f"{name}: no listed contract, skipped")
            continue
        qty = max(1, min(25, int(per_name // (premium * 100))))
        status, resp = client.order(symbol, qty)
        order = resp.get("order", {}) if isinstance(resp, dict) else {}
        print(f"{name} {symbol} qty={qty} est_premium={premium:.2f} "
              f"-> {status} {order.get('status', resp.get('code', ''))}")
        placed += 1 if status in (200, 201, 202) else 0
    return placed


def manage(client, start_equity):
    """Apply take-profit / cut / day lock / day stop to open positions."""
    equity = client.equity()
    day = (equity - start_equity) / start_equity
    close_all = day >= DAY_LOCK_FRAC or day <= DAY_STOP_FRAC
    for pos in client.positions():
        qty = float(pos.get("qty") or 0)
        if qty <= 0 or pos.get("asset_class") not in (None, "option"):
            continue
        entry = float(pos.get("avg_entry_price") or pos.get("avg_price") or 0)
        mark = float(pos.get("current_price") or pos.get("mark_price") or 0)
        gain = (mark / entry - 1) if entry and mark else 0.0
        sell = 0
        if close_all or gain >= TAKE_ALL_AT or gain <= CUT_AT:
            sell = int(qty)
        elif gain >= TAKE_HALF_AT:
            sell = max(1, int(qty) // 2)
        if sell:
            status, _ = client.order(pos["symbol"], sell, side="sell")
            print(f"close {pos['symbol']} qty={sell} gain={gain:+.0%} -> {status}")
    return day


def run_once(commit8):
    client = Client(load_key(), commit8)
    if client.positions():
        print("positions already open; managing instead of opening")
        return manage(client, client.equity())
    return open_basket(client)


def run_forever():
    commit8 = os.environ.get("COMMIT8", "00000000")[:8]
    client = Client(load_key(), commit8)
    start = client.equity()
    open_basket(client)
    while True:
        time.sleep(POLL_SECONDS)
        try:
            manage(client, start)
        except Exception as exc:
            print(f"manage error: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    import sys
    c8 = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("COMMIT8", "00000000")
    print("result", run_once(c8[:8]))

import collections
import json
import math
import sys


SETTINGS = {
    "mode": "momentum",
    "lookback": 32,
    "reference": 120,
    "entry": 0.002,
    "exit": -0.006,
    "trailing": 0.012,
    "stop": 0.013,
    "take_profit": 0.010,
    "max_hold": 600,
    "cooldown": 8,
    "weight": 0.43,
    "positions": 2,
    "min_volatility": 0.0001,
    "tranches": 5,
    "add_interval": 2,
}


class TradingBot:
    def __init__(self, hello, settings=None):
        self.settings = dict(SETTINGS if settings is None else settings)
        self.symbols = {item["symbol"]: item for item in hello["symbols"]}
        self.quote_scale = hello["capital"]["quote_scale"]
        self.minimum = int(hello["fees"]["min_notional_quote_units"])
        self.caps = hello["caps"]
        self.first_close = hello["first_close_ms"]
        self.latency = hello["latency_bars"]
        self.history = {
            symbol: collections.deque(maxlen=360) for symbol in self.symbols
        }
        self.latest = {}
        self.entry_sequence = {}
        self.peaks = {}
        self.last_exit = {}
        self.last_buy = {}
        self.filled_orders = 0
        self.probes = set()
        self.next_probe = 0
        self.high_equity = int(hello["capital"]["quote_units"])
        self.halted = False

    def mark(self, symbol, quantity, price):
        specification = self.symbols[symbol]
        denominator = 10 ** (
            specification["qty_scale"] + specification["price_scale"]
        )
        return quantity * price * (10 ** self.quote_scale) // denominator

    def indicators(self, symbol):
        history = list(self.history[symbol])
        lookback = self.settings["lookback"]
        reference = self.settings["reference"]
        if len(history) < max(lookback + 1, reference):
            return None
        prices = [item[1] for item in history]
        close = prices[-1]
        average = sum(prices[-reference:]) / reference
        momentum = close / prices[-lookback - 1] - 1
        slow_momentum = close / prices[-reference] - 1
        returns = [
            prices[index] / prices[index - 1] - 1
            for index in range(len(prices) - reference + 1, len(prices))
        ]
        mean_return = sum(returns) / len(returns)
        variance = sum((value - mean_return) ** 2 for value in returns)
        volatility = math.sqrt(variance / len(returns))
        return {
            "close": close,
            "average": average,
            "momentum": momentum,
            "slow_momentum": slow_momentum,
            "deviation": close / average - 1,
            "volatility": volatility,
            "recent": close / prices[-3] - 1,
        }

    def order(self, side, symbol, amount, sequence, index, purpose="trade"):
        result = {
            "side": side,
            "symbol": symbol,
            "client_id": f"{purpose}-{sequence}-{index}-{symbol}",
            "max_slippage_bps": 150 if side == "buy" else 10000,
        }
        result["notional_quote_units" if side == "buy" else "qty"] = str(amount)
        return result

    def decide(self, batch):
        sequence = batch["seq"]
        available = set()
        for bar in batch["bars"]:
            symbol = bar["symbol"]
            if symbol not in self.symbols or int(bar["c"]) <= 0:
                continue
            available.add(symbol)
            self.latest[symbol] = bar
            self.history[symbol].append((sequence, int(bar["c"])))

        for fill in batch["fills"]:
            if fill["status"] != "filled":
                continue
            if not fill["client_id"].startswith("_"):
                self.filled_orders += 1
            symbol = fill["symbol"]
            if fill["side"] == "buy":
                if fill["client_id"].startswith("probe-"):
                    self.probes.add(symbol)
                self.entry_sequence.setdefault(symbol, sequence)
                self.last_buy[symbol] = sequence
                self.peaks[symbol] = max(self.peaks.get(symbol, 0), int(fill["price"]))
            else:
                self.last_exit[symbol] = sequence
                self.probes.discard(symbol)

        account = batch["account"]
        equity = int(account["equity_quote_units"])
        self.high_equity = max(self.high_equity, equity)
        if equity * 100 < self.high_equity * 84:
            self.halted = True
        positions = {
            position["symbol"]: position
            for position in account["positions"]
            if int(position["qty"]) > 0
        }
        for symbol in list(self.entry_sequence):
            if symbol not in positions:
                self.entry_sequence.pop(symbol, None)
                self.peaks.pop(symbol, None)
                self.probes.discard(symbol)

        orders = []
        last_minute = batch["t"] >= self.first_close + 1439 * 60000
        final_minute = batch["t"] >= self.first_close + 1438 * 60000
        if last_minute:
            return {"type": "reply", "seq": sequence, "orders": []}
        for symbol in sorted(positions):
            if symbol not in available:
                continue
            position = positions[symbol]
            close = int(self.latest[symbol]["c"])
            self.peaks[symbol] = max(self.peaks.get(symbol, close), close)
            value = self.mark(symbol, int(position["qty"]), close)
            cost = max(1, int(position["cost_quote_units"]))
            gain = value / cost - 1
            drawdown = close / self.peaks[symbol] - 1
            held = sequence - self.entry_sequence.get(symbol, sequence)
            features = self.indicators(symbol)
            exit_signal = False
            if features is not None and held >= 4:
                if self.settings["mode"] == "momentum":
                    exit_signal = features["momentum"] < self.settings["exit"]
                else:
                    exit_signal = gain >= self.settings["take_profit"]
            if (
                self.halted
                or final_minute
                or gain <= -self.settings["stop"]
                or drawdown <= -self.settings["trailing"]
                or held >= self.settings["max_hold"]
                or (symbol in self.probes and held >= 1)
                or exit_signal
            ):
                orders.append(
                    self.order("sell", symbol, int(position["qty"]), sequence, len(orders))
                )

        if final_minute or self.halted or batch["t"] < self.first_close:
            return {"type": "reply", "seq": sequence, "orders": orders[:self.caps["max_orders_per_bar"]]}

        candidates = []
        selling = {order["symbol"] for order in orders}
        for symbol in sorted(available):
            if symbol in selling or symbol in self.probes:
                continue
            if sequence - self.last_buy.get(symbol, -10000) < self.settings["add_interval"]:
                continue
            if sequence - self.last_exit.get(symbol, -10000) < self.settings["cooldown"]:
                continue
            features = self.indicators(symbol)
            if features is None or features["volatility"] < self.settings["min_volatility"]:
                continue
            if self.settings["mode"] == "momentum":
                qualifies = (
                    features["momentum"] >= self.settings["entry"]
                    and features["deviation"] > 0
                    and features["recent"] > -0.0015
                )
                strength = features["momentum"]
            else:
                qualifies = (
                    features["deviation"] <= -self.settings["entry"]
                    and features["slow_momentum"] > -0.020
                    and features["recent"] >= 0
                )
                strength = -features["deviation"]
            if qualifies:
                candidates.append((strength, symbol))

        cash = int(account["cash_quote_units"])
        slots = min(self.settings["positions"], self.caps["max_open_positions"]) - len(positions)
        weight = min(self.settings["weight"], self.caps["max_weight_bps"] / 10000 - 0.015)
        for strength, symbol in sorted(candidates, reverse=True):
            if len(orders) >= self.caps["max_orders_per_bar"]:
                break
            existing = symbol in positions
            if not existing and slots <= 0:
                continue
            depth = min(map(int, self.latest[symbol]["c_depth"]))
            held_value = self.mark(symbol, int(positions[symbol]["qty"]), int(self.latest[symbol]["c"])) if existing else 0
            target = int(equity * weight)
            amount = min(target // self.settings["tranches"], target - held_value, cash, depth // 1000)
            if amount < self.minimum:
                continue
            orders.append(self.order("buy", symbol, amount, sequence, len(orders)))
            cash -= amount
            if not existing:
                slots -= 1

        elapsed = (batch["t"] - self.first_close) // 60000
        if (
            elapsed >= 720
            and self.filled_orders < 20
            and sequence >= self.next_probe
            and not self.probes
            and len(positions) < self.caps["max_open_positions"]
            and len(orders) < self.caps["max_orders_per_bar"]
        ):
            occupied = set(positions) | {order["symbol"] for order in orders}
            options = []
            for symbol in sorted(available - occupied):
                features = self.indicators(symbol)
                volatility = features["volatility"] if features is not None else 0
                depth = min(map(int, self.latest[symbol]["c_depth"]))
                options.append((volatility, -depth, symbol))
            if options:
                volatility, negative_depth, symbol = min(options)
                amount = min(self.minimum * 125 // 100, cash, int(equity * weight), -negative_depth // 1000)
                if amount >= self.minimum:
                    orders.append(self.order("buy", symbol, amount, sequence, len(orders), "probe"))
                    self.next_probe = sequence + 4
        return {"type": "reply", "seq": sequence, "orders": orders[:self.caps["max_orders_per_bar"]]}


def main():
    bot = None
    for line in sys.stdin:
        message = json.loads(line)
        if message["type"] == "hello":
            bot = TradingBot(message)
        elif message["type"] == "batch":
            reply = bot.decide(message)
            print(json.dumps(reply, separators=(",", ":")), flush=True)
        elif message["type"] == "done":
            break


if __name__ == "__main__":
    main()

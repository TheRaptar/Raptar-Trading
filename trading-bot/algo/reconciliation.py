"""Offline replay of delivery executions. No routing, order creation or retry.

Replay the complete session from a reconciled opening snapshot. A fill is an
incremental trade, never a cumulative order update. Use one intent per symbol
per account per session as in paper_control. Intent prices are references.
"""
from dataclasses import dataclass
from datetime import date
import math

from .costs import DeliveryCosts
from .risk_gate import Order


@dataclass(frozen=True)
class Report:
    account: str
    session: str
    intent_id: str
    order_id: str
    event_id: str
    symbol: str
    side: str
    status: str
    shares: int = 0
    price: float = 0.
    trade_id: str = ""


def _require(ok, reason):
    if not ok:
        raise ValueError(reason)


def _key(s):
    return isinstance(s, str) and bool(s) and s.strip() == s


def _money(x):
    return type(x) in (int, float) and math.isfinite(x) and x >= 0


def replay(account: str, session: str, intents: dict[str, Order], reports, *,
           opening_cash, opening_positions, closing_cash, closing_positions,
           costs=DeliveryCosts()):
    """Conflicts must halt processing. HOLD never permits a resend.

    Require independent sources before claiming external evidence. Modelled
    charges are per symbol and side. Other session cash flows are unsupported.
    """
    _require(_key(account) and date.fromisoformat(session).isoformat() == session, "scope")
    _require(_money(opening_cash) and _money(closing_cash), "invalid cash")
    for positions in (opening_positions, closing_positions):
        _require(isinstance(positions, dict) and all(
            _key(s) and s == s.upper() and type(q) is int and q > 0
            for s, q in positions.items()), "invalid holdings")
    states, symbols = {}, set()
    for key, o in intents.items():
        _require(_key(key) and _key(o.symbol) and o.symbol == o.symbol.upper()
                 and o.symbol not in symbols and o.side in ("BUY", "SELL")
                 and o.product == "CNC" and type(o.qty) is int and o.qty > 0
                 and _money(o.price) and o.price > 0, "invalid or duplicate intent")
        if o.side == "SELL":
            _require(opening_positions.get(o.symbol, 0) >= o.qty, "oversell")
        symbols.add(o.symbol)
        states[key] = dict(status="UNKNOWN", shares=0, value=0., order_id=None)

    seen, links, trades = {}, {}, set()
    terminal = {"FILLED", "REJECTED", "CANCELLED"}
    for r in reports:
        _require(r.account == account and r.session == session and r.intent_id in intents
                 and _key(r.event_id) and _key(r.order_id), "unexpected report or scope")
        o, state = intents[r.intent_id], states[r.intent_id]
        _require((r.symbol, r.side) == (o.symbol, o.side) and type(r.shares) is int
                 and _money(r.price), "instrument, side or fill format")
        if r.event_id in seen:
            _require(seen[r.event_id] == r, "conflicting replay")
            continue
        seen[r.event_id] = r
        _require(links.setdefault(r.order_id, r.intent_id) == r.intent_id
                 and state["order_id"] in (None, r.order_id), "order identity changed")
        state["order_id"] = r.order_id
        _require(state["status"] not in terminal, "event after terminal status")
        if r.status in ("PARTIAL", "FILLED"):
            _require(_key(r.trade_id) and r.trade_id not in trades and r.shares > 0
                     and r.price > 0, "duplicate or invalid trade")
            trades.add(r.trade_id)
            state["shares"] += r.shares
            state["value"] += r.shares * r.price
            _require(state["shares"] <= o.qty and (state["shares"] == o.qty) == (r.status == "FILLED"),
                     "execution quantity disagrees with intent or status")
        else:
            _require(r.status in ("ACK", "REJECTED", "CANCELLED") and r.shares == r.price == 0
                     and r.trade_id == "", "unknown status or unexpected fill")
            _require(r.status == "CANCELLED" or state["shares"] == 0, "invalid status after partial")
        state["status"] = r.status

    cash, held, fees = opening_cash, dict(opening_positions), 0.
    for key, state in states.items():
        o, qty, value = intents[key], state["shares"], state["value"]
        state["remaining"] = o.qty - qty
        if not qty:
            continue
        sign = 1 if o.side == "BUY" else -1
        fee = costs.charges(o.side, value)
        _require(_money(fee), "invalid fee")
        fees += fee
        cash -= sign * value + fee
        held[o.symbol] = held.get(o.symbol, 0) + sign * qty
        if not held[o.symbol]:
            del held[o.symbol]
        state.update(vwap=value / qty, charges=fee,
                     adverse_bps=sign * (value / qty / o.price - 1) * 10000)
    _require(held == closing_positions, "closing holdings mismatch")
    _require(_money(cash) and math.isclose(cash, closing_cash, abs_tol=.01, rel_tol=0),
             "closing cash mismatch")
    complete = bool(states) and all(s["status"] == "FILLED" for s in states.values())
    return dict(status="MATCH" if complete else "HOLD", cash=cash, positions=held,
                charges=fees, orders=states)

"""Read-only Stock Screener (SS) transition and outcome evaluation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable


CAPITAL_PKR = 100_000.0


def _number(value: Any) -> float | None:
    if value is None:
        return None
    parsed = float(value)
    return parsed if parsed > 0 else None


def _round(value: float | None, digits: int = 4) -> float | None:
    return None if value is None else round(value, digits)


def _fees(price: float, shares: float) -> dict[str, float]:
    commission = max(0.0015 * price * shares, 0.03 * shares)
    sst = 0.15 * commission
    cdc = 0.005 * shares
    return {
        "commission_pkr": round(commission, 2),
        "sst_pkr": round(sst, 2),
        "cdc_pkr": round(cdc, 2),
        "total_pkr": round(commission + sst + cdc, 2),
    }


@dataclass(frozen=True)
class Fill:
    status: str
    date: str | None
    price: float | None
    bar_index: int | None
    reason: str | None


def _fill_after(observed_date: str, bars: list[dict[str, Any]]) -> Fill:
    """Use the first session after observation; never skip or substitute its open."""
    for index, bar in enumerate(bars):
        if bar["date"] > observed_date:
            price = _number(bar.get("open_adj"))
            if price is None:
                return Fill(
                    "PENDING_DATA", bar["date"], None, index,
                    "Adjusted open is unavailable for the first trading session after observed_date.",
                )
            return Fill("FILLED", bar["date"], price, index, None)
    return Fill(
        "PENDING_DATA", None, None, None,
        "No OHLC session is available after observed_date.",
    )


def _excursions(
    bars: list[dict[str, Any]], entry_index: int, end_exclusive: int, entry_price: float
) -> tuple[float | None, float | None, int]:
    active = bars[entry_index:end_exclusive]
    highs = [_number(row.get("high_adj")) for row in active]
    lows = [_number(row.get("low_adj")) for row in active]
    valid_highs = [value for value in highs if value is not None]
    valid_lows = [value for value in lows if value is not None]
    mfe = 100 * (max(valid_highs) / entry_price - 1) if valid_highs else None
    mae = 100 * (min(valid_lows) / entry_price - 1) if valid_lows else None
    return _round(mfe), _round(mae), len(active)


def _event(row: dict[str, Any], previous_side: str) -> dict[str, Any]:
    side = str(row["side"]).title()
    event_type = "BUY" if side == "Buy" else "SELL"
    return {
        "symbol": row["symbol"],
        "event_type": event_type,
        "previous_side": previous_side,
        "side": side,
        "observed_date": row["scrape_date"],
        "signal_date": row.get("signal_date"),
        "signal_price": row.get("signal_price"),
        "stop_level": row.get("stop_level"),
        "stop_direction": row.get("stop_direction"),
        "current_price": row.get("current_price"),
        "ss_return_raw": row.get("ss_return_raw"),
        "marker_date": row["scrape_date"],
    }


def evaluate_ss_history(
    symbol: str,
    state_rows: Iterable[dict[str, Any]],
    ohlc_rows: Iterable[dict[str, Any]],
) -> dict[str, Any]:
    states = sorted((dict(row) for row in state_rows), key=lambda row: row["scrape_date"])
    bars = sorted((dict(row) for row in ohlc_rows), key=lambda row: row["date"])
    events: list[dict[str, Any]] = []
    for previous, current in zip(states, states[1:]):
        previous_side = str(previous["side"]).title()
        current_side = str(current["side"]).title()
        if previous_side != current_side and {previous_side, current_side} == {"Buy", "Sell"}:
            events.append(_event(current, previous_side))

    for event in events:
        fill = _fill_after(event["observed_date"], bars)
        event.update({
            "execution_status": fill.status,
            "execution_date": fill.date,
            "execution_price": _round(fill.price),
            "pending_reason": fill.reason,
        })

    trades: list[dict[str, Any]] = []
    for index, entry_event in enumerate(events):
        if entry_event["event_type"] != "BUY":
            continue
        exit_event = next(
            (candidate for candidate in events[index + 1:] if candidate["event_type"] == "SELL"),
            None,
        )
        entry = _fill_after(entry_event["observed_date"], bars)
        exit_fill = _fill_after(exit_event["observed_date"], bars) if exit_event else None
        pending_reason = entry.reason
        if entry.status != "FILLED":
            status = "PENDING_DATA"
        elif exit_event and exit_fill and exit_fill.status != "FILLED":
            status = "PENDING_DATA"
            pending_reason = exit_fill.reason
        elif exit_event:
            status = "COMPLETED"
        else:
            status = "OPEN"

        gross_return = None
        holding_sessions = None
        mfe = mae = None
        excursion_sessions = 0
        excursion_status = None
        fees = None
        net_return = None
        shares = None
        if entry.status == "FILLED" and entry.bar_index is not None and entry.price is not None:
            if status == "COMPLETED" and exit_fill and exit_fill.bar_index is not None:
                end_exclusive = exit_fill.bar_index
                gross_return = 100 * (exit_fill.price / entry.price - 1)
                excursion_status = "REALIZED"
            else:
                end_exclusive = len(bars)
                excursion_status = "UNREALIZED_CURRENT"
            mfe, mae, excursion_sessions = _excursions(
                bars, entry.bar_index, end_exclusive, entry.price
            )
            holding_sessions = max(0, end_exclusive - entry.bar_index)
            shares = CAPITAL_PKR / entry.price
            if status == "COMPLETED" and exit_fill and exit_fill.price is not None:
                buy_fees = _fees(entry.price, shares)
                sell_fees = _fees(exit_fill.price, shares)
                fees = {
                    "entry": buy_fees,
                    "exit": sell_fees,
                    "total_pkr": round(buy_fees["total_pkr"] + sell_fees["total_pkr"], 2),
                }
                net_return = 100 * (
                    exit_fill.price * shares - sell_fees["total_pkr"]
                    - entry.price * shares - buy_fees["total_pkr"]
                ) / CAPITAL_PKR

        trades.append({
            "symbol": symbol,
            "status": status,
            "buy_observed_date": entry_event["observed_date"],
            "buy_signal_date": entry_event.get("signal_date"),
            "buy_signal_price": entry_event.get("signal_price"),
            "entry_date": entry.date,
            "entry_price": _round(entry.price),
            "sell_observed_date": exit_event["observed_date"] if exit_event else None,
            "sell_signal_date": exit_event.get("signal_date") if exit_event else None,
            "sell_signal_price": exit_event.get("signal_price") if exit_event else None,
            "exit_date": exit_fill.date if exit_fill else None,
            "exit_price": _round(exit_fill.price) if exit_fill else None,
            "entry_observed_date": entry_event["observed_date"],
            "entry_signal_date": entry_event.get("signal_date"),
            "entry_execution_date": entry.date,
            "entry_execution_price": _round(entry.price),
            "exit_observed_date": exit_event["observed_date"] if exit_event else None,
            "exit_signal_date": exit_event.get("signal_date") if exit_event else None,
            "exit_execution_date": exit_fill.date if exit_fill else None,
            "exit_execution_price": _round(exit_fill.price) if exit_fill else None,
            "holding_sessions": holding_sessions,
            "gross_return_pct": _round(gross_return),
            "mfe_pct": mfe,
            "mae_pct": mae,
            "excursion_sessions": excursion_sessions,
            "excursion_status": excursion_status,
            "assumed_capital_pkr": CAPITAL_PKR if shares is not None else None,
            "shares": _round(shares, 6),
            "fees": fees,
            "net_return_pct": _round(net_return),
            "slippage_included": False,
            "pending_reason": pending_reason,
        })

    completed = [trade for trade in trades if trade["status"] == "COMPLETED"]
    returns = [trade["gross_return_pct"] for trade in completed if trade["gross_return_pct"] is not None]
    latest = states[-1] if states else None
    return {
        "symbol": symbol,
        "events": events,
        "trades": trades,
        "summary": {
            "latest_side": str(latest["side"]).title() if latest else None,
            "latest_observed_date": latest["scrape_date"] if latest else None,
            "buy_events": sum(event["event_type"] == "BUY" for event in events),
            "sell_events": sum(event["event_type"] == "SELL" for event in events),
            "completed_trades": len(completed),
            "open_trades": sum(trade["status"] == "OPEN" for trade in trades),
            "pending_trades": sum(trade["status"] == "PENDING_DATA" for trade in trades),
            "win_rate_pct": _round(100 * sum(value > 0 for value in returns) / len(returns)) if returns else None,
            "average_gross_return_pct": _round(sum(returns) / len(returns)) if returns else None,
        },
        "execution_policy": {
            "marker_date": "observed_date (ss_state.scrape_date)",
            "fill": "adjusted open of first available trading session strictly after observed_date",
            "fallbacks": "none",
        },
        "cost_policy": {
            "capital_pkr": CAPITAL_PKR,
            "capital_source": "Accepted C7 SS R4 per-symbol sizing convention",
            "commission": "max(0.15% of trade value, PKR 0.03/share)",
            "sst": "15% of commission",
            "cdc": "PKR 0.005/share",
            "slippage_included": False,
        },
    }

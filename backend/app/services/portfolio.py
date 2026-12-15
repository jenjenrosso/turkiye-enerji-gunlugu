"""Simplified daily portfolio revenue & imbalance-cost simulator (Phase 7 / v2.0).

This is a deliberately transparent *estimate* for planning purposes:

* Energy revenue = actual generation × price, where price is the latest YEKDEM
  unit cost (YEKBED) for YEKDEM-eligible positions and the period-average PTF
  for merchant positions.
* Imbalance cost: shortfalls (actual < forecast) are charged at the average
  SMF × ``imbalance_penalty_factor``; surplus (actual > forecast) is charged a
  10 % spread on PTF as a conservative estimate. Real settlement (KUPST etc.)
  is more complex — see EPİAŞ mevzuat.
"""

from __future__ import annotations

from typing import Any

from app.api.v1.common import mean


def simulate_portfolio(
    positions: list[dict[str, Any]],
    hourly_prices: list[dict[str, Any]],
    *,
    yekbed_try_mwh: float | None = None,
    imbalance_penalty_factor: float = 1.0,
    period_label: str = "Son 24 saat ortalaması",
) -> dict[str, Any]:
    if not positions:
        raise ValueError("En az bir portföy pozisyonu gerekli.")
    ptf_avg = mean([row.get("ptf_try") for row in hourly_prices])
    smf_avg = mean([row.get("smf_try") for row in hourly_prices])
    if smf_avg is None:
        smf_avg = ptf_avg
    if ptf_avg is None:
        raise ValueError("Fiyat verisi bulunamadı (ptf_try yok).")
    if imbalance_penalty_factor <= 0:
        raise ValueError("imbalance_penalty_factor pozitif olmalı.")

    items: list[dict[str, Any]] = []
    total_revenue = 0.0
    total_imbalance = 0.0
    for position in positions:
        name = str(position.get("name") or "Pozisyon")
        fuel_type = str(position.get("fuel_type") or "wind")
        capacity_mw = float(position.get("capacity_mw") or 0.0)
        forecast = float(position.get("forecast_generation_mwh") or 0.0)
        actual_raw = position.get("actual_generation_mwh")
        actual = float(actual_raw) if actual_raw is not None else forecast
        is_yekdem = bool(position.get("is_yekdem"))
        use_yekdem_price = is_yekdem and yekbed_try_mwh is not None
        applied_price = float(yekbed_try_mwh) if use_yekdem_price else float(ptf_avg)

        energy_revenue = actual * applied_price
        deviation = actual - forecast
        shortfall = max(0.0, forecast - actual)
        surplus = max(0.0, actual - forecast)
        imbalance_cost = shortfall * float(smf_avg) * imbalance_penalty_factor + surplus * float(ptf_avg) * 0.10
        net_revenue = energy_revenue - imbalance_cost
        total_revenue += energy_revenue
        total_imbalance += imbalance_cost
        items.append(
            {
                "name": name,
                "fuel_type": fuel_type,
                "capacity_mw": round(capacity_mw, 2),
                "is_yekdem": is_yekdem,
                "price_source": "YEKBED" if use_yekdem_price else "PTF",
                "forecast_generation_mwh": round(forecast, 2),
                "actual_generation_mwh": round(actual, 2),
                "deviation_mwh": round(deviation, 2),
                "applied_price_try_mwh": round(applied_price, 2),
                "energy_revenue_try": round(energy_revenue, 2),
                "imbalance_cost_try": round(imbalance_cost, 2),
                "net_revenue_try": round(net_revenue, 2),
                "realized_price_try_mwh": round(net_revenue / actual, 2) if actual > 1e-9 else None,
            }
        )

    return {
        "ptf_avg_try": round(float(ptf_avg), 2),
        "smf_avg_try": round(float(smf_avg), 2),
        "yekbed_try_mwh": round(float(yekbed_try_mwh), 2) if yekbed_try_mwh is not None else None,
        "total_energy_revenue_try": round(total_revenue, 2),
        "total_imbalance_cost_try": round(total_imbalance, 2),
        "total_net_revenue_try": round(total_revenue - total_imbalance, 2),
        "positions": items,
        "assumptions": {
            "period": period_label,
            "price_basis": "PTF (merchant) / YEKBED (YEKDEM) ortalaması",
            "imbalance_penalty_factor": imbalance_penalty_factor,
            "shortfall_charge": "SMF × faktör",
            "surplus_charge": "PTF × 0.10 (temkinli marj)",
        },
        "notes": "Basitleştirilmiş tahmini simülasyondur; resmi uzlaştırma/KUPST hesabı değildir, yatırım tavsiyesi değildir.",
    }


__all__ = ["simulate_portfolio"]

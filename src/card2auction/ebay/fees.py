from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FeeEstimate:
    """Rough Sports Trading Cards FVF estimate (Takehome published rates)."""

    sold_price: float
    shipping_buyer_paid: float
    sales_tax: float
    item_cost: float
    label_cost: float
    store_basic_or_higher: bool
    fee_base: float
    final_value_fee: float
    per_order_fee: float
    insertion_fee: float
    total_ebay_fees: float
    payout: float
    net_profit: float


def estimate_trading_card_fees(
    *,
    sold_price: float,
    shipping_buyer_paid: float = 0.0,
    sales_tax: float = 0.0,
    item_cost: float = 0.0,
    label_cost: float = 0.0,
    packaging: float = 0.0,
    store_basic_or_higher: bool = False,
    insertion_fee: float = 0.0,
    promoted_ad_rate: float = 0.0,
) -> FeeEstimate:
    """
    US Sports/TCG-style FVF approximation (rates checked vs Takehome calculator docs):
    - No store / Starter: 13.25% up to $7,500 of fee base, then 2.35%
    - Basic store+: 12.35% up to $2,500, then 2.35%
    - Per-order: $0.30 if order total <= $10 else $0.40
    Fee base includes item + buyer shipping + sales tax.
    """
    fee_base = max(0.0, sold_price + shipping_buyer_paid + sales_tax)
    order_total = sold_price + shipping_buyer_paid
    if store_basic_or_higher:
        tier1_rate, tier1_cap = 0.1235, 2500.0
    else:
        tier1_rate, tier1_cap = 0.1325, 7500.0

    if fee_base <= tier1_cap:
        fvf = fee_base * tier1_rate
    else:
        fvf = tier1_cap * tier1_rate + (fee_base - tier1_cap) * 0.0235

    per_order = 0.30 if order_total <= 10.0 else 0.40
    ads = fee_base * (promoted_ad_rate / 100.0) if promoted_ad_rate else 0.0
    total_fees = fvf + per_order + insertion_fee + ads
    payout = sold_price + shipping_buyer_paid - total_fees
    net = payout - item_cost - label_cost - packaging

    return FeeEstimate(
        sold_price=sold_price,
        shipping_buyer_paid=shipping_buyer_paid,
        sales_tax=sales_tax,
        item_cost=item_cost,
        label_cost=label_cost,
        store_basic_or_higher=store_basic_or_higher,
        fee_base=round(fee_base, 2),
        final_value_fee=round(fvf, 2),
        per_order_fee=per_order,
        insertion_fee=insertion_fee,
        total_ebay_fees=round(total_fees, 2),
        payout=round(payout, 2),
        net_profit=round(net, 2),
    )

"""Deterministic synthetic commerce lakehouse dataset generator with controlled Bronze anomalies."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

SEGMENTS = ["Enterprise", "SMB", "Consumer"]
REGIONS = ["Jakarta", "Surabaya", "Bandung", "Medan", "Bali", "Yogyakarta"]
CHANNELS = ["Organic", "Paid Search", "Referral", "Partnership", "Social"]
ORDER_CHANNELS = ["web", "mobile_app", "b2b_portal"]
PAYMENT_METHODS = ["virtual_account", "qris", "credit_card", "e_wallet", "bank_transfer"]
REFUND_REASONS = [
    "damaged_item",
    "late_delivery",
    "wrong_sku",
    "customer_remorse",
    "fraud_suspected",
]

CATALOG = [
    ("SKU-101", "CloudPulse Telemetry Hub", "Electronics", 2_450_000.0, 1_470_000.0),
    ("SKU-102", "EdgeGateway Pro X2", "Electronics", 3_800_000.0, 2_200_000.0),
    ("SKU-103", "SmartSensor Kit v3", "Electronics", 950_000.0, 520_000.0),
    ("SKU-201", "MetricPulse API Seats (Annual)", "SaaS Add-ons", 4_200_000.0, 630_000.0),
    ("SKU-202", "AI Anomaly Alert Pack", "SaaS Add-ons", 1_650_000.0, 280_000.0),
    ("SKU-301", "ErgoStand Aluminum Riser", "Workspace Gear", 680_000.0, 340_000.0),
    ("SKU-302", "Mechanical KeyDeck 75", "Workspace Gear", 1_350_000.0, 740_000.0),
    ("SKU-401", "Minimalist Desk Lamp LED", "Home & Living", 520_000.0, 260_000.0),
    ("SKU-402", "Acoustic Felt Panel Set", "Home & Living", 790_000.0, 395_000.0),
    ("SKU-501", "TechWeave Hoodie", "Fashion", 450_000.0, 195_000.0),
    ("SKU-502", "Commuter Water-Repellent Pack", "Fashion", 890_000.0, 410_000.0),
    ("SKU-601", "BlueLight Shield Drops", "Health & Beauty", 240_000.0, 95_000.0),
]

FIRST_NAMES = [
    "Aditya", "Bima", "Citra", "Dewi", "Eka", "Farel", "Gita", "Hendra",
    "Intan", "Joko", "Kartika", "Laras", "Maulana", "Nadia", "Oka", "Putri",
    "Qori", "Raka", "Sinta", "Taufik", "Utami", "Vina", "Wahyu", "Yusuf",
]
LAST_NAMES = [
    "Pratama", "Saputra", "Wijaya", "Kusuma", "Hidayat", "Santoso",
    "Nugroho", "Permana", "Lestari", "Rahmawati", "Setiawan", "Gunawan",
]


def generate_bronze_dataset(
    bronze_dir: str | Path,
    seed: int = 42,
    n_customers: int = 1200,
    n_orders: int = 4800,
) -> dict[str, pd.DataFrame]:
    """Generate 5 realistic commerce Bronze tables with injected anomalies for quarantine testing."""
    rng = np.random.default_rng(seed)
    out_dir = Path(bronze_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    base_start = datetime(2026, 7, 1, 0, 0, 0)
    ingest_ts = datetime(2026, 12, 31, 23, 55, 0)

    # 1. Customers
    cust_rows: list[dict] = []
    for i in range(1, n_customers + 1):
        cid = f"CUST-{i:05d}"
        fname = FIRST_NAMES[int(rng.integers(0, len(FIRST_NAMES)))]
        lname = LAST_NAMES[int(rng.integers(0, len(LAST_NAMES)))]
        seg = str(rng.choice(SEGMENTS, p=[0.18, 0.34, 0.48]))
        region = str(rng.choice(REGIONS, p=[0.32, 0.22, 0.16, 0.12, 0.10, 0.08]))
        channel = str(rng.choice(CHANNELS, p=[0.28, 0.26, 0.18, 0.12, 0.16]))
        # Concentrated earlier signup dates so cohorts span multiple months
        signup_offset = int(rng.integers(0, 150))
        signup_dt = (base_start + timedelta(days=signup_offset)).date()
        cust_rows.append(
            {
                "customer_id": cid,
                "email": f"{fname.lower()}.{lname.lower()}{i}@example.co.id",
                "full_name": f"{fname} {lname}",
                "segment": seg,
                "region": region,
                "acquisition_channel": channel,
                "signup_date": signup_dt.isoformat(),
                "ingested_at": ingest_ts.isoformat(),
            }
        )

    df_customers = pd.DataFrame(cust_rows)
    # Inject Silver-cleanable casing + duplicates + bad emails for quarantine
    df_customers.loc[5, "segment"] = "  enterprise "
    df_customers.loc[12, "region"] = " jakarta "
    bad_customers = pd.DataFrame(
        [
            {
                "customer_id": "CUST-00010",
                "email": "duplicate.older@example.co.id",
                "full_name": "Duplicate Old Row",
                "segment": "SMB",
                "region": "Jakarta",
                "acquisition_channel": "Organic",
                "signup_date": "2026-07-05",
                "ingested_at": (ingest_ts - timedelta(hours=12)).isoformat(),
            },
            {
                "customer_id": "CUST-BAD01",
                "email": "invalid-email-no-at",
                "full_name": "Corrupt Email User",
                "segment": "Consumer",
                "region": "Bandung",
                "acquisition_channel": "Social",
                "signup_date": "2026-08-01",
                "ingested_at": ingest_ts.isoformat(),
            },
            {
                "customer_id": None,
                "email": "missing.pk@example.co.id",
                "full_name": "Missing Primary Key",
                "segment": "SMB",
                "region": "Medan",
                "acquisition_channel": "Referral",
                "signup_date": "2026-08-10",
                "ingested_at": ingest_ts.isoformat(),
            },
        ]
    )
    df_customers = pd.concat([df_customers, bad_customers], ignore_index=True)

    # 2. Orders + Items + Payments + Refunds
    valid_cids = df_customers.iloc[:n_customers]["customer_id"].tolist()
    cust_signups = dict(
        zip(
            df_customers.iloc[:n_customers]["customer_id"],
            pd.to_datetime(df_customers.iloc[:n_customers]["signup_date"]),
        )
    )
    cust_segments = dict(
        zip(
            df_customers.iloc[:n_customers]["customer_id"],
            df_customers.iloc[:n_customers]["segment"],
        )
    )

    order_rows: list[dict] = []
    item_rows: list[dict] = []
    payment_rows: list[dict] = []
    refund_rows: list[dict] = []

    item_seq = 1
    pay_seq = 1
    ref_seq = 1
    end_limit = datetime(2026, 12, 31, 22, 0, 0)

    for o_idx in range(1, n_orders + 1):
        oid = f"ORD-{o_idx:06d}"
        cid = str(valid_cids[int(rng.integers(0, len(valid_cids)))])
        signup_dt = cust_signups[cid].to_pydatetime()
        max_days = max(1, (end_limit - signup_dt).days)
        order_offset = int(rng.integers(0, max_days + 1))
        order_ts = signup_dt + timedelta(
            days=order_offset,
            hours=int(rng.integers(6, 23)),
            minutes=int(rng.integers(0, 60)),
        )
        if order_ts > end_limit:
            order_ts = end_limit - timedelta(hours=int(rng.integers(1, 10)))

        seg = cust_segments[cid]
        if seg == "Enterprise":
            och = str(rng.choice(ORDER_CHANNELS, p=[0.30, 0.10, 0.60]))
        elif seg == "SMB":
            och = str(rng.choice(ORDER_CHANNELS, p=[0.48, 0.22, 0.30]))
        else:
            och = str(rng.choice(ORDER_CHANNELS, p=[0.45, 0.50, 0.05]))

        status = str(rng.choice(["completed", "shipped", "processing", "cancelled", "returned"], p=[0.66, 0.14, 0.07, 0.07, 0.06]))
        promo = str(rng.choice(["NONE", "WELCOME10", "Q4BOOST", "VIP15"], p=[0.62, 0.16, 0.14, 0.08]))
        shipping = float(rng.choice([0, 15_000, 25_000, 45_000], p=[0.30, 0.35, 0.25, 0.10]))

        order_rows.append(
            {
                "order_id": oid,
                "customer_id": cid,
                "order_ts": order_ts.isoformat(),
                "order_status": status,
                "channel": och,
                "promo_code": promo,
                "shipping_fee_idr": shipping,
                "ingested_at": ingest_ts.isoformat(),
            }
        )

        # 1 to 3 items per order
        n_items = int(rng.choice([1, 2, 3], p=[0.55, 0.32, 0.13]))
        chosen_skus = rng.choice(len(CATALOG), size=n_items, replace=False)
        order_net_items_total = 0.0

        for sku_idx in chosen_skus:
            sku, pname, cat, price, cogs = CATALOG[int(sku_idx)]
            qty = int(rng.choice([1, 2, 3, 5], p=[0.62, 0.22, 0.11, 0.05]))
            disc = 0.0 if promo == "NONE" else (0.10 if promo == "WELCOME10" else (0.12 if promo == "Q4BOOST" else 0.15))
            line_net = qty * price * (1.0 - disc)
            order_net_items_total += line_net
            item_rows.append(
                {
                    "order_item_id": f"ITEM-{item_seq:07d}",
                    "order_id": oid,
                    "product_id": sku,
                    "product_name": pname,
                    "category": cat,
                    "quantity": qty,
                    "unit_price_idr": float(price),
                    "unit_cogs_idr": float(cogs),
                    "discount_pct": float(disc),
                    "ingested_at": ingest_ts.isoformat(),
                }
            )
            item_seq += 1

        # Payment
        pmethod = str(rng.choice(PAYMENT_METHODS, p=[0.28, 0.24, 0.22, 0.16, 0.10]))
        fee_rate = 0.022 if pmethod == "credit_card" else (0.007 if pmethod == "qris" else 0.005)
        if status == "cancelled":
            pstatus = "failed"
            paid_amt = 0.0
            pfee = 0.0
        else:
            pstatus = "paid" if status in ("completed", "shipped", "returned") else "pending"
            paid_amt = round(order_net_items_total + shipping, 2)
            pfee = round(paid_amt * fee_rate, 2)

        payment_rows.append(
            {
                "payment_id": f"PAY-{pay_seq:06d}",
                "order_id": oid,
                "payment_method": pmethod,
                "payment_status": pstatus,
                "paid_amount_idr": paid_amt,
                "payment_fee_idr": pfee,
                "paid_at": (order_ts + timedelta(minutes=8)).isoformat(),
                "ingested_at": ingest_ts.isoformat(),
            }
        )
        pay_seq += 1

        # Refund on returned orders + occasional partial refund
        if status == "returned":
            ref_amt = round(order_net_items_total * float(rng.choice([0.5, 1.0], p=[0.25, 0.75])), 2)
            reason = str(rng.choice(REFUND_REASONS, p=[0.34, 0.28, 0.18, 0.15, 0.05]))
            refund_rows.append(
                {
                    "refund_id": f"REF-{ref_seq:06d}",
                    "order_id": oid,
                    "refund_reason": reason,
                    "refund_amount_idr": ref_amt,
                    "refund_status": "approved",
                    "refunded_at": (order_ts + timedelta(days=int(rng.integers(2, 10)))).isoformat(),
                    "ingested_at": ingest_ts.isoformat(),
                }
            )
            ref_seq += 1

    # Inject controlled Bronze anomalies into orders, order_items, payments, refunds
    order_rows.extend(
        [
            {
                "order_id": "ORD-000010",
                "customer_id": "CUST-00001",
                "order_ts": "2026-08-01T10:00:00",
                "order_status": "completed",
                "channel": "web",
                "promo_code": "NONE",
                "shipping_fee_idr": 15000.0,
                "ingested_at": (ingest_ts - timedelta(hours=6)).isoformat(),
            },
            {
                "order_id": "ORD-ORPHAN-1",
                "customer_id": "CUST-99999",
                "order_ts": "2026-09-12T12:00:00",
                "order_status": "completed",
                "channel": "web",
                "promo_code": "NONE",
                "shipping_fee_idr": 15000.0,
                "ingested_at": ingest_ts.isoformat(),
            },
            {
                "order_id": "ORD-NEGSHIP-1",
                "customer_id": "CUST-00002",
                "order_ts": "2026-09-15T14:00:00",
                "order_status": "completed",
                "channel": "web",
                "promo_code": "NONE",
                "shipping_fee_idr": -50000.0,
                "ingested_at": ingest_ts.isoformat(),
            },
        ]
    )

    item_rows.extend(
        [
            {
                "order_item_id": "ITEM-NEGQTY-1",
                "order_id": "ORD-000001",
                "product_id": "SKU-101",
                "product_name": "CloudPulse Telemetry Hub",
                "category": "Electronics",
                "quantity": -2,
                "unit_price_idr": 2_450_000.0,
                "unit_cogs_idr": 1_470_000.0,
                "discount_pct": 0.0,
                "ingested_at": ingest_ts.isoformat(),
            },
            {
                "order_item_id": "ITEM-ORPHAN-1",
                "order_id": "ORD-NONEXISTENT",
                "product_id": "SKU-101",
                "product_name": "CloudPulse Telemetry Hub",
                "category": "Electronics",
                "quantity": 1,
                "unit_price_idr": 2_450_000.0,
                "unit_cogs_idr": 1_470_000.0,
                "discount_pct": 0.0,
                "ingested_at": ingest_ts.isoformat(),
            },
        ]
    )

    payment_rows.append(
        {
            "payment_id": "PAY-NEGAMT-1",
            "order_id": "ORD-000001",
            "payment_method": "qris",
            "payment_status": "paid",
            "paid_amount_idr": -100_000.0,
            "payment_fee_idr": 0.0,
            "paid_at": "2026-09-01T10:00:00",
            "ingested_at": ingest_ts.isoformat(),
        }
    )

    refund_rows.append(
        {
            "refund_id": "REF-ZERO-1",
            "order_id": "ORD-000001",
            "refund_reason": "damaged_item",
            "refund_amount_idr": 0.0,
            "refund_status": "approved",
            "refunded_at": "2026-09-05T10:00:00",
            "ingested_at": ingest_ts.isoformat(),
        }
    )

    tables = {
        "bronze_customers": pd.DataFrame(df_customers),
        "bronze_orders": pd.DataFrame(order_rows),
        "bronze_order_items": pd.DataFrame(item_rows),
        "bronze_payments": pd.DataFrame(payment_rows),
        "bronze_refunds": pd.DataFrame(refund_rows),
    }

    for name, df in tables.items():
        df.to_parquet(out_dir / f"{name}.parquet", index=False)

    return tables

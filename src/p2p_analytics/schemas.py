"""Data contracts: Pydantic input validators, schema drift detection, and PyArrow Parquet schemas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pyarrow as pa
from pydantic import BaseModel, ConfigDict, Field, field_validator


def _coerce_optional_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _coerce_optional_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Schema drift detection (critical for unofficial frontend APIs like Binance P2P)
# ---------------------------------------------------------------------------

EXPECTED_BINANCE_TOP_KEYS = frozenset({"code", "message", "data", "total", "success"})
EXPECTED_BINANCE_ADV_KEYS = frozenset(
    {
        "advNo",
        "classify",
        "tradeType",
        "asset",
        "fiatUnit",
        "price",
        "surplusAmount",
        "tradableQuantity",
        "minSingleTransAmount",
        "maxSingleTransAmount",
        "dynamicMaxSingleTransAmount",
        "payTimeLimit",
        "tradeMethods",
        "isTradable",
    }
)
EXPECTED_BINANCE_ADVERTISER_KEYS = frozenset(
    {
        "userNo",
        "nickName",
        "userType",
        "monthOrderCount",
        "monthFinishRate",
        "positiveRate",
        "proMerchant",
    }
)
EXPECTED_CRIPTOYA_QUOTE_KEYS = frozenset({"ask", "totalAsk", "bid", "totalBid", "time"})


@dataclass(frozen=True)
class SchemaDriftReport:
    """Summary of missing expected fields or newly added fields in a raw payload."""

    source: str
    section: str
    missing_expected_keys: tuple[str, ...]
    unexpected_keys: tuple[str, ...]

    @property
    def has_drift(self) -> bool:
        return bool(self.missing_expected_keys)


def detect_schema_drift(
    source: str,
    section: str,
    payload: dict[str, Any],
    expected_keys: frozenset[str],
    *,
    track_unexpected: bool = False,
) -> SchemaDriftReport:
    """Compare observed JSON keys against expected keys without failing the pipeline."""
    observed = set(payload.keys())
    missing = tuple(sorted(expected_keys - observed))
    unexpected = tuple(sorted(observed - expected_keys)) if track_unexpected else ()
    return SchemaDriftReport(
        source=source,
        section=section,
        missing_expected_keys=missing,
        unexpected_keys=unexpected,
    )


# ---------------------------------------------------------------------------
# Input validation models (Binance P2P)
# ---------------------------------------------------------------------------


class BinanceTradeMethod(BaseModel):
    model_config = ConfigDict(extra="allow")

    identifier: str | None = None
    payType: str | None = None
    tradeMethodName: str | None = None
    tradeMethodShortName: str | None = None

    @property
    def normalized_identifier(self) -> str:
        return (
            self.identifier
            or self.payType
            or self.tradeMethodName
            or "UNKNOWN"
        ).strip()

    @property
    def display_name(self) -> str:
        return (
            self.tradeMethodName
            or self.tradeMethodShortName
            or self.identifier
            or self.payType
            or "Unknown"
        ).strip()


class BinanceAdv(BaseModel):
    model_config = ConfigDict(extra="allow")

    advNo: str
    tradeType: str
    asset: str
    fiatUnit: str
    price: float
    classify: str | None = None
    surplusAmount: float | None = None
    tradableQuantity: float | None = None
    minSingleTransAmount: float | None = None
    maxSingleTransAmount: float | None = None
    dynamicMaxSingleTransAmount: float | None = None
    payTimeLimit: int | None = None
    isTradable: bool | None = None
    tradeMethods: list[BinanceTradeMethod] = Field(default_factory=list)

    @field_validator("price", mode="before")
    @classmethod
    def _validate_price(cls, value: Any) -> float:
        parsed = _coerce_optional_float(value)
        if parsed is None or parsed <= 0:
            raise ValueError(f"Invalid positive price: {value!r}")
        return parsed

    @field_validator(
        "surplusAmount",
        "tradableQuantity",
        "minSingleTransAmount",
        "maxSingleTransAmount",
        "dynamicMaxSingleTransAmount",
        mode="before",
    )
    @classmethod
    def _validate_optional_floats(cls, value: Any) -> float | None:
        return _coerce_optional_float(value)

    @field_validator("payTimeLimit", mode="before")
    @classmethod
    def _validate_optional_ints(cls, value: Any) -> int | None:
        return _coerce_optional_int(value)

    @field_validator("tradeMethods", mode="before")
    @classmethod
    def _validate_trade_methods(cls, value: Any) -> list[Any]:
        return value if isinstance(value, list) else []


class BinanceAdvertiser(BaseModel):
    model_config = ConfigDict(extra="allow")

    userNo: str | None = None
    nickName: str | None = None
    userType: str | None = None
    monthOrderCount: int | None = None
    monthFinishRate: float | None = None
    positiveRate: float | None = None
    proMerchant: bool | None = None

    @field_validator("monthOrderCount", mode="before")
    @classmethod
    def _validate_month_orders(cls, value: Any) -> int | None:
        return _coerce_optional_int(value)

    @field_validator("monthFinishRate", "positiveRate", mode="before")
    @classmethod
    def _validate_rates(cls, value: Any) -> float | None:
        return _coerce_optional_float(value)

    @field_validator("proMerchant", mode="before")
    @classmethod
    def _validate_pro_merchant(cls, value: Any) -> bool | None:
        # Binance P2P returns null for regular merchants and a dict (e.g. merchantLogo/Description) for Pro Merchants.
        if value is None:
            return False
        if isinstance(value, bool):
            return value
        if isinstance(value, dict):
            return bool(value)
        if isinstance(value, str):
            return value.strip().lower() in {"true", "1", "yes"}
        return bool(value)


class BinanceAdItem(BaseModel):
    model_config = ConfigDict(extra="allow")

    adv: BinanceAdv
    advertiser: BinanceAdvertiser = Field(default_factory=BinanceAdvertiser)
    privilegeType: int | None = None
    privilegeDesc: str | None = None

    @field_validator("privilegeType", mode="before")
    @classmethod
    def _validate_privilege_type(cls, value: Any) -> int | None:
        return _coerce_optional_int(value)


class BinanceSearchResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    code: str
    message: str | None = None
    total: int = 0
    success: bool = False
    data: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("data", mode="before")
    @classmethod
    def _coerce_data_list(cls, value: Any) -> list[dict[str, Any]]:
        return value if isinstance(value, list) else []


# ---------------------------------------------------------------------------
# Input validation models (CriptoYa)
# ---------------------------------------------------------------------------


class CriptoYaQuote(BaseModel):
    model_config = ConfigDict(extra="allow")

    ask: float | None = None
    totalAsk: float | None = None
    bid: float | None = None
    totalBid: float | None = None
    time: int | None = None

    @field_validator("ask", "totalAsk", "bid", "totalBid", mode="before")
    @classmethod
    def _validate_quote_floats(cls, value: Any) -> float | None:
        return _coerce_optional_float(value)

    @field_validator("time", mode="before")
    @classmethod
    def _validate_time(cls, value: Any) -> int | None:
        return _coerce_optional_int(value)


# ---------------------------------------------------------------------------
# Explicit PyArrow Parquet Schemas (Athena / AWS Glue Data Catalog compatible)
# Using timestamp[us, tz=UTC] avoids Athena nanosecond timestamp issues and
# prevents schema-inference drift when nullable columns are all-null in a batch.
# ---------------------------------------------------------------------------

P2P_ORDERBOOK_ARROW_SCHEMA = pa.schema(
    [
        pa.field("run_id", pa.string(), nullable=False),
        pa.field("ingestion_ts_utc", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("asset", pa.string(), nullable=False),
        pa.field("fiat", pa.string(), nullable=False),
        pa.field("publisher_filter", pa.string(), nullable=False),
        pa.field("request_side", pa.string(), nullable=False),
        pa.field("quote_side", pa.string(), nullable=False),
        pa.field("adv_trade_type", pa.string(), nullable=False),
        pa.field("rank", pa.int32(), nullable=False),
        pa.field("total_market_ads", pa.int32(), nullable=True),
        pa.field("adv_no", pa.string(), nullable=False),
        pa.field("price", pa.float64(), nullable=False),
        pa.field("is_promoted", pa.bool_(), nullable=False),
        pa.field("privilege_type", pa.int32(), nullable=True),
        pa.field("classify", pa.string(), nullable=True),
        pa.field("is_tradable", pa.bool_(), nullable=True),
        pa.field("surplus_amount", pa.float64(), nullable=True),
        pa.field("tradable_quantity", pa.float64(), nullable=True),
        pa.field("liquidity_ars", pa.float64(), nullable=True),
        pa.field("min_single_trans_amount_ars", pa.float64(), nullable=True),
        pa.field("max_single_trans_amount_ars", pa.float64(), nullable=True),
        pa.field("dynamic_max_single_trans_amount_ars", pa.float64(), nullable=True),
        pa.field("pay_time_limit_min", pa.int32(), nullable=True),
        pa.field("payment_methods", pa.list_(pa.string()), nullable=False),
        pa.field("payment_method_names", pa.list_(pa.string()), nullable=False),
        pa.field("payment_methods_csv", pa.string(), nullable=False),
        pa.field("payment_method_count", pa.int32(), nullable=False),
        pa.field("advertiser_user_no", pa.string(), nullable=True),
        pa.field("advertiser_nickname", pa.string(), nullable=True),
        pa.field("advertiser_user_type", pa.string(), nullable=True),
        pa.field("advertiser_month_orders", pa.int32(), nullable=True),
        pa.field("advertiser_month_finish_rate", pa.float64(), nullable=True),
        pa.field("advertiser_positive_rate", pa.float64(), nullable=True),
        pa.field("advertiser_pro_merchant", pa.bool_(), nullable=True),
        pa.field("snapshot_best_ask", pa.float64(), nullable=True),
        pa.field("snapshot_best_bid", pa.float64(), nullable=True),
        pa.field("snapshot_mid_price", pa.float64(), nullable=True),
        pa.field("snapshot_spread_abs_ars", pa.float64(), nullable=True),
        pa.field("snapshot_spread_pct", pa.float64(), nullable=True),
        pa.field("price_vs_mid_pct", pa.float64(), nullable=True),
    ]
)

EXCHANGE_QUOTES_ARROW_SCHEMA = pa.schema(
    [
        pa.field("run_id", pa.string(), nullable=False),
        pa.field("ingestion_ts_utc", pa.timestamp("us", tz="UTC"), nullable=False),
        pa.field("asset", pa.string(), nullable=False),
        pa.field("fiat", pa.string(), nullable=False),
        pa.field("query_volume_asset", pa.float64(), nullable=False),
        pa.field("exchange", pa.string(), nullable=False),
        pa.field("is_p2p_exchange", pa.bool_(), nullable=False),
        pa.field("quote_ts_utc", pa.timestamp("us", tz="UTC"), nullable=True),
        pa.field("quote_age_seconds", pa.float64(), nullable=True),
        pa.field("ask", pa.float64(), nullable=True),
        pa.field("total_ask", pa.float64(), nullable=True),
        pa.field("bid", pa.float64(), nullable=True),
        pa.field("total_bid", pa.float64(), nullable=True),
        pa.field("is_valid_two_sided", pa.bool_(), nullable=False),
        pa.field("is_valid_total_two_sided", pa.bool_(), nullable=False),
        pa.field("mid_price", pa.float64(), nullable=True),
        pa.field("spread_abs_ars", pa.float64(), nullable=True),
        pa.field("spread_pct", pa.float64(), nullable=True),
        pa.field("total_spread_abs_ars", pa.float64(), nullable=True),
        pa.field("total_spread_pct", pa.float64(), nullable=True),
        pa.field("ask_fee_pct", pa.float64(), nullable=True),
        pa.field("bid_fee_pct", pa.float64(), nullable=True),
        pa.field("binance_p2p_ref_ask", pa.float64(), nullable=True),
        pa.field("binance_p2p_ref_bid", pa.float64(), nullable=True),
        pa.field("arb_buy_p2p_sell_exchange_pct", pa.float64(), nullable=True),
        pa.field("arb_buy_exchange_sell_p2p_pct", pa.float64(), nullable=True),
    ]
)

"""Monte Carlo trade-scenario intelligence API (research-only).

POST routes require the analyst role when user authentication is enabled,
consistent with the existing quant research dispatch policy. No route places
orders, connects to brokers or fabricates observations.
"""
from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

from . import quant_research
from .quant_research import data as quant_data
from .quant_research import capacity_calibration, scenario_engine, scenario_validation
from .quant_research.foundation import QuantResearchError
router = APIRouter()

MAX_BODY_CHARS = 500_000


class ScenarioRequest(BaseModel):
    instrument: str = Field(min_length=1, max_length=32)
    direction: str = "long"
    entry_price: float = Field(default=100.0, gt=0, le=1e12)
    tp_pct: float = Field(default=2.0, gt=0, le=100)
    sl_pct: float = Field(default=1.0, gt=0, le=100)
    horizons: list[Annotated[int, Field(ge=1, le=5000)]] = Field(default_factory=lambda: [20], max_length=10)
    n_simulations: int = 1000
    model: str = "gbm"
    seed: int = Field(default=202712, ge=0, lt=2**32)
    cost_bps: float = Field(default=5.0, ge=0, le=500)
    volatility_multiplier: float = Field(default=1.0, ge=0.1, le=5.0)
    block_size: int = Field(default=5, ge=1, le=60)
    student_t_df: float = Field(default=4.0, gt=2, le=1000)
    regime_window: int = Field(default=20, ge=2, le=5000)
    garch_params: dict[str, float] | None = None
    returns: list[float] | None = Field(default=None, max_length=10_000)
    dataset: dict[str, Any] | None = None
    provenance: dict[str, Any] | None = None
    order_flow: dict[str, Any] | None = None
    ohlcv: dict[str, Any] | None = None
    historical_outcomes: dict[str, Any] | None = None
    out_of_sample_returns: list[float] | None = Field(default=None, max_length=10_000)
    sensitivity: bool = True
    audit: bool = True


def _check_size(request: BaseModel, label: str = "scenario") -> None:
    if len(request.model_dump_json()) > MAX_BODY_CHARS:
        raise HTTPException(status_code=413, detail=f"{label} payload too large")


def _resolve_inputs(request: ScenarioRequest) -> dict[str, Any]:
    returns = request.returns
    provenance = request.provenance
    ohlcv = request.ohlcv
    if request.dataset:
        try:
            query = quant_data.parse_dataset_query(
                request.dataset, default_symbol=request.instrument,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            dataset = quant_data.load_verified_history(**query)
        except QuantResearchError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        returns = dataset["returns"]
        p = dataset["provenance"]
        provenance = {
            "source": p.get("provider_source"),
            "status": p.get("status"),
            "event_timestamp": dataset["observation_period"]["end"],
            "retrieval_timestamp": dataset["retrieval_timestamp"],
            "currency": p.get("currency"),
            "units": p.get("units"),
            "classification": dataset["data_classification"],
        }
        ohlcv = {
            "high": [bar["high"] for bar in dataset["bars"]],
            "low": [bar["low"] for bar in dataset["bars"]],
            "close": dataset["closes"],
            "volume": [bar["volume"] for bar in dataset["bars"]],
        }
    if returns is None:
        raise HTTPException(
            status_code=400,
            detail="returns or a verified dataset is required; no synthetic observations are substituted",
        )
    return {"returns": returns, "provenance": provenance, "ohlcv": ohlcv}


def _run(request: ScenarioRequest) -> dict[str, Any]:
    _check_size(request)
    resolved = _resolve_inputs(request)
    holdout = request.out_of_sample_returns
    if request.dataset and holdout is None and resolved["returns"] and len(resolved["returns"]) >= 30:
        # Chronological 70/30 split; evaluate_scenario excludes the tail from
        # simulation inputs, preventing lookahead in parameter estimation.
        split = int(len(resolved["returns"]) * 0.7)
        holdout = [float(x) for x in resolved["returns"][split:]]
    try:
        return scenario_engine.evaluate_scenario(
            resolved["returns"],
            instrument=request.instrument,
            direction=request.direction,
            entry_price=request.entry_price,
            tp_pct=request.tp_pct,
            sl_pct=request.sl_pct,
            horizons=request.horizons,
            n_simulations=request.n_simulations,
            model=request.model,
            seed=request.seed,
            cost_bps=request.cost_bps,
            volatility_multiplier=request.volatility_multiplier,
            block_size=request.block_size,
            student_t_df=request.student_t_df,
            regime_window=request.regime_window,
            garch_params=request.garch_params,
            provenance=resolved["provenance"],
            order_flow=request.order_flow,
            ohlcv=resolved["ohlcv"],
            historical_outcomes=request.historical_outcomes,
            out_of_sample_returns=holdout,
            sensitivity=request.sensitivity,
            audit=request.audit,
        )
    except QuantResearchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class UniverseValidationRequest(BaseModel):
    instruments: list[dict[str, Any]] | None = Field(default=None, max_length=quant_data.MAX_UNIVERSE_INSTRUMENTS)
    market_groups: list[str] | None = Field(default=None, max_length=5)
    max_symbols: int = Field(default=8, ge=1, le=quant_data.MAX_UNIVERSE_INSTRUMENTS)
    limit: int = Field(default=500, ge=quant_data.MIN_UNIVERSE_OBSERVATIONS, le=quant_data.MAX_HISTORY_LIMIT)
    horizon: int = Field(default=20, ge=1, le=500)
    tp_pct: float = Field(default=2.0, gt=0, le=100)
    sl_pct: float = Field(default=1.0, gt=0, le=100)
    n_simulations: int = Field(default=1000)
    model: str = "gbm"
    seed: int = Field(default=202712, ge=0, lt=2**32)
    cost_bps: float = Field(default=5.0, ge=0, le=500)
    capacity_usd: float = Field(default=1_000_000.0, gt=0, le=1e12)
    windows: int = Field(default=3, ge=1, le=10)
    allow_provider_fetch: bool = False
    fdr_alpha: float = Field(default=0.05, ge=0.001, le=0.2)


class CapacityCalibrationRequest(BaseModel):
    instruments: list[dict[str, Any]] | None = Field(default=None, max_length=capacity_calibration.MAX_UNIVERSE_INSTRUMENTS)
    market_groups: list[str] | None = Field(default=None, max_length=5)
    max_symbols: int = Field(default=capacity_calibration.MAX_UNIVERSE_INSTRUMENTS, ge=1, le=capacity_calibration.MAX_UNIVERSE_INSTRUMENTS)
    limit: int = Field(default=300, ge=capacity_calibration.MIN_OBSERVATIONS, le=capacity_calibration.MAX_HISTORY_LIMIT)
    eta: float = Field(default=capacity_calibration.DEFAULT_ETA, gt=0, le=1e12)
    gamma: float = Field(default=capacity_calibration.DEFAULT_GAMMA, gt=0, le=1e12)
    risk_aversion: float = Field(default=capacity_calibration.DEFAULT_RISK_AVERSION, gt=0, le=1e12)
    n_boot: int = Field(default=500, ge=50, le=5000)
    seed: int = Field(default=202712, ge=0, lt=2**32)
    fdr_alpha: float = Field(default=0.05, ge=0.001, le=0.2)
    allow_provider_fetch: bool = False
    order_book_by_symbol: dict[str, list[dict[str, Any]]] | None = None
    signed_flow_by_symbol: dict[str, list[float]] | None = None
    impact_observations_by_symbol: dict[str, list[dict[str, Any]]] | None = None
    include_trade_level_kyle: bool = False
    trade_flow_limit: int = Field(default=1000, ge=100, le=capacity_calibration.MAX_TRADE_FLOW_LIMIT)
    trade_bucket_seconds: int | None = Field(default=None, ge=5, le=3600)
    trade_window_pages: int = Field(default=1, ge=1, le=capacity_calibration.MAX_TRADE_WINDOW_PAGES)

    @model_validator(mode="after")
    def _bound_series(self):
        for symbol, snapshots in (self.order_book_by_symbol or {}).items():
            if len(snapshots) > capacity_calibration.MAX_ORDER_BOOK_SNAPSHOTS:
                raise ValueError(f"order_book for {symbol} exceeds {capacity_calibration.MAX_ORDER_BOOK_SNAPSHOTS} snapshots")
            for snapshot in snapshots:
                if isinstance(snapshot, dict):
                    for side in ("bids", "asks"):
                        levels = snapshot.get(side)
                        if isinstance(levels, list) and len(levels) > capacity_calibration.MAX_ORDER_BOOK_LEVELS:
                            raise ValueError(f"order_book {side} for {symbol} exceeds {capacity_calibration.MAX_ORDER_BOOK_LEVELS} levels")
        for name, mapping in (("signed_flow_by_symbol", self.signed_flow_by_symbol),
                              ("impact_observations_by_symbol", self.impact_observations_by_symbol)):
            for symbol, series in (mapping or {}).items():
                if len(series) > capacity_calibration.MAX_SERIES_OBSERVATIONS:
                    raise ValueError(f"{name} series for {symbol} exceeds {capacity_calibration.MAX_SERIES_OBSERVATIONS} observations")
        return self


@router.get("/api/research/scenarios/status")
def scenario_status():
    return {
        "model_version": scenario_engine.MODEL_VERSION,
        "validation_version": scenario_validation.VALIDATION_VERSION,
        "capacity_calibration_version": capacity_calibration.CALIBRATION_VERSION,
        "allowed_models": list(scenario_engine.ALLOWED_MODELS),
        "allowed_scenario_counts": list(scenario_engine.ALLOWED_SCENARIO_COUNTS),
        "registered_worker_templates": len(__import__("app.workers", fromlist=["list_workers"]).list_workers()),
        "execution_mode": "shared_deterministic_research_service",
        "autonomous_agents_running": False,
        "boundary": "research_only_no_live_orders_no_guaranteed_returns",
    }


@router.post("/api/research/scenarios/simulate")
def simulate_scenario(request: ScenarioRequest):
    return _run(request)


@router.post("/api/research/scenarios/validate")
def validate_scenario_universe_route(request: UniverseValidationRequest):
    _check_size(request, "scenario validation")
    discovery = None
    specs = request.instruments
    if specs is None:
        try:
            specs, discovery = quant_data.discover_instrument_universe(
                request.market_groups, max_symbols=request.max_symbols, limit=request.limit,
            )
        except QuantResearchError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    specs = [{"limit": request.limit, "allow_provider_fetch": request.allow_provider_fetch, **spec} for spec in specs]
    try:
        return scenario_validation.validate_scenario_universe(
            specs,
            horizon=request.horizon, tp_pct=request.tp_pct, sl_pct=request.sl_pct,
            n_simulations=request.n_simulations, model=request.model, seed=request.seed,
            cost_bps=request.cost_bps, capacity_usd=request.capacity_usd,
            windows=request.windows, allow_provider_fetch=request.allow_provider_fetch,
            fdr_alpha=request.fdr_alpha, discovery=discovery,
        )
    except QuantResearchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/research/capacity/calibrate")
def capacity_calibrate_route(request: CapacityCalibrationRequest):
    _check_size(request, "capacity calibration")
    discovery = None
    specs = request.instruments
    if specs is None:
        try:
            specs, discovery = capacity_calibration.discover_capacity_universe(
                request.market_groups, max_symbols=request.max_symbols,
            )
        except QuantResearchError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
    specs = [{"limit": request.limit, "allow_provider_fetch": request.allow_provider_fetch, **spec} for spec in specs]
    try:
        return capacity_calibration.calibrate_capacity_universe(
            specs,
            order_book_by_symbol=request.order_book_by_symbol,
            signed_flow_by_symbol=request.signed_flow_by_symbol,
            impact_observations_by_symbol=request.impact_observations_by_symbol,
            eta=request.eta, gamma=request.gamma, risk_aversion=request.risk_aversion,
            n_boot=request.n_boot, seed=request.seed, fdr_alpha=request.fdr_alpha,
            allow_provider_fetch=request.allow_provider_fetch, discovery=discovery,
            include_trade_level_kyle=request.include_trade_level_kyle,
            trade_flow_limit=request.trade_flow_limit,
            trade_bucket_seconds=request.trade_bucket_seconds,
            trade_window_pages=request.trade_window_pages,
        )
    except QuantResearchError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/research/scenarios/agent/{worker_id}")
def simulate_for_agent(worker_id: str, request: ScenarioRequest):
    scenario = _run(request)
    try:
        return scenario_engine.build_agent_scenario_report(worker_id, scenario)
    except scenario_engine.ScenarioValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

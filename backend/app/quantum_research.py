"""Quantum-inspired quantitative research tools (classical simulations only).

Implements two research-only tools over REAL supplied market data:
1. QUBO portfolio optimization via exact small-scale QAOA statevector simulation
   (up to 10 assets) or deterministic simulated annealing (larger sets).
2. Quantum Amplitude Estimation (QAE)-style option pricing on a discretized
   log-normal terminal distribution, benchmarked against analytical Black-Scholes.

Strict boundaries:
- CLASSICAL SIMULATION OF QUANTUM ALGORITHMS: no quantum hardware is used.
- Research signals and portfolio weights ONLY.
- Absolutely no brokerage order placement, modification, cancellation, or
  simulated/paper fills presented as trades.
"""
from __future__ import annotations

import cmath
import math
import random
from datetime import datetime, timezone
from typing import Any

def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _bs_price(s0: float, k: float, t: float, r: float, sigma: float, opt: str) -> float:
    sqrt_t = math.sqrt(t)
    d1 = (math.log(s0 / k) + (r + 0.5 * sigma * sigma) * t) / (sigma * sqrt_t)
    d2 = d1 - sigma * sqrt_t
    if opt == "call":
        return s0 * _norm_cdf(d1) - k * math.exp(-r * t) * _norm_cdf(d2)
    return k * math.exp(-r * t) * _norm_cdf(-d2) - s0 * _norm_cdf(-d1)

METHODOLOGY_LABEL = "classical_simulation_of_quantum_algorithm"
EXECUTION_NOTICE = (
    "Research signals and portfolio weights only. Brokerage order placement, "
    "modification, cancellation, and trade execution are strictly out of scope."
)
MAX_QAOA_ASSETS = 10
MAX_TOTAL_ASSETS = 30
TRADING_DAYS_PER_YEAR = 252.0


def _compute_log_returns(closes: list[float]) -> list[float]:
    if not isinstance(closes, list) or len(closes) < 3:
        raise ValueError("Each asset requires at least 3 real closing prices.")
    cleaned: list[float] = []
    for price in closes:
        if isinstance(price, bool) or not isinstance(price, (int, float)) or not math.isfinite(float(price)) or float(price) <= 0:
            raise ValueError("All closing prices must be positive finite numbers.")
        cleaned.append(float(price))
    return [math.log(cleaned[i] / cleaned[i - 1]) for i in range(1, len(cleaned))]


def _align_return_matrix(assets: list[dict[str, Any]]) -> tuple[list[str], list[list[float]], list[dict[str, Any]]]:
    if not isinstance(assets, list) or not 2 <= len(assets) <= MAX_TOTAL_ASSETS:
        raise ValueError(f"assets must contain between 2 and {MAX_TOTAL_ASSETS} real market series.")
    symbols: list[str] = []
    seen: set[str] = set()
    return_series: list[list[float]] = []
    provenance: list[dict[str, Any]] = []

    for item in assets:
        if not isinstance(item, dict):
            raise ValueError("Each asset entry must be an object.")
        sym = str(item.get("symbol") or "").strip().upper()
        if not sym or len(sym) > 32:
            raise ValueError("Each asset must have a non-empty symbol.")
        if sym in seen:
            raise ValueError(f"Duplicate asset symbol: {sym}")
        seen.add(sym)
        rets = _compute_log_returns(item.get("closes"))
        symbols.append(sym)
        return_series.append(rets)
        provenance.append({
            "symbol": sym,
            "bars": len(item["closes"]),
            "source": str(item.get("source") or "operator_supplied_real_series").strip()[:120],
            "as_of": str(item.get("as_of") or "unspecified").strip()[:80],
        })

    min_len = min(len(r) for r in return_series)
    if min_len < 2:
        raise ValueError("Aligned return series must have at least 2 observations.")
    aligned = [r[-min_len:] for r in return_series]
    return symbols, aligned, provenance


def _mean_and_cov(aligned: list[list[float]]) -> tuple[list[float], list[list[float]]]:
    n = len(aligned)
    t = len(aligned[0])
    means_daily = [sum(series) / t for series in aligned]
    mu_annual = [m * TRADING_DAYS_PER_YEAR for m in means_daily]
    cov_annual: list[list[float]] = [[0.0] * n for _ in range(n)]
    denom = max(1, t - 1)
    for i in range(n):
        for j in range(i, n):
            s = sum((aligned[i][k] - means_daily[i]) * (aligned[j][k] - means_daily[j]) for k in range(t))
            val = (s / denom) * TRADING_DAYS_PER_YEAR
            cov_annual[i][j] = val
            cov_annual[j][i] = val
    return mu_annual, cov_annual


def _qubo_energy(
    bitstring: int,
    n: int,
    mu: list[float],
    cov: list[list[float]],
    risk_aversion: float,
    target_k: int,
    penalty: float,
) -> float:
    bits = [(bitstring >> i) & 1 for i in range(n)]
    ret_term = sum(mu[i] * bits[i] for i in range(n))
    risk_term = 0.0
    for i in range(n):
        if bits[i]:
            for j in range(n):
                if bits[j]:
                    risk_term += cov[i][j]
    card_diff = sum(bits) - target_k
    return -ret_term + risk_aversion * risk_term + penalty * (card_diff * card_diff)


def _solve_qaoa_statevector(
    n: int,
    mu: list[float],
    cov: list[list[float]],
    risk_aversion: float,
    target_k: int,
    penalty: float,
    p_layers: int = 1,
) -> dict[str, Any]:
    """Exact 2^n statevector simulation of QAOA cost + transverse-field mixer."""
    dim = 1 << n
    energies = [_qubo_energy(s, n, mu, cov, risk_aversion, target_k, penalty) for s in range(dim)]
    # Normalize energy scale so phase rotations stay well-conditioned
    e_span = max(energies) - min(energies)
    scale = (1.0 / e_span) if e_span > 1e-12 else 1.0

    def run_circuit(gamma: float, beta: float) -> list[complex]:
        amp = 1.0 / math.sqrt(dim)
        state = [complex(amp, 0.0)] * dim
        c_b = math.cos(beta)
        s_b = complex(0.0, -math.sin(beta))
        for _ in range(p_layers):
            # Cost unitary exp(-i * gamma * H_C)
            state = [state[s] * cmath.exp(complex(0.0, -gamma * energies[s] * scale)) for s in range(dim)]
            # Mixer unitary prod_q exp(-i * beta * X_q)
            for q in range(n):
                bit = 1 << q
                for base in range(0, dim, bit << 1):
                    for offset in range(bit):
                        i0 = base + offset
                        i1 = i0 | bit
                        a0, a1 = state[i0], state[i1]
                        state[i0] = c_b * a0 + s_b * a1
                        state[i1] = s_b * a0 + c_b * a1
        return state

    best_exp = float("inf")
    best_params = (0.0, 0.0)
    best_probs: list[float] = []
    # Deterministic coarse grid over (gamma, beta)
    gammas = [0.25 * math.pi * k for k in range(1, 7)]
    betas = [0.125 * math.pi * k for k in range(1, 6)]
    for g in gammas:
        for b in betas:
            st = run_circuit(g, b)
            probs = [abs(a) ** 2 for a in st]
            exp_e = sum(probs[s] * energies[s] for s in range(dim))
            if exp_e < best_exp:
                best_exp = exp_e
                best_params = (round(g, 4), round(b, 4))
                best_probs = probs

    # Pick highest-probability feasible bitstring (at least 1 asset selected)
    ranked = sorted(range(1, dim), key=lambda s: (-best_probs[s], energies[s]))
    best_state = ranked[0]
    top_candidates = [
        {
            "bitstring": format(s, f"0{n}b")[::-1],
            "probability": round(best_probs[s], 6),
            "qubo_energy": round(energies[s], 6),
        }
        for s in ranked[:5]
    ]
    return {
        "best_state": best_state,
        "best_energy": energies[best_state],
        "qaoa_expectation_energy": round(best_exp, 6),
        "optimal_gamma": best_params[0],
        "optimal_beta": best_params[1],
        "p_layers": p_layers,
        "statevector_dim": dim,
        "top_candidates": top_candidates,
    }


def _solve_simulated_annealing(
    n: int,
    mu: list[float],
    cov: list[list[float]],
    risk_aversion: float,
    target_k: int,
    penalty: float,
    seed: int = 42,
    steps: int = 1200,
) -> dict[str, Any]:
    """Deterministic classical simulated annealing QUBO solver."""
    rng = random.Random(seed)
    # Initialize with target_k distinct bits
    indices = list(range(n))
    rng.shuffle(indices)
    state = 0
    for idx in indices[: max(1, min(target_k, n))]:
        state |= 1 << idx
    energy = _qubo_energy(state, n, mu, cov, risk_aversion, target_k, penalty)
    best_state, best_energy = state, energy

    t_start, t_end = 2.0, 0.005
    for step in range(steps):
        temp = t_start * ((t_end / t_start) ** (step / max(1, steps - 1)))
        flip = rng.randrange(n)
        cand = state ^ (1 << flip)
        if cand == 0:
            continue
        cand_e = _qubo_energy(cand, n, mu, cov, risk_aversion, target_k, penalty)
        delta = cand_e - energy
        if delta < 0 or rng.random() < math.exp(-delta / max(temp, 1e-9)):
            state, energy = cand, cand_e
            if energy < best_energy:
                best_state, best_energy = state, energy

    return {
        "best_state": best_state,
        "best_energy": best_energy,
        "annealing_steps": steps,
        "seed": seed,
    }


def quantum_qubo_portfolio_optimize(
    assets: list[dict[str, Any]],
    *,
    risk_aversion: float = 0.5,
    max_selected: int | None = None,
    method: str = "qaoa_statevector",
    p_layers: int = 1,
    seed: int = 42,
) -> dict[str, Any]:
    """Run research-only QUBO portfolio optimization on REAL supplied market closes."""
    if isinstance(risk_aversion, bool) or not isinstance(risk_aversion, (int, float)) or not math.isfinite(float(risk_aversion)) or float(risk_aversion) < 0:
        raise ValueError("risk_aversion must be a non-negative finite number.")
    risk_aversion = float(risk_aversion)

    symbols, aligned, provenance = _align_return_matrix(assets)
    n = len(symbols)
    target_k = max_selected if max_selected is not None else max(1, min(n, (n + 1) // 2))
    if isinstance(target_k, bool) or not isinstance(target_k, int) or not 1 <= target_k <= n:
        raise ValueError(f"max_selected must be an integer between 1 and {n}.")

    chosen_method = (method or "qaoa_statevector").strip().lower()
    if chosen_method not in {"qaoa_statevector", "simulated_annealing"}:
        raise ValueError("method must be 'qaoa_statevector' or 'simulated_annealing'.")
    if chosen_method == "qaoa_statevector" and n > MAX_QAOA_ASSETS:
        raise ValueError(
            f"qaoa_statevector supports at most {MAX_QAOA_ASSETS} assets; "
            "use method='simulated_annealing' for larger universes."
        )
    if isinstance(p_layers, bool) or not isinstance(p_layers, int) or not 1 <= p_layers <= 3:
        raise ValueError("p_layers must be an integer between 1 and 3.")

    mu, cov = _mean_and_cov(aligned)
    # Penalty scale dominates return/risk terms to enforce cardinality softly
    penalty = max(1.0, max(abs(m) for m in mu) + risk_aversion * sum(abs(cov[i][i]) for i in range(n)))

    if chosen_method == "qaoa_statevector":
        solver_meta = _solve_qaoa_statevector(n, mu, cov, risk_aversion, target_k, penalty, p_layers=p_layers)
    else:
        solver_meta = _solve_simulated_annealing(n, mu, cov, risk_aversion, target_k, penalty, seed=seed)

    best_state = solver_meta["best_state"]
    selected_idx = [i for i in range(n) if (best_state >> i) & 1]
    if not selected_idx:
        selected_idx = [max(range(n), key=lambda i: mu[i])]

    # Inverse-volatility weighting over selected assets (research weights only)
    inv_vols = [1.0 / max(math.sqrt(max(cov[i][i], 1e-8)), 1e-4) for i in selected_idx]
    inv_sum = sum(inv_vols)
    weights = {sym: 0.0 for sym in symbols}
    for idx, iv in zip(selected_idx, inv_vols):
        weights[symbols[idx]] = round(iv / inv_sum, 6)

    # Exact portfolio return & vol under these research weights
    w_vec = [weights[sym] for sym in symbols]
    port_ret = sum(w_vec[i] * mu[i] for i in range(n))
    port_var = sum(w_vec[i] * w_vec[j] * cov[i][j] for i in range(n) for j in range(n))
    port_vol = math.sqrt(max(port_var, 0.0))
    sharpe_proxy = (port_ret / port_vol) if port_vol > 1e-9 else None

    return {
        "tool": "quantum_qubo_portfolio_optimize",
        "methodology_label": METHODOLOGY_LABEL,
        "quantum_hardware_used": False,
        "solver_method": chosen_method,
        "research_only": True,
        "broker_execution": False,
        "simulated_fills": False,
        "execution_notice": EXECUTION_NOTICE,
        "selected_symbols": [symbols[i] for i in selected_idx],
        "research_weights": weights,
        "portfolio_metrics": {
            "expected_annual_return": round(port_ret, 6),
            "annual_volatility": round(port_vol, 6),
            "sharpe_proxy_rf0": round(sharpe_proxy, 4) if sharpe_proxy is not None else None,
            "aligned_return_observations": len(aligned[0]),
            "target_cardinality": target_k,
            "risk_aversion": risk_aversion,
        },
        "solver_diagnostics": {k: v for k, v in solver_meta.items() if k != "best_state"},
        "data_provenance": provenance,
        "limitations": [
            "Classical simulation of a quantum-inspired QUBO/QAOA algorithm; not executed on quantum hardware.",
            "Historical log-return means and covariances are backward-looking and do not guarantee future returns.",
            "Outputs are research portfolio weights only; no brokerage order execution or paper fills occur.",
        ],
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }


def quantum_amplitude_estimation_option_price(
    *,
    spot: float,
    strike: float,
    rate: float,
    volatility: float,
    time_to_expiry: float,
    option_type: str = "call",
    num_qubits: int = 5,
    source: str = "operator_supplied_real_market_params",
    as_of: str | None = None,
) -> dict[str, Any]:
    """Classical simulation of Quantum Amplitude Estimation (QAE) option pricing.

    Discretizes the log-normal terminal price distribution onto 2^num_qubits
    states, encodes normalized expected payoff amplitude a = sin^2(theta), and
    simulates phase-estimation quantization over m_eval = num_qubits evaluation
    qubits, comparing against exact analytical Black-Scholes.
    """
    for name, val, must_pos in (
        ("spot", spot, True),
        ("strike", strike, True),
        ("rate", rate, False),
        ("volatility", volatility, True),
        ("time_to_expiry", time_to_expiry, True),
    ):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)):
            raise ValueError(f"{name} must be a finite number.")
        if must_pos and float(val) <= 0:
            raise ValueError(f"{name} must be positive.")

    opt = (option_type or "call").strip().lower()
    if opt not in {"call", "put"}:
        raise ValueError("option_type must be 'call' or 'put'.")
    if isinstance(num_qubits, bool) or not isinstance(num_qubits, int) or not 3 <= num_qubits <= 8:
        raise ValueError("num_qubits must be an integer between 3 and 8.")

    s0, k, r, sigma, t = float(spot), float(strike), float(rate), float(volatility), float(time_to_expiry)
    n_bins = 1 << num_qubits

    # Discretize standard normal z in [-4, +4] across 2^num_qubits grid points
    z_min, z_max = -4.0, 4.0
    dz = (z_max - z_min) / n_bins
    probs: list[float] = []
    payoffs: list[float] = []
    drift = (r - 0.5 * sigma * sigma) * t
    vol_sqrt_t = sigma * math.sqrt(t)

    for idx in range(n_bins):
        z = z_min + (idx + 0.5) * dz
        pdf = math.exp(-0.5 * z * z) / math.sqrt(2.0 * math.pi)
        probs.append(pdf * dz)
        st = s0 * math.exp(drift + vol_sqrt_t * z)
        payoff = max(st - k, 0.0) if opt == "call" else max(k - st, 0.0)
        payoffs.append(payoff)

    p_sum = sum(probs)
    probs = [p / p_sum for p in probs]
    max_payoff = max(payoffs) if payoffs else 0.0

    # Exact amplitude a = E[payoff / max_payoff] in [0, 1]
    if max_payoff > 0:
        exact_amp = sum(p * (pay / max_payoff) for p, pay in zip(probs, payoffs))
        exact_amp = max(0.0, min(1.0, exact_amp))
    else:
        exact_amp = 0.0

    theta = math.asin(math.sqrt(exact_amp))
    # Phase estimation with m_eval = num_qubits + 2 precision qubits (M = 2^m_eval oracle queries)
    m_eval = num_qubits + 2
    m_grid = 1 << m_eval
    # Quantized phase estimate closest to theta / pi
    y_est = round((theta / math.pi) * m_grid)
    theta_est = (math.pi * y_est) / m_grid
    amp_est = math.sin(theta_est) ** 2

    discount = math.exp(-r * t)
    qae_price = discount * max_payoff * amp_est
    bs_price = _bs_price(s0, k, t, r, sigma, opt)

    # Standard QAE error bound: O(pi / M) on theta
    amp_err_bound = (math.pi / m_grid) * math.sqrt(exact_amp * (1.0 - exact_amp)) + (math.pi / m_grid) ** 2
    price_err_bound = discount * max_payoff * amp_err_bound

    return {
        "tool": "quantum_amplitude_estimation_option_price",
        "methodology_label": METHODOLOGY_LABEL,
        "quantum_hardware_used": False,
        "research_only": True,
        "broker_execution": False,
        "simulated_fills": False,
        "execution_notice": EXECUTION_NOTICE,
        "option_type": opt,
        "inputs": {
            "spot": s0,
            "strike": k,
            "rate": r,
            "volatility": sigma,
            "time_to_expiry": t,
            "num_qubits": num_qubits,
        },
        "qae_price": round(qae_price, 6),
        "black_scholes_price": round(bs_price, 6),
        "abs_error_vs_bs": round(abs(qae_price - bs_price), 6),
        "qae_error_bound": round(price_err_bound, 6),
        "diagnostics": {
            "distribution_bins": n_bins,
            "evaluation_qubits": m_eval,
            "oracle_queries_M": m_grid,
            "amplitude_exact": round(exact_amp, 6),
            "amplitude_estimated": round(amp_est, 6),
            "theta_radians": round(theta, 6),
        },
        "data_provenance": {
            "source": str(source or "operator_supplied_real_market_params").strip()[:120],
            "as_of": str(as_of or "unspecified").strip()[:80],
        },
        "limitations": [
            "Classical simulation of Quantum Amplitude Estimation; not executed on quantum hardware.",
            "Log-normal discretization over [-4, +4] sigma assumes constant volatility and continuous markets.",
            "Research valuation only; no brokerage order execution or trading signal.",
        ],
        "computed_at": datetime.now(timezone.utc).isoformat(),
    }

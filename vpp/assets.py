"""Battery assets and a semi-empirical degradation model.

Cycle ageing follows a Woehler-style curve N(DoD) = N_ref * DoD^-k; the marginal cost of
throughput is replacement value / lifetime throughput. Calendar ageing grows with mean SoC.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Battery:
    name: str
    power_mw: float            # max charge/discharge power at the meter
    energy_mwh: float          # usable nameplate energy
    eta_c: float = 0.95        # charge efficiency  (round trip ~= eta_c * eta_d)
    eta_d: float = 0.95
    soc_min: float = 0.05      # fraction of energy
    soc_max: float = 0.95
    capex_gbp_per_mwh: float = 100_000.0   # cell replacement value (GBP per MWh of capacity)
    cycles_ref: float = 6000.0             # full cycles to EoL at 80% DoD
    dod_ref: float = 0.8
    woehler_k: float = 1.3
    max_cycles_per_day: float = 2.0
    region: str = "GB"
    lat: float = 52.5
    lon: float = -1.5

    @property
    def duration_h(self) -> float:
        return self.energy_mwh / self.power_mw

    def degradation_cost_gbp_per_mwh(self, dod: float = 0.8) -> float:
        """Marginal wear cost per MWh discharged at a typical depth of discharge."""
        cycles = self.cycles_ref * (dod / self.dod_ref) ** (-self.woehler_k)
        lifetime_throughput = cycles * dod * self.energy_mwh
        # Cells are replaced at end of life, so lifetime throughput amortises the full replacement value.
        return self.capex_gbp_per_mwh * self.energy_mwh / lifetime_throughput


@dataclass
class HealthState:
    soh: float = 1.0                      # state of health (capacity fraction)
    equivalent_full_cycles: float = 0.0
    history: list[float] = field(default_factory=list)

    def update(self, b: Battery, discharged_mwh: float, mean_soc: float, days: float) -> None:
        efc = discharged_mwh / b.energy_mwh
        self.equivalent_full_cycles += efc
        cycle_fade = 0.2 * efc / b.cycles_ref                     # 20% fade over rated life
        calendar_fade = days * (0.015 / 365) * (0.6 + 0.8 * mean_soc)  # ~1.5%/yr, worse at high SoC
        self.soh = max(0.0, self.soh - cycle_fade - calendar_fade)
        self.history.append(self.soh)


def default_fleet() -> list[Battery]:
    """12 GB sites, 2 h and 1 h systems of mixed size: 290 MW / 500 MWh in total."""
    specs = [
        ("Thurrock-A", 50, 100, 51.48, 0.33), ("Thurrock-B", 50, 100, 51.48, 0.34),
        ("Cottingham", 30, 60, 53.78, -0.41), ("Pillswood", 25, 50, 53.77, -0.39),
        ("Bolney", 20, 20, 50.98, -0.21), ("Lakeside", 20, 40, 53.68, -1.06),
        ("Capenhurst", 25, 25, 53.26, -2.94), ("Minety", 20, 20, 51.6, -2.0),
        ("Glassenbury", 20, 30, 51.1, 0.48), ("Kilmarnock", 10, 20, 55.61, -4.5),
        ("Penwortham", 10, 15, 53.74, -2.73), ("Swansea-N", 10, 20, 51.68, -3.95),
    ]
    return [Battery(f"bess-{n.lower()}", p, e, lat=la, lon=lo) for n, p, e, la, lo in specs]

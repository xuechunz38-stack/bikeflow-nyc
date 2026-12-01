# Model card: poisson_v1 (Chen Liu)

A short, standard summary of the demand model: what it is for, how it was
tested, and where it should not be trusted. Code: `bikeflow/model/`;
details in the README (*Model*).

## What it does

For every Citi Bike station in New York and every hour, two models predict the
**expected number of pickups** and the **expected number of drop-offs**. The
risk view `v_station_risk` combines them with the live station status to flag
stations likely to run out of bikes or docks by the end of the next full hour.

| | |
|---|---|
| Model | Two `sklearn` `PoissonRegressor(alpha=1e-4, max_iter=300)`, one per target |
| Version | `poisson_v1` (column `model_version` in `forecast_hour`) |
| Inputs | 37 features: hour of day, day of week, US holiday, temperature, precipitation, rain flag, and the station's usual level of pickups and drop-offs |
| Output | A mean count per station-hour (≥ 0, not a whole number) |

## Intended use

- **Yes:** a rough, citywide picture of where bikes or docks may run short in
  the next one to two hours, for a class project dashboard.
- **No:** decisions about real rebalancing trucks, staffing or pricing. The
  risk labels have not been checked against what really happened (see below).

## Data

| | |
|---|---|
| Training | July and August 2026, a random sample of 1,000,000 station-hours (seed 42) |
| Test | September 2026: 2,318 stations × 720 hours = 1,668,960 station-hours |
| Excluded | 42 stations that are new in September (no training history) |
| Weather | Observed hourly weather at one point in Manhattan (Open-Meteo) |

## Results (September, mean absolute error, trips per station-hour)

| Target | Poisson model | Baseline | Better |
|---|---|---|---|
| Pickups | 1.72 | 1.58 | Baseline |
| Drop-offs | 1.75 | 1.58 | Baseline |

The baseline is each station's July–August average for the same hour of day
and weekday or weekend. `make train` writes these numbers to
`artifacts/metrics.json`.

**Why the model loses.** The model gives all stations one shared
hour-of-day curve and only scales it up or down per station. Residential and
office stations have opposite curves (morning outflow vs morning inflow), so
one curve cannot fit both. The baseline keeps a separate curve for every
station. Training longer (2,000 instead of 300 iterations) changes the error by
less than 0.001, so this is a design limit, not under-training.

## Limitations

- One weather point for the whole city.
- Live predictions use weather **forecasts**; their error is not measured yet.
- Trained on summer months only; autumn and winter demand is lower and
  may follow a different pattern.
- Stations with no history are not predicted, so they always show `no_data`.
- The risk labels (≤ 2 bikes or ≤ 2 docks) have not been validated against
  the real status at the end of each window.

## Next steps

1. A model with a per-station (or per-cluster) hour-of-day curve, or the
   baseline as an input feature.
2. Compare each risk label with the snapshot at its `window_end` to measure
   how often it is right.
3. Log live prediction error over time.

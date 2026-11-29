# BikeFlow NYC

Predicts which Citi Bike stations in NYC may run out of bikes or docks by the
end of the next hour. See the project spec (v2) for the full requirements.

## Overview (B)

## Setup and running (B)

## Architecture (B)

## Data sources and cleaning (A)

### Sources

| Data | Source | Code | Output file |
|---|---|---|---|
| Trips, Jul–Sep 2026 | Citi Bike monthly zips, `https://s3.amazonaws.com/tripdata/` (NYC files only, not `JC-`) | A1 `bikeflow/ingest/trips.py` | `data/raw/trips/YYYYMM/*.csv` |
| Stations | GBFS `station_information.json` | A2 `bikeflow/ingest/stations.py` | F1 `data/processed/stations.parquet` |
| Weather history | Open-Meteo archive API, one point in Manhattan (40.7128, −74.0060), `timezone=America/New_York` | A6 `bikeflow/ingest/weather.py` | F3 `data/processed/weather/weather_history.parquet` |
| Weather forecast | Open-Meteo forecast API, next 48 hours, same point | A6 | F4 `data/processed/weather/weather_forecast.parquet` |

All times are New York local time without a time zone. Trip times are
already local, so they are not converted.

### Station codes

`station_code` (for example `5980.10`) is the only station key in the
project. It is the trip files' `start_station_id` / `end_station_id`, and
also the GBFS `short_name`, after `normalize_station_code` (A3):

- strip spaces, then match `^(\d+)\.(\d{1,2})(_.*)?$`;
- pad a one-digit decimal part with a 0 (`5980.1` → `5980.10`);
- drop a suffix that starts with `_` (`5303.06_` → `5303.06`, `5348.06_old` → `5348.06`);
- anything else (e.g. `SYS016`, `Shop Morgan`, `5980.123`, empty) becomes null.

F1 drops GBFS stations whose `short_name` cannot be normalized. One real
conflict came up: `5303.06` and `5303.06_` both normalize to `5303.06`. The
team agreed to keep the station whose `short_name` is exactly the code (no
suffix) and drop the other; if a code ever has no such unique station, A2
stops with an error instead of guessing. F1 has **2,409 stations**, all
codes unique.

### Cleaning trips (A3 `clean_trips`)

In this order:

1. read every CSV of the month with all columns as strings;
2. drop duplicate `ride_id`s;
3. parse `started_at` / `ended_at` and keep rides that start in the month;
4. keep valid rides only: 1 ≤ duration ≤ 1,440 minutes;
5. normalize the start and end station ids to `start_code` / `end_code`;
6. codes that are not in F1 become null. The ride is kept, because it still
   counts at its other end.

### Station-hour table (A4 `build_station_hour`, file F2)

- `pickups` = valid rides that start at the station in that hour (by
  `started_at`); `dropoffs` = valid rides that end there in that hour (by
  `ended_at`). Drop-offs that end in the next month are not counted.
- The grid is complete: every station with at least one counted pickup or
  drop-off in the month × every hour of the month, with 0 where nothing
  happened. `(station_code, hour_start)` is unique.

| Month | Stations | Rows (= stations × hours) | Pickups | Drop-offs |
|---|---|---|---|---|
| 2026-07 | 2,276 | 1,693,344 (× 744) | 4,944,030 | 4,932,465 |
| 2026-08 | 2,323 | 1,728,312 (× 744) | 5,215,361 | 5,204,483 |
| 2026-09 | 2,361 | 1,699,920 (× 720) | 4,961,142 | 4,950,429 |

### Quality checks (A5 `run_checks`, file F5)

Each month writes `data/processed/quality/quality_YYYYMM.json`. The check
fails (and the Airflow task turns red) if the raw row count is outside
2–8 million, a matched rate is below 90%, a missing rate is above 2%, F2 has
a duplicate key, or `sum(pickups)` does not equal the number of valid rides
with a start code. All three months pass:

| Month | Raw rows | Valid rides | Dropped by duration | Start missing | Start matched | End missing | End matched |
|---|---|---|---|---|---|---|---|
| 2026-07 | 4,993,137 | 4,991,171 | 1,097 | 0.07% | 99.12% | 0.30% | 99.12% |
| 2026-08 | 5,246,236 | 5,243,546 | 1,236 | 0.06% | 99.53% | 0.27% | 99.53% |
| 2026-09 | 4,982,855 | 4,981,268 | 1,038 | 0.07% | 99.67% | 0.29% | 99.67% |

- *Missing* = the ride has no station id, or it does not normalize (e.g.
  system ids like `SYS016`). *Matched* = of the codes that normalize, the
  share found in F1.
- Raw rows − valid rides is larger than "dropped by duration" because
  duplicate `ride_id`s, unparsable times and rides starting outside the
  month are also removed.
- The unmatched codes are most likely stations that were removed or
  renumbered before our GBFS snapshot (`5886.13` and `6779.07` are in the
  top 4 every month). This would also explain why the matched rate rises
  from July to September: F1 is today's station list, closest to September.

### Weather (A6, files F3 and F4)

F3 has 2,208 hourly rows (2026-07-01 00:00 to 2026-09-30 23:00), no
duplicate hours and no missing values; 516 of those hours have rain
(`precipitation_mm > 0`). F4 is overwritten on every run with exactly 48
rows starting at the current hour. Both files are checked for units, row
count and duplicate hours before they are written.

### Tests

`tests/test_clean.py`, `test_aggregate.py`, `test_quality.py`,
`test_weather.py` and the other A tests run only on `tests/fixtures/`, with
no network: `trips_sample.csv` (the first 2,000 September rides plus every
station-code case and two invalid durations), `stations_sample.json` and
`weather_sample.json`. `tests/test_integration.py` (A8) runs the whole chain
on those fixtures (clean → F2 → weather → B's loaders) and checks that every
table has exactly the rows of its file. It writes into a throwaway schema,
so it never touches real data.

## SQL analysis (A)

Five queries in `sql/analysis/` (A7), run on the loaded July–September 2026
data. Each file starts with the question it answers. Peak hours are
`hour_start` 7 and 8 (07:00–09:00) and 17 and 18 (17:00–19:00). Run one with:

```bash
docker compose exec -T postgres psql -U bikeflow -d bikeflow < sql/analysis/01_peak_top_stations.sql
```

**1. Busiest stations in the peaks** (`01_peak_top_stations.sql`,
`RANK()` window function). Average pickups per peak hour:

| Rank | Morning (07–09) | Avg | Evening (17–19) | Avg |
|---|---|---|---|---|
| 1 | E 33 St & 1 Ave | 33.88 | 9 Ave & W 33 St | 64.89 |
| 2 | Park Ave & E 42 St | 33.24 | W 21 St & 6 Ave | 61.09 |
| 3 | Pier 61 at Chelsea Piers | 29.75 | Pier 61 at Chelsea Piers | 57.24 |
| 4 | W 43 St & 10 Ave | 27.85 | Broadway & W 25 St | 55.67 |
| 5 | W 44 St & 11 Ave | 26.41 | Park Ave & E 42 St | 53.18 |
| 6 | W 31 St & 7 Ave | 25.36 | E 17 St & Broadway | 49.66 |
| 7 | Riverside Blvd & W 67 St | 24.85 | W 31 St & 7 Ave | 46.56 |
| 8 | 11 Ave & W 41 St | 24.74 | 10 Ave & W 14 St | 46.36 |
| 9 | FDR Drive & E 35 St | 24.08 | Broadway & E 21 St | 44.41 |
| 10 | W 21 St & 6 Ave | 24.07 | 7 Ave & Central Park S | 44.18 |

The evening peak is about twice as busy as the morning peak. Park Ave &
E 42 St (next to Grand Central), Pier 61 and W 31 St & 7 Ave (next to Penn
Station) are in both lists.

**2. Largest net outflow on weekday mornings** (`02_weekday_morning_net_outflow.sql`,
CTE). Average drop-offs − pickups per hour, Monday–Friday 07–09:

| Station | Net per hour |
|---|---|
| W 43 St & 10 Ave | −26.92 |
| Riverside Blvd & W 67 St | −26.05 |
| W 44 St & 11 Ave | −24.90 |
| FDR Drive & E 35 St | −23.05 |
| E 10 St & Ave A | −21.83 |
| E 6 St & Ave B | −19.27 |
| E 2 St & Ave B | −19.05 |
| W 59 St & 10 Ave | −19.02 |
| E 7 St & Ave B | −18.77 |
| E 11 St & Ave B | −17.73 |

These are mostly residential areas (Hell's Kitchen west of 10 Ave, the Upper West
Side riverside, the East Village) where people ride out to work. This is
net outflow, not "most likely to run out": whether a station empties also
depends on how many bikes it starts with.

**3. Rain vs dry hours** (`03_rain_vs_dry.sql`). System-wide pickups per
hour:

| Weather | Hours | Avg pickups per hour |
|---|---|---|
| Dry | 1,692 | 7,062.3 |
| Rain (`precipitation_mm > 0`) | 516 | 6,145.4 |

Rainy hours have about 13% fewer pickups. This is a plain comparison, not a
causal estimate: it does not control for hour of day or day of week.

**4. Day of week × hour** (`04_weekday_hour_profile.sql`, 168 rows). Summary
of the system-wide average pickups per hour:

| Day | Busiest hour | Pickups | 08:00 | Quietest hour |
|---|---|---|---|---|
| Mon | 17:00 | 15,754 | 9,816 | 03:00 |
| Tue | 17:00 | 16,769 | 13,785 | 03:00 |
| Wed | 17:00 | 17,978 | 14,267 | 03:00 |
| Thu | 17:00 | 15,387 | 13,490 | 03:00 |
| Fri | 17:00 | 16,269 | 10,390 | 03:00 |
| Sat | 15:00 | 12,240 | 4,504 | 05:00 |
| Sun | 14:00 | 11,228 | 2,954 | 05:00 |

Weekdays have two commute peaks (08:00 and 17:00); weekends have one broad
afternoon peak. Monday and Friday mornings are lower than Tuesday–Thursday,
which may reflect hybrid work; Labor Day (Mon 9/7) also lowers the Monday average.

**5. Stations the model predicts worst** (`05_september_mae_by_station.sql`).
Pickup MAE of `poisson_v1` in September (C2's evaluation predictions in
`forecast_hour`) joined with the actual counts:

| Station | Pickup MAE | Avg actual pickups per hour |
|---|---|---|
| 7 Ave & Central Park S | 12.48 | 13.31 |
| 9 Ave & W 33 St | 11.29 | 20.81 |
| Park Ave & E 42 St | 10.74 | 20.18 |
| Central Park S & 6 Ave | 10.66 | 18.47 |
| Pier 61 at Chelsea Piers | 10.34 | 23.43 |
| W 22 St & 10 Ave | 9.48 | 6.52 |
| Lafayette St & Astor Pl | 9.14 | 15.80 |
| 10 Ave & W 28 St | 8.97 | 16.31 |
| W 21 St & 6 Ave | 8.95 | 24.03 |
| W 31 St & 7 Ave | 8.66 | 21.27 |

Each station has all 720 September hours. The overall pickup MAE is about
1.7 trips per station-hour, so these stations are 5–7 times worse than
average. Most are the busiest stations from query 1; the error grows with
volume. Two stand out: the Central Park South stations (12.5 and 10.7) are
probably leisure stations whose demand follows weather and weekends more
than the hour of day, and W 22 St & 10 Ave has an MAE above its own average
demand (9.5 vs 6.5), so its September demand may have changed from
July–August. These are the stations where the shared hour-of-day curve of
the Poisson model fits worst (see the Model section).

## Model (C)

### What the model predicts

For every station and every hour, two numbers: how many bikes will be
**picked up** and how many will be **dropped off**. The risk view (below)
combines these with the live station status to flag stations that are likely
to run out of bikes or docks.

### Features (C1, `bikeflow/model/features.py`)

`build_features()` turns each (station, hour) row into 37 numeric features,
in a fixed order (`FEATURE_COLUMNS`):

| Features | Count | Meaning |
|---|---|---|
| `hour_0` … `hour_23` | 24 | Hour of day, one-hot |
| `dow_0` … `dow_6` | 7 | Day of week, one-hot (Monday = 0) |
| `is_holiday` | 1 | US federal holiday (`holidays.US()`); 7/3, 7/4 and 9/7 in our data |
| `temperature_c`, `precipitation_mm` | 2 | Hourly weather at one Manhattan point |
| `is_rain` | 1 | `precipitation_mm > 0` |
| `log_mean_pickups`, `log_mean_dropoffs` | 2 | `ln(station's training mean + 0.1)`: how busy the station usually is |

Stations without a training mean (new stations) are dropped instead of
predicted. Rows without weather are dropped, so the output never has nulls.

### Training and evaluation (C2, `bikeflow/model/train.py`, run with `make train`)

1. Read `fact_station_hour` joined with historical `weather_hour`
   (`is_forecast = false`) for July to September 2026. The read uses
   `COPY ... TO STDOUT` to move about 5 million rows quickly.
2. Time split: **train = July and August**, **test = September**.
3. Per-station training means are saved to `artifacts/station_means.parquet`.
4. Evaluation rows = September rows of stations that appear in training.
   42 stations that are new in September are excluded.
5. Two `PoissonRegressor(alpha=1e-4, max_iter=300)` models (pickups and
   dropoffs) are fit on a random 1,000,000-row sample of the training set
   (seed 42).
6. Baseline: the training mean for the same (station, hour of day,
   weekday or weekend).
7. Outputs: `poisson_pickups.joblib`, `poisson_dropoffs.joblib`,
   `metrics.json`, and the September predictions written to `forecast_hour`
   (`model_version = poisson_v1`), which A's SQL query 5 uses.

**Results (September, mean absolute error, trips per station-hour):**

| Target | Poisson model | Baseline |
|---|---|---|
| Pickups | 1.724 | **1.582** |
| Dropoffs | 1.748 | **1.581** |

Training rows: 1,000,000 · Evaluation rows: 1,669,680 · Stations evaluated: 2,319 · New stations excluded: 42

**The Poisson model is worse than the baseline, and we report it as is.**
The reason is the model's structure. In a Poisson regression the hour-of-day
effect is a single curve shared by all stations. Each station only gets one
"how busy" multiplier (`log_mean_*`). Real stations have very different
daily shapes: near homes, people take bikes out in the morning; near offices,
they bring them in. The baseline keeps a separate average for every station,
hour and weekday/weekend group, so each station effectively has its own
curve. The dashboard's station detail chart shows such a profile (see below).

We also ruled out non-convergence. scikit-learn warns that L-BFGS stops at
300 iterations. With `max_iter=2000` the fit converges after 602 iterations,
but pickups MAE only moves from 1.7236 to 1.7242, so the warning is not what
makes the model worse.

**Evaluation weather vs live weather:** the September evaluation uses
*observed historical* weather. Live predictions (C3) use the *forecast*
weather, which has its own errors, so live accuracy should be expected to be
somewhat lower than the numbers above.

### Live predictions (C3, `bikeflow/model/predict.py`)

`predict_next_hours(n_hours=24)` predicts every station that has a training
mean, for each hour from the **current hour** (now rounded down) onward. The
current hour is needed because the risk view uses it as H0. Weather comes from
`weather_hour` rows with `is_forecast = true`; hours without forecast weather
are skipped. Results are upserted into `forecast_hour`, so re-runs never
create duplicates. In Airflow, B's `forecast_hourly` DAG runs every hour at
minute 5: `fetch_weather_forecast` → `load_weather` → `predict_next_hours`, so
predictions always use the latest 48-hour forecast. A manual run is
`python -m bikeflow.model.predict`. Run `make train` once before turning
`forecast_hourly` on: predictions need the model files in `artifacts/`.

In a test run on 2026-11-22 at 19:30 it wrote 48,993 rows: 2,333 stations ×
21 hours (the forecast file reached 11/23 15:00). All predictions are ≥ 0,
because a Poisson model predicts a mean.

### Risk view (C4, `sql/views.sql`)

`v_station_risk` has one row per station and is the only thing the dashboard
reads for the map. For each station it:

1. takes the newest `station_status` row (largest `fetched_at`), and only
   **then** checks that it is valid: fetched within 30 minutes, reported
   within 60 minutes, and both renting and returning. If the newest row is
   stale, the station becomes `no_data`; it does not fall back to an older row;
2. sets the forecast window from the snapshot time to the end of the next
   full hour: H0 = snapshot hour, H1 = H0 + 1 h, `window_end` = H1 + 1 h,
   and `r` = share of H0 still left (a 14:20 snapshot gives r = 2/3);
3. computes `exp_pickups = r × pred(H0) + pred(H1)` (same for dropoffs),
   `projected_bikes = bikes_now − exp_pickups + exp_dropoffs` and
   `projected_docks = docks_now + exp_pickups − exp_dropoffs`;
4. labels the station: `no_data` (no valid snapshot or a missing H0/H1
   forecast) → `empty_risk` (projected bikes ≤ 2) → `full_risk` (projected
   docks ≤ 2) → `ok`.

`tests/test_risk_view.py` checks all of this against Postgres: the seven
required station cases, r = 2/3 for a snapshot at minute 20, and `window_end`
for snapshots at :55 and :05. Test times are built relative to the database's
`LOCALTIMESTAMP`, because the view's notion of "now" cannot be frozen.

## Dashboard (C)

`dashboard/app.py` is a Streamlit app at **http://localhost:8501** (the
`dashboard` service in `compose.yaml`). From top to bottom it has six parts:

1. **Title**: BikeFlow NYC.
2. **Four metrics**: stations likely out of bikes, likely out of docks, normal,
   and *data updated at*, the newest snapshot time of any station. Hover the
   `?` for the full date.
3. **Map** (pydeck `ScatterplotLayer`, 40 m dots): red = likely out of bikes,
   blue = likely out of docks, grey = normal. `no_data` stations are not
   drawn. Hovering a dot shows that station's own snapshot time, window end,
   bikes and docks now, and projected bikes and docks. Stations report at
   different times, so each forecast window is shown per station rather than
   for the whole map.
4. **Stations at risk**: every red or blue station with the same columns as
   the hover box, sorted by projected bikes (emptiest first).
5. **Station detail**: pick a station to see its average pickups and dropoffs
   for each hour of day, July to September (24 points from `fact_station_hour`).
   The chart has fixed axes, so scrolling the page cannot zoom it.
6. **Model performance**: model vs baseline MAE read from
   `artifacts/metrics.json`.

All database reads are cached with `st.cache_data(ttl=60)`, so the page
re-queries at most once a minute however many people have it open.

![Dashboard: metrics, risk map and stations at risk](docs/images/dashboard_map_table.png)

![Dashboard: station detail and model performance](docs/images/dashboard_detail_metrics.png)

In the station detail above (1 Ave & E 110 St), pickups exceed dropoffs from
6 to 9 a.m. and dropoffs exceed pickups from 4 to 7 p.m. This per-station
pattern is what the baseline captures and the shared-curve Poisson model
does not.

## Undercurrents (all)

### Data governance (A)

- **One definition per term.** `station_code`, `hour_start`, valid ride,
  pickups and drop-offs each have one definition in the spec (section 2),
  and the code follows it. `normalize_station_code` is written once (A3) and
  imported everywhere else, including F1, so trip ids and GBFS ids cannot
  drift apart.
- **Fixed file contracts.** F1–F5 have fixed paths, columns and types (spec
  section 4). Producers build them with explicit schemas and tests check
  the schema, so a changed column type fails a test instead of reaching the
  database.
- **Quality gate with a record.** Every month's run writes
  `quality_YYYYMM.json` (row counts, missing and matched rates, top
  unmatched codes, reconciliation sums) and stops the pipeline if a
  threshold fails. The files stay in `data/processed/quality/`, so each
  month's numbers can be compared later.
- **Decisions are written down, not guessed.** When real data broke a rule
  (two GBFS stations normalizing to `5303.06`), A2 stopped with an error,
  the team chose a rule, and it was added to the spec. The code raises an
  error for any future conflict it cannot resolve the same way.
- **Raw data is never edited or committed.** Raw CSVs are only read;
  cleaning happens in code, so every output can be rebuilt from the source.
  `data/`, `artifacts/` and `.env` are in `.gitignore`.

### Efficiency (A)

- **Lazy, columnar processing.** `clean_trips` scans the month's CSVs with
  polars' lazy API, so filters and the `ride_id` dedup run in one optimized
  query over about 5 million rows instead of in Python loops.
- **Vectorized normalization.** Station codes are normalized with one polars
  regex expression over the whole column. The plain Python
  `normalize_station_code` is only used for single values (F1, tests), and a
  test checks that both give the same result.
- **Measured memory.** The heaviest step (A5 on a full month) peaks at about
  1.2 GB, which fits in the 4 GB Docker VM next to Postgres and Airflow.
- **Skip work that is already done.** A1 skips the download when the month's
  CSVs are already there, and extracts into a temp folder that only replaces
  the real one when it is complete, so a failed download never leaves half a
  month behind.
- **Small, compressed outputs.** F1–F4 are Parquet. The whole July–September
  F2 (about 5.1 million rows) plus F1, F3 and F4 is a few MB, and B's loaders
  move it into Postgres with `COPY` instead of row-by-row inserts.

### Observability (C)

- **Model quality is recorded, not just printed.** Every `make train` writes
  `artifacts/metrics.json` (model and baseline MAE, row and station counts,
  excluded new stations), and the dashboard shows it. A retrain that makes
  things worse is visible right away.
- **Data freshness is on the page.** The *data updated at* metric shows the
  newest snapshot time. The view only uses snapshots fetched in the last
  30 minutes. If GBFS collection stops, the counts move into `no_data`, red
  and blue dots disappear, and the update time stops moving, instead of the
  page showing old data as current.
- **Every prediction row is traceable.** `forecast_hour` stores
  `model_version` and `created_at`, so each prediction can be tied to the
  model that made it and the run time. `predict_next_hours()` returns the
  number of rows written, which shows up in the Airflow task log.
- **The risk view explains itself.** Besides `risk_level` it exposes the
  inputs (`snapshot_at`, `bikes_now`, `exp_pickups`, …), so any red or blue
  dot can be checked by hand from the hover box or the table.
- **Tests pin the expected behavior.** `test_risk_view.py`, `test_features.py`
  and `test_predict.py` run in CI on every pull request.

### Scalability (C)

- **Bulk I/O instead of row-by-row.** Training reads about 5 million rows with
  `COPY ... TO STDOUT` into polars, and predictions are written with `COPY`
  into a temp table plus one `INSERT ... ON CONFLICT` (200,000-row batches).
  The full train-evaluate-write run (1.67 million prediction rows) takes about
  70 seconds on a laptop.
- **Bounded training cost.** Models are fit on a fixed 1,000,000-row sample,
  so training time does not grow with more history.
- **Vectorized features.** `build_features()` is pure polars expressions
  (5.09 million rows in about 4 seconds); there are no Python loops over rows.
- **Risk is computed in SQL, close to the data.** The view joins on primary
  keys and only touches the newest snapshot per station, so the dashboard
  loads one small table (one row per station, about 2,400) instead of raw
  history.
- **Caching at the edge.** `st.cache_data(ttl=60)` keeps database load flat as
  dashboard viewers increase.
- **What we would change at a larger scale:** partition `forecast_hour` by
  time and drop old live forecasts; make `v_station_risk` a materialized view
  refreshed after each prediction run; train per-station or clustered models
  in parallel; move history to columnar storage. These are left out on
  purpose to keep the course scope (spec section 1).

## Limitations (all)

Model, risk view and dashboard (C):

- **The Poisson model is less accurate than the simple baseline**
  (MAE 1.72 vs 1.58 for pickups). See *Model* for why. Adding station × hour
  interaction features or per-station models would be the next step.
- **Risk is estimated only at the end of the window.** A station that briefly
  empties in the middle of the window and refills before `window_end` is not
  flagged.
- **First-start gap.** If a station's newest snapshot is in the previous hour
  (for example 14:55 seen at 15:05), it needs the 14:00 forecast. The first
  prediction run only starts at 15:00, so that station shows `no_data` until
  `forecast_hourly` has run once.
- **Projected bikes can be negative.** The formula does not clip at 0. A
  negative value means expected demand exceeds the bikes on hand, and the
  station is flagged as likely empty.
- **Live predictions depend on the weather forecast.** They only cover hours
  in the latest 48-hour forecast (F4). `forecast_hourly` refreshes it every
  hour, but if that DAG stops, predictions run out after at most 48 hours and
  stations turn `no_data`. Weather is a single Manhattan point for the whole
  city.
- **New stations are not predicted** until they have training history.
- **Evaluation uses historical weather, live use uses forecasts**, so the
  September MAE is an optimistic estimate of live accuracy.
- **Few holidays in the data.** July to September only has 7/3, 7/4 and 9/7,
  so the holiday effect is learned from very few days.

## Team roles and AI use (all)

**C (modeling, risk view, dashboard):** C1-C5 and the Model and Dashboard sections.

C's code (features, training, predictions, risk view, dashboard and their
tests) and this text were written with help from Claude, an AI assistant.
C reviewed all of it, ran it against the real data, and can explain each part.
Each of C's pull requests says this in its description.


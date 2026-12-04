# BikeFlow NYC

**Video presentation:** https://youtu.be/f-Gz0isY9E0

Predicts which Citi Bike stations in NYC may run out of bikes or docks by the
end of the next hour.

**Team:** Xuechun Zhao (A), Chien Zhang (B), Chen Liu (C). Each section
below names its author; task numbers such as A1, B4 and C2 are the same ones
used in code docstrings and pull request titles.

This README is the technical guide: how to run the project and how each part
works. What we found, the model results, design choices and limitations are in
the [project report](docs/report.pdf).

## Overview (Chien Zhang)

Citi Bike riders often reach a station with no bikes, or with no free dock to
return one. BikeFlow NYC combines three months of trip history (about 15.2
million rides), live station status and weather to predict, every hour, which
of about 2,400 stations will be empty or full by the end of the next hour, and
shows them on a map. It runs as one pipeline: Polars for cleaning,
PostgreSQL for storage, Airflow for scheduling, a Poisson model, a Streamlit
dashboard, all started by Docker Compose and tested in GitHub Actions.

Repository layout:

```
bikeflow/          Python package: ingest/, transform/, quality/, load/, model/, db.py
dags/              Airflow DAGs (they only call functions from bikeflow/)
dashboard/app.py   Streamlit app
sql/               schema.sql, views.sql, analysis/ (6 queries)
scripts/           backfill_status.py, init_db.py, plot_analysis.py
tests/             pytest, with small real-data fixtures
docker/            airflow.Dockerfile, app.Dockerfile
docs/              architecture.md (diagrams + ERD), report.pdf, images/
```

## Setup and running (Chien Zhang)

**Requirements:** Docker Desktop (give it at least 4 GB of memory), git, and
about 5 GB of free disk for three months of trip data. Python is only needed
to run the tests outside Docker.

```bash
git clone https://github.com/xuechunz38-stack/bikeflow-nyc.git
cd bikeflow-nyc
```

Then follow these steps **in this order** (each step needs the one before):

1. **Start the services.**
   ```bash
   cp .env.example .env
   make up
   ```
   This builds two images and starts `postgres` (port 5432), `airflow`
   (http://localhost:8080) and `dashboard` (http://localhost:8501). The
   tables and the risk view are created automatically on the first start.
   The Airflow user is `admin`; print the password with
   `docker compose exec airflow cat /opt/airflow/standalone_admin_password.txt`.

2. **Load the history in Airflow** (http://localhost:8080). Run
   `weather_history` once, then run `trips_monthly` three times with
   `month` = `2026-07`, `2026-08` and `2026-09` (*Trigger DAG w/ config*).
   Each month downloads about 1 GB of trips, so allow a few minutes per month.

3. **Load the live-status history** collected since 2026-11-22:
   ```bash
   make backfill
   ```

4. **Train the models** (about a minute):
   ```bash
   make train
   ```

5. **Turn on the live DAGs.** In Airflow, switch on `gbfs_status` and
   `forecast_hourly`, and trigger each once by hand.

6. **Open the dashboard** at http://localhost:8501.

| Command | What it does |
|---|---|
| `make up` / `make down` | start / stop all services (data is kept) |
| `make logs` | follow the logs of all services |
| `make test` | run the tests on your machine against the compose Postgres |
| `make lint` | `ruff check .` |
| `make train` | train the models and write `artifacts/` |
| `make backfill` | load the GBFS status history from the collector repo |
| `docker compose down -v` | **delete the database volume**; needed after changing `sql/schema.sql` or `sql/views.sql`, because they only run on an empty volume |

To run the tests on your machine: `python3.12 -m venv .venv && source
.venv/bin/activate && pip install -r requirements.txt`, then `make up` (for
Postgres) and `make test`.

**Troubleshooting.** *"port is already allocated"*: another container or
program is using 5432, 8080 or 8501; `docker ps` shows which one, stop it.
*A DAG is red*: open the failed task's log in Airflow. `trips_monthly` stops
on purpose at `run_checks` when a month fails a quality check; the numbers are
in `data/processed/quality/quality_YYYYMM.json`.

## Architecture (Chien Zhang)

```mermaid
flowchart LR
    S["4 sources<br/>trips · stations · live status · weather"] --> A["A · ingest & transform<br/>Polars → Parquet F1–F5"]
    A --> L["B · loaders<br/>COPY + upsert"]
    S --> G["B · live status<br/>every 15 min"]
    L --> PG[("PostgreSQL<br/>5 tables")]
    G --> PG
    PG --> T["C · train<br/>Poisson ×2"]
    T --> P["C · predict<br/>hourly"]
    P --> PG
    PG --> V["v_station_risk<br/>SQL view"] --> D["Streamlit<br/>dashboard"]
```

The work is split into three stages that only talk through **fixed
contracts**: A writes Parquet files with fixed paths and schemas (F1–F5), B
loads them into five PostgreSQL tables, and C reads the tables, writes
forecasts back, and serves the dashboard from one SQL view. Airflow runs every
step except training; Docker Compose starts Postgres, Airflow and Streamlit
with one `make up`.

**Full diagrams are in [`docs/architecture.md`](docs/architecture.md):** the
complete data flow, the four Airflow DAGs and their task order, the file
contracts, the **ERD** of the five tables with design notes, the Docker
deployment and the CI pipeline.

| DAG | Schedule | Tasks |
|---|---|---|
| `trips_monthly` | manual, per month | download → stations → load stations → station-hour → quality checks → load |
| `weather_history` | manual | fetch history → load |
| `gbfs_status` | every 15 min | fetch live status → load |
| `forecast_hourly` | hourly at :05 | fetch forecast → load → predict the next 24 h |

## Data sources and cleaning (Xuechun Zhao)

Every column of every table is described in the [data dictionary](docs/data_dictionary.md).

All numbers in this README and in the report come from one clean run on
2026-11-29. The station list (F1) is downloaded live from GBFS, so a later run
can differ slightly when stations are added or removed.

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
| 2026-07 | 2,275 | 1,692,600 (× 744) | 4,941,731 | 4,930,152 |
| 2026-08 | 2,322 | 1,727,568 (× 744) | 5,213,176 | 5,202,297 |
| 2026-09 | 2,360 | 1,699,200 (× 720) | 4,959,009 | 4,948,284 |

### Quality checks (A5 `run_checks`, file F5)

Each month writes `data/processed/quality/quality_YYYYMM.json`. The check
fails (and the Airflow task turns red) if the raw row count is outside
2–8 million, a matched rate is below 90%, a missing rate is above 2%, F2 has
a duplicate key, or `sum(pickups)` does not equal the number of valid rides
with a start code. All three months pass:

| Month | Raw rows | Valid rides | Dropped by duration | Start missing | Start matched | End missing | End matched |
|---|---|---|---|---|---|---|---|
| 2026-07 | 4,993,137 | 4,991,171 | 1,097 | 0.07% | 99.08% | 0.30% | 99.07% |
| 2026-08 | 5,246,236 | 5,243,546 | 1,236 | 0.06% | 99.49% | 0.27% | 99.48% |
| 2026-09 | 4,982,855 | 4,981,268 | 1,038 | 0.07% | 99.62% | 0.29% | 99.63% |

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

## SQL analysis (Xuechun Zhao)

Six queries in `sql/analysis/` answer questions about the July–September
2026 data. Each file starts with the question it answers and its definitions.
Peak hours are `hour_start` 7 and 8 (07:00–09:00) and 17 and 18 (17:00–19:00).
**The results, with charts, are in the [project report](docs/report.pdf) (section 4).**

| File | Question | SQL used |
|---|---|---|
| `01_peak_top_stations.sql` | Which 10 stations are busiest in the morning and evening peaks? | CTE, `RANK()` window function |
| `02_weekday_morning_net_outflow.sql` | Which stations lose the most bikes on weekday mornings? | CTE, `AVG` |
| `03_rain_vs_dry.sql` | Are there fewer pickups when it rains? | CTE, join with `weather_hour` |
| `04_weekday_hour_profile.sql` | How does demand change by day of week and hour? (168 rows) | CTE, `EXTRACT(ISODOW …)` |
| `05_september_mae_by_station.sql` | At which stations is the model most wrong in September? | CTE, join with `forecast_hour` |
| `06_station_peak_net_flow.sql` | Where do bikes flow in the weekday commute? (one row per station, with location) | CTE, `FILTER` aggregates |

Run one query:

```bash
docker compose exec -T postgres psql -U bikeflow -d bikeflow < sql/analysis/01_peak_top_stations.sql
```

Export all results to CSV and redraw the report's charts:

```bash
mkdir -p data/analysis
for f in sql/analysis/*.sql; do
  docker compose exec -T postgres psql -U bikeflow -d bikeflow --csv < "$f" > "data/analysis/$(basename "$f" .sql).csv"
done
pip install matplotlib        # only needed for the charts
python scripts/plot_analysis.py   # writes docs/images/analysis_*.png
```

Query 5 needs `make train` first, because it reads the September predictions.

## Model (Chen Liu)

A one-page summary of the model is in the [model card](docs/model_card.md).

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

The September results (model vs baseline) and why the model loses to the
baseline are discussed in the [project report](docs/report.pdf) (section 4.2). `make train` also writes
them to `artifacts/metrics.json`, which the dashboard shows.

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

## Dashboard (Chen Liu)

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

![Dashboard: station detail and model performance](docs/images/dashboard_detail_metrics.png)

In the station detail above (1 Ave & E 110 St), pickups exceed dropoffs from
6 to 9 a.m. and dropoffs exceed pickups from 4 to 7 p.m. This per-station
pattern is what the baseline captures and the shared-curve Poisson model
does not.

## Undercurrents of data engineering (all three)

### Data governance (Xuechun Zhao)

- **One definition per term.** `station_code`, `hour_start`, valid ride,
  pickups and drop-offs each have one written definition, agreed by the team
  before coding, and the code follows it. `normalize_station_code` is written once (A3) and
  imported everywhere else, including F1, so trip ids and GBFS ids cannot
  drift apart.
- **Fixed file contracts.** F1–F5 have fixed paths, columns and types. Producers build them with explicit schemas and tests check
  the schema, so a changed column type fails a test instead of reaching the
  database.
- **Quality gate with a record.** Every month's run writes
  `quality_YYYYMM.json` (row counts, missing and matched rates, top
  unmatched codes, reconciliation sums) and stops the pipeline if a
  threshold fails. The files stay in `data/processed/quality/`, so each
  month's numbers can be compared later.
- **Decisions are written down, not guessed.** When real data broke a rule
  (two GBFS stations normalizing to `5303.06`), A2 stopped with an error,
  the team chose a rule, and it was written down. The code raises an
  error for any future conflict it cannot resolve the same way.
- **Raw data is never edited or committed.** Raw CSVs are only read;
  cleaning happens in code, so every output can be rebuilt from the source.
  `data/`, `artifacts/` and `.env` are in `.gitignore`.

### Efficiency (Xuechun Zhao)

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

### Observability (Chen Liu)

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

### Scalability (Chen Liu)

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
  in parallel; move history to columnar storage.. These are left out on
  purpose to keep the course scope.

### Reliability (Chien Zhang)

- **Every load can be re-run safely.** All loaders `COPY` into a temp table
  and then `INSERT … ON CONFLICT DO UPDATE` on the primary key, inside one
  transaction. Running a DAG twice never duplicates rows, and a load that
  fails halfway rolls back completely. Each loader has a test that loads the
  same file twice and checks that the row count does not change.
- **Bad trip months never reach the fact table.** In `trips_monthly`,
  `run_checks` sits between building the station-hour table and loading it;
  if a quality threshold fails, the task turns red and that month is not
  written to `fact_station_hour` (`dim_station` is loaded earlier and is not
  gated).
- **Retries and no overlapping runs.** `gbfs_status` and `forecast_hourly`
  retry once after a failed API call; `max_active_runs=1` stops two runs of a
  DAG from writing at the same time, and `catchup=False` stops Airflow from
  replaying every missed run after downtime.
- **Two independent paths for live data.** The `gbfs_status` DAG collects
  while the stack is running. A separate collector
  ([Zzqc-chien/bikeflow-gbfs-collector](https://github.com/Zzqc-chien/bikeflow-gbfs-collector))
  saves snapshots from GitHub Actions even when nobody's computer is on, and
  `make backfill` loads them. Re-running the backfill only updates
  `fetched_at` for rows that are already there.
- **Same environment everywhere.** Versions are pinned in `requirements.txt`,
  both images are built from it, and CI builds its test database from the
  same `schema.sql` and `views.sql` as Docker (`scripts/init_db.py`).
- **CI on every pull request.** Every pull request and every push to `main`
  runs ruff and the full test suite (on the final run: 71 passed, 1 skipped; including an end-to-end test
  from raw fixtures to database rows), so a red check is visible before
  merging.

### Security (Chien Zhang)

- **No credentials in code or images.** Database settings come only from
  environment variables (`POSTGRES_*`), read in one place (`bikeflow/db.py`).
  Compose passes them from `.env`, which is in `.gitignore`; only
  `.env.example` with a placeholder password is committed.
- **CI uses a throwaway database.** The Postgres service in GitHub Actions
  exists only for the run, so its password is not a secret.
- **No SQL built from data.** Values always reach the database as query
  parameters (`%s`) or through `COPY`. The only names put into SQL strings
  (table and column names in the loaders) are constants in our code.
- **No secrets needed at all.** All four sources are public APIs without keys,
  and the dashboard only runs `SELECT` queries (it still uses the same database
  user as the pipeline; a separate read-only role is a next step).
- **Raw data stays out of git.** `data/` and `artifacts/` are ignored, so
  downloads and model files are never pushed.
- **Reviewed changes only.** `main` is protected: every change goes through a
  pull request that needs an approval from another team member.

### Modularity and reusability (Chien Zhang)

- **Stages are connected by contracts, not by code.** A, B and C only share
  the file formats F1–F5 and the five tables, so each stage was built and
  tested on its own, and any stage can be rewritten without touching the
  others.
- **DAGs contain no business logic.** Every task calls one function from
  `bikeflow/`. The same functions run from Airflow, from `make` targets, from
  the backfill script and from tests, so each step has exactly one
  implementation.
- **One connection function, one upsert pattern.** Every module that touches
  the database uses `get_conn()`. The upsert (COPY → temp table →
  `ON CONFLICT`) is written once in `loaders.py` for any table and key, and the
  live-status loader and the backfill share `load_status_frame()`.
- **Reusable outside this project.** The collector repo works for any GBFS
  bike-share system by changing one URL, and `scripts/init_db.py` prepares any
  fresh Postgres the same way Docker does.

## Operational notes (Chien Zhang, Chen Liu)

Things to know when running the project. Design limitations and future work
are in the [project report](docs/report.pdf) (section 7).

- **Schema changes need a fresh volume.** `schema.sql` and `views.sql` only run
  when the Postgres volume is empty, so after changing them run
  `docker compose down -v` and load the data again.
- **Run `make train` before turning on `forecast_hourly`.** Predictions need the
  model files in `artifacts/`.
- **First-start gap.** If a station's newest snapshot is in the previous hour
  (for example 14:55 seen at 15:05), it needs that hour's forecast, so it shows
  `no_data` until `forecast_hourly` has run once.
- **Keep `forecast_hourly` on.** Predictions only cover the latest 48-hour
  weather forecast; if the DAG stops, stations turn `no_data` within 48 hours.
- **Projected bikes can be negative.** The risk formula does not clip at 0; a
  negative value means expected demand exceeds the bikes on hand.

For daily checks and fixes, see the [runbook](docs/runbook.md).

## Team roles and AI use (all three)

| Role | Name | GitHub | Owns |
|---|---|---|---|
| A | Xuechun Zhao | `xuechunz38-stack` | data ingestion, cleaning, quality checks, SQL analysis (A1–A8) |
| B | Chien Zhang | `Zzqc-chien` | storage, orchestration, Docker, CI, architecture (B0–B7) |
| C | Chen Liu | `chen04301121-cmyk` | features, model, risk view, dashboard (C1–C5) |

Task numbers (A1, B4, C2…) are also used in code docstrings and pull request
titles, so every file can be traced to its owner.

**A (data ingestion and cleaning):** A1–A8 — trip download, station table,
cleaning, station-hour table, quality checks, weather, SQL analysis queries and
the integration test; the Data sources, SQL analysis, Data governance and
Efficiency sections. Each of A's pull requests states that it was written with
help from an AI coding assistant (Claude Code) and that A reviewed every line.

**B (storage, orchestration, environment):** B0–B7 — the live-status
collector, Docker Compose and Makefile, database schema and loaders, live
status and backfill, the four Airflow DAGs, CI, and the architecture diagrams
and ERD; the Overview, Setup, Architecture, Reliability, Security and
Modularity sections.

B's code and text were written with help from Claude, an AI assistant. B
reviewed all of it, ran it locally and in Docker, and can explain each part.
Each of B's pull requests says this in its description.

**C (modeling, risk view, dashboard):** C1-C5 and the Model and Dashboard sections.

Most of C's code (features, training, predictions, risk view, dashboard and
their tests) and this text was drafted by Claude, an AI assistant. C ran
everything locally against the real data, reported the problems found while
testing (for example the dashboard map and chart bugs), reviewed the final
code, and can explain each part. Each of C's pull requests says this in its
description.


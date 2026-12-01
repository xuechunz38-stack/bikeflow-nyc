# Runbook (Chien Zhang)

How to keep BikeFlow NYC running and what to do when something breaks.
First-time setup is in the README (*Setup and running*); this page is for
after that.

## Daily check (2 minutes)

1. Airflow (http://localhost:8080): `gbfs_status` and `forecast_hourly` are
   switched on and their latest runs are green.
2. Dashboard (http://localhost:8501): *data updated at* is less than 30
   minutes old, and the caption under the map shows few `no_data` stations.
3. If many stations are `no_data`, see *The map is empty* below.

## Common tasks

| Task | How |
|---|---|
| Load another month of trips | Airflow → `trips_monthly` → *Trigger DAG w/ config* → `{"month": "2026-10"}` |
| Re-load a month that already exists | Same as above. The load is an upsert, so no rows are duplicated |
| Refresh weather history | Trigger `weather_history` |
| Load snapshots from the backup collector | `make backfill` (safe to repeat) |
| Retrain the model | `make train`, then trigger `forecast_hourly` once |
| Stop everything, keep the data | `make down` |
| Start again | `make up` |
| Change `sql/schema.sql` or `sql/views.sql` | `docker compose down -v` (**deletes the database**), `make up`, then load everything again |
| Look at the database | `docker compose exec postgres psql -U bikeflow -d bikeflow` |

## When something breaks

| Symptom | Likely cause | Fix |
|---|---|---|
| `make up`: *port is already allocated* | Another container (e.g. an old Kafka or Postgres project) uses 5432, 8080 or 8501 | `docker ps`, then `docker stop <name>`; `make up` again |
| `make up`: *Cannot connect to the Docker daemon* | Docker Desktop is not running | Start Docker Desktop and wait until it says *running* |
| Airflow page does not open after a restart | The container started without its port mapping | `docker compose up -d --force-recreate airflow` |
| Forgot the Airflow password | It is generated on the first start | `docker compose exec airflow cat /opt/airflow/standalone_admin_password.txt` |
| `trips_monthly` red at `run_checks` | The month failed a quality check (on purpose) | Read `data/processed/quality/quality_YYYYMM.json` to see which number is out of range |
| `trips_monthly` red at `download_month` | The Citi Bike file for that month is not published yet, or the network failed | Check that the zip exists at `https://s3.amazonaws.com/tripdata/`; retry the task |
| `forecast_hourly` red at `predict_next_hours` | `make train` was never run, so `artifacts/` has no model | `make train`, then clear the failed task |
| The map is empty, everything `no_data` | `gbfs_status` or `forecast_hourly` is off, or has not run since the start | Switch both on and trigger each once; wait a few minutes |
| `make test`: *No module named bikeflow* | Tests run outside the project folder or with another Python | Run from the repo root inside `.venv`; `make test` already uses `python -m pytest` |
| CI red on a pull request | ruff or a test failed | Open the failed job in the *Actions* tab; run `make lint` and `make test` locally |

## Backups

The trip files and weather can always be downloaded again, so only the live
`station_status` history cannot be rebuilt. To keep a copy:

```bash
docker compose exec -T postgres pg_dump -U bikeflow -d bikeflow -t station_status > station_status_backup.sql
```

The backup collector repo also keeps every snapshot it took, and
`make backfill` reloads them.

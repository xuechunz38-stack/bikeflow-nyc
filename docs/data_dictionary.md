# Data dictionary (Xuechun Zhao)

Every column in the five tables and in the quality report, with its unit and
where it comes from. The table definitions are in `sql/schema.sql`; how the
data is cleaned is in the README (*Data sources and cleaning*).

All timestamps are New York local time without a time zone (`TIMESTAMP`).

## dim_station — one row per station

| Column | Type | Meaning | Source |
|---|---|---|---|
| `station_code` | text, **PK** | Station code used everywhere in the project, e.g. `5980.10` | GBFS `short_name`, normalized (A3 `normalize_station_code`) |
| `gbfs_station_id` | text, unique | Station id in the live GBFS feeds (a UUID) | GBFS `station_id` |
| `name` | text | Street name of the station, e.g. `W 21 St & 6 Ave` | GBFS `name` |
| `lat`, `lon` | float | Location, WGS 84 degrees | GBFS |
| `capacity` | integer | Number of docks | GBFS |

`station_code` links the trip history to stations; `gbfs_station_id` links the
live status. This table is the only place where the two meet.

## fact_station_hour — one row per station per hour

| Column | Type | Meaning |
|---|---|---|
| `station_code` | text, **PK**, FK → `dim_station` | Station |
| `hour_start` | timestamp, **PK** | Start of the hour, e.g. `2026-09-01 08:00` covers 08:00–08:59 |
| `pickups` | integer | Valid rides that **started** at the station in that hour |
| `dropoffs` | integer | Valid rides that **ended** at the station in that hour |

The grid is complete: a station that appears in a month has a row for every
hour of that month, with 0 where nothing happened. A valid ride lasts 1 to
1,440 minutes and has a unique `ride_id`.

## weather_hour — one row per hour

| Column | Type | Unit | Meaning |
|---|---|---|---|
| `hour_start` | timestamp, **PK** | | Start of the hour |
| `temperature_c` | float | °C | Air temperature at 2 m |
| `precipitation_mm` | float | mm | Rain and snow in that hour; `> 0` counts as a rainy hour |
| `wind_speed_kmh` | float | km/h | Wind speed at 10 m |
| `is_forecast` | boolean | | `false` = observed history (F3), `true` = forecast (F4) |

One point in Manhattan (40.7128, −74.0060), from Open-Meteo. History and
forecast share the table; the model trains on `is_forecast = false` only.

## station_status — one row per live status report

| Column | Type | Meaning |
|---|---|---|
| `gbfs_station_id` | text, **PK** | Station (links to `dim_station.gbfs_station_id`) |
| `last_reported` | timestamp, **PK** | When the station itself last reported |
| `fetched_at` | timestamp | When we downloaded the feed |
| `num_bikes_available` | integer | Bikes ready to rent (classic + e-bikes) |
| `num_ebikes_available` | integer, may be null | Of those, e-bikes |
| `num_docks_available` | integer | Empty docks |
| `is_renting`, `is_returning` | boolean | Whether the station accepts rentals / returns |

A report repeated in two downloads has the same key, so it is stored once;
only `fetched_at` is updated.

## forecast_hour — one row per station, hour and model

| Column | Type | Meaning |
|---|---|---|
| `station_code` | text, **PK**, FK → `dim_station` | Station |
| `hour_start` | timestamp, **PK** | Predicted hour |
| `model_version` | text, **PK** | e.g. `poisson_v1` |
| `pred_pickups`, `pred_dropoffs` | float | Expected rides in that hour (a mean, so not a whole number) |
| `created_at` | timestamp | When the prediction was written |

## Quality report — `data/processed/quality/quality_YYYYMM.json` (F5)

| Field | Meaning | Must be |
|---|---|---|
| `month` | Month checked, `YYYY-MM` | |
| `raw_rows` | Rows in the downloaded CSVs | 2–8 million |
| `valid_rows` | Rides left after cleaning | |
| `dropped_by_duration` | Rides shorter than 1 minute or longer than 1 day | |
| `start_missing_rate`, `end_missing_rate` | Share of rides whose station id is empty or cannot be normalized | ≤ 2% |
| `start_matched_rate`, `end_matched_rate` | Of the normalized codes, share found in `dim_station` | ≥ 90% |
| `top_unmatched_codes` | Most common codes not in the station list, with counts | |

The check also fails if `fact_station_hour` would get a duplicate key, or if
the pickups do not add up to the valid rides with a start code. A failing
month is not loaded into `fact_station_hour`.

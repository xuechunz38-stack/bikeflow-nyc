-- Query 6 (map)
-- Question: Where do bikes flow in the weekday commute? For every station,
-- the average net inflow (dropoffs - pickups) per hour in the weekday morning
-- peak (07:00-09:00) and evening peak (17:00-19:00), with its location.
-- Negative = the station loses bikes in that peak, positive = it gains bikes.
-- Data: fact_station_hour joined to dim_station, Jul-Sep 2026, Mon-Fri only.
-- Used for the commute-flow map in the README (scripts/plot_analysis.py).
WITH weekday_peaks AS (
    SELECT
        station_code,
        CASE
            WHEN EXTRACT(HOUR FROM hour_start) IN (7, 8) THEN 'am'
            WHEN EXTRACT(HOUR FROM hour_start) IN (17, 18) THEN 'pm'
        END AS peak,
        dropoffs - pickups AS net_inflow,
        pickups + dropoffs AS trips
    FROM fact_station_hour
    WHERE EXTRACT(ISODOW FROM hour_start) BETWEEN 1 AND 5
      AND EXTRACT(HOUR FROM hour_start) IN (7, 8, 17, 18)
)
SELECT
    s.station_code,
    s.name,
    s.lat,
    s.lon,
    ROUND(AVG(w.net_inflow) FILTER (WHERE w.peak = 'am'), 2) AS am_net_inflow,
    ROUND(AVG(w.net_inflow) FILTER (WHERE w.peak = 'pm'), 2) AS pm_net_inflow,
    ROUND(AVG(w.trips), 2) AS avg_peak_trips
FROM weekday_peaks AS w
JOIN dim_station AS s USING (station_code)
GROUP BY s.station_code, s.name, s.lat, s.lon
ORDER BY s.station_code;

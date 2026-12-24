# 0005. Weather events come from METAR observations

## Context

The first version classified weather from reanalysis variables. Its fog rule (humidity above 90% and cloud cover above 80%) flagged 1,427 hours at Heathrow in 2019, while METAR reports show 80 fog hours: a precision of 3.3%. Its storm rule used station pressure, which stayed below 990 hPa in every hour of 2019 at Madrid, Munich and Zurich because of elevation. The Open-Meteo archive has no visibility and never emits fog or thunderstorm codes. Rain counted as clear weather, so the baseline contained bad weather.

## Options

1. Repair the proxies with more reanalysis variables (sea-level pressure, precipitation).
2. Use METAR reports from the Iowa Environmental Mesonet archive: observed visibility, present-weather codes, wind and gusts at the airport, public domain, no account. One station-year tested: 8,757 of 8,760 hours covered.
3. Keep both sources.

## Decision

Option 2 alone. An airport-hour takes the worst report in the hour: thunderstorm, snow or freezing precipitation, low visibility (under 1,500 m), strong wind, marginal, benign or unknown. Benign is strict (visibility of 8,000 m or more, no weather code, gust under 25 kt). Marginal hours stay out of both sides of every contrast and are counted. An hour with no report is unknown and is never folded into benign.

Thresholds were fixed from operational conventions before any result. A class enters a pooled estimate only after three checks: official weather-coded delay concentrates on its days, it has enough distinct weeks with exposed arrivals, and a departure-side check shows that upper winds are not driving the airborne difference. The checks run once, on the primary thresholds in busy months, and the resulting class set is frozen for every variant. The strong-wind class is descriptive because of the wind check.

The archive reports visibility in statute miles. Values are converted to metres and rounded to 50 m, and unit tests run on real report strings (`TS` against `VCTS`, `-SN` against `SN`, 0.93 miles as 1,500 m). The station files are committed, so the official tier needs no network.

## Cost

- One station stands for a whole airport, and present-weather codes depend on the observer or the automatic sensor.
- No runway geometry, so crosswind is unmeasured.
- Benign is defined without cloud base. An hour with a low ceiling, good visibility and no weather code counts as benign, which pulls any gap toward zero.
- Upper winds and weather at the origin remain only partly controlled.
- Twenty-five station files (several megabytes compressed) live in the repository, and one archive is the single source.

# 0003. Official counts are the traffic truth

## Context

A crowdsourced ADS-B count is true traffic multiplied by receiver coverage, and coverage grew during 2019. The first version divided raw 2022 counts by raw 2019 counts and published a 2022 level above 2019 for six of its 20 hubs, with Dublin at 2.27 in January 2020, before the pandemic. EUROCONTROL publishes daily IFR movements per airport without an account. In those files the 20 study airports sit between 62% and 92% of their 2019 level in 2022.

## Options

1. Keep raw OpenSky counts.
2. Correct OpenSky counts with a capture ratio. The correction needs the official series anyway.
3. Use EUROCONTROL counts for every traffic level, and OpenSky only for airborne time within a route and for the capture audit.
4. Add Eurostat `avia_paoa` as a second benchmark. It covers 17 of the 20 airports, and UK data ends in October 2020.

## Decision

Option 3. Recovery ratios, load bands and airport ranking come from the Network Manager counts in `airport_traffic_<year>.csv`. The files for 2018 to 2022 and the arrival ATFM delay files for 2019 to 2022 are committed unmodified with their sha256, because upstream republishes them and every recovery number hangs on them. Figures are labelled "own calculation based on EUROCONTROL data". OpenSky movements appear in one place, the capture ratio per airport and month, shown next to the recovery a raw count would have reported.

Two rules guard the baseline. The ratio is null in 2019, and a test requires the official ratio for January and February 2020 to lie between 0.85 and 1.15 for every airport. Milan Malpensa takes August to October from 2018, since the Linate closure moved traffic there in 2019.

## Cost

- Nine official files (a few megabytes compressed) live in the repository, under terms that allow non-commercial reuse with the source named.
- IFR movements and ADS-B tracks differ in definition (general aviation, military, aircraft without ADS-B), so the capture ratio mixes definition and coverage.
- One benchmark only. Eurostat stays out, so the official series has no second check.
- The 2019 baseline carries real one-off events. Only the Linate closure is corrected.

# 0006. The question is reformulated and the estimator stays small

## Context

The original question asked whether hubs that handle weather well also recovered better from the 2020 collapse. It is a correlation across 20 points: power is 25% at a true correlation of 0.3, and a "no" (90% interval inside -0.3 to 0.3) cannot be reached at all. The old weather score also compared different flights. It correlated -0.67 with mean flight length, so it measured route mix. The same data has real precision elsewhere: within a route, tracked flight time has a median standard deviation of 4.9 minutes (April 2020, routes with 30 or more flights).

## Options

1. Keep the original question as the headline and report "inconclusive".
2. Extend the set to the 43 in-scope airports above 100,000 movements in 2019. Power for a true correlation of 0.3 rises to about 50% and a "no" becomes reachable about one time in four. A power of 80% needs about 85 airports.
3. Move the headline to where the data has power: how many more minutes flights spend in the air when they land in bad weather, against the same route in clear weather that month, and whether that gap is smaller in months below half of baseline traffic. Keep the original question as a secondary section.

The estimate can come from a fixed-effects regression library or from a within-cell difference written in numpy on top of dbt marts.

## Decision

Option 3 with the numpy estimator. Flights are compared inside a cell (directed route, year-month, 6-hour arrival block). The estimate is the within-cell mean difference weighted by n1 n0 / (n1 + n0), which equals OLS with cell fixed effects. Variance is cluster-robust by ISO week across all airports, because one weather system hits several airports on the same days. Any sum or difference of estimates takes its variance from the per-week scores of all its terms. A week-block bootstrap cross-checks the primary specification.

Two confirmatory tests run in a fixed order: the pooled gap at high load, then the difference between high and low load. The second is standardised by weather class with fixed exposure weights, because the low-load months hold one winter and two springs and a pooled comparison would mix a change in weather with a change in load. A placebo with weather from a week later has to land inside half a minute of zero. Everything else is descriptive, and headlines are comparative sentences fixed before results. dbt owns the data up to contracted marts and Python owns inference. Three tests guard the estimator: planted effects are recovered, a synthetic airport with long-haul arrivals banked in foggy hours and zero true effect returns zero, and the Python estimate equals an independent SQL computation.

For the original question, the weather score is measured on January 2019 to February 2020 only, so low traffic after the shock cannot improve it.

## Cost

- The load contrast is an association. Low-load months also differ in fleet and carrier mix, and they hold a single winter.
- Tracked time misses cancelled, diverted and ground-held flights, so the gap understates the full cost. Where receivers hear the airport surface it can include taxi time.
- Hand-written variance code is a liability that only its tests offset.
- The original question will probably stay inconclusive. The 43-airport extension would still leave power near 50%, so it is named and left unbuilt.

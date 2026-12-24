# Methodology

How the numbers are computed, in plain language. The binding definitions and decision rules are in the [analysis plan](analysis-plan.md), changes to it in [deviations.md](deviations.md), and source facts in [DATA.md](DATA.md).

## What is measured

The outcome is tracked time: minutes from the first to the last message received from an aircraft. The site calls it time in the air. It can include some time on the surface where receivers hear it, and it cannot show flights that were cancelled or held on the ground.

## Which flights are compared

Flights are grouped into cells. A cell is one route in one direction, in one month, arriving in the same 6-hour block of the day (UTC). Inside a cell, some flights landed in bad weather and others landed in clear weather on a day with no bad weather at that airport. Only cells that hold both kinds take part.

## The estimate

In each cell, take the mean time of the bad-weather flights minus the mean time of the clear-weather flights. The published gap is the average of those differences, where a cell with `n1` bad-weather and `n0` clear-weather flights weighs `n1 * n0 / (n1 + n0)`. A cell counts for more when it holds many flights of both kinds.

The result is the same as a regression of time on a bad-weather indicator with one fixed effect per cell, so route length, season and time of day cancel inside each cell. It is computed in numpy and can be reproduced with a single SQL query on the flight mart.

## How uncertain it is

One weather system reaches several airports in the same days, so flights are not independent observations. Weeks are treated as the independent unit: the variance comes from the contribution of each ISO week across all airports, and the interval uses a t distribution with degrees of freedom taken from the number of weeks that had a bad-weather flight. A sum or difference of estimates combines the weekly contributions of all its terms before the variance is taken. The two confirmatory estimates are also resampled week by week, and the wider interval decides.

## What the design leaves open

Upper winds, weather at the departure airport and the mix of airlines and aircraft are only partly controlled, so results are worded as gaps and associations.

## Where each number comes from

<!-- TRACE TABLE: placeholder. One row per placeholder of the site: name, export file, key, and the function or model that produces it, taken from the TRACE registry of headwind.export. -->

This table is added with the results.

# 0004. Airports are selected by official 2019 movements

## Context

The first version ranked airports on OpenSky counts, so the list depended on where volunteer receivers stood in 2019. It also called the set "EU" while six of the 20 were outside the EU. The ranking evidence was never saved, so rank 20 against rank 21 could not be audited.

## Options

1. Keep the old list.
2. Rank on official 2019 movements across the whole EUROCONTROL reporting area. This admits Istanbul Airport, which opened in April 2019, at rank 8 with a 2022 over 2019 ratio of 1.29.
3. Rank on official 2019 movements inside a named country scope, with a continuity guard computed on 2019 only.
4. Add eligibility rules on reporting days after 2019, on OpenSky capture or on METAR coverage. The first conditions on the outcome and the other two bring coverage back into selection.

## Decision

Option 3. The study set is the 20 airports with the most Network Manager IFR movements in 2019 among airports in EU-27, EFTA and UK states that report on at least 360 days of 2019 and whose 2019 months all lie between 0.2 and 5 times their median 2019 month. Ties break on ICAO code. Ranks 21 to 25 are a reserve, and every headline is rerun on the top 25, because rank 20 and rank 21 differ by 299 movements (Lisbon 220,938, Athens 220,639).

The guard works in both directions on the official file: Istanbul Airport has a month at 0.02 of its median and Istanbul Ataturk has one at 14 times its median. A closure after 2019, such as Orly in 2020, is an outcome and is counted as zero movements. The rule is one dbt model, its result is frozen in a seed, a test asserts the two agree, and the audit table for ranks 1 to 30 is published. Against the old list, Brussels and Lisbon enter and Stansted and Geneva leave.

## Cost

- Selection and baseline both use 2019.
- Malpensa's 2019 total includes traffic moved from Linate. The rule keeps published counts, so its rank is higher than an adjusted count would give. The top-25 rerun covers this.
- The country scope is a choice. It is listed in a seed with its source.
- Twenty airports are too few to settle the secondary question (ADR 0006).

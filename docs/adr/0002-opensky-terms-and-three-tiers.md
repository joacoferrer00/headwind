# 0002. OpenSky rows stay local: three tiers of reproducibility

## Context

The flight data is Zenodo record 7923702, licence `other-nc`, governed by the OpenSky Network terms of use. Clause 3(iii) forbids making the data set available to third parties in any quantity, and clause 3(i) requires aircraft identifiers to be removed from any publication. Aggregated statistics and charts on a web page are allowed with the required citation. The first version described this data as CC-BY, which was wrong. CI still has to prove something on every push.

## Options

1. Commit a small sample of real rows for CI. Breaches 3(iii) and 3(i).
2. Switch to the CC-BY sibling record (5815448). It ends in December 2021, has a different schema, and one of its months is not anonymised upstream.
3. Run CI on synthetic data only.
4. Split the project into tiers by what each source allows.

## Decision

Option 4, with three tiers named on every surface:

- **Demo.** A seeded generator writes all sources in their real file formats under fictitious airport codes, with planted answers (known capture, recovery and weather effects, plus a composition trap). One command, any clone, no download. Its site output carries a "synthetic data" banner.
- **Official.** Real EUROCONTROL and METAR files are committed. CI rebuilds airport selection, official recovery, event validation and the ground-delay estimate from them and compares the result with the committed exports.
- **Full.** The user downloads the 48 flight files under the OpenSky terms. Checksums are verified against a lock file.

Published outputs are aggregates with at least 30 flights per estimate and no `icao24`, registration or callsign. Tests deny those columns in marts and exports, and git ignores every raw and Parquet path.

## Cost

- Flight-based numbers rest on one local run. Their provenance is the receipt of that run (commit, code hash, tool versions, rows per layer, checksum of every result file), which a guard compares with the result files (ADR 0007). No text claims that one command reproduces them.
- A synthetic world can drift from the real schema. A schema contract is asserted on the generator output and on every real file header.
- The terms add duties outside the code: send OpenSky a link to the publication, and delete the raw files when the project ends.
- Three tiers are more surface to explain than one.

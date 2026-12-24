# Data licences

The MIT licence in [LICENSE](LICENSE) covers the source code in this repository and nothing else. Each data source keeps the terms of its publisher, listed here. Every figure this project publishes from these sources is the author's own calculation.

| Source | Used for | Terms | What this repository holds |
|---|---|---|---|
| OpenSky Network flight list | Tracked time within routes, capture audit | OpenSky General Terms of Use and Data License Agreement: non-profit research and education, no redistribution | No rows. Aggregated figures only, with no aircraft identifier |
| EUROCONTROL airport traffic and arrival ATFM delay | Traffic levels, load, airport selection, ground delay | Free to copy for non-commercial use with EUROCONTROL named as the source, unmodified | The yearly files, byte for byte, under `data/reference/eurocontrol/` |
| METAR observations, Iowa Environmental Mesonet | Weather events per airport and hour | Public domain | One file per station under `data/reference/metar/` |
| OurAirports | Airport names, codes and elevation | Public domain | `airports.csv` pinned to one commit, under `data/reference/ourairports/` |

File names, download addresses, sizes and checksums of every file are recorded in `data/sources.lock.json`.

## OpenSky Network flight list

- Record: Xavier Olive, Martin Strohmeier and Jannis Lübbe (2023). Crowdsourced air traffic data from The OpenSky Network 2020, version v23.00. Zenodo. https://doi.org/10.5281/zenodo.7923702
- Terms: the `LICENSE.txt` file inside the record, which is the OpenSky Network General Terms of Use and Data License Agreement. The licence is granted for non-profit research and non-profit education. Clause 3(iii) forbids making the data set available to anyone else, and clause 3(i) requires that aircraft identifiers are removed from anything published.
- What is redistributed: nothing. The 48 monthly files are downloaded by each user from Zenodo and stay on the local disk, outside version control. The repository, its test fixtures, its CI runs and the published site hold aggregated statistics only. No export carries a transponder address, a registration, a callsign or any identifier of a single flight, and no published estimate rests on fewer than 30 flights.
- The synthetic data of the demo tier is generated from a seed. It contains no OpenSky row.

Citations required by the terms and requested by the record:

- Matthias Schäfer, Martin Strohmeier, Vincent Lenders, Ivan Martinovic and Matthias Wilhelm. "Bringing Up OpenSky: A Large-scale ADS-B Sensor Network for Research". In Proceedings of the 13th IEEE/ACM International Symposium on Information Processing in Sensor Networks (IPSN), pages 83-94, April 2014.
- The OpenSky Network, https://www.opensky-network.org
- Martin Strohmeier, Xavier Olive, Jannis Lübbe, Matthias Schäfer and Vincent Lenders. "Crowdsourced air traffic data from the OpenSky Network 2019-2020". Earth System Science Data 13(2), 2021. https://doi.org/10.5194/essd-13-357-2021
- Xavier Olive. "traffic, a toolbox for processing and analysing air traffic data". Journal of Open Source Software 4(39), July 2019.

## EUROCONTROL

- Record: EUROCONTROL Aviation Intelligence Portal, https://ansperformance.eu/data/. Two data sets: Airport Traffic (daily IFR movements per airport, files for 2018 to 2022) and Airport Arrival ATFM Delay (daily arrival delay minutes per airport by cause, files for 2019 to 2022).
- Terms (https://ansperformance.eu/about/disclaimer/): "This data is published by EUROCONTROL for information purposes. It may be copied in whole or in part, provided that EUROCONTROL is mentioned as the source and it is not used for commercial purposes (i.e. for financial gain). The information in this document may not be modified without prior written permission from EUROCONTROL."
- What is redistributed: the yearly files as published. The traffic files are stored gzip-compressed and decompress to the published bytes. The delay files are stored as downloaded. No value inside them is changed.
- Attribution: Source: EUROCONTROL Aviation Intelligence Portal, https://ansperformance.eu/data/. Ratios, bands, rankings and delay comparisons are own calculations based on EUROCONTROL data.

## METAR observations, Iowa Environmental Mesonet

- Record: ASOS and METAR archive of the Iowa Environmental Mesonet, Iowa State University, https://mesonet.agron.iastate.edu/request/download.phtml. Visibility, present-weather codes, wind speed and gusts for 25 stations, 2019 to 2022.
- Terms (https://mesonet.agron.iastate.edu/disclaimer.php): "The materials found on this website are in the public domain and may be used freely by anyone for any lawful purpose. Attributing the Iowa Environmental Mesonet of Iowa State University would be appreciated."
- What is redistributed: one gzip-compressed file per station, as returned by the archive.
- Attribution: Weather observations from the Iowa Environmental Mesonet of Iowa State University.

## OurAirports

- Record: OurAirports, https://ourairports.com/data/, file `airports.csv` from https://github.com/davidmegginson/ourairports-data at the commit recorded in `data/sources.lock.json`.
- Terms: "All data is released to the Public Domain, and comes with no guarantee of accuracy or fitness for use."
- What is redistributed: the file as published, gzip-compressed.
- Attribution: Airport reference data from OurAirports.

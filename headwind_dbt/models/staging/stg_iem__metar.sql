with source as (
    select * from {{ source('bronze', 'metar') }}
),

-- The archive answers with one row per station and report time. A repeat, if
-- one ever appears, keeps the report with the lowest visibility.
deduplicated as (
    select
        station as icao,
        valid at time zone 'UTC' as report_at,
        round(
            vsby * {{ var('visibility_metres_per_mile') }}
            / {{ var('visibility_round_to_m') }}
        ) * {{ var('visibility_round_to_m') }} as visibility_m,
        gust as gust_kt,
        sknt as wind_kt,
        nullif(trim(wxcodes), '') as wx_codes
    from source
    qualify row_number() over (
        partition by station, valid
        order by
            vsby asc nulls last,
            wxcodes asc nulls last,
            gust desc nulls last,
            sknt desc nulls last
    ) = 1
),

-- Present weather is a list of space-separated tokens, each an optional
-- intensity or vicinity prefix followed by two-letter codes ("+TSRA", "-SHSN",
-- "VCTS"). Vicinity tokens are set aside first, then drifting and blowing snow.
tokenised as (
    select
        *,
        regexp_replace(wx_codes, '(^| )VC[A-Z]*', '', 'g') as station_codes
    from deduplicated
),

final as (
    select
        icao,
        report_at,
        visibility_m,
        gust_kt,
        wind_kt,
        wx_codes,
        coalesce(contains(station_codes, 'TS'), false) as has_thunderstorm,
        coalesce(regexp_matches(wx_codes, '(^| )VC[A-Z]*TS'), false) as has_vicinity_thunderstorm,
        coalesce(
            regexp_matches(
                replace(replace(station_codes, 'DRSN', ''), 'BLSN', ''), '(^| )\+?[A-Z]*SN'
            ),
            false
        ) as has_snow,
        coalesce(
            regexp_matches(
                replace(replace(station_codes, 'DRSN', ''), 'BLSN', ''), '(^| )-[A-Z]*SN'
            ),
            false
        ) as has_light_snow,
        coalesce(regexp_matches(wx_codes, 'FZRA|FZDZ'), false) as has_freezing_precipitation
    from tokenised
)

select * from final

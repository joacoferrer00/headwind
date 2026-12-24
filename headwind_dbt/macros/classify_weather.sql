{#-
    The registered weather rule (docs/analysis-plan.md, analysis/prereg.toml
    [weather]). One class per METAR report, worst class first:
    thunderstorm, snow_ice, low_visibility, strong_wind, marginal, benign.

    Expects the columns of stg_iem__metar: visibility_m, gust_kt, wind_kt,
    wx_codes, has_thunderstorm, has_vicinity_thunderstorm, has_snow,
    has_light_snow, has_freezing_precipitation.

    The three schemes (primary, lenient, strict) share the rule and differ in
    thresholds only. Each scheme is one var of dbt_project.yml.
-#}
{% macro classify_weather(scheme) -%}
    {%- set t = var(scheme) -%}
    case
        when
            has_thunderstorm
            {%- if t['vicinity_thunderstorm_counts'] %} or has_vicinity_thunderstorm{% endif %}
            then 'thunderstorm'
        when
            has_snow
            {%- if t['light_snow_counts'] %} or has_light_snow{% endif %}
            or has_freezing_precipitation
            then 'snow_ice'
        when visibility_m < {{ t['low_visibility_below_m'] }} then 'low_visibility'
        when
            gust_kt >= {{ t['strong_wind_gust_kt'] }}
            or wind_kt >= {{ t['strong_wind_mean_kt'] }}
            then 'strong_wind'
        when
            wx_codes is not null
            or visibility_m is null
            or visibility_m < {{ t['benign_min_visibility_m'] }}
            or gust_kt >= {{ t['marginal_gust_kt'] }}
            then 'marginal'
        else 'benign'
    end
{%- endmacro %}


{#- Position of a class in the registered order: 1 is the worst, 7 is unknown. -#}
{% macro weather_severity(class_column) -%}
    list_position(
        [{{ quoted_list(var('class_order')) }}],
        {{ class_column }}
    )
{%- endmacro %}


{#- A list of names as quoted SQL literals: 'a', 'b'. -#}
{% macro quoted_list(names) -%}
    {%- for name in names -%}
        '{{ name }}'{% if not loop.last %}, {% endif %}
    {%- endfor -%}
{%- endmacro %}


{#-
    Worst class of two hours. An hour without a report ranks last, so it is
    ignored when the other hour has one, and the result is unknown only when
    both hours lack a report.
-#}
{% macro worst_weather_class(first_class, second_class) -%}
    case
        when
            {{ weather_severity("coalesce(" ~ first_class ~ ", 'unknown')") }}
            <= {{ weather_severity("coalesce(" ~ second_class ~ ", 'unknown')") }}
            then coalesce({{ first_class }}, 'unknown')
        else coalesce({{ second_class }}, 'unknown')
    end
{%- endmacro %}

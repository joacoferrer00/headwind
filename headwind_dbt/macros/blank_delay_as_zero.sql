{#-
    EUROCONTROL leaves every delay cell of an airport-day blank when no ATFM
    regulation applied (docs/DATA.md). With arrivals on the day, blank means zero
    delay minutes. Without arrivals the value stays NULL.
-#}
{% macro blank_delay_as_zero(delay_column, arrivals_column) -%}
    coalesce({{ delay_column }}, case when {{ arrivals_column }} > 0 then 0 end)
{%- endmacro %}

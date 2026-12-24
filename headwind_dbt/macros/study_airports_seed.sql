{#-
    Name of the seed that holds the frozen airport selection of the current tier.
    The demo tier runs on a synthetic world with its own planted selection; the
    official and full tiers use the list named in the analysis plan.
-#}
{% macro study_airports_seed() -%}
    {{- var(
        'study_airports_seed',
        'study_airports_demo' if target.name == 'demo' else 'study_airports'
    ) -}}
{%- endmacro %}

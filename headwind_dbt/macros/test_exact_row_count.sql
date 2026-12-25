{#- Fails unless the model holds exactly `expected` rows (an SQL expression). -#}
{% test exact_row_count(model, expected) %}

select
    actual_rows,
    expected_rows
from (
    select
        (select count(*) from {{ model }}) as actual_rows,
        cast({{ expected }} as bigint) as expected_rows
) as counts
where actual_rows != expected_rows

{% endtest %}

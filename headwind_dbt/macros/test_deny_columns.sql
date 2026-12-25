{#-
    Fails when the model exposes one of the listed columns. Guards the licence
    rule that no aircraft identifier leaves the intermediate layer.
-#}
{% test deny_columns(model, columns) %}

select column_name as denied_column
from information_schema.columns
where
    table_schema = '{{ model.schema }}'
    and table_name = '{{ model.identifier }}'
    and lower(column_name) in (
        {%- for column in columns %}'{{ column | lower }}'{% if not loop.last %}, {% endif %}{% endfor -%}
    )

{% endtest %}

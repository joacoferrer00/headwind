with source as (
    select unnest(files) as file_record
    from {{ source('ingest', 'manifest') }}
),

final as (
    select
        file_record.name as file_name,
        file_record.source as source_name,
        file_record.path as file_path,
        file_record.bytes as file_bytes,
        file_record.checksum as file_checksum,
        file_record.rows as file_rows,
        file_record.month as file_month,
        file_record.distinct_days
    from source
)

select * from final

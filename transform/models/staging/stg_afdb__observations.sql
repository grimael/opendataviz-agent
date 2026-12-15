with source as (

    select *
    from read_parquet(
        '{{ env_var("RAW_DATA_DIR", "../data/raw") }}/afdb/socio_economic/vintage=*/observations*.parquet',
        hive_partitioning = true,
        union_by_name = true
    )

),

renamed as (

    select
        upper(trim(country_iso3))       as country_iso3,
        country_name,
        indicator_code,
        indicator_name,
        cast(year as integer)           as year,
        cast(value as double)           as value,
        unit,
        cast(vintage as date)           as vintage,
        coalesce(source, 'afdb')        as source,
        coalesce(is_forecast, false)    as is_forecast,
        coalesce(frequency, 'A')        as frequency,
        upper(trim(country_iso3)) || '|' || indicator_code || '|'
            || cast(year as varchar) || '|' || cast(vintage as varchar) as observation_key
    from source

)

select * from renamed

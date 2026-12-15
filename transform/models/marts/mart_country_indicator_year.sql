with ranked as (

    select
        *,
        row_number() over (
            partition by country_iso3, indicator_code, year
            order by source_priority, vintage desc
        ) as source_rank,
        count(distinct source) over (
            partition by country_iso3, indicator_code, year
        ) as source_count
    from {{ ref('int_observations_unified') }}

),

selected as (

    select
        country_iso3,
        country_name,
        indicator_code,
        indicator_name,
        year,
        value,
        unit,
        source,
        vintage,
        is_forecast,
        frequency,
        source_count,
        source_count > 1 as is_multi_source,
        country_iso3 || '|' || indicator_code || '|'
            || cast(year as varchar) as observation_key
    from ranked
    where source_rank = 1

)

select * from selected

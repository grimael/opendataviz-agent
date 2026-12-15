with combined as (

    select *, 1 as source_priority
    from {{ ref('stg_worldbank__observations') }}

    union all

    select *, 2 as source_priority
    from {{ ref('stg_imf__weo_observations') }}

    union all

    select *, 3 as source_priority
    from {{ ref('stg_unicef__observations') }}

    union all

    select *, 4 as source_priority
    from {{ ref('stg_ilostat__observations') }}

    union all

    select *, 5 as source_priority
    from {{ ref('stg_faostat__observations') }}

    union all

    select *, 6 as source_priority
    from {{ ref('stg_who__observations') }}

    union all

    select *, 7 as source_priority
    from {{ ref('stg_itu__observations') }}

    union all

    select *, 8 as source_priority
    from {{ ref('stg_unesco__observations') }}

    union all

    select *, 9 as source_priority
    from {{ ref('stg_comtrade__observations') }}

    union all

    select *, 10 as source_priority
    from {{ ref('stg_afdb__observations') }}

),

deduplicated as (

    select
        *,
        source || '|' || observation_key as source_observation_key
    from combined
    qualify row_number() over (
        partition by country_iso3, indicator_code, year, source
        order by vintage desc
    ) = 1

)

select * from deduplicated

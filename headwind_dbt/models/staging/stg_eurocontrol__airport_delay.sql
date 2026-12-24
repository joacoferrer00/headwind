with source as (
    select * from {{ source('bronze', 'airport_delay') }}
),

final as (
    select
        apt_icao as icao,
        -- The delay files write the day as `2019-01-01T00:00:00Z`.
        cast(substr(flt_date, 1, 10) as date) as flight_date,
        flt_arr_1 as arrivals,
        dly_apt_arr_1 is not null as is_regulated,
        {{ blank_delay_as_zero('dly_apt_arr_1', 'flt_arr_1') }} as delay_total_min,
        {{ blank_delay_as_zero('dly_apt_arr_w_1 + dly_apt_arr_d_1', 'flt_arr_1') }}
            as delay_weather_min,
        {{ blank_delay_as_zero(
            'dly_apt_arr_a_1 + dly_apt_arr_c_1 + dly_apt_arr_d_1 + dly_apt_arr_e_1'
            ~ ' + dly_apt_arr_g_1 + dly_apt_arr_i_1 + dly_apt_arr_m_1 + dly_apt_arr_n_1'
            ~ ' + dly_apt_arr_o_1 + dly_apt_arr_p_1 + dly_apt_arr_r_1 + dly_apt_arr_s_1'
            ~ ' + dly_apt_arr_t_1 + dly_apt_arr_v_1 + dly_apt_arr_w_1 + dly_apt_arr_na_1',
            'flt_arr_1'
        ) }} as delay_all_causes_min,
        {{ blank_delay_as_zero('flt_arr_1_dly', 'flt_arr_1') }} as delayed_arrivals,
        {{ blank_delay_as_zero('flt_arr_1_dly_15', 'flt_arr_1') }} as delayed_arrivals_15
    from source
)

select * from final

-- features_v1.lua (S9.20)
-- KEYS:
--   1: payer velocity zset          vel:{tenant}:{payer}
--   2: payer 7-day rollup hash      vel7:{tenant}:{payer}
--   3: payer welford & context hash welford:{tenant}:{payer}
--   4: payer payee-edge hash        edges:{tenant}:{payer}
--   5: payee local mule cache hash  mule_cache:{tenant}
--   6: consortium risk cache hash   consortium_cache
--   7: mobile risk cache hash       mobile_risk_cache
-- ARGV:
--   1: now_ms (epoch milliseconds as string)
--   2: payee_bidx_hex
--   3: payee_net_id_hex (may be empty string)

local now_ms = tonumber(ARGV[1])
if now_ms == nil then
    return redis.error_reply("ERR invalid now_ms")
end
local payee_bidx_hex = ARGV[2] or ""
local payee_net_id_hex = ARGV[3] or ""

local function safe_decode(raw)
    if not raw then
        return nil
    end
    local ok, decoded = pcall(cjson.decode, raw)
    if not ok or type(decoded) ~= "table" then
        return nil
    end
    return decoded
end

local cutoff_1h = now_ms - 3600000
local cutoff_24h = now_ms - 86400000
local now_hour = math.floor(now_ms / 3600000)
local min_hour_7d = now_hour - 167

local out_count_1h = 0
local out_sum_1h = 0
local out_count_24h = 0
local out_sum_24h = 0

local zitems = redis.call("ZRANGEBYSCORE", KEYS[1], cutoff_24h, now_ms, "WITHSCORES")
for i = 1, #zitems, 2 do
    local member = tostring(zitems[i])
    local score = tonumber(zitems[i + 1])
    local amt_str = string.match(member, ":(-?%d+)$")
    local amt = tonumber(amt_str) or 0
    out_count_24h = out_count_24h + 1
    out_sum_24h = out_sum_24h + amt
    if score ~= nil and score >= cutoff_1h then
        out_count_1h = out_count_1h + 1
        out_sum_1h = out_sum_1h + amt
    end
end

local out_count_7d = 0
local out_sum_7d = 0
local new_payees_7d = 0
local h7 = redis.call("HGETALL", KEYS[2])
for i = 1, #h7, 2 do
    local field = h7[i]
    local val = tonumber(h7[i + 1]) or 0
    local prefix = string.sub(field, 1, 2)
    local h_str = nil
    if string.sub(field, 1, 3) == "np:" then
        h_str = string.sub(field, 4)
        local hb = tonumber(h_str)
        if hb ~= nil and hb >= min_hour_7d and hb <= now_hour then
            new_payees_7d = new_payees_7d + val
        end
    elseif prefix == "c:" or prefix == "s:" then
        h_str = string.sub(field, 3)
        local hb = tonumber(h_str)
        if hb ~= nil and hb >= min_hour_7d and hb <= now_hour then
            if prefix == "c:" then
                out_count_7d = out_count_7d + val
            else
                out_sum_7d = out_sum_7d + val
            end
        end
    end
end

local w_n = cjson.null
local w_mean = cjson.null
local w_m2 = cjson.null
local med_30d = cjson.null
local liq_72h = false

local wh = redis.call("HGETALL", KEYS[3])
if #wh > 0 then
    local wmap = {}
    for i = 1, #wh, 2 do
        wmap[wh[i]] = wh[i + 1]
    end
    if wmap["n"] ~= nil then w_n = tonumber(wmap["n"]) or cjson.null end
    if wmap["mean"] ~= nil then w_mean = tonumber(wmap["mean"]) or cjson.null end
    if wmap["m2"] ~= nil then w_m2 = tonumber(wmap["m2"]) or cjson.null end
    if wmap["median_daily_30d_paise"] ~= nil then
        med_30d = tonumber(wmap["median_daily_30d_paise"]) or cjson.null
    end
    if wmap["liquidity_last_ms"] ~= nil then
        local liq_ms = tonumber(wmap["liquidity_last_ms"])
        if liq_ms ~= nil and liq_ms >= (now_ms - 259200000) and liq_ms <= now_ms then
            liq_72h = true
        end
    end
end
if w_n == nil or w_n == cjson.null then
    w_n = 0
    w_mean = 0.0
    w_m2 = 0.0
else
    if w_mean == nil or w_mean == cjson.null then w_mean = 0.0 end
    if w_m2 == nil or w_m2 == cjson.null then w_m2 = 0.0 end
end

local first_time_payee = true
local payee_payment_count = 0
local payee_total_paise = 0
local payee_whitelisted_effective = false

if payee_bidx_hex ~= "" then
    local edge_raw = redis.call("HGET", KEYS[4], payee_bidx_hex)
    local edge = safe_decode(edge_raw)
    if edge ~= nil then
        if edge["payment_count"] ~= nil and edge["payment_count"] ~= cjson.null then
            payee_payment_count = tonumber(edge["payment_count"]) or 0
            first_time_payee = (payee_payment_count == 0)
        end
        if edge["total_paise"] ~= nil and edge["total_paise"] ~= cjson.null then
            payee_total_paise = tonumber(edge["total_paise"]) or 0
        end
        if edge["whitelist_effective_ms"] ~= nil and edge["whitelist_effective_ms"] ~= cjson.null then
            local wl_ms = tonumber(edge["whitelist_effective_ms"])
            if wl_ms ~= nil and wl_ms <= now_ms then
                payee_whitelisted_effective = true
            end
        end
    end
end

local payee_local_mule_score = cjson.null
local payee_account_age_days = cjson.null
local payee_account_type_class = "UNKNOWN"
local payee_verified_merchant = false

if payee_bidx_hex ~= "" then
    local mule_raw = redis.call("HGET", KEYS[5], payee_bidx_hex)
    local mule = safe_decode(mule_raw)
    if mule ~= nil then
        if mule["score"] ~= nil and mule["score"] ~= cjson.null then
            payee_local_mule_score = tonumber(mule["score"]) or cjson.null
        end
        if mule["opened_at_ms"] ~= nil and mule["opened_at_ms"] ~= cjson.null then
            local opened_ms = tonumber(mule["opened_at_ms"])
            if opened_ms ~= nil and now_ms >= opened_ms then
                payee_account_age_days = math.floor((now_ms - opened_ms) / 86400000)
            end
        end
        if mule["account_type_class"] ~= nil and mule["account_type_class"] ~= cjson.null then
            payee_account_type_class = tostring(mule["account_type_class"])
        end
        if mule["verified_merchant"] ~= nil and mule["verified_merchant"] ~= cjson.null then
            payee_verified_merchant = (mule["verified_merchant"] == true)
        end
    end
end

local payee_consortium_level = cjson.null
local payee_mobile_risk_level = cjson.null
local payee_revoked_mobile = false

if payee_net_id_hex ~= "" then
    local c_val = redis.call("HGET", KEYS[6], payee_net_id_hex)
    if c_val then
        payee_consortium_level = tostring(c_val)
    end
    local m_raw = redis.call("HGET", KEYS[7], payee_net_id_hex)
    local mob = safe_decode(m_raw)
    if mob ~= nil then
        if mob["level"] ~= nil and mob["level"] ~= cjson.null then
            local exp_ms = mob["expires_at_ms"]
            if exp_ms == nil or exp_ms == cjson.null or tonumber(exp_ms) >= now_ms then
                payee_mobile_risk_level = tostring(mob["level"])
            end
        end
        if mob["revoked"] == true then
            payee_revoked_mobile = true
        end
    end
end

local result = {
    out_count_1h = out_count_1h,
    out_sum_1h_paise = out_sum_1h,
    out_count_24h = out_count_24h,
    out_sum_24h_paise = out_sum_24h,
    out_count_7d = out_count_7d,
    out_sum_7d_paise = out_sum_7d,
    new_payees_7d = new_payees_7d,
    payer_amount_stats_n = w_n,
    payer_amount_mean_log = w_mean,
    payer_amount_m2_log = w_m2,
    payer_median_daily_outflow_30d_paise = med_30d,
    liquidity_event_72h = liq_72h,
    first_time_payee = first_time_payee,
    payee_payment_count = payee_payment_count,
    payee_total_paise = payee_total_paise,
    payee_whitelisted_effective = payee_whitelisted_effective,
    payee_local_mule_score = payee_local_mule_score,
    payee_consortium_level = payee_consortium_level,
    payee_mobile_risk_level = payee_mobile_risk_level,
    payee_revoked_mobile = payee_revoked_mobile,
    payee_account_age_days = payee_account_age_days,
    payee_account_type_class = payee_account_type_class,
    payee_verified_merchant = payee_verified_merchant,
}

return cjson.encode(result)

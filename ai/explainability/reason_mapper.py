"""Controlled mapping from technical feature names to plain-language analyst & customer explanations."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ReasonMappingEntry:
    code: str
    analyst_text: str
    customer_en: str
    customer_hi: str
    customer_bn: str


FEATURE_REASON_MAP: dict[str, ReasonMappingEntry] = {
    "first_time_payee": ReasonMappingEntry(
        code="FIRST_TIME_PAYEE",
        analyst_text="This beneficiary has no previous successful payment history with the payer.",
        customer_en="You have not paid this recipient before. Please verify their identity independently.",
        customer_hi="Aapne is praptkarta ko pehle kabhi bhugtan nahi kiya hai. Pehchan satyapit karein.",
        customer_bn="Ei prapok-ke age kokhono taka pathano hoyni. Porichoy jachai korun.",
    ),
    "amount_z_score": ReasonMappingEntry(
        code="UNUSUAL_AMOUNT",
        analyst_text="The payment amount is elevated compared with the payer's prior executed baseline.",
        customer_en="This payment is larger than your usual transfers. Pause and double-check.",
        customer_hi="Yah rashi aapke samanya bhugtan se kafi adhik hai. Savdhani se jaanch karein.",
        customer_bn="Ei taka apnar sadharon lenden-er cheye onek beshi. Jachai kore nin.",
    ),
    "amount_to_30d_daily_median_ratio": ReasonMappingEntry(
        code="UNUSUAL_AMOUNT",
        analyst_text="The payment is unusually large compared with 30-day median daily outflow.",
        customer_en="This payment is much higher than your typical daily spending.",
        customer_hi="Yah rashi aapke dainik ausat kharch se kafi adhik hai.",
        customer_bn="Ei poriman apnar doynik gor khorocher cheye onek beshi.",
    ),
    "amount_to_hist_median_ratio": ReasonMappingEntry(
        code="UNUSUAL_AMOUNT",
        analyst_text="The payment exceeds the payer's historical median transaction ticket size.",
        customer_en="This transfer is larger than your usual payments.",
        customer_hi="Yah rashi aapke samanya len-den se adhik hai.",
        customer_bn="Ei lenden apnar sadharon poriman-er cheye boro.",
    ),
    "amount_paise": ReasonMappingEntry(
        code="ELEVATED_TICKET_SIZE",
        analyst_text="High transaction amount contributed to the elevated risk score.",
        customer_en="High-value transfer detected. Confirm you trust the recipient.",
        customer_hi="Badi rashi ka bhugtan hai. Praptkarta par bharosa sunishchit karein.",
        customer_bn="Boro porimaner taka pathano hochhe. Prapok-ke bishwas korchen kina nishchit korun.",
    ),
    "log1p_amount_inr": ReasonMappingEntry(
        code="ELEVATED_TICKET_SIZE",
        analyst_text="Transaction amount magnitude contributed to the model risk estimate.",
        customer_en="High-value transfer detected. Confirm you trust the recipient.",
        customer_hi="Badi rashi ka bhugtan hai. Praptkarta par bharosa sunishchit karein.",
        customer_bn="Boro porimaner taka pathano hochhe. Prapok-ke bishwas korchen kina nishchit korun.",
    ),
    "out_count_1h": ReasonMappingEntry(
        code="RECENT_PAYMENT_ACCELERATION",
        analyst_text="Outgoing payment frequency in the past 1 hour has increased sharply.",
        customer_en="Multiple rapid payments detected. Take a moment before proceeding.",
        customer_hi="Pichle 1 ghante mein kai tez bhugtan hue hain. Aage badhne se pehle sochein.",
        customer_bn="Goto 1 ghontay ekadhik druto lenden hoyeche. Egonor age bhabun.",
    ),
    "payment_acceleration_1h_vs_24h": ReasonMappingEntry(
        code="RECENT_PAYMENT_ACCELERATION",
        analyst_text="Recent 1-hour transfer pace is accelerated relative to 24-hour baseline.",
        customer_en="Unusual burst of recent transfers detected.",
        customer_hi="Hal hi mein bhugtan ki gati samanya se tez dekhi gayi hai.",
        customer_bn="Samprotik lendener goti shabhabiker cheye druto.",
    ),
    "liquidity_event_72h": ReasonMappingEntry(
        code="LIQUIDITY_EVENT_72H",
        analyst_text="A recent deposit-break or liquidity event within 72 hours was reported by the source.",
        customer_en="Never break fixed deposits or rush transfers under caller pressure.",
        customer_hi="Kisi call ke dabav mein FD tod kar ya turant paise na bhejein.",
        customer_bn="Kono phone call-er chape FD bhenge ba tarahuro kore taka pathaben na.",
    ),
    "session_on_active_call": ReasonMappingEntry(
        code="ON_ACTIVE_CALL",
        analyst_text="Authorised session telemetry indicated an active call during payment initiation.",
        customer_en="Do not transfer money while someone on a call pressures or guides you.",
        customer_hi="Call par kisi ke nirdesh ya dabav mein paise transfer na karein.",
        customer_bn="Phone call-e karor chape ba nirdeshe taka pathaben na.",
    ),
    "session_call_duration_seconds": ReasonMappingEntry(
        code="PROLONGED_ACTIVE_CALL",
        analyst_text="Extended active-call duration coincided with payment initiation.",
        customer_en="Beware of callers keeping you on the line to rush a transfer.",
        customer_hi="Lambe call par bane rehne ka dabav dalne walon se savdhan rahein.",
        customer_bn="Dirghokkhon phone-e rekhe taka pathanor chap deoya thokbaji hote pare.",
    ),
    "session_screen_share_active": ReasonMappingEntry(
        code="SCREEN_SHARE_ACTIVE",
        analyst_text="Authorised session telemetry reported active screen-sharing.",
        customer_en="Never share your screen while making a payment.",
        customer_hi="Bhugtan karte samay apni screen kisi ke sath share na karein.",
        customer_bn="Taka pathanor somoy screen share korben na.",
    ),
    "session_remote_access_app": ReasonMappingEntry(
        code="REMOTE_ACCESS_APP",
        analyst_text="Authorised session telemetry reported remote-access software activity.",
        customer_en="Close remote-access apps before authorizing payments.",
        customer_hi="Payment se pehle remote-access app band karein.",
        customer_bn="Taka pathanor age remote-access app bondho korun.",
    ),
    "payee_local_mule_score": ReasonMappingEntry(
        code="BENEFICIARY_ELEVATED_RISK",
        analyst_text="The receiving account has an elevated precomputed network-risk assessment.",
        customer_en="Extra verification is recommended for this recipient account.",
        customer_hi="Is praptkarta khate ke liye atirikt jaanch avashyak hai.",
        customer_bn="Ei prapok account-er jonno atirikto jachai proyojon.",
    ),
    "unusual_contact_context": ReasonMappingEntry(
        code="UNUSUAL_CONTACT_CONTEXT",
        analyst_text="Authorised context flagged unusual external contact pressure.",
        customer_en="Legitimate officials never demand immediate transfers to 'verify' funds.",
        customer_hi="Koi bhi adhikari jaanch ke naam par turant paise bhejne ko nahi kehta.",
        customer_bn="Kono sorkari ba bank adhikarik jachai-er name taka pathate bolen na.",
    ),
    "payee_account_age_days": ReasonMappingEntry(
        code="PAYEE_ACCOUNT_YOUNG",
        analyst_text="The receiving account has a short account tenure.",
        customer_en="Verify details carefully before transferring to a newly opened account.",
        customer_hi="Naye khule khate mein paise bhejne se pehle jaanch karein.",
        customer_bn="Notun khola account-e taka pathanor age bhalo kore jachai korun.",
    ),
}

_DEFAULT_MAPPING = ReasonMappingEntry(
    code="BEHAVIOURAL_ANOMALY",
    analyst_text="Transaction pattern deviated from historical baseline across model features.",
    customer_en="This payment differs from your usual pattern. Please confirm before proceeding.",
    customer_hi="Yah bhugtan aapke samanya pattern se alag hai. Kripya jaanch karein.",
    customer_bn="Ei lenden apnar sadharon dhoron-er theke alada. Doya kore jachai korun.",
)


def map_feature_to_reason(
    feature_name: str,
    *,
    language: str = "en",
    include_customer_text: bool = True,
) -> tuple[str, str, str | None]:
    """Translate technical feature name into controlled reason code, analyst text, and customer text."""
    entry = FEATURE_REASON_MAP.get(feature_name, _DEFAULT_MAPPING)
    code = entry.code if feature_name in FEATURE_REASON_MAP else f"FEATURE_{feature_name.upper()}"
    cust: str | None = None
    if include_customer_text:
        if language == "hi":
            cust = entry.customer_hi
        elif language == "bn":
            cust = entry.customer_bn
        else:
            cust = entry.customer_en
    return code, entry.analyst_text, cust

"""Every portal message in Kiswahili and English (NFR-028, NFR-046, SDD 13.2).

The portal opens in Kiswahili. A test fails if a key exists in only one language.
"""

STRINGS = {
    "sw": {
        "title": "Intaneti ya Wi-Fi",
        "choose_package": "Chagua kifurushi",
        "have_voucher": "Una vocha?",
        "enter_code": "Weka namba ya vocha",
        "connect": "Unganisha",
        "check_balance": "Angalia salio la vocha",
        "check": "Angalia",
        "time_left": "Muda uliobaki",
        "data_left": "Data iliyobaki",
        "unlimited": "Bila kikomo",
        "pay": "Lipa",
        "phone_number": "Namba ya simu ya kulipia",
        "consent": "Nakubali masharti na taarifa ya faragha",
        "terms_link": "Masharti na faragha",
        "waiting": "Thibitisha malipo kwenye simu yako",
        "waiting_help": "Weka PIN yako ya pesa kwenye simu ukiombwa.",
        "expires_in": "Muda wa kulipa unaisha baada ya",
        "cancel": "Ghairi",
        "connected": "Umeunganishwa",
        "your_code": "Namba yako ya vocha",
        "code_sent": "Tumekutumia namba hii kwa SMS pia.",
        "buy_from_attendant": "Nunua vocha kwa muhudumu, kisha uweke namba yake hapa.",
        "not_in_hotspot": "Vocha ni sahihi. Unganisha kwenye Wi-Fi ya eneo hili kuitumia.",
        "connecting": "Inaunganisha...",
        "network_error": "Mtandao una shida. Jaribu tena.",
        "payment_failed": "Malipo hayakukamilika. Hujakatwa pesa. Jaribu tena.",
        "payment_expired": "Muda wa kulipa umeisha. Ukilipa, utapokea namba kwa SMS.",
        "sales_closed": "Mauzo ya mtandaoni hayapatikani kwa sasa.",
        "validity": "Inatumika ndani ya",
        "devices": "vifaa",
        "language": "English",
        "reason_unknown": "Namba hii haipo. Hakikisha umeiandika sawa.",
        "reason_used": "Vocha hii imeshatumika yote.",
        "reason_blocked": "Kifaa hiki kimezuiwa hapa. Tafadhali ongea na mhudumu.",
        "reason_expired": "Vocha hii imeisha muda wake.",
        "reason_suspended": "Vocha hii imesimamishwa. Wasiliana na muhudumu.",
        "reason_refunded": "Vocha hii ilirudishiwa pesa na haitumiki.",
        "reason_cancelled": "Vocha hii imefutwa.",
        "reason_not_offered_here": "Vocha hii haitumiki katika eneo hili.",
        "reason_locked": "Umejaribu mara nyingi. Subiri dakika 15 ujaribu tena.",
        "reason_unavailable": "Huduma haipatikani kwa sasa. Jaribu baadaye.",
        "unit_minute": "dakika",
        "unit_minutes": "dakika",
        "unit_hour": "saa",
        "unit_hours": "saa",
        "unit_day": "siku",
        "unit_days": "siku",
    },
    "en": {
        "title": "Wi-Fi Internet",
        "choose_package": "Choose a package",
        "have_voucher": "Have a voucher?",
        "enter_code": "Enter your voucher code",
        "connect": "Connect",
        "check_balance": "Check a voucher's balance",
        "check": "Check",
        "time_left": "Time left",
        "data_left": "Data left",
        "unlimited": "Unlimited",
        "pay": "Pay",
        "phone_number": "Mobile money number",
        "consent": "I accept the terms and the privacy notice",
        "terms_link": "Terms and privacy",
        "waiting": "Confirm the payment on your phone",
        "waiting_help": "Enter your mobile money PIN on your phone when asked.",
        "expires_in": "The payment request expires in",
        "cancel": "Cancel",
        "connected": "You are connected",
        "your_code": "Your voucher code",
        "code_sent": "We have also sent this code to you by SMS.",
        "buy_from_attendant": "Buy a voucher from the attendant, then enter its code here.",
        "not_in_hotspot": "The voucher is valid. Join this location's Wi-Fi to use it.",
        "connecting": "Connecting...",
        "network_error": "There is a network problem. Please try again.",
        "payment_failed": "The payment did not go through. You were not charged. Try again.",
        "payment_expired": "The payment request expired. If you paid, the code comes by SMS.",
        "sales_closed": "Online sales are not available right now.",
        "validity": "Use within",
        "devices": "devices",
        "language": "Kiswahili",
        "reason_unknown": "This code does not exist. Check that you typed it correctly.",
        "reason_used": "This voucher has been used up.",
        "reason_blocked": "This device is blocked here. Please speak to the attendant.",
        "reason_expired": "This voucher has expired.",
        "reason_suspended": "This voucher is suspended. Please ask the attendant.",
        "reason_refunded": "This voucher was refunded and cannot be used.",
        "reason_cancelled": "This voucher was cancelled.",
        "reason_not_offered_here": "This voucher cannot be used at this location.",
        "reason_locked": "Too many tries. Please wait 15 minutes and try again.",
        "reason_unavailable": "The service is not available right now. Try again later.",
        "unit_minute": "minute",
        "unit_minutes": "minutes",
        "unit_hour": "hour",
        "unit_hours": "hours",
        "unit_day": "day",
        "unit_days": "days",
    },
}

LANGUAGES = ("sw", "en")
DEFAULT = "sw"


def strings_for(language: str) -> dict:
    return STRINGS.get(language, STRINGS[DEFAULT])


def duration(seconds: int | None, language: str) -> str:
    t = strings_for(language)
    if seconds is None:
        return t["unlimited"]
    if seconds >= 86400 and seconds % 86400 == 0:
        value, unit = seconds // 86400, "day"
    elif seconds >= 3600:
        value, unit = round(seconds / 3600, 1), "hour"
    else:
        value, unit = max(1, seconds // 60), "minute"
    value = int(value) if float(value).is_integer() else value
    # English needs the singular for exactly one ("1 hour"); Kiswahili does not change.
    unit = t[f"unit_{unit}"] if value == 1 else t[f"unit_{unit}s"]
    return f"{unit.capitalize()} {value}" if language == "sw" else f"{value} {unit}"


def data_amount(octets: int | None, language: str) -> str:
    if octets is None:
        return strings_for(language)["unlimited"]
    gigabytes = octets / 1024**3
    if gigabytes >= 1:
        return f"{gigabytes:.1f} GB".replace(".0 ", " ")
    return f"{max(1, round(octets / 1024**2))} MB"

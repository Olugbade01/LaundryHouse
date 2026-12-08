"""Phone numbers are stored in one standard (E.164) format, e.g. +2348031234567."""

import phonenumbers

DEFAULT_REGION = "NG"


def normalize_phone(raw, region=DEFAULT_REGION):
    """'0803 123 4567' -> '+2348031234567'. Raises ValueError if not a valid number."""
    try:
        number = phonenumbers.parse(str(raw), region)
    except phonenumbers.NumberParseException as exc:
        raise ValueError("Enter a valid phone number.") from exc
    if not phonenumbers.is_valid_number(number):
        raise ValueError("Enter a valid phone number.")
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)

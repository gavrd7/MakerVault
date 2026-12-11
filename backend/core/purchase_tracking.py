"""Known courier destinations. MakerVault never looks up a shipment."""
import re

from django.core.exceptions import ValidationError


COURIERS = {
    "Royal Mail": "https://www.royalmail.com/track-your-item",
    "Evri": "https://www.evri.com/track-a-parcel/",
    "DPD": "https://tracking.dpd.co.uk/",
    "DHL": "https://www.dhl.com/gb-en/home/tracking.html",
    "UPS": "https://www.ups.com/track",
}
_BY_NAME = {name.casefold(): name for name in COURIERS}
TRACKING_FIELDS = ("tracking_courier", "tracking_number")


def apply_tracking(order, data):
    for field in TRACKING_FIELDS:
        if field not in data:
            continue
        value = data[field]
        if not isinstance(value, str) or any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise ValidationError({field: "Enter a single line of tracking information."})
        setattr(order, field, value.strip())
    order.tracking_courier = _BY_NAME.get(order.tracking_courier.casefold(), order.tracking_courier)
    if order.tracking_number and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ /-]{0,127}", order.tracking_number):
        raise ValidationError({"tracking_number": "Enter a tracking reference, not a link."})


def tracking_summary(order):
    return {
        "tracking_courier": order.tracking_courier,
        "tracking_number": order.tracking_number,
        "tracking_url": COURIERS.get(order.tracking_courier, "") if order.tracking_number else "",
    }

"""Owner-scoped incoming orders, without affecting stock until receipt."""
import uuid

from django.conf import settings
from django.db import models


class PurchaseOrder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="purchase_orders")
    project = models.ForeignKey("core.Project", blank=True, null=True, on_delete=models.SET_NULL)
    invoice = models.ForeignKey("core.FileAsset", blank=True, null=True, on_delete=models.SET_NULL,
                                related_name="purchase_orders")
    supplier = models.CharField(max_length=255)
    reference = models.CharField(max_length=160, blank=True)
    ordered_on = models.DateField()
    expected_on = models.DateField(null=True, blank=True)
    tracking_courier = models.CharField(max_length=80, blank=True, default="")
    tracking_number = models.CharField(max_length=128, blank=True, default="")
    currency = models.CharField(max_length=3)
    shipping = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    fees = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    cancelled_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ("-ordered_on", "-created_at")


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    item_type = models.CharField(max_length=20)
    board = models.ForeignKey("core.BoardModel", blank=True, null=True, on_delete=models.SET_NULL)
    component = models.ForeignKey("core.ComponentModel", blank=True, null=True, on_delete=models.SET_NULL)
    bom_item = models.ForeignKey("core.BOMItem", blank=True, null=True, on_delete=models.SET_NULL)
    name = models.CharField(max_length=255)
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=4)
    cancelled_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ("pk",)
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gt=0), name="purchase_line_quantity_positive")]


class PurchaseMovement(models.Model):
    ACTIONS = [("receive", "Receive"), ("return", "Return")]
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="movements")
    line = models.ForeignKey(PurchaseOrderLine, on_delete=models.CASCADE, related_name="movements")
    action = models.CharField(max_length=8, choices=ACTIONS)
    quantity = models.PositiveIntegerField()
    request_id = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    occurred_on = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("pk",)
        constraints = [
            models.UniqueConstraint(fields=("order", "request_id"), name="purchase_movement_order_request_unique"),
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="purchase_movement_quantity_positive"),
        ]


class PurchaseStockDelta(models.Model):
    movement = models.ForeignKey(PurchaseMovement, on_delete=models.CASCADE, related_name="stock_deltas")
    inventory = models.ForeignKey("core.InventoryItem", null=True, blank=True, on_delete=models.SET_NULL)
    inventory_label = models.CharField(max_length=40)
    quantity = models.PositiveIntegerField()
    receipt_delta = models.ForeignKey("self", blank=True, null=True, on_delete=models.SET_NULL, related_name="returns")

    class Meta:
        ordering = ("pk",)
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gt=0), name="purchase_stock_delta_quantity_positive")]

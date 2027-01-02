import re
import uuid
import secrets
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, IntegrityError, transaction
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.text import slugify
from .validators import validate_maker_file
from .private_storage import private_storage


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AppearancePreference(models.Model):
    class Palette(models.TextChoices):
        ORIGINAL = "original", "Original"
        OCEAN = "ocean", "Ocean"
        PLUM = "plum", "Plum"
        FOREST = "forest", "Forest"
        EMBER = "ember", "Ember"
        GRAPHITE = "graphite", "Graphite"
        MIDNIGHT = "midnight", "Midnight"

    class Mode(models.TextChoices):
        DARK = "dark", "Dark"
        LIGHT = "light", "Light"
        SYSTEM = "system", "Follow device"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    mode = models.CharField(max_length=6, choices=Mode.choices, default=Mode.DARK)
    palette = models.CharField(max_length=12, choices=Palette.choices, default=Palette.ORIGINAL)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(palette__in=("original", "ocean", "plum", "forest", "ember", "graphite", "midnight")),
                name="core_appearance_palette_supported",
            ),
            models.CheckConstraint(
                condition=models.Q(mode__in=("dark", "light", "system")),
                name="core_appearance_mode_supported",
            ),
        ]


class UserStorageProfile(TimeStampedModel):
    """Per-user storage policy and accounting state."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="makervault_storage_profile",
    )
    quota_override_bytes = models.BigIntegerField(blank=True, null=True)
    quota_unlimited = models.BooleanField(default=False)
    storage_used_bytes = models.BigIntegerField(default=0)
    models_bytes = models.BigIntegerField(default=0)
    project_files_bytes = models.BigIntegerField(default=0)
    images_bytes = models.BigIntegerField(default=0)
    other_files_bytes = models.BigIntegerField(default=0)

    class Meta:
        ordering = ["user__username"]

    def clean(self):
        if self.quota_override_bytes is not None and self.quota_override_bytes < 0:
            raise ValidationError({"quota_override_bytes": "Storage quota cannot be negative."})

    def __str__(self):
        return f"{self.user} storage"


class StorageSettings(TimeStampedModel):
    """Instance-wide defaults for private user storage."""

    singleton_key = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)
    default_quota_bytes = models.BigIntegerField(default=10 * 1024 * 1024 * 1024)
    default_quota_unlimited = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Storage settings"
        verbose_name_plural = "Storage settings"

    def clean(self):
        if self.default_quota_bytes is not None and self.default_quota_bytes < 0:
            raise ValidationError({"default_quota_bytes": "Default storage quota cannot be negative."})

    def save(self, *args, **kwargs):
        self.singleton_key = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return "MakerVault storage settings"


class CatalogueMaintenanceSettings(TimeStampedModel):
    """Singleton schedule for automatic catalogue maintenance."""

    singleton_key = models.PositiveSmallIntegerField(default=1, unique=True, editable=False)
    enabled = models.BooleanField(default=True)
    interval_hours = models.PositiveIntegerField(default=24)
    check_board_data = models.BooleanField(default=True)
    check_printer_data = models.BooleanField(default=True)
    check_filament_data = models.BooleanField(default=True)
    check_reusable_spool_sources = models.BooleanField(default=True)
    check_images = models.BooleanField(default=True)
    last_run_at = models.DateTimeField(blank=True, null=True)
    next_run_at = models.DateTimeField(blank=True, null=True)
    last_triggered_by = models.CharField(max_length=120, blank=True)
    # Durable checkpoint for bounded board catalogue sweeps.
    board_enrichment_cursor = models.CharField(max_length=64, blank=True, default="")
    component_enrichment_cursor = models.CharField(max_length=64, blank=True, default="")
    filament_enrichment_cursor = models.CharField(max_length=64, blank=True, default="")
    image_next_kind = models.CharField(max_length=20, blank=True, default="")
    image_last_batch_at = models.DateTimeField(blank=True, null=True)
    image_last_batch_summary = models.JSONField(default=dict, blank=True)
    image_record_checkpoints = models.JSONField(default=dict, blank=True)

    class Meta:
        verbose_name = "Catalogue maintenance settings"
        verbose_name_plural = "Catalogue maintenance settings"

    def clean(self):
        if not 1 <= int(self.interval_hours) <= 720:
            raise ValidationError({"interval_hours": "Choose an interval between 1 and 720 hours."})

    def save(self, *args, **kwargs):
        self.singleton_key = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return f"Catalogue maintenance every {self.interval_hours}h"


class Manufacturer(TimeStampedModel):
    name = models.CharField(max_length=200, unique=True)
    website = models.URLField(blank=True)
    logo = models.ImageField(upload_to="manufacturers/", blank=True, null=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CatalogSource(TimeStampedModel):
    SOURCE_TYPES = [
        ("manual", "Manual"), ("espboards", "ESPBoards.dev"), ("spoolmandb", "SpoolmanDB"),
        ("filamentprofiles", "3D Filament Profiles"), ("filamentsdb", "FilamentsDB"),
        ("amazon", "Amazon"), ("aliexpress", "AliExpress"), ("github", "GitHub"),
        ("gitlab", "GitLab"), ("manufacturer", "Manufacturer"), ("generic", "Generic URL"),
    ]
    name = models.CharField(max_length=200)
    source_type = models.CharField(max_length=32, choices=SOURCE_TYPES, default="manual")
    url = models.URLField(blank=True)
    external_id = models.CharField(max_length=255, blank=True)
    last_checked_at = models.DateTimeField(blank=True, null=True)
    raw_metadata = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return self.name


class BoardModel(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manufacturer = models.ForeignKey(Manufacturer, on_delete=models.SET_NULL, null=True, blank=True, related_name="boards")
    source = models.ForeignKey(CatalogSource, on_delete=models.SET_NULL, null=True, blank=True, related_name="boards")
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=280, blank=True)
    family = models.CharField(max_length=120, blank=True)
    variant = models.CharField(max_length=120, blank=True)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="boards/catalog/", blank=True, null=True)
    mcu = models.CharField(max_length=120, blank=True)
    architecture = models.CharField(max_length=120, blank=True)
    flash_mb = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    psram_mb = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    ram_kb = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    gpio_count = models.PositiveSmallIntegerField(blank=True, null=True)
    wifi = models.BooleanField(default=False)
    bluetooth = models.BooleanField(default=False)
    zigbee = models.BooleanField(default=False)
    thread = models.BooleanField(default=False)
    usb_connector = models.CharField(max_length=80, blank=True)
    dimensions_mm = models.JSONField(default=dict, blank=True)
    specifications = models.JSONField(default=dict, blank=True)
    pinout = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["manufacturer__name", "name"]
        constraints = [models.UniqueConstraint(fields=["manufacturer", "name", "variant"], name="unique_board_variant")]

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify("-".join(filter(None, [self.manufacturer.name if self.manufacturer else "", self.name, self.variant]))) or str(self.id)
            self.slug = base[:270]
        super().save(*args, **kwargs)

    def __str__(self):
        prefix = f"{self.manufacturer} " if self.manufacturer else ""
        return f"{prefix}{self.name}".strip()


class BoardCompatibility(TimeStampedModel):
    SUPPORT = [("full", "Full"), ("partial", "Partial"), ("experimental", "Experimental"), ("unknown", "Unknown"), ("no", "Not supported")]
    board = models.ForeignKey(BoardModel, on_delete=models.CASCADE, related_name="compatibility")
    platform = models.CharField(max_length=80)
    support_level = models.CharField(max_length=20, choices=SUPPORT, default="unknown")
    notes = models.TextField(blank=True)
    config_template = models.TextField(blank=True)
    source_url = models.URLField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["board", "platform"], name="unique_board_platform")]
        ordering = ["platform"]

    def __str__(self):
        return f"{self.board} / {self.platform}"


class ComponentCategory(TimeStampedModel):
    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=140, unique=True)
    parent = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="children")

    class Meta:
        verbose_name_plural = "Component categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class ComponentModel(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    category = models.ForeignKey(ComponentCategory, on_delete=models.SET_NULL, null=True, blank=True, related_name="components")
    source = models.ForeignKey(CatalogSource, on_delete=models.SET_NULL, null=True, blank=True, related_name="components")
    name = models.CharField(max_length=255)
    part_number = models.CharField(max_length=160, blank=True)
    description = models.TextField(blank=True)
    image = models.ImageField(upload_to="components/catalog/", blank=True, null=True)
    specifications = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Project(TimeStampedModel):
    STATUS = [("idea", "Idea"), ("planning", "Planning"), ("active", "Active"), ("paused", "Paused"), ("complete", "Complete"), ("archived", "Archived")]
    PRIORITIES = [
        (1, "P1 — Highest"),
        (2, "P2 — High"),
        (3, "P3 — Medium"),
        (4, "P4 — Low"),
        (5, "P5 — Lowest"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    slug = models.SlugField(max_length=280, blank=True)
    status = models.CharField(max_length=20, choices=STATUS, default="idea")
    priority = models.PositiveSmallIntegerField(choices=PRIORITIES, blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    summary = models.CharField(max_length=500, blank=True)
    description = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    tags = models.JSONField(default=list, blank=True)
    reference_url = models.URLField(blank=True)
    cover_image = models.ImageField(upload_to="projects/covers/", storage=private_storage, blank=True, null=True)
    started_on = models.DateField(blank=True, null=True)
    completed_on = models.DateField(blank=True, null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="makervault_projects")
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="owned_makervault_projects")

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "slug"], name="uniq_project_slug_per_owner"),
            models.CheckConstraint(
                condition=models.Q(priority__isnull=True) | models.Q(priority__gte=1, priority__lte=5),
                name="project_priority_between_1_and_5",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = (slugify(self.name) or str(self.id))[:270]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class ProjectTemplate(TimeStampedModel):
    KIND = [("project", "Project"), ("bom", "Bill of materials")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="project_templates")
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=10, choices=KIND)
    snapshot = models.JSONField(default=dict)

    class Meta:
        ordering = ["name", "id"]


class InventoryItem(TimeStampedModel):
    ITEM_TYPES = [("board", "Board"), ("component", "Component"), ("tool", "Tool / asset"), ("printed_part", "Printed part"), ("other", "Other")]
    STATUS = [("available", "Available"), ("in_use", "In use"), ("reserved", "Reserved"), ("repair", "Needs repair"), ("retired", "Retired")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inventory_id = models.CharField(max_length=40)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_inventory_items")
    item_type = models.CharField(max_length=20, choices=ITEM_TYPES)
    board = models.ForeignKey(BoardModel, on_delete=models.PROTECT, null=True, blank=True, related_name="inventory_items")
    component = models.ForeignKey(ComponentModel, on_delete=models.PROTECT, null=True, blank=True, related_name="inventory_items")
    custom_name = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    status = models.CharField(max_length=20, choices=STATUS, default="available")
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="inventory_items")
    location = models.CharField(max_length=255, blank=True)
    serial_number = models.CharField(max_length=255, blank=True)
    purchase_price = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    currency = models.CharField(max_length=3, default="GBP")
    supplier = models.CharField(max_length=255, blank=True)
    purchase_url = models.URLField(blank=True)
    purchased_on = models.DateField(blank=True, null=True)
    image = models.ImageField(upload_to="inventory/", storage=private_storage, blank=True, null=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["inventory_id"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "inventory_id"], name="uniq_inventory_id_per_owner"),
        ]

    def clean(self):
        if self.project_id and self.owner_id and self.project.owner_id != self.owner_id:
            raise ValidationError({"project": "Selected project belongs to a different user."})
        if self.item_type == "board" and not self.board:
            raise ValidationError({"board": "A board inventory item must reference a board model."})
        if self.item_type == "component" and not self.component:
            raise ValidationError({"component": "A component inventory item must reference a component model."})

    @property
    def display_name(self):
        return self.custom_name or (str(self.board) if self.board else str(self.component) if self.component else self.inventory_id)

    def __str__(self):
        return f"{self.inventory_id} — {self.display_name}"


class InventoryHistory(TimeStampedModel):
    EVENT_TYPES = [
        ("created", "Added to inventory"),
        ("updated", "Updated"),
        ("assigned", "Assigned to project"),
        ("unassigned", "Removed from project"),
        ("status", "Status changed"),
        ("location", "Location changed"),
        ("bom_allocated", "Allocated to BOM"),
        ("bom_released", "Released from BOM"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.CASCADE, related_name="history"
    )
    event_type = models.CharField(max_length=20, choices=EVENT_TYPES, default="updated")
    summary = models.CharField(max_length=500)
    changes = models.JSONField(default=dict, blank=True)
    project = models.ForeignKey(
        Project, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="inventory_history"
    )
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="makervault_inventory_changes"
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.inventory_item.inventory_id} — {self.summary}"


class BOMItem(TimeStampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="bom_items")
    board = models.ForeignKey(BoardModel, on_delete=models.SET_NULL, null=True, blank=True, related_name="bom_items")
    component = models.ForeignKey(ComponentModel, on_delete=models.SET_NULL, null=True, blank=True, related_name="bom_items")
    custom_name = models.CharField(max_length=255, blank=True)
    quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    unit = models.CharField(max_length=40, default="item")
    unit_cost = models.DecimalField(max_digits=12, decimal_places=4, blank=True, null=True)
    currency = models.CharField(max_length=3, default="GBP")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="bom_item_quantity_positive"),
        ]

    def clean(self):
        if self.board_id and self.component_id:
            raise ValidationError("A BOM item can reference a board or component, not both.")
        if not self.board_id and not self.component_id and not self.custom_name.strip():
            raise ValidationError({"custom_name": "Enter a name for a custom BOM item."})
        if not self.unit.strip():
            raise ValidationError({"unit": "Unit cannot be blank."})

    @property
    def display_name(self):
        return self.custom_name or str(self.component or self.board or "BOM item")

    def __str__(self):
        return self.display_name


class BOMAllocation(TimeStampedModel):
    bom_item = models.ForeignKey(BOMItem, on_delete=models.CASCADE, related_name="allocations")
    inventory_item = models.ForeignKey(
        InventoryItem, on_delete=models.PROTECT, related_name="bom_allocations"
    )
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    notes = models.TextField(blank=True)
    allocated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="makervault_bom_allocations"
    )

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["bom_item", "inventory_item"],
                name="unique_bom_inventory_allocation",
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gt=0),
                name="bom_allocation_quantity_positive",
            ),
        ]

    def clean(self):
        if self.quantity is not None and self.quantity <= 0:
            raise ValidationError({"quantity": "Allocation quantity must be greater than zero."})
        if self.bom_item_id and self.inventory_item_id:
            if self.inventory_item.owner_id != self.bom_item.project.owner_id:
                raise ValidationError({"inventory_item": "This inventory item belongs to a different user."})
            if self.bom_item.board_id and self.inventory_item.board_id != self.bom_item.board_id:
                raise ValidationError({"inventory_item": "This inventory item does not match the BOM board."})
            if self.bom_item.component_id and self.inventory_item.component_id != self.bom_item.component_id:
                raise ValidationError({"inventory_item": "This inventory item does not match the BOM component."})
            if self.inventory_item.project_id and self.inventory_item.project_id != self.bom_item.project_id:
                raise ValidationError({"inventory_item": "This inventory item is assigned to a different project."})
            if self.inventory_item.status in {"repair", "retired"}:
                raise ValidationError({"inventory_item": "Repair or retired inventory cannot be allocated."})

    def __str__(self):
        return f"{self.bom_item} ← {self.inventory_item} ({self.quantity})"


class FileAsset(TimeStampedModel):
    CATEGORIES = [("image", "Image"), ("wiring", "Wiring / schematic"), ("firmware", "Firmware"), ("source", "Source code"), ("binary", "Executable / binary"), ("document", "Document"), ("cad", "CAD"), ("mesh", "STL / mesh"), ("slicer", "3MF / slicer project"), ("gcode", "G-code"), ("pcb", "PCB"), ("archive", "Archive"), ("other", "Other")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_file_assets")
    category = models.CharField(max_length=20, choices=CATEGORIES, default="other")
    file = models.FileField(upload_to="files/%Y/%m/", storage=private_storage, validators=[validate_maker_file])
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True, related_name="files")
    board = models.ForeignKey(BoardModel, on_delete=models.SET_NULL, null=True, blank=True, related_name="files")
    component = models.ForeignKey(ComponentModel, on_delete=models.SET_NULL, null=True, blank=True, related_name="files")
    version = models.CharField(max_length=80, blank=True)
    sha256 = models.CharField(max_length=64, blank=True, db_index=True)
    description = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    supersedes = models.OneToOneField(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="superseded_by",
    )

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        if self.category == "gcode" and (self.metadata or {}).get("extension") != ".gcode":
            raise ValidationError({"category": "Only plain-text .gcode files can use the G-code category."})
        if self.project_id and self.owner_id and self.project.owner_id != self.owner_id:
            raise ValidationError({"project": "Selected project belongs to a different user."})
        if self.supersedes_id and self.owner_id and self.supersedes.owner_id != self.owner_id:
            raise ValidationError({"supersedes": "A file revision cannot supersede another user's file."})

    def __str__(self):
        return self.name


class RepositoryLink(TimeStampedModel):
    PROVIDERS = [("github", "GitHub"), ("gitlab", "GitLab"), ("local", "Local"), ("other", "Other")]
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="repositories")
    provider = models.CharField(max_length=20, choices=PROVIDERS, default="other")
    name = models.CharField(max_length=255)
    url = models.URLField(blank=True)
    local_path = models.CharField(max_length=500, blank=True)
    default_branch = models.CharField(max_length=120, blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    def __str__(self):
        return self.name


class FilamentManufacturer(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, unique=True)
    website = models.URLField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="unique_filament_manufacturer_casefold")]

    def __str__(self):
        return self.name


class PrinterManufacturer(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200, unique=True)
    website = models.URLField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class PrintingLocation(TimeStampedModel):
    KINDS = [
        ("room", "Room / area"),
        ("shelf", "Shelf"),
        ("drybox", "Dry box"),
        ("storage", "Storage"),
        ("workshop", "Workshop"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=200)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_printing_locations")
    kind = models.CharField(max_length=20, choices=KINDS, default="storage")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "name"], name="uniq_print_location_per_owner"),
        ]

    def __str__(self):
        return self.name


class PrintingIntegrationSetting(TimeStampedModel):
    PROVIDERS = [
        ("spoolman", "Spoolman"),
        ("simplyprint", "SimplyPrint"),
        ("creality_cfs", "Creality CFS"),
        ("homeassistant", "Home Assistant · printer power"),
        ("bambu_ams", "Bambu Lab / AMS"),
        ("prusalink", "PrusaLink"),
        ("anycubic_ace", "Anycubic LAN / ACE"),
        ("flashforge_station", "FlashForge local / material station"),
        ("elegoo", "Elegoo / Moonraker"),
        ("qidi", "QIDI / Moonraker"),
        ("sovol", "Sovol / Moonraker"),
        ("snapmaker", "Snapmaker U1 / Moonraker"),
        ("voron", "Voron / Moonraker"),
    ]
    SYNC_DIRECTIONS = [
        ("import", "External → MakerVault"),
        ("export", "MakerVault → external"),
        ("bidirectional", "Bidirectional"),
    ]
    STATUSES = [
        ("disabled", "Disabled"),
        ("not_configured", "Not configured"),
        ("ready", "Ready"),
        ("connected", "Connected"),
        ("disconnected", "Disconnected"),
        ("error", "Error"),
        ("experimental", "Experimental"),
        ("planned", "Planned"),
    ]

    provider = models.CharField(max_length=30, choices=PROVIDERS)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_printing_integrations")
    enabled = models.BooleanField(default=False)
    endpoint_url = models.CharField(max_length=500, blank=True)
    sync_direction = models.CharField(max_length=20, choices=SYNC_DIRECTIONS, default="import")
    status = models.CharField(max_length=24, choices=STATUSES, default="not_configured")
    last_checked_at = models.DateTimeField(blank=True, null=True)
    auto_sync = models.BooleanField(default=False)
    sync_interval_minutes = models.PositiveIntegerField(default=15)
    last_sync_at = models.DateTimeField(blank=True, null=True)
    next_sync_at = models.DateTimeField(blank=True, null=True)
    last_sync_triggered_by = models.CharField(max_length=120, blank=True)
    last_sync_result = models.JSONField(default=dict, blank=True)
    last_error = models.TextField(blank=True)
    config = models.JSONField(default=dict, blank=True)
    auth_method = models.CharField(max_length=12, default="none", choices=[
        ("none", "None"), ("bearer", "API key / Bearer token"),
        ("password", "Username and password"), ("oauth", "OIDC / OAuth 2.0"),
    ])
    auth_options = models.JSONField(default=dict, blank=True)
    auth_secret = models.TextField(blank=True, default="", editable=False)

    def clean(self):
        super().clean()
        if self.sync_interval_minutes < 1 or self.sync_interval_minutes > 1440:
            raise ValidationError({"sync_interval_minutes": "Sync interval must be between 1 and 1440 minutes."})

    class Meta:
        ordering = ["provider"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "provider"], name="uniq_print_integration_per_owner"),
        ]

    def __str__(self):
        return self.get_provider_display()


class PrinterCatalogModel(TimeStampedModel):
    MULTI_MATERIAL_SYSTEMS = [
        ("", "None / unknown"),
        ("creality_cfs", "Creality CFS"),
        ("bambu_ams", "Bambu Lab AMS"),
        ("anycubic_ace", "Anycubic ACE / ACE Pro"),
        ("flashforge_station", "FlashForge material station"),
        ("prusa_mmu", "Prusa MMU"),
        ("elegoo", "Elegoo multi-material"),
        ("qidi", "QIDI multi-material"),
        ("sovol", "Sovol multi-material / toolchanger"),
        ("snapmaker", "Snapmaker multi-material"),
        ("voron", "Voron community multi-material / toolchanger"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manufacturer = models.ForeignKey(
        PrinterManufacturer, on_delete=models.CASCADE, related_name="models"
    )
    name = models.CharField(max_length=255)
    build_volume_x_mm = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    build_volume_y_mm = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    build_volume_z_mm = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    nozzle_mm = models.DecimalField(max_digits=5, decimal_places=2, default=0.4)
    filament_diameter_mm = models.DecimalField(max_digits=5, decimal_places=2, default=1.75)
    max_nozzle_temp_c = models.SmallIntegerField(blank=True, null=True)
    max_bed_temp_c = models.SmallIntegerField(blank=True, null=True)
    enclosed = models.BooleanField(blank=True, null=True, default=None)
    multi_material_system = models.CharField(
        max_length=30, choices=MULTI_MATERIAL_SYSTEMS, blank=True
    )
    max_multi_material_units = models.PositiveSmallIntegerField(blank=True, null=True)
    features = models.JSONField(default=dict, blank=True)
    image = models.ImageField(upload_to="printers/catalog/", blank=True, null=True)
    image_metadata = models.JSONField(default=dict, blank=True)
    image_multi_material = models.ImageField(
        upload_to="printers/catalog/multi-material/", blank=True, null=True
    )
    image_multi_material_metadata = models.JSONField(default=dict, blank=True)
    source_url = models.URLField(blank=True)

    class Meta:
        ordering = ["manufacturer__name", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["manufacturer", "name"],
                name="unique_printer_catalogue_model",
            ),
        ]

    def __str__(self):
        return f"{self.manufacturer} {self.name}"


class FilamentProduct(TimeStampedModel):
    TRANSPARENCY = [
        ("opaque", "Opaque"),
        ("translucent", "Translucent"),
        ("transparent", "Transparent"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    manufacturer = models.ForeignKey(Manufacturer, on_delete=models.SET_NULL, null=True, blank=True, related_name="filaments")
    filament_manufacturer = models.ForeignKey(
        FilamentManufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="filaments"
    )
    source = models.ForeignKey(CatalogSource, on_delete=models.SET_NULL, null=True, blank=True, related_name="filaments")
    name = models.CharField(max_length=255)
    material = models.CharField(max_length=80)
    color_name = models.CharField(max_length=120, blank=True)
    color_hex = models.CharField(max_length=9, blank=True)
    color_hexes = models.JSONField(default=list, blank=True)
    transparency = models.CharField(max_length=16, choices=TRANSPARENCY, default="opaque")
    multi_color_direction = models.CharField(max_length=24, blank=True)
    finish = models.CharField(max_length=40, blank=True)
    pattern = models.CharField(max_length=40, blank=True)
    glow = models.BooleanField(default=False)
    diameter_mm = models.DecimalField(max_digits=5, decimal_places=2, default=1.75)
    density_g_cm3 = models.DecimalField(max_digits=6, decimal_places=3, blank=True, null=True)
    nominal_weight_g = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    empty_spool_weight_g = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    nozzle_temp_min_c = models.SmallIntegerField(blank=True, null=True)
    nozzle_temp_max_c = models.SmallIntegerField(blank=True, null=True)
    bed_temp_min_c = models.SmallIntegerField(blank=True, null=True)
    bed_temp_max_c = models.SmallIntegerField(blank=True, null=True)
    drying_temp_c = models.SmallIntegerField(blank=True, null=True)
    drying_time_hours = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    image = models.ImageField(upload_to="filament/catalog/", blank=True, null=True)
    image_metadata = models.JSONField(default=dict, blank=True)
    profile_data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["filament_manufacturer__name", "name", "color_name"]

    def __str__(self):
        maker = self.filament_manufacturer or self.manufacturer
        return " ".join(filter(None, [str(maker) if maker else "", self.name, self.color_name])).strip()


class Spool(TimeStampedModel):
    STATUS = [("sealed", "Sealed"), ("open", "Open"), ("drying", "Drying"), ("empty", "Empty"), ("retired", "Retired")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    spool_id = models.CharField(max_length=40)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_spools")
    rfid_uid = models.CharField(max_length=255, blank=True, default="", db_index=True)
    rfid_uid_secondary = models.CharField(max_length=255, blank=True, default="", db_index=True)
    filament = models.ForeignKey(FilamentProduct, on_delete=models.PROTECT, related_name="spools")
    initial_weight_g = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    remaining_weight_g = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    purchase_cost = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    currency = models.CharField(max_length=3, default="GBP")
    location = models.CharField(max_length=255, blank=True)
    storage_location = models.ForeignKey(
        PrintingLocation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="spools"
    )
    assigned_printer = models.ForeignKey(
        "Printer", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="assigned_spools"
    )
    status = models.CharField(max_length=20, choices=STATUS, default="sealed")
    opened_on = models.DateField(blank=True, null=True)
    last_dried_at = models.DateTimeField(blank=True, null=True)
    external_spool_id = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["spool_id"]
        constraints = [
            models.UniqueConstraint(fields=["owner", "spool_id"], name="uniq_spool_id_per_owner"),
            models.UniqueConstraint(
                fields=["rfid_uid"],
                condition=~models.Q(rfid_uid=""),
                name="unique_nonblank_spool_rfid_uid",
            ),
            models.UniqueConstraint(fields=["rfid_uid_secondary"], condition=~models.Q(rfid_uid_secondary=""), name="uniq_nonblank_spool_rfid_second"),
        ]

    def clean(self):
        super().clean()
        self.rfid_uid = str(self.rfid_uid or "").strip().upper()
        self.rfid_uid_secondary = str(self.rfid_uid_secondary or "").strip().upper()
        if self.rfid_uid and self.rfid_uid == self.rfid_uid_secondary:
            raise ValidationError({"rfid_uid_secondary": "The two tag IDs must be different."})
        if self.storage_location_id and self.owner_id and self.storage_location.owner_id != self.owner_id:
            raise ValidationError({"storage_location": "Selected location belongs to a different user."})
        if self.assigned_printer_id and self.owner_id and self.assigned_printer.owner_id != self.owner_id:
            raise ValidationError({"assigned_printer": "Selected printer belongs to a different user."})
        if self.storage_location_id and self.assigned_printer_id:
            raise ValidationError("A spool can be stored at a location or assigned to a printer, not both.")

    def save(self, *args, **kwargs):
        self.rfid_uid = str(self.rfid_uid or "").strip().upper()
        self.rfid_uid_secondary = str(self.rfid_uid_secondary or "").strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.spool_id} — {self.filament}"




class ReusableSpoolCatalogEntry(TimeStampedModel):
    """Shared, source-backed reference design, independent of users' physical reels."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    key = models.SlugField(max_length=120, unique=True)
    manufacturer = models.CharField(max_length=120)
    name = models.CharField(max_length=200)
    design_type = models.CharField(max_length=20, choices=[("manufacturer", "Manufacturer-made"), ("printed", "3D printed")])
    material = models.CharField(max_length=80, blank=True)
    description = models.TextField(blank=True)
    source_url = models.URLField(blank=True)
    image_url = models.URLField(blank=True)
    image = models.ImageField(upload_to="catalogue/reusable-spools/", blank=True, null=True)
    image_metadata = models.JSONField(default=dict, blank=True)
    nominal_tare_g = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    max_dryer_temp_c = models.PositiveSmallIntegerField(blank=True, null=True)
    temperature_source = models.URLField(blank=True)
    outer_diameter_mm = models.DecimalField(max_digits=7, decimal_places=2, blank=True, null=True)
    width_mm = models.DecimalField(max_digits=7, decimal_places=2, blank=True, null=True)
    hub_diameter_mm = models.DecimalField(max_digits=7, decimal_places=2, blank=True, null=True)
    capacity_g = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    verified = models.BooleanField(default=False)
    provenance = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["manufacturer", "name"]

    def __str__(self):
        return f"{self.manufacturer} — {self.name}"


class ReusableSpoolCatalogueSuggestion(TimeStampedModel):
    id = models.BigAutoField(primary_key=True)
    target_entry = models.ForeignKey("ReusableSpoolCatalogEntry", on_delete=models.CASCADE, blank=True, null=True, related_name="correction_suggestions")
    """User-proposed hardware reference, held for explicit review before publication."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    manufacturer = models.CharField(max_length=120)
    name = models.CharField(max_length=200)
    design_type = models.CharField(max_length=20, choices=[("manufacturer", "Manufacturer-made"), ("printed", "3D printed")])
    source_url = models.URLField(max_length=500)
    proposed_specs = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=20, default="pending", choices=[("pending", "Pending"), ("approved", "Approved"), ("rejected", "Rejected")])
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    review_note = models.TextField(blank=True)


class ReusableSpoolCatalogImageOverride(TimeStampedModel):
    """Personal picture of shared hardware, never modifies the reference entry."""
    id = models.BigAutoField(primary_key=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    catalog_entry = models.ForeignKey("ReusableSpoolCatalogEntry", on_delete=models.CASCADE)
    image = models.ImageField(upload_to="catalogue/reusable-spools/personal-catalogue/")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["owner", "catalog_entry"], name="unique_owned_spool_catalogue_image")]


class ReusableSpoolDesign(TimeStampedModel):
    """Reference design for an empty, refillable spool (not filament stock)."""
    TYPES = [("manufacturer", "Manufacturer-made"), ("printed", "3D printed")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reusable_spool_designs")
    catalog_entry = models.ForeignKey(ReusableSpoolCatalogEntry, on_delete=models.SET_NULL, blank=True, null=True, related_name="personal_designs")
    name = models.CharField(max_length=200)
    manufacturer = models.CharField(max_length=120, blank=True)
    design_type = models.CharField(max_length=20, choices=TYPES, default="printed")
    description = models.TextField(blank=True)
    source_url = models.URLField(blank=True)
    material = models.CharField(max_length=80, blank=True)
    nominal_tare_g = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    max_dryer_temp_c = models.PositiveSmallIntegerField(blank=True, null=True)
    temperature_source = models.CharField(max_length=255, blank=True)
    outer_diameter_mm = models.DecimalField(max_digits=7, decimal_places=2, blank=True, null=True)
    width_mm = models.DecimalField(max_digits=7, decimal_places=2, blank=True, null=True)
    hub_diameter_mm = models.DecimalField(max_digits=7, decimal_places=2, blank=True, null=True)
    capacity_g = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    model_3d = models.ForeignKey("Model3D", on_delete=models.SET_NULL, blank=True, null=True, related_name="reusable_spool_designs")
    image = models.ImageField(upload_to="catalogue/reusable-spools/personal-designs/", blank=True, null=True)

    class Meta:
        ordering = ["name", "created_at"]

    def clean(self):
        super().clean()
        if self.model_3d_id and self.owner_id and self.model_3d.owner_id != self.owner_id:
            raise ValidationError({"model_3d": "Choose a model from your own library."})
        for field in ("nominal_tare_g", "outer_diameter_mm", "width_mm", "hub_diameter_mm", "capacity_g"):
            value = getattr(self, field)
            if value is not None and value <= 0:
                raise ValidationError({field: "Enter a positive value."})
        if self.max_dryer_temp_c is not None and not self.temperature_source.strip():
            raise ValidationError({"temperature_source": "Record the source of the verified temperature rating."})

    def __str__(self):
        return self.name


class ReusableSpool(TimeStampedModel):
    """One owned empty spool/reel that may carry a changing filament refill."""
    CONDITION = [("usable", "Usable"), ("damaged", "Damaged"), ("retired", "Retired")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reusable_spools")
    design = models.ForeignKey(ReusableSpoolDesign, on_delete=models.PROTECT, related_name="owned_spools")
    code = models.CharField(max_length=40)
    measured_tare_g = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    color_name = models.CharField(max_length=80, blank=True)
    color_hex = models.CharField(max_length=7, blank=True)
    material_override = models.CharField(max_length=80, blank=True)
    condition = models.CharField(max_length=20, choices=CONDITION, default="usable")
    storage_location = models.ForeignKey(PrintingLocation, on_delete=models.SET_NULL, blank=True, null=True, related_name="reusable_spools")
    filament_spool = models.OneToOneField(Spool, on_delete=models.SET_NULL, blank=True, null=True, related_name="reusable_reel")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["code"]
        constraints = [models.UniqueConstraint(fields=["owner", "code"], name="uniq_reusable_spool_code_per_owner")]

    @property
    def effective_tare_g(self):
        return self.measured_tare_g if self.measured_tare_g is not None else self.design.nominal_tare_g

    def clean(self):
        super().clean()
        if self.owner_id and self.design_id and self.design.owner_id != self.owner_id:
            raise ValidationError({"design": "The design belongs to another user."})
        if self.owner_id and self.storage_location_id and self.storage_location.owner_id != self.owner_id:
            raise ValidationError({"storage_location": "The location belongs to another user."})
        if self.owner_id and self.filament_spool_id and self.filament_spool.owner_id != self.owner_id:
            raise ValidationError({"filament_spool": "The filament spool belongs to another user."})
        if self.measured_tare_g is not None and self.measured_tare_g <= 0:
            raise ValidationError({"measured_tare_g": "Enter a positive tare weight."})

    def __str__(self):
        return self.code


class ReusableSpoolAssignmentEvent(TimeStampedModel):
    """Historical filament assignments, even if the filament stock is later deleted."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reusable_spool_assignment_events")
    reel = models.ForeignKey(ReusableSpool, on_delete=models.CASCADE, related_name="assignment_events")
    previous_filament_spool_id = models.UUIDField(blank=True, null=True)
    new_filament_spool_id = models.UUIDField(blank=True, null=True)
    previous_spool_code = models.CharField(max_length=40, blank=True)
    new_spool_code = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reel.code}: {self.previous_spool_code or 'empty'} → {self.new_spool_code or 'empty'}"


class ExternalSpoolLink(TimeStampedModel):
    PROVIDERS = [
        ("spoolman", "Spoolman"),
        ("simplyprint", "SimplyPrint"),
        ("other", "Other"),
    ]
    SYNC_DIRECTIONS = [
        ("import", "External → MakerVault"),
        ("export", "MakerVault → external"),
        ("bidirectional", "Bidirectional"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    spool = models.ForeignKey(Spool, on_delete=models.CASCADE, related_name="external_links")
    provider = models.CharField(max_length=30, choices=PROVIDERS)
    external_id = models.CharField(max_length=255)
    external_url = models.URLField(blank=True)
    sync_direction = models.CharField(max_length=20, choices=SYNC_DIRECTIONS, default="import")
    last_synced_at = models.DateTimeField(blank=True, null=True)
    sync_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["provider", "external_id"]
        constraints = [
            models.UniqueConstraint(fields=["spool", "provider"], name="unique_spool_provider_link"),
        ]

    def __str__(self):
        return f"{self.get_provider_display()} {self.external_id} → {self.spool.spool_id}"


class ExternalPrinterLink(TimeStampedModel):
    PROVIDERS = [
        ("simplyprint", "SimplyPrint"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    printer = models.ForeignKey("Printer", on_delete=models.CASCADE, related_name="external_links")
    provider = models.CharField(max_length=30, choices=PROVIDERS)
    external_id = models.CharField(max_length=255)
    external_url = models.URLField(blank=True)
    last_synced_at = models.DateTimeField(blank=True, null=True)
    sync_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["provider", "external_id"]
        constraints = [
            models.UniqueConstraint(
                fields=["printer", "provider"],
                name="unique_printer_provider_link",
            ),
        ]

    def __str__(self):
        return f"{self.get_provider_display()} {self.external_id} → {self.printer.name}"


class Printer(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_printers")
    manufacturer = models.ForeignKey(Manufacturer, on_delete=models.SET_NULL, null=True, blank=True, related_name="printers")
    printer_manufacturer = models.ForeignKey(
        PrinterManufacturer, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="printers"
    )
    catalog_model = models.ForeignKey(
        PrinterCatalogModel, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="owned_printers"
    )
    model = models.CharField(max_length=255)
    serial_number = models.CharField(max_length=255, blank=True)
    location = models.CharField(max_length=255, blank=True)
    printing_location = models.ForeignKey(
        PrintingLocation, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="printers"
    )
    is_active = models.BooleanField(default=True)
    multi_material_installed = models.BooleanField(default=False)
    connection_host = models.CharField(max_length=255, blank=True)
    build_volume_x_mm = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    build_volume_y_mm = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    build_volume_z_mm = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    nozzle_mm = models.DecimalField(max_digits=5, decimal_places=2, default=0.4)
    profile_data = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def clean(self):
        if self.printing_location_id and self.owner_id and self.printing_location.owner_id != self.owner_id:
            raise ValidationError({"printing_location": "Selected location belongs to a different user."})

    def __str__(self):
        return self.name


class PrinterConnection(TimeStampedModel):
    """Provider-neutral live connection attached to one physical printer."""

    ADAPTERS = [
        ("moonraker", "Moonraker / Klipper"),
        ("octoprint", "OctoPrint"),
        ("creality_local", "Creality local"),
        ("simplyprint", "SimplyPrint"),
        ("bambu_local", "Bambu Lab local"),
        ("anycubic", "Anycubic"),
        ("flashforge", "FlashForge"),
        ("prusa", "Prusa"),
        ("elegoo", "Elegoo"),
        ("qidi", "QIDI"),
        ("sovol", "Sovol"),
        ("snapmaker", "Snapmaker"),
        ("voron", "Voron"),
        ("other", "Other / custom"),
    ]
    STATUSES = [
        ("not_configured", "Not configured"),
        ("disabled", "Disabled"),
        ("connecting", "Connecting"),
        ("connected", "Connected"),
        ("disconnected", "Disconnected"),
        ("error", "Error"),
        ("experimental", "Experimental"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    printer = models.ForeignKey(
        Printer,
        on_delete=models.CASCADE,
        related_name="live_connections",
    )
    adapter = models.CharField(max_length=40, choices=ADAPTERS)
    enabled = models.BooleanField(default=True)
    controls_enabled = models.BooleanField(default=False)
    endpoint_url = models.CharField(max_length=500, blank=True)
    poll_interval_seconds = models.PositiveSmallIntegerField(default=30)
    status = models.CharField(max_length=24, choices=STATUSES, default="not_configured")
    capabilities = models.JSONField(default=dict, blank=True)
    last_snapshot = models.JSONField(default=dict, blank=True)
    last_checked_at = models.DateTimeField(blank=True, null=True)
    last_seen_at = models.DateTimeField(blank=True, null=True)
    last_error = models.TextField(blank=True)
    config = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["printer__name", "adapter"]
        constraints = [
            models.UniqueConstraint(
                fields=["printer", "adapter"],
                name="unique_printer_live_adapter",
            ),
        ]

    def clean(self):
        super().clean()
        if self.poll_interval_seconds < 10 or self.poll_interval_seconds > 3600:
            raise ValidationError({
                "poll_interval_seconds": "Polling interval must be between 10 and 3600 seconds."
            })

    def __str__(self):
        return f"{self.printer} · {self.get_adapter_display()}"


class PrinterMaterialDatabaseSnapshot(TimeStampedModel):
    """Read-only copy of a printer's saved material database.

    Kept separate from live printer connection configuration so telemetry
    polling does not repeatedly load the (potentially large) catalogue.
    """
    connection = models.OneToOneField(
        PrinterConnection, on_delete=models.CASCADE,
        related_name="material_database_copy",
    )
    payload = models.JSONField(default=dict)
    synced_at = models.DateTimeField()
    byte_size = models.PositiveIntegerField(default=0)


class PrinterControlRequest(TimeStampedModel):
    """Persistent command receipt prevents resending an uncertain request."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(PrinterConnection, on_delete=models.CASCADE, related_name="control_requests")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    action = models.CharField(max_length=10, choices=[("pause", "Pause"), ("resume", "Resume"), ("cancel", "Cancel")])
    expected_job = models.CharField(max_length=64)
    status = models.CharField(max_length=12, default="pending", choices=[("pending", "Pending"), ("sent", "Sent"), ("rejected", "Rejected"), ("unknown", "Unknown")])
    message = models.TextField(blank=True)


class PrinterGcodeSubmission(TimeStampedModel):
    """One-shot journal for potentially irreversible remote print operations."""

    STATES = [
        ("pending", "Pending"),
        ("uploaded", "Uploaded"),
        ("started", "Start requested"),
        ("rejected", "Rejected"),
        ("unknown", "Outcome unknown"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    connection = models.ForeignKey(
        PrinterConnection, on_delete=models.CASCADE, related_name="gcode_submissions"
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="gcode_submissions"
    )
    file_asset = models.ForeignKey(
        FileAsset, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="printer_submissions"
    )
    source = models.CharField(max_length=20)
    action = models.CharField(max_length=12)
    original_path = models.CharField(max_length=512, blank=True)
    remote_path = models.CharField(max_length=512, blank=True)
    file_sha256 = models.CharField(max_length=64, blank=True)
    # Exact scoped CFS mapping authorised for this one-shot submission.
    # Persist before dispatch; never overwrite when start outcome is unknown.
    cfs_mapping_audit = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=12, choices=STATES, default="pending")
    message = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]




class SlicerProfile(TimeStampedModel):
    """A preserved engine-native preset, never executed or trusted on import."""

    KINDS = [("printer", "Printer"), ("filament", "Filament"), ("process", "Process")]
    STATES = [("candidate", "Not verified"), ("verified", "Verified for worker")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="slicer_profiles"
    )
    engine = models.CharField(max_length=32)
    engine_version = models.CharField(max_length=80)
    kind = models.CharField(max_length=16, choices=KINDS)
    name = models.CharField(max_length=200)
    file_asset = models.ForeignKey(
        FileAsset, on_delete=models.PROTECT, related_name="slicer_profile_links"
    )
    content_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=STATES, default="candidate")
    is_default = models.BooleanField(default=False, db_index=True)
    provenance = models.CharField(max_length=200, blank=True)
    source_scope = models.CharField(max_length=200, blank=True, default="", db_index=True)
    verification_evidence = models.JSONField(default=dict, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["engine", "kind", "name", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["owner", "engine", "engine_version", "kind", "name", "source_scope"],
                name="unique_slicer_profile_identity",
            ),
            models.UniqueConstraint(
                fields=["owner", "engine", "engine_version", "kind"],
                condition=models.Q(is_default=True),
                name="unique_slicer_profile_default",
            ),
        ]

    def clean(self):
        if self.file_asset_id and self.owner_id and self.file_asset.owner_id != self.owner_id:
            raise ValidationError({"file_asset": "Slicer profile file belongs to another account."})
        if self.status not in dict(self.STATES):
            raise ValidationError({"status": "Unknown profile verification status."})




class SlicerMaterialProfilePreference(TimeStampedModel):
    """Durable printer/material-to-native-preset choice, independent of drafts.

    Keys describe the currently loaded material, not the physical slot
    number: moving a spool to another bay must not lose its remembered preset.
    Engine/version are isolated, and missing/stale presets cannot be applied.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    printer = models.ForeignKey(
        "Printer", on_delete=models.CASCADE, related_name="slicer_material_preferences"
    )
    material_key = models.CharField(max_length=64)
    engine = models.CharField(max_length=32)
    engine_version = models.CharField(max_length=80)
    profile = models.ForeignKey(
        "SlicerProfile", on_delete=models.CASCADE, related_name="material_preferences"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["printer", "material_key", "engine", "engine_version"],
                name="unique_slicer_material_preference",
            ),
        ]


class CuraRuntimeGate(models.Model):
    """One gate per exact Cura version; a non-null token fences admission."""

    version = models.CharField(max_length=11, primary_key=True)
    removal_token = models.UUIDField(null=True, editable=False)
    removal_receipt = models.CharField(max_length=64, null=True, editable=False)

    class Meta:
        # Retain any legacy token-only fence rather than inventing a receipt
        # or making an uncertain runtime available during a migration.
        constraints = [
            models.CheckConstraint(
                condition=models.Q(removal_receipt__isnull=True) | models.Q(removal_token__isnull=False),
                name="cura_removal_receipt_requires_fence",
            ),
        ]


class SliceJob(TimeStampedModel):
    """Private slicer job specification; this model never executes anything.

    Creation stores a draft and does not start a queue worker or printer.
    Worker execution is a separately gated milestone.
    """

    STATES = [
        ("draft", "Draft"), ("queued", "Queued"), ("running", "Running"),
        ("completed", "Completed"), ("failed", "Failed"),
        ("cancelled", "Cancelled"), ("stale", "Stale"),
    ]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="slicing_jobs"
    )
    input_asset = models.ForeignKey(
        FileAsset, on_delete=models.PROTECT, related_name="slice_inputs"
    )
    printer_profile = models.ForeignKey(
        "SlicerProfile", on_delete=models.PROTECT, null=True, blank=True,
        related_name="printer_slice_jobs"
    )
    filament_profile = models.ForeignKey(
        "SlicerProfile", on_delete=models.PROTECT, null=True, blank=True,
        related_name="filament_slice_jobs"
    )
    process_profile = models.ForeignKey(
        "SlicerProfile", on_delete=models.PROTECT, null=True, blank=True,
        related_name="process_slice_jobs"
    )
    output_asset = models.ForeignKey(
        FileAsset, on_delete=models.SET_NULL, null=True, blank=True, related_name="slice_outputs"
    )
    printer = models.ForeignKey(
        "Printer", on_delete=models.PROTECT, related_name="slice_jobs"
    )
    spool = models.ForeignKey(
        "Spool", on_delete=models.PROTECT, null=True, blank=True, related_name="slice_jobs"
    )
    engine = models.CharField(max_length=32)
    engine_version = models.CharField(max_length=80)
    printer_preset = models.CharField(max_length=200)
    filament_preset = models.CharField(max_length=200)
    process_preset = models.CharField(max_length=200)
    nozzle_mm = models.DecimalField(max_digits=5, decimal_places=2)
    plate = models.CharField(max_length=80, default="default")
    settings = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=16, choices=STATES, default="draft", db_index=True)
    progress = models.PositiveSmallIntegerField(default=0)
    message = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["owner", "status"], name="slice_owner_status_idx")]

    def clean(self):
        if self.input_asset_id and self.owner_id and self.input_asset.owner_id != self.owner_id:
            raise ValidationError({"input_asset": "Input asset must belong to the job owner."})
        if self.output_asset_id and self.owner_id and self.output_asset.owner_id != self.owner_id:
            raise ValidationError({"output_asset": "Output asset must belong to the job owner."})
        if self.printer_id and self.owner_id and self.printer.owner_id != self.owner_id:
            raise ValidationError({"printer": "Printer must belong to the job owner."})
        if self.spool_id and self.owner_id and self.spool.owner_id != self.owner_id:
            raise ValidationError({"spool": "Spool must belong to the job owner."})
        if self.input_asset_id and self.input_asset.category not in {"mesh", "slicer"}:
            raise ValidationError({"input_asset": "Select a model or slicer project file."})
        for kind in ("printer", "filament", "process"):
            profile = getattr(self, f"{kind}_profile", None)
            if profile and (
                profile.owner_id != self.owner_id
                or profile.engine != self.engine
                or profile.engine_version != self.engine_version
                or profile.kind != kind
            ):
                raise ValidationError({f"{kind}_profile": "Native slicer profile does not match this job."})
        if self.status == "draft" and self.output_asset_id:
            raise ValidationError({"output_asset": "Draft slice jobs cannot have output G-code."})



class PrinterFilamentSlot(TimeStampedModel):
    SYSTEMS = [
        ("creality_cfs", "Creality CFS"),
        ("simplyprint", "SimplyPrint"),
        ("bambu_ams", "Bambu Lab AMS"),
        ("anycubic_ace", "Anycubic ACE / ACE Pro"),
        ("flashforge_station", "FlashForge material station"),
        ("prusa_mmu", "Prusa MMU"),
        ("elegoo", "Elegoo multi-material"),
        ("qidi", "QIDI multi-material"),
        ("sovol", "Sovol multi-material / toolchanger"),
        ("snapmaker", "Snapmaker multi-material"),
        ("voron", "Voron community multi-material / toolchanger"),
        ("generic", "Generic / other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    printer = models.ForeignKey(Printer, on_delete=models.CASCADE, related_name="filament_slots")
    system = models.CharField(max_length=30, choices=SYSTEMS, default="generic")
    unit_index = models.PositiveSmallIntegerField(default=0)
    slot_index = models.PositiveSmallIntegerField(default=0)
    spool = models.ForeignKey(Spool, on_delete=models.SET_NULL, null=True, blank=True, related_name="printer_slots")
    external_ref = models.CharField(max_length=255, blank=True)
    rfid_uid = models.CharField(max_length=255, blank=True, db_index=True)
    material = models.CharField(max_length=80, blank=True)
    color_name = models.CharField(max_length=120, blank=True)
    color_hex = models.CharField(max_length=9, blank=True)
    remaining_weight_g = models.DecimalField(max_digits=10, decimal_places=2, blank=True, null=True)
    is_loaded = models.BooleanField(default=True)
    last_seen_at = models.DateTimeField(blank=True, null=True)
    metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["printer__name", "system", "unit_index", "slot_index"]
        constraints = [
            models.UniqueConstraint(
                fields=["printer", "system", "unit_index", "slot_index"],
                name="unique_printer_filament_slot",
            ),
        ]

    def clean(self):
        if self.spool_id and self.spool.owner_id != self.printer.owner_id:
            raise ValidationError({"spool": "Selected spool belongs to a different user."})

    def __str__(self):
        return f"{self.printer} · {self.get_system_display()} {self.unit_index}:{self.slot_index}"


class Model3D(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_models_3d")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True, related_name="models_3d")
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    source_url = models.URLField(blank=True)
    license = models.CharField(max_length=120, blank=True)
    tags = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["name"]

    def clean(self):
        if self.project_id and self.owner_id and self.project.owner_id != self.owner_id:
            raise ValidationError({"project": "Selected project belongs to a different user."})

    def __str__(self):
        return self.name


class ModelRevision(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    model = models.ForeignKey(Model3D, on_delete=models.CASCADE, related_name="revisions")
    version = models.CharField(max_length=80)
    notes = models.TextField(blank=True)
    source_url = models.URLField(blank=True)
    geometry_metadata = models.JSONField(default=dict, blank=True)
    slicer_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["model", "version"], name="unique_model_revision")]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.model} {self.version}"


class ModelRevisionAsset(TimeStampedModel):
    ROLES = [
        ("model", "Printable model"),
        ("slicer", "Slicer project"),
        ("gcode", "G-code toolpath"),
        ("cad", "CAD / source"),
        ("reference", "Reference"),
        ("other", "Other"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    revision = models.ForeignKey(ModelRevision, on_delete=models.CASCADE, related_name="assets")
    file_asset = models.ForeignKey(FileAsset, on_delete=models.PROTECT, related_name="model_revisions")
    role = models.CharField(max_length=20, choices=ROLES, default="model")
    is_primary = models.BooleanField(default=False)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["role", "-is_primary", "created_at"]
        constraints = [
            models.UniqueConstraint(fields=["revision", "file_asset"], name="unique_revision_file_asset"),
        ]

    def clean(self):
        if self.file_asset_id and self.revision_id and self.file_asset.owner_id != self.revision.model.owner_id:
            raise ValidationError({"file_asset": "Selected file belongs to a different user."})
        if self.file_asset_id and self.role == "model" and self.file_asset.category not in {"mesh", "slicer", "cad"}:
            raise ValidationError({"file_asset": "Printable model assets should use a mesh, slicer or CAD file category."})
        if self.file_asset_id and self.role == "gcode" and (self.file_asset.metadata or {}).get("extension") != ".gcode":
            raise ValidationError({"file_asset": "G-code links require an uploaded .gcode file."})
        if self.file_asset_id and self.file_asset.category == "gcode" and self.role != "gcode":
            raise ValidationError({"role": "G-code files must use the G-code toolpath role."})

    def __str__(self):
        return f"{self.revision} · {self.file_asset.name}"


class ProductListing(TimeStampedModel):
    MARKETPLACES = [("amazon", "Amazon"), ("aliexpress", "AliExpress"), ("ebay", "eBay"), ("manufacturer", "Manufacturer"), ("other", "Other")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    marketplace = models.CharField(max_length=30, choices=MARKETPLACES, default="other")
    title = models.CharField(max_length=500)
    url = models.URLField(max_length=1000)
    board = models.ForeignKey(BoardModel, on_delete=models.CASCADE, null=True, blank=True, related_name="listings")
    component = models.ForeignKey(ComponentModel, on_delete=models.CASCADE, null=True, blank=True, related_name="listings")
    filament = models.ForeignKey(FilamentProduct, on_delete=models.CASCADE, null=True, blank=True, related_name="listings")
    seller = models.CharField(max_length=255, blank=True)
    price = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    currency = models.CharField(max_length=3, default="GBP")
    pack_quantity = models.DecimalField(max_digits=12, decimal_places=3, default=1)
    image_url = models.URLField(max_length=1000, blank=True)
    external_id = models.CharField(max_length=255, blank=True)
    source_data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return self.title


class PrintJob(TimeStampedModel):
    STATUS = [("planned", "Planned"), ("printing", "Printing"), ("success", "Success"), ("failed", "Failed"), ("cancelled", "Cancelled")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_print_jobs")
    model_revision = models.ForeignKey(ModelRevision, on_delete=models.SET_NULL, null=True, blank=True, related_name="prints")
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="print_jobs")
    printer = models.ForeignKey(Printer, on_delete=models.SET_NULL, null=True, blank=True, related_name="print_jobs")
    status = models.CharField(max_length=20, choices=STATUS, default="planned")
    quantity = models.PositiveIntegerField(default=1)
    currency = models.CharField(max_length=3, default="GBP")
    estimated_minutes = models.PositiveIntegerField(blank=True, null=True)
    actual_minutes = models.PositiveIntegerField(blank=True, null=True)
    layer_height_mm = models.DecimalField(max_digits=5, decimal_places=3, blank=True, null=True)
    nozzle_mm = models.DecimalField(max_digits=5, decimal_places=2, blank=True, null=True)
    slicer = models.CharField(max_length=120, blank=True)
    settings = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def clean(self):
        if self.printer_id and self.owner_id and self.printer.owner_id != self.owner_id:
            raise ValidationError({"printer": "Selected printer belongs to a different user."})
        if self.project_id and self.owner_id and self.project.owner_id != self.owner_id:
            raise ValidationError({"project": "Selected project belongs to a different user."})
        if self.model_revision_id and self.owner_id and self.model_revision.model.owner_id != self.owner_id:
            raise ValidationError({"model_revision": "Selected model revision belongs to a different user."})

    def __str__(self):
        return f"Print {self.id} ({self.get_status_display()})"


class PrintMaterialUsage(TimeStampedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    print_job = models.ForeignKey(PrintJob, on_delete=models.CASCADE, related_name="material_usages")
    spool = models.ForeignKey(Spool, on_delete=models.SET_NULL, null=True, blank=True, related_name="print_material_usages")
    filament = models.ForeignKey(FilamentProduct, on_delete=models.SET_NULL, null=True, blank=True, related_name="print_material_usages")
    printer_slot = models.ForeignKey(
        PrinterFilamentSlot,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="print_material_usages",
    )
    used_g = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    waste_g = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    material_cost = models.DecimalField(max_digits=12, decimal_places=2, blank=True, null=True)
    currency = models.CharField(max_length=3, default="GBP")
    notes = models.TextField(blank=True)
    source_metadata = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(used_g__gte=0), name="print_material_used_nonnegative"),
            models.CheckConstraint(condition=models.Q(waste_g__gte=0), name="print_material_waste_nonnegative"),
        ]

    def clean(self):
        if self.spool_id and self.spool.owner_id != self.print_job.owner_id:
            raise ValidationError({"spool": "Selected spool belongs to a different user."})
        if self.printer_slot_id and self.printer_slot.printer.owner_id != self.print_job.owner_id:
            raise ValidationError({"printer_slot": "Selected printer slot belongs to a different user."})
        if self.spool_id and self.filament_id and self.spool.filament_id != self.filament_id:
            raise ValidationError({"filament": "Selected filament does not match the selected spool."})
        if self.spool_id and not self.filament_id:
            self.filament = self.spool.filament

    def __str__(self):
        material = self.spool.spool_id if self.spool else str(self.filament or "Material")
        return f"{self.print_job} · {material}"


class PrintedPart(TimeStampedModel):
    """An explicitly retained physical part or batch; never created by telemetry."""
    STATUSES = [("available", "Available"), ("installed", "Installed / in use"), ("spare", "Spare"), ("failed", "Failed"), ("scrapped", "Scrapped"), ("retired", "Retired")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_printed_parts")
    name = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, choices=STATUSES, default="available")
    print_job = models.ForeignKey(PrintJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="printed_parts")
    model_revision = models.ForeignKey(ModelRevision, on_delete=models.SET_NULL, null=True, blank=True, related_name="printed_parts")
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="printed_parts")
    location = models.ForeignKey(PrintingLocation, on_delete=models.SET_NULL, null=True, blank=True, related_name="printed_parts")
    replaces = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replacements")
    production = models.JSONField(default=dict, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gte=1), name="printed_part_quantity_positive")]

    def clean(self):
        super().clean()
        for field in ("print_job", "model_revision", "project", "location", "replaces"):
            obj = getattr(self, field, None)
            owner_id = obj.model.owner_id if field == "model_revision" and obj else getattr(obj, "owner_id", None)
            if obj and owner_id != self.owner_id:
                raise ValidationError({field: "Selected record belongs to a different user."})
        if self.replaces_id and self.replaces_id == self.id:
            raise ValidationError({"replaces": "A part cannot replace itself."})

    def __str__(self):
        return self.name


class PrintedPartEvent(TimeStampedModel):
    part = models.ForeignKey(PrintedPart, on_delete=models.CASCADE, related_name="events")
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    changes = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at", "-id"]


class MakerTag(TimeStampedModel):
    """Physical QR/NFC/RFID identity attached to one owner-scoped MakerVault record."""

    KINDS = [
        ("qr", "QR code"),
        ("nfc", "NFC tag"),
        ("rfid", "RFID tag"),
    ]
    STATUSES = [
        ("active", "Active"),
        ("retired", "Retired"),
    ]
    TARGET_TYPES = [
        ("printed_part", "Printed part"),
        ("inventory", "Inventory item"),
        ("spool", "Spool"),
        ("reusable_spool", "Reusable spool"),
        ("printer", "Printer"),
        ("project", "Project"),
        ("location", "Storage / printing location"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="makervault_tags",
    )
    public_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    short_id = models.CharField(max_length=8, unique=True, blank=True, editable=False)
    kind = models.CharField(max_length=16, choices=KINDS, default="qr")
    code = models.CharField(max_length=255)
    label = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=16, choices=STATUSES, default="active")
    target_type = models.CharField(max_length=24, choices=TARGET_TYPES)
    target_id = models.UUIDField()
    notes = models.TextField(blank=True)
    metadata = models.JSONField(default=dict, blank=True)
    retired_at = models.DateTimeField(blank=True, null=True)

    class Meta:
        ordering = ["status", "label", "kind", "code"]
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "code"],
                name="unique_maker_tag_identity",
            ),
        ]
        indexes = [
            models.Index(fields=["owner", "target_type", "target_id"], name="maker_tag_target_idx"),
        ]

    @staticmethod
    def is_uid_like(value):
        text = str(value or "").strip()
        compact = re.sub(r"[:\-\s]", "", text)
        return bool(
            len(compact) >= 4
            and len(compact) % 2 == 0
            and re.fullmatch(r"[0-9A-Fa-f]+", compact)
        )

    @staticmethod
    def normalise_code(kind, value):
        """Normalise only identifiers whose representation is safely case-insensitive.

        NFC/RFID reader output is intentionally treated as opaque by default:
        keyboard/HID readers may emit vendor strings, EPC values or NDEF text
        where case can be meaningful. Conventional hexadecimal UIDs are
        canonicalised so common colon/dash/space formatting differences do not
        create duplicate physical identities.
        """
        text = str(value or "").strip()
        if str(kind or "").lower() not in {"nfc", "rfid"}:
            return text
        if MakerTag.is_uid_like(text):
            return re.sub(r"[:\-\s]", "", text).upper()
        return text

    def clean(self):
        super().clean()
        self.kind = str(self.kind or "").strip().lower()
        self.code = self.normalise_code(self.kind, self.code)
        if not self.code:
            raise ValidationError({"code": "Tag identity cannot be blank."})
        if self.status == "retired" and self.retired_at is None:
            # API actions stamp retired_at. Keep model validation tolerant of
            # migration/import callers that set status before timestamp.
            pass

    def save(self, *args, **kwargs):
        self.code = self.normalise_code(self.kind, self.code)
        # Existing Maker Tags retain their allocated short identity. New
        # records retry a database-enforced collision in an inner savepoint.
        if self.short_id or not self._state.adding:
            return super().save(*args, **kwargs)
        for attempt in range(10):
            self.short_id = secrets.token_hex(4).upper()
            try:
                with transaction.atomic():
                    return super().save(*args, **kwargs)
            except IntegrityError as exc:
                # Only retry the short ID collision. Other integrity failures
                # must propagate rather than being disguised.
                if "short_id" not in str(exc).lower() or attempt == 9:
                    raise

    def __str__(self):
        return self.label or f"{self.get_kind_display()} {self.code}"


class MakerTagEvent(TimeStampedModel):
    EVENT_TYPES = [
        ("created", "Created"),
        ("assigned", "Assigned"),
        ("reassigned", "Reassigned"),
        ("retired", "Retired"),
        ("reactivated", "Reactivated"),
        ("updated", "Updated"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tag = models.ForeignKey(MakerTag, on_delete=models.CASCADE, related_name="events")
    event_type = models.CharField(max_length=20, choices=EVENT_TYPES)
    summary = models.CharField(max_length=500)
    details = models.JSONField(default=dict, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="makervault_tag_events",
    )

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.tag} — {self.get_event_type_display()}"


class WiringDiagram(TimeStampedModel):
    """Owner-scoped structured wiring workspace attached to a project."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="makervault_wiring_diagrams",
    )
    project = models.ForeignKey(
        Project,
        on_delete=models.SET_NULL,
        related_name="wiring_diagrams",
        null=True,
        blank=True,
    )
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    nodes = models.JSONField(default=list, blank=True)
    connections = models.JSONField(default=list, blank=True)
    canvas = models.JSONField(default=dict, blank=True)
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["name", "-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "name"],
                name="uniq_wiring_diagram_name_per_project",
            ),
            models.UniqueConstraint(
                fields=["owner", "name"],
                condition=models.Q(project__isnull=True),
                name="uniq_standalone_wiring_name_per_owner",
            ),
        ]

    def clean(self):
        super().clean()
        if self.project_id and self.owner_id and self.project.owner_id != self.owner_id:
            raise ValidationError({"project": "Selected project belongs to a different user."})
        if not isinstance(self.nodes, list):
            raise ValidationError({"nodes": "Wiring nodes must be stored as a list."})
        if not isinstance(self.connections, list):
            raise ValidationError({"connections": "Wiring connections must be stored as a list."})
        if not isinstance(self.canvas, dict):
            raise ValidationError({"canvas": "Wiring canvas settings must be stored as an object."})

    def __str__(self):
        return f"{self.project} — {self.name}" if self.project_id else f"Wiring Lab — {self.name}"




class DeviceWeightMeasurement(TimeStampedModel):
    """Confirmed weighing history. A spool inventory change is optional."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="device_weight_measurements")
    api_key = models.ForeignKey("UserApiKey", on_delete=models.SET_NULL, null=True, blank=True)
    request_id = models.UUIDField()
    target_type = models.CharField(max_length=24)
    target_id = models.UUIDField()
    gross_weight_g = models.DecimalField(max_digits=10, decimal_places=2)
    tare_weight_g = models.DecimalField(max_digits=10, decimal_places=2)
    net_weight_g = models.DecimalField(max_digits=10, decimal_places=2)
    updated_spool = models.BooleanField(default=False)
    previous_spool_weight_g = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    recorded_at = models.DateTimeField(default=timezone.now)
    weighing_mode = models.CharField(max_length=16, default="gross", choices=[("gross", "Gross"), ("session_tared", "Session tared")])
    source_device_name = models.CharField(max_length=120, blank=True, default="")
    source_device_id = models.UUIDField(null=True, blank=True)
    original_capacity_g = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name="confirmed_device_weights")

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [models.UniqueConstraint(fields=["owner", "request_id"], name="uniq_device_weight_request")]

class UserApiKey(TimeStampedModel):
    """Owner-scoped API credential metadata; the plaintext secret is never stored."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="makervault_api_keys",
    )
    name = models.CharField(max_length=120)
    identifier = models.CharField(max_length=24, unique=True, editable=False)
    secret_digest = models.CharField(max_length=64, editable=False)
    scopes = models.JSONField(default=list)
    expires_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["owner", "revoked_at"], name="api_key_owner_status_idx")]

    def clean(self):
        super().clean()
        from .device_api_keys import validate_scopes

        try:
            self.scopes = list(validate_scopes(self.scopes))
        except ValueError as exc:
            raise ValidationError({"scopes": str(exc)}) from exc
        if not str(self.name or "").strip():
            raise ValidationError({"name": "Enter a name for the API key."})
        if self.expires_at is not None and self.created_at and self.expires_at <= self.created_at:
            raise ValidationError({"expires_at": "Expiration must be after creation."})

    def is_active(self, now=None):
        from django.utils import timezone

        now = now or timezone.now()
        return bool(
            self.owner.is_active
            and self.revoked_at is None
            and (self.expires_at is None or self.expires_at > now)
        )


class ConnectedDevice(TimeStampedModel):
    """Owner-bound physical device; credentials remain in UserApiKey."""
    TYPES = [("rfid_terminal", "RFID/NFC terminal"), ("filament_scale", "Filament weighing station")]
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="connected_devices")
    device_uid = models.CharField(max_length=120, unique=True)
    name = models.CharField(max_length=120)
    device_type = models.CharField(max_length=24, choices=TYPES)
    firmware_version = models.CharField(max_length=80, blank=True)
    capabilities = models.JSONField(default=list, blank=True)
    reported_status = models.JSONField(default=dict, blank=True)
    api_key = models.OneToOneField("UserApiKey", null=True, blank=True, on_delete=models.SET_NULL, related_name="connected_device")
    last_seen_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name", "created_at"]



class DeviceTagRegistration(TimeStampedModel):
    """Owner-scoped, device-bound, short-lived physical tag registration request."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="device_tag_registrations")
    device = models.ForeignKey("ConnectedDevice", on_delete=models.CASCADE, related_name="tag_registrations")
    target_type = models.CharField(max_length=32)
    target_id = models.UUIDField()
    state = models.CharField(max_length=12, default="pending", choices=[
        ("pending", "Pending"), ("completed", "Completed"), ("cancelled", "Cancelled"),
    ])
    expires_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    tag = models.ForeignKey("MakerTag", null=True, blank=True, on_delete=models.SET_NULL)
    ndef_origin = models.CharField(max_length=220, blank=True, default="")
    ndef_write = models.ForeignKey("DeviceNdefWrite", null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["device", "state", "expires_at"], name="tag_reg_device_state_idx")]


class DeviceTagLookup(TimeStampedModel):
    """Short-lived, read-only scan request bound to an owner and paired terminal."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="device_tag_lookups")
    device = models.ForeignKey("ConnectedDevice", on_delete=models.CASCADE, related_name="tag_lookups")
    state = models.CharField(max_length=12, default="pending", choices=[
        ("pending", "Pending"), ("completed", "Completed"), ("cancelled", "Cancelled"),
    ])
    expires_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)
    tag = models.ForeignKey("MakerTag", null=True, blank=True, on_delete=models.SET_NULL)
    scanned_uid = models.CharField(max_length=24, blank=True)
    found = models.BooleanField(null=True, default=None)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["device", "state", "expires_at"], name="tag_look_device_state_idx")]


class DeviceNdefWrite(TimeStampedModel):
    """Explicit browser-approved NFC URL write to a particular paired terminal."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="device_ndef_writes")
    device = models.ForeignKey("ConnectedDevice", on_delete=models.CASCADE, related_name="ndef_writes")
    tag = models.ForeignKey("MakerTag", on_delete=models.CASCADE, related_name="ndef_writes")
    expected_uid = models.CharField(max_length=24)
    url = models.CharField(max_length=300)
    state = models.CharField(max_length=12, default="pending", choices=[
        ("pending", "Pending"), ("completed", "Completed"), ("cancelled", "Cancelled"),
    ])
    expires_at = models.DateTimeField()
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["device", "state", "expires_at"], name="ndef_device_state_idx")]


class DevicePairing(TimeStampedModel):
    """Short-lived one-time pairing challenge; never store a raw claim secret."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    device_uid = models.CharField(max_length=120)
    device_type = models.CharField(max_length=24, choices=ConnectedDevice.TYPES)
    claim_digest = models.CharField(max_length=64)
    confirmation_code = models.CharField(max_length=8, unique=True)
    expires_at = models.DateTimeField()
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE)
    approved_name = models.CharField(max_length=120, blank=True)
    approved_scopes = models.JSONField(default=list)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class SlicerEngineOperation(TimeStampedModel):
    """Durable admin-approved host-updater request, never executed by Django.

    The host maintenance service must independently verify a pinned approved
    release before touching the single shared engine store. A browser request
    contains no executable, URL, shell command or filesystem path.
    """
    ACTIONS = (("install", "Install"), ("update", "Update"),
               ("rollback", "Rollback"), ("activate", "Switch version"),
               ("uninstall", "Uninstall"))
    STATES = (("queued", "Queued"), ("downloading", "Downloading"),
              ("verifying", "Verifying"), ("staged", "Staged"),
              ("activating", "Activating"), ("completed", "Completed"),
              ("failed", "Failed"), ("cancelled", "Cancelled"))
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT,
                                     related_name="slicer_engine_operations")
    engine = models.CharField(max_length=32)
    version = models.CharField(max_length=80)
    action = models.CharField(max_length=16, choices=ACTIONS)
    release_sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=STATES, default="queued")
    progress = models.PositiveSmallIntegerField(default=0)
    status_message = models.CharField(max_length=200, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ("-created_at",)
        indexes = [models.Index(fields=["status", "created_at"],
                                name="slicer_engine_op_queue_idx")]


class SlicerEngineAccessSettings(TimeStampedModel):
    """Optional team policy; self-hosted users can manage engines by default."""
    restrict_engine_management_to_admins = models.BooleanField(default=False)

    class Meta:
        verbose_name = "Slicer engine access settings"

    @classmethod
    def current(cls):
        return cls.objects.order_by("pk").first() or cls()


class BOMSubstitution(TimeStampedModel):
    """Audit record of an explicit requirement change, independent of its stock row."""

    bom_item = models.ForeignKey(BOMItem, on_delete=models.CASCADE, related_name="substitutions")
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
                                  null=True, blank=True)
    original = models.JSONField()
    replacement = models.JSONField()
    evidence = models.JSONField()

    class Meta:
        ordering = ["-created_at", "-pk"]


# Incoming orders are separate from physical inventory until a receipt posts.
from .purchase_order_models import PurchaseMovement, PurchaseOrder, PurchaseOrderLine, PurchaseStockDelta  # noqa: E402,F401


class NotificationPreferences(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    print_completed = models.BooleanField(default=False)
    print_failed = models.BooleanField(default=False)
    upcoming = models.BooleanField(default=False)
    overdue = models.BooleanField(default=False)
    time_zone = models.CharField(max_length=128, default="UTC")
    options = models.JSONField(default=dict)
    observed = models.JSONField(default=dict)
    subscription = models.TextField(blank=True)
    encrypted_routes = models.TextField(blank=True)
    # NULL retains the original account-email default. Empty means explicitly removed.
    notification_email = models.EmailField(blank=True, null=True)
    enabled_since = models.DateTimeField(null=True, blank=True)
    last_test = models.DateTimeField(null=True, blank=True)


class Notification(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    event = models.CharField(max_length=48)
    message = models.CharField(max_length=400)
    created = models.DateTimeField(auto_now_add=True)
    unread = models.BooleanField(default=True)
    deliveries = models.JSONField(default=dict)
    next_attempt = models.DateTimeField(null=True, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ("-pk",)
        indexes = [models.Index(fields=["owner", "unread"], name="notification_inbox")]


class NotificationPushKey(models.Model):
    """Instance-wide VAPID identity, independent of individual subscriptions."""
    public_key = models.CharField(max_length=128)
    encrypted_credentials = models.TextField()


from .device_weigh_request_model import DeviceWeighRequest  # noqa: E402,F401

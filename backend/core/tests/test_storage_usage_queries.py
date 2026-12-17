from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from core.models import FileAsset, Model3D, ModelRevision, ModelRevisionAsset, Project
from core.storage_usage import StorageUsage, calculate_user_storage


class StorageUsageQueryTests(TestCase):
    def test_categories_and_owner_scope_with_constant_query_count(self):
        user_model = get_user_model()
        owner = user_model.objects.create_user(username="storage-owner")
        other = user_model.objects.create_user(username="storage-other")
        project = Project.objects.create(owner=owner, created_by=owner, name="Workshop")
        model = Model3D.objects.create(owner=owner, name="Enclosure")
        revision = ModelRevision.objects.create(model=model, version="1")

        def asset(category, size, **kwargs):
            return FileAsset.objects.create(
                owner=kwargs.pop("owner", owner), name=category, category=category,
                metadata={"size_bytes": size}, **kwargs,
            )

        asset("image", 11, project=project)
        asset("mesh", 13, project=project)
        asset("document", 17, project=project)
        reference = asset("document", 19, project=project)
        ModelRevisionAsset.objects.create(revision=revision, file_asset=reference, role="reference")
        ModelRevisionAsset.objects.create(
            revision=ModelRevision.objects.create(model=model, version="2"),
            file_asset=reference, role="reference",
        )
        ModelRevisionAsset.objects.create(
            revision=revision, file_asset=asset("image", 23), role="reference",
        )
        asset("other", 29, file="fixture.bin")
        asset("document", 1000, owner=other)

        # Keep the same logical-vs-physical byte accounting without touching media.
        def size(field):
            return 31 if field.name == "fixture.bin" else 0

        with patch("core.storage_usage._field_size", side_effect=size):
            with self.assertNumQueries(3):
                usage = calculate_user_storage(owner)
            self.assertEqual(usage, StorageUsage(32, 17, 34, 31))

            for _ in range(30):
                asset("document", 1)
            with self.assertNumQueries(3):
                usage = calculate_user_storage(owner)
            self.assertEqual(usage, StorageUsage(32, 17, 34, 61))

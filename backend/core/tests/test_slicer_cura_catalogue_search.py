"""Offline pagination and fail-closed tests; no worker or HTTP activation."""
import unittest

from backend.core.slicer_cura_definitions import CuraDefinitionError
from backend.core.slicer_cura_installed_catalogue import CuraInstalledProfileCatalogue
from backend.core.slicer_cura_catalogue_search import search_cura_catalogue


class CuraCatalogueSearchTests(unittest.TestCase):
    def setUp(self):
        self.catalogue = CuraInstalledProfileCatalogue(
            version="5.14.0",
            printers=(
                {"definition_id": "zeta", "name": "Ender-3 Z",
                 "manufacturer": "Creality", "version": "5.14.0",
                 "status": "preview_only", "artwork": {"texture": "x"}},
                {"definition_id": "alpha", "name": "Kobra X",
                 "manufacturer": "Anycubic", "version": "5.14.0",
                 "status": "preview_only", "artwork": {}},
            ),
            material_candidates=("materials/z.xml.fdm_material", "materials/a.xml.fdm_material"),
            instance_candidates=("quality/z/base.inst.cfg", "quality/a/base.inst.cfg"),
        )

    def test_stable_page_and_no_internal_artwork(self):
        first = search_cura_catalogue(self.catalogue, limit=1)
        second = search_cura_catalogue(self.catalogue, offset=first.next_offset, limit=1)
        self.assertEqual([p["definition_id"] for p in first.items + second.items],
                         ["alpha", "zeta"])
        self.assertNotIn("artwork", first.items[0])
        self.assertEqual(first.total, 2)
        self.assertIsNone(second.next_offset)

    def test_cross_brand_search_and_resource_pagination(self):
        self.assertEqual(search_cura_catalogue(
            self.catalogue, query="creality").items[0]["definition_id"], "zeta")
        page = search_cura_catalogue(self.catalogue, kind="materials", query="materials/", limit=1)
        self.assertEqual(page.items[0]["resource_path"], "materials/a.xml.fdm_material")
        self.assertEqual(page.next_offset, 1)

    def test_reject_page_abuse(self):
        for kwargs in ({"offset": True}, {"limit": 0}, {"limit": 101},
                       {"offset": -1}, {"query": "?"}, {"query": "a" * 101},
                       {"kind": "binary"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(CuraDefinitionError):
                search_cura_catalogue(self.catalogue, **kwargs)

    def test_never_return_cross_version_or_active_printer(self):
        for change in ({"version": "5.13.0"}, {"status": "ready"}):
            original = self.catalogue.printers[0]
            bad = CuraInstalledProfileCatalogue(
                version="5.14.0", printers=(dict(original, **change),),
                material_candidates=(), instance_candidates=(),
            )
            with self.assertRaises(CuraDefinitionError):
                search_cura_catalogue(bad, query="missing")

    def test_no_execution_capability(self):
        for kind in ("printers", "materials", "instances"):
            page = search_cura_catalogue(self.catalogue, kind=kind)
            self.assertEqual(page.status, "preview_only")
            self.assertTrue(all(i["status"] == "preview_only" for i in page.items))

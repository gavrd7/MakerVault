from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from core.slicer_bed_artwork import (
    _verify_svg, _verify_stl, _official_machine_model, official_artwork_source, official_bed_model_source,
)


class SlicerBedArtworkTests(SimpleTestCase):
    def setUp(self):
        self.profile = SimpleNamespace(
            engine="orcaslicer", engine_version="2.4.2", kind="printer",
            provenance="OrcaSlicer/OrcaSlicer@v2.4.2/Creality/machine/Creality K2.json",
        )

    @patch("core.slicer_bed_artwork._inspect_source")
    def test_resolves_owned_registered_official_texture_without_arbitrary_urls(self, inspect):
        inspect.return_value = {"bed_texture": "creality_k2_buildplate_texture.svg"}
        source = official_artwork_source(self.profile)
        self.assertIsNotNone(source)
        self.assertEqual(source[0],
                         "https://raw.githubusercontent.com/OrcaSlicer/OrcaSlicer/v2.4.2/resources/profiles/Creality/creality_k2_buildplate_texture.svg")
        self.assertTrue(source[1].startswith("slicer-reviewed-native-artwork/"))

    @patch("core.slicer_bed_artwork._inspect_source")
    def test_rejects_unpinned_urls_and_path_traversal(self, inspect):
        for filename in ("../../bad.svg", "https://example.com/bad.svg",
                         "javascript:bad.svg", "bad.jpg", "/var/unsafe/bad.svg"):
            inspect.return_value = {"bed_texture": filename}
            self.assertIsNone(official_artwork_source(self.profile), filename)
        inspect.return_value = {"bed_texture": "valid.svg"}
        self.profile.provenance = "Unknown@latest/Creality/machine/anything.json"
        self.assertIsNone(official_artwork_source(self.profile))
        self.profile.provenance = "OrcaSlicer/OrcaSlicer@v2.4.2/Creality/machine/x.json"
        self.profile.engine = "prusaslicer"
        self.assertIsNone(official_artwork_source(self.profile))

    @patch("core.slicer_bed_artwork.resolved_native_profile")
    @patch("core.slicer_bed_artwork._inspect_source")
    def test_inherited_texture_uses_hash_checked_same_owner_chain(self, inspect, resolve):
        inspect.return_value = {"inherits": "Base printer"}
        resolve.return_value = b'{"bed_texture":"inherited_texture.svg"}'
        result = official_artwork_source(self.profile)
        self.assertEqual(result[0].split("/")[-1], "inherited_texture.svg")
        resolve.assert_called_once_with(self.profile)

    @patch("core.slicer_bed_artwork.resolved_native_profile")
    @patch("core.slicer_bed_artwork._inspect_source")
    def test_missing_parent_does_not_invent_artwork(self, inspect, resolve):
        from core.slicer_profiles import SlicerProfileError
        inspect.return_value = {"inherits": "Missing parent"}
        resolve.side_effect = SlicerProfileError("Missing parent")
        self.assertIsNone(official_artwork_source(self.profile))

    @patch("core.slicer_bed_artwork._inspect_source")
    def test_new_version_matching_requires_matching_registered_provenance(self, inspect):
        inspect.return_value = {"bed_texture": "future_plate.svg"}
        self.profile.engine_version = "2.5.0"
        self.assertIsNone(official_artwork_source(self.profile))
        self.profile.provenance = "OrcaSlicer/OrcaSlicer@v2.5.0/Creality/machine/K2.json"
        self.assertIn("/v2.5.0/", official_artwork_source(self.profile)[0])
        self.profile.engine_version = "../../master"
        self.assertIsNone(official_artwork_source(self.profile))

    @patch("core.slicer_bed_artwork._get_json")
    @patch("core.slicer_bed_artwork._inspect_source")
    def test_snapmaker_243_separate_profile_source_and_engine_artwork(self, inspect, get):
        from core.slicer_snapmaker_official_profiles import BUNDLED_243_PROFILE_REF
        _official_machine_model.cache_clear()
        self.addCleanup(_official_machine_model.cache_clear)
        self.profile.engine = "snapmakerorca"
        self.profile.engine_version = "2.4.3"
        self.profile.provenance = ("Snapmaker/snapmaker-profiles@" + BUNDLED_243_PROFILE_REF
                                   + "/Snapmaker/machine/Snapmaker U1 (0.4 nozzle).json")
        inspect.return_value = {"printer_model": "Snapmaker U1"}
        get.side_effect = [
            ({"machine_model_list": [{"name": "Snapmaker U1", "sub_path": "machine/Snapmaker U1.json"}]}, b""),
            ({"type": "machine_model", "name": "Snapmaker U1", "bed_texture": "Snapmaker U1_texture.svg"}, b""),
        ]
        source = official_artwork_source(self.profile)
        self.assertIn("Snapmaker/OrcaSlicer/4e2cec3ab81a332c18b27d05e69ddbc63438189a/resources/profiles/Snapmaker/", source[0])
        self.assertIn("Snapmaker/snapmaker-profiles/" + BUNDLED_243_PROFILE_REF, get.call_args.args[0])
        self.profile.provenance = "Snapmaker/OrcaSlicer@4e2cec3ab81a332c18b27d05e69ddbc63438189a/Snapmaker/machine/Snapmaker U1.json"
        self.assertIsNone(official_artwork_source(self.profile))

    @patch("core.slicer_bed_artwork.resolved_native_profile")
    def test_creality_native_artwork_adapter(self, resolve):
        self.profile.engine = "crealityprint"
        self.profile.engine_version = "7.3.1"
        self.profile.provenance = "CrealityOfficial/CrealityPrint@v7.3.1/Creality/machine/K2.json"
        resolve.return_value = b'{"bed_texture":"creality_k2.svg","bed_model":"creality_k2.stl"}'
        self.assertIn("CrealityPrint/v7.3.1", official_artwork_source(self.profile)[0])
        self.assertTrue(official_bed_model_source(self.profile)[0].endswith("/creality_k2.stl"))

    @patch("core.slicer_bed_artwork._inspect_source")
    def test_native_stl_discovery_rejects_untrusted_paths(self, inspect):
        inspect.return_value = {"bed_model": "../untrusted.stl"}
        self.assertIsNone(official_bed_model_source(self.profile))
        inspect.return_value = {"bed_model": "safe_bed.stl"}
        self.assertTrue(official_bed_model_source(self.profile)[0].endswith("/safe_bed.stl"))
        inspect.return_value = {"bed_model": "model/safe_bed.stl"}
        self.assertTrue(official_bed_model_source(self.profile)[0].endswith("/model/safe_bed.stl"))

    def test_invalid_stl_not_accepted(self):
        with self.assertRaises(ValueError):
            _verify_stl(b"not-a-real-stl")
        with self.assertRaises(ValueError):
            _verify_stl(b"x" * (4 * 1024 * 1024 + 1))

    @patch("core.slicer_bed_artwork._get_json")
    def test_machine_variant_uses_official_model_manifest_assets(self, get_json):
        _official_machine_model.cache_clear()
        get_json.side_effect = [
            ({"machine_model_list": [{"name": "Creality K2",
                                      "sub_path": "machine/Creality K2.json"}]}, b""),
            ({"type": "machine_model", "name": "Creality K2",
              "bed_texture": "creality_k2.svg", "bed_model": "creality_k2.stl"}, b""),
        ]
        model = _official_machine_model("OrcaSlicer/OrcaSlicer", "v2.4.2", "Creality", "Creality K2")
        self.assertEqual(model["bed_model"], "creality_k2.stl")
        self.assertEqual(get_json.call_count, 2)

    @patch("core.slicer_bed_artwork._official_machine_model")
    @patch("core.slicer_bed_artwork._inspect_source")
    def test_orca_profile_uses_machine_model_artwork_reference(self, inspect, lookup):
        inspect.return_value = {"printer_model": "Creality K2"}
        lookup.return_value = {"bed_texture": "k2.svg", "bed_model": "k2.stl"}
        self.assertTrue(official_artwork_source(self.profile)[0].endswith("/k2.svg"))
        self.assertTrue(official_bed_model_source(self.profile)[0].endswith("/k2.stl"))

    @patch("core.slicer_bed_artwork._owned_profile_data")
    def test_bambu_model_and_prusa_vendor_adapter(self, data):
        self.profile.engine = "bambustudio"
        self.profile.engine_version = "02.09.01.70"
        self.profile.provenance = "bambulab/BambuStudio@v02.09.01.70/BBL/machine/Bambu Lab X2D.json"
        data.return_value = {"type": "machine_model", "bed_texture": "bbl-3dp-logo.svg"}
        self.assertIn("bambulab/BambuStudio/v02.09.01.70", official_artwork_source(self.profile)[0])
        self.profile.engine = "prusaslicer"
        self.profile.engine_version = "2.9.7"
        self.profile.provenance = "prusa3d/PrusaSlicer@version_2.9.7/PrusaResearch/PrusaResearch.ini"
        data.return_value = {"bed_texture": "mk3.svg", "bed_model": "mk3_bed.stl"}
        self.assertIn("PrusaSlicer/version_2.9.7", official_artwork_source(self.profile)[0])
        self.assertTrue(official_bed_model_source(self.profile)[0].endswith("/mk3_bed.stl"))

    @patch("core.slicer_bed_artwork._inspect_source")
    def test_snapmaker_orca_source_is_pinned(self, data):
        self.profile.engine = "snapmakerorca"
        self.profile.engine_version = "2.4.1"
        self.profile.provenance = "Snapmaker/OrcaSlicer@v2.4.1/Snapmaker/machine/U1.json"
        data.return_value = {"bed_texture": "u1.svg"}
        self.assertIn("Snapmaker/OrcaSlicer/v2.4.1", official_artwork_source(self.profile)[0])

    def test_svg_validation_rejects_active_content_and_external_resources(self):
        good = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M1 2" style="fill:#abc"/></svg>'
        self.assertEqual(_verify_svg(good), good)
        for payload in (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://x.invalid/a"/></svg>',
            b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg"/>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><foreignObject/></svg>',
            b'<svg xmlns="http://www.w3.org/2000/svg"><rect style="fill:url(https://x.invalid)"/></svg>',
        ):
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                _verify_svg(payload)

    @patch("core.slicer_bed_artwork.resolved_native_profile")
    def test_installed_anycubic_cache_identity_includes_resolved_parent(self, resolve):
        self.profile.engine = "anycubicslicernext"
        self.profile.engine_version = "2.0.0.7"
        self.profile.source_scope = "installed-official-anycubic@2.0.0.7/Anycubic"
        self.profile.provenance = self.profile.source_scope + "/machine/Kobra.json"
        self.profile.content_sha256 = "a" * 64
        resolve.return_value = b'{"printer_model":"Kobra"}'
        original = official_artwork_source(self.profile)
        self.assertIsNotNone(original)
        resolve.return_value = b'{"printer_model":"Kobra","bed_texture":"other.svg"}'
        self.assertNotEqual(official_artwork_source(self.profile), original)
        self.profile.engine_version = "2.0.0.8"
        self.assertIsNone(official_artwork_source(self.profile))

    @patch("core.slicer_engine_installer_client.installer_request")
    @patch("core.slicer_bed_artwork.default_storage")
    @patch("core.slicer_bed_artwork.resolved_native_profile")
    def test_installed_anycubic_cache_validates_and_uses_exact_vendor(self, resolve, storage, request):
        import base64
        import hashlib
        from io import BytesIO
        from core.slicer_bed_artwork import cached_official_artwork
        self.profile.engine = "anycubicslicernext"
        self.profile.engine_version = "2.0.0.7"
        self.profile.source_scope = "installed-official-anycubic@2.0.0.7/Creality"
        self.profile.provenance = self.profile.source_scope + "/machine/K1.json"
        self.profile.content_sha256 = "a" * 64
        self.profile.name = "K1"
        resolve.return_value = b'{"printer_model":"K1"}'
        good = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
        storage.exists.return_value = True
        storage.open.return_value = BytesIO(good)
        self.assertEqual(cached_official_artwork(self.profile), good)
        request.assert_not_called()
        storage.open.return_value = BytesIO(b"invalid")
        request.return_value = {"engine":self.profile.engine,"engine_version":self.profile.engine_version,
            "vendor":"Creality","asset_kind":"texture","sha256":self.profile.content_sha256,
            "resolved_sha256":hashlib.sha256(resolve.return_value).hexdigest(),
            "base64":base64.b64encode(good).decode()}
        self.assertEqual(cached_official_artwork(self.profile), good)
        self.assertEqual(request.call_args.args[2]["vendor"], "Creality")
        storage.delete.assert_called_once()
        storage.save.assert_called_once()
        storage.exists.return_value = False
        request.return_value["resolved_sha256"] = "0" * 64
        self.assertIsNone(cached_official_artwork(self.profile))
        request.return_value["resolved_sha256"] = hashlib.sha256(resolve.return_value).hexdigest()
        request.return_value["vendor"] = "Anycubic"
        self.assertIsNone(cached_official_artwork(self.profile))
        storage.save.assert_called_once()


    @patch("core.slicer_bed_artwork.resolved_native_profile")
    def test_installed_manifest_path_allows_official_model_punctuation(self, resolve):
        self.profile.engine = "anycubicslicernext"
        self.profile.engine_version = "2.0.0.7"
        self.profile.source_scope = "installed-official-anycubic@2.0.0.7/Afinia"
        self.profile.content_sha256 = "a" * 64
        self.profile.provenance = self.profile.source_scope + "/machine/Afinia H+1(HS) (0.4 nozzle).json"
        resolve.return_value = b'{"printer_model":"Afinia H+1(HS)"}'
        self.assertIsNotNone(official_artwork_source(self.profile))
        self.profile.provenance = self.profile.source_scope + "/machine/../Afinia H+1(HS).json"
        self.assertIsNone(official_artwork_source(self.profile))

    @patch("core.slicer_bed_artwork._official_machine_model")
    @patch("core.slicer_bed_artwork.resolved_native_profile")
    def test_elegoo_nested_model_and_versioned_vendor(self, resolve, lookup):
        self.profile.engine = "elegooslicer"
        self.profile.engine_version = "1.5.3.4"
        self.profile.provenance = (
            "elegooofficial/ElegooSlicer@06333543f6298edd7783ccf75b7507949b1797ab/"
            "Elegoo/machine/ECC2/Centauri 0.4 nozzle.json"
        )
        resolve.return_value = b'{"printer_model":"Centauri"}'
        lookup.return_value = {"bed_texture": "bed.png", "bed_model": "bed.stl"}
        self.assertTrue(official_artwork_source(self.profile)[0].endswith("/Elegoo/bed.png"))
        self.assertTrue(official_bed_model_source(self.profile)[0].endswith("/Elegoo/bed.stl"))
        self.profile.provenance = self.profile.provenance.replace("/Elegoo/", "/Creality/")
        self.assertTrue(official_artwork_source(self.profile)[0].endswith("/Creality/bed.png"))
        self.profile.provenance = self.profile.provenance.replace("06333543f6298edd7783ccf75b7507949b1797ab", "v1.5.3.5")
        self.assertIsNone(official_artwork_source(self.profile))

    def test_png_validation(self):
        from io import BytesIO
        from PIL import Image
        from core.slicer_bed_artwork import _verify_png
        stream = BytesIO()
        Image.new("RGB", (16, 16)).save(stream, format="PNG")
        self.assertEqual(_verify_png(stream.getvalue()), stream.getvalue())
        with self.assertRaises(ValueError):
            _verify_png(b"not an image")

    @patch("core.slicer_bed_artwork.resolved_native_profile")
    def test_elegoo_texture_extent_does_not_change_printable_area(self, resolve):
        from core.slicer_bed_artwork import official_texture_rect
        self.profile.engine = "elegooslicer"
        resolve.return_value = b'{"printable_area":["0x0","256x0","256x256","0x256"],"bed_texture_area":["0x-10","256x-10","256x256","0x256"]}'
        self.assertEqual(official_texture_rect(self.profile), [0, 0, 1, 266/256])
        resolve.return_value = b'{"printable_area":["0x0","256x0","256x256","0x256"],"bed_texture_area":["0x0","0x0","256x256","0x256"]}'
        self.assertIsNone(official_texture_rect(self.profile))

    def test_svg_allows_xml_space_used_by_elegoo_neptune(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg" xml:space="preserve"><path d="M0 0"/></svg>'
        self.assertEqual(_verify_svg(svg), svg)
        with self.assertRaises(ValueError):
            _verify_svg(b'<svg xmlns="http://www.w3.org/2000/svg" xml:base="https://example.com"/>')

    @patch("core.slicer_bed_artwork.default_storage")
    @patch("core.slicer_bed_artwork.requests.get")
    @patch("core.slicer_bed_artwork._inspect_source")
    def test_cache_hit_revalidates_and_invalid_cache_is_replaced(self, inspect, get, storage):
        from io import BytesIO
        from core.slicer_bed_artwork import cached_official_artwork
        inspect.return_value = {"bed_texture": "bed.svg"}
        good = b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>'
        storage.exists.return_value = True
        storage.open.return_value = BytesIO(good)
        self.assertEqual(cached_official_artwork(self.profile), good)
        get.assert_not_called()
        storage.open.return_value = BytesIO(b"malformed")
        get.return_value.status_code = 200
        get.return_value.headers = {}
        get.return_value.iter_content.return_value = [good]
        self.assertEqual(cached_official_artwork(self.profile), good)
        storage.delete.assert_called_once()
        storage.save.assert_called_once()
        self.assertFalse(get.call_args.kwargs["allow_redirects"])

    @patch("core.slicer_bed_artwork.default_storage")
    @patch("core.slicer_bed_artwork.requests.get")
    @patch("core.slicer_bed_artwork._inspect_source")
    def test_missing_asset_never_populates_cache(self, inspect, get, storage):
        from core.slicer_bed_artwork import cached_official_artwork
        inspect.return_value = {"bed_texture": "bed.svg"}
        storage.exists.return_value = False
        get.return_value.status_code = 404
        self.assertIsNone(cached_official_artwork(self.profile))
        storage.save.assert_not_called()

    def test_official_local_gradient_without_external_resource_loading(self):
        svg = b'<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="b"/></defs><path style="fill:url(#b);"/></svg>'
        self.assertEqual(_verify_svg(svg), svg)
        for value in (b"fill:url(https://example.com/a);", b"fill:url(#b);stroke:url(https://example.com/a);",
                      b"fill:url(&#104;ttps://example.com/a);"):
            with self.assertRaises(ValueError):
                _verify_svg(b'<svg xmlns="http://www.w3.org/2000/svg"><path style="' + value + b'"/></svg>')

    def test_native_high_resolution_png_is_bounded(self):
        from io import BytesIO
        from PIL import Image
        from core.slicer_bed_artwork import _verify_png
        stream = BytesIO()
        Image.new("1", (5080, 5198)).save(stream, format="PNG")
        self.assertEqual(_verify_png(stream.getvalue()), stream.getvalue())
        stream = BytesIO()
        Image.new("1", (8193, 1)).save(stream, format="PNG")
        with self.assertRaises(ValueError):
            _verify_png(stream.getvalue())

    @patch("core.slicer_bed_artwork._get_json")
    @patch("core.slicer_bed_artwork.resolved_native_profile")
    def test_elegoo_model_manifest_accepts_upstream_plus_and_parentheses(self, resolve, get):
        self.profile.engine = "elegooslicer"
        self.profile.engine_version = "1.5.3.5"
        self.profile.provenance = "elegooofficial/ElegooSlicer@v1.5.3.5/Afinia/machine/Afinia H+1(HS) (0.4 nozzle).json"
        resolve.return_value = b'{"printer_model":"Afinia H+1(HS)"}'
        def source(url, max_bytes):
            if url.endswith("/Afinia.json"):
                return {"machine_model_list":[{"name":"Afinia H+1(HS)","sub_path":"machine/Afinia H+1(HS).json"}]}, b""
            self.assertTrue(url.endswith("/Afinia/machine/Afinia H+1(HS).json"))
            return {"type":"machine_model","name":"Afinia H+1(HS)","bed_texture":"bed.svg"}, b""
        get.side_effect = source
        _official_machine_model.cache_clear()
        self.addCleanup(_official_machine_model.cache_clear)
        self.assertTrue(official_artwork_source(self.profile)[0].endswith("/Afinia/bed.svg"))

    @patch("core.slicer_bed_artwork._inspect_source")
    def test_commit_pinned_orca_and_snapmaker_use_the_catalogue_release_ref(self, inspect):
        inspect.return_value = {"bed_texture": "k2.svg"}
        cases = [
            ("orcaslicer", "2.5.3", "OrcaSlicer/OrcaSlicer",
             "40c05129f566f3aef354ef4f9a6b3761fc678365", "Creality"),
            ("snapmakerorca", "2.4.0", "Snapmaker/OrcaSlicer",
             "b1831e5dcb464172de33783142425aafda834fbc", "Snapmaker"),
        ]
        for engine, version, repo, ref, vendor in cases:
            with self.subTest(engine=engine):
                self.profile.engine = engine
                self.profile.engine_version = version
                self.profile.provenance = f"{repo}@{ref}/{vendor}/machine/variant.json"
                self.assertIn(f"/{repo}/{ref}/", official_artwork_source(self.profile)[0])
                self.profile.provenance = f"{repo}@v{version}/{vendor}/machine/variant.json"
                self.assertIsNone(official_artwork_source(self.profile))

    @patch("core.slicer_bed_artwork._native_sections")
    @patch("core.slicer_bed_artwork._owned_profile_data")
    def test_prusa_flattened_machine_resolves_exact_vendor_model(self, data, sections):
        self.profile.engine = "prusaslicer"
        self.profile.engine_version = "2.9.7"
        self.profile.provenance = "prusa3d/PrusaSlicer@version_2.9.7/Creality/Creality.ini"
        data.return_value = {"printer_model": "K1"}
        sections.return_value = {"printer_model:K1": {"bed_texture": "k1.svg"}}
        self.assertTrue(official_artwork_source(self.profile)[0].endswith("/Creality/k1.svg"))
        sections.assert_called_once_with("Creality", "2.9.7")

    @patch("core.slicer_bed_artwork._official_machine_model")
    @patch("core.slicer_bed_artwork._owned_profile_data")
    def test_bambu_executable_machine_uses_vendor_model_metadata(self, data, model):
        self.profile.engine = "bambustudio"
        self.profile.engine_version = "02.09.01.70"
        self.profile.provenance = "bambulab/BambuStudio@v02.09.01.70/BBL/machine/Bambu Lab X1 Carbon 0.4 nozzle.json"
        data.return_value = {"type": "machine", "printer_model": "Bambu Lab X1 Carbon"}
        model.return_value = {"bed_texture": "bbl-3dp-logo.svg"}
        self.assertTrue(official_artwork_source(self.profile)[0].endswith("/BBL/bbl-3dp-logo.svg"))
        model.assert_called_once_with("bambulab/BambuStudio", "v02.09.01.70", "BBL", "Bambu Lab X1 Carbon")

    def test_bed_mesh_origin_follows_native_asset_conventions(self):
        from core.slicer_bed_artwork import official_bed_model_origin
        for engine in ("crealityprint", "orcaslicer", "bambustudio", "snapmakerorca",
                       "prusaslicer", "elegooslicer", "anycubicslicernext"):
            with self.subTest(engine=engine):
                self.profile.engine = engine
                self.assertEqual(official_bed_model_origin(self.profile, ("vendor/bed.stl", "cache")), "center")
        for engine in ("crealityprint", "orcaslicer", "bambustudio"):
            with self.subTest(engine=engine):
                self.profile.engine = engine
                self.assertEqual(
                    official_bed_model_origin(self.profile, ("BBL/bbl-3dp-X1.stl", "cache")), "machine")

    @patch("core.slicer_api.inspect_engine_plates", return_value={})
    @patch("core.slicer_api.official_artwork_source", return_value=None)
    @patch("core.slicer_api.official_bed_model_source")
    @patch("core.slicer_api.SlicerProfile.objects.filter")
    @patch("core.slicer_bed._inspect_source")
    def test_creality_k2_api_centres_only_the_decorative_mesh(self, inspect, lookup, model, artwork, beds):
        import json
        from uuid import uuid4
        from django.test import RequestFactory
        from core.slicer_api import profile_plate

        self.profile.pk = uuid4()
        self.profile.engine = "crealityprint"
        inspect.return_value = {"printable_area": "0x0,260x0,260x260,0x260", "printable_height": "260"}
        lookup.return_value.select_related.return_value.first.return_value = self.profile
        model.return_value = ("https://raw.githubusercontent.com/example/Creality K2_buildplate_model.stl", "cache")
        request = RequestFactory().get("/plate/")
        request.user = SimpleNamespace(is_authenticated=True)
        response = profile_plate(request, self.profile.pk)
        self.assertEqual(response.status_code, 200)
        plate = json.loads(response.content)["plate"]
        self.assertEqual(plate["bed_model_origin"], "center")
        self.assertTrue(plate["bed_model_url"].endswith("/bed-model/"))
        self.assertEqual(plate["polygon_mm"], [[0, 0], [260, 0], [260, 260], [0, 260]])
        self.assertNotIn("artwork_url", plate)

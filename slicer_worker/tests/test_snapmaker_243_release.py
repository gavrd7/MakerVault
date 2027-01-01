"""Exact official Snapmaker 2.4.3 admission must preserve earlier builds."""
import io
import json
from unittest import TestCase
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer


class Snapmaker243ReleaseTests(TestCase):
    def setUp(self):
        installer.RELEASE_CACHE.update(items=[], time=0, failed=False, retry_at=0)
        self.addCleanup(installer.RELEASE_CACHE.update, items=[], time=0, failed=False, retry_at=0)

    def test_new_and_old_reviewed_fallbacks(self):
        entries = {row['version']: row for row in installer._reviewed_rate_limit_fallback()
                   if row['engine'] == 'snapmakerorca'}
        self.assertTrue({'2.4.0', '2.4.1', '2.4.2', '2.4.3', '2.5.0-beta'} <= set(entries))
        self.assertEqual(entries['2.4.3']['bundle_sha256'], installer.SNAPMAKER_243_SHA256)
        self.assertTrue(entries['2.4.3']['bundle_url'].endswith(installer.SNAPMAKER_243_ASSET))
        self.assertEqual(entries['2.4.3']['asset_size'], 137730552)
        self.assertTrue(entries['2.5.0-beta']['prerelease'])

    def test_exact_changed_asset_name_and_hash_only(self):
        base = 'https://github.com/Snapmaker/OrcaSlicer/releases/download/'
        def asset(name, digest, size):
            return {'name': name, 'digest': 'sha256:' + digest, 'size': size,
                    'browser_download_url': base + 'v2.4.3/' + name}
        stable = {'tag_name': 'v2.4.3', 'draft': False, 'prerelease': False,
                  'assets': [asset(installer.SNAPMAKER_243_ASSET, 'a'*64, 137730552),
                             asset(installer.SNAPMAKER_243_ASSET, installer.SNAPMAKER_243_SHA256, 137730552)]}
        beta = {**stable, 'tag_name': 'v2.5.0-beta', 'prerelease': True}
        def get(url, **kwargs):
            return io.BytesIO(json.dumps([beta, stable] if 'Snapmaker/OrcaSlicer/releases?' in url else []).encode())
        with (patch.object(installer.platform, 'machine', return_value='x86_64'),
              patch.object(installer, '_request', side_effect=get),
              patch.object(installer, 'discover_official_anycubic_versions', return_value=[]),
              patch.object(installer, 'discover_community_anycubic_candidates', return_value=[]),
              patch.object(installer, '_reviewed_orca_release', return_value=None)):
            rows = [r for r in installer.release_catalogue() if r['engine'] == 'snapmakerorca']
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['version'], '2.4.3')
        self.assertEqual(rows[0]['bundle_sha256'], installer.SNAPMAKER_243_SHA256)

    def test_stable_and_beta_assets_include_exact_version_without_downgrading(self):
        engine = "snapmakerorca"
        def release(version, prerelease):
            name, digest, size = installer.SNAPMAKER_REVIEWED_IDENTITIES[version]
            tag = "v" + version
            asset = {"name": name, "digest": "sha256:" + digest, "size": size,
                     "browser_download_url": "https://github.com/Snapmaker/OrcaSlicer/releases/download/" + tag + "/" + name}
            return {"tag_name": tag, "draft": False, "prerelease": prerelease, "assets": [asset]}
        stable = release("2.4.2", False)
        beta = release("2.5.0-beta", True)
        malformed = {**beta, "prerelease": False}
        def get(url, **kwargs):
            return io.BytesIO(json.dumps([malformed, beta, stable] if 'Snapmaker/OrcaSlicer/releases?' in url else []).encode())
        with (patch.object(installer.platform, 'machine', return_value='x86_64'),
              patch.object(installer, '_request', side_effect=get),
              patch.object(installer, 'discover_official_anycubic_versions', return_value=[]),
              patch.object(installer, 'discover_community_anycubic_candidates', return_value=[]),
              patch.object(installer, '_reviewed_orca_release', return_value=None)):
            rows = {r['version']: r for r in installer.release_catalogue() if r['engine'] == engine}
        self.assertEqual(set(rows), {'2.4.2', '2.5.0-beta'})
        self.assertFalse(rows['2.4.2']['prerelease'])
        self.assertTrue(rows['2.5.0-beta']['prerelease'])
        self.assertEqual(rows['2.5.0-beta']['bundle_sha256'], installer.SNAPMAKER_BETA_SHA256)

    def test_beta_job_version_is_accepted_and_path_like_version_rejected(self):
        import base64
        import uuid
        from slicer_worker.service import _decode_payload
        from slicer_worker.runner import WorkerError
        payload = {
            "engine": "snapmakerorca", "engine_version": "2.5.0-beta",
            "job_id": str(uuid.uuid4()), "model": base64.b64encode(b"stl").decode(),
            "printer_profile": base64.b64encode(b'{"type":"machine"}').decode(),
            "filament_profile": base64.b64encode(b'{"type":"filament"}').decode(),
            "process_profile": base64.b64encode(b'{"type":"process"}').decode(),
        }
        self.assertEqual(_decode_payload(payload)["model"], b"stl")
        with self.assertRaises(WorkerError):
            _decode_payload({**payload, "engine_version": "2.5.0-../../beta"})

"""Exercise real Snapmaker installation, activation and rollback in scratch only."""
import argparse
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from unittest.mock import patch

from slicer_worker import engine_installer_service as installer, engine_registry
from slicer_worker.engine_store_admin import _sha256, _manifest, rollback
from slicer_worker.engine_store_lifecycle import installed_versions, activate_installed


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--scratch', type=Path, required=True,
                        help='Scratch parent directory; the test owns a new temporary store inside it')
    parser.add_argument('--candidate-image', type=Path,
                        help='Optional already-downloaded exact 2.4.3 asset; bytes are independently SHA-checked')
    args = parser.parse_args()
    rows = {row['version']: row for row in installer._reviewed_rate_limit_fallback()
            if row['engine'] == 'snapmakerorca'}
    # The production downloader remains in use for the previous official release.
    # For a locally cached 2.4.3 archive validate both size and digest before
    # extraction, avoiding redundant transfer only. No native probe is mocked.
    original_download = installer._download
    def transfer(row, target, progress):
        if args.candidate_image is None or row['version'] != '2.4.3':
            return original_download(row, target, progress)
        if (args.candidate_image.stat().st_size != row['asset_size'] or
                _sha256(args.candidate_image) != row['bundle_sha256']):
            raise ValueError('Cached candidate archive does not match upstream.')
        shutil.copyfile(args.candidate_image, target)
        if _sha256(target) != row['bundle_sha256']:
            raise ValueError('Copied candidate archive differs from verified upstream.')
    with TemporaryDirectory(prefix='snapmaker243-lifecycle-', dir=args.scratch) as directory:
        store = Path(directory)
        operations = {name: {'id': name, 'status': 'queued'} for name in ('old', 'new', 'bad')}
        with (patch.object(installer, 'STORE', store),
              patch.object(installer, 'OPERATION_FILE', store / 'installer-operations.json'),
              patch.object(installer, 'OPERATIONS', operations),
              patch.object(installer, '_download', side_effect=transfer),
              patch.object(engine_registry, 'ENGINE_STORE', store),
              patch.object(engine_registry, 'ACTIVE_MANIFEST', store / 'active.json'),
              patch.dict('os.environ', {'SLICER_WORKER_TOKEN': 'isolated-test-token-'+'x'*32})):
            installer._install('old', rows['2.4.1'])
            if operations['old']['status'] != 'completed':
                raise RuntimeError('Previous official native installation failed: ' + operations['old']['message'])
            old = _manifest(store)['engines']['snapmakerorca']
            if old['version'] != '2.4.1':
                raise ValueError('Legacy stable version was not made active in the clean scratch store.')
            installer._install('bad', {**rows['2.4.3'], 'bundle_sha256': 'a'*64})
            if (operations['bad']['status'] != 'failed' or _manifest(store)['engines']['snapmakerorca'] != old
                    or (store / 'versions/snapmakerorca/2.4.3').exists()):
                raise ValueError('Rejected candidate modified the installed release or active selection.')
            installer._install('new', rows['2.4.3'])
            if operations['new']['status'] != 'completed':
                raise RuntimeError('Official candidate installation failed: ' + operations['new']['message'])
            if _manifest(store)['engines']['snapmakerorca'] != old:
                raise ValueError('Installing a new version silently replaced the selected version.')
            before = installed_versions(store)['snapmakerorca']
            if {row['version'] for row in before} != {'2.4.1', '2.4.3'}:
                raise ValueError('Verified historic and candidate versions are not retained.')
            activate_installed(store, 'snapmakerorca', '2.4.3')
            if engine_registry.configured_engines()['snapmakerorca']['version'] != '2.4.3':
                raise ValueError('Worker does not see the exact explicitly activated version.')
            rollback(store)
            if engine_registry.configured_engines()['snapmakerorca']['version'] != '2.4.1':
                raise ValueError('Worker does not see the rolled-back stable version.')
            if _sha256(Path(old['binary'])) != old['binary_sha256']:
                raise ValueError('Prior executable changed after installation and rollback.')
            after = installed_versions(store)['snapmakerorca']
            if {row['version'] for row in after} != {'2.4.1', '2.4.3'}:
                raise ValueError('Rollback removed a retained version.')
            print(json.dumps({'clean_install': '2.4.1', 'staged_candidate': '2.4.3',
                              'explicit_activation_verified': True, 'rollback_verified': True,
                              'unapproved_candidate_rejected_without_mutation': True,
                              'prior_binary_unchanged': True, 'retained_versions': ['2.4.1', '2.4.3'],
                              'docker_rebuild_verified': False}, sort_keys=True))


if __name__ == '__main__':
    main()

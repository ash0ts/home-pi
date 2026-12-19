"""Registry verification for services that share an immutable image."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import check_images


class ImageLockTests(unittest.TestCase):
    def setUp(self):
        self.ref = 'example:1@sha256:' + 'a' * 64
        self.pairs = [('app', self.ref), ('bridge', self.ref)]
        self.child = 'sha256:' + 'b' * 64
        patcher = patch.object(check_images.config, 'docker')
        self.registry = patcher.start()
        self.addCleanup(patcher.stop)
        self.registry.return_value.stdout = json.dumps({'manifests': [
            {'platform': {'os': 'linux', 'architecture': 'arm64', 'variant': 'v8'}, 'digest': self.child},
        ]})
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'images.lock.json'
            check_images.write_lock(self.pairs, path)
            self.lock = json.loads(path.read_text())
        self.registry.reset_mock()

    def test_registry_checked_once_per_distinct_image(self):
        self.assertEqual(check_images.check_lock(self.pairs, self.lock, registry=True), 1)
        self.registry.assert_called_once_with('buildx', 'imagetools', 'inspect', '--raw', self.ref, timeout=120)

    def test_offline_check_requires_each_service_and_consistent_child(self):
        for field, value in [('service', 'app'), ('tag', '2'), ('arm64_digest', 'sha256:' + 'c' * 64),
                             ('platforms', ['linux/arm64fake'])]:
            with self.subTest(field=field), patch.dict(self.lock['images'][1], {field: value}):
                with self.assertRaises(ValueError):
                    check_images.check_lock(self.pairs, self.lock, registry=False)
        self.registry.assert_not_called()

    def test_registry_rejects_child_drift_even_when_all_services_agree(self):
        for row in self.lock['images']:
            row['arm64_digest'] = 'sha256:' + 'c' * 64
        with self.assertRaises(ValueError):
            check_images.check_lock(self.pairs, self.lock, registry=True)

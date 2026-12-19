"""Offline checks for the optional Raspberry Pi Imager GUI catalogue."""
import json
from pathlib import Path
import unittest


MANIFEST = Path(__file__).resolve().parents[1] / 'config/Home Pi 5.rpi-imager-manifest'
DOWNLOADS = 'https://downloads.raspberrypi.com/'


class ImagerManifestTests(unittest.TestCase):
    def setUp(self):
        def unique_object(pairs):
            self.assertEqual(len(pairs), len(dict(pairs)), 'Duplicate manifest field')
            return dict(pairs)

        self.manifest = json.loads(MANIFEST.read_text(encoding='utf-8'), object_pairs_hook=unique_object)

    def test_one_pi_and_os_with_no_storage_destination_or_setup_payload(self):
        # The complete field allowlist keeps the write target and owner settings in Imager.
        self.assertEqual(set(self.manifest), {'imager', 'os_list'})
        self.assertEqual(set(self.manifest['imager']), {'devices'})
        device, = self.manifest['imager']['devices']
        self.assertEqual(set(device), {'name', 'description', 'icon', 'tags', 'matching_type'})
        self.assertEqual(device['name'], 'Raspberry Pi 5')
        self.assertEqual(device['tags'], ['pi5-64bit'])
        self.assertEqual(device['matching_type'], 'exclusive')
        self.assertEqual(device['icon'], DOWNLOADS + 'imager/icons/RPi_5.png')
        self.assertEqual(device['description'], 'Keep the original Home Pi card safe. Use a separate blank microSD.')
        image, = self.manifest['os_list']
        self.assertEqual(set(image), {'name', 'description', 'icon', 'url', 'release_date',
                                     'image_download_size', 'extract_size', 'extract_sha256',
                                     'devices', 'init_format', 'capabilities'})
        self.assertEqual(image['devices'], device['tags'])
        self.assertEqual(image['init_format'], 'cloudinit-rpi')
        self.assertEqual(image['capabilities'], ['user_required'])
        self.assertEqual(image['description'], 'Spare card only. Writing erases the selected drive. '
                         'Set a login and enable SSH with your public key.')

    def test_pinned_official_lite_image(self):
        # Review against https://downloads.raspberrypi.com/os_list_imagingutility_v4.json.
        # Imager verifies the extracted disk image.
        image, = self.manifest['os_list']
        self.assertEqual(image['name'], 'Raspberry Pi OS Lite (64-bit)')
        self.assertEqual(image['icon'], DOWNLOADS + 'raspios_armhf/Raspberry_Pi_OS_(32-bit).png')
        self.assertEqual(image['url'], DOWNLOADS + 'raspios_lite_arm64/images/raspios_lite_arm64-2026-12-18/'
                         '2026-12-18-raspios-trixie-arm64-lite.img.xz')
        self.assertEqual(image['release_date'], '2026-12-18')
        self.assertEqual(image['image_download_size'], 557418100)
        self.assertEqual(image['extract_size'], 3120562176)
        self.assertEqual(image['extract_sha256'], '369837974cb077ddd5759af4f29c8e476284353cb9f531455d07479e4ba95a74')

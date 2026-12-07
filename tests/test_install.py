import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('installer', Path(__file__).resolve().parents[1] / 'scripts/install.py')
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)


class Installation(unittest.TestCase):
    def test_existing_file_aborts_without_partial_install(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); old = root / 'existing'; old.write_text('keep')
            files = {root / 'new': (b'new', 0o644), old: (b'replace', 0o644)}
            with self.assertRaises(RuntimeError): installer.apply(files, root / 'manifest')
            self.assertEqual(old.read_text(), 'keep'); self.assertFalse((root / 'new').exists())

    def test_modified_file_prevents_entire_uninstall(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest = root / 'manifest'; a = root / 'a'; b = root / 'b'
            installer.apply({a: (b'one', 0o755), b: (b'two', 0o644)}, manifest)
            b.write_text('user edit')
            with self.assertRaises(RuntimeError): installer.remove(manifest)
            self.assertTrue(a.exists()); self.assertEqual(b.read_text(), 'user edit')
            b.write_text('two'); installer.remove(manifest)
            self.assertFalse(a.exists()); self.assertFalse(b.exists()); self.assertFalse(manifest.exists())

    def test_failed_write_rolls_back_only_new_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest = root / 'manifest'; existing = root / 'unrelated'; existing.write_text('keep')
            real = installer.atomic
            def failing(path, data, mode):
                if path.name == 'b': raise OSError('disk error')
                real(path, data, mode)
            with patch.object(installer, 'atomic', side_effect=failing):
                with self.assertRaises(OSError):
                    installer.apply({root / 'a': (b'a', 0o644), root / 'b': (b'b', 0o644)}, manifest)
            self.assertEqual(list(root.iterdir()), [existing])

    def test_plan_includes_themes_voice_adapters_and_assets(self):
        with tempfile.TemporaryDirectory() as tmp:
            area = Path(tmp)
            fake_state = area / 'state'
            skin = fake_state / f'app/versions/v{installer.VERSION}/files/data/skin/default'
            skin.mkdir(parents=True)
            (skin / 'organize_feather.png').write_bytes(b'PNG1')
            (skin / 'organize_star.png').write_bytes(b'PNG2')
            with patch.object(installer, 'STATE', fake_state):
                files = installer.plan(area / 'prefix', area / 'units')
            self.assertIn(area / 'prefix/lib/fcitx5/doubaoime.so', files)
            self.assertIn(area / 'prefix/bin/doubao-voice-overlay', files)
            self.assertIn(area / 'prefix/share/vinput/providers/doubaoime/doubao_common.py', files)
            self.assertIn(area / 'prefix/share/vinput/providers/doubaoime/streaming', files)
            self.assertIn(area / 'prefix/share/vinput/adapters/doubaoime/organize', files)
            self.assertIn(area / 'units/doubaoime-organize.service', files)
            self.assertIn(area / 'prefix/share/fcitx5/themes/Doubao-Compact-Dark/theme.conf', files)
            self.assertIn(area / 'prefix/share/fcitx5/themes/Doubao-Compact-Light/theme.conf', files)
            self.assertIn(area / 'prefix/share/fcitx5/themes/Doubao-Official-Dark/theme.conf', files)
            self.assertIn(area / 'prefix/share/fcitx5/themes/Doubao-Official-Light/theme.conf', files)
            self.assertIn(area / 'prefix/share/doubao-ime-linux/assets/organize_feather.png', files)
            self.assertIn(area / 'prefix/share/doubao-ime-linux/assets/organize_star.png', files)

    def test_configure_is_idempotent_and_preserves_existing_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            area = Path(tmp)
            prefix = area / 'local'
            cfg = area / 'config'
            (cfg / 'fcitx5/conf').mkdir(parents=True)
            (cfg / 'fcitx5/conf/classicui.conf').write_text('Font="PingFang SC 11"\nEnableFractionalScale=True\n')
            (cfg / 'fcitx5/profile').write_text(
                '[Groups/0]\nName=Default\nDefaultIM=keyboard-us\n\n'
                '[Groups/0/Items/0]\nName=keyboard-us\n\n[GroupOrder]\n0=Default\n'
            )
            (cfg / 'vinput').mkdir(parents=True)
            (cfg / 'vinput/config.json').write_text(json.dumps({
                'asr': {'active_provider': 'sherpa-onnx', 'providers': [{'id': 'sherpa-onnx', 'type': 'local'}]},
                'scenes': {'active_scene': '__raw__', 'definitions': [{'id': 'custom', 'label': 'Custom'}]},
            }))

            changed1 = installer.configure(prefix, cfg, theme='compact')
            self.assertEqual(len(changed1), 4)
            classic = (cfg / 'fcitx5/conf/classicui.conf').read_text()
            self.assertIn('Font="PingFang SC 11"', classic)
            self.assertIn('EnableFractionalScale=False', classic)
            self.assertIn('DarkTheme=Doubao-Compact-Dark', classic)
            prof = (cfg / 'fcitx5/profile').read_text()
            self.assertIn('Name=doubao', prof)
            self.assertIn('DefaultIM=doubao', prof)
            vcfg = json.loads((cfg / 'vinput/config.json').read_text())
            self.assertEqual(vcfg['asr']['active_provider'], 'provider.doubaoime.streaming')
            self.assertTrue(any(p['id'] == 'sherpa-onnx' for p in vcfg['asr']['providers']))
            self.assertTrue(any(d['id'] == 'custom' for d in vcfg['scenes']['definitions']))
            self.assertNotIn('VINPUT_ASR_ACCESS_TOKEN', json.dumps(vcfg))
            self.assertTrue(list((cfg / 'fcitx5').glob('profile.bak.*')))

            changed2 = installer.configure(prefix, cfg, theme='compact')
            self.assertEqual(changed2, [])

    def test_configure_omarchy_theme_uses_official_omarchy(self):
        with tempfile.TemporaryDirectory() as tmp:
            area = Path(tmp)
            prefix, cfg = area / 'local', area / 'config'
            (cfg / 'fcitx5/conf').mkdir(parents=True)
            (cfg / 'fcitx5/conf/classicui.conf').write_text('Theme=Doubao-Official-Light\nDarkTheme=Doubao-Official-Dark\n')
            installer.configure(prefix, cfg, theme='omarchy')
            classic = (cfg / 'fcitx5/conf/classicui.conf').read_text()
            self.assertIn('Theme=omarchy', classic)
            self.assertIn('DarkTheme=omarchy', classic)
            self.assertIn('EnableFractionalScale=False', classic)
            self.assertEqual(installer.configure(prefix, cfg, theme='omarchy'), [])

    def test_reinstall_backs_up_modified_files_and_replaces(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); manifest = root / 'manifest'; target = root / 'bin/tool'
            installer.apply({target: (b'v1', 0o755)}, manifest)
            target.write_bytes(b'custom-edit')
            installer.apply_reinstall({target: (b'v2', 0o755)}, manifest)
            self.assertEqual(target.read_bytes(), b'v2')
            self.assertTrue(list((root / 'bin').glob('tool.bak.*')))


if __name__ == '__main__':
    unittest.main()

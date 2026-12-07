from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "tools" / "bazaar_skin_manager.py"
SPEC = importlib.util.spec_from_file_location("bazaar_skin_manager", MODULE_PATH)
manager = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
sys.modules[SPEC.name] = manager
SPEC.loader.exec_module(manager)


def write_pack(root: Path) -> Path:
    pack = root / "pack"
    assets = pack / "assets"
    assets.mkdir(parents=True)
    hero_select = assets / "hero_select.png"
    small_icon = assets / "hero_icon_small.png"
    Image.new("RGBA", (32, 32), (10, 20, 30, 255)).save(hero_select)
    Image.new("RGBA", (16, 16), (30, 20, 10, 255)).save(small_icon)
    manifest = {
        "schema_version": 1,
        "id": "example.mak.default",
        "name": "Example external skin",
        "version": "1.0.0",
        "enabled": True,
        "target": {
            "game": "the-bazaar",
            "hero": "Mak",
            "skin": "Skin_MAK_01/A",
            "skin_name_contains": "MAK_01a",
        },
        "visual_replacements": [
            {
                "slot": "hero_select",
                "file": "assets/hero_select.png",
                "direct_only": True,
                "match_names": [],
            },
            {
                "slot": "hero_icon_small",
                "file": "assets/hero_icon_small.png",
                "match_names": ["Icon_FlatRough_MAK_TUI"],
            },
        ],
    }
    (pack / "mod.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    index = {
        "schema_version": 1,
        "files": {
            str(path.relative_to(pack)).replace("\\", "/"): {
                "sha256": manager.sha256_file(path),
                "bytes": path.stat().st_size,
            }
            for path in (hero_select, small_icon)
        },
    }
    (pack / "asset-index.json").write_text(
        json.dumps(index, indent=2) + "\n",
        encoding="utf-8",
    )
    return pack


def write_game(root: Path) -> Path:
    game = root / "game"
    (game / "TheBazaar_Data" / "Managed").mkdir(parents=True)
    (game / "TheBazaar.exe").write_bytes(b"fixture")
    core = game / "BepInEx" / "core"
    core.mkdir(parents=True)
    (core / "BepInEx.dll").write_bytes(b"fixture")
    (core / "BepInEx.Preloader.dll").write_bytes(b"fixture")
    (game / "winhttp.dll").write_bytes(b"fixture")
    (game / "doorstop_config.ini").write_text(
        "enabled=true\ntargetAssembly=BepInEx\\core\\BepInEx.Preloader.dll\n",
        encoding="utf-8",
    )
    return game


class ManagerTests(unittest.TestCase):
    def test_native_patch_target_prefers_first_existing_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game_dir = Path(temp)
            old = game_dir / "aa" / "old.bundle"
            new = game_dir / "aa" / "new.bundle"
            old.parent.mkdir(parents=True)
            old.write_bytes(b"old")
            deployment = {
                "target": "aa/old.bundle",
                "target_candidates": ["aa/new.bundle", "aa/old.bundle"],
            }
            game = manager.GameInstall(game_dir, None, "fixture", True)

            self.assertEqual(manager.native_patch_target(game, deployment), old.resolve())
            new.write_bytes(b"new")
            self.assertEqual(manager.native_patch_target(game, deployment), new.resolve())
            self.assertEqual(
                manager.native_patch_target_candidates(deployment),
                ("aa/new.bundle", "aa/old.bundle"),
            )

    def test_bepinex_bootstrap_rejects_archive_path_traversal(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            archive_path = Path(temp) / "unsafe.zip"
            with zipfile.ZipFile(archive_path, "w") as archive:
                for relative in manager.BEPINEX_REQUIRED_PATHS:
                    archive.writestr(relative, b"fixture")
                archive.writestr("../outside.dll", b"unsafe")
            with zipfile.ZipFile(archive_path, "r") as archive:
                with self.assertRaisesRegex(RuntimeError, "unsafe path"):
                    manager._safe_bepinex_archive_entries(archive)

    def test_bepinex_status_requires_loader_and_preloader(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            game = Path(temp) / "game"
            game.mkdir()
            status = manager.bepinex_status(game)
            self.assertFalse(status["ready"])
            self.assertIn("BepInEx/core/BepInEx.dll", status["missing"])
            self.assertIn("winhttp.dll", status["missing"])

    def test_ensure_bepinex_installs_official_payload_without_bazaarplusplus(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            (game / "TheBazaar_Data").mkdir(parents=True)
            (game / "TheBazaar.exe").write_bytes(b"fixture")
            local = root / "local"
            with mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}):
                result = manager.ensure_bepinex(game)
                self.assertTrue(result["ready"])
                self.assertTrue(result["installed"])
                self.assertEqual(result["version"], "5.4.23.5")
                self.assertTrue((game / "BepInEx" / "core" / "BepInEx.dll").is_file())
                self.assertTrue((game / "winhttp.dll").is_file())
                self.assertFalse(
                    (game / "BepInEx" / "plugins" / "BazaarPlusPlus.dll").exists()
                )
                record = json.loads(
                    manager.bepinex_bootstrap_record_path().read_text(encoding="utf-8")
                )
                self.assertEqual(record["bepinex_version"], "5.4.23.5")
                self.assertEqual(
                    record["archive"]["sha256"], manager.BEPINEX_ARCHIVE_SHA256
                )

    def test_ensure_bepinex_preserves_existing_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            plugin = game / "BepInEx" / "plugins" / "OtherMod.dll"
            plugin.parent.mkdir(parents=True)
            plugin.write_bytes(b"do-not-replace")
            local = root / "local"
            with mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}):
                result = manager.ensure_bepinex(game)
            self.assertTrue(result["ready"])
            self.assertEqual(plugin.read_bytes(), b"do-not-replace")

    def test_ensure_bepinex_does_not_mix_conflicting_partial_loader(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = root / "game"
            conflict = game / "BepInEx" / "core" / "Mono.Cecil.dll"
            conflict.parent.mkdir(parents=True)
            conflict.write_bytes(b"different-existing-version")
            local = root / "local"
            with mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}):
                with self.assertRaisesRegex(RuntimeError, "partial BepInEx"):
                    manager.ensure_bepinex(game)
            self.assertEqual(conflict.read_bytes(), b"different-existing-version")
            self.assertFalse((game / "winhttp.dll").exists())

    def test_install_many_keeps_two_professions_active_and_reversible(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            mak_pack = write_pack(root / "mak")
            dooley_pack = write_pack(root / "dooley")
            dooley_manifest_path = dooley_pack / "mod.json"
            dooley_manifest = json.loads(
                dooley_manifest_path.read_text(encoding="utf-8")
            )
            dooley_manifest["id"] = "example.dooley.default"
            dooley_manifest["target"].update(
                hero="Dooley",
                skin="Skin_DOO_01/A",
                skin_name_contains="DOO_01a",
            )
            dooley_manifest["visual_replacements"] = []
            dooley_manifest_path.write_text(
                json.dumps(dooley_manifest, indent=2) + "\n",
                encoding="utf-8",
            )
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            local = root / "local"
            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(manager, "native_patch_specs", return_value=[]),
            ):
                record = manager.install_many(
                    runtime,
                    [mak_pack, dooley_pack],
                    manager.explicit_install(game),
                )
                self.assertEqual(record["schema_version"], 4)
                self.assertEqual(
                    {item["id"] for item in record["packs"]},
                    {"example.mak.default", "example.dooley.default"},
                )
                self.assertTrue(manager.installation_diagnostics()["healthy"])
                deployed = [Path(item["path"]) for item in record["packs"]]
                removed = manager.uninstall()
                self.assertTrue(all(str(path) in removed for path in deployed))
                self.assertTrue(all(not path.exists() for path in deployed))

    def test_install_many_rejects_duplicate_profession_skin_targets(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = write_pack(root / "first")
            second = write_pack(root / "second")
            manifest_path = second / "mod.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["id"] = "example.mak.alternate"
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n",
                encoding="utf-8",
            )
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LOCALAPPDATA": str(root / "local")},
                ),
                mock.patch.object(manager, "native_patch_specs", return_value=[]),
            ):
                with self.assertRaisesRegex(
                    RuntimeError,
                    "duplicate enabled skin target",
                ):
                    manager.install_many(
                        runtime,
                        [first, second],
                        manager.explicit_install(game),
                    )

    def test_install_many_records_spine_requests_in_same_transaction(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            request = {"schema_version": 1, "adapter_id": "mak-default"}
            normalized = {
                **request,
                "deployed_bundles": [{"target": "skin_mak_01_assets_all.bundle"}],
            }
            spine = mock.Mock()
            spine.spine_patch_plan_issues.return_value = []
            spine.prepare_spine_native_patches.side_effect = (
                lambda requests, _game, _staging, prepared: (
                    prepared,
                    [normalized],
                )
            )
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LOCALAPPDATA": str(root / "local")},
                ),
                mock.patch.object(manager, "native_patch_specs", return_value=[]),
                mock.patch.object(manager, "_spine_module", return_value=spine),
            ):
                record = manager.install_many(
                    runtime,
                    [pack],
                    manager.explicit_install(game),
                    spine_requests=[request],
                )
            self.assertEqual(record["schema_version"], 4)
            self.assertEqual(record["spine_replacements"], [normalized])
            spine.prepare_spine_native_patches.assert_called_once()

    def test_redeploying_skin_packs_preserves_existing_spine_requests(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            request = {"schema_version": 1, "adapter_id": "mak-default"}
            normalized = {
                **request,
                "deployed_bundles": [{"target": "skin_mak_01_assets_all.bundle"}],
            }
            spine = mock.Mock()
            spine.spine_patch_plan_issues.return_value = []
            spine.prepare_spine_native_patches.side_effect = (
                lambda requests, _game, _staging, prepared: (
                    prepared,
                    [normalized],
                )
            )
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LOCALAPPDATA": str(root / "local")},
                ),
                mock.patch.object(manager, "native_patch_specs", return_value=[]),
                mock.patch.object(manager, "_spine_module", return_value=spine),
            ):
                first = manager.install_many(
                    runtime,
                    [pack],
                    manager.explicit_install(game),
                    spine_requests=[request],
                )
                deployed_pack = Path(first["packs"][0]["path"])
                redeploy_pack = root / "redeploy-pack"
                shutil.copytree(deployed_pack, redeploy_pack)
                second = manager.install_many(
                    runtime,
                    [redeploy_pack],
                    manager.explicit_install(game),
                )

            self.assertEqual(second["spine_replacements"], [normalized])
            self.assertEqual(spine.prepare_spine_native_patches.call_count, 2)

    def test_missing_target_adapter_reports_one_actionable_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pack = write_pack(Path(temp))
            manifest_path = pack / "mod.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["target"]["hero"] = "UnknownHero"
            manifest["target"]["skin"] = "Skin_UNK_01/A"
            manifest["adapter"] = {"id": "unknown-default", "version": 1}
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n",
                encoding="utf-8",
            )

            errors = manager.validate_pack(pack)

            self.assertEqual(
                sum("no verified adapter for target" in item for item in errors),
                1,
            )
            self.assertTrue(any("update Skin Manager" in item for item in errors))
            self.assertFalse(any("slot is not declared" in item for item in errors))

    def test_adapter_claim_binds_visual_contract_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pack = write_pack(Path(temp))
            manifest_path = pack / "mod.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["adapter"] = {"id": "mak-default", "version": 1}
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n",
                encoding="utf-8",
            )
            errors = manager.validate_pack(pack)
            self.assertTrue(
                any("deployment does not match verified adapter" in item for item in errors)
            )

    def test_native_patch_specs_expand_additional_deployments(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pack = write_pack(Path(temp))
            manifest_path = pack / "mod.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            replacement = next(
                item
                for item in manifest["visual_replacements"]
                if item["slot"] == "hero_icon_small"
            )
            replacement["deployment"] = {
                "mode": manager.PRELOAD_TEXTURE_MODE,
                "target": "TheBazaar_Data/first-icon.bundle",
                "asset_name": "Icon_FlatRough_MAK_TUI",
                "unity_version": "6000.3.11f1",
                "target_size": [256, 256],
                "supported_original_sha256": ["0" * 64],
            }
            replacement["additional_deployments"] = [
                {
                    **replacement["deployment"],
                    "target": "TheBazaar_Data/second-icon.bundle",
                    "asset_name": "SecondIcon",
                }
            ]
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n",
                encoding="utf-8",
            )

            specs = [
                item
                for item in manager.native_patch_specs(pack)
                if item["slot"] == "hero_icon_small"
            ]

            self.assertEqual(len(specs), 2)
            self.assertEqual(
                {item["deployment"]["asset_name"] for item in specs},
                {"Icon_FlatRough_MAK_TUI", "SecondIcon"},
            )
            self.assertTrue(
                all("additional_deployments" not in item for item in specs)
            )

    def _native_patch_fixture(self, root: Path) -> tuple[Path, Path, Path]:
        pack = write_pack(root)
        manifest_path = pack / "mod.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        replacement = next(
            item
            for item in manifest["visual_replacements"]
            if item["slot"] == "hero_icon_small"
        )
        target_relative = Path("TheBazaar_Data") / "native-icon.bundle"
        original = b"original-unity-bundle"
        replacement["deployment"] = {
            "mode": "preload_unity_texture2d",
            "target": target_relative.as_posix(),
            "asset_name": "Icon_FlatRough_MAK_TUI",
            "unity_version": "6000.3.11f1",
            "target_size": [256, 256],
            "supported_original_sha256": [
                hashlib.sha256(original).hexdigest()
            ],
        }
        manifest_path.write_text(
            json.dumps(manifest, indent=2) + "\n",
            encoding="utf-8",
        )
        game = write_game(root)
        target = game / target_relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(original)
        catalog = (
            game
            / "TheBazaar_Data"
            / "StreamingAssets"
            / "aa"
            / "catalog.bin"
        )
        catalog.parent.mkdir(parents=True, exist_ok=True)
        catalog.write_bytes(
            target.name.encode("utf-8")
            + (b"\x00" * 59)
            + bytes.fromhex("11111111")[::-1]
        )
        runtime = root / "BazaarSkinManager.Runtime.dll"
        runtime.write_bytes(b"runtime")
        return pack, game, runtime

    def test_zero_crc_catalog_entries_are_left_unpatched(self) -> None:
        def entry(name: str, crc: bytes) -> bytes:
            return (
                name.encode("utf-8")
                + b"\x20\x00\x00\x00"
                + b"0123456789abcdef0123456789abcdef"
                + b"\x01\x14\x03\x00\xe3\xc4\x05\x00"
                + crc
                + b"\xaa\x9b\xc0\x00"
                + b"\xff" * 128
            )

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            game = write_game(root)
            catalog = game / "TheBazaar_Data" / "StreamingAssets" / "aa" / "catalog.bin"
            catalog.parent.mkdir(parents=True, exist_ok=True)
            catalog.write_bytes(
                entry("zero.bundle", b"\x00" * 4)
                + entry("checked.bundle", bytes.fromhex("11111111"))
            )
            install = manager.GameInstall(game, None, "1", True)
            item = {"original_crc32": "11111111", "patched_crc32": "22222222"}
            with mock.patch.object(manager, "manager_root", return_value=root):
                self.assertIsNone(
                    manager.prepare_native_catalog_patch(
                        [dict(item, target=str(root / "zero.bundle"))],
                        install,
                        root,
                    )
                )
                prepared = manager.prepare_native_catalog_patch(
                    [
                        dict(item, target=str(root / "zero.bundle")),
                        dict(item, target=str(root / "checked.bundle")),
                    ],
                    install,
                    root,
                )
            self.assertEqual(
                [value["bundle"] for value in prepared["entries"]],
                ["checked.bundle"],
            )
            with mock.patch.object(manager, "manager_root", return_value=root):
                with self.assertRaisesRegex(RuntimeError, "Expected one CRC"):
                    manager.prepare_native_catalog_patch(
                        [
                            dict(
                                item,
                                original_crc32="33333333",
                                target=str(root / "checked.bundle"),
                            )
                        ],
                        install,
                        root,
                    )

    def test_parse_libraryfolders(self) -> None:
        text = r'''
        "libraryfolders"
        {
            "0" { "path" "C:\\Program Files (x86)\\Steam" }
            "1" { "path" "D:\\SteamLibrary" }
        }
        '''
        self.assertEqual(
            manager.parse_libraryfolders(text)[-1],
            Path(r"D:\SteamLibrary"),
        )

    def test_common_steam_locations_cover_every_drive_layout(self) -> None:
        locations = manager.common_steam_locations(
            [Path("C:/"), Path("E:/")]
        )
        self.assertIn(Path(r"C:\SteamLibrary"), locations)
        self.assertIn(Path(r"E:\Program Files (x86)\Steam"), locations)

    def test_detect_install_from_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            steamapps = root / "steamapps"
            game = steamapps / "common" / "The Bazaar"
            game.mkdir(parents=True)
            (game / "TheBazaar.exe").write_bytes(b"fixture")
            (game / "TheBazaar_Data").mkdir()
            (steamapps / f"appmanifest_{manager.APP_ID}.acf").write_text(
                '"AppState" { "installdir" "The Bazaar" "buildid" "12345" }',
                encoding="utf-8",
            )
            installs = manager.detect_installs([root])
            self.assertEqual(len(installs), 1)
            self.assertTrue(installs[0].complete)
            self.assertEqual(installs[0].build_id, "12345")

    def test_launch_game_uses_steam_applaunch(self) -> None:
        install = manager.GameInstall(
            Path(r"E:\SteamLibrary\steamapps\common\The Bazaar"),
            None,
            "12345",
            True,
        )
        steam = Path(r"C:\Program Files (x86)\Steam\steam.exe")
        with (
            mock.patch.object(
                manager,
                "preferred_game_install",
                return_value=install,
            ),
            mock.patch.object(
                manager,
                "find_steam_executable",
                return_value=steam,
            ),
            mock.patch.object(manager.subprocess, "Popen") as popen,
        ):
            result = manager.launch_game()
        popen.assert_called_once_with(
            [str(steam), "-applaunch", manager.APP_ID],
            cwd=str(steam.parent),
        )
        self.assertEqual(result["method"], "steam_executable")

    def test_external_pack_is_valid(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(manager.validate_pack(write_pack(Path(temp))), [])

    def test_pack_hash_tampering_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pack = write_pack(Path(temp))
            (pack / "assets" / "hero_icon_small.png").write_bytes(b"changed")
            self.assertIn(
                "hash mismatch: assets/hero_icon_small.png",
                manager.validate_pack(pack),
            )

    def test_direct_only_slot_requires_explicit_marker(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            pack = write_pack(Path(temp))
            manifest_path = pack / "mod.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["visual_replacements"][0].pop("direct_only")
            manifest_path.write_text(
                json.dumps(manifest, indent=2) + "\n",
                encoding="utf-8",
            )
            self.assertIn(
                "missing match_names for hero_select",
                manager.validate_pack(pack),
            )

    def test_cli_requires_an_external_pack_for_pack_commands(self) -> None:
        with self.assertRaisesRegex(ValueError, "--pack is required"):
            manager.choose_pack(argparse.Namespace(pack=None))

    def test_install_and_uninstall_are_reversible(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            local = root / "local"
            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(manager, "native_patch_specs", return_value=[]),
            ):
                record = manager.install(
                    runtime,
                    pack,
                    manager.explicit_install(game),
                )
                self.assertEqual(record["schema_version"], 4)
                self.assertEqual(len(record["packs"]), 1)
                self.assertEqual(
                    record["manager"]["version"],
                    manager.MANAGER_VERSION,
                )
                self.assertIsNone(record["runtime"]["version"])
                self.assertEqual(record["pack"]["version"], "1.0.0")
                self.assertEqual(
                    record["runtime"]["sha256"],
                    manager.sha256_file(runtime),
                )
                plugin = Path(record["plugin"]["path"])
                deployed_pack = Path(record["pack"]["path"])
                compatibility = Path(record["runtime_compatibility"]["path"])
                runtime_config = Path(record["runtime_config"]["path"])
                self.assertTrue(plugin.is_file())
                self.assertTrue(deployed_pack.is_dir())
                self.assertTrue(compatibility.is_file())
                self.assertTrue(runtime_config.is_file())
                self.assertIn(
                    f"ModsRoot = {(local / 'BazaarSkinManager' / 'TheBazaar' / 'mods').resolve()}",
                    runtime_config.read_text(encoding="utf-8"),
                )
                removed = manager.uninstall()
                self.assertIn(str(plugin), removed)
                self.assertIn(str(deployed_pack), removed)
                self.assertIn(str(compatibility), removed)
                self.assertFalse(plugin.exists())
                self.assertFalse(deployed_pack.exists())

    def test_spine_success_suppresses_static_slot_but_keeps_fallback_payload(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            manifest_path = pack / "mod.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["adapter"] = {"id": "mak-default", "version": 1}
            manifest["animation"] = {
                "mode": "spine",
                "files": [],
                "runtime_ready": False,
            }
            manifest["visual_replacements"].append(
                {
                    "slot": "standing_overlay",
                    "file": "assets/hero_select.png",
                    "direct_only": True,
                    "match_names": [],
                }
            )
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            request = {
                "schema_version": 1,
                "adapter_id": "mak-default",
                "suppress_visual_slots": ["standing_overlay"],
            }
            spine = mock.Mock()
            spine.prepare_spine_native_patches.return_value = ([], [request])
            with (
                mock.patch.dict(
                    "os.environ", {"LOCALAPPDATA": str(root / "local")}
                ),
                mock.patch.object(manager, "validate_pack", return_value=[]),
                mock.patch.object(
                    manager, "spine_patch_plan_issues", return_value=[]
                ),
                mock.patch.object(
                    manager, "prepare_native_patches_many", return_value=[]
                ) as prepare,
                mock.patch.object(manager, "_spine_module", return_value=spine),
            ):
                record = manager.install_many(
                    runtime,
                    [pack],
                    manager.explicit_install(game),
                    spine_requests=[request],
                )
            deployed = json.loads(
                (Path(record["pack"]["path"]) / "mod.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertTrue(deployed["animation"]["runtime_ready"])
            self.assertEqual(
                deployed["animation"]["suppress_visual_slots"],
                ["standing_overlay"],
            )
            self.assertIn(
                "standing_overlay",
                {item["slot"] for item in deployed["visual_replacements"]},
            )
            self.assertTrue(prepare.call_args.kwargs["excluded_slots_by_pack"])

    def test_spine_failure_reenables_static_slot_in_same_deployment(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            manifest_path = pack / "mod.json"
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest["adapter"] = {"id": "mak-default", "version": 1}
            manifest["animation"] = {
                "mode": "spine",
                "files": [],
                "runtime_ready": False,
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            request = {
                "schema_version": 1,
                "adapter_id": "mak-default",
                "suppress_visual_slots": ["standing_overlay"],
            }
            spine = mock.Mock()
            spine.prepare_spine_native_patches.side_effect = RuntimeError(
                "Spine contract changed"
            )
            with (
                mock.patch.dict(
                    "os.environ", {"LOCALAPPDATA": str(root / "local")}
                ),
                mock.patch.object(manager, "validate_pack", return_value=[]),
                mock.patch.object(
                    manager, "spine_patch_plan_issues", return_value=[]
                ),
                mock.patch.object(
                    manager, "prepare_native_patches_many", side_effect=[[], []]
                ) as prepare,
                mock.patch.object(manager, "_spine_module", return_value=spine),
            ):
                record = manager.install_many(
                    runtime,
                    [pack],
                    manager.explicit_install(game),
                    spine_requests=[request],
                )
            deployed = json.loads(
                (Path(record["pack"]["path"]) / "mod.json").read_text(
                    encoding="utf-8"
                )
            )
            self.assertFalse(deployed["animation"]["runtime_ready"])
            self.assertEqual(prepare.call_count, 2)
            self.assertNotIn(
                "excluded_slots_by_pack", prepare.call_args_list[1].kwargs
            )
            self.assertTrue(
                any(
                    "Spine contract changed" in warning
                    for warning in record["deployment_warnings"]
                )
            )

    def test_runtime_metadata_version_is_independent_from_pack(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            game = write_game(root)
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            (root / "runtime-build.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "component": "runtime-adapter",
                        "version": "7.4.2",
                        "sha256": manager.sha256_file(runtime),
                    }
                ),
                encoding="utf-8",
            )
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LOCALAPPDATA": str(root / "local")},
                ),
                mock.patch.object(
                    manager,
                    "native_patch_specs",
                    return_value=[],
                ),
            ):
                record = manager.install(
                    runtime,
                    pack,
                    manager.explicit_install(game),
                )
                diagnostics = manager.installation_diagnostics()
            self.assertEqual(record["manager"]["version"], manager.MANAGER_VERSION)
            self.assertEqual(record["runtime"]["version"], "7.4.2")
            self.assertEqual(record["pack"]["version"], "1.0.0")
            self.assertEqual(
                diagnostics["components"]["runtime"]["version"],
                "7.4.2",
            )

    def test_native_texture_patch_is_backed_up_and_restored(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            original = target.read_bytes()
            local = root / "local"

            def fake_patcher(_source, output, _image, **_kwargs):
                output.write_bytes(b"prepatched-unity-bundle")
                return {
                    "output_sha256": manager.sha256_file(output),
                    "source_crc32": "11111111",
                    "output_crc32": "22222222",
                }

            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(
                    manager,
                    "_load_bundle_patcher",
                    return_value=fake_patcher,
                ),
            ):
                record = manager.install(
                    runtime,
                    pack,
                    manager.explicit_install(game),
                )
                patch = record["native_patches"][0]
                catalog_patch = record["native_catalog_patch"]
                self.assertEqual(
                    target.read_bytes(),
                    b"prepatched-unity-bundle",
                )
                self.assertEqual(Path(patch["backup"]).read_bytes(), original)
                self.assertEqual(
                    Path(catalog_patch["target"]).read_bytes()[-4:],
                    bytes.fromhex("22222222")[::-1],
                )
                self.assertTrue(manager.installation_diagnostics()["healthy"])
                manager.uninstall()
            self.assertEqual(target.read_bytes(), original)
            self.assertFalse(Path(patch["backup"]).exists())
            self.assertEqual(
                Path(catalog_patch["target"]).read_bytes()[-4:],
                bytes.fromhex("11111111")[::-1],
            )
            self.assertFalse(Path(catalog_patch["backup"]).exists())

    def test_unknown_bundle_hash_uses_exact_structural_compatibility(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            target.write_bytes(b"steam-content-update-with-same-structure")

            def fake_patcher(_source, output, _image, **_kwargs):
                output.write_bytes(b"compatibility-mode-patch")
                return {
                    "output_sha256": manager.sha256_file(output),
                    "source_crc32": "11111111",
                    "output_crc32": "22222222",
                }

            with (
                mock.patch.dict(
                    "os.environ", {"LOCALAPPDATA": str(root / "local")}
                ),
                mock.patch.object(
                    manager, "_load_bundle_patcher", return_value=fake_patcher
                ),
            ):
                record = manager.install(
                    runtime, pack, manager.explicit_install(game)
                )

            self.assertEqual(target.read_bytes(), b"compatibility-mode-patch")
            self.assertEqual(len(record["native_patches"]), 1)
            self.assertTrue(record["compatibility_notes"])
            self.assertEqual(record["deployment_warnings"], [])

    def test_incompatible_native_structure_degrades_to_runtime_only(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            original = target.read_bytes()

            with (
                mock.patch.dict(
                    "os.environ", {"LOCALAPPDATA": str(root / "local")}
                ),
                mock.patch.object(
                    manager,
                    "_load_bundle_patcher",
                    return_value=mock.Mock(
                        side_effect=RuntimeError("Texture2D contract changed")
                    ),
                ),
            ):
                record = manager.install(
                    runtime, pack, manager.explicit_install(game)
                )

            self.assertEqual(target.read_bytes(), original)
            self.assertEqual(record["native_patches"], [])
            self.assertIsNone(record["native_catalog_patch"])
            self.assertTrue(Path(record["plugin"]["path"]).is_file())
            self.assertTrue(Path(record["pack"]["path"]).is_dir())
            self.assertTrue(
                any(
                    "Texture2D contract changed" in warning
                    for warning in record["deployment_warnings"]
                )
            )

    def test_uninstall_completes_best_effort_when_a_bundle_changed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            local = root / "local"

            def fake_patcher(_source, output, _image, **_kwargs):
                output.write_bytes(b"prepatched-unity-bundle")
                return {
                    "output_sha256": manager.sha256_file(output),
                    "source_crc32": "11111111",
                    "output_crc32": "22222222",
                }

            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(
                    manager,
                    "_load_bundle_patcher",
                    return_value=fake_patcher,
                ),
            ):
                record = manager.install(
                    runtime,
                    pack,
                    manager.explicit_install(game),
                )
                backup = Path(record["native_patches"][0]["backup"])
                target.write_bytes(b"steam-updated-bundle")
                removed = manager.uninstall()
            self.assertEqual(target.read_bytes(), b"steam-updated-bundle")
            self.assertTrue(backup.exists())
            manager_dir = (
                local / "BazaarSkinManager" / "TheBazaar" / "manager"
            )
            self.assertFalse((manager_dir / "install-manifest.json").exists())
            warning = manager_dir / "last-uninstall-warnings.json"
            self.assertIn(str(warning), removed)
            payload = json.loads(warning.read_text(encoding="utf-8"))
            self.assertTrue(payload["warnings"])
            self.assertEqual(payload["retained_backups"], [str(backup)])

    def test_redeploy_retires_transaction_fully_rebased_by_steam(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            catalog = (
                game / "TheBazaar_Data" / "StreamingAssets" / "aa" / "catalog.bin"
            )
            local = root / "local"

            def fake_patcher(_source, output, _image, **_kwargs):
                output.write_bytes(b"prepatched-unity-bundle")
                return {
                    "output_sha256": manager.sha256_file(output),
                    "source_crc32": "11111111",
                    "output_crc32": "22222222",
                }

            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(
                    manager,
                    "_load_bundle_patcher",
                    return_value=fake_patcher,
                ),
            ):
                record = manager.install(
                    runtime,
                    pack,
                    manager.explicit_install(game),
                )
                backup = Path(record["native_patches"][0]["backup"])
                catalog_backup = Path(record["native_catalog_patch"]["backup"])
                updated_bundle = b"steam-updated-official-bundle"
                updated_catalog = b"steam-updated-official-catalog"
                target.write_bytes(updated_bundle)
                catalog.write_bytes(updated_catalog)
                manifest_path = pack / "mod.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                deployment = next(
                    item["deployment"]
                    for item in manifest["visual_replacements"]
                    if item.get("deployment")
                )
                deployment["supported_original_sha256"].append(
                    hashlib.sha256(updated_bundle).hexdigest()
                )
                manifest_path.write_text(
                    json.dumps(manifest, indent=2) + "\n",
                    encoding="utf-8",
                )
                # Steam also changes an executable fingerprint during a real
                # update, which authorizes the rebased-transaction check.
                (game / "TheBazaar.exe").write_bytes(b"steam-updated-executable")

                removed = manager.retire_rebased_deployment(
                    manager.GameInstall(game, None, "24570932", True),
                    [pack],
                )

            self.assertTrue(removed)
            self.assertEqual(updated_bundle, target.read_bytes())
            self.assertEqual(updated_catalog, catalog.read_bytes())
            self.assertFalse(backup.exists())
            self.assertFalse(catalog_backup.exists())
            self.assertFalse(
                (local / "BazaarSkinManager" / "TheBazaar" / "manager" /
                 "install-manifest.json").exists()
            )

    def test_redeploy_uses_current_adapter_contract_for_stale_installed_pack(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            catalog = (
                game / "TheBazaar_Data" / "StreamingAssets" / "aa" / "catalog.bin"
            )
            local = root / "local"

            def fake_patcher(_source, output, _image, **_kwargs):
                output.write_bytes(b"prepatched-unity-bundle")
                return {
                    "output_sha256": manager.sha256_file(output),
                    "source_crc32": "11111111",
                    "output_crc32": "22222222",
                }

            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(
                    manager,
                    "_load_bundle_patcher",
                    return_value=fake_patcher,
                ),
            ):
                manager.install(runtime, pack, manager.explicit_install(game))
                updated_bundle = b"steam-updated-official-bundle"
                target.write_bytes(updated_bundle)
                catalog.write_bytes(b"steam-updated-official-catalog")
                (game / "TheBazaar.exe").write_bytes(b"steam-updated-executable")

                adapter = mock.Mock()
                adapter.supports_build.return_value = True
                adapter.payload = {
                    "visual_replacements": [
                        {
                            "slot": "store_image",
                            "deployment": {
                                "mode": manager.PRELOAD_TEXTURE_MODE,
                                "target": "TheBazaar_Data/native-icon.bundle",
                                "asset_name": "NativeIcon",
                                "supported_original_sha256": [
                                    hashlib.sha256(updated_bundle).hexdigest()
                                ],
                            },
                        }
                    ]
                }
                registry = mock.Mock(records=[adapter])
                with mock.patch.object(
                    manager,
                    "_load_adapter_registry",
                    return_value=registry,
                ):
                    # No replacement pack covers the previously deployed
                    # target. This matches changing another hero after Steam
                    # updated an older Mak deployment.
                    removed = manager.retire_rebased_deployment(
                        manager.GameInstall(game, None, "24570932", True),
                        [],
                    )

            self.assertTrue(removed)
            self.assertEqual(updated_bundle, target.read_bytes())
            self.assertFalse(
                (local / "BazaarSkinManager" / "TheBazaar" / "manager" /
                 "install-manifest.json").exists()
            )

    def test_catalog_only_steam_reset_restores_verified_original_bundles(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            catalog = (
                game / "TheBazaar_Data" / "StreamingAssets" / "aa" / "catalog.bin"
            )
            local = root / "local"
            original_bundle = target.read_bytes()
            original_catalog = catalog.read_bytes()

            def fake_patcher(_source, output, _image, **_kwargs):
                output.write_bytes(b"prepatched-unity-bundle")
                return {
                    "output_sha256": manager.sha256_file(output),
                    "source_crc32": "11111111",
                    "output_crc32": "22222222",
                }

            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(
                    manager,
                    "_load_bundle_patcher",
                    return_value=fake_patcher,
                ),
            ):
                manager.install(runtime, pack, manager.explicit_install(game))
                self.assertEqual(b"prepatched-unity-bundle", target.read_bytes())
                # Steam publishes a changed catalog that again requests the
                # original bundle CRC, but leaves the locally modified bundle.
                updated_catalog = b"new-build\x00" + original_catalog
                catalog.write_bytes(updated_catalog)
                (game / "TheBazaar.exe").write_bytes(b"steam-updated-executable")

                restored = manager.reconcile_catalog_reset_bundles(
                    manager.GameInstall(game, None, "24720155", True)
                )
                removed = manager.retire_rebased_deployment(
                    manager.GameInstall(game, None, "24720155", True),
                    [pack],
                )

            self.assertEqual(1, len(restored))
            self.assertTrue(Path(restored[0]).samefile(target))
            self.assertTrue(removed)
            self.assertEqual(original_bundle, target.read_bytes())
            self.assertEqual(updated_catalog, catalog.read_bytes())
            self.assertFalse(
                (local / "BazaarSkinManager" / "TheBazaar" / "manager" /
                 "install-manifest.json").exists()
            )

    def test_rebased_bundle_with_old_patched_catalog_still_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack, game, runtime = self._native_patch_fixture(root)
            target = game / "TheBazaar_Data" / "native-icon.bundle"
            local = root / "local"

            def fake_patcher(_source, output, _image, **_kwargs):
                output.write_bytes(b"prepatched-unity-bundle")
                return {
                    "output_sha256": manager.sha256_file(output),
                    "source_crc32": "11111111",
                    "output_crc32": "22222222",
                }

            with (
                mock.patch.dict("os.environ", {"LOCALAPPDATA": str(local)}),
                mock.patch.object(
                    manager,
                    "_load_bundle_patcher",
                    return_value=fake_patcher,
                ),
            ):
                manager.install(runtime, pack, manager.explicit_install(game))
                updated_bundle = b"steam-updated-official-bundle"
                target.write_bytes(updated_bundle)
                manifest_path = pack / "mod.json"
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                deployment = next(
                    item["deployment"]
                    for item in manifest["visual_replacements"]
                    if item.get("deployment")
                )
                deployment["supported_original_sha256"].append(
                    hashlib.sha256(updated_bundle).hexdigest()
                )
                manifest_path.write_text(
                    json.dumps(manifest, indent=2) + "\n",
                    encoding="utf-8",
                )
                (game / "TheBazaar.exe").write_bytes(b"steam-updated-executable")

                removed = manager.retire_rebased_deployment(
                    manager.GameInstall(game, None, "24570932", True),
                    [pack],
                )

            self.assertEqual([], removed)
            self.assertTrue(
                (local / "BazaarSkinManager" / "TheBazaar" / "manager" /
                 "install-manifest.json").is_file()
            )

    def test_install_preserves_unrelated_bepinex_plugins(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            game = write_game(root)
            other = (
                game
                / "BepInEx"
                / "plugins"
                / "UnrelatedPlugin"
                / "UnrelatedPlugin.dll"
            )
            other.parent.mkdir(parents=True)
            other.write_bytes(b"community-plugin")
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LOCALAPPDATA": str(root / "local")},
                ),
                mock.patch.object(manager, "native_patch_specs", return_value=[]),
            ):
                manager.install(
                    runtime,
                    pack,
                    manager.explicit_install(game),
                )
                manager.uninstall()
            self.assertEqual(other.read_bytes(), b"community-plugin")

    def test_doctor_detects_game_update_and_recovers_after_redeploy(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            pack = write_pack(root)
            game = write_game(root)
            executable = game / "TheBazaar.exe"
            runtime = root / "BazaarSkinManager.Runtime.dll"
            runtime.write_bytes(b"runtime")
            install = manager.GameInstall(game, None, "24001960", True)
            with (
                mock.patch.dict(
                    "os.environ",
                    {"LOCALAPPDATA": str(root / "local")},
                ),
                mock.patch.object(manager, "detect_installs", return_value=[]),
                mock.patch.object(manager, "native_patch_specs", return_value=[]),
            ):
                manager.install(runtime, pack, install)
                self.assertTrue(manager.installation_diagnostics()["healthy"])
                executable.write_bytes(b"unknown-steam-update")
                changed = manager.installation_diagnostics()
                self.assertTrue(changed["update_required"])
                self.assertFalse(changed["healthy"])
                self.assertIn("plan-install", changed["repair_command"])
                manager.install(runtime, pack, install)
                repaired = manager.installation_diagnostics()
                self.assertTrue(repaired["healthy"])
                self.assertFalse(
                    repaired["checks"]["game_update_detected"]
                )

    def test_manager_storage_and_plugin_paths_are_generic(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with mock.patch.dict(
                "os.environ",
                {"LOCALAPPDATA": str(root)},
            ):
                self.assertEqual(
                    manager.manager_root(),
                    root / "BazaarSkinManager" / "TheBazaar" / "manager",
                )
                self.assertEqual(
                    manager.mods_root(),
                    root / "BazaarSkinManager" / "TheBazaar" / "mods",
                )


if __name__ == "__main__":
    unittest.main()

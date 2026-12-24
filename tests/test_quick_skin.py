import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import bazaar_skin_manager as manager
from build_audit import probe_source
from idle_motion import LoopPreview, PRESETS, make_rig, pose_vertices, write_package
from mod_studio_core import StudioWorkspace
from quick_skin import create_skin, load_image
from skin_library_core import AssetLibrary
from spine_manager_core import automatic_spine_scale, import_spine_package
from spine_static_preview import render_setup_pose


class QuickSkinTests(unittest.TestCase):
    def setUp(self):
        cache = tempfile.TemporaryDirectory()
        self.addCleanup(cache.cleanup)
        self.root = Path(cache.name)
        self.pic = Image.new("RGBA", (96, 160))
        draw = ImageDraw.Draw(self.pic)
        draw.rectangle((21, 10, 71, 77), fill="red")
        draw.rectangle((15, 78, 82, 149), fill="blue")
        self.png = self.root / "figure.png"
        self.pic.save(self.png)

    def test_mesh_closes_moves_and_never_folds(self):
        for preset in PRESETS:
            rig = make_rig(self.pic, preset)
            self.assertTrue(rig["skeleton"]["hash"])
            mesh = rig["skins"][0]["attachments"]["body"]["figure"]
            self.assertEqual(len(mesh["uvs"]), 1026)
            self.assertEqual(pose_vertices(rig, 0), pose_vertices(rig, 1))
            self.assertNotEqual(pose_vertices(rig, 0), pose_vertices(rig, .25))
            for frame in range(32):
                points = pose_vertices(rig, frame / 32)
                indices = iter(mesh["triangles"])
                for i, j, k in zip(indices, indices, indices):
                    (x, y), (u, v), (s, t) = points[i], points[j], points[k]
                    self.assertLess((u-x)*(t-y) - (v-y)*(s-x), 0)
            preview = LoopPreview(self.pic, rig, (280, 320))
            self.assertEqual(preview.frame(0).tobytes(), preview.frame(1).tobytes())
            self.assertNotEqual(preview.frame(0).tobytes(), preview.frame(.75).tobytes())

    def test_spine_round_trip_preserves_top_and_bottom(self):
        rig = make_rig(self.pic)
        write_package(self.pic, rig, self.root / "package")
        pkg = import_spine_package(self.root / "package", self.root / "normalized")
        self.assertEqual(pkg.animations, ("idle",))
        pose = render_setup_pose(pkg, pixels_per_spine_unit=1).image
        self.assertEqual(pose.getpixel((50, 30))[:3], (255, 0, 0))
        self.assertEqual(pose.getpixel((50, 120))[:3], (0, 0, 255))

    def test_automatic_scale_does_not_double_apply_atlas_resolution(self):
        item = Mock()
        item.read_typetree.return_value = {"scale": .011}
        with patch("spine_manager_core._named", return_value=(item, None)):
            scale = automatic_spine_scale(None, "Skin", None, 280, make_rig(self.pic))
            self.assertAlmostEqual(scale, .022)

    def test_blank_input_does_not_publish(self):
        Image.new("RGBA", (128, 128)).save(self.png)
        with self.assertRaises(ValueError):
            create_skin(character=self.png, name="Blank", adapter_id="mak-default", root=self.root)
        self.assertFalse(list(self.root.glob("local.idle.*")))

    def test_flat_background_is_removed_but_authoritative_alpha_is_kept(self):
        opaque = Image.new("RGB", self.pic.size, "#00ff00")
        opaque.paste(self.pic, mask=self.pic.getchannel("A"))
        path = self.root / "flat.png"
        opaque.save(path)
        cut = load_image(path, foreground=True)
        self.assertEqual(cut.getpixel((0, 0))[3], 0)
        self.assertEqual(cut.getpixel((45, 45)), (255, 0, 0, 255))
        self.assertEqual(load_image(self.png, foreground=True).tobytes(), self.pic.tobytes())

    def test_one_picture_offline_to_portable_rig_and_cross_hero_deployment(self):
        ws, skipped = create_skin(character=self.png, name="One", adapter_id="mak-default",
                                  root=self.root, badge_root=self.root)
        self.assertEqual(skipped, ["hero_select"])
        self.assertNotIn("portrait_background", ws.state["visual_slots"])
        self.assertIsNotNone(ws.visual_path("standing_overlay"))
        self.assertFalse(ws.state["animation"]["runtime_ready"])
        library = AssetLibrary(self.root / "library")
        library.register_workspace(ws)
        library.register_workspace(ws)
        self.assertEqual(len(library.assets), 3)
        package = ws.export_zip(self.root / "skin.zip")
        with zipfile.ZipFile(package) as archive:
            self.assertIn("animation/skeleton.atlas", archive.namelist())
            self.assertNotIn(str(self.root), archive.read("mod.json").decode())
        other = StudioWorkspace.create("imported", root=self.root)
        other.import_zip(package)
        self.assertFalse(other.validation_errors())
        target = dict(hero="Jules", skin="Skin_JUL_01/A", skin_name_contains="JUL_01a")
        with patch.object(StudioWorkspace, "deploy_many") as deploy:
            StudioWorkspace.deploy_assignments([(other, target)])
        state = deploy.call_args.args[0][0].state
        self.assertEqual(state["animation"]["mode"], "spine")
        self.assertEqual(state["target"]["hero"], "Jules")
        self.assertEqual(other.state["target"]["hero"], "Mak")

    def test_older_pack_clone_never_edits_original(self):
        source = StudioWorkspace.create("original", root=self.root, hero="Mak",
                                        skin="Skin_MAK_01/A", skin_name_contains="MAK_01a")
        art = source.import_visual("standing_overlay", self.png)
        before = source.state_path.read_bytes()
        result, skipped = create_skin(character=art, name="Clone", adapter_id="mak-default",
                                      root=self.root, source=source)
        self.assertFalse(skipped)
        self.assertNotEqual(result.directory, source.directory)
        self.assertEqual(result.visual_path("standing_overlay").read_bytes(), art.read_bytes())
        self.assertEqual(before, source.state_path.read_bytes())
        self.assertEqual(json.loads(before)["animation"]["mode"], "none")

    def test_contract_migration_accepts_only_previous_hash_prefix(self):
        spec = {"target": "a", "supported_original_sha256": ["a", "b"]}
        old = dict(spec, supported_original_sha256=["a"])
        self.assertTrue(manager._compatible_deployment([old], [spec]))
        self.assertFalse(manager._compatible_deployment(dict(old, target="bad"), spec))
        for bad in ([], ["b"], ["c"], ["a", "c"]):
            self.assertFalse(manager._compatible_deployment(
                dict(old, supported_original_sha256=bad), spec))

    def test_audit_ignores_stale_backup_after_steam_refresh(self):
        live, backup = self.root / "patch", self.root / "backup"
        live.write_bytes(b"patched")
        backup.write_bytes(b"original")
        record = {str(live).casefold(): {
            "backup": str(backup), "patched_sha256": manager.sha256_file(live),
            "original_sha256": manager.sha256_file(backup)}}
        self.assertEqual(probe_source(live, record), backup)
        backup.write_bytes(b"changed")
        with self.assertRaises(ValueError):
            probe_source(live, record)
        live.write_bytes(b"new Steam file")
        self.assertEqual(probe_source(live, record), live)

"""One-image authoring, or a non-destructive animated edition of a library pack."""
from __future__ import annotations

import json
import shutil
import tempfile
import uuid
from copy import deepcopy
from pathlib import Path

from PIL import Image, ImageOps

from asset_generator_core import GeneratorProfile, LivePreviewRenderer, ensure_local_badge_assets
from bazaar_skin_manager import manager_root
from idle_motion import DEFAULT_JOINTS, make_rig, visible_bounds, write_package
from mod_studio_core import WORKSPACES_ROOT, StudioWorkspace, adapter_registry
from skin_pack_builder import remove_edge_connected_background
from spine_manager_core import import_spine_package


def load_image(path: Path, *, foreground=False):
    with Image.open(path) as raw:
        if raw.width * raw.height > 32_000_000:
            raise ValueError("图片过大，请缩小到 3200 万像素以内。")
        image = ImageOps.exif_transpose(raw).convert("RGBA")
    image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    if not foreground:
        return image
    if image.getchannel("A").getextrema()[0] == 255:
        image = remove_edge_connected_background(image)
        if sum(image.getchannel("A").histogram()[:32]) < image.width * image.height * .03:
            raise ValueError("无法分离复杂背景，请改用透明 PNG 或纯色背景立绘。")
    l, t, r, b = visible_bounds(image)
    # Remove excessive empty margins but retain the entire soft outline.
    if min((r - l) / image.width, (b - t) / image.height) < .55:
        padding = max(3, round(max(r-l, b-t) * .025))
        image = image.crop((max(0, l-padding), max(0, t-padding),
                            min(image.width, r+padding), min(image.height, b+padding)))
    return image


def _render_slots(workspace, adapter, character, background, icon, badges):
    inputs = workspace.directory / "authoring/inputs"
    inputs.mkdir(parents=True)
    records = {}
    for key, image in (("character", character), ("background", background), ("small_icon", icon)):
        if image is not None:
            path = inputs / f"{key}.png"
            image.save(path)
            records[key] = {"workspace_file": path.relative_to(workspace.directory).as_posix()}
    meta = inputs / "metadata.json"
    meta.write_text('{"character":{"authoritative_alpha":true}}', encoding="utf-8")
    profile = GeneratorProfile(
        profile_path=inputs / "profile.json", adapter_id=adapter.adapter_id,
        pack_id=workspace.state["pack"]["id"], name=workspace.state["pack"]["name"],
        version="1.0.0", character=inputs / "character.png", background=inputs / "background.png",
        small_icon=inputs / "small_icon.png", input_metadata=meta, badge_template_root=badges,
        workspace_root=workspace.directory, output_zip=workspace.directory / "unused.zip",
    )
    renderer = LivePreviewRenderer(profile)
    if icon is None:
        l, t, r, b = visible_bounds(character)
        renderer.loaded_inputs["small_icon"] = character.crop((l, t, r, round(t + .49 * (b-t))))
    skipped = []
    assets = workspace.directory / "assets"
    assets.mkdir()
    canonical = {}
    for entry in adapter.payload["visual_replacements"]:
        slot = entry["slot"]
        if slot == "portrait_background" and background is None:
            continue
        if slot not in renderer.output_recipes:
            skipped.append(slot)
            continue
        if slot == "hero_select" and not (badges / "badge-templates/hero-select-gold/template.json").is_file():
            skipped.append(slot)
            continue
        source = renderer.output_recipes[slot].get("alias_of", slot)
        if source not in canonical:
            rendered = renderer.render(source)
            if rendered.getchannel("A").getbbox() is None:
                skipped.append(slot)
                continue
            canonical[source] = assets / f"{source}.png"
            rendered.save(canonical[source])
        workspace.state["visual_slots"][slot] = f"assets/{slot}.png"
        if source != slot:
            shutil.copyfile(canonical[source], assets / f"{slot}.png")
    workspace.state["authoring"] = {"mode": "quick_idle", "inputs": records}
    return skipped


def _copy_static(source, workspace):
    """Copy only declared images and voice clips; never old runtime/editor caches."""
    state = deepcopy(source.state)
    for key in ("visual_slots", "audio_manifest", "authoring"):
        if key in state:
            workspace.state[key] = state[key]
    paths = set(state["visual_slots"].values())
    if state.get("audio_manifest"):
        path = source._resolve_payload_path(state["audio_manifest"])
        paths.add(state["audio_manifest"])
        audio = json.loads(path.read_text(encoding="utf-8-sig"))
        paths.update(v["file"] for route in audio["routes"] for v in route["variants"])
    for item in (state.get("authoring") or {}).get("inputs", {}).values():
        if item.get("workspace_file") and (source.directory / item["workspace_file"]).is_file():
            paths.add(item["workspace_file"])
    for relative in paths:
        original = source._resolve_payload_path(relative)
        output = workspace.directory / original.relative_to(source.directory)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, output)


def create_skin(*, character: Path, name: str, adapter_id: str, preset="自然呼吸",
                background=None, icon=None, source: StudioWorkspace | None = None,
                root: Path = WORKSPACES_ROOT, game_dir=None, badge_root=None,
                joints=DEFAULT_JOINTS, strength=1.0):
    """Publish only a fully validated, fresh workspace. Never deploy or overwrite."""
    adapter = adapter_registry().find_by_id(adapter_id)
    if not adapter:
        raise ValueError("没有可用的职业适配器。")
    if source and (source.state["target"]["hero"], source.state["target"]["skin"]) != (
            adapter.hero, adapter.skin):
        raise ValueError("旧皮肤副本请保留原职业；可在部署页跨职业复用。")
    image = load_image(character, foreground=True)
    rig = make_rig(image, preset, joints=joints, strength=strength)
    pack_id = f"local.idle.{uuid.uuid4().hex[:12]}"
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        workspace = StudioWorkspace.create(pack_id, root=Path(tmp), name=name, version="1.0.0",
                                           hero=adapter.hero, skin=adapter.skin,
                                           skin_name_contains=adapter.skin_name_contains)
        if source:
            _copy_static(source, workspace)
            skipped = []
        else:
            badges = badge_root or ensure_local_badge_assets(
                manager_root() / "quick-badges", game_dir=game_dir)
            skipped = _render_slots(workspace, adapter, image,
                                    load_image(background) if background else None,
                                    load_image(icon) if icon else None, badges)
        files = write_package(image, rig, Path(tmp) / "spine")
        import_spine_package(files[0].parent, Path(tmp) / "validated")
        workspace.import_animation(files, "spine")
        workspace.state["animation"].update({
            "generator": "weighted-idle-v1", "preset": preset, "strength": strength,
            "placement": {"animation": "idle", "root_x_offset": 0,
                          "root_y_offset": 0, "scale_multiplier": 1.0},
        })
        errors = workspace.validation_errors()
        if errors:
            raise ValueError("; ".join(errors))
        workspace.directory.rename(root / pack_id)
    return StudioWorkspace.load(root / pack_id), skipped

"""Read-only checks against the installed client. All outputs go to scratch."""
from __future__ import annotations

import json
import struct
import tempfile
import uuid
from pathlib import Path

from PIL import Image

import bazaar_skin_manager as manager
import spine_manager_core as spine
from adapter_registry import AdapterRegistry, discover_installed_skin_ids
from generate_audio_route_catalog import HOOK_BY_LOGICAL_SLOT
from unity_bundle_texture_patch import patch_texture_bundle_many


def probe_source(live: Path, records: dict) -> Path:
    """A backup from an old build is only relevant if its patch is still live."""
    record = records.get(str(live).casefold())
    if not record or manager.sha256_file(live) != record.get("patched_sha256"):
        return live
    backup = Path(record["backup"])
    if not backup.is_file() or manager.sha256_file(backup) != record["original_sha256"]:
        raise ValueError(f"{live.name}: 原版备份缺失或校验失败")
    return backup


def check_voice_hooks(game) -> dict:
    root = manager.addressables_catalog_path(game).parent / "StandaloneWindows64"
    routing = json.loads((manager.PROJECT_ROOT / "manager/audio-route-catalog.json").read_text("utf-8"))
    unity = spine._unitypy(spine.UNITY_VERSION)
    env = unity.load((root / "cardaudio_heroes_assets_all.bundle").read_bytes())
    hooks = {}
    for obj in env.objects:
        if obj.type.name != "MonoBehaviour":
            continue
        data = obj.read_typetree()
        for hook in data.get("Hooks") or []:
            guid = hook["EventRef"]["Guid"]
            raw = struct.pack("<4I", *(guid[f"Data{i}"] & 0xffffffff for i in range(1, 5)))
            hooks[data["m_Name"], hook["AudioHookName"]] = str(uuid.UUID(bytes_le=raw))
    checked, missing = 0, []
    for hero in routing["heroes"]:
        for route in hero["routes"]:
            key = HOOK_BY_LOGICAL_SLOT.get(route["logical_slot"])
            if key:
                checked += 1
                if not any(hooks.get((name, key)) == route["event_guid"]
                           for name in hero["audio_object_names"]):
                    missing.append(f"{hero['hero']} / {key}")
    return {"checked": checked, "missing": missing,
            "bank": manager.sha256_file(root / "fmodbanks_heroes_assets_all.bundle")}


def inspect_spine(source, contract):
    prefix = spine._resolve_contract_prefix(source, contract)
    env = spine._unitypy(contract.unity_version).load(source.read_bytes())
    for kind, suffix in (("TextAsset", ".atlas"), ("Texture2D", ""),
                         ("MonoBehaviour", "_SkeletonData")):
        spine._named(env, kind, prefix + suffix)
    raw = spine._named(env, "TextAsset", prefix + ".skel")[0].get_raw_data()
    start = ((struct.unpack_from("<I", raw)[0] + 7) & ~3) + 4
    version = raw[start + 9:start + 8 + raw[start + 8]].decode("ascii")
    return {"prefix": prefix, "version": version, "bounds": spine._binary_bounds(env, prefix)}


def check_bundle(game, live, source, specs, contract, temp):
    replacements = []
    first = next(iter(specs.values()))
    for name, spec in specs.items():
        image = temp / f"probe-{len(replacements)}.png"
        Image.new("RGBA", tuple(spec["target_size"]), (44, 122, 95, 255)).save(image)
        replacements.append({"replacement_image": image, "asset_name": name,
                             "target_size": spec["target_size"]})
    result = patch_texture_bundle_many(source, temp / "probe.bundle", replacements,
                                       unity_version=first["unity_version"])
    patch = manager.prepare_native_catalog_patch([{
        "target": str(live), "original_crc32": result["source_crc32"],
        "patched_crc32": result["output_crc32"],
    }], game, temp)
    return {"bundle": live.name, "textures": len(replacements), "backup": source != live,
            "sha256": result["source_sha256"], "catalog_patch": bool(patch),
            "known": all(result["source_sha256"] in item["supported_original_sha256"]
                         for item in specs.values()),
            "spine": inspect_spine(source, contract) if contract else None}


def audit_build(game, progress=lambda _: None):
    registry = AdapterRegistry.load()
    installed = discover_installed_skin_ids(game.game_dir)
    records = {r["target"].casefold(): r
               for r in (manager.existing_install_record() or {}).get("native_patches", [])}
    contracts = {(game.game_dir / c.bundle_relative).resolve(): c
                 for t in spine.targets(registry) for c in spine._bundle_contracts(t)}
    groups = {}
    issues = []
    for adapter in registry.records:
        if not any(adapter.skin in skins for skins in installed.values()):
            issues.append(f"{adapter.skin}: 未在目录中找到")
        for slot in adapter.payload["visual_replacements"]:
            for spec in [slot.get("deployment"), *slot.get("additional_deployments", [])]:
                if spec and spec.get("mode") == manager.PRELOAD_TEXTURE_MODE:
                    live = manager.native_patch_target(game, spec)
                    groups.setdefault(live, {})[spec["asset_name"]] = spec
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for index, (live, specs) in enumerate(groups.items(), 1):
            progress(f"{index}/{len(groups)}  {live.name}")
            try:
                source = probe_source(live, records)
                results.append(check_bundle(game, live, source, specs, contracts.get(live), Path(tmp)))
            except Exception as exc:
                issues.append(f"{live.name}: {exc}")
    voice = {}
    try:
        voice = check_voice_hooks(game)
        issues.extend(voice["missing"])
    except Exception as exc:
        issues.append(f"语音: {exc}")
    return {"build": game.build_id, "codes": sorted(installed), "bundles": results,
            "expected": len(groups), "voice": voice, "issues": issues}


if __name__ == "__main__":
    report = audit_build(manager.preferred_game_install(None))
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(bool(report["issues"]))

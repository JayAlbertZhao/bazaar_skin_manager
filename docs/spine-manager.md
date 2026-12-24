# Bazaar Spine Manager

## 一键制作（1.6.0）

1. 进入「一键制作」，点击或拖入一张透明 PNG，或使用背景单一、轮廓清晰的图片。复杂场景请先准备透明立绘。可从素材库选择原图。
2. 可选背景和头像。没有单独的头像时取上半身；没有单独的背景时不写入对局背景槽位。选职业、待机风格，拖动时间条检查轮廓。
3. 点「一键生成并存入皮肤库」。可直接导出 ZIP，或点「加入部署计划」，确认职业后在「皮肤部署」点「部署更改」。加入计划并不写游戏。
4. 旧静态皮肤可在「皮肤管理」选中后点「生成待机」，会保留图片和语音，另存为副本。生成过的皮肤可点「预览待机」看已保存的动作。位置偏移用「Spine 调节」。

快速模式生成一张连续的加权网格、骨骼和循环关键帧，不需要装 Spine 编辑器。
它不会补画遮挡部分、猜测五官或生成新的姿势；全身大动作、眨眼等需要专门分层
或导入手工制作的 Spine 包。动态替换的是原生骨骼立绘，不是对局头像。快速预览
按同一组骨骼采样，用于判断节奏，不代表实机遮挡关系。原版立绘使用共享 Bundle，
不是按玩家单独替换；同一原皮肤的其他实例也可能显示该动画。

For a local parser test, pass the generated animation directory (not the whole
workspace) to `tools/check-idle.ps1 -Package <directory> -GameDir <install>`.
It samples 121 poses with the installed Spine assembly. The game is not launched.

## Advanced import

`bazaar_spine_manager.exe` imports a compatible external Spine package and
rebuilds a verified The Bazaar hero-skin bundle while preserving the original
Addressables paths, prefab references, object IDs, and bundle filename.

## Supported package

The importer supports this deterministic contract:

- one ZIP or extracted directory;
- one Spine 3.5–3.8, 4.0, 4.1, or 4.2 JSON file;
- one `.atlas` file;
- one or more PNG pages declared by that atlas;
- a `default` skin;
- at least one animation.

PNG files below source folders such as `images/` are ignored unless the atlas
declares them as pages. Multi-page atlases are merged vertically into one
runtime texture and every region coordinate is translated to the merged page,
because the verified Bazaar target bundle contains one Texture2D and one atlas
material. Packages exported by Spine 3.5–4.1 are structurally converted to
Spine 4.2.43 by the pinned, hash-verified converter bundled with the release.
Native Spine 4.2 packages bypass conversion.

The selected animation is copied to the game's expected `idle` animation.
The tool rewrites the atlas page to the target Unity texture name, converts
the texture to premultiplied alpha, calculates a scale from the original and
replacement Spine/atlas dimensions, and applies user X/Y/scale adjustments.

## Backup and restore

Original bundle and `catalog.bin` files use the Skin Manager's verified native
backup store below:

```text
%LOCALAPPDATA%\BazaarSkinManager\TheBazaar\manager\native-backups
```

Every later deployment is regenerated from those verified originals rather
than from a previously modified bundle. Spine changes and raster Texture2D
changes targeting the same bundle are composed before the Manager atomically
updates that bundle and the single Addressables catalog. Removing Spine
replacements preserves other enabled skin packs.

## Preview

The placement tab contains an offline Tk canvas preview. It renders a static
setup pose from the imported Spine JSON, meshes, weights, atlas, and source
images. Dragging the character updates the deployment root X/Y values directly.
The background is extracted from the game's Hero Select scene, and the Ready UI
occlusion layer uses the scene's 3840×2160 reference coordinates. Preview does
not start a browser, require a screenshot upload, or require internet access.

## Diagnostic logs

The application writes rotating UTF-8 diagnostic logs to:

```text
%LOCALAPPDATA%\BazaarSkinManager\TheBazaar\spine-manager\logs\bazaar_spine_manager.log
```

Use **Open log directory** in the main window to locate it. Deployment records
every stage, elapsed time, a heartbeat every 15 seconds during long-running
stages, and complete exception tracebacks. Logs rotate at 5 MB with five older
files retained.

## Build

On Windows with Python 3.12 and `manager\requirements-build.txt` installed:

```powershell
.\build-spine-manager.ps1 -Version 1.6.0
```

The executable is written to:

```text
dist\spine-manager\bazaar_spine_manager.exe
```

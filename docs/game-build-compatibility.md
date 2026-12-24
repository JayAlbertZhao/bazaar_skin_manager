# The Bazaar game-build compatibility notes

This is the durable checklist and evidence log for adapting the Skin Manager
after a Steam update. Adapter declarations remain the executable source of
truth; this note records how their claims were established.

## Availability policy from Manager 1.4.14

Compatibility evidence remains graded, but it is no longer an availability
switch. A known adapter on an unseen Steam build first attempts its exact
on-disk contract: bundle path, unique Texture2D name, dimensions, Unity save
round-trip, bounded BC7 error and Addressables CRC binding. A successful probe
continues as a structurally compatible deployment even when the build id and
source SHA-256 have not yet been published. Failed native or Spine probes keep
those individual surfaces unchanged while runtime-safe slots continue.

The runtime treats fingerprint differences the same way. It logs compatibility
mode, installs each exact hook independently, and retains original game behavior
for any missing method or field. Build ids, fingerprints and known source hashes
still distinguish verified support from automatic compatibility; they no longer
disable every feature in response to a content-only update.

Transaction recovery is also per target. Exact Manager patches are restored
when the current catalog requests their recorded original CRC. Steam-updated or
externally modified files are preserved, and a stale transaction with no live
Manager patch can be retired without first publishing the new hashes. This
accepts partial cosmetic degradation in order to keep the game and utility
usable, while retaining backups and warnings for later review.

## Build 27551845 (2026-12-24)

- Installed and target builds match; Steam state 4. The executable matches
  26592248. Runtime DLL SHA-256:
  `8fb1e64263de4cdb6b09fcf1bd6a0eb0b6b0ed75a41dc82fe2e66780b615c920`;
  catalog.hash: `969367c7d303d90736325d134c8ce720bb23b6524ec9fb596a80f9c1ef545a62`.
- Run `python tools/build_audit.py` in the manager venv. All 24 bundles were
  new on disk, none matched the previous Manager patches. The 33 distinct
  raster writes passed round trip with no catalog patch. Nine skeletons
  (including Karnok's creature) use Spine 4.2.23 or 4.2.43.
- The hero FMOD bank changed. All 136 hero slot-to-event bindings matched
  the current AudioSO GUIDs. This does not test selectors, merchant/menu
  events, voice playback or volume in game.
- In a scratch installation, a native animated Mak pack and a generated
  pack retargeted to Vanessa composed with raster replacements. All six
  bundles and the rest of the ten input files matched their initial
  hashes after undeploy.
- Live Steam client `1.0.13638`, Manager 1.6.0: a normal (unranked)
  Vanessa run reached the first choice of Day 2. Checked hero selection,
  shops and events, PvE, rewards, level-up, PvP versus Karnok, and Day Begin.
  The local portrait and standing art appeared on the intended side and the
  original opponent remained visible. No Manager warnings or errors. This
  opponent had no assigned pack, so this run does not cover a mirrored match
  or both opponent routing markers in the log verifier.
- Mak 01/A's native skeleton has opposite X signs at the local PvP and
  Day Begin pivots. Checked the compiled correction against those scales
  and the current pack manifest with a simulated transform. Verified the
  client's instance field for `LateCardAudioLoad` and regression-tested both
  field layouts in the DLL. These checks do not verify in-game audio playback.

## Build 26592248 (2026-11-12)

### Update evidence

- Client `1.0.13175-prod-windows-x64-2b11c7ea`, Unity `6000.3.27f1` (was
  `6000.3.11f1`). `TheBazaar.exe`, `TheBazaarRuntime.dll` and `catalog.hash` all
  changed: SHA-256 `e27dc1207ea3c77dc753eb7c1370aa7a3b0be7949767a3bae792e294c40575ea`,
  `20511963c4b866ba257a02795b3e9723f0ea4dcd5894748d2fe88c6f1693314d` and
  `741f0ca43232958e0474405df4ba6d6bb516e4999a173016823f0d0000b9eea3`.
- Bundles still carry no Unity version string; the `6000.3.11f1` UnityPy fallback
  reads and saves them correctly, so adapter `unity_version` is unchanged.
- **Catalog CRCs are zero.** Every adapter bundle entry in `catalog.bin` now has
  CRC `0`, so Addressables skips CRC validation. The CRC field sits 8 bytes after
  the entry's length-prefixed 32-character bundle hash in both the old and new
  layouts. Deployment leaves zero-CRC entries untouched and writes no catalog
  patch when no entry needs one. Known exception: `heroobjects_assets_all` and
  `album_tinyworld_assets_all` carry an extra 8-byte field, so their CRC sits
  at +16; no adapter targets them, and detection fails closed for them.
- Provenance: Steam rewrote 12 adapter bundles (mtime 2026-11-05); these became
  new originals. Seven bundles still held the 2026-09-09 Manager patch because
  their depot content did not change; their recorded backups remain the
  originals. Hashes equal to recorded `patched_sha256` values had been added to
  the whitelist in 1.5.5 and were removed.
- All 24 adapter bundles (including the Karnok creature bundle) passed exact
  Texture2D name/size checks and a patch/save/reload with BC7 bounds in a temp
  directory. All eight `Skin_*_01a` Spine skeleton, atlas, texture and
  SkeletonData objects are present. The hero FMOD bank is unchanged.

### Runtime evidence

Runtime 1.5.6 ran on this client on 2026-11-16 in best-effort mode: six packs
loaded, the 1024x1024 portrait self-test passed, local portrait/standing/voice
routes applied and opponent portraits were retained. No Skin Manager warning
other than the expected build-change notice. BazaarPlusPlus 5.2.1 still
references the removed `CosmeticItem.get_EquipableItem`.

## Build 25135007 (2026-09-08)

### Update evidence

- The installed client reports `1.0.12246-prod-windows-x64-063db1e9` and Unity
  `6000.3.11f1`; the Steam appmanifest build is `25135007`.
- `TheBazaar.exe` is unchanged. `TheBazaarRuntime.dll` and `catalog.hash` now
  have SHA-256 `557247c86666de69879ec52383eac834ffbce4c5b147c0d5845af520f49e2231`
  and `09397d6de6a2bdf2195615579b32e6a666dc8dcf6ae8575947f3a51a0eb86c3d`.
- Six small-icon Addressables bundles were renamed from long source-derived
  paths to `defaultlocalgroup_assets_icon_flatrough_*_tui.bundle`. The Dragons
  path is unchanged, and Karnok still has no small-icon native patch route.
- All expected Texture2D names and dimensions remain present. Offline
  patch/save/reload verification covered 24 unique bundles and 33 Texture2D
  writes without modifying the live game directory.
- The hero FMOD bank remains byte-identical at SHA-256
  `7d5ce9bcc10dabb8eb8a0db9b51bcde1c2b39c7b9468016ed8fc21555454f5af`.

### Live runtime evidence

The already-running v1.5.0 runtime entered best-effort compatibility mode,
loaded six packs and passed its 1024x1024 portrait self-test. Player and
BepInEx logs confirm exact external voice routes, local-player portrait
replacement and opponent portrait retention still execute on the new client.
No Skin Manager runtime exception was observed. Validation was intentionally
read-only because the game was in use; native redeployment remains deferred
until the process has exited.

## Build 24720155 (2026-08-14)

### Update evidence

- Steam appmanifest reports installed and target build `24720155`, state flag
  `4`, with depot `1617402` manifest `1659813449616544004`.
- `TheBazaar.exe` is unchanged from build `24570932`.
- `TheBazaarRuntime.dll` and `catalog.hash` changed; the exact fingerprints are:

| File | SHA-256 |
|---|---|
| `TheBazaar.exe` | `28d830d25fef1a5310a0356c851eeebcc8b255f59dd9e3f8ca742954deacf8db` |
| `TheBazaar_Data/Managed/TheBazaarRuntime.dll` | `b528e1b3f05c0e316fb2dfd9442fe047eb2533c33e7587585cf687e53779a12b` |
| `TheBazaar_Data/StreamingAssets/aa/catalog.hash` | `66687aadf862bd776c8fc18b8e9f8e20089714856ee233b3902a591d0d5f2925` |

The eight default hero targets and the hero FMOD bank retain their prior
physical contracts. The bank SHA-256 remains
`7d5ce9bcc10dabb8eb8a0db9b51bcde1c2b39c7b9468016ed8fc21555454f5af`.
Catalog discovery still exposes the same eight hero codes, including `DRA` and
`KAR`, and every default `Skin_*_01/A` target remains present.

### Partial Steam reset recovery

This update exposed a third transaction state: Steam replaced `catalog.bin`
and `catalog.hash`, but left locally modified bundles that were unchanged in
the depot. The new catalog requested the original CRCs while the live bundles
still contained the Manager-patched CRCs. `Player.log` consequently reported
CRC mismatch and Addressables `RemoteProviderException` failures even though
the managed runtime correctly disabled itself for the unknown build.

Recovery is authorized only when every live bundle is exactly either the
recorded patch or recorded original, every backup matches its original SHA-256,
and the new catalog entry explicitly contains that bundle's recorded original
CRC. The Manager then restores the affected originals transactionally, retires
the stale deployment record, and creates a fresh catalog/Bundle transaction.
This is narrower than trusting filenames or assuming all Steam updates reset
the same files.

### Runtime verification

After reconciliation and fresh deployment, the Manager doctor reported a
healthy transaction for build `24720155`: all twelve native bundle targets and
the Addressables catalog were patched, every original backup remained valid,
and the runtime compatibility fingerprint matched the installed game.

A clean Steam launch loaded runtime `1.4.13`, discovered six enabled packs,
predecoded 24 exact voice routes, and passed the in-game portrait self-test via
`SkinAssetDataSO.LoadPortraitSpriteAsync` at `1024x1024`. Addressables completed
initialization and the game loader reported 19 succeeded tasks with zero
failures. The fresh BepInEx and `Player.log` outputs contained no CRC mismatch,
`RemoteProviderException`, invalid bundle path, Harmony binding failure, or
unknown-build disable message. The observed game client version was
`1.0.11979-prod-windows-x64-d75a8ee9` on Unity `6000.3.11f1`.

## Build 24570932 (2026-08-06)

### Update evidence

- Previous installed build: `24001960`.
- Steam advertised target build: `24570932` with `732079344` bytes to download.
- Starting through Steam while the game was open/launching left staging queued.
  Closing `TheBazaar.exe` allowed Steam to finish the update; the appmanifest
  then reported build and target `24570932`, downloaded bytes equal to total,
  and state flag `4`.
- Steam app id: `1617400`.

Current fail-closed runtime fingerprint:

| File | SHA-256 |
|---|---|
| `TheBazaar.exe` | `28d830d25fef1a5310a0356c851eeebcc8b255f59dd9e3f8ca742954deacf8db` |
| `TheBazaar_Data/Managed/TheBazaarRuntime.dll` | `6bcdd206c4ae44110363ec67fe45981cdbf2d2ead2ddd0d35d7d673450f8cfff` |
| `TheBazaar_Data/StreamingAssets/aa/catalog.hash` | `b23cba01cb63926b2dbccd9e4d17ccd04743a21e74796d82aa66edf24393f343` |

### Existing adapter migration

The Unity version remains `6000.3.11f1`. All seven default-skin bundles have
new SHA-256 values but retain the adapter-declared object names and dimensions.
Dooley's hero-select button bundle also changed; the other verified hero-select
and small-icon bundles retained their previous hashes.

| Hero | Default skin bundle SHA-256 on 24570932 |
|---|---|
| Mak | `6038715302da406eb79d038074ba7731890cb03d91bbb29113fe4c52a4ca32a7` |
| Vanessa | `ad389051824dd9cc642c4b6e7cc11d74095eb74c6f218c81659797844b48dd1c` |
| Pygmalien | `f38b853bb9b081217d410c23dab1e802aaecc16dbef972e68214a748de5887ab` |
| Dooley | `bbd784478e9c380cf98d81da8bb6d5c5baa3f6cda4727c26020ee694c35b1f85` |
| Jules | `56ed20907a3ab9257815b6006737afa92fdec8ffb0fdbcf7cf18ffc8b796cd1a` |
| Stelle | `f394ce09d21690ba3ea460b6ee4627ba1cb3971ff7c5bb730238e2ce8b122dd2` |
| Karnok | `58d0b6065ea4f1d3789e4fdb27e8c83352badc055707bda6788400c411d04a52` |
| Karnok creature | `0aeaeab7a074a6a0e67790ec37accf50714b1cbccbdf0b7d0052d73eff8e7649` |

The prior hashes remain declared beside the new hashes, so build `24001960`
support is not discarded.

The managed UI API renamed `HeroSelectDisplay.UpdateSelectedSkin` to
`UpdateHeroDisplay(EHero, Boolean, Action)`. The runtime resolves the old name
first and then the new name, preserving both verified builds. The diagnostic
portrait call also has to enter the same explicit local-player ownership scope
as the audit harness; otherwise its synthetic call has no `BoardBuilder`
call-stack evidence and produces a false `<null>` failure.

Build `24570932` also changed `HeroSelectDisplay._skinEditActiveSkin` from a
`GameObject`-shaped value to `SkinEdit.SkinEditComponent`. Reflection code must
normalize either representation to the component's `gameObject`. A direct
`as GameObject` cast silently returns `null`: the 0.9.63/1.0.0 PvP path still
reaches `AnimateMaterialsIn`, but exits before applying the local standing
overlay. This type-shape check belongs in the managed-API compatibility audit,
not only in image/bundle verification.

The encounter portrait pipeline also gained first-class animated portraits.
`SkinAssetDataSO.GenerateEncounterData` now copies
`animatedPortraitPrefabReference` and animation/transform metadata into the
generated `EncounterAssetDataSO`. `EncounterController.SetupEncounterController`
checks `UseAnimatedPortrait` before `HasConfiguredPortraitSprite`; when the
animated reference is valid it never calls the static sprite loader. A local
static skin-pack override must therefore replace the generated portrait and
background fields **and** clear the generated animated reference. This mutation
is performed only after the `BoardBuilder.LoadHeroPortraitAsync` ownership gate.
The opponent result retains its complete native animated/static route.
UnityPy inspection of all eight `Skin_*_01a_SkinData` objects on build
`24570932` found an empty animated portrait GUID, so this precedence change did
not cause the reported Pygmalien/Vanessa screenshots. The observed causes remain
the `SkinEditComponent` field-shape change and the later generic-scanner leak.
The generated-reference guard is still required for non-default/future skins
that populate the new field.

The same update introduced `PortraitSwapSystem`, which can temporarily swap
either combatant's portrait from combat-simulation art keys and guards its
asynchronous loads with cancellation/version state. These transient swaps are
not default-skin ownership evidence: their `SkinAssetDataSO` calls intentionally
fail closed as `owner=unknown`. Resetting the swap restores the already-routed
default portrait captured from the board. The manager does not patch the swap
system or its per-combatant controller state.

Multi-pack deployment introduces a separate ownership boundary. The generic
visible-UI scanner may route safe collection and store surfaces across every
enabled pack, but it must never route `portrait_gameplay`, `portrait_small`, or
`portrait_background`. The same native portrait name is present on local and
opponent `EncounterController` objects, and the opponent object does not have a
stable `Opponent`-named transform ancestor. Gameplay portrait slots belong only
to the owner-aware loader path. In the observed failure the
`GenerateEncounterData` hook correctly logged `wrong owner` and retained the
opponent's native references, after which the generic scanner overwrote the
already-created opponent image. Filtering these slots at the scanner boundary
preserves the local loader replacement and prevents that second-stage leak.

### Runtime and reversal evidence

The final `1.2.0` runtime was deployed to `Hero8 / Skin_DRA_01/A` with the
existing Kotone visual pack as a cross-profession test payload. A Steam launch
loaded the runtime without Harmony binding warnings, found
`Skin_DRA_01a_SkinData`, routed `LoadPortraitSpriteAsync` through the exact
local-player replacement, and resolved `BazaarSkinManager/portrait_gameplay`
at `1024x1024`. The runtime self-test passed on build `24570932`.

The same deployment patched all three declared DRA bundles and their catalog
CRCs. Undeploy restored the original catalog and these exact bundle hashes:

- skin bundle: `a09837c424b3412706f888f4f70efceeab9bbfdd8ef70f6cc9a7753a6f541748`;
- small icon bundle: `0f7e227a68c9f800a7afa384258df808683f9e9b5d33cee0187fe1a04c22e1d3`;
- hero-select bundle: `5a569924996c4f893aa9c5d867e1affe9b8a9e73cc6bdbd8bd817ddf1f05f52f`.

Startup-only audit calls can legitimately return `null` for addressable
surfaces whose owning screen has not loaded. They are recorded as `not loaded`,
not treated as proof of a broken adapter. Adapter authorization remains based
on the installed build id, exact bundle hash, exact Texture2D name and exact
dimensions; active runtime routes are verified separately through the game log.

### New hero: The Dragons

The game's managed enum exposes the eighth hero as `Hero8`; the Hero Scriptable
Object supplies the display name **The Dragons**, description names Rin and Jin,
and asset code `DRA`. Runtime routing must therefore use `Hero8` as the manifest
hero and `DRA_01a` as the skin-name token. Using only the marketing name would
miss `HeroID.ToString()` in the generic runtime matcher.

Verified default-skin contract:

- target: `Hero8 / Skin_DRA_01/A`;
- skin bundle: `skin_dra_01_assets_all.bundle`;
- store texture: `Skin_DRA_01a_StoreImage_TUI`, `2048x2048`;
- collection texture: `Skin_DRA_01a_PreviewCollection_TUI`, `512x512`;
- portrait texture: `Skin_DRA_01a_Portrait`, `1024x1024`;
- hero-select texture: `TheDragons`, `512x512`, bundle SHA-256
  `5a569924996c4f893aa9c5d867e1affe9b8a9e73cc6bdbd8bd817ddf1f05f52f`;
- small icon: `Icon_FlatRough_DRA_TUI`, `256x256`, bundle SHA-256
  `0f7e227a68c9f800a7afa384258df808683f9e9b5d33cee0187fe1a04c22e1d3`;
- default skin bundle SHA-256:
  `a09837c424b3412706f888f4f70efceeab9bbfdd8ef70f6cc9a7753a6f541748`.

### Steam launch requirement

The Bazaar must be started through Steam. Use the Manager's **Start Game**
action (`steam.exe -applaunch 1617400`) or launch it from the Steam Library.
Running `TheBazaar.exe` directly does not establish the required Steam session
and cannot open the game normally, so the Manager must not use direct EXE
execution as a fallback.

A direct-EXE run may progress far enough for BepInEx to load plugins and write
startup logs. That only proves early loader initialization; it is not evidence
that the game opened successfully or that an end-to-end compatibility check
passed. Release and compatibility verification must use a Steam launch.

### Repeatable compatibility procedure

1. Read `appmanifest_1617400.acf` before updating; record installed and target
   builds. Trigger the update through Steam and ensure the game is closed while
   Steam stages files.
2. Fingerprint the executable, managed runtime, and Addressables catalog hash.
3. Enumerate new hero Scriptable Objects and managed hero enum values. Treat
   the enum string used at runtime separately from the display name.
4. For every adapter deployment, verify the target bundle exists, its SHA-256
   is authorized, and the declared Texture2D name and size still exist exactly.
5. Add a new build id and hash without deleting an older verified build unless
   that support is intentionally retired.
6. Keep direct runtime matching generic: exact hero id or asset code, exact skin
   token, local-player ownership checks, and original-asset fallback.
7. Re-run registry, pack validation, native patch, runtime structure, full test,
   frozen UI, deploy/undeploy, and game-log checks from a Steam launch before
   claiming support. A direct `TheBazaar.exe` startup log is insufficient.
8. Re-audit `IPortraitAssetData` precedence and all callers of
   `LoadPortrait`, `LoadPortraitSpriteAsync`, and `GenerateEncounterData`;
   field-compatible code can still be bypassed by a newly preferred visual
   route such as animated portraits.

Unknown builds and hashes enter structural compatibility mode. A familiar
filename alone is still insufficient: mutation requires the exact asset
contract and a verified save/catalog round-trip. If that proof fails, only the
affected surface falls back to the original instead of blocking the entire
tool.

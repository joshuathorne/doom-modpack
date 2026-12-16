# doom-modpack

Doom mods for GZDoom and UZDoom in one download, rebuilt within 30 minutes of any change to a mod.

## Download

| Channel | Download | Built from |
|---|---|---|
| Mainline | [doom-modpack.zip](https://github.com/joshuathorne/doom-modpack/releases/latest/download/doom-modpack.zip) | each mod's newest release; mods without one are in Dev only |
| Dev | [doom-modpack-dev.zip](https://github.com/joshuathorne/doom-modpack/releases/download/dev/doom-modpack-dev.zip) | each mod's `develop` branch |

Each zip holds every pk3, `LOAD_ORDER.txt`, `VERSIONS.txt` and `CREDITS.txt`. Single pk3s are on the [releases page](https://github.com/joshuathorne/doom-modpack/releases).

## Install

1. Extract the zip.
2. Add the pk3s you want to your launcher after Project Brutality and its add-ons, in the order of `LOAD_ORDER.txt`.

## Mods

| pk3 | Adds | Needs |
|---|---|---|
| `pbwallblood.pk3` | Project Brutality's wall blood, switched on and fixed | Project Brutality |
| `bullet-time-x.pk3` | Bullet time; Meteor Smash and Josh's Arcade Doom use it | GZDoom 4.3+ or UZDoom |
| `satans_recall.pk3` | Instant replay of big kill moments from new camera angles | GZDoom 4.12.2+ or UZDoom; single player |
| `joshs_arcade_doom.pk3` | Arcade scoring: named hits, a chain multiplier, map grades, best runs | GZDoom 4.12.2+, UZDoom or VKDoom |
| `arcade_themes.pk3` | Arcade themes for Heretic, Hexen, BlooM, Brutal Wolfenstein, Ashes and Total Chaos | Josh's Arcade Doom |
| `pda.pk3` | A UI replacement: map launch screen, episodes, modes, loadouts | GZDoom 4.12.2+ or UZDoom |
| `parry.pk3` | Melee attacks swat monster projectiles back | GZDoom 4.12.2+, UZDoom or VKDoom |
| `MidiTrackController.pk3` | Music on a key, or a random song each map | GZDoom 4.12.2+, UZDoom or VKDoom |
| `thermal.pk3` | Thermal vision | GZDoom 4.12.2+ or UZDoom |
| `cook_grenades.pk3` | Hold the throw to cook a grenade, with a fuse countdown | UZDoom 5, Project Brutality |
| `meteor_smash.pk3` | An air slam that cracks the floor and throws a shockwave | Project Brutality; Bullet Time X for slow motion |
| `pda_themes.pk3` | PDA themes for Heretic, Hexen, BlooM, Brutal Wolfenstein and Ashes | PDA |
| `elements.pk3` | Toxic gas, frost and electricity | GZDoom 4.12.2+; Project Brutality for acid rounds and barrels |
| `haptics.pk3` | Gamepad rumble for Project Brutality and its add-ons | UZDoom 5, a gamepad |
| `scope.pk3` | A live magnified view in rifle sights | UZDoom 5, Project Brutality |

## Recommended add-ons

Separate downloads that work alongside the pack. Load them anywhere in the order.

| Add-on | Adds | Get it |
|---|---|---|
| HitMarkers by Tekkish | Hit and kill markers at the crosshair, with optional hit sounds | [GitHub releases](https://github.com/Tekkish/HitMarkers/releases/latest) |

## Credits

[Bullet Time X](https://github.com/xortt/bullet-time-x) v1.3.1 is by xortt, under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). This pack's build carries one change, `patches/bullet-time-x/speed-restore.patch`: a speed restore with no recorded speed leaves the player's Speed as it is, so the player keeps walking after bullet time.

## Maintaining

| Task | How |
|---|---|
| Release a mod into Mainline | Merge `develop` into `master`, then `gh release create v1.0.0 --target master` in the mod's repo. Version tags read `v1.2.3` or `1.2`. |
| Add, drop or reorder a mod | Edit `mods.json`; its order is the load order. `dir` names the local folder when it differs from the repo. |
| Include another author's mod | A `mods.json` entry with `owner`, a pinned commit `ref`, `credit`, `license`, and `patches` and `changes` when it is modified |
| Give the build access to a private mod | `python tools/deploy_keys.py <repo>` |
| Build locally | `python build.py --channel mainline --local E:/M.Doom/Addons/CUSTOM --out <dir>` |
| Publish now | Actions tab, Build mod pack, Run workflow; `force` publishes with no mod changed |
| Rename the project | Rename the repo on GitHub and `name` in `mods.json`; download names follow `name` |

Each mod repo packs with `python tools/pack.py <src dir> <out.pk3>`. The workflow checks every 30 minutes and publishes a channel when a mod's release or `develop` branch has moved.

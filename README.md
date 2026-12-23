# Mod manager

One page for looking after a set of Minecraft mods that each exist for many Minecraft versions and loaders. It runs on
your PC, in your browser.

- **Sprites:** the manager keeps its own copy of each mod's art. Click a sprite to open its folder, and edit it in any
  program. Every save is kept in a history you can go back to.
- **On the model:** hover over a sprite and press **Model** to see it on what it's for, turned any way you like: armor on a
  body (each piece can be switched off), items, blocks and any other model file. It follows along each time you save.
- **Export:** puts changed art into every version and loader at once. Only files that differ are written. If something
  was changed in the mod's own folders, it asks which one to keep instead of writing over it.
- **Release:** update from git, build with the right Java for each Minecraft version, commit and push, and upload to
  Modrinth and CurseForge. Run one step or all of them.

## Starting it

Needs [Python](https://www.python.org) 3.8 or later and git. Nothing else to install.

1. Get this repository: `git clone <address>`
2. Double-click `start.bat` (elsewhere: `python3 -m manager`). The page opens at http://localhost:8790.
3. **Add a mod folder**, then **Make the copy**.

`update.bat` gets the newest version.

## Folders it understands

```
MyMod/
  1.20.1/            one folder per Minecraft version, each a git checkout (or one Gradle project, without these)
    forge/           one Gradle project per loader: fabric, forge, neoforge, quilt
    fabric/
    common/          art here is found too
  1.21.1/ ...
  textures/          optional: a hand-made folder of textures. It is kept the same as the manager's copy
  jars/              finished jars, changelog.md; older jars go to jars/old
```

The same picture under another name in other versions (armor, for example) counts as one sprite. A sprite that is drawn
differently in some versions is kept separately, under `only-<version>`.

## Seeing sprites on their models

- **Worn textures** are recognised by their folder: armor (adult, baby and the older `models/armor` names), horse, nautilus
  and wolf armor, and elytra. A set's two textures are shown together.
- **Everything else** goes by the mod's model files: the newest version that has a model with this sprite is shown. If
  several models use it, a list lets you pick one. Clicking a model file kept as art shows it with its own texture.
- Models often build on Minecraft's own. Those are read from the copies of the game already on this PC (the official
  launcher, Prism Launcher, or a mod's own Gradle build). `minecraft_folders` in `settings.json` adds more places.
- A texture with its own shape in code needs that shape in the mod's settings:

```
"preview": [{
  "match": ["textures/entity/armor/suit.png"],
  "shape": {
    "size": [64, 64],
    "parts": [
      {"piece": "Helmet", "at": [0, 0, 0], "box": [-4, -8, -4, 8, 8, 8], "tex": [0, 0], "grow": 0.6},
      {"piece": "Boots", "at": [1.9, 12, 0], "box": [-2, 0, -2, 4, 12, 4], "tex": [0, 48], "grow": 1, "mirror": true}
    ]
  }
}]
```

  These are the numbers of Minecraft's own model code: `at` is the part's offset, `box` is `addBox`, `tex` is `texOffs`,
  `grow` the deformation, and `turn` an optional rotation in degrees. `shape` can also be the name of one in `web/shapes.js`.

Colours are lit softly so the shape can be read. Enchantment shine, trims and dyes aren't shown.

## Your data

Settings, art, history and logs are in `ModManagerData`, next to this repository's folder. Set `MOD_MANAGER_DATA` to
keep them somewhere else. The manager refuses to keep them inside the repository. Upload keys are only held in memory
until you close it: set them in the Upload step. They can also come from the environment (`MODRINTH_TOKEN`, `CURSEFORGE_TOKEN`).

The page only answers this PC, and only requests made by the page itself.

## Settings of a mod

`mods/<mod>/mod.json` in the data folder, or the Settings tab. Only `path` is required.

| Setting | What it does |
|---|---|
| `name`, `path`, `mod_id` | Shown name, folder, and the id used in `assets/<id>` |
| `jar_name` | Start of the jar names, if not the mod id |
| `jars` | Jars folder, if not `jars` |
| `java` | Java to build with where it isn't the Minecraft version's own: `{"1.21.11/fabric": 25}` |
| `build_args` | Gradle arguments, if not `["build"]` |
| `test_tasks` | Gradle tasks to run as tests, per loader: `{"fabric": ["runTests"]}` |
| `test_tasks_in_build` | Tasks that are part of `build` and are skipped unless tests are ticked, per loader |
| `needs` | Mods whose jars this one builds against: `[{"mod": "helper", "into": "libs"}]` |
| `install` | Where to put a jar for playing: `[{"version": "1.20.1", "loader": "forge", "mods_folder": "...", "replaces": ["demo-*.jar"]}]` |
| `install_ticked` | `false`: the tick for `install` starts off |
| `hold_if` | Files in the mod's folder that stop a build while they exist |
| `extra_branches` | Other branches whose art should follow, for mods that generate their version branches: `[{"branch": "source"}]` |
| `extra_roots` | Other folders to treat as art: `[{"name": "models", "path": "src/main/models", "types": [".json"]}]` |
| `hide` | Art to leave out, as patterns: `["textures/item/*_old.png"]` |
| `preview` | Shapes for textures whose shape is in code (see above) |
| `shine` | Animation frames made from a sprite when it is exported (see `shine` in `manager/pixels.py`) |
| `upload` | `{"modrinth": "id", "curseforge": "id", "pages": {"helper": "helper-mod"}}`. `pages` gives the page of each required mod. The Modrinth id can also be the short name or link of the page. Drafts and projects in review are only found with a key that may read projects and versions |

`settings.json` in the data folder: `order` (mod order in the list) and `java_folders` (more places to look for JDKs) and
`minecraft_folders` (more places to look for copies of the game, one folder per version).

## Builds and GitHub

Builds run on your PC, newest Minecraft version first, and stop at the first failure. **Copy for chat** then copies a
short report with the errors. Pushes carry `[skip ci]`, so GitHub Actions doesn't build every small change. Tick
**Also build on GitHub** for the pushes that should be built there.

Jars, very big files and anything that looks like a key are never committed.

## Tests

`python -m unittest discover tests`. `python -m manager.private` checks that nothing personal is about to be pushed.

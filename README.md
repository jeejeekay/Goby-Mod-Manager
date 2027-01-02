# Mod manager

One page for looking after a set of Minecraft mods that each exist for many Minecraft versions and loaders. It runs on
your PC, in your browser.

- **Sprites:** the manager keeps its own copy of each mod's art. Click a sprite to open its folder, and edit it in any
  program. Every save is kept in a history you can go back to.
- **GitHub:** pull, see each sprite that differs next to the one on GitHub, choose, and push only sprites. All on the
  Sprites tab.
- **On the model:** hover over a sprite and press **Model** to see it on what it's for, turned any way you like: armor on a
  body (each piece can be switched off), items, blocks and any other model file. It follows along each time you save.
- **Languages:** every text of the mod in one table, English next to another language. Change a text once and it goes into
  every version and loader. Shows what isn't translated yet.
- **Moves:** plays recorded moves of a mod's creatures in 3D, with the boxes that can be hit, warnings, and which spots of
  the floor each blow meets. Slow it down, step through it, turn it.
- **Export:** puts changed art and texts into every version and loader at once. Only files that differ are written. If something
  was changed in the mod's own folders, it asks which one to keep instead of writing over it.
- **Release:** update from git, give the mod its next version number, build with the right Java for each Minecraft version, commit and push, and upload to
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

## Sprites here and on GitHub

**Pull** on the Sprites tab gets the newest of every version (code too: git can't get only a part) and compares:

- **Newer on GitHub:** someone pushed another version, and the one on your PC is an older one from GitHub.
- **Changed on this PC and on GitHub:** you changed it too, so look before choosing.
- **Waiting to be pushed:** your changes, next to what GitHub has. **Push** exports these and commits only sprites; code and
  texts stay out of it. It pulls first, and stops if GitHub has something newer to choose about.
- **New files from the last pull:** sprites that weren't on this PC before.

Each picture says where it is (**On this PC** or **On GitHub**) and when it was changed. For the first two groups you choose
**Keep the PC version** or **Use the GitHub version**, for one or all; both stay in the history. The date on GitHub is that of
the commit. A sprite on the PC that came from GitHub earlier shows the date it had there, not the day it was copied.

A picture that was only saved again by another program doesn't count as different. If a version can't be updated (your own
code is in the way, say), it is still compared. Export never writes over a sprite that came in from GitHub, also when
another program did the pull: it asks first.

## Texts

The **Languages** tab holds the entries of `assets/<id>/lang/*.json` from all versions and loaders together.

- Lang files are never copied over each other. An export only changes the lines that differ, so each file keeps its own
  order, spacing and way of writing, and the entries only it has.
- An entry that only some versions have says so. New entries go into every version; a new translation goes where the
  English entry is. An entry with another text in some version shows that text below the main one.
- Changes in the mod's own files, or from an update, are taken in by themselves. Only when the same text was also changed
  here does the manager ask which one to keep, under Changes.
- The manager's copy is in `mods/<mod>/lang` in the data folder and can be edited there too (**Open folder**). It is kept
  in the history at every export.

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

## Moves of creatures

The **Moves** tab shows up when there are recordings: in `mods/<mod>/recordings` in the data folder, or in a version's folder
in `tools/recordings` (`recordings` in the mod's settings names another folder). A mod makes them itself, in the game, for example in a test run. Textures aren't in them: they come
from the mod's art, so a texture you save shows on the moving creature right away.

`<creature>.moves.json.gz` is packed JSON. Lengths are in blocks from the middle of the room, y is up, 20 ticks are a second.

| Field | What it is |
|---|---|
| `format`, `name` | `1`, and the creature's name |
| `reach`, `floor` | The floor goes from `-reach` to `reach`: heights for each x, and in it each z. `-999` = no floor |
| `meshes` | `{"texture": "demo:textures/entity/helper.png", "faces": [x, y, z, u, v, ...]}`, four corners to a face, u and v from 0 to 1. Or `"colour": 0xRRGGBB` in place of a texture; `-2`: each corner's `u` is its colour |
| `moves` | `move`, `take` (its name), `phase` (from 0), `ticks`, and the lists below |
| `stages` | `[stage, first tick]`: 0 winding up, 1 striking, 2 recovering, 3 over |
| `prey` | Where the one it goes for stands, for each tick |
| `hits` | `[tick, place in floor, 1 if in the air, damage x 10]` for everyone a blow meets, standing or in mid-jump |
| `boxes` | For each tick (`0` = as before): `[kind, x, y, z, x, y, z]`. 0 the creature, 1 something thrown, 2 a helper |
| `shapes` | For each tick (`0` = as before): `[0, x, y, z, radius, done, side, breaks shields]` a spot, `[1, x, y, z, radius, height]` a ring, `[2, x, y, z, along x, along z, half width, done, gone, breaks]` a strip, `[3, x, y, z, radius, way, half angle, done, turns, breaks]` a slice, `[4, x, y, z, way x, way z, half width, height]` a wall, `[5, x, y, z, radius]` a pool, `[6, x, y, z, x, y, z, width, on, colour]` a beam, `[7, x, y, z, radius, colour]` a ball |
| `nodes` | The pieces: `[mesh, first tick, ticks, numbers, steps]`. 13 rows of 16-bit numbers in base64, each as its difference from the tick before: the 3x3 matrix column by column (x 4096), x, y, z (x 256), and a 15-bit colour. `-32768` = not there. `steps` can be left out: one byte in base64 for each number of a row, how many ticks after the one before it is; in between, the piece goes straight on |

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
| `extra_branches` | Other branches whose art and texts should follow, for mods that generate their version branches: `[{"branch": "source"}]` |
| `extra_roots` | Other folders to treat as art: `[{"name": "models", "path": "src/main/models", "types": [".json"]}]` |
| `hide` | Art to leave out, as patterns: `["textures/item/*_old.png"]` |
| `preview` | Shapes for textures whose shape is in code (see above) |
| `recordings` | Folder with recorded moves, if not `tools/recordings` (see above) |
| `shine` | Animation frames made from a sprite when it is exported (see `shine` in `manager/pixels.py`) |
| `license_link` | Where the text of the license is, if not the `LICENSE` file on GitHub |
| `upload` | `{"modrinth": "id", "curseforge": "id", "pages": {"helper": "helper-mod"}}`. `pages` gives the page of each required mod. The Modrinth id can also be the short name or link of the page. Drafts and projects in review are only found with a key that may read projects and versions |

`settings.json` in the data folder: `order` (mod order in the list) and `java_folders` (more places to look for JDKs) and
`minecraft_folders` (more places to look for copies of the game, one folder per version).

## Version numbers

The **Version** step sets `mod_version` in every `gradle.properties` of the mod (and in a `.json` or `.properties` file at the
top of an extra branch that has it). It offers the next number for a fix, an addition or a big change, or takes one you type,
and shows where the versions don't have the same number now. **Versions** at the top limits it to some Minecraft versions.
Only that line changes. A number lower than one that is already committed is refused. Counting goes on from the last
commit, so running the steps again after a failed build doesn't skip a number.

## Earlier uploads

The **Uploads** tab lists every mod version that went up before, newest first: the notes, the date, and which files went to
which site. The Upload step shows the last one below the new notes, and says so if they are still the old notes.

Modrinth is asked for its versions, also ones that weren't uploaded from here (a project that isn't public needs the key).
CurseForge has no way to ask with an upload key, so for that site it shows what was sent from this PC: with date and notes
since the manager keeps them (`uploads.json` in the mod's data folder), and only names before that.

## Licenses

**Licenses**, at the bottom of the list of mods, shows the license of every mod on Modrinth and changes it there, for all ticked
mods at once. Give the id of a standard license (`MIT`) or any name of your own. A name of your own links to the `LICENSE`
file on the mod's GitHub page (or to `license_link` in its `mod.json`), and is only sent if that link opens without signing in.
The key needs **Write projects**. CurseForge can't be changed from outside, so for that site there is a button that copies the text.

The license inside the jars comes from the mod's own files and changes with the next build.

## Builds and GitHub

A version is only built if something that goes into its jar changed since the last one: its files (committed or not), the
jars it builds against, Java or the build settings. Otherwise the jar is kept, which the log says. Changing the other
loader, a `.md` file or `.github` doesn't count. **Build every version again** builds all of them anyway.

Several versions build at the same time: **Builds at the same time** in the Build step, for all mods (`builds_at_once` in
`settings.json`; three unless the PC has fewer than 12 threads). With tests ticked it is one at a time. When a build fails, the
ones already running are finished and no new ones start. One that may have failed only because of the others is tried again
alone. The log ends with the total time.

Builds run on your PC, newest Minecraft version first, and stop at the first failure. **Copy for chat** then copies a
short report with the errors. Pushes carry `[skip ci]`, so GitHub Actions doesn't build every small change. Tick
**Also build on GitHub** for the pushes that should be built there.

Jars, very big files and anything that looks like a key are never committed.

## Tests

`python -m unittest discover tests`. `python -m manager.private` checks that nothing personal is about to be pushed.

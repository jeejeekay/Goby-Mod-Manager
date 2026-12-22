# Rules for this repository

- **It is public.** Never add anything that identifies a person or a particular mod: names, user names, mod names or ids,
  project ids, repository addresses, folder paths, screenshots of real mods, or keys. This goes for code, comments,
  examples, tests, commit messages and commit authors too. Use made-up names (`demo`, `helper`).
- Anything about a particular mod belongs in its `mod.json` in the data folder, which is always outside the repository.
  If a mod needs something special, add a general setting for it.
- Before every push: `python -m manager.private` (on the PC, where it knows the names to look for) and
  `python -m unittest discover tests`.
- Python standard library only (3.8 or later), plain JavaScript, no build step.

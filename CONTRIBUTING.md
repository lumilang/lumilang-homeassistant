# Contributing

## Sign the CLA

Each commit author signs the
[contributor licence agreement](https://github.com/lumilang/.github/blob/main/CLA.md)
once per repository: comment `I have read the CLA Document and I hereby sign the CLA`
on your pull request. The check `Every author has signed the CLA` then passes;
comment `recheck` to run it again. If your employer may hold rights in your
work, they sign the entity version,
[CLA-entity.md](https://github.com/lumilang/.github/blob/main/CLA-entity.md);
open an issue to arrange it.

## Pull requests

- Branch from `main`, one change per pull request, titled as a full sentence.
- CI (`test`, `validate`, `e2e`) runs on every pull request. `main` takes it through the merge queue, which runs them
  once more on the merged result.
- A change to what Home Assistant says to a panel, the AI service or the website works with their last release, both ways:
  [the rule](https://github.com/lumilang/lumilang-interfaces/blob/main/contracts/README.md). `scripts/versions_e2e.sh integration`
  tries it with the last released panel firmware. The pull request says in one line what was tried (`Tried with: …`).
- A change a person can see adds `changelog.d/<slug>.<kind>.md` (`added`, `changed`, `fixed`, ...; `none` with a reason
  when nothing shows) and does not edit CHANGELOG.md: the release writes the files into it
  ([changelog.d](changelog.d/README.md)). `displays.js` and `editor.js` are built, not committed: `scripts/build_frontend.sh`.
- A tag `vX.Y.Z` publishes a pre-release, the beta channel. It becomes the stable release by hand and as it is, with the
  same version and the same zip: `gh release edit vX.Y.Z --prerelease=false --latest`. Do not run the workflow of that
  tag again afterwards: it would mark the release as a pre-release again.
- Requirement ids in `@req <ID>` markers are this repository's `requirements.yml`, or lumilang-interfaces' for shared ones.
- What you contribute is licensed as the rest of the repository, AGPL-3.0-only (LICENSE); third-party code keeps its
  own licence and is listed in NOTICE, so a pull request that adds some adds its row there.

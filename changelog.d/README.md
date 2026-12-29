# Changelog entries

One file per pull request and kind: `<slug>.<kind>.md`, kind one of `action-required`, `changed`, `added`,
`deprecated`, `removed`, `fixed`, `security`, or `none` (a line saying why nothing shows to a person). The file holds
the entry as a CHANGELOG bullet. A release writes the files into CHANGELOG.md under its version and removes them:
`python3 scripts/changelog.py release X.Y.Z`. Nobody edits CHANGELOG.md in a pull request. `scripts/changelog.py check`
(CI) asks for a file when a pull request changes `custom_components/`, `frontend/src/` or `blueprints/`.

---
kind: reference
status: active
last_verified: 2026-12-05
---

# Agent Practice Builds diagrams

Each picture is one PlantUML source with a PNG and an SVG rendered beside it. Two are C4 pictures, which show the system at a chosen zoom: its context, then its containers. Six are activity pictures of one command or workflow each. Each picture follows the code named in its row. Update the source when that code changes, then render again. The [architecture page](../architecture.md) explains what each picture shows.

| Picture | Zoom | Follows | Links to |
| --- | --- | --- | --- |
| [context.puml](context.puml) | C4 system context | [install.sh](../../install.sh), [justfile](../../justfile), [plugin/hooks/remind.py](../../plugin/hooks/remind.py) | [container.svg](container.svg) |
| [container.puml](container.puml) | C4 containers | [justfile](../../justfile), [install.sh](../../install.sh), the two marketplace manifests, the three plugin manifests, both hook registration files, [scripts/](../../scripts/), [tests/](../../tests/), the git hook config written by `install-worktree-hook` | [context.svg](context.svg) |
| [hook-reminder.puml](hook-reminder.puml) | Activity: one hook call | [plugin/hooks/remind.py](../../plugin/hooks/remind.py) | none |
| [scratch-wrapper.puml](scratch-wrapper.puml) | Activity: one wrapped recipe run | [scripts/with-build-scratch](../../scripts/with-build-scratch) | none |
| [scratch-cleanup.puml](scratch-cleanup.puml) | Activity: one cleanup | [scripts/clean-build-scratch](../../scripts/clean-build-scratch) | none |
| [install.puml](install.puml) | Activity: one install | [install.sh](../../install.sh) | none |
| [worktree-hook.puml](worktree-hook.puml) | Activity: one post-checkout | [scripts/copy-build-scratch-env](../../scripts/copy-build-scratch-env) | none |
| [strict-checks-setup.puml](strict-checks-setup.puml) | Activity: adopting strict checks in one repository | [plugin/skills/setup-strict-checks/SKILL.md](../../plugin/skills/setup-strict-checks/SKILL.md) | none |

[names.puml](names.puml) holds the label for each box on the C4 pictures. [style.iuml](style.iuml) holds the shared look of the activity pictures.

To render, run this from `docs/diagrams/` with PlantUML 1.2026.9 or later:

```sh
plantuml -tpng context.puml container.puml hook-reminder.puml scratch-wrapper.puml scratch-cleanup.puml install.puml worktree-hook.puml strict-checks-setup.puml
plantuml -tsvg context.puml container.puml hook-reminder.puml scratch-wrapper.puml scratch-cleanup.puml install.puml worktree-hook.puml strict-checks-setup.puml
```

The PNG render also writes `.cmapx` image maps for the two C4 pictures. Delete them, because the SVGs carry the links.

# Architecture scenarios page generator

Sources of `docs/architecture-scenarios.html`, the offline page that animates what the CloudFormation templates define
(root stack and nested stacks Security, Messaging, Data and App): a calculation, the history write and read, the
rejected requests, an internal failure and its alert, retries and dead letters, the registration at the shared API
edge, the deployment to dev (deploy or review-only, policy rehearsal) and to prod (deploy only, hardening), and the
stacks with one table card per stack (dev or prod names).

| File | What it holds |
|---|---|
| `layout.py` | Canvas size, the shared zones (Internet and GitHub, other repositories, AWS account) and the slots where nodes may sit. |
| `scenes.py` | Nodes, edges and steps of scenes 1 to 9. Each node and edge belongs to one scene; the build hides the others. |
| `stacks.py` | Stacks scene (one node per stack, links between stacks and to other repositories, step texts) and the purpose of every resource of the templates, with the node that shows it. |
| `icons/` | Official AWS Architecture Icons (release 07312025), copied byte for byte; file name = icon key. Never edit, recolour or crop them. |
| `engine.html` | The scenario animation engine (layout, playback, themes, resource table). Vendored as is; the data is injected. |
| `build.py` | Checks the data against `aws/cloudformation/templates` (root.yaml, nested/, stacks.json) and the dev parameter file, and writes the page. |

## Regenerate

From the repository root, with PyYAML installed (Python 3.11 or later for `tomllib`):

```bash
python scripts/diagrams/architecture/build.py          # writes docs/architecture-scenarios.html
python scripts/diagrams/architecture/build.py --check  # exit 1 if the committed page differs from what the sources give
```

The output is deterministic. The build fails (and writes nothing) when a template resource has no row in `stacks.py`
(or a row names a resource that no longer exists), when a link to another repository is no longer in the template
(certificate SSM reference, published SSM parameters, Cognito parameter), when a step names a node or edge of another
scene, when a scene passes 14 nodes or 9 steps, when a box text does not fit, when an icon file is missing or unused,
or when the data holds a 12-digit number, an e-mail address or an ARN with an account.

Stacks come from CloudFormation only. The Terraform tree (`aws/terraform`) and the `azure/` tree are not sources of
this page.

## When to update

- A resource added, removed or renamed in `templates/root.yaml` or `templates/nested/*.yaml`: the build fails until `stacks.py` describes it; update the
  resource count in the `p_stack` detail of `scenes.py` (the build checks it).
- A change in the parameter files, `aws/scripts/cfn_*.py`, the handlers or adapters of `aws/src`, or `.github/workflows/deploy*.yml`: read the
  changed code and update the captions in `scenes.py`. The build cannot check prose.
- Set `AS_OF` in `build.py` to the date of the change, run the build, open the page in a browser, look at the changed
  scenes (light and dark), then commit the sources and the page together.

## Rules for the data

- Draw only what the code says, in general terms: what the system is and how it works.
- Plain English; at most two or three sentences per step; one idea per step.
- No account ids, e-mail addresses, ARNs with account numbers or secret values: use `<env>` and `<account-id>`.
- New icon: copy the official file of the AWS Architecture Icons release unchanged to `icons/<key>.svg`. GitHub has no official AWS icon: a generic AWS icon is used and named in the node detail.

## Draw.io diagrams and the stacks map

`../architect_layers.py` and `../architect_components.py` write `docs/architect_layers.drawio` and
`docs/architect_components.drawio` (with `--png`, the PNG next to each) with the copy of `drawio_lib.py` next to them and
the shared dev and prod table of `../env_differences.py` (values read from the parameter files, stacks.json and the
templates): `python scripts/diagrams/architect_components.py docs <temporary html dir> --png`. `--check` compares with
the committed file and writes nothing. The components diagram embeds the icons of `icons/` (official, unchanged). The
PNG export loads the diagrams.net viewer, so it needs network access; look at the PNG before committing it.

`../stacks_map/build.py` writes `docs/stacks-map.html`, the explorer map of every template resource in the dev and prod
accounts and where it is drawn (`--check` as above). `--live FILE --out FILE` writes an internal copy with a live
overlay made outside the repository; it refuses any output under `docs/`, and that copy belongs in the git-ignored
`ai-related-docs/diagrams/` only.

# Investigation workspace

Use the paths below relative to the installed skill directory. Both helpers use Python 3.10+ and the standard library. Without Python, create the same notes directly and use the project's own test framework.

## Start a case

This PowerShell example assumes the current directory is the skill folder. Replace the case path and synthetic example details with the user's brief. Prefer an absolute case path outside the target and skill directories.

```powershell
$case = Join-Path $HOME 'PROYECTOS\rea\cases\export-order'
python scripts/init_case.py $case --target 'Sample exporter v1' --question 'Are ties stable?' --output 'Independent sorter with an optional secondary key' --evidence 'Sanitized input and output pairs' --done-when 'Reproduce original ordering on new inputs and test the optional key independently' --claude
```

The optional `--claude` adds a pointer to shared rules. `--budget` records a user limit. The helper accepts text descriptions only and never opens the target. It creates missing files exclusively. It leaves existing notes unchanged on reruns, including the original brief. Check the supplied directory before invoking. For an established investigation in a different layout, follow its conventions and keep agent instructions local to the case.

| Path | What to record |
| --- | --- |
| `target.md` | Request, version, scope, resources and observable finish condition |
| `AGENTS.md` and optional `CLAUDE.md` | Shared rules and the pointer for Claude |
| `evidence/` | Sanitized examples, recordings or references to controlled storage, hashes, exact locators and capture conditions |
| `findings.md` | Labeled claims, rival predictions and outcomes |
| `unknowns.md` and `dead_ends.md` | Missing evidence, negative results, contradictions and when to revisit |
| `spec.md` | Behavior, intentional deviations, comparison plan, thresholds and frozen expectations |
| `build/` and `tests/` | Independent result, fixtures and repeatable checks |
| `review.md` | Opening instruction, checks, exceptions, measured changes and next question |

Do not copy authentication material, entire account exports or raw third-party data into an investigation log. Keep evidence outside agent instruction files. If the target changes version, mark which results need to be rechecked.

## Compare JSON results

Use [compare_cases.py](../scripts/compare_cases.py) for deterministic outcomes. For motion, listening, usability, noisy model output or other approximate results, choose a meaningful rubric or domain test instead. The checker cannot decide whether a source is accurate or a holdout was genuinely unseen.

The following synthetic illustration shows the schema. For real work, derive expected values independently from the reference. Keep held-out answers away from the implementer when possible. A separate reviewer or test runner can retain the holdout. Document any leakage.

`tests/cases.json`

```json
[
  {"id":"ties","split":"baseline","expected":["B","A"],"evidence":"E1, sample output rows 1-2"},
  {"id":"empty","split":"holdout","expected":[],"evidence":"E2, unused empty export"}
]
```

Store inputs separately in `tests/inputs.json`, keyed by the same case IDs. For example, sort by descending score and preserve input order on ties.

```json
{"ties":[{"label":"B","score":7},{"label":"A","score":7}],"empty":[]}
```

Freeze the combined digest of both files in `spec.md` before implementation. On later runs use that recorded digest. Regenerating it before each comparison defeats the check. For media or non-JSON inputs, independently record and verify source hashes and omit `--inputs` from both calls.

```powershell
$check = (Resolve-Path 'scripts/compare_cases.py').Path
$plan = Join-Path $case 'tests\cases.json'
$fixtures = Join-Path $case 'tests\inputs.json'
$digest = python $check $plan --inputs $fixtures --require-holdout
if ($LASTEXITCODE -ne 0) { throw 'Invalid comparison plan' }
$digest
```

Have a separate runner feed the original inputs to the implementation and write a JSON object to `tests/actual.json`. In this illustration a correct result is `{"ties":["B","A"],"empty":[]}`. Never give the program the expected answers as inputs.

```powershell
python $check $plan (Join-Path $case 'tests\actual.json') --inputs $fixtures --sha256 $digest --require-holdout
```

Check the checker. Reverse the order of the tied items in a separate throwaway result, keeping all other cases unchanged. Rerun the same comparison on that copy. Expect exit 1 and a mismatch only for `ties`. If feasible, also inject a real defect into a disposable implementation and rerun the end-to-end test.

Exit 0 means all supplied cases matched, 1 means a mismatch, missing ID or extra result, and 2 means an invalid or changed plan, bad input or missing required holdout. The report lists IDs without output values. JSON arrays are ordered, object key order is irrelevant, decimals compare numerically and booleans are distinct from numbers. A missing holdout is reported as untested unless explicitly required.

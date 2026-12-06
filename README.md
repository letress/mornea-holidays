# mornea-holidays

Public holiday data for the **Mornea** alarm clock app, so alarms can skip public holidays and still
work fully offline. This repository contains **only data and the tools that produce it**, no app code.

- Published at **https://letress.github.io/mornea-holidays/** (GitHub Pages, files in [`data/`](data)).
- Updated weekly by a [workflow](.github/workflows/publish.yml), signed with Ed25519.
- Generated from [python-holidays](https://github.com/vacanza/holidays) (MIT license), see [NOTICE](NOTICE).

## Found a wrong or missing holiday?

[Open an issue](../../issues/new?template=missing-holiday.yml) with the country, the date and an
official source. Corrections to the underlying library are even better, report or fix them in
[python-holidays](https://github.com/vacanza/holidays/issues) too.

## What is published

| File | Content |
| --- | --- |
| `index.json` | data version, generation date, source and the list of calendars with the years that really have data |
| `<CC>.json`, `<CC>-<REGION>.json` | one calendar, e.g. `CZ.json`, `US-CA.json` |
| `changes.json` | holidays added, removed or moved by the latest update |
| `manifest.json` | SHA-256 of every file, version, `sequence` counter, `generated` (date of the data) and `checked` (last weekly verification) |
| `manifest.sig` | base64 Ed25519 signature over the exact bytes of `manifest.json` |

Calendar file: `{"h": [[date, name, nameEn, type, estimated], ...], "w": [workday, ...]}`.
`nameEn` is empty when it equals `name`. `type` is `p` (public), `b` (bank) or `o` (other).
`estimated` is `1` for dates that follow a lunar/Islamic calendar and are not confirmed yet.
`w` lists weekend days that are normal working days (see "Known limitations").

Coverage: 140 calendars, the previous year to ten years ahead. CZ, SK, EU/EEA, GB, CH, US (states),
CA (provinces), AU (states), NZ, JP, KR, CN, TW, HK, SG, IN, PH, VN, TH, MY, ID, plus German states.

## Verifying the data yourself

The public key is in [`public_key.txt`](public_key.txt) (raw 32-byte Ed25519 key, base64).

```
uv run --no-project --with cryptography python -I tools/sign.py verify --data data --public-key public_key.txt
```

The app does the same: it checks the signature of `manifest.json`, refuses a `sequence` lower than
the one it already has, and checks every downloaded file against the manifest. The host (GitHub)
therefore does not have to be trusted.

## How updates work

Every Monday the workflow regenerates the data with the newest python-holidays, compares it with the
published data (`tools/compare.py`) and writes a change list. If nothing alarming changed it signs
and publishes by itself. It stops and waits for a manual approval (environment `holiday-review`) when,
in any one calendar,

- 3 or more new public days off appear, or
- more than 30 % of the records change, or
- a calendar or a covered year disappears.

**How you find out and approve:** the workflow opens an issue (assigned to the owner, with the change
list) and GitHub also sends its normal "review required" notification (email, web and the GitHub mobile
app). Open the linked workflow run, click *Review deployments*, tick `holiday-review` and choose
*Approve and deploy* or *Reject*. Until then the published data stays as it is. To try the flow without
risk, run the workflow by hand with *test_review* ticked.

If the data did not change, only `checked` and `sequence` in the manifest are refreshed, so the app
can tell "verified recently" from "stale".

## Regenerating by hand

```
uv run --no-project --with holidays==0.110 python -I generator/generate.py \
    --base-year 2026 --generated 2026-12-06 --out data
```

The output is deterministic for a given library version, base year and date. After regenerating, sign
(`tools/sign.py manifest`) and verify. The private signing key is **not** in this repository: it lives
in the repository secret `HOLIDAYS_SIGNING_KEY`.

## Known limitations

- **Moved working days (e.g. China).** python-holidays does not provide them. The format supports them
  (`w`), but the dates must come from the official announcement: add them to
  [`generator/extra_workdays.json`](generator/extra_workdays.json) and regenerate. It is empty for now.
- **Slovakia.** The Slovak list changed recently; the data follows python-holidays (Act 241/1993 as
  amended).
- Regions use the library's ISO 3166-2 subdivision codes.

## Privacy

The files are static. Downloading them reveals your IP address to GitHub, like any web request. This
repository collects nothing and the data contains no personal information.

## License

The scripts and the repository content are under the [MIT License](LICENSE). The holiday data is
generated with python-holidays (MIT), see [NOTICE](NOTICE).

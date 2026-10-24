# FIX: history cards stage-colored identity

## Why
History grid cards looked uniform white with low stage discernibility; user asked for more character / easier stage recognition.

## What
- `ProposalCard`: `data-stage` + `is-stage-${stage}` on button; stage-colored tag class; dropped grid seed summary (title + stage tag + time only). Float cards get stage class/border lightly.
- `proposal.css`: left 4px stage accent stripe; soft tinted backgrounds (intake blue / landscape green / converge amber / vet coral / contract purple); wider grid `minmax(280px, 1fr)`; stage tag pills match.
- Tests: assert `data-stage` / `is-stage-*`, no summary slot.

## Verify
`cd apps/web && npm run test:unit -- src/features/proposal/` → 31/31 pass.

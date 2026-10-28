#!/usr/bin/env bash
# Kernel regression gates (offline). Usage: scripts/kernel/gate.sh [off|on|both]
# R1 proposal tests, R2 fast unit+integration suite, R3 report integration, R4 web typecheck.
# Known failures already on master e3b63ca are listed in scripts/kernel/baseline_failures.txt;
# a gate fails only on failures outside that list (R4: baseline_tsc.txt, pre-existing on master).
set -uo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
API="$ROOT/apps/api"; PY="$API/.venv/bin/python"
MODES="${1:-both}"; [ "$MODES" = both ] && MODES="off on"
OUT="${GATE_OUT:-/tmp/kernel-gate}"; mkdir -p "$OUT"
export MO_KERNEL_SESSION_DIR="$OUT/sessions"
status=0
summ() { "$PY" - "$1" <<'PY'
import sys, xml.etree.ElementTree as ET
r = ET.parse(sys.argv[1]).getroot()
s = r if r.tag == "testsuite" else r.find("testsuite")
t, f, e, sk = (int(s.get(k, 0)) for k in ("tests", "failures", "errors", "skipped"))
fails = []
for c in r.iter("testcase"):
    if c.find("failure") is not None or c.find("error") is not None:
        fails.append(c.get("classname").replace(".", "/") + ".py::" + c.get("name"))
print(f"{t-f-e-sk} passed, {f+e} failed, {sk} skipped")
open(sys.argv[1] + ".fails", "w").write("\n".join(fails) + ("\n" if fails else ""))
PY
}
check_new() { # $1 fails file
  local new; new=$(grep -vxF -f "$ROOT/scripts/kernel/baseline_failures.txt" "$1" || true)
  if [ -n "$new" ]; then echo "  NEW FAILURES:"; echo "$new" | sed 's/^/    /'; status=1; fi
}
cd "$API"
for mode in $MODES; do
  export MO_AGENT_KERNEL=$mode
  echo "== MO_AGENT_KERNEL=$mode"
  "$PY" -m pytest -p no:cacheprovider -q mo_api/tests/unit/test_proposal_consent.py \
     mo_api/tests/unit/test_proposal_playtest_fixes.py mo_api/tests/integration/test_proposals_api.py \
     --junitxml="$OUT/r1-$mode.xml" >/dev/null 2>&1
  echo -n "R1 proposal: "; summ "$OUT/r1-$mode.xml"; check_new "$OUT/r1-$mode.xml.fails"
  "$PY" -m pytest -p no:cacheprovider -q -n 6 -m "not slow and not live_model" \
     --junitxml="$OUT/r2-$mode.xml" >/dev/null 2>&1
  echo -n "R2 fast suite: "; summ "$OUT/r2-$mode.xml"; check_new "$OUT/r2-$mode.xml.fails"
  "$PY" -m pytest -p no:cacheprovider -q mo_api/tests/integration/test_report_packet_production_chain.py \
     mo_api/tests/integration/test_reader_report_failure_replay.py --junitxml="$OUT/r3-$mode.xml" >/dev/null 2>&1
  echo -n "R3 report integration: "; summ "$OUT/r3-$mode.xml"; check_new "$OUT/r3-$mode.xml.fails"
done
if [ -z "${SKIP_WEB:-}" ]; then
  (cd "$ROOT/apps/web" && npx tsc -b >"$OUT/r4.log" 2>&1)
  grep "error TS" "$OUT/r4.log" | sed 's/([0-9,]*)//' | sort -u > "$OUT/r4.errors"
  new_ts=$(comm -23 "$OUT/r4.errors" <(sort -u "$ROOT/scripts/kernel/baseline_tsc.txt") | wc -l)
  if [ "$new_ts" -eq 0 ]; then echo "R4 web typecheck: ok ($(wc -l <"$OUT/r4.errors") baseline errors, 0 new)"; else echo "R4 web typecheck: $new_ts NEW errors (see $OUT/r4.log)"; status=1; fi
fi
exit $status

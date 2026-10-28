/** Once per conversation+kind in this tab session — remount must not re-fire. */
export const stageKickoffStarted = new Set<string>()
/** @internal vitest only */
export function resetLandscapeAutoScanForTests() { stageKickoffStarted.clear() }
export function resetStageKickoffsForTests() { stageKickoffStarted.clear() }

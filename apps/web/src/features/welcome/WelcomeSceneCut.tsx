/** Short, non-interactive wipe confined to the incoming chapter. */
export function WelcomeSceneCut({ index, word }: { index: string; word: string }) {
  return <div className="poster-scene-cut" aria-hidden="true"><div className="poster-cut-plane"><span>{index}</span><strong>{word}</strong><i>MO / RESEARCH IN MOTION</i></div><div className="poster-cut-edge" /></div>
}

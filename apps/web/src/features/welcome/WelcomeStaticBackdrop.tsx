import {
  resolveWelcomeArtwork,
  type WelcomeArtwork,
} from './welcomeArtwork'

interface WelcomeStaticBackdropProps {
  activeChapter?: 0 | 1 | 2 | 3
  artwork?: WelcomeArtwork
}

const bundledArtwork = resolveWelcomeArtwork()

export function WelcomeStaticBackdrop({
  activeChapter = 0,
  artwork = bundledArtwork,
}: WelcomeStaticBackdropProps) {
  const chapterArtwork = artwork.chapters[activeChapter]

  return (
    <div
      className="mo-welcome-static-backdrop pointer-events-none absolute inset-0 overflow-hidden"
      data-testid="welcome-static-backdrop"
      aria-hidden="true"
    >
      {artwork.paperGrain ? (
        <img
          className="mo-welcome-art-grain"
          src={artwork.paperGrain}
          alt=""
          aria-hidden="true"
          draggable="false"
        />
      ) : null}
      {chapterArtwork ? (
        <img
          className="mo-welcome-art-plate"
          src={chapterArtwork}
          alt=""
          aria-hidden="true"
          draggable="false"
        />
      ) : null}
      {artwork.fragmentMask ? (
        <img
          className="mo-welcome-art-mask"
          src={artwork.fragmentMask}
          alt=""
          aria-hidden="true"
          draggable="false"
        />
      ) : null}
      <div className="absolute inset-y-[8%] right-[8%] w-px bg-blue-800/20" />
      <div className="absolute right-[5%] top-[18%] h-px w-[42%] bg-blue-800/20" />
      <div className="absolute right-[14%] top-[32%] size-4 border border-blue-800/40 bg-white" />
      <div className="absolute right-[30%] top-[52%] size-3 rotate-45 border border-blue-800/40 bg-blue-700/15" />
      <div className="absolute bottom-[18%] right-[8%] h-px w-[34%] bg-slate-950/20" />
      <div className="absolute bottom-[16%] right-[40%] size-2 rounded-full bg-blue-700" />
    </div>
  )
}

interface WelcomeArtworkStageProps {
  reducedMotion: boolean
}

/**
 * 欢迎页底层画布：灰白噪点底 + 四角套准标记。纯 CSS，无图片资源，首屏即显。
 * 重装饰（马赛克、坐标线、线稿）由懒加载的 WelcomeBlueprint 叠加。
 */
export function WelcomeArtworkStage({ reducedMotion }: WelcomeArtworkStageProps) {
  return (
    <div
      className="mo-welcome-artwork-stage mo-grain pointer-events-none absolute inset-0 overflow-hidden"
      data-reduced-motion={reducedMotion ? 'true' : 'false'}
      data-testid="welcome-artwork-stage"
      aria-hidden="true"
    >
      <span className="mo-welcome-corner" data-pos="tl" />
      <span className="mo-welcome-corner" data-pos="br" />
    </div>
  )
}

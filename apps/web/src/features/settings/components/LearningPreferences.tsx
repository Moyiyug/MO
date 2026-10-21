import { Gauge, GraduationCap, Lightbulb, MessageSquare } from 'lucide-react'

// TODO(lens-prefs): 关注视角 / 我的水平 / 回复长度 / 导师模式 需要后端用户偏好接口（尚未实现）。
// 接口落地前，本区只展示可选项并保持禁用，不写入任何设置。
const LENSES = ['工程思路', '均衡', '实现细节']
const LENGTHS = ['简短', '默认', '详细']

export function LearningPreferences() {
  return (
    <section id="settings-learning" className="m3-settings-section" aria-labelledby="settings-learning-title">
      <h2 id="settings-learning-title" className="m3-settings-h1">学习偏好</h2>
      <p className="m3-settings-lead">新建笔记本时的默认设置，对话、Studio 和引导学习都会按这里写作。</p>
      <div className="m3-notice m3-notice--info m3-settings-notice" role="note">
        <Lightbulb aria-hidden />
        <div>
          <p className="m3-settings-row-title">即将推出</p>
          <small>偏好需要后端保存接口，目前仅展示选项、不可修改。导师模式可在每个笔记本的对话里单独开启。</small>
        </div>
      </div>
      <h3 className="m3-settings-h3">新建笔记本的默认值</h3>
      <div className="m3-card m3-settings-card" aria-disabled="true">
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><Lightbulb /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">关注视角</p>
            <p className="m3-settings-row-sub">工程思路：先讲问题、设计取舍和为什么这样做</p>
          </div>
          <div className="m3-cbg" role="group" aria-label="关注视角（暂不可修改）">
            {LENSES.map((lens) => <button key={lens} type="button" disabled>{lens}</button>)}
          </div>
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><GraduationCap /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">我的水平</p>
            <p className="m3-settings-row-sub">决定术语解释的深浅</p>
          </div>
          <select className="m3-select-chip m3-settings-select" aria-label="我的水平（暂不可修改）" disabled defaultValue="">
            <option value="">未设置</option>
          </select>
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><MessageSquare /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">回复长度</p>
          </div>
          <div className="m3-cbg" role="group" aria-label="回复长度（暂不可修改）">
            {LENGTHS.map((length) => <button key={length} type="button" disabled>{length}</button>)}
          </div>
        </div>
        <div className="m3-settings-row">
          <span className="m3-settings-row-icon" aria-hidden><Gauge /></span>
          <div className="min-w-0 flex-1">
            <p className="m3-settings-row-title">导师模式</p>
            <p className="m3-settings-row-sub">一步步讲解，回答后追问一个检验理解的问题</p>
          </div>
          <button type="button" role="switch" aria-checked="false" className="m3-switch" aria-label="默认开启导师模式（暂不可修改）" disabled />
        </div>
      </div>
    </section>
  )
}

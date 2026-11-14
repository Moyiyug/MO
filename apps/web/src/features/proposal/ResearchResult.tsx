import { useId, useState } from 'react'
import { Link } from 'react-router-dom'
import { ArrowRight, ArrowUpRight, ChartNoAxesCombined, Check, ChevronDown, CircleAlert, FileText, GitCompareArrows, MessageCircle, PencilLine, Plus, Sparkles } from 'lucide-react'

import { reproLogUrl } from '@/api/repro'
import { routePaths } from '@/app/routePaths'
import { Menu } from '@/components/ui/menu'
import { logLineId } from '@/features/repro/reproView'
import type { ResearchExperiment, StudyResult, StudyRun, StudyVersion } from '@/types/researchWorkspace'

const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 })
const signed = (value: number) => `${value > 0 ? '+' : ''}${number.format(value)}`

function resultDiscussion(runIds: string[], question: string) {
  return `本轮只讨论已有结果。\n运行 ID：${runIds.join('、')}\n${question}`
}

function evidenceHref(runId: string, result: StudyResult) {
  return `${routePaths.repro.run(runId)}#${logLineId(result.evidence.step_id, result.evidence.stream, result.evidence_line)}`
}

function ResultChart({ result, runId, onAsk, askDisabled }: {
  result: StudyResult; runId: string; onAsk?: (text: string) => void; askDisabled: boolean
}) {
  const label = useId()
  const firstAfterChange = result.samples.findIndex(sample => result.change_point != null && sample.x > result.change_point)
  const initial = firstAfterChange >= 0 ? firstAfterChange : Math.max(0, result.samples.length - 1)
  const [selected, setSelected] = useState(initial)
  if (result.samples.length < 2) return null
  const samples = result.samples
  const point = samples[Math.min(selected, samples.length - 1)]
  const left = 43, right = 540, top = 12, bottom = 144
  const xMin = samples[0].x
  const xMax = samples.at(-1)!.x
  const largest = Math.max(1, ...samples.flatMap(sample => Object.values(sample.values)), result.comparison.nominal_target ?? 0)
  const step = 10 ** Math.floor(Math.log10(largest))
  const yMax = Math.ceil(largest / step) * step
  const xAt = (x: number) => left + (x - xMin) / Math.max(1, xMax - xMin) * (right - left)
  const yAt = (y: number) => bottom - y / yMax * (bottom - top)
  const nominal = result.comparison.nominal_target

  return <figure className="ir-chart">
    <figcaption><span>{result.metric_label || result.metric} <small>· {result.unit}</small></span><span>{result.axis_label} {point.x}</span></figcaption>
    <svg viewBox="0 0 560 176" role="img" aria-labelledby={label}>
      <title id={label}>{result.metric_label}随{result.axis_label}变化</title>
      {[0, 1, 2, 3, 4].map(index => {
        const value = yMax * index / 4
        return <g key={index} className="ir-gridline"><line x1={left} x2={right} y1={yAt(value)} y2={yAt(value)} /><text x={left - 8} y={yAt(value) + 4} textAnchor="end">{number.format(value)}</text></g>
      })}
      {[xMin, Math.round((xMin + xMax) / 2), xMax].map((x, index) => <text key={index} className="ir-axis" x={xAt(x)} y={bottom + 19} textAnchor="middle">{x}</text>)}
      {result.change_point && result.change_point >= xMin && result.change_point <= xMax ? <g className="ir-reference">
        <line x1={xAt(result.change_point)} x2={xAt(result.change_point)} y1={top} y2={bottom} /><text x={xAt(result.change_point) + 5} y={top + 13}>环境突变</text>
      </g> : null}
      {nominal != null ? <g className="ir-reference"><line x1={left} x2={right} y1={yAt(nominal)} y2={yAt(nominal)} />
        <text x={right - 4} y={yAt(nominal) - 5} textAnchor="end">标称 {number.format(nominal)}%</text></g> : null}
      <line className="ir-chart-cursor" x1={xAt(point.x)} x2={xAt(point.x)} y1={top + 4} y2={bottom} />
      {result.methods.map((method, index) => <g key={method.id} className={`ir-series ir-series-${index}`}>
        <polyline points={samples.map(sample => `${xAt(sample.x)},${yAt(sample.values[method.id])}`).join(' ')} />
        <circle cx={xAt(point.x)} cy={yAt(point.values[method.id])} r={4} />
      </g>)}
      <rect className="ir-chart-hit" x={left} y={top} width={right - left} height={bottom - top} onPointerMove={event => {
        if (event.pointerType !== 'mouse') return
        const area = event.currentTarget.getBoundingClientRect()
        const x = xMin + (event.clientX - area.left) / area.width * (xMax - xMin)
        const nearest = samples.reduce((best, sample, index) => Math.abs(sample.x - x) < Math.abs(samples[best].x - x) ? index : best, 0)
        setSelected(nearest)
      }} />
    </svg>
    <label className="ir-scrubber"><span>查看数据点</span><input type="range" min={0} max={samples.length - 1} value={selected}
      aria-valuetext={`${result.axis_label} ${point.x}`} onChange={event => setSelected(Number(event.target.value))} /></label>
    <div className="ir-legend">{result.methods.map((method, index) => <span key={method.id} className={`ir-legend-${index}`}>
      <i aria-hidden="true" /> {method.label} <strong>{number.format(point.values[method.id])}</strong>
    </span>)}</div>
    {onAsk ? <button type="button" className="m3-btn m3-btn--text" disabled={askDisabled} onClick={() => onAsk(resultDiscussion(
      [runId], `数据点 x：${point.x}\n请以已核对的运行证据为准，解释选中数据点能说明什么，以及要观察变化还需要在图上对照哪里。`,
    ))}><MessageCircle size={15} /> 这个数据点怎么看</button> : null}
  </figure>
}

function observationCue(result: StudyResult) {
  if (result.domain === 'coverage' && result.comparison.nominal_target != null) {
    return `把两种方法的覆盖率和标称 ${number.format(result.comparison.nominal_target)}% 对照。哪一种更接近目标？`
  }
  const change = result.change_point
  if (change != null && result.samples.some(sample => sample.x <= change) && result.samples.some(sample => sample.x > change)) {
    return '沿着图上的突变标记，比较前后几个观测点。两条线的距离怎么变了？'
  }
  return '比较两种方法的观测值和区间。你先注意到哪个差异？'
}

function ResultReading({ version, runId, result, onAsk, askDisabled }: {
  version: StudyVersion; runId: string; result: StudyResult; onAsk: (text: string) => void; askDisabled: boolean
}) {
  const id = useId()
  const [isWriting, setIsWriting] = useState(false)
  const [observation, setObservation] = useState('')
  const cue = observationCue(result)
  const discuss = (question: string) => onAsk(resultDiscussion([runId],
    `实验「${version.spec.title}」第 ${version.revision} 版。${question}`))

  return <section className="ir-result-reading" aria-labelledby={`${id}-title`}>
    <header>
      <span className="ir-reading-icon"><ChartNoAxesCombined size={18} aria-hidden="true" /></span>
      <div><h4 id={`${id}-title`}>先观察，再讨论</h4><p>{cue}</p></div>
    </header>
    {isWriting ? <form className="ir-observation-form" onSubmit={event => {
      event.preventDefault()
      if (!observation.trim() || askDisabled) return
      discuss(`请先回应我的观察，结合已核对的运行证据区分图上事实、解释和还不能判断的内容。最后可问我一个具体的观察问题。\n我的观察：${observation.trim()}`)
    }}>
      <label htmlFor={`${id}-observation`}>我的观察</label>
      <textarea id={`${id}-observation`} autoFocus rows={2} maxLength={600} value={observation}
        placeholder="写下一处趋势、差异或你没看懂的地方" onChange={event => setObservation(event.target.value)} />
      <button type="submit" className="m3-btn m3-btn--filled" disabled={askDisabled || !observation.trim()}>
        <MessageCircle size={15} /> 带着观察讨论
      </button>
    </form> : null}
    <div className="ir-reading-actions">
      {!isWriting ? <button type="button" className="m3-btn m3-btn--tonal" onClick={() => setIsWriting(true)}>
        <PencilLine size={15} /> 写下我的观察
      </button> : null}
      <button type="button" className="m3-btn m3-btn--text" disabled={askDisabled} onClick={() => discuss(
        '请用新手能听懂的话带我读这个结果。先讲汇总数据里看到什么，再说这次还不能判断什么，并告诉我可以在图上自己对照哪里。请引用已核对的运行证据。',
      )}><Sparkles size={15} /> AI 解读结果</button>
    </div>
  </section>
}

export function ResearchResult({ version, run, onAsk, askDisabled = false, onNext, onCompare }: {
  version: StudyVersion; run: StudyRun; onAsk?: (text: string) => void; askDisabled?: boolean
  onNext?: () => void; onCompare?: (runId: string) => void
}) {
  const result = run.result
  if (!result) return null
  return <div className="ir-study-result">
    <div className="ir-metrics">
      {result.methods.map((method, index) => <div key={method.id} className={`ir-metric ir-metric-${index}`}>
        <span>{index === 0 ? '基线' : '待比较方法'} · {method.label}</span>
        <strong>{number.format(method.mean)}<small>{result.unit === '%' ? '%' : ` ${result.unit}`}</small></strong>
        <span>约 95% 区间 {method.interval_95_approx.map(value => number.format(value)).join(' ~ ')}
          {method.mean_interval_width != null ? ` · 平均宽度 ${number.format(method.mean_interval_width)}` : ''}</span>
      </div>)}
    </div>
    <ResultChart key={run.id} result={result} runId={run.id} onAsk={onAsk} askDisabled={askDisabled} />
    {onAsk ? <ResultReading key={run.id} version={version} runId={run.id} result={result} onAsk={onAsk} askDisabled={askDisabled} /> : null}
    <p className="ir-finding"><ChartNoAxesCombined size={18} aria-hidden="true" /> <span>{result.comparison.summary}</span></p>
    <p className="ir-muted">{result.repeats} 次{result.domain === 'bandit' ? '独立重复' : '外层模拟'} · 执行 {number.format(result.elapsed_seconds)} 秒 · {result.purpose === 'evaluation' ? '专用评估种子流' : '探索样本'}</p>
    <p className="ir-limitation">{version.review.conditions.limitation} {result.comparison.scope}</p>
    <div className="ir-actions ir-result-actions" role="group" aria-label="后续验证与证据">
      <Link className="m3-btn m3-btn--text" to={evidenceHref(run.id, result)}><FileText size={15} /> 查看证据 <ArrowUpRight size={13} /></Link>
      {onCompare ? <button type="button" className="m3-btn m3-btn--outlined" onClick={() => onCompare(run.id)}><GitCompareArrows size={15} /> 比较此结果</button> : null}
      {onNext ? <button type="button" className="m3-btn m3-btn--outlined" onClick={onNext}><Plus size={16} />
        {result.purpose === 'evaluation' ? '探索并验证新改动' : '准备下一轮'}</button> : null}
    </div>
    <details className="ir-detail">
      <summary><FileText size={15} /> 指标定义与原始日志 <ChevronDown size={15} /></summary>
      {result.metric_definition ? <p>{result.metric_definition}</p> : null}
      <div className="ir-actions">
        <a className="m3-btn m3-btn--text" href={reproLogUrl(run.id, result.evidence.step_id)} target="_blank" rel="noreferrer">实测日志 · 第 {result.evidence_line} 行 <ArrowUpRight size={14} /></a>
      </div>
    </details>
  </div>
}

export function ResearchComparison({ experiments, startingRun, onAsk }: {
  experiments: ResearchExperiment[]; startingRun?: string; onAsk?: (text: string) => void
}) {
  const items = [...experiments].reverse().flatMap(experiment => [...experiment.versions].reverse().flatMap(version =>
    [...version.runs].reverse().flatMap(run => run.result ? [{ version, run, result: run.result }] : [])))
  const [leftId, setLeftId] = useState('')
  const [rightId, setRightId] = useState(startingRun ?? '')
  if (items.length < 2) return <p className="ir-limitation">至少需要两次带实测结果的实验。</p>
  const right = items.find(item => item.run.id === rightId)
    ?? items.find(item => items.some(other => other.run.id !== item.run.id
      && other.result.protocol_hash === item.result.protocol_hash))
    ?? items[0]
  const alternatives = items.filter(item => item.run.id !== right.run.id)
  const left = alternatives.find(item => item.run.id === leftId)
    ?? alternatives.find(item => item.result.protocol_hash === right.result.protocol_hash)
    ?? alternatives[0]
  const compatible = left.result.protocol_hash === right.result.protocol_hash
  const difference = right.result.methods[1].mean - left.result.methods[1].mean
  const intervals = [left, right].flatMap(item => item.result.methods[1].interval_95_approx)
  const low = Math.min(...intervals)
  const high = Math.max(...intervals)
  const position = (value: number) => high === low ? 50 : 100 * (value - low) / (high - low)
  const changed = [...new Set([...Object.keys(left.version.spec.settings), ...Object.keys(right.version.spec.settings)])]
    .filter(key => left.version.spec.settings[key] !== right.version.spec.settings[key])
  return <section className="ir-compare" aria-label="比较实验结果">
    <div className="ir-compare-status" data-compatible={compatible} role="status">
      <span className="ir-compare-status-icon">{compatible ? <Check size={19} /> : <CircleAlert size={20} />}</span>
      <div><strong>{compatible ? '同一评估协议' : '两次实验的评估协议不同。'}</strong>
        <p>{compatible ? '展示平均观测的描述性差异。' : '可分别查看结果。比较前请核对数据、种子、基线和指标定义。'}</p></div>
      {compatible ? <div className="ir-compare-delta"><span>第二次 − 第一次</span>
        <strong>{signed(difference)} <small>{right.result.unit === '%' ? '个百分点' : right.result.unit}</small></strong></div> : null}
    </div>
    <div className="ir-compare-cols">
      {[{ item: left, set: setLeftId, other: right }, { item: right, set: setRightId, other: left }].map(({ item, set, other }, index) => {
        const measured = item.result.methods[1]
        const side = index === 0 ? '第一次实验' : '第二次实验'
        return <article className="ir-compare-column" data-side={index} key={index} aria-label={side}>
          <div className="ir-compare-side"><span /><h3>{side}</h3></div>
          <Menu align="start" label={`选择${side}`} className="ir-compare-picker"
            trigger={props => <button type="button" className="ir-compare-picker-button" aria-label={`更换${side}：${item.version.spec.title}`} {...props}>
              <span><strong>{item.version.spec.title}</strong><small>方案 {item.version.revision} · 尝试 {item.run.attempt}</small></span><ChevronDown size={17} />
            </button>}
            items={items.filter(candidate => candidate.run.id !== other.run.id).map(candidate => ({
              key: candidate.run.id, checked: candidate.run.id === item.run.id, onSelect: () => set(candidate.run.id),
              icon: candidate.run.id === item.run.id ? <Check size={16} /> : <ChartNoAxesCombined size={16} />,
              label: <span className="ir-compare-option"><strong>{candidate.version.spec.title}</strong>
                <small>方案 {candidate.version.revision} · 尝试 {candidate.run.attempt} · {candidate.result.metric_label || candidate.result.methods[1].label}</small></span>,
            }))} />
          <div className="ir-compare-reading">
            <p className="ir-compare-method">{measured.label}</p>
            <p className="ir-compare-number">{number.format(measured.mean)} <small>{item.result.unit}</small></p>
            <p className="ir-compare-metric">{item.result.metric_label || item.result.metric}</p>
            {compatible ? <div className="ir-compare-range" aria-hidden="true">
              <span style={{ left: `${position(measured.interval_95_approx[0])}%`, width: `${position(measured.interval_95_approx[1]) - position(measured.interval_95_approx[0])}%` }} />
              <i style={{ left: `${position(measured.mean)}%` }} />
            </div> : null}
            <p className="ir-compare-interval">约 95% 区间 <strong>{measured.interval_95_approx.map(value => number.format(value)).join(' 至 ')}</strong></p>
          </div>
          <div className="ir-compare-card-foot"><span>{item.result.repeats} 次重复 · {number.format(item.result.elapsed_seconds)} 秒</span>
          <Link className="m3-btn m3-btn--text" to={evidenceHref(item.run.id, item.result)}>查看证据 <ArrowUpRight size={14} /></Link>
          </div>
        </article>
      })}
    </div>
    <div className="ir-compare-footer">
    {changed.length ? <details className="ir-compare-details ir-detail"><summary>参数差异（{changed.length} 项） <ChevronDown size={15} /></summary>
      <ul className="ir-compare-diffs">{changed.map(key => <li key={key}><strong>{right.version.review.settings_labels[key] ?? left.version.review.settings_labels[key] ?? key}</strong>
        <span>{String(left.version.spec.settings[key] ?? '未填写')}</span><ArrowRight size={14} /><span>{String(right.version.spec.settings[key] ?? '未填写')}</span></li>)}</ul>
    </details> : <p className="ir-compare-nochanges">已填写的参数一致</p>}
    {onAsk ? <button type="button" className="m3-btn m3-btn--filled ir-compare-ai" onClick={() => onAsk(resultDiscussion(
      [left.run.id, right.run.id], compatible
        ? '请带我读这两次实验。先核对评估协议，再说明观测差与限制，给我一个可以自己复核的对照点。'
        : '请说明这两次实验不能直接比较的原因，并分别解释各自的观测，不计算两者的差值或提升。',
    ))}>
      <Sparkles size={16} /> {compatible ? '请 AI 解读这两次实验' : '请 AI 解释条件差异'}
    </button> : null}
    </div>
  </section>
}

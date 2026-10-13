import type { ParamCard } from '@/types'

export function ParamCards({ params }: { params: ParamCard[] }) {
  if (params.length === 0) return null
  return <div className="mo-mech-params">
    {params.map((param) => <article key={param.name} id={`mech-param-${param.name}`} className="mo-mech-param">
      <h3>{param.name}</h3>
      <p>{param.meaning}</p>
      <p>↑ 调大：{param.effect_up}</p>
      <p>↓ 调小：{param.effect_down}</p>
      {param.typical && <p>典型值：{param.typical}</p>}
    </article>)}
  </div>
}

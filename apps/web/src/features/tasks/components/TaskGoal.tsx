import { shortTaskGoal } from '../taskGoal'

export function TaskGoalDetails({ goal }: { goal: string }) {
  if (goal === shortTaskGoal(goal)) return null
  return (
    <details className="m3-task-goal">
      <summary>完整研究目标</summary>
      <p>{goal}</p>
    </details>
  )
}

export function shortTaskGoal(goal: string): string {
  const line = goal.trim().replace(/\s+/g, ' ')
  const characters = Array.from(line)
  return characters.length <= 32 ? line : `${characters.slice(0, 31).join('').trimEnd()}…`
}

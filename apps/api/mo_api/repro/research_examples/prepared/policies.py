"""Policies consume selected-action history. The evaluator owns the environment."""

from __future__ import annotations

from random import Random


def action_from_feedback(history, arm_count: int, epsilon: float, rng: Random) -> int:
    if len(history) < arm_count:
        return len(history)
    if rng.random() < epsilon:
        return rng.randrange(arm_count)
    counts, sums = [0] * arm_count, [0.0] * arm_count
    for arm, reward in history:
        counts[arm] += 1
        sums[arm] += reward
    scores = [total / count if count else 0.5 for total, count in zip(sums, counts)]
    maximum = max(scores)
    return rng.choice([arm for arm, score in enumerate(scores) if score == maximum])


def cumulative_epsilon(settings: dict, arm_count: int, seed: int):
    rng = Random(seed)
    counts, sums = [0] * arm_count, [0.0] * arm_count

    def choose():
        if sum(counts) < arm_count:
            return sum(counts)
        if rng.random() < settings["epsilon"]:
            return rng.randrange(arm_count)
        scores = [total / count for total, count in zip(sums, counts)]
        maximum = max(scores)
        return rng.choice([arm for arm, score in enumerate(scores) if score == maximum])

    def observe(arm, reward):
        counts[arm] += 1
        sums[arm] += reward

    return choose, observe


def fixed_window(settings: dict, arm_count: int, seed: int):
    rng = Random(seed)
    history = []
    window = settings["window"]

    def choose():
        return action_from_feedback(history[-window:], arm_count, settings["epsilon"], rng)

    def observe(arm, reward):
        history.append((arm, reward))

    return choose, observe


def adaptive_window(settings: dict, arm_count: int, seed: int):
    rng = Random(seed)
    history = []
    window, short = settings["window"], settings["short_window"]

    def choose():
        feedback = history[-window:]
        if len(feedback) >= 2 * short:
            older, recent = feedback[:-short], feedback[-short:]
            # Compare observations for the same arm to reduce policy-mix confounding.
            for arm in range(arm_count):
                before = [reward for action, reward in older if action == arm]
                after = [reward for action, reward in recent if action == arm]
                if len(before) >= 3 and len(after) >= 3 and abs(
                    sum(after) / len(after) - sum(before) / len(before)
                ) >= settings["drift_threshold"]:
                    feedback = recent
                    break
        return action_from_feedback(feedback, arm_count, settings["epsilon"], rng)

    def observe(arm, reward):
        history.append((arm, reward))

    return choose, observe


def mabwiser_epsilon(settings: dict, arm_count: int, seed: int):
    from mabwiser.mab import LearningPolicy, MAB

    arms = list(range(arm_count))
    model = MAB(arms, LearningPolicy.EpsilonGreedy(epsilon=settings["epsilon"]), seed=seed)
    initial_feedback = []
    warmed = False

    def choose():
        return int(model.predict()) if warmed else arms[len(initial_feedback)]

    def observe(arm, reward):
        nonlocal warmed
        if warmed:
            model.partial_fit([arm], [reward])
            return
        initial_feedback.append(reward)
        if len(initial_feedback) == arm_count:
            model.fit(arms, initial_feedback)
            warmed = True

    return choose, observe


BANDIT_POLICIES = {
    "cumulative_epsilon": cumulative_epsilon,
    "fixed_window": fixed_window,
    "adaptive_window": adaptive_window,
    "mabwiser_epsilon": mabwiser_epsilon,
}

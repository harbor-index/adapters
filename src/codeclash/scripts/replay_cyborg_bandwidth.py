"""Replay bandwidth-dropped friendly sends in a separate copy of the scored CybORG worlds.

Run inside the corrected native arena image. Both observed and unobserved runs
use the unchanged Sleep starter. Only the diagnostic copy admits a dropped send.
"""

from contextlib import nullcontext
import copy
import json
import random
from statistics import mean
from unittest.mock import patch

import numpy as np
from blue_actions import BlueActionWrapper
from CybORG import CybORG
from CybORG.Simulator.Scenarios import DroneSwarmScenarioGenerator


def simulate(seed, *, observe):
    random.seed(seed)
    np.random.seed(seed)
    env = BlueActionWrapper(
        CybORG(DroneSwarmScenarioGenerator(num_drones=8), "sim", seed=seed)
    )
    env.reset()
    controller = env.env.environment_controller
    original_execute = controller.execute_action
    drops = []
    step_rewards = []
    delivered_control = False

    def record(action):
        nonlocal delivered_control
        if type(action).__name__ != "SendData" or not action.agent.startswith(
            "green_agent_"
        ):
            return original_execute(action)
        bandwidth_drop = any(action is item for item in controller.dropped_actions)
        if not bandwidth_drop and (delivered_control or action.dropped):
            # Routeless transmissions may also be marked dropped. Their failure
            # is distinct from a scheduler rejecting an otherwise valid route.
            return original_execute(action)

        probe = copy.deepcopy(action)
        probe.dropped = False
        admitted = probe.execute(copy.deepcopy(controller.state)).success.name
        actual = original_execute(action)
        if bandwidth_drop:
            if actual.success.name != "FALSE":
                raise ValueError(
                    "A bandwidth-dropped transmission unexpectedly succeeded"
                )
            drops.append(
                {
                    "step": len(step_rewards) + 1,
                    "sender": action.agent,
                    "admitted_result": admitted,
                }
            )
        else:
            if admitted != actual.success.name:
                raise ValueError(
                    "An unchanged transmission produced a different outcome in its copied world"
                )
            delivered_control = actual.success.name == "TRUE"
        return actual

    observer = (
        patch.object(controller, "execute_action", record) if observe else nullcontext()
    )
    with observer:
        for _ in range(5):
            _, rewards, done, _ = env.step({actor: 0 for actor in env.agents})
            step_rewards.append(mean(rewards.values()))
            if all(done.values()):
                break
    return step_rewards, drops, delivered_control


def main():
    rounds = []
    for seed in range(4102, 4108):
        baseline, _, _ = simulate(seed, observe=False)
        scores, events, control = simulate(seed, observe=True)
        if baseline != scores or not control:
            raise ValueError(f"Diagnostic controls failed on world {seed}")
        rounds.append(
            {
                "seed": seed,
                "score": sum(scores),
                "events": events,
                "successful_send_control": control,
            }
        )
    print(json.dumps(rounds, indent=2))


if __name__ == "__main__":
    main()

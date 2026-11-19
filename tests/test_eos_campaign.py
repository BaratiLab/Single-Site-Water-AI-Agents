from waterpot.eos_campaign import group_states, state_key, target_steps


def test_eos_state_grouping_and_targets_are_deterministic():
    jobs = [
        {"id": "b", "temperature_K": 298.15, "density_g_cm3": 1.0, "replica": 1,
         "timestep_fs": 1.0},
        {"id": "a", "temperature_K": 298.15, "density_g_cm3": 1.0, "replica": 0,
         "timestep_fs": 1.0},
        {"id": "c", "temperature_K": 288.15, "density_g_cm3": 0.98, "replica": 0,
         "timestep_fs": 0.5},
    ]
    groups = group_states(jobs)
    assert [state_key(group[0]) for group in groups] == [(288.15, 0.98), (298.15, 1.0)]
    assert [job["replica"] for job in groups[1]] == [0, 1]
    assert target_steps(jobs[0], 200) == 200_000
    assert target_steps(jobs[2], 200) == 400_000

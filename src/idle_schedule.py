"""Choose longer checks only from known, per-round availability observations."""

import math

IDLE_TASKS = ("home_base", "home_lab", "pet_house", "builder_base", "builder_lab",
              "home_attacks", "builder_attacks")


def idle_interval_seconds(config):
    value = getattr(config, "SMART_IDLE_CHECK_INTERVAL", 15)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return 0
    return min(3600, max(0, value * 60))


def pass_is_idle(slots, exclusions, resources, *, home_reserved=0, builder_reserved=0):
    for task, key, reserved in (
        ("home_base", "home_builders", home_reserved),
        ("builder_base", "builder_builders", builder_reserved),
    ):
        if task not in exclusions:
            value = slots.get(key)
            if type(value) is not int or value < 0 or value > max(0, reserved):
                return False
    for task, key in (("home_lab", "home_lab"), ("builder_lab", "builder_lab"),
                      ("pet_house", "pet_house")):
        if task not in exclusions and slots.get(key) is not False:
            return False
    for task, village, keys in (
        ("home_attacks", "Home", {"gold", "elixir", "dark_elixir"}),
        ("builder_attacks", "Builder", {"gold", "elixir"}),
    ):
        if task not in exclusions:
            state = resources.get(village)
            if not isinstance(state, dict) or set(state) != keys or any(value is not True for value in state.values()):
                return False
    return True


def round_delay(default, observations, expected_profiles, config, *, settings=None):
    interval = idle_interval_seconds(config)
    known_idle = (interval > default and expected_profiles > 0
                  and len(observations) == expected_profiles
                  and all(value is True for value in observations))
    if settings is not None:
        known_idle = (known_idle and len(settings) == expected_profiles
                      and all(value is not None for value in settings)
                      and all(value == settings[0] for value in settings))
    return (max(default, interval), True) if known_idle else (default, False)

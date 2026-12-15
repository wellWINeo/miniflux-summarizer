import json
import tempfile
from pathlib import Path

import pytest

from miniflux_summarizer.config import PresetConfig, load_config


def _write_config(data: dict) -> Path:
    f = tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False)
    json.dump(data, f)
    f.close()
    return Path(f.name)


MINIMAL_CONFIG = {
    "miniflux": {
        "base_url": "https://reader.example.com",
        "api_key": "test-key",
    },
    "llm": {
        "model": "gpt-4o",
        "base_url": "https://api.openai.com/v1",
        "api_key": "sk-test",
    },
    "agents": {
        "test-agent": {
            "sources": [{"kind": "category", "id": 10}],
            "target_feed_id": 42,
            "prompt": "Summarize",
        },
    },
}


def test_load_config_minimal():
    path = _write_config(MINIMAL_CONFIG)
    cfg = load_config(path, "test-agent")
    assert cfg.miniflux_base_url == "https://reader.example.com"
    assert cfg.miniflux_api_key == "test-key"
    assert cfg.llm_model == "gpt-4o"
    assert cfg.llm_base_url == "https://api.openai.com/v1"
    assert cfg.llm_api_key == "sk-test"
    assert cfg.llm_timeout_seconds == 60.0
    assert cfg.llm_max_attempts == 3
    assert cfg.agent_name == "test-agent"
    assert cfg.sources == [{"kind": "category", "id": 10}]
    assert cfg.target_feed_id == 42
    assert cfg.prompt == "Summarize"
    assert cfg.ignore == []
    assert cfg.agent.autoread is False


@pytest.mark.parametrize(
    ("settings", "expected"),
    [({"timeout_seconds": 9}, (9.0, 3)), ({"max_attempts": 4}, (60.0, 4))],
)
def test_load_config_accepts_each_llm_option_independently(settings, expected):
    data = {**MINIMAL_CONFIG, "llm": {**MINIMAL_CONFIG["llm"], **settings}}
    cfg = load_config(_write_config(data), "test-agent")
    assert (cfg.llm_timeout_seconds, cfg.llm_max_attempts) == expected


@pytest.mark.parametrize(
    "value", [True, False, None, "12", [], {}, 0, -0.5, float("nan"), float("inf"), -float("inf"), 10**400],
)
def test_load_config_rejects_invalid_llm_timeout(value):
    data = {**MINIMAL_CONFIG, "llm": {**MINIMAL_CONFIG["llm"], "timeout_seconds": value}}
    with pytest.raises(ValueError, match=r"llm\.timeout_seconds"):
        load_config(_write_config(data), "test-agent")


@pytest.mark.parametrize("value", [True, False, None, "3", [], {}, 0, -1, 2.5, 3.0])
def test_load_config_rejects_invalid_llm_max_attempts(value):
    data = {**MINIMAL_CONFIG, "llm": {**MINIMAL_CONFIG["llm"], "max_attempts": value}}
    with pytest.raises(ValueError, match=r"llm\.max_attempts"):
        load_config(_write_config(data), "test-agent")


def test_load_config_parses_autoread_true():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "autoread": True,
            },
        },
    }

    cfg = load_config(_write_config(data), "test-agent")

    assert cfg.agent.autoread is True


@pytest.mark.parametrize("value", [None, "true", 0, 1, [], {}])
def test_load_config_rejects_invalid_autoread(value):
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "autoread": value,
            },
        },
    }

    with pytest.raises(ValueError, match="autoread must be a boolean"):
        load_config(_write_config(data), "test-agent")


def test_load_config_with_feed_source():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "weekly": {
                "sources": [{"kind": "feed", "id": 10}],
                "target_feed_id": 20,
                "prompt": "Newsletter",
            },
        },
    }
    path = _write_config(data)
    cfg = load_config(path, "weekly")
    assert cfg.sources == [{"kind": "feed", "id": 10}]
    assert cfg.target_feed_id == 20


def test_load_config_parses_history_lookback_and_unique_digest_feeds():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "daily": {
                "sources": [{"kind": "category", "id": 10}],
                "target_feed_id": 42,
                "history_lookback": "-7d",
                "prompt": "Daily",
            },
            "weekly": {
                "sources": [{"kind": "feed", "id": 42}],
                "target_feed_id": 43,
                "prompt": "Weekly",
            },
            "monthly": {
                "sources": [{"kind": "feed", "id": 42}],
                "target_feed_id": 42,
                "prompt": "Monthly",
            },
        },
    }

    path = _write_config(data)
    cfg = load_config(path, "daily")

    assert cfg.agent.history_lookback == 7 * 86400
    assert cfg.digest_feed_ids == {42, 43}


@pytest.mark.parametrize(
    ("value", "expected_seconds"),
    [
        ("-2h", 2 * 3600),
        ("-3d", 3 * 86400),
        ("-2w", 2 * 7 * 86400),
        ("-2m", 2 * 30 * 86400),
    ],
)
def test_load_config_parses_all_history_lookback_units(value, expected_seconds):
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "history_lookback": value,
            },
        },
    }

    path = _write_config(data)

    cfg = load_config(path, "test-agent")

    assert cfg.agent.history_lookback == expected_seconds


@pytest.mark.parametrize("value", ["7d", "-0d", "-7x", "-7", "invalid", 7])
def test_load_config_rejects_invalid_history_lookback(value):
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "history_lookback": value,
            },
        },
    }

    path = _write_config(data)

    with pytest.raises(ValueError, match="history_lookback"):
        load_config(path, "test-agent")


def test_load_config_defaults_history_lookback_to_none():
    path = _write_config(MINIMAL_CONFIG)

    cfg = load_config(path, "test-agent")

    assert cfg.agent.history_lookback is None
    assert cfg.digest_feed_ids == {42}


def test_load_config_with_ignore_rules():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "ignore": [
                    {"type": "subject", "value": "Sponsored"},
                    {"type": "feed_id", "value": "321"},
                    {"type": "category_id", "value": "123"},
                ],
            },
        },
    }
    path = _write_config(data)
    cfg = load_config(path, "test-agent")
    assert len(cfg.ignore) == 3
    assert cfg.ignore[0] == {"type": "subject", "value": "Sponsored"}


def test_load_config_unknown_agent_raises():
    path = _write_config(MINIMAL_CONFIG)
    with pytest.raises(ValueError):
        load_config(path, "nonexistent")


def test_load_config_without_sources_raises():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "bad": {
                "target_feed_id": 20,
                "prompt": "Newsletter",
            },
        },
    }
    path = _write_config(data)
    with pytest.raises(ValueError, match="requires 'sources'"):
        load_config(path, "bad")


@pytest.mark.parametrize(
    ("sources", "message"),
    [
        ("category", "list"),
        (None, "list"),
        ([], "non-empty"),
        ([{}], "kind"),
        ([{"kind": "category"}], "id"),
        ([{"kind": "category", "id": "10"}], "integer"),
        ([{"kind": "category", "id": True}], "integer"),
        ([{"kind": "folder", "id": 10}], "kind"),
        ([{"kind": "all", "id": 10}], "must not include"),
    ],
)
def test_load_config_rejects_malformed_sources(sources, message):
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "bad": {
                "sources": sources,
                "target_feed_id": 20,
                "prompt": "Newsletter",
            },
        },
    }

    with pytest.raises(ValueError, match=message):
        load_config(_write_config(data), "bad")


def test_load_config_accepts_all_source_without_id():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "all": {
                "sources": [{"kind": "all"}],
                "target_feed_id": 20,
                "prompt": "Newsletter",
            },
        },
    }
    assert load_config(_write_config(data), "all").sources == [{"kind": "all"}]


def test_load_config_rejects_legacy_source_fields():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "bad": {
                "source": {"kind": "category", "id": 10},
                "source_feed_id": 11,
                "target_feed_id": 20,
                "prompt": "Newsletter",
            },
        },
    }

    with pytest.raises(ValueError, match="requires 'sources'"):
        load_config(_write_config(data), "bad")


def test_load_config_accepts_generated_digests_without_value():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "daily": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "ignore": [{"type": "generated_digests"}],
            },
        },
    }

    cfg = load_config(_write_config(data), "daily")
    assert cfg.ignore == [{"type": "generated_digests"}]


def test_load_config_rejects_generated_digests_value():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "daily": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "ignore": [{"type": "generated_digests", "value": "42"}],
            },
        },
    }

    with pytest.raises(ValueError, match="without a value"):
        load_config(_write_config(data), "daily")


def test_preset_config_defaults():
    p = PresetConfig()
    assert p.title is None
    assert p.from_value is None
    assert p.to_value is None


def test_load_config_with_presets():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "presets": {
                    "morning": {
                        "title": "Morning digest for {{date}}",
                        "from": "-12h",
                        "to": None,
                    }
                },
            },
        },
    }
    path = _write_config(data)
    cfg = load_config(path, "test-agent")
    assert "morning" in cfg.agent.presets
    assert cfg.agent.presets["morning"].title == "Morning digest for {{date}}"
    assert cfg.agent.presets["morning"].from_value == "-12h"
    assert cfg.agent.presets["morning"].to_value is None


def test_load_config_with_preset_name():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "presets": {
                    "morning": {
                        "title": "Morning digest",
                        "from": "-12h",
                    }
                },
            },
        },
    }
    path = _write_config(data)
    cfg = load_config(path, "test-agent", preset_name="morning")
    assert cfg.agent.presets["morning"].title == "Morning digest"


def test_load_config_unknown_preset_raises():
    data = {
        **MINIMAL_CONFIG,
        "agents": {
            "test-agent": {
                **MINIMAL_CONFIG["agents"]["test-agent"],
                "presets": {
                    "morning": {"from": "-12h"},
                },
            },
        },
    }
    path = _write_config(data)
    with pytest.raises(ValueError, match="preset"):
        load_config(path, "test-agent", preset_name="nonexistent")

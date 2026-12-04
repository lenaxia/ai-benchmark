import os

from aibench.config import RunConfig

CONFIG_YAML = """
run_name: test-run
provider:
  type: openai
  base_url: http://localhost:9999/v1
  model: test-model
  api_key: ${TEST_KEY_XYZ}
perf:
  repeats: 2
  decode:
    context_levels: [100, 200]
agentic:
  scenarios: [plain-bugfix-median]
"""


def test_config_env_expansion(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_KEY_XYZ", "sekret")
    p = tmp_path / "cfg.yaml"
    p.write_text(CONFIG_YAML)
    cfg = RunConfig.from_yaml(str(p))
    assert cfg.provider.api_key == "sekret"
    assert cfg.perf.repeats == 2
    assert cfg.perf.decode.context_levels == [100, 200]
    assert cfg.agentic.scenarios == ["plain-bugfix-median"]
    # secrets redacted in public dict (INV-17)
    assert cfg.to_public_dict()["provider"]["api_key"] == "***redacted***"


def test_config_defaults(tmp_path):
    p = tmp_path / "empty.yaml"
    p.write_text("run_name: x\n")
    cfg = RunConfig.from_yaml(str(p))
    assert cfg.provider.type == "openai"
    assert cfg.perf.cache.enabled is True
    assert cfg.agentic.subtask.max_turns == 12


def test_missing_env_becomes_empty(tmp_path):
    os.environ.pop("TEST_KEY_XYZ", None)
    p = tmp_path / "cfg.yaml"
    p.write_text("provider: {api_key: '${TEST_KEY_XYZ}'}\n")
    cfg = RunConfig.from_yaml(str(p))
    assert cfg.provider.api_key == ""

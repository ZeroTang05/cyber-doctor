import env


def write_env_file(tmp_path, values):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(f"{key}={value}" for key, value in values.items()),
        encoding="utf-8",
    )
    return env_file


def test_special_model_config_falls_back_to_main_config(tmp_path, monkeypatch):
    env_file = write_env_file(
        tmp_path,
        {
            "LLM_BASE_URL": "https://main.example/v1",
            "LLM_MODEL_NAME": "main-model",
            "LLM_API_KEY": "main-key",
            "IMG_GEN_MODEL_NAME": "image-model",
        },
    )
    monkeypatch.setattr(env, "_ENV_FILE", env_file)

    from client.openai_client import resolve_model_config

    config = resolve_model_config("img_gen")

    assert config.base_url == "https://main.example/v1"
    assert config.model_name == "image-model"
    assert config.api_key == "main-key"


def test_special_model_config_prefers_each_dedicated_field(tmp_path, monkeypatch):
    env_file = write_env_file(
        tmp_path,
        {
            "LLM_BASE_URL": "https://main.example/v1",
            "LLM_MODEL_NAME": "main-model",
            "LLM_API_KEY": "main-key",
            "IMG_GEN_BASE_URL": "https://image.example/v1",
            "IMG_GEN_MODEL_NAME": "image-model",
            "IMG_GEN_API_KEY": "image-key",
        },
    )
    monkeypatch.setattr(env, "_ENV_FILE", env_file)

    from client.openai_client import resolve_model_config

    config = resolve_model_config("img_gen")

    assert config.base_url == "https://image.example/v1"
    assert config.model_name == "image-model"
    assert config.api_key == "image-key"


def test_system_environment_values_are_ignored(tmp_path, monkeypatch):
    env_file = write_env_file(
        tmp_path,
        {
            "LLM_BASE_URL": "https://file.example/v1",
            "LLM_MODEL_NAME": "file-model",
            "LLM_API_KEY": "file-key",
        },
    )
    monkeypatch.setattr(env, "_ENV_FILE", env_file)
    monkeypatch.setenv("LLM_BASE_URL", "https://system.example/v1")
    monkeypatch.setenv("LLM_MODEL_NAME", "system-model")
    monkeypatch.setenv("LLM_API_KEY", "system-key")

    from client.openai_client import resolve_model_config

    config = resolve_model_config()

    assert config.base_url == "https://file.example/v1"
    assert config.model_name == "file-model"
    assert config.api_key == "file-key"

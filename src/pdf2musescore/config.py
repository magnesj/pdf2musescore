"""Load the YAML configuration."""

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config" / "default.yaml"


@dataclass
class Config:
    audiveris: Path
    musescore: Path
    tessdata: Path
    language: str
    required_languages: list[str]
    switches: dict[str, bool]
    audiveris_timeout: int
    musescore_timeout: int
    engine: str
    homr_python: Path
    homr_gpu: str
    homr_timeout: int
    cleanup: bool = False
    keep_breaks: bool = False


def load_config(path: Path | None = None) -> Config:
    data = yaml.safe_load((path or DEFAULT_CONFIG).read_text(encoding="utf-8"))
    # An absolute path replaces the project folder in the join.
    root = DEFAULT_CONFIG.parents[1]
    tools = {k: root / os.path.expandvars(v) for k, v in data["tools"].items()}
    return Config(
        audiveris=tools["audiveris"],
        musescore=tools["musescore"],
        tessdata=tools["tessdata"],
        language=data["ocr"]["language"],
        required_languages=data["ocr"]["required"],
        switches=data["audiveris"]["switches"],
        audiveris_timeout=data["audiveris"]["timeout_seconds"],
        musescore_timeout=data["musescore"]["timeout_seconds"],
        engine=data["engine"],
        homr_python=tools["homr_python"],
        # YAML reads a bare "no" as false.
        homr_gpu=data["homr"]["gpu"] or "no",
        homr_timeout=data["homr"]["timeout_seconds"],
        cleanup=data.get("cleanup", False),
        keep_breaks=data.get("keep_breaks", False),
    )

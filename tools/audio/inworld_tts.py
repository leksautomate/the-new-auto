"""Inworld text-to-speech provider tool.

Wraps Inworld's synchronous TTS endpoint (POST /tts/v1/voice). The endpoint
returns JSON with base64-encoded audio in `audioContent`, which this tool
decodes and writes to disk. Optionally returns word/character timestamp
alignment (with phoneme + viseme detail on TTS 1.5/2 models) for subtitles
and lip-sync.

API reference: https://docs.inworld.ai (TextToSpeech_SyncSynthesizeSpeech)
"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any

from tools.base_tool import (
    BaseTool,
    Determinism,
    ExecutionMode,
    ResourceProfile,
    RetryPolicy,
    ToolResult,
    ToolRuntime,
    ToolStability,
    ToolStatus,
    ToolTier,
)


class InworldTTS(BaseTool):
    name = "inworld_tts"
    version = "0.1.0"
    tier = ToolTier.VOICE
    capability = "tts"
    provider = "inworld"
    stability = ToolStability.EXPERIMENTAL
    execution_mode = ExecutionMode.SYNC
    determinism = Determinism.STOCHASTIC
    runtime = ToolRuntime.API

    dependencies = []
    install_instructions = (
        "Set the INWORLD_API_KEY environment variable to your Base64 Basic-auth\n"
        "credential (the value sent verbatim as 'Authorization: Basic <key>'):\n"
        "  export INWORLD_API_KEY=your_base64_key_here\n"
        "Create a key with the Inworld CLI: `inworld workspace add-key`\n"
        "or from the portal at https://platform.inworld.ai"
    )
    fallback = "elevenlabs_tts"
    fallback_tools = ["elevenlabs_tts", "openai_tts", "piper_tts"]
    agent_skills = ["text-to-speech"]

    capabilities = [
        "text_to_speech",
        "voice_selection",
        "multilingual",
        "natural_language_steering",
        "timestamp_alignment",
        "phoneme_viseme_lipsync",
    ]
    supports = {
        "voice_cloning": True,
        "multilingual": True,
        "offline": False,
        "native_audio": True,
        "timestamps": True,
        "visemes": True,
    }
    best_for = [
        "expressive real-time narration with natural-language steering",
        "multilingual voiceovers (200+ languages on inworld-tts-2)",
        "lip-sync and karaoke captions via word/phoneme/viseme timestamps",
    ]
    not_good_for = [
        "fully offline production",
        "privacy-constrained local-only workflows",
        "single requests longer than 2,000 characters (split first)",
    ]

    input_schema = {
        "type": "object",
        "required": ["text"],
        "properties": {
            "text": {
                "type": "string",
                "description": "Text to synthesize. Max 2,000 characters per request.",
            },
            "voice_id": {
                "type": "string",
                "description": "Inworld voice ID (e.g. 'Dennis'). Defaults to INWORLD_VOICE_ID or 'Ashley'.",
            },
            "model_id": {
                "type": "string",
                "default": "inworld-tts-2",
                "enum": ["inworld-tts-2", "inworld-tts-1.5-max", "inworld-tts-1.5-mini"],
                "description": "TTS model. inworld-tts-2 is the flagship (best quality + steering).",
            },
            "language": {
                "type": "string",
                "description": "Optional BCP-47 tag (e.g. en-US, fr-FR, ja-JP). Auto-detected from text when omitted.",
            },
            "audio_encoding": {
                "type": "string",
                "default": "MP3",
                "enum": ["MP3", "LINEAR16", "WAV", "OGG_OPUS", "FLAC", "PCM", "ALAW", "MULAW"],
                "description": "Output audio format. LINEAR16/WAV include a WAV header.",
            },
            "sample_rate": {
                "type": "integer",
                "default": 24000,
                "enum": [8000, 16000, 22050, 24000, 32000, 44100, 48000],
            },
            "bit_rate": {
                "type": "integer",
                "description": "Bits per second for compressed formats (MP3, OGG_OPUS). Default 128000.",
            },
            "speaking_rate": {
                "type": "number",
                "default": 1.0,
                "minimum": 0.5,
                "maximum": 1.5,
                "description": "Speaking speed. 1.0 = native. Values above 0.8 recommended for quality.",
            },
            "delivery_mode": {
                "type": "string",
                "enum": ["STABLE", "BALANCED", "CREATIVE"],
                "description": "Output variation. Only honored by inworld-tts-2 (ignored on others).",
            },
            "apply_text_normalization": {
                "type": "string",
                "default": "ON",
                "enum": ["ON", "OFF"],
                "description": "Expand numbers/dates/abbreviations before synthesis. ON improves narration.",
            },
            "timestamp_type": {
                "type": "string",
                "enum": ["WORD", "CHARACTER"],
                "description": "Return word- or character-level timing. WORD also yields phoneme/viseme detail.",
            },
            "output_path": {"type": "string"},
            "metadata_path": {
                "type": "string",
                "description": "Where to save timestamp/usage JSON. Defaults next to output_path when timestamps requested.",
            },
        },
    }

    output_schema = {
        "type": "object",
        "properties": {
            "output": {"type": "string"},
            "metadata_path": {"type": ["string", "null"]},
            "processed_characters": {"type": ["integer", "null"]},
            "timestamps": {"type": ["object", "null"]},
        },
    }
    artifact_schema = {"type": "array", "items": {"type": "string"}}

    resource_profile = ResourceProfile(
        cpu_cores=1, ram_mb=256, vram_mb=0, disk_mb=50, network_required=True
    )
    retry_policy = RetryPolicy(
        max_retries=2,
        backoff_seconds=2.0,
        retryable_errors=["rate_limit", "timeout", "429"],
    )
    idempotency_key_fields = ["text", "voice_id", "model_id", "language", "speaking_rate"]
    side_effects = ["writes audio file to output_path", "calls Inworld TTS API"]
    user_visible_verification = ["Listen to generated audio for natural speech quality"]

    ENDPOINT = "https://api.inworld.ai/tts/v1/voice"
    MAX_CHARS = 2000
    DEFAULT_MODEL = "inworld-tts-2"
    DEFAULT_VOICE = "Ashley"
    DEFAULT_VOICE_ENV = "INWORLD_VOICE_ID"

    _EXTENSIONS = {
        "MP3": "mp3",
        "LINEAR16": "wav",
        "WAV": "wav",
        "OGG_OPUS": "ogg",
        "FLAC": "flac",
        "PCM": "pcm",
        "ALAW": "alaw",
        "MULAW": "mulaw",
    }

    def get_status(self) -> ToolStatus:
        if os.environ.get("INWORLD_API_KEY"):
            return ToolStatus.AVAILABLE
        return ToolStatus.UNAVAILABLE

    def estimate_cost(self, inputs: dict[str, Any]) -> float:
        # Inworld bills per processed character. This is a conservative estimate;
        # the real charge is derived from usage.processedCharactersCount when the
        # API returns it (see _cost_from_usage).
        return round(len(inputs.get("text", "")) * 0.00002, 4)

    def execute(self, inputs: dict[str, Any]) -> ToolResult:
        api_key = os.environ.get("INWORLD_API_KEY")
        if not api_key:
            return ToolResult(success=False, error="No Inworld API key. " + self.install_instructions)

        text = inputs.get("text", "")
        if not text:
            return ToolResult(success=False, error="No text provided to synthesize.")
        if len(text) > self.MAX_CHARS:
            return ToolResult(
                success=False,
                error=(
                    f"Text is {len(text)} characters; Inworld accepts at most {self.MAX_CHARS} "
                    "per request. Split the narration into smaller segments first."
                ),
            )

        start = time.time()
        try:
            result = self._generate(inputs, api_key)
        except Exception as exc:
            return ToolResult(success=False, error=f"TTS generation failed: {self._safe_error(exc, api_key)}")

        result.duration_seconds = round(time.time() - start, 2)
        if not result.cost_usd:
            result.cost_usd = self.estimate_cost(inputs)
        return result

    def _generate(self, inputs: dict[str, Any], api_key: str) -> ToolResult:
        import requests

        text = inputs["text"]
        voice_id = inputs.get("voice_id") or os.environ.get(self.DEFAULT_VOICE_ENV) or self.DEFAULT_VOICE
        model_id = inputs.get("model_id", self.DEFAULT_MODEL)
        encoding = inputs.get("audio_encoding", "MP3")

        response = requests.post(
            self.ENDPOINT,
            headers={
                "Authorization": f"Basic {api_key}",
                "Content-Type": "application/json",
            },
            json=self._build_body(inputs, voice_id=voice_id, model_id=model_id, encoding=encoding),
            timeout=120,
        )
        if response.status_code >= 400:
            raise RuntimeError(self._describe_http_error(response))

        payload = response.json()
        audio_b64 = payload.get("audioContent")
        if not audio_b64:
            raise RuntimeError("Inworld response did not include audioContent.")

        ext = self._EXTENSIONS.get(encoding, "mp3")
        output_path = Path(inputs.get("output_path", f"inworld_tts.{ext}"))
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_bytes(base64.b64decode(audio_b64))

        usage = payload.get("usage") or {}
        timestamps = payload.get("timestampInfo")
        metadata_path: str | None = None
        if timestamps:
            meta = Path(
                inputs.get("metadata_path")
                or output_path.with_suffix(output_path.suffix + ".json")
            )
            meta.parent.mkdir(parents=True, exist_ok=True)
            meta.write_text(
                json.dumps({"usage": usage, "timestampInfo": timestamps}, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            metadata_path = str(meta)

        return ToolResult(
            success=True,
            data={
                "provider": self.provider,
                "model": usage.get("modelId", model_id),
                "voice_id": voice_id,
                "language": inputs.get("language"),
                "text_length": len(text),
                "processed_characters": usage.get("processedCharactersCount"),
                "audio_encoding": encoding,
                "sample_rate": inputs.get("sample_rate", 24000),
                "output": str(output_path),
                "metadata_path": metadata_path,
                "timestamps": timestamps,
            },
            artifacts=[p for p in (str(output_path), metadata_path) if p],
            cost_usd=self._cost_from_usage(usage),
            model=usage.get("modelId", model_id),
        )

    def _build_body(
        self, inputs: dict[str, Any], *, voice_id: str, model_id: str, encoding: str
    ) -> dict[str, Any]:
        audio_config: dict[str, Any] = {
            "audioEncoding": encoding,
            "sampleRateHertz": inputs.get("sample_rate", 24000),
            "speakingRate": inputs.get("speaking_rate", 1.0),
        }
        if inputs.get("bit_rate") and encoding in ("MP3", "OGG_OPUS"):
            audio_config["bitRate"] = inputs["bit_rate"]

        body: dict[str, Any] = {
            "text": inputs["text"],
            "voiceId": voice_id,
            "modelId": model_id,
            "audioConfig": audio_config,
            "applyTextNormalization": inputs.get("apply_text_normalization", "ON"),
        }
        if inputs.get("language"):
            body["language"] = inputs["language"]
        if inputs.get("delivery_mode"):
            body["deliveryMode"] = inputs["delivery_mode"]
        if inputs.get("timestamp_type"):
            body["timestampType"] = inputs["timestamp_type"]
        return body

    def _cost_from_usage(self, usage: dict[str, Any]) -> float:
        count = usage.get("processedCharactersCount")
        if not isinstance(count, (int, float)):
            return 0.0
        return round(float(count) * 0.00002, 4)

    @staticmethod
    def _describe_http_error(response: Any) -> str:
        status = response.status_code
        message = ""
        try:
            body = response.json()
            message = body.get("message") or json.dumps(body)
        except ValueError:
            message = (response.text or "").strip()
        if status == 401 or status == 403:
            return f"HTTP {status}: {message} (check INWORLD_API_KEY is the Base64 Basic-auth value)"
        if status == 429:
            return f"HTTP 429 rate_limit: {message} (retry with exponential backoff)"
        return f"HTTP {status}: {message}"

    @staticmethod
    def _safe_error(exc: Exception, api_key: str) -> str:
        text = str(exc)
        return text.replace(api_key, "[redacted]") if api_key else text

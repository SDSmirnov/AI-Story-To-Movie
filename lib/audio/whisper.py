"""faster-whisper model from AI_WHISPER_MODEL / AI_WHISPER_DEVICE / AI_WHISPER_COMPUTE."""
import os


def load_whisper(default: str = 'medium'):
    try:
        from faster_whisper import WhisperModel  # here, not at the top: it brings in torch, ~500 MB for every command
    except ImportError as e:
        raise RuntimeError("faster-whisper not installed; run: pip install faster-whisper") from e
    return WhisperModel(os.getenv('AI_WHISPER_MODEL', default),
                        device=os.getenv('AI_WHISPER_DEVICE', 'cpu'),
                        compute_type=os.getenv('AI_WHISPER_COMPUTE', 'int8'))

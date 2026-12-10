"""ffmpeg/ffprobe 를 쓰는 입출력. 화면(영상 스트림)은 다시 인코딩하지 않고 그대로 복사한다."""
import re
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import config
from .errors import MediaError, NoAudio, OutputError, UnsupportedFile

_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0  # Windows 에서 검은 명령 창이 뜨지 않게


def _tool(name: str) -> str:
    exe = name + (".exe" if sys.platform == "win32" else "")
    local = config.tools_dir() / exe
    if local.exists():
        return str(local)
    found = shutil.which(name)
    if not found:
        raise MediaError(f"{name} 을(를) 찾지 못했어요. 프로그램을 다시 설치해 주세요.")
    return found


def run(args, **kw) -> subprocess.CompletedProcess:
    kw.setdefault("capture_output", True)
    return subprocess.run(args, creationflags=_NO_WINDOW, **kw)


@dataclass
class Probe:
    path: Path
    duration: float
    sample_rate: int
    channels: int
    audio_start: float
    audio_bitrate: int
    has_video: bool
    container_ext: str
    audio_codec: str = ""

    @property
    def is_audio(self) -> bool:
        """MP3·WAV 같은 소리 파일"""
        return not self.has_video


def probe(path: Path) -> Probe:
    path = Path(path)
    if path.suffix.lower() not in config.SUPPORTED_EXTENSIONS:
        raise UnsupportedFile("지원하지 않는 파일 형식이에요. 영상(MP4, MOV, M4V, MKV, WebM)이나 소리(MP3, WAV) 파일을 넣어 주세요.")
    if not path.exists():
        raise MediaError("파일을 찾을 수 없어요. 옮기거나 지웠는지 확인해 주세요.")
    r = run([_tool("ffprobe"), "-v", "error", "-show_entries",
             "format=duration:stream=index,codec_type,codec_name,sample_rate,channels,start_time,bit_rate,duration"
             ":stream_disposition=attached_pic",
             "-of", "json", str(path)])
    if r.returncode != 0:
        raise MediaError("파일을 읽지 못했어요. 파일이 손상되었을 수 있어요.", r.stderr.decode("utf-8", "replace")[-2000:])
    info = json.loads(r.stdout or b"{}")
    streams = info.get("streams", [])
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    # MP3 안의 앨범 표지 그림은 화면(영상)으로 치지 않는다
    video = [s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")]
    is_audio_file = path.suffix.lower() in config.AUDIO_EXTENSIONS
    if not video and not is_audio_file:
        raise UnsupportedFile("화면이 없는 파일이에요. 영상 파일을 넣어 주세요.")
    if not audio:
        raise NoAudio("소리가 없는 파일이에요. 지울 배경음이 없습니다." if is_audio_file else "소리가 없는 영상이에요. 지울 배경음이 없습니다.")
    a = audio[0]
    dur = float(info.get("format", {}).get("duration") or a.get("duration") or 0)
    if dur <= 0:
        raise MediaError("길이를 확인하지 못했어요. 파일이 손상되었을 수 있어요.")
    return Probe(path=path, duration=dur, sample_rate=int(a.get("sample_rate") or 48000),
                 channels=int(a.get("channels") or 2), audio_start=float(a.get("start_time") or 0.0),
                 audio_bitrate=int(a.get("bit_rate") or 0), has_video=not is_audio_file, container_ext=path.suffix.lower(),
                 audio_codec=a.get("codec_name") or "")


def decode_audio(path: Path, out_raw: Path, sample_rate: int, channels: int) -> int:
    """첫 번째 오디오 트랙을 float32 raw 파일로 풀어 놓는다. 반환값은 샘플 수(채널당)."""
    r = run([_tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", str(path), "-map", "0:a:0", "-vn",
             "-ac", str(channels), "-ar", str(sample_rate), "-f", "f32le", str(out_raw)])
    if r.returncode != 0:
        raise MediaError("소리를 꺼내지 못했어요. 파일이 손상되었을 수 있어요.", r.stderr.decode("utf-8", "replace")[-2000:])
    return os.path.getsize(out_raw) // (4 * channels)


def resample_raw(in_raw: Path, in_sr: int, out_raw: Path, out_sr: int, channels: int = 1):
    r = run([_tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "f32le", "-ar", str(in_sr), "-ac", str(channels),
             "-i", str(in_raw), "-af", "aresample=resampler=soxr:precision=28" if _has_soxr() else "anull",
             "-ar", str(out_sr), "-f", "f32le", str(out_raw)])
    if r.returncode != 0:
        raise MediaError("소리 변환 중 문제가 생겼어요.", r.stderr.decode("utf-8", "replace")[-2000:])


_SOXR = None


def _has_soxr() -> bool:
    global _SOXR
    if _SOXR is None:
        r = run([_tool("ffmpeg"), "-hide_banner", "-buildconf"])
        _SOXR = b"libsoxr" in (r.stdout or b"")
    return _SOXR


def _audio_codec_args(ext: str, channels: int, src_bitrate: int):
    if ext == ".webm":
        return ["-c:a", "libopus", "-b:a", f"{max(128, 64 * channels)}k"]
    kbps = max(192 if channels <= 2 else 96 * channels, min(320, src_bitrate // 1000 if src_bitrate else 0))
    return ["-c:a", "aac", "-b:a", f"{kbps}k"]


def output_path_for(src: Path, strong: bool = False, ext: str = None, loud: bool = False,
                    voice: bool = False, clean: bool = False) -> Path:
    """원본이름_NoBgmCat[_strong][_voice][_clean][_loud].확장자"""
    src = Path(src)
    suffix = (config.OUTPUT_SUFFIX + (config.STRONG_SUFFIX if strong else "") + (config.VOICE_SUFFIX if voice else "")
              + (config.CLEAN_SUFFIX if clean else "") + (config.LOUD_SUFFIX if loud else ""))
    return src.with_name(src.stem + suffix + (ext or src.suffix))


def _atomic_ffmpeg(args_before_out, out_path: Path, fail_msg: str):
    out_path = Path(out_path)
    tmp = out_path.with_name(out_path.stem + ".partial" + out_path.suffix)
    try:
        r = run(args_before_out + [str(tmp)])
        if r.returncode != 0:
            raise OutputError(fail_msg, r.stderr.decode("utf-8", "replace")[-2000:])
        os.replace(tmp, out_path)
    except PermissionError as e:
        raise OutputError("파일을 저장하지 못했어요. 같은 이름의 파일이 다른 프로그램에서 열려 있는지 확인해 주세요.", str(e))
    except OSError as e:
        raise OutputError("파일을 저장하지 못했어요. 폴더에 쓰기 권한이 있는지, 저장 공간이 충분한지 확인해 주세요.", str(e))
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def loudness(raw: Path, sample_rate: int, channels: int) -> float:
    """float32 raw 소리의 통합 음량(LUFS, ITU-R BS.1770). 너무 짧거나 무음이면 -70."""
    r = run([_tool("ffmpeg"), "-hide_banner", "-nostats", "-nostdin", "-f", "f32le", "-ar", str(sample_rate),
             "-ac", str(channels), "-i", str(raw), "-af", "ebur128=framelog=quiet", "-f", "null", "-"])
    text = (r.stderr or b"").decode("utf-8", "replace")
    m = re.findall(r"\bI:\s+(-?[\d.]+|-inf)\s+LUFS", text)
    try:
        return max(-70.0, float(m[-1])) if m and m[-1] != "-inf" else -70.0
    except ValueError:
        return -70.0


def loud_filter(gain_db: float) -> str:
    """음량을 키우고, 순간적으로 큰 부분만 눌러 최고점을 제한한다 (지연 보정 켬)."""
    return (f"volume={gain_db:.2f}dB,alimiter=limit={config.LOUD_LIMIT}:attack=5:release=50"
            ":level=0:latency=1")


_WAV_CODECS = ("pcm_s16le", "pcm_s24le", "pcm_s32le", "pcm_f32le")


def encode_audio(src: Probe, clean_raw: Path, out_path: Path, fmt: str, af: str = None):
    """소리 파일 저장. mp3: 320kbps, wav: 24비트 (WAV 원본을 처리할 때는 원본과 같은 비트 수).
    샘플레이트·채널은 원본과 같게."""
    wav = src.audio_codec if (src.is_audio and src.audio_codec in _WAV_CODECS) else "pcm_s24le"
    codec = {"mp3": ["-c:a", "libmp3lame", "-b:a", "320k"], "wav": ["-c:a", wav]}[fmt]
    args = [_tool("ffmpeg"), "-v", "error", "-nostdin", "-y",
            "-f", "f32le", "-ar", str(src.sample_rate), "-ac", str(src.channels), "-i", str(clean_raw),
            *(["-af", af] if af else []), *codec]
    _atomic_ffmpeg(args, out_path, "소리 파일을 만들지 못했어요.")


def mux(src: Probe, clean_raw: Path, out_path: Path, af: str = None):
    """원본 화면(그대로 복사) + 새 소리로 결과 파일을 만든다. 임시 파일에 쓴 뒤 이름을 바꾼다."""
    args = [_tool("ffmpeg"), "-v", "error", "-nostdin", "-y", "-i", str(src.path),
            "-itsoffset", f"{src.audio_start:.6f}",
            "-f", "f32le", "-ar", str(src.sample_rate), "-ac", str(src.channels), "-i", str(clean_raw),
            "-map", "0:v", "-map", "1:a", "-map", "0:s?", "-map_metadata", "0", "-map_chapters", "0",
            *(["-af", af] if af else []),
            "-c:v", "copy", "-c:s", "copy", *_audio_codec_args(src.container_ext, src.channels, src.audio_bitrate)]
    if src.container_ext in (".mp4", ".mov", ".m4v"):
        args += ["-movflags", "+faststart"]
    _atomic_ffmpeg(args, out_path, "결과 영상을 만들지 못했어요.")

#!/usr/bin/env python3
"""Mute-only and attach tests for cleaned subtitle tracks."""

import json
import shutil
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from audio_profanity_detector_fast import AudioProfanityDetectorFast
from clean import _cleaned_subtitle_language
from hybrid_profanity_detector import HybridProfanityDetector
from video_cutter import VideoCutter, copy_video_audio_streams


FFMPEG = shutil.which('ffmpeg')
FFPROBE = shutil.which('ffprobe')


def _run(cmd):
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise AssertionError(
            f"Command failed ({result.returncode}): {' '.join(cmd)}\n"
            f"{result.stderr or result.stdout}"
        )
    return result


def _write_srt(path: Path, cues):
    lines = []
    for index, (start, end, text) in enumerate(cues, 1):
        lines.extend([str(index), f"{start} --> {end}", text, ""])
    path.write_text("\n".join(lines), encoding='utf-8')


def _pgs_segment(pts, dts, typ, payload):
    return b'PG' + struct.pack('>IIBH', pts, dts, typ, len(payload)) + payload


def _write_tiny_pgs(path: Path):
    start = 9000
    end = 90000
    pcs = struct.pack('>HHBHBBBB', 320, 240, 0x10, 0, 0x80, 0, 0, 1)
    pcs += struct.pack('>BBBBHH', 0, 0, 0x00, 0x00, 20, 180)
    wds = struct.pack('>BHHHH', 1, 0, 20, 180, 40)
    pds = struct.pack('>BB', 0, 0) + bytes([0, 16, 128, 128, 0]) + bytes([1, 235, 128, 128, 255])
    row = bytes([1] * 8) + bytes([0, 0])
    obj = row * 8 + bytes([0, 0])
    ods = (
        struct.pack('>HBB', 0, 0, 0xC0)
        + struct.pack('>I', len(obj) + 4)[1:]
        + struct.pack('>HH', 8, 8)
        + obj
    )
    endpcs = struct.pack('>HHBHBBBB', 320, 240, 0x10, 1, 0x00, 0, 0, 0)
    path.write_bytes(b''.join([
        _pgs_segment(start, start, 0x16, pcs),
        _pgs_segment(start, start, 0x17, wds),
        _pgs_segment(start, start, 0x14, pds),
        _pgs_segment(start, start, 0x15, ods),
        _pgs_segment(start, start, 0x80, b''),
        _pgs_segment(end, end, 0x16, endpcs),
        _pgs_segment(end, end, 0x80, b''),
    ]))


def _build_video(
    path: Path,
    srt_path: Path = None,
    language: str = 'eng',
    with_audio: bool = True,
    image_sub: Path = None,
    image_codec: str = None,
):
    suffix = path.suffix.lower()
    cmd = [
        'ffmpeg', '-y',
        '-f', 'lavfi', '-i', 'color=c=black:s=320x240:d=3:r=24',
    ]
    if with_audio:
        cmd.extend(['-f', 'lavfi', '-i', 'sine=f=440:d=3'])
    if srt_path is not None:
        cmd.extend(['-i', str(srt_path)])
    if image_sub is not None:
        cmd.extend(['-i', str(image_sub)])
    cmd.extend(['-c:v', 'libx264', '-preset', 'ultrafast'])
    if with_audio:
        cmd.extend(['-c:a', 'aac'])
    else:
        cmd.append('-an')
    if srt_path is not None:
        cmd.extend(['-c:s', 'mov_text' if suffix == '.mp4' else 'srt'])
        cmd.extend([
            '-disposition:s:0', 'default',
            '-metadata:s:s:0', f'language={language}',
        ])
    if image_sub is not None:
        cmd.extend(['-c:s', image_codec or 'copy'])
        cmd.extend([
            '-disposition:s:0', 'default',
            '-metadata:s:s:0', f'language={language}',
        ])
    cmd.extend(['-shortest', str(path)])
    _run(cmd)


def _probe_streams(path: Path):
    result = _run([
        'ffprobe', '-v', 'error',
        '-show_entries',
        'stream=index,codec_type,codec_name:stream_disposition=default:stream_tags=language',
        '-of', 'json',
        str(path),
    ])
    return json.loads(result.stdout).get('streams') or []


def _subtitle_streams(path: Path):
    return [s for s in _probe_streams(path) if s.get('codec_type') == 'subtitle']


def _subtitle_text(path: Path, index: int = 0) -> str:
    result = _run([
        'ffmpeg', '-v', 'error',
        '-i', str(path),
        '-map', f'0:s:{index}',
        '-f', 'srt',
        '-',
    ])
    return result.stdout


def _duration(path: Path) -> float:
    result = _run([
        'ffprobe', '-v', 'error',
        '-show_entries', 'format=duration',
        '-of', 'default=noprint_wrappers=1:nokey=1',
        str(path),
    ])
    return float(result.stdout.strip())


def _chunked_mute_segments():
    return [(0.01 * i, 0.01 * i + 0.005) for i in range(100)]


def _install_fake_gradio():
    if 'gradio' in sys.modules:
        return
    fake = types.ModuleType('gradio')

    class _Progress:
        def __call__(self, *args, **kwargs):
            return None

    fake.Progress = _Progress
    sys.modules['gradio'] = fake


@unittest.skipUnless(FFMPEG and FFPROBE, 'ffmpeg and ffprobe are required')
class MuteSubtitleTrackTests(unittest.TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.workdir = Path(self._tmpdir.name)
        self.source_srt = self.workdir / 'source.srt'
        _write_srt(
            self.source_srt,
            [
                ('00:00:00,000', '00:00:00,500', 'Hello there.'),
                ('00:00:01,000', '00:00:02,000', 'This is a fuck test.'),
            ],
        )
        self.clean_srt = self.workdir / 'clean.srt'
        _write_srt(
            self.clean_srt,
            [
                ('00:00:00,000', '00:00:00,500', 'Hello there.'),
                ('00:00:01,000', '00:00:02,000', 'This is a clean test.'),
            ],
        )

    def tearDown(self):
        self._tmpdir.cleanup()

    def _source(self, name: str, with_subs: bool = True, language: str = 'eng') -> Path:
        path = self.workdir / name
        _build_video(path, self.source_srt if with_subs else None, language=language)
        return path

    def _assert_no_subtitles(self, path: Path):
        self.assertEqual(_subtitle_streams(path), [])

    def _assert_cleaned_default_track(self, path: Path, language: str = 'und'):
        subs = _subtitle_streams(path)
        self.assertEqual(len(subs), 1, subs)
        self.assertEqual(int((subs[0].get('disposition') or {}).get('default') or 0), 1)
        got_language = (subs[0].get('tags') or {}).get('language')
        if language == 'und' and path.suffix.lower() == '.mkv':
            # Matroska treats und as the default and ffprobe often omits the tag.
            self.assertIn(got_language, (None, 'und'))
        else:
            self.assertEqual(got_language, language)
        text = _subtitle_text(path)
        self.assertNotIn('fuck', text.lower())
        self.assertIn('Hello there.', text)

    def _run_clean(self, source: Path, output: Path, mute_only: bool, subs: Path = None):
        cmd = [
            sys.executable, str(ROOT / 'clean.py'),
            str(source), str(output),
            '--subs', str(subs or self.source_srt),
            '--use-subs-detection',
        ]
        if mute_only:
            cmd.append('--mute-only')
        _run(cmd)

    def test_mute_single_pass_drops_source_subtitles_mkv_and_mp4(self):
        cutter = VideoCutter()
        for name in ('source.mkv', 'source.mp4'):
            with self.subTest(container=name):
                source = self._source(name)
                output = self.workdir / f'muted-{name}'
                self.assertTrue(
                    cutter.cut_segments(source, output, [(1.0, 2.0)], mute_only=True)
                )
                self._assert_no_subtitles(output)

    def test_mute_chunked_drops_source_subtitles_mkv_and_mp4(self):
        cutter = VideoCutter()
        for name in ('source.mkv', 'source.mp4'):
            with self.subTest(container=name):
                source = self._source(name)
                output = self.workdir / f'chunked-{name}'
                self.assertTrue(
                    cutter.cut_segments(
                        source, output, _chunked_mute_segments(), mute_only=True
                    )
                )
                self._assert_no_subtitles(output)

    def test_mute_source_without_subtitles_mkv_and_mp4(self):
        cutter = VideoCutter()
        for name in ('plain.mkv', 'plain.mp4'):
            with self.subTest(container=name):
                source = self._source(name, with_subs=False)
                output = self.workdir / f'muted-{name}'
                self.assertTrue(
                    cutter.cut_segments(source, output, [(1.0, 2.0)], mute_only=True)
                )
                self._assert_no_subtitles(output)
                types = {s.get('codec_type') for s in _probe_streams(output)}
                self.assertIn('video', types)
                self.assertIn('audio', types)

    def test_clean_mute_only_attaches_only_cleaned_default_track(self):
        for ext in ('.mkv', '.mp4'):
            with self.subTest(container=ext):
                source = self._source(f'movie{ext}')
                output = self.workdir / f'out{ext}'
                self._run_clean(source, output, mute_only=True)
                self._assert_cleaned_default_track(output)

    def test_clean_cut_mode_marks_cleaned_subtitle_default(self):
        for ext in ('.mkv', '.mp4'):
            with self.subTest(container=ext):
                source = self._source(f'cut{ext}')
                output = self.workdir / f'cut-out{ext}'
                self._run_clean(source, output, mute_only=False)
                self._assert_cleaned_default_track(output)

    def test_single_range_cut_at_start_and_end_drops_source_subtitles(self):
        cutter = VideoCutter()
        for ext in ('.mkv', '.mp4'):
            source = self._source(f'range{ext}')
            duration = _duration(source)
            cases = {
                'start': [(0.0, 1.0)],
                'end': [(max(0.0, duration - 1.0), duration)],
            }
            for label, segments in cases.items():
                with self.subTest(container=ext, edge=label):
                    output = self.workdir / f'cut-{label}{ext}'
                    self.assertTrue(
                        cutter.cut_segments(source, output, segments, mute_only=False)
                    )
                    self._assert_no_subtitles(output)
                    types = {s.get('codec_type') for s in _probe_streams(output)}
                    self.assertIn('video', types)
                    self.assertIn('audio', types)

    def test_single_range_cut_without_audio(self):
        source = self.workdir / 'silent.mkv'
        _build_video(source, self.source_srt, with_audio=False)
        output = self.workdir / 'silent-cut.mkv'
        self.assertTrue(
            VideoCutter().cut_segments(source, output, [(0.0, 1.0)], mute_only=False)
        )
        self._assert_no_subtitles(output)
        types = {s.get('codec_type') for s in _probe_streams(output)}
        self.assertIn('video', types)
        self.assertNotIn('audio', types)

    def test_clean_no_profanity_path_drops_embedded_source_subs(self):
        for ext in ('.mkv', '.mp4'):
            with self.subTest(container=ext):
                source = self._source(f'cleanpath{ext}')
                output = self.workdir / f'cleanpath-out{ext}'
                self._run_clean(source, output, mute_only=True, subs=self.clean_srt)
                self._assert_cleaned_default_track(output)

    def test_copy_fallback_drops_source_subtitles(self):
        source = self._source('copy.mkv')
        output = self.workdir / 'copy-out.mkv'
        self.assertTrue(copy_video_audio_streams(source, output))
        self._assert_no_subtitles(output)
        types = {s.get('codec_type') for s in _probe_streams(output)}
        self.assertEqual(types, {'video', 'audio'})

    def test_whisper_and_unknown_supplied_subtitle_languages(self):
        self.assertEqual(_cleaned_subtitle_language(None, True), 'eng')
        self.assertEqual(_cleaned_subtitle_language(self.source_srt, False), 'und')
        named = self.workdir / 'movie.de.srt'
        named.write_text(self.source_srt.read_text(encoding='utf-8'), encoding='utf-8')
        self.assertEqual(_cleaned_subtitle_language(named, False), 'de')

    def test_french_embedded_track_does_not_set_cleaned_language(self):
        source = self._source('french.mkv', language='fra')
        output = self.workdir / 'french-out.mkv'
        self._run_clean(source, output, mute_only=True)
        self._assert_cleaned_default_track(output, language='und')
        langs = [
            (stream.get('tags') or {}).get('language')
            for stream in _subtitle_streams(source)
        ]
        self.assertEqual(langs, ['fra'])

    def test_supplied_subtitle_filename_language_is_kept(self):
        named = self.workdir / 'source.fr.srt'
        named.write_text(self.source_srt.read_text(encoding='utf-8'), encoding='utf-8')
        source = self._source('named.mkv', language='fra')
        output = self.workdir / 'named-out.mkv'
        self._run_clean(source, output, mute_only=True, subs=named)
        self._assert_cleaned_default_track(output, language='fr')

    def test_gradio_no_profanity_path_drops_embedded_source_subs(self):
        _install_fake_gradio()
        import gradio_app

        class _FakeDetector:
            def __init__(self, *args, **kwargs):
                self.last_transcript_words = [
                    {'word': 'hello', 'start': 0.0, 'end': 0.4}
                ]
                self.device = 'cpu'
                self.backend = 'fake'
                self.model_size = 'base'
                self.compute_type = 'int8'

            def detect(self, _path):
                return []

        source = self._source('gradio.mkv')
        with patch.object(gradio_app, 'AudioProfanityDetectorFast', _FakeDetector):
            video_out, _subs, log = gradio_app.clean_video(str(source), None)
        self.assertIsNotNone(video_out, log)
        self._assert_no_subtitles(Path(video_out))
        types = {s.get('codec_type') for s in _probe_streams(Path(video_out))}
        self.assertIn('video', types)
        self.assertIn('audio', types)

    def test_image_subtitles_are_dropped(self):
        pgs = self.workdir / 'tiny.sup'
        _write_tiny_pgs(pgs)
        pgs_src = self.workdir / 'pgs.mkv'
        _build_video(pgs_src, image_sub=pgs, language='fra')
        self.assertEqual(_subtitle_streams(pgs_src)[0].get('codec_name'), 'hdmv_pgs_subtitle')

        vob_src = self.workdir / 'vobsub.mkv'
        _run([
            'ffmpeg', '-y', '-i', str(pgs_src),
            '-c:v', 'copy', '-c:a', 'copy', '-c:s', 'dvdsub',
            str(vob_src),
        ])
        self.assertEqual(_subtitle_streams(vob_src)[0].get('codec_name'), 'dvd_subtitle')

        cutter = VideoCutter()
        for label, source in (('pgs', pgs_src), ('vobsub', vob_src)):
            with self.subTest(kind=label, mode='mute'):
                muted = self.workdir / f'{label}-mute.mkv'
                self.assertTrue(
                    cutter.cut_segments(source, muted, [(0.2, 0.8)], mute_only=True)
                )
                self._assert_no_subtitles(muted)
            with self.subTest(kind=label, mode='cut-start'):
                cut = self.workdir / f'{label}-cut.mkv'
                self.assertTrue(
                    cutter.cut_segments(source, cut, [(0.0, 0.3)], mute_only=False)
                )
                self._assert_no_subtitles(cut)
            with self.subTest(kind=label, mode='copy'):
                copied = self.workdir / f'{label}-copy.mkv'
                self.assertTrue(copy_video_audio_streams(source, copied))
                self._assert_no_subtitles(copied)

    def _audio_streams(self, path: Path):
        return [s for s in _probe_streams(path) if s.get('codec_type') == 'audio']

    def _extract_first_audio(self, source: Path, dest: Path):
        _run([
            'ffmpeg', '-y', '-i', str(source),
            '-map', '0:a:0',
            '-ar', '16000', '-ac', '1',
            str(dest),
        ])

    def test_truehd_mkv_to_mp4_no_profanity(self):
        source = self.workdir / 'truehd.mkv'
        _run([
            'ffmpeg', '-y',
            '-f', 'lavfi', '-i', 'color=c=black:s=320x240:d=1:r=24',
            '-f', 'lavfi', '-i', 'sine=f=440:d=1',
            '-c:v', 'libx264', '-preset', 'ultrafast',
            '-c:a', 'truehd', '-strict', '-2',
            '-shortest', str(source),
        ])
        self.assertEqual(self._audio_streams(source)[0].get('codec_name'), 'truehd')
        output = self.workdir / 'truehd-out.mp4'
        self._run_clean(source, output, mute_only=False, subs=self.clean_srt)
        self.assertTrue(output.exists())
        self.assertGreater(output.stat().st_size, 0)
        audio = self._audio_streams(output)
        self.assertEqual(len(audio), 1, audio)
        self.assertEqual(audio[0].get('codec_name'), 'aac')

    def test_copy_failure_exits_nonzero_and_leaves_no_file(self):
        source = self.workdir / 'broken.mkv'
        source.write_bytes(b'not a video')
        output = self.workdir / 'broken-out.mp4'
        output.write_bytes(b'partial leftover')
        self.assertFalse(copy_video_audio_streams(source, output))
        self.assertFalse(output.exists())

        result = subprocess.run(
            [
                sys.executable, str(ROOT / 'clean.py'),
                str(source), str(output),
                '--subs', str(self.clean_srt),
                '--use-subs-detection',
            ],
            capture_output=True,
            text=True,
        )
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertFalse(output.exists())

    def test_two_audio_tracks_keeps_first_not_default_second(self):
        source = self.workdir / 'two-audio.mkv'
        _run([
            'ffmpeg', '-y',
            '-f', 'lavfi', '-i', 'color=c=black:s=320x240:d=1:r=24',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=1',
            '-f', 'lavfi', '-i', 'sine=frequency=880:duration=1',
            '-map', '0:v', '-map', '1:a', '-map', '2:a',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac',
            '-disposition:a:0', '0',
            '-disposition:a:1', 'default',
            str(source),
        ])
        streams = self._audio_streams(source)
        self.assertEqual(len(streams), 2, streams)
        self.assertEqual(int((streams[1].get('disposition') or {}).get('default') or 0), 1)

        source_first = self.workdir / 'source-a0.wav'
        source_default = self.workdir / 'source-default.wav'
        self._extract_first_audio(source, source_first)
        _run([
            'ffmpeg', '-y', '-i', str(source),
            '-ar', '16000', '-ac', '1',
            str(source_default),
        ])
        self.assertNotEqual(source_first.read_bytes(), source_default.read_bytes())

        detector_wav = self.workdir / 'detector.wav'
        _run([
            'ffmpeg', '-y', '-i', str(source),
            '-map', '0:a:0',
            '-ar', '16000', '-ac', '1',
            str(detector_wav),
        ])
        self.assertEqual(detector_wav.read_bytes(), source_first.read_bytes())

        output = self.workdir / 'two-audio-out.mkv'
        self.assertTrue(copy_video_audio_streams(source, output))
        out_audio = self._audio_streams(output)
        self.assertEqual(len(out_audio), 1, out_audio)
        output_wav = self.workdir / 'output-a0.wav'
        self._extract_first_audio(output, output_wav)
        self.assertEqual(output_wav.read_bytes(), source_first.read_bytes())

        muted = self.workdir / 'two-audio-mute.mkv'
        self.assertTrue(
            VideoCutter().cut_segments(source, muted, [(0.2, 0.4)], mute_only=True)
        )
        self.assertEqual(len(self._audio_streams(muted)), 1)

    def test_hybrid_extraction_keeps_first_audio_when_second_is_default(self):
        source = self.workdir / 'hybrid-two-audio.mkv'
        _run([
            'ffmpeg', '-y',
            '-f', 'lavfi', '-i', 'color=c=black:s=320x240:d=4:r=24',
            '-f', 'lavfi', '-i', 'sine=frequency=440:duration=4',
            '-f', 'lavfi', '-i', 'sine=frequency=880:duration=4',
            '-map', '0:v', '-map', '1:a', '-map', '2:a',
            '-c:v', 'libx264', '-preset', 'ultrafast', '-c:a', 'aac',
            '-disposition:a:0', '0',
            '-disposition:a:1', 'default',
            str(source),
        ])
        streams = self._audio_streams(source)
        self.assertEqual(len(streams), 2, streams)
        self.assertEqual(int((streams[1].get('disposition') or {}).get('default') or 0), 1)

        # Cue 1.0-2.0, subtitle pad 0.2, hybrid refine_pad 1.0 -> window 0.0-3.2.
        window_start = 0.0
        window_duration = 3.2
        first_window = self.workdir / 'hybrid-first.wav'
        default_window = self.workdir / 'hybrid-default.wav'
        _run([
            'ffmpeg', '-y',
            '-ss', f'{window_start:.3f}', '-i', str(source),
            '-t', f'{window_duration:.3f}',
            '-map', '0:a:0',
            '-ar', '16000', '-ac', '1',
            str(first_window),
        ])
        _run([
            'ffmpeg', '-y',
            '-ss', f'{window_start:.3f}', '-i', str(source),
            '-t', f'{window_duration:.3f}',
            '-ar', '16000', '-ac', '1',
            str(default_window),
        ])
        self.assertNotEqual(first_window.read_bytes(), default_window.read_bytes())

        captured = {}
        ffmpeg_cmds = []

        class _FakeWhisper:
            def transcribe(self_inner, audio_path, **kwargs):
                captured['path'] = Path(audio_path)
                captured['bytes'] = Path(audio_path).read_bytes()
                return [], None

        fake_model = _FakeWhisper()

        def _fake_init_whisper(detector_self):
            detector_self.whisper_model = fake_model
            detector_self.openvino_transcriber = None
            detector_self.backend = 'faster-whisper'
            detector_self.device = 'cpu'
            detector_self.compute_type = 'int8'

        real_run = subprocess.run

        def _tracking_run(cmd, *args, **kwargs):
            if isinstance(cmd, (list, tuple)) and cmd and cmd[0] == 'ffmpeg':
                ffmpeg_cmds.append(list(cmd))
            return real_run(cmd, *args, **kwargs)

        hybrid_srt = self.workdir / 'hybrid.srt'
        _write_srt(
            hybrid_srt,
            [('00:00:01,000', '00:00:02,000', 'This is a fuck test.')],
        )

        with patch.object(AudioProfanityDetectorFast, '_init_whisper', _fake_init_whisper), \
                patch('hybrid_profanity_detector.subprocess.run', _tracking_run):
            detector = HybridProfanityDetector(
                model_size='tiny',
                dialog_enhance=False,
            )
            detector.detect(source, hybrid_srt)

        self.assertIn('bytes', captured, 'hybrid refinement did not extract a window')
        self.assertEqual(captured['path'].name, 'window.wav')
        self.assertEqual(captured['bytes'], first_window.read_bytes())
        self.assertNotEqual(captured['bytes'], default_window.read_bytes())

        extract_cmds = [
            cmd for cmd in ffmpeg_cmds
            if str(cmd[-1]).endswith('window.wav')
        ]
        self.assertEqual(len(extract_cmds), 1, extract_cmds)
        self.assertIn('-map', extract_cmds[0])
        map_index = extract_cmds[0].index('-map')
        self.assertEqual(extract_cmds[0][map_index + 1], '0:a:0')


if __name__ == '__main__':
    unittest.main()

#!/usr/bin/env python3
"""
Automated Movie Cleaner - Removes profanity from audio and subtitles
Usage: python clean.py input.mp4 output.mp4
"""

import argparse
import sys
import os

# Ensure unbuffered output for real-time verbose display
os.environ['PYTHONUNBUFFERED'] = '1'
sys.stdout.reconfigure(line_buffering=True) if hasattr(sys.stdout, 'reconfigure') else None
from pathlib import Path
from typing import List, Tuple

from audio_profanity_detector_fast import AudioProfanityDetectorFast, MissingBinaryError
from video_cutter import VideoCutter, copy_video_audio_streams
from timestamp_merger import TimestampMerger
from subtitle_processor import SubtitleProcessor
from generate_subtitles import generate_subtitles, write_srt_from_words

# ISO 639-1 plus common 639-2 codes used in subtitle filenames / tags.
_KNOWN_SUBTITLE_LANGUAGES = {
    'aa', 'ab', 'ae', 'af', 'ak', 'am', 'an', 'ar', 'as', 'av', 'ay', 'az',
    'ba', 'be', 'bg', 'bh', 'bi', 'bm', 'bn', 'bo', 'br', 'bs',
    'ca', 'ce', 'ch', 'co', 'cr', 'cs', 'cu', 'cv', 'cy',
    'da', 'de', 'dv', 'dz',
    'ee', 'el', 'en', 'eo', 'es', 'et', 'eu',
    'fa', 'ff', 'fi', 'fj', 'fo', 'fr', 'fy',
    'ga', 'gd', 'gl', 'gn', 'gu', 'gv',
    'ha', 'he', 'hi', 'ho', 'hr', 'ht', 'hu', 'hy', 'hz',
    'ia', 'id', 'ie', 'ig', 'ii', 'ik', 'io', 'is', 'it', 'iu',
    'ja', 'jv',
    'ka', 'kg', 'ki', 'kj', 'kk', 'kl', 'km', 'kn', 'ko', 'kr', 'ks', 'ku', 'kv', 'kw', 'ky',
    'la', 'lb', 'lg', 'li', 'ln', 'lo', 'lt', 'lu', 'lv',
    'mg', 'mh', 'mi', 'mk', 'ml', 'mn', 'mr', 'ms', 'mt', 'my',
    'na', 'nb', 'nd', 'ne', 'ng', 'nl', 'nn', 'no', 'nr', 'nv', 'ny',
    'oc', 'oj', 'om', 'or', 'os',
    'pa', 'pi', 'pl', 'ps', 'pt',
    'qu',
    'rm', 'rn', 'ro', 'ru', 'rw',
    'sa', 'sc', 'sd', 'se', 'sg', 'si', 'sk', 'sl', 'sm', 'sn', 'so', 'sq', 'sr', 'ss', 'st', 'su', 'sv', 'sw',
    'ta', 'te', 'tg', 'th', 'ti', 'tk', 'tl', 'tn', 'to', 'tr', 'ts', 'tt', 'tw', 'ty',
    'ug', 'uk', 'ur', 'uz',
    've', 'vi', 'vo',
    'wa', 'wo',
    'xh',
    'yi', 'yo',
    'za', 'zh', 'zu',
    'eng', 'fra', 'fre', 'deu', 'ger', 'spa', 'ita', 'por', 'rus', 'jpn', 'kor',
    'zho', 'chi', 'nld', 'dut', 'swe', 'nor', 'dan', 'fin', 'pol', 'ces', 'cze',
    'hun', 'ron', 'rum', 'ell', 'gre', 'heb', 'ara', 'hin', 'tur', 'vie', 'tha',
    'ukr', 'ces', 'slk', 'slo', 'hrv', 'srp', 'bul', 'slv', 'lit', 'lav', 'est',
}


def _normalize_language_code(value: str) -> str:
    code = (value or '').strip().lower().replace('_', '-')
    if not code or code in {'und', 'n/a', 'unknown'}:
        return ''
    primary = code.split('-', 1)[0]
    if primary in _KNOWN_SUBTITLE_LANGUAGES:
        return primary
    return ''


def _language_from_supplied_subtitle(subtitle_path: Path) -> str:
    """Return a language only when the subtitle file itself makes it reliable."""
    try:
        import json
        import subprocess
        result = subprocess.run(
            [
                'ffprobe', '-v', 'error',
                '-select_streams', 's:0',
                '-show_entries', 'stream_tags=language',
                '-of', 'json',
                str(subtitle_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        streams = json.loads(result.stdout or '{}').get('streams') or []
        if streams:
            tagged = _normalize_language_code(
                str((streams[0].get('tags') or {}).get('language') or '')
            )
            if tagged:
                return tagged
    except Exception:
        pass

    stem_parts = Path(subtitle_path).stem.split('.')
    if len(stem_parts) >= 2:
        from_name = _normalize_language_code(stem_parts[-1])
        if from_name:
            return from_name
    return ''


def _cleaned_subtitle_language(subtitle_input: Path, from_transcript: bool) -> str:
    """Tag Whisper-generated tracks as English; otherwise use a known file language."""
    if from_transcript or subtitle_input is None:
        return 'eng'
    return _language_from_supplied_subtitle(subtitle_input) or 'und'


def _attach_cleaned_subtitles(video_path: Path, subtitle_path: Path, language: str) -> None:
    """Mux the cleaned subtitle as the only subtitle track, marked default."""
    import subprocess
    temp_muxed = video_path.with_name(f"{video_path.stem}_with_subs{video_path.suffix}")
    cmd = [
        'ffmpeg', '-i', str(video_path), '-i', str(subtitle_path),
        '-map', '0:v:0?',
        '-map', '0:a:0?',
        '-map', '1:0',
        '-c:v', 'copy',
        '-c:a', 'copy',
    ]
    if video_path.suffix.lower() == '.mp4':
        cmd.extend(['-c:s', 'mov_text'])
    else:
        cmd.extend(['-c:s', 'copy'])
    cmd.extend([
        '-disposition:s:0', 'default',
        '-metadata:s:s:0', f'language={language}',
        '-loglevel', 'error',
        '-y', str(temp_muxed),
    ])
    subprocess.run(cmd, check=True)
    os.replace(temp_muxed, video_path)


def _write_subs_from_original_timeline(
    output_path: Path,
    include_religious: bool,
    mute_only: bool,
    cut_segments,
    transcript_words,
    input_path: Path,
    model_size: str,
):
    """
    Build cleaned subtitles on the original video clock, then shift only if
    the video was cut. Never re-transcribe the cleaned file (that misaligns cues).
    """
    output_subtitle = output_path.parent / f"{output_path.stem}.srt"
    processor = SubtitleProcessor(include_religious=include_religious)
    segments_for_subs = [] if mute_only else list(cut_segments or [])
    source_srt = None

    if transcript_words:
        source_srt = output_path.parent / f"{output_path.stem}.from_transcript.srt"
        count = write_srt_from_words(transcript_words, source_srt)
        print(f"  Built {count} subtitle cue(s) from the original audio transcript")
    else:
        print("  No stored transcript; transcribing the original video for subtitles...")
        source_srt = output_path.parent / f"{output_path.stem}.from_original.srt"
        if not generate_subtitles(input_path, source_srt, model_size):
            return None

    ok = processor.process_srt(source_srt, output_subtitle, segments_for_subs)
    try:
        if source_srt.exists() and source_srt != output_subtitle:
            source_srt.unlink()
    except OSError:
        pass
    if not ok:
        return None
    return output_subtitle


def main():
    import time
    overall_start_time = time.time()
    parser = argparse.ArgumentParser(
        description='Automatically remove profanity from videos using AI transcription'
    )
    parser.add_argument('input', type=str, help='Input video file (MP4, MKV, etc.)')
    parser.add_argument('output', type=str, nargs='?', default=None,
                       help='Output cleaned video file (optional - defaults to input_cleaned.ext)')
    parser.add_argument('--subs', type=str, default=None,
                       help='Use existing subtitle file instead of transcribing audio (SRT or VTT format). By default, the tool auto-detects a matching subtitle next to the video (same basename). Only use this flag if the subs are in a different location/name.')
    parser.add_argument('--srt-window', type=float, default=None,
                       help='[Advanced] When using subtitle-driven detection (see --use-subs-detection), removal uses the full cue by default. Set a positive window (seconds) to limit removal around cue center.')
    parser.add_argument('--pad', type=float, default=0.0,
                       help='[Advanced] Extra padding (seconds) added before/after each subtitle cue when removing in subtitle-driven detection. Default: 0.0')
    parser.add_argument('--merge-gap', type=float, default=0.06,
                       help='Max gap (seconds) between segments to merge. Default: 0.06 (minimal, per-word behavior)')
    parser.add_argument('--expand-pad', type=float, default=0.0,
                       help='Expand each detected segment by this padding before cutting (applied to start and end). Default: 0.0 to avoid trimming clean syllables (matches parent app behavior)')
    parser.add_argument('--model', type=str, default='base',  # Changed from 'tiny' to 'base' for better accuracy
                       help='Whisper model size: tiny (fastest, 3-5x faster), base (recommended), small, medium, large (most accurate). Default: tiny (speed-optimized)')
    parser.add_argument('--force-audio', action='store_true',
                       help='Use audio transcription to detect profanities (default behavior). Subtitles, if provided/auto-detected, are used only for text cleaning and embedding.')
    parser.add_argument('--use-subs-detection', action='store_true',
                       help='[Advanced] Use provided/auto-detected subtitles for profanity detection instead of audio. Not recommended unless you specifically want cue-level removal.')
    parser.add_argument('--phrase-gap', type=float, default=1.5,
                       help='Max gap (seconds) between consecutive detected profanity words to merge into one phrase segment. Default: 1.5')
    parser.add_argument('--remove-timestamps', type=str, default=None,
                       help='Manually specify additional timestamps to remove (format: "start-end,start-end" e.g., "6-11,23-30")')
    parser.add_argument('--mute-only', action='store_true',
                       help='Mute audio during profanity segments instead of cutting video timeline.')
    parser.add_argument('--log-time', type=str, default=None,
                       help='Optional: path to write total cutting time (seconds).')
    parser.add_argument('--dump-transcript', type=str, default=None,
                       help='Write raw transcript words with start/end timestamps to this file.')
    parser.add_argument('--dialog-enhance', action='store_true', default=True,
                       help='Apply speech-focused audio filtering (HPF/LPF + normalization) before transcription to improve recognition. Enabled by default.')
    parser.add_argument('--no-dialog-enhance', action='store_false', dest='dialog_enhance',
                       help='Disable dialog enhancement.')
    parser.add_argument('--min-wpm', type=float, default=50.0,
                       help='Warn if transcript words per minute fall below this value. Default: 50.0')
    parser.add_argument('--auto-upgrade-model', action='store_true', default=True,
                       help='Automatically retry transcription with the next larger model once if WPM < --min-wpm. Enabled by default.')
    parser.add_argument('--no-auto-upgrade', action='store_false', dest='auto_upgrade_model',
                       help='Disable automatic model upgrade.')
    parser.add_argument('--hybrid', action='store_true',
                       help='Use hybrid detection: subtitles first (fast), then audio transcription for suspicious segments (maintains 99-100%% quality, 10-20x faster)')
    parser.add_argument('--include-religious', action='store_true',
                       help='Also filter religious/exclamatory terms (god, jesus, damn, hell, etc). Disabled by default.')
    
    args = parser.parse_args()
    
    input_path = Path(args.input)
    
    # Auto-generate output filename if not provided
    if args.output:
        output_path = Path(args.output)
    else:
        # Generate output filename: input_cleaned.ext
        output_path = input_path.parent / f"{input_path.stem}_cleaned{input_path.suffix}"
    
    if not input_path.exists():
        print(f"Error: Input file not found: {input_path}")
        sys.exit(1)
    
    # Determine subtitle source: prefer auto-detected subs with same basename; else use --subs; else none
    subtitle_input = None
    if args.subs:
        # Explicit subtitle path provided
        candidate = Path(args.subs)
        if candidate.exists():
            subtitle_input = candidate
        else:
            print(f"Warning: Subtitle file not found: {candidate}")
            print(f"Falling back to auto-detect and/or audio transcription...")
    else:
        # Auto-detect subtitles with same basename in the input directory
        srt_candidate = input_path.with_suffix('.srt')
        vtt_candidate = input_path.with_suffix('.vtt')
        if srt_candidate.exists():
            subtitle_input = srt_candidate
        elif vtt_candidate.exists():
            subtitle_input = vtt_candidate
    
    print("=" * 60)
    print("AUTOMATED MOVIE CLEANER - PROFANITY FILTER")
    print("=" * 60)
    if args.include_religious:
        print("Religious/exclamatory filtering: ENABLED")
    subtitle_processor = (
        SubtitleProcessor(include_religious=args.include_religious) if subtitle_input else None
    )
    
    # Step 1: Detect profanity using AI transcription (faster-whisper)
    # Uses word-level timestamps for precise, accurate profanity removal
    audio_segments = []
    transcript_words = []
    
    # Hybrid detection: subtitles first, then audio for suspicious segments
    if args.hybrid and subtitle_input:
        print("Using HYBRID detection mode (subtitles + selective audio transcription)")
        print("This maintains 99-100%% quality while being 10-20x faster")
        print()
        try:
            from hybrid_profanity_detector import HybridProfanityDetector
            from profanity_words import get_profanity_words
            hybrid_detector = HybridProfanityDetector(
                model_size=args.model,
                phrase_gap=args.phrase_gap,
                dialog_enhance=args.dialog_enhance,
                profanity_words=get_profanity_words(include_religious=args.include_religious),
            )
            audio_segments = hybrid_detector.detect(input_path, subtitle_input)
            print()
        except Exception as e:
            print(f"  ✗ ERROR: Hybrid detection failed: {e}")
            import traceback
            traceback.print_exc()
            print(f"  Falling back to standard audio detection...")
            print()
            args.hybrid = False  # Fall back to standard
    elif args.hybrid and not subtitle_input:
        print("Warning: --hybrid requires subtitles. Falling back to standard audio detection.")
        args.hybrid = False
    
    # Default: audio-only detection for precise per-word cuts
    if not args.hybrid:
        use_subs_for_detection = bool(subtitle_input) and args.use_subs_detection and not args.force_audio
        run_audio_detection = True
        if use_subs_for_detection:
            print("Step 1: Using provided subtitle file for profanity detection")
            print("-" * 60)
            print("Step 1a: Detecting profanity from subtitles...")
            if subtitle_processor:
                subtitle_segments = subtitle_processor.detect_profanity_segments(subtitle_input, srt_window=args.srt_window, pad=args.pad)
                if subtitle_segments:
                    print(f"  ✓ Found {len(subtitle_segments)} subtitle-based segment(s) to remove")
                    for start, end, words in subtitle_segments:
                        print(f"    - {start:.2f}s to {end:.2f}s: '{words}'")
                    audio_segments = subtitle_segments
                    run_audio_detection = False
                else:
                    print("  ⚠ No profanity segments detected from subtitles")
                    print("  Falling back to audio detection...")
            print("-" * 60)
            print()
        else:
            print("Step 1: Transcribing audio and detecting profanity (faster-whisper)")
            print("-" * 60)

        if run_audio_detection:
            try:
                audio_detector = AudioProfanityDetectorFast(
                    model_size=args.model,
                    phrase_gap=args.phrase_gap,
                    dialog_enhance=args.dialog_enhance,
                    dump_transcript_path=args.dump_transcript,
                    min_wpm=args.min_wpm,
                    auto_upgrade=args.auto_upgrade_model,
                    include_religious=args.include_religious,
                )
                audio_segments = audio_detector.detect(input_path)
                transcript_words = list(getattr(audio_detector, 'last_transcript_words', []) or [])
                print("-" * 60)
                print(f"Step 1 Summary: Found {len(audio_segments)} profanity segment(s) in audio")
                if audio_segments:
                    for start, end, word in audio_segments:
                        print(f"    - {start:.2f}s to {end:.2f}s ({end-start:.2f}s): '{word}'")
                else:
                    print("    ✓ No profanity detected in audio")
                print()
            except MissingBinaryError as e:
                print(f"  ✗ ERROR: {e}")
                print("  Install FFmpeg and ensure ffmpeg/ffprobe are in PATH, then rerun.")
                print("  Windows: download FFmpeg, add its bin directory to PATH, then reopen terminal.")
                sys.exit(1)
            except Exception as e:
                print(f"  ✗ ERROR: Audio profanity detection failed: {e}")
                import traceback
                traceback.print_exc()
                print(f"  Continuing without audio profanity detection...")
                print()
                audio_segments = []
        else:
            print(f"Step 1 Summary: Found {len(audio_segments)} profanity segment(s) from subtitles")
            print()
    
    # Step 2: Add manual timestamps if specified
    manual_segments = []
    if args.remove_timestamps:
        print("Step 2a: Processing manual timestamps...")
        for ts_pair in args.remove_timestamps.split(','):
            try:
                start_str, end_str = ts_pair.strip().split('-')
                start = float(start_str.strip())
                end = float(end_str.strip())
                manual_segments.append((start, end))
                print(f"  Added manual segment: {start:.2f}s to {end:.2f}s")
            except ValueError:
                print(f"  Warning: Invalid timestamp format: {ts_pair}")
        print()
    
    # Step 2: Merge segments (matches Hugging Face Gradio app exactly)
    print("Step 2: Merging segments...")
    print(f"  Audio segments: {len(audio_segments)}")
    merger = TimestampMerger(merge_gap=args.merge_gap)
    all_segments = []
    
    # Use audio segments (word-level timestamps from Whisper)
    # This matches the Gradio app which uses ONLY audio transcription
    if audio_segments:
        # Convert audio segments from (start, end, word) to (start, end)
        audio_segments_tuples = [(start, end) for start, end, word in audio_segments]
        all_segments = merger.merge([], audio_segments_tuples)
        print(f"  Merged into {len(all_segments)} segment(s) to remove")
    
    # Add manual segments if specified
    if manual_segments:
        print(f"  Manual segments: {len(manual_segments)}")
        all_segments = merger.merge(all_segments, manual_segments)
        print(f"  Total after manual: {len(all_segments)} segment(s) to remove")
    if all_segments:
        for i, (start, end) in enumerate(all_segments, 1):
            print(f"    {i}. {start:.2f}s to {end:.2f}s ({end-start:.2f}s)")
    else:
        print("    WARNING: No segments to remove!")
    print()

    # Safety expansion: dilate segments slightly to catch partial profanities
    if all_segments:
        print("Step 2b: Expanding segments to catch clipped syllables...")
        expanded = []
        for (start, end) in all_segments:
            new_start = max(0.0, start - args.expand_pad)
            new_end = end + args.expand_pad
            expanded.append((new_start, new_end))
        # Re-merge after expansion to combine overlaps
        all_segments = TimestampMerger(merge_gap=args.merge_gap).merge([], expanded)
        for i, (start, end) in enumerate(all_segments, 1):
            print(f"    {i}. {start:.2f}s to {end:.2f}s ({end-start:.2f}s)")
        print()
    
    if not all_segments:
        print("No profanity detected. Copying video/audio without source subtitles...")
        if not copy_video_audio_streams(input_path, output_path):
            print("Error: Failed to copy video")
            sys.exit(1)
        print(f"Output saved to: {output_path}")
        
        # Process subtitles even if no video cuts needed
        output_subtitle = None
        output_base = output_path.stem
        output_dir = output_path.parent
        if subtitle_input:
            if subtitle_input.suffix.lower() == '.srt':
                output_subtitle = output_dir / f"{output_base}.srt"
            elif subtitle_input.suffix.lower() == '.vtt':
                output_subtitle = output_dir / f"{output_base}.vtt"
            else:
                output_subtitle = output_dir / f"{output_base}{subtitle_input.suffix}"
            
            subtitle_processor = SubtitleProcessor(include_religious=args.include_religious)
            if subtitle_input.suffix.lower() == '.srt':
                subtitle_processor.process_srt(subtitle_input, output_subtitle, [])
            elif subtitle_input.suffix.lower() == '.vtt':
                subtitle_processor.process_vtt(subtitle_input, output_subtitle, [])
            else:
                subtitle_processor.process_srt(subtitle_input, output_subtitle, [])
            print(f"Cleaned subtitles saved to: {output_subtitle}")
        elif transcript_words:
            print("Step 4: Writing subtitles from original transcript...")
            output_subtitle = _write_subs_from_original_timeline(
                output_path, args.include_religious, True, [],
                transcript_words, input_path, args.model,
            )
            if output_subtitle:
                print(f"Cleaned subtitles saved to: {output_subtitle}")

        if (
            output_subtitle
            and Path(output_subtitle).exists()
            and output_path.suffix.lower() in {'.mp4', '.mkv'}
        ):
            try:
                print("Attaching cleaned subtitles as the default track...")
                _attach_cleaned_subtitles(
                    output_path,
                    Path(output_subtitle),
                    _cleaned_subtitle_language(subtitle_input, subtitle_input is None),
                )
                print(f"✓ Subtitles attached inside: {output_path}")
            except Exception as e:
                print(f"⚠ Warning: Failed to attach subtitles into video: {e}")
        
        return
    
    # Step 3: Cut out segments
    print("Step 3: Processing detected segments in video...")
    print("-" * 60)
    if not all_segments:
        print("  WARNING: No segments to remove! Copying video/audio without source subtitles.")
        if not copy_video_audio_streams(input_path, output_path):
            print("Error: Failed to copy video")
            sys.exit(1)
        print(f"  Video copied to: {output_path}")
    else:
        action_label = "Muting" if args.mute_only else "Removing"
        print(f"  {action_label} {len(all_segments)} segment(s) from video...")
        total_removed_time = sum(end - start for start, end in all_segments)
        print(f"  Total affected time: {total_removed_time:.2f} seconds ({total_removed_time/60:.2f} minutes)")
    cutter = VideoCutter()
    cutting_start = time.time()
    success = cutter.cut_segments(input_path, output_path, all_segments, mute_only=args.mute_only)
    elapsed = time.time() - cutting_start
    print("-" * 60)
    print(f"Total video cutting time: {elapsed:.2f} seconds")
    # Always log cutting time next to output video as a sidecar file
    try:
        sidecar_time = output_path.with_suffix('.time.txt')
        with open(sidecar_time, 'w') as f:
            f.write(f"cutting_seconds={elapsed:.3f}\n")
        print(f"Cutting time written to: {sidecar_time}")
    except Exception as e:
        print(f"Warning: failed to write cutting-time file: {e}")
    
    if not success:
        print("Error: Failed to process video")
        sys.exit(1)
    
    # Step 4: Process subtitles (always process if available, including generated ones)
    output_subtitle = None
    if subtitle_input:
        print("Step 4: Processing subtitles...")
        
        # Determine output subtitle path
        output_base = output_path.stem
        output_dir = output_path.parent
        
        # For mute-only, video timeline is unchanged, so only filter subtitle text.
        # Timestamp shifting/clipping is only needed when segments are actually cut out.
        segments_for_subs = [] if args.mute_only else all_segments
        
        if subtitle_input.suffix.lower() == '.srt':
            output_subtitle = output_dir / f"{output_base}.srt"
            success = subtitle_processor.process_srt(subtitle_input, output_subtitle, segments_for_subs)
        elif subtitle_input.suffix.lower() == '.vtt':
            output_subtitle = output_dir / f"{output_base}.vtt"
            success = subtitle_processor.process_vtt(subtitle_input, output_subtitle, segments_for_subs)
        else:
            output_subtitle = output_dir / f"{output_base}{subtitle_input.suffix}"
            print(f"  Warning: Unknown subtitle format: {subtitle_input.suffix}, attempting to process as SRT...")
            success = subtitle_processor.process_srt(subtitle_input, output_subtitle, segments_for_subs)
        
        if success:
            print(f"  ✓ Cleaned subtitles saved to: {output_subtitle}")
        else:
            print(f"  ⚠ Warning: Failed to process subtitles")
            output_subtitle = None
        print()
    else:
        # No original subtitle file: reuse Step 1 word timestamps (original timeline),
        # then shift only if the video was cut. Do not re-transcribe the cleaned file.
        try:
            print("Step 4: Building subtitles from original audio transcript...")
            output_subtitle = _write_subs_from_original_timeline(
                output_path,
                args.include_religious,
                args.mute_only,
                all_segments,
                transcript_words,
                input_path,
                args.model,
            )
            if output_subtitle:
                print(f"  ✓ Cleaned subtitles saved to: {output_subtitle}")
            else:
                print("  ⚠ Warning: Failed to generate aligned subtitles")
        except Exception as e:
            print(f"  ⚠ Warning: Subtitle generation error: {e}")
            output_subtitle = None
        print()
    
    print("=" * 60)
    print("SUCCESS!")
    print("=" * 60)
    print(f"Cleaned video saved to: {output_path}")
    if output_subtitle and output_subtitle.exists():
        print(f"Cleaned subtitles saved to: {output_subtitle}")
    print(f"Removed {len(all_segments)} segment(s)")
    total_removed = sum(end - start for start, end in all_segments)
    print(f"Total time removed: {total_removed:.2f} seconds")
    # Overall runtime (end-to-end)
    overall_elapsed = time.time() - overall_start_time
    print(f"Total end-to-end processing time: {overall_elapsed:.2f} seconds")
    # Always log overall time next to output
    try:
        sidecar_total = output_path.with_suffix('.total_time.txt')
        with open(sidecar_total, 'w') as f:
            f.write(f"total_seconds={overall_elapsed:.3f}\n")
        print(f"Overall processing time written to: {sidecar_total}")
    except Exception as e:
        print(f"Warning: failed to write total-time file: {e}")

    # Optional: mux subtitles into the cleaned video container so players auto-load them
    try:
        if output_subtitle and output_subtitle.exists() and output_path.suffix.lower() in {'.mp4', '.mkv'}:
            print("\nAttaching subtitles track to the cleaned video for auto-display...")
            _attach_cleaned_subtitles(
                output_path,
                output_subtitle,
                _cleaned_subtitle_language(subtitle_input, subtitle_input is None),
            )
            print(f"✓ Subtitles attached inside: {output_path}")
    except Exception as e:
        print(f"⚠ Warning: Failed to attach subtitles into video: {e}")


if __name__ == '__main__':
    main()


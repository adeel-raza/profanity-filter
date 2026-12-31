"""
Audio Profanity Detector - Detects profanity in audio using Whisper STT
"""

import subprocess
import tempfile
from pathlib import Path
from typing import List, Tuple

from profanity_words import PROFANITY_WORDS, should_filter_word


class AudioProfanityDetector:
    """Detects profanity in audio using Whisper speech-to-text"""
    
    # Use shared profanity word list
    PROFANITY_WORDS = PROFANITY_WORDS
    def __init__(self, model_size: str = 'tiny'):
        """
        Initialize audio profanity detector.
        
        Args:
            model_size: Whisper model size (tiny, base, small, medium, large)
        """
        self.model_size = model_size
        self.whisper_model = None
        self._init_whisper()
    
    def _init_whisper(self):
        """Initialize Whisper model"""
        try:
            import warnings
            import whisper
            import torch
            
            # Check for GPU availability
            device = "cuda" if torch.cuda.is_available() else "cpu"
            if device == "cuda":
                print(f"  ✓ GPU detected: {torch.cuda.get_device_name(0)}")
                print(f"  Using GPU for faster transcription")
            else:
                print(f"  ⚠ Using CPU (GPU not available) - transcription will be slower")
                print(f"  💡 Tip: For faster processing, use --whisper-model tiny or provide existing subtitles")
            
            # Suppress FP16 warning on CPU (expected behavior)
            warnings.filterwarnings('ignore', message='FP16 is not supported on CPU')
            print(f"  Loading Whisper model: {self.model_size}...")
            self.whisper_model = whisper.load_model(self.model_size, device=device)
            print(f"  ✓ Whisper model loaded on {device.upper()}")
        except ImportError:
            raise ImportError(
                "Whisper not installed. Install with: pip install openai-whisper\n"
                "Note: Requires PyTorch"
            )
    
    def detect(self, video_path: Path) -> List[Tuple[float, float, str]]:
        """
        Detect profanity in audio.
        
        Args:
            video_path: Path to video file
            
        Returns:
            List of (start_time, end_time, word) tuples for profanity segments
        """
        if not self.whisper_model:
            return []
        
        temp_dir = Path(tempfile.mkdtemp())
        profanity_segments = []
        
        try:
            # Get video duration first
            try:
                duration_cmd = [
                    'ffprobe', '-v', 'error',
                    '-show_entries', 'format=duration',
                    '-of', 'default=noprint_wrappers=1:nokey=1',
                    str(video_path)
                ]
                duration_result = subprocess.run(duration_cmd, capture_output=True, text=True, check=True)
                duration = float(duration_result.stdout.strip())
                print(f"  Video duration: {duration/60:.1f} minutes")
            except:
                duration = None
            
            # Extract audio
            print(f"  Extracting audio from video...")
            audio_path = temp_dir / 'audio.wav'
            cmd = [
                'ffmpeg', '-i', str(video_path),
                '-map', '0:a:0',
                '-ar', '16000',  # Whisper expects 16kHz
                '-ac', '1',  # Mono
                '-loglevel', 'error',
                '-y', str(audio_path)
            ]
            subprocess.run(cmd, capture_output=True, check=True)
            print(f"  ✓ Audio extracted")
            
            # Transcribe with Whisper
            import torch
            device = "cuda" if torch.cuda.is_available() else "cpu"
            
            print(f"  Transcribing audio with Whisper ({self.model_size} model on {device.upper()})...")
            if duration:
                # Estimate time based on device
                if device == "cuda":
                    # GPU: roughly real-time to 2x real-time
                    est_min = duration / 60 * 0.5
                    est_max = duration / 60 * 2
                else:
                    # CPU: 2-5x real-time
                    est_min = duration / 60 * 2
                    est_max = duration / 60 * 5
                print(f"  ⏳ Estimated time: {est_min:.1f}-{est_max:.1f} minutes for {duration/60:.1f} min video")
                if device == "cpu" and duration > 3600:  # > 1 hour
                    print(f"  ⚠ Long video on CPU - this may take {est_max:.0f} minutes or more")
                    print(f"  💡 Consider using --whisper-model tiny for faster processing")
            else:
                print(f"  ⏳ This may take several minutes, please wait...")
            
            import warnings
            # Suppress FP16 warning during transcription (expected on CPU)
            with warnings.catch_warnings():
                warnings.filterwarnings('ignore', message='FP16 is not supported on CPU')
                # Use verbose=True to show progress for long videos
                result = self.whisper_model.transcribe(
                    str(audio_path),
                    word_timestamps=True,
                    language='en',
                    verbose=True if duration and duration > 600 else False  # Show progress for videos > 10 min
                )
            
            print(f"  ✓ Transcription complete")
            
            # Flatten words so ambiguous terms can inspect nearby dialogue.
            all_word_infos = [
                word_info
                for segment in result.get('segments', [])
                for word_info in segment.get('words', [])
            ]
            total_words = len(all_word_infos)
            
            # Find profanity words
            words_checked = 0
            for word_index, word_info in enumerate(all_word_infos):
                words_checked += 1
                word = word_info.get('word', '').strip().lower()
                word = word.rstrip('.,!?;:')
                context_start = max(0, word_index - 5)
                context_end = min(total_words, word_index + 6)
                context = [
                    value.get('word', '').strip().lower().rstrip('.,!?;:')
                    for value in all_word_infos[context_start:context_end]
                ]

                # Exact matching prevents substrings such as "house" matching "whore".
                if (
                    word in self.PROFANITY_WORDS
                    and should_filter_word(word, context)
                ):
                    start = word_info.get('start', 0)
                    end = word_info.get('end', 0)
                    padding = 0.15
                    profanity_segments.append((
                        max(0, start - padding),
                        end + padding,
                        word
                    ))

                if words_checked % 1000 == 0:
                    print(f"    Checked {words_checked}/{total_words} words, found {len(profanity_segments)} profanity...", end='\r')
            
            print()  # New line after progress
            print(f"  ✓ Profanity search complete: {len(profanity_segments)} profanity word(s) found")
            
            # Merge nearby profanity (within 1 second)
            if profanity_segments:
                print(f"  Merging nearby profanity segments...")
                profanity_segments = self._merge_nearby(profanity_segments)
                print(f"  ✓ Merged into {len(profanity_segments)} segment(s)")
        
        except Exception as e:
            print(f"  ✗ Error during audio profanity detection: {e}")
            import traceback
            print(f"  Full error details:")
            traceback.print_exc()
            # Return empty list on error so processing can continue
            profanity_segments = []
        finally:
            # Clean up temp directory
            import shutil
            if temp_dir.exists():
                shutil.rmtree(temp_dir)
        
        if not profanity_segments:
            print(f"  ⚠ No profanity segments detected or detection failed")
        else:
            print(f"  ✓ Successfully detected {len(profanity_segments)} profanity segment(s)")
        
        return profanity_segments
    
    def _merge_nearby(self, segments: List[Tuple[float, float, str]]) -> List[Tuple[float, float, str]]:
        """Merge profanity segments that are close together
        
        Uses aggressive merging to catch split phrases like 'fuck you', 'shit head', etc.
        Since we only detect actual profanity words, consecutive profanity within 1.5s
        is almost certainly part of the same phrase.
        """
        if not segments:
            return []
        
        segments.sort(key=lambda x: x[0])
        merged = []
        current_start, current_end, current_words = segments[0]
        current_words_set = {current_words}
        
        for start, end, word in segments[1:]:
            # Aggressively merge consecutive profanity words within 1.5 seconds
            # This catches split phrases where Whisper detects words separately
            # e.g., "fuck" (79.76-80.08) + "you" (80.08-80.88) -> merge into one segment
            if start <= current_end + 1.5:
                current_end = max(current_end, end)
                current_words_set.add(word)
            else:
                merged.append((current_start, current_end, ', '.join(sorted(current_words_set))))
                current_start, current_end, current_words = start, end, word
                current_words_set = {word}
        
        merged.append((current_start, current_end, ', '.join(sorted(current_words_set))))
        return merged


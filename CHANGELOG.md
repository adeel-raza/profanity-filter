# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

### Fixed
- **Leftover original subtitle tracks**: Mute, single-range cuts, no-profanity
  copies, and the Gradio no-profanity path no longer keep source subtitle
  tracks (text or image). `clean.py` attaches the cleaned subtitle as the only
  default track. Whisper-generated tracks are tagged `eng`; supplied subtitle
  files keep a language only when the file itself or a language filename token
  makes it known, otherwise `und`.
- **TrueHD copy into MP4**: Stream copy of TrueHD audio into MP4 can fail and
  leave a partial file. The no-profanity copy now retries with video copied and
  audio re-encoded to AAC. If that also fails, the partial output is deleted
  and the command exits non-zero.
- **First audio track**: Detection, mute, cut, and no-profanity copy keep the
  first audio stream (`0:a:0`). Extra source audio tracks are not copied.
- **Hugging Face / Gradio false "0 profanity"**: Resolve uploaded file paths
  correctly (Gradio FileData basename-only `.name` broke FFmpeg and was
  reported as a clean video). Fail loudly on empty transcripts; use `base`
  model in the web UI; add `packages.txt` so Spaces installs FFmpeg.

### Changed
- README: Setup and Quick Start are now the first sections after the intro.
- README: Removed broken `sample/*.mp4` embeds (sample videos are not in the
  repo due to Hugging Face size limits). Before/after demos use working
  GitHub attachment clips and Vimeo links instead.

## [1.2.0] - 2026-08-25

### Fixed
- **Mute-only subtitle mismatch**: Preserve embedded subtitle streams when muting
  (previously only video+audio were mapped, so players fell back to the wrong
  external SRT).
- **Mute-only A/V skew on MKV**: Use FLAC for mute remux on MKV/WebM so dialogue
  stays locked to the stream-copied video timeline (AAC priming no longer adds
  ~20ms drift). MP4 mute remains AAC stream-copy, which was already correct.
- **Generated subtitles without `--subs`**: Build cleaned SRT cues from the
  original Step 1 word-level transcript and shift them only in cut mode. Do not
  re-transcribe the cleaned file (that path produced misplaced/missing cues on
  mute and cut outputs).

### Changed
- README documents `--mute-only` speed (~2× faster Step 3 vs full cut on GPU).
- MIT license / Credits: copyright 2026 Adeel Raza, repository URL, and site link
  to https://elearningevolve.com/.
- Hugging Face Space README frontmatter: restore non-empty `emoji` (empty value
  was rejecting Space sync pushes).
- Moved issue #1 before/after demo clips into the README and closed the issue.
- GitHub repository description updated for clearer SEO keywords.

### Verification
- Validated mute A/V lock, embedded-sub retention, and no-`--subs` SRT alignment
  on 10 lengthy synthetic samples (~4 minutes each, plus one ~8 minute cut run).

## [2.1.0] - 2025-11-30

### Fixed
- **Subtitle alignment issues**: Simplified subtitle processing to prevent timing misalignment when profanity segments are removed from early parts of videos
  - Removed complex subtitle clipping logic that caused subtitles to appear late
  - Subtitles that overlap with removed segments are now removed entirely instead of being clipped
  - Fixed issue where non-profane subtitles were disappearing incorrectly
  - Improved timestamp adjustment accuracy for remaining subtitles

### Changed
- Simplified subtitle processing logic for better reliability
- Both SRT and VTT subtitle processing now use consistent overlap removal approach

## [2.0.0] - 2025-11-30

### Added
- **Phrase detection**: Added detection for complete profanity phrases, not just individual words
  - Now detects "fuck you", "shit head", "ass hole", "mother fucker", and other common profanity combinations
  - Prevents partial removal where only part of a phrase gets filtered (e.g., removing "fuck" but leaving "you")

### Fixed
- **Incomplete profanity removal**: Fixed issue where profanity phrases like "fuck you" were only partially filtered, leaving residual sound
- **Enhanced detection reliability**: Improved profanity detection with dialog enhancement, quality checking, and automatic model upgrading
- **Web interface detection**: Updated Gradio app to use the same enhanced detection as CLI

### Changed
- Increased default phrase merging gap to 2.0 seconds for better phrase detection
- Added 150ms padding around detected segments for complete removal
- CLI and web interface now use consistent detection parameters

## [1.5.0] - 2025-11-30

### Fixed
- **Hugging Face Spaces deployment**: Fixed configuration errors preventing proper deployment
  - Corrected malformed YAML configuration in README.md
  - Fixed SyntaxErrors from non-ASCII characters (em dashes, en dashes, etc.)
  - Fixed bare markdown text causing Python parsing errors
  - Updated to use AudioProfanityDetectorFast for better performance

### Changed
- **UI improvements**: Enhanced user interface for better user experience
  - Moved upload section to top of interface for immediate access
  - Changed to side-by-side layout (inputs left, outputs right)
  - Improved visual hierarchy and user flow

### Technical
- Switched from AudioProfanityDetector to AudioProfanityDetectorFast
- Added dialog enhancement, auto-upgrade, and quality checking features

## [1.1.0] - 2025-11-30

### Fixed
- **False positive word matching**: Changed from substring matching to exact whole-word matching
  - Prevents false positives like "house" matching "whore"
  - Prevents "hour" and "shouldn't" from being incorrectly detected as profanity
  - Improved accuracy of profanity detection

### Changed
- Updated word matching logic to use exact matches only
- Improved documentation to reflect improved accuracy

## [1.0.0] - 2025-01-XX

### Added
- Initial release of Movie Profanity Filter
- AI-powered audio transcription using OpenAI Whisper
- Comprehensive profanity detection with 1,132+ words
- Automatic video editing with FFmpeg
- Subtitle cleaning and timestamp synchronization
- Batch processing support
- CPU-optimized processing (no GPU required)
- Privacy-first local processing
- Support for SRT and VTT subtitle formats

### Features
- Fast processing (7-15 minutes for 2-hour movie)
- Whole-word matching for accurate detection
- Case-insensitive profanity detection
- Automatic subtitle timestamp adjustment after video cuts
- Manual timestamp removal option
- Multiple Whisper model size options

import os
import re
import shutil
import time
from dataclasses import asdict

from pydub import AudioSegment
from pydub.generators import Sine

from privacy_redactor.pii_detector import PIIDetector, PIIMatch


try:
    import imageio_ffmpeg

    FFMPEG_EXE = imageio_ffmpeg.get_ffmpeg_exe()
    LOCAL_BIN = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".ffmpeg-bin"))
    os.makedirs(LOCAL_BIN, exist_ok=True)
    LOCAL_FFMPEG = os.path.join(LOCAL_BIN, "ffmpeg.exe")
    if not os.path.exists(LOCAL_FFMPEG):
        shutil.copy2(FFMPEG_EXE, LOCAL_FFMPEG)

    AudioSegment.converter = LOCAL_FFMPEG
    AudioSegment.ffmpeg = LOCAL_FFMPEG
    os.environ["PATH"] = LOCAL_BIN + os.pathsep + os.environ.get("PATH", "")
except Exception as exc:
    print(f"Packaged FFmpeg not available: {exc}")


class AudioPrivacyRedactor:
    def __init__(self, whisper_model_size: str = "base"):
        import whisper

        self.detector = PIIDetector()
        model_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "models", "whisper"))
        os.makedirs(model_dir, exist_ok=True)
        print(f"Loading Whisper model ({whisper_model_size})...")
        self.whisper_model = whisper.load_model(whisper_model_size, download_root=model_dir)
        print("Whisper model loaded")

    def redact_file(
        self,
        input_path: str,
        output_path: str,
        mode: str = "standard",
        replacement: str = "beep",
    ) -> dict:
        started = time.time()
        transcription = self.whisper_model.transcribe(
            input_path,
            word_timestamps=True,
            language="en",
            task="transcribe",
            temperature=0,
            condition_on_previous_text=False,
            initial_prompt=(
                "This is an English appointment phone call. Transcribe names, "
                "phone numbers, email addresses, ID numbers, barcode numbers, "
                "spelled letters, and addresses as accurately as possible."
            ),
        )
        transcript = transcription.get("text", "").strip()
        pii_matches = self.detector.detect(transcript, mode=mode)
        redaction_segments = self._map_matches_to_audio_segments(transcription, pii_matches)
        cue_segments = self._detect_cue_based_segments(transcription, mode)
        redaction_segments.extend(cue_segments)
        redaction_segments = self._merge_segments(redaction_segments)
        self._redact_audio(input_path, output_path, redaction_segments, replacement=replacement)

        return {
            "transcript": transcript,
            "mode": mode,
            "replacement": replacement,
            "pii_found": [asdict(match) for match in pii_matches],
            "redactions": redaction_segments,
            "redaction_count": len(redaction_segments),
            "output_file": output_path,
            "processing_time": round(time.time() - started, 2),
        }

    def redact_ranges(
        self,
        input_path: str,
        output_path: str,
        redaction_segments: list[dict],
        replacement: str = "beep",
    ) -> dict:
        started = time.time()
        clean_segments = []

        for segment in redaction_segments:
            try:
                start = float(segment["start"])
                end = float(segment["end"])
            except (KeyError, TypeError, ValueError):
                continue

            if end <= start:
                continue

            clean_segments.append(
                {
                    "kind": str(segment.get("kind", "manual")),
                    "text": str(segment.get("text", "manual redaction")),
                    "start": max(0, start),
                    "end": end,
                }
            )

        clean_segments = self._merge_segments(clean_segments)
        self._redact_audio(input_path, output_path, clean_segments, replacement=replacement)

        return {
            "redactions": clean_segments,
            "redaction_count": len(clean_segments),
            "output_file": output_path,
            "processing_time": round(time.time() - started, 2),
        }

    def _map_matches_to_audio_segments(self, transcription: dict, matches: list[PIIMatch]) -> list[dict]:
        words = self._flatten_words(transcription)
        segments: list[dict] = []

        for match in matches:
            matched_words = [
                word
                for word in words
                if word["start_char"] < match.end_char and word["end_char"] > match.start_char
            ]
            if not matched_words:
                continue

            segments.append(
                {
                    "kind": match.kind,
                    "text": match.text,
                    "start": max(0, matched_words[0]["start"] - 0.05),
                    "end": matched_words[-1]["end"] + 0.08,
                }
            )

        return segments

    def _detect_cue_based_segments(self, transcription: dict, mode: str) -> list[dict]:
        words = self._flatten_words(transcription)
        tokens = [self._clean_token(word["word"]) for word in words]
        segments: list[dict] = []

        segments.extend(self._spoken_email_segments(words, tokens))
        segments.extend(self._phone_cue_segments(words, tokens))
        if mode in {"standard", "strict"}:
            segments.extend(self._id_cue_segments(words, tokens))
        if mode == "strict":
            segments.extend(self._name_cue_segments(words, tokens))
            segments.extend(self._email_cue_segments(words, tokens))
            segments.extend(self._address_cue_segments(words, tokens))
            segments.extend(self._company_cue_segments(words, tokens))

        return segments

    def _spoken_email_segments(self, words: list[dict], tokens: list[str]) -> list[dict]:
        segments: list[dict] = []
        email_prefix = {"email", "e-mail", "mail"}
        stop_words = {
            "",
            "also",
            "and",
            "or",
            "my",
            "me",
            "at",
            "is",
            "the",
            "you",
            "can",
            "could",
            "please",
            "then",
            "phone",
            "number",
            "address",
            "employee",
            "company",
        }

        for index, token in enumerate(tokens):
            if token != "at":
                continue

            has_email_cue = any(candidate in email_prefix for candidate in tokens[max(0, index - 8):index])
            has_domain = self._looks_like_domain(tokens[index + 1:index + 4])
            if not has_email_cue or not has_domain:
                continue

            start_index = index - 1
            while start_index > 0 and tokens[start_index - 1] not in stop_words:
                start_index -= 1

            end_index = min(len(words), index + 2)
            while end_index < len(words) and (
                "." in words[end_index - 1]["word"]
                or tokens[end_index] in {"dot", "period", "com", "net", "org", "edu", "co"}
            ):
                end_index += 1

            self._append_window_segment(segments, words, start_index, end_index, "email_cue", "spoken email address")

        return segments

    def _phone_cue_segments(self, words: list[dict], tokens: list[str]) -> list[dict]:
        segments: list[dict] = []
        for index in range(max(0, len(tokens) - 1)):
            if (
                tokens[index] in {"phone", "mobile", "cell", "callback", "contact"}
                and self._near_token(tokens, index, {"number", "numbers", "is", "at"}, 4)
            ):
                start_index = self._skip_fillers(tokens, index + 2)
                end_index = self._end_before_next_cue(words, tokens, start_index, max_seconds=6.5)
                self._append_window_segment(segments, words, start_index, end_index, "phone_cue", "answer after phone number cue")
        return segments

    def _name_cue_segments(self, words: list[dict], tokens: list[str]) -> list[dict]:
        segments: list[dict] = []
        for index in range(len(tokens)):
            if tokens[index:index + 2] == ["last", "name"] and self._near_token(tokens, index, {"is"}, 4):
                start_index = self._skip_fillers(tokens, index + 2)
                end_index = min(len(words), start_index + 2)
                self._append_window_segment(segments, words, start_index, end_index, "name_cue", "answer after last name cue")

            if tokens[index] in {"name", "spelling"} and self._near_token(tokens, index, {"please"}, 8):
                start_index = self._find_after(tokens, index, {"alright", "all", "right", "its", "it's", "is"}, 14)
                start_index = self._skip_fillers(tokens, start_index)
                end_index = min(len(words), start_index + 2)
                self._append_window_segment(segments, words, start_index, end_index, "name_cue", "answer after name cue")
        return segments

    def _email_cue_segments(self, words: list[dict], tokens: list[str]) -> list[dict]:
        segments: list[dict] = []
        for index in range(max(0, len(tokens) - 1)):
            if tokens[index] == "email" and tokens[index + 1] in {"address", "addresses"}:
                at_index = self._find_token(tokens, index + 2, {"at"}, 45)
                if at_index == -1:
                    continue
                start_index = max(index + 2, at_index - 4)
                start_index = self._skip_fillers(tokens, start_index)
                end_index = min(len(words), at_index + 3)
                self._append_window_segment(segments, words, start_index, end_index, "email_cue", "answer after email address cue")
        return segments

    def _id_cue_segments(self, words: list[dict], tokens: list[str]) -> list[dict]:
        segments: list[dict] = []
        for index in range(max(0, len(tokens) - 1)):
            if tokens[index] in {"id", "barcode", "reference", "customer", "tracking", "transaction", "employee"} and self._near_token(tokens, index, {"number", "code", "is"}, 5):
                start_index = self._skip_fillers(tokens, index + 1)
                end_index = self._end_before_next_cue(words, tokens, start_index, max_seconds=5.0)
                if start_index >= len(words) or words[min(end_index - 1, len(words) - 1)]["end"] - words[start_index]["start"] < 1.0:
                    continue
                self._append_window_segment(segments, words, start_index, end_index, "id_cue", "answer after ID or barcode cue")
        return segments

    def _address_cue_segments(self, words: list[dict], tokens: list[str]) -> list[dict]:
        segments: list[dict] = []
        address_tokens = {"address", "office", "located", "location", "shipping", "delivery", "branch"}

        for index, token in enumerate(tokens):
            if token not in address_tokens:
                continue
            if not self._near_token(tokens, index, {"is", "at", "now"}, 6):
                continue

            start_index = self._find_after(tokens, index, {"is", "at", "now"}, 8)
            start_index = self._skip_fillers(tokens, start_index)
            end_index = self._end_before_next_cue(words, tokens, start_index, max_seconds=8.0)
            self._append_window_segment(segments, words, start_index, end_index, "address_cue", "answer after address cue")

        return segments

    def _company_cue_segments(self, words: list[dict], tokens: list[str]) -> list[dict]:
        segments: list[dict] = []
        for index, token in enumerate(tokens):
            if token not in {"company", "organization", "employer", "from"}:
                continue
            start_index = self._skip_fillers(tokens, index + 1)
            end_index = min(len(words), start_index + 4)
            self._append_window_segment(segments, words, start_index, end_index, "company_cue", "answer after company cue")

        return segments

    def _append_window_segment(
        self,
        segments: list[dict],
        words: list[dict],
        start_index: int,
        end_index: int,
        kind: str,
        text: str,
    ) -> None:
        if start_index < 0 or start_index >= len(words) or end_index <= start_index:
            return

        start = max(0, words[start_index]["start"] - 0.05)
        end = words[min(end_index - 1, len(words) - 1)]["end"] + 0.08
        if end - start < 0.2:
            return

        segments.append({"kind": kind, "text": text, "start": start, "end": end})

    def _skip_fillers(self, tokens: list[str], index: int) -> int:
        fillers = {
            "",
            "please",
            "sure",
            "alright",
            "all",
            "right",
            "okay",
            "ok",
            "its",
            "it's",
            "is",
            "it",
            "the",
            "my",
            "actually",
        }
        while index < len(tokens) and tokens[index] in fillers:
            index += 1
        return index

    def _find_after(self, tokens: list[str], index: int, anchors: set[str], max_words: int) -> int:
        limit = min(len(tokens), index + max_words)
        for cursor in range(index + 1, limit):
            if tokens[cursor] in anchors:
                return cursor + 1
        return index + 1

    def _find_token(self, tokens: list[str], index: int, targets: set[str], max_words: int) -> int:
        limit = min(len(tokens), index + max_words)
        for cursor in range(index, limit):
            if tokens[cursor] in targets:
                return cursor
        return -1

    def _looks_like_domain(self, tokens: list[str]) -> bool:
        joined = " ".join(tokens)
        return bool(
            re.search(r"\b[a-z0-9-]+\.(com|net|org|edu|co)\b", joined)
            or re.search(r"\b[a-z0-9-]+\s+(dot|period)\s+(com|net|org|edu|co)\b", joined)
        )

    def _near_token(self, tokens: list[str], index: int, targets: set[str], distance: int) -> bool:
        return any(token in targets for token in tokens[index:index + distance + 1])

    def _end_before_next_cue(self, words: list[dict], tokens: list[str], start_index: int, max_seconds: float) -> int:
        if start_index >= len(words):
            return start_index

        cue_words = {
            "phone",
            "email",
            "name",
            "address",
            "barcode",
            "tracking",
            "transaction",
            "employee",
            "appointment",
            "thank",
            "thanks",
            "alright",
        }
        start_time = words[start_index]["start"]
        cursor = start_index

        while cursor < len(words) and words[cursor]["end"] - start_time <= max_seconds:
            if cursor > start_index and tokens[cursor] in cue_words:
                break
            cursor += 1

        return max(start_index + 1, cursor)

    def _clean_token(self, token: str) -> str:
        token = token.strip().lower()
        token = token.replace("’", "'")
        return re.sub(r"^[^a-z0-9']+|[^a-z0-9']+$", "", token)

    def _flatten_words(self, transcription: dict) -> list[dict]:
        transcript = transcription.get("text", "")
        cursor = 0
        flattened: list[dict] = []

        for segment in transcription.get("segments", []):
            for word_info in segment.get("words", []):
                spoken = word_info.get("word", "").strip()
                if not spoken:
                    continue

                found_at = transcript.lower().find(spoken.lower(), cursor)
                if found_at == -1:
                    found_at = cursor

                flattened.append(
                    {
                        "word": spoken,
                        "start": float(word_info.get("start", 0)),
                        "end": float(word_info.get("end", 0)),
                        "start_char": found_at,
                        "end_char": found_at + len(spoken),
                    }
                )
                cursor = found_at + len(spoken)

        return flattened

    def _merge_segments(self, segments: list[dict]) -> list[dict]:
        if not segments:
            return []

        sorted_segments = sorted(segments, key=lambda item: item["start"])
        merged = [sorted_segments[0]]

        for segment in sorted_segments[1:]:
            previous = merged[-1]
            if segment["start"] <= previous["end"] + 0.12:
                previous["end"] = max(previous["end"], segment["end"])
                previous["text"] = f"{previous['text']} {segment['text']}"
                previous["kind"] = f"{previous['kind']}, {segment['kind']}"
            else:
                merged.append(segment)

        return merged

    def _redact_audio(self, input_path: str, output_path: str, segments: list[dict], replacement: str) -> None:
        extension = os.path.splitext(input_path.lower())[1]
        if extension == ".mp3":
            audio = AudioSegment.from_file(input_path, format="mp3", codec="mp3")
        else:
            audio = AudioSegment.from_file(input_path)

        for segment in sorted(segments, key=lambda item: item["start"], reverse=True):
            start_ms = max(0, int(segment["start"] * 1000))
            end_ms = min(len(audio), int(segment["end"] * 1000))
            duration_ms = max(1, end_ms - start_ms)
            patch = self._replacement_audio(duration_ms, replacement)
            audio = audio[:start_ms] + patch + audio[end_ms:]

        audio.export(output_path, format="mp3")

    def _replacement_audio(self, duration_ms: int, replacement: str) -> AudioSegment:
        if replacement == "mute":
            return AudioSegment.silent(duration=duration_ms)
        tone = Sine(880).to_audio_segment(duration=duration_ms)
        return tone.apply_gain(-12)

import speech_recognition as sr
import re
import tempfile
import os
import io
from pydub import AudioSegment
from pydub.effects import normalize
from django.utils import timezone
from .models import SteelPlate
import logging

logger = logging.getLogger(__name__)

class VoiceProcessor:
    def __init__(self):
        # Initialize speech recognition with PocketSphinx (offline)
        self.recognizer = sr.Recognizer()
        
        # Optimized settings for better offline recognition
        self.recognizer.energy_threshold = 2000  # Lower threshold for better sensitivity
        self.recognizer.dynamic_energy_threshold = True
        self.recognizer.dynamic_energy_adjustment_damping = 0.1  # More aggressive adjustment
        self.recognizer.dynamic_energy_ratio = 1.2  # Less conservative
        self.recognizer.pause_threshold = 0.6  # Shorter pause
        self.recognizer.operation_timeout = 10  # Longer timeout
        self.recognizer.phrase_threshold = 0.2  # Lower phrase threshold
        self.recognizer.non_speaking_duration = 0.4  # Shorter non-speaking duration

    def process_voice_command(self, audio_file):
        """Process voice command from audio file using offline recognition with enhanced processing"""
        try:
            # Reset file pointer to beginning
            audio_file.seek(0)
            audio_data = audio_file.read()
            
            if len(audio_data) < 1000:  # Less than 1KB probably means no audio
                return {
                    'success': False,
                    'error': 'Audio file too small or empty. Please record for at least 2 seconds.'
                }
            
            logger.info(f"Processing audio file of size: {len(audio_data)} bytes")
            
            # Create temporary files
            temp_original = None
            temp_wav = None
            
            try:
                # Create temporary file for original audio
                with tempfile.NamedTemporaryFile(delete=False, suffix='.webm') as temp_file:
                    temp_file.write(audio_data)
                    temp_original = temp_file.name
                
                # Process audio with enhanced settings
                processed_wav = self._process_audio_for_recognition(temp_original)
                
                if not processed_wav:
                    return {
                        'success': False,
                        'error': 'Failed to process audio. Please try recording again with clearer speech.'
                    }
                
                # Perform speech recognition
                recognition_result = self._perform_speech_recognition(processed_wav)
                
                if not recognition_result['success']:
                    return recognition_result
                
                text = recognition_result['text']
                logger.info(f"Recognized text: '{text}'")
                
                # Parse the command
                result = self.parse_command(text)
                result['recognized_text'] = text  # Include the recognized text in response
                
                return result
                
            finally:
                # Clean up temporary files
                for temp_file in [temp_original, temp_wav]:
                    if temp_file and os.path.exists(temp_file):
                        try:
                            os.unlink(temp_file)
                        except Exception as e:
                            logger.warning(f"Failed to delete temp file {temp_file}: {e}")
            
        except Exception as e:
            logger.error(f"Voice processing error: {str(e)}")
            return {
                'success': False,
                'error': f'Audio processing failed: {str(e)}. Please try recording again.'
            }
    
    def _process_audio_for_recognition(self, audio_path):
        """Process audio file to optimize it for speech recognition"""
        try:
            # Try different formats and load the audio
            audio = None
            formats_to_try = ['webm', 'mp4', 'ogg', 'wav', 'mp3']
            
            for fmt in formats_to_try:
                try:
                    audio = AudioSegment.from_file(audio_path, format=fmt)
                    logger.info(f"Successfully loaded audio as {fmt}")
                    break
                except Exception as e:
                    logger.debug(f"Failed to load as {fmt}: {e}")
                    continue
            
            if audio is None:
                # Last resort - try without specifying format
                try:
                    audio = AudioSegment.from_file(audio_path)
                    logger.info("Successfully loaded audio without format specification")
                except Exception as e:
                    logger.error(f"Failed to load audio in any format: {e}")
                    return None
            
            # Audio processing for better recognition
            logger.info(f"Original audio: {len(audio)}ms, {audio.frame_rate}Hz, {audio.channels} channels")
            
            # Convert to mono if stereo
            if audio.channels > 1:
                audio = audio.set_channels(1)
                logger.info("Converted to mono")
            
            # Normalize audio levels
            audio = normalize(audio)
            logger.info("Audio normalized")
            
            # Optimize sample rate for speech recognition
            target_sample_rate = 16000
            if audio.frame_rate != target_sample_rate:
                audio = audio.set_frame_rate(target_sample_rate)
                logger.info(f"Sample rate changed to {target_sample_rate}Hz")
            
            # Set bit depth to 16-bit
            audio = audio.set_sample_width(2)
            
            # Apply noise reduction by trimming silence
            # Remove silence from beginning and end
            audio = audio.strip_silence(silence_thresh=-40, silence_len=500)
            
            # Ensure minimum length
            if len(audio) < 500:  # Less than 0.5 seconds
                logger.warning("Audio too short after processing")
                return None
            
            # Apply slight amplification if audio is too quiet
            if audio.max_possible_amplitude > 0:
                current_amplitude = audio.rms
                if current_amplitude < 1000:  # Audio seems quiet
                    boost = min(3000 / current_amplitude, 3.0)  # Max 3x boost
                    audio = audio + (20 * boost)  # Boost in dB
                    logger.info(f"Audio boosted by factor {boost}")
            
            # Create output WAV file
            output_path = audio_path.replace('.webm', '_processed.wav')
            audio.export(output_path, format="wav", parameters=["-ar", "16000", "-ac", "1"])
            logger.info(f"Processed audio saved: {len(audio)}ms")
            
            return output_path
            
        except Exception as e:
            logger.error(f"Audio processing error: {e}")
            return None
    
    def _perform_speech_recognition(self, wav_path):
        """Perform speech recognition on processed WAV file"""
        try:
            with sr.AudioFile(wav_path) as source:
                # Adjust for ambient noise
                self.recognizer.adjust_for_ambient_noise(source, duration=0.3)
                audio_data = self.recognizer.record(source)
                
                logger.info("Audio data recorded for recognition")
            
            # Try multiple recognition attempts with different settings
            recognition_attempts = [
                # Attempt 1: PocketSphinx offline (primary)
                {
                    'method': 'sphinx',
                    'func': self.recognizer.recognize_sphinx,
                    'kwargs': {}
                },
                # Attempt 2: PocketSphinx with keyword hints
                {
                    'method': 'sphinx_with_keywords',
                    'func': self.recognizer.recognize_sphinx,
                    'kwargs': {
                        'keyword_entries': [
                            ('gh', 1.0),
                            ('show', 1.0),
                            ('move', 1.0),
                            ('plate', 1.0),
                            ('from', 1.0),
                            ('to', 1.0)
                        ]
                    }
                }
            ]
            
            for attempt in recognition_attempts:
                try:
                    logger.info(f"Trying recognition method: {attempt['method']}")
                    text = attempt['func'](audio_data, **attempt['kwargs'])
                    
                    if text and len(text.strip()) > 0:
                        text = text.strip().lower()
                        logger.info(f"Recognition successful with {attempt['method']}: '{text}'")
                        return {
                            'success': True,
                            'text': text,
                            'method': attempt['method']
                        }
                    
                except sr.UnknownValueError:
                    logger.warning(f"No speech detected with {attempt['method']}")
                    continue
                except sr.RequestError as e:
                    logger.error(f"Recognition error with {attempt['method']}: {e}")
                    continue
                except Exception as e:
                    logger.error(f"Unexpected error with {attempt['method']}: {e}")
                    continue
            
            # If all attempts failed
            return {
                'success': False,
                'error': 'Could not understand the audio. Please speak clearly and try again. Make sure to speak loudly and distinctly.'
            }
            
        except Exception as e:
            logger.error(f"Speech recognition error: {e}")
            return {
                'success': False,
                'error': f'Speech recognition failed: {str(e)}'
            }
    
    def parse_command(self, text):
        """Parse voice command text with full location codes and database validation"""
        try:
            logger.info(f"Parsing command: '{text}'")
            
            # Clean up the text
            text = re.sub(r'\s+', ' ', text.strip())
            text = re.sub(r'\b(um|uh|er|ah|the|a|an)\b', '', text)
            text = text.strip()
            
            # Normalize GH references
            text = text.replace('g h', 'gh')
            text = text.replace('g.h.', 'gh')
            text = text.replace('gh.', 'gh')
            text = text.replace('g h', 'gh')
            
            # Get available locations from database for validation
            available_locations = set(SteelPlate.objects.values_list('yd_loc_cd', flat=True).distinct())
            logger.info(f"Available locations in DB: {available_locations}")
            
            # Pattern 1: Show/Display location - "show GH055G1"
            show_patterns = [
                r'(?:show|display|get|view|find)\s+gh\s*(\d{3})\s*([a-z]\d)',
                r'gh\s*(\d{3})\s*([a-z]\d)',  # Just the location
                r'location\s+gh\s*(\d{3})\s*([a-z]\d)'
            ]
            
            for pattern in show_patterns:
                match = re.search(pattern, text)
                if match:
                    number, suffix = match.groups()
                    location_code = f'GH{number}{suffix.upper()}'
                    
                    # Validate location exists in database
                    if location_code not in available_locations:
                        return {
                            'success': False,
                            'error': f'Location {location_code} not found in database. Available locations: {", ".join(sorted(available_locations))}'
                        }
                    
                    return self.show_location_plates(number, suffix.upper(), text)
            
            # Pattern 2: Move single plate - "move plate [plate_no] from GH055G1 to GH057H2"
            move_single_patterns = [
                r'move\s+plate\s+(\w+)\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)',
                r'transfer\s+plate\s+(\w+)\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)',
                r'move\s+(\w+)\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)',
                r'shift\s+plate\s+(\w+)\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)'
            ]
            
            for pattern in move_single_patterns:
                match = re.search(pattern, text)
                if match:
                    plate_no, from_num, from_suffix, to_num, to_suffix = match.groups()
                    from_location = f'GH{from_num}{from_suffix.upper()}'
                    to_location = f'GH{to_num}{to_suffix.upper()}'
                    
                    # Validate both locations exist
                    if from_location not in available_locations:
                        return {
                            'success': False,
                            'error': f'Source location {from_location} not found in database'
                        }
                    
                    if to_location not in available_locations:
                        return {
                            'success': False,
                            'error': f'Destination location {to_location} not found in database'
                        }
                    
                    return self.move_single_plate(plate_no.upper(), from_location, to_location, text)
            
            # Pattern 3: Move multiple plates - "move 2 plates from GH055G1 to GH057H2"
            move_multiple_patterns = [
                r'move\s+(\d+)\s+plates?\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)',
                r'move\s+top\s+(\d+)\s+plates?\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)',
                r'transfer\s+(\d+)\s+plates?\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)',
                r'shift\s+(\d+)\s+plates?\s+from\s+gh\s*(\d{3})\s*([a-z]\d)\s+to\s+gh\s*(\d{3})\s*([a-z]\d)'
            ]
            
            for pattern in move_multiple_patterns:
                match = re.search(pattern, text)
                if match:
                    count, from_num, from_suffix, to_num, to_suffix = match.groups()
                    from_location = f'GH{from_num}{from_suffix.upper()}'
                    to_location = f'GH{to_num}{to_suffix.upper()}'
                    
                    # Validate both locations exist
                    if from_location not in available_locations:
                        return {
                            'success': False,
                            'error': f'Source location {from_location} not found in database'
                        }
                    
                    if to_location not in available_locations:
                        return {
                            'success': False,
                            'error': f'Destination location {to_location} not found in database'
                        }
                    
                    return self.move_top_plates(int(count), from_location, to_location, text)
            
            # If no patterns matched, provide helpful error message
            available_list = ", ".join(sorted(available_locations)[:5])  # Show first 5
            more_count = max(0, len(available_locations) - 5)
            more_text = f" and {more_count} more" if more_count > 0 else ""
            
            return {
                'success': False,
                'error': f'Command not recognized: "{text}". Try: "Show {list(available_locations)[0] if available_locations else "GH055G1"}", "Move plate 509 from LOC1 to LOC2", or "Move 2 plates from LOC1 to LOC2". Available locations: {available_list}{more_text}'
            }
            
        except Exception as e:
            logger.error(f"Command parsing error: {e}")
            return {
                'success': False,
                'error': f'Command parsing failed: {str(e)}'
            }
    
    def show_location_plates(self, number, suffix, original_command):
        """Show plates for a specific location"""
        try:
            location_code = f'GH{number}{suffix}'
            plates = SteelPlate.get_plates_by_location(location_code)
            
            # Convert plates to list of dictionaries
            plates_data = []
            for plate in plates:
                plates_data.append({
                    'child_plate_no': plate.child_plate_no,
                    'child_plate_thk': float(plate.child_plate_thk),
                    'child_plate_wth': float(plate.child_plate_wth),
                    'child_plate_lth': float(plate.child_plate_lth),
                    'yd_loc_cd': plate.yd_loc_cd,
                    'spec_cd': plate.spec_cd,
                    'cur_track_update_dtm': plate.cur_track_update_dtm,
                    'dest_cd': plate.dest_cd,
                    'layer_in_piler': plate.layer_in_piler,
                })
            
            if plates_data:
                return {
                    'success': True,
                    'message': f'Found {len(plates_data)} plates in location {location_code}',
                    'command': original_command,
                    'action': 'show_location',
                    'location': location_code,
                    'plates': plates_data
                }
            else:
                return {
                    'success': True,
                    'message': f'No plates found in location {location_code}',
                    'command': original_command,
                    'action': 'show_location',
                    'location': location_code,
                    'plates': []
                }
                
        except Exception as e:
            logger.error(f"Show location error: {e}")
            return {
                'success': False,
                'error': f'Failed to get plates for location: {str(e)}'
            }
    
    def move_single_plate(self, plate_no, from_loc, to_loc, original_command):
        """Move a single plate"""
        try:
            plate = SteelPlate.objects.get(child_plate_no=plate_no)
            
            if plate.yd_loc_cd != from_loc:
                return {
                    'success': False,
                    'error': f'Plate {plate_no} is not in location {from_loc}. Current location: {plate.yd_loc_cd}'
                }
            
            old_location = plate.yd_loc_cd
            plate.move_to_location(to_loc)
            
            return {
                'success': True,
                'message': f'Successfully moved plate {plate_no} from {old_location} to {to_loc}',
                'command': original_command,
                'action': 'move_plate'
            }
            
        except SteelPlate.DoesNotExist:
            return {
                'success': False,
                'error': f'Plate {plate_no} not found in database'
            }
        except Exception as e:
            logger.error(f"Move single plate error: {e}")
            return {
                'success': False,
                'error': f'Failed to move plate: {str(e)}'
            }
    
    def move_top_plates(self, count, from_loc, to_loc, original_command):
        """Move top N plates from one location to another"""
        try:
            # Get top plates from source location (highest layer numbers first)
            plates = SteelPlate.objects.filter(yd_loc_cd=from_loc).order_by('-layer_in_piler')[:count]
            
            if not plates:
                return {
                    'success': False,
                    'error': f'No plates found in location {from_loc}'
                }
            
            if len(plates) < count:
                return {
                    'success': False,
                    'error': f'Only {len(plates)} plates available in {from_loc}, but {count} requested'
                }
            
            moved_plates = []
            for plate in plates:
                old_location = plate.yd_loc_cd
                plate.move_to_location(to_loc)
                moved_plates.append(plate.child_plate_no)
            
            return {
                'success': True,
                'message': f'Successfully moved {count} plates from {from_loc} to {to_loc}: {", ".join(moved_plates)}',
                'command': original_command,
                'action': 'move_plates'
            }
            
        except Exception as e:
            logger.error(f"Move multiple plates error: {e}")
            return {
                'success': False,
                'error': f'Failed to move plates: {str(e)}'
            }


# Web Speech API processor for online recognition
class WebSpeechProcessor:
    """Process commands from Web Speech API with database validation"""
    
    @staticmethod
    def process_text_command(text):
        """Process a text command that was recognized by Web Speech API"""
        processor = VoiceProcessor()
        return processor.parse_command(text.lower().strip())
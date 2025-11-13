# plates/views.py
from django.shortcuts import render, get_object_or_404
from django.http import JsonResponse
from django.contrib import messages
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from django.db import transaction
import json
import logging

from .models import SteelPlate
from .voice_processor import VoiceProcessor, WebSpeechProcessor

logger = logging.getLogger(__name__)

def location_select(request):
    """Main page with location selector and plate display"""
    # Get dropdown options
    odd_numbers = SteelPlate.get_available_odd_numbers()
    suffixes = SteelPlate.get_available_suffixes()
    
    # Get all locations for move operations
    all_locations = SteelPlate.objects.values_list('yd_loc_cd', flat=True).distinct().order_by('yd_loc_cd')
    
    context = {
        'odd_numbers': odd_numbers,
        'suffixes': suffixes,
        'all_locations': all_locations,
    }
    
    return render(request, 'plates/location_select.html', context)

@csrf_exempt
@require_http_methods(["POST"])
def get_plates_by_location(request):
    """AJAX endpoint to get plates for a specific location"""
    try:
        data = json.loads(request.body)
        odd_number = data.get('odd_number')
        suffix = data.get('suffix')
        
        if not odd_number or not suffix:
            return JsonResponse({'error': 'Missing location parameters'}, status=400)
        
        # Build location code
        location_code = SteelPlate.build_location_code(int(odd_number), suffix)
        
        # Get plates for this location
        plates = SteelPlate.get_plates_by_location(location_code)
        
        # Convert to list of dictionaries for JSON response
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
        
        return JsonResponse({
            'success': True,
            'location': location_code,
            'plates': plates_data,
            'count': len(plates_data)
        })
        
    except Exception as e:
        logger.error(f"Get plates error: {str(e)}")
        return JsonResponse({'error': 'Failed to get plates'}, status=500)

@csrf_exempt
@require_http_methods(["POST"])
def voice_command(request):
    """Process voice commands from uploaded audio file"""
    try:
        if 'audio' not in request.FILES:
            return JsonResponse({'error': 'No audio file provided'}, status=400)
        
        audio_file = request.FILES['audio']
        processor = VoiceProcessor()
        
        # Process the voice command
        result = processor.process_voice_command(audio_file)
        
        if result['success']:
            return JsonResponse({
                'success': True,
                'message': result['message'],
                'command': result['command'],
                'action': result.get('action'),
                'location': result.get('location'),
                'plates': result.get('plates', [])
            })
        else:
            return JsonResponse({
                'success': False,
                'error': result['error']
            })
            
    except Exception as e:
        logger.error(f"Voice command processing error: {str(e)}")
        return JsonResponse({'error': 'Failed to process voice command'}, status=500)

@csrf_exempt
@require_http_methods(["POST"])
def web_speech_command(request):
    """Process voice commands from Web Speech API (text input)"""
    try:
        data = json.loads(request.body)
        text = data.get('text', '').strip()
        
        if not text:
            return JsonResponse({'error': 'No text provided'}, status=400)
        
        # Process the text command
        result = WebSpeechProcessor.process_text_command(text)
        
        if result['success']:
            return JsonResponse({
                'success': True,
                'message': result['message'],
                'command': text,
                'action': result.get('action'),
                'location': result.get('location'),
                'plates': result.get('plates', [])
            })
        else:
            return JsonResponse({
                'success': False,
                'error': result['error']
            })
            
    except Exception as e:
        logger.error(f"Web speech command processing error: {str(e)}")
        return JsonResponse({'error': 'Failed to process speech command'}, status=500)

@csrf_exempt
@require_http_methods(["POST"])
def move_plate(request):
    """Move single plate via GUI form"""
    try:
        data = json.loads(request.body)
        plate_no = data.get('plate_no')
        from_location = data.get('from_location')
        to_location = data.get('to_location')
        
        if not all([plate_no, from_location, to_location]):
            return JsonResponse({'error': 'Missing required parameters'}, status=400)
        
        if from_location == to_location:
            return JsonResponse({'error': 'Source and destination locations cannot be the same'}, status=400)
        
        plate = get_object_or_404(SteelPlate, child_plate_no=plate_no)
        
        if plate.yd_loc_cd != from_location:
            return JsonResponse({'error': f'Plate {plate_no} not in specified source location {from_location}. Current location: {plate.yd_loc_cd}'}, status=400)
        
        plate.move_to_location(to_location)
        
        return JsonResponse({
            'success': True,
            'message': f'Plate {plate_no} moved from {from_location} to {to_location}',
            'action': 'move_plate'
        })
        
    except Exception as e:
        logger.error(f"Move plate error: {str(e)}")
        return JsonResponse({'error': f'Failed to move plate: {str(e)}'}, status=500)

@csrf_exempt
@require_http_methods(["POST"])
def bulk_move_plates(request):
    """Move multiple plates at once"""
    try:
        data = json.loads(request.body)
        plate_numbers = data.get('plate_numbers', [])
        from_location = data.get('from_location')
        to_location = data.get('to_location')
        
        if not all([plate_numbers, from_location, to_location]):
            return JsonResponse({'error': 'Missing required parameters'}, status=400)
        
        if from_location == to_location:
            return JsonResponse({'error': 'Source and destination locations cannot be the same'}, status=400)
        
        if not isinstance(plate_numbers, list) or len(plate_numbers) == 0:
            return JsonResponse({'error': 'No plates specified for move operation'}, status=400)
        
        moved_plates = []
        failed_plates = []
        
        # Use database transaction for consistency
        with transaction.atomic():
            for plate_no in plate_numbers:
                try:
                    plate = SteelPlate.objects.get(child_plate_no=plate_no)
                    
                    if plate.yd_loc_cd != from_location:
                        failed_plates.append({
                            'plate': plate_no,
                            'reason': f'Not in source location {from_location} (currently in {plate.yd_loc_cd})'
                        })
                        continue
                    
                    # Move the plate
                    plate.move_to_location(to_location)
                    moved_plates.append(plate_no)
                    
                except SteelPlate.DoesNotExist:
                    failed_plates.append({
                        'plate': plate_no,
                        'reason': 'Plate not found in database'
                    })
                except Exception as e:
                    failed_plates.append({
                        'plate': plate_no,
                        'reason': str(e)
                    })
        
        # Prepare response
        if moved_plates and not failed_plates:
            # All plates moved successfully
            return JsonResponse({
                'success': True,
                'message': f'Successfully moved {len(moved_plates)} plates from {from_location} to {to_location}',
                'moved_count': len(moved_plates),
                'moved_plates': moved_plates,
                'action': 'bulk_move'
            })
        elif moved_plates and failed_plates:
            # Some plates moved, some failed
            return JsonResponse({
                'success': True,
                'message': f'Moved {len(moved_plates)} plates successfully. {len(failed_plates)} plates failed to move.',
                'moved_count': len(moved_plates),
                'moved_plates': moved_plates,
                'failed_plates': failed_plates,
                'action': 'bulk_move_partial'
            })
        else:
            # No plates moved
            error_details = '; '.join([f"{fp['plate']}: {fp['reason']}" for fp in failed_plates])
            return JsonResponse({
                'error': f'Failed to move any plates. Details: {error_details}'
            }, status=400)
        
    except Exception as e:
        logger.error(f"Bulk move error: {str(e)}")
        return JsonResponse({'error': f'Failed to move plates: {str(e)}'}, status=500)
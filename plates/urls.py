# plates/urls.py
from django.urls import path
from . import views

app_name = 'plates'

urlpatterns = [
    path('', views.location_select, name='location_select'),
    path('get-plates/', views.get_plates_by_location, name='get_plates_by_location'),
    path('voice-command/', views.voice_command, name='voice_command'),
    path('web-speech-command/', views.web_speech_command, name='web_speech_command'),
    path('move-plate/', views.move_plate, name='move_plate'),
    path('bulk-move-plates/', views.bulk_move_plates, name='bulk_move_plates'),
]
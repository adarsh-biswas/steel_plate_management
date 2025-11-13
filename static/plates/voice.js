// plates/static/plates/voice.js
class VoiceRecorder {
    constructor() {
        this.mediaRecorder = null;
        this.audioChunks = [];
        this.isRecording = false;
        
        // Web Speech API with improved settings
        this.recognition = null;
        this.isWebSpeechSupported = 'webkitSpeechRecognition' in window || 'SpeechRecognition' in window;
        
        this.startBtn = document.getElementById('startRecording');
        this.stopBtn = document.getElementById('stopRecording');
        this.webSpeechBtn = document.getElementById('webSpeechRecording');
        this.status = document.getElementById('recordingStatus');
        
        if (this.startBtn && this.stopBtn) {
            this.initializeEventListeners();
        }
        
        if (this.isWebSpeechSupported) {
            this.initializeWebSpeech();
        } else {
            console.warn('Web Speech API not supported in this browser');
            if (this.webSpeechBtn) {
                this.webSpeechBtn.style.display = 'none';
            }
        }
    }
    
    initializeEventListeners() {
        this.startBtn.addEventListener('click', () => this.startRecording());
        this.stopBtn.addEventListener('click', () => this.stopRecording());
        
        if (this.webSpeechBtn && this.isWebSpeechSupported) {
            this.webSpeechBtn.addEventListener('click', () => this.startWebSpeech());
        }
    }
    
    initializeWebSpeech() {
        if (!this.isWebSpeechSupported) return;
        
        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        
        try {
            this.recognition = new SpeechRecognition();
            
            // Configure recognition settings
            this.recognition.continuous = false;
            this.recognition.interimResults = false;
            this.recognition.lang = 'en-US';
            this.recognition.maxAlternatives = 3;
            
            // Event handlers
            this.recognition.onstart = () => {
                this.updateStatus('🎤 Listening... Say commands like "Show GH055G1" or "Move plate 803 from GH055G1 to GH057H2"', 'primary');
                this.setWebSpeechButtonState(true, '<i class="fas fa-spinner fa-spin"></i> Listening...');
            };
            
            this.recognition.onresult = (event) => {
                let transcript = '';
                let confidence = 0;
                
                // Get the best result
                for (let i = 0; i < event.results.length; i++) {
                    if (event.results[i].isFinal) {
                        transcript = event.results[i][0].transcript;
                        confidence = event.results[i][0].confidence;
                        break;
                    }
                }
                
                if (transcript) {
                    this.updateStatus(`Processing: "${transcript}" (${Math.round(confidence * 100)}% confidence)`, 'info');
                    this.processWebSpeechResult(transcript);
                } else {
                    this.updateStatus('No speech detected. Please try again.', 'warning');
                    this.resetWebSpeechButton();
                }
            };
            
            this.recognition.onerror = (event) => {
                let errorMsg = 'Speech recognition error';
                
                switch(event.error) {
                    case 'no-speech':
                        errorMsg = 'No speech detected. Please try speaking more clearly.';
                        break;
                    case 'audio-capture':
                        errorMsg = 'Microphone not accessible. Please check your microphone settings.';
                        break;
                    case 'not-allowed':
                        errorMsg = 'Microphone access denied. Please allow microphone access and try again.';
                        break;
                    case 'network':
                        errorMsg = 'Network error. Please check your internet connection.';
                        break;
                    case 'aborted':
                        errorMsg = 'Speech recognition was aborted.';
                        break;
                    case 'language-not-supported':
                        errorMsg = 'Language not supported.';
                        break;
                    default:
                        errorMsg = `Speech recognition error: ${event.error}`;
                }
                
                this.updateStatus(`❌ ${errorMsg}`, 'danger');
                this.resetWebSpeechButton();
            };
            
            this.recognition.onend = () => {
                this.resetWebSpeechButton();
            };
            
        } catch (error) {
            console.error('Error initializing Web Speech API:', error);
            this.isWebSpeechSupported = false;
            if (this.webSpeechBtn) {
                this.webSpeechBtn.style.display = 'none';
            }
        }
    }
    
    startWebSpeech() {
        if (!this.recognition || !this.isWebSpeechSupported) {
            this.updateStatus('Web Speech API not available. Please use the Record & Upload option.', 'warning');
            return;
        }
        
        try {
            this.recognition.start();
        } catch (error) {
            console.error('Error starting speech recognition:', error);
            this.updateStatus('Failed to start speech recognition. Please try again.', 'danger');
            this.resetWebSpeechButton();
        }
    }
    
    setWebSpeechButtonState(disabled, html) {
        if (this.webSpeechBtn) {
            this.webSpeechBtn.disabled = disabled;
            this.webSpeechBtn.innerHTML = html;
        }
    }
    
    resetWebSpeechButton() {
        this.setWebSpeechButtonState(false, '<i class="fas fa-microphone"></i> Quick Voice Command');
    }
    
    updateStatus(message, type) {
        if (this.status) {
            this.status.innerHTML = `<span class="text-${type}">${message}</span>`;
        }
    }
    
    async processWebSpeechResult(text) {
        try {
            const response = await fetch('/web-speech-command/', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': this.getCSRFToken()
                },
                body: JSON.stringify({ text: text })
            });
            
            const result = await response.json();
            
            if (result.success) {
                this.updateStatus(`✅ ${result.message}`, 'success');
                
                // Handle different types of responses
                if (result.action === 'show_location') {
                    // Display location plates
                    if (typeof window.handleVoiceResponse === 'function') {
                        window.handleVoiceResponse(result);
                    }
                } else if (result.action === 'move_plate' || result.action === 'move_plates') {
                    // Refresh current display if showing plates
                    this.refreshCurrentDisplay();
                }
                
            } else {
                this.updateStatus(`❌ ${result.error}`, 'danger');
            }
            
        } catch (error) {
            console.error('Error processing web speech command:', error);
            this.updateStatus('❌ Error processing voice command. Please try again.', 'danger');
        }
    }
    
    async startRecording() {
        try {
            // Check for microphone permissions first
            const permissionStatus = await navigator.permissions.query({ name: 'microphone' });
            if (permissionStatus.state === 'denied') {
                this.updateStatus('Microphone access denied. Please enable microphone access in your browser settings.', 'danger');
                return;
            }
            
            // Request audio with optimized constraints
            const constraints = {
                audio: {
                    sampleRate: 16000,
                    channelCount: 1,
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true
                }
            };
            
            const stream = await navigator.mediaRecorder.getUserMedia(constraints);
            
            // Determine best MIME type
            let mimeType = this.getBestMimeType();
            
            this.mediaRecorder = new MediaRecorder(stream, { mimeType: mimeType });
            this.audioChunks = [];
            
            this.mediaRecorder.ondataavailable = (event) => {
                if (event.data.size > 0) {
                    this.audioChunks.push(event.data);
                }
            };
            
            this.mediaRecorder.onstop = () => {
                this.processRecording();
                // Stop all tracks to release the microphone
                stream.getTracks().forEach(track => track.stop());
            };
            
            this.mediaRecorder.onerror = (event) => {
                console.error('MediaRecorder error:', event.error);
                this.updateStatus('Recording error occurred. Please try again.', 'danger');
                this.resetRecordingButtons();
            };
            
            // Start recording
            this.mediaRecorder.start(250); // Record in 250ms chunks
            this.isRecording = true;
            
            // Update UI
            this.startBtn.disabled = true;
            this.stopBtn.disabled = false;
            this.startBtn.classList.add('recording');
            this.updateStatus('🔴 Recording... Say commands like "Show GH055G1" or move commands', 'danger');
            
        } catch (error) {
            console.error('Error accessing microphone:', error);
            let errorMessage = 'Could not access microphone. ';
            
            if (error.name === 'NotAllowedError') {
                errorMessage += 'Please allow microphone access and try again.';
            } else if (error.name === 'NotFoundError') {
                errorMessage += 'No microphone found. Please check your microphone connection.';
            } else if (error.name === 'NotReadableError') {
                errorMessage += 'Microphone is already in use by another application.';
            } else {
                errorMessage += 'Please check your microphone settings and try again.';
            }
            
            this.updateStatus(errorMessage, 'danger');
            this.resetRecordingButtons();
        }
    }
    
    stopRecording() {
        if (this.mediaRecorder && this.isRecording) {
            try {
                this.mediaRecorder.stop();
                this.isRecording = false;
                this.updateStatus('⏹️ Processing audio... Please wait.', 'info');
                this.resetRecordingButtons();
            } catch (error) {
                console.error('Error stopping recording:', error);
                this.updateStatus('Error stopping recording. Please try again.', 'danger');
                this.resetRecordingButtons();
            }
        }
    }
    
    resetRecordingButtons() {
        this.startBtn.disabled = false;
        this.stopBtn.disabled = true;
        this.startBtn.classList.remove('recording');
    }
    
    getBestMimeType() {
        const types = [
            'audio/webm;codecs=opus',
            'audio/webm',
            'audio/mp4',
            'audio/ogg;codecs=opus',
            'audio/wav'
        ];
        
        for (let type of types) {
            if (MediaRecorder.isTypeSupported(type)) {
                return type;
            }
        }
        
        return 'audio/webm'; // fallback
    }
    
    async processRecording() {
        try {
            if (this.audioChunks.length === 0) {
                this.updateStatus('❌ No audio recorded. Please try again.', 'danger');
                return;
            }
            
            const audioBlob = new Blob(this.audioChunks, { type: this.mediaRecorder.mimeType });
            console.log(`Audio blob created: ${audioBlob.size} bytes, type: ${audioBlob.type}`);
            
            // Validate audio blob
            if (audioBlob.size < 1000) { // Less than 1KB probably means no audio
                this.updateStatus('❌ Recording too short or empty. Please try speaking longer.', 'warning');
                return;
            }
            
            const formData = new FormData();
            formData.append('audio', audioBlob, 'voice_command.webm');
            
            this.updateStatus('📤 Uploading and processing audio...', 'info');
            
            const response = await fetch('/voice-command/', {
                method: 'POST',
                headers: {
                    'X-CSRFToken': this.getCSRFToken()
                },
                body: formData
            });
            
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}: ${response.statusText}`);
            }
            
            const result = await response.json();
            
            if (result.success) {
                this.updateStatus(`✅ ${result.message}`, 'success');
                
                // Handle different types of responses
                if (result.action === 'show_location') {
                    // Display location plates
                    if (typeof window.handleVoiceResponse === 'function') {
                        window.handleVoiceResponse(result);
                    }
                } else if (result.action === 'move_plate' || result.action === 'move_plates') {
                    // Refresh current display if showing plates
                    this.refreshCurrentDisplay();
                }
                
            } else {
                this.updateStatus(`❌ ${result.error}`, 'danger');
            }
            
        } catch (error) {
            console.error('Error processing recording:', error);
            this.updateStatus(`❌ Error processing audio: ${error.message}. Please try again.`, 'danger');
        }
    }
    
    refreshCurrentDisplay() {
        // Refresh current display if showing plates
        const oddNumberSelect = document.getElementById('oddNumberSelect');
        const suffixSelect = document.getElementById('suffixSelect');
        const showPlatesBtn = document.getElementById('showPlatesBtn');
        
        if (oddNumberSelect && suffixSelect && showPlatesBtn && 
            oddNumberSelect.value && suffixSelect.value) {
            setTimeout(() => {
                showPlatesBtn.click();
            }, 1000);
        }
    }
    
    getCSRFToken() {
        // Get CSRF token from cookies
        const cookies = document.cookie.split(';');
        for (let cookie of cookies) {
            const [name, value] = cookie.trim().split('=');
            if (name === 'csrftoken') {
                return value;
            }
        }
        
        // Fallback: get from meta tag
        const csrfMeta = document.querySelector('meta[name=csrf-token]');
        if (csrfMeta) {
            return csrfMeta.getAttribute('content');
        }
        
        // Fallback: get from form
        const csrfInput = document.querySelector('input[name=csrfmiddlewaretoken]');
        if (csrfInput) {
            return csrfInput.value;
        }
        
        return '';
    }
}

// Global function to handle voice responses
window.handleVoiceResponse = function(response) {
    console.log('Voice response received:', response);
    
    if (response.success && response.action === 'show_location') {
        // Parse location to set dropdowns
        const match = response.location.match(/^GH(\d{3})([A-Z]\d)$/);
        if (match) {
            const number = parseInt(match[1]);
            const suffix = match[2];
            
            const oddNumberSelect = document.getElementById('oddNumberSelect');
            const suffixSelect = document.getElementById('suffixSelect');
            
            if (oddNumberSelect && suffixSelect) {
                oddNumberSelect.value = number;
                suffixSelect.value = suffix;
                
                // Trigger the show button functionality
                const showBtn = document.getElementById('showPlatesBtn');
                if (showBtn && !showBtn.disabled) {
                    // Update current selection display
                    const currentSelection = document.getElementById('currentSelection');
                    const selectedLocationText = document.getElementById('selectedLocationText');
                    if (currentSelection && selectedLocationText) {
                        selectedLocationText.textContent = response.location;
                        currentSelection.style.display = 'block';
                    }
                    
                    // Display the plates data directly
                    if (typeof displayPlates === 'function') {
                        displayPlates(response.location, response.plates, response.plates.length);
                    }
                }
            }
        }
    }
};

// Initialize voice recorder when DOM is loaded
document.addEventListener('DOMContentLoaded', function() {
    // Small delay to ensure all elements are loaded
    setTimeout(() => {
        try {
            new VoiceRecorder();
            console.log('Voice recorder initialized successfully');
        } catch (error) {
            console.error('Error initializing voice recorder:', error);
        }
    }, 100);
});

// Export for use in other scripts
if (typeof module !== 'undefined' && module.exports) {
    module.exports = VoiceRecorder;
}
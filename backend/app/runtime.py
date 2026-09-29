from backend.app.tts_service import TTSService
from backend.app.jobs import JobManager

service = TTSService()
jobs = JobManager(service)

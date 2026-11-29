"""Instagram API wrapper with updated device fingerprint."""
from instagrapi import Client
from instagrapi.types import Media
import json
import time

class InstagramAPI:
    def __init__(self, username: str, password: str):
        self.client = Client()
        self.username = username
        
        # Updated device fingerprint (2025-2026)
        self.client.set_device({
            "manufacturer": "Xiaomi",
            "device": "POCO X6 Pro 5G",
            "model": "2311DRK48I",
            "android_version": 34,
            "android_release": "14",
            "app_version": "340.1.0.39.91",
            "version_code": "431629487",
            "dpi": "480dpi",
            "resolution": "1080x2400",
            "chipset": "qcom"
        })
        
        # Set user agent to match latest Instagram app
        self.client.set_user_agent(
            "Instagram 340.1.0.39.91 Android (34/14; 480dpi; 1080x2400; "
            "Xiaomi; POCO X6 Pro 5G; 2311DRK48I; qcom; en_US; 431629487)"
        )
        
        # Login with retry
        max_retries = 3
        for attempt in range(max_retries):
            try:
                self.client.login(username, password)
                print(f"✓ Logged into Instagram as @{username}")
                return
            except Exception as e:
                if attempt == max_retries - 1:
                    raise Exception(f"Failed to login after {max_retries} attempts: {e}")
                print(f"Login attempt {attempt + 1} failed: {e}, retrying in 5s...")
                time.sleep(5)
    
    def upload_reel(self, video_path: str, caption: str) -> Media:
        """Upload a video as a Reel."""
        return self.client.clip_upload(
            video_path,
            caption=caption,
            extra_data={
                "is_unified_video": False,
                "is_video": True,
                "is_reel_video": True
            }
        )
    
    def is_logged_in(self) -> bool:
        """Check if session is valid."""
        try:
            self.client.account_info()
            return True
        except:
            return False

#!/usr/bin/env python3
"""
YouTube Spatial Video Viewer with Head Tracking
Plays YouTube 360° videos with real-time head tracking using MPU6050 sensor

Supports:
- YouTube 360° videos (equirectangular projection)
- Real-time head tracking via MPU6050
- Mouse control fallback mode
- Automatic video quality selection
"""

import pygame
import math
import sys
import os
import time
import subprocess
import tempfile
import threading
from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urlparse, parse_qs

# Try to import OpenCV for video support
try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
    print("⚠ OpenCV not installed. Video playback disabled.")
    print("  Install with: pip install opencv-python")

# Try to import yt-dlp
try:
    import yt_dlp
    YT_DLP_AVAILABLE = True
except ImportError:
    YT_DLP_AVAILABLE = False
    print("⚠ yt-dlp not installed. YouTube download disabled.")
    print("  Install with: pip install yt-dlp")

# Try to import sensor modules
try:
    from sensor_fusion import HeadTracker
    SENSOR_AVAILABLE = True
except (ImportError, OSError):
    SENSOR_AVAILABLE = False
    print("⚠ Sensor not available - using mouse control")


@dataclass
class ViewerConfig:
    """Viewer configuration"""
    # Display settings
    SCREEN_WIDTH: int = 1280
    SCREEN_HEIGHT: int = 720
    FPS: int = 30
    
    # Field of view (degrees)
    FOV_H: float = 90.0   # Horizontal FOV
    FOV_V: float = 60.0   # Vertical FOV
    
    # Sensitivity
    YAW_SENSITIVITY: float = 2.0
    PITCH_SENSITIVITY: float = 1.5
    
    # Colors
    BG_COLOR: Tuple[int, int, int] = (10, 10, 20)
    TEXT_COLOR: Tuple[int, int, int] = (200, 200, 220)
    ACCENT_COLOR: Tuple[int, int, int] = (0, 200, 255)
    ERROR_COLOR: Tuple[int, int, int] = (255, 100, 100)
    SUCCESS_COLOR: Tuple[int, int, int] = (100, 255, 100)


class YouTubeDownloader:
    """Handles YouTube video downloading using yt-dlp"""
    
    def __init__(self):
        self.temp_dir = tempfile.mkdtemp(prefix="youtube_spatial_")
        print(f"📁 Temporary directory: {self.temp_dir}")
    
    def extract_video_id(self, url: str) -> Optional[str]:
        """Extract video ID from YouTube URL"""
        parsed = urlparse(url)
        
        if parsed.hostname in ['youtu.be']:
            return parsed.path[1:]
        elif parsed.hostname in ['www.youtube.com', 'youtube.com', 'm.youtube.com']:
            if parsed.path == '/watch':
                return parse_qs(parsed.query).get('v', [None])[0]
            elif parsed.path.startswith('/embed/'):
                return parsed.path.split('/')[2]
            elif parsed.path.startswith('/v/'):
                return parsed.path.split('/')[2]
        
        return None
    
    def get_video_info(self, url: str) -> dict:
        """Get video information without downloading"""
        if not YT_DLP_AVAILABLE:
            return None
        
        ydl_opts = {
            'quiet': True,
            'no_warnings': True,
            'extract_flat': False,
        }
        
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
                return {
                    'title': info.get('title', 'Unknown'),
                    'duration': info.get('duration', 0),
                    'is_360': self._is_360_video(info),
                    'formats': info.get('formats', [])
                }
        except Exception as e:
            print(f"❌ Error getting video info: {e}")
            return None
    
    def _is_360_video(self, info: dict) -> bool:
        """Check if video is 360° spatial video"""
        # Check for 360° indicators in title/description
        title = info.get('title', '').lower()
        description = info.get('description', '').lower()
        
        keywords = ['360', 'vr', 'spatial', 'immersive', 'equirectangular']
        if any(keyword in title or keyword in description for keyword in keywords):
            return True
        
        # Check video metadata
        if 'stereo_mode' in info:
            return True
        
        return False
    
    def download_video(self, url: str, quality: str = 'best') -> Optional[str]:
        """
        Download YouTube video to temporary file
        
        Args:
            url: YouTube video URL
            quality: Video quality ('best', 'worst', '720p', '1080p', etc.)
            
        Returns:
            Path to downloaded video file, or None if failed
        """
        if not YT_DLP_AVAILABLE:
            print("❌ yt-dlp not available")
            return None
        
        video_id = self.extract_video_id(url)
        if not video_id:
            print(f"❌ Could not extract video ID from URL: {url}")
            return None
        
        output_path = os.path.join(self.temp_dir, f"{video_id}.%(ext)s")
        
        ydl_opts = {
            'format': self._get_format_selector(quality),
            'outtmpl': output_path,
            'quiet': False,
            'progress_hooks': [self._progress_hook],
            'noplaylist': True,
        }
        
        try:
            print(f"📥 Downloading video: {url}")
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.download([url])
                
                # Find the downloaded file
                for ext in ['mp4', 'webm', 'mkv', 'avi']:
                    file_path = os.path.join(self.temp_dir, f"{video_id}.{ext}")
                    if os.path.exists(file_path):
                        print(f"✓ Video downloaded: {file_path}")
                        return file_path
            
            print("❌ Could not find downloaded video file")
            return None
            
        except Exception as e:
            print(f"❌ Error downloading video: {e}")
            return None
    
    def _get_format_selector(self, quality: str) -> str:
        """Get format selector string for yt-dlp"""
        if quality == 'best':
            return 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best'
        elif quality == 'worst':
            return 'worst'
        elif quality.endswith('p'):
            height = quality[:-1]
            return f'bestvideo[height<={height}][ext=mp4]+bestaudio[ext=m4a]/best[height<={height}][ext=mp4]/best'
        else:
            return 'best'
    
    def _progress_hook(self, d: dict):
        """Progress callback for yt-dlp"""
        if d['status'] == 'downloading':
            if 'total_bytes' in d:
                percent = d['downloaded_bytes'] / d['total_bytes'] * 100
                print(f"\r  Downloading: {percent:.1f}%", end='', flush=True)
            elif 'total_bytes_estimate' in d:
                percent = d['downloaded_bytes'] / d['total_bytes_estimate'] * 100
                print(f"\r  Downloading: {percent:.1f}% (estimated)", end='', flush=True)
        elif d['status'] == 'finished':
            print("\r  Download complete!          ")
    
    def cleanup(self):
        """Clean up temporary files"""
        import shutil
        try:
            shutil.rmtree(self.temp_dir)
            print(f"✓ Cleaned up temporary directory")
        except Exception as e:
            print(f"⚠ Could not clean up temp directory: {e}")


class YouTubeSpatialViewer:
    """
    YouTube 360° Spatial Video viewer with head tracking support
    
    Downloads and plays YouTube videos with head tracking control
    """
    
    def __init__(self, youtube_url: str, use_sensor: bool = True):
        self.config = ViewerConfig()
        self.youtube_url = youtube_url
        self.use_sensor = use_sensor and SENSOR_AVAILABLE
        
        # View angles (degrees)
        self.yaw = 0.0      # Horizontal look angle (-180 to 180)
        self.pitch = 0.0    # Vertical look angle (-90 to 90)
        
        # Initialize pygame
        pygame.init()
        pygame.display.set_caption("🎬 YouTube Spatial Video - Head Tracking")
        
        self.screen = pygame.display.set_mode(
            (self.config.SCREEN_WIDTH, self.config.SCREEN_HEIGHT)
        )
        self.clock = pygame.time.Clock()
        self.font = pygame.font.Font(None, 28)
        self.font_large = pygame.font.Font(None, 48)
        
        # Video state
        self.is_video = False
        self.video_capture = None
        self.panorama_surface = None
        self.current_frame = None
        self.pano_width = 0
        self.pano_height = 0
        self.video_fps = 30.0
        
        # Downloader
        self.downloader = YouTubeDownloader()
        self.video_path = None
        
        # Loading state
        self.loading = True
        self.loading_message = "Initializing..."
        
        # Initialize head tracker
        if self.use_sensor:
            print("🎯 Initializing head tracker...")
            try:
                self.tracker = HeadTracker(filter_type="complementary", alpha=0.96)
                self.tracker.calibrate(samples=200)
            except Exception as e:
                print(f"⚠ Sensor initialization failed: {e}")
                self.use_sensor = False
        
        self.running = True
        
        # Start loading video in background
        self._load_video_async()
    
    def _load_video_async(self):
        """Load video asynchronously"""
        def load_thread():
            try:
                # Get video info
                self.loading_message = "Getting video information..."
                info = self.downloader.get_video_info(self.youtube_url)
                
                if not info:
                    self.loading_message = f"❌ Could not get video info"
                    self.loading = False
                    return
                
                if not info.get('is_360', False):
                    self.loading_message = "⚠ Warning: Video may not be 360°"
                
                # Download video
                self.loading_message = "Downloading video..."
                self.video_path = self.downloader.download_video(self.youtube_url, quality='720p')
                
                if not self.video_path:
                    self.loading_message = "❌ Download failed"
                    self.loading = False
                    return
                
                # Load video
                self.loading_message = "Loading video..."
                if CV2_AVAILABLE:
                    self._load_video(self.video_path)
                else:
                    self.loading_message = "❌ OpenCV not available"
                    self.loading = False
                    return
                
                self.loading = False
                self.loading_message = "✓ Ready!"
                
            except Exception as e:
                self.loading_message = f"❌ Error: {str(e)}"
                self.loading = False
        
        thread = threading.Thread(target=load_thread, daemon=True)
        thread.start()
    
    def _load_video(self, path: str):
        """Load video file with OpenCV"""
        if not CV2_AVAILABLE:
            return
        
        self.video_capture = cv2.VideoCapture(path)
        
        if not self.video_capture.isOpened():
            print(f"❌ Could not open video: {path}")
            return
        
        self.is_video = True
        
        # Get video properties
        self.pano_width = int(self.video_capture.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.pano_height = int(self.video_capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.video_fps = self.video_capture.get(cv2.CAP_PROP_FPS) or 30.0
        
        print(f"✓ Loaded video: {self.pano_width}x{self.pano_height} @ {self.video_fps:.1f} FPS")
        
        # Read first frame
        self._read_video_frame()
    
    def _read_video_frame(self):
        """Read next video frame"""
        if self.video_capture is None:
            return
        
        ret, frame = self.video_capture.read()
        
        if not ret:
            # Loop video
            self.video_capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ret, frame = self.video_capture.read()
        
        if ret:
            # Convert BGR to RGB and create pygame surface
            frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            self.current_frame = frame_rgb
            self.panorama_surface = pygame.surfarray.make_surface(
                frame_rgb.swapaxes(0, 1)
            )
            self.pano_width = self.panorama_surface.get_width()
            self.pano_height = self.panorama_surface.get_height()
    
    def _get_viewport_rect(self) -> pygame.Rect:
        """
        Calculate the viewport rectangle based on current yaw/pitch
        
        Maps view angles to pixel coordinates in the equirectangular panorama
        """
        cfg = self.config
        
        if self.pano_width == 0 or self.pano_height == 0:
            return pygame.Rect(0, 0, cfg.SCREEN_WIDTH, cfg.SCREEN_HEIGHT)
        
        # Normalize yaw to 0-360 range
        norm_yaw = (self.yaw + 180) % 360
        
        # Calculate viewport size in panorama pixels
        # FOV determines what fraction of the full panorama we see
        view_width = int((cfg.FOV_H / 360.0) * self.pano_width)
        view_height = int((cfg.FOV_V / 180.0) * self.pano_height)
        
        # Calculate viewport center position
        center_x = int((norm_yaw / 360.0) * self.pano_width)
        center_y = int(((90 - self.pitch) / 180.0) * self.pano_height)
        
        # Calculate top-left corner
        x = center_x - view_width // 2
        y = center_y - view_height // 2
        
        # Clamp vertical position
        y = max(0, min(y, self.pano_height - view_height))
        
        return pygame.Rect(x, y, view_width, view_height)
    
    def _render_viewport(self):
        """Render the current viewport from the panorama"""
        if self.panorama_surface is None or self.loading:
            return
        
        cfg = self.config
        viewport = self._get_viewport_rect()
        
        # Handle horizontal wrapping for 360° content
        if viewport.x < 0:
            # Wrap around left edge
            left_width = -viewport.x
            right_width = viewport.width - left_width
            
            # Create composite surface
            composite = pygame.Surface((viewport.width, viewport.height))
            
            # Right portion (from end of panorama)
            right_rect = pygame.Rect(
                self.pano_width - left_width, viewport.y,
                left_width, viewport.height
            )
            composite.blit(self.panorama_surface, (0, 0), right_rect)
            
            # Left portion (from start of panorama)
            left_rect = pygame.Rect(0, viewport.y, right_width, viewport.height)
            composite.blit(self.panorama_surface, (left_width, 0), left_rect)
            
            view_surface = composite
            
        elif viewport.x + viewport.width > self.pano_width:
            # Wrap around right edge
            right_width = self.pano_width - viewport.x
            left_width = viewport.width - right_width
            
            composite = pygame.Surface((viewport.width, viewport.height))
            
            # Left portion (from end of panorama)
            left_rect = pygame.Rect(viewport.x, viewport.y, right_width, viewport.height)
            composite.blit(self.panorama_surface, (0, 0), left_rect)
            
            # Right portion (from start of panorama)
            right_rect = pygame.Rect(0, viewport.y, left_width, viewport.height)
            composite.blit(self.panorama_surface, (right_width, 0), right_rect)
            
            view_surface = composite
        else:
            # Normal case - no wrapping needed
            view_surface = self.panorama_surface.subsurface(viewport)
        
        # Scale to screen size
        scaled = pygame.transform.scale(
            view_surface, 
            (cfg.SCREEN_WIDTH, cfg.SCREEN_HEIGHT)
        )
        
        self.screen.blit(scaled, (0, 0))
    
    def _render_loading(self):
        """Render loading screen"""
        cfg = self.config
        self.screen.fill(cfg.BG_COLOR)
        
        # Loading text
        text = self.font_large.render("Loading YouTube Video...", True, cfg.TEXT_COLOR)
        text_rect = text.get_rect(center=(cfg.SCREEN_WIDTH // 2, cfg.SCREEN_HEIGHT // 2 - 50))
        self.screen.blit(text, text_rect)
        
        # Status message
        status = self.font.render(self.loading_message, True, cfg.ACCENT_COLOR)
        status_rect = status.get_rect(center=(cfg.SCREEN_WIDTH // 2, cfg.SCREEN_HEIGHT // 2 + 20))
        self.screen.blit(status, status_rect)
        
        # Spinner
        angle = (time.time() * 180) % 360
        radius = 30
        center = (cfg.SCREEN_WIDTH // 2, cfg.SCREEN_HEIGHT // 2 + 80)
        
        for i in range(8):
            a = math.radians(angle + i * 45)
            x = center[0] + int(radius * math.cos(a))
            y = center[1] + int(radius * math.sin(a))
            alpha = 255 - (i * 30)
            color = (min(255, cfg.ACCENT_COLOR[0]), 
                    min(255, cfg.ACCENT_COLOR[1]), 
                    min(255, cfg.ACCENT_COLOR[2]))
            pygame.draw.circle(self.screen, color, (x, y), 5)
    
    def _render_hud(self):
        """Render heads-up display overlay"""
        cfg = self.config
        
        # Semi-transparent overlay for text
        overlay = pygame.Surface((280, 120), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 150))
        self.screen.blit(overlay, (10, 10))
        
        # Orientation info
        mode = "SENSOR" if self.use_sensor else "MOUSE"
        texts = [
            f"Mode: {mode}",
            f"Yaw:   {self.yaw:+.1f}°",
            f"Pitch: {self.pitch:+.1f}°",
        ]
        
        for i, text in enumerate(texts):
            surf = self.font.render(text, True, cfg.TEXT_COLOR)
            self.screen.blit(surf, (20, 20 + i * 28))
        
        # Compass indicator
        compass_x = cfg.SCREEN_WIDTH // 2
        compass_y = 30
        
        # Draw compass background
        overlay_compass = pygame.Surface((60, 60), pygame.SRCALPHA)
        overlay_compass.fill((0, 0, 0, 150))
        self.screen.blit(overlay_compass, (compass_x - 30, compass_y - 30))
        pygame.draw.circle(self.screen, cfg.ACCENT_COLOR, (compass_x, compass_y), 25, 2)
        
        # Draw north indicator
        angle_rad = math.radians(-self.yaw - 90)
        nx = compass_x + int(18 * math.cos(angle_rad))
        ny = compass_y + int(18 * math.sin(angle_rad))
        pygame.draw.line(self.screen, (255, 100, 100), (compass_x, compass_y), (nx, ny), 3)
        
        # Draw N label
        n_surf = self.font.render("N", True, (255, 100, 100))
        self.screen.blit(n_surf, (nx - 6, ny - 10))
        
        # Help text
        help_text = "ESC: Quit | R: Reset | Space: Recalibrate"
        help_surf = self.font.render(help_text, True, (150, 150, 170))
        self.screen.blit(help_surf, (10, cfg.SCREEN_HEIGHT - 35))
        
        # FPS
        fps = self.clock.get_fps()
        fps_surf = self.font.render(f"FPS: {fps:.0f}", True, (150, 150, 170))
        self.screen.blit(fps_surf, (cfg.SCREEN_WIDTH - 100, 10))
    
    def handle_events(self) -> bool:
        """Handle pygame events"""
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return False
                elif event.key == pygame.K_r:
                    self.yaw = 0.0
                    self.pitch = 0.0
                    if self.use_sensor:
                        self.tracker.reset()
                    print("✓ View reset")
                elif event.key == pygame.K_SPACE:
                    if self.use_sensor:
                        self.tracker.calibrate(samples=200)
        
        return True
    
    def update(self):
        """Update view angles from sensor or mouse"""
        cfg = self.config
        
        if self.loading:
            return
        
        if self.use_sensor:
            # Get orientation from MPU6050
            orientation = self.tracker.get_orientation()
            self.yaw = orientation.yaw * cfg.YAW_SENSITIVITY
            self.pitch = orientation.pitch * cfg.PITCH_SENSITIVITY
        else:
            # Mouse control
            mouse_pos = pygame.mouse.get_pos()
            screen_center = (cfg.SCREEN_WIDTH // 2, cfg.SCREEN_HEIGHT // 2)
            
            # Map mouse position to angles
            self.yaw = ((mouse_pos[0] - screen_center[0]) / screen_center[0]) * 180
            self.pitch = -((mouse_pos[1] - screen_center[1]) / screen_center[1]) * 60
        
        # Clamp pitch
        self.pitch = max(-85, min(85, self.pitch))
        
        # Update video frame if playing video
        if self.is_video and not self.loading:
            self._read_video_frame()
    
    def run(self):
        """Main application loop"""
        print("\n" + "═" * 60)
        print("  YOUTUBE SPATIAL VIDEO VIEWER")
        print("═" * 60)
        print(f"  URL: {self.youtube_url}")
        print(f"  Mode: {'Sensor (MPU6050)' if self.use_sensor else 'Mouse Control'}")
        print("  Controls:")
        print("    ESC   - Quit")
        print("    R     - Reset view to center")
        print("    SPACE - Recalibrate sensor")
        print("═" * 60 + "\n")
        
        while self.running:
            self.running = self.handle_events()
            self.update()
            
            # Render
            if self.loading:
                self._render_loading()
            else:
                self.screen.fill(self.config.BG_COLOR)
                self._render_viewport()
                self._render_hud()
            
            pygame.display.flip()
            self.clock.tick(self.config.FPS)
        
        self.cleanup()
    
    def cleanup(self):
        """Clean up resources"""
        if self.video_capture:
            self.video_capture.release()
        if self.use_sensor and hasattr(self, 'tracker'):
            self.tracker.close()
        if hasattr(self, 'downloader'):
            self.downloader.cleanup()
        pygame.quit()
        print("✓ Viewer closed")


def main():
    import argparse
    
    parser = argparse.ArgumentParser(
        description="YouTube Spatial Video Viewer with Head Tracking",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python youtube_spatial_viewer.py "https://www.youtube.com/watch?v=VIDEO_ID"
  python youtube_spatial_viewer.py "https://youtu.be/VIDEO_ID" --sim
  python youtube_spatial_viewer.py "https://www.youtube.com/watch?v=VIDEO_ID" --fov 100
  
Note: Works best with YouTube 360° videos. The video will be downloaded
      temporarily and played with head tracking control.
        """
    )
    
    parser.add_argument('url', help='YouTube video URL')
    parser.add_argument('--sim', action='store_true',
                       help='Use mouse control instead of sensor')
    parser.add_argument('--fov', type=float, default=90,
                       help='Horizontal field of view in degrees (default: 90)')
    
    args = parser.parse_args()
    
    # Validate URL
    if 'youtube.com' not in args.url and 'youtu.be' not in args.url:
        print("❌ Error: Please provide a valid YouTube URL")
        print("   Example: https://www.youtube.com/watch?v=VIDEO_ID")
        sys.exit(1)
    
    # Check dependencies
    if not YT_DLP_AVAILABLE:
        print("❌ Error: yt-dlp is required. Install with: pip install yt-dlp")
        sys.exit(1)
    
    if not CV2_AVAILABLE:
        print("❌ Error: OpenCV is required. Install with: pip install opencv-python")
        sys.exit(1)
    
    # Create viewer
    viewer = YouTubeSpatialViewer(args.url, use_sensor=not args.sim)
    
    if args.fov != 90:
        viewer.config.FOV_H = args.fov
        viewer.config.FOV_V = args.fov * 0.67  # Maintain aspect ratio
    
    viewer.run()


if __name__ == "__main__":
    main()

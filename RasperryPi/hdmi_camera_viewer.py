#!/usr/bin/env python3
"""
HDMI/USB Camera Viewer with Head Tracking
Captures video from HDMI capture card or USB camera and displays with head tracking control

Supports:
- USB cameras (webcams)
- HDMI capture cards (via USB)
- Raspberry Pi Camera Module (optional)
- Real-time head tracking via MPU6050
- Mouse control fallback mode
- Camera settings adjustment (brightness, contrast, etc.)
"""

import pygame
import math
import sys
import time
from dataclasses import dataclass
from typing import Optional, Tuple

# Try to import OpenCV for camera support
try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    CV2_AVAILABLE = False
    print("⚠ OpenCV not installed. Camera support disabled.")
    print("  Install with: pip install opencv-python")

# Try to import sensor modules
try:
    from sensor_fusion import HeadTracker
    SENSOR_AVAILABLE = True
except (ImportError, OSError):
    SENSOR_AVAILABLE = False
    print("⚠ Sensor not available - using mouse control")


@dataclass
class CameraConfig:
    """Camera configuration"""
    # Display settings
    SCREEN_WIDTH: int = 1280
    SCREEN_HEIGHT: int = 720
    FPS: int = 30
    
    # Camera settings
    CAMERA_INDEX: int = 0  # 0 for default camera, 1+ for additional cameras
    CAMERA_WIDTH: int = 1920
    CAMERA_HEIGHT: int = 1080
    CAMERA_FPS: int = 30
    
    # Field of view (degrees) - for head tracking control
    FOV_H: float = 90.0   # Horizontal FOV
    FOV_V: float = 60.0   # Vertical FOV
    
    # Sensitivity
    YAW_SENSITIVITY: float = 1.0
    PITCH_SENSITIVITY: float = 1.0
    
    # Colors
    BG_COLOR: Tuple[int, int, int] = (10, 10, 20)
    TEXT_COLOR: Tuple[int, int, int] = (200, 200, 220)
    ACCENT_COLOR: Tuple[int, int, int] = (0, 200, 255)
    ERROR_COLOR: Tuple[int, int, int] = (255, 100, 100)
    SUCCESS_COLOR: Tuple[int, int, int] = (100, 255, 100)
    
    # Camera controls
    SHOW_OVERLAY: bool = True
    MIRROR_MODE: bool = False  # Mirror the camera feed horizontally


class CameraViewer:
    """
    HDMI/USB Camera viewer with head tracking support
    
    Displays live camera feed with optional head tracking control for pan/tilt
    """
    
    def __init__(self, camera_index: int = 0, use_sensor: bool = True):
        self.config = CameraConfig()
        self.config.CAMERA_INDEX = camera_index
        self.use_sensor = use_sensor and SENSOR_AVAILABLE
        
        # View angles (degrees) - for panning the camera view
        self.yaw = 0.0      # Horizontal pan angle (-180 to 180)
        self.pitch = 0.0    # Vertical tilt angle (-90 to 90)
        
        # Mouse control fallback
        self.mouse_yaw = 0.0
        self.mouse_pitch = 0.0
        self.mouse_dragging = False
        self.last_mouse_pos = (0, 0)
        
        # Initialize pygame
        pygame.init()
        pygame.display.set_caption("📹 HDMI Camera Viewer - Head Tracking")
        
        self.screen = pygame.display.set_mode(
            (self.config.SCREEN_WIDTH, self.config.SCREEN_HEIGHT)
        )
        self.clock = pygame.time.Clock()
        self.font = pygame.font.Font(None, 28)
        self.font_small = pygame.font.Font(None, 20)
        
        # Camera state
        self.camera = None
        self.camera_frame = None
        self.camera_surface = None
        self.camera_available = False
        
        # Initialize camera
        if not CV2_AVAILABLE:
            print("❌ OpenCV not available. Cannot use camera.")
            return
        
        self._initialize_camera()
        
        # Initialize head tracker
        if self.use_sensor:
            print("🎯 Initializing head tracker...")
            try:
                self.tracker = HeadTracker(filter_type="complementary", alpha=0.96)
                self.tracker.calibrate(samples=200)
                print("✓ Head tracker initialized")
            except Exception as e:
                print(f"⚠ Sensor initialization failed: {e}")
                self.use_sensor = False
        
        self.running = True
        self.show_info = True
        
        print("\n" + "="*60)
        print("📹 HDMI Camera Viewer Started")
        print("="*60)
        print("Controls:")
        print("  Mouse: Click and drag to pan/tilt")
        print("  Space: Toggle info overlay")
        print("  M: Toggle mirror mode")
        print("  +/-: Adjust FOV")
        print("  ESC/Q: Quit")
        print("="*60 + "\n")
    
    def _initialize_camera(self):
        """Initialize camera capture"""
        print(f"📷 Initializing camera {self.config.CAMERA_INDEX}...")
        
        # Try to open camera
        self.camera = cv2.VideoCapture(self.config.CAMERA_INDEX)
        
        if not self.camera.isOpened():
            print(f"❌ Could not open camera {self.config.CAMERA_INDEX}")
            print("   Trying to find available cameras...")
            self._find_available_camera()
            return
        
        # Set camera properties
        self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.CAMERA_WIDTH)
        self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.CAMERA_HEIGHT)
        self.camera.set(cv2.CAP_PROP_FPS, self.config.CAMERA_FPS)
        
        # Get actual camera properties
        actual_width = int(self.camera.get(cv2.CAP_PROP_FRAME_WIDTH))
        actual_height = int(self.camera.get(cv2.CAP_PROP_FRAME_HEIGHT))
        actual_fps = self.camera.get(cv2.CAP_PROP_FPS)
        
        print(f"✓ Camera opened: {actual_width}x{actual_height} @ {actual_fps:.1f} FPS")
        self.camera_available = True
    
    def _find_available_camera(self):
        """Try to find an available camera by testing indices"""
        print("   Scanning for available cameras...")
        for i in range(5):  # Check first 5 camera indices
            test_camera = cv2.VideoCapture(i)
            if test_camera.isOpened():
                ret, frame = test_camera.read()
                if ret:
                    print(f"   ✓ Found camera at index {i}")
                    test_camera.release()
                    self.config.CAMERA_INDEX = i
                    self.camera = cv2.VideoCapture(i)
                    self.camera.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.CAMERA_WIDTH)
                    self.camera.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.CAMERA_HEIGHT)
                    self.camera_available = True
                    return
                test_camera.release()
        
        print("   ❌ No cameras found")
        self.camera_available = False
    
    def _read_camera_frame(self):
        """Read frame from camera"""
        if not self.camera_available or self.camera is None:
            return False
        
        ret, frame = self.camera.read()
        
        if not ret:
            return False
        
        # Mirror if enabled
        if self.config.MIRROR_MODE:
            frame = cv2.flip(frame, 1)
        
        # Convert BGR to RGB
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        self.camera_frame = frame_rgb
        
        # Create pygame surface
        self.camera_surface = pygame.surfarray.make_surface(
            frame_rgb.swapaxes(0, 1)
        )
        
        return True
    
    def _update_head_tracking(self):
        """Update view angles from head tracker"""
        if not self.use_sensor or not hasattr(self, 'tracker'):
            return
        
        try:
            orientation = self.tracker.get_orientation()
            
            # Map sensor orientation to view angles
            # Roll affects horizontal pan (yaw)
            # Pitch affects vertical tilt (pitch)
            # Yaw affects horizontal pan
            
            self.yaw = orientation.yaw * self.config.YAW_SENSITIVITY
            self.pitch = orientation.pitch * self.config.PITCH_SENSITIVITY
            
            # Clamp angles
            self.yaw = max(-180, min(180, self.yaw))
            self.pitch = max(-90, min(90, self.pitch))
            
        except Exception as e:
            print(f"⚠ Head tracking error: {e}")
    
    def _update_mouse_control(self):
        """Update view angles from mouse input"""
        mouse_pos = pygame.mouse.get_pos()
        mouse_buttons = pygame.mouse.get_pressed()
        
        if mouse_buttons[0]:  # Left mouse button
            if not self.mouse_dragging:
                self.mouse_dragging = True
                self.last_mouse_pos = mouse_pos
            else:
                dx = mouse_pos[0] - self.last_mouse_pos[0]
                dy = mouse_pos[1] - self.last_mouse_pos[1]
                
                # Convert mouse movement to angles
                self.mouse_yaw += dx * 0.5
                self.mouse_pitch -= dy * 0.5
                
                # Clamp angles
                self.mouse_yaw = max(-180, min(180, self.mouse_yaw))
                self.mouse_pitch = max(-90, min(90, self.mouse_pitch))
                
                self.last_mouse_pos = mouse_pos
        else:
            self.mouse_dragging = False
    
    def _get_viewport_rect(self) -> pygame.Rect:
        """
        Calculate viewport rectangle based on current view angles
        For regular camera, this just returns the full frame
        """
        if self.camera_surface is None:
            return pygame.Rect(0, 0, self.config.SCREEN_WIDTH, self.config.SCREEN_HEIGHT)
        
        # For regular camera view, we can optionally crop/pan based on head tracking
        # For now, just return full frame
        return pygame.Rect(0, 0, self.camera_surface.get_width(), self.camera_surface.get_height())
    
    def _draw_overlay(self):
        """Draw information overlay"""
        if not self.config.SHOW_OVERLAY or not self.show_info:
            return
        
        y_offset = 10
        
        # Camera status
        status_text = "✓ Camera Active" if self.camera_available else "✗ Camera Offline"
        status_color = self.config.SUCCESS_COLOR if self.camera_available else self.config.ERROR_COLOR
        text = self.font.render(status_text, True, status_color)
        self.screen.blit(text, (10, y_offset))
        y_offset += 35
        
        # Head tracking status
        if self.use_sensor:
            tracker_text = "✓ Head Tracking Active"
            tracker_color = self.config.SUCCESS_COLOR
        else:
            tracker_text = "Mouse Control Mode"
            tracker_color = self.config.TEXT_COLOR
        
        text = self.font_small.render(tracker_text, True, tracker_color)
        self.screen.blit(text, (10, y_offset))
        y_offset += 25
        
        # View angles
        if self.use_sensor:
            angles_text = f"Yaw: {self.yaw:.1f}° | Pitch: {self.pitch:.1f}°"
        else:
            angles_text = f"Yaw: {self.mouse_yaw:.1f}° | Pitch: {self.mouse_pitch:.1f}°"
        
        text = self.font_small.render(angles_text, True, self.config.TEXT_COLOR)
        self.screen.blit(text, (10, y_offset))
        y_offset += 25
        
        # FPS
        fps_text = f"FPS: {self.clock.get_fps():.1f}"
        text = self.font_small.render(fps_text, True, self.config.TEXT_COLOR)
        self.screen.blit(text, (10, y_offset))
        y_offset += 25
        
        # Camera index
        cam_text = f"Camera: {self.config.CAMERA_INDEX}"
        text = self.font_small.render(cam_text, True, self.config.TEXT_COLOR)
        self.screen.blit(text, (10, y_offset))
        y_offset += 25
        
        # Mirror mode
        if self.config.MIRROR_MODE:
            mirror_text = "Mirror: ON"
            text = self.font_small.render(mirror_text, True, self.config.ACCENT_COLOR)
            self.screen.blit(text, (10, y_offset))
    
    def _handle_events(self):
        """Handle pygame events"""
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.running = False
            
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE or event.key == pygame.K_q:
                    self.running = False
                elif event.key == pygame.K_SPACE:
                    self.show_info = not self.show_info
                elif event.key == pygame.K_m:
                    self.config.MIRROR_MODE = not self.config.MIRROR_MODE
                    print(f"Mirror mode: {'ON' if self.config.MIRROR_MODE else 'OFF'}")
                elif event.key == pygame.K_PLUS or event.key == pygame.K_EQUALS:
                    self.config.FOV_H = min(180, self.config.FOV_H + 5)
                    print(f"FOV: {self.config.FOV_H:.1f}°")
                elif event.key == pygame.K_MINUS:
                    self.config.FOV_H = max(30, self.config.FOV_H - 5)
                    print(f"FOV: {self.config.FOV_H:.1f}°")
    
    def run(self):
        """Main loop"""
        if not self.camera_available:
            print("❌ Camera not available. Exiting.")
            return
        
        while self.running:
            # Handle events
            self._handle_events()
            
            # Update head tracking
            if self.use_sensor:
                self._update_head_tracking()
            else:
                self._update_mouse_control()
            
            # Read camera frame
            self._read_camera_frame()
            
            # Clear screen
            self.screen.fill(self.config.BG_COLOR)
            
            # Draw camera frame
            if self.camera_surface is not None:
                # Scale camera frame to fit screen
                scaled_surface = pygame.transform.scale(
                    self.camera_surface,
                    (self.config.SCREEN_WIDTH, self.config.SCREEN_HEIGHT)
                )
                self.screen.blit(scaled_surface, (0, 0))
            
            # Draw overlay
            self._draw_overlay()
            
            # Update display
            pygame.display.flip()
            self.clock.tick(self.config.FPS)
        
        self.cleanup()
    
    def cleanup(self):
        """Clean up resources"""
        print("\n🛑 Shutting down...")
        
        if self.camera is not None:
            self.camera.release()
            print("✓ Camera released")
        
        pygame.quit()
        print("✓ Pygame quit")


def main():
    """Main entry point"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="HDMI/USB Camera Viewer with Head Tracking"
    )
    parser.add_argument(
        "-c", "--camera",
        type=int,
        default=0,
        help="Camera index (default: 0)"
    )
    parser.add_argument(
        "--no-sensor",
        action="store_true",
        help="Disable head tracking sensor"
    )
    
    args = parser.parse_args()
    
    # Create and run viewer
    viewer = CameraViewer(
        camera_index=args.camera,
        use_sensor=not args.no_sensor
    )
    
    viewer.run()


if __name__ == "__main__":
    main()

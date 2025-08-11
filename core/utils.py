"""
Core utility functions shared across Stream Whisperer components.
Centralizes platform-specific optimizations and common functionality.
"""

import sys


def get_optimal_compute_type():
    """
    Determine the optimal compute type for faster-whisper based on the platform.
    
    macOS doesn't support efficient float16 computation with faster-whisper,
    so we use int8 instead for better compatibility and performance.
    
    Returns:
        str: 'int8' for macOS (darwin), 'float16' for other platforms
    """
    if sys.platform == 'darwin':  # macOS
        return 'int8'
    else:
        return 'float16'


def get_platform_info():
    """
    Get platform information for debugging and optimization decisions.
    
    Returns:
        dict: Platform information including system, release, and optimizations
    """
    return {
        'system': sys.platform,
        'optimal_compute_type': get_optimal_compute_type(),
        'is_macos': sys.platform == 'darwin',
        'supports_mps': sys.platform == 'darwin'  # Metal Performance Shaders
    }
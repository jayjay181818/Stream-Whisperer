"""
ProcessManager: Robust process management with timeout handling and force termination.
Handles cleanup of ffmpeg and streamlink processes with proper resource management.
"""

import subprocess
import signal
import time
import os
from typing import Optional, List
import logging

logger = logging.getLogger(__name__)


class ProcessManager:
    """Manages external processes with robust cleanup and resource management."""
    
    def __init__(self, timeout: int = 10):
        """
        Initialize process manager.
        
        Args:
            timeout: Timeout in seconds for graceful process termination
        """
        self.timeout = timeout
        self.processes: List[subprocess.Popen] = []
        
    def register_process(self, process: subprocess.Popen):
        """Register a process for management."""
        if process and process not in self.processes:
            self.processes.append(process)
            
    def cleanup_all(self, force_termination: bool = True):
        """
        Clean up all registered processes.
        
        Args:
            force_termination: Whether to force terminate processes if graceful shutdown fails
        """
        logger.debug(f"Cleaning up {len(self.processes)} processes")
        
        # First, try graceful shutdown for all processes
        for proc in self.processes:
            if proc and proc.poll() is None:  # Process is still running
                self._graceful_shutdown(proc)
                
        # If force termination is enabled, kill any remaining processes
        if force_termination:
            for proc in self.processes:
                if proc and proc.poll() is None:  # Process is still running
                    self._force_terminate(proc)
                    
        # Wait for all processes to terminate
        self._wait_for_termination()
        
        # Clear the process list
        self.processes.clear()
        
    def _graceful_shutdown(self, proc: subprocess.Popen):
        """
        Attempt graceful shutdown of a process.
        
        Args:
            proc: Process to shut down gracefully
        """
        try:
            logger.debug(f"Attempting graceful shutdown of process {proc.pid}")
            
            # Try to close all pipes first
            self._close_pipes(proc)
            
            # Send termination signal
            if os.name == 'nt':  # Windows
                proc.terminate()
            else:  # Unix-like systems
                proc.send_signal(signal.SIGTERM)
                
        except Exception as e:
            logger.warning(f"Error during graceful shutdown of process {proc.pid}: {e}")
            
    def _force_terminate(self, proc: subprocess.Popen):
        """
        Force terminate a process.
        
        Args:
            proc: Process to terminate forcefully
        """
        try:
            logger.debug(f"Force terminating process {proc.pid}")
            
            if os.name == 'nt':  # Windows
                proc.kill()
            else:  # Unix-like systems
                proc.send_signal(signal.SIGKILL)
                
        except Exception as e:
            logger.warning(f"Error during force termination of process {proc.pid}: {e}")
            
    def _close_pipes(self, proc: subprocess.Popen):
        """
        Close all open pipes of a process.
        
        Args:
            proc: Process whose pipes should be closed
        """
        try:
            for pipe_name in ("stdin", "stdout", "stderr"):
                try:
                    pipe = getattr(proc, pipe_name, None)
                    if pipe and not pipe.closed:
                        pipe.close()
                except Exception as e:
                    logger.debug(f"Error closing {pipe_name} pipe of process {proc.pid}: {e}")
        except Exception as e:
            logger.debug(f"Error closing pipes of process {proc.pid}: {e}")
            
    def _wait_for_termination(self):
        """Wait for all processes to terminate with timeout."""
        start_time = time.time()
        
        while time.time() - start_time < self.timeout:
            all_terminated = True
            for proc in self.processes:
                if proc and proc.poll() is None:  # Process is still running
                    all_terminated = False
                    break
                    
            if all_terminated:
                logger.debug("All processes terminated gracefully")
                return
                
            time.sleep(0.1)  # Small delay before checking again
            
        logger.warning(f"Timeout reached while waiting for process termination")
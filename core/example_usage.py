#!/usr/bin/env python3
"""
Example usage of the improved Stream Whisperer architecture.
Demonstrates the new configuration system, logging, and state management.
"""

from core.config import StreamConfig, ModelConfig, AudioConfig
from core.logging_config import setup_logging, get_logger
from core.states import ConnectionState, ProcessingState


def example_configuration():
    """Example of using the new configuration system"""
    logger = get_logger(__name__)
    
    # Create configuration with validation
    config = StreamConfig(
        url="https://twitch.tv/example_channel",
        model=ModelConfig(name="small", task="translate"),
        audio=AudioConfig(interval=3, use_vad=True)
    )
    
    # Validate configuration
    try:
        config.validate()
        logger.info("Configuration validated successfully")
    except ValueError as e:
        logger.error(f"Configuration validation failed: {e}")
        return None
    
    # Convert to dictionary for legacy compatibility
    config_dict = config.to_dict()
    logger.info(f"Configuration as dict: {config_dict}")
    
    return config


def example_state_management():
    """Example of using the new state management"""
    logger = get_logger(__name__)
    
    # Example state transitions
    states = [
        ConnectionState.DISCONNECTED,
        ConnectionState.CONNECTING,
        ConnectionState.CONNECTED,
        ConnectionState.RECONNECTING,
        ConnectionState.FAILED
    ]
    
    for state in states:
        logger.info(f"Connection state: {state.value}")
    
    # Processing states
    processing_states = [
        ProcessingState.IDLE,
        ProcessingState.LOADING_MODEL,
        ProcessingState.PROCESSING_AUDIO,
        ProcessingState.TRANSCRIBING
    ]
    
    for state in processing_states:
        logger.info(f"Processing state: {state}")


def main():
    """Main example function"""
    # Initialize logging with file output
    setup_logging(log_file="logs/example.log")
    logger = get_logger(__name__)
    
    logger.info("Starting Stream Whisperer architecture examples")
    
    # Demonstrate configuration system
    logger.info("=== Configuration Example ===")
    config = example_configuration()
    
    if config:
        logger.info("Configuration example completed successfully")
    
    # Demonstrate state management
    logger.info("=== State Management Example ===")
    example_state_management()
    
    logger.info("Examples completed successfully")


if __name__ == "__main__":
    main()
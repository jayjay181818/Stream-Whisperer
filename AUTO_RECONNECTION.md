# Auto-Reconnection Feature

Stream Whisperer now includes robust automatic reconnection capabilities to maintain stable connections during long streaming sessions or when dealing with temporary network issues.

## 🚀 Features

### Core Functionality
- **Automatic Reconnection**: Automatically attempts to reconnect when stream connection is lost
- **Configurable Retry Logic**: Customizable maximum attempts and retry delays
- **Exponential Backoff**: Intelligent delay scaling to reduce server load
- **Manual Override**: Force reconnection button for immediate retry
- **Smart Detection**: Distinguishes between temporary network issues and permanent failures

### User Interface Integration
- **GUI Controls**: Real-time configuration through settings panel
- **Status Indicators**: Clear feedback on connection status and retry attempts
- **Notifications**: User-friendly alerts for successful reconnections and failures
- **Settings Persistence**: Reconnection preferences are saved across sessions

## 🎛️ Configuration Options

### GUI Settings (Basic Settings Tab → Auto-Reconnection)

| Setting | Default | Description |
|---------|---------|-------------|
| **Enable Auto-Reconnection** | ✅ Enabled | Automatically attempt to reconnect on failures |
| **Max Attempts** | 5 | Maximum number of reconnection attempts |
| **Retry Delay** | 10 seconds | Base delay between reconnection attempts |
| **Exponential Backoff** | ✅ Enabled | Increase delay between attempts (recommended) |
| **Force Reconnect** | Button | Manual reconnection trigger |

### CLI Arguments

```bash
# Auto-reconnection is enabled by default
python translator.py twitch.tv/channel

# Disable auto-reconnection
python translator.py twitch.tv/channel --disable_auto_reconnect

# Custom retry configuration
python translator.py twitch.tv/channel \
  --max_reconnect_attempts 10 \
  --reconnect_delay 5 \
  --disable_exponential_backoff
```

| Argument | Default | Description |
|----------|---------|-------------|
| `--disable_auto_reconnect` | False | Disable automatic reconnection |
| `--max_reconnect_attempts` | 5 | Maximum reconnection attempts |
| `--reconnect_delay` | 10 | Base delay in seconds |
| `--disable_exponential_backoff` | False | Use fixed delay instead |

## 🔧 Technical Implementation

### Connection Monitoring
- **Health Checks**: Continuous monitoring of stream connection status
- **Error Detection**: Intelligent differentiation between recoverable and permanent errors
- **Buffer Management**: Proper cleanup and reinitialization on reconnection

### Reconnection Strategy
1. **Immediate Detection**: Connection loss detected within seconds
2. **Graceful Cleanup**: Current connection resources are properly closed
3. **Smart Delay**: Calculated wait time before retry attempt
4. **Connection Attempt**: New connection establishment with full error handling
5. **Success/Failure**: Appropriate user notification and status update

### Exponential Backoff Algorithm
```
Delay = base_delay * (2 ^ (attempt - 1))
Maximum delay capped at 120 seconds (2 minutes)

Example with 10s base delay:
- Attempt 1: 10 seconds
- Attempt 2: 20 seconds  
- Attempt 3: 40 seconds
- Attempt 4: 80 seconds
- Attempt 5: 120 seconds (capped)
```

## 📱 User Experience

### Status Messages
- **Connection Lost**: "Connection lost - attempting to reconnect..."
- **Reconnecting**: "Reconnecting... (attempt 2/5)"
- **Success**: "Successfully reconnected to stream"
- **Final Failure**: "Reconnection failed: Maximum attempts reached"

### Visual Indicators
- **Status Bar**: Real-time connection status updates
- **Progress Display**: Current attempt vs maximum attempts
- **Button States**: Force reconnect button enabled/disabled appropriately
- **Notifications**: Success/failure popup messages (GUI only)

### Force Reconnection
- **Manual Control**: Users can trigger immediate reconnection attempts
- **Reset Counter**: Force reconnect resets the attempt counter
- **Available When**: Connection lost or after final failure

## 🎯 Use Cases

### Streaming Scenarios
- **Network Instability**: ISP connection drops or wifi interruptions
- **Server Maintenance**: Temporary stream server downtime
- **Platform Issues**: Twitch/YouTube temporary service disruptions
- **Proxy Problems**: Corporate firewall or proxy connection issues

### Long-Running Sessions
- **24/7 Operations**: Continuous monitoring with minimal intervention
- **Event Coverage**: Multi-hour stream coverage with reliability
- **Background Processing**: Unattended operation with automatic recovery

## ⚡ Performance Considerations

### Resource Management
- **Model Caching**: Whisper models remain loaded between reconnections
- **Memory Efficiency**: Proper cleanup prevents memory leaks
- **CPU Usage**: Minimal overhead during normal operation

### Network Efficiency
- **Exponential Backoff**: Reduces server load during outages
- **Smart Detection**: Avoids unnecessary reconnection attempts
- **Graceful Degradation**: Proper handling of permanent failures

## 🔍 Troubleshooting

### Common Issues

**Problem**: Excessive reconnection attempts
**Solution**: Reduce max attempts or increase delay in settings

**Problem**: Too aggressive reconnections
**Solution**: Enable exponential backoff (recommended)

**Problem**: Manual reconnection not working
**Solution**: Check stream URL and network connectivity

**Problem**: Reconnection disabled unexpectedly
**Solution**: Verify auto-reconnection checkbox in settings

### Debug Information
- Enable debug mode: `python debug_gui.py`
- Check console output for detailed connection logs
- Review status messages for specific error details

## 🚦 Best Practices

### Recommended Settings
- **Max Attempts**: 5-10 for most use cases
- **Base Delay**: 10-30 seconds depending on network stability
- **Exponential Backoff**: Always enabled (reduces server load)
- **GUI Notifications**: Enabled for interactive sessions

### Network Considerations
- **Stable Connections**: Lower retry attempts (3-5)
- **Unstable Connections**: Higher retry attempts (10-15)
- **Corporate Networks**: Longer delays may be needed

### Streaming Platform Specifics
- **Twitch**: Generally stable, 5 attempts sufficient
- **YouTube**: May need higher attempts during peak hours
- **Custom Streams**: Test with different settings based on reliability

## 📝 Configuration Examples

### Conservative Settings (Stable Networks)
```python
{
    'auto_reconnect_enabled': True,
    'max_reconnect_attempts': 3,
    'reconnect_delay': 15,
    'exponential_backoff': True
}
```

### Aggressive Settings (Unstable Networks)
```python
{
    'auto_reconnect_enabled': True,
    'max_reconnect_attempts': 10,
    'reconnect_delay': 5,
    'exponential_backoff': True
}
```

### Corporate Environment
```python
{
    'auto_reconnect_enabled': True,
    'max_reconnect_attempts': 8,
    'reconnect_delay': 30,
    'exponential_backoff': True
}
```

## 🔄 Migration from Previous Versions

### Automatic Migration
- Existing installations automatically get auto-reconnection enabled
- Default settings provide good balance for most users
- No configuration changes required for basic functionality

### Custom Configurations
- Previous custom network settings remain intact
- Auto-reconnection settings are additive
- All existing features continue to work unchanged

## 📈 Future Enhancements

### Planned Features
- **Connection Quality Metrics**: Real-time network quality assessment
- **Adaptive Strategies**: Dynamic adjustment based on connection patterns
- **Notification Customization**: User-configurable alert preferences
- **Connection Logging**: Detailed reconnection history and statistics

### Community Feedback
We welcome feedback on the auto-reconnection feature! Please report issues or suggestions via GitHub issues.

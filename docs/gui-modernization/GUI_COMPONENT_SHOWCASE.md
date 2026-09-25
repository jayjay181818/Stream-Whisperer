# Modern Components Showcase

## Overview

Stream Whisperer now includes modern, reusable UI components with beautiful designs and smooth animations. These components follow our design system for consistent styling and behavior.

## Available Components

### 1. ModernTranscriptPanel

Beautiful transcript display with message bubbles and animations.

**Features**:
- Individual message bubbles with timestamps
- Language badges for non-English messages
- Smooth fade-in animations for new messages
- Automatic scrolling to latest message
- Search and highlight functionality
- Hover effects on messages
- Clean, modern design

**Usage**:
```python
from gui.components import ModernTranscriptPanel

# Create panel
transcript_panel = ModernTranscriptPanel()

# Add messages
transcript_panel.add_message(
    text="Hello, this is a transcript message",
    timestamp="14:30:45",
    language="en",
    is_translated=False,
    animate=True
)

# Add translated message with language badge
transcript_panel.add_message(
    text="Bonjour! This was translated from French",
    timestamp="14:30:50",
    language="fr",
    is_translated=True
)

# Search messages
matches = transcript_panel.search("hello")

# Highlight a specific message
transcript_panel.highlight_message(0)

# Clear all messages
transcript_panel.clear()

# Get all text
all_text = transcript_panel.get_all_text()
```

**Signals**:
- `message_added(str)` - Emitted when a new message is added

**Styling**:
- Message bubbles: `#252d3a` background with `#363d4a` border
- Hover state: `#2a3340` background with blue border
- Timestamps: Grey color `#8b92a0`
- Language badges: Blue with translucent background
- Smooth scrollbar with primary color

### 2. ModernConnectionPanel

Modern connection interface with inline status indicators.

**Features**:
- Animated status indicator (dot) with colors:
  - Grey: Disconnected
  - Orange (pulsing): Connecting
  - Green: Connected
  - Red: Error
- Integrated URL input with Connect/Stop buttons
- Model and task selection dropdowns
- Auto-enable/disable based on connection state
- Status text with colored labels
- Clean, card-like design

**Usage**:
```python
from gui.components import ModernConnectionPanel

# Create panel
connection_panel = ModernConnectionPanel()

# Connect signals
connection_panel.connect_clicked.connect(lambda url: start_stream(url))
connection_panel.stop_clicked.connect(stop_stream)
connection_panel.model_changed.connect(lambda model: print(f"Model: {model}"))
connection_panel.task_changed.connect(lambda task: print(f"Task: {task}"))

# Update connection state
connection_panel.set_connecting()  # Show connecting state
connection_panel.set_connected(True)  # Show connected state
connection_panel.set_connected(False)  # Show disconnected state
connection_panel.set_error("Connection failed")  # Show error state

# Get/Set values
url = connection_panel.get_url()
connection_panel.set_url("https://twitch.tv/channel")

model = connection_panel.get_model()
connection_panel.set_model("large-v3 (Faster-Whisper)")

task = connection_panel.get_task()
connection_panel.set_task("translate")
```

**Signals**:
- `connect_clicked(str)` - Emitted with URL when connect is clicked
- `stop_clicked()` - Emitted when stop is clicked
- `model_changed(str)` - Emitted when model selection changes
- `task_changed(str)` - Emitted when task selection changes

**Styling**:
- Panel: Elevated surface with rounded corners
- Status indicator: Animated dot with status colors
- Buttons: Primary (blue) for Connect, Secondary for Stop
- Inputs: Modern line edits with hover/focus states

### 3. StatusIndicator

Standalone animated status indicator component.

**Usage**:
```python
from gui.components import StatusIndicator

indicator = StatusIndicator()
indicator.set_status("disconnected")  # Grey
indicator.set_status("connecting")    # Orange with pulse
indicator.set_status("connected")     # Green
indicator.set_status("error")         # Red
```

### 4. TranscriptMessage

Individual message bubble (used internally by ModernTranscriptPanel).

**Features**:
- Timestamp display
- Language badge (optional)
- Word-wrapped text
- Selectable text
- Hover effects
- Fade-in animation

## Integration Example

Here's how to integrate the new components into your application:

```python
from PySide6.QtWidgets import QMainWindow, QWidget, QVBoxLayout
from gui.components import ModernConnectionPanel, ModernTranscriptPanel

class MyWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        
        # Central widget
        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        
        # Add modern connection panel
        self.connection_panel = ModernConnectionPanel()
        self.connection_panel.connect_clicked.connect(self.on_connect)
        self.connection_panel.stop_clicked.connect(self.on_stop)
        layout.addWidget(self.connection_panel)
        
        # Add modern transcript panel
        self.transcript_panel = ModernTranscriptPanel()
        layout.addWidget(self.transcript_panel, 1)  # Give it stretch
        
    def on_connect(self, url: str):
        self.connection_panel.set_connecting()
        # Start transcription...
        # When connected:
        self.connection_panel.set_connected(True)
        
    def on_stop(self):
        # Stop transcription...
        self.connection_panel.set_connected(False)
        
    def add_transcript(self, text: str):
        self.transcript_panel.add_message(
            text=text,
            language="auto",
            animate=True
        )
```

## Design System Integration

All components use the centralized design system:

- **Colors**: From `gui/design/colors.py`
- **Typography**: From `gui/design/typography.py`
- **Spacing**: From `gui/design/spacing.py`
- **Animations**: From `gui/design/animations.py`

Components automatically inherit the active theme (dark/light) and respond to theme changes.

## Animation Features

### Transcript Panel
- Fade-in animation for new messages (300ms)
- Smooth scrolling to bottom
- Highlight animation for search results (2s duration)
- Hover state transitions

### Connection Panel
- Status indicator pulse animation (800ms cycle) for connecting state
- Smooth enable/disable transitions
- Button state changes
- Error state auto-reset (5s)

## Performance Considerations

### Transcript Panel
- **Message limit**: 1000 messages maximum (configurable via `_max_messages`)
- **Auto-cleanup**: Oldest messages automatically removed when limit reached
- **Widget recycling**: Old message widgets are properly deleted to prevent memory leaks
- **Efficient scrolling**: Only visible messages are rendered

### Connection Panel
- **Lightweight**: Minimal widget hierarchy
- **Smart updates**: Only updates affected widgets on state change
- **Timer cleanup**: Pulse animation timer properly cleaned up

## Customization

### Transcript Panel Styling

Override the `_apply_styling()` method or set custom stylesheet:

```python
transcript_panel.setStyleSheet("""
    QWidget#modern_transcript_panel {
        background-color: #custom_color;
    }
""")
```

### Connection Panel Styling

Similar customization available:

```python
connection_panel.setStyleSheet("""
    QWidget#modern_connection_panel {
        background-color: #custom_color;
        border-radius: 16px;
    }
""")
```

## Future Enhancements

Planned improvements for these components:

1. **Virtual scrolling** for transcript (for 10,000+ messages)
2. **Message grouping** by time periods
3. **Rich text formatting** in messages (bold, italic, links)
4. **Image/GIF support** in messages
5. **Connection history** dropdown
6. **Quick reconnect** button
7. **Advanced search** with regex support
8. **Export from panel** directly

## Migration Guide

To migrate from old components:

### Old Transcript Display
```python
# Old
self.transcript_display = QTextEdit()
self.transcript_display.append(f"[{timestamp}] {text}")
```

### New Transcript Panel
```python
# New
self.transcript_panel = ModernTranscriptPanel()
self.transcript_panel.add_message(text, timestamp)
```

### Old Connection UI
```python
# Old - Multiple separate widgets
self.url_input = QLineEdit()
self.connect_btn = QPushButton("Connect")
self.model_combo = QComboBox()
# ... many more lines of setup
```

### New Connection Panel
```python
# New - Single integrated component
self.connection_panel = ModernConnectionPanel()
self.connection_panel.connect_clicked.connect(self.on_connect)
```

---

**Next Steps**: Integrate these components into `main_window.py` to replace existing UI elements.


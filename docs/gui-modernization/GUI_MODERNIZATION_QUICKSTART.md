## Quick Start Guide for GUI Modernization

This guide shows you how to quickly start using the new modernized GUI components.

### Running the Integration Example

To see the modernized components in action:

```bash
# Activate virtual environment
source .venv/bin/activate  # Unix/macOS
# OR
.venv\Scripts\activate  # Windows

# Run the integration example
python -m gui.INTEGRATION_EXAMPLE
```

This will launch a demonstration window showing:
- Modern themed UI with dark/light toggle
- Validated input fields
- Status badges
- Metric cards
- Toast notifications
- Primary, secondary, and danger buttons

### Using Components in Your Code

#### 1. Apply the Modern Theme

```python
from PySide6.QtWidgets import QApplication
from gui.themes import get_theme_manager

app = QApplication(sys.argv)
theme_manager = get_theme_manager()
theme_manager.apply_to_application(app)
```

#### 2. Use Modern Buttons

```python
from gui.components.widgets import PrimaryButton, SecondaryButton

# Primary action button
connect_btn = PrimaryButton("Connect")
connect_btn.clicked.connect(on_connect)

# Secondary action button
cancel_btn = SecondaryButton("Cancel")
```

#### 3. Use Validated Inputs

```python
from gui.components.widgets import ModernLineEdit
from gui.utils import URLValidator

url_input = ModernLineEdit("Enter URL...")
url_input.setValidator(URLValidator())
url_input.validation_changed.connect(lambda valid: print(f"Valid: {valid}"))
```

#### 4. Show Notifications

```python
from gui.components.widgets import show_success, show_error, show_info

show_success("Connected", "Successfully connected to stream!")
show_error("Error", "Failed to connect")
show_info("Info", "Processing...")
```

#### 5. Use State Management

```python
from gui.state import get_app_state, ConnectionState

app_state = get_app_state()
app_state.set_connection_state(ConnectionState.CONNECTED)
app_state.connection_state_changed.connect(on_state_changed)
```

#### 6. Access Design System

```python
from gui.design import get_design_system

ds = get_design_system()

# Get colors
primary = ds.colors.primary
background = ds.colors.background

# Get spacing
padding = ds.spacing.COMPONENT_PADDING_MD  # 12px
gap = ds.spacing.LAYOUT_GAP_MD  # 16px

# Get fonts
heading_font = ds.typography.HEADING_LG.to_qfont()
```

### Creating Custom Components

```python
from gui.components.base_widget import BaseWidget
from PySide6.QtWidgets import QVBoxLayout, QLabel

class MyCustomWidget(BaseWidget):
    """Custom widget with automatic theme integration"""
    
    def _init_ui(self):
        """Initialize UI - called automatically"""
        layout = QVBoxLayout(self)
        
        # Access design system properties
        layout.setSpacing(self.spacing.MD)
        
        label = QLabel("My Custom Widget")
        label.setFont(self.typography.HEADING_MD.to_qfont())
        layout.addWidget(label)
    
    def _apply_theme(self):
        """Apply theme - called automatically on theme changes"""
        c = self.colors
        s = self.spacing
        
        self.setStyleSheet(f"""
            MyCustomWidget {{
                background-color: {c.surface};
                border: 1px solid {c.border};
                border-radius: {s.RADIUS_MD}px;
                padding: {s.COMPONENT_PADDING_MD}px;
            }}
        """)
```

### Key Concepts

1. **Design System**: Centralized design tokens (colors, spacing, typography)
2. **Theme Manager**: Runtime theme switching with persistence
3. **State Management**: Reactive state with Qt signals
4. **Base Widget**: Foundation for themed components
5. **Atomic Components**: Reusable UI building blocks

### Next Steps

1. Review `GUI_MODERNIZATION_SUMMARY.md` for complete details
2. Explore individual component files in `gui/components/widgets/`
3. Check out the design system in `gui/design/`
4. Experiment with the integration example
5. Start migrating existing UI code to use new components

### File Structure Reference

```
gui/
├── design/              # Design system (colors, typography, spacing)
├── themes/              # Theme engine (dark/light themes)
├── state/               # State management (app state, settings)
├── components/          # Reusable components
│   ├── base_widget.py   # Base class for themed widgets
│   └── widgets/         # Atomic components (buttons, inputs, etc.)
├── utils/               # Utilities (animations, validators)
└── INTEGRATION_EXAMPLE.py  # Live demonstration
```

### Common Patterns

**Pattern 1: Create a Themed Card**
```python
from gui.components.widgets import Card
from PySide6.QtWidgets import QVBoxLayout, QLabel

card = Card(elevated=True)  # Elevated surface color
layout = QVBoxLayout(card)
layout.addWidget(QLabel("Card Content"))
```

**Pattern 2: Show a Notification with Action**
```python
from gui.components.widgets import NotificationManager, NotificationType

manager = NotificationManager(parent=main_window)
manager.show_notification(
    title="Update Available",
    message="A new version is ready",
    notification_type=NotificationType.INFO,
    duration=5000,  # 5 seconds
    action_text="Update",
    action_callback=lambda: start_update()
)
```

**Pattern 3: Create a Status Indicator**
```python
from gui.components.widgets import StatusBadge

status = StatusBadge("active")  # or "inactive", "warning", "error", "connecting"
# Status will update automatically with appropriate colors
```

**Pattern 4: Use Consistent Spacing**
```python
from gui.design import get_design_system

ds = get_design_system()

layout.setSpacing(ds.spacing.MD)  # 12px
layout.setContentsMargins(
    ds.spacing.LG,  # left: 16px
    ds.spacing.LG,  # top: 16px
    ds.spacing.LG,  # right: 16px
    ds.spacing.LG   # bottom: 16px
)
```

### Troubleshooting

**Issue**: Themes not applying
**Solution**: Ensure you call `theme_manager.apply_to_application(app)` after creating QApplication

**Issue**: Components not updating on theme change
**Solution**: Custom components should inherit from `BaseWidget` or manually connect to `theme_changed` signal

**Issue**: Notifications not showing
**Solution**: Ensure NotificationManager has a valid parent widget (usually main window)

**Issue**: Import errors
**Solution**: Make sure you're importing from the correct module paths (see examples above)

### Support

For more information:
- See `GUI_MODERNIZATION_SUMMARY.md` for complete implementation details
- Check inline documentation in individual component files
- Review the integration example for working code samples

